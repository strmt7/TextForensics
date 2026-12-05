"""Tests for Text Corpus Analyzer."""

from __future__ import annotations

import json
import tempfile
from pathlib import Path

import pytest

from textforensics.corpus_analyzer import (
    CorpusAnalyzer,
    CorpusError,
    CorpusStats,
    load_corpus_from_jsonl,
    load_stats_from_json,
    save_stats_to_json,
)


class TestCorpusAnalyzer:
    def test_empty_corpus(self):
        """Empty corpus should return zero stats."""
        analyzer = CorpusAnalyzer()
        stats = analyzer.compute_stats()
        assert stats.total_documents == 0
        assert stats.total_words == 0
        assert stats.vocabulary_size == 0

    def test_add_single_document(self):
        """Adding a document should track statistics."""
        analyzer = CorpusAnalyzer()
        doc = analyzer.add_document("The quick brown fox jumps over the lazy dog.")

        assert doc["word_count"] == 9
        assert doc["sentence_count"] == 1
        assert doc["content_hash"] is not None

    def test_add_multiple_documents(self):
        """Adding multiple documents should aggregate statistics."""
        analyzer = CorpusAnalyzer()
        analyzer.add_document("First document text.")
        analyzer.add_document("Second document text.")
        analyzer.add_document("Third document text.")

        assert analyzer.document_count() == 3

        stats = analyzer.compute_stats()
        assert stats.total_documents == 3
        assert stats.total_words > 0
        assert stats.vocabulary_size > 0

    def test_vocabulary_tracking(self):
        """Vocabulary should be tracked across documents."""
        analyzer = CorpusAnalyzer()
        analyzer.add_document("The cat sat on the mat.")
        analyzer.add_document("The dog sat on the rug.")

        vocab = analyzer.get_vocabulary()
        assert "cat" in vocab
        assert "dog" in vocab
        assert "sat" in vocab

    def test_type_token_ratio(self):
        """Type-token ratio should be computed."""
        analyzer = CorpusAnalyzer()
        analyzer.add_document("The quick brown fox.")
        analyzer.add_document("The lazy dog sleeps.")

        stats = analyzer.compute_stats()
        assert 0 < stats.type_token_ratio <= 1

    def test_hapax_ratio(self):
        """Hapax ratio should count unique words."""
        analyzer = CorpusAnalyzer()
        # Most words appear once = high hapax ratio
        analyzer.add_document("The quick brown fox jumps.")
        analyzer.add_document("A lazy dog sleeps deeply.")

        stats = analyzer.compute_stats()
        assert 0 < stats.hapax_ratio <= 1

    def test_top_terms(self):
        """Top terms should be most frequent."""
        analyzer = CorpusAnalyzer()
        analyzer.add_document("The cat. The cat. The cat.")
        analyzer.add_document("The dog.")

        stats = analyzer.compute_stats()
        assert len(stats.top_terms) > 0
        assert stats.top_terms[0][0] == "the"
        assert stats.top_terms[0][1] == 4

    def test_term_frequency(self):
        """Term frequency should be counted."""
        analyzer = CorpusAnalyzer()
        analyzer.add_document("Hello world. Hello again.")
        analyzer.add_document("Hello there.")

        assert analyzer.term_frequency("hello") == 3
        assert analyzer.term_frequency("world") == 1
        assert analyzer.term_frequency("nonexistent") == 0

    def test_document_lengths(self):
        """Document lengths should be tracked."""
        analyzer = CorpusAnalyzer()
        analyzer.add_document("One two three.")  # 3 words
        analyzer.add_document("Four five six seven eight.")  # 5 words

        stats = analyzer.compute_stats()
        assert stats.document_lengths == [3, 5]
        assert stats.mean_document_length == 4.0
        assert stats.median_document_length == 4.0

    def test_sentence_statistics(self):
        """Sentence statistics should be computed."""
        analyzer = CorpusAnalyzer()
        analyzer.add_document("First sentence. Second sentence. Third sentence.")

        stats = analyzer.compute_stats()
        assert stats.total_sentences == 3

    def test_mean_sentence_length(self):
        """Mean sentence length should be computed."""
        analyzer = CorpusAnalyzer()
        analyzer.add_document("Two words here. Four words are here.")

        stats = analyzer.compute_stats()
        # 7 total words / 2 sentences = 3.5
        assert stats.mean_sentence_length == 3.5

    def test_clear(self):
        """Clearing should reset the analyzer."""
        analyzer = CorpusAnalyzer()
        analyzer.add_document("Some text.")
        analyzer.clear()

        assert analyzer.document_count() == 0
        assert len(analyzer.get_vocabulary()) == 0

    def test_invalid_input(self):
        """Non-string input should raise error."""
        analyzer = CorpusAnalyzer()
        with pytest.raises(CorpusError):
            analyzer.add_document(123)

    def test_returned_document_statistics_do_not_change_the_corpus(self):
        analyzer = CorpusAnalyzer()
        document = analyzer.add_document("A short document.", document_id="original")
        baseline = analyzer.compute_stats()
        document.update(document_id="changed", word_count=900, sentence_count=900)

        assert analyzer.compute_stats() == baseline

    def test_document_with_unencodable_text_does_not_change_term_counts(self):
        analyzer = CorpusAnalyzer()
        analyzer.add_document("original")
        baseline = analyzer.compute_stats()

        with pytest.raises(CorpusError, match="UTF-8"):
            analyzer.add_document("contaminating term\ud800")

        assert analyzer.compute_stats() == baseline


class TestOutlierDetection:
    def test_iqr_outliers(self):
        """IQR method should detect outliers."""
        analyzer = CorpusAnalyzer()
        # Add documents with varying lengths
        for i in range(10):
            text = " ".join(["word"] * (10 + i))
            analyzer.add_document(text)
        # Add extreme outlier
        analyzer.add_document(" ".join(["extreme"] * 100))

        outliers = analyzer.detect_outliers(method="iqr")
        assert len(outliers) > 0
        assert any(o["outlier_type"] == "high" for o in outliers)

    def test_zscore_outliers(self):
        """Z-score method should detect outliers."""
        analyzer = CorpusAnalyzer()
        for i in range(20):
            text = " ".join(["word"] * (10 + i % 3))
            analyzer.add_document(text)
        # Add extreme outlier
        analyzer.add_document(" ".join(["extreme"] * 500))

        outliers = analyzer.detect_outliers(method="zscore", threshold=2.0)
        assert len(outliers) > 0

    def test_no_outliers_uniform(self):
        """Uniform documents should have no outliers."""
        analyzer = CorpusAnalyzer()
        for _i in range(20):
            analyzer.add_document("Same length text here.")

        outliers = analyzer.detect_outliers(method="iqr")
        assert len(outliers) == 0

    def test_unknown_method_raises(self):
        """Unknown method should raise error."""
        analyzer = CorpusAnalyzer()
        analyzer.add_document("Some text.")

        with pytest.raises(CorpusError):
            analyzer.detect_outliers(method="unknown")


class TestCorpusStats:
    def test_to_dict_owns_its_lists(self):
        stats = CorpusStats(document_lengths=[2], top_terms=[("oak", 1)])
        serialized = stats.to_dict()
        serialized["document_lengths"].append(3)
        serialized["top_terms"].clear()

        assert stats.document_lengths == [2]
        assert stats.top_terms == [("oak", 1)]

    def test_stats_roundtrip(self):
        """Stats serialization should preserve data."""
        analyzer = CorpusAnalyzer()
        analyzer.add_document("The quick brown fox.")
        analyzer.add_document("Jumps over the lazy dog.")

        stats = analyzer.compute_stats()
        d = stats.to_dict()

        stats2 = CorpusStats.from_dict(d)
        assert stats2 == stats

    def test_from_dict_accepts_tuples_and_retains_omitted_defaults(self):
        stats = CorpusStats.from_dict(
            {"total_documents": "2", "document_lengths": (3, 4), "top_terms": (("café", 2),)}
        )

        assert stats == CorpusStats(
            total_documents=2, document_lengths=[3, 4], top_terms=[("café", 2)]
        )


class TestCorpusIO:
    @pytest.mark.parametrize("lengths", [(3,), (3, 3), (2, 4), (2, 3)])
    def test_saved_length_measurements_replay_byte_for_byte(self, tmp_path, lengths):
        analyzer = CorpusAnalyzer()
        for length in lengths:
            analyzer.add_document(" ".join(["oak"] * length))
        source = tmp_path / "stats.json"
        replay = tmp_path / "replay.json"
        save_stats_to_json(analyzer.compute_stats(), str(source))
        original = source.read_bytes()

        save_stats_to_json(load_stats_from_json(str(source)), str(replay))

        assert replay.read_bytes() == original == source.read_bytes()

    def test_stats_load_keeps_integer_precision_and_legacy_conversion(self, tmp_path):
        path = tmp_path / "stats.json"
        whole = 2**53 + 1
        path.write_text(
            json.dumps({"mean_document_length": whole, "median_document_length": "3"}),
            encoding="utf-8",
        )

        stats = load_stats_from_json(str(path))

        assert type(stats.mean_document_length) is int
        assert stats.mean_document_length == whole
        assert type(stats.median_document_length) is float
        assert stats.median_document_length == 3.0

    @pytest.mark.parametrize(
        ("field", "value", "message"),
        [
            ("document_lengths", "123", "document_lengths must"),
            ("document_lengths", {}, "document_lengths must"),
            ("document_lengths", [True], r"document_lengths\[0\]"),
            ("document_lengths", [2, "3"], r"document_lengths\[1\]"),
            ("document_lengths", [2.0], r"document_lengths\[0\]"),
            ("top_terms", "hi", "top_terms must"),
            ("top_terms", {}, "top_terms must"),
            ("top_terms", ["hi"], r"top_terms\[0\]"),
            ("top_terms", [["word"]], r"top_terms\[0\]"),
            ("top_terms", [["word", True]], r"top_terms\[0\]"),
            ("top_terms", [["valid", 1], ["word", "2"]], r"top_terms\[1\]"),
            ("top_terms", [[23, 2]], r"top_terms\[0\]"),
        ],
    )
    def test_stats_load_rejects_malformed_collections(self, tmp_path, field, value, message):
        path = tmp_path / "stats.json"
        original = json.dumps({field: value}).encode()
        path.write_bytes(original)

        with pytest.raises(ValueError, match=message):
            load_stats_from_json(str(path))
        assert path.read_bytes() == original

    def test_invalid_stats_leave_the_previous_file_intact(self, tmp_path):
        path = tmp_path / "stats.json"
        stats = CorpusStats(total_documents=1, top_terms=[("café", 1)])
        save_stats_to_json(stats, str(path))
        original = path.read_bytes()
        expected = json.dumps(stats.to_dict(), indent=2, ensure_ascii=False) + "\n"
        assert original == expected.encode("utf-8")

        stats.mean_document_length = float("nan")
        with pytest.raises(ValueError):
            save_stats_to_json(stats, str(path))

        assert path.read_bytes() == original

    @pytest.mark.parametrize("value", ["1e999", '"1e999"'])
    def test_stats_load_rejects_nonfinite_values(self, tmp_path, value):
        path = tmp_path / "stats.json"
        path.write_text(f'{{"mean_document_length": {value}}}', encoding="utf-8")

        with pytest.raises(ValueError):
            load_stats_from_json(str(path))

    def test_stats_load_requires_an_object(self, tmp_path):
        path = tmp_path / "stats.json"
        path.write_text("[]", encoding="utf-8")

        with pytest.raises(ValueError, match="JSON object"):
            load_stats_from_json(str(path))

    def test_failed_stats_replacement_leaves_the_previous_file_intact(self, tmp_path, monkeypatch):
        path = tmp_path / "stats.json"
        save_stats_to_json(CorpusStats(), str(path))
        original = path.read_bytes()

        def reject_replacement(source, destination):
            raise OSError("replacement interrupted")

        monkeypatch.setattr("textforensics.atomic_io.os.replace", reject_replacement)
        with pytest.raises(OSError, match="replacement interrupted"):
            save_stats_to_json(CorpusStats(total_documents=1), str(path))

        assert path.read_bytes() == original
        assert list(tmp_path.iterdir()) == [path]

    @pytest.mark.parametrize("invalid_row", ["{", "[]", "{}", '{"text":2}', '{"text":"\\ud800"}'])
    def test_jsonl_import_is_retryable(self, tmp_path, invalid_row):
        path = tmp_path / "corpus.jsonl"
        valid_row = '{"id":"first","text":"new material"}\n'
        path.write_text(valid_row + invalid_row + "\n", encoding="utf-8")
        analyzer = CorpusAnalyzer()
        analyzer.add_document("existing")
        baseline = analyzer.compute_stats()

        with pytest.raises(CorpusError, match="Line 2:"):
            load_corpus_from_jsonl(str(path), analyzer)

        assert analyzer.compute_stats() == baseline
        path.write_text(valid_row, encoding="utf-8")
        load_corpus_from_jsonl(str(path), analyzer)
        assert analyzer.document_count() == 2
        assert analyzer.term_frequency("new") == 1

    def test_jsonl_load(self):
        """Loading from JSONL should work."""
        analyzer = CorpusAnalyzer()

        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "corpus.jsonl"
            with path.open("w", encoding="utf-8") as f:
                f.write(json.dumps({"id": "doc1", "text": "First document."}) + "\n")
                f.write(json.dumps({"id": "doc2", "text": "Second document."}) + "\n")

            load_corpus_from_jsonl(str(path), analyzer)
            assert analyzer.document_count() == 2

    def test_jsonl_load_invalid(self):
        """Invalid JSONL should raise error."""
        analyzer = CorpusAnalyzer()

        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "corpus.jsonl"
            with path.open("w", encoding="utf-8") as f:
                f.write("not valid json\n")

            with pytest.raises(CorpusError):
                load_corpus_from_jsonl(str(path), analyzer)

    def test_jsonl_load_missing_text(self):
        """Missing text field should raise error."""
        analyzer = CorpusAnalyzer()

        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "corpus.jsonl"
            with path.open("w", encoding="utf-8") as f:
                f.write(json.dumps({"id": "doc1"}) + "\n")

            with pytest.raises(CorpusError):
                load_corpus_from_jsonl(str(path), analyzer)

    def test_stats_save_load(self):
        """Saving and loading stats should work."""
        analyzer = CorpusAnalyzer()
        analyzer.add_document("The quick brown fox.")

        stats = analyzer.compute_stats()

        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "stats.json"
            save_stats_to_json(stats, str(path))
            loaded = load_stats_from_json(str(path))

            assert loaded.total_documents == stats.total_documents
            assert loaded.vocabulary_size == stats.vocabulary_size


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
