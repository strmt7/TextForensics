"""Native categorical decisions, selective denominators, and independent verification."""

import hashlib
import json
import subprocess
import sys
from copy import deepcopy
from dataclasses import replace

import pytest

from textforensics.analysis_input import CANONICAL_LF
from textforensics.benchmark import DatasetFormatError, benchmark_native_jsonl
from textforensics.detectors import BuiltinHeuristicDetector
from textforensics.verify import verify_benchmark


class CategoricalFixture(BuiltinHeuristicDetector):
    detector_id = "fixture/categorical"

    def __init__(self):
        self.inputs = []

    def detect(self, text):
        self.inputs.append(text)
        outcome = text.split()[0]
        if outcome == "failed":
            raise RuntimeError("fixture failure")
        prediction = super().detect(text)
        return replace(
            prediction,
            verdict=outcome,
            score=None if outcome == "abstain" else 0.75,
            native_score_direction="lower_means_ai" if outcome == "ai_like" else "higher_means_ai",
        )


def _dataset(tmp_path, rows):
    path = tmp_path / "input.jsonl"
    path.write_bytes(
        b"".join(
            json.dumps({"label": label, "text": text}).encode() + b"\r\n" for label, text in rows
        )
    )
    return path


def test_native_verdicts_use_reference_class_denominators_and_actual_decisions(tmp_path):
    path = _dataset(
        tmp_path,
        [
            ("human", "ai_like one"),
            ("human", "human_like two"),
            ("human", "abstain three"),
            ("human", "failed four"),
            ("ai", "abstain five\r\nsix"),
        ],
    )
    detector = CategoricalFixture()
    result = benchmark_native_jsonl(path, detector=detector, analysis_profile=CANONICAL_LF)
    assert detector.inputs[-1] == "abstain five\nsix"
    assert len(detector.inputs) == 5
    assert result["dataset_sha256"] == hashlib.sha256(path.read_bytes()).hexdigest()
    assert result["native_score_directions"] == ["higher_means_ai", "lower_means_ai"]
    assert result["analysis_profile"] == CANONICAL_LF
    assert result["counts"]["human"] == {"ai_like": 1, "human_like": 1, "abstain": 1, "failed": 1}
    human = result["rates"]["human"]
    assert [
        (human[k]["numerator"], human[k]["denominator"])
        for k in ("ai_like_per_observation", "ai_like_per_decision", "decision_coverage")
    ] == [(1, 3), (1, 2), (2, 4)]
    assert human["ai_like_per_decision"]["wilson_95"] == [0.094529, 0.905471]
    ai = result["rates"]["ai"]
    assert ai["ai_like_per_decision"] == {
        "numerator": 0,
        "denominator": 0,
        "value": None,
        "wilson_95": None,
    }
    assert ai["ai_like_per_observation"]["value"] == ai["decision_coverage"]["value"] == 0
    assert verify_benchmark(result)["valid"]
    assert "abstain five" not in json.dumps(result)

    for path_fields, changed in (
        (("mode",), "held_out"),
        (("counts", "human", "ai_like"), True),
        (("counts", "human", "abstain"), 0),
        (("rates", "human", "ai_like_per_decision", "denominator"), 3),
        (("rates", "human", "ai_like_per_observation", "numerator"), True),
        (("rates", "ai", "ai_like_per_decision", "value"), 0),
        (("rates", "human", "decision_coverage", "wilson_95"), [0, 1]),
        (("native_score_directions",), []),
        (("detector_version",), ""),
        (("dataset_sha256",), "invalid"),
        (("analysis_profile",), "unrecognized"),
        (("skipped",), -1),
    ):
        invalid = deepcopy(result)
        obj = invalid
        for field in path_fields[:-1]:
            obj = obj[field]
        obj[path_fields[-1]] = changed
        assert not verify_benchmark(invalid)["valid"], path_fields


def test_real_cli_all_abstentions_and_absent_reference_class(tmp_path):
    path = _dataset(tmp_path, [("human", "Tea."), ("human", "Coffee.")])
    output = tmp_path / "result.json"
    cli = [sys.executable, "-m", "textforensics.cli"]
    subprocess.run([*cli, "benchmark-native", str(path), "-o", str(output)], check=True)
    result = json.loads(output.read_text())
    assert result["counts"]["human"]["abstain"] == 2
    assert result["rates"]["human"]["ai_like_per_decision"]["value"] is None
    assert result["rates"]["human"]["ai_like_per_observation"]["value"] == 0
    assert result["rates"]["human"]["decision_coverage"]["value"] == 0
    assert all(r["value"] is None for r in result["rates"]["ai"].values())
    check = subprocess.run(
        [*cli, "verify", "--benchmark", str(output)], capture_output=True, text=True, check=True
    )
    assert json.loads(check.stdout)["overall_valid"]


def test_native_benchmark_failed_reads_and_execution_stay_visible(tmp_path):
    path = _dataset(tmp_path, [("ai", "failed row")])
    with path.open("ab") as handle:
        handle.write(b"  \nmalformed\n")
    with pytest.raises(DatasetFormatError, match="Line 3"):
        benchmark_native_jsonl(path)
    result = benchmark_native_jsonl(path, detector=CategoricalFixture(), strict=False)
    assert result["skipped"] == result["counts"]["ai"]["failed"] == 1
    assert result["native_score_directions"] == []
    rates = result["rates"]["ai"]
    assert rates["ai_like_per_observation"]["value"] is None
    assert rates["decision_coverage"]["value"] == 0
    assert verify_benchmark(result)["valid"]
    other = deepcopy(result)
    other["native_score_directions"] = ["unknown"]
    assert not verify_benchmark(other)["valid"]
    detector = CategoricalFixture()
    detector.execution = "remote"
    with pytest.raises(ValueError, match="local detector"):
        benchmark_native_jsonl(path, detector=detector)
    assert detector.inputs == []


def test_held_out_native_cli_rechecks_original_files_and_preserves_diagnostic_v1(tmp_path):
    development = tmp_path / "development.jsonl"
    development.write_text('{"text":"A development passage.","source_id":"A"}\n', encoding="utf-8")
    evaluation = _dataset(tmp_path, [("human", "Tea."), ("human", "Coffee.")])
    output = tmp_path / "result.json"
    cli = [sys.executable, "-m", "textforensics.cli"]
    subprocess.run(
        [
            *cli,
            "benchmark-native",
            str(evaluation),
            "--development-dataset",
            str(development),
            "-o",
            str(output),
        ],
        check=True,
    )
    artifact = json.loads(output.read_text())
    assert artifact["mode"] == "held_out_native_verdict"
    assert artifact["schema"] == "textforensics.native-verdict-benchmark/v2"
    assert artifact["disjointness_proof"] == {
        "schema": "textforensics.disjointness-proof/v2",
        "status": "verified",
        "training_hash": hashlib.sha256(development.read_bytes()).hexdigest(),
        "evaluation_hash": hashlib.sha256(evaluation.read_bytes()).hexdigest(),
        "training_count": 1,
        "evaluation_count": 2,
        "overlap_count": 0,
        "group_overlap_count": 0,
        "errors": [],
    }
    diagnostic = benchmark_native_jsonl(evaluation)
    assert diagnostic["schema"].endswith("/v1")
    assert diagnostic["rates"] == artifact["rates"]
    assert "disjointness_proof" not in diagnostic
    assert not verify_benchmark(diagnostic, native_split=(development, evaluation))["valid"]
    assert verify_benchmark(artifact)["split_files"] == "not_supplied"
    command = [
        *cli,
        "verify",
        "--benchmark",
        str(output),
        "--native-split",
        str(development),
        str(evaluation),
    ]
    valid = json.loads(subprocess.run(command, capture_output=True, text=True, check=True).stdout)
    assert valid["overall_valid"] and valid["benchmark"]["split_files"] == "verified"
    development.write_text(
        '{"text":"Another development passage.","source_id":"A"}\n', encoding="utf-8"
    )
    invalid = subprocess.run(command, capture_output=True, text=True)
    assert invalid.returncode == 2
    assert json.loads(invalid.stdout)["benchmark"]["split_files"] == "mismatch"
    assert not verify_benchmark(artifact, native_split=(evaluation, development))["valid"]


def test_native_split_proof_binds_evaluation_attempts_and_rejects_incomplete_proofs(tmp_path):
    development = tmp_path / "dev.jsonl"
    development.write_text('{"text":"Reserved source."}\n')
    path = _dataset(tmp_path, [("human", "failed one"), ("ai", "abstain two")])
    result = benchmark_native_jsonl(
        path, detector=CategoricalFixture(), development_path=development
    )
    assert result["counts"]["human"]["failed"] == 1
    assert verify_benchmark(result, native_split=(development, path))["valid"]
    for field, value in (
        ("schema", "textforensics.disjointness-proof/v1"),
        ("status", "unknown"),
        ("training_hash", result["dataset_sha256"]),
        ("training_hash", "bad"),
        ("evaluation_hash", "0" * 64),
        ("training_count", 0),
        ("training_count", True),
        ("evaluation_count", 1),
        ("evaluation_count", 2.0),
        ("overlap_count", False),
        ("group_overlap_count", -1),
        ("group_overlap_count", True),
        ("errors", ["unreadable"]),
    ):
        changed = deepcopy(result)
        changed["disjointness_proof"][field] = value
        assert not verify_benchmark(changed)["valid"], (field, value)
    for field, value in (
        ("skipped", 1),
        ("mode", "diagnostic_native_verdict"),
        ("disjointness_proof", {}),
    ):
        assert not verify_benchmark({**result, field: value})["valid"]


def test_native_split_refuses_overlap_malformed_inputs_and_changes_before_scoring(
    tmp_path, monkeypatch
):
    from textforensics import benchmark

    development = tmp_path / "dev.jsonl"
    development.write_text('{"text":"Development text","group_id":14}\n')
    path = tmp_path / "test.jsonl"
    path.write_text('{"text":"Evaluation text","label":"human","group_id":"14"}\n')
    detector = CategoricalFixture()
    with pytest.raises(DatasetFormatError, match="source-group overlap"):
        benchmark_native_jsonl(path, detector=detector, development_path=development)
    assert not detector.inputs

    path.write_text('{"text":"Independent text","label":"unknown"}\n')
    with pytest.raises(DatasetFormatError, match="row counts"):
        benchmark_native_jsonl(path, development_path=development, strict=False)
    for content in (
        "",
        '{"source_id":"no-text"}',
        '{"text":42}',
        '{"text":"   "}',
        '{"text":"Valid","group_id":[]}',
    ):
        development.write_text(content)
        with pytest.raises(DatasetFormatError, match="Could not verify"):
            benchmark_native_jsonl(path, development_path=development)
    development.write_text('{"text":"Independent development text"}\n')
    path.write_text('{"text":"A short passage","label":"human"}\n')
    original = benchmark.prove_disjointness

    def change_after_split(*args, **kwargs):
        proof = original(*args, **kwargs)
        path.write_text('{"text":"Another short passage","label":"human"}\n')
        return proof

    monkeypatch.setattr(benchmark, "prove_disjointness", change_after_split)
    with pytest.raises(DatasetFormatError, match="Scored evaluation bytes"):
        benchmark_native_jsonl(path, development_path=development)


def test_paired_native_benchmark_tracks_joint_outcomes_and_rechecks_assignments(tmp_path):
    outcomes = ("ai_like", "human_like", "abstain", "failed")
    rows = []
    expected = {human: dict.fromkeys(outcomes, 0) for human in outcomes}
    for i, human in enumerate(outcomes):
        for j, ai in enumerate(outcomes):
            for copy in range(1 + (i + 2 * j) % 3):
                key = 100 * i + 10 * j + copy
                rows.append(
                    {
                        "label": "human",
                        "text": f"{human} seed {key}",
                        "group_id": key,
                        "document_id": f"h{key}",
                    }
                )
                rows.append(
                    {
                        "label": "ai",
                        "text": f"{ai} edited {key}",
                        "group_id": f" {key} ",
                        "document_id": f"a{key}",
                    }
                )
                expected[human][ai] += 1
    # Each pair's edited endpoint occurs before its human endpoint, with other sources between them.
    path = tmp_path / "pairs.jsonl"
    path.write_text(
        "\r\n\r\n".join(map(json.dumps, rows[1::2] + rows[::2])), encoding="utf-8", newline=""
    )
    dev = tmp_path / "dev.jsonl"
    dev.write_text('{"text":"Reserved development source.","group_id":"dev"}')
    detector = CategoricalFixture()
    result = benchmark_native_jsonl(
        path, detector=detector, development_path=dev, pair_by="group_id"
    )
    assert len(detector.inputs) == len(rows)
    assert result["transitions"] == expected
    assert result["pair_count"] == len(rows) // 2
    assert result["benchmark"] == benchmark_native_jsonl(
        path, detector=CategoricalFixture(), development_path=dev
    )
    assert verify_benchmark(result)["pair_files"] == "not_supplied"
    replay = verify_benchmark(result, native_split=(dev, path))
    assert replay["valid"] and replay["pair_files"] == replay["split_files"] == "verified"
    assert "edited" not in json.dumps(result) and '"h0"' not in json.dumps(result)

    for field, value in (
        ("pair_count", True),
        ("pair_count", result["pair_count"] - 1),
        ("assignment_sha256", "bad"),
        ("transitions", []),
        ("pair_by", []),
        ("benchmark", {"schema": result["schema"]}),
    ):
        assert not verify_benchmark({**result, field: value})["valid"]
    for bad in (-1, True, 1.0, 2000):
        changed = deepcopy(result)
        changed["transitions"]["abstain"]["failed"] = bad
        checked = verify_benchmark(changed, native_split=(dev, path))
        assert not checked["valid"] and checked["pair_files"] == "verified"
    changed = deepcopy(result)
    changed["transitions"]["failed"]["ai_like"] += 1
    changed["transitions"]["failed"]["abstain"] -= 1
    assert not verify_benchmark(changed)["valid"]
    for field, value in (("assignment_sha256", "0" * 64), ("pair_by", "document_id")):
        checked = verify_benchmark({**result, field: value}, native_split=(dev, path))
        assert not checked["valid"] and checked["pair_files"] == "mismatch"


@pytest.mark.parametrize(
    "rows",
    [
        [],
        [("human", "a")],
        [("human", "a"), ("human", "a")],
        [("human", None), ("ai", None)],
        [("human", True), ("ai", "1")],
        [("human", " "), ("ai", " ")],
    ],
)
def test_paired_design_refuses_ambiguous_or_missing_endpoints_before_scoring(tmp_path, rows):
    path = tmp_path / "pairs.jsonl"
    path.write_text(
        "\n".join(
            json.dumps({"label": label, "text": f"abstain {i}", "group_id": key})
            for i, (label, key) in enumerate(rows)
        )
    )
    detector = CategoricalFixture()
    with pytest.raises(DatasetFormatError):
        benchmark_native_jsonl(path, detector=detector, pair_by="group_id", strict=False)
    assert detector.inputs == []


def test_pair_measurement_refuses_file_changed_between_layout_and_scoring(tmp_path, monkeypatch):
    from textforensics import benchmark

    path = tmp_path / "pairs.jsonl"
    rows = [
        {"label": label, "text": f"abstain {label}", "group_id": 0} for label in ("human", "ai")
    ]
    path.write_text("\n".join(map(json.dumps, rows)))
    layout = benchmark._native_pair_layout

    def change_file(*args, **kwargs):
        original = layout(*args, **kwargs)
        path.write_text("\n".join(map(json.dumps, reversed(rows))))
        return original

    monkeypatch.setattr(benchmark, "_native_pair_layout", change_file)
    with pytest.raises(DatasetFormatError, match="differ"):
        benchmark_native_jsonl(path, detector=CategoricalFixture(), pair_by="group_id")


def test_paired_cli_writes_replayable_artifact_and_retains_it_on_invalid_input(tmp_path):
    evaluation, development, output = (
        tmp_path / name for name in ("pairs.jsonl", "dev.jsonl", "out.json")
    )
    rows = [
        {"text": f"Short {label} endpoint", "label": label, "source_document_id": "document"}
        for label in ("human", "ai")
    ]
    evaluation.write_text("\n".join(map(json.dumps, rows)))
    development.write_text('{"text":"Independent."}\n')
    cli = [sys.executable, "-m", "textforensics.cli"]
    measure = [
        *cli,
        "benchmark-native",
        str(evaluation),
        "--development-dataset",
        str(development),
        "--pair-by",
        "source_document_id",
        "-o",
        str(output),
    ]
    subprocess.run(measure, check=True, capture_output=True)
    archived = output.read_bytes()
    assert json.loads(archived)["transitions"]["abstain"]["abstain"] == 1
    verified = subprocess.run(
        [
            *cli,
            "verify",
            "--benchmark",
            str(output),
            "--native-split",
            str(development),
            str(evaluation),
        ],
        check=True,
        capture_output=True,
    )
    assert json.loads(verified.stdout)["benchmark"]["pair_files"] == "verified"
    evaluation.write_text("\n".join(map(json.dumps, [*rows, rows[0]])))
    error = subprocess.run(measure, capture_output=True)
    assert error.returncode != 0 and b"repeats" in error.stderr
    assert output.read_bytes() == archived


def test_native_replay_recomputes_joint_outcomes_even_when_margins_match(tmp_path):
    evaluation, development, output = (
        tmp_path / name for name in ("pairs.jsonl", "dev.jsonl", "out.json")
    )
    rows = [
        {"text": "Short original notes.", "label": "human", "source_document_id": "short"},
        {"text": "Short revised notes.", "label": "ai", "source_document_id": "short"},
        {
            "text": "I wrote the results in the station notebook after reading the two instruments. "
            * 9,
            "label": "human",
            "source_document_id": "long",
        },
        {
            "text": "We counted the samples again before writing the measurements in the station notebook. "
            * 12,
            "label": "ai",
            "source_document_id": "long",
        },
    ]
    evaluation.write_text("\n".join(map(json.dumps, rows)))
    development.write_text('{"text":"Disjoint reference document."}')
    files = (development, evaluation)
    observed = benchmark_native_jsonl(
        evaluation,
        development_path=development,
        pair_by="source_document_id",
        analysis_profile=CANONICAL_LF,
    )
    assert (
        observed["transitions"]["ai_like"]["ai_like"]
        == observed["transitions"]["abstain"]["abstain"]
        == 1
    )
    assert (
        verify_benchmark(observed, native_split=files, rerun_native=True)["native_observations"]
        == "reproduced"
    )
    assert (
        verify_benchmark(observed["benchmark"], native_split=files, rerun_native=True)[
            "native_observations"
        ]
        == "reproduced"
    )
    assert not verify_benchmark(observed, rerun_native=True)["valid"]

    changed = deepcopy(observed)
    changed["transitions"]["ai_like"].update(ai_like=0, abstain=1)
    changed["transitions"]["abstain"].update(ai_like=1, abstain=0)
    assert verify_benchmark(changed, native_split=files)["valid"]
    replay = verify_benchmark(changed, native_split=files, rerun_native=True)
    assert not replay["valid"] and replay["native_observations"] == "mismatch"
    assert replay["split_files"] == replay["pair_files"] == "verified"

    changed = deepcopy(observed)
    changed["benchmark"]["detector_version"] = "historical"
    assert (
        verify_benchmark(changed, native_split=files, rerun_native=True)["native_observations"]
        == "unavailable"
    )
    assert (
        verify_benchmark(observed, native_split=files[::-1], rerun_native=True)[
            "native_observations"
        ]
        == "not_checked"
    )

    output.write_text(json.dumps(observed))
    cli = [
        sys.executable,
        "-m",
        "textforensics.cli",
        "verify",
        "--benchmark",
        str(output),
        "--native-split",
        str(development),
        str(evaluation),
        "--rerun-native",
    ]
    success = subprocess.run(cli, check=True, capture_output=True)
    assert json.loads(success.stdout)["benchmark"]["native_observations"] == "reproduced"
    output.write_text(json.dumps(changed))
    incomplete = subprocess.run(cli, capture_output=True)
    assert incomplete.returncode == 2
    assert json.loads(incomplete.stdout)["benchmark"]["native_observations"] == "unavailable"


def test_original_split_checks_evaluation_labels_and_class_totals(tmp_path):
    development = tmp_path / "development.jsonl"
    development.write_text('{"text":"Unlabelled development source."}\n')
    actual = _dataset(tmp_path, [("human", "A short original."), ("human", "A second original.")])
    measured = benchmark_native_jsonl(actual, development_path=development)
    different = tmp_path / "relabeled.jsonl"
    different.write_text(
        '{"label":"human","text":"A short original."}\n{"label":"ai","text":"A second original."}\n'
    )
    inconsistent = benchmark_native_jsonl(different, development_path=development)
    inconsistent["dataset_sha256"] = measured["dataset_sha256"]
    inconsistent["disjointness_proof"] = measured["disjointness_proof"]
    assert verify_benchmark(inconsistent)["valid"]
    checked = verify_benchmark(inconsistent, native_split=(development, actual))
    assert not checked["valid"] and checked["split_files"] == "mismatch"
    assert any("reference class counts" in error for error in checked["errors"])

    from textforensics.benchmark import prove_disjointness

    actual.write_text(
        '{"text":"A short original."}\n{"label":"human","text":"A second original."}\n'
    )
    proof = prove_disjointness(development, actual).to_dict()
    measured["dataset_sha256"] = proof["evaluation_hash"]
    measured["disjointness_proof"] = proof
    checked = verify_benchmark(measured, native_split=(development, actual))
    assert not checked["valid"] and checked["split_files"] == "mismatch"
    assert any("reference labels" in error for error in checked["errors"])


def test_original_split_refuses_evaluation_bytes_changed_after_group_proof(tmp_path, monkeypatch):
    from textforensics import benchmark

    development = tmp_path / "development.jsonl"
    development.write_text('{"text":"Unlabelled development source."}\n')
    path = _dataset(tmp_path, [("ai", "An edited sentence."), ("human", "A short original.")])
    original = benchmark.benchmark_native_jsonl(path, development_path=development)
    measure_proof = benchmark.prove_disjointness

    def prove_then_change(*args, **kwargs):
        proof = measure_proof(*args, **kwargs)
        path.write_bytes(path.read_bytes().replace(b"short", b"long"))
        return proof

    monkeypatch.setattr(benchmark, "prove_disjointness", prove_then_change)
    report = verify_benchmark(original, native_split=(development, path))
    assert not report["valid"] and report["split_files"] == "mismatch"
    assert "the evaluation file changed while checking reference labels" in report["errors"]
