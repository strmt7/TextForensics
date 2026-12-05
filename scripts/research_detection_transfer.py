"""Evaluate the unchanged R13 CPU candidates on a separately frozen MAGE cohort."""

from __future__ import annotations

import argparse
import csv
import json
import subprocess
import sys
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any

from detection_power_models import (
    BASE_CANDIDATES,
    FUSION_FEATURES,
    all_margins,
    base_margins,
    dense_weights,
    fit_base_models,
    fit_fusion_models,
    unit_centroid_distances,
)
from detection_power_protocol import (
    PARTITIONS,
    SPEC_DIR,
    DecisionRule,
    file_digest,
    json_digest,
    rank,
    read_json,
    require_external_work,
    write_json,
)
from reproduce_opai_mage_transfer import REFERENCE as PRIOR_MAGE_REFERENCE
from reproduce_opai_mage_transfer import select_mage_rows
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
from textforensics.datasets import map_row
from textforensics.detectors import BuiltinHeuristicDetector


def normalized_key(text: str) -> str:
    """Hash the same normalized text representation as the archived MAGE selection."""
    import hashlib

    return hashlib.sha256(" ".join(text.lower().split()).encode()).hexdigest()


def mage_origin(src: str, label: str) -> tuple[str, str]:
    """Decode the declared MAGE source field without inventing a source group."""
    if label == "human" and src.endswith("_human"):
        return src.removesuffix("_human"), "human"
    if label == "ai" and "_machine_" in src:
        domain, generator = src.split("_machine_", 1)
        if domain and generator:
            return domain, generator
    raise ValueError("Unrecognized MAGE origin/label combination.")


def select_rows(path: Path, reserved: set[str], protocol: dict) -> tuple[list[dict], dict]:
    """Select equal typed classes after removing previous and ambiguous text."""
    unique: dict[str, dict] = {}
    ambiguous = set()
    total = 0
    duplicates = 0
    with path.open(encoding="utf-8-sig", newline="") as handle:
        for raw in csv.DictReader(handle):
            total += 1
            raw["label"] = int(raw["label"])
            (mapped,) = map_row("mage", raw, "default", "test")
            row = mapped.to_benchmark_row()
            domain, generator = mage_origin(raw["src"], row["label"])
            if domain not in protocol["domains"]:
                raise ValueError("Unknown MAGE domain.")
            key = normalized_key(row["text"])
            row.update(domain=domain, generator=generator)
            prior = unique.setdefault(key, row)
            if (prior["domain"], prior["label"]) != (domain, row["label"]):
                ambiguous.add(key)
            duplicates += int(prior is not row)
    eligible = defaultdict(list)
    for key, row in unique.items():
        if key not in ambiguous and key not in reserved:
            eligible[row["domain"], row["label"]].append(
                (rank(protocol["selection_seed"], key), row)
            )
    result = []
    inventory = {}
    count = protocol["per_class_per_domain"]
    for domain in protocol["domains"]:
        inventory[domain] = {}
        for label in ("human", "ai"):
            rows = sorted(eligible[domain, label], key=lambda item: item[0])
            if len(rows) < count:
                raise ValueError(f"Insufficient unique {domain}/{label} transfer records.")
            inventory[domain][label] = len(rows)
            result.extend(row for _, row in rows[:count])
    return result, {
        "raw_records": total,
        "duplicate_occurrences": duplicates,
        "ambiguous_normalized_texts": len(ambiguous),
        "eligible_after_exclusion": inventory,
    }


def prepare(mage: Path, opai_work: Path, work: Path) -> dict[str, Any]:
    """Create a new transfer allocation, before scoring the frozen candidates."""
    opai_work, work = require_external_work(opai_work), require_external_work(work)
    protocol = read_json(SPEC_DIR / "transfer-protocol.json")
    if file_digest(mage) != protocol["mage_test_sha256"]:
        raise ValueError("The cached MAGE test CSV differs from the pinned identity.")
    manifest = read_json(SPEC_DIR / "cohorts.json")
    if read_json(opai_work / "cohorts.json") != manifest:
        raise ValueError("The original OpAI cohort manifest differs.")
    work.mkdir(parents=True, exist_ok=False)
    prior = work / "previous-mage"
    prior.mkdir()
    prior_paths, _ = select_mage_rows(mage, prior)
    expected = read_json(PRIOR_MAGE_REFERENCE)["evaluation_sha256"]
    if any(file_digest(path) != expected[domain] for domain, path in prior_paths.items()):
        raise ValueError("The previously measured MAGE selection differs.")
    previous_keys = {
        normalized_key(row["text"]) for path in prior_paths.values() for row in read_rows(path)
    }
    previous_count = len(previous_keys)
    opai_keys = set()
    for name in PARTITIONS:
        path = opai_work / f"{name}.jsonl"
        if file_digest(path) != manifest["partitions"][name]["sha256"]:
            raise ValueError(f"Original OpAI partition differs: {name}")
        opai_keys.update(normalized_key(row["text"]) for row in read_rows(path))
    rows, selection = select_rows(mage, previous_keys | opai_keys, protocol)
    path = work / "transfer.jsonl"
    with path.open("x", encoding="utf-8", newline="\n") as handle:
        for row in rows:
            handle.write(
                json.dumps(row, sort_keys=True, ensure_ascii=False, separators=(",", ":")) + "\n"
            )
    checks = {}
    for name, reference in {
        **{name: opai_work / f"{name}.jsonl" for name in PARTITIONS},
        **{"previous-mage/" + domain: item for domain, item in prior_paths.items()},
    }.items():
        proof = prove_disjointness(reference, path)
        if proof.status != "verified":
            raise ValueError(f"Transfer text disjointness is unverified: {name}")
        checks[name] = {
            "status": proof.status,
            "sample_overlap_count": proof.overlap_count,
            "group_overlap_count": proof.group_overlap_count,
        }
    counts = Counter((row["domain"], row["label"]) for row in rows)
    result = {
        "schema": "textforensics.research-detection-transfer-cohort/v1",
        "protocol_sha256": file_digest(SPEC_DIR / "transfer-protocol.json"),
        "opai_cohorts_sha256": file_digest(SPEC_DIR / "cohorts.json"),
        "previous_mage_text_count": previous_count,
        "previous_mage_text_sha256": json_digest(sorted(previous_keys)),
        "excluded_opai_text_count": len(opai_keys),
        "transfer_sha256": file_digest(path),
        "attempted_endpoints": len(rows),
        "counts": {
            domain: {label: counts[domain, label] for label in ("human", "ai")}
            for domain in protocol["domains"]
        },
        "selection": selection,
        "disjointness": checks,
        "source_group_independence": "unknown",
    }
    write_json(work / "transfer-cohort.json", result)
    return result


def run(opai_work: Path, work: Path, encoder_directory: Path, output: Path) -> dict:
    """Reconstruct exact frozen model weights and score only the transfer cohort."""
    import numpy as np
    from threadpoolctl import threadpool_limits

    source_revision = subprocess.check_output(
        ["git", "-C", str(SPEC_DIR.parents[1]), "rev-parse", "HEAD"], text=True
    ).strip()
    implementation_sha256 = file_digest(Path(__file__).resolve())
    opai_work, work = require_external_work(opai_work), require_external_work(work)
    transfer_protocol = read_json(SPEC_DIR / "transfer-protocol.json")
    transfer_manifest = read_json(work / "transfer-cohort.json")
    if transfer_manifest != read_json(SPEC_DIR / "transfer-cohort.json"):
        raise ValueError("Transfer allocation differs from preregistration.")
    if transfer_manifest["protocol_sha256"] != file_digest(SPEC_DIR / "transfer-protocol.json"):
        raise ValueError("Transfer protocol differs.")
    path = work / "transfer.jsonl"
    if file_digest(path) != transfer_manifest["transfer_sha256"]:
        raise ValueError("Frozen transfer text differs.")
    frozen_path = opai_work / "frozen-probe.json"
    frozen = read_json(frozen_path)
    protocol = read_json(SPEC_DIR / "protocol.json")
    encoder_identity = read_json(SPEC_DIR / "encoder.json")
    cohorts = read_json(SPEC_DIR / "cohorts.json")
    if (
        frozen["research_only"] is not True
        or frozen["protocol"] != protocol
        or frozen["encoder"] != encoder_identity
        or frozen["cohorts_sha256"] != file_digest(SPEC_DIR / "cohorts.json")
        or read_json(opai_work / "cohorts.json") != cohorts
    ):
        raise ValueError("Frozen OpAI model identity differs.")
    encoder = encoder_from_protocol(encoder_directory, protocol, encoder_identity)
    cache_identity = {
        "encoder_identity_sha256": file_digest(SPEC_DIR / "encoder.json"),
        "protocol_sha256": cohorts["protocol_sha256"],
    }
    with threadpool_limits(limits=protocol["cpu_threads"]):
        rows = {}
        vectors = {}
        for name in ("fit", "fusion"):
            partition = opai_work / f"{name}.jsonl"
            digest = file_digest(partition)
            if digest != cohorts["partitions"][name]["sha256"]:
                raise ValueError("Original fitting partition differs.")
            rows[name] = read_rows(partition)
            vectors[name] = cached_embeddings(
                name,
                rows[name],
                opai_work,
                encoder,
                {**cache_identity, "cohort_sha256": digest},
            ).vectors.astype(np.float64)
        models = fit_base_models(
            [r["text"] for r in rows["fit"]], binary_labels(rows["fit"]), vectors["fit"], protocol
        )
        if any(
            lexical_fingerprint(models[name]) != frozen["base_models"][name]
            for name in ("word", "character")
        ):
            raise ValueError("Lexical model fingerprint does not reproduce.")
        if any(
            dense_weights(models[name]) != frozen["base_models"][name]
            for name in ("stylometry", "representation")
        ):
            raise ValueError("Dense model weights do not reproduce.")
        fusion_margins = base_margins(
            models, [r["text"] for r in rows["fusion"]], vectors["fusion"]
        )
        fusion = fit_fusion_models(
            fusion_margins, binary_labels(rows["fusion"]), protocol["logistic_C"]
        )
        if any(
            {"features": list(FUSION_FEATURES[name]), **dense_weights(model)}
            != frozen["fusion_models"][name]
            for name, model in fusion.items()
        ):
            raise ValueError("Frozen fusion weights do not reproduce.")
        print(
            "All original fit and fusion weights reproduced before transfer.",
            file=sys.stderr,
            flush=True,
        )

        # There is no fit, threshold selection, or model selection on transfer rows.
        evaluation = read_rows(path)
        batch = cached_embeddings(
            "transfer",
            evaluation,
            work,
            encoder,
            {**cache_identity, "cohort_sha256": transfer_manifest["transfer_sha256"]},
        )
        margins = all_margins(
            models, fusion, [r["text"] for r in evaluation], batch.vectors.astype(np.float64)
        )
    # Generator-specific human associations are unavailable in MAGE.
    scoring_protocol = {
        **protocol,
        "domains": transfer_protocol["domains"],
        "unseen_generator": "__not_applicable__",
    }

    def metrics(scores, verdicts):
        result = summarize(evaluation, scores, verdicts, scoring_protocol)
        del result["slices"]["unseen_generator"]
        return result

    candidates = {}
    decisions = {}
    for name in (*BASE_CANDIDATES, *FUSION_FEATURES):
        rule = DecisionRule(**frozen["calibration_rules"][name]["global"]["all"])
        decisions[name] = apply_rule(evaluation, margins[name], {"all": rule}, "global", protocol)
        candidates[name] = metrics(margins[name], decisions[name])
    distances = unit_centroid_distances(
        np.asarray(frozen["ood_centroids"], dtype=batch.vectors.dtype), batch.vectors
    )
    gated = [
        verdict if distance <= frozen["ood_cutoff"] else "abstain"
        for verdict, distance in zip(decisions["fusion"], distances, strict=True)
    ]
    detector = BuiltinHeuristicDetector()
    observations = [detector.detect(row["text"]) for row in evaluation]
    if any(observation.score is None for observation in observations):
        raise ValueError("Unexpected scoreless built-in comparison.")
    result = {
        "schema": "textforensics.research-detection-power-transfer-result/v1",
        "status": "exploratory_not_qualified",
        "source_revision": source_revision,
        "implementation_sha256": implementation_sha256,
        "transfer_cohort_sha256": file_digest(work / "transfer-cohort.json"),
        "frozen_probe_sha256": file_digest(frozen_path),
        "attempted_endpoints": len(evaluation),
        "candidates": candidates,
        "builtin_native": metrics(
            [observation.score for observation in observations],
            [observation.verdict for observation in observations],
        ),
        "fusion_global_ood_gated": metrics(margins["fusion"], gated),
        "ood_distance_withheld": int((distances > frozen["ood_cutoff"]).sum()),
        "encoder_measurements": {
            "documents": len(batch.tokens),
            "windows": batch.windows,
            "content_tokens": sum(batch.tokens),
            "covered_content_tokens": sum(batch.covered_tokens),
            "encoding_seconds": batch.seconds,
        },
        "limitations": transfer_protocol["limits"],
        "fit_and_fusion_replayed": True,
    }
    write_json(output, result)
    return result


def main() -> int:
    """Prepare or execute the previously frozen transfer experiment."""
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    prep = sub.add_parser("prepare")
    prep.add_argument("--mage-csv", type=Path, required=True)
    prep.add_argument("--opai-work", type=Path, required=True)
    prep.add_argument("--work", type=Path, required=True)
    study = sub.add_parser("run")
    study.add_argument("--opai-work", type=Path, required=True)
    study.add_argument("--work", type=Path, required=True)
    study.add_argument("--encoder", type=Path, required=True)
    study.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    if args.command == "prepare":
        print(json.dumps(prepare(args.mage_csv, args.opai_work, args.work), indent=2))
    else:
        result = run(args.opai_work, args.work, args.encoder, args.output)
        print(json.dumps({"status": result["status"], "attempted": result["attempted_endpoints"]}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
