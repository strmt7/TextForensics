from __future__ import annotations

import json
import math
import os
import sys
import tempfile
import unittest
from copy import deepcopy
from pathlib import Path
from typing import Any

# Ensure the package root is importable.
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

from textforensics.detectors import BuiltinHeuristicDetector
from textforensics.observatory import (
    DriftAlert,
    DriftObservatory,
    _distribution_summary,
    _index_by_sample,
    _is_human_sample,
    _now_iso,
    _percentile,
    _records_by_detector,
    _round,
    _unique_scalars,
    filter_alerts,
    generate_drift_alerts,
    summarize_alerts,
)

CORPUS_PATH = Path(__file__).resolve().parents[1] / "src/textforensics/data/drift_corpus.json"


def _baseline_snapshot(
    sample_ids: list[str],
    *,
    detector_id: str = "test-detector",
    detector_version: str = "1.0.0",
    detector_family: str = "stylometric-heuristic",
    execution: str = "local",
    score: float = 0.5,
    verdict: str = "ai_like",
    threshold: float | None = 0.5,
    supported_languages: list[str] | None = None,
    min_words: int | None = None,
    calibration_id: str | None = None,
    calibrated_ai_probability: float | None = None,
    provider_version: str | None = None,
    snapshot_id: str | None = None,
    label: str | None = None,
) -> dict[str, Any]:
    records: list[dict[str, Any]] = []
    for sid in sample_ids:
        record: dict[str, Any] = {
            "sample_id": sid,
            "score": score,
            "score_semantics": "higher_means_more_machine_like; uncalibrated pattern score",
            "verdict": verdict,
            "detector_id": detector_id,
            "detector_version": detector_version,
            "detector_family": detector_family,
            "execution": execution,
            "threshold": threshold,
            "supported_languages": supported_languages or ["en"],
            "min_words": min_words,
            "observed_at": _now_iso(),
        }
        if calibrated_ai_probability is not None:
            record["calibrated_ai_probability"] = calibrated_ai_probability
        if calibration_id is not None:
            record["calibration_id"] = calibration_id
        if provider_version is not None:
            record["provider_version"] = provider_version
        records.append(record)
    return {
        "schema": "textforensics.drift-snapshot/v1",
        "snapshot_id": snapshot_id or "baseline",
        "taken_at": "2025-01-01T00:00:00+00:00",
        "corpus_sha256": None,  # filled in by the observatory
        "label": label,
        "detector_ids": [detector_id],
        "record_count": len(records),
        "failure_count": 0,
        "records": records,
        "failures": [],
    }


def _make_snapshot(
    sample_ids: list[str],
    detector_id: str = "test-detector",
    **kwargs: Any,
) -> dict[str, Any]:
    return _baseline_snapshot(sample_ids, detector_id=detector_id, **kwargs)


# ─── utility helpers ──────────────────────────────────────────────


class UtilityTests(unittest.TestCase):
    def test_distribution_summary_empty(self):
        summary = _distribution_summary([])
        self.assertEqual(summary["n"], 0)
        self.assertIsNone(summary["mean"])

    def test_distribution_summary_single_value(self):
        summary = _distribution_summary([0.5])
        self.assertEqual(summary["n"], 1)
        self.assertAlmostEqual(summary["mean"], 0.5)
        self.assertAlmostEqual(summary["stdev"], 0.0)

    def test_distribution_summary_multiple_values(self):
        values = [0.1, 0.3, 0.5, 0.7, 0.9]
        summary = _distribution_summary(values)
        self.assertEqual(summary["n"], 5)
        self.assertAlmostEqual(summary["median"], 0.5)
        self.assertEqual(summary["min"], 0.1)
        self.assertEqual(summary["max"], 0.9)

    def test_distribution_summary_ignores_non_finite(self):
        summary = _distribution_summary([0.1, float("nan"), 0.9])
        self.assertEqual(summary["n"], 2)
        self.assertEqual(summary["min"], 0.1)
        self.assertEqual(summary["max"], 0.9)

    def test_percentile_single_value(self):
        self.assertAlmostEqual(_percentile([1.0], 0.5), 1.0)

    def test_percentile_empty(self):
        self.assertIsNone(_percentile([], 0.5))

    def test_percentile_middle(self):
        values = [10.0, 20.0, 30.0, 40.0, 50.0]
        self.assertAlmostEqual(_percentile(values, 0.5), 30.0)

    def test_round_finite(self):
        self.assertAlmostEqual(_round(0.123456789), 0.123457)

    def test_round_none(self):
        self.assertIsNone(_round(None))

    def test_round_infinite_returns_none(self):
        self.assertIsNone(_round(float("inf")))

    def test_unique_scalars(self):
        result = _unique_scalars([2, 1, 1, 3, None])
        self.assertEqual(result, [None, 1, 2, 3])

    def test_is_human_sample_true(self):
        self.assertTrue(_is_human_sample({"label": "human"}))

    def test_is_human_sample_false(self):
        self.assertFalse(_is_human_sample({"label": "ai"}))

    def test_is_human_sample_unknown(self):
        self.assertFalse(_is_human_sample({}))

    def test_records_by_detector(self):
        snapshot = {
            "records": [
                {"detector_id": "a", "sample_id": "s1"},
                {"detector_id": "b", "sample_id": "s1"},
                {"detector_id": "a", "sample_id": "s2"},
            ]
        }
        groups = _records_by_detector(snapshot)
        self.assertEqual(len(groups["a"]), 2)
        self.assertEqual(len(groups["b"]), 1)

    def test_index_by_sample(self):
        records = [
            {"sample_id": "s1", "score": 0.3},
            {"sample_id": "s2", "score": 0.7},
        ]
        index = _index_by_sample(records)
        self.assertAlmostEqual(index["s1"]["score"], 0.3)
        self.assertAlmostEqual(index["s2"]["score"], 0.7)

    def test_index_by_sample_rejects_duplicate(self):
        records = [
            {"sample_id": "s1", "score": 0.3},
            {"sample_id": "s1", "score": 0.7},
        ]
        with self.assertRaises(ValueError):
            _index_by_sample(records)


# ─── corpus loading ──────────────────────────────────────────────


class CorpusLoadingTests(unittest.TestCase):
    def test_load_from_file(self):
        obs = DriftObservatory(corpus_path=CORPUS_PATH)
        self.assertGreater(len(obs.samples), 20)
        for sample in obs.samples.values():
            self.assertIsNotNone(sample.sample_id)
            self.assertIsNotNone(sample.text_sha256)
            self.assertIsNotNone(sample.metadata)

    def test_load_from_dict_corpus(self):
        corpus = {
            "schema": "textforensics.drift-corpus/v1",
            "samples": [
                {
                    "id": "s1",
                    "text_sha256": "a" * 64,
                    "metadata": {"label": "human", "domain": "general"},
                },
                {
                    "id": "s2",
                    "text_sha256": "b" * 64,
                    "metadata": {"label": "ai", "domain": "tech"},
                },
            ],
        }
        obs = DriftObservatory(corpus=corpus)
        self.assertEqual(len(obs.samples), 2)

    def test_load_from_list_corpus(self):
        samples = [
            {
                "id": "s1",
                "text_sha256": "a" * 64,
                "metadata": {},
            },
        ]
        obs = DriftObservatory(corpus=samples)
        self.assertEqual(len(obs.samples), 1)

    def test_load_empty_corpus(self):
        obs = DriftObservatory(corpus={"schema": "textforensics.drift-corpus/v1", "samples": []})
        self.assertEqual(len(obs.samples), 0)

    def test_hash_mismatch_raises(self):
        corpus = {
            "samples": [
                {
                    "id": "s1",
                    "text_sha256": "wrong" * 21 + "a",
                    "text": "hello world",
                    "metadata": {},
                },
            ]
        }
        with self.assertRaises(ValueError):
            DriftObservatory(corpus=corpus)

    def test_duplicate_sample_id_raises(self):
        corpus = {
            "samples": [
                {"id": "s1", "text_sha256": "a" * 64, "metadata": {}},
                {"id": "s1", "text_sha256": "b" * 64, "metadata": {}},
            ]
        }
        with self.assertRaises(ValueError):
            DriftObservatory(corpus=corpus)

    def test_missing_sample_id_raises(self):
        corpus = {
            "samples": [
                {"text_sha256": "a" * 64, "metadata": {}},
            ]
        }
        with self.assertRaises(ValueError):
            DriftObservatory(corpus=corpus)

    def test_text_sha256_derived_from_text(self):
        corpus = {
            "samples": [
                {
                    "id": "s1",
                    "text": "hello world",
                    "metadata": {},
                },
            ]
        }
        obs = DriftObservatory(corpus=corpus)
        # SHA256 of "hello world" is known
        expected = "b94d27b9934d3e08a52e52d7da7dabfac484efe37a5380ee9088f7ace2efcde9"
        self.assertEqual(obs.samples["s1"].text_sha256, expected)

    def test_corpus_hash_is_deterministic(self):
        obs1 = DriftObservatory(corpus_path=CORPUS_PATH)
        obs2 = DriftObservatory(corpus_path=CORPUS_PATH)
        self.assertEqual(obs1.corpus_sha256, obs2.corpus_sha256)


# ─── snapshot creation ──────────────────────────────────────────


class SnapshotCreationTests(unittest.TestCase):
    def setUp(self):
        self.corpus = {
            "samples": [
                {
                    "id": f"sample-{i:02d}",
                    "text": f"This is sample text number {i} that is long enough to trigger analysis. It has more than enough words to meet minimum length requirements for drift tracking.",
                    "metadata": {"label": "human" if i % 2 == 0 else "ai", "domain": "general"},
                }
                for i in range(1, 7)
            ]
        }
        self.detector = BuiltinHeuristicDetector()
        self.obs = DriftObservatory(corpus=self.corpus)

    def test_take_snapshot_creates_snapshot(self):
        snapshot = self.obs.take_snapshot(
            detectors=[self.detector],
            taken_at="2025-06-01T00:00:00+00:00",
            snapshot_id="test-snap",
        )
        self.assertIn("schema", snapshot)
        self.assertEqual(snapshot["snapshot_id"], "test-snap")
        self.assertGreater(snapshot["record_count"], 0)

    def test_take_snapshot_records_in_memory(self):
        self.obs.take_snapshot(detectors=[self.detector], snapshot_id="s1")
        self.assertEqual(len(self.obs.snapshots), 1)

    def test_take_snapshot_multiple(self):
        self.obs.take_snapshot(detectors=[self.detector], snapshot_id="s1")
        self.obs.take_snapshot(detectors=[self.detector], snapshot_id="s2")
        self.assertEqual(len(self.obs.snapshots), 2)

    def test_empty_corpus_snapshot(self):
        obs = DriftObservatory(corpus={"samples": []})
        snapshot = obs.take_snapshot(detector_ids=[])
        self.assertEqual(snapshot["record_count"], 0)

    def test_snapshot_has_corpus_hash(self):
        self.obs.take_snapshot(detectors=[self.detector])
        self.assertEqual(
            self.obs.snapshots[0]["corpus_sha256"],
            self.obs.corpus_sha256,
        )

    def test_snapshot_from_observations_manual(self):
        sample_ids = list(self.obs.samples.keys())
        observations = [
            {
                "sample_id": sid,
                "score": 0.5,
                "verdict": "ai_like",
                "detector_id": "manual-detector",
                "detector_version": "1.0",
                "detector_family": "manual",
                "execution": "local",
            }
            for sid in sample_ids
        ]
        snapshot = self.obs.snapshot_from_observations(observations)
        self.assertEqual(snapshot["record_count"], len(sample_ids))

    def test_snapshot_from_observations_with_failures(self):
        sample_ids = list(self.obs.samples.keys())[:2]
        observations = [
            {
                "sample_id": sid,
                "score": 0.5,
                "verdict": "ai_like",
                "detector_id": "test",
                "detector_version": "1.0",
                "detector_family": "test",
                "execution": "local",
            }
            for sid in sample_ids
        ]
        failures = [
            {
                "sample_id": sid,
                "text_sha256": self.obs.samples[sid].text_sha256,
                "detector_id": "test",
                "error_type": "Timeout",
            }
            for sid in sample_ids
        ]
        snapshot = self.obs.snapshot_from_observations(observations, failures=failures)
        self.assertEqual(snapshot["failure_count"], len(sample_ids))

    def test_snapshot_observation_validation_unknown_sample(self):
        with self.assertRaises(ValueError):
            self.obs.snapshot_from_observations(
                [
                    {
                        "sample_id": "unknown-999",
                        "score": 0.5,
                        "verdict": "ai_like",
                        "detector_id": "test",
                        "detector_version": "1.0",
                        "detector_family": "test",
                        "execution": "local",
                    }
                ]
            )

    def test_snapshot_observation_validation_bad_verdict(self):
        sample_id = list(self.obs.samples.keys())[0]
        with self.assertRaises(ValueError):
            self.obs.snapshot_from_observations(
                [
                    {
                        "sample_id": sample_id,
                        "score": 0.5,
                        "verdict": "bad_verdict",
                        "detector_id": "test",
                        "detector_version": "1.0",
                        "detector_family": "test",
                        "execution": "local",
                    }
                ]
            )

    def test_snapshot_observation_validation_bad_execution(self):
        sample_id = list(self.obs.samples.keys())[0]
        with self.assertRaises(ValueError):
            self.obs.snapshot_from_observations(
                [
                    {
                        "sample_id": sample_id,
                        "score": 0.5,
                        "verdict": "ai_like",
                        "detector_id": "test",
                        "detector_version": "1.0",
                        "detector_family": "test",
                        "execution": "bad",
                    }
                ]
            )

    def test_save_and_load_snapshots(self):
        self.obs.take_snapshot(detectors=[self.detector], snapshot_id="s1")
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "store.json")
            self.obs.save_snapshots(path)
            obs2 = DriftObservatory(corpus=self.corpus)
            loaded = obs2.load_snapshots(path)
            self.assertEqual(len(loaded), 1)
            self.assertEqual(loaded[0]["snapshot_id"], "s1")

    def test_load_snapshots_corpus_hash_mismatch(self):
        self.obs.take_snapshot(detectors=[self.detector], snapshot_id="s1")
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "store.json")
            self.obs.save_snapshots(path)
            obs2 = DriftObservatory(
                corpus={"samples": [{"id": "different", "text_sha256": "a" * 64, "metadata": {}}]}
            )
            with self.assertRaises(ValueError):
                obs2.load_snapshots(path, expected_corpus_sha256=obs2.corpus_sha256)

    def test_add_snapshot(self):
        snapshot = _baseline_snapshot(
            [list(self.obs.samples.keys())[0]],
            detector_id="external",
            snapshot_id="external-1",
        )
        # Patch corpus hash so add_snapshot validates
        snapshot["corpus_sha256"] = self.obs.corpus_sha256
        self.obs.add_snapshot(snapshot)
        self.assertIn("external-1", self.obs.snapshots[0]["snapshot_id"])

    def test_read_snapshot_file_single(self):
        self.obs.take_snapshot(detectors=[self.detector], snapshot_id="file-test")
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "snap.json")
            snap_data = self.obs.snapshots[0]
            Path(path).write_text(json.dumps(snap_data), encoding="utf-8")
            read = DriftObservatory.read_snapshot_file(path)
            self.assertEqual(read["snapshot_id"], "file-test")

    # ─── snapshot comparison ────────────────────────────────────────

    def test_snapshot_readers_reject_non_object_and_non_list_stores(self):
        observatory = DriftObservatory()
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "snapshot.json"
            examples = (
                ([], "must be a JSON object"),
                (
                    {"schema": "textforensics.drift-snapshot-store/v1", "snapshots": {"a": {}}},
                    "snapshots must be a list",
                ),
            )
            for payload, message in examples:
                path.write_text(json.dumps(payload), encoding="utf-8")
                for reader in (observatory.load_snapshots, observatory.read_snapshot_file):
                    with (
                        self.subTest(reader=reader.__name__, payload=payload),
                        self.assertRaisesRegex(ValueError, message),
                    ):
                        reader(path)
            self.assertEqual(observatory.snapshots, [])


class SnapshotComparisonTests(unittest.TestCase):
    def setUp(self):
        self.corpus = {
            "samples": [
                {
                    "id": f"sample-{i:02d}",
                    "text": f"This is sample text number {i} that is long enough to trigger analysis. It has more than enough words to meet minimum length requirements for drift tracking and comparison purposes.",
                    "metadata": {"label": "human" if i % 2 == 0 else "ai", "domain": "general"},
                }
                for i in range(1, 7)
            ]
        }
        self.sample_ids = list(
            self.corpus["samples"][0]["id"]
            if isinstance(self.corpus["samples"][0], dict)
            else self.corpus["samples"][0]
            for _ in range(1)
        )

    def _make_obs(self, corpus=None):
        return DriftObservatory(
            corpus=corpus or self.corpus,
            min_samples_for_drift_claim=2,
        )

    def _make_snap(self, obs: DriftObservatory, **kwargs):
        return _make_snapshot(list(obs.samples.keys()), **kwargs)

    def test_compare_identical_stable(self):
        obs = self._make_obs()
        sample_ids = list(obs.samples.keys())
        baseline = _make_snapshot(
            sample_ids,
            score=0.5,
            verdict="ai_like",
        )
        baseline["corpus_sha256"] = obs.corpus_sha256
        current = _make_snapshot(
            sample_ids,
            score=0.5,
            verdict="ai_like",
        )
        current["corpus_sha256"] = obs.corpus_sha256

        report = obs.compare_snapshots(baseline, current)
        self.assertEqual(report["schema"], "textforensics.drift-report/v1")
        self.assertEqual(report["overall"]["status"], "stable")
        self.assertFalse(report["overall"]["detectors_with_drift"])
        coverage = report["detectors"][0]["probe_coverage"]
        self.assertEqual(
            (
                coverage["baseline_only_samples"],
                coverage["current_only_samples"],
                coverage["unobserved_samples"],
            ),
            (0, 0, 0),
        )

    def test_compare_reports_partial_probe_coverage_on_each_side(self):
        obs = self._make_obs()
        sample_ids = list(obs.samples)
        baseline = _make_snapshot(sample_ids[:4], snapshot_id="baseline")
        current = _make_snapshot(sample_ids[2:5], snapshot_id="current")
        baseline["corpus_sha256"] = current["corpus_sha256"] = obs.corpus_sha256
        failure = {
            "sample_id": sample_ids[0],
            "detector_id": "test-detector",
            "error_type": "Timeout",
        }
        current["failures"] = [failure, dict(failure)]
        current["failure_count"] = 2

        report = obs.compare_snapshots(baseline, current)
        detector = report["detectors"][0]
        self.assertEqual(report["overall"]["status"], "stable_with_coverage_gaps")
        self.assertEqual(detector["status"], "stable")
        self.assertEqual(detector["comparable_samples"], 2)
        self.assertEqual(
            detector["probe_coverage"],
            {
                "corpus_samples": 6,
                "baseline_observations": 4,
                "current_observations": 3,
                "baseline_failures": 0,
                "current_failures": 2,
                "baseline_only_samples": 2,
                "current_only_samples": 1,
                "unobserved_samples": 1,
            },
        )

    def test_compare_disjoint_observations_preserves_unmatched_counts(self):
        obs = self._make_obs()
        sample_ids = list(obs.samples)
        baseline = _make_snapshot(sample_ids[:2], snapshot_id="baseline")
        current = _make_snapshot(sample_ids[2:5], snapshot_id="current")
        baseline["corpus_sha256"] = current["corpus_sha256"] = obs.corpus_sha256

        report = obs.compare_snapshots(baseline, current)
        detector = report["detectors"][0]
        self.assertEqual(report["overall"]["status"], "insufficient_evidence")
        self.assertEqual(detector["comparable_samples"], 0)
        coverage = detector["probe_coverage"]
        self.assertEqual(coverage["baseline_only_samples"], 2)
        self.assertEqual(coverage["current_only_samples"], 3)
        self.assertEqual(coverage["unobserved_samples"], 1)
        self.assertEqual(detector["verdict_flips"]["status"], "no_paired_verdicts")
        self.assertIsNone(detector["verdict_flips"]["flip_rate"])

    def test_compare_preserves_detected_drift_with_coverage_gaps(self):
        obs = self._make_obs()
        sample_ids = list(obs.samples)
        baseline = _make_snapshot(sample_ids[:4], snapshot_id="baseline", score=0.3)
        current = _make_snapshot(sample_ids[1:4], snapshot_id="current", score=0.8)
        baseline["corpus_sha256"] = current["corpus_sha256"] = obs.corpus_sha256

        report = obs.compare_snapshots(baseline, current)
        self.assertEqual(report["overall"]["status"], "drift_detected")
        detector = report["detectors"][0]
        self.assertEqual(detector["comparable_samples"], 3)
        self.assertEqual(detector["probe_coverage"]["unobserved_samples"], 2)
        self.assertTrue(detector["score_distribution"]["significant"])

    def test_compare_counts_a_detector_that_failed_in_both_snapshots(self):
        obs = self._make_obs()
        failure = {"detector_id": "offline", "error_type": "Unavailable"}
        baseline = obs.snapshot_from_observations([], failures=[failure])
        current = obs.snapshot_from_observations([], failures=[failure, dict(failure)])

        report = obs.compare_snapshots(baseline, current)
        self.assertEqual(report["overall"]["status"], "no_comparable_detectors")
        detector = report["detectors"][0]
        self.assertEqual(detector["detector_id"], "offline")
        self.assertFalse(detector["drift_claim_allowed"])
        self.assertEqual(detector["comparable_samples"], 0)
        self.assertEqual(
            detector["probe_coverage"],
            {
                "corpus_samples": 6,
                "baseline_observations": 0,
                "current_observations": 0,
                "baseline_failures": 1,
                "current_failures": 2,
                "baseline_only_samples": 0,
                "current_only_samples": 0,
                "unobserved_samples": 6,
            },
        )
        self.assertEqual(detector["verdict_flips"]["status"], "no_paired_verdicts")
        self.assertIn("no observations in either snapshot", detector["findings"][0]["detail"])

    def test_compare_score_shift_detected(self):
        obs = self._make_obs()
        sample_ids = list(obs.samples.keys())
        baseline = _make_snapshot(sample_ids, score=0.3, verdict="human_like")
        baseline["corpus_sha256"] = obs.corpus_sha256
        current = _make_snapshot(sample_ids, score=0.8, verdict="ai_like")
        current["corpus_sha256"] = obs.corpus_sha256

        report = obs.compare_snapshots(baseline, current)
        # Large score shift + verdict flip should trigger drift
        overall = report["overall"]
        self.assertEqual(overall["status"], "drift_detected")
        self.assertEqual(overall["detectors_with_drift"], 1)
        scores = report["detectors"][0]["score_distribution"]
        self.assertEqual(scores["n_paired"], len(sample_ids))
        self.assertEqual(scores["delta_mean"], 0.5)
        self.assertTrue(scores["significant"])

    def test_large_finite_native_scores_retain_representable_statistics(self):
        obs = self._make_obs()
        sample_ids = list(obs.samples)
        current = _make_snapshot(sample_ids, score=1e308, verdict="human_like")
        current["corpus_sha256"] = obs.corpus_sha256
        for baseline_score, expected_delta in ((1e308, 0.0), (0.0, 1e308)):
            with self.subTest(baseline_score=baseline_score):
                baseline = _make_snapshot(sample_ids, score=baseline_score, verdict="human_like")
                baseline["corpus_sha256"] = obs.corpus_sha256
                scores = obs.compare_snapshots(baseline, current)["detectors"][0][
                    "score_distribution"
                ]
                self.assertEqual(scores["n_paired"], len(sample_ids))
                self.assertEqual(scores["current"]["mean"], 1e308)
                self.assertEqual(scores["current"]["median"], 1e308)
                self.assertEqual(scores["delta_mean"], expected_delta)
                self.assertEqual(scores["mean_abs_delta"], expected_delta)
                self.assertEqual(scores["max_abs_delta"], expected_delta)
                self.assertEqual(scores["significant"], expected_delta > 0)

    def test_unrepresentable_native_score_delta_reports_insufficient_evidence(self):
        obs = self._make_obs()
        sample_ids = list(obs.samples)
        baseline = _make_snapshot(sample_ids, score=-1e308, verdict="human_like")
        current = _make_snapshot(sample_ids, score=1e308, verdict="human_like")
        baseline["corpus_sha256"] = current["corpus_sha256"] = obs.corpus_sha256
        report = obs.compare_snapshots(baseline, current)
        detector = report["detectors"][0]
        scores = detector["score_distribution"]
        self.assertEqual(scores["n_paired"], len(sample_ids))
        self.assertEqual(scores["baseline"]["mean"], -1e308)
        self.assertEqual(scores["current"]["mean"], 1e308)
        for field in ("delta_mean", "mean_abs_delta", "max_abs_delta", "shift_magnitude"):
            self.assertIsNone(scores[field])
        self.assertFalse(scores["significant"])
        self.assertEqual(scores["status"], "unrepresentable_score_change")
        self.assertIn("unrepresentable_score_change", {row["code"] for row in detector["findings"]})
        self.assertEqual(detector["status"], "insufficient_evidence")
        self.assertEqual(report["overall"]["status"], "insufficient_evidence")

        for record in current["records"]:
            record["verdict"] = "ai_like"
        changed = obs.compare_snapshots(baseline, current)
        self.assertTrue(changed["detectors"][0]["verdict_flips"]["significant"])
        self.assertFalse(changed["detectors"][0]["score_distribution"]["significant"])
        self.assertEqual(changed["overall"]["status"], "drift_detected")

    def test_standardized_change_uses_finite_pooled_spread_for_wide_scores(self):
        obs = self._make_obs()
        sample_ids = list(obs.samples)
        baseline = _make_snapshot(sample_ids, score=0.0, verdict="human_like")
        current = _make_snapshot(sample_ids, score=0.0, verdict="human_like")
        baseline["corpus_sha256"] = current["corpus_sha256"] = obs.corpus_sha256
        for index, (previous, next_row) in enumerate(
            zip(baseline["records"], current["records"], strict=True)
        ):
            previous["score"] = -1e308 if index % 2 else 1e308
            next_row["score"] = previous["score"] + 1e307
        scores = obs.compare_snapshots(baseline, current)["detectors"][0]["score_distribution"]
        self.assertAlmostEqual(scores["standardized_mean_difference"], 0.1)

    def test_standardized_change_is_independent_of_native_score_scale(self):
        obs = self._make_obs()
        sample_ids = list(obs.samples)
        for spread in (0.25, 4e-7, 1e-10, 4e-14):
            with self.subTest(spread=spread):
                baseline = _make_snapshot(sample_ids, score=0.0, verdict="human_like")
                current = _make_snapshot(sample_ids, score=0.0, verdict="human_like")
                baseline["corpus_sha256"] = current["corpus_sha256"] = obs.corpus_sha256
                for index, (previous, next_row) in enumerate(
                    zip(baseline["records"], current["records"], strict=True)
                ):
                    previous["score"] = spread if index % 2 else -spread
                    next_row["score"] = previous["score"] + spread / 4.0
                comparison = obs.compare_snapshots(baseline, current)["detectors"][0]
                scores = comparison["score_distribution"]
                self.assertEqual(scores["baseline"]["stdev"], round(spread, 6))
                self.assertEqual(scores["standardized_mean_difference"], 0.25)

    def test_native_score_outside_the_float_range_yields_a_field_error(self):
        obs = self._make_obs()
        sample_ids = list(obs.samples)
        baseline = _make_snapshot(sample_ids, score=0.5, verdict="human_like")
        current = _make_snapshot(sample_ids, score=10**400, verdict="human_like")
        baseline["corpus_sha256"] = current["corpus_sha256"] = obs.corpus_sha256
        with self.assertRaisesRegex(ValueError, "score"):
            obs.compare_snapshots(baseline, current)

    def test_compare_changed_score_contract_reports_configuration_drift(self):
        obs = self._make_obs()
        sample_ids = list(obs.samples)
        baseline = _make_snapshot(sample_ids, score=0.3, verdict="human_like")
        baseline["corpus_sha256"] = obs.corpus_sha256
        for record in baseline["records"]:
            record.update(native_score_direction="higher_means_ai", score_range=[0, 1])

        for changes in (
            {"score_range": [0, 100], "score": 30},
            {"native_score_direction": "lower_means_ai", "score": 0.7},
            {"score_semantics": "A different instrument output", "score": 0.8},
        ):
            with self.subTest(changes=changes):
                current = {
                    **baseline,
                    "snapshot_id": "current",
                    "records": [dict(record, **changes) for record in baseline["records"]],
                }

                report = obs.compare_snapshots(baseline, current)

                detector = report["detectors"][0]
                score = detector["score_distribution"]
                self.assertEqual(score["status"], "incompatible_score_contract")
                self.assertEqual(score["n_paired"], 0)
                self.assertIsNone(score["delta_mean"])
                self.assertFalse(score["significant"])
                self.assertFalse(detector["behavioral_drift_detected"])
                self.assertTrue(detector["configuration_drift_detected"])
                self.assertEqual(detector["verdict_flips"]["n"], len(sample_ids))
                self.assertEqual(
                    [finding["code"] for finding in detector["findings"]],
                    ["incompatible_score_contract"],
                )
                self.assertEqual(
                    [alert.category for alert in generate_drift_alerts(report["detectors"])],
                    ["configuration"],
                )

    def test_compare_mixed_score_contracts_does_not_pool_native_units(self):
        obs = self._make_obs()
        baseline = _make_snapshot(list(obs.samples), score=0.3, verdict="human_like")
        baseline["corpus_sha256"] = obs.corpus_sha256
        for index, record in enumerate(baseline["records"]):
            record["score_range"] = [0, 100] if index % 2 else [0, 1]

        report = obs.compare_snapshots(baseline, baseline)

        detector = report["detectors"][0]
        score = detector["score_distribution"]
        self.assertEqual(score["status"], "incompatible_score_contract")
        self.assertEqual(score["baseline"]["n"], 0)
        self.assertEqual(score["current"]["n"], 0)
        self.assertFalse(detector["configuration_drift_detected"])
        self.assertFalse(generate_drift_alerts(report["detectors"]))

    def test_compare_verdict_flip(self):
        obs = self._make_obs()
        sample_ids = list(obs.samples.keys())
        baseline = _make_snapshot(sample_ids, score=0.5, verdict="human_like")
        baseline["corpus_sha256"] = obs.corpus_sha256
        current = _make_snapshot(sample_ids, score=0.5, verdict="ai_like")
        current["corpus_sha256"] = obs.corpus_sha256

        report = obs.compare_snapshots(baseline, current)
        overall = report["overall"]
        self.assertEqual(overall["status"], "drift_detected")

    def test_compare_detector_missing_in_baseline(self):
        obs = self._make_obs()
        sample_ids = list(obs.samples.keys())
        baseline = _make_snapshot(sample_ids, detector_id="baseline-det")
        baseline["corpus_sha256"] = obs.corpus_sha256
        current = _make_snapshot(sample_ids, detector_id="current-det")
        current["corpus_sha256"] = obs.corpus_sha256

        report = obs.compare_snapshots(baseline, current)
        overall = report["overall"]
        self.assertTrue(overall["detectors_missing"] >= 2)

    def test_compare_calibrated_probability_drift(self):
        obs = self._make_obs()
        sample_ids = list(obs.samples.keys())
        baseline = _make_snapshot(
            sample_ids,
            calibrated_ai_probability=0.3,
            calibration_id="cal-v1",
        )
        baseline["corpus_sha256"] = obs.corpus_sha256
        current = _make_snapshot(
            sample_ids,
            calibrated_ai_probability=0.9,
            calibration_id="cal-v2",
        )
        current["corpus_sha256"] = obs.corpus_sha256

        report = obs.compare_snapshots(baseline, current)
        detector_report = report["detectors"][0]
        self.assertTrue(detector_report["calibration_drift"]["calibration_id_changed"])
        self.assertEqual(
            detector_report["calibration_drift"]["calibration_id_change_count"],
            len(sample_ids),
        )
        self.assertEqual(
            detector_report["calibration_drift"]["n_incompatible_probability_pairs"],
            len(sample_ids),
        )
        self.assertFalse(detector_report["behavioral_drift_detected"])
        self.assertTrue(detector_report["configuration_drift_detected"])
        self.assertEqual(
            [f["code"] for f in detector_report["findings"]],
            ["calibration_artifact_changed", "incompatible_calibration_context"],
        )
        self.assertEqual(
            [(a.category, a.severity) for a in generate_drift_alerts([detector_report])],
            [("calibration", "warning")],
        )

        for row in current["records"]:
            row["calibration_id"] = "cal-v1"
        report = obs.compare_snapshots(baseline, current)
        detector_report = report["detectors"][0]
        self.assertTrue(detector_report["behavioral_drift_detected"])
        self.assertFalse(detector_report["configuration_drift_detected"])
        self.assertEqual(
            [f["code"] for f in detector_report["findings"]], ["calibrated_probability_shift"]
        )
        self.assertEqual(
            [(a.category, a.severity) for a in generate_drift_alerts([detector_report])],
            [("calibration", "critical")],
        )

    def test_configuration_only_drift_emits_alerts(self):
        observatory = self._make_obs()
        samples = list(observatory.samples)
        baseline = _make_snapshot(
            samples, calibration_id="cal-v1", calibrated_ai_probability=0.3, min_words=80
        )
        changed = _make_snapshot(
            samples,
            calibration_id="cal-v2",
            calibrated_ai_probability=0.3,
            min_words=100,
            supported_languages=["en", "fr"],
        )
        baseline["corpus_sha256"] = changed["corpus_sha256"] = observatory.corpus_sha256
        comparison = observatory.compare_snapshots(baseline, changed)
        [report] = comparison["detectors"]
        self.assertTrue(report["configuration_drift_detected"])
        self.assertFalse(report["behavioral_drift_detected"])

        alerts = generate_drift_alerts(comparison["detectors"])
        self.assertEqual([alert.category for alert in alerts], ["calibration", "configuration"])
        self.assertEqual([alert.severity for alert in alerts], ["warning", "warning"])

    def test_compare_provider_version_missing(self):
        obs = self._make_obs()
        sample_ids = list(obs.samples.keys())
        baseline = _make_snapshot(sample_ids, execution="remote", provider_version="api-2025-01-01")
        baseline["corpus_sha256"] = obs.corpus_sha256
        current = _make_snapshot(sample_ids, execution="remote", provider_version=None)
        current["corpus_sha256"] = obs.corpus_sha256

        report = obs.compare_snapshots(baseline, current)
        provider = report["detectors"][0]["provider_metadata"]
        self.assertTrue(provider["missing_provider_version"])
        self.assertTrue(provider["changed_provider_version"])

    def test_compare_configuration_changes_on_matched_probes_with_equal_value_sets(self):
        obs = self._make_obs({"samples": self.corpus["samples"][:2]})
        cases = [
            ("provider_version", "provider-v2", "changed_provider_version"),
            ("detector_version", "2.0.0", "changed_detector_version"),
            ("execution", "local", "execution_mode_changed"),
        ]
        for field, other_value, finding in cases:
            with self.subTest(field=field):
                baseline = self._make_snap(obs, execution="remote", provider_version="provider-v1")
                baseline["corpus_sha256"] = obs.corpus_sha256
                baseline["records"][1][field] = other_value
                current = deepcopy(baseline)
                first, second = current["records"]
                first[field], second[field] = second[field], first[field]
                current["records"].reverse()

                report = obs.compare_snapshots(baseline, current)
                detector = report["detectors"][0]
                self.assertEqual(detector["provider_metadata"]["paired_changes"][field], 2)
                self.assertTrue(detector["configuration_drift_detected"])
                self.assertFalse(detector["behavioral_drift_detected"])
                self.assertEqual([entry["code"] for entry in detector["findings"]], [finding])
                self.assertEqual(
                    [alert.category for alert in generate_drift_alerts(report["detectors"])],
                    ["configuration"],
                )

    def test_compare_provider_version_loss_requires_a_matched_previous_version(self):
        obs = self._make_obs({"samples": self.corpus["samples"][:3]})
        baseline = self._make_snap(obs, execution="remote", provider_version="provider-v1")
        baseline["corpus_sha256"] = obs.corpus_sha256
        local = baseline["records"][0]
        local["execution"] = "local"
        local.pop("provider_version")

        identical = obs.compare_snapshots(baseline, deepcopy(baseline))
        provider = identical["detectors"][0]["provider_metadata"]
        self.assertFalse(provider["lost_provider_version"])
        self.assertEqual(identical["overall"]["status"], "stable")

        current = deepcopy(baseline)
        current["records"][1].pop("provider_version")
        report = obs.compare_snapshots(baseline, current)
        detector = report["detectors"][0]
        provider = detector["provider_metadata"]
        self.assertEqual(
            provider["baseline_provider_versions"], provider["current_provider_versions"]
        )
        self.assertEqual(provider["paired_changes"]["provider_version"], 1)
        self.assertTrue(provider["lost_provider_version"])
        self.assertIn("lost_provider_version", [entry["code"] for entry in detector["findings"]])

    def test_compare_supported_language_change(self):
        obs = self._make_obs()
        sample_ids = list(obs.samples.keys())
        baseline = _make_snapshot(sample_ids, supported_languages=["en"])
        baseline["corpus_sha256"] = obs.corpus_sha256
        current = _make_snapshot(sample_ids, supported_languages=["en", "fr"])
        current["corpus_sha256"] = obs.corpus_sha256

        report = obs.compare_snapshots(baseline, current)
        regime = report["detectors"][0]["supported_regime"]
        self.assertTrue(regime["language_changed"])
        self.assertIn("fr", regime["added_languages"])

    def test_compare_threshold_change(self):
        obs = self._make_obs()
        sample_ids = list(obs.samples.keys())
        baseline = _make_snapshot(sample_ids, threshold=0.5)
        baseline["corpus_sha256"] = obs.corpus_sha256
        current = _make_snapshot(sample_ids, threshold=0.7)
        current["corpus_sha256"] = obs.corpus_sha256

        report = obs.compare_snapshots(baseline, current)
        thresholds = report["detectors"][0]["threshold_changes"]
        self.assertTrue(thresholds["threshold_changed"])

    def test_compare_corpus_mismatch(self):
        obs = self._make_obs()
        sample_ids = list(obs.samples.keys())
        baseline = _make_snapshot(sample_ids)
        baseline["corpus_sha256"] = obs.corpus_sha256
        current = _make_snapshot(sample_ids)
        current["corpus_sha256"] = "different" * 21 + "a"

        report = obs.compare_snapshots(baseline, current)
        self.assertEqual(report["overall"]["status"], "corpus_mismatch")

    def test_compare_schema(self):
        obs = self._make_obs()
        sample_ids = list(obs.samples.keys())
        baseline = _make_snapshot(sample_ids)
        baseline["corpus_sha256"] = obs.corpus_sha256
        current = _make_snapshot(sample_ids)
        current["corpus_sha256"] = obs.corpus_sha256

        report = obs.compare_snapshots(baseline, current)
        self.assertIn("schema", report)
        self.assertIn("generated_at", report)
        self.assertIn("detectors", report)
        self.assertIn("overall", report)
        self.assertIn("settings", report)
        self.assertIn("limitations", report)

    def test_compare_minimal_drift_not_claimed_with_single_sample(self):
        """With min_samples_for_drift_claim=2, a single comparable sample should not trigger drift claims."""
        obs = DriftObservatory(
            corpus={
                "samples": [
                    {
                        "id": "s1",
                        "text": "This is a single sample that is long enough for analysis and comparison.",
                        "metadata": {"label": "human", "domain": "general"},
                    }
                ]
            },
            min_samples_for_drift_claim=2,
        )
        baseline = _make_snapshot(["s1"], score=0.3, verdict="human_like")
        baseline["corpus_sha256"] = obs.corpus_sha256
        current = _make_snapshot(["s1"], score=0.9, verdict="ai_like")
        current["corpus_sha256"] = obs.corpus_sha256

        report = obs.compare_snapshots(baseline, current)
        overall = report["overall"]
        # With only 1 sample and min_samples_for_drift_claim=2, drift should not be claimed
        self.assertEqual(overall["status"], "insufficient_evidence")
        self.assertEqual(overall["detectors_with_drift"], 0)

    def test_compare_human_fpr_increase(self):
        obs = self._make_obs()
        sample_ids = list(obs.samples.keys())
        # All samples are labelled alternately human/ai in corpus
        baseline = _make_snapshot(sample_ids, score=0.5, verdict="human_like")
        baseline["corpus_sha256"] = obs.corpus_sha256
        # Current misclassifies all as ai_like
        current = _make_snapshot(sample_ids, score=0.5, verdict="ai_like")
        current["corpus_sha256"] = obs.corpus_sha256

        report = obs.compare_snapshots(baseline, current)
        self.assertEqual(report["human_reference"]["status"], "unverified")
        detector_report = report["detectors"][0]
        human_fpr = detector_report["human_slice_fpr"]
        self.assertGreater(human_fpr["human_sample_count"], 0)
        self.assertEqual(human_fpr["baseline_fpr"], 0.0)
        self.assertEqual(human_fpr["current_fpr"], 1.0)

    def test_human_fpr_increase_compares_the_shared_denominator_at_the_cutoff(self):
        corpus = {
            "samples": [
                {"id": f"h{i}", "text": f"Human probe {i}.", "metadata": {"label": "human"}}
                for i in range(20)
            ]
        }
        cases = [(2, 3, 0.05, True), (3, 4, math.nextafter(0.05, math.inf), False)]
        for first, last, limit, expected_alert in cases:
            with self.subTest(first=first, last=last, limit=limit):
                obs = DriftObservatory(corpus=corpus, human_fpr_increase_threshold=limit)
                snapshots = []
                for count in (first, last):
                    records = _make_snapshot(list(obs.samples), verdict="human_like")["records"]
                    for record in records[:count]:
                        record["verdict"] = "ai_like"
                    snapshots.append(obs.snapshot_from_observations(records))

                report = obs.compare_snapshots(*snapshots)
                detector = report["detectors"][0]
                metric = detector["human_slice_fpr"]
                self.assertEqual(report["human_reference"]["status"], "matched")
                self.assertEqual(metric["human_sample_count"], 20)
                self.assertEqual(metric["baseline_false_positives"], first)
                self.assertEqual(metric["current_false_positives"], last)
                self.assertEqual(metric["delta"], 0.05)
                self.assertEqual(metric["significant_increase"], expected_alert)
                self.assertEqual(
                    [alert.category for alert in generate_drift_alerts(report["detectors"])],
                    ["human_fpr"] if expected_alert else [],
                )

    def test_human_reference_binding_uses_effective_labels_and_survives_reload(self):
        obs = self._make_obs()
        relabel = deepcopy(self.corpus)
        relabel["samples"].reverse()
        for sample in relabel["samples"]:
            if sample["metadata"].pop("label") == "human":
                sample["metadata"]["expected_label"] = " True_Human "
        aliases = self._make_obs(relabel)
        samples = list(obs.samples)
        base = obs.snapshot_from_observations(
            _make_snapshot(samples, verdict="human_like")["records"]
        )
        current = aliases.snapshot_from_observations(
            _make_snapshot(samples, verdict="ai_like")["records"],
        )
        self.assertEqual(base["corpus_sha256"], current["corpus_sha256"])
        self.assertEqual(base["human_reference_sha256"], current["human_reference_sha256"])
        with tempfile.TemporaryDirectory() as work:
            path = Path(work) / "snapshot.json"
            path.write_text(json.dumps(current), encoding="utf-8")
            self.assertEqual(DriftObservatory.read_snapshot_file(path), current)
            (current,) = obs.load_snapshots(path)
        reference = base["human_reference_sha256"]
        report = obs.compare_snapshots(base, current)
        self.assertEqual(
            report["human_reference"],
            {
                "status": "matched",
                "baseline_sha256": reference,
                "current_sha256": reference,
                "loaded_sha256": reference,
            },
        )
        self.assertEqual(report["detectors"][0]["human_slice_fpr"]["current_fpr"], 1.0)

    def test_relabeling_withholds_human_fpr_and_preserves_paired_drift(self):
        original_observatory = self._make_obs()
        relabel = deepcopy(self.corpus)
        relabel["samples"][0]["metadata"]["label"] = "human"
        relabeled_observatory = self._make_obs(relabel)
        ids = list(original_observatory.samples)
        base = original_observatory.snapshot_from_observations(
            _make_snapshot(ids, score=0.3, verdict="human_like")["records"],
        )
        observed = _make_snapshot(ids, score=0.8, verdict="ai_like")["records"]
        original = original_observatory.snapshot_from_observations(observed)
        relabeled = relabeled_observatory.snapshot_from_observations(observed)
        self.assertEqual(base["corpus_sha256"], relabeled["corpus_sha256"])
        self.assertNotEqual(base["human_reference_sha256"], relabeled["human_reference_sha256"])
        for current in (original, relabeled):
            with self.subTest(current=current["human_reference_sha256"]):
                report = relabeled_observatory.compare_snapshots(base, current)
                self.assertEqual(report["human_reference"]["status"], "mismatch")
                detector = report["detectors"][0]
                human = detector["human_slice_fpr"]
                self.assertEqual(human["status"], "human_reference_mismatch")
                for field in (
                    "human_sample_count",
                    "baseline_false_positives",
                    "current_false_positives",
                    "baseline_fpr",
                    "current_fpr",
                    "delta",
                ):
                    self.assertIsNone(human[field])
                self.assertTrue(detector["score_distribution"]["significant"])
                self.assertEqual(detector["verdict_flips"]["flip_count"], len(ids))
                self.assertFalse(
                    any(
                        alert.category == "human_fpr" for alert in generate_drift_alerts([detector])
                    )
                )

        legacy = {key: value for key, value in base.items() if key != "human_reference_sha256"}
        mixed = original_observatory.compare_snapshots(legacy, original)
        self.assertEqual(mixed["human_reference"]["status"], "unverified")
        self.assertIsNone(mixed["human_reference"]["baseline_sha256"])
        self.assertEqual(mixed["detectors"][0]["human_slice_fpr"]["current_fpr"], 1.0)
        report = relabeled_observatory.compare_snapshots(legacy, original)
        self.assertEqual(report["human_reference"]["status"], "mismatch")

    def test_present_malformed_human_reference_is_rejected(self):
        obs = self._make_obs()
        valid = obs.snapshot_from_observations([])
        with tempfile.TemporaryDirectory() as work:
            path = Path(work) / "snapshot.json"
            for value in (None, "", "A" * 64, "g" * 64, []):
                with self.subTest(value=value):
                    invalid = {**valid, "human_reference_sha256": value}
                    path.write_text(json.dumps(invalid), encoding="utf-8")
                    with self.assertRaisesRegex(ValueError, "human_reference_sha256"):
                        DriftObservatory.read_snapshot_file(path)
                    with self.assertRaisesRegex(ValueError, "human_reference_sha256"):
                        obs.compare_snapshots(valid, invalid)


# ─── settings validation ────────────────────────────────────────


class SettingsValidationTests(unittest.TestCase):
    def test_invalid_comparison_settings_fail_before_reading_the_corpus(self):
        class UnreadableCorpus(dict):
            def get(self, *args, **kwargs):
                raise AssertionError("Invalid comparison settings reached the corpus.")

        for name, value in (
            ("min_slice_samples", False),
            ("min_slice_samples", True),
            ("min_samples_for_drift_claim", 1.5),
            ("min_samples_for_drift_claim", 0),
            ("score_shift_threshold", float("nan")),
            ("score_shift_threshold", 10**400),
            ("verdict_flip_rate_threshold", -0.5),
            ("calibration_shift_threshold", float("inf")),
            ("human_fpr_increase_threshold", True),
            ("human_fpr_increase_threshold", "0.05"),
        ):
            with self.subTest(name=name, value=value), self.assertRaisesRegex(ValueError, name):
                DriftObservatory(corpus=UnreadableCorpus(), **{name: value})

    def test_comparison_records_the_configured_native_score_cutoff(self):
        for cutoff, significant in (
            (0.0, True),
            (0.0000004, True),
            (0.0000006, False),
            (42.0, False),
        ):
            with self.subTest(cutoff=cutoff):
                observatory = DriftObservatory(
                    corpus_path=CORPUS_PATH, score_shift_threshold=cutoff
                )
                sample_ids = list(observatory.samples)
                baseline = _make_snapshot(sample_ids, score=0.5, verdict="human_like")
                current = _make_snapshot(sample_ids, score=0.5000005, verdict="human_like")
                baseline["corpus_sha256"] = current["corpus_sha256"] = observatory.corpus_sha256
                report = observatory.compare_snapshots(baseline, current)
                decoded = json.loads(json.dumps(report, allow_nan=False))
                self.assertEqual(decoded["settings"]["score_shift_threshold"], cutoff)
                self.assertEqual(
                    decoded["detectors"][0]["score_distribution"]["significant"], significant
                )

    def test_identical_snapshots_do_not_drift_at_zero_cutoffs(self):
        observatory = DriftObservatory(
            corpus_path=CORPUS_PATH,
            score_shift_threshold=0.0,
            verdict_flip_rate_threshold=0.0,
            calibration_shift_threshold=0.0,
            human_fpr_increase_threshold=0.0,
        )
        snapshot = _make_snapshot(
            list(observatory.samples),
            score=0.5,
            verdict="human_like",
            calibration_id="fixture-calibration",
            calibrated_ai_probability=0.5,
        )
        snapshot["corpus_sha256"] = observatory.corpus_sha256
        comparison = observatory.compare_snapshots(snapshot, snapshot)["detectors"][0]
        for name in ("score_distribution", "verdict_flips", "calibration_drift"):
            with self.subTest(field=name):
                self.assertFalse(comparison[name]["significant"])

    def test_min_samples_too_low(self):
        with self.assertRaises(ValueError):
            DriftObservatory(
                corpus={"samples": []},
                min_samples_for_drift_claim=0,
            )

    def test_min_slice_samples_too_low(self):
        with self.assertRaises(ValueError):
            DriftObservatory(
                corpus={"samples": []},
                min_slice_samples=0,
            )

    def test_both_corpus_sources_raises(self):
        with self.assertRaises(ValueError):
            DriftObservatory(
                corpus_path=CORPUS_PATH,
                corpus={"samples": []},
            )


# ─── observation validation ─────────────────────────────────────


class ObservationValidationTests(unittest.TestCase):
    def setUp(self):
        self.obs = DriftObservatory(
            corpus={
                "samples": [
                    {
                        "id": "s1",
                        "text": "This is a long enough text to meet the minimum word count requirements for drift testing and validation purposes.",
                        "metadata": {},
                    },
                ]
            }
        )

    def test_observation_missing_required_field(self):
        with self.assertRaises(ValueError):
            self.obs.snapshot_from_observations(
                [
                    {
                        "sample_id": "s1",
                        "score": 0.5,
                        "verdict": "ai_like",
                        # missing detector_id
                    }
                ]
            )

    def test_observation_text_sha256_mismatch(self):
        with self.assertRaises(ValueError):
            self.obs.snapshot_from_observations(
                [
                    {
                        "sample_id": "s1",
                        "text_sha256": "wrong" * 21 + "a",
                        "score": 0.5,
                        "verdict": "ai_like",
                        "detector_id": "test",
                        "detector_version": "1.0",
                        "detector_family": "test",
                        "execution": "local",
                    }
                ]
            )

    def test_observation_calibration_without_id_raises(self):
        with self.assertRaises(ValueError):
            self.obs.snapshot_from_observations(
                [
                    {
                        "sample_id": "s1",
                        "score": 0.5,
                        "verdict": "ai_like",
                        "detector_id": "test",
                        "detector_version": "1.0",
                        "detector_family": "test",
                        "execution": "local",
                        "calibration_id": "orphan",
                    }
                ]
            )

    def test_observation_probability_requires_calibration_id(self):
        with self.assertRaises(ValueError):
            self.obs.snapshot_from_observations(
                [
                    {
                        "sample_id": "s1",
                        "score": 0.5,
                        "verdict": "ai_like",
                        "detector_id": "test",
                        "detector_version": "1.0",
                        "detector_family": "test",
                        "execution": "local",
                        "calibrated_ai_probability": 0.8,
                    }
                ]
            )


# ─── end-to-end with real builtin detector ─────────────────────


class E2EBuiltinSnapshotTests(unittest.TestCase):
    def setUp(self):
        self.corpus = {
            "samples": [
                {
                    "id": f"snap-s{i:02d}",
                    "text": f"This is sample text number {i} that is deliberately written to be long enough for analysis. It contains more than enough words to satisfy the built-in detector minimum length requirements for drift tracking.",
                    "metadata": {
                        "label": "human" if i % 2 == 0 else "ai",
                        "domain": "general",
                    },
                }
                for i in range(1, 5)
            ]
        }
        self.obs = DriftObservatory(corpus=self.corpus)

    def test_e2e_snapshot_then_compare(self):
        detector = BuiltinHeuristicDetector()
        snap1 = self.obs.take_snapshot(
            detectors=[detector],
            taken_at="2025-01-01T00:00:00+00:00",
            snapshot_id="t1",
        )
        snap2 = self.obs.take_snapshot(
            detectors=[detector],
            taken_at="2025-06-01T00:00:00+00:00",
            snapshot_id="t2",
        )
        report = self.obs.compare_snapshots(snap1, snap2)
        self.assertEqual(report["schema"], "textforensics.drift-report/v1")
        self.assertIn("detectors", report)
        self.assertIn("overall", report)

    def test_e2e_save_load_and_compare(self):
        detector = BuiltinHeuristicDetector()
        self.obs.take_snapshot(
            detectors=[detector],
            snapshot_id="t1",
        )
        with tempfile.TemporaryDirectory() as tmp:
            store_path = os.path.join(tmp, "snapshots.json")
            self.obs.save_snapshots(store_path)
            obs2 = DriftObservatory(corpus=self.corpus)
            loaded = obs2.load_snapshots(store_path)
            snap1_loaded = loaded[0]

            snap2 = obs2.take_snapshot(
                detectors=[detector],
                snapshot_id="t2",
            )
            report = obs2.compare_snapshots(snap1_loaded, snap2)
            self.assertIn("detectors", report)

    # ── Drift Alerting ───────────────────────────────────────────────

    def test_generate_alerts_for_drift_detected(self):
        """generate_drift_alerts should create alerts for drift_detected status."""
        reports = [
            {
                "detector_id": "test/detector",
                "status": "drift_detected",
                "snapshot_id": "snap-123",
                "score_distribution": {"significant": True},
                "verdict_flips": {"significant": False},
                "calibration_drift": {"probability_shift_significant": False},
                "human_slice_fpr": {"significant_increase": False},
                "threshold_changes": {"threshold_changed": False},
                "provider_metadata": {"provider_metadata_changed": False},
            }
        ]
        alerts = generate_drift_alerts(reports)
        self.assertEqual(len(alerts), 1)
        self.assertEqual(alerts[0].detector_id, "test/detector")
        self.assertEqual(alerts[0].severity, "warning")
        self.assertEqual(alerts[0].category, "behavioral")
        self.assertEqual(alerts[0].snapshot_id, "snap-123")

    def test_generate_alerts_for_critical_calibration_shift(self):
        """generate_drift_alerts should create critical alerts for calibration shift."""
        reports = [
            {
                "detector_id": "test/detector",
                "status": "drift_detected",
                "calibration_drift": {"probability_shift_significant": True},
            }
        ]
        alerts = generate_drift_alerts(reports)
        self.assertEqual(len(alerts), 1)
        self.assertEqual(alerts[0].severity, "critical")
        self.assertEqual(alerts[0].category, "calibration")

    def test_generate_alerts_for_critical_human_fpr(self):
        """generate_drift_alerts should create critical alerts for human FPR increase."""
        reports = [
            {
                "detector_id": "test/detector",
                "status": "drift_detected",
                "human_slice_fpr": {"significant_increase": True},
            }
        ]
        alerts = generate_drift_alerts(reports)
        self.assertEqual(len(alerts), 1)
        self.assertEqual(alerts[0].severity, "critical")
        self.assertEqual(alerts[0].category, "human_fpr")

    def test_critical_alerts_use_the_requested_severity_label(self):
        reports = [
            {
                "detector_id": "test/detector",
                "status": "drift_detected",
                "calibration_drift": {"probability_shift_significant": True},
                "human_slice_fpr": {"significant_increase": True},
                "threshold_changes": {"threshold_changed": True},
            }
        ]
        alerts = generate_drift_alerts(reports, critical_severity="review")

        self.assertEqual(
            [a.category for a in filter_alerts(alerts, severity="review")],
            [
                "calibration",
                "human_fpr",
            ],
        )
        self.assertEqual(summarize_alerts(alerts)["by_severity"], {"review": 2, "info": 1})

    def test_generate_alerts_for_info_threshold_change(self):
        """generate_drift_alerts should create info alerts for threshold changes."""
        reports = [
            {
                "detector_id": "test/detector",
                "status": "drift_detected",
                "threshold_changes": {"threshold_changed": True},
            }
        ]
        alerts = generate_drift_alerts(reports)
        self.assertEqual(len(alerts), 1)
        self.assertEqual(alerts[0].severity, "info")
        self.assertEqual(alerts[0].category, "configuration")

    def test_generate_alerts_for_info_provider_metadata(self):
        """generate_drift_alerts should create info alerts for provider metadata changes."""
        reports = [
            {
                "detector_id": "test/detector",
                "status": "drift_detected",
                "provider_metadata": {"provider_metadata_changed": True},
            }
        ]
        alerts = generate_drift_alerts(reports)
        self.assertEqual(len(alerts), 1)
        self.assertEqual(alerts[0].severity, "info")
        self.assertEqual(alerts[0].category, "configuration")

    def test_generate_alerts_stable_no_alerts(self):
        """generate_drift_alerts should return empty list for stable status."""
        reports = [
            {
                "detector_id": "test/detector",
                "status": "stable",
            }
        ]
        alerts = generate_drift_alerts(reports)
        self.assertEqual(len(alerts), 0)

    def test_generate_alerts_insufficient_evidence_no_alerts(self):
        """generate_drift_alerts should return empty list for insufficient_evidence."""
        reports = [
            {
                "detector_id": "test/detector",
                "status": "insufficient_evidence",
            }
        ]
        alerts = generate_drift_alerts(reports)
        self.assertEqual(len(alerts), 0)

    def test_generate_alerts_multiple_detectors(self):
        """generate_drift_alerts should handle multiple detector reports."""
        reports = [
            {
                "detector_id": "detector/a",
                "status": "drift_detected",
                "score_distribution": {"significant": True},
            },
            {
                "detector_id": "detector/b",
                "status": "drift_detected",
                "verdict_flips": {"significant": True},
            },
        ]
        alerts = generate_drift_alerts(reports)
        self.assertEqual(len(alerts), 2)
        self.assertEqual(alerts[0].detector_id, "detector/a")
        self.assertEqual(alerts[1].detector_id, "detector/b")

    def test_filter_alerts_by_severity(self):
        """filter_alerts should filter by severity."""
        alerts = [
            DriftAlert(
                detector_id="a",
                severity="critical",
                category="cat1",
                message="m",
                recommended_action="a",
            ),
            DriftAlert(
                detector_id="b",
                severity="warning",
                category="cat2",
                message="m",
                recommended_action="a",
            ),
            DriftAlert(
                detector_id="c",
                severity="info",
                category="cat3",
                message="m",
                recommended_action="a",
            ),
        ]
        critical = filter_alerts(alerts, severity="critical")
        self.assertEqual(len(critical), 1)
        self.assertEqual(critical[0].detector_id, "a")

    def test_filter_alerts_by_category(self):
        """filter_alerts should filter by category."""
        alerts = [
            DriftAlert(
                detector_id="a",
                severity="critical",
                category="calibration",
                message="m",
                recommended_action="a",
            ),
            DriftAlert(
                detector_id="b",
                severity="warning",
                category="behavioral",
                message="m",
                recommended_action="a",
            ),
            DriftAlert(
                detector_id="c",
                severity="info",
                category="calibration",
                message="m",
                recommended_action="a",
            ),
        ]
        calibration = filter_alerts(alerts, category="calibration")
        self.assertEqual(len(calibration), 2)

    def test_filter_alerts_by_detector_id(self):
        """filter_alerts should filter by detector_id."""
        alerts = [
            DriftAlert(
                detector_id="detector/a",
                severity="critical",
                category="cat1",
                message="m",
                recommended_action="a",
            ),
            DriftAlert(
                detector_id="detector/b",
                severity="warning",
                category="cat2",
                message="m",
                recommended_action="a",
            ),
        ]
        filtered = filter_alerts(alerts, detector_id="detector/a")
        self.assertEqual(len(filtered), 1)
        self.assertEqual(filtered[0].detector_id, "detector/a")

    def test_filter_alerts_combined(self):
        """filter_alerts should support combined filters."""
        alerts = [
            DriftAlert(
                detector_id="a",
                severity="critical",
                category="calibration",
                message="m",
                recommended_action="a",
            ),
            DriftAlert(
                detector_id="b",
                severity="critical",
                category="behavioral",
                message="m",
                recommended_action="a",
            ),
        ]
        filtered = filter_alerts(alerts, severity="critical", category="calibration")
        self.assertEqual(len(filtered), 1)
        self.assertEqual(filtered[0].detector_id, "a")

    def test_summarize_alerts(self):
        """summarize_alerts should count by severity and category."""
        alerts = [
            DriftAlert(
                detector_id="a",
                severity="critical",
                category="calibration",
                message="m",
                recommended_action="a",
            ),
            DriftAlert(
                detector_id="b",
                severity="warning",
                category="behavioral",
                message="m",
                recommended_action="a",
            ),
            DriftAlert(
                detector_id="c",
                severity="warning",
                category="behavioral",
                message="m",
                recommended_action="a",
            ),
            DriftAlert(
                detector_id="d",
                severity="info",
                category="configuration",
                message="m",
                recommended_action="a",
            ),
        ]
        summary = summarize_alerts(alerts)
        self.assertEqual(summary["total"], 4)
        self.assertEqual(summary["critical_count"], 1)
        self.assertEqual(summary["warning_count"], 2)
        self.assertEqual(summary["info_count"], 1)
        self.assertEqual(summary["by_severity"]["critical"], 1)
        self.assertEqual(summary["by_severity"]["warning"], 2)
        self.assertEqual(summary["by_severity"]["info"], 1)
        self.assertEqual(summary["by_category"]["calibration"], 1)
        self.assertEqual(summary["by_category"]["behavioral"], 2)
        self.assertEqual(summary["by_category"]["configuration"], 1)

    def test_drift_alert_to_dict(self):
        """DriftAlert.to_dict should serialize all fields."""
        alert = DriftAlert(
            detector_id="test/detector",
            severity="critical",
            category="calibration",
            message="Test message",
            recommended_action="Re-calibrate",
            snapshot_id="snap-123",
        )
        d = alert.to_dict()
        self.assertEqual(d["detector_id"], "test/detector")
        self.assertEqual(d["severity"], "critical")
        self.assertEqual(d["category"], "calibration")
        self.assertEqual(d["message"], "Test message")
        self.assertEqual(d["recommended_action"], "Re-calibrate")
        self.assertEqual(d["snapshot_id"], "snap-123")


if __name__ == "__main__":
    unittest.main()
