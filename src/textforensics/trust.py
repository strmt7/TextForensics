"""Evidence-conditioned Trust Map.

The Trust Map answers a different question from a detector score:

    "Does the registered validation evidence actually cover *this* input?"

It is deliberately qualitative.  States are ``supported``, ``partial``,
``unknown`` and ``out_of_scope``.  There is no numeric trust score, percentage,
grade, or authorship probability.

Two surfaces are exposed:

* :func:`assess_trust_map` — Trust Map v2, driven by
  :mod:`textforensics.conditions`, :mod:`textforensics.evidence`, live
  detector observations and benign-transformation probes.
* :func:`textforensics.validation.derive_trust_map` — Trust Map v3, derived
  from U1 :class:`textforensics.validation.ValidationRegistry` records only
  (never from the v1 ``EvidenceRegistry``).  V3 adds the ``stale`` state:
  a matching record exists but its effective status is stale.
* :func:`trust_map_from_capability_ledger` — a legacy v1 compatibility view of
  capability claims.  It is **not** evidence-conditioned and must not be used
  to claim Trust Map v2 coverage.

Mutation baseline (cosmic-ray 8.7.0, 2026-11-07, commit ``5ab3c45``):
618 work items, 267 executed, 107 killed / 160 survived.  The baseline is
recorded so later mutation runs can be compared against it; see the
release-gate investigation report for the full smoke-test record.

Wave 2 baseline (cosmic-ray 8.7.0, CI budget-200 configuration, 2026-11-07):
total 200, killed 127, surviving 73, equivalent 73, unexplained 0, exit 0
("All mutations caught!").  50 killable survivors were killed by 26 new
behaviour tests (``tests/test_trust.py``, ``TrustMutationKillTests``); the
73 equivalents are the 69 annotation BitOr mutants (annotation strings,
never evaluated) plus 4 runtime equivalents, all recorded with
per-mutant justification in ``mutation-baseline.toml`` and re-validated
against current source on every run.  Equivalents are never counted as
killed.  Proven by a budget-200 run through the merged wave-2 tree;
the proof push failed exit 1 because this note shifted all 73 baselined positions by 11 lines (refreshed in 2d3c9a7, local re-run exit 0).
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime, time
from typing import Any

from .conditions import InputConditions, length_band
from .detectors import DetectorPrediction
from .evidence import (
    DEFAULT_FPR_CEILING,
    DEFAULT_MAX_AGE_DAYS,
    DetectorCoverage,
    EvidenceRegistry,
    _coerce_now,
    aggregate_coverage_states,
    coverage_for_predictions,
    validate_assessment_policy,
)
from .execution_policy import CompletenessAccounting
from .probe_metrics import require_finite_number

TRUST_STATES = ("supported", "partial", "unknown", "out_of_scope")
TRUST_STATES_V3 = TRUST_STATES + ("stale",)
TRUST_SCHEMA = "textforensics.trust-map/v2"
TRUST_SCHEMA_V3 = "textforensics.trust-map/v3"
LEGACY_TRUST_SCHEMA = "textforensics.trust-map/v1"

EVIDENCE_DIMENSIONS = (
    "language",
    "text_length",
    "domain_genre",
    "editing_revision",
    "generator_scope",
    "human_population",
    "human_false_positive_evidence",
    "temporal_version_stability",
)
LIVE_DIMENSIONS = ("detector_diversity", "benign_stability")
TRUST_DIMENSIONS = EVIDENCE_DIMENSIONS + LIVE_DIMENSIONS


@dataclass(slots=True)
class TrustDimension:
    """One qualitative Trust Map dimension."""

    dimension: str
    state: str
    reason: str
    evidence_refs: list[str] = field(default_factory=list)
    observed: dict[str, Any] = field(default_factory=dict)
    limitations: list[str] = field(default_factory=list)
    detectors: dict[str, str] = field(default_factory=dict)

    def __post_init__(self) -> None:
        if self.dimension not in TRUST_DIMENSIONS:
            raise ValueError(f"Unknown Trust Map dimension: {self.dimension!r}.")
        # TrustDimension accepts the union of the v2 and v3 states; which
        # states a given map version may carry is enforced by the map's
        # schema (see TrustMap) and by the trust-map JSON schema.
        if self.state not in TRUST_STATES_V3:
            raise ValueError(f"Invalid Trust Map state: {self.state!r}.")
        if not isinstance(self.reason, str) or not self.reason.strip():
            raise ValueError("Trust Map dimension reason must be non-empty.")

    def to_dict(self) -> dict[str, Any]:
        """Export this dimension and its evidence.

        Returns:
            A dictionary of the dimension fields with independent nested values.
        """
        return asdict(self)


@dataclass(slots=True)
class TrustMap:
    """A versioned, qualitative Trust Map."""

    schema: str
    overall: str
    dimensions: list[TrustDimension]
    limitations: list[str] = field(default_factory=list)
    input_conditions: dict[str, Any] | None = None
    evidence_registry: dict[str, Any] | None = None
    coverage: dict[str, int] = field(default_factory=dict)
    generated_at_utc: str | None = None

    def __post_init__(self) -> None:
        if self.schema not in {TRUST_SCHEMA, TRUST_SCHEMA_V3, LEGACY_TRUST_SCHEMA}:
            raise ValueError("Unsupported Trust Map schema.")
        if self.overall not in {"strong", "mixed", "insufficient"}:
            raise ValueError("Invalid Trust Map overall state.")
        if self.coverage:
            # Coverage validation is schema-dependent: v2 (and v1) require
            # exactly the four v2 states; v3 requires exactly the five
            # v3 states, including "stale".  A v2 map carrying a "stale"
            # count — or a v3 map missing one — is rejected here.
            expected = TRUST_STATES_V3 if self.schema == TRUST_SCHEMA_V3 else TRUST_STATES
            keys = set(self.coverage)
            missing = set(expected) - keys
            extra = keys - set(expected)
            if missing or extra:
                details = []
                if missing:
                    details.append(f"missing state(s): {', '.join(sorted(missing))}")
                if extra:
                    details.append(f"unexpected state(s): {', '.join(sorted(extra))}")
                raise ValueError(f"coverage for {self.schema} has {'; '.join(details)}.")

    def dimension(self, name: str) -> TrustDimension | None:
        """Find the first dimension with the requested name.

        Args:
            name: Exact name stored on the dimension.

        Returns:
            The dimension held by this map, or None when it is absent.
        """
        return next((item for item in self.dimensions if item.dimension == name), None)

    def to_dict(self) -> dict[str, Any]:
        """Export the versioned Trust Map and its coverage.

        Returns:
            A dictionary with independent dimension, conditions, and
            evidence values. Optional fields retain None when absent.
        """
        return asdict(self)


# ---------------------------------------------------------------------------
# Live-observation dimensions
# ---------------------------------------------------------------------------


def _diversity_dimension(
    predictions: list[DetectorPrediction],
    failure_count: int,
) -> TrustDimension:
    families = sorted({prediction.detector_family for prediction in predictions})
    if not families:
        state = "unknown"
        reason = "No usable detector observations are available."
    elif len(families) >= 2 and failure_count == 0:
        state = "supported"
        reason = (
            "At least two detector-family labels produced usable observations "
            "and no configured detector failed."
        )
    else:
        state = "partial"
        reason = "Detector-family diversity is limited, or one or more configured detectors failed."
    return TrustDimension(
        dimension="detector_diversity",
        state=state,
        reason=reason,
        observed={
            "families": families,
            "independent_family_count": len(families),
            "detector_failures": failure_count,
        },
        limitations=[
            "Family labels are methodological metadata; empirical error "
            "correlation has not been measured here."
        ],
    )


def _parse_row_completeness(row: Mapping[str, Any]) -> CompletenessAccounting | None:
    """Parse a robustness row's completeness record (W1: CORE-07).

    Returns ``None`` for legacy rows that carry no ``completeness``
    mapping: rows sealed before completeness accounting existed keep
    their prior contract (their ``verdict_stability`` is used as
    before).  Raises ``ValueError`` when a present record is malformed
    (not a mapping, missing counts, or non-integer counts); such a row
    is unusable, never silently treated as complete.
    """
    if "completeness" not in row:
        return None
    data = row["completeness"]
    if not isinstance(data, Mapping):
        raise ValueError("robustness completeness must be a mapping")
    counts: dict[str, int] = {}
    for name in ("selected", "attempted", "succeeded", "abstained", "failed"):
        value = data.get(name)
        if isinstance(value, bool) or not isinstance(value, int):
            raise ValueError(f"robustness completeness {name} must be an integer")
        counts[name] = value
    return CompletenessAccounting(**counts)


def _stability_dimension(
    robustness: Iterable[Mapping[str, Any]],
    *,
    max_native_drift: float | None,
) -> TrustDimension:
    """Assess stability from usable benign-variant measurements.

    The verdict stability ratio must be within [0, 1]. When supplied,
    completeness counts must show that every probe succeeded. Keep
    the counts for incomplete sets visible. A native-score range
    qualifies as evidence when it is finite and nonnegative.

    Args:
        robustness: Probe rows with verdict ratios and native-score ranges.
        max_native_drift: Validated score-range limit, or ``None`` to omit it.

    Returns:
        Stability state, reason, and the measurements used for it.
    """
    usable: list[Mapping[str, Any]] = []
    completeness_records: list[dict[str, Any]] = []
    excluded_incomplete = 0
    invalid_ratios = 0
    for row in robustness:
        if not isinstance(row, Mapping):
            continue
        try:
            accounting = _parse_row_completeness(row)
        except ValueError:
            excluded_incomplete += 1
            continue
        if accounting is not None:
            record = accounting.to_dict()
            record["detector_id"] = row.get("detector_id")
            completeness_records.append(record)
        value = row.get("verdict_stability")
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            continue
        if accounting is not None and not accounting.support_eligible:
            excluded_incomplete += 1
            continue
        if not 0 <= value <= 1:
            invalid_ratios += 1
            continue
        usable.append(row)

    observed: dict[str, Any] = {}
    if completeness_records:
        observed["completeness"] = completeness_records
    if excluded_incomplete:
        observed["incomplete_probe_sets_excluded"] = excluded_incomplete
    if invalid_ratios:
        observed["invalid_verdict_stability_count"] = invalid_ratios

    if not usable:
        reason = "No usable benign-transformation stability evidence is available."
        if excluded_incomplete:
            reason = (
                "No usable benign-transformation stability evidence is available: "
                f"{excluded_incomplete} probe set(s) did not complete successfully, "
                "so no stability claim can be supported from them."
            )
        return TrustDimension(
            dimension="benign_stability",
            state="unknown",
            reason=reason,
            observed=observed,
            limitations=[
                "Representation probes are not semantic rewrites and do not "
                "establish paraphrase robustness."
            ],
        )

    verdict_floor = min(float(row["verdict_stability"]) for row in usable)
    drift_rows: list[dict[str, Any]] = []
    drift_known = True
    drift_ok = True
    for row in usable:
        try:
            value = require_finite_number(row.get("native_score_range"), "native_score_range")
        except (ValueError, OverflowError):
            value = None
        if value is None or value < 0:
            drift_known = False
            drift_rows.append({"detector_id": row.get("detector_id"), "native_score_range": None})
            continue
        drift_rows.append({"detector_id": row.get("detector_id"), "native_score_range": value})
        if max_native_drift is not None and value > max_native_drift:
            drift_ok = False

    if invalid_ratios:
        state = "partial"
        reason = (
            "At least one numeric verdict stability ratio was outside the finite interval [0, 1]."
        )
    elif verdict_floor == 1.0 and drift_known and drift_ok:
        state = "supported"
        reason = (
            "Every usable detector kept its categorical verdict and native-score "
            "drift stayed within the declared bound under benign probes."
        )
    else:
        state = "partial"
        reason = (
            "At least one detector changed categorical verdict, omitted a native "
            "score range, or exceeded the declared drift bound under a benign probe."
        )

    limitations = [
        "Native score ranges remain in each detector's own units and are "
        "not compared across detectors.",
        "Current probes cover representation stability, not semantic rewriting.",
    ]
    if excluded_incomplete:
        limitations.append(
            f"{excluded_incomplete} incomplete or failed probe set(s) were excluded "
            "from this stability decision; their counts stay visible in the "
            "observed completeness records."
        )

    return TrustDimension(
        dimension="benign_stability",
        state=state,
        reason=reason,
        observed={
            "detectors": drift_rows,
            "verdict_stability_floor": round(verdict_floor, 6),
            "max_native_drift_policy": max_native_drift,
            **observed,
        },
        limitations=limitations,
    )


# ---------------------------------------------------------------------------
# Evidence dimensions
# ---------------------------------------------------------------------------


def _aggregate_evidence_dimension(
    name: str,
    rows: tuple[DetectorCoverage, ...],
) -> TrustDimension:
    if not rows:
        return TrustDimension(
            dimension=name,
            state="unknown",
            reason="No detector observations are available for evidence matching.",
        )

    aggregated = aggregate_coverage_states(rows)[name]
    detector_states = {row.detector_id: row.dimensions[name].state for row in rows}
    refs: list[str] = []
    limitations: list[str] = []
    observed: dict[str, Any] = {"detector_states": detector_states}
    reasons: list[str] = []
    for row in rows:
        dimension = row.dimensions[name]
        refs.extend(dimension.evidence_refs)
        limitations.extend(dimension.limitations)
        reasons.append(f"{row.detector_id}: {dimension.reason}")
        if dimension.observed:
            observed.setdefault("detector_observed", {})[row.detector_id] = dict(dimension.observed)
    if len(set(detector_states.values())) == 1:
        reason = next(iter(detector_states.values())) and rows[0].dimensions[name].reason
    else:
        reason = "Per-detector coverage differs: " + " | ".join(reasons)

    return TrustDimension(
        dimension=name,
        state=aggregated,
        reason=reason,
        evidence_refs=list(dict.fromkeys(refs)),
        observed=observed,
        limitations=list(dict.fromkeys(limitations)),
        detectors=detector_states,
    )


def _overall_state(dimensions: list[TrustDimension]) -> str:
    by_name = {item.dimension: item.state for item in dimensions}
    supported = sum(state == "supported" for state in by_name.values())
    partial = sum(state == "partial" for state in by_name.values())
    unknown = sum(state == "unknown" for state in by_name.values())
    if by_name.get("language") == "out_of_scope" or by_name.get("text_length") == "out_of_scope":
        return "insufficient"
    # C10: strong requires EXACTLY the declared dimension set, every
    # dimension supported. Count equality is never name-set equality:
    # ten supported rogue dimensions, or nine declared plus one rogue,
    # must not derive strong. The import is deferred: schema.py imports
    # TRUST_DIMENSIONS from this module, so a top-level import would
    # be circular (same pattern as the deferred policy import below).
    from .schema import DECLARED_TRUST_MAP_DIMENSIONS

    if set(by_name) == DECLARED_TRUST_MAP_DIMENSIONS and supported == len(
        DECLARED_TRUST_MAP_DIMENSIONS
    ):
        return "strong"
    if supported == 0 and partial == 0:
        return "insufficient"
    if supported == 0 and unknown >= 4:
        return "insufficient"
    return "mixed"


def _coverage_counts(
    dimensions: Iterable[TrustDimension],
    states: tuple[str, ...] = TRUST_STATES,
) -> dict[str, int]:
    counts = {state: 0 for state in states}
    for dimension in dimensions:
        counts[dimension.state] += 1
    return counts


# ---------------------------------------------------------------------------
# Public assessment
# ---------------------------------------------------------------------------


def _validate_generation_timestamp(value: str, field_name: str) -> None:
    """Validate an explicit generation time while preserving its spelling.

    Args:
        value: ISO-8601 datetime string with a UTC offset.
        field_name: Argument name to use in the diagnostic.

    Raises:
        ValueError: The timestamp has an invalid type, syntax, or offset.
    """
    message = f"{field_name} must be an ISO-8601 timestamp with a UTC offset."
    if not isinstance(value, str):
        raise ValueError(message)
    try:
        text = value.replace("Z", "+00:00")
        timestamp = datetime.fromisoformat(text)
        if timestamp.utcoffset() is not None:
            offset_start = max(text.rfind("+"), text.rfind("-"))
            # Datetime can normalize out-of-range offset components.
            time.fromisoformat(text[offset_start + 1 :])
            return
    except ValueError as exc:
        raise ValueError(message) from exc
    raise ValueError(message)


def assess_trust_map(
    conditions: InputConditions,
    predictions: Iterable[DetectorPrediction],
    *,
    registry: EvidenceRegistry | None = None,
    robustness: Iterable[Mapping[str, Any]] = (),
    failure_count: int = 0,
    registry_verified: bool | None = None,
    now: datetime | str | None = None,
    max_age_days: int = DEFAULT_MAX_AGE_DAYS,
    fpr_ceiling: float = DEFAULT_FPR_CEILING,
    max_native_drift: float | None = 0.10,
    generated_at_utc: str | None = None,
    disjointness: Any | None = None,
    artifact_verification: Any | None = None,
    native_verdict_fpr: bool = False,
) -> TrustMap:
    """Build a Trust Map v2 for an input and its detector observations.

    Registry evidence informs the operating-condition dimensions. The
    supplied predictions and probes inform diversity and stability.
    Supporting evidence requires eligible records, matching split
    proofs, and verified artifacts.

    Args:
        conditions: Conditions of the analyzed input.
        predictions: Detector predictions for that input.
        registry: Optional registry containing validation evidence.
        robustness: Benign-variant stability observations.
        failure_count: Number of detector failures in the analysis.
        registry_verified: Optional status of the registry verification.
        now: Assessment time as an ISO-8601 datetime or date string, or a
            datetime. Naive values use UTC. Defaults to one current UTC
            instant for all predictions.
        max_age_days: Maximum age of qualifying evidence, in days.
        fpr_ceiling: Human false-positive upper bound required for support.
        max_native_drift: Finite, nonnegative maximum native score change,
            or ``None`` to omit the bound.
        generated_at_utc: Optional ISO-8601 timestamp with a UTC offset.
            When omitted, record the current UTC time.
        disjointness: Dataset split proof or proofs for the evidence records.
        artifact_verification: Artifact check results for the same records.
        native_verdict_fpr: Include the observed native rule in the
            false-positive assessment.

    Returns:
        The Trust Map with evidence states, applicability reasons, and
        limitations.

    Raises:
        TypeError: The conditions or failure count has an unsupported type.
        ValueError: A count, drift bound, timestamp, or evidence limit is invalid.
    """
    if not isinstance(conditions, InputConditions):
        raise TypeError("conditions must be an InputConditions instance.")
    if generated_at_utc is not None:
        _validate_generation_timestamp(generated_at_utc, "generated_at_utc")
    if isinstance(failure_count, bool) or not isinstance(failure_count, int):
        raise TypeError("failure_count must be an integer.")
    if failure_count < 0:
        raise ValueError("failure_count must be non-negative.")
    if max_native_drift is not None:
        try:
            bound = require_finite_number(max_native_drift, "max_native_drift")
        except OverflowError as exc:
            raise ValueError("max_native_drift must be a finite number or None.") from exc
        if bound < 0:
            raise ValueError("max_native_drift must be non-negative or None.")
    validate_assessment_policy(max_age_days, fpr_ceiling)
    assessment_time = _coerce_now(now)
    prediction_list = list(predictions)
    robustness_list = list(robustness)

    rows = coverage_for_predictions(
        prediction_list,
        conditions,
        registry=registry,
        now=assessment_time,
        max_age_days=max_age_days,
        fpr_ceiling=fpr_ceiling,
        disjointness=disjointness,
        artifact_verification=artifact_verification,
        native_verdict_fpr=native_verdict_fpr,
    )
    dimensions = [_aggregate_evidence_dimension(name, rows) for name in EVIDENCE_DIMENSIONS]
    dimensions.append(_diversity_dimension(prediction_list, failure_count))
    dimensions.append(_stability_dimension(robustness_list, max_native_drift=max_native_drift))

    limitations = [
        "Trust Map states describe evidence coverage, not probability of authorship.",
        "A supported state requires registered, held-out, evidence-grade validation "
        "slices; detector metadata alone can only produce partial coverage.",
        "Text-only detection cannot prove authorship.",
    ]
    if registry is None:
        limitations.append("No validation evidence registry was supplied.")
    elif not registry.records:
        limitations.append("The supplied validation evidence registry is empty.")
    if registry_verified is False:
        limitations.append("Evidence artifact verification failed.")

    if registry is None:
        registry_summary = {
            "registry_id": None,
            "record_count": 0,
            "verified": False,
            "verification_status": "not_checked",
        }
    else:
        summary = registry.summary()
        registry_summary = {
            "registry_id": summary["registry_id"],
            "record_count": summary["record_count"],
            "verified": bool(registry_verified),
            "verification_status": (
                "verified"
                if registry_verified is True
                else "failed"
                if registry_verified is False
                else "not_checked"
            ),
        }

    return TrustMap(
        schema=TRUST_SCHEMA,
        overall=_overall_state(dimensions),
        dimensions=dimensions,
        limitations=limitations,
        input_conditions=conditions.to_dict(),
        evidence_registry=registry_summary,
        coverage=_coverage_counts(dimensions),
        generated_at_utc=generated_at_utc or datetime.now(UTC).isoformat(),
    )


def build_trust_map(
    predictions: Iterable[DetectorPrediction],
    *,
    word_count: int,
    robustness: Iterable[Mapping[str, Any]] = (),
    failure_count: int = 0,
    conditions: InputConditions | None = None,
    registry: EvidenceRegistry | None = None,
    registry_verified: bool | None = None,
    now: datetime | str | None = None,
    max_age_days: int = DEFAULT_MAX_AGE_DAYS,
    fpr_ceiling: float = DEFAULT_FPR_CEILING,
    max_native_drift: float | None = 0.10,
    generated_at_utc: str | None = None,
    disjointness: Any | None = None,
    artifact_verification: Any | None = None,
) -> TrustMap:
    """Build a Trust Map using the compatibility interface.

    When full conditions are unavailable, the word count supplies the
    length band and the other input conditions remain unknown.

    Args:
        predictions: Detector predictions for the input.
        word_count: Number of words in the analyzed text.
        robustness: Benign-variant stability observations.
        failure_count: Number of detector failures in the analysis.
        conditions: Full input conditions, when available.
        registry: Optional registry containing validation evidence.
        registry_verified: Optional status of registry verification.
        now: Assessment time as an ISO-8601 datetime or date string, or a
            datetime. Naive values use UTC. Defaults to one current UTC
            instant for all predictions.
        max_age_days: Maximum age of qualifying evidence, in days.
        fpr_ceiling: Human false-positive upper bound required for support.
        max_native_drift: Finite, nonnegative maximum native score change,
            or ``None`` to omit the bound.
        generated_at_utc: Optional ISO-8601 timestamp with a UTC offset.
        disjointness: Dataset split proof or proofs for the evidence records.
        artifact_verification: Artifact check results for the same records.

    Returns:
        The Trust Map for the supplied or synthesized conditions.

    Raises:
        TypeError: The word count or another input has an unsupported type.
        ValueError: The word count is invalid, disagrees with the conditions,
            or another assessment input is invalid.
    """
    if conditions is None:
        if isinstance(word_count, bool) or not isinstance(word_count, int):
            raise TypeError("word_count must be an integer.")
        if word_count < 0:
            raise ValueError("word_count must be non-negative.")
        conditions = InputConditions(
            schema="textforensics.input-conditions/v1",
            language="und",
            language_confidence="unknown",
            script="unknown",
            word_count=word_count,
            char_count=0,
            length_band=length_band(word_count),
            domain_genre="unknown",
            domain_confidence="unknown",
            editing_regime="unknown",
            generator=None,
            human_population="unknown",
            declared={"source": "none", "fields": [], "values": {}},
            cues={"reason": "legacy_build_trust_map_without_conditions"},
            extraction_version="1",
        )
    elif conditions.word_count != word_count:
        raise ValueError("conditions.word_count does not match word_count.")
    return assess_trust_map(
        conditions,
        predictions,
        registry=registry,
        robustness=robustness,
        failure_count=failure_count,
        registry_verified=registry_verified,
        now=now,
        max_age_days=max_age_days,
        fpr_ceiling=fpr_ceiling,
        max_native_drift=max_native_drift,
        generated_at_utc=generated_at_utc,
        disjointness=disjointness,
        artifact_verification=artifact_verification,
    )


# ---------------------------------------------------------------------------
# Legacy capability-ledger view (v1)
# ---------------------------------------------------------------------------


def trust_map_from_capability_ledger(ledger: Any) -> TrustMap:
    """Build the legacy v1 Trust Map from capability claims.

    Args:
        ledger: The capability ledger providing claims and evidence links.

    Returns:
        A v1 Trust Map. Effective claims determine the states, with
        references and limitations retained for inspection.
    """
    from .policy import EvidenceTier, _claim_is_effective

    dimensions: list[TrustDimension] = []
    detector_capabilities: dict[str, set[str]] = {}
    for detector_id, claims in ledger.claims().items():
        capabilities: set[str] = set()
        for claim in claims:
            capabilities.add(claim.capability)
        detector_capabilities[detector_id] = capabilities

    resolver = getattr(ledger, "_evidence_resolver", None)
    for detector_id in sorted(detector_capabilities):
        claims = ledger.claims().get(detector_id, [])
        for capability in sorted(detector_capabilities[detector_id]):
            relevant = [claim for claim in claims if claim.capability == capability]
            effective = [
                claim
                for claim in relevant
                if _claim_is_effective(claim, evidence_resolver=resolver)
            ]
            evidence_refs: list[str] = []
            limitations: list[str] = []
            for claim in relevant:
                for reference in claim.evidence:
                    evidence_refs.append(reference.artifact)
                if claim.valid_until:
                    limitations.append(f"Claim for {claim.capability} expires {claim.valid_until}.")
            if not relevant:
                state = "unknown"
                reason = f"No capability claim registered for {detector_id}/{capability}."
            elif not effective:
                state = "unknown"
                reason = (
                    f"Capability '{capability}' for {detector_id} has "
                    "registered claims but none is currently effective "
                    "(expired, or VALIDATED without executed evidence)."
                )
            elif any(claim.tier == EvidenceTier.VALIDATED for claim in effective):
                state = "supported"
                reason = f"Capability '{capability}' for {detector_id} has VALIDATED-tier evidence."
            elif any(claim.tier == EvidenceTier.TOOL_BACKED for claim in effective):
                state = "partial"
                reason = f"Capability '{capability}' for {detector_id} is TOOL_BACKED."
            else:
                state = "partial"
                reason = (
                    f"Capability '{capability}' for {detector_id} is documented "
                    "but not machine-verifiable."
                )
            dimensions.append(
                TrustDimension(
                    dimension=_legacy_dimension_name(capability),
                    state=state,
                    reason=reason,
                    evidence_refs=list(dict.fromkeys(evidence_refs)),
                    limitations=limitations,
                )
            )

    if not dimensions:
        overall = "insufficient"
        limitations = [
            "No capability claims are registered in the ledger.",
            "Trust Map states describe evidence coverage, not probability of authorship.",
            "This is a legacy capability-claim view, not evidence-conditioned Trust Map v2.",
        ]
    else:
        unknown_count = sum(item.state == "unknown" for item in dimensions)
        out_of_scope_count = sum(item.state == "out_of_scope" for item in dimensions)
        partial_count = sum(item.state == "partial" for item in dimensions)
        if out_of_scope_count or unknown_count >= max(1, len(dimensions) // 2):
            overall = "insufficient"
        elif unknown_count or partial_count:
            overall = "mixed"
        else:
            overall = "strong"
        limitations = [
            "Trust Map states describe evidence coverage, not probability of authorship.",
            "This is a legacy capability-claim view, not evidence-conditioned Trust Map v2.",
        ]

    return TrustMap(
        schema=LEGACY_TRUST_SCHEMA,
        overall=overall,
        dimensions=dimensions,
        limitations=limitations,
    )


def _legacy_dimension_name(capability: str) -> str:
    """Map a legacy capability label onto a declared Trust Map dimension."""
    normalized = capability.replace(".", "_").lower()
    aliases = {
        "language": "language",
        "language_coverage": "language",
        "lang": "language",
        "length": "text_length",
        "length_robustness": "text_length",
        "text_length": "text_length",
        "domain": "domain_genre",
        "domain_genre": "domain_genre",
        "editing": "editing_revision",
        "editing_revision": "editing_revision",
        "generator": "generator_scope",
        "generator_scope": "generator_scope",
        "human_population": "human_population",
        "human_false_positive_evidence": "human_false_positive_evidence",
        "temporal_version_stability": "temporal_version_stability",
        "detector_diversity": "detector_diversity",
        "benign_stability": "benign_stability",
    }
    for prefix, dimension in aliases.items():
        if normalized == prefix or normalized.startswith(f"{prefix}_"):
            return dimension
    # Legacy claims that do not map to a declared dimension are represented as
    # unknown metadata rather than inventing a new Trust Map dimension.
    return "domain_genre"


__all__ = [
    "EVIDENCE_DIMENSIONS",
    "LEGACY_TRUST_SCHEMA",
    "LIVE_DIMENSIONS",
    "TRUST_DIMENSIONS",
    "TRUST_SCHEMA",
    "TRUST_SCHEMA_V3",
    "TRUST_STATES",
    "TRUST_STATES_V3",
    "TrustDimension",
    "TrustMap",
    "assess_trust_map",
    "build_trust_map",
    "trust_map_from_capability_ledger",
]
