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
CONTEXT_RADII = (0, 1, 2)


def window_spans(sentences: list[Span], width: int) -> list[Span]:
    """Group a fixed number of consecutive sentences, retaining inter-sentence text."""
    return [
        (sentences[index][0], sentences[min(index + width, len(sentences)) - 1][1])
        for index in range(0, len(sentences), width)
    ]


def matching_counts(
    name: str, reference: list[Span], candidates: list[Span], length: int
) -> dict[str, int]:
    metrics = measure_span_offsets(reference, candidates, char_count=length)
    return {
        f"{name}_reference_overlap": metrics["overlapping_characters"],
        **{
            f"{name}_matches_at_{threshold}": match["matched"]
            for threshold, match in metrics["matches"].items()
        },
    }


def document_state(flagged: list[Span], human_like: int) -> str:
    if flagged:
        return "flagged"
    if human_like:
        return "decided_without_flag"
    return "abstained"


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
        counts.update(matching_counts(name, reference, candidates, len(text)))

    return document_state(flagged, counts["windows_human_like"]), counts


def observe_fixed_targets(text: str, reference: list[Span], sentences: list[Span]) -> dict:
    """Change scoring context while keeping the emitted ranges and length gate fixed."""
    targets = []
    for index, (start, end) in enumerate(sentences):
        words = len(WORD_RE.findall(text[start:end]))
        if words >= MIN_WORDS_FOR_VERDICT:
            targets.append((index, words))

    scores: dict[Span, float] = {}
    baseline: list[str] = []
    results: dict[int, tuple[str, Counter]] = {}
    common = Counter(
        document_characters=len(text),
        reference_intervals=len(reference),
        reference_characters=sum(end - start for start, end in reference),
        targets_too_short=len(sentences) - len(targets),
    )
    for radius in CONTEXT_RADII:
        counts = common.copy()
        flagged = []
        current = []
        for index, words in targets:
            context = (
                sentences[max(0, index - radius)][0],
                sentences[min(index + radius, len(sentences) - 1)][1],
            )
            if context not in scores:
                scores[context] = analyze_text(
                    text[slice(*context)], include_robustness=False
                ).score
            verdict = segment_verdict(scores[context], words)
            current.append(verdict)
            counts[f"targets_{verdict}"] += 1
            start, end = sentences[index]
            if verdict != "abstain":
                counts["decided_characters"] += end - start
            if verdict == "ai_like":
                flagged.append((start, end))

        if radius == 0:
            baseline = current
        for before, after in zip(baseline, current, strict=True):
            counts[f"targets_{before}_to_{after}"] += 1
        counts.update(matching_counts("flagged", reference, flagged, len(text)))
        results[radius] = document_state(flagged, counts["targets_human_like"]), counts
    return results


def compare_windows(validation: Path, test: Path, *, fixed_targets: bool = False) -> dict:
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
        if fixed_targets:
            observations = observe_fixed_targets(text, reference, sentences)
        else:
            observations = {
                width: observe_windows(text, reference, window_spans(sentences, width))
                for width in WINDOW_WIDTHS
            }
        for size, (state, counts) in observations.items():
            counts[f"documents_{state}"] += 1
            for group in (label, f"{label}/{genre}"):
                comparisons[size][group].update(counts)
            if label == "human":
                human_topics[size][row["topic_id"]].add(state)

    output = {
        "schema": (
            "textforensics.llmtrace-fixed-target-context/v1"
            if fixed_targets
            else "textforensics.llmtrace-window-diagnostic/v1"
        ),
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
    }
    key, sizes = ("radii", CONTEXT_RADII) if fixed_targets else ("widths", WINDOW_WIDTHS)
    output[key] = {
        str(size): {
            "slices": dict(comparisons[size]),
            "human_sources": summarize_human_topics(human_topics[size]),
        }
        for size in sizes
    }
    return output


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("validation", type=Path, help="Pinned valid.jsonl")
    parser.add_argument("test", type=Path, help="Pinned test.jsonl, checked for split overlap")
    parser.add_argument(
        "--fixed-targets", action="store_true", help="Vary context around fixed sentences"
    )
    args = parser.parse_args()
    result = compare_windows(args.validation, args.test, fixed_targets=args.fixed_targets)
    print(json.dumps(result, indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
