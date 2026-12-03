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
    """Find sentence ranges in the supplied text representation.

    Args:
        text: Text to index, with its original code point positions.
        sentence_profile: Boundary rule. Defaults to
            ``unicode-uppercase/v1``, which splits after sentence
            punctuation and whitespace before an uppercase character,
            decimal digit, or opening quote or parenthesis. Use
            ``legacy/v1`` for the built-in analyzer's rule.

    Yields:
        Half-open ``(start, end)`` code point ranges in source order.
        Surrounding whitespace and boundary separators are excluded.
        Whitespace-only text yields no ranges.

    Raises:
        ValueError: The sentence profile is unsupported.
    """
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
    """Split text using the legacy analyzer's sentence rule.

    Args:
        text: Source text to split without normalizing its representation.

    Returns:
        Sentence substrings and their half-open code point offsets, as
        ``(sentence, start, end)`` triples in source order.
    """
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
    """Build a versioned sentence boundary map.

    Args:
        text: Nonempty source text.
        sentence_profile: Named boundary rule to apply after preparing
            the representation. Defaults to ``unicode-uppercase/v1``.
        analysis_profile: Optional text preparation rule. Use
            ``canonical-lf/v1`` to normalize line endings, or omit it to
            index the verbatim input.

    Returns:
        A v1 map with the representation digest and length, half-open code
        point ranges, and the Unicode version and boundary rule used.

    Raises:
        ValueError: The text is empty or either profile is unsupported.
    """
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
