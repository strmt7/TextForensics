"""Plan paired native studies, register families, and replay their assessments."""

from __future__ import annotations

import hashlib
from collections import defaultdict
from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from ._native_study_plan import (
    _SHA256,
    _STUDY_TARGETS,
    NATIVE_STUDY_PLAN_SCHEMA,
    _per_check_alpha,
    _validate_family_policy,
    _validate_study_plan,
    _validate_study_plan_settings,
)
from .analysis_input import AnalysisProfile
from .benchmark import _native_pair_layout, _prove_native_split, _require_native_plan_identities
from .detectors import BuiltinHeuristicDetector, Detector, is_remote_detector
from .native_assessment import _operating_point_checks, verify_native_operating_point
from .probe_metrics import strict_json_loads

NATIVE_STUDY_FAMILY_SCHEMA = "textforensics.native-study-family/v1"
NATIVE_STUDY_FEASIBILITY_SCHEMA = "textforensics.native-study-feasibility/v1"
NATIVE_STUDY_PLAN_CHECK_SCHEMA = "textforensics.native-study-family-plan-check/v1"
NATIVE_STUDY_VERIFICATION_SCHEMA = "textforensics.native-study-family-verification/v1"


@dataclass(frozen=True, slots=True)
class NativeStudySliceInputs:
    """Original files for one registered slice.

    Attributes:
        slice_id: Identifier listed in the family registration.
        study_plan: Original v1 study plan JSON path.
        assessment: Saved native assessment JSON path.
        benchmark: Original paired native benchmark JSON path.
        native_split: Original development and evaluation JSONL paths, in that order.
    """

    slice_id: str
    study_plan: str | Path
    assessment: str | Path
    benchmark: str | Path
    native_split: tuple[str | Path, str | Path]


def _registered_slices(family: dict[str, Any]) -> dict[str, str]:
    """Validate a registration and index its expected plan digests by slice ID.

    Args:
        family: Decoded native study family registration.

    Returns:
        A new mapping from registered slice IDs to exact plan file digests.

    Raises:
        ValueError: The registration lacks unique slice IDs or valid policy and digests.
    """
    if not isinstance(family, dict) or family.get("schema") != NATIVE_STUDY_FAMILY_SCHEMA:
        raise ValueError(f"Expected a {NATIVE_STUDY_FAMILY_SCHEMA} registration.")
    if family.keys() != {"schema", "alpha", "slices"}:
        raise ValueError("The family registration must contain schema, alpha, and slices.")
    slices = family["slices"]
    if not isinstance(slices, list) or not slices:
        raise ValueError("The family registration requires at least one slice.")
    _validate_family_policy(family["alpha"], len(slices))

    registered: dict[str, str] = {}
    seen_digests: set[str] = set()
    for row in slices:
        if not isinstance(row, dict) or row.keys() != {"slice_id", "study_plan_sha256"}:
            raise ValueError("Each registered slice requires slice_id and study_plan_sha256.")
        slice_id, digest = row["slice_id"], row["study_plan_sha256"]
        if not isinstance(slice_id, str) or not slice_id.strip() or slice_id in registered:
            raise ValueError("Registered slice IDs must be unique nonblank strings.")
        if not isinstance(digest, str) or not _SHA256.fullmatch(digest):
            raise ValueError("Each study_plan_sha256 must be a lowercase SHA-256 digest.")
        if digest in seen_digests:
            raise ValueError("Registered slices must have distinct study plan digests.")
        registered[slice_id] = digest
        seen_digests.add(digest)
    return registered


def _family_policy_differences(
    plan: dict[str, Any], *, alpha: float, family_slices: int
) -> list[str]:
    """Compare a validated plan with the shared policy of its family.

    Args:
        plan: Decoded and validated v1 study plan.
        alpha: Familywise error allowance.
        family_slices: Total number of prespecified slices in the family.

    Returns:
        Plan field paths that differ from the family policy.
    """
    return [
        f"study_plan.{key}"
        for key, expected in (("alpha", alpha), ("family_slices", family_slices))
        if plan[key] != expected
    ]


def prepare_native_study_plan(
    evaluation: str | Path,
    *,
    development_path: str | Path,
    pair_by: str,
    human_fpr_ceiling: float,
    minimum_ai_recall: float,
    minimum_decision_coverage: float,
    alpha: float = 0.05,
    family_slices: int = 1,
    native_observations: str = "not_checked",
    analysis_profile: AnalysisProfile | None = None,
    detector: Detector | None = None,
) -> dict[str, Any]:
    """Prepare one native study slice from the original split and planned policy.

    Args:
        evaluation: Held-out JSONL with labeled human and AI endpoints.
        development_path: Original development JSONL used to check separation.
        pair_by: Declared source identifier field used to form endpoint pairs.
        human_fpr_ceiling: Maximum acceptable human false-positive rate.
        minimum_ai_recall: Minimum acceptable recall on AI reference examples.
        minimum_decision_coverage: Minimum decision rate for each class.
        alpha: Familywise error allowance strictly between zero and one.
        family_slices: Number of prespecified slices in the comparison family.
        native_observations: Prespecified observation mode, ``not_checked`` or
            ``reproduced``. The latter requires detector replay at assessment.
        analysis_profile: Optional canonical line-ending profile.
        detector: Local adapter supplying identity metadata. Defaults to the
            built-in heuristic.

    Returns:
        A v1 study plan binding the settings to the verified split and
        detector identity. Preparation inspects the data without scoring it.

    Raises:
        ValueError: The policy, detector, source pairs, or split is invalid.
        OSError: An input file could not be read during pair layout.
    """
    adapter = BuiltinHeuristicDetector() if detector is None else detector
    if is_remote_detector(adapter):
        raise ValueError("Native study plan preparation requires a local detector.")
    settings = {
        "detector_id": adapter.detector_id,
        "detector_version": adapter.detector_version,
        "analysis_profile": analysis_profile,
        "pair_by": pair_by,
        "native_observations": native_observations,
        "human_fpr_ceiling": human_fpr_ceiling,
        "minimum_ai_recall": minimum_ai_recall,
        "minimum_decision_coverage": minimum_decision_coverage,
        "alpha": alpha,
        "family_slices": family_slices,
    }
    _validate_study_plan_settings(settings)
    proof = _prove_native_split(development_path, evaluation)
    _native_pair_layout(
        evaluation, pair_by, distinct_sources=True, expected_digest=proof.evaluation_hash
    )
    return {
        "schema": NATIVE_STUDY_PLAN_SCHEMA,
        **settings,
        "development_sha256": proof.training_hash,
        "evaluation_sha256": proof.evaluation_hash,
    }


def check_native_study_feasibility(
    study_plan: str | Path, native_split: tuple[str | Path, str | Path]
) -> dict[str, Any]:
    """Check whether perfect outcomes could meet all four study criteria.

    Args:
        study_plan: Saved v1 native study plan JSON file.
        native_split: Original development and evaluation JSONL paths, in order.

    Returns:
        A diagnostic keyed to the exact plan and verified split digests.
        Each criterion reports its best-case p-value and whether it meets
        the plan's cutoff. The check makes no detector calls.

    Raises:
        ValueError: The plan, split, or source-pair layout is invalid, or the
            supplied files disagree with the plan.
        OSError: An input file could not be read.
    """
    data = Path(study_plan).read_bytes()
    plan = strict_json_loads(data)
    _validate_study_plan(plan)
    development, evaluation = native_split
    proof = _prove_native_split(development, evaluation)
    _require_native_plan_identities(
        plan,
        development_sha256=proof.training_hash,
        evaluation_sha256=proof.evaluation_hash,
    )
    positions, _, _ = _native_pair_layout(
        evaluation, plan["pair_by"], distinct_sources=True, expected_digest=proof.evaluation_hash
    )
    pair_count = len(positions)
    cutoff = _per_check_alpha(plan["alpha"], plan["family_slices"])
    best_case = _operating_point_checks(
        {
            "human": {"ai_like": 0, "human_like": pair_count},
            "ai": {"ai_like": pair_count, "human_like": 0},
        },
        pair_count,
        {name: plan[name] for name in _STUDY_TARGETS},
        cutoff,
        complete=True,
    )
    return {
        "schema": NATIVE_STUDY_FEASIBILITY_SCHEMA,
        "study_plan_sha256": hashlib.sha256(data).hexdigest(),
        "development_sha256": proof.training_hash,
        "evaluation_sha256": proof.evaluation_hash,
        "pair_by": plan["pair_by"],
        "pair_count": pair_count,
        "alpha": plan["alpha"],
        "family_slices": plan["family_slices"],
        "per_check_alpha": cutoff,
        "feasible": all(check["passed"] for check in best_case.values()),
        "checks": {
            name: {
                "target": check["target"],
                "target_type": check["target_type"],
                "best_case_p_value": check["p_value"],
                "can_pass": check["passed"],
            }
            for name, check in best_case.items()
        },
    }


def prepare_native_study_family(study_plans: Iterable[tuple[str, str | Path]]) -> dict[str, Any]:
    """Prepare a family registration from its prespecified study plan files.

    Args:
        study_plans: Pairs of slice ID and original v1 study plan path.

    Returns:
        A v1 registration with the shared alpha and slices ordered by ID.
        Each digest covers the exact plan bytes that were validated.

    Raises:
        ValueError: A slice ID or study plan is invalid, the family policies
            disagree, or two slices have equivalent plans.
        OSError: A study plan file could not be read.
    """
    paths: dict[str, str | Path] = {}
    for slice_id, path in study_plans:
        if not isinstance(slice_id, str) or not slice_id.strip() or slice_id in paths:
            raise ValueError("Registered slice IDs must be unique nonblank strings.")
        paths[slice_id] = path
    if not paths:
        raise ValueError("The family registration requires at least one slice.")

    alpha = None
    slices = []
    seen_plans: dict[tuple[tuple[str, Any], ...], str] = {}
    for slice_id, path in sorted(paths.items()):
        data = Path(path).read_bytes()
        try:
            plan = strict_json_loads(data)
            _validate_study_plan(plan)
        except ValueError as exc:
            raise ValueError(f"Invalid study plan for {slice_id!r}. {exc}") from exc

        if alpha is None:
            alpha = plan["alpha"]
        differences = _family_policy_differences(plan, alpha=alpha, family_slices=len(paths))
        if differences:
            raise ValueError(
                f"Study plan for {slice_id!r} disagrees with the family in "
                + ", ".join(differences)
            )
        settings = tuple(sorted(plan.items()))
        if settings in seen_plans:
            raise ValueError(
                f"Slices {seen_plans[settings]!r} and {slice_id!r} have equivalent study plans."
            )
        seen_plans[settings] = slice_id
        slices.append({"slice_id": slice_id, "study_plan_sha256": hashlib.sha256(data).hexdigest()})

    return {"schema": NATIVE_STUDY_FAMILY_SCHEMA, "alpha": alpha, "slices": slices}


def _match_study_plan(
    path: str | Path, record: dict[str, Any], *, alpha: float, family_slices: int
) -> dict[str, Any] | None:
    """Check a plan's exact bytes, format, and family policy before replay.

    Args:
        path: Plan file supplied for the registered slice.
        record: Slice result to update with the digest or reason for rejection.
        alpha: Registered familywise error allowance.
        family_slices: Number of entries in the registration.

    Returns:
        The decoded validated plan, or ``None`` if it cannot be used.
    """
    try:
        data = Path(path).read_bytes()
    except OSError:
        record["status"] = "unreadable_study_plan"
        return None

    digest = hashlib.sha256(data).hexdigest()
    record["study_plan_sha256"] = digest
    if digest != record["expected_study_plan_sha256"]:
        record["status"] = "study_plan_digest_mismatch"
        return None
    try:
        plan = strict_json_loads(data)
        _validate_study_plan(plan)
    except ValueError:
        record["status"] = "invalid_study_plan"
        return None
    differences = _family_policy_differences(plan, alpha=alpha, family_slices=family_slices)
    if differences:
        record.update(status="study_plan_policy_mismatch", different_fields=differences)
        return None
    return plan


def load_registered_native_study_plan(
    registration: str | Path, slice_id: str, study_plan: str | Path
) -> dict[str, Any]:
    """Load the plan file registered for one slice before measurement or assessment.

    Args:
        registration: Frozen native study family registration JSON path.
        slice_id: Exact slice ID from the registration.
        study_plan: Original v1 study plan JSON path for that slice.

    Returns:
        The plan decoded from the same bytes whose digest matched the registration.

    Raises:
        ValueError: The registration, slice ID, plan file, or family policy
            cannot be verified.
        OSError: The registration file could not be read.
    """
    family = strict_json_loads(Path(registration).read_bytes())
    registered = _registered_slices(family)
    if slice_id not in registered:
        raise ValueError(f"Slice {slice_id!r} is absent from the study family registration.")
    record: dict[str, Any] = {"expected_study_plan_sha256": registered[slice_id]}
    plan = _match_study_plan(
        study_plan, record, alpha=family["alpha"], family_slices=len(registered)
    )
    if plan is not None:
        return plan

    messages = {
        "unreadable_study_plan": "the plan file could not be read",
        "study_plan_digest_mismatch": "the plan file digest differs from the registration",
        "invalid_study_plan": "the plan file must contain a valid v1 study plan",
        "study_plan_policy_mismatch": "the plan policy differs from the registration in "
        + ", ".join(record.get("different_fields", ())),
    }
    reason = messages[record["status"]]
    raise ValueError(f"Registered slice {slice_id!r} could not be verified because {reason}.")


def _replay_slice(
    inputs: NativeStudySliceInputs, plan: dict[str, Any], record: dict[str, Any]
) -> None:
    """Record the outcome of independently replaying one eligible assessment.

    Args:
        inputs: Original files for a registered slice.
        plan: Validated plan that matches the registration.
        record: Slice result to update with replay status, digest, and outcome.
    """
    stage = "assessment"
    try:
        data = Path(inputs.assessment).read_bytes()
        record["assessment_sha256"] = hashlib.sha256(data).hexdigest()
        assessment = strict_json_loads(data)
        stage = "benchmark"
        benchmark = strict_json_loads(Path(inputs.benchmark).read_bytes())
        stage = "replay"
        differences = verify_native_operating_point(
            assessment, benchmark, inputs.native_split, study_plan=plan
        )
    except (OSError, ValueError):
        record.update(status="unreplayable", stage=stage)
        return

    if differences:
        record.update(status="replay_mismatch", different_fields=differences)
    else:
        record.update(status="verified", outcome=assessment["outcome"])


def _inspect_registered_plans(
    registration: str | Path, study_plans: Iterable[tuple[str, str | Path]]
) -> tuple[dict[str, Any], dict[str, dict[str, Any]]]:
    """Check every registered plan and identify which slices can be replayed.

    Args:
        registration: Frozen native study family registration JSON path.
        study_plans: Pairs of slice ID and original v1 study plan path.

    Returns:
        Registration metadata with per-slice records, and a mapping of
        slice IDs to plans whose identities, settings, and files agreed.

    Raises:
        ValueError: The registration cannot specify a valid family.
        OSError: The registration file could not be read.
    """
    data = Path(registration).read_bytes()
    family = strict_json_loads(data)
    registered = _registered_slices(family)
    family_slices = len(registered)
    alpha = family["alpha"]
    supplied: dict[str, list[str | Path]] = defaultdict(list)
    for slice_id, path in study_plans:
        supplied[slice_id].append(path)

    results: dict[str, dict[str, Any]] = {}
    ready: dict[str, dict[str, Any]] = {}
    plans_by_settings: dict[tuple[tuple[str, Any], ...], list[str]] = defaultdict(list)
    for slice_id, digest in sorted(registered.items()):
        record: dict[str, Any] = {"expected_study_plan_sha256": digest}
        results[slice_id] = record
        entries = supplied.get(slice_id, [])
        if len(entries) != 1:
            record["status"] = "duplicate_input" if entries else "missing_input"
            continue
        plan = _match_study_plan(entries[0], record, alpha=alpha, family_slices=family_slices)
        if plan is not None:
            ready[slice_id] = plan
            plans_by_settings[tuple(sorted(plan.items()))].append(slice_id)

    for matching_slices in plans_by_settings.values():
        if len(matching_slices) > 1:
            for slice_id in matching_slices:
                del ready[slice_id]
                results[slice_id].update(
                    status="duplicate_study_plan", matching_slices=matching_slices.copy()
                )

    return {
        "registration_sha256": hashlib.sha256(data).hexdigest(),
        "alpha": alpha,
        "family_slices": family_slices,
        "unregistered_slices": sorted(supplied.keys() - registered.keys()),
        "slices": results,
    }, ready


def check_native_study_family_plans(
    registration: str | Path, study_plans: Iterable[tuple[str, str | Path]]
) -> dict[str, Any]:
    """Reconcile plan files with their family registration before measurement.

    Args:
        registration: Frozen native study family registration JSON path.
        study_plans: Pairs of slice ID and original v1 study plan path.

    Returns:
        Plan check with the exact registration digest and a status for
        every registered slice. Verification covers the registration and
        supplied plans. Measurement and replay perform the split checks.

    Raises:
        ValueError: The registration cannot specify a valid family.
        OSError: The registration file could not be read.
    """
    checked, ready = _inspect_registered_plans(registration, study_plans)
    results = checked["slices"]
    for slice_id in ready:
        results[slice_id]["status"] = "plan_verified"
    return {
        "schema": NATIVE_STUDY_PLAN_CHECK_SCHEMA,
        **checked,
        "verified": not checked["unregistered_slices"] and len(ready) == len(results),
    }


def verify_native_study_family(
    registration: str | Path, inputs: Iterable[NativeStudySliceInputs]
) -> dict[str, Any]:
    """Verify each registered slice and summarize its reproduced outcome.

    Registration binds exact plan bytes. Every supplied slice must match an
    entry, use the registered family policy, and reproduce its assessment.
    Repeated plan settings receive no additional credit under a second ID.

    Args:
        registration: Frozen native study family registration JSON path.
        inputs: Local original files indexed by their registered slice IDs.

    Returns:
        Family verification with the exact registration digest, per-slice
        statuses, and the overall outcome. Verification can succeed for a
        family with unmet criteria or incomplete observations.

    Raises:
        ValueError: The registration cannot specify a valid family.
        OSError: The registration file could not be read.
    """
    supplied: dict[str, NativeStudySliceInputs] = {}

    def study_plans() -> Iterable[tuple[str, str | Path]]:
        for entry in inputs:
            supplied[entry.slice_id] = entry
            yield entry.slice_id, entry.study_plan

    checked, ready = _inspect_registered_plans(registration, study_plans())
    results = checked["slices"]
    for slice_id, plan in ready.items():
        _replay_slice(supplied[slice_id], plan, results[slice_id])

    unregistered = checked["unregistered_slices"]
    verified = not unregistered and all(row["status"] == "verified" for row in results.values())
    outcomes = {row.get("outcome") for row in results.values()}
    if not verified or "incomplete" in outcomes:
        outcome = "incomplete"
    else:
        outcome = "passed" if outcomes == {"passed"} else "criteria_not_met"
    return {
        "schema": NATIVE_STUDY_VERIFICATION_SCHEMA,
        "registration_sha256": checked["registration_sha256"],
        "alpha": checked["alpha"],
        "family_slices": checked["family_slices"],
        "verified": verified,
        "outcome": outcome,
        "unregistered_slices": unregistered,
        "slices": results,
    }
