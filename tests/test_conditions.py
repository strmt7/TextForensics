from unittest.mock import Mock

import pytest

from textforensics import conditions


def test_extract_conditions_counts_stopwords_with_one_tokenization(monkeypatch):
    tokenize = Mock(wraps=conditions._WORD_RE)
    monkeypatch.setattr(conditions, "_WORD_RE", tokenize)
    text = "THE " * 12 + "Je " * 3 + "!"

    result = conditions.extract_conditions(text)

    assert result.word_count == 15
    assert result.language == "en"
    assert result.cues["language"]["stopword_hits"] == {"en": 12, "fr": 3}
    tokenize.findall.assert_called_once_with(text)


def test_detect_script_counts_repeated_characters_without_reclassifying_them(monkeypatch):
    unicode_data = Mock(wraps=conditions.unicodedata)
    monkeypatch.setattr(conditions, "unicodedata", unicode_data)

    assert conditions.detect_script("a" * 30 + "β" * 17 + "漢" * 12 + "カ" * 7 + "42!") == "latin"

    assert [call.args[0] for call in unicode_data.name.call_args_list] == ["a", "β", "漢", "カ"]


@pytest.mark.parametrize(
    "text",
    [
        "She admires the art and wears her heart on her sleeve.",
        "The capital was quiet before a functional ceremony began.",
        "The Mitsubishi was painted blue.",
        "The word βapi and the word function\u0301 have Unicode neighbours.",
    ],
)
def test_domain_cues_respect_word_edges(text):
    domain, confidence, clues = conditions.detect_domain(text)
    assert (domain, confidence) == ("general", "low")
    assert clues["domain_hits"] == {}


def test_domain_cues_still_work_beside_punctuation_and_after_embedded_match():
    domain, confidence, clues = conditions.detect_domain(
        "A capital expense. The API, function, runtime and server are documented."
    )
    assert (domain, confidence) == ("technical", "high")
    assert clues["domain_hits"]["technical"] == 4
    result = conditions.extract_conditions("Dear Alex, the file is attached. Best regards.")
    assert result.domain_genre == "email"
    assert result.extraction_version == "2"


def test_declared_and_archived_domains_keep_the_recorded_assessment():
    text = "She admires the art and wears her heart on her sleeve."
    declared = conditions.extract_conditions(text, declared={"domain_genre": "email"})
    assert declared.effective_domain == "email"
    assert declared.domain_confidence == "declared"

    legacy = conditions.extract_conditions(text).to_dict()
    legacy.update(domain_genre="social_media", domain_confidence="medium")
    legacy.pop("extraction_version")
    restored = conditions.conditions_from_dict(legacy)
    assert restored.effective_domain == "social_media"
    assert restored.extraction_version == "1"


def test_ai_editing_of_human_writing_uses_a_versioned_declaration():
    text = "The technician entered the measurements before lunch."
    original = conditions.extract_conditions(text)
    assert original.schema == "textforensics.input-conditions/v1"
    assert original.effective_editing_regime == "unknown"

    declared = conditions.extract_conditions(
        text, declared={"editing_regime": "human_then_machine_edited"}
    )
    assert declared.schema == "textforensics.input-conditions/v2"
    assert declared.effective_editing_regime == "human_then_machine_edited"
    assert declared.declared["values"] == {"editing_regime": "human_then_machine_edited"}
    saved = declared.to_dict()
    assert conditions.conditions_from_dict(saved) == declared
    with pytest.raises(ValueError, match="editing_regime"):
        conditions.conditions_from_dict({**saved, "schema": original.schema})


def test_packaged_input_conditions_schema_checks_the_direction_by_version():
    pytest.importorskip("jsonschema")
    from textforensics.schema import load_schema, validate

    text = "The technician entered the measurements before lunch."
    old = conditions.extract_conditions(text).to_dict()
    edited = conditions.extract_conditions(
        text, declared={"editing_regime": "human_then_machine_edited"}
    ).to_dict()
    name = "input-conditions"
    schema = load_schema(name)
    assert set(schema["properties"]["editing_regime"]["enum"]) == conditions.EDITING_REGIMES
    assert validate(old, name) == validate(edited, name) == []
    assert validate({**edited, "schema": old["schema"]}, name)
    assert validate({**edited, "word_count": -1}, name)


@pytest.mark.parametrize(
    ("count", "expected"),
    [
        (0, "very_short"),
        (49, "very_short"),
        (50, "short"),
        (149, "short"),
        (150, "medium"),
        (499, "medium"),
        (500, "long"),
        (999, "long"),
        (1000, "very_long"),
        pytest.param(10**400, "very_long", id="arbitrary-size-integer"),
    ],
)
def test_length_band_exact_endpoints(count, expected):
    assert conditions.length_band(count) == expected


@pytest.mark.parametrize("count", [True, False, 1.0, "1", None])
def test_length_band_rejects_nonintegers(count):
    with pytest.raises(TypeError, match="word_count must be an integer"):
        conditions.length_band(count)


def test_length_band_rejects_negative_count():
    with pytest.raises(ValueError, match="word_count must be non-negative"):
        conditions.length_band(-1)


@pytest.mark.parametrize(
    ("text", "script", "language", "confidence"),
    [
        ("سلام " * 9, "arabic", "ar", "medium"),
        ("カタカナ " * 9, "kana", "ja", "medium"),
        ("漢字 " * 9, "han", "zh", "low"),
        ("በ " * 9, "unknown", "und", "low"),
        ("!42" * 9, "unknown", "und", "low"),
    ],
)
def test_script_language_hint_has_explicit_uncertainty(text, script, language, confidence):
    assert conditions.detect_script(text) == script
    detected, level, cues = conditions.detect_language(text, script)
    assert (detected, level) == (language, confidence)
    if script == "unknown":
        assert cues == {"script": "unknown", "reason": "no_script_hint"}
    else:
        assert cues == {"script": script, "reason": "script_hint"}


def test_no_stopword_evidence_is_not_a_language_guess():
    actual = conditions.detect_language("quux xyzzy foobar quux xyzzy foobar quux xyzzy", "latin")
    assert actual == ("und", "low", {"stopword_hits": {}, "reason": "no_stopword_hits"})


@pytest.mark.parametrize(
    ("declared", "error", "message"),
    [
        ([], TypeError, "declared must be a mapping"),
        ({"generator": 42}, ValueError, "generator must be"),
        ({"generator": "  "}, ValueError, "generator must be"),
        ({"language": "invalid language"}, ValueError, "BCP-47"),
        ({"domain_genre": "unknown"}, ValueError, "domain_genre must be one of"),
        ({"editing_regime": "unknown"}, ValueError, "editing_regime must be one of"),
        ({"extra": "value"}, ValueError, "Unknown declared condition field"),
    ],
)
def test_declared_conditions_reject_invalid_values(declared, error, message):
    with pytest.raises(error, match=message):
        conditions.normalize_declared_conditions(declared)


def test_declarations_normalize_text_and_ignore_null_without_mutating_input():
    original = {"language": " FR-ca ", "human_population": "  adult authors  ", "generator": None}
    assert conditions.normalize_declared_conditions(original) == {
        "language": "fr-ca",
        "human_population": "adult authors",
    }
    assert original == {
        "language": " FR-ca ",
        "human_population": "  adult authors  ",
        "generator": None,
    }


def test_declaration_conflicts_do_not_erase_inferred_evidence():
    text = "The API and the function and the runtime and the server show the data."
    result = conditions.extract_conditions(
        text, declared={"language": "fr", "domain_genre": "fiction"}
    )
    assert (result.effective_language, result.effective_domain) == ("fr", "fiction")
    assert result.cues["declared_language_conflict"] == "en"
    assert result.cues["declared_domain_conflict"] == "technical"
    assert result.cues["language"]["best_language"] == "en"
    assert result.cues["domain"]["best_domain"] == "technical"


@pytest.mark.parametrize("value", [None, 42, "", " \n"])
def test_condition_extraction_rejects_absent_text(value):
    with pytest.raises(ValueError, match="Text must be a non-empty string"):
        conditions.extract_conditions(value)


@pytest.mark.parametrize(
    ("field", "value", "message"),
    [
        ("schema", "unsupported", "Unsupported input-conditions schema"),
        ("language_confidence", "uncertain", "language_confidence"),
        ("domain_confidence", "uncertain", "domain_confidence"),
        ("domain_genre", "invented", "domain_genre"),
        ("word_count", True, "word_count"),
        ("word_count", -1, "word_count"),
        ("word_count", 1.0, "word_count"),
        ("char_count", False, "char_count"),
        ("char_count", -1, "char_count"),
        ("char_count", 1.0, "char_count"),
    ],
)
def test_input_condition_reader_rejects_invalid_core_fields(field, value, message):
    payload = conditions.extract_conditions("The field note records three observations.").to_dict()
    payload[field] = value
    with pytest.raises(ValueError, match=message):
        conditions.conditions_from_dict(payload)


@pytest.mark.parametrize("declared", [{1: "language"}, {"extra": "fiction", None: "x"}])
def test_declaration_names_reject_nonstring_keys_with_documented_error(declared):
    with pytest.raises(ValueError, match="condition field"):
        conditions.normalize_declared_conditions(declared)
