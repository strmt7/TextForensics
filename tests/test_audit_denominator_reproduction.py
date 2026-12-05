"""Exercise the native side without installing or importing a competitor."""

import importlib
from pathlib import Path


def test_synthetic_audit_denominators_keep_abstentions_and_failures_distinct(tmp_path, monkeypatch):
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[1] / "scripts"))
    study = importlib.import_module("reproduce_audit_denominators")
    rows = study.fixture_rows()
    assert len(rows) == 1000
    assert sum(row["score"] is not None for row in rows) == 50
    reports = study.native_assessments(tmp_path, rows)
    abstain, failed = reports["abstain"], reports["failed"]
    assert abstain["assessment_outcome"] == "criteria_not_met"
    assert failed["assessment_outcome"] == "incomplete"
    for label, correct in (("human", "human_like"), ("ai", "ai_like")):
        assert abstain["counts"][label][correct] == failed["counts"][label][correct] == 25
        assert abstain["counts"][label]["abstain"] == failed["counts"][label]["failed"] == 475
        assert failed["counts"][label]["abstain"] == abstain["counts"][label]["failed"] == 0
        for report in (abstain, failed):
            assert report["decision_coverage"][label]["denominator"] == 500
            assert report["decision_coverage"][label]["value"] == 0.05
    assert abstain["checks"]["ai_recall"] == {
        "numerator": 25,
        "denominator": 500,
        "value": 0.05,
        "passed": False,
    }
    assert all(check["value"] is None for check in failed["checks"].values())
