"""Text corpus analyzer for TextForensics.

Provides corpus-level statistics, diversity metrics, and anomaly detection
across multiple documents. Useful for understanding false positive patterns
and building detector benchmarks.
"""

from __future__ import annotations

import hashlib
import json
import math
import statistics
from collections import Counter
from dataclasses import dataclass, field
from typing import Any, NamedTuple

from .atomic_io import write_text_output
from .probe_metrics import strict_json_dumps, strict_json_loads

__all__ = [
    "CorpusAnalyzer",
    "CorpusStats",
    "CorpusError",
]


class CorpusError(Exception):
    """Base exception for corpus analysis errors."""

    pass


def _finite_measurement(value: Any) -> int | float:
    """Read a finite measurement from a saved report.

    Args:
        value: An integer, float, or value accepted by float conversion.

    Returns:
        The original integer or the converted float.

    Raises:
        TypeError: The value has an unsupported type.
        ValueError: The value cannot be converted or is non-finite.
        OverflowError: The value is outside the supported numeric range.
    """
    measurement = value if type(value) is int else float(value)
    if not math.isfinite(measurement):
        raise ValueError("Corpus statistics require finite measurements.")
    return measurement


@dataclass
class CorpusStats:
    """Statistics for a text corpus."""

    total_documents: int = 0
    total_words: int = 0
    total_sentences: int = 0
    total_characters: int = 0
    mean_document_length: float = 0.0
    median_document_length: float = 0.0
    stdev_document_length: float = 0.0
    vocabulary_size: int = 0
    type_token_ratio: float = 0.0
    hapax_ratio: float = 0.0  # Ratio of words appearing exactly once
    mean_sentence_length: float = 0.0
    document_lengths: list[int] = field(default_factory=list)
    top_terms: list[tuple[str, int]] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        """Serialize the corpus statistics.

        Returns:
            Statistics with independent lists for lengths and top terms.
        """
        return {
            "total_documents": self.total_documents,
            "total_words": self.total_words,
            "total_sentences": self.total_sentences,
            "total_characters": self.total_characters,
            "mean_document_length": self.mean_document_length,
            "median_document_length": self.median_document_length,
            "stdev_document_length": self.stdev_document_length,
            "vocabulary_size": self.vocabulary_size,
            "type_token_ratio": self.type_token_ratio,
            "hapax_ratio": self.hapax_ratio,
            "mean_sentence_length": self.mean_sentence_length,
            "document_lengths": self.document_lengths.copy(),
            "top_terms": self.top_terms.copy(),
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> CorpusStats:
        """Restore saved descriptive corpus statistics.

        Args:
            data: Field mapping from a saved statistics file. Omitted fields
                use the corresponding zero or empty-list defaults. Lengths
                are integers and top terms are string and integer pairs.

        Returns:
            Statistics with independent lists for lengths and top terms.
            Saved integer measurements retain their representation.

        Raises:
            TypeError: A scalar field has a type that cannot be converted.
            ValueError: A scalar value or an entry in a collection is invalid,
                or a collection is not a list or tuple.
        """
        lengths = data.get("document_lengths", [])
        if not isinstance(lengths, (list, tuple)):
            raise ValueError("document_lengths must be a list or tuple of integers.")
        for index, length in enumerate(lengths):
            if type(length) is not int:
                raise ValueError(f"document_lengths[{index}] must be an integer.")

        terms = data.get("top_terms", [])
        if not isinstance(terms, (list, tuple)):
            raise ValueError("top_terms must be a list or tuple of term and count pairs.")
        top_terms = []
        for index, entry in enumerate(terms):
            if (
                not isinstance(entry, (list, tuple))
                or len(entry) != 2
                or not isinstance(entry[0], str)
                or type(entry[1]) is not int
            ):
                raise ValueError(f"top_terms[{index}] must be a pair of a string and an integer.")
            top_terms.append((entry[0], entry[1]))

        return cls(
            total_documents=int(data.get("total_documents", 0)),
            total_words=int(data.get("total_words", 0)),
            total_sentences=int(data.get("total_sentences", 0)),
            total_characters=int(data.get("total_characters", 0)),
            mean_document_length=_finite_measurement(data.get("mean_document_length", 0.0)),
            median_document_length=_finite_measurement(data.get("median_document_length", 0.0)),
            stdev_document_length=_finite_measurement(data.get("stdev_document_length", 0.0)),
            vocabulary_size=int(data.get("vocabulary_size", 0)),
            type_token_ratio=_finite_measurement(data.get("type_token_ratio", 0.0)),
            hapax_ratio=_finite_measurement(data.get("hapax_ratio", 0.0)),
            mean_sentence_length=_finite_measurement(data.get("mean_sentence_length", 0.0)),
            document_lengths=list(lengths),
            top_terms=top_terms,
        )


class _DocumentCounts(NamedTuple):
    document_id: str | None
    word_count: int
    sentence_count: int
    character_count: int


class CorpusAnalyzer:
    """Analyzer for text corpora with statistical and diversity metrics.

    Provides:
    - Corpus-level statistics (word/sentence counts, document lengths)
    - Vocabulary diversity metrics (type-token ratio, hapax ratio)
    - Term frequency analysis
    - Outlier detection for document length
    """

    def __init__(self, *, top_n_terms: int = 20):
        """Start an empty corpus.

        Args:
            top_n_terms: Maximum number of terms in each statistics report.
        """
        self.top_n_terms = top_n_terms
        self._documents: list[_DocumentCounts] = []
        self._term_counter: Counter[str] = Counter()

    def add_document(
        self,
        text: str,
        *,
        document_id: str | None = None,
        metadata: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Add a document to the corpus.

        Args:
            text: Document text.
            document_id: Optional document identifier.
            metadata: Optional metadata included in the returned dictionary.

        Returns:
            Document ID, word and sentence counts, Unicode code point count,
            metadata, and a SHA-256 digest of the UTF-8 text.

        Raises:
            CorpusError: The document is not a UTF-8-encodable string.
        """
        if not isinstance(text, str):
            raise CorpusError("Text must be a string")
        try:
            content_hash = self._hash_text(text)
        except UnicodeEncodeError as exc:
            raise CorpusError("Text must be encodable as UTF-8") from exc

        # Compute document statistics
        words = text.split()
        word_count = len(words)
        sentence_count = len(self._split_sentences(text))
        char_count = len(text)

        # Update corpus-level tracking
        for word in words:
            normalized = word.lower().strip(".,!?;:'\"()[]{}")
            if normalized:
                self._term_counter[normalized] += 1

        self._documents.append(_DocumentCounts(document_id, word_count, sentence_count, char_count))
        return {
            "document_id": document_id,
            "word_count": word_count,
            "sentence_count": sentence_count,
            "character_count": char_count,
            "metadata": metadata or {},
            "content_hash": content_hash,
        }

    @staticmethod
    def _hash_text(text: str) -> str:
        return hashlib.sha256(text.encode("utf-8")).hexdigest()

    @staticmethod
    def _split_sentences(text: str) -> list[str]:
        """Split text into sentences using simple heuristics."""
        # Simple sentence splitting on periods, exclamation marks, question marks
        import re

        sentences = re.split(r"[.!?]+[\s\n]+", text)
        return [s.strip() for s in sentences if s.strip()]

    def compute_stats(self) -> CorpusStats:
        """Compute corpus-level statistics.

        Returns:
            CorpusStats with aggregated metrics.
        """
        if not self._documents:
            return CorpusStats()

        doc_lengths = [document.word_count for document in self._documents]
        total_words = sum(doc_lengths)
        total_sentences = sum(document.sentence_count for document in self._documents)
        total_chars = sum(document.character_count for document in self._documents)

        # Vocabulary metrics
        total_terms = sum(self._term_counter.values())
        hapax_count = sum(1 for c in self._term_counter.values() if c == 1)
        vocabulary_size = len(self._term_counter)
        type_token_ratio = vocabulary_size / total_terms if total_terms > 0 else 0.0
        hapax_ratio = hapax_count / vocabulary_size if vocabulary_size > 0 else 0.0

        # Document length statistics
        mean_length = statistics.mean(doc_lengths)
        median_length = statistics.median(doc_lengths)
        stdev_length = statistics.stdev(doc_lengths) if len(doc_lengths) > 1 else 0.0

        # Sentence statistics
        mean_sentence_length = total_words / total_sentences if total_sentences > 0 else 0.0

        # Top terms
        top_terms = self._term_counter.most_common(self.top_n_terms)

        return CorpusStats(
            total_documents=len(self._documents),
            total_words=total_words,
            total_sentences=total_sentences,
            total_characters=total_chars,
            mean_document_length=mean_length,
            median_document_length=median_length,
            stdev_document_length=stdev_length,
            vocabulary_size=vocabulary_size,
            type_token_ratio=type_token_ratio,
            hapax_ratio=hapax_ratio,
            mean_sentence_length=mean_sentence_length,
            document_lengths=doc_lengths,
            top_terms=top_terms,
        )

    def detect_outliers(
        self,
        *,
        method: str = "iqr",
        threshold: float = 1.5,
    ) -> list[dict[str, Any]]:
        """Detect outlier documents by length.

        Args:
            method: Use ``iqr`` for quartile fences or ``zscore`` for the
                absolute z-score with sample standard deviation.
            threshold: IQR multiplier or absolute z-score cutoff.
                Only values strictly beyond the cutoff are flagged.

        Returns:
            Flagged document IDs, word counts, directions, and either the
            quartile bounds or signed z-scores, in insertion order.

        Raises:
            CorpusError: The method is unsupported for a nonempty corpus.
        """
        if not self._documents:
            return []

        doc_lengths = [document.word_count for document in self._documents]
        outliers = []

        if method == "iqr":
            sorted_lengths = sorted(doc_lengths)
            n = len(sorted_lengths)
            q1_idx = n // 4
            q3_idx = 3 * n // 4
            q1 = sorted_lengths[q1_idx]
            q3 = sorted_lengths[q3_idx]
            iqr = q3 - q1
            lower_bound = q1 - threshold * iqr
            upper_bound = q3 + threshold * iqr

            for document in self._documents:
                if document.word_count < lower_bound or document.word_count > upper_bound:
                    outliers.append(
                        {
                            "document_id": document.document_id,
                            "word_count": document.word_count,
                            "outlier_type": "low" if document.word_count < lower_bound else "high",
                            "bounds": (lower_bound, upper_bound),
                        }
                    )

        elif method == "zscore":
            if len(doc_lengths) < 2:
                return []
            mean = statistics.mean(doc_lengths)
            stdev = statistics.stdev(doc_lengths)
            if stdev == 0:
                return []

            for document in self._documents:
                z = (document.word_count - mean) / stdev
                if abs(z) > threshold:
                    outliers.append(
                        {
                            "document_id": document.document_id,
                            "word_count": document.word_count,
                            "zscore": z,
                            "outlier_type": "low" if z < 0 else "high",
                        }
                    )

        else:
            raise CorpusError(f"Unknown outlier method: {method}")

        return outliers

    def term_frequency(self, term: str) -> int:
        """Read the count of a term in the current corpus.

        Args:
            term: Term to look up, with surrounding punctuation removed.

        Returns:
            Count of the lowercase term, or zero for an absent term.
        """
        return self._term_counter.get(term.lower(), 0)

    def get_vocabulary(self) -> set[str]:
        """Get the corpus vocabulary.

        Returns:
            An independent set of terms observed in the corpus.
        """
        return set(self._term_counter)

    def document_count(self) -> int:
        """Get the number of documents in the corpus.

        Returns:
            The number of documents currently represented in the analyzer.
        """
        return len(self._documents)

    def clear(self) -> None:
        """Clear all documents and reset state."""
        self._documents.clear()
        self._term_counter.clear()


def load_corpus_from_jsonl(path: str, analyzer: CorpusAnalyzer) -> None:
    """Append UTF-8 JSON Lines documents in one import.

    Args:
        path: File with one object containing a text field per nonblank line.
            An omitted ID defaults to the one-based line number prefixed
            with ``doc_``.
        analyzer: Corpus to extend after all rows have been read and checked.

    Raises:
        CorpusError: A row is malformed or its text is invalid.
        OSError: The source file cannot be read.
        UnicodeError: The file is not UTF-8.
    """
    pending = CorpusAnalyzer()
    with open(path, encoding="utf-8") as f:
        for line_num, line in enumerate(f, 1):
            if not line.strip():
                continue
            try:
                row = json.loads(line)
            except json.JSONDecodeError as exc:
                raise CorpusError(f"Line {line_num}: invalid JSON") from exc
            if not isinstance(row, dict):
                raise CorpusError(f"Line {line_num}: expected a JSON object")

            text = row.get("text")
            if text is None:
                raise CorpusError(f"Line {line_num}: missing 'text' field")

            try:
                pending.add_document(text, document_id=row.get("id", f"doc_{line_num}"))
            except CorpusError as exc:
                raise CorpusError(f"Line {line_num}: {exc}") from exc

    analyzer._documents.extend(pending._documents)
    analyzer._term_counter.update(pending._term_counter)


def save_stats_to_json(stats: CorpusStats, path: str) -> None:
    """Publish corpus statistics as UTF-8 JSON.

    Args:
        stats: Descriptive statistics to serialize.
        path: Destination whose parent directory already exists.

    Raises:
        OSError: The destination cannot be written.
        TypeError: A field cannot be represented in JSON.
        ValueError: An invalid value prevents serialization.
    """
    payload = strict_json_dumps(stats.to_dict(), indent=2, ensure_ascii=False)
    write_text_output(path, payload + "\n")


def load_stats_from_json(path: str) -> CorpusStats:
    """Load descriptive corpus statistics from a UTF-8 JSON file.

    Args:
        path: Saved statistics file.

    Returns:
        A statistics object with independent lists for lengths and terms.

    Raises:
        OSError: The file cannot be read.
        TypeError: A field has a type that cannot be converted.
        ValueError: The file contains invalid JSON or field values.
    """
    with open(path, encoding="utf-8") as f:
        data = strict_json_loads(f.read())
    if not isinstance(data, dict):
        raise ValueError("Corpus statistics must be a JSON object.")
    return CorpusStats.from_dict(data)
