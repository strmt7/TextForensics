"""CPU operating-point checks on independently grouped native outcomes."""

import hashlib
import json
import math
import subprocess
import sys
from decimal import Decimal, localcontext

import pytest

from tests.test_native_verdict_benchmark import CategoricalFixture
from tests.test_validation import make_record_dict
from textforensics import benchmark as benchmark_module
from textforensics import native_assessment
from textforensics.benchmark import DatasetFormatError, benchmark_native_jsonl
from textforensics.native_assessment import (
    NATIVE_STUDY_PLAN_SCHEMA,
    _binomial_lower_tail,
    _binomial_upper_tail,
    assess_native_operating_point,
    assess_native_operating_point_from_plan,
    verify_native_evidence_record,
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


def _study_plan(benchmark, *, observations="not_checked"):
    base = benchmark["benchmark"]
    return {
        "schema": NATIVE_STUDY_PLAN_SCHEMA,
        "detector_id": base["detector_id"],
        "detector_version": base["detector_version"],
        "analysis_profile": base["analysis_profile"],
        "pair_by": benchmark["pair_by"],
        "development_sha256": base["disjointness_proof"]["training_hash"],
        "evaluation_sha256": base["dataset_sha256"],
        "native_observations": observations,
        "human_fpr_ceiling": 0.01,
        "minimum_ai_recall": 0.5,
        "minimum_decision_coverage": 0.8,
        "alpha": 0.05,
        "family_slices": 1,
    }


def _draft_native_record(benchmark, assessment):
    pair_count = assessment["pair_count"]
    record = make_record_dict(status="partial")
    record.update(
        schema="textforensics.evidence-record/v2",
        detector_id=assessment["detector_id"],
        detector_version=assessment["detector_version"],
        detector_family=benchmark["benchmark"]["detector_family"],
    )
    record["data"].update(
        file_sha256=assessment["evaluation_sha256"], n_human=pair_count, n_ai=pair_count
    )
    item = record["metrics"][0]
    item.update(
        n_human=pair_count, n_ai=pair_count, auroc=None, tpr_at_fpr_0_01=None, tpr_at_fpr_0_05=None
    )
    for metric, check in (
        ("fpr_native", "human_false_positive_rate"),
        ("tpr_native", "ai_recall"),
    ):
        value = assessment["checks"][check]["value"]
        item[metric].update(value=value, n=pair_count, ci_lower=0, ci_upper=1)
    return record


@pytest.fixture
def native_record_inputs(tmp_path):
    def outcomes(rows):
        rows[0]["text"] = "ai_like human fixture"
        rows[1]["text"] = "abstain AI fixture"

    split = _holdout(tmp_path, change=outcomes)
    benchmark = _measure(split, CategoricalFixture())
    assessment = _assess(benchmark, split)
    return _draft_native_record(benchmark, assessment), assessment, benchmark, split


def test_native_record_matches_reproduced_counts_and_native_precision(native_record_inputs):
    record, assessment, benchmark, split = native_record_inputs
    plan = _study_plan(benchmark)
    item = record["metrics"][0]
    record["metrics"].insert(
        0, {**item, "slice_id": "unrelated", "fpr_native": {**item["fpr_native"], "value": 0.0}}
    )
    assert assessment["outcome"] == "criteria_not_met"
    assert item["fpr_native"]["value"] == 1 / 3
    assert item["tpr_native"]["value"] == 2 / 3
    options = dict(slice_id="synthetic-test", study_plan=plan)
    assert verify_native_evidence_record(record, assessment, benchmark, split, **options) == []
    item["fpr_native"]["value"] = round(1 / 3, 6)
    item["tpr_native"]["value"] = round(2 / 3, 6)
    assert verify_native_evidence_record(record, assessment, benchmark, split, **options) == []
    assert item["auroc"] is None


@pytest.mark.parametrize(
    ("path", "changed", "different"),
    [
        (("detector_id",), "other-detector", "detector_id"),
        (("detector_version",), "another-version", "detector_version"),
        (("detector_family",), "different-family", "detector_family"),
        (("data", "file_sha256"), "0" * 64, "data.file_sha256"),
        (("data", "n_ai"), 4, "data.n_ai"),
        (("data", "n_human"), 4, "data.n_human"),
        (("metrics", 0, "n_ai"), 4, "metrics[0].n_ai"),
        (("metrics", 0, "n_human"), 4, "metrics[0].n_human"),
        (("metrics", 0, "fpr_native", "n"), 2, "metrics[0].fpr_native.n"),
        (("metrics", 0, "fpr_native", "value"), 0.5, "metrics[0].fpr_native.value"),
        (("metrics", 0, "tpr_native", "n"), 2, "metrics[0].tpr_native.n"),
        (("metrics", 0, "tpr_native", "value"), 1, "metrics[0].tpr_native.value"),
    ],
)
def test_native_record_differences_locate_exact_fields(
    native_record_inputs, path, changed, different
):
    record, assessment, benchmark, split = native_record_inputs
    parent = record
    for step in path[:-1]:
        parent = parent[step]
    parent[path[-1]] = changed
    assert verify_native_evidence_record(
        record, assessment, benchmark, split, slice_id="synthetic-test"
    ) == [f"evidence_record.{different}"]


def test_native_record_comparison_replays_assessment_before_matching_rates(native_record_inputs):
    record, assessment, benchmark, split = native_record_inputs
    # A changed assessment and record agree with each other on a bad rate.
    assessment["checks"]["ai_recall"]["value"] = 1.0
    record["metrics"][0]["tpr_native"]["value"] = 1.0
    assert verify_native_evidence_record(
        record, assessment, benchmark, split, slice_id="synthetic-test"
    ) == ["assessment.checks"]


def test_native_record_comparison_rejects_bad_record_and_preserves_plan_diagnostics(
    native_record_inputs,
):
    record, assessment, benchmark, split = native_record_inputs
    plan = _study_plan(benchmark)
    options = dict(slice_id="synthetic-test", study_plan=plan)
    legacy = {**record, "schema": "textforensics.evidence-record/v1"}
    with pytest.raises(ValueError, match="Expected a textforensics.evidence-record/v2"):
        verify_native_evidence_record(legacy, assessment, benchmark, split, **options)
    invalid = {**record, "metrics": []}
    with pytest.raises(ValueError, match="Invalid evidence record"):
        verify_native_evidence_record(invalid, assessment, benchmark, split, **options)

    plan["minimum_ai_recall"] = 0.6
    assert verify_native_evidence_record(record, assessment, benchmark, split, **options) == [
        "study_plan.minimum_ai_recall"
    ]


def test_incomplete_native_assessment_cannot_match_fabricated_rates(tmp_path):
    split = _holdout(tmp_path, human="failed")
    benchmark = _measure(split, CategoricalFixture())
    assessment = _assess(benchmark, split)
    assert assessment["outcome"] == "incomplete"
    draft = {
        **assessment,
        "checks": {name: {**check, "value": 0.0} for name, check in assessment["checks"].items()},
    }
    record = _draft_native_record(benchmark, draft)
    assert verify_native_evidence_record(
        record, assessment, benchmark, split, slice_id="synthetic-test"
    ) == ["assessment.outcome"]


def test_native_assessment_cli_can_check_one_record_slice_without_writing(
    native_record_inputs, tmp_path
):
    record, assessment, benchmark, split = native_record_inputs
    files = []
    for label, payload in (
        ("assessment", assessment),
        ("benchmark", benchmark),
        ("record", record),
    ):
        file = tmp_path / f"{label}.json"
        file.write_text(json.dumps(payload) + "\n", encoding="utf-8")
        files.append(file)
    assessment_path, benchmark_path, record_path = files
    original = {file: file.read_bytes() for file in files}
    args = [
        sys.executable,
        "-m",
        "textforensics.cli",
        "verify-native-assessment",
        str(assessment_path),
        str(benchmark_path),
        "--native-split",
        *map(str, split),
    ]
    base = subprocess.run(args, capture_output=True, check=True)
    report = subprocess.run(
        [*args, "--evidence-record", str(record_path), "synthetic-test"],
        capture_output=True,
        check=True,
    )
    assert json.loads(report.stdout) == {
        **json.loads(base.stdout),
        "evidence_record_sha256": hashlib.sha256(original[record_path]).hexdigest(),
        "slice_id": "synthetic-test",
    }
    assert all(file.read_bytes() == original[file] for file in files)

    absent = subprocess.run(
        [*args, "--evidence-record", str(record_path), "missing"],
        capture_output=True,
        check=False,
    )
    assert absent.returncode == 3
    assert b"has no metrics slice" in absent.stderr
    assert absent.stdout == b""

    record["data"]["file_sha256"] = "0" * 64
    record_path.write_text(json.dumps(record), encoding="utf-8")
    mismatch = subprocess.run(
        [*args, "--evidence-record", str(record_path), "synthetic-test"],
        capture_output=True,
        check=False,
    )
    assert mismatch.returncode == 2
    assert json.loads(mismatch.stdout)["different_fields"] == ["evidence_record.data.file_sha256"]


def test_study_plan_drives_native_benchmark_pairing_and_profile(tmp_path, monkeypatch):
    def alternate_field(rows):
        for row in rows:
            row["document_id"] = row.pop("source_document_id")
            pair = int(row["document_id"])
            row["source_id"] = f"declared-{pair}"
            row["group_id"] = f"declared-{(pair + 1) % 3}"
            row["text"] += "\r\nAnother line."

    development, evaluation = _holdout(tmp_path, change=alternate_field)
    manual = benchmark_native_jsonl(
        evaluation,
        detector=CategoricalFixture(),
        development_path=development,
        pair_by="document_id",
        analysis_profile="canonical-lf/v1",
    )
    plan = _study_plan(manual)
    detector = CategoricalFixture()
    prove = benchmark_module.prove_disjointness
    visit = benchmark_module._visit_labelled_text
    proofs = []
    passes = []

    def record_proof(*args, **kwargs):
        proofs.append(prove(*args, **kwargs))
        return proofs[-1]

    def record_visit(path, visitor, *, strict):
        passes.append(path)
        return visit(path, visitor, strict=strict)

    monkeypatch.setattr(benchmark_module, "prove_disjointness", record_proof)
    monkeypatch.setattr(benchmark_module, "_visit_labelled_text", record_visit)

    measured = benchmark_native_jsonl(
        evaluation, detector=detector, development_path=development, study_plan=plan
    )

    assert measured == manual
    assert len(proofs) == 1
    assert passes == [evaluation, evaluation]
    assert len(detector.inputs) == 6
    assert all("\r" not in text for text in detector.inputs)


@pytest.mark.parametrize(
    "field", ["detector_id", "detector_version", "development_sha256", "evaluation_sha256"]
)
def test_planned_benchmark_rejects_mismatched_detector_and_split_before_scoring(tmp_path, field):
    development, evaluation = paths = _holdout(tmp_path)
    plan = _study_plan(_measure(paths, CategoricalFixture()))
    plan[field] = "0" * 64
    if field.startswith("detector_"):
        development.unlink()
        evaluation.unlink()
    detector = CategoricalFixture()

    with pytest.raises(ValueError, match=rf"study_plan\.{field}"):
        benchmark_native_jsonl(
            evaluation, detector=detector, development_path=development, study_plan=plan
        )

    assert detector.inputs == []


def test_planned_benchmark_stops_when_evaluation_changes_after_split_proof(tmp_path, monkeypatch):
    development, evaluation = paths = _holdout(tmp_path)
    plan = _study_plan(_measure(paths, CategoricalFixture()))
    detector = CategoricalFixture()
    prove = benchmark_module.prove_disjointness

    def change_after_proof(*args, **kwargs):
        proof = prove(*args, **kwargs)
        evaluation.write_bytes(evaluation.read_bytes() + b"\n")
        return proof

    monkeypatch.setattr(benchmark_module, "prove_disjointness", change_after_proof)

    with pytest.raises(DatasetFormatError, match="paired evaluation bytes differ"):
        benchmark_native_jsonl(
            evaluation, detector=detector, development_path=development, study_plan=plan
        )

    assert detector.inputs == []


def test_benchmark_cli_applies_the_study_plan_and_preserves_input_artifacts(tmp_path):
    development, evaluation = paths = _holdout(tmp_path)
    plan = _study_plan(_measure(paths), observations="reproduced")
    plan_path = tmp_path / "plan.json"
    plan_path.write_text(json.dumps(plan), encoding="utf-8")
    base = [sys.executable, "-m", "textforensics.cli", "benchmark-native", str(evaluation)]
    options = ["--development-dataset", str(development)]
    manual = subprocess.run(
        [*base, *options, "--pair-by", "source_document_id"], capture_output=True, check=True
    )
    planned_args = [*base, "--study-plan", str(plan_path)]
    planned = subprocess.run([*planned_args, *options], capture_output=True, check=True)
    assert planned.stdout == manual.stdout

    archived = tmp_path / "pairs.json"
    archived.write_bytes(manual.stdout)
    original_plan = plan_path.read_bytes()
    for added, diagnostic in (
        ([], b"requires the original development dataset"),
        (
            [*options, "--pair-by", "source_document_id"],
            b"manual analysis profile or pairing field",
        ),
        (
            [*options, "--analysis-profile", "canonical-lf/v1"],
            b"manual analysis profile or pairing field",
        ),
    ):
        refused = subprocess.run(
            [*planned_args, *added, "-o", str(archived)], capture_output=True, check=False
        )
        assert refused.returncode == 3
        assert diagnostic in refused.stderr
        assert archived.read_bytes() == manual.stdout

    overwrite = subprocess.run(
        [*planned_args, *options, "-o", str(plan_path)], capture_output=True, check=False
    )
    assert overwrite.returncode == 3
    assert b"output path distinct" in overwrite.stderr
    assert plan_path.read_bytes() == original_plan

    plan_path.write_text("null", encoding="utf-8")
    invalid = subprocess.run(
        [*planned_args, *options, "-o", str(archived)], capture_output=True, check=False
    )
    assert invalid.returncode == 3
    assert b"study plan must be a JSON object" in invalid.stderr
    assert archived.read_bytes() == manual.stdout


def test_study_plan_detects_recomputed_assessment_with_different_policy(tmp_path):
    paths = _holdout(tmp_path)
    benchmark = _measure(paths, CategoricalFixture())
    plan = _study_plan(benchmark)
    original = _assess(benchmark, paths)
    assert verify_native_operating_point(original, benchmark, paths, study_plan=plan) == []

    changed = _assess(benchmark, paths, human_fpr_ceiling=0.25, family_slices=2)
    assert verify_native_operating_point(changed, benchmark, paths) == []
    assert verify_native_operating_point(changed, benchmark, paths, study_plan=plan) == [
        "study_plan.family_slices",
        "study_plan.human_fpr_ceiling",
    ]


def test_study_plan_drives_all_assessment_settings(tmp_path):
    paths = _holdout(tmp_path)
    benchmark = _measure(paths, CategoricalFixture())
    settings = {
        "human_fpr_ceiling": 0.15,
        "minimum_ai_recall": 0.35,
        "minimum_decision_coverage": 0.65,
        "alpha": 0.08,
        "family_slices": 7,
    }
    plan = {**_study_plan(benchmark), **settings}

    result = assess_native_operating_point_from_plan(benchmark, paths, plan)

    assert result == _assess(benchmark, paths, **settings)
    assert verify_native_operating_point(result, benchmark, paths, study_plan=plan) == []


def test_assessment_rejects_all_plan_identity_differences_before_reading_the_split(tmp_path):
    benchmark = _measure(_holdout(tmp_path), CategoricalFixture())
    plan = {
        **_study_plan(benchmark),
        "analysis_profile": "canonical-lf/v1",
        "detector_id": "other-detector",
        "detector_version": "other-version",
        "development_sha256": "0" * 64,
        "evaluation_sha256": "0" * 64,
        "pair_by": "document_id",
        "native_observations": "reproduced",
    }
    missing = (tmp_path / "missing-dev", tmp_path / "missing-eval")
    with pytest.raises(ValueError) as error:
        assess_native_operating_point_from_plan(benchmark, missing, plan)
    assert str(error.value) == (
        "Study plan differs from the paired benchmark: analysis_profile, detector_id, "
        "detector_version, development_sha256, evaluation_sha256, pair_by"
    )


def test_plan_checks_split_and_observation_mode_before_replay(tmp_path):
    paths = _holdout(tmp_path)
    benchmark = _measure(paths, CategoricalFixture())
    assessment = _assess(benchmark, paths)
    plan = _study_plan(benchmark, observations="reproduced")
    plan["evaluation_sha256"] = "0" * 64
    missing = (tmp_path / "missing-dev", tmp_path / "missing-eval")
    assert verify_native_operating_point(assessment, benchmark, missing, study_plan=plan) == [
        "study_plan.evaluation_sha256",
        "study_plan.native_observations",
    ]
    plan = _study_plan(benchmark)
    assessment["checks"]["ai_decision_coverage"]["target"] = 0.6
    assert verify_native_operating_point(assessment, benchmark, missing, study_plan=plan) == [
        "study_plan.minimum_decision_coverage",
    ]


@pytest.mark.parametrize(
    ("field", "value", "message"),
    [
        ("schema", "unsupported", "Expected a .* study plan"),
        ("extra", None, "exactly the v1 identity and policy fields"),
        ("detector_id", " ", "detector_id must be a nonblank string"),
        ("development_sha256", "F" * 64, "development_sha256 must be a lowercase"),
        ("analysis_profile", "unknown", "analysis_profile is unsupported"),
        ("pair_by", "unknown", "pair_by field is unsupported"),
        ("native_observations", "unknown", "native_observations value is unsupported"),
        ("minimum_decision_coverage", True, "minimum_decision_coverage must be a number"),
        ("family_slices", 1.0, "family_slices must be a positive integer"),
        ("alpha", math.ulp(0.0), "significance level per check is too small"),
    ],
)
def test_invalid_plan_does_not_read_split_files(tmp_path, field, value, message):
    paths = _holdout(tmp_path)
    benchmark = _measure(paths, CategoricalFixture())
    assessment = _assess(benchmark, paths)
    plan = _study_plan(benchmark)
    plan[field] = value
    missing = (tmp_path / "missing-dev", tmp_path / "missing-eval")
    with pytest.raises(ValueError, match=message):
        verify_native_operating_point(assessment, benchmark, missing, study_plan=plan)
    with pytest.raises(ValueError, match=message):
        assess_native_operating_point_from_plan(benchmark, missing, plan)
    assert validate(plan, "native-study-plan")


def test_cli_validates_study_plan_without_assessment_inputs(tmp_path):
    paths = _holdout(tmp_path)
    plan = _study_plan(_measure(paths, CategoricalFixture()))
    for path in paths:
        path.unlink()
    saved = tmp_path / "study-plan.json"
    saved.write_text(json.dumps(plan), encoding="utf-8")
    args = [
        sys.executable,
        "-m",
        "textforensics.cli",
        "schema",
        "validate",
        "--type",
        "native-study-plan",
        str(saved),
    ]
    verified = subprocess.run(args, capture_output=True, check=False)
    assert verified.returncode == 0, verified.stderr.decode()
    assert json.loads(verified.stdout) == {"valid": True, "errors": []}

    plan["family_slices"] = 1.0
    saved.write_text(json.dumps(plan), encoding="utf-8")
    invalid = subprocess.run(args, capture_output=True, check=False)
    assert invalid.returncode == 2, invalid.stderr.decode()
    assert json.loads(invalid.stdout) == {
        "valid": False,
        "errors": ["family_slices must be a positive integer."],
    }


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

    detector = CategoricalFixture()
    with pytest.raises(DatasetFormatError, match="shares a declared source or normalized text"):
        benchmark_native_jsonl(
            paths[1], detector=detector, development_path=paths[0], study_plan=_study_plan(paired)
        )
    assert detector.inputs == []


def test_planned_cli_leaves_archived_output_when_pairs_share_a_source(tmp_path):
    def shared_source(rows):
        rows[0]["document_id"] = rows[2]["document_id"] = 14

    development, evaluation = paths = _holdout(tmp_path, change=shared_source)
    manual = _measure(paths)
    plan = _study_plan(manual)
    plan_path = tmp_path / "plan.json"
    plan_path.write_text(json.dumps(plan), encoding="utf-8")
    output = tmp_path / "pairs.json"
    archive = json.dumps(manual).encode("utf-8")
    output.write_bytes(archive)
    command = [
        sys.executable,
        "-m",
        "textforensics.cli",
        "benchmark-native",
        str(evaluation),
        "--development-dataset",
        str(development),
        "--study-plan",
        str(plan_path),
        "-o",
        str(output),
    ]
    result = subprocess.run(command, capture_output=True, check=False)
    assert result.returncode == 3
    assert b"shares a declared source or normalized text" in result.stderr
    assert output.read_bytes() == archive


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

    plan_path = tmp_path / "study-plan.json"
    plan = _study_plan(json.loads(result.read_bytes()), observations="reproduced")
    plan_path.write_text(json.dumps(plan) + "\n", encoding="utf-8")
    generate_args = [*args[: args.index("--human-fpr-ceiling")], "--study-plan", str(plan_path)]
    planned = subprocess.run(generate_args, capture_output=True, check=False)
    assert planned.returncode == run.returncode, planned.stderr.decode()
    assert planned.stdout == run.stdout

    refused = subprocess.run(
        [*generate_args, "-o", str(plan_path)], capture_output=True, check=False
    )
    assert refused.returncode == 3
    assert b"distinct from its input files" in refused.stderr
    assert json.loads(plan_path.read_bytes()) == plan

    planned_args = [*verify_args, "--study-plan", str(plan_path)]
    with_plan = subprocess.run(planned_args, capture_output=True, check=False)
    assert with_plan.returncode == 0, with_plan.stderr.decode()
    assert json.loads(with_plan.stdout) == {
        **json.loads(verified.stdout),
        "study_plan_sha256": hashlib.sha256(plan_path.read_bytes()).hexdigest(),
    }
    plan["detector_version"] = "different"
    plan_path.write_text(json.dumps(plan), encoding="utf-8")
    wrong_plan = subprocess.run(planned_args, capture_output=True, check=False)
    assert wrong_plan.returncode == 2, wrong_plan.stderr.decode()
    assert json.loads(wrong_plan.stdout)["different_fields"] == ["study_plan.detector_version"]
    refused = subprocess.run([*generate_args, "-o", str(saved)], capture_output=True, check=False)
    assert refused.returncode == 3
    assert b"differs from the paired benchmark: detector_version" in refused.stderr
    assert saved.read_bytes() == run.stdout
    plan_path.write_text("null", encoding="utf-8")
    bad_plan = subprocess.run(planned_args, capture_output=True, check=False)
    assert bad_plan.returncode == 3
    assert b"study plan must be a JSON object" in bad_plan.stderr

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


@pytest.mark.parametrize(
    "option", [[], ["--alpha", "0.05"], ["--rerun-native"], ["--minimum-ai-recall", "0"]]
)
def test_assess_cli_checks_policy_arguments_before_reading_inputs(tmp_path, option):
    missing_output = tmp_path / "assessment.json"
    args = [
        sys.executable,
        "-m",
        "textforensics.cli",
        "assess-native",
        "missing-benchmark.json",
        "--native-split",
        "missing-dev.jsonl",
        "missing-eval.jsonl",
        "-o",
        str(missing_output),
    ]
    if option:
        args.extend(["--study-plan", "missing-plan.json", *option])
    run = subprocess.run(args, capture_output=True, check=False)
    assert run.returncode == 2
    assert not missing_output.exists()
    assert (
        b"combined with manual policy" if option else b"requires --human-fpr-ceiling"
    ) in run.stderr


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


@pytest.mark.parametrize(
    ("artifact", "message"),
    [
        ([], "requires a paired native verdict benchmark"),
        (
            {"schema": "textforensics.paired-native-verdict-benchmark/v1"},
            "must record detector and split identities",
        ),
    ],
)
def test_plan_assessment_requires_paired_benchmark_identities(tmp_path, artifact, message):
    split = _holdout(tmp_path)
    plan = _study_plan(_measure(split, CategoricalFixture()))
    with pytest.raises(ValueError, match=message):
        assess_native_operating_point_from_plan(artifact, split, plan)


def test_native_assessment_replay_requires_operating_point_targets(native_record_inputs):
    _, assessment, benchmark, split = native_record_inputs
    del assessment["checks"]["human_false_positive_rate"]
    with pytest.raises(ValueError, match="must record all operating-point targets"):
        verify_native_operating_point(assessment, benchmark, split)


def test_native_assessment_replay_rejects_other_artifacts(native_record_inputs):
    _, assessment, benchmark, split = native_record_inputs
    with pytest.raises(ValueError, match="Expected a .* assessment"):
        verify_native_operating_point([], benchmark, split)
    with pytest.raises(ValueError, match="original benchmark must be a JSON object"):
        verify_native_operating_point(assessment, [], split)
