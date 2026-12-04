"""Combine local revision exports into a portable process-evidence report."""

from __future__ import annotations

import hashlib
from collections.abc import Iterable
from pathlib import Path
from typing import Any

from .docx_history import DOCX_REVISION_SCHEMA
from .evidence import canonical_json_bytes
from .git_history import GIT_FILE_HISTORY_SCHEMA
from .probe_metrics import strict_json_loads
from .schema import validate

PROCESS_PROVENANCE_SCHEMA = "textforensics.process-provenance/v1"

_SOURCE_SCHEMA_NAMES = {
    DOCX_REVISION_SCHEMA: "docx-revisions",
    GIT_FILE_HISTORY_SCHEMA: "git-file-history",
}


def _source_report_errors(payload: Any) -> list[str]:
    """Check that a source report is a supported revision export.

    Args:
        payload: Parsed JSON value supplied as local process evidence.

    Returns:
        Validation errors, or an empty list for a supported valid export.
    """
    version = payload.get("schema") if isinstance(payload, dict) else None
    if not isinstance(version, str) or version not in _SOURCE_SCHEMA_NAMES:
        return ["Expected a supported Git file history or DOCX revisions export."]
    return validate(payload, _SOURCE_SCHEMA_NAMES[version])


def _payload_digest(payload: dict[str, Any]) -> str:
    """Hash a local revision report's deterministic JSON.

    Args:
        payload: A valid revision export.

    Returns:
        The hexadecimal SHA-256 digest of compact UTF-8 JSON with sorted keys.
    """
    return hashlib.sha256(canonical_json_bytes(payload)).hexdigest()


def build_process_provenance(paths: Iterable[str | Path]) -> dict[str, Any]:
    """Collect and bind one or more saved local revision reports.

    Args:
        paths: UTF-8 JSON files produced by the Git file history or DOCX
            revisions importer.

    Returns:
        A portable process-provenance document containing the validated
        source objects and their digests, in ascending digest order.
        Repeated copies of an equal source object appear once.

    Raises:
        ValueError: No paths were supplied, or a revision report is invalid.
        OSError: A source report could not be opened or read.
        RuntimeError: JSON Schema validation is unavailable.
    """
    sources: dict[str, dict[str, Any]] = {}
    for value in paths:
        path = Path(value)
        try:
            payload = strict_json_loads(path.read_text(encoding="utf-8"))
            errors = _source_report_errors(payload)
            if errors:
                raise ValueError(errors[0])
            digest = _payload_digest(payload)
        except ValueError as exc:
            raise ValueError(f"{path}: {exc}") from exc
        sources[digest] = payload
    if not sources:
        raise ValueError("Supply at least one local revision export.")
    return {
        "schema": PROCESS_PROVENANCE_SCHEMA,
        "sources": [
            {"payload_sha256": digest, "payload": sources[digest]} for digest in sorted(sources)
        ],
    }


def _process_provenance_errors(report: dict[str, Any]) -> list[str]:
    """Check nested report schemas and reproduce their digests.

    Args:
        report: Portable report that has passed top-level schema validation.

    Returns:
        Nested validation, digest mismatch, or digest ordering errors.
    """
    errors: list[str] = []
    previous = ""
    for index, source in enumerate(report["sources"]):
        prefix = f"sources.{index}"
        claimed = source["payload_sha256"]
        if claimed <= previous:
            errors.append(f"{prefix}.payload_sha256: expected unique digests in ascending order.")
        previous = claimed
        payload = source["payload"]
        source_errors = _source_report_errors(payload)
        if source_errors:
            errors.extend(f"{prefix}.payload: {error}" for error in source_errors)
            continue
        try:
            actual = _payload_digest(payload)
        except ValueError as exc:
            errors.append(f"{prefix}.payload: {exc}")
        else:
            if claimed != actual:
                errors.append(f"{prefix}.payload_sha256: digest differs from the source report.")
    return errors
