"""Fixed external-model research identity and document-local score contracts."""

from pathlib import Path

import pytest


@pytest.fixture
def pretrained(monkeypatch):
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[1] / "scripts"))
    import research_detection_pretrained

    return research_detection_pretrained


def test_pretrained_comparison_freezes_fresh_groups_and_exact_protocol(pretrained):
    manifest = pretrained.read_json(pretrained.SPEC_DIR / "pretrained-cohort.json")
    assert manifest["protocol_sha256"] == pretrained.file_digest(
        pretrained.SPEC_DIR / "pretrained-protocol.json"
    )
    assert manifest["reserved_source_groups"] == 3755
    assert manifest["partitions"]["calibration"]["source_groups"] == 280
    assert manifest["partitions"]["evaluation"]["source_groups"] == 320
    assert len(manifest["disjointness"]) == 11
    assert all(
        value == {"status": "verified", "sample_overlap_count": 0, "group_overlap_count": 0}
        for value in manifest["disjointness"].values()
    )


def test_pretrained_margin_is_a_document_local_raw_logit_difference(pretrained):
    np = pytest.importorskip("numpy")

    class Encoding:
        def __init__(self, text):
            self.ids = [ord(value) for value in text]

    class Tokenizer:
        def encode(self, text, *, add_special_tokens):
            assert not add_special_tokens
            return Encoding(text)

    class Session:
        def run(self, outputs, feed):
            assert outputs == ["logits"]
            # Deliberately batch-sensitive dummy logits.
            value = float(feed["input_ids"].sum())
            return [np.asarray([[0, value]] * len(feed["input_ids"]))]

    classifier = object.__new__(pretrained.PinnedPretrainedClassifier)
    classifier.np, classifier.tokenizer, classifier.session = np, Tokenizer(), Session()
    classifier.specification = {"window_content_tokens": 3, "max_document_windows": 3}
    classifier.cls, classifier.sep, classifier.pad = 1, 2, 0
    one, stats = classifier.score_texts(["abc"])
    two, _ = classifier.score_texts(["abc", "defghi"])
    assert one == two[:1]
    assert one == [297.0]
    assert stats["covered_content_tokens"] == 3


def test_semantic_research_alternative_does_not_double_weight_hapax(pretrained):
    from types import SimpleNamespace

    segments = [
        SimpleNamespace(type_token_ratio=0.5, entropy=4.0, hapax_ratio=value, word_count=100)
        for value in (0.1, 0.3, 0.5)
    ]
    # The three constant components score one; the variable hapax component scores zero.
    assert pretrained.unique_consistency_score(segments) == 0.75
    with pytest.raises(ValueError, match="three segments"):
        pretrained.unique_consistency_score(segments[:2])
    assert pretrained.semantic_margins([{"text": "Too short."}]) == {
        "semantic_existing": [None],
        "semantic_unique_components": [None],
    }
