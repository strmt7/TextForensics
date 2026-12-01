from unittest.mock import Mock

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
