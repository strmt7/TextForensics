"""Forensic bundle orchestration.

The bundle is a deterministic, portable record of:

* what each detector observed, in native units;
* which input conditions were observed or declared;
* which validation evidence registry was consulted;
* the resulting evidence-conditioned Trust Map;
* failures, provenance and explicit limitations.

Raw source text is never included.  A detector score is never promoted to a
probability without detector-local calibration provenance.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from copy import deepcopy
from dataclasses import dataclass, field
from datetime import UTC, datetime
from math import isfinite
from typing import TYPE_CHECKING, Any

from .analysis_input import AnalysisProfile, prepare_analysis_text
from .conditions import InputConditions, extract_conditions
from .consensus import family_balanced_consensus
from .detectors import (
    DETECTOR_EVIDENCE_SCHEMA,
    DETECTOR_SCHEMA_V1,
    DETECTOR_SCHEMA_V2,
    Detector,
    DetectorFailure,
    DetectorPrediction,
    detector_determinism,
    execute_detector,
    filter_detectors_by_policy,
)
from .evidence import (
    DEFAULT_FPR_CEILING,
    DEFAULT_MAX_AGE_DAYS,
    EvidenceAssessment,
    EvidenceProofs,
    EvidenceRegistry,
    _parse_iso8601,
    load_registry,
    require_verified_artifacts,
    split_proof_digest,
    validate_assessment_policy,
)
from .execution_policy import (
    CancellationToken,
    CompletenessAccounting,
    ExecutionPolicy,
    assert_execution_allowed,
)
from .features import benign_variants, text_counts
from .ledger import text_sha256, verify_ledger
from .trust import TrustMap, _validate_generation_timestamp, assess_trust_map

if TYPE_CHECKING:
    from .validation import ValidationRegistry

BUNDLE_SCHEMA = "textforensics.forensic-bundle/v2"
LEGACY_BUNDLE_SCHEMA = "textforensics.forensic-bundle/v1"


@dataclass(slots=True)
class VerdictIntegrity:
    """Legacy alpha diagnostic retained for migration only.

    The hand-weighted score/grade is not calibrated and must not be interpreted
    as the probability that a detector verdict is correct.  It is excluded
    from the default v2 bundle.
    """

    status: str
    grade: str
    score: float
    detector_count: int
    independent_families: int
    verdict_agreement: float | None
    calibrated_detector_count: int
    robustness_stability: float | None
    factors: list[str] = field(default_factory=list)


@dataclass(slots=True)
class ForensicBundle:
    schema: str
    generated_at_utc: str
    content_sha256: str
    input: dict[str, Any]
    input_conditions: dict[str, Any]
    detector_results: list[dict[str, Any]]
    detector_failures: list[dict[str, Any]]
    plugin_health: list[dict[str, Any]]
    detector_protocols: dict[str, Any]
    consensus: dict[str, Any]
    trust_map: dict[str, Any]
    robustness: dict[str, Any]
    provenance: dict[str, Any] | None
    evidence_registry: dict[str, Any]
    limitations: list[str]
    legacy: dict[str, Any] | None = None

    @property
    def verdict_integrity(self) -> dict[str, Any] | None:
        """Compatibility accessor for the deprecated alpha diagnostic."""
        if self.legacy is None:
            return None
        return self.legacy.get("verdict_integrity")

    def to_dict(self) -> dict[str, Any]:
        """Export the bundle in its documented wire format.

        Returns:
            Report fields and nested data that can be edited independently
            of the bundle and any other export.
        """
        payload = {
            "schema": self.schema,
            "generated_at_utc": self.generated_at_utc,
            "content_sha256": self.content_sha256,
            "input": self.input,
            "input_conditions": self.input_conditions,
            "detector_results": self.detector_results,
            "detector_failures": self.detector_failures,
            "plugin_health": self.plugin_health,
            "detector_protocols": self.detector_protocols,
            "consensus": self.consensus,
            "trust_map": self.trust_map,
            "robustness": self.robustness,
            "provenance": self.provenance,
            "evidence_registry": self.evidence_registry,
            "limitations": self.limitations,
            "legacy": self.legacy,
        }
        return deepcopy(payload)


def _robustness_for_detector(
    detector: Detector,
    text: str,
    original_prediction: DetectorPrediction,
    *,
    variants: Mapping[str, str] | None = None,
    policy: ExecutionPolicy | None = None,
    cancellation: CancellationToken | None = None,
) -> dict[str, Any]:
    """Run the benign-variant probes for one detector.

    Record verdict stability when every selected probe succeeds.
    Preserve the survivor-only ratio and its denominators for partial
    measurements. Preserve finite individual scores when their
    difference exceeds the numeric range and report the score range
    as unavailable.

    Args:
        detector: Adapter used for each variant.
        text: Input text used to derive variants when omitted.
        original_prediction: Existing observation for the original text.
        variants: Optional ordered mapping of probe names to input text.
        policy: Optional detector execution policy.
        cancellation: Optional cancellation token for the probe run.

    Returns:
        Per-probe measurements, failures, completeness counts, and ranges.
    """
    effective_policy = policy or ExecutionPolicy.default_local_only()
    if variants is None:
        variants = benign_variants(text)
    probes: dict[str, Any] = {}
    scores: list[float] = []
    labels: list[str] = []
    failures: list[dict[str, Any]] = []
    attempted = 0
    succeeded = 0
    abstained = 0
    failed = 0

    for name, variant in variants.items():
        assert_execution_allowed(effective_policy, cancellation=cancellation)
        attempted += 1
        if name == "original":
            prediction, failure = original_prediction, None
        else:
            prediction, failure = execute_detector(
                detector, variant, policy=effective_policy, cancellation=cancellation
            )
        if failure is not None:
            failed += 1
            failures.append({"probe": name, **failure.to_dict()})
            probes[name] = {"score": None, "verdict": "error"}
            continue
        if prediction is None:  # defensive: execute_detector pairs (prediction, None)
            raise ValueError("Detector returned neither a prediction nor a failure.")
        probes[name] = {
            "score": prediction.score,
            "verdict": prediction.verdict,
        }
        if prediction.verdict == "abstain":
            abstained += 1
        else:
            succeeded += 1
        if prediction.score is not None:
            scores.append(float(prediction.score))
        labels.append(prediction.verdict)

    accounting = CompletenessAccounting(
        selected=len(variants),
        attempted=attempted,
        succeeded=succeeded,
        abstained=abstained,
        failed=failed,
    )

    native_score_range = None
    if len(scores) >= 2:
        native_score_range = max(scores) - min(scores)
        if not isfinite(native_score_range):
            native_score_range = None

    verdict_stability_survivors = None
    if labels:
        verdict_stability_survivors = max(labels.count(label) for label in set(labels)) / len(
            labels
        )

    # Only a complete, fully successful probe set may claim stability.
    # Anything else keeps the survivor value visible but does not feed
    # the Trust Map.
    verdict_stability = (
        round(verdict_stability_survivors, 4)
        if verdict_stability_survivors is not None and accounting.support_eligible
        else None
    )

    return {
        "detector_id": str(getattr(detector, "detector_id", "unknown")),
        "native_score_range": (
            round(native_score_range, 6) if native_score_range is not None else None
        ),
        "score_range_semantics": (
            "Raw movement in this detector's native score units; "
            "not normalized and not comparable across detectors."
        ),
        "verdict_stability": verdict_stability,
        "verdict_stability_survivors": (
            round(verdict_stability_survivors, 4)
            if verdict_stability_survivors is not None
            else None
        ),
        "completeness": accounting.to_dict(),
        "probes": probes,
        "failures": failures,
    }


def _integrity(
    predictions: list[DetectorPrediction],
    word_count: int,
    robustness: list[dict[str, Any]],
) -> VerdictIntegrity:
    """Return the legacy alpha diagnostic for explicit migration callers."""
    families = {prediction.detector_family for prediction in predictions}
    consensus = family_balanced_consensus(predictions)
    agreement = consensus.family_agreement
    calibrated_families = sum(
        vote.calibrated_ai_probability is not None for vote in consensus.family_votes
    )
    stability_values = [
        float(row["verdict_stability"])
        for row in robustness
        if row.get("verdict_stability") is not None
    ]
    robustness_stability = (
        sum(stability_values) / len(stability_values) if stability_values else None
    )

    score = 0.0
    factors: list[str] = ["legacy_unvalidated_integrity_heuristic"]

    if word_count >= 250:
        score += 0.18
    elif word_count >= 100:
        score += 0.10
        factors.append("moderate_text_length")
    else:
        factors.append("short_text_limits_detector_evidence")

    if len(families) >= 3:
        score += 0.28
    elif len(families) == 2:
        score += 0.18
    else:
        score += 0.05
        factors.append("single_detector_family")

    if calibrated_families >= 2:
        score += 0.22
    elif calibrated_families == 1:
        score += 0.10
    else:
        factors.append("no_probability_calibration")

    if agreement is not None:
        score += 0.17 * agreement
        if agreement < 0.75:
            factors.append("detectors_disagree")
    else:
        factors.append("agreement_unavailable")

    if robustness_stability is not None:
        score += 0.15 * robustness_stability
        if robustness_stability < 0.9:
            factors.append("categorical_verdict_sensitive_to_benign_normalization")

    score = min(1.0, score)
    if score >= 0.85:
        grade = "A"
    elif score >= 0.70:
        grade = "B"
    elif score >= 0.52:
        grade = "C"
    elif score >= 0.35:
        grade = "D"
    else:
        grade = "INSUFFICIENT"

    return VerdictIntegrity(
        status="alpha_unvalidated_heuristic",
        grade=grade,
        score=round(score, 4),
        detector_count=len(predictions),
        independent_families=len(families),
        verdict_agreement=round(agreement, 4) if agreement is not None else None,
        calibrated_detector_count=calibrated_families,
        robustness_stability=(
            round(robustness_stability, 4) if robustness_stability is not None else None
        ),
        factors=factors,
    )


def _detector_protocol_summary(
    predictions: Iterable[DetectorPrediction],
) -> dict[str, Any]:
    normalized: list[str] = []
    schemas: set[str] = set()
    for prediction in predictions:
        schemas.add(prediction.schema)
        if prediction.normalized_from == DETECTOR_SCHEMA_V1:
            normalized.append(prediction.detector_id)
    return {
        "detector_result_schema": DETECTOR_SCHEMA_V2,
        "accepted_legacy_schemas": [DETECTOR_SCHEMA_V1],
        "evidence_schema": DETECTOR_EVIDENCE_SCHEMA,
        "normalized_from_tfdp1": sorted(set(normalized)),
        "observed_schemas": sorted(schemas),
    }


def _registry_summary(
    registry: EvidenceRegistry | None,
    *,
    verified: bool | None,
) -> dict[str, Any]:
    if registry is None:
        return {
            "registry_id": None,
            "record_count": 0,
            "verified": False,
            "verification_status": "not_supplied",
            "summary": None,
        }
    return {
        "registry_id": registry.registry_id,
        "record_count": len(registry.records),
        "verified": bool(verified),
        "verification_status": (
            "verified" if verified is True else "failed" if verified is False else "not_checked"
        ),
        "summary": registry.summary(),
    }


def _predictions_from_observations(
    observations: Iterable[Mapping[str, Any]],
    allowed_detectors: list[Detector],
    skipped_detectors: list[dict[str, str]],
) -> tuple[list[DetectorPrediction], list[DetectorFailure], list[Detector]]:
    """Rebuild predictions/failures from ``run_all_detectors`` rows.

    Fail closed: every row must be a mapping with a detector_id that
    belongs to the allowed set or the skipped set. A prediction row
    for a skipped detector, or any row for an unknown detector, raises
    :class:`ValueError`. Rows for skipped detectors are dropped: the
    policy refused that run, so there is no observation to reuse (in
    practice only ``RemoteNotConsented`` failure rows). Rebuilt
    predictions are re-validated against the detector contract, so a
    hand-crafted row cannot smuggle in an uncalibrated probability
    or an out-of-range value.
    """
    from dataclasses import fields as _dc_fields

    allowed = {str(d.detector_id): d for d in allowed_detectors}
    skipped_ids = {str(row.get("detector_id")) for row in skipped_detectors}
    prediction_fields = {f.name for f in _dc_fields(DetectorPrediction)}
    failure_fields = {f.name for f in _dc_fields(DetectorFailure)}
    predictions: list[DetectorPrediction] = []
    failures: list[DetectorFailure] = []
    successful: list[Detector] = []
    observed_ids: set[str] = set()
    for row in observations:
        if not isinstance(row, Mapping):
            raise ValueError("Observation rows must be mappings.")
        detector_id = row.get("detector_id")
        if not isinstance(detector_id, str) or not detector_id:
            raise ValueError("Observation row requires a detector_id.")
        if detector_id in skipped_ids:
            if row.get("failed") is True:
                continue  # policy-refused run: no observation exists
            raise ValueError(
                f"Observation for policy-skipped detector {detector_id!r} cannot be a prediction."
            )
        detector = allowed.get(detector_id)
        if detector is None:
            raise ValueError(f"Observation for unknown detector {detector_id!r}.")
        if detector_id in observed_ids:
            raise ValueError(f"Multiple observations for detector {detector_id!r}.")
        observed_ids.add(detector_id)
        try:
            if row.get("failed") is True:
                failures.append(
                    DetectorFailure(**{k: v for k, v in row.items() if k in failure_fields})
                )
            else:
                prediction = DetectorPrediction(
                    **{k: v for k, v in row.items() if k in prediction_fields}
                )
                prediction.validate(detector=detector)
                predictions.append(prediction)
                successful.append(detector)
        except TypeError as exc:
            raise ValueError(f"Observation for detector {detector_id!r} is incomplete.") from exc
    return predictions, failures, successful


def build_forensic_bundle(
    text: str,
    *,
    detectors: Iterable[Detector] | None = None,
    ledger_path: str | None = None,
    registry: EvidenceRegistry | None = None,
    registry_path: str | None = None,
    declared_conditions: Mapping[str, Any] | None = None,
    verify_evidence: bool = False,
    evidence_root: str | None = None,
    deterministic: bool = False,
    fixed_timestamp: str | None = None,
    include_legacy: bool = False,
    trust_max_age_days: int | None = None,
    trust_fpr_ceiling: float | None = None,
    execution_policy: ExecutionPolicy | None = None,
    cancellation: CancellationToken | None = None,
    disjointness: EvidenceProofs | None = None,
    evidence_as_of: datetime | str | None = None,
    observations: Iterable[Mapping[str, Any]] | None = None,
    analysis_profile: AnalysisProfile | None = None,
    validation_registry: ValidationRegistry | None = None,
    validation_detector_id: str | None = None,
    longitudinal: Mapping[str, Any] | None = None,
) -> ForensicBundle:
    """Build a forensic report with detector and evidence provenance.

    If base observations were already collected, supply one prediction or
    failure row per detector. Robustness probes still measure the other
    variants. Observations must correspond to input already prepared for
    the requested analysis profile.

    Args:
        text: Non-empty text to analyze.
        detectors: Detector instances to run. The default uses the configured
            detector registry.
        ledger_path: Optional local provenance ledger to verify and summarize.
        registry: Evidence registry used by the original Trust Map.
        registry_path: Path to that registry, as an alternative to passing
            the loaded registry.
        declared_conditions: Caller-provided conditions used during input
            condition extraction.
        verify_evidence: Check the original registry's referenced artifacts
            before using its evidence.
        evidence_root: Directory used to resolve those artifact references.
        deterministic: Use a fixed report timestamp and deterministic output
            conventions.
        fixed_timestamp: Optional ISO-8601 report timestamp with a UTC
            offset, used in deterministic mode. Its spelling is preserved.
        include_legacy: Include legacy heuristic compatibility fields.
        trust_max_age_days: Positive integer age limit in days for evidence
            from the original registry.
        trust_fpr_ceiling: Human false-positive ceiling in (0, 1] for v2
            assessments or [0, 1] for v3 assessments.
        execution_policy: Allowed detector execution and probe budget.
            The default keeps execution local.
        cancellation: Optional caller-provided cancellation token.
        disjointness: Split proofs supplied with the original registry's
            evidence.
        evidence_as_of: Assessment date or time for either registry.
            Dates and naive datetimes use UTC. If omitted, assess at the
            report generation time.
        observations: Base detector predictions and failure rows collected
            by the caller for the prepared text.
        analysis_profile: Representation to analyze, such as
            ``canonical-lf/v1`` to normalize line endings before scoring.
        validation_registry: Registry used to derive a v3 Trust Map.
        validation_detector_id: Detector assessed against that registry.
            Required when the registry applies to a selection with several
            available detectors.
        longitudinal: Matching probe summary used for longitudinal evidence
            in the v3 Trust Map.

    Returns:
        A forensic bundle with observations, trust assessment, provenance,
        and analysis limitations.

    Raises:
        ValueError: Inputs, detector IDs, observation rows, evidence options,
            or the combination of registry options are invalid.
        TypeError: The v3 false-positive ceiling is not numeric.
    """
    if not isinstance(text, str) or not text.strip():
        raise ValueError("Text must not be empty.")
    prepared_text = prepare_analysis_text(text, analysis_profile)
    if observations is not None and prepared_text != text:
        raise ValueError("Precomputed observations require text prepared for the analysis profile.")
    text = prepared_text
    if registry is not None and registry_path is not None:
        raise ValueError("Pass registry or registry_path, not both.")
    if deterministic and fixed_timestamp is not None:
        _validate_generation_timestamp(fixed_timestamp, "fixed_timestamp")
    if registry_path is not None:
        registry = load_registry(registry_path)
    if validation_registry is not None and (
        registry is not None
        or verify_evidence
        or evidence_root is not None
        or disjointness is not None
        or trust_max_age_days is not None
    ):
        raise ValueError("Choose one registry and its corresponding evidence options.")
    if validation_registry is None and (
        validation_detector_id is not None or longitudinal is not None
    ):
        raise ValueError("A validation detector or probe summary requires a validation registry.")
    if evidence_as_of is not None:
        if registry is None and validation_registry is None:
            raise ValueError("evidence_as_of requires an evidence registry.")
        if isinstance(evidence_as_of, datetime):
            evidence_as_of = evidence_as_of.isoformat()
        try:
            evidence_as_of = _parse_iso8601(evidence_as_of, "evidence_as_of").isoformat()
        except OverflowError as exc:
            raise ValueError("evidence_as_of must represent a UTC timestamp.") from exc
    if validation_registry is None and (
        trust_max_age_days is not None or trust_fpr_ceiling is not None
    ):
        try:
            validate_assessment_policy(
                DEFAULT_MAX_AGE_DAYS if trust_max_age_days is None else trust_max_age_days,
                DEFAULT_FPR_CEILING if trust_fpr_ceiling is None else trust_fpr_ceiling,
            )
        except OverflowError as exc:
            raise ValueError("fpr_ceiling must be finite.") from exc
    elif validation_registry is not None and trust_fpr_ceiling is not None:
        from .validation import _validate_fpr_ceiling

        _validate_fpr_ceiling(trust_fpr_ceiling)

    # Shared execution boundary (IF-01/IF-03): default local-only, explicit
    # remote consent, stop checked here and before every detector/probe.
    effective_policy = execution_policy or ExecutionPolicy.default_local_only()
    assert_execution_allowed(effective_policy, cancellation=cancellation)
    conditions: InputConditions = extract_conditions(text, declared=declared_conditions)

    registry_verified: bool | None = None
    artifact_verification: Any | None = None
    if verify_evidence:
        if registry is None:
            raise ValueError("verify_evidence requires a registry.")
        verification = require_verified_artifacts(registry, evidence_root or ".")
        registry_verified = verification.verified
        artifact_verification = verification

    if detectors is None:
        # Resolved at call time (not bound at import) so the canonical
        # registry is always consulted.
        from .detectors import discover_detector_registry

        discovered = discover_detector_registry()
        detector_list = list(discovered.detectors.values())
        plugin_health = [row.to_dict() for row in discovered.plugin_health]
    else:
        detector_list = list(detectors)
        plugin_health = []

    if not detector_list:
        raise ValueError("No detectors are configured.")

    # A consented remote ID that is not among the selected detectors is
    # a misconfiguration, not a silent no-op.
    configured_ids = {d.detector_id for d in detector_list}
    if len(configured_ids) != len(detector_list):
        raise ValueError("Configured detector IDs must be unique.")
    effective_policy.resolve_against(configured_ids)
    detector_list, skipped_detectors = filter_detectors_by_policy(detector_list, effective_policy)
    validation_detector = None
    if validation_registry is not None:
        if validation_detector_id is None and len(detector_list) == 1:
            validation_detector = detector_list[0]
        else:
            validation_detector = next(
                (
                    detector
                    for detector in detector_list
                    if detector.detector_id == validation_detector_id
                ),
                None,
            )
        if validation_detector is None:
            raise ValueError("Select one available detector for the validation registry.")

    predictions: list[DetectorPrediction] = []
    failures: list[DetectorFailure] = []
    successful_detectors: list[Detector] = []

    if observations is not None:
        # A stop raised between collection and bundle build refuses
        # the bundle, exactly as it refuses a fresh detector run.
        assert_execution_allowed(effective_policy, cancellation=cancellation)
        predictions, failures, successful_detectors = _predictions_from_observations(
            observations, detector_list, skipped_detectors
        )
    else:
        for detector in detector_list:
            assert_execution_allowed(effective_policy, cancellation=cancellation)
            prediction, failure = execute_detector(
                detector, text, policy=effective_policy, cancellation=cancellation
            )
            if prediction is not None:
                predictions.append(prediction)
                successful_detectors.append(detector)
            if failure is not None:
                failures.append(failure)

    variants = benign_variants(text) if predictions else None
    robustness = [
        _robustness_for_detector(
            detector,
            text,
            prediction,
            variants=variants,
            policy=effective_policy,
            cancellation=cancellation,
        )
        for detector, prediction in zip(successful_detectors, predictions, strict=True)
    ]
    counts = text_counts(text, word_count=conditions.word_count)
    provenance = verify_ledger(ledger_path) if ledger_path else {}
    provenance = {
        **provenance,
        "execution_policy": effective_policy.to_dict(),
    }
    if skipped_detectors:
        provenance["skipped_detectors"] = skipped_detectors
    consensus = family_balanced_consensus(predictions)

    if deterministic:
        generated_at_utc = fixed_timestamp or "1970-01-01T00:00:00+00:00"
    else:
        generated_at_utc = datetime.now(UTC).isoformat()

    trust_kwargs: dict[str, Any] = {}
    if trust_max_age_days is not None:
        trust_kwargs["max_age_days"] = trust_max_age_days
    if trust_fpr_ceiling is not None:
        trust_kwargs["fpr_ceiling"] = trust_fpr_ceiling
    if disjointness is not None:
        trust_kwargs["disjointness"] = disjointness
    if artifact_verification is not None:
        trust_kwargs["artifact_verification"] = artifact_verification
    registry_summary = _registry_summary(registry, verified=registry_verified)
    if registry is not None:
        as_of = generated_at_utc if evidence_as_of is None else evidence_as_of
        assessment = EvidenceAssessment(
            assessed_at_utc=as_of,
            max_age_days=DEFAULT_MAX_AGE_DAYS if trust_max_age_days is None else trust_max_age_days,
            fpr_ceiling=DEFAULT_FPR_CEILING if trust_fpr_ceiling is None else trust_fpr_ceiling,
            requires_artifact_verification=verify_evidence,
            split_proof_sha256=split_proof_digest(disjointness),
        )
        trust_kwargs["now"] = assessment.assessed_at_utc
        trust_kwargs["native_verdict_fpr"] = assessment.native_verdict_fpr
        registry_summary["assessment"] = assessment.to_dict()
    if validation_detector is None or validation_registry is None:
        trust_map: TrustMap = assess_trust_map(
            conditions,
            predictions,
            registry=registry,
            robustness=robustness,
            failure_count=len(failures),
            registry_verified=registry_verified,
            generated_at_utc=generated_at_utc,
            **trust_kwargs,
        )
    else:
        from .validation import (
            VALIDATION_DERIVATION_SCHEMA,
            VALIDATION_DERIVATION_V3,
            derive_trust_map,
        )

        trust_map = derive_trust_map(
            conditions,
            validation_registry,
            detector_id=validation_detector.detector_id,
            detector_version=validation_detector.detector_version,
            now=generated_at_utc if evidence_as_of is None else evidence_as_of,
            fpr_ceiling=DEFAULT_FPR_CEILING if trust_fpr_ceiling is None else trust_fpr_ceiling,
            predictions=predictions,
            robustness=robustness,
            failure_count=len(failures),
            longitudinal=longitudinal,
            derivation_schema=(
                VALIDATION_DERIVATION_V3
                if longitudinal is not None and "last_run_at_utc" in longitudinal
                else VALIDATION_DERIVATION_SCHEMA
            ),
        )
        registry_summary = dict(trust_map.evidence_registry or {})

    # Strip runtime_ms from detector output in deterministic mode.
    if deterministic:
        detector_results = [
            {key: value for key, value in prediction.to_dict().items() if key != "runtime_ms"}
            for prediction in predictions
        ]
        detector_failures = [
            {key: value for key, value in failure.to_dict().items() if key != "runtime_ms"}
            for failure in failures
        ]
        for row in robustness:
            row["failures"] = [
                {key: value for key, value in item.items() if key != "runtime_ms"}
                for item in row["failures"]
            ]
    else:
        detector_results = [prediction.to_dict() for prediction in predictions]
        detector_failures = [failure.to_dict() for failure in failures]

    # Record each detector's determinism declaration at analysis time,
    # so the sealer can declare it without re-running the detector.
    # A detector that declares nothing records "unknown".
    for detector, row in zip(successful_detectors, detector_results, strict=True):
        value, reason = detector_determinism(detector)
        row["determinism"] = value
        row["determinism_reason"] = reason

    limitations = [
        (
            "Text-only detector evidence is not proof of authorship. False "
            "positives and false negatives remain possible."
        ),
        (
            "Detector-native scores are not treated as comparable probabilities "
            "unless explicit calibration evidence exists."
        ),
        ("The Trust Map describes evidence coverage; it is not an authorship probability."),
        (
            "A Trust Map 'supported' state requires registered, held-out, "
            "evidence-grade validation slices for this input regime."
        ),
    ]
    if failures:
        limitations.append(
            f"{len(failures)} configured detector(s) failed and were excluded from consensus."
        )
    if skipped_detectors:
        limitations.append(
            f"{len(skipped_detectors)} discovered detector(s) skipped by the "
            "execution policy (remote use not consented)."
        )
    incomplete_robustness = [
        row for row in robustness if not row.get("completeness", {}).get("support_eligible", False)
    ]
    if incomplete_robustness:
        limitations.append(
            "Benign-probe stability is incomplete for "
            f"{len(incomplete_robustness)} detector(s); partial measurements "
            "remain visible with their denominators in robustness.completeness "
            "and do not support a stability claim."
        )
    if registry is None and validation_registry is None:
        limitations.append(
            "No validation evidence registry was supplied; evidence dimensions cannot be supported."
        )
    if include_legacy:
        limitations.append(
            "legacy.verdict_integrity is a deprecated alpha heuristic retained for migration; "
            "it is not a validated trust score."
        )

    legacy = None
    if include_legacy:
        legacy = {
            "verdict_integrity": _integrity_dict(
                predictions,
                counts["word_count"],
                robustness,
            ),
            "deprecated": True,
        }

    input_metadata: dict[str, Any] = {**counts, "raw_text_included": False}
    if analysis_profile is not None:
        input_metadata["analysis_profile"] = analysis_profile

    return ForensicBundle(
        schema=BUNDLE_SCHEMA,
        generated_at_utc=generated_at_utc,
        content_sha256=text_sha256(text),
        input=input_metadata,
        input_conditions=conditions.to_dict(),
        detector_results=detector_results,
        detector_failures=detector_failures,
        plugin_health=plugin_health,
        detector_protocols=_detector_protocol_summary(predictions),
        consensus=consensus.to_dict(),
        trust_map=trust_map.to_dict(),
        robustness={"detectors": robustness},
        provenance=provenance,
        evidence_registry=registry_summary,
        limitations=limitations,
        legacy=legacy,
    )


def _integrity_dict(
    predictions: list[DetectorPrediction],
    word_count: int,
    robustness: list[dict[str, Any]],
) -> dict[str, Any]:
    integrity = _integrity(predictions, word_count, robustness)
    return {
        "status": integrity.status,
        "grade": integrity.grade,
        "score": integrity.score,
        "detector_count": integrity.detector_count,
        "independent_families": integrity.independent_families,
        "verdict_agreement": integrity.verdict_agreement,
        "calibrated_detector_count": integrity.calibrated_detector_count,
        "robustness_stability": integrity.robustness_stability,
        "factors": integrity.factors,
    }
