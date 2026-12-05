from __future__ import annotations

import difflib
import html
import math
import statistics
from collections import Counter
from dataclasses import asdict, dataclass
from typing import Any

from .engine import analyze_text
from .features import SENTENCE_RE, extract_features
from .probe_metrics import require_finite_number, require_integer


@dataclass(slots=True)
class SegmentResult:
    """Built-in diagnostic for one group of consecutive sentences."""

    index: int
    text: str
    word_count: int
    score: float
    confidence: float
    verdict: str

    def to_dict(self) -> dict:
        """Serialize the segment for a local report.

        Returns:
            The segment fields with a diagnostic reliability alias for
            the historical confidence field.
        """
        data = asdict(self)
        data["diagnostic_reliability"] = self.confidence
        return data


def _validate_segment_size(size: int) -> None:
    """Require a positive integer count, without accepting Boolean values."""
    try:
        require_integer(size, "sentences_per_segment", minimum=1)
    except ValueError as exc:
        raise ValueError("sentences_per_segment must be a positive integer.") from exc


def localize_text(
    text: str,
    *,
    sentences_per_segment: int = 4,
) -> list[SegmentResult]:
    """Run the built-in diagnostic on consecutive sentence groups.

    Args:
        text: Nonempty source text.
        sentences_per_segment: Positive integer number of sentences per group.
            The final segment may have fewer sentences.

    Returns:
        Segment diagnostics in source order. The returned text joins
        each group's trimmed sentences with single spaces.

    Raises:
        ValueError: The text is empty or the group size is not a positive integer.
    """
    _validate_segment_size(sentences_per_segment)
    if not isinstance(text, str) or not text.strip():
        raise ValueError("Text must not be empty.")

    sentences = [
        sentence.strip() for sentence in SENTENCE_RE.split(text.strip()) if sentence.strip()
    ]
    if not sentences:
        return []

    segments: list[SegmentResult] = []
    for index, start in enumerate(range(0, len(sentences), sentences_per_segment)):
        chunk = " ".join(sentences[start : start + sentences_per_segment])
        analysis = analyze_text(chunk, include_robustness=False)
        segments.append(
            SegmentResult(
                index=index,
                text=chunk,
                word_count=analysis.word_count,
                score=analysis.score,
                confidence=analysis.diagnostic_reliability,
                verdict=analysis.verdict,
            )
        )
    return segments


# ---------------------------------------------------------------------------
# Visual diff
# ---------------------------------------------------------------------------


def visual_diff(
    text1: str,
    text2: str,
    *,
    style: str = "side_by_side",
) -> str:
    """Generate a diff between two texts in the requested style.

    Args:
        text1: Original text.
        text2: Revised text.
        style: ``side_by_side`` for aligned text columns, ``unified``
            for unified diff text, or ``inline`` for an HTML fragment.

    Returns:
        The formatted comparison. Inline comparisons wrap inserted and
        deleted text in ``<ins>`` and ``<del>`` elements.

    Raises:
        ValueError: The requested style is unsupported.
    """
    if style not in ("side_by_side", "unified", "inline"):
        raise ValueError(
            f"Unknown diff style {style!r}. Expected one of: side_by_side, unified, inline."
        )
    if style == "inline":
        return _diff_inline(text1, text2)

    lines1 = text1.splitlines(keepends=False)
    lines2 = text2.splitlines(keepends=False)

    if style == "unified":
        return _diff_unified(lines1, lines2)
    return _diff_side_by_side(lines1, lines2)


def _diff_unified(lines1: list[str], lines2: list[str]) -> str:
    """Return a unified diff string."""
    if lines1 == lines2:
        return ""
    diff = difflib.unified_diff(lines1, lines2, fromfile="text1", tofile="text2", lineterm="")
    return "\n".join(diff)


def _line_opcodes(lines1: list[str], lines2: list[str]) -> list[tuple[str, int, int, int, int]]:
    if lines1 == lines2:
        count = len(lines1)
        return [("equal", 0, count, 0, count)]
    return difflib.SequenceMatcher(None, lines1, lines2, autojunk=False).get_opcodes()


def _diff_side_by_side(lines1: list[str], lines2: list[str]) -> str:
    """Return a side-by-side diff string with alignment markers."""
    blocks = _line_opcodes(lines1, lines2)

    rows: list[str] = []
    header = f"{'Line':>6}  {'Original':<40}  |  {'Modified':<40}"
    rows.append(header)
    rows.append("-" * len(header))

    for tag, i1, i2, j1, j2 in blocks:
        left_lines = lines1[i1:i2]
        right_lines = lines2[j1:j2]

        if tag == "equal":
            for k, (l_line, r_line) in enumerate(zip(left_lines, right_lines, strict=False)):
                left_display = _truncate(l_line, 40)
                right_display = _truncate(r_line, 40)
                rows.append(f"{i1 + k + 1:>6}  {left_display:<40}  |  {right_display:<40}")
        else:
            # Align changed/inserted/deleted lines
            for k, l_line in enumerate(left_lines):
                left_display = _truncate(l_line, 40)
                right_idx = j1 + k if j1 + k < j2 else None
                if right_idx is not None:
                    right_display = _truncate(lines2[right_idx], 40)
                    rows.append(f"{i1 + k + 1:>6}  -{left_display:<39}  |  +{right_display:<39}")
                else:
                    rows.append(f"{i1 + k + 1:>6}  -{left_display:<39}  |  ")
            for k in range(len(left_lines), len(right_lines)):
                rows.append(f"{'':>6}  {'':<40}  |  +{_truncate(right_lines[k], 40):<39}")

    return "\n".join(rows)


def _diff_inline(text1: str, text2: str) -> str:
    """Return HTML with <del> and <ins> tags around changed spans."""
    if text1 == text2:
        return html.escape(text1)
    matcher = difflib.SequenceMatcher(None, text1, text2, autojunk=False)
    parts: list[str] = []
    for tag, i1, i2, j1, j2 in matcher.get_opcodes():
        if tag == "equal":
            parts.append(html.escape(text1[i1:i2]))
        elif tag == "replace":
            parts.append(
                f"<del>{html.escape(text1[i1:i2])}</del><ins>{html.escape(text2[j1:j2])}</ins>"
            )
        elif tag == "delete":
            parts.append(f"<del>{html.escape(text1[i1:i2])}</del>")
        elif tag == "insert":
            parts.append(f"<ins>{html.escape(text2[j1:j2])}</ins>")
    return "".join(parts)


def _truncate(s: str, maxlen: int) -> str:
    if len(s) <= maxlen:
        return s
    return s[: maxlen - 1] + "…"


# ---------------------------------------------------------------------------
# Anomaly detection
# ---------------------------------------------------------------------------


_ANOMALY_FEATURES = {
    "word_entropy": "word_entropy",
    "burstiness": "sentence_length_cv",
    "type_token_ratio": "type_token_ratio",
}


def assess_segment_anomalies(
    text: str,
    *,
    threshold: float = 2.0,
    sentences_per_segment: int | None = None,
) -> dict[str, Any]:
    """Describe feature deviations relative to the segments of this document.

    Args:
        text: Nonempty source text.
        threshold: Inclusive cutoff for the unrounded absolute population
            z-score. Must be a finite, non-Boolean number at least zero.
        sentences_per_segment: Positive integer group size. By default, use the
            whole text for fewer than eight sentences and a quarter of
            the sentence count, rounded down, otherwise.

    Returns:
        The v1 assessment with the reference scope, feature statistics,
        feasibility status, and flagged segments. A constant feature
        contributes zero.

    Raises:
        ValueError: The text, cutoff, or explicit group size is invalid.
    """
    if not isinstance(text, str) or not text.strip():
        raise ValueError("Text must not be empty.")
    try:
        require_finite_number(threshold, "threshold")
    except OverflowError as exc:
        raise ValueError("threshold must be non-negative and finite.") from exc
    if threshold < 0:
        raise ValueError("threshold must be non-negative and finite.")
    sentences = [s.strip() for s in SENTENCE_RE.split(text.strip()) if s.strip()]
    if sentences_per_segment is None:
        sentences_per_segment = len(sentences) // 4 if len(sentences) >= 8 else len(sentences)
    else:
        _validate_segment_size(sentences_per_segment)

    segments = []
    for start in range(0, len(sentences), sentences_per_segment):
        chunk = " ".join(sentences[start : start + sentences_per_segment])
        features = extract_features(chunk)
        values = {name: features[key] for name, key in _ANOMALY_FEATURES.items()}
        segments.append((chunk, features["word_count"], values))

    # For k observations standardized against themselves, |z| <= sqrt(k - 1).
    bound = math.sqrt(len(segments) - 1)
    reference = {}
    deviations = {}
    for name in _ANOMALY_FEATURES:
        samples = [values[name] for _, _, values in segments]
        counts = Counter(samples)
        mean = statistics.mean(samples)
        sd = statistics.pstdev(samples)
        reference[name] = {"mean": mean, "population_stddev": sd}
        if len(counts) == 2:
            # With two distinct values, |z| depends only on their frequencies.
            # This also preserves equality at the inclusive cutoff for a single outlier.
            deviations[name] = {
                value: math.sqrt((len(samples) - count) / count) for value, count in counts.items()
            }
        else:
            deviations[name] = {
                value: min(bound, abs(value - mean) / sd) if sd else 0.0 for value in counts
            }

    if len(segments) == 1:
        status = "insufficient_segments"
    elif all(stats["population_stddev"] == 0 for stats in reference.values()):
        status = "constant_features"
    elif threshold > bound:
        status = "threshold_unreachable"
    else:
        status = "assessed"

    flagged = []
    for index, (chunk, word_count, values) in enumerate(segments):
        scores = {name: deviations[name][value] for name, value in values.items()}
        maximum = max(scores.values())
        if maximum >= threshold:
            flagged.append(
                {
                    "segment_index": index,
                    "text": chunk,
                    "word_count": word_count,
                    "features": {name: round(value, 4) for name, value in values.items()},
                    "z_scores": {name: round(value, 4) for name, value in scores.items()},
                    "max_z_score": round(maximum, 4),
                    "is_anomalous": True,
                }
            )

    return {
        "schema": "textforensics.segment-anomaly-assessment/v1",
        "threshold": threshold,
        "reference": {
            "scope": "within_document",
            "status": status,
            "sentence_count": len(sentences),
            "segment_count": len(segments),
            "sentences_per_segment": sentences_per_segment,
            "max_possible_abs_z": bound,
            "features": reference,
        },
        "flagged_segments": flagged,
    }


def detect_anomalous_segments(
    text: str,
    *,
    threshold: float = 2.0,
    sentences_per_segment: int | None = None,
) -> list[dict[str, Any]]:
    """Read the flagged segments of a within-document assessment.

    Args:
        text: Nonempty source text.
        threshold: Inclusive cutoff for the absolute population z-score.
            Must be a finite, non-Boolean number at least zero.
        sentences_per_segment: Positive integer group size. Omit it for the
            automatic partition in ``assess_segment_anomalies``.

    Returns:
        Segment diagnostics at or above the cutoff, in source order.

    Raises:
        ValueError: The text, cutoff, or explicit group size is invalid.
    """
    return assess_segment_anomalies(
        text, threshold=threshold, sentences_per_segment=sentences_per_segment
    )["flagged_segments"]


# ---------------------------------------------------------------------------
# Serialization helpers
# ---------------------------------------------------------------------------


def segment_to_dict(segment: SegmentResult) -> dict[str, Any]:
    """Serialize a segment diagnostic.

    Args:
        segment: Result produced by the built-in segment diagnostic.

    Returns:
        A dictionary ready to serialize as JSON.
    """
    return segment.to_dict()
