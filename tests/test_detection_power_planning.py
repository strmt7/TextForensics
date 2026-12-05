"""Prospective sample-size arithmetic, with no access to scores or source texts."""

from pathlib import Path

import pytest


@pytest.fixture
def planner(monkeypatch):
    pytest.importorskip("scipy")
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[1] / "scripts"))
    import plan_detection_power_qualification

    return plan_detection_power_qualification


@pytest.mark.parametrize(
    ("flags", "slices", "expected"),
    [(0, 4, 574), (1, 4, 793), (2, 4, 982), (0, 12, 684), (1, 12, 915), (3, 12, 1297)],
)
def test_prospective_minimum_is_exact_and_minimal(planner, flags, slices, expected):
    from scipy.stats import beta

    alpha = 0.05 / (4 * slices)
    n = planner.minimum_human_sources(flags, 0.01, alpha)
    assert n == expected
    assert beta.ppf(1 - alpha, flags + 1, n - flags) <= 0.01
    assert beta.ppf(1 - alpha, flags + 1, n - 1 - flags) > 0.01


def test_plan_flags_are_hypothetical_and_require_independent_sources(planner):
    result = planner.qualification_plan(4, 4, 0.05, 0.01, 2)
    assert result["status"] == "prospective_planning_only"
    assert result["minimum_independent_human_observations_per_slice"] == {
        "0": 574,
        "1": 793,
        "2": 982,
    }
    assert any("independent Bernoulli" in item for item in result["limitations"])


@pytest.mark.parametrize(
    ("flags", "ceiling", "alpha", "limit"),
    [
        (True, 0.01, 0.05, 100),
        (-1, 0.01, 0.05, 100),
        (0, 0, 0.05, 100),
        (0, 0.01, float("nan"), 100),
        (0, 0.01, 0.05, 2),
    ],
)
def test_invalid_or_infeasible_plans_fail_closed(planner, flags, ceiling, alpha, limit):
    with pytest.raises(ValueError):
        planner.minimum_human_sources(flags, ceiling, alpha, limit=limit)
