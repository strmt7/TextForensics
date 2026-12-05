"""N-version integrity replay for TextForensics artifacts.

This module re-derives Trust Map states, calibration artifacts, and
benchmark metrics through *independent* code paths from the original
computation. The purpose is to catch corrupted, truncated, or
hand-edited JSON files before they are trusted in any report.

Each verification function is a separate implementation from the
primary path so that a single code-path bug cannot mask a data
corruption.
"""

from __future__ import annotations

import hashlib
import json
import math
from copy import deepcopy
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

# ---------------------------------------------------------------------------
# Trust Map re-derivation (independent code path)
# ---------------------------------------------------------------------------

_TRUST_STATES = ("supported", "partial", "unknown", "out_of_scope")
# v3 adds the "stale" state: a matching record exists but its effective
# status is stale (detector-version change, revalidation due, demotion).
_TRUST_STATES_V3 = (*_TRUST_STATES, "stale")
_TRUST_MAP_V3_SCHEMA = "textforensics.trust-map/v3"
_TRUST_MAP_V2_SCHEMA = "textforensics.trust-map/v2"
_TRUST_MAP_V1_SCHEMA = "textforensics.trust-map/v1"

# Schemas accepted by the N-version replay.  v2 is primary; v1 is accepted
# for legacy artifacts so that older case files can still be replayed.
# v3 case files (U2) and v3 Trust Maps (U1) are accepted as well: a v3 map
# embedded in a case file must verify, with "stale" as a distinct state.
# v4 case files add the per-observation determinism declaration; they
# verify through the same sections as v3.
_CASE_FILE_SCHEMAS = (
    "textforensics.case-file/v4",
    "textforensics.case-file/v3",
    "textforensics.case-file/v2",
    "textforensics.case-file/v1",
)
_BUNDLE_SCHEMAS = ("textforensics.forensic-bundle/v2", "textforensics.forensic-bundle/v1")
_DETECTOR_RESULT_SCHEMAS = ("textforensics.detector-result/v2", "textforensics.detector-result/v1")
_CALIBRATION_SCHEMAS = frozenset(
    {"textforensics.calibration-artifact/v2", "textforensics.calibration/v1"}
)

# Explicit parser-depth/input limits for JSON entry points (C12).
# A case file is a small artifact; the sealed-results cap is 32 MiB,
# so the same bound applies to a case file read from disk.  The depth
# cap is far above any legitimate nesting (case files nest roughly
# ten levels deep) and far below the interpreter recursion limit, so
# a hostile nesting depth is a structured invalid result, never a
# RecursionError escaping a verifier.
MAX_CASE_FILE_BYTES = 32 * 1024 * 1024
MAX_JSON_DEPTH = 100


def _json_depth_exceeded(value: Any) -> bool:
    """Iterative nesting-depth check (C12). True when *value* nests
    deeper than :const:`MAX_JSON_DEPTH`."""
    stack = [(value, 1)]
    while stack:
        current, depth = stack.pop()
        if depth > MAX_JSON_DEPTH:
            return True
        if isinstance(current, dict):
            stack.extend((child, depth + 1) for child in current.values())
        elif isinstance(current, list):
            stack.extend((child, depth + 1) for child in current)
    return False


def _verify_trust_dimension(dim: dict[str, Any], *, allow_stale: bool = False) -> str:
    """Validate a single Trust Map dimension entry.

    Args:
        dim: Decoded dimension object.
        allow_stale: Permit the stale state defined by Trust Map v3.

    Returns:
        The verification status or a dimension diagnostic.
    """
    if not isinstance(dim, dict):
        return "error: dimension is not a dict"
    state = dim.get("state")
    allowed = _TRUST_STATES_V3 if allow_stale else _TRUST_STATES
    if state not in allowed:
        return f"error: invalid state {state!r}"
    if not isinstance(dim.get("dimension"), str) or not dim["dimension"]:
        return "error: missing or empty dimension name"
    if not isinstance(dim.get("reason"), str) or not dim["reason"]:
        return "error: missing or empty reason"
    return "ok"


def _recompute_overall(dimensions: list[dict[str, Any]]) -> str | None:
    """Re-derive the Trust Map ``overall`` state from stored dimensions.

    This is an *independent* implementation of the logic in
    ``trust._overall_state``.  It must agree with the primary path for a
    legitimately produced case file; disagreement signals tampering.

    The rules mirror the v2 contract:
    * ``out_of_scope`` on language or text_length, or no supported state at
      all, yields ``insufficient``;
    * four or more ``unknown`` dimensions also yields ``insufficient``;
    * any ``partial`` or ``unknown`` (but fewer than four) yields ``mixed``;
    * otherwise ``strong``.

    Agreement with the primary path is exact, not approximate: dimensions
    are deduplicated by name (a duplicated ``supported`` dimension must
    not stand in for a missing one), ``strong`` requires every declared
    dimension present and supported, and an empty dimension list yields
    ``insufficient`` — never ``strong``.  Only the declared dimension
    names are imported from ``schema`` (data, not logic); the derivation
    itself stays an independent implementation.  Non-dict entries are
    skipped here — they are already reported as errors by
    ``_verify_trust_dimension``.
    """
    from .schema import DECLARED_TRUST_MAP_DIMENSIONS

    by_name = {
        dim["dimension"]: dim.get("state", "")
        for dim in dimensions
        if isinstance(dim, dict) and isinstance(dim.get("dimension"), str)
    }
    states = by_name.values()
    supported = sum(state == "supported" for state in states)
    partial = sum(state == "partial" for state in states)
    unknown = sum(state == "unknown" for state in states)

    if by_name.get("language") == "out_of_scope" or by_name.get("text_length") == "out_of_scope":
        return "insufficient"
    if set(by_name) == DECLARED_TRUST_MAP_DIMENSIONS and supported == len(
        DECLARED_TRUST_MAP_DIMENSIONS
    ):
        return "strong"
    if supported == 0 and partial == 0:
        return "insufficient"
    if supported == 0 and unknown >= 4:
        return "insufficient"
    return "mixed"


def _recompute_overall_v3(dimensions: list[dict[str, Any]]) -> str | None:
    """Re-derive the Trust Map ``overall`` state for a v3 map.

    This is an *independent* implementation of the logic in
    ``validation._overall_state_v3``: strong iff every dimension is
    supported; insufficient iff language or text_length is
    out_of_scope, or no dimension is supported or partial; else mixed.
    ``stale`` counts as neither supported nor partial.  Dimensions are
    deduplicated by name, as in :func:`_recompute_overall`, and
    ``strong`` additionally requires exactly the declared dimension
    set — a one-dimension map, a nonempty subset, or ten wrong names
    can never derive ``strong`` (C10).
    """
    from .schema import DECLARED_TRUST_MAP_DIMENSIONS

    by_name = {
        dim["dimension"]: dim.get("state", "")
        for dim in dimensions
        if isinstance(dim, dict) and isinstance(dim.get("dimension"), str)
    }
    states = by_name.values()
    supported = sum(state == "supported" for state in states)
    partial = sum(state == "partial" for state in states)

    if by_name.get("language") == "out_of_scope" or by_name.get("text_length") == "out_of_scope":
        return "insufficient"
    if not by_name:
        # Mirrors the v2 independent implementation: an empty dimension
        # list yields insufficient, never strong.
        return "insufficient"
    if set(by_name) == DECLARED_TRUST_MAP_DIMENSIONS and supported == len(
        DECLARED_TRUST_MAP_DIMENSIONS
    ):
        return "strong"
    if supported == 0 and partial == 0:
        return "insufficient"
    return "mixed"


def verify_case_file(payload: dict[str, Any]) -> dict[str, Any]:
    """Independently verify a case's stored observations and assessment.

    This calculation checks the case digest and re-derives Trust Map
    states for comparison. Most callers use :func:`verify_case_file_combined`
    to include the primary path's portability checks.

    Args:
        payload: Parsed JSON object containing the case.

    Returns:
        Validity, errors, digest and Trust Map check statuses, and
        per-dimension findings.
    """
    errors: list[str] = []
    info: dict[str, Any] = {}
    dimensions_status: dict[str, str] = {}

    if not isinstance(payload, dict):
        return {
            "valid": False,
            "errors": ["case file must be a JSON object"],
            "seal_verified": False,
            "trust_map_verified": False,
            "dimensions": {},
        }
    if _json_depth_exceeded(payload):
        # Checked before any recursive work (deepcopy, canonical
        # JSON): a hostile nesting depth is a structured invalid
        # result, never a RecursionError.
        return {
            "valid": False,
            "errors": ["case file exceeds the JSON depth limit"],
            "seal_verified": False,
            "trust_map_verified": False,
            "dimensions": {},
        }

    # --- Schema ---
    case_schema = payload.get("schema", "")
    if case_schema not in _CASE_FILE_SCHEMAS:
        errors.append(f"unexpected case schema: {case_schema!r}")

    # --- Raw text policy (W1: C03) ---
    if payload.get("raw_text_included") is not False:
        errors.append("raw_text_included must be False")
    from .sealing import find_forbidden_raw_text_keys

    if find_forbidden_raw_text_keys(payload):
        errors.append("raw_text_present_in_case")

    # --- Case hash seal (re-computed independently) ---
    bundle = payload.get("forensic_bundle")
    if not isinstance(bundle, dict):
        errors.append("forensic_bundle is not a dict")
        info["seal_verified"] = False
    else:
        # Re-derive the seal hash without the ``case_sha256`` field.  The
        # v2 seal also excludes ``created_at_utc`` so that sealing the same
        # content twice produces the same digest regardless of when it was
        # sealed; the independent replay path must match that exclusion.
        stripped = deepcopy(dict(payload))
        stripped.pop("case_sha256", None)
        stripped.pop("created_at_utc", None)

        def _sanitize_for_json(obj):
            """Replace non-finite floats with string representations for JSON serialization."""
            if isinstance(obj, float):
                if not math.isfinite(obj):
                    return "Infinity" if obj > 0 else "-Infinity" if obj < 0 else "NaN"
                return obj
            elif isinstance(obj, dict):
                return {k: _sanitize_for_json(v) for k, v in obj.items()}
            elif isinstance(obj, list):
                return [_sanitize_for_json(v) for v in obj]
            return obj

        stripped = _sanitize_for_json(stripped)
        canonical = json.dumps(
            stripped,
            ensure_ascii=False,
            sort_keys=True,
            separators=(",", ":"),
            allow_nan=False,
        )
        recomputed_hash = hashlib.sha256(canonical.encode("utf-8")).hexdigest()
        supplied_hash = payload.get("case_sha256")
        seal_ok = isinstance(supplied_hash, str) and (
            len(supplied_hash) == 64
            and all(c in "0123456789abcdef" for c in supplied_hash)
            and supplied_hash == recomputed_hash
        )
        info["seal_verified"] = seal_ok
        if not seal_ok:
            errors.append("case hash seal mismatch")

    # --- Trust Map replay ---
    trust_map = bundle.get("trust_map") if isinstance(bundle, dict) else None
    dimensions_status = {}
    if isinstance(trust_map, dict):
        tm_schema = trust_map.get("schema")
        if tm_schema not in (_TRUST_MAP_V3_SCHEMA, _TRUST_MAP_V2_SCHEMA, _TRUST_MAP_V1_SCHEMA):
            errors.append(f"trust_map has unexpected schema: {tm_schema!r}")
        # C23: the (bundle version, trust-map version) pair must be an
        # accepted one; C10: a v2/v3 map must carry exactly the declared
        # dimension set with consistent metadata/coverage before any
        # `strong` overall may be derived from it.
        from .schema import validate_bundle_trust_map_pair, validate_trust_map_completeness

        if isinstance(bundle, dict):
            errors.extend(validate_bundle_trust_map_pair(bundle.get("schema"), tm_schema))
        is_v3 = tm_schema == _TRUST_MAP_V3_SCHEMA
        dims = trust_map.get("dimensions")
        if not isinstance(dims, list):
            errors.append("trust_map.dimensions is not a list")
        else:
            for dim in dims:
                status = _verify_trust_dimension(dim, allow_stale=is_v3)
                # A non-object dimension has no name to report (W1:
                # C12): it was already reported as an error above, so
                # do not call .get on it here.
                name = dim.get("dimension") if isinstance(dim, dict) else None
                dname = name if isinstance(name, str) and name else "<unnamed>"
                dimensions_status[dname] = status
                if status != "ok":
                    errors.append(f"trust dimension {dname}: {status}")

            completeness_errors = validate_trust_map_completeness(trust_map)
            errors.extend(completeness_errors)

            overall_stored = trust_map.get("overall", "")
            overall_derived = _recompute_overall_v3(dims) if is_v3 else _recompute_overall(dims)
            info["trust_map_verified"] = (
                overall_stored == overall_derived and not completeness_errors
            )
            if overall_stored != overall_derived:
                errors.append(
                    f"trust_map overall mismatch: stored={overall_stored!r} "
                    f"re-derived={overall_derived!r}"
                )
    else:
        # C10/C12: a missing or non-dict Trust Map is malformed data,
        # not a valid case with an unverified map — the N-version
        # result must say invalid, not merely trust_map_verified
        # False alongside valid True.  This applies only when the
        # bundle itself is a dict: when the bundle is absent or not
        # a dict, the bundle error already invalidates and a
        # trust-map error would be redundant noise (the W2 probe
        # rows bundle-not-dict / no-bundle pin the single error).
        if isinstance(bundle, dict):
            errors.append("trust_map is missing or not an object")
        info["trust_map_verified"] = False

    # --- Forensic bundle structural checks (independent path) ---
    if isinstance(bundle, dict):
        if bundle.get("schema") not in _BUNDLE_SCHEMAS:
            errors.append("forensic_bundle has unexpected schema")

        content_hash = bundle.get("content_sha256")
        if (
            not isinstance(content_hash, str)
            or len(content_hash) != 64
            or any(c not in "0123456789abcdef" for c in content_hash)
        ):
            errors.append("invalid content_sha256")

        inp = bundle.get("input")
        if not isinstance(inp, dict) or inp.get("raw_text_included") is not False:
            errors.append("input.raw_text_included must be False")
        elif "analysis_profile" in inp and inp["analysis_profile"] != "canonical-lf/v1":
            errors.append("input.analysis_profile is unsupported")

        # --- Detector results sanity ---
        detector_results = bundle.get("detector_results", [])
        if not isinstance(detector_results, list):
            errors.append("detector_results is not a list")
            detector_results = []
        for index, dr in enumerate(detector_results):
            if isinstance(dr, dict):
                if dr.get("schema") not in _DETECTOR_RESULT_SCHEMAS:
                    errors.append(f"detector {dr.get('detector_id')} has wrong schema")
                score = dr.get("score")
                if score is not None:
                    if isinstance(score, bool) or not isinstance(score, (int, float)):
                        errors.append(f"detector {dr.get('detector_id')} score is not numeric")
                    elif not math.isfinite(float(score)):
                        errors.append(f"detector {dr.get('detector_id')} score is not finite")
                verdict = dr.get("verdict")
                if verdict not in ("ai_like", "human_like", "abstain"):
                    errors.append(f"detector {dr.get('detector_id')} has invalid verdict")
            else:
                # C12: a non-dict detector result is malformed data,
                # not a silent skip — the primary path fails it too,
                # and the N-version result must agree.
                errors.append(f"detector result {index} is not an object")

    return {
        "valid": not errors,
        "errors": errors,
        "seal_verified": info.get("seal_verified"),
        "trust_map_verified": info.get("trust_map_verified"),
        "dimensions": dimensions_status,
    }


# ---------------------------------------------------------------------------
# Combined case-file verification — the single entry point
# ---------------------------------------------------------------------------


def verify_case_file_combined(
    payload: dict[str, Any], *, public_key: bytes | None = None
) -> dict[str, Any]:
    """Run both case verification paths and return one result.

    This is the case validation used by the CLI and the MCP tool. It
    combines the primary checker with the independently derived
    Trust Map and observations check. Malformed input produces an
    invalid report with diagnostic errors.

    Args:
        payload: Parsed JSON object containing the case.
        public_key: Optional key passed to the primary checker when the
            case carries a signature.

    Returns:
        Overall validity, errors, and the separate results under
        ``primary`` and ``nversion``.
    """
    try:
        nversion = verify_case_file(payload)
    except RecursionError as exc:
        # Belt and braces beside the depth check inside
        # verify_case_file: no input shape may escape as an exception.
        nversion = {
            "valid": False,
            "errors": [f"n-version verification failed: {exc}"],
            "seal_verified": False,
            "trust_map_verified": False,
            "dimensions": {},
        }
    try:
        from .casefile import verify_case_file as _casefile_verify

        primary = _casefile_verify(payload, public_key=public_key)
    except (ValueError, TypeError, AttributeError, KeyError, RecursionError) as exc:
        # Malformed data at the public boundary (W1: C12) is a
        # structured invalid result, never an escaping exception.
        # Anything else (a genuine programming error) propagates.
        primary = {
            "valid": False,
            "errors": [f"primary verification failed: {exc}"],
            "schema": payload.get("schema") if isinstance(payload, dict) else None,
            "case_sha256": payload.get("case_sha256") if isinstance(payload, dict) else None,
            "note": None,
        }
    errors = list(nversion.get("errors", [])) + list(primary.get("errors", []))
    return {
        "valid": bool(nversion.get("valid", False) and primary.get("valid", False)),
        "errors": errors,
        "warnings": primary.get("warnings", []),
        "seal_verified": nversion.get("seal_verified"),
        "trust_map_verified": nversion.get("trust_map_verified"),
        "dimensions": nversion.get("dimensions", {}),
        "schema": primary.get("schema"),
        "case_sha256": primary.get("case_sha256"),
        "note": primary.get("note"),
        "nversion": nversion,
        "primary": primary,
    }


def verify_case_file_path_combined(
    path: str | Path, *, public_key: bytes | None = None
) -> dict[str, Any]:
    """Read a saved case and run both verification paths.

    Args:
        path: Path to the case JSON file.
        public_key: Optional key passed to the primary checker when the
            case carries a signature.

    Returns:
        The combined verification result. Missing, unreadable, malformed,
        or oversize files produce an invalid result with errors.
    """
    payload, error = _load_case_file_payload(path)
    return _verify_loaded_case(payload, error, public_key=public_key)


def _verify_loaded_case(
    payload: Any, error: str | None, *, public_key: bytes | None
) -> dict[str, Any]:
    _invalid = {
        "valid": False,
        "seal_verified": False,
        "trust_map_verified": False,
        "dimensions": {},
        "schema": None,
        "case_sha256": None,
        "note": None,
        "nversion": None,
        "primary": None,
    }
    if error is not None:
        return {**_invalid, "errors": [error]}
    if not isinstance(payload, dict):
        return {**_invalid, "errors": ["case file must be a JSON object"]}
    return verify_case_file_combined(payload, public_key=public_key)


def _load_case_file_payload(path: str | Path) -> tuple[Any | None, str | None]:
    """Read and JSON-parse a case file from disk (C12 limits).

    Returns ``(payload, None)`` on success and ``(None, error)`` on
    any load failure: a missing/unreadable file, an over-size file
    (checked via ``stat`` before reading, so the read itself is
    bounded), malformed JSON, or a hostile nesting depth.  A
    non-dict payload is NOT an error here — the callers report it
    ("case file must be a JSON object", W1 negative control), so the
    depth check applies only to dict payloads: the depth cap guards
    recursive processing of case files, and a non-dict payload is
    rejected by the callers without recursing into it.  The one
    exception is when the parser itself fails with ``RecursionError``
    before the type is known: a top-level array is then reported as
    "case file must be a JSON object" (the py-JSON fix, Python 3.11,
    where the json C scanner shares the ~1000 Python recursion
    limit).
    """
    target = Path(path)
    try:
        if target.stat().st_size > MAX_CASE_FILE_BYTES:
            return None, (f"case file exceeds the {MAX_CASE_FILE_BYTES}-byte cap: {target}")
        raw = target.read_bytes()
    except OSError as exc:
        return None, f"cannot read case file: {exc}"
    return _decode_case_file_bytes(raw, target)


def _decode_case_file_bytes(raw: bytes, path: Path) -> tuple[Any | None, str | None]:
    if len(raw) > MAX_CASE_FILE_BYTES:
        return None, f"case file exceeds the {MAX_CASE_FILE_BYTES}-byte cap: {path}"
    try:
        payload = json.loads(raw.decode("utf-8"))
    except RecursionError as exc:
        # Deeply nested input exceeded this Python's recursion budget
        # before the parser could report the type. A top-level array
        # is definitely not a JSON object, so it is rejected as such;
        # anything else is invalid JSON. Either way the contract
        # holds: never raise for bad input.
        if raw.decode("utf-8", errors="ignore").lstrip(" \t\r\n").startswith("["):
            return None, "case file must be a JSON object"
        return None, f"invalid JSON: {exc}"
    except (json.JSONDecodeError, UnicodeDecodeError) as exc:
        return None, f"invalid JSON: {exc}"
    if isinstance(payload, dict) and _json_depth_exceeded(payload):
        return None, "case file exceeds the JSON depth limit"
    return payload, None


# ---------------------------------------------------------------------------
# Calibration artifact verification (independent code path)
# ---------------------------------------------------------------------------

_CALIBRATION_SCHEMA = "textforensics.calibration/v1"
_SELECTION_SCHEMAS = (
    "textforensics.threshold-selection/v1",
    "textforensics.threshold-selection/v2",
)


def _selection_checks(artifact: dict[str, Any]) -> dict[str, bool]:
    """Verify the fit request and, for v2, its recorded positive counts and cutoff policy."""
    digest = artifact.get("calibration_record_hash")
    try:
        canonical = json.dumps(
            {key: value for key, value in artifact.items() if key != "calibration_record_hash"},
            sort_keys=True,
            separators=(",", ":"),
            ensure_ascii=False,
            allow_nan=False,
        )
        hash_matches = digest == hashlib.sha256(canonical.encode("utf-8")).hexdigest()
    except (TypeError, ValueError):
        hash_matches = False
    try:
        created_at = datetime.fromisoformat(artifact.get("created_at_utc"))
        dated = created_at.utcoffset() == timedelta(0)
    except (TypeError, ValueError):
        dated = False
    target = artifact.get("target_false_positive_rate")
    fpr = artifact.get("observed_false_positive_rate")
    tpr = artifact.get("observed_true_positive_rate")
    checks = {
        "calibration_record_hash": hash_matches,
        "created_at_utc": dated,
        "selection_method": artifact.get("selection_method") == "threshold_at_target_fpr",
        "calibration_mode": artifact.get("mode") == "calibration_only",
        "target_met": type(target) in (int, float)
        and type(fpr) in (int, float)
        and 0 <= fpr <= target <= 1,
        "observed_recall": type(tpr) in (int, float) and 0 <= tpr <= 1,
    }
    if artifact["schema"] == "textforensics.threshold-selection/v1":
        return checks

    threshold = artifact.get("threshold")
    checks["builtin_fit"] = (
        artifact.get("detector_id") == "textforensics/builtin-heuristic"
        and type(threshold) in (int, float)
        and 0 <= threshold <= math.nextafter(1.0, math.inf)
    )
    checks["operating_point"] = artifact.get("operating_point") == {
        "detector_id": artifact.get("detector_id"),
        "detector_version": artifact.get("detector_version"),
        "score_direction": "higher_means_ai",
        "positive_rule": "score_gte_threshold",
    }
    checks["selection_policy"] = artifact.get("selection_policy") == {
        "objective": "maximize_tpr_at_or_below_target_fpr",
        "tie_break": "lowest_threshold",
        "candidates": "observed_scores_and_next_float_above_max",
    }
    skipped = artifact.get("skipped")
    checks["skipped"] = type(skipped) is int and skipped >= 0
    for positive_key, total_key, rate in (
        ("false_positives", "human_samples", fpr),
        ("true_positives", "ai_samples", tpr),
    ):
        positive = artifact.get(positive_key)
        total = artifact.get(total_key)
        checks[positive_key] = (
            type(total) is int
            and total > 0
            and type(positive) is int
            and 0 <= positive <= total
            and positive / total == rate
        )
    return checks


def verify_calibration(
    artifact: dict[str, Any], *, threshold_fit: str | Path | None = None
) -> dict[str, Any]:
    """Recheck a calibration or threshold selection artifact.

    Args:
        artifact: Parsed JSON object containing the saved artifact.
        threshold_fit: Original fit JSONL file for replay of a v2
            threshold selection.

    Returns:
        Overall validity, errors, and the individual check results for
        detector identity, fit data and reported metrics. Replay also
        reports file verification and whether it reproduced the selection.
    """
    errors: list[str] = []
    checks: dict[str, bool] = {}
    if not isinstance(artifact, dict):
        return {
            "valid": False,
            "errors": ["calibration artifact must be a JSON object"],
            "checks": {},
        }

    # Schema
    schema = artifact.get("schema")
    selection = schema in _SELECTION_SCHEMAS
    checks["schema"] = selection or schema == _CALIBRATION_SCHEMA
    if not checks["schema"]:
        errors.append("invalid calibration schema")

    # Detector identity
    detector_id = artifact.get("detector_id")
    checks["detector_id"] = isinstance(detector_id, str) and len(detector_id) > 1
    if not checks["detector_id"]:
        errors.append("missing or empty detector_id")

    detector_version = artifact.get("detector_version")
    checks["detector_version"] = isinstance(detector_version, str) and len(detector_version) > 0
    if not checks["detector_version"]:
        errors.append("missing or empty detector_version")

    # Threshold
    threshold_key = "threshold" if selection else "recommended_threshold"
    threshold = artifact.get(threshold_key)
    checks["threshold_finite"] = False
    if (
        threshold is not None
        and not isinstance(threshold, bool)
        and isinstance(threshold, (int, float))
        and _scoring_number_is_finite(threshold)
    ):
        checks["threshold_finite"] = True
    else:
        errors.append(f"{threshold_key} is not a finite number")

    # Dataset fingerprint
    dataset_key = "calibration_dataset_hash" if selection else "calibration_dataset_sha256"
    fp = artifact.get(dataset_key)
    checks["dataset_fingerprint"] = False
    if isinstance(fp, str) and len(fp) == 64 and all(c in "0123456789abcdef" for c in fp):
        checks["dataset_fingerprint"] = True
    else:
        errors.append(f"invalid {dataset_key}")

    # Operating-point metrics sanity
    for metric_name in (
        "observed_false_positive_rate",
        "observed_true_positive_rate",
    ):
        val = artifact.get(metric_name)
        if isinstance(val, (int, float)) and not isinstance(val, bool):
            if not 0.0 <= val <= 1.0:
                errors.append(f"{metric_name} is outside [0, 1]")
                checks[metric_name] = False
            else:
                checks[metric_name] = True
        elif val is not None:
            errors.append(f"{metric_name} is not numeric")
            checks[metric_name] = False

    # Samples
    for field_name in ("human_samples", "ai_samples"):
        val = artifact.get(field_name)
        if type(val) is not int or val < 1:
            errors.append(f"{field_name} must be a positive integer")
            checks[field_name] = False
        else:
            checks[field_name] = True

    _check_legacy_fit_target(artifact, selection, errors, checks)
    if selection:
        fit_checks = _selection_checks(artifact)
        checks.update(fit_checks)
        errors.extend(f"invalid {name}" for name, valid in fit_checks.items() if not valid)
    report = {
        "valid": not errors,
        "errors": errors,
        "checks": checks,
    }
    if threshold_fit is not None:
        _replay_threshold_selection(artifact, threshold_fit, report)
    return report


def _replay_threshold_selection(
    artifact: dict[str, Any], threshold_fit: str | Path, report: dict[str, Any]
) -> None:
    """Reproduce a v2 threshold selection from the original fit bytes.

    Args:
        artifact: Saved selection artifact under verification.
        threshold_fit: Fit JSONL file supplied for replay.
        report: Standalone verification result to update in place.
    """
    from .benchmark import dataset_sha256
    from .calibration import THRESHOLD_SELECTION_V2_SCHEMA, select_threshold
    from .detectors import BuiltinHeuristicDetector

    report.update(fit_file="not_checked", fit_observations="not_checked")
    if not report["valid"]:
        return
    if artifact["schema"] != THRESHOLD_SELECTION_V2_SCHEMA:
        report["valid"] = False
        report["errors"].append("threshold fit replay requires a v2 threshold selection")
        return
    if artifact["detector_version"] != BuiltinHeuristicDetector.detector_version:
        report.update(valid=False, fit_observations="unavailable")
        report["errors"].append("selection version does not match the available built-in scorer")
        return

    expected_hash = artifact["calibration_dataset_hash"]
    try:
        matches = dataset_sha256(threshold_fit) == expected_hash
    except OSError:
        report.update(valid=False, fit_file="unavailable")
        report["errors"].append("could not read the original threshold fit file")
        return
    if not matches:
        report.update(valid=False, fit_file="mismatch")
        report["errors"].append("original threshold fit file fingerprint differs")
        return
    report["fit_file"] = "verified"

    try:
        replayed = select_threshold(
            threshold_fit,
            target_fpr=artifact["target_false_positive_rate"],
            strict=artifact["skipped"] == 0,
            detector_id=artifact["detector_id"],
            detector_version=artifact["detector_version"],
        ).to_dict(result_version=2)
    except (OSError, RuntimeError, ValueError):
        report.update(valid=False, fit_observations="unavailable")
        report["errors"].append("could not repeat threshold selection on the verified fit file")
        return
    if replayed["calibration_dataset_hash"] != expected_hash:
        report.update(valid=False, fit_file="mismatch", fit_observations="not_checked")
        report["errors"].append("threshold fit file changed between verification and selection")
        return

    differences = sorted(
        name
        for name, value in replayed.items()
        if name not in ("created_at_utc", "calibration_record_hash", "warning")
        and (name not in artifact or artifact[name] != value)
    )
    if differences:
        report.update(valid=False, fit_observations="mismatch")
        report["errors"].append("threshold fit replay differs in " + ", ".join(differences))
    else:
        report["fit_observations"] = "reproduced"


# ---------------------------------------------------------------------------
# Benchmark metrics verification (independent code path)
# ---------------------------------------------------------------------------


def verify_benchmark(
    result: dict[str, Any],
    *,
    native_split: tuple[str | Path, str | Path] | None = None,
    rerun_native: bool = False,
    threshold_split: tuple[str | Path, str | Path] | None = None,
) -> dict[str, Any]:
    """Recompute results from stored benchmark or evaluation counts.

    Version 1 accepts historically rounded rates and zero for undefined
    rates. Version 2 verifies the stored denominators and uses null for an
    undefined rate. Both require valid counts and dataset fingerprints.

    Args:
        result: Benchmark result or serialized threshold evaluation.
        native_split: Original development and evaluation JSONL paths,
            in that order. A held-out native verdict benchmark can use
            these files to verify its stored split proof and fingerprints.
        rerun_native: Repeat the recorded native benchmark with the exact
            built-in CPU adapter and supplied split.
        threshold_split: Original fit and evaluation JSONL paths for replay
            of a held-out v2 threshold evaluation.

    Returns:
        Overall validity, errors, and recomputed metrics. Native replay
        and threshold replay report their split checks and run comparisons.
    """
    errors: list[str] = []
    recomputed: dict[str, Any] = {}

    if not isinstance(result, dict):
        return {
            "valid": False,
            "errors": ["benchmark result must be a JSON object"],
            "recomputed_metrics": recomputed,
        }

    schema = result.get("schema", "textforensics.benchmark-result/v1")
    if threshold_split is not None:
        if native_split is not None or rerun_native:
            return {
                "valid": False,
                "errors": ["threshold replay cannot be combined with native benchmark replay"],
                "recomputed_metrics": {},
            }
        return _replay_threshold_evaluation(result, threshold_split)
    if rerun_native:
        return _verify_native_observations(result, native_split)
    if schema == "textforensics.paired-native-verdict-benchmark/v1":
        return _verify_paired_native_benchmark(result, native_split)
    if native_split is not None and schema != "textforensics.native-verdict-benchmark/v2":
        return {
            "valid": False,
            "errors": ["original split files require a held-out native verdict benchmark"],
            "recomputed_metrics": {},
        }
    if schema in (
        "textforensics.native-verdict-benchmark/v1",
        "textforensics.native-verdict-benchmark/v2",
    ):
        return _verify_native_verdict_benchmark(result, native_split=native_split)
    if schema in ("textforensics.benchmark-result/v2", "textforensics.evaluation-result/v2"):
        return _verify_benchmark_v2(result)
    if schema not in ("textforensics.benchmark-result/v1", "textforensics.evaluation-result/v1"):
        return {
            "valid": False,
            "errors": ["unsupported benchmark result schema"],
            "recomputed_metrics": recomputed,
        }

    # --- Count domains: exact non-negative integers, bool excluded. ---
    counts: dict[str, int] = {}
    counts_ok = True
    for field in ("tp", "fp", "tn", "fn", "evaluated"):
        value = result.get(field)
        if isinstance(value, bool) or not isinstance(value, int) or value < 0:
            errors.append(f"{field} must be a non-negative integer")
            counts_ok = False
        else:
            counts[field] = value

    # --- Stored rates: present, finite numbers in [0, 1]. ---
    rate_names = (
        "accuracy",
        "true_positive_rate",
        "false_positive_rate",
        "specificity",
        "false_negative_rate",
        "precision",
    )
    stored_rates: dict[str, float] = {}
    for metric in rate_names:
        stored = result.get(metric)
        if (
            isinstance(stored, bool)
            or not isinstance(stored, (int, float))
            or not math.isfinite(float(stored))
            or not 0.0 <= float(stored) <= 1.0
        ):
            errors.append(f"{metric} must be a finite number in [0, 1]")
        else:
            stored_rates[metric] = float(stored)

    # --- Total check and independent re-derivation (valid counts only). ---
    if counts_ok:
        total = counts["tp"] + counts["fp"] + counts["tn"] + counts["fn"]
        if total != counts["evaluated"]:
            errors.append(f"evaluated ({counts['evaluated']}) != tp+fp+tn+fn ({total})")

        # Re-compute rates independently
        if total:
            recomputed["accuracy"] = round((counts["tp"] + counts["tn"]) / total, 4)
            recomputed["true_positive_rate"] = (
                round(counts["tp"] / (counts["tp"] + counts["fn"]), 4)
                if (counts["tp"] + counts["fn"])
                else 0.0
            )
            recomputed["false_positive_rate"] = (
                round(counts["fp"] / (counts["fp"] + counts["tn"]), 4)
                if (counts["fp"] + counts["tn"])
                else 0.0
            )
            recomputed["specificity"] = (
                round(counts["tn"] / (counts["tn"] + counts["fp"]), 4)
                if (counts["tn"] + counts["fp"])
                else 0.0
            )
            recomputed["false_negative_rate"] = (
                round(counts["fn"] / (counts["fn"] + counts["tp"]), 4)
                if (counts["fn"] + counts["tp"])
                else 0.0
            )
            recomputed["precision"] = (
                round(counts["tp"] / (counts["tp"] + counts["fp"]), 4)
                if (counts["tp"] + counts["fp"])
                else 0.0
            )
        else:
            recomputed["accuracy"] = 0.0
            recomputed["true_positive_rate"] = 0.0
            recomputed["false_positive_rate"] = 0.0
            recomputed["specificity"] = 0.0
            recomputed["false_negative_rate"] = 0.0
            recomputed["precision"] = 0.0

        # Cross-check stored values against re-derived (valid rates only;
        # an invalid stored rate was already reported above).
        for metric in rate_names:
            if metric in stored_rates:
                derived = recomputed[metric]
                if abs(stored_rates[metric] - derived) > 0.001:
                    errors.append(f"{metric}: stored={result.get(metric)} recomputed={derived}")

    # Dataset fingerprint: exactly 64 lowercase hex characters.
    digest_field = (
        "test_dataset_hash" if schema == "textforensics.evaluation-result/v1" else "dataset_sha256"
    )
    fp_str = result.get(digest_field)
    if (
        not isinstance(fp_str, str)
        or len(fp_str) != 64
        or any(c not in "0123456789abcdef" for c in fp_str)
    ):
        errors.append(f"missing or invalid {digest_field}")

    # Threshold sanity
    threshold = result.get("threshold")
    if threshold is not None and (
        isinstance(threshold, bool)
        or not isinstance(threshold, (int, float))
        or not math.isfinite(float(threshold))
    ):
        errors.append("threshold is not a finite number")

    return {
        "valid": not errors,
        "errors": errors,
        "recomputed_metrics": recomputed,
    }


def _verify_benchmark_v2(result: dict[str, Any]) -> dict[str, Any]:
    errors = []
    for field in ("tp", "fp", "tn", "fn", "evaluated"):
        value = result.get(field)
        if type(value) is not int or value < 0:
            errors.append(f"{field} must be a non-negative integer")
    if errors:
        return {"valid": False, "errors": errors, "recomputed_metrics": {}}

    tp, fp, tn, fn = (result[field] for field in ("tp", "fp", "tn", "fn"))
    human, ai = fp + tn, tp + fn
    decisions, predicted_ai = human + ai, tp + fp
    if result["evaluated"] != decisions:
        errors.append("evaluated must equal the sum of the four confusion counts")

    denominators = {"decisions": decisions, "human": human, "ai": ai, "predicted_ai": predicted_ai}
    stored = result.get("denominators")
    if (
        not isinstance(stored, dict)
        or stored != denominators
        or any(type(value) is not int for value in stored.values())
    ):
        errors.append("denominators must match the confusion counts")

    fractions = {
        "accuracy": (tp + tn, decisions),
        "precision": (tp, predicted_ai),
        "true_positive_rate": (tp, ai),
        "false_negative_rate": (fn, ai),
        "specificity": (tn, human),
        "false_positive_rate": (fp, human),
    }
    recomputed = {
        metric: round(numerator / denominator, 4) if denominator else None
        for metric, (numerator, denominator) in fractions.items()
    }
    for metric, expected in recomputed.items():
        actual = result.get(metric)
        if metric not in result or isinstance(actual, bool) or actual != expected:
            errors.append(f"{metric}: expected {expected!r} from the confusion counts")

    is_threshold_evaluation = result.get("schema") == "textforensics.evaluation-result/v2"
    digest_field = "test_dataset_hash" if is_threshold_evaluation else "dataset_sha256"
    fingerprint = result.get(digest_field)
    if (
        not isinstance(fingerprint, str)
        or len(fingerprint) != 64
        or any(c not in "0123456789abcdef" for c in fingerprint)
    ):
        errors.append(f"missing or invalid {digest_field}")
    threshold = result.get("threshold")
    if type(threshold) not in (int, float) or (
        isinstance(threshold, float) and not math.isfinite(threshold)
    ):
        errors.append("threshold is not a finite number")

    if is_threshold_evaluation:
        errors.extend(_threshold_evaluation_errors(result))

    return {"valid": not errors, "errors": errors, "recomputed_metrics": recomputed}


def _threshold_evaluation_errors(result: dict[str, Any]) -> list[str]:
    errors = []
    skipped = result.get("skipped")
    if type(skipped) is not int or skipped < 0:
        errors.append("skipped must be a non-negative integer")

    point = result.get("operating_point")
    if (
        not isinstance(point, dict)
        or point.get("score_direction") != "higher_means_ai"
        or point.get("positive_rule") != "score_gte_threshold"
    ):
        errors.append("operating_point must declare the inclusive high-score decision rule")
    elif any(
        not isinstance(point.get(field), str) or not point[field].strip()
        for field in ("detector_id", "detector_version")
    ):
        errors.append("operating_point must identify the scored detector and version")

    mode = result.get("evaluation_mode")
    if mode not in ("diagnostic", "held_out"):
        errors.append("evaluation_mode must be diagnostic or held_out")
    elif mode == "held_out":
        if result["evaluated"] == 0 or (type(skipped) is int and skipped > 0):
            errors.append("held-out evaluation requires at least one row and a score for every row")
        fit_hash = result.get("calibration_dataset_hash")
        test_hash = result.get("test_dataset_hash")
        if (
            not isinstance(fit_hash, str)
            or len(fit_hash) != 64
            or any(c not in "0123456789abcdef" for c in fit_hash)
            or fit_hash == test_hash
            or result.get("training_hash") != fit_hash
            or result.get("evaluation_hash") != test_hash
        ):
            errors.append("held-out evaluation requires distinct matching dataset fingerprints")
        overlap = result.get("overlap_count")
        if (
            result.get("disjointness_status") != "verified"
            or type(overlap) is not int
            or overlap != 0
            or result.get("contamination_detected") is not False
        ):
            errors.append("held-out evaluation requires recorded verified disjointness")
    return errors


def _replay_threshold_evaluation(
    result: dict[str, Any], threshold_split: tuple[str | Path, str | Path]
) -> dict[str, Any]:
    """Recheck a held-out split and repeat its recorded threshold evaluation.

    Args:
        result: Saved v2 held-out threshold evaluation.
        threshold_split: Original fit and evaluation JSONL files, in order.

    Returns:
        Artifact arithmetic, split verification, and score replay results.
        The comparison excludes the creation timestamp.
    """
    from .benchmark import prove_disjointness
    from .calibration import (
        EVALUATION_RESULT_V2_SCHEMA,
        _builtin_operating_point,
        evaluate_threshold,
    )
    from .detectors import BuiltinHeuristicDetector

    if (
        result.get("schema") != EVALUATION_RESULT_V2_SCHEMA
        or result.get("evaluation_mode") != "held_out"
    ):
        return {
            "valid": False,
            "errors": ["threshold replay requires a held-out v2 threshold evaluation"],
            "recomputed_metrics": {},
            "split_files": "not_checked",
            "threshold_observations": "not_checked",
        }
    report = _verify_benchmark_v2(result)
    report.update(split_files="not_checked", threshold_observations="not_checked")
    if not report["valid"]:
        return report

    expected_point = _builtin_operating_point(
        BuiltinHeuristicDetector.detector_id, BuiltinHeuristicDetector.detector_version
    )
    if result["operating_point"] != expected_point:
        report.update(valid=False, threshold_observations="unavailable")
        report["errors"].append("operating_point does not match the available built-in scorer")
        return report

    proof = prove_disjointness(*threshold_split)
    if proof.status != "verified":
        report.update(valid=False, split_files="mismatch")
        report["errors"].append(
            "original fit and evaluation files must have verified sample and source-group disjointness"
        )
        return report
    if (
        proof.training_hash != result["calibration_dataset_hash"]
        or proof.evaluation_hash != result["test_dataset_hash"]
        or proof.evaluation_count != result["evaluated"]
    ):
        report.update(valid=False, split_files="mismatch")
        report["errors"].append("original fit and evaluation file fingerprints or row count differ")
        return report
    report["split_files"] = "verified"

    try:
        replayed = evaluate_threshold(
            threshold_split[1],
            result["threshold"],
            calibration_dataset_hash=proof.training_hash,
            disjointness_proof=proof,
        ).to_dict(result_version=2)
    except (OSError, OverflowError, ValueError):
        report.update(valid=False, threshold_observations="unavailable")
        report["errors"].append("could not score the verified evaluation file again")
        return report

    differences = sorted(
        name
        for name, value in replayed.items()
        if name != "created_at_utc" and (name not in result or result[name] != value)
    )
    if differences:
        report.update(valid=False, threshold_observations="mismatch")
        report["errors"].append("threshold replay differs in " + ", ".join(differences))
    else:
        report["threshold_observations"] = "reproduced"
    return report


# ---------------------------------------------------------------------------
# Unified verification entry point
# ---------------------------------------------------------------------------


def _native_binomial_rate(k: int, n: int) -> dict[str, Any]:
    """Recompute the reported fraction and two-sided Wilson limits from counts."""
    value = interval = None
    if n:
        p = k / n
        scale = 1.96**2 * (1 / n)
        midpoint = p + scale / 2
        radius = math.sqrt(scale * (p * (1 - p) + scale / 4))
        interval = [
            round(max(0.0, (midpoint - radius) / (1 + scale)), 6),
            round(min(1.0, (midpoint + radius) / (1 + scale)), 6),
        ]
        value = round(p, 6)
    return {"numerator": k, "denominator": n, "value": value, "wilson_95": interval}


def _matches_native_rate(recorded: Any, expected: dict[str, Any]) -> bool:
    if not isinstance(recorded, dict) or recorded != expected:
        return False
    if type(recorded["numerator"]) is not int or type(recorded["denominator"]) is not int:
        return False
    if expected["value"] is None:
        return True
    return type(recorded["value"]) in (int, float) and all(
        type(bound) in (int, float) for bound in recorded["wilson_95"]
    )


def _native_split_errors(proof: Any, evaluation_hash: str, attempts: int) -> list[str]:
    if not isinstance(proof, dict) or proof.get("schema") != "textforensics.disjointness-proof/v2":
        return ["held-out native verdicts require a source-group split proof"]
    errors = []
    development = proof.get("training_hash")
    if (
        not isinstance(development, str)
        or len(development) != 64
        or any(c not in "0123456789abcdef" for c in development)
        or development == evaluation_hash
        or proof.get("evaluation_hash") != evaluation_hash
    ):
        errors.append(
            "split proof must identify the distinct development and scored evaluation files"
        )
    if (
        type(proof.get("training_count")) is not int
        or proof["training_count"] <= 0
        or type(proof.get("evaluation_count")) is not int
        or proof["evaluation_count"] != attempts
        or attempts <= 0
    ):
        errors.append(
            "split proof counts must cover a nonempty development file and every attempted evaluation row"
        )
    if (
        proof.get("status") != "verified"
        or proof.get("errors") != []
        or any(
            type(proof.get(key)) is not int or proof[key] != 0
            for key in ("overlap_count", "group_overlap_count")
        )
    ):
        errors.append(
            "split proof must record complete checks with zero sample and source-group overlap"
        )
    return errors


def _verify_native_observations(
    result: dict[str, Any], native_split: tuple[str | Path, str | Path] | None
) -> dict[str, Any]:
    from .benchmark import benchmark_native_jsonl
    from .detectors import BuiltinHeuristicDetector

    if native_split is None:
        return {
            "valid": False,
            "errors": ["detector replay requires the original split files"],
            "recomputed_metrics": {},
            "native_observations": "not_checked",
        }
    report = verify_benchmark(result, native_split=native_split)
    report["native_observations"] = "not_checked"
    if not report["valid"]:
        return report

    paired = result["schema"] == "textforensics.paired-native-verdict-benchmark/v1"
    base = result["benchmark"] if paired else result
    detector = BuiltinHeuristicDetector()
    if any(
        base[key] != getattr(detector, key)
        for key in ("detector_id", "detector_version", "detector_family")
    ):
        report["native_observations"] = "unavailable"
        report["errors"].append(
            "the recorded detector does not match the available built-in adapter"
        )
    else:
        try:
            measured = benchmark_native_jsonl(
                native_split[1],
                detector=detector,
                development_path=native_split[0],
                analysis_profile=base["analysis_profile"],
                pair_by=result["pair_by"] if paired else None,
            )
        except (ValueError, OSError):
            report["native_observations"] = "unavailable"
            report["errors"].append("could not measure the verified split again")
        else:
            if measured == result:
                report["native_observations"] = "reproduced"
            else:
                report["native_observations"] = "mismatch"
                report["errors"].append("detector replay did not reproduce the benchmark artifact")
    report["valid"] = not report["errors"]
    return report


def _verify_paired_native_benchmark(
    result: dict[str, Any], native_split: tuple[str | Path, str | Path] | None
) -> dict[str, Any]:
    from .benchmark import SOURCE_GROUP_FIELDS, _native_pair_layout

    base = result.get("benchmark")
    if not isinstance(base, dict) or base.get("schema") not in (
        "textforensics.native-verdict-benchmark/v1",
        "textforensics.native-verdict-benchmark/v2",
    ):
        return {
            "valid": False,
            "errors": ["pairing requires a native verdict benchmark"],
            "recomputed_metrics": {},
        }
    report = verify_benchmark(base, native_split=native_split)
    report["pair_files"] = "not_supplied" if native_split is None else "not_checked"
    if not report["valid"]:
        return report
    errors = report["errors"]
    field, count, digest = (
        result.get("pair_by"),
        result.get("pair_count"),
        result.get("assignment_sha256"),
    )
    if field not in SOURCE_GROUP_FIELDS or type(count) is not int or count <= 0:
        errors.append("pair_by and pair_count must identify a nonempty paired design")
    if (
        not isinstance(digest, str)
        or len(digest) != 64
        or any(char not in "0123456789abcdef" for char in digest)
    ):
        errors.append("assignment_sha256 must identify the row pairing")
    if base["skipped"]:
        errors.append("paired measurement requires every evaluation row")
    check_files = native_split is not None and not errors
    matrix = result.get("transitions")
    human, ai = base["counts"]["human"], base["counts"]["ai"]
    if (
        not isinstance(matrix, dict)
        or matrix.keys() != human.keys()
        or any(
            not isinstance(row, dict)
            or row.keys() != ai.keys()
            or any(type(v) is not int or v < 0 for v in row.values())
            for row in matrix.values()
        )
    ):
        errors.append("transitions require nonnegative integer counts for every pair of outcomes")
    elif (
        sum(human.values()) != count
        or any(sum(matrix[key].values()) != value for key, value in human.items())
        or any(sum(row[key] for row in matrix.values()) != value for key, value in ai.items())
    ):
        errors.append("transition totals disagree with the pair count or human and AI outcomes")
    if check_files and native_split is not None:
        report["pair_files"] = "mismatch"
        try:
            positions, actual_assignment, actual_file = _native_pair_layout(native_split[1], field)
        except (ValueError, OSError):
            errors.append("original evaluation file does not contain the declared pairs")
        else:
            if (
                len(positions) == count
                and actual_assignment == digest
                and actual_file == base["dataset_sha256"]
            ):
                report["pair_files"] = "verified"
            else:
                errors.append("original evaluation file does not reproduce the recorded pairing")
    report["valid"] = not errors
    return report


def _verify_native_verdict_benchmark(
    result: dict[str, Any], *, native_split: tuple[str | Path, str | Path] | None
) -> dict[str, Any]:
    errors = []
    recomputed = {}
    held_out = result["schema"] == "textforensics.native-verdict-benchmark/v2"
    expected_mode = "held_out_native_verdict" if held_out else "diagnostic_native_verdict"
    if result.get("mode") != expected_mode:
        errors.append(f"native verdict benchmark requires {expected_mode} mode")
    for field in ("detector_id", "detector_version", "detector_family"):
        if not isinstance(result.get(field), str) or not result[field].strip():
            errors.append(f"{field} must identify the measured adapter")
    digest = result.get("dataset_sha256")
    if (
        not isinstance(digest, str)
        or len(digest) != 64
        or any(c not in "0123456789abcdef" for c in digest)
    ):
        errors.append("dataset_sha256 must identify the input bytes")
    if "analysis_profile" not in result or result["analysis_profile"] not in (
        None,
        "canonical-lf/v1",
    ):
        errors.append("unknown or missing analysis_profile")
    if type(result.get("skipped")) is not int or result["skipped"] < 0:
        errors.append("skipped must be a non-negative integer")
    counts = result.get("counts")
    rates = result.get("rates")
    labels = {"ai", "human"}
    if (
        not isinstance(counts, dict)
        or set(counts) != labels
        or not isinstance(rates, dict)
        or set(rates) != labels
    ):
        return {
            "valid": False,
            "errors": [*errors, "counts and rates require both reference classes"],
            "recomputed_metrics": {},
        }
    observations = attempts = 0
    class_attempts: dict[str, int] = {}
    for label in sorted(labels):
        row = counts[label]
        if (
            not isinstance(row, dict)
            or set(row) != {"ai_like", "human_like", "abstain", "failed"}
            or any(type(v) is not int or v < 0 for v in row.values())
        ):
            errors.append(f"invalid categorical counts for {label}")
            continue
        attempted = sum(row.values())
        attempts += attempted
        class_attempts[label] = attempted
        observed = attempted - row["failed"]
        decided = observed - row["abstain"]
        observations += observed
        fractions = {
            "ai_like_per_observation": (row["ai_like"], observed),
            "ai_like_per_decision": (row["ai_like"], decided),
            "decision_coverage": (decided, attempted),
        }
        recomputed[label] = {
            key: _native_binomial_rate(*counts_) for key, counts_ in fractions.items()
        }
        reported = rates[label]
        if not isinstance(reported, dict) or set(reported) != set(fractions):
            errors.append(f"invalid rate fields for {label}")
            continue
        for key, expected in recomputed[label].items():
            if not _matches_native_rate(reported[key], expected):
                errors.append(f"{label}.{key} disagrees with categorical counts")
    directions = result.get("native_score_directions")
    if (
        not isinstance(directions, list)
        or any(
            d not in ("higher_means_ai", "lower_means_ai", "unknown", "not_applicable")
            for d in directions
        )
        or directions != sorted(set(directions))
        or len(directions) > observations
        or bool(directions) != bool(observations)
    ):
        errors.append("native_score_directions must describe the observed predictions")
    report = {"errors": errors, "recomputed_metrics": recomputed}
    if held_out:
        proof = result.get("disjointness_proof")
        proof_errors = _native_split_errors(proof, digest, attempts)
        errors.extend(proof_errors)
        if result.get("skipped") != 0:
            errors.append("a held-out native benchmark requires every evaluation row")
        report["split_files"] = "not_supplied"
        if native_split is not None:
            from .benchmark import prove_disjointness

            actual = prove_disjointness(*native_split)
            if proof_errors or actual.status != "verified" or actual.to_dict() != proof:
                report["split_files"] = "mismatch"
                errors.append(
                    "original development and evaluation files do not reproduce the recorded split proof"
                )
            else:
                reference_error = _native_reference_error(native_split[1], class_attempts, digest)
                if reference_error is None:
                    report["split_files"] = "verified"
                else:
                    report["split_files"] = "mismatch"
                    errors.append(reference_error)
    return {"valid": not errors, **report}


def _native_reference_error(
    evaluation: str | Path,
    class_attempts: dict[str, int],
    digest: str,
) -> str | None:
    from .benchmark import _visit_labelled_text

    counts = {"ai": 0, "human": 0}

    def count(label: str, _row: dict, _line_number: int) -> None:
        counts[label] += 1

    try:
        _, file_digest = _visit_labelled_text(evaluation, count, strict=True)
    except (OSError, ValueError):
        return "could not read valid reference labels from the evaluation file"
    if file_digest != digest:
        return "the evaluation file changed while checking reference labels"
    if counts != class_attempts:
        return "evaluation reference class counts disagree with the recorded attempts"
    return None


@dataclass(slots=True)
class VerificationReport:
    """Aggregated verification report."""

    case_file: dict[str, Any] | None = None
    calibration: dict[str, Any] | None = None
    benchmark: dict[str, Any] | None = None
    overall_valid: bool = False

    def to_dict(self) -> dict[str, Any]:
        """Convert the report to its serialized representation.

        Returns:
            The overall result and available per-artifact check records.
        """
        return {
            "schema": "textforensics.verification-report/v1",
            "overall_valid": self.overall_valid,
            "case_file": self.case_file,
            "calibration": self.calibration,
            "benchmark": self.benchmark,
        }


def verify_all(
    case_payload: dict[str, Any] | None = None,
    calibration_artifact: dict[str, Any] | None = None,
    benchmark_result: dict[str, Any] | None = None,
    *,
    native_split: tuple[str | Path, str | Path] | None = None,
    rerun_native: bool = False,
    threshold_split: tuple[str | Path, str | Path] | None = None,
    threshold_fit: str | Path | None = None,
) -> VerificationReport:
    """Verify the supplied case, calibration, or benchmark artifacts.

    Args:
        case_payload: Parsed case JSON, when supplied.
        calibration_artifact: Parsed calibration or selection artifact.
        benchmark_result: Parsed benchmark or evaluation result.
        native_split: Original development and evaluation paths when
            checking a held-out native benchmark's split.
        rerun_native: Repeat the supplied native benchmark with the exact
            built-in CPU adapter.
        threshold_split: Original fit and evaluation files for a held-out
            v2 threshold evaluation.
        threshold_fit: Original fit file for a v2 threshold selection.
            When both threshold replay options are supplied, the selection
            and evaluation must describe the same scorer, fit file and cutoff.

    Returns:
        Per-artifact checks and a flag indicating whether all requested
        checks passed. Check fields are empty for artifacts omitted by the
        caller.
    """
    report = VerificationReport()
    results = []

    if case_payload is not None:
        # The case-file part is the combined verification (N-version
        # replay AND primary-path seal check) — see
        # verify_case_file_combined.  A file must pass both.
        report.case_file = verify_case_file_combined(case_payload)
        results.append(report.case_file)

    if calibration_artifact is not None:
        report.calibration = verify_calibration(calibration_artifact, threshold_fit=threshold_fit)
        results.append(report.calibration)
    elif threshold_fit is not None:
        report.calibration = {
            "valid": False,
            "errors": ["original fit file requires a calibration artifact"],
            "checks": {},
        }
        results.append(report.calibration)

    if benchmark_result is not None:
        link_requested = threshold_fit is not None and threshold_split is not None
        link_error = None
        if link_requested:
            link_error = _threshold_link_error(
                calibration_artifact, report.calibration, benchmark_result
            )
        if link_error:
            report.benchmark = {
                "valid": False,
                "errors": [link_error],
                "recomputed_metrics": {},
                "threshold_selection": "unverified",
                "split_files": "not_checked",
                "threshold_observations": "not_checked",
            }
        else:
            report.benchmark = verify_benchmark(
                benchmark_result,
                native_split=native_split,
                rerun_native=rerun_native,
                threshold_split=threshold_split,
            )
            if link_requested:
                report.benchmark["threshold_selection"] = "matched"
        results.append(report.benchmark)
    elif native_split is not None or rerun_native or threshold_split is not None:
        report.benchmark = {
            "valid": False,
            "errors": ["original split files require a benchmark result"],
            "recomputed_metrics": {},
        }
        results.append(report.benchmark)

    report.overall_valid = all(r.get("valid", False) for r in results)
    return report


def _threshold_link_error(
    selection: dict[str, Any] | None,
    selection_report: dict[str, Any] | None,
    evaluation: dict[str, Any],
) -> str | None:
    """Check that the reproduced selection belongs to the held-out result.

    Args:
        selection: Original threshold selection artifact.
        selection_report: Result of replaying the selection.
        evaluation: Held-out threshold result under verification.

    Returns:
        An explanation if the artifacts cannot be linked, otherwise None.
    """
    from .calibration import EVALUATION_RESULT_V2_SCHEMA

    if (
        selection is None
        or not selection_report
        or selection_report.get("fit_observations") != "reproduced"
    ):
        return "linked threshold replay requires a reproduced threshold selection"
    if (
        not isinstance(evaluation, dict)
        or evaluation.get("schema") != EVALUATION_RESULT_V2_SCHEMA
        or evaluation.get("evaluation_mode") != "held_out"
    ):
        return "linked threshold replay requires a held-out v2 threshold evaluation"
    fields = ("calibration_dataset_hash", "operating_point", "threshold")
    differences = [field for field in fields if evaluation.get(field) != selection[field]]
    if differences:
        return "selection and held-out evaluation differ in " + ", ".join(differences)
    return None


def verify_case_file_path(path: str | Path) -> VerificationReport:
    """Verify a case JSON file and return a report object.

    Args:
        path: Path to the saved case.

    Returns:
        A report containing the two case verification results or a case
        input error.
    """
    payload, error = _load_case_file_payload(path)
    if error is not None:
        return VerificationReport(
            case_file={
                "valid": False,
                "errors": [error],
                "seal_verified": False,
                "trust_map_verified": False,
                "dimensions": {},
            },
            overall_valid=False,
        )
    if not isinstance(payload, dict):
        return VerificationReport(
            case_file={
                "valid": False,
                "errors": ["case file must be a JSON object"],
                "seal_verified": False,
                "trust_map_verified": False,
                "dimensions": {},
            },
            overall_valid=False,
        )
    try:
        return verify_all(case_payload=payload)
    except RecursionError as exc:
        # A deeply nested object can exceed the Python recursion budget
        # in a downstream helper (deepcopy, _sanitize_for_json, ...).
        # The contract is to never raise for bad input: it is a
        # structured invalid, not a crash.
        return VerificationReport(
            case_file={
                "valid": False,
                "errors": [f"invalid JSON: {exc}"],
                "seal_verified": False,
                "trust_map_verified": False,
                "dimensions": {},
            },
            overall_valid=False,
        )


__all__ = [
    "verify_case_file",
    "verify_case_file_combined",
    "verify_case_file_path",
    "verify_case_file_path_combined",
    "verify_calibration",
    "verify_benchmark",
    "verify_all",
    "VerificationReport",
]


def _scoring_number_is_finite(value: int | float) -> bool:
    """Check floating-point representability on the built-in scoring scale."""
    try:
        return math.isfinite(value)
    except OverflowError:
        return False


def _check_legacy_fit_target(
    artifact: dict[str, Any], selection: bool, errors: list[str], checks: dict[str, bool]
) -> None:
    """Check supplied legacy target metadata without changing valid report fields."""
    if selection:
        return
    value = artifact.get("target_false_positive_rate")
    if value is not None and (type(value) not in (int, float) or not 0 <= value <= 1):
        errors.append("target_false_positive_rate must be a number in [0, 1]")
        checks["target_false_positive_rate"] = False
