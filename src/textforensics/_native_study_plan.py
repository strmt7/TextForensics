"""Shared validation and policy calculations for native study plans."""

from __future__ import annotations

import re
from typing import Any

from .analysis_input import CANONICAL_LF
from .constants import SOURCE_GROUP_FIELDS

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
    for field in ("development_sha256", "evaluation_sha256"):
        if not isinstance(plan[field], str) or not _SHA256.fullmatch(plan[field]):
            raise ValueError(f"Study plan {field} must be a lowercase SHA-256 digest.")
    _validate_study_plan_settings(plan)


def _validate_study_plan_settings(plan: dict[str, Any]) -> None:
    """Validate detector metadata and operating-point settings independently of the files.

    Args:
        plan: Study plan settings including detector, input, and assessment policy.

    Raises:
        ValueError: A detector identity, input profile, or policy setting is invalid.
    """
    for field in ("detector_id", "detector_version"):
        if not isinstance(plan[field], str) or not plan[field].strip():
            raise ValueError(f"Study plan {field} must be a nonblank string.")
    if plan["analysis_profile"] not in (None, CANONICAL_LF):
        raise ValueError("The study plan analysis_profile is unsupported.")
    if plan["pair_by"] not in SOURCE_GROUP_FIELDS:
        raise ValueError("The study plan pair_by field is unsupported.")
    if plan["native_observations"] not in ("not_checked", "reproduced"):
        raise ValueError("The study plan native_observations value is unsupported.")
    _validate_targets(
        {name: plan[name] for name in _STUDY_TARGETS}, plan["alpha"], plan["family_slices"]
    )
