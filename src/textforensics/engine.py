from __future__ import annotations

import math
import statistics
from dataclasses import asdict, dataclass
from difflib import SequenceMatcher

from .analyzers import run_builtin_analyzers
from .emergency_stop import assert_not_stopped
from .features import WORD_RE, benign_variants, extract_features
from .models import AnalysisResult, AnalyzerResult


def _weighted_score(results: list[AnalyzerResult]) -> float:
    """Combine analyzer scores with a reliability floor on each weight.

    Args:
        results: Nonempty list of built-in analyzer results.

    Returns:
        Weighted mean of the native scores using a minimum weight of 0.05.
    """
    weights = [max(0.05, result.reliability) for result in results]
    return sum(
        result.score * weight for result, weight in zip(results, weights, strict=False)
    ) / sum(weights)


def _disagreement(results: list[AnalyzerResult]) -> float:
    """Summarize dispersion across the built-in analyzer scores.

    Args:
        results: Analyzer results for one text.

    Returns:
        Twice the population standard deviation, capped at one. With fewer
        than two results, return zero.
    """
    if len(results) < 2:
        return 0.0
    return min(
        1.0,
        statistics.pstdev(result.score for result in results) * 2.0,
    )


def _base_score(
    text: str,
) -> tuple[float, list[AnalyzerResult], dict]:
    """Score text once with the built-in feature rules and analyzers.

    Args:
        text: Text representation to analyze.

    Returns:
        The weighted native score, individual analyzer results, and features.
    """
    features = extract_features(text)
    results = run_builtin_analyzers(features)
    return _weighted_score(results), results, features


def _verdict(score: float, diagnostic_reliability: float) -> str:
    """Interpret a native score under the built-in reliability threshold.

    Args:
        score: Aggregate native pattern score.
        diagnostic_reliability: Uncalibrated reliability for this input.

    Returns:
        ``insufficient_evidence``, ``machine_like_patterns``,
        ``human_like_patterns``, or ``indeterminate``.

    Raises:
        ValueError: Either number is nonfinite.
    """
    if not math.isfinite(float(score)):
        raise ValueError("score must be finite.")
    if not math.isfinite(float(diagnostic_reliability)):
        raise ValueError("diagnostic_reliability must be finite.")
    if diagnostic_reliability < 0.28:
        return "insufficient_evidence"
    if score >= 0.68:
        return "machine_like_patterns"
    if score <= 0.32:
        return "human_like_patterns"
    return "indeterminate"


def analyze_text(
    text: str,
    *,
    include_robustness: bool = True,
) -> AnalysisResult:
    """Analyze the pattern signals used by the built-in text engine.

    Args:
        text: Non-empty text to analyze.
        include_robustness: Measure stability across benign formatting
            variants. Disable this to skip those measurements.

    Returns:
        An analysis result with the aggregate score, individual signals,
        verdict, diagnostic reliability, and warnings. Scores describe the
        built-in heuristic scale.

    Raises:
        ValueError: The text is empty or is outside the expected input type.
    """
    # Emergency stop gate: checked at dispatch entry before any analysis.
    assert_not_stopped()
    if not isinstance(text, str) or not text.strip():
        raise ValueError("Text must not be empty.")

    return _analyze_text_internal(
        text,
        include_robustness=include_robustness,
    )


def _analyze_text_internal(
    text: str,
    *,
    include_robustness: bool = True,
) -> AnalysisResult:
    """Produce engine diagnostics after validation at the analysis entry point.

    Args:
        text: Validated text to analyze.
        include_robustness: Whether to score distinct formatting variants.

    Returns:
        Aggregate and individual scores, feature values, reliability, stability,
        and warnings. When skipped, the robustness field uses its default of 1.0.
    """
    score, results, features = _base_score(text)
    disagreement = _disagreement(results)

    stability = 1.0
    if include_robustness:
        variant_scores = []
        # Identical formatting variants have the same deterministic score.
        for variant in dict.fromkeys(benign_variants(text).values()):
            variant_score = score
            if variant != text:
                variant_score, _, _ = _base_score(variant)
            variant_scores.append(variant_score)
        if variant_scores:
            stability = max(
                0.0,
                1.0 - (max(variant_scores) - min(variant_scores)),
            )

    length_reliability = min(1.0, features["word_count"] / 250.0)
    diagnostic_reliability = (
        length_reliability * (0.65 + 0.35 * (1.0 - disagreement)) * (0.7 + 0.3 * stability)
    )
    diagnostic_reliability = max(
        0.0,
        min(1.0, diagnostic_reliability),
    )

    warnings: list[str] = []
    if features["word_count"] < 80:
        warnings.append(
            "Short text: detector-style signals are especially unreliable "
            "below the built-in baseline's 80-word minimum."
        )
    if disagreement > 0.45:
        warnings.append("High analyzer disagreement: treat the aggregate score as weak evidence.")
    if stability < 0.85:
        warnings.append("The baseline score is sensitive to harmless formatting normalization.")
    warnings.extend(
        [
            (
                "Diagnostic reliability is an uncalibrated alpha heuristic, "
                "not an authorship probability or validated confidence."
            ),
            (
                "This is a text-pattern assessment, not proof of authorship. "
                "False positives and false negatives are expected."
            ),
        ]
    )

    verdict = _verdict(score, diagnostic_reliability)

    return AnalysisResult(
        score=round(score, 4),
        verdict=verdict,
        confidence=round(diagnostic_reliability, 4),
        disagreement=round(disagreement, 4),
        robustness_stability=round(stability, 4),
        word_count=features["word_count"],
        analyzers=results,
        features=features,
        warnings=warnings,
    )


# ---------------------------------------------------------------------------
# Before/after text comparison (merged from compare.py, Phase 2 wave e)
# ---------------------------------------------------------------------------
# NOTE (unchanged behaviour): a "replace" opcode counts words as both
# added and removed, so words_added_estimate + words_removed_estimate
# double-counts replaced words by design (see analysis §5.3).


@dataclass(slots=True)
class ComparisonResult:
    """Hold the built-in analysis and token comparison for two revisions.

    Attributes:
        similarity: Case-sensitive token sequence similarity in [0, 1].
        before_score: Native score of the original text.
        after_score: Native score of the revised text.
        score_delta: Revised score minus original score.
        before_verdict: Engine verdict for the original text.
        after_verdict: Engine verdict for the revised text.
        words_added_estimate: Inserted tokens and the added side of replacements.
        words_removed_estimate: Deleted tokens and the removed side of replacements.
    """

    similarity: float
    before_score: float
    after_score: float
    score_delta: float
    before_verdict: str
    after_verdict: str
    words_added_estimate: int
    words_removed_estimate: int

    def to_dict(self) -> dict:
        """Serialize the comparison of two text revisions.

        Returns:
            A copy of the scores, verdicts, token changes, and similarity.
        """
        return asdict(self)


def compare_texts(before: str, after: str) -> ComparisonResult:
    """Compare the pattern scores and word-level changes of two texts.

    Args:
        before: Non-empty original text.
        after: Non-empty revised text.

    Returns:
        Both scores and verdicts, after minus before score, and token-based
        similarity. A replacement contributes to both token change counts.

    Raises:
        ValueError: Either text is empty.
    """
    before_words = WORD_RE.findall(before)
    after_words = WORD_RE.findall(after)
    similarity = 1.0
    added = 0
    removed = 0
    if before_words != after_words:
        matcher = SequenceMatcher(a=before_words, b=after_words, autojunk=False)
        for tag, i1, i2, j1, j2 in matcher.get_opcodes():
            if tag in {"insert", "replace"}:
                added += j2 - j1
            if tag in {"delete", "replace"}:
                removed += i2 - i1
        similarity = round(matcher.ratio(), 4)

    a = analyze_text(before)
    b = analyze_text(after)
    return ComparisonResult(
        similarity=similarity,
        before_score=a.score,
        after_score=b.score,
        score_delta=round(b.score - a.score, 4),
        before_verdict=a.verdict,
        after_verdict=b.verdict,
        words_added_estimate=added,
        words_removed_estimate=removed,
    )


# ---------------------------------------------------------------------------
# Built-in engine inference identity (audit W6, CC-17 / CORE-05)
# ---------------------------------------------------------------------------
# The canonical identity of the built-in stylometric-heuristic engine:
# the detector id/version, provider, model and native score semantics
# that :class:`textforensics.detectors.BuiltinHeuristicDetector` stamps
# on its predictions. A calibration artifact can be checked against
# exactly what the engine ran, and a curve fitted for any other
# version, provider, model or semantics is refused instead of silently
# bound (see :func:`textforensics.detectors.apply_calibration`).
# These constants are appended here, after all existing code, so the
# line numbers of the functions above — and the mutation-baseline
# entries pinned to them — do not move.
BUILTIN_DETECTOR_ID = "textforensics/builtin-heuristic"
BUILTIN_DETECTOR_VERSION = "0.1.0"
BUILTIN_DETECTOR_PROVIDER = "textforensics"
BUILTIN_DETECTOR_MODEL_ID = "builtin-stylometric-heuristic"
BUILTIN_SCORE_SEMANTICS = "higher_means_more_machine_like; uncalibrated pattern score"
#: The identity descriptor for the built-in score (CC-17): the
#: calibration layer's normalised ``"{input_semantics}_{direction}"``
#: vocabulary (see :func:`textforensics.detectors.inference_identity_for_prediction`).
#: The built-in score is a [0, 1] native score with direction
#: ``higher_means_ai``, so its descriptor is
#: ``"probability_higher_means_ai"`` — "probability" here names the
#: [0, 1] input domain the curve consumes, not a claim that the raw
#: score is a probability. It is deliberately NOT the free-text
#: ``BUILTIN_SCORE_SEMANTICS`` above: no eligible artifact can record
#: that string (an artifact's semantics must equal its curve's input
#: semantics and direction), so deriving the identity from it would
#: make every binding refuse, including a genuinely matching curve.
BUILTIN_NATIVE_SCORE_SEMANTICS = "probability_higher_means_ai"


def builtin_inference_identity(
    *,
    config_hash: str | None = None,
    calibration_id: str | None = None,
    regime: str | None = None,
):
    """Build the inference identity for the current built-in detector.

    Args:
        config_hash: Configuration digest for the invocation, when known.
        calibration_id: Calibration artifact identifier, when known.
        regime: Input editing regime used for calibration lookup, when known.

    Returns:
        An ``InferenceIdentity`` with the engine's detector, version, provider,
        model and native score descriptor. Selecting a calibration requires
        all three caller-supplied fields.
    """
    from .evidence import InferenceIdentity

    return InferenceIdentity(
        detector_id=BUILTIN_DETECTOR_ID,
        detector_version=BUILTIN_DETECTOR_VERSION,
        provider=BUILTIN_DETECTOR_PROVIDER,
        model=BUILTIN_DETECTOR_MODEL_ID,
        config_hash=config_hash,
        native_score_semantics=BUILTIN_NATIVE_SCORE_SEMANTICS,
        calibration_id=calibration_id,
        regime=regime,
    )
