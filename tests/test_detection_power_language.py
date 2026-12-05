"""Unicode structure contracts, without claims of multilingual authorship detection."""

import math
from pathlib import Path

import pytest


@pytest.fixture
def structure(monkeypatch):
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[1] / "scripts"))
    import detection_power_language

    return detection_power_language


@pytest.mark.parametrize(
    ("text", "sentences"),
    [
        ("  Αυτό είναι κείμενο. δεύτερη πρόταση!  ", ["Αυτό είναι κείμενο.", "δεύτερη πρόταση!"]),
        ("这是第一句。第二句！", ["这是第一句。", "第二句！"]),
        ("هذه جملة؟ نعم!", ["هذه جملة؟", "نعم!"]),
        ("The value is 3.14. next.", ["The value is 3.14.", "next."]),
        ("«Bonjour !»  salut...", ["«Bonjour !»", "salut..."]),
    ],
)
def test_unicode_sentences_have_exact_original_offsets(structure, text, sentences):
    spans = structure.unicode_sentence_spans(text)
    assert [text[start:end] for start, end in spans] == sentences
    assert all(start < end for start, end in spans)
    assert all(left[1] <= right[0] for left, right in zip(spans, spans[1:], strict=False))


@pytest.mark.parametrize(
    ("text", "script", "units"),
    [
        ("Ελληνικό κείμενο.", "greek", "unicode_word_like"),
        ("这是第一句。第二句！", "han", "letter_mark_clusters"),
        ("العَرَبِيَّةُ لغة جميلة.", "arabic", "unicode_word_like"),
        ("ภาษาไทยมีหลายคำ", "thai", "letter_mark_clusters"),
        ("Das ist ein schöner Satz.", "latin", "unicode_word_like"),
    ],
)
def test_structural_inventory_has_explicit_units_and_finite_features(
    structure, text, script, units
):
    result = structure.structure_report(text)
    assert result["script"] == script
    assert result["unit_kind"] == units
    assert result["unit_count"] > 0
    assert tuple(result["features"]) == structure.STRUCTURAL_FEATURES
    assert all(math.isfinite(value) and value >= 0 for value in result["features"].values())
    assert "verdict" not in result and "probability" not in result


def test_units_preserve_combining_marks_without_crossing_separators(structure):
    assert structure.structural_units("cafe\u0301 CAFÉ", "latin") == (
        "unicode_word_like",
        ["café", "café"],
    )
    assert structure.structural_units("نَصّ", "arabic") == ("unicode_word_like", ["نَصّ"])
    assert structure.structural_units("ก้.\u0301ข", "thai") == ("letter_mark_clusters", ["ก้", "ข"])


def test_structure_empty_and_symbol_only_contract(structure):
    with pytest.raises(ValueError, match="nonempty"):
        structure.structure_report("  ")
    result = structure.structure_report("?!")
    assert result["unit_count"] == 0
    assert result["features"]["unit_entropy"] == 0
    assert result["features"]["sentence_terminator_fraction"] == 1


def test_structural_matrix_uses_predeclared_column_order(structure):
    np = pytest.importorskip("numpy")
    texts = ["First sentence. another one.", "一句话。"]
    matrix = structure.structural_matrix(texts)
    assert matrix.shape == (2, len(structure.STRUCTURAL_FEATURES))
    expected = [structure.structure_report(text)["features"] for text in texts]
    np.testing.assert_array_equal(
        matrix, [[row[name] for name in structure.STRUCTURAL_FEATURES] for row in expected]
    )
    with pytest.raises(ValueError, match="At least one"):
        structure.structural_matrix([])
