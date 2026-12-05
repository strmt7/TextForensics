"""Evaluate a fixed pretrained CPU classifier on an untouched OpAI source allocation."""

from __future__ import annotations

import argparse
import json
import statistics
import subprocess
import sys
import time
from pathlib import Path

from detection_power_language import STRUCTURAL_FEATURES, structural_matrix
from detection_power_models import (
    FUSION_FEATURES,
    all_margins,
    base_margins,
    covered_token_count,
    dense_probe,
    dense_weights,
    fit_base_models,
    fit_fusion_models,
    window_starts,
)
from detection_power_protocol import (
    PARTITIONS,
    SPEC_DIR,
    allocate_sources,
    file_digest,
    fit_decision_rule,
    json_digest,
    read_json,
    require_external_work,
    verdict_counts,
    write_json,
)
from prepare_detection_power import (
    cohort_summary,
    prior_sources,
    selected_rows,
    trajectories,
    verify_shards,
)
from research_detection_power import (
    apply_rule,
    binary_labels,
    cached_embeddings,
    encoder_from_protocol,
    lexical_fingerprint,
    read_rows,
    summarize,
)

from textforensics.benchmark import prove_disjointness
from textforensics.detectors import BuiltinHeuristicDetector


def prepare(cache: Path, opai_work: Path, work: Path) -> dict:
    """Freeze new calibration/evaluation original sources, with prior groups excluded."""
    work = require_external_work(work)
    opai_work = require_external_work(opai_work)
    parent = read_json(SPEC_DIR / "cohorts.json")
    protocol = read_json(SPEC_DIR / "protocol.json")
    specification = read_json(SPEC_DIR / "pretrained-protocol.json")
    verify_shards(cache, read_json(SPEC_DIR / "opai-shards.json"))
    if read_json(opai_work / "cohorts.json") != parent:
        raise ValueError("Parent cohort manifest differs.")
    work.mkdir(parents=True, exist_ok=False)
    reserved = prior_sources(cache, work)
    for name in PARTITIONS:
        path = opai_work / f"{name}.jsonl"
        if file_digest(path) != parent["partitions"][name]["sha256"]:
            raise ValueError("Parent source partition differs.")
        reserved.update(row["source_document_id"] for row in read_rows(path))
    allocation_protocol = {
        **protocol,
        "selection_seed": specification["selection_seed"],
        "fit_sources_per_domain": 0,
        "fusion_sources_per_domain": 0,
        "calibration_sources_per_domain": specification["calibration_sources_per_domain"],
        "evaluation_sources_per_domain": specification["evaluation_sources_per_domain"],
    }
    allocation = allocate_sources(
        trajectories(cache, "dev"), trajectories(cache, "test"), reserved, allocation_protocol
    )
    rows = selected_rows(cache, allocation, [])
    summaries = {}
    for name in ("calibration", "evaluation"):
        path = work / f"{name}.jsonl"
        with path.open("x", encoding="utf-8", newline="\n") as handle:
            for row in rows[name]:
                handle.write(
                    json.dumps(row, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
                    + "\n"
                )
        summaries[name] = {**cohort_summary(rows[name]), "sha256": file_digest(path)}
    checks = {}
    prior_paths = sorted((work / "prior").glob("*.jsonl"))
    combined = work / "known-prior.jsonl"
    with combined.open("xb") as handle:
        for path in prior_paths:
            handle.write(path.read_bytes())
    for name in ("calibration", "evaluation"):
        for reference, path in {
            **{f"parent/{key}": opai_work / f"{key}.jsonl" for key in PARTITIONS},
            "known-prior": combined,
        }.items():
            proof = prove_disjointness(path, work / f"{name}.jsonl")
            if proof.status != "verified":
                raise ValueError(f"Pretrained comparison overlaps {reference}.")
            checks[f"{reference}/{name}"] = {
                "status": proof.status,
                "sample_overlap_count": proof.overlap_count,
                "group_overlap_count": proof.group_overlap_count,
            }
    proof = prove_disjointness(work / "calibration.jsonl", work / "evaluation.jsonl")
    if proof.status != "verified":
        raise ValueError("New calibration and evaluation overlap.")
    checks["calibration/evaluation"] = {
        "status": proof.status,
        "sample_overlap_count": proof.overlap_count,
        "group_overlap_count": proof.group_overlap_count,
    }
    manifest = {
        "schema": "textforensics.research-pretrained-cohort/v1",
        "protocol_sha256": file_digest(SPEC_DIR / "pretrained-protocol.json"),
        "reserved_source_groups": len(reserved),
        "partitions": summaries,
        "disjointness": checks,
    }
    write_json(work / "pretrained-cohort.json", manifest)
    return manifest


class PinnedPretrainedClassifier:
    """Fixed local two-logit classifier with document-local window batching."""

    def __init__(self, directory: Path, identity: dict, specification: dict) -> None:
        """Load only the pinned int8 model, tokenizer, and label semantics."""
        import numpy as np
        import onnxruntime as ort
        from tokenizers import Tokenizer

        if identity["logit_index"] != {"human": 0, "ai": 1}:
            raise ValueError("Unexpected pretrained label direction.")
        for name, record in identity["files"].items():
            path = directory / Path(name).name
            if path.stat().st_size != record["size_bytes"] or file_digest(path) != record["sha256"]:
                raise ValueError("Pretrained artifact identity differs.")
        self.np = np
        self.specification = specification
        self.tokenizer = Tokenizer.from_file(str(directory / "tokenizer.json"))
        self.tokenizer.no_padding()
        self.tokenizer.no_truncation()
        self.cls, self.sep, self.pad = (
            self.tokenizer.token_to_id(name) for name in ("[CLS]", "[SEP]", "[PAD]")
        )
        if any(value is None for value in (self.cls, self.sep, self.pad)):
            raise ValueError("Unexpected pretrained tokenizer interface.")
        fixture = "A synthetic field observation."
        if self.tokenizer.encode(fixture).ids != [
            self.cls,
            *self.tokenizer.encode(fixture, add_special_tokens=False).ids,
            self.sep,
        ]:
            raise ValueError("Pretrained tokenizer post-processing differs from window assembly.")
        options = ort.SessionOptions()
        options.intra_op_num_threads = 1
        options.inter_op_num_threads = 1
        options.execution_mode = ort.ExecutionMode.ORT_SEQUENTIAL
        self.session = ort.InferenceSession(
            str(directory / "model_int8.onnx"),
            sess_options=options,
            providers=["CPUExecutionProvider"],
        )
        if self.session.get_providers() != ["CPUExecutionProvider"]:
            raise ValueError("The classifier must execute only on CPU.")
        if {item.name for item in self.session.get_inputs()} != {"input_ids", "attention_mask"}:
            raise ValueError("Unexpected classifier input signature.")
        if [(item.name, item.shape[-1]) for item in self.session.get_outputs()] != [("logits", 2)]:
            raise ValueError("Unexpected classifier output signature.")

    def score_texts(self, texts: list[str]) -> tuple[list[float], dict]:
        """Average raw AI-minus-human window logits, not probabilities."""
        np = self.np
        start = time.perf_counter()
        margins = []
        windows_total = token_total = covered_total = 0
        capacity = self.specification["window_content_tokens"]
        for text in texts:
            tokens = self.tokenizer.encode(text, add_special_tokens=False).ids
            starts = window_starts(
                len(tokens), capacity, self.specification["max_document_windows"]
            )
            windows = [[self.cls, *tokens[i : i + capacity], self.sep] for i in starts]
            width = max(map(len, windows))
            ids = np.full((len(windows), width), self.pad, dtype=np.int64)
            mask = np.zeros_like(ids)
            for index, window in enumerate(windows):
                ids[index, : len(window)] = window
                mask[index, : len(window)] = 1
            (logits,) = self.session.run(["logits"], {"input_ids": ids, "attention_mask": mask})
            if logits.shape != (len(windows), 2) or not np.isfinite(logits).all():
                raise ValueError("Pretrained classifier emitted invalid margins.")
            margins.append(float(np.mean(logits[:, 1].astype(np.float64) - logits[:, 0])))
            windows_total += len(windows)
            token_total += len(tokens)
            # Count the exact union rather than summing overlapping windows.
            covered_total += covered_token_count(len(tokens), capacity, starts)
        return margins, {
            "documents": len(texts),
            "windows": windows_total,
            "content_tokens": token_total,
            "covered_content_tokens": covered_total,
            "encoding_seconds": time.perf_counter() - start,
        }


def unique_consistency_score(segments) -> float:
    """Compute a research-only equal-weight score over four distinct consistency components."""
    if len(segments) < 3:
        raise ValueError("At least three segments are required.")
    components = (
        ("type_token_ratio", 0.05),
        ("entropy", 0.3),
        ("hapax_ratio", 0.05),
        ("word_count", 10.0),
    )
    return statistics.mean(
        max(0.0, min(1.0, 1.0 - statistics.stdev(getattr(s, field) for s in segments) / scale))
        for field, scale in components
    )


def semantic_margins(rows: list[dict]) -> dict:
    """Preserve undefined semantic observations instead of assigning numerical zero."""
    from textforensics.semantic import SemanticConsistencyChecker

    class DistinctComponentChecker(SemanticConsistencyChecker):
        def _compute_consistency_score(self, segments):
            return None if len(segments) < 3 else unique_consistency_score(segments)

    checker, distinct = SemanticConsistencyChecker(), DistinctComponentChecker()
    existing, unique = [], []
    for row in rows:
        original = checker.analyze(row["text"], language="en")
        alternative = distinct.analyze(row["text"], language="en")
        if original.support_status != alternative.support_status:
            raise ValueError("The research score must preserve semantic support gating.")
        existing.append(original.overall_consistency_score)
        unique.append(alternative.overall_consistency_score)
    return {"semantic_existing": existing, "semantic_unique_components": unique}


def conditional_semantic_metrics(rows: list[dict], scores: list, rule) -> dict:
    """Report all attempted verdicts and explicitly conditional ranking on available scores."""
    from sklearn.metrics import roc_auc_score

    def one(indices):
        labels = [rows[i]["label"] for i in indices]
        decisions = [
            "abstain"
            if scores[i] is None or rule.ai_above is None or rule.human_below is None
            else rule.verdict(float(scores[i]))
            for i in indices
        ]
        scored = [(rows[i]["label"], scores[i]) for i in indices if scores[i] is not None]
        counts = verdict_counts(labels, decisions)
        return {
            "attempted_counts": counts,
            "scored_human": sum(label == "human" for label, _ in scored),
            "scored_ai": sum(label == "ai" for label, _ in scored),
            "conditional_auroc": (
                float(
                    roc_auc_score(
                        [label == "ai" for label, _ in scored], [value for _, value in scored]
                    )
                )
                if len({label for label, _ in scored}) == 2
                else None
            ),
        }

    return {
        "overall": one(list(range(len(rows)))),
        "domains": {
            domain: one([i for i, row in enumerate(rows) if row["domain"] == domain])
            for domain in sorted({row["domain"] for row in rows})
        },
        "ranking_semantics": "AUROC conditional on available semantic scores, not all attempted endpoints.",
    }


def replay_models(opai_work: Path, encoder, protocol: dict, frozen: dict) -> tuple[dict, dict]:
    """Reconstruct and verify every old component weight without new-cohort fitting."""
    import numpy as np

    cohort = read_json(SPEC_DIR / "cohorts.json")
    rows, vectors = {}, {}
    identity = {
        "encoder_identity_sha256": file_digest(SPEC_DIR / "encoder.json"),
        "protocol_sha256": cohort["protocol_sha256"],
    }
    for name in ("fit", "fusion"):
        path = opai_work / f"{name}.jsonl"
        digest = file_digest(path)
        if digest != cohort["partitions"][name]["sha256"]:
            raise ValueError("Frozen source bytes differ.")
        rows[name] = read_rows(path)
        vectors[name] = cached_embeddings(
            name, rows[name], opai_work, encoder, {**identity, "cohort_sha256": digest}
        ).vectors.astype(np.float64)
    models = fit_base_models(
        [row["text"] for row in rows["fit"]], binary_labels(rows["fit"]), vectors["fit"], protocol
    )
    for name in ("word", "character"):
        if lexical_fingerprint(models[name]) != frozen["base_models"][name]:
            raise ValueError("Replayed lexical model differs.")
    for name in ("stylometry", "representation"):
        if dense_weights(models[name]) != frozen["base_models"][name]:
            raise ValueError("Replayed dense model differs.")
    margins = base_margins(models, [row["text"] for row in rows["fusion"]], vectors["fusion"])
    fusion = fit_fusion_models(margins, binary_labels(rows["fusion"]), protocol["logistic_C"])
    if any(
        {"features": list(FUSION_FEATURES[name]), **dense_weights(model)}
        != frozen["fusion_models"][name]
        for name, model in fusion.items()
    ):
        raise ValueError("Replayed fusion weights differ.")
    return models, fusion


def run(
    opai_work: Path, work: Path, encoder_directory: Path, pretrained_directory: Path, output: Path
) -> dict:
    """Compare fixed classifiers and a development-only structural probe on new inputs."""
    from dataclasses import asdict

    import numpy as np
    from threadpoolctl import threadpool_limits

    work, opai_work = require_external_work(work), require_external_work(opai_work)
    protocol, specification = (
        read_json(SPEC_DIR / name) for name in ("protocol.json", "pretrained-protocol.json")
    )
    manifest = read_json(work / "pretrained-cohort.json")
    if manifest != read_json(SPEC_DIR / "pretrained-cohort.json"):
        raise ValueError("The fresh allocation differs from preregistration.")
    if manifest["protocol_sha256"] != file_digest(SPEC_DIR / "pretrained-protocol.json"):
        raise ValueError("Pretrained comparison protocol differs.")
    for name in ("calibration", "evaluation"):
        if file_digest(work / f"{name}.jsonl") != manifest["partitions"][name]["sha256"]:
            raise ValueError("New cohort bytes differ.")
    frozen_path = opai_work / "frozen-probe.json"
    frozen = read_json(frozen_path)
    if (
        frozen["cohorts_sha256"] != file_digest(SPEC_DIR / "cohorts.json")
        or frozen["protocol"] != protocol
    ):
        raise ValueError("Old model identity differs.")
    encoder = encoder_from_protocol(
        encoder_directory, protocol, read_json(SPEC_DIR / "encoder.json")
    )
    classifier = PinnedPretrainedClassifier(
        pretrained_directory, read_json(SPEC_DIR / "modernbert.json"), specification
    )
    source_revision = subprocess.check_output(
        ["git", "-C", str(SPEC_DIR.parents[1]), "rev-parse", "HEAD"], text=True
    ).strip()
    measurements = {}
    with threadpool_limits(limits=1):
        models, fusion = replay_models(opai_work, encoder, protocol, frozen)
        if list(STRUCTURAL_FEATURES) != specification["language_neutral_feature_names"]:
            raise ValueError("Structural feature inventory differs from preregistration.")
        development = read_rows(opai_work / "fit.jsonl")
        structural = dense_probe(protocol["logistic_C"]).fit(
            structural_matrix([row["text"] for row in development]), binary_labels(development)
        )
        print(
            "Development-only structural probe fitted; evaluating calibration models.",
            file=sys.stderr,
            flush=True,
        )

        def score_partition(name):
            rows = read_rows(work / f"{name}.jsonl")
            texts = [row["text"] for row in rows]
            pretrained, timing = classifier.score_texts(texts)
            embeddings = encoder.embed(texts)
            learned = all_margins(models, fusion, texts, embeddings.vectors.astype(np.float64))[
                "fusion"
            ]
            measurements[name] = {
                "pretrained": timing,
                "learned_encoder_seconds": embeddings.seconds,
            }
            return rows, {
                "pretrained_modernbert": pretrained,
                "previous_frozen_fusion": learned,
                "language_neutral_structure": structural.decision_function(
                    structural_matrix(texts)
                ),
                **semantic_margins(rows),
            }

        calibration, margins = score_partition("calibration")
        rules = {}
        for name, scores in margins.items():
            observed = [
                (row["label"], float(value))
                for row, value in zip(calibration, scores, strict=True)
                if value is not None
            ]
            rules[name] = fit_decision_rule(
                [value for _, value in observed],
                [label for label, _ in observed],
                specification["ai_like_human_error_target"],
                specification["human_like_ai_error_target"],
            )
        artifact = work / "frozen-rules.json"
        rule_record = {
            "parent_probe_sha256": file_digest(frozen_path),
            "structural_weights_sha256": json_digest(dense_weights(structural)),
            "structural_feature_names": list(STRUCTURAL_FEATURES),
            "rules": {name: asdict(rule) for name, rule in rules.items()},
        }
        if artifact.exists():
            if read_json(artifact) != rule_record:
                raise ValueError("Replayed pretrained comparison rules differ.")
        else:
            write_json(artifact, rule_record)
        print("All candidate cutoffs frozen before evaluation.", file=sys.stderr, flush=True)
        evaluation, margins = score_partition("evaluation")
        results = {
            name: summarize(
                evaluation,
                scores,
                apply_rule(evaluation, scores, {"all": rules[name]}, "global", protocol),
                protocol,
            )
            for name, scores in margins.items()
            if name not in specification["additional_diagnostics"]
        }
        semantic_results = {
            name: conditional_semantic_metrics(evaluation, margins[name], rules[name])
            for name in specification["additional_diagnostics"]
        }
        detector = BuiltinHeuristicDetector()
        observations = [detector.detect(row["text"]) for row in evaluation]
        if any(item.score is None for item in observations):
            raise ValueError("Unexpected scoreless built-in observation.")
        results["builtin_native"] = summarize(
            evaluation,
            [item.score for item in observations],
            [item.verdict for item in observations],
            protocol,
        )
    result = {
        "schema": "textforensics.research-pretrained-result/v1",
        "status": "exploratory_not_qualified",
        "source_revision": source_revision,
        "structural_implementation_sha256": file_digest(
            Path(__file__).with_name("detection_power_language.py")
        ),
        "implementation_sha256": file_digest(Path(__file__).resolve()),
        "cohort_sha256": file_digest(work / "pretrained-cohort.json"),
        "pretrained_identity_sha256": file_digest(SPEC_DIR / "modernbert.json"),
        "rules": rule_record,
        "results": results,
        "semantic_diagnostics": semantic_results,
        "measurements": measurements,
        "limitations": specification["limits"],
    }
    write_json(output, result)
    return result


def main() -> int:
    """Prepare or run the new fixed-model comparison."""
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    prep = sub.add_parser("prepare")
    prep.add_argument("--shards", type=Path, required=True)
    prep.add_argument("--opai-work", type=Path, required=True)
    prep.add_argument("--work", type=Path, required=True)
    study = sub.add_parser("run")
    study.add_argument("--opai-work", type=Path, required=True)
    study.add_argument("--work", type=Path, required=True)
    study.add_argument("--encoder", type=Path, required=True)
    study.add_argument("--pretrained", type=Path, required=True)
    study.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    if args.command == "prepare":
        print(json.dumps(prepare(args.shards, args.opai_work, args.work), indent=2))
    else:
        run(args.opai_work, args.work, args.encoder, args.pretrained, args.output)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
