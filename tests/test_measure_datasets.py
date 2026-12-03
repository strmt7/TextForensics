"""Tests for scripts/measure_datasets.py metric helpers and sample plan.

No network is used here: only the pure functions (AUROC, TPR@FPR, score
summary) and the static sample plan are tested. Live fetching is
covered by the script's own runs, whose artifacts are the evidence.
"""

import importlib.util
import json
import sys
from pathlib import Path

import pytest

SCRIPTS_DIR = Path(__file__).parent.parent / "scripts"


def _load_measure_module():
    spec = importlib.util.spec_from_file_location(
        "measure_datasets", SCRIPTS_DIR / "measure_datasets.py"
    )
    module = importlib.util.module_from_spec(spec)
    sys.modules["measure_datasets"] = module
    spec.loader.exec_module(module)
    return module


@pytest.fixture(scope="module")
def measure():
    return _load_measure_module()


@pytest.mark.parametrize(
    ("script", "loader"),
    [
        ("qualify_w8_raid_mage", "_load_cache_rows"),
        ("reproduce_registry_baseline", "load_cache_jsonl"),
        ("reproduce_w8a_mage", "_load_cache_jsonl"),
        ("reproduce_w8a_raid", "_load_cache_jsonl"),
        ("reproduce_w8a_raid_mage", "_load_cache_jsonl"),
        ("reproduce_w8b_beemo", "_load_cache_jsonl"),
        ("reproduce_w8b_detectrl_x", "_load_cache_jsonl"),
        ("reproduce_w8c_ghostwriter", "load_cache_jsonl"),
        ("reproduce_w8c_opai", "load_cache_jsonl"),
    ],
)
def test_reproduction_preserves_unicode_in_cached_rows(tmp_path, monkeypatch, script, loader):
    monkeypatch.syspath_prepend(str(SCRIPTS_DIR))
    read = getattr(importlib.import_module(script), loader)
    rows = [
        {"text": "First\u0085second\u2028third\u2029fourth."},
        {"text": "Last row without a file terminator."},
    ]
    path = tmp_path / "cache.jsonl"
    original = "\r\n\r\n".join(json.dumps(row, ensure_ascii=False) for row in rows).encode("utf-8")
    path.write_bytes(original)

    assert read(path) == rows
    assert path.read_bytes() == original


def test_auroc_perfect_and_inverted(measure):
    assert measure.auroc([0, 0, 1, 1], [0.1, 0.2, 0.8, 0.9]) == 1.0
    assert measure.auroc([0, 0, 1, 1], [0.8, 0.9, 0.1, 0.2]) == 0.0


def test_auroc_ties_count_half(measure):
    assert measure.auroc([0, 1], [0.5, 0.5]) == 0.5
    # One win, one tie out of four pairs.
    assert measure.auroc([0, 0, 1, 1], [0.1, 0.5, 0.5, 0.9]) == 0.875


def test_auroc_needs_both_classes(measure):
    with pytest.raises(ValueError):
        measure.auroc([1, 1], [0.5, 0.6])


def _pairwise_auroc(labels, scores):
    """Reference pairwise AUROC (the pre-rank implementation)."""
    pos = [s for lab, s in zip(labels, scores, strict=True) if lab == 1]
    neg = [s for lab, s in zip(labels, scores, strict=True) if lab == 0]
    wins = 0.0
    for p in pos:
        for n in neg:
            if p > n:
                wins += 1.0
            elif p == n:
                wins += 0.5
    return wins / (len(pos) * len(neg))


def test_auroc_rank_matches_pairwise_on_tied_data(measure):
    """The rank-based AUROC must equal the pairwise count exactly.

    Heavy ties (scores rounded to 1 decimal, so most values tie) plus
    edge cases: all scores equal (0.5), perfect separation (1.0),
    and a 5000-item segment-scale sample.
    """
    import random

    rng = random.Random(20261107)
    for _trial in range(20):
        n = rng.randint(4, 60)
        labels = [rng.randint(0, 1) for _ in range(n)]
        if len(set(labels)) < 2:
            labels[0] = 0
            labels[1] = 1
        scores = [round(rng.random(), 1) for _ in range(n)]
        assert measure.auroc(labels, scores) == pytest.approx(
            _pairwise_auroc(labels, scores), abs=1e-12
        )
    assert measure.auroc([0, 1, 0, 1], [0.5, 0.5, 0.5, 0.5]) == 0.5
    labels = [rng.randint(0, 1) for _ in range(5000)]
    scores = [round(rng.random(), 2) for _ in range(5000)]
    assert measure.auroc(labels, scores) == pytest.approx(
        _pairwise_auroc(labels, scores), abs=1e-12
    )


def test_tpr_at_fpr_perfect_separation(measure):
    labels = [0, 0, 1, 1]
    scores = [0.1, 0.2, 0.8, 0.9]
    assert measure.tpr_at_fpr(labels, scores, 0.01) == 1.0
    assert measure.tpr_at_fpr(labels, scores, 0.05) == 1.0


def test_tpr_at_fpr_unattainable_target_is_zero(measure):
    # The top score belongs to a human row, so no threshold keeps
    # FPR <= 1% with any true positive.
    labels = [0, 0, 0, 1, 1]
    scores = [0.9, 0.2, 0.1, 0.8, 0.3]
    assert measure.tpr_at_fpr(labels, scores, 0.01) == 0.0
    assert measure.tpr_at_fpr(labels, scores, 0.05) == 0.0
    # At FPR <= 50% the threshold 0.3 catches both machine rows.
    assert measure.tpr_at_fpr(labels, scores, 0.5) == 1.0


def test_tpr_at_fpr_needs_both_classes(measure):
    with pytest.raises(ValueError):
        measure.tpr_at_fpr([0, 0], [0.1, 0.2], 0.05)


def test_score_summary(measure):
    summary = measure._score_summary([0.1, 0.2, 0.3])
    assert summary == {"n": 3, "mean": 0.2, "median": 0.2, "min": 0.1, "max": 0.3}
    # A one-sided sample must not crash the measurement: it is recorded
    # with n=0 and null statistics (RAID first-200 was all-human).
    assert measure._score_summary([]) == {
        "n": 0,
        "mean": None,
        "median": None,
        "min": None,
        "max": None,
    }


def test_sample_plan_covers_verified_datasets_only(measure):
    plan = measure.SAMPLE_PLAN
    assert sorted(plan) == ["beemo", "detectrl_x", "ghostwriter", "mage", "opai_bench", "raid"]
    # MixSet is absent by design (licence unresolved).
    assert "mixset" not in plan
    # Split totals are the verified datasets-server /size figures.
    assert plan["raid"]["total"] == 2_270_000
    assert plan["mage"]["total"] == 319_071
    assert plan["beemo"]["total"] == 2_187
    assert plan["opai_bench"]["total"] == 196_029
    # GhostWriter counts verified 2026-11-07 (total 474,904).
    assert plan["ghostwriter"]["total"] == 332_224
    assert plan["ghostwriter"]["disjoint"]["total"] == 47_548
    assert plan["ghostwriter"]["n"] == 500
    assert plan["ghostwriter"]["disjoint"]["n"] == 50
    # DetectRL-X counts are the README "Open vs. Heldout" table
    # (124,800 per file: 76,800 train + 48,000 test), verified from
    # the downloaded file before sampling.
    assert plan["detectrl_x"]["total"] == 76_800
    assert plan["detectrl_x"]["disjoint"]["total"] == 48_000
    assert plan["detectrl_x"]["n"] == 400
    assert plan["detectrl_x"]["disjoint"]["n"] == 50
    # U1 grown sample sizes (plan change, 2026-11-06): RAID 3000 strided
    # for ~100 humans, MAGE 400, OpAI-Bench 500; Beemo unchanged.
    assert plan["raid"]["n"] == 3000
    assert plan["mage"]["n"] == 400
    assert plan["beemo"]["n"] == 100
    assert plan["opai_bench"]["n"] == 500
    for entry in plan.values():
        assert entry["method"] in ("first", "strided")
        assert entry["n"] > 0
