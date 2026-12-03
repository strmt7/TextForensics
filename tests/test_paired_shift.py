"""Check the paired score diagnostic against independent ECDF calculations."""

from itertools import product
from random import Random

import pytest

from textforensics.paired_shift import paired_ks_test


def test_grouping_controls_which_scores_swap_together():
    pairs = [(0, 1)] * 3
    separate = paired_ks_test(pairs, ["a", "b", "c"], assignment_budget=8)
    grouped = paired_ks_test(pairs, ["a", "a", "a"], assignment_budget=8)

    assert separate.distance == grouped.distance == 1.0
    assert (separate.assignments, separate.exceedances, separate.p_value) == (8, 2, 0.25)
    assert (grouped.assignments, grouped.exceedances, grouped.p_value) == (2, 2, 1.0)
    assert separate.exact and grouped.exact


def test_invariant_groups_include_balanced_swaps_and_identical_scores():
    result = paired_ks_test([(0, 1), (1, 0), (2, 3), (7, 7)], ["a", "a", "b", "c"])

    assert (result.pairs, result.groups, result.active_groups) == (4, 3, 1)
    assert (result.distance, result.assignments, result.exceedances) == (0.25, 2, 2)

    unchanged = paired_ks_test([(1, 1), (2, 2)], ["a", "b"])
    assert (unchanged.active_groups, unchanged.distance, unchanged.p_value) == (0, 0.0, 1.0)
    assert unchanged.exact


def _reference_gap(pairs, groups, assignment, thresholds):
    oriented = [
        (current, reference) if assignment[group] else (reference, current)
        for (reference, current), group in zip(pairs, groups, strict=True)
    ]
    return max(
        abs(
            sum(reference <= score for reference, _ in oriented)
            - sum(current <= score for _, current in oriented)
        )
        for score in thresholds
    )


def test_exact_assignments_match_independent_ecdf_reference():
    rng = Random(27)
    for _ in range(100):
        pairs = [(rng.randrange(5), rng.randrange(5)) for _ in range(rng.randrange(1, 9))]
        groups = [rng.choice(("a", "b", "c", "d", "e")) for _ in pairs]
        distinct = sorted(set(groups))
        thresholds = sorted({score for pair in pairs for score in pair})
        observed = _reference_gap(pairs, groups, dict.fromkeys(distinct, False), thresholds)
        reference = [
            _reference_gap(pairs, groups, dict(zip(distinct, assignment, strict=True)), thresholds)
            for assignment in product((False, True), repeat=len(distinct))
        ]
        result = paired_ks_test(pairs, groups, assignment_budget=32)
        assert result.exact
        assert result.distance == observed / len(pairs)
        assert result.p_value == sum(gap >= observed for gap in reference) / len(reference)


def test_sampled_assignments_use_seeded_add_one_tail_and_ignore_row_order():
    pairs = [(0, 1)] * 8
    groups = [str(index) for index in range(8)]
    result = paired_ks_test(pairs, groups, assignment_budget=31, seed=24)
    rng = Random(24)
    expected = 0
    for _ in range(31):
        assignment = [rng.choice((1, -1)) for _ in groups]
        expected += abs(sum(assignment)) == len(groups)

    assert not result.exact and result.seed == 24
    assert (result.assignments, result.exceedances, result.p_value) == (
        31,
        expected,
        (expected + 1) / 32,
    )
    assert result == paired_ks_test(pairs[::-1], groups[::-1], assignment_budget=31, seed=24)


@pytest.mark.parametrize(
    ("pairs", "groups"),
    [
        ([], []),
        ([(0, 1)], []),
        ([(0, 1)], "a"),
        ([(0, 1)], [" "]),
        ([(0, 1)], [None]),
        ([(0, float("nan"))], ["a"]),
        ([(float("inf"), 1)], ["a"]),
        ([(True, 1)], ["a"]),
        ([(0,)], ["a"]),
    ],
)
def test_invalid_paired_inputs_fail_before_randomization(pairs, groups):
    with pytest.raises(ValueError):
        paired_ks_test(pairs, groups)


@pytest.mark.parametrize(
    "options", [{"assignment_budget": 0}, {"assignment_budget": True}, {"seed": 0.5}]
)
def test_randomization_controls_require_integers(options):
    with pytest.raises(ValueError):
        paired_ks_test([(0, 1)], ["a"], **options)
