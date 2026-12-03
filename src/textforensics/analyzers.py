from __future__ import annotations

import math

from .models import AnalyzerResult, Evidence


class _NonFiniteValueError(ValueError):
    """Raised when a feature value is NaN or infinite."""


def _require_finite(value: float, field_name: str = "value") -> float:
    """Read a finite numeric value for an analyzer calculation.

    Args:
        value: Python integer or floating-point number.
        field_name: Name to use in validation errors.

    Returns:
        The value as a float.

    Raises:
        ValueError: The value is nonfinite or has an unsupported type.
        OverflowError: An integer lies outside the float range.
    """
    if not isinstance(value, (int, float)) or isinstance(value, bool):
        raise _NonFiniteValueError(f"{field_name} must be a finite number.")
    if not math.isfinite(float(value)):
        raise _NonFiniteValueError(f"{field_name} must be a finite number.")
    return float(value)


def _clamp(value: float, lo: float = 0.0, hi: float = 1.0) -> float:
    """Limit an analyzer value to a closed interval.

    Args:
        value: Finite value to limit.
        lo: Lower bound, defaulting to zero.
        hi: Upper bound, defaulting to one and at least as large as ``lo``.

    Returns:
        The value within the interval, or the endpoint it exceeds.
    """
    return max(lo, min(hi, _require_finite(value)))


def _high_when_low(value: float, low: float, high: float) -> float:
    """Map a feature to a score that decreases across the threshold range.

    Args:
        value: Finite feature value.
        low: Lower feature threshold, where the score is one.
        high: Feature threshold greater than ``low``, where the score is zero.

    Returns:
        A linearly interpolated score in [0, 1], with endpoint values
        outside the threshold range.
    """
    value = _require_finite(value, "feature value")
    if value <= low:
        return 1.0
    if value >= high:
        return 0.0
    return 1.0 - (value - low) / (high - low)


def _high_when_high(value: float, low: float, high: float) -> float:
    """Map a feature to a score that increases across the threshold range.

    Args:
        value: Finite feature value.
        low: Lower feature threshold, where the score is zero.
        high: Feature threshold greater than ``low``, where the score is one.

    Returns:
        A linearly interpolated score in [0, 1], with endpoint values
        outside the threshold range.
    """
    value = _require_finite(value, "feature value")
    if value <= low:
        return 0.0
    if value >= high:
        return 1.0
    return (value - low) / (high - low)


def analyze_uniformity(f: dict) -> AnalyzerResult:
    """Score structural variation and repeated sentence openings.

    Args:
        f: Extracted features containing sentence and paragraph length variation,
            repeated sentence start ratio, and sentence count.

    Returns:
        The structural uniformity score, sentence-count weight, and observations.
    """
    sent = _high_when_low(float(f["sentence_length_cv"]), 0.22, 0.65)
    para = _high_when_low(float(f["paragraph_length_cv"]), 0.18, 0.80)
    starts = _high_when_high(float(f["repeated_sentence_start_ratio"]), 0.05, 0.30)
    score = 0.52 * sent + 0.25 * para + 0.23 * starts
    reliability = _clamp(float(f["sentence_count"]) / 12.0)
    return AnalyzerResult(
        name="structural_uniformity",
        score=_clamp(score),
        reliability=reliability,
        evidence=[
            Evidence(
                "sentence_length_cv",
                f["sentence_length_cv"],
                0.52 * sent,
                "Very uniform sentence lengths can be a weak machine-like signal.",
            ),
            Evidence(
                "paragraph_length_cv",
                f["paragraph_length_cv"],
                0.25 * para,
                "Uniform paragraph sizes can indicate templated prose.",
            ),
            Evidence(
                "repeated_sentence_start_ratio",
                f["repeated_sentence_start_ratio"],
                0.23 * starts,
                "Repeated sentence openings can indicate formulaic structure.",
            ),
        ],
    )


def analyze_formulaic_language(f: dict) -> AnalyzerResult:
    """Score recurring phrases and repeated three-word sequences.

    Args:
        f: Extracted features containing transition density, stock-phrase
            density, repeated trigram ratio, and word count.

    Returns:
        The formulaic-language score, word-count weight, and observations.
    """
    transitions = _high_when_high(float(f["transition_density"]), 0.25, 2.0)
    cliches = _high_when_high(float(f["cliche_density"]), 0.10, 1.20)
    repetition = _high_when_high(float(f["repeated_trigram_ratio"]), 0.01, 0.10)
    score = 0.35 * transitions + 0.40 * cliches + 0.25 * repetition
    reliability = _clamp(float(f["word_count"]) / 180.0)
    return AnalyzerResult(
        name="formulaic_language",
        score=_clamp(score),
        reliability=reliability,
        evidence=[
            Evidence(
                "transition_density",
                f["transition_density"],
                0.35 * transitions,
                "Dense explicit transitions can make prose read formulaically.",
            ),
            Evidence(
                "cliche_density",
                f["cliche_density"],
                0.40 * cliches,
                "Common AI-associated stock phrases are present.",
            ),
            Evidence(
                "repeated_trigram_ratio",
                f["repeated_trigram_ratio"],
                0.25 * repetition,
                "Repeated three-word sequences can indicate templated phrasing.",
            ),
        ],
    )


def analyze_lexical_profile(f: dict) -> AnalyzerResult:
    """Score vocabulary diversity and punctuation variety.

    Args:
        f: Extracted features containing type-token ratio, hapax ratio,
            punctuation variety, and word count.

    Returns:
        The lexical-profile score and observations, with the weight capped at 0.75.
    """
    # This is deliberately conservative: lexical diversity is heavily domain dependent.
    low_ttr = _high_when_low(float(f["type_token_ratio"]), 0.34, 0.58)
    low_hapax = _high_when_low(float(f["hapax_ratio"]), 0.42, 0.72)
    low_punct = _high_when_low(float(f["punctuation_variety"]), 2.0, 6.0)
    score = 0.40 * low_ttr + 0.30 * low_hapax + 0.30 * low_punct
    reliability = _clamp(float(f["word_count"]) / 300.0) * 0.75
    return AnalyzerResult(
        name="lexical_profile",
        score=_clamp(score),
        reliability=reliability,
        evidence=[
            Evidence(
                "type_token_ratio",
                f["type_token_ratio"],
                0.40 * low_ttr,
                "Lower lexical variety can be a weak signal, but depends strongly on genre.",
            ),
            Evidence(
                "hapax_ratio",
                f["hapax_ratio"],
                0.30 * low_hapax,
                "A low share of one-off words can indicate repetitive vocabulary.",
            ),
            Evidence(
                "punctuation_variety",
                f["punctuation_variety"],
                0.30 * low_punct,
                "Low punctuation variety can accompany syntactically uniform prose.",
            ),
        ],
    )


def run_builtin_analyzers(features: dict) -> list[AnalyzerResult]:
    """Run the engine's analyzer set in its fixed order.

    Args:
        features: Numeric feature mapping returned by the built-in extractor.

    Returns:
        Structural uniformity, formulaic language, and lexical profile results
        in that order.

    Raises:
        KeyError: The feature mapping lacks a required measurement.
        ValueError: A required measurement is nonfinite or cannot be parsed as a number.
        TypeError: A required measurement has an unsupported type.
        OverflowError: A required integer measurement lies outside the float range.
    """
    return [
        analyze_uniformity(features),
        analyze_formulaic_language(features),
        analyze_lexical_profile(features),
    ]
