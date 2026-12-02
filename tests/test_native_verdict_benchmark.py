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
