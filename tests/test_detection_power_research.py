"""CPU research contracts without required model downloads or ML dependencies."""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path

import pytest


@pytest.fixture
def research(monkeypatch):
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[1] / "scripts"))
    import detection_power_models as models
    import detection_power_protocol as protocol
    import prepare_detection_power as prepare
    import research_detection_power as run

    return protocol, models, prepare, run


def test_frozen_protocol_and_cohort_identities(research):
    protocol, _, _, _ = research
    manifest = protocol.read_json(protocol.SPEC_DIR / "cohorts.json")
    assert manifest["protocol_sha256"] == protocol.file_digest(protocol.SPEC_DIR / "protocol.json")
    assert manifest["shard_identity_sha256"] == protocol.file_digest(
        protocol.SPEC_DIR / "opai-shards.json"
    )
    assert manifest["reserved_source_groups"] == 755
    assert set(manifest["partitions"]) == set(protocol.PARTITIONS)
    assert [manifest["partitions"][name]["source_groups"] for name in protocol.PARTITIONS] == [
        600,
        400,
        800,
        1200,
    ]
    assert len(manifest["pairwise_disjointness"]) == 6
    assert all(
        value == {"status": "verified", "sample_overlap_count": 0, "group_overlap_count": 0}
        for value in manifest["pairwise_disjointness"].values()
    )


def _allocation_fixture(protocol):
    specification = {
        "domains": ["news"],
        "selection_seed": "fixture:",
        "unseen_generator": "new",
        "fit_sources_per_domain": 1,
        "fusion_sources_per_domain": 1,
        "calibration_sources_per_domain": 1,
        "evaluation_sources_per_domain": 2,
    }
    development = [
        protocol.Trajectory(f"dev{i}", "news", generator, f"dev/{generator}", i * 9)
        for i in range(4)
        for generator in ("a", "b")
    ]
    evaluation = [protocol.Trajectory(f"test{i}", "news", "a", "test/a", i * 9) for i in range(4)]
    evaluation.append(protocol.Trajectory("test2", "news", "new", "test/new", 0))
    return specification, development, evaluation


def test_source_allocation_is_disjoint_and_unseen_generator_is_reserved(research):
    protocol, _, _, _ = research
    spec, dev, test = _allocation_fixture(protocol)
    reserved = {"dev0", "test0"}
    first = protocol.allocate_sources(dev, test, reserved, spec)
    second = protocol.allocate_sources(reversed(dev), reversed(test), reserved, spec)
    assert first == second
    groups = [item.source for items in first.values() for item in items]
    assert len(groups) == len(set(groups)) == 5
    assert not reserved.intersection(groups)
    assert first["evaluation"][0].source == "test2"
    assert first["evaluation"][0].generator == "new"
    assert all(item.generator != "new" for name in protocol.PARTITIONS[:-1] for item in first[name])


def test_allocation_refuses_overlap_or_insufficient_cohorts(research):
    protocol, _, _, _ = research
    spec, dev, test = _allocation_fixture(protocol)
    with pytest.raises(ValueError, match="overlap"):
        protocol.allocate_sources(dev, [*test, replace(dev[0], shard="test/a")], set(), spec)
    with pytest.raises(ValueError, match="Insufficient"):
        protocol.allocate_sources(dev[:2], test, set(), spec)
    with pytest.raises(ValueError, match="more than one domain|Unexpected domain"):
        protocol.allocate_sources([*dev, replace(dev[0], domain="essays")], test, set(), spec)


@pytest.mark.parametrize(
    ("count", "expected"),
    [(0, None), (98, None), (99, 98.0), (199, 197.0), (200, 198.0)],
)
def test_conformal_rank_requires_real_calibration_denominator(research, count, expected):
    protocol, _, _, _ = research
    assert protocol.conformal_upper_cutoff(list(range(count)), 0.01) == expected


@pytest.mark.parametrize("scores", [[True], ["0.5"], [float("nan")], [float("inf")], [10**400]])
def test_conformal_cutoff_rejects_invalid_observations(research, scores):
    protocol, _, _, _ = research
    with pytest.raises(ValueError, match="finite"):
        protocol.conformal_upper_cutoff(scores, 0.01)


def test_dual_bound_ties_abstentions_and_attempts(research):
    protocol, _, _, _ = research
    separated = protocol.DecisionRule(ai_above=2, human_below=-2, n_human=100, n_ai=100)
    assert [separated.verdict(v) for v in (-3, -2, 0, 2, 3)] == [
        "human_like",
        "abstain",
        "abstain",
        "abstain",
        "ai_like",
    ]
    overlap = protocol.DecisionRule(ai_above=-2, human_below=2, n_human=100, n_ai=100)
    assert overlap.verdict(0) == "abstain"
    counts = protocol.verdict_counts(
        ["human"] * 4 + ["ai"] * 3,
        ["human_like", "ai_like", "abstain", "failed", "ai_like", "human_like", "abstain"],
    )
    assert counts["human"]["attempted"] == 4
    assert counts["human"]["ai_like_rate"] == 0.25
    assert counts["human"]["decision_coverage"] == 0.5
    assert counts["human"]["failed"] == 1
    assert counts["ai"]["attempted"] == 3


def test_conditioned_rule_does_not_borrow_missing_calibration(research):
    protocol, _, _, run = research
    spec = protocol.read_json(protocol.SPEC_DIR / "protocol.json")
    row = {"domain": "news", "word_count": 120}
    rule = protocol.DecisionRule(0, -1, 100, 100)
    unsupported = protocol.DecisionRule(None, -1, 20, 20)
    assert run.apply_rule([row], [2.0], {"news": rule}, "domain", spec) == ["ai_like"]
    assert run.apply_rule([row], [2.0], {"news": unsupported}, "domain", spec) == ["abstain"]
    assert run.apply_rule([row], [2.0], {"other": rule}, "domain", spec) == ["abstain"]
    assert run.length_band(199, [200, 500]) == "under_200"
    assert run.length_band(200, [200, 500]) == "200_to_499"
    assert run.length_band(500, [200, 500]) == "500_plus"


@pytest.mark.parametrize(
    ("count", "capacity", "limit", "starts", "covered"),
    [
        (5, 10, 3, (0,), 5),
        (15, 10, 3, (0, 5), 15),
        (20, 10, 3, (0, 10), 20),
        (100, 10, 3, (0, 45, 90), 30),
    ],
)
def test_document_window_selection_covers_both_ends_and_counts_union(
    research, count, capacity, limit, starts, covered
):
    _, models, _, _ = research
    assert models.window_starts(count, capacity, limit) == starts
    assert models.covered_token_count(count, capacity, starts) == covered


def test_local_shards_require_exact_identity(research, tmp_path):
    protocol, _, prepare, _ = research
    (tmp_path / "dev").mkdir()
    (tmp_path / "test").mkdir()
    path = tmp_path / "dev" / "fixture.parquet"
    path.write_bytes(b"fixture")
    identity = {
        "files": {"dev/fixture.parquet": {"sha256": protocol.file_digest(path), "size_bytes": 7}}
    }
    prepare.verify_shards(tmp_path, identity)
    path.write_bytes(b"changed")
    with pytest.raises(ValueError, match="pinned identity"):
        prepare.verify_shards(tmp_path, identity)


def test_numeric_probe_replay_and_document_local_batching(research):
    np = pytest.importorskip("numpy")
    _, models, _, _ = research
    weights = {"mean": [1, 2], "scale": [2, 1], "coefficients": [4, -2], "intercept": 1}
    assert models.replay_dense_margins(weights, [[3, 1]]).tolist() == [7]
    with pytest.raises(ValueError, match="matrix"):
        models.replay_dense_margins(weights, [[1, 2, 3]])
    with pytest.raises(ValueError, match="weights"):
        models.replay_dense_margins({**weights, "scale": [0, 1]}, [[3, 1]])

    class Tokens:
        def __init__(self, text):
            self.ids = [ord(character) for character in text]

    class Tokenizer:
        def encode(self, text, *, add_special_tokens):
            assert not add_special_tokens
            return Tokens(text)

    # Deliberately simulate a batch-sensitive model. Document-local
    # batching must isolate the first document from another document.
    encoder = object.__new__(models.FrozenEncoder)
    encoder.np = np
    encoder.tokenizer = Tokenizer()
    encoder.capacity, encoder.max_windows, encoder.batch_windows = 3, 3, 3

    def infer(windows):
        result = np.zeros((len(windows), 384), dtype=np.float64)
        result[:, 0] = sum(sum(window) for window in windows)
        result[:, 1] = 1
        return result

    encoder._infer = infer
    first = encoder.embed(["abc"])
    second = encoder.embed(["abc", "xyzxyz"])
    assert np.array_equal(first.vectors[0], second.vectors[0])
    assert second.windows == 3
    assert second.tokens == [3, 6]
    assert second.covered_tokens == [3, 6]


def test_reporting_conversion_failure_does_not_create_partial_json(research, tmp_path):
    protocol, _, _, _ = research
    path = tmp_path / "output.json"
    with pytest.raises(TypeError):
        protocol.write_json(path, {"unsupported": object()})
    assert not path.exists()


def test_reporting_replay_cannot_change_fitted_parameters(research):
    _, _, _, run = research
    previous = {"implementation_files": {"script.py": "old"}, "weights": [1, 2], "rule": 0.5}
    changed_code = {**previous, "implementation_files": {"script.py": "new"}}
    assert not run.verify_frozen_replay(previous, previous, reporting_replay=False)
    with pytest.raises(ValueError, match="parameters differ"):
        run.verify_frozen_replay(previous, changed_code, reporting_replay=False)
    assert run.verify_frozen_replay(previous, changed_code, reporting_replay=True)
    with pytest.raises(ValueError, match="parameters differ"):
        run.verify_frozen_replay(previous, {**changed_code, "rule": 0.6}, reporting_replay=True)
