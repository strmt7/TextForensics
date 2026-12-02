"""Versioned text representations for forensic analysis and replay."""

from typing import Literal

from .ledger import canonical_text

AnalysisProfile = Literal["canonical-lf/v1"]
CANONICAL_LF: AnalysisProfile = "canonical-lf/v1"


def prepare_analysis_text(text: str, profile: AnalysisProfile | None) -> str:
    """Apply the selected representation, preserving the original in legacy mode."""
    if profile is None:
        return text
    if profile != CANONICAL_LF:
        raise ValueError("Unsupported analysis profile.")
    return canonical_text(text) if "\r" in text else text
