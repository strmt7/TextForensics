"""Versioned sentence ranges for inspecting source text."""

from __future__ import annotations

import hashlib
import re
from collections.abc import Iterator
from unicodedata import unidata_version

from .analysis_input import AnalysisProfile, prepare_analysis_text
from .features import SENTENCE_RE

SENTENCE_BOUNDARY_MAP_SCHEMA = "textforensics.sentence-boundary-map/v1"
LEGACY_SENTENCE_PROFILE = "legacy/v1"
UNICODE_SENTENCE_PROFILE = "unicode-uppercase/v1"
SENTENCE_PROFILES = (LEGACY_SENTENCE_PROFILE, UNICODE_SENTENCE_PROFILE)

_AFTER_SENTENCE_MARK = re.compile(r"(?<=[.!?])\s++")
_OPENERS = frozenset("\"'“‘(")


def iter_sentence_spans(
    text: str, *, sentence_profile: str = UNICODE_SENTENCE_PROFILE
) -> Iterator[tuple[int, int]]:
    """Yield half-open code point ranges in the supplied text."""
    if sentence_profile not in SENTENCE_PROFILES:
        raise ValueError(f"Unsupported sentence profile: {sentence_profile!r}.")
    end = len(text.rstrip())
    if not end:
        return
    start = len(text) - len(text.lstrip())
    if sentence_profile == LEGACY_SENTENCE_PROFILE:
        separators = SENTENCE_RE.finditer(text, start, end)
    else:
        separators = (
            match
            for match in _AFTER_SENTENCE_MARK.finditer(text, start, end)
            if (following := text[match.end()]).isupper()
            or following.isdecimal()
            or following in _OPENERS
        )
    for separator in separators:
        yield start, separator.start()
        start = separator.end()
    yield start, end


def split_sentences_with_offsets(text: str) -> list[tuple[str, int, int]]:
    """Return each historical sentence with its source text and offsets."""
    return [
        (text[start:end], start, end)
        for start, end in iter_sentence_spans(text, sentence_profile=LEGACY_SENTENCE_PROFILE)
    ]


def build_sentence_boundary_map(
    text: str,
    *,
    sentence_profile: str = UNICODE_SENTENCE_PROFILE,
    analysis_profile: AnalysisProfile | None = None,
) -> dict:
    """Describe the selected text representation and its sentence ranges."""
    if not isinstance(text, str) or not text.strip():
        raise ValueError("Text must be a non-empty string.")
    prepared = prepare_analysis_text(text, analysis_profile)
    spans = iter_sentence_spans(prepared, sentence_profile=sentence_profile)
    return {
        "schema": SENTENCE_BOUNDARY_MAP_SCHEMA,
        "sentence_profile": sentence_profile,
        "unicode_version": unidata_version,
        "offset_unit": "unicode_code_point",
        "input": {
            "analysis_profile": analysis_profile or "verbatim/v1",
            "sha256": hashlib.sha256(prepared.encode("utf-8")).hexdigest(),
            "char_count": len(prepared),
        },
        "spans": [[start, end] for start, end in spans],
    }
