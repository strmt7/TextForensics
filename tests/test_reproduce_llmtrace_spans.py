"""Synthetic checks for the pinned span diagnostic."""

import hashlib
import importlib
import json
from collections import Counter
from pathlib import Path

import pytest


@pytest.fixture
def study(monkeypatch):
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[1] / "scripts"))
    return importlib.import_module("reproduce_llmtrace_spans")


@pytest.mark.parametrize("offsets", [[[4, 3]], [[0, 7]], [[0, 2], [1, 3]], [[False, 1]]])
def test_invalid_annotation_excludes_the_row(study, offsets):
    counts = Counter()
    study.observe(
        {"lang": "eng", "label": "mixed", "text": "A café", "ai_char_intervals": offsets}, counts
    )
    assert counts == {"rows": 1, "invalid_annotations": 1}


def test_offset_and_overlap_counts_follow_the_report(study, monkeypatch):
    text = "A café. Draft text."

    def report(source, **conditions):
        assert source == text and conditions["language"] == "en"
        return {
            "segments": [
                {"span": [0, 7], "evidence": "insufficient"},
                {"span": [8, 19], "evidence": "ai-consistent"},
            ]
        }

    monkeypatch.setattr(study, "build_mixed_origin_report", report)
    counts = Counter()
    row = {"lang": "eng", "label": "mixed", "text": text, "ai_char_intervals": [[6, 10], [12, 19]]}
    study.observe(row, counts)
    assert counts["reference_characters"] == 11
    assert counts["predicted_characters"] == 11
    assert counts["overlapping_characters"] == 9
    assert counts["aligned_starts"] == 0
    assert counts["aligned_ends"] == 1
    assert counts["start_distance_sum"] == 6
    assert counts["decided_characters"] == 11
    assert counts["insufficient_sentences"] == 1
    study.observe({**row, "lang": "ru"}, counts)
    assert counts["boundary_documents"] == 2
    assert counts["scored_documents"] == 1


def test_unicode_candidate_preserves_original_offsets(study):
    text = " \tПервое. Второе?\r\nÉtage! ٢ шага. lower.  "
    spans = study.iter_sentence_spans(text)
    assert [text[start:end] for start, end in spans] == [
        "Первое.",
        "Второе?",
        "Étage!",
        "٢ шага. lower.",
    ]
    assert list(study.iter_sentence_spans("\n ")) == []


@pytest.mark.parametrize(
    "topic,test_text", [("parent", "Separate text"), ("other", "  café  notes ")]
)
def test_rejects_split_overlap_and_changed_bytes(study, monkeypatch, tmp_path, topic, test_text):
    validation, test = tmp_path / "valid.jsonl", tmp_path / "test.jsonl"
    row = {"lang": "eng", "label": "human", "ai_char_intervals": []}
    for path, topic_id, text, digest in (
        (validation, "parent", "Café notes", "VALIDATION_SHA256"),
        (test, topic, test_text, "TEST_SHA256"),
    ):
        data = (json.dumps({**row, "topic_id": topic_id, "text": text}) + "\n").encode()
        path.write_bytes(data)
        monkeypatch.setattr(study, digest, hashlib.sha256(data).hexdigest())
    with pytest.raises(ValueError, match="share a topic or normalized text"):
        study.measure(validation, test)
    test.write_bytes(test.read_bytes() + test.read_bytes())
    with pytest.raises(ValueError, match="differs from the pinned release"):
        study.measure(validation, test)
