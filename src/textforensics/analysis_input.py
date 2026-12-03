"""Versioned text representations for forensic analysis and replay."""

from typing import Literal

from .ledger import canonical_text

AnalysisProfile = Literal["canonical-lf/v1"]
CANONICAL_LF: AnalysisProfile = "canonical-lf/v1"


def prepare_analysis_text(text: str, profile: AnalysisProfile | None) -> str:
    """Prepare the representation used for scoring and replay.

    Args:
        text: Submitted text.
        profile: Use ``canonical-lf/v1`` to convert CRLF and CR to LF, or
            omit the profile with ``None`` to retain the input verbatim.

    Returns:
        Text in the selected representation.

    Raises:
        ValueError: The analysis profile is unsupported.
    """
    if profile is None:
        return text
    if profile != CANONICAL_LF:
        raise ValueError("Unsupported analysis profile.")
    return canonical_text(text) if "\r" in text else text
