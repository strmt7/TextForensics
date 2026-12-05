"""Evaluate disjoint code-point ranges at fixed intersection-over-union thresholds."""

from __future__ import annotations

from collections.abc import Iterator, Sequence
from fractions import Fraction

Span = tuple[int, int]
DEFAULT_IOU_THRESHOLDS = (Fraction(1, 2), Fraction(3, 4), Fraction(9, 10))


def _overlaps(
    reference: Sequence[Span], predicted: Sequence[Span]
) -> Iterator[tuple[int, int, int]]:
    i = j = 0
    while i < len(reference) and j < len(predicted):
        a, b = reference[i]
        c, d = predicted[j]
        overlap = min(b, d) - max(a, c)
        if overlap > 0:
            yield i, j, overlap
        if b <= d:
            i += 1
        else:
            j += 1


def intersect_length(reference: Sequence[Span], predicted: Sequence[Span]) -> int:
    """Count code points common to two sets of ranges.

    Args:
        reference: Sorted, disjoint half-open ranges in the source text.
        predicted: Sorted, disjoint half-open ranges in the same text.

    Returns:
        Number of shared code points across the two sets.

    Raises:
        ValueError: Either range sequence is malformed, unsorted, or overlapping.
    """
    _validate_ranges(reference, "reference")
    _validate_ranges(predicted, "predicted")
    return sum(overlap for _, _, overlap in _overlaps(reference, predicted))


def span_overlap_lengths(reference: Sequence[Span], targets: Sequence[Span]) -> list[int]:
    """Count code points shared with the reference for each target.

    Args:
        reference: Sorted, disjoint half-open ranges in the source text.
        targets: Sorted, disjoint half-open ranges in the same text.

    Returns:
        Overlap lengths in target order, including zeros for disjoint targets.

    Raises:
        ValueError: Either range sequence is malformed, unsorted, or overlapping.
    """
    _validate_ranges(reference, "reference")
    _validate_ranges(targets, "targets")
    lengths = [0] * len(targets)
    for _, index, overlap in _overlaps(reference, targets):
        lengths[index] += overlap
    return lengths


def _validate_ranges(ranges: Sequence[Span], name: str, *, char_count: int | None = None) -> None:
    """Check disjoint source ranges and the optional source length.

    Args:
        ranges: Ordered sequence of half-open integer code-point ranges.
        name: Field name used in validation errors.
        char_count: Optional inclusive upper bound for range endpoints.

    Raises:
        ValueError: The collection or any range is invalid.
    """
    if not isinstance(ranges, Sequence) or isinstance(ranges, (str, bytes, bytearray)):
        raise ValueError(f"{name} must be a sequence of source ranges.")
    previous_end = 0
    for index, span in enumerate(ranges):
        if (
            not isinstance(span, (list, tuple))
            or len(span) != 2
            or any(type(value) is not int for value in span)
            or not previous_end <= span[0] < span[1]
            or (char_count is not None and span[1] > char_count)
        ):
            raise ValueError(f"{name}[{index}] must be an ordered, disjoint source range.")
        previous_end = span[1]


def measure_span_offsets(
    reference: Sequence[Span],
    predicted: Sequence[Span],
    *,
    char_count: int,
    iou_thresholds: Sequence[Fraction] = DEFAULT_IOU_THRESHOLDS,
) -> dict:
    """Measure overlap and maximum-cardinality interval matches at declared IoUs.

    Args:
        reference: Sorted, disjoint half-open ranges in the source text.
        predicted: Sorted, disjoint half-open ranges in the same text.
        char_count: Length of the shared source representation in code points.
        iou_thresholds: Ordered sequence of distinct fractions in ``(0, 1]``. The defaults
            are one half, three quarters, and nine tenths. Equality qualifies.

    Returns:
        Total and overlapping code point counts, interval counts, and
        per-threshold matches, unmatched counts, and absolute boundary
        error sums. The matched count is the denominator for mean errors.

    Raises:
        ValueError: The length, ranges, or threshold list is invalid.

    The overlap traversal orders candidates by both interval indices.
    Taking the earliest compatible edge gives a maximum-cardinality
    matching. Threshold comparisons use exact arithmetic.
    """
    if type(char_count) is not int or char_count < 0:
        raise ValueError("char_count must be a non-negative integer.")
    if not isinstance(iou_thresholds, Sequence) or isinstance(
        iou_thresholds, (str, bytes, bytearray)
    ):
        raise ValueError("Give distinct Fraction thresholds in (0, 1].")
    thresholds = tuple(iou_thresholds)
    if (
        not thresholds
        or any(not isinstance(value, Fraction) or not 0 < value <= 1 for value in thresholds)
        or len(set(thresholds)) != len(thresholds)
    ):
        raise ValueError("Give distinct Fraction thresholds in (0, 1].")
    _validate_ranges(reference, "reference", char_count=char_count)
    _validate_ranges(predicted, "predicted", char_count=char_count)
    last = {threshold: (-1, -1) for threshold in thresholds}
    matches = {
        threshold: dict(matched=0, start_error_sum=0, end_error_sum=0) for threshold in thresholds
    }
    shared = 0
    for i, j, overlap in _overlaps(reference, predicted):
        shared += overlap
        a, b = reference[i]
        c, d = predicted[j]
        union = b - a + d - c - overlap
        for threshold, counts in matches.items():
            prior_i, prior_j = last[threshold]
            if (
                i > prior_i
                and j > prior_j
                and overlap * threshold.denominator >= union * threshold.numerator
            ):
                counts["matched"] += 1
                counts["start_error_sum"] += abs(a - c)
                counts["end_error_sum"] += abs(b - d)
                last[threshold] = i, j

    return {
        "reference_characters": sum(end - start for start, end in reference),
        "predicted_characters": sum(end - start for start, end in predicted),
        "overlapping_characters": shared,
        "reference_intervals": len(reference),
        "predicted_intervals": len(predicted),
        "matches": {
            str(threshold): {
                **counts,
                "false_positive_intervals": len(predicted) - counts["matched"],
                "false_negative_intervals": len(reference) - counts["matched"],
            }
            for threshold, counts in matches.items()
        },
    }
