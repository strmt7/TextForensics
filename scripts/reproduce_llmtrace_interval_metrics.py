"""Reproduce the fixed-rule LLMTrace interval evaluation from two pinned files."""

from __future__ import annotations

import argparse
import json
from collections import Counter, defaultdict
from collections.abc import Mapping, Set
from pathlib import Path

from reproduce_llmtrace_spans import (
    MAX_INPUT_BYTES,
    REVISION,
    TEST_SHA256,
    VALIDATION_SHA256,
    read_split,
    reference_spans,
    verify_splits,
)

from textforensics.detectors import BuiltinHeuristicDetector
from textforensics.mixed_origin import (
    AI_THRESHOLD,
    HUMAN_THRESHOLD,
    MIN_WORDS_FOR_VERDICT,
    build_mixed_origin_report,
)
from textforensics.sentence_boundaries import LEGACY_SENTENCE_PROFILE
from textforensics.span_evaluation import DEFAULT_IOU_THRESHOLDS, Span, measure_span_offsets


def score_document(text: str, domain: str | None, reference: list[Span]) -> tuple[str, dict]:
    report = build_mixed_origin_report(text, language="en", domain=domain)
    predicted = [
        tuple(item["span"]) for item in report["segments"] if item["evidence"] == "ai-consistent"
    ]
    if predicted:
        state = "flagged"
    elif any(item["evidence"] == "human-consistent" for item in report["segments"]):
        state = "decided_without_flag"
    else:
        state = "abstained"
    return state, measure_span_offsets(reference, predicted, char_count=len(text))


def summarize_human_topics(topics: Mapping[str, Set[str]]) -> dict[str, int]:
    """Resolve one human outcome per source topic across its eligible rows."""
    counts = dict.fromkeys(("flagged", "decided_without_flag", "abstained", "unresolved"), 0)
    for states in topics.values():
        if "flagged" in states:
            counts["flagged"] += 1
        elif "failed" in states:
            counts["unresolved"] += 1
        elif "decided_without_flag" in states:
            counts["decided_without_flag"] += 1
        else:
            counts["abstained"] += 1
    return {"topics": len(topics), **counts}


def _new_slice() -> dict:
    return {
        "documents": Counter(),
        "offsets": Counter(),
        "matches": {str(threshold): Counter() for threshold in DEFAULT_IOU_THRESHOLDS},
    }


def measure_intervals(validation: Path, test: Path) -> dict:
    validation_topics, test_topics = verify_splits(validation, test)
    slices = defaultdict(_new_slice)
    human_topics: dict[str, dict[str, set[str]]] = defaultdict(lambda: defaultdict(set))
    language_exclusions = 0
    for row in read_split(test, TEST_SHA256):
        if row["lang"] != "eng":
            language_exclusions += 1
            continue
        label = row["label"]
        domain = row.get("data_type")
        groups = (label, f"{label}/{domain or 'unknown'}")
        text = row["text"]
        reference = reference_spans(row)
        measures = None
        if reference is None:
            state = "invalid_annotations"
        elif not text.strip() or len(text.encode()) > MAX_INPUT_BYTES:
            state = "outside_input_limits"
        else:
            try:
                state, measures = score_document(text, domain, reference)
            except (ArithmeticError, RuntimeError, ValueError):
                state = "failed"
            if label == "human":
                for group in groups:
                    human_topics[group][row["topic_id"]].add(state)

        for group in groups:
            cohort = slices[group]
            cohort["documents"][state] += 1
            if state == "failed":
                cohort["offsets"]["unmeasured_reference_intervals"] += len(reference)
                cohort["offsets"]["unmeasured_reference_characters"] += sum(
                    end - start for start, end in reference
                )
            if measures is not None:
                cohort["offsets"].update(
                    {key: value for key, value in measures.items() if key != "matches"}
                )
                for threshold, counts in measures["matches"].items():
                    cohort["matches"][threshold].update(counts)

    complete = not any(cohort["documents"]["failed"] for cohort in slices.values())
    return {
        "schema": "textforensics.llmtrace-interval-evaluation/v1",
        "dataset_revision": REVISION,
        "validation_sha256": VALIDATION_SHA256,
        "test_sha256": TEST_SHA256,
        "validation_topics": validation_topics,
        "test_topics": test_topics,
        "detector_id": BuiltinHeuristicDetector.detector_id,
        "detector_version": BuiltinHeuristicDetector.detector_version,
        "sentence_profile": LEGACY_SENTENCE_PROFILE,
        "offset_unit": "unicode_code_point",
        "analysis_profile": "verbatim/v1",
        "ai_threshold": AI_THRESHOLD,
        "human_threshold": HUMAN_THRESHOLD,
        "min_words_for_verdict": MIN_WORDS_FOR_VERDICT,
        "max_input_bytes": MAX_INPUT_BYTES,
        "iou_thresholds": [str(threshold) for threshold in DEFAULT_IOU_THRESHOLDS],
        "match_rule": "earliest_eligible_one_to_one",
        "scored_language": "eng",
        "rows_excluded_by_language": language_exclusions,
        "status": "complete" if complete else "incomplete",
        "slices": dict(slices),
        "human_sources": {
            group: summarize_human_topics(topics) for group, topics in human_topics.items()
        },
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("validation", type=Path, help="Pinned valid.jsonl")
    parser.add_argument("test", type=Path, help="Pinned test.jsonl")
    args = parser.parse_args()
    result = measure_intervals(args.validation, args.test)
    print(json.dumps(result, indent=2, sort_keys=True))
    return 0 if result["status"] == "complete" else 2


if __name__ == "__main__":
    raise SystemExit(main())
