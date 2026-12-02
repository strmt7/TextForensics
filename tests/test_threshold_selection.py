"""Tests for threshold selection module."""

from __future__ import annotations

import hashlib
import json
import math
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import pytest

from textforensics.benchmark import calibrate_threshold_jsonl
from textforensics.calibration import (
    create_threshold_selection_artifact,
    evaluate_threshold,
    load_threshold_artifact,
    run_calibration_evaluation,
    select_threshold,
    validate_no_contamination,
)
from textforensics.cli import main
from textforensics.detectors import BuiltinHeuristicDetector
from textforensics.probe_metrics import tpr_at_fpr
from textforensics.verify import verify_benchmark, verify_calibration

# Standard test samples
HUMAN_SAMPLE = (
    "I ran this test yesterday. The first result looked odd, "
    "so I changed one cable and wrote down the second result."
)
AI_SAMPLE = (
    "Furthermore, it is important to note that this robust solution "
    "seamlessly unlocks the potential of an ever-evolving landscape."
)


def write_calibration_dataset(path: Path, n_human: int = 5, n_ai: int = 5) -> float:
    """Write a calibration dataset with human-like and AI-like scores."""
    rows = []
    # Human samples with high pattern scores (false positive risk)
    for i in range(n_human):
        rows.append({"label": "human", "text": HUMAN_SAMPLE + f" observation {i}"})
    # AI samples with low pattern scores (higher detection)
    for i in range(n_ai):
        rows.append({"label": "ai", "text": AI_SAMPLE + f" sample {i}"})
    path.write_text(
        "".join(json.dumps(row) + "\n" for row in rows),
        encoding="utf-8",
    )
    return n_human, n_ai


def write_evaluation_dataset(
    path: Path,
    n_human: int = 3,
    n_ai: int = 3,
) -> None:
    """Write an evaluation dataset with different content."""
    rows = []
    for i in range(n_human):
        rows.append({"label": "human", "text": HUMAN_SAMPLE + f" eval {i}"})
    for i in range(n_ai):
        rows.append({"label": "ai", "text": AI_SAMPLE + f" eval {i}"})
    path.write_text(
        "".join(json.dumps(row) + "\n" for row in rows),
        encoding="utf-8",
    )


@pytest.mark.parametrize(
    ("humans", "machines", "target_fpr", "benchmark_point", "selection_point"),
    [
        (
            [0.2, 0.5, 0.7, 0.7, 0.8],
            [0.4, 0.8, 0.8, 0.95],
            0.6,
            (0.8, 0.2, 0.75),
            (0.7, 0.6, 0.75),
        ),
        (
            [0.8, 0.8],
            [0.8, 0.8],
            0.25,
            (math.nextafter(0.8, math.inf), 0.0, 0.0),
            (math.nextafter(0.8, math.inf), 0.0, 0.0),
        ),
    ],
)
def test_threshold_search_counts_ties_and_preserves_each_selection_rule(
    tmp_path, monkeypatch, humans, machines, target_fpr, benchmark_point, selection_point
):
    dataset = tmp_path / "scored.jsonl"
    dataset.write_text(
        "".join(
            json.dumps({"label": label, "text": str(score)}) + "\n"
            for label, scores in (("human", humans), ("ai", machines))
            for score in scores
        ),
        encoding="utf-8",
    )
    monkeypatch.setattr(
        "textforensics.benchmark.analyze_text",
        lambda text, **kwargs: SimpleNamespace(score=float(text)),
    )
    benchmark = calibrate_threshold_jsonl(dataset, target_fpr=target_fpr)
    assert (
        benchmark["recommended_threshold"],
        benchmark["observed_false_positive_rate"],
        benchmark["observed_true_positive_rate"],
    ) == benchmark_point

    selection = select_threshold(dataset, target_fpr=target_fpr)
    assert (selection.threshold, selection.observed_fpr, selection.observed_tpr) == selection_point

    labels = [0] * len(humans) + [1] * len(machines)
    for direction, sign in (("higher_means_ai", 1), ("lower_means_ai", -1)):
        probe = tpr_at_fpr(
            [sign * score for score in humans + machines],
            labels,
            target_fpr=target_fpr,
            direction=direction,
        )
        assert (sign * probe["threshold"], probe["achieved_fpr"], probe["tpr"]) == benchmark_point


class SelectThresholdTests(unittest.TestCase):
    """Tests for select_threshold function."""

    def test_select_threshold_basic(self):
        """Test basic threshold selection."""
        with tempfile.TemporaryDirectory() as tmp:
            cal_path = Path(tmp) / "calibration.jsonl"
            write_calibration_dataset(cal_path)

            result = select_threshold(cal_path, target_fpr=0.05)

            self.assertIsNotNone(result.threshold)
            self.assertTrue(0 < result.threshold <= 1.0)
            self.assertTrue(0 <= result.observed_fpr <= 1.0)
            self.assertTrue(0 <= result.observed_tpr <= 1.0)
            self.assertGreater(result.human_samples, 0)
            self.assertGreater(result.ai_samples, 0)

    def test_select_threshold_tracks_dataset_hash(self):
        """Test that threshold selection records dataset hash."""
        with tempfile.TemporaryDirectory() as tmp:
            cal_path = Path(tmp) / "calibration.jsonl"
            write_calibration_dataset(cal_path)

            result = select_threshold(cal_path, target_fpr=0.05)
            artifact = result.to_dict()

            # The recorded hash should match the file hash
            from textforensics.benchmark import dataset_sha256

            expected_hash = dataset_sha256(cal_path)
            self.assertEqual(artifact["calibration_dataset_hash"], expected_hash)

    def test_select_threshold_invalid_target_fpr(self):
        """Test that invalid target FPR is rejected."""
        with tempfile.TemporaryDirectory() as tmp:
            cal_path = Path(tmp) / "calibration.jsonl"
            write_calibration_dataset(cal_path)

            with self.assertRaises(ValueError):
                select_threshold(cal_path, target_fpr=1.5)

            with self.assertRaises(ValueError):
                select_threshold(cal_path, target_fpr=-0.1)

    def test_select_threshold_missing_label(self):
        """Test that calibration fails with single-class data."""
        with tempfile.TemporaryDirectory() as tmp:
            cal_path = Path(tmp) / "only_ai.jsonl"
            rows = [{"label": "ai", "text": AI_SAMPLE}] * 3
            cal_path.write_text(
                "".join(json.dumps(row) + "\n" for row in rows),
                encoding="utf-8",
            )

            with self.assertRaises(ValueError) as ctx:
                select_threshold(cal_path)

            self.assertIn("human", str(ctx.exception).lower())

    def test_select_threshold_default_version_matches_live_detector(self):
        """Test the default detector version is the live detector's.

        Regression test for the old default "1.0.0", which matched no
        detector: artifacts produced with defaults carried a version
        that benchmark.validate_calibration_artifact would reject.
        The assertion pins the invariant (default == live version),
        not the literal, so it survives a detector version bump.
        """
        from textforensics.detectors import BuiltinHeuristicDetector

        with tempfile.TemporaryDirectory() as tmp:
            cal_path = Path(tmp) / "calibration.jsonl"
            write_calibration_dataset(cal_path)

            result = select_threshold(cal_path, target_fpr=0.05)
            detector = BuiltinHeuristicDetector()

            self.assertEqual(result.detector_version, detector.detector_version)
            self.assertEqual(result.detector_id, detector.detector_id)

    def test_select_threshold_refuses_unrelated_or_stale_detector_identity(self):
        from textforensics.detectors import BuiltinHeuristicDetector

        with tempfile.TemporaryDirectory() as tmp:
            unread = Path(tmp) / "unread.jsonl"
            wrong_id = {"detector_id": "example/other-detector"}
            previous_version = {"detector_version": "0.0.0"}
            for overrides in (wrong_id, previous_version):
                with (
                    self.subTest(overrides=overrides),
                    self.assertRaisesRegex(ValueError, "Threshold selection uses"),
                ):
                    select_threshold(unread, **overrides)

            write_calibration_dataset(unread)
            detector = BuiltinHeuristicDetector()
            result = select_threshold(
                unread, detector_id=detector.detector_id, detector_version=detector.detector_version
            )
            self.assertEqual(result.detector_id, detector.detector_id)
            self.assertEqual(result.detector_version, detector.detector_version)

    def test_select_threshold_respects_target_fpr(self):
        """Test that selected threshold meets target FPR constraint."""
        with tempfile.TemporaryDirectory() as tmp:
            cal_path = Path(tmp) / "calibration.jsonl"
            # Create dataset where we can control FPR
            n_human, n_ai = write_calibration_dataset(cal_path, n_human=10, n_ai=10)

            target_fpr = 0.1
            result = select_threshold(cal_path, target_fpr=target_fpr)

            # Observed FPR should be <= target FPR
            self.assertLessEqual(result.observed_fpr, target_fpr)


class EvaluateThresholdTests(unittest.TestCase):
    """Tests for evaluate_threshold function."""

    def test_evaluate_on_held_out_data(self):
        """Test evaluation on separate data."""
        with tempfile.TemporaryDirectory() as tmp:
            cal_path = Path(tmp) / "calibration.jsonl"
            eval_path = Path(tmp) / "evaluation.jsonl"

            write_calibration_dataset(cal_path)
            write_evaluation_dataset(eval_path)

            # First select threshold
            cal_result = select_threshold(cal_path, target_fpr=0.05)

            # Then evaluate with a verified disjointness proof: only a
            # verified proof may label the run held out (CORE-06).
            from textforensics.benchmark import dataset_sha256, prove_disjointness

            proof = prove_disjointness(cal_path, eval_path)
            self.assertEqual(proof.status, "verified")

            # Then evaluate
            eval_result = evaluate_threshold(
                eval_path,
                cal_result.threshold,
                calibration_dataset_hash=dataset_sha256(cal_path),
                disjointness_proof=proof,
            )
            self.assertEqual(eval_result.evaluation_mode, "held_out")

            self.assertEqual(
                eval_result.tp + eval_result.fp + eval_result.tn + eval_result.fn,
                eval_result.evaluated,
            )
            self.assertTrue(0 <= eval_result.accuracy <= 1)

    def test_evaluate_rejects_same_dataset(self):
        """Test that evaluation rejects same dataset as calibration."""
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "data.jsonl"
            write_calibration_dataset(path)

            cal_result = select_threshold(path, target_fpr=0.05)
            # Use the actual dataset hash, not Python's hash()
            from textforensics.benchmark import dataset_sha256

            same_hash = dataset_sha256(path)

            with self.assertRaises(ValueError) as ctx:
                evaluate_threshold(
                    path,
                    cal_result.threshold,
                    calibration_dataset_hash=same_hash,
                )

            self.assertIn("matches the calibration", str(ctx.exception).lower())

    def test_evaluate_with_allow_same_dataset(self):
        """Test diagnostic evaluation with allow_same_dataset=True."""
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "data.jsonl"
            write_calibration_dataset(path, n_human=3, n_ai=3)  # Match expected 6

            cal_result = select_threshold(path, target_fpr=0.05)

            # This should work with allow_same_dataset
            result = evaluate_threshold(
                path,
                cal_result.threshold,
                calibration_dataset_hash="dummy",
                allow_same_dataset=True,
            )

            self.assertEqual(result.evaluated, 6)  # 3 human + 3 ai


class ValidateNoContaminationTests(unittest.TestCase):
    """Tests for validate_no_contamination function."""

    def test_validate_disjoint_datasets(self):
        """Test validation passes for disjoint datasets."""
        with tempfile.TemporaryDirectory() as tmp:
            cal_path = Path(tmp) / "calibration.jsonl"
            eval_path = Path(tmp) / "evaluation.jsonl"

            write_calibration_dataset(cal_path)
            write_evaluation_dataset(eval_path)

            result = validate_no_contamination(cal_path, eval_path)

            self.assertTrue(result["valid"])
            self.assertFalse(result["contamination_detected"])

    def test_validate_contaminated_datasets(self):
        """Test detection of contaminated datasets."""
        with tempfile.TemporaryDirectory() as tmp:
            cal_path = Path(tmp) / "calibration.jsonl"
            eval_path = Path(tmp) / "evaluation.jsonl"

            # Common sample
            shared = "This is a shared sample text"
            cal_path.write_text(
                json.dumps({"label": "human", "text": shared})
                + "\n"
                + json.dumps({"label": "ai", "text": AI_SAMPLE})
                + "\n",
                encoding="utf-8",
            )
            eval_path.write_text(
                json.dumps({"label": "human", "text": shared})
                + "\n"
                + json.dumps({"label": "ai", "text": AI_SAMPLE})
                + "\n",
                encoding="utf-8",
            )

            result = validate_no_contamination(cal_path, eval_path)

            self.assertFalse(result["valid"])
            self.assertTrue(result["contamination_detected"])

    def test_validate_partial_overlap_is_detected(self):
        """Test detection of partial (single-sample) overlap.

        Regression test for the score-vs-text hashing bug: the old
        implementation hashed float scores on the calibration side
        and raw text on the test side, so partial overlap was never
        detected — only identical files were caught. The two files
        here differ as wholes but share exactly one sample.
        """
        with tempfile.TemporaryDirectory() as tmp:
            cal_path = Path(tmp) / "calibration.jsonl"
            eval_path = Path(tmp) / "evaluation.jsonl"

            shared = "This is a shared sample text that appears in both files"
            cal_path.write_text(
                json.dumps({"label": "human", "text": shared})
                + "\n"
                + json.dumps({"label": "ai", "text": AI_SAMPLE})
                + "\n",
                encoding="utf-8",
            )
            eval_path.write_text(
                json.dumps({"label": "human", "text": shared})
                + "\n"
                + json.dumps({"label": "human", "text": HUMAN_SAMPLE})
                + "\n",
                encoding="utf-8",
            )

            result = validate_no_contamination(cal_path, eval_path)

            self.assertFalse(result["valid"])
            self.assertTrue(result["contamination_detected"])
            self.assertEqual(result["shared_samples"], 1)

    def test_validate_identical_files(self):
        """Test that identical files are flagged as contaminated."""
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "same.jsonl"
            write_calibration_dataset(path)

            result = validate_no_contamination(path, path)

            self.assertFalse(result["valid"])
            self.assertTrue(result["contamination_detected"])

    def test_missing_or_empty_split_has_unknown_disjointness(self):
        with tempfile.TemporaryDirectory() as tmp:
            valid = Path(tmp) / "valid.jsonl"
            missing = Path(tmp) / "missing.jsonl"
            empty = Path(tmp) / "empty.jsonl"
            write_calibration_dataset(valid)
            empty.write_bytes(b"")
            for fit, evaluation in ((valid, missing), (missing, valid), (empty, empty)):
                with self.subTest(fit=fit.name, evaluation=evaluation.name):
                    result = validate_no_contamination(fit, evaluation)
                    self.assertFalse(result["valid"])
                    self.assertFalse(result["contamination_detected"])
                    self.assertEqual(result["disjointness_status"], "unknown")
                    self.assertEqual(result["proof"]["group_overlap_count"], -1)
                    self.assertTrue(result["warning"])

    def test_changed_file_cannot_supply_hashes_for_the_earlier_split_proof(self):
        from textforensics.benchmark import prove_disjointness

        with tempfile.TemporaryDirectory() as tmp:
            fit = Path(tmp) / "fit.jsonl"
            evaluation = Path(tmp) / "evaluation.jsonl"
            rows = [{"label": "human", "text": HUMAN_SAMPLE}]
            fit.write_text(json.dumps(rows[0]) + "\n", encoding="utf-8")
            rows.append({"label": "ai", "text": AI_SAMPLE})
            evaluation.write_text("".join(json.dumps(row) + "\n" for row in rows), encoding="utf-8")

            def check_then_change(*args, **kwargs):
                proof = prove_disjointness(*args, **kwargs)
                evaluation.write_text(
                    json.dumps({"label": "human", "text": "A different field note."}) + "\n",
                    encoding="utf-8",
                )
                return proof

            with patch(
                "textforensics.calibration.prove_disjointness", side_effect=check_then_change
            ):
                result = validate_no_contamination(fit, evaluation)

            self.assertTrue(result["contamination_detected"])
            self.assertEqual(result["shared_samples"], 1)
            self.assertEqual(result["shared_hashes"], [])
            self.assertIn("changed after the split check", result["warning"])


class RunCalibrationEvaluationTests(unittest.TestCase):
    """Tests for run_calibration_evaluation pipeline."""

    def test_full_pipeline_success(self):
        """Test full calibration and evaluation pipeline."""
        with tempfile.TemporaryDirectory() as tmp:
            cal_path = Path(tmp) / "calibration.jsonl"
            eval_path = Path(tmp) / "evaluation.jsonl"

            write_calibration_dataset(cal_path)
            write_evaluation_dataset(eval_path)

            result = run_calibration_evaluation(
                cal_path,
                eval_path,
                target_fpr=0.05,
            )

            self.assertIn("calibration_result", result)
            self.assertIn("evaluation_result", result)
            self.assertIn("validation", result)

            cal_result = result["calibration_result"]
            self.assertIn("threshold", cal_result)
            self.assertIn("calibration_dataset_hash", cal_result)

            eval_result = result["evaluation_result"]
            self.assertIn("test_dataset_hash", eval_result)
            self.assertEqual(eval_result["evaluation_mode"], "held_out")

    def test_full_pipeline_accepts_identical_files_only_for_diagnostics(self):
        with tempfile.TemporaryDirectory() as tmp:
            calibration = Path(tmp) / "identical.jsonl"
            write_calibration_dataset(calibration)
            with self.assertRaisesRegex(ValueError, "Contamination detected"):
                run_calibration_evaluation(calibration, calibration)

            result = run_calibration_evaluation(calibration, calibration, diagnostic=True)
            evaluation = result["evaluation_result"]
            self.assertEqual(evaluation["evaluation_mode"], "diagnostic")
            self.assertTrue(evaluation["contamination_detected"])
            self.assertEqual(evaluation["disjointness_status"], "contaminated")
            self.assertEqual(evaluation["training_hash"], evaluation["evaluation_hash"])

    def test_full_pipeline_rejects_contamination(self):
        """Test pipeline rejects contaminated data."""
        with tempfile.TemporaryDirectory() as tmp:
            cal_path = Path(tmp) / "calibration.jsonl"
            eval_path = Path(tmp) / "evaluation.jsonl"

            # Same content in both
            shared = "Same content in both datasets"
            cal_path.write_text(
                json.dumps({"label": "human", "text": shared}) + "\n",
                encoding="utf-8",
            )
            eval_path.write_text(
                json.dumps({"label": "human", "text": shared}) + "\n",
                encoding="utf-8",
            )

            with self.assertRaises(ValueError) as ctx:
                run_calibration_evaluation(cal_path, eval_path)

            self.assertIn("contamination", str(ctx.exception).lower())


class ArtifactSerializationTests(unittest.TestCase):
    """Tests for threshold artifact serialization."""

    def test_load_invalid_artifact_type(self):
        """Test that non-object artifacts are rejected."""
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "artifact.json"
            path.write_text("[]", encoding="utf-8")

            with self.assertRaises(ValueError):
                load_threshold_artifact(path)

    def test_load_artifact_missing_fields(self):
        """Test that artifacts missing required fields are rejected."""
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "artifact.json"
            path.write_text(json.dumps({"name": "test"}), encoding="utf-8")

            with self.assertRaises(ValueError):
                load_threshold_artifact(path)

    def test_load_valid_artifact(self):
        """Test loading a valid threshold artifact."""
        with tempfile.TemporaryDirectory() as tmp:
            cal_path = Path(tmp) / "cal.jsonl"
            write_calibration_dataset(cal_path)

            # Create artifact
            result = select_threshold(cal_path, target_fpr=0.05)
            artifact_path = Path(tmp) / "artifact.json"
            create_threshold_selection_artifact(result, artifact_path)

            # Load and verify
            loaded = load_threshold_artifact(artifact_path)
            self.assertEqual(loaded["threshold"], result.threshold)
            self.assertEqual(
                loaded["calibration_dataset_hash"],
                result.calibration_dataset_hash,
            )

    def test_create_artifact_file(self):
        """Test creating artifact file."""
        with tempfile.TemporaryDirectory() as tmp:
            cal_path = Path(tmp) / "cal.jsonl"
            write_calibration_dataset(cal_path)

            result = select_threshold(cal_path, target_fpr=0.05)
            artifact_path = Path(tmp) / "artifact.json"

            created = create_threshold_selection_artifact(result, artifact_path)
            self.assertEqual(created, artifact_path)
            self.assertTrue(artifact_path.exists())

    def test_failed_threshold_save_preserves_prior_artifact(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            dataset = root / "cal.jsonl"
            write_calibration_dataset(dataset)
            result = select_threshold(dataset, target_fpr=0.05)
            target = create_threshold_selection_artifact(result, root / "threshold.json")
            previous = target.read_bytes()

            with (
                patch("textforensics.atomic_io.os.replace", side_effect=OSError("publish failed")),
                self.assertRaisesRegex(OSError, "publish failed"),
            ):
                create_threshold_selection_artifact(result, target)
            self.assertEqual(target.read_bytes(), previous)
            self.assertEqual(set(root.iterdir()), {dataset, target})


class ThresholdTrackingTests(unittest.TestCase):
    """Tests for data usage tracking."""

    def test_calibration_vs_evaluation_data_tracking(self):
        """Test that calibration and evaluation data are tracked separately."""
        with tempfile.TemporaryDirectory() as tmp:
            cal_path = Path(tmp) / "calibration.jsonl"
            eval_path = Path(tmp) / "evaluation.jsonl"

            write_calibration_dataset(cal_path, n_human=10, n_ai=10)
            write_evaluation_dataset(eval_path, n_human=5, n_ai=5)

            # Select threshold (uses calibration data)
            cal_result = select_threshold(cal_path, target_fpr=0.05)
            artifact = cal_result.to_dict()

            # Verify it records calibration dataset hash
            self.assertEqual(len(artifact["calibration_dataset_hash"]), 64)

            # Evaluate (uses test data)
            eval_result = evaluate_threshold(
                eval_path,
                cal_result.threshold,
                calibration_dataset_hash=cal_result.calibration_dataset_hash,
            )

            # Verify it records test dataset hash
            self.assertEqual(len(eval_result.test_dataset_hash), 64)
            # And that they're different
            self.assertNotEqual(eval_result.test_dataset_hash, eval_result.calibration_dataset_hash)


class ThresholdSelectionResultTests(unittest.TestCase):
    """Tests for ThresholdSelectionResult edge cases."""

    def test_to_dict_with_warning(self):
        """Test to_dict includes warning when present."""
        from textforensics.calibration import ThresholdSelectionResult

        result = ThresholdSelectionResult(
            threshold=0.5,
            observed_fpr=0.01,
            observed_tpr=0.8,
            target_fpr=0.01,
            human_samples=10,
            ai_samples=10,
            detector_id="test",
            detector_version="1.0",
            calibration_dataset_hash="a" * 64,
            warning="Custom warning message",
        )
        artifact = result.to_dict()
        self.assertEqual(artifact["warning"], "Custom warning message")


class ValidateNoContaminationEdgeCasesTests(unittest.TestCase):
    """Tests for validate_no_contamination edge cases."""

    def test_validate_identical_files(self):
        """Test that identical files are flagged as contaminated."""
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "same.jsonl"
            write_calibration_dataset(path)

            result = validate_no_contamination(path, path)

            self.assertFalse(result["valid"])
            self.assertTrue(result["contamination_detected"])
            self.assertEqual(result["shared_samples"], -1)


class ComputeSampleHashesTests(unittest.TestCase):
    """Tests for benchmark._compute_sample_hashes (lenient reading).

    The contamination gate depends on this helper's lenient JSONL
    reading (strict=False skips bad lines instead of raising). These
    tests previously covered the deleted threshold-side helper
    _get_test_samples; they now cover the canonical implementation.
    """

    def test_compute_sample_hashes_with_empty_lines(self):
        """Test _compute_sample_hashes skips empty lines."""
        from textforensics.benchmark import _compute_sample_hashes

        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "test.jsonl"
            path.write_text(
                '{"label": "human", "text": "sample 1"}\n\n{"label": "ai", "text": "sample 2"}\n',
                encoding="utf-8",
            )

            hashes, count = _compute_sample_hashes(path, strict=False)
            self.assertEqual(count, 2)
            self.assertEqual(len(hashes), 2)

    def test_compute_sample_hashes_skips_invalid_json(self):
        """Test _compute_sample_hashes skips invalid JSON lines."""
        from textforensics.benchmark import _compute_sample_hashes

        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "test.jsonl"
            path.write_text(
                '{"label": "human", "text": "sample 1"}\ninvalid json\n{"label": "ai", "text": "sample 2"}\n',
                encoding="utf-8",
            )

            hashes, count = _compute_sample_hashes(path, strict=False)
            self.assertEqual(count, 2)
            self.assertEqual(len(hashes), 2)

    def test_compute_sample_hashes_skips_non_dict(self):
        """Test _compute_sample_hashes skips non-dict JSON."""
        from textforensics.benchmark import _compute_sample_hashes

        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "test.jsonl"
            path.write_text(
                '"just a string"\n{"label": "human", "text": "sample 1"}\n',
                encoding="utf-8",
            )

            hashes, count = _compute_sample_hashes(path, strict=False)
            self.assertEqual(count, 1)
            self.assertEqual(len(hashes), 1)

    def test_compute_sample_hashes_counts_label_only_row_as_empty_text(self):
        """Test a labelled row without text hashes as empty text.

        Unlike the deleted _get_test_samples (which skipped rows
        without a text field), _compute_sample_hashes hashes
        {"text": ""} for a labelled row with no text. The count is
        what the contamination gate uses, and both sides hash the
        same way, so a text-less row can only match another text-less
        row.
        """
        from textforensics.benchmark import _compute_sample_hashes

        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "test.jsonl"
            path.write_text(
                '{"label": "human"}\n{"label": "human", "text": "sample 1"}\n',
                encoding="utf-8",
            )

            hashes, count = _compute_sample_hashes(path, strict=False)
            self.assertEqual(count, 2)
            self.assertEqual(len(hashes), 2)


class LoadThresholdArtifactTests(unittest.TestCase):
    """Tests for load_threshold_artifact edge cases."""

    def test_load_artifact_non_finite_threshold(self):
        """Test artifact with non-finite threshold is rejected."""
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "artifact.json"
            path.write_text(
                json.dumps(
                    {
                        "schema": "textforensics.threshold-selection/v1",
                        "threshold": float("inf"),
                        "calibration_dataset_hash": "a" * 64,
                    }
                ),
                encoding="utf-8",
            )

            with self.assertRaises(ValueError) as ctx:
                load_threshold_artifact(path)

            self.assertIn("finite", str(ctx.exception).lower())


class RunCalibrationEvaluationEdgeCases(unittest.TestCase):
    """Tests for run_calibration_evaluation edge cases."""

    def test_run_calibration_evaluation_with_strict_false(self):
        """Test run_calibration_evaluation with strict=False."""
        with tempfile.TemporaryDirectory() as tmp:
            cal_path = Path(tmp) / "calibration.jsonl"
            eval_path = Path(tmp) / "evaluation.jsonl"

            # Create datasets with some invalid lines
            cal_path.write_text(
                '{"label": "human", "text": "sample 1"}\ninvalid\n{"label": "ai", "text": "sample 2"}\n',
                encoding="utf-8",
            )
            eval_path.write_text(
                '{"label": "human", "text": "eval 1"}\n{"label": "ai", "text": "eval 2"}\n',
                encoding="utf-8",
            )

            with self.assertRaisesRegex(ValueError, "Disjointness could not be verified"):
                run_calibration_evaluation(cal_path, eval_path, target_fpr=0.5, strict=False)
            result = run_calibration_evaluation(
                cal_path,
                eval_path,
                target_fpr=0.5,  # High target to ensure threshold found
                strict=False,
                diagnostic=True,
            )

            self.assertEqual(result["calibration_result"]["human_samples"], 1)
            self.assertEqual(result["evaluation_result"]["evaluated"], 2)
            self.assertEqual(result["evaluation_result"]["evaluation_mode"], "diagnostic")
            self.assertEqual(result["validation"]["disjointness_status"], "unknown")


def test_threshold_selection_fit_counts_policy_and_skipped_row(monkeypatch, tmp_path):
    rows = [("human", 0.6), ("ai", 0.8), ("human", 0.2), ("ai", 0.6)]
    monkeypatch.setattr(
        "textforensics.calibration._load_scores", lambda *a, **kw: (rows, 3, "a" * 64)
    )
    fit = select_threshold("train.jsonl", target_fpr=0.5)
    v1 = fit.to_dict()
    assert v1["schema"] == "textforensics.threshold-selection/v1"
    assert "selection_policy" not in v1
    assert verify_calibration(v1)["valid"]
    v2 = fit.to_dict(result_version=2)
    assert (v2["threshold"], v2["false_positives"], v2["true_positives"], v2["skipped"]) == (
        0.6,
        1,
        2,
        3,
    )
    assert v2["operating_point"] == {
        "detector_id": BuiltinHeuristicDetector.detector_id,
        "detector_version": BuiltinHeuristicDetector.detector_version,
        "score_direction": "higher_means_ai",
        "positive_rule": "score_gte_threshold",
    }
    assert v2["selection_policy"]["tie_break"] == "lowest_threshold"
    assert verify_calibration(v2)["valid"]
    assert not verify_calibration({**v2, "calibration_dataset_hash": "f" * 64})["valid"]

    for fields, invalid_check in (
        ({"false_positives": 0}, "false_positives"),
        ({"true_positives": True}, "true_positives"),
        ({"target_false_positive_rate": 0.49}, "target_met"),
        ({"created_at_utc": "an unspecified time"}, "created_at_utc"),
        ({"threshold": 10}, "builtin_fit"),
        ({"skipped": -1}, "skipped"),
        (
            {"operating_point": {**v2["operating_point"], "detector_version": "other"}},
            "operating_point",
        ),
        (
            {"selection_policy": {**v2["selection_policy"], "tie_break": "highest_threshold"}},
            "selection_policy",
        ),
    ):
        changed = {**v2, **fields}
        del changed["calibration_record_hash"]
        encoded = json.dumps(
            changed, sort_keys=True, separators=(",", ":"), ensure_ascii=False
        ).encode()
        changed["calibration_record_hash"] = hashlib.sha256(encoded).hexdigest()
        verified = verify_calibration(changed)
        assert verified["checks"]["calibration_record_hash"]
        assert not verified["valid"] and not verified["checks"][invalid_check]
        path = tmp_path / "altered.json"
        path.write_text(json.dumps(changed), encoding="utf-8")
        with pytest.raises(ValueError, match=invalid_check):
            load_threshold_artifact(path)
    with pytest.raises(ValueError, match="measured fit counts"):
        replace(fit, false_positives=None).to_dict(result_version=2)
    with pytest.raises(ValueError, match="scorer identity"):
        replace(fit, detector_id="different").to_dict(result_version=2)


def test_both_cli_threshold_artifacts_load_and_verify(tmp_path, monkeypatch, capsys):
    data = tmp_path / "fit.jsonl"
    write_calibration_dataset(data)
    out = tmp_path / "fit.json"
    for command in (
        ["calibrate"],
        ["select-threshold"],
        ["select-threshold", "--result-version", "2"],
    ):
        argv = ["textforensics", *command, str(data), "--output", str(out)]
        monkeypatch.setattr("sys.argv", argv)
        assert main() == 0
        capsys.readouterr()
        emitted = json.loads(out.read_text(encoding="utf-8"))
        assert load_threshold_artifact(out) == emitted
        assert verify_calibration(emitted)["valid"]
        monkeypatch.setattr("sys.argv", ["textforensics", "verify", "--calibration", str(out)])
        assert main() == 0
        assert json.loads(capsys.readouterr().out)["overall_valid"]

    evaluation = tmp_path / "eval.jsonl"
    write_evaluation_dataset(evaluation)
    assert run_calibration_evaluation(data, evaluation, result_version=2)["calibration_result"][
        "schema"
    ].endswith("/v1")
    run = run_calibration_evaluation(data, evaluation, result_version=2, selection_version=2)
    assert run["calibration_result"]["schema"] == "textforensics.threshold-selection/v2"
    assert (
        run["calibration_result"]["operating_point"] == run["evaluation_result"]["operating_point"]
    )
    assert (
        run["calibration_result"]["calibration_dataset_hash"]
        == hashlib.sha256(data.read_bytes()).hexdigest()
    )
    assert (
        run["evaluation_result"]["test_dataset_hash"]
        == hashlib.sha256(evaluation.read_bytes()).hexdigest()
    )


def test_benchmark_threshold_field_aliases_preserve_archives_and_reject_conflicts(tmp_path):
    path = tmp_path / "legacy.json"
    old = {
        "schema": "textforensics.calibration/v1",
        "threshold": 0.25,
        "calibration_dataset_hash": "a" * 64,
    }
    path.write_text(json.dumps(old), encoding="utf-8")
    assert load_threshold_artifact(path) == old
    compatible = {**old, "recommended_threshold": 0.25, "calibration_dataset_sha256": "a" * 64}
    path.write_text(json.dumps(compatible), encoding="utf-8")
    assert load_threshold_artifact(path) == compatible
    for changed_key, changed_value in (
        ("recommended_threshold", 0.5),
        ("calibration_dataset_sha256", "b" * 64),
    ):
        path.write_text(json.dumps({**compatible, changed_key: changed_value}), encoding="utf-8")
        with pytest.raises(ValueError, match="disagrees"):
            load_threshold_artifact(path)


def test_evaluation_result_v2_reports_unknown_fpr_and_replays_both_versions(tmp_path):
    dataset = tmp_path / "ai-only.jsonl"
    write_evaluation_dataset(dataset, n_human=0, n_ai=3)
    with dataset.open("a", encoding="utf-8") as handle:
        handle.write("omitted invalid row\n")
    result = evaluate_threshold(dataset, threshold=0.5, strict=False)

    legacy = result.to_dict()
    assert legacy["schema"] == "textforensics.evaluation-result/v1"
    assert legacy["false_positive_rate"] == 0.0
    assert "operating_point" not in legacy
    assert verify_benchmark(legacy)["valid"]

    v2 = json.loads(json.dumps(result.to_dict(result_version=2), allow_nan=False))
    assert v2["schema"] == "textforensics.evaluation-result/v2"
    assert v2["evaluation_mode"] == "diagnostic"
    assert v2["skipped"] == 1
    assert v2["denominators"]["decisions"] == 3
    assert v2["denominators"]["ai"] == 3
    assert v2["denominators"]["human"] == 0
    assert v2["false_positive_rate"] is None
    assert v2["specificity"] is None
    assert v2["operating_point"] == {
        "detector_id": BuiltinHeuristicDetector.detector_id,
        "detector_version": BuiltinHeuristicDetector.detector_version,
        "score_direction": "higher_means_ai",
        "positive_rule": "score_gte_threshold",
    }
    assert verify_benchmark(v2)["recomputed_metrics"]["false_positive_rate"] is None
    assert verify_benchmark(v2)["valid"]
    assert not verify_benchmark({**v2, "false_positive_rate": 0.0})["valid"]
    assert not verify_benchmark({**v2, "skipped": -1})["valid"]

    with pytest.raises(ValueError, match="version must be 1 or 2"):
        result.to_dict(result_version=True)
    invalid = replace(result, detector_id=" ", skipped=0)
    assert invalid == result
    assert repr(invalid) == repr(result)
    with pytest.raises(ValueError, match="requires the observed detector identity"):
        invalid.to_dict(result_version=2)


def test_v2_held_out_result_is_verified_through_the_cli(tmp_path, monkeypatch, capsys):
    train = tmp_path / "fit.jsonl"
    evaluation = tmp_path / "eval.jsonl"
    write_calibration_dataset(train)
    write_evaluation_dataset(evaluation, n_human=0, n_ai=3)
    run = run_calibration_evaluation(train, evaluation, result_version=2)
    result = run["evaluation_result"]
    assert result["evaluation_mode"] == "held_out"
    assert result["training_hash"] == result["calibration_dataset_hash"]
    assert result["evaluation_hash"] == result["test_dataset_hash"]
    assert result["false_positive_rate"] is None

    artifact = tmp_path / "evaluation.json"
    artifact.write_text(json.dumps(result, allow_nan=False), encoding="utf-8")
    monkeypatch.setattr("sys.argv", ["textforensics", "verify", "--benchmark", str(artifact)])
    assert main() == 0
    assert json.loads(capsys.readouterr().out)["overall_valid"]

    for changed in (
        {"evaluation_hash": result["training_hash"]},
        {"overlap_count": False},
        {"disjointness_status": "unknown"},
        {"evaluation_mode": "unrecognized"},
        {"operating_point": {**result["operating_point"], "score_direction": "lower_means_ai"}},
        {"operating_point": {**result["operating_point"], "detector_version": None}},
    ):
        verified = verify_benchmark({**result, **changed})
        assert not verified["valid"], changed
        assert verified["errors"], changed


if __name__ == "__main__":
    unittest.main()
