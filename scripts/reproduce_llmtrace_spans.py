"""Measure the mixed-origin report against pinned LLMTrace character intervals."""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import unicodedata
from bisect import bisect_left
from collections import Counter, defaultdict
from collections.abc import Iterator
from pathlib import Path

from textforensics.config import Settings
from textforensics.detectors import BuiltinHeuristicDetector
from textforensics.mixed_origin import (
    AI_THRESHOLD,
    HUMAN_THRESHOLD,
    MIN_WORDS_FOR_VERDICT,
    build_mixed_origin_report,
    split_sentences_with_offsets,
)

REVISION = "332053804f8798177ff2ecb1148e1839ed429ba3"
VALIDATION_SHA256 = "478c91dc43e07024388853e87cddac4e1cf347e3d93f4ade00f3b48c69d66910"
TEST_SHA256 = "0b879a39d7a1c1147636f87e8f6a626a46c8e5cdf83a85d0c00a636c1c08e97e"
MAX_INPUT_BYTES = Settings().max_input_bytes
_AFTER_SENTENCE_MARK = re.compile(r"(?<=[.!?])\s++")
_OPENERS = frozenset("\"'“‘(")

Span = tuple[int, int]


def read_split(path: Path, expected_digest: str) -> Iterator[dict]:
    """Verify the bytes from the same pass that supplies the rows."""
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for line_number, raw in enumerate(stream, 1):
            digest.update(raw)
            row = json.loads(raw)
            if (
                not isinstance(row, dict)
                or row.get("lang") not in ("eng", "ru")
                or row.get("label") not in ("human", "ai", "mixed")
                or not isinstance(row.get("text"), str)
                or not isinstance(row.get("topic_id"), str)
                or not row["topic_id"].strip()
            ):
                raise ValueError(f"Invalid corpus row at {path.name}:{line_number}.")
            yield row
    if digest.hexdigest() != expected_digest:
        raise ValueError(f"{path.name} differs from the pinned release.")


def reference_spans(row: dict) -> list[Span] | None:
    """Return valid disjoint half-open spans, or exclude the entire row."""
    offsets = row.get("ai_char_intervals")
    length = len(row["text"])
    if not isinstance(offsets, list):
        return None
    if (
        (row["label"] == "human" and offsets)
        or (row["label"] == "ai" and offsets != [[0, length]])
        or (row["label"] == "mixed" and not offsets)
    ):
        return None
    end = 0
    spans = []
    for pair in offsets:
        if (
            not isinstance(pair, list)
            or len(pair) != 2
            or any(type(value) is not int for value in pair)
            or not end <= pair[0] < pair[1] <= length
        ):
            return None
        start, end = pair
        spans.append((start, end))
    return spans


def audit_split(path: Path, expected_digest: str) -> tuple[set[str], set[bytes]]:
    topics = set()
    texts = set()
    for row in read_split(path, expected_digest):
        topics.add(row["topic_id"])
        normalized = " ".join(unicodedata.normalize("NFKC", row["text"]).split()).casefold()
        texts.add(hashlib.sha256(normalized.encode()).digest())
    return topics, texts


def intersect_length(left: list[Span], right: list[Span]) -> int:
    """Count shared code points in two ordered sets of disjoint ranges."""
    i = j = total = 0
    while i < len(left) and j < len(right):
        a, b = left[i]
        c, d = right[j]
        total += max(0, min(b, d) - max(a, c))
        if b <= d:
            i += 1
        else:
            j += 1
    return total


def boundary_distance(edges: list[int], point: int) -> int:
    index = bisect_left(edges, point)
    nearest = edges[max(0, index - 1) : index + 1]
    return min(abs(edge - point) for edge in nearest)


def unicode_partition(text: str) -> list[Span]:
    """Use Unicode uppercase letters and decimal digits after punctuation."""
    end = len(text.rstrip())
    if not end:
        return []
    start = len(text) - len(text.lstrip())
    ranges = []
    for separator in _AFTER_SENTENCE_MARK.finditer(text, start, end):
        following = text[separator.end()]
        if following.isupper() or following.isdecimal() or following in _OPENERS:
            ranges.append((start, separator.start()))
            start = separator.end()
    ranges.append((start, end))
    return ranges


def count_boundaries(partition: list[Span], spans: list[Span], counts: Counter) -> None:
    for position, field in ((0, "start"), (1, "end")):
        edges = [span[position] for span in partition]
        for span in spans:
            distance = boundary_distance(edges, span[position])
            counts[f"reference_{field}s"] += 1
            counts[f"aligned_{field}s"] += distance == 0
            counts[f"{field}_distance_sum"] += distance


def observe(row: dict, counts: Counter) -> None:
    counts["rows"] += 1
    spans = reference_spans(row)
    if spans is None:
        counts["invalid_annotations"] += 1
        return
    text = row["text"]
    if not text.strip() or len(text.encode()) > MAX_INPUT_BYTES:
        counts["outside_input_limits"] += 1
        return
    counts["boundary_documents"] += 1
    segments = split_sentences_with_offsets(text)
    partition = [(start, end) for _, start, end in segments]
    counts["sentences"] += len(partition)
    if row["label"] == "mixed":
        count_boundaries(partition, spans, counts)
    if row["lang"] != "eng":
        return
    report = build_mixed_origin_report(text, language="en", domain=row.get("data_type"))
    report_spans = [tuple(segment["span"]) for segment in report["segments"]]
    if report_spans != partition:
        raise ValueError("Report and boundary audit used different sentence offsets.")
    ai_spans = []
    counts["scored_documents"] += 1
    counts["reference_characters"] += sum(end - start for start, end in spans)
    counts["document_characters"] += len(text)
    for segment, (start, end) in zip(report["segments"], report_spans, strict=True):
        counts[segment["evidence"] + "_sentences"] += 1
        if segment["evidence"] != "insufficient":
            counts["decided_characters"] += end - start
        if segment["evidence"] == "ai-consistent":
            ai_spans.append((start, end))
    counts["documents_with_ai_indications"] += bool(ai_spans)
    counts["predicted_characters"] += sum(end - start for start, end in ai_spans)
    counts["overlapping_characters"] += intersect_length(spans, ai_spans)


def compare_boundaries(path: Path, expected_digest: str) -> dict:
    """Compare only boundary alignment on annotated mixed-origin texts."""
    summary: dict[str, dict[str, Counter]] = defaultdict(
        lambda: {"current": Counter(), "unicode_candidate": Counter()}
    )
    for row in read_split(path, expected_digest):
        if row["label"] != "mixed":
            continue
        spans = reference_spans(row)
        text = row["text"]
        if spans is None or not text.strip() or len(text.encode()) > MAX_INPUT_BYTES:
            continue
        current = [(start, end) for _, start, end in split_sentences_with_offsets(text)]
        candidate = unicode_partition(text)
        for method, partition in (("current", current), ("unicode_candidate", candidate)):
            counts = summary[row["lang"]][method]
            counts["documents"] += 1
            counts["sentences"] += len(partition)
            count_boundaries(partition, spans, counts)
    return dict(summary)


def measure(validation: Path, test: Path) -> dict:
    validation_topics, validation_texts = audit_split(validation, VALIDATION_SHA256)
    test_topics, test_texts = audit_split(test, TEST_SHA256)
    if validation_topics & test_topics or validation_texts & test_texts:
        raise ValueError("Validation and test share a topic or normalized text.")
    slices: dict[str, Counter] = defaultdict(Counter)
    domains: dict[str, Counter] = defaultdict(Counter)
    topics: dict[str, set[str]] = defaultdict(set)
    for row in read_split(test, TEST_SHA256):
        group = f"{row['lang']}/{row['label']}"
        domain = f"{group}/{row.get('data_type') or 'unknown'}"
        counts = Counter()
        observe(row, counts)
        slices[group].update(counts)
        domains[domain].update(counts)
        if counts["boundary_documents"]:
            topics[group].add(row["topic_id"])
            topics[domain].add(row["topic_id"])
    return {
        "schema": "textforensics.llmtrace-span-diagnostic/v1",
        "dataset_revision": REVISION,
        "validation_sha256": VALIDATION_SHA256,
        "test_sha256": TEST_SHA256,
        "validation_topics": len(validation_topics),
        "test_topics": len(test_topics),
        "detector_id": BuiltinHeuristicDetector.detector_id,
        "detector_version": BuiltinHeuristicDetector.detector_version,
        "scored_language": "eng",
        "max_input_bytes": MAX_INPUT_BYTES,
        "min_words_for_verdict": MIN_WORDS_FOR_VERDICT,
        "ai_threshold": AI_THRESHOLD,
        "human_threshold": HUMAN_THRESHOLD,
        "offset_unit": "unicode_code_point",
        "slices": {
            name: {**counts, "topics": len(topics[name])} for name, counts in slices.items()
        },
        "domains": {
            name: {**counts, "topics": len(topics[name])} for name, counts in domains.items()
        },
        "boundary_comparison": {
            "validation": compare_boundaries(validation, VALIDATION_SHA256),
            "test": compare_boundaries(test, TEST_SHA256),
        },
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("validation", type=Path, help="Pinned valid.jsonl")
    parser.add_argument("test", type=Path, help="Pinned test.jsonl")
    args = parser.parse_args()
    print(json.dumps(measure(args.validation, args.test), indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
