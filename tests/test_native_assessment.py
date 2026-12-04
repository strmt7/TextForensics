"""CPU operating-point checks on independently grouped native outcomes."""

import hashlib
import json
import math
import subprocess
import sys
from decimal import Decimal, localcontext

import pytest

from tests.test_native_verdict_benchmark import CategoricalFixture
from textforensics import native_assessment
from textforensics.benchmark import benchmark_native_jsonl
from textforensics.native_assessment import (
    _binomial_lower_tail,
    _binomial_upper_tail,
    assess_native_operating_point,
    verify_native_operating_point,
)
from textforensics.schema import validate

ASSESSMENT_TYPE = "native-operating-point-assessment"


def _holdout(tmp_path, count=3, *, human="human_like", ai="ai_like", change=None):
    development = tmp_path / "development.jsonl"
    evaluation = tmp_path / "evaluation.jsonl"
    development.write_text('{"text":"Unlabelled development source."}\n', encoding="utf-8")
    rows = [
        {"source_document_id": str(i), "label": label, "text": f"{outcome} {label} {i}"}
        for i in range(count)
        for label, outcome in (("human", human), ("ai", ai))
    ]
    if change:
        change(rows)
    evaluation.write_text("".join(json.dumps(row) + "\n" for row in rows), encoding="utf-8")
    return development, evaluation


def _measure(paths, detector=None):
    return benchmark_native_jsonl(
        paths[1], detector=detector, development_path=paths[0], pair_by="source_document_id"
    )


def _assess(benchmark, paths, **options):
    return assess_native_operating_point(
        benchmark,
        paths,
        **{
            "human_fpr_ceiling": 0.01,
            "minimum_ai_recall": 0.5,
            "minimum_decision_coverage": 0.8,
            **options,
        },
    )


def test_binomial_tail_matches_direct_sums_on_both_sides_of_the_mode():
    for total in (1, 7, 40):
        for rate in (0, 0.01, 0.25, 0.5, 0.8, 0.99, 1):
            for events in range(total + 1):
                reference = math.fsum(
                    math.comb(total, i) * rate**i * (1 - rate) ** (total - i)
                    for i in range(events + 1)
                )
                assert _binomial_lower_tail(events, total, rate) == pytest.approx(
                    reference, rel=1e-12, abs=1e-14
                )


def test_binomial_upper_tail_preserves_small_probabilities():
    assert _binomial_upper_tail(0, 7, 0) == 1.0
    assert _binomial_upper_tail(1, 7, 0) == 0.0
    assert _binomial_upper_tail(7, 7, 1) == 1.0
    with localcontext(prec=100):
        for total in (1, 7, 40):
            for rate in (1e-20, 1e-16, 0.01, 0.3, 0.5, 0.99):
                probability = Decimal.from_float(rate)
                failure = 1 - probability
                for events in range(total + 1):
                    reference = float(
                        sum(
                            math.comb(total, i) * probability**i * failure ** (total - i)
                            for i in range(events, total + 1)
                        )
                    )
                    assert _binomial_upper_tail(events, total, rate) == pytest.approx(
                        reference, rel=1e-12, abs=math.ulp(reference)
                    )


def test_predeclared_family_budget_changes_the_false_positive_check(tmp_path):
    paths = _holdout(tmp_path, 512)
    paired = _measure(paths, CategoricalFixture())
    single = _assess(paired, paths)
    assert single["outcome"] == "passed"
    assert single["pair_count"] == 512
    assert single["native_observations"] == "not_checked"
    assert single["per_check_alpha"] == 0.05 / 4
    assert single["checks"]["human_false_positive_rate"]["p_value"] == pytest.approx(0.99**512)
    multiple = _assess(paired, paths, family_slices=4)
    assert multiple["outcome"] == "criteria_not_met"
    assert multiple["per_check_alpha"] == 0.05 / 16
    assert not multiple["checks"]["human_false_positive_rate"]["passed"]
    assert multiple["checks"]["ai_recall"]["passed"]
    assert validate(single, ASSESSMENT_TYPE) == []
    assert validate(multiple, ASSESSMENT_TYPE) == []


def test_tiny_positive_floors_do_not_round_the_null_probability_to_zero(tmp_path):
    paths = _holdout(tmp_path)
    assessed = _assess(
        _measure(paths, CategoricalFixture()),
        paths,
        human_fpr_ceiling=1,
        minimum_ai_recall=1e-20,
        minimum_decision_coverage=1e-20,
        alpha=1e-62,
    )

    assert assessed["outcome"] == "criteria_not_met"
    for name in ("ai_recall", "human_decision_coverage", "ai_decision_coverage"):
        check = assessed["checks"][name]
        assert check["p_value"] == pytest.approx(1e-60, rel=1e-12, abs=0)
        assert check["passed"] is False


@pytest.mark.parametrize(
    "human, expected", [("abstain", "criteria_not_met"), ("failed", "incomplete")]
)
def test_empty_decisions_and_failed_observations_remain_distinct(tmp_path, human, expected):
    paths = _holdout(tmp_path, human=human)
    assessed = _assess(_measure(paths, CategoricalFixture()), paths)
    assert assessed["outcome"] == expected
    coverage = assessed["checks"]["human_decision_coverage"]
    assert coverage["denominator"] == 3
    assert coverage["value"] == (None if human == "failed" else 0)
    assert coverage["passed"] is (None if human == "failed" else False)
    assert validate(assessed, ASSESSMENT_TYPE) == []


@pytest.mark.parametrize(
    ("path", "value", "message"),
    [
        (("benchmark_sha256",), "c" * 63, "benchmark_sha256:"),
        (("pair_by",), "missing_group", "pair_by:"),
        (("family_slices",), 10**400, "too small to represent"),
        (("per_check_alpha",), 0.04, "per_check_alpha:"),
        (("counts", "human", "abstain"), 1, "counts.human:"),
        (("checks", "ai_recall", "denominator"), 4, "checks.ai_recall:"),
        (("checks", "ai_recall", "target_type"), "ceiling", "checks.ai_recall.target_type:"),
        (("checks", "ai_recall", "value"), 0.0, "checks.ai_recall.value:"),
        (("checks", "ai_recall", "p_value"), None, "checks.ai_recall.p_value:"),
        (("checks", "ai_recall", "p_value"), float("nan"), "non-finite"),
        (("checks", "ai_recall", "passed"), True, "checks.ai_recall.passed:"),
        (("checks", "ai_decision_coverage", "target"), 0.9, "checks.ai_decision_coverage.target:"),
        (("outcome",), "passed", "outcome:"),
    ],
)
def test_schema_reports_inconsistent_saved_assessments(tmp_path, path, value, message):
    paths = _holdout(tmp_path)
    assessment = _assess(_measure(paths, CategoricalFixture()), paths)
    field = assessment
    for parent in path[:-1]:
        field = field[parent]
    field[path[-1]] = value
    assert any(message.lower() in error.lower() for error in validate(assessment, ASSESSMENT_TYPE))


def test_cli_validates_a_saved_assessment_without_its_source_files(tmp_path):
    paths = _holdout(tmp_path)
    assessment = _assess(_measure(paths, CategoricalFixture()), paths)
    saved = tmp_path / "assessment.json"
    saved.write_text(json.dumps(assessment), encoding="utf-8")
    for path in paths:
        path.unlink()
    args = [
        sys.executable,
        "-m",
        "textforensics.cli",
        "schema",
        "validate",
        "--type",
        ASSESSMENT_TYPE,
        str(saved),
    ]
    verified = subprocess.run(args, capture_output=True, check=False)
    assert verified.returncode == 0, verified.stderr.decode()
    assert json.loads(verified.stdout) == {"valid": True, "errors": []}

    assessment["outcome"] = "incomplete"
    saved.write_text(json.dumps(assessment), encoding="utf-8")
    changed = subprocess.run(args, capture_output=True, check=False)
    assert changed.returncode == 2, changed.stderr.decode()
    assert json.loads(changed.stdout) == {
        "valid": False,
        "errors": ["outcome: overall outcome disagrees with the recorded checks."],
    }


def test_assessment_counts_are_independent_of_the_benchmark(tmp_path):
    paths = _holdout(tmp_path)
    benchmark = _measure(paths, CategoricalFixture())
    original = _assess(benchmark, paths)
    assessment = _assess(benchmark, paths)

    assessment["counts"]["human"]["ai_like"] = 3
    assert benchmark["benchmark"]["counts"]["human"]["ai_like"] == 0

    benchmark["benchmark"]["counts"]["ai"]["ai_like"] = 0
    assert original["counts"]["ai"]["ai_like"] == 3
    assert original["checks"]["ai_recall"]["numerator"] == 3


def test_assessment_replay_uses_saved_policy_and_reports_changed_fields(tmp_path):
    paths = _holdout(tmp_path)
    benchmark = _measure(paths, CategoricalFixture())
    assessment = _assess(benchmark, paths, alpha=0.03, family_slices=7)

    assert assessment["outcome"] == "criteria_not_met"
    assert verify_native_operating_point(assessment, benchmark, paths) == []

    assessment["counts"]["human"]["ai_like"] = False
    assessment["checks"]["ai_decision_coverage"]["target"] = 0.6
    assessment["checks"]["human_false_positive_rate"]["p_value"] = 0.0
    assessment.pop("outcome")
    assessment["extra"] = None
    assert verify_native_operating_point(assessment, benchmark, paths) == [
        "checks",
        "counts",
        "extra",
        "outcome",
    ]


def test_assessment_replay_rejects_invalid_saved_observation_check(tmp_path):
    paths = _holdout(tmp_path)
    benchmark = _measure(paths, CategoricalFixture())
    assessment = _assess(benchmark, paths)
    assessment["native_observations"] = "unavailable"
    with pytest.raises(ValueError, match="observation check is invalid"):
        verify_native_operating_point(assessment, benchmark, paths)


def test_assessment_replay_checks_benchmark_identity_before_reading_the_split(tmp_path):
    paths = _holdout(tmp_path)
    benchmark = _measure(paths, CategoricalFixture())
    assessment = _assess(benchmark, paths)
    benchmark["pair_count"] += 1
    assert verify_native_operating_point(
        assessment, benchmark, (tmp_path / "missing-dev", tmp_path / "missing-eval")
    ) == ["benchmark_sha256"]


@pytest.mark.parametrize("link", ["declared id", "normalized text"])
def test_pair_ids_get_no_independent_credit_for_a_shared_source_link(tmp_path, link):
    def related(rows):
        if link == "declared id":
            rows[0]["document_id"] = rows[2]["document_id"] = "shared original"
        else:
            rows[2]["text"] = rows[0]["text"].upper().replace(" ", "  ")

    paths = _holdout(tmp_path, change=related)
    paired = _measure(paths, CategoricalFixture())
    with pytest.raises(ValueError, match="shares a declared source or normalized text"):
        _assess(paired, paths)


def test_cli_reproduces_the_builtin_observations_before_assessment(tmp_path):
    paths = _holdout(tmp_path)
    result = tmp_path / "paired.json"
    result.write_text(json.dumps(_measure(paths)), encoding="utf-8")
    args = [
        sys.executable,
        "-m",
        "textforensics.cli",
        "assess-native",
        str(result),
        "--native-split",
        *map(str, paths),
        "--human-fpr-ceiling",
        "0.01",
        "--minimum-ai-recall",
        "0.5",
        "--minimum-decision-coverage",
        "0.8",
        "--rerun-native",
    ]
    run = subprocess.run(args, capture_output=True, check=False)
    assert run.returncode == 2, run.stderr.decode()
    assessment = json.loads(run.stdout)
    assert assessment["native_observations"] == "reproduced"
    assert assessment["outcome"] == "criteria_not_met"

    saved = tmp_path / "assessment.json"
    saved.write_bytes(run.stdout)
    result.write_text(json.dumps(json.loads(result.read_bytes()), indent=2), encoding="utf-8")
    verify_args = [
        sys.executable,
        "-m",
        "textforensics.cli",
        "verify-native-assessment",
        str(saved),
        str(result),
        "--native-split",
        *map(str, paths),
    ]
    verified = subprocess.run(verify_args, capture_output=True, check=False)
    assert verified.returncode == 0, verified.stderr.decode()
    assert json.loads(verified.stdout) == {
        "verified": True,
        "assessment_sha256": hashlib.sha256(run.stdout).hexdigest(),
        "different_fields": [],
    }

    assessment["checks"]["ai_recall"]["denominator"] += 1
    saved.write_text(json.dumps(assessment), encoding="utf-8")
    changed = subprocess.run(verify_args, capture_output=True, check=False)
    assert changed.returncode == 2, changed.stderr.decode()
    assert json.loads(changed.stdout)["different_fields"] == ["checks"]

    original = paths[1].read_bytes()
    paths[1].write_bytes(original + b"\n")
    invalid = subprocess.run(verify_args, capture_output=True, check=False)
    assert invalid.returncode == 3
    assert b"Native benchmark verification failed" in invalid.stderr

    paths[1].write_bytes(original)
    refused = subprocess.run([*args, "-o", str(paths[1])], capture_output=True, check=False)
    assert refused.returncode == 3
    assert b"distinct from its input files" in refused.stderr
    assert paths[1].read_bytes() == original


def test_source_check_refuses_bytes_changed_after_verification(tmp_path, monkeypatch):
    paths = _holdout(tmp_path)
    paired = _measure(paths, CategoricalFixture())
    verify = native_assessment.verify_benchmark

    def check_then_change(*args, **kwargs):
        report = verify(*args, **kwargs)
        paths[1].write_bytes(paths[1].read_bytes() + b"\n")
        return report

    monkeypatch.setattr(native_assessment, "verify_benchmark", check_then_change)
    with pytest.raises(ValueError, match="changed while checking distinct source pairs"):
        _assess(paired, paths)
