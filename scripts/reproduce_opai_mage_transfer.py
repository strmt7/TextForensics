"""Reproduce frozen OpAI-Bench lexical classifiers on a pinned MAGE test slice."""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import shutil
import sys
import tempfile
from pathlib import Path
from urllib.request import urlopen

from reproduce_native_opai import REFERENCE as PILOT_REFERENCE
from reproduce_native_opai import write_split
from reproduce_native_opai_extension import ParquetRows, load_shards, measure_linear_feasibility

from textforensics.analysis_input import CANONICAL_LF
from textforensics.benchmark import benchmark_native_jsonl, dataset_sha256
from textforensics.datasets import map_row
from textforensics.detectors import BuiltinHeuristicDetector

MAGE_REVISION = "342663f0a2b775455c023f5d36a1341ff0ec5402"
MAGE_TEST_SHA256 = "dcb8a8a8de1459d382ac2da5e0f1c39452e8bc47d186d7393f3ed4308f762ac7"
SEED = "textforensics-mage-transfer-20261203:"
DOMAINS = ("cmv", "eli5", "hswag", "roct", "sci_gen", "squad", "tldr", "wp", "xsum", "yelp")
PER_CLASS = 768
REFERENCE = PILOT_REFERENCE.with_name("opai-mage-transfer.json")


def _test_file(path: Path) -> None:
    if not path.exists():
        url = f"https://huggingface.co/datasets/yaful/MAGE/resolve/{MAGE_REVISION}/test.csv?download=true"
        with urlopen(url, timeout=60) as response, path.open("xb") as output:
            shutil.copyfileobj(response, output)
    if dataset_sha256(path) != MAGE_TEST_SHA256:
        raise ValueError("The MAGE CSV differs from the pinned test artifact.")


def select_mage_rows(path: Path, work: Path) -> tuple[dict[str, Path], dict]:
    """Deduplicate normalized text across all classes and domains before sampling."""
    unique = {}
    ambiguous = set()
    count = 0
    duplicates = 0
    with path.open(encoding="utf-8-sig", newline="") as handle:
        for raw in csv.DictReader(handle):
            count += 1
            raw["label"] = int(raw["label"])
            (sample,) = map_row("mage", raw, "default", "test")
            row = sample.to_benchmark_row()
            if row["label"] == "human" and raw["src"].endswith("_human"):
                domain = raw["src"].removesuffix("_human")
            elif row["label"] == "ai" and "_machine_" in raw["src"]:
                domain = raw["src"].split("_machine_", 1)[0]
            else:
                raise ValueError(f"Unrecognized MAGE label or origin at CSV record {count}.")
            if domain not in DOMAINS:
                raise ValueError(f"Unrecognized MAGE domain at CSV record {count}.")
            normalized = " ".join(row["text"].lower().split())
            key = hashlib.sha256(normalized.encode()).hexdigest()
            prior = unique.setdefault(key, (domain, row))
            if (prior[0], prior[1]["label"]) != (domain, row["label"]):
                ambiguous.add(key)
            duplicates += int(prior[1] is not row)
    eligible: dict[tuple[str, str], list] = {}
    for key, (domain, row) in unique.items():
        if key not in ambiguous:
            rank = hashlib.sha256((SEED + key).encode()).hexdigest()
            eligible.setdefault((domain, row["label"]), []).append((rank, row))
    paths = {}
    for domain in DOMAINS:
        evaluation = work / f"mage-{domain}.jsonl"
        with evaluation.open("x", encoding="utf-8", newline="\n") as handle:
            for label in ("human", "ai"):
                rows = eligible.get((domain, label), ())
                if len(rows) < PER_CLASS:
                    raise ValueError(
                        f"MAGE {domain} has fewer than {PER_CLASS} unique {label} records."
                    )
                for _, row in sorted(rows, key=lambda item: item[0])[:PER_CLASS]:
                    handle.write(json.dumps(row, sort_keys=True, ensure_ascii=False) + "\n")
        paths[domain] = evaluation
    return paths, {
        "csv_records": count,
        "duplicate_occurrences": duplicates,
        "ambiguous_unique_texts": len(ambiguous),
    }


def measure_transfer(mage: Path, work: Path) -> dict:
    from scipy.stats import beta

    paths, selection = select_mage_rows(mage, work)
    results = measure_linear_feasibility(work, evaluation_paths=paths)
    detector = BuiltinHeuristicDetector()
    native = {
        "detector_id": detector.detector_id,
        "detector_version": detector.detector_version,
        "analysis_profile": CANONICAL_LF,
        "slices": {},
    }
    for domain, path in paths.items():
        measurement = benchmark_native_jsonl(
            path,
            development_path=work / "dev.jsonl",
            analysis_profile=CANONICAL_LF,
            detector=detector,
        )
        human, ai = measurement["counts"]["human"], measurement["counts"]["ai"]
        native["slices"][domain] = {
            "n_human": sum(human.values()),
            "n_ai": sum(ai.values()),
            "human_flags": human["ai_like"],
            "ai_flags": ai["ai_like"],
            "human_abstentions": human["abstain"],
            "ai_abstentions": ai["abstain"],
            "failed": human["failed"] + ai["failed"],
        }
    results["builtin"] = native
    # Simultaneous one-sided bounds for FPR and recall across ten domains per model.
    alpha = 0.05 / (2 * len(DOMAINS))
    for model in results.values():
        for measurements in model["slices"].values():
            fp, tp = measurements["human_flags"], measurements["ai_flags"]
            n_human, n_ai = measurements["n_human"], measurements["n_ai"]
            fpr_upper = 1.0 if fp == n_human else float(beta.ppf(1 - alpha, fp + 1, n_human - fp))
            recall_lower = 0.0 if tp == 0 else float(beta.ppf(alpha, tp, n_ai - tp + 1))
            measurements["fpr_upper"] = round(fpr_upper, 8)
            measurements["recall_lower"] = round(recall_lower, 8)
            measurements["meets_study_thresholds"] = (
                not measurements.get("failed") and fpr_upper <= 0.01 and recall_lower >= 0.5
            )
    return {
        "mage_revision": MAGE_REVISION,
        "mage_test_sha256": MAGE_TEST_SHA256,
        "per_class_per_domain": PER_CLASS,
        "selection": selection,
        "evaluation_sha256": {domain: dataset_sha256(path) for domain, path in paths.items()},
        "results": results,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--shards",
        type=Path,
        help="Use this directory to cache the pinned OpAI development shards.",
    )
    parser.add_argument(
        "--mage-csv", type=Path, help="Use an existing MAGE test CSV with the pinned file digest."
    )
    args = parser.parse_args()
    expected = json.loads(REFERENCE.read_text(encoding="utf-8"))
    with tempfile.TemporaryDirectory(prefix="textforensics-mage-transfer-") as temporary:
        work = Path(temporary)
        shards = work / "shards" if args.shards is None else args.shards
        mage = work / "test.csv" if args.mage_csv is None else args.mage_csv
        if args.mage_csv is not None and not mage.is_file():
            parser.error("--mage-csv must name an existing file.")
        _test_file(mage)
        load_shards(shards, splits=("dev",))
        development = work / "dev.jsonl"
        write_split(ParquetRows(shards, splits=("dev",)), "dev", development)
        original = json.loads(PILOT_REFERENCE.read_text(encoding="utf-8"))["disjointness_proof"]
        if dataset_sha256(development) != original["training_hash"]:
            raise ValueError("Pinned OpAI shards did not reproduce the archived development file.")
        actual = measure_transfer(mage, work)
    if actual != expected:
        print("The MAGE transfer results differ from the recorded measurements.", file=sys.stderr)
        return 1
    print("Reproduced both lexical models and the built-in adapter across all ten MAGE domains.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
