"""Screen a verified paired native benchmark at a fixed operating point."""

from __future__ import annotations

import hashlib
import math
import re
from pathlib import Path
from typing import Any

from .analysis_input import CANONICAL_LF
from .benchmark import (
    SOURCE_GROUP_FIELDS,
    DatasetFormatError,
    _normalize_text_for_group,
    _source_identifier,
    _split_text_and_groups,
    _visit_labelled_text,
)
from .probe_metrics import reject_nonfinite_value
from .validation import canonical_json_bytes
from .verify import verify_benchmark

NATIVE_ASSESSMENT_SCHEMA = "textforensics.native-operating-point-assessment/v1"
NATIVE_STUDY_PLAN_SCHEMA = "textforensics.native-study-plan/v1"

_STUDY_SHARED_FIELDS = (
    "detector_id",
    "detector_version",
    "analysis_profile",
    "pair_by",
    "development_sha256",
    "evaluation_sha256",
    "native_observations",
    "alpha",
    "family_slices",
)
_STUDY_TARGETS = {
    "human_fpr_ceiling": "human_false_positive_rate",
    "minimum_ai_recall": "ai_recall",
    "minimum_decision_coverage": "human_decision_coverage",
}
_SHA256 = re.compile(r"[0-9a-f]{64}")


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


def _per_check_alpha(alpha: float, family_slices: int) -> float:
    """Allocate the familywise error allowance across four checks per slice.

    Args:
        alpha: Familywise error allowance strictly between zero and one.
        family_slices: Positive number of prespecified slices.

    Returns:
        Positive, representable significance level for each check.

    Raises:
        ValueError: The per-check level is too small to represent.
    """
    try:
        level = (alpha / 4) / family_slices
    except OverflowError as exc:
        raise ValueError("The significance level per check is too small to represent.") from exc
    if level == 0:
        raise ValueError("The significance level per check is too small to represent.")
    return level


def _check_events(counts: dict[str, dict[str, int]]) -> tuple[tuple[str, int, str], ...]:
    """Derive check numerators from categorical outcomes.

    Args:
        counts: Human and AI outcome counts keyed by reference class.

    Returns:
        Check names, event counts, and target types in report order.
    """
    human, ai = counts["human"], counts["ai"]
    return (
        ("human_false_positive_rate", human["ai_like"], "ceiling"),
        ("ai_recall", ai["ai_like"], "floor"),
        ("human_decision_coverage", human["ai_like"] + human["human_like"], "floor"),
        ("ai_decision_coverage", ai["ai_like"] + ai["human_like"], "floor"),
    )


def _assessment_outcome(checks: dict[str, Any], complete: bool) -> str:
    """Summarize the four operating-point checks.

    Args:
        checks: Individual check results with their pass flags.
        complete: Whether both reference classes have observations for every source.

    Returns:
        The overall outcome, including incomplete observations.
    """
    if not complete:
        return "incomplete"
    return "passed" if all(check["passed"] for check in checks.values()) else "criteria_not_met"


def _validate_targets(targets: dict[str, Any], alpha: Any, family_slices: Any) -> float:
    """Validate the operating-point settings and calculate the per-check level.

    Args:
        targets: Human false-positive ceiling, AI recall floor, and coverage floor.
        alpha: Familywise error allowance.
        family_slices: Prespecified number of slices.

    Returns:
        The positive significance level for a single check.

    Raises:
        ValueError: A target or allowance is invalid or too small to represent.
    """
    for name, value in targets.items():
        if type(value) not in (int, float) or not 0 <= value <= 1:
            raise ValueError(f"{name} must be a number from 0 to 1.")
    return _validate_family_policy(alpha, family_slices)


def _validate_family_policy(alpha: Any, family_slices: Any) -> float:
    """Validate the error allowance and slice count for a comparison family.

    Args:
        alpha: Familywise error allowance.
        family_slices: Prespecified number of slices.

    Returns:
        The positive significance level for a single check.

    Raises:
        ValueError: The settings are invalid or the level is unrepresentable.
    """
    if type(alpha) not in (int, float) or not 0 < alpha < 1:
        raise ValueError("alpha must be a number strictly between 0 and 1.")
    if type(family_slices) is not int or family_slices < 1:
        raise ValueError("family_slices must be a positive integer.")
    return _per_check_alpha(alpha, family_slices)


def _validate_study_plan(plan: dict[str, Any]) -> None:
    """Validate the prespecified identities and policy for one assessment.

    Args:
        plan: Decoded v1 study plan with the expected detector, split,
            source field, observation mode, and operating-point settings.

    Raises:
        ValueError: The plan version, fields, or values are invalid.
    """
    if not isinstance(plan, dict) or plan.get("schema") != NATIVE_STUDY_PLAN_SCHEMA:
        raise ValueError(f"Expected a {NATIVE_STUDY_PLAN_SCHEMA} study plan.")
    if plan.keys() != {"schema", *_STUDY_SHARED_FIELDS, *_STUDY_TARGETS}:
        raise ValueError("The study plan must contain exactly the v1 identity and policy fields.")
    for field in ("detector_id", "detector_version"):
        if not isinstance(plan[field], str) or not plan[field].strip():
            raise ValueError(f"Study plan {field} must be a nonblank string.")
    for field in ("development_sha256", "evaluation_sha256"):
        if not isinstance(plan[field], str) or not _SHA256.fullmatch(plan[field]):
            raise ValueError(f"Study plan {field} must be a lowercase SHA-256 digest.")
    if plan["analysis_profile"] not in (None, CANONICAL_LF):
        raise ValueError("The study plan analysis_profile is unsupported.")
    if plan["pair_by"] not in SOURCE_GROUP_FIELDS:
        raise ValueError("The study plan pair_by field is unsupported.")
    if plan["native_observations"] not in ("not_checked", "reproduced"):
        raise ValueError("The study plan native_observations value is unsupported.")
    _validate_targets(
        {name: plan[name] for name in _STUDY_TARGETS}, plan["alpha"], plan["family_slices"]
    )


def _paired_benchmark_identities(benchmark: dict[str, Any]) -> dict[str, Any]:
    """Extract the identities shared by study plans and saved assessments.

    Args:
        benchmark: Paired native benchmark with its split proof.

    Returns:
        The recorded detector, profile, split digests, and pairing field.

    Raises:
        ValueError: The benchmark lacks paired native identities.
    """
    if not isinstance(benchmark, dict) or benchmark.get("schema") != (
        "textforensics.paired-native-verdict-benchmark/v1"
    ):
        raise ValueError("Operating-point assessment requires a paired native verdict benchmark.")
    try:
        base = benchmark["benchmark"]
        return {
            "detector_id": base["detector_id"],
            "detector_version": base["detector_version"],
            "analysis_profile": base["analysis_profile"],
            "evaluation_sha256": base["dataset_sha256"],
            "development_sha256": base["disjointness_proof"]["training_hash"],
            "pair_by": benchmark["pair_by"],
        }
    except (KeyError, TypeError) as exc:
        raise ValueError("The paired benchmark must record detector and split identities.") from exc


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
    per_check_alpha = _validate_targets(
        {
            "human_fpr_ceiling": human_fpr_ceiling,
            "minimum_ai_recall": minimum_ai_recall,
            "minimum_decision_coverage": minimum_decision_coverage,
        },
        alpha,
        family_slices,
    )
    identities = _paired_benchmark_identities(benchmark)
    verification = verify_benchmark(benchmark, native_split=native_split, rerun_native=rerun_native)
    if not verification["valid"]:
        raise ValueError(
            "Native benchmark verification failed: " + "; ".join(verification["errors"])
        )

    base = benchmark["benchmark"]
    pair_count = benchmark["pair_count"]
    _check_distinct_pairs(Path(native_split[1]), benchmark["pair_by"], base["dataset_sha256"])
    counts = {label: outcomes.copy() for label, outcomes in base["counts"].items()}
    complete = not any(row["failed"] for row in counts.values())
    targets = {
        "human_false_positive_rate": human_fpr_ceiling,
        "ai_recall": minimum_ai_recall,
        "human_decision_coverage": minimum_decision_coverage,
        "ai_decision_coverage": minimum_decision_coverage,
    }
    checks = {}
    for name, events, target_type in _check_events(counts):
        threshold = targets[name]
        p_value = None
        if complete:
            p_value = (
                _binomial_lower_tail(events, pair_count, threshold)
                if target_type == "ceiling"
                else _binomial_upper_tail(events, pair_count, threshold)
            )
        checks[name] = {
            "numerator": events,
            "denominator": pair_count,
            "value": events / pair_count if complete else None,
            "target": threshold,
            "target_type": target_type,
            "p_value": p_value,
            "passed": None if p_value is None else p_value <= per_check_alpha,
        }
    return {
        "schema": NATIVE_ASSESSMENT_SCHEMA,
        "benchmark_sha256": _benchmark_digest(benchmark),
        **identities,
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
        "outcome": _assessment_outcome(checks, complete),
    }


def assess_native_operating_point_from_plan(
    benchmark: dict[str, Any],
    native_split: tuple[str | Path, str | Path],
    study_plan: dict[str, Any],
) -> dict[str, Any]:
    """Apply a saved study plan to a paired holdout assessment.

    Args:
        benchmark: Paired native benchmark returned by the measurement step.
        native_split: Original development and evaluation JSONL paths, in
            that order.
        study_plan: Decoded v1 plan with the expected identities, targets,
            error allowance, and detector replay setting.

    Returns:
        A v1 assessment produced using the plan's policy.

    Raises:
        ValueError: The plan or benchmark is invalid, their identities
            differ, or the original split or observation replay fails.
        OSError: An input file could not be read during verification.
    """
    _validate_study_plan(study_plan)
    identities = _paired_benchmark_identities(benchmark)
    differences = sorted(field for field, value in identities.items() if study_plan[field] != value)
    if differences:
        raise ValueError("Study plan differs from the paired benchmark: " + ", ".join(differences))
    return assess_native_operating_point(
        benchmark,
        native_split,
        alpha=study_plan["alpha"],
        family_slices=study_plan["family_slices"],
        rerun_native=study_plan["native_observations"] == "reproduced",
        **{name: study_plan[name] for name in _STUDY_TARGETS},
    )


def _assessment_consistency_errors(assessment: dict[str, Any]) -> list[str]:
    """Check the relationships among fields of a saved native assessment.

    Args:
        assessment: A report that passed the packaged structural schema.

    Returns:
        Field paths and messages for arithmetic or decision inconsistencies.
        The decision checks use the recorded p-values. Source and p-value
        replay require the original benchmark and split files.
    """
    try:
        reject_nonfinite_value(assessment)
        cutoff = _per_check_alpha(assessment["alpha"], int(assessment["family_slices"]))
    except ValueError as exc:
        return [str(exc)]

    errors = []
    if assessment["per_check_alpha"] != cutoff:
        errors.append(
            "per_check_alpha: expected the familywise allowance divided by four per slice."
        )
    if assessment["pair_by"] not in SOURCE_GROUP_FIELDS:
        errors.append("pair_by: expected a supported source-group field.")
    pair_count = int(assessment["pair_count"])
    counts = {
        label: {outcome: int(count) for outcome, count in row.items()}
        for label, row in assessment["counts"].items()
    }
    count_errors = [
        f"counts.{label}: outcomes must sum to pair_count."
        for label, row in counts.items()
        if sum(row.values()) != pair_count
    ]
    if count_errors:
        return [*errors, *count_errors]

    checks = assessment["checks"]
    if checks["human_decision_coverage"]["target"] != checks["ai_decision_coverage"]["target"]:
        errors.append(
            "checks.ai_decision_coverage.target: expected the same floor for both classes."
        )
    complete = not any(row["failed"] for row in counts.values())
    for name, events, target_type in _check_events(counts):
        check = checks[name]
        prefix = f"checks.{name}"
        if check["numerator"] != events or check["denominator"] != pair_count:
            errors.append(f"{prefix}: numerator or denominator disagrees with the counts.")
        if check["target_type"] != target_type:
            errors.append(f"{prefix}.target_type: expected {target_type}.")
        if check["value"] != (events / pair_count if complete else None):
            errors.append(f"{prefix}.value: value disagrees with the counts or observation status.")
        p_value = check["p_value"]
        if complete != (p_value is not None):
            errors.append(
                f"{prefix}.p_value: p-value availability disagrees with the observations."
            )
        expected_pass = p_value <= cutoff if complete and p_value is not None else None
        if check["passed"] is not expected_pass:
            errors.append(
                f"{prefix}.passed: flag disagrees with the p-value or observation status."
            )
    if assessment["outcome"] != _assessment_outcome(checks, complete):
        errors.append("outcome: overall outcome disagrees with the recorded checks.")
    return errors


def verify_native_operating_point(
    assessment: dict[str, Any],
    benchmark: dict[str, Any],
    native_split: tuple[str | Path, str | Path],
    *,
    study_plan: dict[str, Any] | None = None,
) -> list[str]:
    """Replay a saved operating-point assessment with its original inputs.

    Args:
        assessment: Saved native operating-point assessment.
        benchmark: Original paired native verdict benchmark.
        native_split: Original development and evaluation JSONL paths,
            in that order.
        study_plan: Optional v1 plan with the expected identities and
            assessment settings for this slice.

    Returns:
        Sorted top-level fields that differ from the replay, or
        ``study_plan.*`` fields that differ before replay. An empty list
        confirms reproduction with the recorded settings and agreement
        with a supplied plan, including assessments with unmet criteria.

    Raises:
        ValueError: An artifact, recorded setting, or source split is invalid.
        OSError: An input file could not be read during verification.
    """
    if not isinstance(assessment, dict) or assessment.get("schema") != NATIVE_ASSESSMENT_SCHEMA:
        raise ValueError(f"Expected a {NATIVE_ASSESSMENT_SCHEMA} assessment.")
    if not isinstance(benchmark, dict):
        raise ValueError("The original benchmark must be a JSON object.")
    if study_plan is not None:
        _validate_study_plan(study_plan)
    if assessment.get("benchmark_sha256") != _benchmark_digest(benchmark):
        return ["benchmark_sha256"]

    observations = assessment.get("native_observations")
    if observations not in ("not_checked", "reproduced"):
        raise ValueError("The assessment's native observation check is invalid.")
    try:
        checks = assessment["checks"]
        targets = {name: checks[check]["target"] for name, check in _STUDY_TARGETS.items()}
    except (KeyError, TypeError) as exc:
        raise ValueError("The assessment must record all operating-point targets.") from exc

    if study_plan is not None:
        recorded = {**{field: assessment.get(field) for field in _STUDY_SHARED_FIELDS}, **targets}
        differences = {
            f"study_plan.{field}" for field, value in recorded.items() if study_plan[field] != value
        }
        ai_coverage = checks.get("ai_decision_coverage")
        if (
            not isinstance(ai_coverage, dict)
            or ai_coverage.get("target") != study_plan["minimum_decision_coverage"]
        ):
            differences.add("study_plan.minimum_decision_coverage")
        if differences:
            return sorted(differences)

    replayed = assess_native_operating_point(
        benchmark,
        native_split,
        alpha=assessment.get("alpha"),
        family_slices=assessment.get("family_slices"),
        rerun_native=observations == "reproduced",
        **targets,
    )
    return [
        field
        for field in sorted(assessment.keys() | replayed.keys())
        if field not in assessment
        or field not in replayed
        or canonical_json_bytes(assessment[field]) != canonical_json_bytes(replayed[field])
    ]
