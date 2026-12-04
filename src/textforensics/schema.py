"""Read and validate the installed artifact schemas.

Use :func:`list_schemas` for discovery, :func:`load_schema` for the
packaged definitions, and :func:`validate` for validation. Reading the
catalog works with the core installation. Structural validation uses
the optional ``jsonschema`` dependency.

Versioning contract
-------------------
Supported versions come from the schema's top-level ``schema`` property
definition, using ``enum`` or ``const``. :func:`validate` reports an
unsupported version in its error list. :func:`load_schema` raises
``ValueError`` when an explicitly requested version is unsupported.
The enterprise-policy schema is unversioned.

Trust Map dimensions
-------------------------------
:const:`DECLARED_TRUST_MAP_DIMENSIONS` derives the shared set of v2 and v3
dimension names from ``trust.TRUST_DIMENSIONS``.

Bundle and Trust Map version compatibility
----------------------------------------------
The bundle version describes the artifact format. The Trust Map
version describes the derivation and coverage vocabulary. The
supported pairs are

* ``forensic-bundle/v1`` accepts ``trust-map/v1`` or ``trust-map/v2``;
* ``forensic-bundle/v2`` accepts ``trust-map/v2`` or ``trust-map/v3``.

See :const:`ACCEPTED_BUNDLE_TRUST_MAP_PAIRS` and
:func:`validate_bundle_trust_map_pair`.
"""

from __future__ import annotations

import json
from collections.abc import Mapping
from functools import lru_cache
from importlib.resources import files
from typing import Any

from .probe_metrics import reject_nonfinite_value
from .trust import TRUST_DIMENSIONS, TRUST_STATES, TRUST_STATES_V3

# The single declared Trust Map dimension set (C10/C23).  Aliased from
# trust.TRUST_DIMENSIONS — do not define a second list anywhere.
DECLARED_TRUST_MAP_DIMENSIONS: frozenset[str] = frozenset(TRUST_DIMENSIONS)
DECLARED_TRUST_MAP_STATES_V2: frozenset[str] = frozenset(TRUST_STATES)
DECLARED_TRUST_MAP_STATES_V3: frozenset[str] = frozenset(TRUST_STATES_V3)

_SCHEMA_NAMES = {
    "candidate-manifest": "candidate-manifest.schema.json",
    "case-file": "case-file.schema.json",
    "detector-result": "detector-result.schema.json",
    "docx-revisions": "docx-revisions.schema.json",
    "enterprise-policy": "enterprise-policy.schema.json",
    "evaluation-result": "evaluation-result.schema.json",
    "evidence-manifest": "evidence-manifest.schema.json",
    "evidence-record": "evidence-record.schema.json",
    "evidence-registry": "evidence-registry.schema.json",
    "forensic-bundle": "forensic-bundle.schema.json",
    "git-file-history": "git-file-history.schema.json",
    "input-conditions": "input-conditions.schema.json",
    "mixed-origin-report": "mixed-origin-report.schema.json",
    "native-operating-point-assessment": "native-operating-point-assessment.schema.json",
    "native-study-family": "native-study-family.schema.json",
    "native-study-plan": "native-study-plan.schema.json",
    "paired-probe-diagnostic": "paired-probe-diagnostic.schema.json",
    "probe-run": "probe-run.schema.json",
    "process-provenance": "process-provenance.schema.json",
    "run-artifact": "run-artifact.schema.json",
    "runtime-evidence-registry": "runtime-evidence-registry.schema.json",
    "sealed-bundle-manifest": "sealed-bundle-manifest.schema.json",
    "segment-anomaly-assessment": "segment-anomaly-assessment.schema.json",
    "sentence-boundary-map": "sentence-boundary-map.schema.json",
    "threshold-selection": "threshold-selection.schema.json",
    "trust-map": "trust-map.schema.json",
    "validation-registry": "validation-registry.schema.json",
}

# C23 compatibility decision (see module docstring): which
# (forensic-bundle version, trust-map version) pairs are accepted.
# The bundle version tracks the container contract; the map version
# tracks the derivation engine.  A pair outside this table is rejected
# by the bundle schema, the sealer, and both verifiers alike.
ACCEPTED_BUNDLE_TRUST_MAP_PAIRS: frozenset[tuple[str, str]] = frozenset(
    {
        ("textforensics.forensic-bundle/v1", "textforensics.trust-map/v1"),
        ("textforensics.forensic-bundle/v1", "textforensics.trust-map/v2"),
        ("textforensics.forensic-bundle/v2", "textforensics.trust-map/v2"),
        ("textforensics.forensic-bundle/v2", "textforensics.trust-map/v3"),
    }
)


@lru_cache(maxsize=16)
def load_schema(name: str, *, version: str | None = None) -> dict[str, Any]:
    """Load a packaged JSON Schema document.

    Treat the returned dictionary and its nested values as read-only.
    Copy the document before modifying it.

    Args:
        name: A catalog name returned by :func:`list_schemas`.
        version: Optional payload version, such as
            ``textforensics.trust-map/v3``. The version must be supported
            by the packaged document when supplied.

    Returns:
        The cached schema document. A version check returns the same
        document contents used for all versions of that catalog entry.

    Raises:
        ValueError: The schema name is unknown or the version is unsupported.
    """
    try:
        filename = _SCHEMA_NAMES[name]
    except KeyError as exc:
        raise ValueError(
            f"Unknown schema {name!r}. Available: {', '.join(sorted(_SCHEMA_NAMES))}"
        ) from exc
    if version is not None:
        supported = supported_versions(name)
        if version not in supported:
            raise ValueError(
                f"Unsupported schema version {version!r} for {name!r}. "
                f"Supported versions: {', '.join(sorted(supported)) or 'none (unversioned schema)'}"
            )
    resource = files("textforensics").joinpath("schemas", filename)
    return json.loads(resource.read_text(encoding="utf-8"))


def supported_versions(name: str) -> frozenset[str]:
    """Read the payload versions declared by a packaged schema.

    Args:
        name: Packaged schema name.

    Returns:
        Accepted version identifiers, or an empty set for an unversioned
        schema.

    Raises:
        ValueError: The schema name is unknown.
    """
    schema = load_schema(name)
    version_property = schema.get("properties", {}).get("schema", {})
    if "enum" in version_property:
        return frozenset(version_property["enum"])
    if "const" in version_property:
        return frozenset({version_property["const"]})
    return frozenset()


_VALIDATOR_REQUIRED = (
    "jsonschema is required for validation. "
    "Install or repair jsonschema (>=4.23,<5), or use the 'dev' extra."
)


def _get_validator(schema: dict[str, Any]):
    """Create a Draft 2020-12 validator on demand.

    Args:
        schema: Parsed JSON Schema document.

    Returns:
        The validator configured for the supplied schema.

    Raises:
        RuntimeError: The optional validator could not be loaded.
    """
    try:
        from jsonschema import Draft202012Validator
    except ImportError as exc:
        raise RuntimeError(_VALIDATOR_REQUIRED) from exc
    if not callable(Draft202012Validator):
        raise RuntimeError(_VALIDATOR_REQUIRED)
    return Draft202012Validator(schema)


def _schema_errors(validator, payload: Any, *path: str | int) -> list[str]:
    """Format structural validation errors in path order.

    Args:
        validator: Draft 2020-12 validator configured for the payload.
        payload: JSON-compatible value to check.
        *path: Parent field names and array indices for nested validation.

    Returns:
        Error messages prefixed by their dot-separated paths.
    """
    errors = sorted(validator.iter_errors(payload), key=lambda error: error.path)
    return [f"{'.'.join(map(str, (*path, *error.path)))}: {error.message}" for error in errors]


def _version_error(payload: Any, name: str) -> list[str]:
    """Report an unsupported string payload version.

    Args:
        payload: JSON-compatible value that may have a ``schema`` field.
        name: Packaged schema name.

    Returns:
        A one-element error list for an unsupported string version of a
        versioned schema. Structural validation handles other violations.
    """
    if not isinstance(payload, dict):
        return []
    value = payload.get("schema")
    if not isinstance(value, str):
        return []
    supported = supported_versions(name)
    if supported and value not in supported:
        return [
            f"unsupported schema version {value!r} for {name!r}; "
            f"supported versions: {', '.join(sorted(supported))}"
        ]
    return []


def _validate_named(payload: dict[str, Any], name: str) -> list[str]:
    """Check a payload's version and structure against a named schema.

    Args:
        payload: JSON object to check.
        name: Packaged schema name.

    Returns:
        Validation errors, with the version diagnostic first when present.

    Raises:
        ValueError: The schema name is unknown.
        RuntimeError: JSON Schema validation is unavailable.
    """
    errors = _version_error(payload, name)
    schema = load_schema(name)
    validator = _get_validator(schema)
    errors.extend(_schema_errors(validator, payload))
    return errors


def _process_source_errors(payload: Any) -> list[str]:
    """Check that the value is a supported local revision export.

    Args:
        payload: Decoded JSON candidate for portable process evidence.

    Returns:
        Validation errors, or an empty list for a supported valid export.
    """
    version = payload.get("schema") if isinstance(payload, dict) else None
    if isinstance(version, str):
        for name in ("docx-revisions", "git-file-history"):
            if version in supported_versions(name):
                return _validate_named(payload, name)
    return ["Expected a supported Git file history or DOCX revisions export."]


def _process_provenance_errors(report: dict[str, Any]) -> list[str]:
    """Check nested report schemas and reproduce their digests.

    Args:
        report: Portable report that has passed top-level schema validation.

    Returns:
        Nested validation, digest mismatch, or digest ordering errors.
    """
    from .evidence import _sha256_payload

    errors: list[str] = []
    previous = ""
    for index, source in enumerate(report["sources"]):
        prefix = f"sources.{index}"
        claimed = source["payload_sha256"]
        if claimed <= previous:
            errors.append(f"{prefix}.payload_sha256: expected unique digests in ascending order.")
        previous = claimed
        payload = source["payload"]
        source_errors = _process_source_errors(payload)
        if source_errors:
            errors.extend(f"{prefix}.payload: {error}" for error in source_errors)
            continue
        try:
            actual = _sha256_payload(payload)
        except ValueError as exc:
            errors.append(f"{prefix}.payload: {exc}")
        else:
            if claimed != actual:
                errors.append(f"{prefix}.payload_sha256: digest differs from the source report.")
    return errors


def validate_forensic_bundle(bundle: dict[str, Any]) -> list[str]:
    """Validate a forensic bundle against its schema.

    Args:
        bundle: Serialized forensic bundle.

    Returns:
        Validation errors, or an empty list when the bundle passes.

    Raises:
        RuntimeError: JSON Schema validation is unavailable.
    """
    return _validate_named(bundle, "forensic-bundle")


def validate_detector_result(result: dict[str, Any]) -> list[str]:
    """Validate a detector result against its schema.

    Args:
        result: Serialized detector observation.

    Returns:
        Validation errors, or an empty list when the result passes.

    Raises:
        RuntimeError: JSON Schema validation is unavailable.
    """
    return _validate_named(result, "detector-result")


def validate_case_file(case: dict[str, Any]) -> list[str]:
    """Validate a case file against its schema.

    Args:
        case: Serialized case file.

    Returns:
        Validation errors, or an empty list when the case file passes.

    Raises:
        RuntimeError: JSON Schema validation is unavailable.
    """
    return _validate_named(case, "case-file")


def validate_candidate_manifest(manifest: dict[str, Any]) -> list[str]:
    """Validate a candidate release manifest.

    Args:
        manifest: Serialized candidate release manifest.

    Returns:
        Validation errors, or an empty list when the manifest passes.

    Raises:
        RuntimeError: JSON Schema validation is unavailable.
    """
    return _validate_named(manifest, "candidate-manifest")


def validate_trust_map(trust_map: dict[str, Any]) -> list[str]:
    """Validate a Trust Map against its schema.

    Args:
        trust_map: Serialized Trust Map. Use
            :func:`validate_trust_map_completeness` for dimension and
            coverage consistency checks.

    Returns:
        Validation errors, or an empty list when the map passes.

    Raises:
        RuntimeError: JSON Schema validation is unavailable.
    """
    return _validate_named(trust_map, "trust-map")


def validate_evidence_record(record: dict[str, Any]) -> list[str]:
    """Validate a detector validation-evidence record.

    Args:
        record: Serialized validation-evidence record.

    Returns:
        Validation errors, or an empty list when the record passes.

    Raises:
        RuntimeError: JSON Schema validation is unavailable.
    """
    return _validate_named(record, "evidence-record")


def validate_enterprise_policy(policy: dict[str, Any]) -> list[str]:
    """Validate an enterprise policy against its schema.

    Args:
        policy: Serialized enterprise policy.

    Returns:
        Validation errors, or an empty list when the policy passes.

    Raises:
        RuntimeError: JSON Schema validation is unavailable.
    """
    return _validate_named(policy, "enterprise-policy")


def validate_evidence_registry(registry: dict[str, Any]) -> list[str]:
    """Validate a published evidence registry.

    Args:
        registry: Serialized published evidence registry.

    Returns:
        Validation errors, or an empty list when the registry passes.

    Raises:
        RuntimeError: JSON Schema validation is unavailable.
    """
    return _validate_named(registry, "evidence-registry")


def validate_validation_registry(registry: dict[str, Any]) -> list[str]:
    """Validate a detector evidence registry and its nested records.

    Args:
        registry: Validation registry in its serialized object form.

    Returns:
        Validation errors, including the paths of invalid nested records.
        An empty list means the registry and its records passed.

    Raises:
        RuntimeError: JSON Schema validation is unavailable.
    """
    return validate(registry, "validation-registry")


def validate_run_artifact(artifact: dict[str, Any]) -> list[str]:
    """Validate a recorded run artifact.

    Args:
        artifact: Serialized artifact metadata for a recorded run.

    Returns:
        Validation errors, or an empty list when the artifact passes.

    Raises:
        RuntimeError: JSON Schema validation is unavailable.
    """
    return _validate_named(artifact, "run-artifact")


def validate_sealed_bundle_manifest(manifest: dict[str, Any]) -> list[str]:
    """Validate a sealed bundle manifest against its schema.

    Args:
        manifest: Serialized manifest describing a sealed bundle.

    Returns:
        Validation errors, or an empty list when the manifest passes.

    Raises:
        RuntimeError: JSON Schema validation is unavailable.
    """
    return _validate_named(manifest, "sealed-bundle-manifest")


def validate_evidence_manifest(manifest: dict[str, Any]) -> list[str]:
    """Validate a candidate evidence manifest.

    Args:
        manifest: Serialized candidate evidence manifest.

    Returns:
        Validation errors, or an empty list when the manifest passes.

    Raises:
        RuntimeError: JSON Schema validation is unavailable.
    """
    return _validate_named(manifest, "evidence-manifest")


def validate_probe_run(run: dict[str, Any]) -> list[str]:
    """Validate a longitudinal probe run record.

    Args:
        run: Serialized longitudinal probe run record.

    Returns:
        Validation errors, or an empty list when the run passes.

    Raises:
        RuntimeError: JSON Schema validation is unavailable.
    """
    return _validate_named(run, "probe-run")


def validate_mixed_origin_report(report: dict[str, Any]) -> list[str]:
    """Validate a mixed-origin report.

    Args:
        report: Serialized mixed-origin report.

    Returns:
        Validation errors, or an empty list when the report passes.

    Raises:
        RuntimeError: JSON Schema validation is unavailable.
    """
    return _validate_named(report, "mixed-origin-report")


def list_schemas() -> list[str]:
    """List the installed schema catalog entries.

    Returns:
        Catalog names in alphabetical order.
    """
    return sorted(_SCHEMA_NAMES.keys())


def get_schema_by_name(name: str) -> dict[str, Any]:
    """Load a packaged schema through :func:`load_schema`.

    Args:
        name: A catalog name returned by :func:`list_schemas`.

    Returns:
        The cached schema document. Copy it before making changes.

    Raises:
        ValueError: The schema name is unknown.
    """
    return load_schema(name)


def validate(bundle: dict[str, Any], schema_name: str) -> list[str]:
    """Validate a payload against a named schema.

    The same operation checks nested evidence records in a validation
    registry and ordered source ranges in a sentence-boundary map.
    Paired probe diagnostics and native operating-point assessments also
    require finite and consistent measurements. Native study plans and
    family registrations must produce a representable per-check significance
    level. A registration also requires unique slice IDs and plan digests.
    Threshold selections and evaluations require finite JSON values.
    Process provenance reports verify embedded exports and their digests.

    Args:
        bundle: Serialized object to validate.
        schema_name: A catalog name returned by :func:`list_schemas`.

    Returns:
        Version, structural and applicable consistency errors, or an
        empty list when the supplied object passes.

    Raises:
        ValueError: The schema name is unknown.
        RuntimeError: JSON Schema validation is unavailable.
    """
    if schema_name not in _SCHEMA_NAMES:
        raise ValueError(
            f"Unknown schema {schema_name!r}. Available: {', '.join(sorted(_SCHEMA_NAMES))}"
        )
    errors = _validate_named(bundle, schema_name)
    if schema_name == "validation-registry" and not errors:
        record_validator = _get_validator(load_schema("evidence-record"))
        for index, record in enumerate(bundle["records"]):
            errors.extend(_schema_errors(record_validator, record, "records", index))
    elif schema_name == "process-provenance" and not errors:
        errors.extend(_process_provenance_errors(bundle))
    elif schema_name == "sentence-boundary-map" and not errors:
        length = bundle["input"]["char_count"]
        previous_end = 0
        for index, (start, end) in enumerate(bundle["spans"]):
            if not previous_end <= start < end <= length:
                errors.append(f"spans.{index}: expected an ordered non-overlapping source range.")
            else:
                previous_end = end
    elif schema_name == "paired-probe-diagnostic" and not errors:
        from .paired_probe import _diagnostic_consistency_errors

        try:
            reject_nonfinite_value(bundle)
        except ValueError as exc:
            errors.append(str(exc))
        else:
            errors.extend(_diagnostic_consistency_errors(bundle))
    elif schema_name == "native-operating-point-assessment" and not errors:
        from .native_assessment import _assessment_consistency_errors

        errors.extend(_assessment_consistency_errors(bundle))
    elif schema_name == "native-study-plan" and not errors:
        from ._native_study_plan import _validate_study_plan

        try:
            _validate_study_plan(bundle)
        except ValueError as exc:
            errors.append(str(exc))
    elif schema_name == "native-study-family" and not errors:
        from .native_study import _registered_slices

        try:
            _registered_slices(bundle)
        except ValueError as exc:
            errors.append(str(exc))
    elif schema_name in ("threshold-selection", "evaluation-result") and not errors:
        try:
            reject_nonfinite_value(bundle)
        except ValueError as exc:
            errors.append(str(exc))
    return errors


# ---------------------------------------------------------------------------
# Trust Map completeness (C10) and bundle/map pairing (C23)
# ---------------------------------------------------------------------------

_TRUST_MAP_SCHEMAS = {
    "textforensics.trust-map/v1": "v1",
    "textforensics.trust-map/v2": "v2",
    "textforensics.trust-map/v3": "v3",
}


def _trust_map_version(trust_map: Mapping[str, Any]) -> str | None:
    """Resolve the short revision name for a Trust Map version.

    Args:
        trust_map: Serialized Trust Map with an optional version field.

    Returns:
        The short revision name for a known version, or ``None``.
    """
    identifier = trust_map.get("schema")
    return _TRUST_MAP_SCHEMAS.get(identifier) if isinstance(identifier, str) else None


def validate_trust_map_dimensions(trust_map: Mapping[str, Any]) -> list[str]:
    """Check the dimension names and states in a v2 or v3 Trust Map.

    Each declared dimension must appear once with a state allowed by
    the map version. This check skips legacy v1 maps, missing versions,
    and unknown version strings. A supplied version of another type
    appears in the error list. Use :func:`validate_trust_map` for
    structural and version checks and :func:`validate_trust_map_completeness`
    to check dimension reasons, metadata and coverage.

    Args:
        trust_map: Serialized Trust Map to check.

    Returns:
        Version type and dimension errors, or an empty list when this
        check passes or skips.
    """
    errors: list[str] = []
    if not isinstance(trust_map, Mapping):
        return ["trust_map must be an object"]
    if "schema" in trust_map and not isinstance(trust_map["schema"], str):
        return ["trust_map schema must be a string"]
    version = _trust_map_version(trust_map)
    if version not in ("v2", "v3"):
        return []
    allowed_states = (
        DECLARED_TRUST_MAP_STATES_V3 if version == "v3" else DECLARED_TRUST_MAP_STATES_V2
    )
    dims = trust_map.get("dimensions")
    if not isinstance(dims, list):
        return ["trust_map dimensions is not a list"]
    names: list[str] = []
    for dim in dims:
        if not isinstance(dim, Mapping):
            errors.append("trust_map dimension is not an object")
            continue
        name = dim.get("dimension")
        if not isinstance(name, str) or not name:
            errors.append("trust_map dimension has a missing or empty dimension name")
            continue
        names.append(name)
        state = dim.get("state")
        if not isinstance(state, str) or state not in allowed_states:
            errors.append(
                f"trust_map dimension {name!r} has invalid state {state!r} for trust-map/{version}"
            )
    duplicates = sorted({name for name in names if names.count(name) > 1})
    if duplicates:
        errors.append(f"trust_map dimensions are duplicated: {', '.join(duplicates)}")
    unknown = sorted(set(names) - DECLARED_TRUST_MAP_DIMENSIONS)
    if unknown:
        errors.append(f"trust_map dimensions are not declared: {', '.join(unknown)}")
    missing = sorted(DECLARED_TRUST_MAP_DIMENSIONS - set(names))
    if missing:
        errors.append(f"trust_map dimensions are missing declared dimensions: {', '.join(missing)}")
    return errors


def validate_trust_map_completeness(trust_map: Mapping[str, Any]) -> list[str]:
    """Check the dimensions, metadata and coverage of a v2 or v3 Trust Map.

    This extends :func:`validate_trust_map_dimensions` with checks for
    nonempty dimension reasons, metadata presence and types, and
    coverage counts that agree with the states. The ``stale`` count
    applies to v3. Legacy v1 maps, missing versions, and unknown
    version strings skip the completeness checks. Use
    :func:`validate_trust_map` first for structure and version checks.

    Args:
        trust_map: Serialized Trust Map to check.

    Returns:
        Completeness errors, or an empty list when this check passes
        or skips.
    """
    errors = validate_trust_map_dimensions(trust_map)
    if not isinstance(trust_map, Mapping):
        return errors
    version = _trust_map_version(trust_map)
    if version not in ("v2", "v3"):
        return errors
    dims = trust_map.get("dimensions")
    if isinstance(dims, list):
        for dim in dims:
            if not isinstance(dim, Mapping):
                continue
            reason = dim.get("reason")
            if not isinstance(reason, str) or not reason:
                errors.append(
                    f"trust_map dimension {dim.get('dimension')!r} has a missing or empty reason"
                )
    if not isinstance(trust_map.get("input_conditions"), Mapping):
        errors.append("trust_map input_conditions is missing or not an object")
    if not isinstance(trust_map.get("evidence_registry"), Mapping):
        errors.append("trust_map evidence_registry is missing or not an object")
    generated_at_utc = trust_map.get("generated_at_utc")
    if not isinstance(generated_at_utc, str) or not generated_at_utc:
        errors.append("trust_map generated_at_utc is missing or empty")
    coverage = trust_map.get("coverage")
    expected_keys = (
        {"supported", "partial", "unknown", "out_of_scope", "stale"}
        if version == "v3"
        else {"supported", "partial", "unknown", "out_of_scope"}
    )
    if not isinstance(coverage, Mapping):
        errors.append("trust_map coverage is missing or not an object")
    else:
        coverage_keys = {key for key in coverage if isinstance(key, str)}
        if len(coverage_keys) != len(coverage):
            errors.append("trust_map coverage keys must be strings")
        extra = sorted(coverage_keys - expected_keys)
        if extra:
            errors.append(
                f"trust_map coverage has unexpected keys for trust-map/{version}: "
                f"{', '.join(extra)}"
            )
        missing_keys = sorted(expected_keys - coverage_keys)
        if missing_keys:
            errors.append(
                f"trust_map coverage is missing keys for trust-map/{version}: "
                f"{', '.join(missing_keys)}"
            )
        if isinstance(dims, list):
            counts: dict[str, int] = {key: 0 for key in expected_keys}
            for dim in dims:
                if not isinstance(dim, Mapping):
                    continue
                state = dim.get("state")
                if isinstance(state, str) and state in counts:
                    counts[state] += 1
            for key in sorted(expected_keys):
                value = coverage.get(key)
                if isinstance(value, bool) or not isinstance(value, int) or value < 0:
                    errors.append(f"trust_map coverage[{key!r}] is not a non-negative integer")
                elif value != counts[key]:
                    errors.append(
                        f"trust_map coverage[{key!r}] is {value} "
                        f"but {counts[key]} dimensions carry that state"
                    )
    return errors


def validate_bundle_trust_map_pair(bundle_schema: Any, trust_map_schema: Any) -> list[str]:
    """Check whether a forensic bundle version can contain a Trust Map version.

    Args:
        bundle_schema: Value of the bundle's ``schema`` field.
        trust_map_schema: Value of the map's ``schema`` field.

    Returns:
        An empty list for a supported pair of version strings, or one
        error listing the supported pairs.
    """
    if (
        isinstance(bundle_schema, str)
        and isinstance(trust_map_schema, str)
        and (bundle_schema, trust_map_schema) in ACCEPTED_BUNDLE_TRUST_MAP_PAIRS
    ):
        return []
    accepted = ", ".join(
        f"{bundle} + {map_schema}" for bundle, map_schema in sorted(ACCEPTED_BUNDLE_TRUST_MAP_PAIRS)
    )
    return [
        "unsupported forensic-bundle/trust-map version pair: "
        f"{bundle_schema!r} with {trust_map_schema!r}; accepted pairs are: {accepted}"
    ]


__all__ = [
    "ACCEPTED_BUNDLE_TRUST_MAP_PAIRS",
    "DECLARED_TRUST_MAP_DIMENSIONS",
    "DECLARED_TRUST_MAP_STATES_V2",
    "DECLARED_TRUST_MAP_STATES_V3",
    "get_schema_by_name",
    "list_schemas",
    "load_schema",
    "supported_versions",
    "validate",
    "validate_bundle_trust_map_pair",
    "validate_candidate_manifest",
    "validate_case_file",
    "validate_detector_result",
    "validate_evidence_manifest",
    "validate_evidence_record",
    "validate_evidence_registry",
    "validate_enterprise_policy",
    "validate_forensic_bundle",
    "validate_mixed_origin_report",
    "validate_probe_run",
    "validate_run_artifact",
    "validate_sealed_bundle_manifest",
    "validate_trust_map",
    "validate_trust_map_completeness",
    "validate_trust_map_dimensions",
    "validate_validation_registry",
]
