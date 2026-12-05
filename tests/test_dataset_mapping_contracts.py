"""Offline upstream-format contracts using small synthetic records."""

import pytest

from textforensics.datasets import DatasetFetchError, map_row

OPAI = {
    "record_id": "fixture-v1",
    "text": "First sentence. Second sentence.",
    "ai_sentence_ratio": 0.5,
    "sentences": ["First sentence.", "Second sentence."],
    "sentence_labels": [0, 1],
    "ai_spans_char": [[16, 32]],
}
GHOST = {"id": "fixture", "text": "A synthetic passage.", "domain": "cnn_news"}
BEEMO = {
    "id": 1,
    "human_output": "human fixture",
    "model_output": "machine fixture",
    "human_edits": "edited fixture",
    "llama-3.1-70b_edits": "[{'P1': 'light'}, {'P2': 'middle'}, {'P3': 'heavy'}]",
    "gpt-4o_edits": "[{'P1': 'light'}, {'P2': 'middle'}, {'P3': 'heavy'}]",
}


@pytest.mark.parametrize(
    "native",
    [True, False, 0.0, 1.0, 2, "1", None, pytest.param(10**5000, id="unprintable-integer")],
)
def test_mage_native_labels_are_integers(native):
    with pytest.raises(DatasetFetchError, match="mage: unexpected native label"):
        map_row(
            "mage",
            {
                "text": "fixture",
                "label": native,
                "src": "fixture_human" if native == 1 else "fixture_machine_test",
            },
            "default",
            "train",
        )


@pytest.mark.parametrize(
    "label",
    [True, False, 0.0, 1.0, 2.0, 3, "1", None, pytest.param(10**5000, id="unprintable-integer")],
)
def test_ghostwriter_native_labels_are_integers(label):
    with pytest.raises(DatasetFetchError, match="ghostwriter: unexpected label"):
        map_row("ghostwriter", {**GHOST, "label": label}, "default", "train")


@pytest.mark.parametrize("labels", [[0.0, 1], [0, 1.0], [False, 1], "[0, 1.0]", [0, "1"]])
def test_opai_segment_labels_are_integers(labels):
    with pytest.raises(DatasetFetchError, match="sentence_labels must be 0/1"):
        map_row("opai_bench", {**OPAI, "sentence_labels": labels}, "default", "train")


@pytest.mark.parametrize(
    "ratio",
    [
        True,
        "0.5",
        None,
        -0.1,
        1.1,
        float("nan"),
        float("inf"),
        pytest.param(10**400, id="oversized-integer"),
        pytest.param(10**5000, id="unprintable-integer"),
    ],
)
def test_opai_ratio_is_a_finite_fraction(ratio):
    with pytest.raises(DatasetFetchError, match="ai_sentence_ratio"):
        map_row("opai_bench", {**OPAI, "ai_sentence_ratio": ratio}, "default", "train")


@pytest.mark.parametrize(("ratio", "expected"), [(0, 0), (1, 1), (0.5, None)])
def test_opai_valid_ratios_preserve_label_and_metadata(ratio, expected):
    (row,) = map_row("opai_bench", {**OPAI, "ai_sentence_ratio": ratio}, "default", "train")
    assert row.label == expected
    assert row.label is None or type(row.label) is int
    assert row.meta["ai_sentence_ratio"] == ratio
    assert row.meta["sentence_labels"] == [0, 1]
    assert all(type(value) is int for value in row.meta["sentence_labels"])


@pytest.mark.parametrize(
    ("key", "row", "match"),
    [
        ("raid", {"generation": "fixture", "model": 42}, "unexpected model value"),
        ("mage", {"text": "fixture", "label": 1}, "no src field"),
        ("beemo", {k: v for k, v in BEEMO.items() if k != "id"}, "row has no id"),
        ("beemo", {**BEEMO, "llama-3.1-70b_edits": []}, "expected str"),
        ("beemo", {**BEEMO, "llama-3.1-70b_edits": "[]"}, "expected non-empty list"),
        ("beemo", {**BEEMO, "llama-3.1-70b_edits": "[42]"}, "contains a non-dict item"),
        ("beemo", {**BEEMO, "llama-3.1-70b_edits": "[{'P1': 42}]"}, "unusable"),
        ("opai_bench", {**OPAI, "sentences": "{}"}, "is not a list"),
        ("opai_bench", {**OPAI, "sentences": []}, "sentences must be a non-empty list"),
        (
            "opai_bench",
            {**OPAI, "sentences": [0, "Second sentence."]},
            "sentences must be a non-empty list",
        ),
    ],
)
def test_upstream_row_contracts_report_invalid_fields(key, row, match):
    with pytest.raises(DatasetFetchError, match=match):
        map_row(key, row, "default", "train")
