"""Depth limits for JSON readers that use the standard decoder's semantics."""

from __future__ import annotations

import json
from typing import Any

from .probe_metrics import _check_json_nesting_depth


def checked_json_text(data: str | bytes | bytearray) -> str:
    """Normalize bytes as json.loads does and check nesting before decoding."""
    if isinstance(data, (bytes, bytearray)):
        data = data.decode(json.detect_encoding(data), "surrogatepass")
    try:
        _check_json_nesting_depth(data)
    except ValueError as exc:
        # Preserve the decoder exception contract without attaching input text.
        raise json.JSONDecodeError(str(exc), "", 0) from exc
    return data


def bounded_json_loads(data: str | bytes | bytearray) -> Any:
    """Decode JSON with a depth limit and the normal json.loads value semantics."""
    return json.loads(checked_json_text(data))
