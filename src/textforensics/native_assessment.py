"""Screen a verified paired native benchmark at a fixed operating point."""

from __future__ import annotations

import hashlib
import math
from pathlib import Path
from typing import Any

from .benchmark import (
    DatasetFormatError,
    _normalize_text_for_group,
    _source_identifier,
    _split_text_and_groups,
    _visit_labelled_text,
)
from .validation import canonical_json_bytes
from .verify import verify_benchmark

NATIVE_ASSESSMENT_SCHEMA = "textforensics.native-operating-point-assessment/v1"


def _benchmark_digest(benchmark: dict[str, Any]) -> str:
    """Fingerprint the parsed benchmark.

    Args:
        benchmark: JSON-compatible native benchmark object.

    Returns:
        Lowercase SHA-256 of the canonical benchmark encoding.
    """
    return hashlib.sha256(canonical_json_bytes(benchmark)).hexdigest()


def _binomial_mass(events: int, total: int, rate: float) -> float:
    """Calculate the probability of exactly the given event count.

    Args:
        events: Event count between zero and the number of trials.
        total: Number of independent trials.
        rate: Probability of an event per trial, strictly between zero and one.

    Returns:
        Probability of exactly ``events`` events.
    """
    return math.exp(
        math.lgamma(total + 1)
        - math.lgamma(events + 1)
        - math.lgamma(total - events + 1)
        + events * math.log(rate)
        + (total - events) * math.log1p(-rate)
    )


def _binomial_lower_tail(events: int, total: int, rate: float) -> float:
    """Calculate the inclusive lower tail of a binomial distribution.

    Args:
        events: Largest event count included in the tail, from zero to ``total``.
        total: Number of independent trials.
        rate: Probability of an event per trial, from zero to one inclusive.

    Returns:
        Probability of at most ``events`` events.
    """
    if events >= total or rate == 0:
        return 1.0
    if rate == 1:
        return 0.0
    if events == 0:
        return math.exp(total * math.log1p(-rate))
    # Sum from the cutoff toward the nearer end, starting on the flank of
    # the distribution where successive probabilities only get smaller.
    if events >= (total + 1) * rate:
        return 1.0 - _binomial_lower_tail(total - events - 1, total, 1.0 - rate)
    term = _binomial_mass(events, total, rate)
    probability = term
    odds = (1.0 - rate) / rate
    for event in range(events, 0, -1):
        term *= (event / (total - event + 1)) * odds
        updated = probability + term
        if updated == probability:
            break
        probability = updated
    return min(1.0, probability)


def _binomial_upper_tail(events: int, total: int, rate: float) -> float:
    """Calculate the inclusive upper tail of a binomial distribution.

    Args:
        events: Smallest event count included in the tail, from zero to ``total``.
        total: Number of independent trials.
        rate: Probability of an event per trial, from zero to one inclusive.

    Returns:
        Probability of at least ``events`` events.
    """
    reflected = 1.0 - rate
    if 1.0 - reflected == rate:
        return _binomial_lower_tail(total - events, total, reflected)
    if events == 0:
        return 1.0
    if events == 1:
        return -math.expm1(total * math.log1p(-rate))
    if events < (total + 1) * rate:
        return 1.0 - _binomial_lower_tail(events - 1, total, rate)

    # Reflection would round the null rate. Sum the decreasing upper
    # flank using the original rate.
    term = _binomial_mass(events, total, rate)
    probability = term
    odds = rate / reflected
    for event in range(events, total):
        term *= ((total - event) / (event + 1)) * odds
        updated = probability + term
        if updated == probability:
            break
        probability = updated
    return min(1.0, probability)


def _check_distinct_pairs(evaluation: Path, field: str, digest: str) -> None:
    """Check every known source link within the held-out cohort.

    Args:
        evaluation: Held-out evaluation JSONL file.
        field: Field identifying each source pair.
        digest: SHA-256 of the previously verified evaluation file.

    Raises:
        DatasetFormatError: A row is invalid, pairs share a source link, or
            the evaluation bytes changed after verification.
        OSError: The evaluation file could not be read.
    """
    owners: dict[str, str] = {}

    def claim(_label: str, row: dict[str, Any], line: int) -> None:
        text, groups = _split_text_and_groups(row, line)
        pair = _source_identifier(row.get(field))
        if not pair:
            raise DatasetFormatError(f"Line {line} requires a paired source identifier.")
        normalized = hashlib.sha256(_normalize_text_for_group(text).encode()).hexdigest()
        for key in (*groups, f"text:{normalized}"):
            if owners.setdefault(key, pair) != pair:
                raise DatasetFormatError(
                    f"Line {line} shares a declared source or normalized text with another pair."
                )

    _, checked_digest = _visit_labelled_text(evaluation, claim, strict=True)
    if checked_digest != digest:
        raise DatasetFormatError(
            "The evaluation file changed while checking distinct source pairs."
        )


def assess_native_operating_point(
    benchmark: dict[str, Any],
    native_split: tuple[str | Path, str | Path],
    *,
    human_fpr_ceiling: float,
    minimum_ai_recall: float,
    minimum_decision_coverage: float,
    alpha: float = 0.05,
    family_slices: int = 1,
    rerun_native: bool = False,
) -> dict[str, Any]:
    """Apply predeclared one-sided binomial tests to a paired holdout.

    Human false flags and AI recall use all sources in their class, including
    abstentions. Decision coverage is tested separately for each class. The
    tests assume independent source pairs. Corpus applicability and Trust Map
    support are decided with the corresponding evidence registry.

    Args:
        benchmark: Paired native benchmark returned by the measurement step.
        native_split: Original development and evaluation JSONL paths, in
            that order.
        human_fpr_ceiling: Upper limit for the human false-positive rate.
        minimum_ai_recall: Lower limit for recall on AI reference examples.
        minimum_decision_coverage: Lower limit for the decision rate in
            each reference class.
        alpha: Familywise error allowance, strictly between zero and one.
        family_slices: Number of prespecified slices in the comparison
            family. Each slice receives four checks.
        rerun_native: Reproduce the benchmark observations with the
            supported installed detector before testing the rates.

    Returns:
        The assessment, including detector and split identities, counts,
        p-values, and the overall outcome. The assessment owns its count
        dictionaries. Failed detector calls make the outcome incomplete.

    Raises:
        ValueError: The inputs, benchmarks, split, or source-pair links
            could not be verified.
        OSError: An input file could not be read during verification.
    """
    for name, value in (
        ("human_fpr_ceiling", human_fpr_ceiling),
        ("minimum_ai_recall", minimum_ai_recall),
        ("minimum_decision_coverage", minimum_decision_coverage),
    ):
        if type(value) not in (int, float) or not 0 <= value <= 1:
            raise ValueError(f"{name} must be a number from 0 to 1.")
    if type(alpha) not in (int, float) or not 0 < alpha < 1:
        raise ValueError("alpha must be a number strictly between 0 and 1.")
    if type(family_slices) is not int or family_slices < 1:
        raise ValueError("family_slices must be a positive integer.")
    # Calculate as separate divisions so an integer count beyond the range of
    # floats can be rejected without raising an OverflowError in the CLI.
    try:
        per_check_alpha = (alpha / 4) / family_slices
    except OverflowError as exc:
        raise ValueError("The significance level per check is too small to represent.") from exc
    if per_check_alpha == 0:
        raise ValueError("The significance level per check is too small to represent.")
    if not isinstance(benchmark, dict) or benchmark.get("schema") != (
        "textforensics.paired-native-verdict-benchmark/v1"
    ):
        raise ValueError("Operating-point assessment requires a paired native verdict benchmark.")
    verification = verify_benchmark(benchmark, native_split=native_split, rerun_native=rerun_native)
    if not verification["valid"]:
        raise ValueError(
            "Native benchmark verification failed: " + "; ".join(verification["errors"])
        )

    base = benchmark["benchmark"]
    pair_count = benchmark["pair_count"]
    _check_distinct_pairs(Path(native_split[1]), benchmark["pair_by"], base["dataset_sha256"])
    counts = {label: outcomes.copy() for label, outcomes in base["counts"].items()}
    human, ai = counts["human"], counts["ai"]
    complete = not (human["failed"] or ai["failed"])
    checks = {}
    for name, events, threshold, upper in (
        ("human_false_positive_rate", human["ai_like"], human_fpr_ceiling, True),
        ("ai_recall", ai["ai_like"], minimum_ai_recall, False),
        (
            "human_decision_coverage",
            human["ai_like"] + human["human_like"],
            minimum_decision_coverage,
            False,
        ),
        (
            "ai_decision_coverage",
            ai["ai_like"] + ai["human_like"],
            minimum_decision_coverage,
            False,
        ),
    ):
        p_value = None
        if complete:
            p_value = (
                _binomial_lower_tail(events, pair_count, threshold)
                if upper
                else _binomial_upper_tail(events, pair_count, threshold)
            )
        checks[name] = {
            "numerator": events,
            "denominator": pair_count,
            "value": events / pair_count if complete else None,
            "target": threshold,
            "target_type": "ceiling" if upper else "floor",
            "p_value": p_value,
            "passed": None if p_value is None else p_value <= per_check_alpha,
        }
    return {
        "schema": NATIVE_ASSESSMENT_SCHEMA,
        "benchmark_sha256": _benchmark_digest(benchmark),
        "detector_id": base["detector_id"],
        "detector_version": base["detector_version"],
        "analysis_profile": base["analysis_profile"],
        "evaluation_sha256": base["dataset_sha256"],
        "development_sha256": base["disjointness_proof"]["training_hash"],
        "pair_by": benchmark["pair_by"],
        "pair_count": pair_count,
        "assignment_sha256": benchmark["assignment_sha256"],
        "native_observations": verification.get("native_observations", "not_checked"),
        "alpha": alpha,
        "family_slices": family_slices,
        "per_check_alpha": per_check_alpha,
        "method": "one_sided_exact_binomial_bonferroni",
        "sampling_unit": "source_pair",
        "limitations": [
            "The binomial tests assume independent source pairs.",
            "Corpus provenance and applicability to the intended use require review.",
        ],
        "counts": counts,
        "checks": checks,
        "outcome": (
            "incomplete"
            if not complete
            else "passed"
            if all(check["passed"] for check in checks.values())
            else "criteria_not_met"
        ),
    }


def verify_native_operating_point(
    assessment: dict[str, Any],
    benchmark: dict[str, Any],
    native_split: tuple[str | Path, str | Path],
) -> list[str]:
    """Replay a saved operating-point assessment with its original inputs.

    Args:
        assessment: Saved native operating-point assessment.
        benchmark: Original paired native verdict benchmark.
        native_split: Original development and evaluation JSONL paths,
            in that order.

    Returns:
        Sorted top-level fields that differ from the replay. An empty list
        confirms reproduction with the recorded targets and observation
        check, including an assessment whose criteria were unmet.

    Raises:
        ValueError: An artifact, recorded setting, or source split is invalid.
        OSError: An input file could not be read during verification.
    """
    if not isinstance(assessment, dict) or assessment.get("schema") != NATIVE_ASSESSMENT_SCHEMA:
        raise ValueError(f"Expected a {NATIVE_ASSESSMENT_SCHEMA} assessment.")
    if not isinstance(benchmark, dict):
        raise ValueError("The original benchmark must be a JSON object.")
    if assessment.get("benchmark_sha256") != _benchmark_digest(benchmark):
        return ["benchmark_sha256"]

    observations = assessment.get("native_observations")
    if observations not in ("not_checked", "reproduced"):
        raise ValueError("The assessment's native observation check is invalid.")
    try:
        checks = assessment["checks"]
        human_fpr_ceiling = checks["human_false_positive_rate"]["target"]
        minimum_ai_recall = checks["ai_recall"]["target"]
        minimum_decision_coverage = checks["human_decision_coverage"]["target"]
    except (KeyError, TypeError) as exc:
        raise ValueError("The assessment must record all operating-point targets.") from exc

    replayed = assess_native_operating_point(
        benchmark,
        native_split,
        human_fpr_ceiling=human_fpr_ceiling,
        minimum_ai_recall=minimum_ai_recall,
        minimum_decision_coverage=minimum_decision_coverage,
        alpha=assessment.get("alpha"),
        family_slices=assessment.get("family_slices"),
        rerun_native=observations == "reproduced",
    )
    return [
        field
        for field in sorted(assessment.keys() | replayed.keys())
        if field not in assessment
        or field not in replayed
        or canonical_json_bytes(assessment[field]) != canonical_json_bytes(replayed[field])
    ]
