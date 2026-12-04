from __future__ import annotations

import math
import re
import statistics
from collections import Counter
from itertools import islice
from typing import Any

WORD_RE = re.compile(r"\b[\w]+(?:['’][\w]+)?\b", re.UNICODE)
# Possessive ``\s++`` (not ``\s+``): backtracking over a long whitespace run
# can never turn a failed lookahead into a match — any shorter run ends at
# a whitespace character, which is never in the lookahead class — so the
# possessive quantifier only removes the backtracking (CodeQL
# py/polynomial-redos on the ``\s+`` form) and preserves the exact split
# behaviour for every input. Requires Python >= 3.11 (see pyproject).
SENTENCE_RE = re.compile(r"(?<=[.!?])\s++(?=[A-Z0-9\"'“‘(])")
_PARAGRAPH_RE = re.compile(r"\n\s*\n")

_LIST_PREFIX_RE = re.compile(r"(?m)^(?P<leading>\s*+)(?P<bullet>[-*+]\s++)?")

TRANSITIONS = (
    "additionally",
    "furthermore",
    "moreover",
    "however",
    "therefore",
    "consequently",
    "in conclusion",
    "overall",
    "in summary",
    "it is important to note",
    "notably",
    "on the other hand",
    "as a result",
    "in addition",
    "for example",
    "for instance",
)

AI_CLICHES = (
    "delve into",
    "tapestry",
    "ever-evolving",
    "ever evolving",
    "in today's world",
    "in today’s world",
    "landscape",
    "multifaceted",
    "robust solution",
    "seamlessly",
    "unlock the potential",
    "game-changer",
    "game changer",
    "it is worth noting",
    "it is important to note",
    "navigate the complexities",
    "a testament to",
)

CONTRACTION_RE = re.compile(
    r"\b(?:can't|cannot|won't|don't|doesn't|didn't|isn't|aren't|wasn't|weren't|i'm|i've|"
    r"i'd|i'll|you're|you've|you'd|you'll|we're|we've|we'd|we'll|they're|they've|"
    r"they'd|they'll|it's|that's|there's|here's|what's|who's|let's)\b",
    re.IGNORECASE,
)


def _cv(values: list[int]) -> float:
    """Compute relative dispersion for a list of lengths.

    Args:
        values: Measured word counts per sentence or paragraph.

    Returns:
        Population standard deviation divided by mean, or zero when there
        are fewer than two values or the mean is zero.
    """
    if len(values) < 2:
        return 0.0
    mean = statistics.mean(values)
    if mean == 0:
        return 0.0
    return statistics.pstdev(values) / mean


def _entropy(counts: Counter[str], total: int) -> float:
    """Measure the entropy of the token frequencies.

    Args:
        counts: Token counts with one positive count per observed token.
        total: Sum of the token counts.

    Returns:
        Shannon entropy in bits, or zero when there are no tokens.
    """
    if not total:
        return 0.0
    return -sum((n / total) * math.log2(n / total) for n in counts.values())


def _sentence_starts(sentences: list[str]) -> list[str]:
    """Collect lowercase token prefixes for sentence-opening diagnostics.

    Args:
        sentences: Sentence text in input order.

    Returns:
        Space-joined first two tokens per sentence with at least one token.
    """
    starts: list[str] = []
    for sentence in sentences:
        words = [match[0] for match in islice(WORD_RE.finditer(sentence.lower()), 2)]
        if words:
            starts.append(" ".join(words))
    return starts


def _split_structure(clean: str) -> tuple[list[str], list[str]]:
    """Find the sentence and paragraph segments used by the feature extractor.

    Args:
        clean: Input text with its outer whitespace stripped.

    Returns:
        Lists of nonempty sentence and paragraph strings in input order.
    """
    sentences = [segment for part in SENTENCE_RE.split(clean) if (segment := part.strip())]
    if not sentences and clean:
        sentences = [clean]
    paragraphs = [segment for part in _PARAGRAPH_RE.split(clean) if (segment := part.strip())]
    return sentences, paragraphs


def text_counts(text: str, *, word_count: int | None = None) -> dict[str, int]:
    """Count the input units used by built-in analysis.

    Args:
        text: Input text to count.
        word_count: Existing word count for this text using ``WORD_RE``, if available.

    Returns:
        Counts of word tokens, sentences, and paragraphs under the built-in rules.
    """
    clean = text.strip()
    sentences, paragraphs = _split_structure(clean)
    if word_count is None:
        word_count = sum(1 for _ in WORD_RE.finditer(clean))
    return {
        "word_count": word_count,
        "sentence_count": len(sentences),
        "paragraph_count": len(paragraphs),
    }


def extract_features(text: str) -> dict[str, Any]:
    """Measure the built-in detector's stylometric input features.

    Args:
        text: Text to tokenize and segment with the built-in rules.

    Returns:
        Counts, length dispersion, vocabulary ratios, entropy in bits, and
        recurring phrase, token, and punctuation measurements. Phrase densities
        use occurrences per 100 tokens. Punctuation rates use occurrences per
        sentence. Empty denominators are handled by the feature-specific rules.
    """
    clean = text.strip()
    sentences, paragraphs = _split_structure(clean)
    # Sentence splits consume whitespace, which cannot occur inside a word
    # match. Reuse each sentence's tokens for the document-wide features.
    lower_words: list[str] = []
    sentence_lengths: list[int] = []
    for sentence in sentences:
        words = WORD_RE.findall(sentence)
        sentence_lengths.append(len(words))
        lower_words.extend(map(str.lower, words))
    token_count = len(lower_words)

    # A single paragraph has zero length variation.
    paragraph_length_cv = 0.0
    if len(paragraphs) > 1:
        paragraph_length_cv = _cv([len(WORD_RE.findall(p)) for p in paragraphs])
    vocab = Counter(lower_words)
    hapax = sum(1 for n in vocab.values() if n == 1)

    trigram_total = max(0, token_count - 2)
    trigram_counts = Counter(
        zip(lower_words, islice(lower_words, 1, None), islice(lower_words, 2, None), strict=False)
    )
    repeated_trigrams = sum(n - 1 for n in trigram_counts.values() if n > 1)

    lower = clean.lower()
    transition_hits = sum(lower.count(phrase) for phrase in TRANSITIONS)
    cliche_hits = sum(lower.count(phrase) for phrase in AI_CLICHES)
    punctuation_types = sum(1 for ch in ",;:—-()?!" if ch in clean)
    starts = _sentence_starts(sentences)
    start_counts = Counter(starts)
    repeated_starts = sum(n - 1 for n in start_counts.values() if n > 1)

    return {
        "word_count": token_count,
        "sentence_count": len(sentences),
        "paragraph_count": len(paragraphs),
        "mean_sentence_length": statistics.mean(sentence_lengths) if sentence_lengths else 0.0,
        "sentence_length_cv": _cv(sentence_lengths),
        "paragraph_length_cv": paragraph_length_cv,
        "type_token_ratio": (len(vocab) / token_count) if token_count else 0.0,
        "hapax_ratio": (hapax / len(vocab)) if vocab else 0.0,
        "word_entropy": _entropy(vocab, token_count),
        "transition_density": (transition_hits * 100 / token_count) if token_count else 0.0,
        "cliche_density": (cliche_hits * 100 / token_count) if token_count else 0.0,
        "contraction_density": (len(CONTRACTION_RE.findall(clean)) * 100 / token_count)
        if token_count
        else 0.0,
        "punctuation_variety": punctuation_types,
        "repeated_trigram_ratio": (repeated_trigrams / trigram_total) if trigram_total else 0.0,
        "repeated_sentence_start_ratio": (repeated_starts / len(starts)) if starts else 0.0,
        "question_rate": (clean.count("?") / max(1, len(sentences))),
        "semicolon_rate": (clean.count(";") / max(1, len(sentences))),
        "parenthetical_rate": ((clean.count("(") + clean.count(")")) / 2 / max(1, len(sentences))),
    }


# ---------------------------------------------------------------------------
# Benign formatting variants (merged from robustness.py, Phase 2 wave e)
# ---------------------------------------------------------------------------


def benign_variants(text: str) -> dict[str, str]:
    """Prepare formatting variants for diagnostic stability checks.

    Args:
        text: Original text to measure.

    Returns:
        The original, whitespace-normalized, punctuation-normalized, and
        plain-list variants. Different labels may have identical text.
    """
    whitespace = re.sub(r"[ \t]+", " ", text)
    whitespace = re.sub(r"\n{3,}", "\n\n", whitespace)
    ascii_punct = (
        text.replace("“", '"')
        .replace("”", '"')
        .replace("‘", "'")
        .replace("’", "'")
        .replace("—", "-")
        .replace("–", "-")
    )
    # Consume each leading whitespace run once. Keep it when no list
    # marker follows, including runs that span multiple blank lines.
    no_markdown = _LIST_PREFIX_RE.sub(
        lambda match: "" if match["bullet"] else match["leading"], text
    )
    return {
        "original": text,
        "normalized_whitespace": whitespace,
        "normalized_punctuation": ascii_punct,
        "plain_list_formatting": no_markdown,
    }


# ---------------------------------------------------------------------------
# Naturalness audit (merged from naturalness.py, Phase 2 wave e)
# ---------------------------------------------------------------------------
# Transparent editing observations built on extract_features() above.
# This is a writing-review aid, not a detector: it never rewrites text
# and must not promise "undetectability" or optimize for detector evasion
# (AGENTS.md rule 23).


def audit_naturalness(text: str) -> list[dict[str, str]]:
    """Describe writing patterns for editorial review.

    Args:
        text: Draft to inspect.

    Returns:
        Issue and suggestion pairs derived from the measured features, including
        a general review note when no issue crosses its threshold.
    """
    f = extract_features(text)
    issues: list[dict[str, str]] = []

    if f["sentence_count"] >= 5 and f["sentence_length_cv"] < 0.28:
        issues.append(
            {
                "issue": "uniform_sentence_rhythm",
                "suggestion": "Vary sentence length where it improves readability; combine or split sentences based on meaning.",
            }
        )
    if f["transition_density"] > 1.2:
        issues.append(
            {
                "issue": "heavy_explicit_transitions",
                "suggestion": "Remove transitions that merely announce the relationship between adjacent sentences when the relationship is already obvious.",
            }
        )
    if f["cliche_density"] > 0.3:
        issues.append(
            {
                "issue": "stock_phrasing",
                "suggestion": "Replace generic stock phrases with concrete claims, examples, names, measurements, or direct wording.",
            }
        )
    if f["repeated_sentence_start_ratio"] > 0.12:
        issues.append(
            {
                "issue": "repeated_sentence_openings",
                "suggestion": "Check repeated sentence openings and keep them only when repetition is intentional.",
            }
        )
    if f["paragraph_count"] <= 1 and f["word_count"] > 250:
        issues.append(
            {
                "issue": "dense_paragraphing",
                "suggestion": "Consider paragraph breaks at genuine topic or argument shifts.",
            }
        )
    if not issues:
        issues.append(
            {
                "issue": "no_obvious_formulaic_pattern",
                "suggestion": "No strong rule-based naturalness issue was found. Preserve the author's voice rather than changing text just to change it.",
            }
        )
    return issues
