"""Comprehensive tests for enhanced localize module with visual diff and anomaly detection."""

from __future__ import annotations

import json
import math
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import pytest

from textforensics.localize import (
    SegmentResult,
    assess_segment_anomalies,
    detect_anomalous_segments,
    segment_to_dict,
    visual_diff,
)


class VisualDiffTests(unittest.TestCase):
    """Tests for the visual_diff function."""

    def test_diff_side_by_side_equal_texts(self):
        text = "Line 1\nLine 2\nLine 3"
        result = visual_diff(text, text, style="side_by_side")
        self.assertIn("Line 1", result)
        self.assertIn("Line 2", result)
        self.assertIn("Line 3", result)
        # No change markers for equal texts (except in header separator)
        self.assertNotIn(" -", result)  # Not preceded by space
        self.assertNotIn(" +", result)  # Not preceded by space

    def test_diff_side_by_side_different_texts(self):
        text1 = "Line 1\nLine 2\nLine 3"
        text2 = "Line 1\nModified Line\nLine 3\nLine 4"
        result = visual_diff(text1, text2, style="side_by_side")
        self.assertIn("Modified Line", result)
        self.assertIn("Line 4", result)
        # Should have change markers
        self.assertTrue(
            "-" in result and "+" in result,
            "Side-by-side diff should contain change markers",
        )

    def test_diff_unified_format(self):
        text1 = "Line 1\nLine 2\nLine 3"
        text2 = "Line 1\nModified Line\nLine 3"
        result = visual_diff(text1, text2, style="unified")
        self.assertIn("@@", result)  # Unified diff hunk header
        self.assertIn("-Line 2", result)
        self.assertIn("+Modified Line", result)

    def test_diff_inline_format(self):
        text1 = "The quick brown fox."
        text2 = "The quick red fox."
        result = visual_diff(text1, text2, style="inline")
        self.assertIn("<del>", result)
        self.assertIn("</del>", result)
        self.assertIn("<ins>", result)
        self.assertIn("</ins>", result)
        # The diff operates character-by-character; check that words are split
        self.assertIn("b", result)  # "brown" split across del/ins
        self.assertIn("r", result)  # "red" split across del/ins

    def test_diff_inline_html_escaping(self):
        text1 = "<script>alert(1)</script>"
        text2 = "<script>alert(2)</script>"
        result = visual_diff(text1, text2, style="inline")
        # HTML should be escaped - check for escaped versions
        self.assertIn("&lt;script&gt;", result)
        self.assertIn("&lt;/script&gt;", result)

    def test_diff_invalid_style_raises(self):
        with self.assertRaises(ValueError):
            visual_diff("a", "b", style="invalid_style")

    def test_equal_input_skips_sequence_matching_in_each_style(self):
        source = "Read <notes> & check.\n" * 24
        with patch("textforensics.localize.difflib.SequenceMatcher") as matcher:
            side = visual_diff(source, source, style="side_by_side")
            unified = visual_diff(source, source, style="unified")
            inline = visual_diff(source, source, style="inline")
        matcher.assert_not_called()
        self.assertIn("Read <notes> & check.", side)
        self.assertEqual(unified, "")
        self.assertEqual(inline, "Read &lt;notes&gt; &amp; check.\n" * 24)


class AnomalyDetectionTests(unittest.TestCase):
    """Tests for detect_anomalous_segments function."""

    def test_detect_anomalies_in_mixed_text(self):
        # Create text with clearly different segments - need enough sentences for multiple segments
        text = (
            "Simple sentence. Another simple one. Short. "
            "This segment has very very very very very very repetitive repetitive "
            "repetitive words which should trigger high burstiness and low entropy. "
            "Normal sentence here. Another normal sentence with some variety. "
            "Final normal part. "
            "More normal content. Additional normal sentence. "
            "Even more normal text to fill the space. "
            "Another sentence with variety. Yet another one. "
            "Final stretch of normal text. "
            "Last few sentences here. End of normal text. "
            "One more normal sentence for good measure."
        )
        result = detect_anomalous_segments(text, threshold=1.0)
        # Should find at least the repetitive segment
        self.assertGreater(len(result), 0)
        for seg in result:
            self.assertIn("segment_index", seg)
            self.assertIn("text", seg)
            self.assertIn("features", seg)
            self.assertIn("z_scores", seg)
            self.assertIn("max_z_score", seg)
            self.assertIn("is_anomalous", seg)
            self.assertTrue(seg["is_anomalous"])

    def test_detect_anomalies_empty_text_raises(self):
        with self.assertRaises(ValueError):
            detect_anomalous_segments("")
        with self.assertRaises(ValueError):
            detect_anomalous_segments("   ")

    def test_detect_anomalies_negative_threshold_raises(self):
        with self.assertRaises(ValueError):
            detect_anomalous_segments("some text", threshold=-1.0)

    def test_detect_anomalies_high_threshold_returns_empty(self):
        text = "This is a perfectly normal paragraph. It has several sentences. "
        "Each sentence is reasonably varied. Nothing unusual here."
        result = detect_anomalous_segments(text, threshold=10.0)
        self.assertEqual(len(result), 0)

    def test_detect_anomalies_feature_structure(self):
        text = "Short. Very very very very very long repetitive segment. Normal end."
        result = detect_anomalous_segments(text, threshold=0.5)
        if result:
            seg = result[0]
            self.assertIn("word_entropy", seg["features"])
            self.assertIn("burstiness", seg["features"])
            self.assertIn("type_token_ratio", seg["features"])
            self.assertIn("word_entropy", seg["z_scores"])
            self.assertIn("burstiness", seg["z_scores"])
            self.assertIn("type_token_ratio", seg["z_scores"])

    def test_detect_anomalies_single_segment(self):
        # Very short text - only one segment
        text = "Just one sentence."
        result = detect_anomalous_segments(text, threshold=0.5)
        # With one segment, std dev is 0, so no anomalies should be detected
        self.assertEqual(len(result), 0)

    def test_population_bound_and_inclusive_cutoff(self):
        # The mean of these real entropy values can round away from the outlier.
        for count in (4, 5):
            text = "A bright amber light. " * (count - 1) + "One two three four five."
            assessment = assess_segment_anomalies(text, sentences_per_segment=1)
            ref = assessment["reference"]
            self.assertEqual(ref["scope"], "within_document")
            self.assertEqual(ref["segment_count"], count)
            self.assertEqual(ref["max_possible_abs_z"], math.sqrt(count - 1))
            self.assertEqual(ref["status"], "threshold_unreachable" if count == 4 else "assessed")
            self.assertEqual(
                [s["segment_index"] for s in assessment["flagged_segments"]],
                [] if count == 4 else [4],
            )
            above_bound = math.nextafter(ref["max_possible_abs_z"], math.inf)
            self.assertEqual(
                detect_anomalous_segments(text, sentences_per_segment=1, threshold=above_bound), []
            )

    def test_mean_population_deviation_and_unrounded_comparison(self):
        text = "Same. Bright star. Each new idea matters."
        assessment = assess_segment_anomalies(text, threshold=1.22473, sentences_per_segment=1)
        stats = assessment["reference"]["features"]
        self.assertEqual(stats["word_entropy"]["mean"], 1.0)
        self.assertAlmostEqual(stats["word_entropy"]["population_stddev"], math.sqrt(2 / 3))
        self.assertEqual(stats["burstiness"], {"mean": 0.0, "population_stddev": 0.0})
        self.assertEqual(stats["type_token_ratio"], {"mean": 1.0, "population_stddev": 0.0})
        self.assertEqual(
            [(s["segment_index"], s["max_z_score"]) for s in assessment["flagged_segments"]],
            [(0, 1.2247), (2, 1.2247)],
        )
        self.assertEqual(
            detect_anomalous_segments(text, threshold=1.22475, sentences_per_segment=1), []
        )

    def test_single_and_constant_references_preserve_zero_threshold(self):
        for total, chunk, size, state in (
            (7, None, 7, "insufficient_segments"),
            (8, None, 2, "constant_features"),
        ):
            text = "Same. " * total
            assessment = assess_segment_anomalies(text, threshold=0, sentences_per_segment=chunk)
            ref = assessment["reference"]
            self.assertEqual(
                (ref["sentence_count"], ref["sentences_per_segment"], ref["status"]),
                (total, size, state),
            )
            self.assertEqual(len(assessment["flagged_segments"]), ref["segment_count"])
            self.assertEqual(ref["segment_count"], math.ceil(total / size))
            self.assertTrue(all(s["max_z_score"] == 0 for s in assessment["flagged_segments"]))
            self.assertEqual(detect_anomalous_segments(text), [])

    def test_invalid_cutoff_and_chunk_size(self):
        for threshold in (math.inf, -math.inf, math.nan):
            with self.subTest(threshold=threshold), self.assertRaisesRegex(ValueError, "finite"):
                assess_segment_anomalies("One sentence.", threshold=threshold)
        for size in (True, False, 0, -1, 1.5, 2.0, "2"):
            with self.subTest(size=size), self.assertRaisesRegex(ValueError, "positive integer"):
                assess_segment_anomalies("One sentence.", sentences_per_segment=size)


class SegmentToDictTests(unittest.TestCase):
    """Tests for segment_to_dict serialization."""

    def test_segment_to_dict_basic(self):
        segment = SegmentResult(
            index=0,
            text="Test segment",
            word_count=2,
            score=0.7,
            confidence=0.8,
            verdict="machine_like_patterns",
        )
        data = segment_to_dict(segment)
        self.assertEqual(data["index"], 0)
        self.assertEqual(data["text"], "Test segment")
        self.assertEqual(data["word_count"], 2)
        self.assertEqual(data["score"], 0.7)
        self.assertEqual(data["confidence"], 0.8)
        self.assertEqual(data["verdict"], "machine_like_patterns")
        self.assertEqual(data["diagnostic_reliability"], 0.8)

    def test_segment_to_dict_preserves_all_fields(self):
        segment = SegmentResult(
            index=5,
            text="Another test",
            word_count=2,
            score=0.3,
            confidence=0.9,
            verdict="human_like_patterns",
        )
        data = segment_to_dict(segment)
        self.assertEqual(
            set(data.keys()),
            {
                "index",
                "text",
                "word_count",
                "score",
                "confidence",
                "verdict",
                "diagnostic_reliability",
            },
        )


class LocalizeIntegrationTests(unittest.TestCase):
    """Integration tests for localize CLI commands via in-process execution."""

    def test_localize_segments_json_output(self):
        import sys
        from io import StringIO

        from textforensics.cli import main

        text = "First sentence. Second sentence. Third sentence. Fourth sentence."
        old_argv = sys.argv
        old_stdin = sys.stdin
        old_stdout = sys.stdout
        try:
            sys.argv = ["textforensics", "localize", "segments", "--sentences", "2"]
            sys.stdin = StringIO(text)
            sys.stdout = StringIO()
            main()
            output = sys.stdout.getvalue()
            result = json.loads(output)
            self.assertEqual(len(result), 2)
            self.assertEqual(result[0]["index"], 0)
            self.assertEqual(result[1]["index"], 1)
        finally:
            sys.argv = old_argv
            sys.stdin = old_stdin
            sys.stdout = old_stdout

    def test_localize_diff_side_by_side(self):
        import sys
        from io import StringIO

        from textforensics.cli import main

        text1 = "Line one\nLine two\nLine three"
        text2 = "Line one\nModified line\nLine three\nLine four"

        with tempfile.TemporaryDirectory() as tmp:
            f1 = Path(tmp) / "file1.txt"
            f2 = Path(tmp) / "file2.txt"
            f1.write_text(text1)
            f2.write_text(text2)

            old_argv = sys.argv
            old_stdout = sys.stdout
            try:
                sys.argv = [
                    "textforensics",
                    "localize",
                    "diff",
                    str(f1),
                    str(f2),
                    "--style",
                    "side_by_side",
                ]
                sys.stdout = StringIO()
                main()
                output = sys.stdout.getvalue()
                self.assertIn("Line one", output)
                self.assertIn("Modified line", output)
                self.assertIn("Line four", output)
            finally:
                sys.argv = old_argv
                sys.stdout = old_stdout

    def test_localize_diff_unified(self):
        import sys
        from io import StringIO

        from textforensics.cli import main

        text1 = "Line one\nLine two\nLine three"
        text2 = "Line one\nModified line\nLine three"

        with tempfile.TemporaryDirectory() as tmp:
            f1 = Path(tmp) / "file1.txt"
            f2 = Path(tmp) / "file2.txt"
            f1.write_text(text1)
            f2.write_text(text2)

            old_argv = sys.argv
            old_stdout = sys.stdout
            try:
                sys.argv = [
                    "textforensics",
                    "localize",
                    "diff",
                    str(f1),
                    str(f2),
                    "--style",
                    "unified",
                ]
                sys.stdout = StringIO()
                main()
                output = sys.stdout.getvalue()
                self.assertIn("@@", output)
                self.assertIn("-Line two", output)
                self.assertIn("+Modified line", output)
            finally:
                sys.argv = old_argv
                sys.stdout = old_stdout

    def test_localize_diff_inline(self):
        import sys
        from io import StringIO

        from textforensics.cli import main

        text1 = "The quick brown fox."
        text2 = "The quick red fox."

        with tempfile.TemporaryDirectory() as tmp:
            f1 = Path(tmp) / "file1.txt"
            f2 = Path(tmp) / "file2.txt"
            f1.write_text(text1)
            f2.write_text(text2)

            old_argv = sys.argv
            old_stdout = sys.stdout
            try:
                sys.argv = [
                    "textforensics",
                    "localize",
                    "diff",
                    str(f1),
                    str(f2),
                    "--style",
                    "inline",
                ]
                sys.stdout = StringIO()
                main()
                output = sys.stdout.getvalue()
                self.assertIn("<del>", output)
                self.assertIn("<ins>", output)
            finally:
                sys.argv = old_argv
                sys.stdout = old_stdout

    def test_localize_anomalies_json_output(self):
        import sys
        from io import StringIO

        from textforensics.cli import main

        text = "Short. Very very very very very long repetitive segment. Normal end."

        with tempfile.TemporaryDirectory() as tmp:
            f = Path(tmp) / "file.txt"
            f.write_text(text)

            old_argv = sys.argv
            old_stdout = sys.stdout
            try:
                sys.argv = ["textforensics", "localize", "anomalies", str(f), "--threshold", "0.5"]
                sys.stdout = StringIO()
                main()
                output = sys.stdout.getvalue()
                result = json.loads(output)
                self.assertIsInstance(result, list)
            finally:
                sys.argv = old_argv
                sys.stdout = old_stdout

    def test_localize_anomalies_output_file(self):
        import sys
        from io import StringIO

        from textforensics.cli import main

        text = "Short. Very very very very very long repetitive segment. Normal end."

        with tempfile.TemporaryDirectory() as tmp:
            f = Path(tmp) / "file.txt"
            out = Path(tmp) / "anomalies.json"
            f.write_text(text)

            old_argv = sys.argv
            old_stdout = sys.stdout
            try:
                sys.argv = [
                    "textforensics",
                    "localize",
                    "anomalies",
                    str(f),
                    "--threshold",
                    "0.5",
                    "--output",
                    str(out),
                ]
                sys.stdout = StringIO()
                main()
                output = sys.stdout.getvalue().strip()
                self.assertEqual(output, str(out))
                self.assertTrue(out.exists())
                with open(out, encoding="utf-8") as fp:
                    result = json.load(fp)
                self.assertIsInstance(result, list)
            finally:
                sys.argv = old_argv
                sys.stdout = old_stdout


def test_cli_reference_and_positional_segments(tmp_path, monkeypatch, capsys):
    import sys

    from textforensics.cli import main
    from textforensics.schema import validate

    path = tmp_path / "input.txt"
    output = tmp_path / "localization.json"
    path.write_text("A bright amber light. " * 4 + "One two three four five.", encoding="utf-8")
    args = ["textforensics", "localize", "anomalies", str(path), "--sentences", "1"]
    monkeypatch.setattr(sys, "argv", args + ["--include-reference", "-o", str(output)])
    assert main() == 0
    assert capsys.readouterr().out.strip() == str(output)
    assessment = json.loads(output.read_text(encoding="utf-8"))
    assert assessment["reference"]["segment_count"] == 5
    assert validate(assessment, "segment-anomaly-assessment") == []
    monkeypatch.setattr(sys, "argv", args)
    assert main() == 0
    assert json.loads(capsys.readouterr().out) == assessment["flagged_segments"]
    assessment["reference"]["features"]["word_entropy"]["population_stddev"] = -1
    assert validate(assessment, "segment-anomaly-assessment")

    monkeypatch.setattr(
        sys, "argv", ["textforensics", "localize", "segments", str(path), "-o", str(output)]
    )
    assert main() == 0
    assert capsys.readouterr().out.strip() == str(output)
    segments = json.loads(output.read_text(encoding="utf-8"))
    assert [row["word_count"] for row in segments] == [16, 5]


@pytest.mark.parametrize(
    "threshold",
    [
        True,
        False,
        "2",
        None,
        math.nan,
        math.inf,
        -math.inf,
        -1,
        pytest.param(10**1000, id="overflow"),
    ],
)
def test_anomaly_cutoff_rejects_invalid_numbers_before_feature_extraction(threshold, monkeypatch):
    def forbid_features(*args, **kwargs):
        pytest.fail("Invalid cutoff must not run feature extraction")

    monkeypatch.setattr("textforensics.localize.extract_features", forbid_features)
    with pytest.raises(ValueError, match="threshold"):
        assess_segment_anomalies("First sentence. Second sentence.", threshold=threshold)
    with pytest.raises(ValueError, match="threshold"):
        detect_anomalous_segments("First sentence. Second sentence.", threshold=threshold)


@pytest.mark.parametrize("cutoff", [0, 1, 0.5, 2.0])
def test_anomaly_cutoff_preserves_numeric_wire_type(cutoff):
    from textforensics.schema import validate

    result = assess_segment_anomalies("A short sentence.", threshold=cutoff)
    assert type(result["threshold"]) is type(cutoff)
    assert result["threshold"] == cutoff
    assert validate(result, "segment-anomaly-assessment") == []


if __name__ == "__main__":
    unittest.main()
