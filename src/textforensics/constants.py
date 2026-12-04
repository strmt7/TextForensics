"""Shared process statuses and input field names.

These codes form a stable API for shell/CI consumers. They must not be
reassigned without a deliberate schema bump.
"""

from __future__ import annotations

EXIT_OK = 0  # analysis complete, Trust Map sufficient
EXIT_DOWNGRADED = 1  # analysis complete, coverage partial/insufficient
EXIT_INCOMPLETE = 2  # abstained detectors, missing calibration
EXIT_ERROR = 3  # configuration/runtime error

DRIFT_INCOMPLETE_STATES = frozenset(
    {
        "corpus_mismatch",
        "no_detectors_compared",
        "no_comparable_detectors",
    }
)

SOURCE_GROUP_FIELDS = ("source_document_id", "document_id", "source_id", "group_id")

_EXIT_NAMES: dict[int, str] = {
    EXIT_OK: "EXIT_OK",
    EXIT_DOWNGRADED: "EXIT_DOWNGRADED",
    EXIT_INCOMPLETE: "EXIT_INCOMPLETE",
    EXIT_ERROR: "EXIT_ERROR",
}

_EXIT_DESCRIPTIONS: dict[int, str] = {
    EXIT_OK: "analysis complete, Trust Map sufficient",
    EXIT_DOWNGRADED: "analysis complete, coverage partial/insufficient",
    EXIT_INCOMPLETE: "abstained detectors, missing calibration",
    EXIT_ERROR: "configuration/runtime error",
}


def exit_code_name(code: int) -> str:
    """Look up the canonical Python name for a process status.

    Args:
        code: Integer process exit status.

    Returns:
        The known constant name or ``UNKNOWN_EXIT_<code>``.
    """
    return _EXIT_NAMES.get(code, f"UNKNOWN_EXIT_{code}")


def exit_code_description(code: int) -> str:
    """Look up the default meaning of a process status.

    Args:
        code: Integer process exit status.

    Returns:
        A short description or ``unknown exit code``.
    """
    return _EXIT_DESCRIPTIONS.get(code, "unknown exit code")


def validate_exit_code(code: int) -> int:
    """Require a status from the TextForensics exit code vocabulary.

    Args:
        code: Integer process exit status to check.

    Returns:
        The supplied status when recognized.

    Raises:
        ValueError: The status has no registered meaning.
    """
    if code not in _EXIT_NAMES:
        raise ValueError(f"Unknown exit code: {code!r}")
    return code


__all__ = [
    "EXIT_OK",
    "EXIT_DOWNGRADED",
    "EXIT_INCOMPLETE",
    "EXIT_ERROR",
    "exit_code_name",
    "exit_code_description",
    "validate_exit_code",
]
