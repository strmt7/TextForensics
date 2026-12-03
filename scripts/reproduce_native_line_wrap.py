"""Reproduce a native-verdict stability study on two pinned CPU cohorts."""

from __future__ import annotations

import argparse
import json
import re
import sys
import tempfile
from collections import Counter
from pathlib import Path
from textwrap import TextWrapper

from reproduce_native_opai_extension import DOMAINS as OPAI_DOMAINS
from reproduce_native_opai_extension import REFERENCE as OPAI_REFERENCE
from reproduce_native_opai_extension import ParquetRows, load_shards, measure_extension
from reproduce_opai_mage_transfer import REFERENCE as MAGE_REFERENCE
from reproduce_opai_mage_transfer import _test_file, select_mage_rows

from textforensics.analysis_input import CANONICAL_LF, prepare_analysis_text
from textforensics.benchmark import _visit_labelled_text
from textforensics.detectors import BuiltinHeuristicDetector, execute_detector

REFERENCE = OPAI_REFERENCE.with_name("native-line-wrap.json")
WRAP_WIDTH = 72
_PARAGRAPH_BREAK = re.compile(r"\n(?:[^\S\n]*\n)+")


def measure_slice(path: Path, expected_digest: str, detector: BuiltinHeuristicDetector) -> dict:
    wrapper = TextWrapper(width=WRAP_WIDTH, break_long_words=False, break_on_hyphens=False)
    counts = {
        label: dict.fromkeys(
            ("input_count", "rewrapped_count", "changed_score", "changed_verdict", "failed_pairs"),
            0,
        )
        for label in ("human", "ai")
    }
    transitions: dict[str, Counter[str]] = {label: Counter() for label in counts}

    def observe(label: str, row: dict, line_number: int) -> None:
        text = prepare_analysis_text(row["text"], CANONICAL_LF)
        wrapped = "\n\n".join(
            wrapper.fill(" ".join(paragraph.split())) for paragraph in _PARAGRAPH_BREAK.split(text)
        )
        if wrapped.split() != text.split():
            raise ValueError(f"Wrapping changed the token sequence at {path.name}:{line_number}.")
        cohort = counts[label]
        cohort["input_count"] += 1
        cohort["rewrapped_count"] += int(wrapped != text)
        original, _ = execute_detector(detector, text)
        variant = original if wrapped == text else execute_detector(detector, wrapped)[0]
        if original is None or variant is None:
            cohort["failed_pairs"] += 1
            return
        cohort["changed_score"] += int(original.score != variant.score)
        if original.verdict != variant.verdict:
            cohort["changed_verdict"] += 1
            transitions[label][f"{original.verdict}->{variant.verdict}"] += 1

    _, digest = _visit_labelled_text(path, observe, strict=True)
    if digest != expected_digest:
        raise ValueError(f"{path.name} differs from the original evaluated slice.")
    return {
        label: {**count, "transitions": dict(transitions[label])} for label, count in counts.items()
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--shards", type=Path, help="Use this directory to cache the pinned shards."
    )
    parser.add_argument("--mage-csv", type=Path, help="Use an existing pinned MAGE test CSV.")
    args = parser.parse_args()
    if args.mage_csv is not None and not args.mage_csv.is_file():
        parser.error("--mage-csv must name an existing file.")

    mage_reference = json.loads(MAGE_REFERENCE.read_text(encoding="utf-8"))
    opai_reference = json.loads(OPAI_REFERENCE.read_text(encoding="utf-8"))
    expected = json.loads(REFERENCE.read_text(encoding="utf-8"))
    detector = BuiltinHeuristicDetector()
    with tempfile.TemporaryDirectory(prefix="textforensics-line-wrap-") as temporary:
        work = Path(temporary)
        shards = work / "shards" if args.shards is None else args.shards
        csv = work / "test.csv" if args.mage_csv is None else args.mage_csv
        _test_file(csv)
        mage_paths, _ = select_mage_rows(csv, work)
        load_shards(shards)
        if measure_extension(ParquetRows(shards), work) != opai_reference:
            raise ValueError("Pinned OpAI-Bench inputs differ from the original study.")
        actual = {
            "detector_id": detector.detector_id,
            "detector_version": detector.detector_version,
            "analysis_profile": CANONICAL_LF,
            "wrap_width": WRAP_WIDTH,
            "mage": {
                domain: measure_slice(path, mage_reference["evaluation_sha256"][domain], detector)
                for domain, path in mage_paths.items()
            },
            "opai": {
                domain: measure_slice(
                    work / f"{domain}.jsonl",
                    opai_reference["slices"][domain]["evaluation_sha256"],
                    detector,
                )
                for domain in OPAI_DOMAINS
            },
        }
    if actual != expected:
        print("The line-wrap results differ from the recorded measurements.", file=sys.stderr)
        return 1
    print("Reproduced the line-wrap measurements for both pinned cohorts.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
