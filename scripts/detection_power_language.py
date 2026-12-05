"""Research-only Unicode structural observations, without English phrase lists.

These approximate units are not a linguistic tokenizer or a multilingual
detector qualification. Production feature semantics remain unchanged.
"""

from __future__ import annotations

import math
import statistics
import unicodedata
from collections import Counter

from textforensics.conditions import detect_language, detect_script

TERMINATORS = frozenset(".!?。！？؟։।॥…")
UNSEGMENTED_SCRIPTS = frozenset({"han", "kana", "thai"})
STRUCTURAL_FEATURES = (
    "mean_sentence_units",
    "sentence_unit_cv",
    "mean_unit_characters",
    "unit_character_cv",
    "unit_diversity",
    "unit_entropy",
    "repeated_bigram_ratio",
    "letter_fraction",
    "mark_fraction",
    "number_fraction",
    "punctuation_fraction",
    "symbol_fraction",
    "space_fraction",
    "linebreak_fraction",
    "sentence_terminator_fraction",
)


def unicode_sentence_spans(text: str) -> list[tuple[int, int]]:
    """Return approximate exact-offset sentence spans across writing systems.

    Args:
        text: The original, unnormalized source representation.

    Returns:
        Ordered nonempty half-open ranges. Common terminal punctuation is
        recognized without an English-uppercase lookahead. Decimal dots
        and periods embedded in a token do not terminate a span.

    This is an experimental structural boundary rule, not a complete
    language-dependent abbreviation or word-segmentation implementation.
    """
    if not isinstance(text, str):
        raise ValueError("Text must be a string.")
    spans = []
    start = 0

    def append(end: int) -> None:
        nonlocal start
        left, right = start, end
        while left < right and text[left].isspace():
            left += 1
        while right > left and text[right - 1].isspace():
            right -= 1
        if left < right:
            spans.append((left, right))
        start = end

    i = 0
    while i < len(text):
        char = text[i]
        if char not in TERMINATORS:
            i += 1
            continue
        if (
            char == "."
            and i + 1 < len(text)
            and not (
                text[i + 1].isspace()
                or text[i + 1] in TERMINATORS
                or unicodedata.category(text[i + 1]) in {"Pe", "Pf"}
                or text[i + 1] in {'"', "'"}
            )
        ):
            i += 1
            continue
        end = i + 1
        while end < len(text) and (
            text[end] in TERMINATORS
            or unicodedata.category(text[end]) in {"Pe", "Pf"}
            or text[end] in {'"', "'"}
        ):
            end += 1
        append(end)
        i = end
    append(len(text))
    return spans


def structural_units(text: str, script: str) -> tuple[str, list[str]]:
    """Extract explicit word-like or approximate character units, never fake CJK words."""
    normalized = unicodedata.normalize("NFC", text).casefold()
    clustered = script in UNSEGMENTED_SCRIPTS
    units: list[str] = []
    active = False
    for char in normalized:
        category = unicodedata.category(char)
        if category.startswith(("L", "N")):
            if active and not clustered:
                units[-1] += char
            else:
                units.append(char)
            active = True
        elif category.startswith("M") and active:
            units[-1] += char
        else:
            active = False
    return ("letter_mark_clusters" if clustered else "unicode_word_like"), units


def _cv(values: list[int]) -> float:
    if len(values) < 2 or not statistics.mean(values):
        return 0.0
    return statistics.stdev(values) / statistics.mean(values)


def structure_report(text: str) -> dict:
    """Extract normalized language-neutral observations and their unit semantics.

    Args:
        text: Nonempty local source text.

    Returns:
        A script/language estimate, the explicit token-unit interpretation,
        exact approximate sentence spans, and a fixed numeric feature map.
        No authorship inference or calibrated probability is returned.
    """
    if not isinstance(text, str) or not text.strip():
        raise ValueError("Text must be nonempty.")
    script = detect_script(text)
    language, confidence, _ = detect_language(text, script)
    unit_kind, units = structural_units(text, script)
    sentences = unicode_sentence_spans(text)
    sentence_lengths = [len(structural_units(text[a:b], script)[1]) for a, b in sentences]
    lengths = list(map(len, units))
    counts = Counter(units)
    n = len(units)
    pairs = Counter(zip(units, units[1:], strict=False))
    categories = Counter(unicodedata.category(char)[0] for char in text)
    total = len(text)
    features = {
        "mean_sentence_units": statistics.mean(sentence_lengths) if sentence_lengths else 0.0,
        "sentence_unit_cv": _cv(sentence_lengths),
        "mean_unit_characters": statistics.mean(lengths) if lengths else 0.0,
        "unit_character_cv": _cv(lengths),
        "unit_diversity": len(counts) / n if n else 0.0,
        "unit_entropy": -sum((v / n) * math.log2(v / n) for v in counts.values()) if n else 0.0,
        "repeated_bigram_ratio": sum(v - 1 for v in pairs.values()) / (n - 1) if n > 1 else 0.0,
        "letter_fraction": categories["L"] / total,
        "mark_fraction": categories["M"] / total,
        "number_fraction": categories["N"] / total,
        "punctuation_fraction": categories["P"] / total,
        "symbol_fraction": categories["S"] / total,
        "space_fraction": sum(char.isspace() for char in text) / total,
        "linebreak_fraction": text.count("\n") / total,
        "sentence_terminator_fraction": sum(char in TERMINATORS for char in text) / total,
    }
    return {
        "script": script,
        "language": language,
        "language_confidence": confidence,
        "unit_kind": unit_kind,
        "unit_count": n,
        "sentence_spans": sentences,
        "features": features,
    }


def structural_matrix(texts: list[str]):
    """Return the fixed numeric feature matrix for optional research fitting."""
    import numpy as np

    if not texts:
        raise ValueError("At least one text is required.")
    observations = [structure_report(text)["features"] for text in texts]
    result = np.asarray(
        [[row[name] for name in STRUCTURAL_FEATURES] for row in observations], dtype=np.float64
    )
    if not np.isfinite(result).all():
        raise ValueError("Nonfinite structural observation.")
    return result
