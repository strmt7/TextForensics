"""Combine local revision exports into a portable process-evidence report."""

from __future__ import annotations

from collections.abc import Iterable
from pathlib import Path
from typing import Any

from .evidence import _sha256_payload
from .probe_metrics import strict_json_loads
from .schema import _process_source_errors

PROCESS_PROVENANCE_SCHEMA = "textforensics.process-provenance/v1"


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
            errors = _process_source_errors(payload)
            if errors:
                raise ValueError(errors[0])
            digest = _sha256_payload(payload)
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
