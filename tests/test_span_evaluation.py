"""Check exact interval matching and independent human topic accounting."""

import importlib
from fractions import Fraction
from pathlib import Path
from types import SimpleNamespace

import pytest

from textforensics.span_evaluation import (
    intersect_length,
    measure_span_offsets,
    span_overlap_lengths,
)


def test_one_prediction_can_only_match_one_reference():
    result = measure_span_offsets([(0, 5), (5, 10)], [(0, 10)], char_count=10)
    assert result["overlapping_characters"] == 10
    assert result["matches"]["1/2"] == {
        "matched": 1,
        "start_error_sum": 0,
        "end_error_sum": 5,
        "false_positive_intervals": 0,
        "false_negative_intervals": 1,
    }
    assert result["matches"]["3/4"]["matched"] == 0


def test_earliest_eligible_match_maximizes_cardinality():
    result = measure_span_offsets(
        [(0, 11), (11, 14)],
        [(0, 3), (3, 14)],
        char_count=14,
        iou_thresholds=(Fraction(1, 4),),
    )
    assert result["matches"]["1/4"]["matched"] == 2
    assert result["matches"]["1/4"]["start_error_sum"] == 8
    assert result["matches"]["1/4"]["end_error_sum"] == 8


@pytest.mark.parametrize("span", [(-1, 2), (0, 7), (3, 2), (3, 3), (False, 1)])
def test_rejects_invalid_source_ranges(span):
    with pytest.raises(ValueError, match=r"predicted\[0\]"):
        measure_span_offsets([], [span], char_count=6)


def test_rejects_overlap_and_invalid_threshold():
    with pytest.raises(ValueError, match=r"reference\[1\]"):
        measure_span_offsets([(0, 3), (2, 4)], [], char_count=6)
    with pytest.raises(ValueError, match="distinct Fraction thresholds"):
        measure_span_offsets([], [], char_count=6, iou_thresholds=(Fraction(0),))


@pytest.mark.parametrize(
    "ranges",
    (
        [(0, 4), (2, 6)],
        [(4, 6), (0, 2)],
        [(-1, 2)],
        [(2, 2)],
        [(3, 1)],
        [(False, 1)],
        [(0.0, 2)],
        [(0, 2.0)],
        [(0,)],
        [None],
        None,
        "",
        b"",
        {},
    ),
)
def test_overlap_helpers_reject_invalid_ranges(ranges):
    for fn, target_name in ((intersect_length, "predicted"), (span_overlap_lengths, "targets")):
        with pytest.raises(ValueError, match="reference"):
            fn(ranges, [(0, 6)])
        with pytest.raises(ValueError, match=target_name):
            fn([(0, 6)], ranges)


def test_exact_overlap_and_match_counts_against_exhaustive_small_ranges():
    def all_ranges(start, stop):
        yield []
        for lo in range(start, stop):
            for hi in range(lo + 1, stop + 1):
                for rest in all_ranges(hi, stop):
                    yield [(lo, hi), *rest]

    def covered(ranges):
        return {offset for start, end in ranges for offset in range(start, end)}

    def exhaustive_cardinality(reference, targets, threshold):
        if not reference or not targets:
            return 0
        a, b = reference[0]
        c, d = targets[0]
        overlap = max(0, min(b, d) - max(a, c))
        union = b - a + d - c - overlap
        possible = [
            exhaustive_cardinality(reference[1:], targets, threshold),
            exhaustive_cardinality(reference, targets[1:], threshold),
        ]
        if Fraction(overlap, union) >= threshold:
            possible.append(1 + exhaustive_cardinality(reference[1:], targets[1:], threshold))
        return max(possible)

    examples = list(all_ranges(0, 4))
    for reference in examples:
        expected = covered(reference)
        for targets in examples:
            lengths = [len(expected.intersection(range(start, end))) for start, end in targets]
            assert span_overlap_lengths(reference, targets) == lengths
            assert intersect_length(reference, targets) == sum(lengths)
            result = measure_span_offsets(reference, targets, char_count=4)
            assert result["overlapping_characters"] == sum(lengths)
            for threshold in (Fraction(1, 2), Fraction(3, 4), Fraction(9, 10)):
                assert result["matches"][str(threshold)]["matched"] == exhaustive_cardinality(
                    reference, targets, threshold
                )


@pytest.mark.parametrize(
    "bad", (None, 1, True, Fraction(1, 2), {Fraction(1, 2)}, {Fraction(1, 2): None}, "1/2", b"")
)
def test_invalid_threshold_sequence_is_value_error(bad):
    with pytest.raises(ValueError, match="distinct Fraction thresholds"):
        measure_span_offsets([], [], char_count=0, iou_thresholds=bad)


def test_interval_measure_preserves_declared_threshold_order():
    thresholds = [Fraction(3, 4), Fraction(1, 2)]
    result = measure_span_offsets([(0, 2)], [(0, 2)], char_count=2, iou_thresholds=thresholds)
    assert list(result["matches"]) == ["3/4", "1/2"]


@pytest.mark.parametrize("bad", (None, "", b"", {}))
def test_interval_measure_requires_range_sequences(bad):
    with pytest.raises(ValueError, match="reference"):
        measure_span_offsets(bad, [], char_count=0)
    with pytest.raises(ValueError, match="predicted"):
        measure_span_offsets([], bad, char_count=0)


def test_pinned_study_separates_abstention_failure_and_topic_flags(monkeypatch, tmp_path):
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[1] / "scripts"))
    study = importlib.import_module("reproduce_llmtrace_interval_metrics")
    monkeypatch.setattr(study, "verify_splits", lambda *_: (3, 4))

    def row(topic, text, label="human", language="eng"):
        return {
            "topic_id": topic,
            "text": text,
            "label": label,
            "lang": language,
            "data_type": "news",
            "ai_char_intervals": [[0, len(text)]] if label == "ai" else [],
        }

    rows = [
        row("flag", "Observed flag"),
        row("flag", "Scoring failed"),
        row("unresolved", "Scoring failed"),
        row("unresolved", "Observed human"),
        row("abstained", "No decision"),
        row("a", "No decision", label="ai"),
        row("b", "Scoring failed", label="ai"),
        row("excluded", "Russian", language="ru"),
    ]
    monkeypatch.setattr(study, "read_split", lambda *_: iter(rows))

    def report(text, *, language, domain):
        assert language == "en" and domain == "news"
        if text == "Scoring failed":
            raise RuntimeError("Stopped")
        labels = {"Observed flag": "ai-consistent", "Observed human": "human-consistent"}
        return {
            "segments": [{"span": [0, len(text)], "evidence": labels.get(text, "insufficient")}]
        }

    monkeypatch.setattr(study, "build_mixed_origin_report", report)
    outcome = study.measure_intervals(tmp_path / "valid.jsonl", tmp_path / "test.jsonl")
    assert outcome["status"] == "incomplete"
    assert outcome["human_sources"]["human"] == {
        "topics": 3,
        "flagged": 1,
        "unresolved": 1,
        "abstained": 1,
        "decided_without_flag": 0,
    }
    ai = outcome["slices"]["ai"]
    assert ai["documents"] == {"abstained": 1, "failed": 1}
    assert ai["matches"]["1/2"]["false_negative_intervals"] == 1
    assert ai["offsets"]["unmeasured_reference_intervals"] == 1
    assert outcome["rows_excluded_by_language"] == 1


def test_window_diagnostic_separates_geometry_length_and_score(monkeypatch):
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[1] / "scripts"))
    study = importlib.import_module("reproduce_llmtrace_window_diagnostic")
    blocks = ["Short.", " ".join(["Neg"] * 20) + ".", " ".join(["Pos"] * 20) + "."]
    text = "  " + "\r\n".join(blocks) + "\n  Outside"
    spans = list(study.iter_sentence_spans(text, sentence_profile=study.LEGACY_SENTENCE_PROFILE))
    assert study.window_spans(spans, 2) == [(spans[0][0], spans[1][1]), (spans[2][0], spans[3][1])]
    first_window = study.window_spans(spans, 2)[0]
    assert text[slice(*first_window)] == "\r\n".join(blocks[:2])

    def score(snippet, *, include_robustness):
        assert not include_robustness
        assert snippet in blocks[1:]
        return SimpleNamespace(score=0.9 if snippet == blocks[2] else 0.1)

    monkeypatch.setattr(study, "analyze_text", score)
    reference = [*spans[:3], (spans[3][0], spans[3][0] + 1)]
    state, counts = study.observe_windows(text, reference, spans)

    assert state == "flagged"
    assert counts["reference_intervals"] == 4
    assert counts["geometry_matches_at_1/2"] == 3
    assert counts["length_eligible_matches_at_1/2"] == 2
    assert counts["flagged_matches_at_1/2"] == 1
    assert counts["windows_too_short"] == 2
    assert counts["windows_human_like"] == counts["windows_ai_like"] == 1


def test_context_diagnostic_holds_target_offsets_and_length_rule(monkeypatch):
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[1] / "scripts"))
    study = importlib.import_module("reproduce_llmtrace_window_diagnostic")
    target = " ".join(["Word"] * 20) + "."
    text = "Context.\r\n" + target + "\nAfter."
    spans = list(study.iter_sentence_spans(text, sentence_profile=study.LEGACY_SENTENCE_PROFILE))
    calls = []

    def score(snippet, *, include_robustness):
        assert not include_robustness
        calls.append(snippet)
        return SimpleNamespace(score=0.1 if snippet == target else 0.9)

    monkeypatch.setattr(study, "analyze_text", score)
    results = study.observe_fixed_targets(text, [spans[1]], spans)

    assert calls == [target, text]
    assert results[0][0] == "decided_without_flag"
    assert results[0][1]["targets_human_like_to_human_like"] == 1
    assert results[1] == results[2]
    state, counts = results[1]
    assert state == "flagged"
    assert counts["targets_too_short"] == 2
    assert counts["targets_human_like_to_ai_like"] == counts["flagged_matches_at_9/10"] == 1
    assert counts["decided_characters"] == counts["flagged_reference_overlap"] == len(target)


def test_rank_projection_distinguishes_full_partial_zero_and_short_targets(monkeypatch):
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[1] / "scripts"))
    study = importlib.import_module("reproduce_llmtrace_target_ranking")
    unit = " ".join(["Word"] * 20) + "."
    text = "\r\n".join([unit, unit, unit, "Short."])
    spans = list(study.iter_sentence_spans(text, sentence_profile=study.LEGACY_SENTENCE_PROFILE))
    start, end = spans[0]
    reference = [(start, start + 5), (start + 5, end), (spans[1][0], spans[1][0] + 5), spans[3]]

    counts, labels, indices = study.project_targets(text, spans, reference)

    assert counts == {"fully_covered": 1, "partially_covered": 1, "no_overlap": 1, "too_short": 1}
    assert labels == [1, 0]
    assert indices == [0, 2]


def test_rank_averages_comparable_documents_within_each_source(monkeypatch):
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[1] / "scripts"))
    study = importlib.import_module("reproduce_llmtrace_target_ranking")

    def document(topic, baseline, context):
        return study.RankedDocument(topic, {}, [1, 0], {0: baseline, 1: context, 2: context})

    high, low, tied = [0.8, 0.2], [0.2, 0.8], [0.5, 0.5]
    measurements = study.summarize_rankings(
        [
            document("first", high, tied),
            document("first", high, tied),
            document("second", low, low),
            study.RankedDocument("no_within_doc_comparison", {}, [1], {0: [1], 1: [1], 2: [1]}),
        ],
        paired_interval=True,
    )

    assert measurements["documents_with_both_classes"] == 3
    assert measurements["topics_with_comparable_documents"] == 2
    assert measurements["radii"]["0"]["source_mean_within_document_auroc"] == 0.5
    assert measurements["radii"]["0"]["pooled_auroc"] == 0.75
    assert measurements["radii"]["1"]["source_mean_within_document_auroc"] == 0.25
    assert measurements["radii"]["1"]["paired_change_from_no_context"] == {
        "estimate": -0.25,
        "interval_95": [-0.5, 0.0],
    }
