"""Tests for Semantic Consistency Checker."""

from __future__ import annotations

from dataclasses import replace

import pytest

from textforensics.semantic import (
    ConsistencyFinding,
    SemanticConsistencyChecker,
    SemanticConsistencyReport,
    SemanticSegment,
    _analyze_segment,
    _detect_excessive_coherence,
    _detect_lack_of_digression,
    _detect_repetitive_structures,
    _detect_semantic_overcoherence,
    _detect_structural_rigidity,
    _sha256,
    _split_into_segments,
    _uuid,
    analyze_semantic_consistency,
)


class TestSemanticSegment:
    def test_segment_creation(self):
        seg = SemanticSegment(
            index=0,
            text="test",
            word_count=10,
            sentence_count=1,
            avg_word_length=4.5,
            type_token_ratio=0.8,
            hapax_ratio=0.3,
            pos_distribution={"noun": 0.3, "verb": 0.2},
            semantic_density=5.0,
            entropy=3.2,
        )
        assert seg.index == 0
        assert seg.word_count == 10
        assert seg.type_token_ratio == 0.8


class TestSegmentAnalysis:
    def test_analyze_segment_basic(self):
        text = "This is a test sentence. Another sentence here."
        segment = _analyze_segment(text, 0)
        assert segment.index == 0
        assert segment.word_count > 0
        assert segment.sentence_count >= 1
        assert segment.type_token_ratio > 0
        assert segment.hapax_ratio >= 0
        assert segment.entropy > 0

    def test_analyze_empty_segment(self):
        segment = _analyze_segment("", 0)
        assert segment.word_count == 0
        assert segment.sentence_count == 0

    def test_features_use_the_supplied_index_and_observed_tokens(self):
        segment = _analyze_segment("Echo echo quiet. Echo!", 7)
        assert segment.index == 7
        assert (segment.word_count, segment.sentence_count) == (4, 2)
        assert segment.type_token_ratio == 3 / 4
        assert segment.hapax_ratio == 2 / 3
        assert segment.avg_word_length == 4.75
        assert segment.entropy == segment.semantic_density == 1.5
        assert segment.pos_distribution == {}


class TestSplitIntoSegments:
    def test_split_short_text(self):
        text = "One sentence. Two sentence."
        segments = _split_into_segments(text, target_segment_words=50)
        assert len(segments) >= 1

    def test_split_long_text(self):
        # Create text with ~300 words
        text = " ".join(["This is a sentence."] * 20)
        segments = _split_into_segments(text, target_segment_words=50)
        assert len(segments) >= 2
        # Each segment should be roughly target size
        for seg in segments:
            assert len(seg.split()) <= 100  # Allow some overflow

    def test_empty_text(self):
        segments = _split_into_segments("", target_segment_words=100)
        assert len(segments) == 0

    def test_single_sentence(self):
        text = "Just one sentence here."
        segments = _split_into_segments(text, target_segment_words=100)
        assert len(segments) == 1


@pytest.fixture
def repeated_segments():
    return [
        SemanticSegment(
            index=i,
            text="test",
            word_count=100,
            sentence_count=5,
            avg_word_length=5.0,
            type_token_ratio=0.7,
            hapax_ratio=0.3,
            pos_distribution={},
            semantic_density=10.0,
            entropy=4.0,
        )
        for i in range(5)
    ]


class TestExcessiveCoherenceDetection:
    def test_excessive_ttr_consistency_detected(self, repeated_segments):
        findings = _detect_excessive_coherence(repeated_segments)
        assert any("ttr" in finding["finding_id"] for finding in findings)

    def test_varied_ttr_not_flagged(self, repeated_segments):
        segments = [replace(s, type_token_ratio=0.5 + s.index * 0.1) for s in repeated_segments]
        findings = _detect_excessive_coherence(segments)
        assert all("ttr" not in finding["finding_id"] for finding in findings)


class TestStructuralRigidity:
    def test_word_count_rigidity_detected(self, repeated_segments):
        findings = _detect_structural_rigidity(repeated_segments)
        assert any("word_count" in finding["finding_id"] for finding in findings)

    def test_sentence_count_rigidity(self, repeated_segments):
        findings = _detect_structural_rigidity(repeated_segments)
        assert any("sentence" in finding["finding_id"] for finding in findings)


class TestSemanticOvercoherence:
    def test_hapax_consistency_detected(self, repeated_segments):
        findings = _detect_semantic_overcoherence(repeated_segments)
        assert any("hapax" in finding["finding_id"] for finding in findings)


class TestLackOfDigression:
    def test_consistent_awl_flagged(self, repeated_segments):
        (finding,) = _detect_lack_of_digression(repeated_segments)
        assert finding["description"] == "Average word length varies little across segments"
        assert finding["details"] == {"awl_stdev": 0.0}
        assert finding["segment_indices"] == (0, 4)
        assert _detect_lack_of_digression(repeated_segments[:4]) == []
        varied = [replace(s, avg_word_length=float(s.index + 2)) for s in repeated_segments]
        assert _detect_lack_of_digression(varied) == []


class TestRepetitiveStructures:
    def test_identical_word_counts_flagged(self, repeated_segments):
        (finding,) = _detect_repetitive_structures(repeated_segments)
        assert finding["description"] == "All segments have the same word count"
        assert finding["details"] == {"word_count": 100, "count": 5}
        assert finding["segment_indices"] == (0, 4)
        assert _detect_repetitive_structures(repeated_segments[:2]) == []
        varied = [*repeated_segments[:-1], replace(repeated_segments[-1], word_count=99)]
        assert _detect_repetitive_structures(varied) == []


class TestFullChecker:
    @pytest.mark.parametrize("size", [0, -1, True, 1.5, "2", None])
    def test_requires_a_positive_integer_segment_target(self, size):
        with pytest.raises(ValueError, match="segment_word_target must be a positive integer"):
            SemanticConsistencyChecker(segment_word_target=size)

    @pytest.mark.parametrize("size", [0, -1, True, 1.5, "2", None])
    def test_invalid_segment_target_assignment_preserves_configuration(self, size):
        checker = SemanticConsistencyChecker(segment_word_target=3)
        with pytest.raises(ValueError, match="segment_word_target"):
            checker.segment_word_target = size
        assert checker.segment_word_target == 3
        checker.segment_word_target = 4
        report = checker.analyze("The river rose. Lamps went out. Boats returned.")
        assert report.metadata["segment_word_target"] == 4

    @pytest.mark.parametrize("text", [None, False, 3, b"letters", []])
    def test_rejects_nontext_inputs(self, text):
        with pytest.raises(ValueError, match="text"):
            analyze_semantic_consistency(text)

    @pytest.mark.parametrize("language", [False, 3, b"en", []])
    def test_rejects_nontext_language_declarations(self, language):
        with pytest.raises(ValueError, match="language"):
            analyze_semantic_consistency("", language=language)

    @pytest.mark.parametrize("metadata", [False, [], [("source", "notebook")], {1: "value"}])
    def test_rejects_invalid_metadata_shape(self, metadata):
        with pytest.raises(ValueError, match="metadata"):
            analyze_semantic_consistency("The river rose.", metadata=metadata)

    def test_caller_and_export_metadata_are_independent(self):
        metadata = {"notes": [{"labels": ["original"]}]}
        report = analyze_semantic_consistency("The river rose.", metadata=metadata)
        metadata["notes"][0]["labels"].append("source edit")
        export = report.to_dict()
        export["metadata"]["notes"][0]["labels"].append("export edit")
        assert report.to_dict()["metadata"]["notes"] == [{"labels": ["original"]}]
        assert metadata["notes"][0]["labels"] == ["original", "source edit"]

    @pytest.mark.parametrize(
        "text", ["", " \r\n\t", "The river rose. Lamps went out. Boats returned."]
    )
    def test_reports_the_actual_input_and_configuration(self, text):
        annotations = {"source": "notebook", "segment_word_target": 500, "declared_language": "fr"}
        checker = SemanticConsistencyChecker(segment_word_target=3)
        report = checker.analyze(text=text, metadata=annotations, language=" en-GB ")
        assert report.text_sha256 == _sha256(text)
        assert report.text_length == len(text)
        assert report.to_dict()["metadata"] == {
            "source": "notebook",
            "segment_word_target": 3,
            "declared_language": "en-gb",
        }
        assert annotations == {
            "source": "notebook",
            "segment_word_target": 500,
            "declared_language": "fr",
        }
        assert report.n_segments == (3 if text.strip() else 0)
        assert report.support_status == ("sufficient" if text.strip() else "insufficient")
        undeclared = analyze_semantic_consistency(text=text, metadata=annotations)
        assert undeclared.metadata == {"source": "notebook", "segment_word_target": 100}

    @pytest.mark.parametrize(
        ("language", "supported"),
        [
            ("EN", True),
            ("eng", True),
            ("English", True),
            ("en-US", True),
            ("en-Latn-GB", True),
            ("fr-CA", False),
            ("engagement", False),
            ("en-", False),
            ("en_US", False),
            ("fr-en", False),
        ],
    )
    def test_english_tags_and_legacy_aliases(self, language, supported):
        report = analyze_semantic_consistency(
            "The river rose. Lamps went out. Boats returned.",
            segment_word_target=3,
            language=language,
        )
        assert report.n_segments == 3
        assert report.support_status == ("sufficient" if supported else "insufficient")
        assert (report.overall_consistency_score is not None) == supported

    def test_empty_text(self):
        checker = SemanticConsistencyChecker()
        report = checker.analyze("")
        assert report.text_sha256 == _sha256("")
        assert report.n_segments == 0

    def test_short_text(self):
        checker = SemanticConsistencyChecker()
        report = checker.analyze("Short text.")
        assert report.n_segments >= 1

    def test_multiple_segments(self):
        checker = SemanticConsistencyChecker(segment_word_target=20)
        text = " ".join(["This is a sentence with enough words to make a segment."] * 5)
        report = checker.analyze(text)
        assert report.n_segments >= 2

    def test_consistency_score_range(self):
        checker = SemanticConsistencyChecker(segment_word_target=20)
        # Very repetitive text should have high consistency score.
        # At least three segments are required for a defined score
        # (IF-12); a single segment scores None, not 0.0.
        text = "The same sentence repeated. " * 30
        report = checker.analyze(text)
        assert report.n_segments >= 3
        assert report.overall_consistency_score is not None
        # Highly repetitive should score high (AI-like)
        assert report.overall_consistency_score >= 0.0
        assert report.overall_consistency_score <= 1.0
        single = SemanticConsistencyChecker().analyze("The same sentence repeated. " * 10)
        assert single.overall_consistency_score is None

    def test_risk_levels(self):
        checker = SemanticConsistencyChecker()
        # A single-segment input is below the support floor (IF-12).
        report = checker.analyze(
            "This is a normal piece of text with natural variation in sentence structure and vocabulary."
        )
        assert report.risk_level == "unknown"
        assert report.overall_consistency_score is None
        # A supported multi-segment input gets a real risk level.
        supported = SemanticConsistencyChecker(segment_word_target=20).analyze(
            "The committee reviewed the annual report in detail and asked several "
            "questions about the budget. Members discussed the timeline at length, "
            "while the chair noted that the proposal required further discussion. "
            "Outside, rain fell steadily on the empty square as a bus passed slowly. "
            "The treasurer presented a revised forecast with lower revenue and "
            "higher costs for the coming year, which surprised several members. "
            "After a short break, the group returned to consider amendments one by one."
        )
        assert supported.n_segments >= 3
        assert supported.risk_level in {"none", "low", "medium", "high", "critical"}
        assert supported.confidence is None


class TestConvenienceFunction:
    def test_analyze_semantic_consistency(self):
        text = "This is a test sentence. Another sentence here. Third sentence."
        report = analyze_semantic_consistency(text)
        assert isinstance(report, SemanticConsistencyReport)
        assert report.text_sha256 is not None
        assert report.n_segments >= 1


class TestReportSerialization:
    def test_exported_finding_details_are_independent(self):
        finding = ConsistencyFinding(
            finding_id="fixture",
            category="structure",
            description="Example",
            evidence=0.5,
            severity="low",
            confidence=0.5,
            segment_indices=(0, 1),
            details={"nested": {"values": [1]}},
        )
        first = finding.to_dict()
        first["details"]["nested"]["values"].append(2)
        assert finding.to_dict()["details"] == {"nested": {"values": [1]}}
        report = SemanticConsistencyReport(
            text_sha256="a" * 64,
            text_length=100,
            n_segments=3,
            findings=[finding.to_dict()],
            metadata={"nested": {"values": [1]}},
        )
        result = report.to_dict()
        result["findings"][0]["details"]["nested"]["values"].append(3)
        result["metadata"]["nested"]["values"].append(4)
        assert report.to_dict()["findings"][0]["details"] == {"nested": {"values": [1]}}
        assert report.to_dict()["metadata"] == {"nested": {"values": [1]}}

    def test_report_serialization(self):
        report = SemanticConsistencyReport(
            text_sha256="a" * 64,
            text_length=100,
            n_segments=3,
            findings=[],
            overall_consistency_score=0.5,
            risk_level="low",
            confidence=0.5,
            segments_analyzed=3,
        )
        d = report.to_dict()
        assert d["text_sha256"] == "a" * 64
        assert d["overall_consistency_score"] == 0.5


class TestHashAndUUID:
    def test_sha256(self):
        assert len(_sha256("test")) == 64

    def test_uuid_generation(self):
        u = _uuid()
        assert len(u) == 36


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
