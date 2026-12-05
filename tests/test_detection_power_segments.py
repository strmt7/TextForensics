"""Mixed-origin source eligibility and exact span accounting research contracts."""

from __future__ import annotations

from pathlib import Path

import pytest


@pytest.fixture
def segments(monkeypatch):
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[1] / "scripts"))
    import research_detection_segments

    return research_detection_segments


def test_alignment_requires_exact_source_geometry(segments):
    assert segments.align_sentences("One.\nSecond.", ["One.", "Second."]) == [[0, 4], [5, 12]]
    assert segments.align_sentences("Same. Same.", ["Same.", "Same."]) == [[0, 5], [6, 11]]
    assert segments.align_sentences("One. Missing. Second.", ["One.", "Second."]) is None
    assert segments.align_sentences("One.\nSecond.", ["One.", "second."]) is None
    assert segments.align_sentences("One.\nSecond.", ["One."]) is None


def _sentence(source, index, label, text, *, words=20, offset=None):
    return {
        "source_id": f"{source}:{index}",
        "source_document_id": source,
        "domain": "news",
        "generator": "fixture",
        "label": label,
        "text": text,
        "sentence_index": index,
        "word_count": words,
        "offset": offset,
    }


def _doc(source, sentences):
    return {
        "source_document_id": source,
        "domain": "news",
        "generator": "fixture",
        "sentences": sentences,
        "span_eligible": False,
        "span_unavailable_reason": "sentence_alignment",
        "reference_spans": [],
        "char_count": 100,
    }


def test_pair_selection_excludes_shared_text_and_reports_ineligible_sources(segments):
    docs = {
        name: [
            _doc(
                name,
                [
                    _sentence(name, 0, "human", f"{name} independent human"),
                    _sentence(name, 1, "ai", f"{name} independent machine"),
                    _sentence(name, 2, "human", "shared normalized text"),
                    _sentence(name, 3, "ai", "too short", words=3),
                ],
            )
        ]
        for name in ("fit", "fusion", "calibration", "evaluation")
    }
    docs["evaluation"].append(
        _doc(
            "unpaired",
            [
                _sentence("unpaired", 0, "human", "Unpaired human observation"),
                _sentence("unpaired", 1, "ai", "shared normalized text"),
            ],
        )
    )
    specification = {
        "selection_seed": "fixture:",
        "minimum_sentence_words": 20,
        "localization_sources_per_domain": 2,
    }
    pairs, localization, eligibility = segments.choose_pairs(docs, specification)
    assert all(len(rows) == 2 for rows in pairs.values())
    assert eligibility["paired_eligibility"]["evaluation"]["eligible_source_groups"] == 1
    assert eligibility["paired_eligibility"]["evaluation"]["ineligible_by_domain"] == {"news": 1}
    assert len(localization) == 2
    assert all(row["eligible"] for rows in pairs.values() for row in rows)
    assert all(row["text"] != "shared normalized text" for rows in pairs.values() for row in rows)


def test_localization_counts_attempts_unaligned_documents_and_source_false_flags(segments):
    first = _doc(
        "a",
        [
            {**_sentence("a", 0, "human", "Human", offset=[0, 5]), "eligible": True},
            {**_sentence("a", 1, "ai", "Machine", offset=[6, 13]), "eligible": True},
            {
                **_sentence("a", 2, "human", "Short", words=1, offset=[14, 19]),
                "eligible": False,
                "eligibility_reason": "too_short",
            },
        ],
    )
    first.update(span_eligible=True, reference_spans=[[6, 13]], char_count=19)
    second = _doc(
        "b",
        [
            {**_sentence("b", 0, "human", "Unaligned"), "eligible": True},
        ],
    )
    counts = segments.localize_counts(
        [first, second], {"a:0": "ai_like", "a:1": "ai_like", "b:0": "human_like"}
    )
    assert counts["attempted_documents"] == 2
    assert counts["span_aligned_documents"] == 1
    assert counts["span_unavailable_reasons"] == {"sentence_alignment": 1}
    assert counts["pre_scoring_sentence_abstention_reasons"] == {"too_short": 1}
    assert counts["sentence_attempts"]["human"]["attempted"] == 3
    assert counts["sentence_attempts"]["human"]["abstain"] == 1
    assert counts["documents_with_any_human_false_flag"] == 1
    assert counts["span_totals"]["overlapping_characters"] == 7
    assert counts["span_totals"]["predicted_characters"] == 12
    assert counts["character_recall"] == 1
    with pytest.raises(ValueError, match="every score-eligible"):
        segments.localize_counts([first], {"a:0": "ai_like"})
