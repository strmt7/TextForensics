"""Family-level replay with synthetic paired holdouts."""

import hashlib
import json
import subprocess
import sys
from dataclasses import replace
from pathlib import Path

import pytest

from tests.test_native_assessment import _holdout, _measure, _study_plan
from tests.test_native_verdict_benchmark import CategoricalFixture
from textforensics import native_study
from textforensics.benchmark import DatasetFormatError, benchmark_native_jsonl
from textforensics.native_assessment import assess_native_operating_point_from_plan
from textforensics.native_study import (
    NATIVE_STUDY_FAMILY_SCHEMA,
    NATIVE_STUDY_FEASIBILITY_SCHEMA,
    NATIVE_STUDY_PLAN_CHECK_SCHEMA,
    NATIVE_STUDY_VERIFICATION_SCHEMA,
    NativeStudySliceInputs,
    check_native_study_family_plans,
    check_native_study_feasibility,
    load_registered_native_study_plan,
    prepare_native_study_family,
    prepare_native_study_plan,
    verify_native_study_family,
)
from textforensics.schema import validate


def _write(path, value):
    path.write_text(json.dumps(value) + "\n", encoding="utf-8")
    return path


def _digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _slice(tmp_path, name, *, family_slices=2, alpha=0.05, human="human_like", fpr=0.99):
    folder = tmp_path / name
    folder.mkdir()
    split = _holdout(folder, human=human)
    benchmark = _measure(split, CategoricalFixture())
    plan = _study_plan(benchmark)
    plan.update(
        alpha=alpha,
        family_slices=family_slices,
        human_fpr_ceiling=fpr,
        minimum_ai_recall=0,
        minimum_decision_coverage=0,
    )
    assessment = assess_native_operating_point_from_plan(benchmark, split, plan)
    return NativeStudySliceInputs(
        name,
        _write(folder / "plan.json", plan),
        _write(folder / "assessment.json", assessment),
        _write(folder / "benchmark.json", benchmark),
        split,
    )


def _family(*slices):
    return {
        "schema": NATIVE_STUDY_FAMILY_SCHEMA,
        "alpha": 0.05,
        "slices": [
            {"slice_id": entry.slice_id, "study_plan_sha256": _digest(entry.study_plan)}
            for entry in slices
        ],
    }


def _prepare_plan(paths, **overrides):
    development, evaluation = paths
    return prepare_native_study_plan(
        evaluation,
        development_path=development,
        **{
            "pair_by": "source_document_id",
            "human_fpr_ceiling": 0.01,
            "minimum_ai_recall": 0.5,
            "minimum_decision_coverage": 0.8,
            **overrides,
        },
    )


def test_prepare_slice_plan_verifies_files_without_scoring_and_round_trips(tmp_path, monkeypatch):
    development, evaluation = paths = _holdout(tmp_path)
    evaluation.write_bytes(evaluation.read_bytes().replace(b"\n", b"\r\n"))
    detector = CategoricalFixture()
    prove = native_study._prove_native_split
    layout = native_study._native_pair_layout
    checks = []

    def record_proof(*args, **kwargs):
        checks.append("split")
        return prove(*args, **kwargs)

    def record_layout(*args, **kwargs):
        checks.append("pairs")
        return layout(*args, **kwargs)

    monkeypatch.setattr(native_study, "_prove_native_split", record_proof)
    monkeypatch.setattr(native_study, "_native_pair_layout", record_layout)
    plan = _prepare_plan(paths, detector=detector, analysis_profile="canonical-lf/v1")

    assert checks == ["split", "pairs"]
    assert detector.inputs == []
    assert plan["evaluation_sha256"] == _digest(evaluation)
    assert validate(plan, "native-study-plan") == []
    benchmark = benchmark_native_jsonl(
        evaluation, development_path=development, detector=detector, study_plan=plan
    )
    assert _study_plan(benchmark) == plan
    assessment = assess_native_operating_point_from_plan(benchmark, paths, plan)
    entry = NativeStudySliceInputs(
        "reference",
        _write(tmp_path / "plan.json", plan),
        _write(tmp_path / "assessment.json", assessment),
        _write(tmp_path / "benchmark.json", benchmark),
        paths,
    )
    registration = _write(
        tmp_path / "family.json", prepare_native_study_family([(entry.slice_id, entry.study_plan)])
    )
    assert verify_native_study_family(registration, [entry])["verified"]


def test_prepare_slice_plan_rejects_invalid_policy_before_opening_inputs(tmp_path):
    with pytest.raises(ValueError, match="alpha must be a number"):
        _prepare_plan((tmp_path / "missing-dev", tmp_path / "missing-eval"), alpha=0)


@pytest.mark.parametrize("issue", ["linked-pairs", "missing-endpoint", "split-overlap"])
def test_prepare_slice_plan_rejects_invalid_holdout_design(tmp_path, issue):
    def adjust(rows):
        if issue == "linked-pairs":
            rows[0]["document_id"] = rows[2]["document_id"] = "shared source"
        elif issue == "missing-endpoint":
            rows.pop()

    development, evaluation = paths = _holdout(tmp_path, change=adjust)
    messages = {
        "linked-pairs": "shares a declared source or normalized text",
        "missing-endpoint": "exactly one human and one AI endpoint",
        "split-overlap": "Development and evaluation datasets share",
    }
    if issue == "split-overlap":
        development.write_bytes(evaluation.read_bytes().splitlines(keepends=True)[0])
    detector = CategoricalFixture()

    with pytest.raises(DatasetFormatError, match=messages[issue]):
        _prepare_plan(paths, detector=detector)

    assert detector.inputs == []


def test_prepare_slice_plan_rejects_file_changed_after_split_proof(tmp_path, monkeypatch):
    development, evaluation = _holdout(tmp_path)
    prove = native_study._prove_native_split

    def change_after_proof(*args, **kwargs):
        proof = prove(*args, **kwargs)
        evaluation.write_bytes(evaluation.read_bytes() + b"\n")
        return proof

    monkeypatch.setattr(native_study, "_prove_native_split", change_after_proof)
    with pytest.raises(DatasetFormatError, match="paired evaluation bytes differ"):
        _prepare_plan((development, evaluation))


def test_prepare_slice_plan_cli_writes_a_replayable_plan_and_protects_inputs(tmp_path):
    development, evaluation = _holdout(tmp_path)
    output = tmp_path / "plan.json"
    args = [
        sys.executable,
        "-m",
        "textforensics.cli",
        "prepare-native-study-plan",
        str(evaluation),
        "--development-dataset",
        str(development),
        "--pair-by",
        "source_document_id",
        "--human-fpr-ceiling",
        "0.01",
        "--minimum-ai-recall",
        "0.5",
        "--minimum-decision-coverage",
        "0.8",
        "--rerun-native",
    ]
    result = subprocess.run([*args, "-o", str(output)], capture_output=True, check=True)
    assert result.stdout.decode().strip() == str(output)
    saved = output.read_bytes()
    plan = json.loads(saved)
    assert plan["native_observations"] == "reproduced"
    measured = benchmark_native_jsonl(evaluation, development_path=development, study_plan=plan)
    assert _study_plan(measured, observations="reproduced") == plan

    original = evaluation.read_bytes()
    overwrite = subprocess.run([*args, "-o", str(evaluation)], capture_output=True, check=False)
    assert overwrite.returncode == 3
    assert b"output path distinct" in overwrite.stderr
    assert evaluation.read_bytes() == original

    invalid = subprocess.run(
        [*args, "--alpha", "0", "-o", str(output)], capture_output=True, check=False
    )
    assert invalid.returncode == 3
    assert b"alpha must be a number" in invalid.stderr
    assert output.read_bytes() == saved


@pytest.mark.parametrize(
    ("count", "family_slices", "fpr", "recall", "coverage", "feasible"),
    [
        (436, 1, 0.01, 0, 0, False),
        (437, 1, 0.01, 0, 0, True),
        (437, 2, 0.01, 0, 0, False),
        (4, 1, 0.5, 0.5, 0.5, True),
        (4, 1, 0.99, 0.5, 0.95, False),
        (4, 1, 0.99, 1, 0, False),
        (4, 1, 0, 0, 0, False),
    ],
)
def test_study_feasibility_matches_perfect_assessment(
    tmp_path, monkeypatch, count, family_slices, fpr, recall, coverage, feasible
):
    split = _holdout(tmp_path, count=count)
    detector = CategoricalFixture()
    plan = _prepare_plan(
        split,
        detector=detector,
        alpha=0.25 if count == 4 else 0.05,
        family_slices=family_slices,
        human_fpr_ceiling=fpr,
        minimum_ai_recall=recall,
        minimum_decision_coverage=coverage,
    )
    path = _write(tmp_path / "study-plan.json", plan)
    path.write_bytes(path.read_bytes() + b"\n")

    def forbid_detection(*_args, **_kwargs):
        pytest.fail("A sample-size check must never run the detector.")

    with monkeypatch.context() as patch:
        patch.setattr(native_study.BuiltinHeuristicDetector, "detect", forbid_detection)
        patch.setattr(CategoricalFixture, "detect", forbid_detection)
        report = check_native_study_feasibility(path, split)

    assert report["schema"] == NATIVE_STUDY_FEASIBILITY_SCHEMA
    assert report["study_plan_sha256"] == _digest(path)
    assert report["development_sha256"] == _digest(split[0])
    assert report["evaluation_sha256"] == _digest(split[1])
    assert report["pair_by"] == "source_document_id"
    assert report["pair_count"] == count
    assert report["family_slices"] == family_slices
    assert report["feasible"] is feasible

    benchmark = _measure(split, detector=detector)
    assessment = assess_native_operating_point_from_plan(benchmark, split, plan)
    assert report["per_check_alpha"] == assessment["per_check_alpha"]
    assert report["checks"].keys() == assessment["checks"].keys()
    assert (assessment["outcome"] == "passed") is feasible
    for name, check in assessment["checks"].items():
        assert report["checks"][name] == {
            "target": check["target"],
            "target_type": check["target_type"],
            "best_case_p_value": check["p_value"],
            "can_pass": check["passed"],
        }


@pytest.mark.parametrize("changed", [0, 1])
def test_study_feasibility_rejects_changed_split(tmp_path, changed):
    split = _holdout(tmp_path)
    path = _write(tmp_path / "study-plan.json", _prepare_plan(split))
    split[changed].write_bytes(split[changed].read_bytes() + b"\n")
    field = ("development_sha256", "evaluation_sha256")[changed]

    with pytest.raises(ValueError, match=rf"study_plan\.{field}"):
        check_native_study_feasibility(path, split)


def test_study_feasibility_rejects_linked_pairs_with_matching_plan_hashes(tmp_path):
    split = _holdout(tmp_path)
    plan = _prepare_plan(split)

    def link(rows):
        rows[0]["document_id"] = rows[2]["document_id"] = "shared source"

    split = _holdout(tmp_path, change=link)
    plan["evaluation_sha256"] = _digest(split[1])
    path = _write(tmp_path / "study-plan.json", plan)

    with pytest.raises(DatasetFormatError, match="shares a declared source or normalized text"):
        check_native_study_feasibility(path, split)


def test_study_feasibility_cli_reports_exit_status_and_protects_inputs(tmp_path):
    development, evaluation = split = _holdout(tmp_path)
    path = _write(tmp_path / "study-plan.json", _prepare_plan(split))
    output = tmp_path / "feasibility.json"
    args = [
        sys.executable,
        "-m",
        "textforensics.cli",
        "check-native-study-feasibility",
        str(path),
        "--native-split",
        str(development),
        str(evaluation),
    ]

    result = subprocess.run([*args, "-o", str(output)], capture_output=True, check=False)
    assert result.returncode == 2, result.stderr.decode()
    saved_report = output.read_bytes()
    assert json.loads(saved_report) == check_native_study_feasibility(path, split)

    _write(
        path,
        _prepare_plan(
            split, human_fpr_ceiling=0.99, minimum_ai_recall=0, minimum_decision_coverage=0
        ),
    )
    result = subprocess.run(args, capture_output=True, check=True)
    assert json.loads(result.stdout)["feasible"] is True
    saved_plan = path.read_bytes()

    overwrite = subprocess.run([*args, "-o", str(path)], capture_output=True, check=False)
    assert overwrite.returncode == 3
    assert b"output path distinct" in overwrite.stderr
    assert path.read_bytes() == saved_plan

    evaluation.write_bytes(evaluation.read_bytes() + b"\n")
    invalid = subprocess.run([*args, "-o", str(output)], capture_output=True, check=False)
    assert invalid.returncode == 3
    assert b"study_plan.evaluation_sha256" in invalid.stderr
    assert output.read_bytes() == saved_report


def test_family_plan_check_reads_only_the_registered_plan_files(tmp_path, monkeypatch):
    first = _slice(tmp_path, "first")
    second = _slice(tmp_path, "second", fpr=0.95)
    registration = _write(tmp_path / "family.json", _family(second, first))
    supplied = [(second.slice_id, second.study_plan), (first.slice_id, first.study_plan)]
    expected_digest = _digest(registration)
    expected_plans = {entry.slice_id: _digest(entry.study_plan) for entry in (first, second)}
    for entry in (first, second):
        for path in (entry.assessment, entry.benchmark, *entry.native_split):
            path.unlink()

    read_bytes = Path.read_bytes
    reads = []

    def track_read(path):
        reads.append(path)
        return read_bytes(path)

    monkeypatch.setattr(Path, "read_bytes", track_read)
    result = check_native_study_family_plans(registration, iter(supplied))

    assert reads == [registration, first.study_plan, second.study_plan]
    assert result == {
        "schema": NATIVE_STUDY_PLAN_CHECK_SCHEMA,
        "registration_sha256": expected_digest,
        "alpha": 0.05,
        "family_slices": 2,
        "verified": True,
        "unregistered_slices": [],
        "slices": {
            slice_id: {
                "status": "plan_verified",
                "expected_study_plan_sha256": digest,
                "study_plan_sha256": digest,
            }
            for slice_id, digest in expected_plans.items()
        },
    }
    assert list(result["slices"]) == ["first", "second"]


def test_family_plan_check_preserves_missing_extra_duplicate_and_changed_plan_statuses(tmp_path):
    first = _slice(tmp_path, "first", family_slices=3)
    second = _slice(tmp_path, "second", family_slices=3, fpr=0.95)
    third = _slice(tmp_path, "third", family_slices=3, fpr=0.8)
    registration = _write(tmp_path / "family.json", _family(first, second, third))
    first.study_plan.write_bytes(first.study_plan.read_bytes() + b"\n")
    extra = replace(third, slice_id="unregistered", study_plan=tmp_path / "missing.json")
    supplied = [first, second, second, extra]

    checked = check_native_study_family_plans(
        registration, [(entry.slice_id, entry.study_plan) for entry in supplied]
    )
    replayed = verify_native_study_family(registration, supplied)

    assert checked["verified"] is False
    assert checked["unregistered_slices"] == ["unregistered"]
    assert checked["slices"] == replayed["slices"]
    assert {key: row["status"] for key, row in checked["slices"].items()} == {
        "first": "study_plan_digest_mismatch",
        "second": "duplicate_input",
        "third": "missing_input",
    }


def test_family_plan_check_cli_reports_preflight_status_and_invalid_registration(tmp_path):
    entry = _slice(tmp_path, "reference", family_slices=1)
    registration = _write(tmp_path / "family.json", _family(entry))
    command = [
        sys.executable,
        "-m",
        "textforensics.cli",
        "check-native-study-family",
        str(registration),
    ]
    supplied = [*command, "--plan", entry.slice_id, str(entry.study_plan)]

    verified = subprocess.run(supplied, capture_output=True, check=True)
    assert json.loads(verified.stdout) == check_native_study_family_plans(
        registration, [(entry.slice_id, entry.study_plan)]
    )

    missing = subprocess.run(command, capture_output=True, check=False)
    assert missing.returncode == 2, missing.stderr.decode()
    assert json.loads(missing.stdout)["slices"]["reference"]["status"] == "missing_input"

    registration.write_text("null", encoding="utf-8")
    invalid = subprocess.run(supplied, capture_output=True, check=False)
    assert invalid.returncode == 3
    assert invalid.stdout == b""
    assert b"registration" in invalid.stderr


def test_load_registered_plan_checks_original_bytes_and_slice_before_using_plan(
    tmp_path, monkeypatch
):
    first = _slice(tmp_path, "first")
    second = _slice(tmp_path, "second", fpr=0.95)
    family = _family(first, second)
    registration = _write(tmp_path / "family.json", family)
    expected = json.loads(first.study_plan.read_bytes())
    read_bytes = Path.read_bytes
    reads = []

    def track_read(path):
        reads.append(path)
        return read_bytes(path)

    monkeypatch.setattr(Path, "read_bytes", track_read)
    assert load_registered_native_study_plan(registration, "first", first.study_plan) == expected
    assert reads == [registration, first.study_plan]

    with pytest.raises(ValueError, match="Slice 'unknown' is absent"):
        load_registered_native_study_plan(registration, "unknown", tmp_path / "missing.json")
    with pytest.raises(ValueError, match="the plan file could not be read"):
        load_registered_native_study_plan(registration, "first", tmp_path / "missing.json")
    with pytest.raises(ValueError, match="plan file digest differs"):
        load_registered_native_study_plan(registration, "second", first.study_plan)

    first.study_plan.write_text("null\n", encoding="utf-8")
    with pytest.raises(ValueError, match="plan file digest differs"):
        load_registered_native_study_plan(registration, "first", first.study_plan)
    family["slices"][0]["study_plan_sha256"] = _digest(first.study_plan)
    _write(registration, family)
    with pytest.raises(ValueError, match="valid v1 study plan"):
        load_registered_native_study_plan(registration, "first", first.study_plan)


def test_load_registered_plan_compares_family_size_and_alpha(tmp_path):
    entry = _slice(tmp_path, "reference", alpha=0.04, family_slices=2)
    registration = _write(tmp_path / "family.json", _family(entry))

    with pytest.raises(ValueError, match=r"study_plan\.alpha, study_plan\.family_slices"):
        load_registered_native_study_plan(registration, entry.slice_id, entry.study_plan)


@pytest.mark.parametrize("command", ["benchmark-native", "assess-native"])
def test_native_cli_reuses_registration_for_measurement_and_assessment(tmp_path, command):
    development, evaluation = paths = _holdout(tmp_path)
    benchmark = _measure(paths)
    measured = _write(tmp_path / "pairs.json", benchmark)
    plan = _write(tmp_path / "plan.json", _study_plan(benchmark, observations="reproduced"))
    entry = NativeStudySliceInputs("reference", plan, tmp_path / "assessment.json", measured, paths)
    registration = _write(tmp_path / "family.json", _family(entry))
    family_bytes = registration.read_bytes()
    cli = [sys.executable, "-m", "textforensics.cli", command]
    if command == "benchmark-native":
        cli.extend((str(evaluation), "--development-dataset", str(development)))
        expected = 0
    else:
        cli.extend((str(measured), "--native-split", str(development), str(evaluation)))
        expected = 2
    select = ["--registered-slice", str(registration), "reference"]
    planned_args = [*cli, "--study-plan", str(plan)]

    missing_plan = subprocess.run([*cli, *select], capture_output=True, check=False)
    assert missing_plan.returncode == 2
    assert b"--registered-slice requires --study-plan" in missing_plan.stderr

    baseline = subprocess.run(planned_args, capture_output=True, check=False)
    checked = subprocess.run([*planned_args, *select], capture_output=True, check=False)
    assert checked.returncode == baseline.returncode == expected, checked.stderr.decode()
    assert checked.stdout == baseline.stdout

    unsafe_destination = subprocess.run(
        [*planned_args, *select, "-o", str(registration)], capture_output=True, check=False
    )
    assert unsafe_destination.returncode == 3
    assert b"output path distinct" in unsafe_destination.stderr
    assert registration.read_bytes() == family_bytes

    output = tmp_path / "existing-output.json"
    output.write_bytes(baseline.stdout)
    plan.write_bytes(plan.read_bytes() + b"\n")
    for path in (development, evaluation, measured):
        path.unlink()
    altered_plan = subprocess.run(
        [*planned_args, *select, "-o", str(output)], capture_output=True, check=False
    )
    assert altered_plan.returncode == 3
    assert b"plan file digest differs" in altered_plan.stderr
    assert output.read_bytes() == baseline.stdout


def test_prepare_family_reads_only_plans_and_records_their_exact_bytes(tmp_path):
    first = _slice(tmp_path, "first")
    second = _slice(tmp_path, "second", fpr=0.95)
    for entry in (first, second):
        for path in (entry.assessment, entry.benchmark, *entry.native_split):
            path.unlink()
    second.study_plan.write_bytes(second.study_plan.read_bytes() + b"\n")
    plans = [(second.slice_id, second.study_plan), (first.slice_id, first.study_plan)]

    family = prepare_native_study_family(iter(plans))

    assert family == _family(first, second)
    assert family == prepare_native_study_family(reversed(plans))
    assert validate(family, "native-study-family") == []


@pytest.mark.parametrize("ids", [[], ["repeated", "repeated"], [" "]])
def test_prepare_family_rejects_bad_slice_lists_before_reading_plans(tmp_path, ids):
    with pytest.raises(ValueError, match="at least one slice|unique nonblank strings"):
        prepare_native_study_family((slice_id, tmp_path / "missing.json") for slice_id in ids)


def test_prepare_family_rejects_conflicting_family_policy(tmp_path):
    first = _slice(tmp_path, "first")
    second = _slice(tmp_path, "second", alpha=0.04, family_slices=1)

    with pytest.raises(ValueError) as raised:
        prepare_native_study_family([("first", first.study_plan), ("second", second.study_plan)])

    assert str(raised.value) == (
        "Study plan for 'second' disagrees with the family in study_plan.alpha, study_plan.family_slices"
    )


def test_prepare_family_rejects_a_reformatted_duplicate_plan(tmp_path):
    entry = _slice(tmp_path, "first")
    duplicate = tmp_path / "duplicate.json"
    duplicate.write_bytes(entry.study_plan.read_bytes() + b"\n")

    with pytest.raises(ValueError, match="Slices 'first' and 'second' have equivalent study plans"):
        prepare_native_study_family([("second", duplicate), ("first", entry.study_plan)])


def test_prepare_family_cli_writes_a_replayable_registration_and_protects_inputs(tmp_path):
    entry = _slice(tmp_path, "reference", family_slices=1)
    base = [
        sys.executable,
        "-m",
        "textforensics.cli",
        "prepare-native-study-family",
        "--plan",
        entry.slice_id,
        str(entry.study_plan),
    ]
    path = tmp_path / "family.json"
    prepared = subprocess.run([*base, "-o", str(path)], capture_output=True, check=False)
    assert prepared.returncode == 0, prepared.stderr.decode()
    verification = verify_native_study_family(path, [entry])
    assert verification["verified"] is True

    printed = subprocess.run(base, capture_output=True, check=False)
    assert printed.returncode == 0, printed.stderr.decode()
    assert printed.stdout == path.read_bytes()
    original_plan = entry.study_plan.read_bytes()
    overwritten = subprocess.run(
        [*base, "-o", str(entry.study_plan)], capture_output=True, check=False
    )
    assert overwritten.returncode == 3
    assert b"output path distinct from the input file" in overwritten.stderr
    assert entry.study_plan.read_bytes() == original_plan

    original_registration = path.read_bytes()
    entry.study_plan.write_text("null\n", encoding="utf-8")
    invalid = subprocess.run([*base, "-o", str(path)], capture_output=True, check=False)
    assert invalid.returncode == 3
    assert b"Invalid study plan for 'reference'" in invalid.stderr
    assert path.read_bytes() == original_registration


@pytest.mark.parametrize(
    ("human", "fpr", "outcome"),
    [
        ("human_like", 0.95, "passed"),
        ("human_like", 0.01, "criteria_not_met"),
        ("failed", 0.95, "incomplete"),
    ],
)
def test_family_reproduces_each_scientific_outcome(tmp_path, human, fpr, outcome):
    first = _slice(tmp_path, "first")
    second = _slice(tmp_path, "second", human=human, fpr=fpr)
    family = _family(second, first)
    assert validate(family, "native-study-family") == []
    path = _write(tmp_path / "family.json", family)

    result = verify_native_study_family(path, [first, second])

    assert result == verify_native_study_family(path, iter([second, first]))
    assert result["schema"] == NATIVE_STUDY_VERIFICATION_SCHEMA
    assert result["registration_sha256"] == _digest(path)
    assert result["verified"] is True
    assert result["outcome"] == outcome
    assert result["family_slices"] == 2
    assert result["unregistered_slices"] == []
    assert list(result["slices"]) == ["first", "second"]
    assert result["slices"]["first"]["outcome"] == "passed"
    assert result["slices"]["second"] == {
        "expected_study_plan_sha256": _digest(second.study_plan),
        "study_plan_sha256": _digest(second.study_plan),
        "assessment_sha256": _digest(second.assessment),
        "status": "verified",
        "outcome": outcome,
    }


def test_family_reports_missing_duplicate_and_unregistered_inputs(tmp_path):
    first = _slice(tmp_path, "first")
    second = _slice(tmp_path, "second", fpr=0.95)
    path = _write(tmp_path / "family.json", _family(first, second))
    missing = replace(first, study_plan=tmp_path / "unreadable.json")
    unexpected = replace(missing, slice_id="unexpected")

    result = verify_native_study_family(path, [missing, missing, unexpected])

    assert result["verified"] is False
    assert result["outcome"] == "incomplete"
    assert result["unregistered_slices"] == ["unexpected"]
    assert result["slices"]["first"]["status"] == "duplicate_input"
    assert result["slices"]["second"]["status"] == "missing_input"

    extra = verify_native_study_family(path, [first, second, unexpected])
    assert extra["verified"] is False
    assert extra["outcome"] == "incomplete"
    assert all(row["status"] == "verified" for row in extra["slices"].values())


def test_copied_plan_with_different_json_bytes_cannot_fill_a_second_slice(tmp_path):
    first = _slice(tmp_path, "first")
    alternate_path = tmp_path / "alternate.json"
    alternate_path.write_text(first.study_plan.read_text().strip(), encoding="utf-8")
    second = replace(first, slice_id="second", study_plan=alternate_path)
    assert _digest(first.study_plan) != _digest(second.study_plan)
    path = _write(tmp_path / "family.json", _family(first, second))

    result = verify_native_study_family(path, [first, second])
    checked = check_native_study_family_plans(
        path, [(entry.slice_id, entry.study_plan) for entry in (first, second)]
    )

    assert result["verified"] is False
    assert checked["verified"] is False
    assert checked["slices"] == result["slices"]
    for row in result["slices"].values():
        assert row["status"] == "duplicate_study_plan"
        assert row["matching_slices"] == ["first", "second"]
        assert "assessment_sha256" not in row


def test_registration_checks_raw_plan_digest_and_family_policy_before_replay(tmp_path):
    first = _slice(tmp_path, "first")
    second = _slice(tmp_path, "second", family_slices=1, alpha=0.04)
    family = _family(first, second)
    path = _write(tmp_path / "family.json", family)
    first.study_plan.write_bytes(first.study_plan.read_bytes() + b"\n")
    missing = tmp_path / "missing.json"

    result = verify_native_study_family(
        path, [replace(first, assessment=missing), replace(second, assessment=missing)]
    )

    assert result["verified"] is False
    first_row = result["slices"]["first"]
    assert first_row["status"] == "study_plan_digest_mismatch"
    assert first_row["expected_study_plan_sha256"] == family["slices"][0]["study_plan_sha256"]
    assert first_row["study_plan_sha256"] == _digest(first.study_plan)
    assert result["slices"]["second"]["status"] == "study_plan_policy_mismatch"
    assert result["slices"]["second"]["different_fields"] == [
        "study_plan.alpha",
        "study_plan.family_slices",
    ]


def test_changed_and_unreadable_slice_artifacts_keep_individual_statuses(tmp_path):
    first = _slice(tmp_path, "first")
    second = _slice(tmp_path, "second", fpr=0.95)
    path = _write(tmp_path / "family.json", _family(first, second))
    altered = json.loads(first.assessment.read_bytes())
    altered["pair_count"] += 1
    _write(first.assessment, altered)
    second.benchmark.unlink()

    result = verify_native_study_family(path, [second, first])

    assert result["verified"] is False
    assert result["slices"]["first"]["status"] == "replay_mismatch"
    assert result["slices"]["first"]["different_fields"] == ["pair_count"]
    assert "outcome" not in result["slices"]["first"]
    assert result["slices"]["second"]["status"] == "unreplayable"
    assert result["slices"]["second"]["stage"] == "benchmark"


def test_family_reports_malformed_registered_plan_and_missing_plan_file(tmp_path):
    first = _slice(tmp_path, "first")
    second = _slice(tmp_path, "second", fpr=0.95)
    first.study_plan.write_text("null\n", encoding="utf-8")
    path = _write(tmp_path / "family.json", _family(first, second))
    second.study_plan.unlink()

    result = verify_native_study_family(path, [first, second])

    assert result["slices"]["first"]["status"] == "invalid_study_plan"
    assert result["slices"]["second"]["status"] == "unreadable_study_plan"
    assert result["verified"] is False


@pytest.mark.parametrize("field", ["slice_id", "study_plan_sha256"])
def test_registration_rejects_repeated_ids_or_raw_digests(tmp_path, field):
    first = _slice(tmp_path, "first")
    second = _slice(tmp_path, "second", fpr=0.95)
    family = _family(first, second)
    family["slices"][1][field] = family["slices"][0][field]
    path = _write(tmp_path / "family.json", family)
    assert validate(family, "native-study-family")
    with pytest.raises(ValueError, match="unique|distinct"):
        verify_native_study_family(path, ())


def test_family_cli_checks_completion_and_reports_invalid_registration(tmp_path):
    entry = _slice(tmp_path, "reference", family_slices=1, fpr=0.01)
    path = _write(tmp_path / "family.json", _family(entry))
    command = [sys.executable, "-m", "textforensics.cli", "verify-native-study-family", str(path)]
    first = subprocess.run(command, capture_output=True, check=False)
    assert first.returncode == 2, first.stderr.decode()
    assert json.loads(first.stdout)["slices"]["reference"]["status"] == "missing_input"

    with_slice = [
        *command,
        "--slice",
        entry.slice_id,
        str(entry.study_plan),
        str(entry.assessment),
        str(entry.benchmark),
        *map(str, entry.native_split),
    ]
    replayed = subprocess.run(with_slice, capture_output=True, check=False)
    assert replayed.returncode == 0, replayed.stderr.decode()
    assert json.loads(replayed.stdout) == verify_native_study_family(path, [entry])

    _write(path, {**_family(entry), "alpha": True})
    invalid = subprocess.run(with_slice, capture_output=True, check=False)
    assert invalid.returncode == 3
    assert b"alpha must be a number" in invalid.stderr


@pytest.mark.parametrize(
    ("changes", "message"),
    [
        ({"schema": "foreign"}, "registration"),
        ({"extra": []}, "must contain schema, alpha, and slices"),
        ({"slices": []}, "at least one slice"),
        ({"slices": "reference"}, "at least one slice"),
        ({"slices": [{"slice_id": "reference"}]}, "requires slice_id and study_plan_sha256"),
        (
            {"slices": [{"slice_id": "reference", "study_plan_sha256": "not a digest"}]},
            "lowercase SHA-256 digest",
        ),
    ],
)
def test_family_preflight_rejects_invalid_registration_before_opening_plans(
    tmp_path, changes, message
):
    registration = _write(
        tmp_path / "family.json",
        {
            "schema": NATIVE_STUDY_FAMILY_SCHEMA,
            "alpha": 0.05,
            "slices": [{"slice_id": "reference", "study_plan_sha256": "a" * 64}],
            **changes,
        },
    )
    with pytest.raises(ValueError, match=message):
        check_native_study_family_plans(registration, [("reference", tmp_path / "missing.json")])


def test_family_preparation_rejects_non_plan_artifact(tmp_path):
    path = _write(tmp_path / "wrong.json", {"schema": "textforensics.benchmark-result/v1"})
    with pytest.raises(ValueError, match="Invalid study plan for 'reference'"):
        prepare_native_study_family([("reference", path)])


@pytest.mark.parametrize(
    "overrides", [{"analysis_profile": "canonical-lf/v1"}, {"pair_by": "source_document_id"}]
)
def test_native_measurement_rejects_manual_overrides_of_registered_plan(tmp_path, overrides):
    development, evaluation = paths = _holdout(tmp_path)
    detector = CategoricalFixture()
    plan = _prepare_plan(paths, detector=detector)
    with pytest.raises(ValueError, match="cannot be combined with a manual"):
        benchmark_native_jsonl(
            evaluation,
            development_path=development,
            detector=detector,
            study_plan=plan,
            **overrides,
        )
    assert detector.inputs == []


def test_native_measurement_requires_original_development_data_for_plan(tmp_path):
    _, evaluation = paths = _holdout(tmp_path)
    detector = CategoricalFixture()
    plan = _prepare_plan(paths, detector=detector)
    with pytest.raises(ValueError, match="requires the original development dataset"):
        benchmark_native_jsonl(evaluation, detector=detector, study_plan=plan)
    assert detector.inputs == []
