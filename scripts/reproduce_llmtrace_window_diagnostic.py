"""Compare localization geometry and observed flags on pinned LLMTrace validation."""

from __future__ import annotations

import argparse
import json
from collections import Counter, defaultdict
from pathlib import Path

from reproduce_llmtrace_interval_metrics import summarize_human_topics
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
from textforensics.engine import analyze_text
from textforensics.features import WORD_RE
from textforensics.mixed_origin import (
    AI_THRESHOLD,
    HUMAN_THRESHOLD,
    MIN_WORDS_FOR_VERDICT,
    segment_verdict,
)
from textforensics.sentence_boundaries import LEGACY_SENTENCE_PROFILE, iter_sentence_spans
from textforensics.span_evaluation import DEFAULT_IOU_THRESHOLDS, Span, measure_span_offsets

WINDOW_WIDTHS = (1, 2, 4)


def window_spans(sentences: list[Span], width: int) -> list[Span]:
    """Group a fixed number of consecutive sentences, retaining inter-sentence text."""
    return [
        (sentences[index][0], sentences[min(index + width, len(sentences)) - 1][1])
        for index in range(0, len(sentences), width)
    ]


def observe_windows(text: str, reference: list[Span], windows: list[Span]) -> tuple[str, Counter]:
    """Score length-eligible windows and compare their nested matching limits."""
    eligible = []
    flagged = []
    counts = Counter(
        document_characters=len(text),
        reference_intervals=len(reference),
        reference_characters=sum(end - start for start, end in reference),
    )
    for start, end in windows:
        snippet = text[start:end]
        n_words = len(WORD_RE.findall(snippet))
        if n_words < MIN_WORDS_FOR_VERDICT:
            counts["windows_too_short"] += 1
            continue
        eligible.append((start, end))
        verdict = segment_verdict(analyze_text(snippet, include_robustness=False).score, n_words)
        counts[f"windows_{verdict}"] += 1
        if verdict != "abstain":
            counts["decided_characters"] += end - start
        if verdict == "ai_like":
            flagged.append((start, end))

    for name, candidates in (
        ("geometry", windows),
        ("length_eligible", eligible),
        ("flagged", flagged),
    ):
        metrics = measure_span_offsets(reference, candidates, char_count=len(text))
        counts[f"{name}_reference_overlap"] = metrics["overlapping_characters"]
        for threshold, match in metrics["matches"].items():
            counts[f"{name}_matches_at_{threshold}"] = match["matched"]

    if flagged:
        return "flagged", counts
    if counts["windows_human_like"]:
        return "decided_without_flag", counts
    return "abstained", counts


def compare_windows(validation: Path, test: Path) -> dict:
    validation_topics, test_topics = verify_splits(validation, test)
    comparisons = defaultdict(lambda: defaultdict(Counter))
    human_topics = defaultdict(lambda: defaultdict(set))
    exclusions = Counter()
    for row in read_split(validation, VALIDATION_SHA256):
        if row["lang"] != "eng":
            exclusions["language"] += 1
            continue
        reference = reference_spans(row)
        if reference is None:
            exclusions["invalid_annotations"] += 1
            continue
        text = row["text"]
        if not text.strip() or len(text.encode()) > MAX_INPUT_BYTES:
            exclusions["outside_input_limits"] += 1
            continue
        sentences = list(iter_sentence_spans(text, sentence_profile=LEGACY_SENTENCE_PROFILE))
        label = row["label"]
        genre = row.get("data_type") or "unknown"
        for width in WINDOW_WIDTHS:
            state, counts = observe_windows(text, reference, window_spans(sentences, width))
            counts[f"documents_{state}"] += 1
            for group in (label, f"{label}/{genre}"):
                comparisons[width][group].update(counts)
            if label == "human":
                human_topics[width][row["topic_id"]].add(state)

    return {
        "schema": "textforensics.llmtrace-window-diagnostic/v1",
        "dataset_revision": REVISION,
        "validation_sha256": VALIDATION_SHA256,
        "test_sha256": TEST_SHA256,
        "validation_topics": validation_topics,
        "test_topics": test_topics,
        "scored_split": "validation",
        "scored_language": "eng",
        "analysis_profile": "verbatim/v1",
        "offset_unit": "unicode_code_point",
        "sentence_profile": LEGACY_SENTENCE_PROFILE,
        "detector_id": BuiltinHeuristicDetector.detector_id,
        "detector_version": BuiltinHeuristicDetector.detector_version,
        "ai_threshold": AI_THRESHOLD,
        "human_threshold": HUMAN_THRESHOLD,
        "min_words_for_verdict": MIN_WORDS_FOR_VERDICT,
        "max_input_bytes": MAX_INPUT_BYTES,
        "iou_thresholds": [str(threshold) for threshold in DEFAULT_IOU_THRESHOLDS],
        "excluded_validation_rows": dict(exclusions),
        "widths": {
            str(width): {
                "slices": dict(comparisons[width]),
                "human_sources": summarize_human_topics(human_topics[width]),
            }
            for width in WINDOW_WIDTHS
        },
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("validation", type=Path, help="Pinned valid.jsonl")
    parser.add_argument("test", type=Path, help="Pinned test.jsonl, checked for split overlap")
    args = parser.parse_args()
    print(json.dumps(compare_windows(args.validation, args.test), indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
