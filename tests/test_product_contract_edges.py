"""Boundary contracts for CPU-only analysis and descriptive statistics."""

from __future__ import annotations

import hashlib
import json

import pytest

from textforensics import probe_metrics as pm
from textforensics.benchmark import (
    DatasetFingerprint,
    DatasetFormatError,
    benchmark_native_jsonl,
    benchmark_result_v2,
)
from textforensics.corpus_analyzer import CorpusAnalyzer, load_corpus_from_jsonl
from textforensics.explain import explain_verdict, load_explanation_report
from textforensics.localize import visual_diff
from textforensics.sentence_boundaries import build_sentence_boundary_map
from textforensics.span_evaluation import measure_span_offsets


@pytest.mark.parametrize("text", [None, 42, "", " \t\n"])
def test_sentence_boundary_map_requires_nonblank_text(text):
    with pytest.raises(ValueError, match="non-empty string"):
        build_sentence_boundary_map(text)


@pytest.mark.parametrize("length", [True, -1, 2.0, "2"])
def test_span_measurement_requires_nonnegative_integer_length(length):
    with pytest.raises(ValueError, match="char_count must be a non-negative integer"):
        measure_span_offsets([], [], char_count=length)


@pytest.mark.parametrize(
    ("metric", "arguments"),
    [
        (pm.flip_summary, ([], [])),
        (pm.ece, ([], [])),
        (pm.brier, ([], [])),
        (pm.fpr_at_threshold, ([], [], 0.5)),
        (pm.abstention_rate, ([],)),
    ],
)
def test_empty_cohort_does_not_produce_a_misleading_zero_rate(metric, arguments):
    with pytest.raises(ValueError, match="non-empty"):
        metric(*arguments)


def test_worst_slice_retains_first_maximum_and_its_denominator():
    first = pm.fpr_at_threshold([0.9, 0.1], [0, 0], 0.5)
    lower = pm.fpr_at_threshold([0.1], [0], 0.5)
    tied = pm.fpr_at_threshold([0.9, 0.9, 0.1, 0.1], [0] * 4, 0.5)

    assert pm.worst_slice_fpr({"first": first, "lower": lower, "tied": tied}) == {
        "slice": "first",
        "fpr": 0.5,
        "fpr_ci": first["fpr_ci"],
        "n_human": 2,
    }


@pytest.mark.parametrize("method", ["iqr", "zscore"])
def test_empty_corpus_has_no_length_outliers(method):
    assert CorpusAnalyzer().detect_outliers(method=method) == []


@pytest.mark.parametrize("count", [1, 4])
def test_zscore_requires_variation_to_flag_length_outliers(count):
    analyzer = CorpusAnalyzer()
    for i in range(count):
        analyzer.add_document("Equal length", document_id=str(i))
    assert analyzer.detect_outliers(method="zscore") == []


def test_punctuation_tokens_count_as_words_but_not_vocabulary_terms():
    analyzer = CorpusAnalyzer()
    analyzer.add_document("Oak ! oak, ...")
    stats = analyzer.compute_stats()
    assert stats.total_words == 4
    assert stats.vocabulary_size == 1
    assert stats.top_terms == [("oak", 2)]


def test_corpus_default_document_ids_retain_original_line_numbers(tmp_path):
    path = tmp_path / "documents.jsonl"
    path.write_text(
        '\n{"text":"short"}\n \t\n'
        + json.dumps({"text": "oak " * 100})
        + '\n{"text":"short"}\n{"text":"short"}\n{"text":"short"}\n',
        encoding="utf-8",
    )
    analyzer = CorpusAnalyzer()
    load_corpus_from_jsonl(path, analyzer)

    assert analyzer.compute_stats().total_documents == 5
    outliers = analyzer.detect_outliers(method="zscore", threshold=1.5)
    assert len(outliers) == 1
    assert outliers[0]["document_id"] == "doc_4"
    assert outliers[0]["word_count"] == 100
    assert outliers[0]["outlier_type"] == "high"


def test_side_by_side_diff_preserves_unmatched_original_line():
    rows = visual_diff("old one\nold two", "new", style="side_by_side").splitlines()
    assert len(rows) == 4
    assert rows[2].split("|")[0].strip() == "1  -old one"
    assert rows[2].split("|")[1].strip() == "+new"
    assert rows[3].split("|")[0].strip() == "2  -old two"
    assert not rows[3].split("|")[1].strip()


def test_inline_diff_marks_pure_insertion_without_deletion():
    assert visual_diff("oak pine", "oak cedar pine", style="inline") == (
        "oak<ins> cedar</ins> pine"
    )


def test_legacy_explanation_reconstructs_raw_segment_digest(tmp_path):
    report = explain_verdict(
        "A quiet oak. A tall pine.", lambda text: 0.9 if "oak" in text else 0.2
    )
    payload = report.to_dict(include_raw_text=True)
    for field in ("segment_attribution", "top_ai_driving", "top_human_driving"):
        for item in payload[field]:
            del item["segment_sha256"]
    path = tmp_path / "legacy-explanation.json"
    path.write_text(json.dumps(payload), encoding="utf-8")

    loaded = load_explanation_report(str(path))
    assert len(loaded.segment_attribution) == 2
    for original, attribution in zip(
        report.segment_attribution, loaded.segment_attribution, strict=True
    ):
        assert attribution.segment_text == original.segment_text
        assert (
            attribution.segment_sha256
            == hashlib.sha256(original.segment_text.encode("utf-8")).hexdigest()
        )
    for item in loaded.to_dict()["segment_attribution"]:
        assert "segment_text" not in item
        assert item["segment_length"] > 0


def test_fingerprint_requires_an_object():
    with pytest.raises(ValueError, match="fingerprint must be a JSON object"):
        DatasetFingerprint.from_dict([])


def test_benchmark_upgrade_rejects_other_artifact_types():
    with pytest.raises(ValueError, match="requires a benchmark-result/v1"):
        benchmark_result_v2({"schema": "textforensics.native-benchmark/v1"})


def test_native_benchmark_rejects_unsupported_profile_before_reading_data(tmp_path):
    with pytest.raises(ValueError, match="Unsupported analysis profile"):
        benchmark_native_jsonl(tmp_path / "not-present.jsonl", analysis_profile="unknown")


def test_native_benchmark_rejects_unknown_pairing_field_before_reading_data(tmp_path):
    with pytest.raises(DatasetFormatError, match="Unknown pairing field"):
        benchmark_native_jsonl(tmp_path / "not-present.jsonl", pair_by="unrecognized")


@pytest.mark.parametrize(
    ("arguments", "message"),
    [
        (["segments", "--include-reference"], "--include-reference requires localize anomalies"),
        (
            ["segments", "--analysis-profile", "canonical-lf/v1"],
            "profiles require localize boundaries",
        ),
        (["boundaries", "first.txt", "second.txt"], "Choose one input file"),
        (["diff", "first.txt"], "diff requires file1 and file2"),
        (["anomalies"], "anomalies requires --file or positional file"),
    ],
)
def test_localize_cli_rejects_conflicting_or_incomplete_arguments(arguments, message):
    import subprocess
    import sys

    result = subprocess.run(
        [sys.executable, "-m", "textforensics.cli", "localize", *arguments],
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode != 0
    assert not result.stdout
    assert message in result.stderr


def test_localize_cli_publishes_inline_diff_to_requested_file(tmp_path):
    import subprocess
    import sys

    original = tmp_path / "original.txt"
    modified = tmp_path / "modified.txt"
    output = tmp_path / "diff.html"
    original.write_text("Oak and pine.", encoding="utf-8")
    modified.write_text("Oak and cedar and pine.", encoding="utf-8")
    result = subprocess.run(
        [
            sys.executable,
            "-m",
            "textforensics.cli",
            "localize",
            "diff",
            str(original),
            str(modified),
            "--style",
            "inline",
            "-o",
            str(output),
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, result.stderr
    assert result.stdout.strip() == str(output)
    assert output.read_text(encoding="utf-8") == visual_diff(
        original.read_text(encoding="utf-8"), modified.read_text(encoding="utf-8"), style="inline"
    )
