"""Standalone MCP tool implementations for TextForensics.

Each function accepts a JSON-serialisable dict and returns a JSON-serialisable
dict.  They are deliberately independent of the MCP runtime so they can be
unit-tested in isolation.
"""

from __future__ import annotations

from typing import Any

from . import constants
from .benchmark import (
    DatasetFingerprint,
    check_disjointness,
)
from .benchmark import (
    fingerprint_dataset as _fingerprint_dataset,
)
from .observatory import DriftObservatory
from .policy import (
    CapabilityClaim,
    CapabilityLedger,
    EvidenceLabel,
    EvidenceRef,
    EvidenceTier,
    validate_claim,
)
from .verify import verify_case_file_combined

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _error_response(error: str, exit_code: int) -> dict[str, Any]:
    return {
        "success": False,
        "error": error,
        "exit_code": exit_code,
    }


def _ok_response(
    payload: dict[str, Any] | None = None, exit_code: int = constants.EXIT_OK
) -> dict[str, Any]:
    result = {"success": True, "exit_code": exit_code}
    if payload:
        result.update(payload)
    return result


# ---------------------------------------------------------------------------
# Capability Ledger tools
# ---------------------------------------------------------------------------


def capability_register(params: dict[str, Any]) -> dict[str, Any]:
    """Prepare a capability claim and report evidence issues.

    Args:
        params: Detector ID, capability name, and an evidence tier
            (``readable``, ``tool_backed``, or ``validated``). Optional
            fields provide evidence references or an ISO expiry date.
            Each reference has a label, tier, artifact and optional detail.

    Returns:
        The serialized claim, validation issues and exit code, or a
        structured input error.
    """
    try:
        detector_id = params["detector_id"]
        capability = params["capability"]
        tier = EvidenceTier(params["tier"])
    except (KeyError, ValueError, TypeError) as exc:
        return _error_response(f"Invalid input: {exc}", constants.EXIT_ERROR)

    if not isinstance(detector_id, str) or not isinstance(capability, str):
        return _error_response("detector_id and capability must be strings", constants.EXIT_ERROR)

    evidence_entries = params.get("evidence", [])
    if not isinstance(evidence_entries, list):
        return _error_response("evidence must be a list", constants.EXIT_ERROR)
    evidence = []
    for e in evidence_entries:
        try:
            evidence.append(
                EvidenceRef(
                    label=EvidenceLabel(e["label"]),
                    tier=EvidenceTier(e["tier"]),
                    artifact=e["artifact"],
                    detail=e.get("detail"),
                )
            )
        except (KeyError, ValueError, TypeError) as exc:
            return _error_response(f"Invalid evidence entry: {exc}", constants.EXIT_ERROR)

    claim = CapabilityClaim(
        detector_id=detector_id,
        capability=capability,
        tier=tier,
        evidence=evidence,
        valid_until=params.get("valid_until"),
    )

    issues = validate_claim(claim)
    response: dict[str, Any] = {
        "success": True,
        "claim": {
            "detector_id": claim.detector_id,
            "capability": claim.capability,
            "tier": claim.tier.value,
            "evidence": [
                {
                    "label": e.label.value,
                    "tier": e.tier.value,
                    "artifact": e.artifact,
                    "detail": e.detail,
                }
                for e in claim.evidence
            ],
            "valid_until": claim.valid_until,
        },
        "issues": issues,
    }

    if issues:
        response["exit_code"] = constants.EXIT_INCOMPLETE
    else:
        response["exit_code"] = constants.EXIT_OK

    return response


def capability_check(params: dict[str, Any]) -> dict[str, Any]:
    """Check the current effective capability claim.

    Args:
        params: Serialized capability ledger, detector ID and capability
            name.

    Returns:
        The effective tier and validation status. An absent effective
        claim returns a downgraded result. Invalid input returns an error.
    """
    ledger_data = params.get("ledger")
    if not isinstance(ledger_data, dict):
        return _error_response("ledger must be a dict", constants.EXIT_ERROR)

    try:
        ledger = CapabilityLedger.from_dict(ledger_data)
    except (AttributeError, KeyError, TypeError, ValueError) as exc:
        return _error_response(f"Invalid ledger: {exc}", constants.EXIT_ERROR)

    detector_id = params.get("detector_id", "")
    capability = params.get("capability", "")
    if not isinstance(detector_id, str) or not isinstance(capability, str):
        return _error_response("detector_id and capability must be strings", constants.EXIT_ERROR)

    claim = ledger.get(detector_id, capability)
    if claim is None:
        registered = any(
            item.capability == capability for item in ledger.claims().get(detector_id, ())
        )
        return _ok_response(
            {
                "detector_id": detector_id,
                "capability": capability,
                "is_validated": False,
                "tier": None,
                "reason": "registered claim is ineffective"
                if registered
                else "no claim registered",
            },
            constants.EXIT_DOWNGRADED,
        )

    is_validated = claim.tier == EvidenceTier.VALIDATED
    return _ok_response(
        {
            "detector_id": detector_id,
            "capability": capability,
            "is_validated": is_validated,
            "tier": claim.tier.value,
            "evidence_count": len(claim.evidence),
            "valid_until": claim.valid_until,
        },
        constants.EXIT_OK if is_validated else constants.EXIT_DOWNGRADED,
    )


def capability_list(params: dict[str, Any]) -> dict[str, Any]:
    """List claims present in a capability ledger.

    Args:
        params: Serialized ledger and optional detector ID filter.

    Returns:
        Claims grouped by detector ID with their evidence counts and
        declared expiry dates, or a structured input error.
    """
    ledger_data = params.get("ledger")
    if not isinstance(ledger_data, dict):
        return _error_response("ledger must be a dict", constants.EXIT_ERROR)

    try:
        ledger = CapabilityLedger.from_dict(ledger_data)
    except (AttributeError, KeyError, TypeError, ValueError) as exc:
        return _error_response(f"Invalid ledger: {exc}", constants.EXIT_ERROR)

    detector_filter = params.get("detector_id")
    if detector_filter is not None and not isinstance(detector_filter, str):
        return _error_response("detector_id must be a string", constants.EXIT_ERROR)

    result = {}
    for det_id, claims in ledger.claims().items():
        if detector_filter and det_id != detector_filter:
            continue
        result[det_id] = [
            {
                "capability": c.capability,
                "tier": c.tier.value,
                "evidence_count": len(c.evidence),
                "valid_until": c.valid_until,
            }
            for c in claims
        ]

    return _ok_response({"claims": result})


# ---------------------------------------------------------------------------
# Verify tool
# ---------------------------------------------------------------------------


def verify_case_file(params: dict[str, Any]) -> dict[str, Any]:
    """Run both checks against a decoded case file.

    Args:
        params: Object containing the parsed ``case_file`` JSON object.

    Returns:
        The independent replay and primary case results, combined
        validity, and diagnostic errors.
    """
    try:
        case_payload = params["case_file"]
    except (KeyError, TypeError):
        return _error_response("Missing required key: case_file", constants.EXIT_ERROR)

    if not isinstance(case_payload, dict):
        return _error_response("case_file must be a JSON object", constants.EXIT_ERROR)

    # One entry point runs both verification paths and requires both to
    # pass; the per-path sub-results are kept in the response.
    combined = verify_case_file_combined(case_payload)
    overall_valid = combined["valid"]

    return {
        "success": True,
        "exit_code": constants.EXIT_OK if overall_valid else constants.EXIT_DOWNGRADED,
        "overall_valid": overall_valid,
        "nversion_replay": combined["nversion"],
        "casefile_verify": combined["primary"],
        "errors": combined["errors"],
    }


# ---------------------------------------------------------------------------
# Drift tools
# ---------------------------------------------------------------------------


def drift_snapshot(params: dict[str, Any]) -> dict[str, Any]:
    """Take a detector drift snapshot from observations.

    Args:
        params: A drift ``corpus`` and normalized ``observations``. Optional
            keys supply recorded ``failures``, an ISO ``taken_at`` timestamp,
            a ``snapshot_id``, a ``label``, and selected ``detector_ids``.

    Returns:
        A tool response with the new ``snapshot`` or an input error.
    """
    try:
        corpus = params["corpus"]
        observations = params["observations"]
    except (KeyError, TypeError):
        return _error_response(
            "Missing required keys: corpus and observations", constants.EXIT_ERROR
        )

    try:
        observatory = DriftObservatory(corpus=corpus)
    except (ValueError, TypeError) as exc:
        return _error_response(f"Invalid corpus: {exc}", constants.EXIT_ERROR)

    try:
        snapshot = observatory.snapshot_from_observations(
            observations,
            failures=params.get("failures") or [],
            taken_at=params.get("taken_at"),
            snapshot_id=params.get("snapshot_id"),
            label=params.get("label"),
            detector_ids=params.get("detector_ids"),
        )
    except (ValueError, TypeError) as exc:
        return _error_response(f"Snapshot error: {exc}", constants.EXIT_ERROR)

    return _ok_response({"snapshot": snapshot})


def drift_compare(params: dict[str, Any]) -> dict[str, Any]:
    """Compare two drift snapshots.

    Args:
        params: The drift ``corpus`` and its ``baseline`` and ``current``
            snapshot objects.

    Returns:
        A tool response with the comparison ``report`` or an input error.
        The exit code distinguishes drift and incomplete comparisons.
    """
    try:
        corpus = params["corpus"]
        baseline = params["baseline"]
        current = params["current"]
    except (KeyError, TypeError):
        return _error_response(
            "Missing required keys: corpus, baseline and current", constants.EXIT_ERROR
        )

    try:
        observatory = DriftObservatory(corpus=corpus)
    except (ValueError, TypeError) as exc:
        return _error_response(f"Invalid corpus: {exc}", constants.EXIT_ERROR)

    try:
        report = observatory.compare_snapshots(baseline, current)
    except (ValueError, TypeError) as exc:
        return _error_response(f"Comparison error: {exc}", constants.EXIT_ERROR)

    return _ok_response({"report": report}, _drift_exit_code(report))


def drift_report(params: dict[str, Any]) -> dict[str, Any]:
    """Compare the first and last entries in an ordered snapshot history.

    Args:
        params: The drift ``corpus`` and at least two ``snapshots`` in the
            order supplied by the caller. The operation validates each entry.

    Returns:
        A tool response with the ``report``, snapshot count and both endpoint
        IDs, or an input error. The exit code reflects the comparison outcome.
    """
    try:
        corpus = params["corpus"]
        snapshots = params["snapshots"]
    except (KeyError, TypeError):
        return _error_response("Missing required keys: corpus and snapshots", constants.EXIT_ERROR)

    if not isinstance(snapshots, list) or len(snapshots) < 2:
        return _error_response(
            "At least two snapshots are required for a drift report", constants.EXIT_ERROR
        )

    try:
        observatory = DriftObservatory(corpus=corpus)
    except (ValueError, TypeError) as exc:
        return _error_response(f"Invalid corpus: {exc}", constants.EXIT_ERROR)

    # Load all snapshots into the observatory
    for snap in snapshots:
        try:
            observatory.add_snapshot(snap)
        except (ValueError, TypeError) as exc:
            return _error_response(f"Failed to load snapshot: {exc}", constants.EXIT_ERROR)

    # Compare first (baseline) and last (current)
    try:
        report = observatory.compare_snapshots(snapshots[0], snapshots[-1])
    except (ValueError, TypeError) as exc:
        return _error_response(f"Comparison error: {exc}", constants.EXIT_ERROR)

    return _ok_response(
        {
            "report": report,
            "snapshot_count": len(snapshots),
            "baseline_snapshot_id": snapshots[0].get("snapshot_id"),
            "current_snapshot_id": snapshots[-1].get("snapshot_id"),
        },
        _drift_exit_code(report),
    )


def _drift_exit_code(report: dict[str, Any]) -> int:
    """Map a drift comparison's overall status to a tool exit code.

    Args:
        report: Drift comparison with its overall status.

    Returns:
        Incomplete for unavailable comparisons, downgraded when drift is
        detected, or success for other statuses.
    """
    status = report.get("overall", {}).get("status")
    if status in constants.DRIFT_INCOMPLETE_STATES:
        return constants.EXIT_INCOMPLETE
    if status == "drift_detected":
        return constants.EXIT_DOWNGRADED
    return constants.EXIT_OK


# ---------------------------------------------------------------------------
# Benchmark fingerprint tools
# ---------------------------------------------------------------------------


def fingerprint_dataset(params: dict[str, Any]) -> dict[str, Any]:
    """Fingerprint a local JSON Lines dataset.

    Args:
        params: The local JSONL ``path`` and dataset ``name``. Optional
            keys are ``version`` (default ``1.0.0``), ``split`` (default
            ``test``), ``filters`` metadata, ``strict`` (default true), and
            ``include_text`` (default false). Set ``include_text`` to bind
            both labels and text to each sample digest.

    Returns:
        A tool response with the serialized ``fingerprint`` or an input error.
    """
    try:
        path = params["path"]
        name = params["name"]
    except (KeyError, TypeError):
        return _error_response("Missing required keys: path and name", constants.EXIT_ERROR)

    try:
        fp = _fingerprint_dataset(
            path=path,
            name=name,
            version=params.get("version", "1.0.0"),
            split=params.get("split", "test"),
            filters=params.get("filters"),
            strict=params.get("strict", True),
            include_text=params.get("include_text", False),
        )
    except (FileNotFoundError, ValueError, TypeError, OSError) as exc:
        return _error_response(f"Fingerprint error: {exc}", constants.EXIT_ERROR)

    return _ok_response({"fingerprint": fp.to_dict()})


def check_contamination(params: dict[str, Any]) -> dict[str, Any]:
    """Verify two dataset fingerprints and compare their sample hashes.

    Args:
        params: Local JSONL paths in ``dataset1_path`` and ``dataset2_path``
            and their serialized ``fingerprint1`` and ``fingerprint2``.
            ``strict`` controls strict JSONL parsing and defaults to true.

    Returns:
        A tool response with the ``contamination_check`` or an input error.
        Shared samples or fingerprint verification problems downgrade the
        result. Use ``prove_disjointness`` for a source-group proof.
    """
    try:
        path1 = params["dataset1_path"]
        fp1_data = params["fingerprint1"]
        path2 = params["dataset2_path"]
        fp2_data = params["fingerprint2"]
    except (KeyError, TypeError):
        return _error_response(
            "Missing required keys: dataset1_path, fingerprint1, dataset2_path, fingerprint2",
            constants.EXIT_ERROR,
        )

    if not isinstance(fp1_data, dict) or not isinstance(fp2_data, dict):
        return _error_response("fingerprints must be dicts", constants.EXIT_ERROR)

    try:
        fp1 = DatasetFingerprint.from_dict(fp1_data)
        fp2 = DatasetFingerprint.from_dict(fp2_data)
    except (ValueError, TypeError) as exc:
        return _error_response(f"Invalid fingerprint: {exc}", constants.EXIT_ERROR)

    try:
        result = check_disjointness(
            path1,
            fp1,
            path2,
            fp2,
            strict=params.get("strict", True),
        )
    except (FileNotFoundError, ValueError, TypeError, OSError) as exc:
        return _error_response(f"Contamination check error: {exc}", constants.EXIT_ERROR)

    is_contaminated = not result["disjoint"]
    return _ok_response(
        {"contamination_check": result},
        constants.EXIT_DOWNGRADED if is_contaminated else constants.EXIT_OK,
    )


# ---------------------------------------------------------------------------
# Result Codec tools
# ---------------------------------------------------------------------------


def result_encode(params: dict[str, Any]) -> dict[str, Any]:
    """Encode a forensic result with schema validation.

    Args:
        params: Result object ``data`` and the named ``schema``, such as
            ``forensic-bundle``. ``canonical`` selects canonical JSON and
            ``validate`` enables schema validation. Both default to true.

    Returns:
        A tool response with the ``encoded`` JSON and its UTF-8 byte count
        in ``size_bytes``, or an encoding error.
    """
    try:
        data = params["data"]
        schema = params["schema"]
    except (KeyError, TypeError):
        return _error_response("Missing required keys: data and schema", constants.EXIT_ERROR)

    if not isinstance(data, dict):
        return _error_response("data must be a JSON object", constants.EXIT_ERROR)

    try:
        canonical = params.get("canonical", True)
        validate = params.get("validate", True)

        from .result_codec import CodecConfig, CodecError, ResultCodec

        config = CodecConfig(
            canonical_json=canonical,
            validate_on_encode=validate,
            validate_on_decode=False,
        )
        codec = ResultCodec(config)
        encoded = codec.encode(data, schema)

        return _ok_response(
            {
                "encoded": encoded.decode("utf-8"),
                "size_bytes": len(encoded),
            }
        )
    except CodecError as exc:
        return _error_response(f"Encoding error: {exc}", constants.EXIT_ERROR)
    except (ValueError, TypeError) as exc:
        return _error_response(f"Encoding error: {exc}", constants.EXIT_ERROR)


def result_decode(params: dict[str, Any]) -> dict[str, Any]:
    """Decode a forensic result with schema validation.

    Args:
        params: ``encoded`` JSON as a string or UTF-8 bytes and its named
            ``schema``. ``validate`` enables schema validation and defaults
            to true. ``strict_version`` rejects unknown versions and defaults
            to false. MCP clients supply the JSON as a string.

    Returns:
        A tool response with the ``decoded`` object and its schema marker,
        or an error. A migration error has a downgraded exit code.
    """
    try:
        encoded = params["encoded"]
        schema = params["schema"]
    except (KeyError, TypeError):
        return _error_response("Missing required keys: encoded and schema", constants.EXIT_ERROR)

    if isinstance(encoded, str):
        encoded = encoded.encode("utf-8")
    elif not isinstance(encoded, bytes):
        return _error_response("encoded must be string or bytes", constants.EXIT_ERROR)

    try:
        validate = params.get("validate", True)
        strict_version = params.get("strict_version", False)

        from .result_codec import CodecConfig, CodecError, ResultCodec, VersionMigrationError

        config = CodecConfig(
            validate_on_encode=False,
            validate_on_decode=validate,
            strict_version=strict_version,
        )
        codec = ResultCodec(config)
        decoded = codec.decode(encoded, schema)

        return _ok_response(
            {
                "decoded": decoded,
                "schema": decoded.get("schema"),
            }
        )
    except VersionMigrationError as exc:
        return _error_response(f"Version migration error: {exc}", constants.EXIT_DOWNGRADED)
    except CodecError as exc:
        return _error_response(f"Decoding error: {exc}", constants.EXIT_ERROR)
    except (ValueError, TypeError) as exc:
        return _error_response(f"Decoding error: {exc}", constants.EXIT_ERROR)


# ---------------------------------------------------------------------------
# Capability Policy tools
# ---------------------------------------------------------------------------


def capability_policy_evaluate(params: dict[str, Any]) -> dict[str, Any]:
    """Evaluate capability policies for a detector.

    Args:
        params: Serialized ledger and detector ID. Select a built-in
            policy with ``policy`` or supply ``custom_policy`` rules.
            The built-in bundles are production, report, calibration,
            and minimum. Production is the default.

    Returns:
        Per-rule evaluation results and whether all matched rules passed,
        or a structured input error.
    """
    try:
        ledger_data = params["ledger"]
        detector_id = params["detector_id"]
    except (KeyError, TypeError):
        return _error_response(
            "Missing required keys: ledger and detector_id", constants.EXIT_ERROR
        )

    if not isinstance(ledger_data, dict):
        return _error_response("ledger must be a dict", constants.EXIT_ERROR)

    try:
        from .policy import (
            CapabilityLedger,
            CapabilityPolicy,
            CapabilityPolicyEngine,
            create_calibration_policy,
            create_minimum_viable_policy,
            create_production_policy,
            create_report_generation_policy,
        )

        ledger = CapabilityLedger.from_dict(ledger_data)

        # Built-in policy bundles
        policy_bundles = {
            "production": create_production_policy,
            "report": create_report_generation_policy,
            "calibration": create_calibration_policy,
            "minimum": create_minimum_viable_policy,
        }

        custom_rules = params.get("custom_policy")
        if custom_rules:
            engine = CapabilityPolicyEngine()
            for rule in custom_rules:
                engine.add_policy(
                    CapabilityPolicy(
                        rule_id=rule.get("rule_id", f"custom-{len(engine.policies)}"),
                        description=rule.get("description", ""),
                        required_capabilities=rule.get("required_capabilities", []),
                        detector_pattern=rule.get("detector_pattern", "*"),
                        action_on_failure=rule.get("action_on_failure", "reject"),
                    )
                )
        else:
            policy_name = params.get("policy", "production")
            if policy_name not in policy_bundles:
                return _error_response(
                    f"Unknown policy '{policy_name}'. Available: {', '.join(policy_bundles.keys())}",
                    constants.EXIT_ERROR,
                )
            engine = policy_bundles[policy_name]()

        results = engine.evaluate(ledger, detector_id)

        all_passed = all(r.passed for r in results)

        return _ok_response(
            {
                "detector_id": detector_id,
                "policy": params.get("policy", "production"),
                "all_passed": all_passed,
                "results": [
                    {
                        "rule_id": r.rule_id,
                        "passed": r.passed,
                        "message": r.message,
                        "missing_claims": r.missing_claims,
                        "evidence_gaps": r.evidence_gaps,
                    }
                    for r in results
                ],
            },
            constants.EXIT_OK if all_passed else constants.EXIT_DOWNGRADED,
        )
    except Exception as exc:
        return _error_response(f"Policy evaluation error: {exc}", constants.EXIT_ERROR)
