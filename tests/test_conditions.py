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
