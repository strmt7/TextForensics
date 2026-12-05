"""Freeze and measure separate sentence and span candidates on existing OpAI groups."""

from __future__ import annotations

import argparse
import json
import subprocess
from collections import Counter, defaultdict
from itertools import combinations
from pathlib import Path

from detection_power_models import (
    dense_probe,
    dense_weights,
    margin_matrix,
    stylometry_matrix,
)
from detection_power_protocol import (
    PARTITIONS,
    SPEC_DIR,
    file_digest,
    rank,
    read_json,
    require_external_work,
    verdict_counts,
    write_json,
)
from prepare_detection_power import TEXT_COLUMNS, trajectories, verify_shards
from research_detection_power import (
    apply_rule,
    binary_labels,
    cached_embeddings,
    encoder_from_protocol,
    fit_rules,
    read_rows,
    summarize,
)

from textforensics.benchmark import prove_disjointness
from textforensics.datasets import map_row
from textforensics.engine import analyze_text
from textforensics.features import text_counts
from textforensics.mixed_origin import segment_verdict
from textforensics.span_evaluation import measure_span_offsets


def sentence_key(text: str) -> str:
    """Return a case/whitespace-normalized exact-text digest."""
    import hashlib

    return hashlib.sha256(" ".join(text.lower().split()).encode()).hexdigest()


def align_sentences(text: str, sentences: list[str]) -> list[list[int]] | None:
    """Find exact, ordered code-point offsets with only whitespace between sentences.

    Args:
        text: The unchanged upstream document representation.
        sentences: Its upstream sentence strings in order.

    Returns:
        Disjoint half-open offsets, or None if the sentence inventory
        cannot account for the exact original text.
    """
    offsets = []
    cursor = 0
    for sentence in sentences:
        if not isinstance(sentence, str) or not sentence.strip():
            return None
        start = text.find(sentence, cursor)
        if start < 0 or text[cursor:start].strip():
            return None
        cursor = start + len(sentence)
        offsets.append([start, cursor])
    return offsets if not text[cursor:].strip() else None


def load_intermediates(cache: Path, opai_work: Path, version: int) -> dict:
    """Reconstruct the same allocated source/generator identities at v4."""
    from pyarrow.parquet import ParquetFile

    manifest = read_json(SPEC_DIR / "cohorts.json")
    if read_json(opai_work / "cohorts.json") != manifest:
        raise ValueError("Original source allocation differs.")
    required = {}
    for partition in PARTITIONS:
        path = opai_work / f"{partition}.jsonl"
        if file_digest(path) != manifest["partitions"][partition]["sha256"]:
            raise ValueError("Original cohort bytes differ.")
        for row in read_rows(path):
            if row["version_index"] == 0:
                source = row["source_document_id"]
                if source in required:
                    raise ValueError("Original source was allocated twice.")
                required[source] = (partition, row["generator"], row["domain"])
    positions = defaultdict(dict)
    for split in ("dev", "test"):
        for item in trajectories(cache, split):
            target = required.get(item.source)
            if target is None:
                continue
            partition, generator, domain = target
            if generator == item.generator and domain == item.domain:
                positions[item.shard][item.offset + version] = (partition, item)
    if sum(map(len, positions.values())) != len(required):
        raise ValueError("Intermediate trajectory assignment is incomplete or duplicate.")
    results = {name: [] for name in PARTITIONS}
    for shard, desired in sorted(positions.items()):
        offset = 0
        for batch in ParquetFile(cache / shard).iter_batches(columns=TEXT_COLUMNS, batch_size=128):
            end = offset + batch.num_rows
            for index in sorted(desired.keys() & range(offset, end)):
                partition, item = desired[index]
                row = batch.slice(index - offset, 1).to_pylist()[0]
                if (
                    row["version_index"] != version
                    or "opai_bench:" + row["document_hash_id"] != item.source
                ):
                    raise ValueError("Intermediate row differs from source allocation.")
                (mapped,) = map_row("opai_bench", row, "default", Path(shard).parts[0])
                sentences, labels = mapped.meta["sentences"], mapped.meta["sentence_labels"]
                offsets = align_sentences(mapped.text, sentences)
                reference = mapped.meta["ai_spans_char"]
                try:
                    measure_span_offsets(reference, [], char_count=len(mapped.text))
                except ValueError:
                    reference_valid = False
                else:
                    reference_valid = True
                records = []
                for i, (sentence, label) in enumerate(zip(sentences, labels, strict=True)):
                    records.append(
                        {
                            "text": sentence,
                            "label": "human" if label == 0 else "ai",
                            "source_id": f"{mapped.source_id}:sentence:{i}",
                            "source_document_id": item.source,
                            "domain": item.domain,
                            "generator": item.generator,
                            "word_count": text_counts(sentence)["word_count"],
                            "sentence_index": i,
                            "offset": None if offsets is None else offsets[i],
                        }
                    )
                results[partition].append(
                    {
                        "source_document_id": item.source,
                        "domain": item.domain,
                        "generator": item.generator,
                        "char_count": len(mapped.text),
                        "reference_spans": reference,
                        "sentences": records,
                        "span_eligible": offsets is not None and reference_valid,
                        "span_unavailable_reason": (
                            "sentence_alignment"
                            if offsets is None
                            else "reference_geometry"
                            if not reference_valid
                            else None
                        ),
                    }
                )
            offset = end
    if sum(map(len, results.values())) != len(required):
        raise ValueError("One or more allocated intermediate rows were not read.")
    return results


def choose_pairs(documents: dict, specification: dict) -> tuple[dict, list[dict], dict]:
    """Freeze one sentence of each class per source and a full localization roster."""
    ownership = defaultdict(set)
    for docs in documents.values():
        for doc in docs:
            for sentence in doc["sentences"]:
                ownership[sentence_key(sentence["text"])].add(
                    (doc["source_document_id"], sentence["label"])
                )
    duplicate_keys = {key for key, owners in ownership.items() if len(owners) > 1}
    seed = specification["selection_seed"]
    minimum = specification["minimum_sentence_words"]
    pairs = {name: [] for name in PARTITIONS}
    eligibility = {}
    for name, docs in documents.items():
        rejected = Counter()
        counts = Counter()
        for doc in docs:
            classes = defaultdict(list)
            for sentence in doc["sentences"]:
                if sentence["word_count"] < minimum:
                    sentence["eligible"] = False
                    sentence["eligibility_reason"] = "too_short"
                elif sentence_key(sentence["text"]) in duplicate_keys:
                    sentence["eligible"] = False
                    sentence["eligibility_reason"] = "shared_normalized_text"
                else:
                    sentence["eligible"] = True
                    sentence["eligibility_reason"] = None
                    classes[sentence["label"]].append(sentence)
            if not classes["human"] or not classes["ai"]:
                rejected[doc["domain"]] += 1
                continue
            counts[doc["domain"]] += 1
            for label in ("human", "ai"):
                chosen = min(classes[label], key=lambda row: rank(seed, row["source_id"]))
                pairs[name].append(chosen)
        pairs[name].sort(key=lambda row: (row["domain"], row["source_document_id"], row["label"]))
        eligibility[name] = {
            "attempted_source_groups": len(docs),
            "eligible_source_groups": sum(counts.values()),
            "eligible_by_domain": dict(counts),
            "ineligible_by_domain": dict(rejected),
        }
    localization = []
    for domain in sorted({doc["domain"] for doc in documents["evaluation"]}):
        docs = [doc for doc in documents["evaluation"] if doc["domain"] == domain]
        docs.sort(key=lambda doc: rank(seed + "localization:", doc["source_document_id"]))
        limit = specification["localization_sources_per_domain"]
        if len(docs) < limit:
            raise ValueError("Insufficient localization sources in a domain.")
        localization.extend(docs[:limit])
    return (
        pairs,
        localization,
        {
            "paired_eligibility": eligibility,
            "shared_text_keys_excluded": len(duplicate_keys),
            "localization_sources": len(localization),
            "localization_span_eligible": sum(doc["span_eligible"] for doc in localization),
            "localization_sentences": sum(len(doc["sentences"]) for doc in localization),
            "localization_score_eligible_sentences": sum(
                s["eligible"] for doc in localization for s in doc["sentences"]
            ),
        },
    )


def prepare(cache: Path, opai_work: Path, work: Path) -> dict:
    """Freeze source-grouped sentence and localization data before any segment scoring."""
    work = require_external_work(work)
    verify_shards(cache, read_json(SPEC_DIR / "opai-shards.json"))
    specification = read_json(SPEC_DIR / "segment-protocol.json")
    documents = load_intermediates(cache, opai_work, specification["version_index"])
    pairs, localization, eligibility = choose_pairs(documents, specification)
    work.mkdir(parents=True, exist_ok=False)
    files = {}
    for name, rows in {**pairs, "localization": localization}.items():
        path = work / f"{name}.jsonl"
        with path.open("x", encoding="utf-8", newline="\n") as handle:
            for row in rows:
                handle.write(
                    json.dumps(row, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
                    + "\n"
                )
        files[name] = {"sha256": file_digest(path), "rows": len(rows)}
    checks = {}
    for left, right in combinations(PARTITIONS, 2):
        proof = prove_disjointness(work / f"{left}.jsonl", work / f"{right}.jsonl")
        if proof.status != "verified":
            raise ValueError("Sentence-level split disjointness is unverified.")
        checks[f"{left}/{right}"] = {
            "sample_overlap_count": proof.overlap_count,
            "group_overlap_count": proof.group_overlap_count,
            "status": proof.status,
        }
    result = {
        "schema": "textforensics.research-detection-segment-cohort/v1",
        "protocol_sha256": file_digest(SPEC_DIR / "segment-protocol.json"),
        "opai_cohorts_sha256": file_digest(SPEC_DIR / "cohorts.json"),
        "files": files,
        "disjointness": checks,
        **eligibility,
    }
    write_json(work / "segment-cohort.json", result)
    return result


def read_document_rows(path: Path) -> list[dict]:
    """Read the frozen full-document localization records."""
    with path.open(encoding="utf-8") as handle:
        return [json.loads(line) for line in handle]


def localize_counts(documents: list[dict], decisions: dict[str, str]) -> dict:
    """Aggregate attempted sentences, document-level false flags, and exact aligned spans."""
    expected = {
        row["source_id"] for doc in documents for row in doc["sentences"] if row["eligible"]
    }
    if set(decisions) != expected:
        raise ValueError("Localization decisions must cover every score-eligible sentence exactly.")
    labels, verdicts = [], []
    char_totals = Counter()
    unavailable = Counter()
    ineligible = Counter()
    matches = defaultdict(Counter)
    aligned = human_docs = ai_docs = any_false = any_ai = 0
    for doc in documents:
        human = ai = false = detected = False
        predicted = []
        for row in doc["sentences"]:
            verdict = decisions.get(row["source_id"], "abstain")
            if not row["eligible"]:
                ineligible[row["eligibility_reason"]] += 1
            labels.append(row["label"])
            verdicts.append(verdict)
            human |= row["label"] == "human"
            ai |= row["label"] == "ai"
            false |= row["label"] == "human" and verdict == "ai_like"
            detected |= row["label"] == "ai" and verdict == "ai_like"
            if doc["span_eligible"] and verdict == "ai_like":
                predicted.append(row["offset"])
        human_docs += human
        ai_docs += ai
        any_false += false
        any_ai += detected
        if not doc["span_eligible"]:
            unavailable[doc["span_unavailable_reason"]] += 1
        if doc["span_eligible"]:
            aligned += 1
            values = measure_span_offsets(
                doc["reference_spans"], predicted, char_count=doc["char_count"]
            )
            for key, value in values.items():
                if key == "matches":
                    for threshold, counts in value.items():
                        matches[threshold].update(counts)
                else:
                    char_totals[key] += value
    return {
        "attempted_documents": len(documents),
        "span_aligned_documents": aligned,
        "span_unavailable_reasons": dict(unavailable),
        "pre_scoring_sentence_abstention_reasons": dict(ineligible),
        "sentence_attempts": verdict_counts(labels, verdicts),
        "documents_with_human_sentences": human_docs,
        "documents_with_any_human_false_flag": any_false,
        "documents_with_ai_sentences": ai_docs,
        "documents_with_any_ai_flag": any_ai,
        "span_totals": dict(char_totals),
        "interval_matches": {k: dict(v) for k, v in matches.items()},
        "character_precision": (
            char_totals["overlapping_characters"] / char_totals["predicted_characters"]
            if char_totals["predicted_characters"]
            else None
        ),
        "character_recall": (
            char_totals["overlapping_characters"] / char_totals["reference_characters"]
            if char_totals["reference_characters"]
            else None
        ),
    }


def run(work: Path, encoder_directory: Path, output: Path) -> dict:
    """Fit separate sentence models and freeze rules before paired/localization evaluation."""
    import numpy as np
    from threadpoolctl import threadpool_limits

    work = require_external_work(work)
    specification = read_json(SPEC_DIR / "segment-protocol.json")
    protocol = read_json(SPEC_DIR / "protocol.json")
    identity = read_json(SPEC_DIR / "encoder.json")
    manifest = read_json(work / "segment-cohort.json")
    if manifest != read_json(SPEC_DIR / "segment-cohort.json"):
        raise ValueError("Segment allocation differs from preregistration.")
    if manifest["protocol_sha256"] != file_digest(SPEC_DIR / "segment-protocol.json"):
        raise ValueError("Segment protocol differs.")
    for name, record in manifest["files"].items():
        if file_digest(work / f"{name}.jsonl") != record["sha256"]:
            raise ValueError("Segment cohort bytes differ.")
    scoring = {
        **protocol,
        "rules": specification["paired_decision_rules"],
        "length_band_edges_words": specification["length_band_edges_words"],
        "ai_like_human_error_target": specification["ai_like_human_error_target"],
        "human_like_ai_error_target": specification["human_like_ai_error_target"],
    }
    encoder = encoder_from_protocol(encoder_directory, protocol, identity)
    batches = {}

    def representations(name, rows):
        batch = cached_embeddings(
            name,
            rows,
            work,
            encoder,
            {
                "encoder_identity_sha256": file_digest(SPEC_DIR / "encoder.json"),
                "protocol_sha256": manifest["protocol_sha256"],
                "cohort_sha256": manifest["files"][name]["sha256"],
            },
        )
        batches[name] = {
            "documents": len(rows),
            "windows": batch.windows,
            "encoding_seconds": batch.seconds,
        }
        return batch.vectors.astype(np.float64)

    with threadpool_limits(limits=protocol["cpu_threads"]):
        training = read_rows(work / "fit.jsonl")
        fit_labels = binary_labels(training)
        models = {
            "stylometry": dense_probe(protocol["logistic_C"]).fit(
                stylometry_matrix([r["text"] for r in training]), fit_labels
            ),
            "representation": dense_probe(protocol["logistic_C"]).fit(
                representations("fit", training), fit_labels
            ),
        }

        def margins(rows, vectors):
            return {
                "stylometry": models["stylometry"].decision_function(
                    stylometry_matrix([r["text"] for r in rows])
                ),
                "representation": models["representation"].decision_function(vectors),
            }

        fusion_rows = read_rows(work / "fusion.jsonl")
        fusion_features = ("stylometry", "representation")
        base = margins(fusion_rows, representations("fusion", fusion_rows))
        fusion = dense_probe(protocol["logistic_C"]).fit(
            margin_matrix(base, fusion_features), binary_labels(fusion_rows)
        )

        def scores(rows, vectors):
            result = margins(rows, vectors)
            result["fusion"] = fusion.decision_function(margin_matrix(result, fusion_features))
            return result

        calibration = read_rows(work / "calibration.jsonl")
        rules = {
            name: fit_rules(calibration, values, scoring)
            for name, values in scores(
                calibration, representations("calibration", calibration)
            ).items()
        }
        frozen = {
            "research_only": True,
            "manifest_sha256": file_digest(work / "segment-cohort.json"),
            "models": {name: dense_weights(model) for name, model in models.items()},
            "fusion": dense_weights(fusion),
            "rules": {
                name: {
                    key: {
                        cell: {
                            "ai_above": v.ai_above,
                            "human_below": v.human_below,
                            "n_human": v.n_human,
                            "n_ai": v.n_ai,
                        }
                        for cell, v in cells.items()
                    }
                    for key, cells in rule.items()
                }
                for name, rule in rules.items()
            },
        }
        artifact = work / "frozen-segment-probe.json"
        if artifact.exists():
            if read_json(artifact) != frozen:
                raise ValueError("Previously frozen segment parameters differ.")
        else:
            write_json(artifact, frozen)
        evaluation = read_rows(work / "evaluation.jsonl")
        results = {}
        for name, values in scores(evaluation, representations("evaluation", evaluation)).items():
            results[name] = {
                rule: summarize(
                    evaluation,
                    values,
                    apply_rule(evaluation, values, cells, rule, scoring),
                    scoring,
                )
                for rule, cells in rules[name].items()
            }
        native = [analyze_text(row["text"]).score for row in evaluation]
        results["builtin_segment"] = summarize(
            evaluation,
            native,
            [
                segment_verdict(score, row["word_count"])
                for row, score in zip(evaluation, native, strict=True)
            ],
            scoring,
        )
        documents = read_document_rows(work / "localization.jsonl")
        eligible = [row for doc in documents for row in doc["sentences"] if row["eligible"]]
        localization = {}
        for name, values in scores(eligible, representations("localization", eligible)).items():
            verdicts = apply_rule(eligible, values, rules[name]["global"], "global", scoring)
            localization[name] = localize_counts(
                documents,
                {
                    row["source_id"]: verdict
                    for row, verdict in zip(eligible, verdicts, strict=True)
                },
            )
        localization["builtin_segment"] = localize_counts(
            documents,
            {
                row["source_id"]: segment_verdict(
                    analyze_text(row["text"]).score, row["word_count"]
                )
                for row in eligible
            },
        )
    result = {
        "schema": "textforensics.research-detection-segment-result/v1",
        "status": "exploratory_not_qualified",
        "source_revision": subprocess.check_output(
            ["git", "-C", str(SPEC_DIR.parents[1]), "rev-parse", "HEAD"], text=True
        ).strip(),
        "implementation_sha256": file_digest(Path(__file__).resolve()),
        "cohort_sha256": file_digest(work / "segment-cohort.json"),
        "frozen_probe_sha256": file_digest(work / "frozen-segment-probe.json"),
        "paired_sentence_results": results,
        "localization": localization,
        "encoder_measurements": batches,
        "limitations": specification["limits"],
    }
    write_json(output, result)
    return result


def main() -> int:
    """Prepare or run the explicit research-only mixed-origin experiment."""
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    prep = sub.add_parser("prepare")
    prep.add_argument("--shards", type=Path, required=True)
    prep.add_argument("--opai-work", type=Path, required=True)
    prep.add_argument("--work", type=Path, required=True)
    study = sub.add_parser("run")
    study.add_argument("--work", type=Path, required=True)
    study.add_argument("--encoder", type=Path, required=True)
    study.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    if args.command == "prepare":
        print(json.dumps(prepare(args.shards, args.opai_work, args.work), indent=2))
    else:
        result = run(args.work, args.encoder, args.output)
        print(json.dumps({"status": result["status"], "candidates": list(result["localization"])}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
