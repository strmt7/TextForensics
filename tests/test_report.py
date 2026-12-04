from __future__ import annotations

import json
import unittest
from dataclasses import replace
from unittest.mock import patch

from textforensics.detectors import BuiltinHeuristicDetector
from textforensics.features import benign_variants
from textforensics.report import (
    ForensicBundle,
    VerdictIntegrity,
    _integrity,
    _robustness_for_detector,
    build_forensic_bundle,
)

TEXT = (
    "I tested the device twice yesterday and wrote down what changed. "
    "The second run was warmer, so I plan to repeat it before drawing conclusions."
)


class BundleContractTests(unittest.TestCase):
    def test_bundle_schema_and_sha(self):
        bundle = build_forensic_bundle(TEXT)
        self.assertIsInstance(bundle, ForensicBundle)
        self.assertEqual(bundle.schema, "textforensics.forensic-bundle/v2")
        self.assertEqual(len(bundle.content_sha256), 64)
        self.assertFalse(bundle.input["raw_text_included"])
        self.assertEqual(bundle.input["word_count"], len(TEXT.split()))

    def test_bundle_serializes_without_raw_text(self):
        data = build_forensic_bundle(TEXT).to_dict()
        serialized = str(data)
        self.assertNotIn(TEXT, serialized)
        self.assertIn("trust_map", serialized)
        self.assertIn("consensus", serialized)
        self.assertIn("robustness", serialized)
        self.assertIn("provenance", serialized)
        self.assertIn("limitations", serialized)
        # verdict_integrity is excluded from the default v2 bundle; it is only
        # present when explicitly requested via include_legacy=True.
        self.assertNotIn("verdict_integrity", serialized)
        self.assertIsNone(data["legacy"])

    def test_bundle_exports_independent_nested_data(self):
        bundle = build_forensic_bundle(TEXT, include_legacy=True)
        expected = bundle.to_dict()
        edited = bundle.to_dict()
        edited["trust_map"]["dimensions"][0]["reason"] = "Edited export"
        edited["legacy"]["verdict_integrity"]["factors"].clear()
        edited["limitations"].append("Local export note.")

        self.assertNotEqual(edited, expected)
        self.assertEqual(bundle.to_dict(), expected)

    def test_bundle_includes_legacy_when_requested(self):
        data = build_forensic_bundle(TEXT, include_legacy=True).to_dict()
        self.assertIsNotNone(data["legacy"])
        self.assertIn("verdict_integrity", data["legacy"])
        self.assertEqual(
            data["legacy"]["verdict_integrity"]["status"],
            "alpha_unvalidated_heuristic",
        )

    def test_bundle_includes_plugin_health(self):
        data = build_forensic_bundle(TEXT).to_dict()
        self.assertTrue(data["plugin_health"])
        self.assertTrue(data["detector_results"])

    def test_bundle_records_failures_separately(self):
        class Failing:
            detector_id = "fake/failing"
            detector_version = "1"
            detector_family = "failure-family"

            def detect(self, text):
                raise RuntimeError("boom")

        data = build_forensic_bundle(TEXT, detectors=[Failing()]).to_dict()
        self.assertEqual(data["detector_results"], [])
        self.assertEqual(len(data["detector_failures"]), 1)
        self.assertEqual(data["consensus"]["verdict"], "abstain")
        self.assertTrue(any("failed" in limitation.lower() for limitation in data["limitations"]))

    def test_bundle_rejects_empty_text(self):
        with self.assertRaises(ValueError):
            build_forensic_bundle("")
        with self.assertRaises(ValueError):
            build_forensic_bundle("   ")

    def test_bundle_validates_fixed_timestamp_before_running_detectors(self):
        detector = BuiltinHeuristicDetector()
        with patch.object(detector, "detect", wraps=detector.detect) as detect:
            for timestamp in (
                "yesterday",
                "2026-01-03",
                "2026-01-03T12:15:00",
                "2026-01-03T12:15:00+02:99",
                "",
                0,
            ):
                with (
                    self.subTest(timestamp=timestamp),
                    self.assertRaisesRegex(ValueError, "fixed_timestamp must be an ISO-8601"),
                ):
                    build_forensic_bundle(
                        TEXT, detectors=[detector], deterministic=True, fixed_timestamp=timestamp
                    )
            detect.assert_not_called()

        for timestamp in (
            "2026-01-03T12:15:00.123Z",
            "2026-01-03T12:15:00+02:00",
            "20260103T121500+0200",
        ):
            with self.subTest(timestamp=timestamp):
                result = build_forensic_bundle(
                    TEXT, detectors=[detector], deterministic=True, fixed_timestamp=timestamp
                )
                self.assertEqual(result.generated_at_utc, timestamp)
                self.assertEqual(result.trust_map["generated_at_utc"], timestamp)

    def test_bundle_rejects_no_detectors(self):
        with self.assertRaises(ValueError):
            build_forensic_bundle(TEXT, detectors=[])

    def test_bundle_with_explicit_detectors_skips_health(self):
        data = build_forensic_bundle(TEXT, detectors=[BuiltinHeuristicDetector()]).to_dict()
        self.assertEqual(data["plugin_health"], [])
        self.assertEqual(len(data["detector_results"]), 1)

    def test_report_refuses_repeated_adapter_ids_before_invoking_them(self):
        class OtherFamily(BuiltinHeuristicDetector):
            detector_family = "fixture/other-family"

        detector = BuiltinHeuristicDetector()
        for other in (detector, OtherFamily()):
            with (
                self.subTest(family=other.detector_family),
                patch.object(detector, "detect") as detect,
            ):
                with self.assertRaisesRegex(ValueError, "detector IDs must be unique"):
                    build_forensic_bundle(TEXT, detectors=[detector, other])
                detect.assert_not_called()

    def test_report_refuses_repeated_success_or_failure_observations(self):
        detector = BuiltinHeuristicDetector()
        prediction = detector.detect(TEXT).to_dict()
        failure = {
            "detector_id": detector.detector_id,
            "detector_version": detector.detector_version,
            "detector_family": detector.detector_family,
            "failed": True,
            "message": "Fixture failure",
            "error_type": "RuntimeError",
            "runtime_ms": 1,
        }
        accepted = build_forensic_bundle(
            TEXT, detectors=[detector], observations=[failure]
        ).to_dict()
        self.assertEqual(len(accepted["detector_failures"]), 1)
        for first, second in (
            (prediction, prediction),
            (prediction, failure),
            (failure, prediction),
            (failure, failure),
        ):
            with (
                self.subTest(first=first.get("failed"), second=second.get("failed")),
                patch.object(detector, "detect") as detect,
            ):
                with self.assertRaisesRegex(ValueError, "Multiple observations for detector"):
                    build_forensic_bundle(
                        TEXT, detectors=[detector], observations=iter((first, second))
                    )
                detect.assert_not_called()

    def test_bundle_reuses_variant_texts_and_keeps_each_detector_probe(self):
        class SecondDetector(BuiltinHeuristicDetector):
            detector_id = "fixture/second"

        text = f"  {TEXT}\n\n\n-  “Café records”, 12 items. Проба café_v2.  "
        first = BuiltinHeuristicDetector()
        second = SecondDetector()
        with (
            patch("textforensics.report.benign_variants", wraps=benign_variants) as transform,
            patch.object(first, "detect", wraps=first.detect) as first_detect,
            patch.object(second, "detect", wraps=second.detect) as second_detect,
        ):
            data = build_forensic_bundle(text, detectors=[first, second]).to_dict()

        transform.assert_called_once_with(text)
        self.assertEqual(first_detect.call_count, 4)
        self.assertEqual(second_detect.call_count, 4)
        self.assertEqual(data["input"]["word_count"], data["input_conditions"]["word_count"])
        for result in data["robustness"]["detectors"]:
            self.assertEqual(list(result["probes"]), list(benign_variants(text)))
            self.assertEqual(result["completeness"]["attempted"], 4)


class RobustnessProbeTests(unittest.TestCase):
    def test_robustness_records_native_score_range(self):
        detector = BuiltinHeuristicDetector()
        prediction = detector.detect(TEXT)
        row = _robustness_for_detector(detector, TEXT, prediction)
        self.assertEqual(row["detector_id"], detector.detector_id)
        self.assertIn("native_score_range", row)
        self.assertIn("score_range_semantics", row)
        self.assertIn("verdict_stability", row)
        self.assertIn("probes", row)
        self.assertIn("failures", row)
        self.assertGreaterEqual(len(row["probes"]), 1)

    def test_report_preserves_finite_probe_scores_when_the_range_overflows(self):
        text = TEXT.replace("device twice", "device  twice")

        class WideRangeDetector(BuiltinHeuristicDetector):
            def detect(self, variant):
                prediction = super().detect(variant)
                score = 1e308 if variant == text else -1e308
                return replace(prediction, score=score, score_range=None, verdict="human_like")

        bundle = build_forensic_bundle(text, detectors=[WideRangeDetector()], deterministic=True)
        payload = bundle.to_dict()
        (row,) = payload["robustness"]["detectors"]
        self.assertEqual(row["probes"]["original"]["score"], 1e308)
        self.assertEqual(row["probes"]["normalized_whitespace"]["score"], -1e308)
        self.assertEqual(row["verdict_stability"], 1.0)
        self.assertIsNone(row["native_score_range"])
        dimensions = {dim["dimension"]: dim for dim in payload["trust_map"]["dimensions"]}
        self.assertEqual(dimensions["benign_stability"]["state"], "partial")
        json.dumps(payload, allow_nan=False)

    def test_robustness_records_probe_failures(self):
        class Flaky:
            detector_id = "fake/flaky"
            detector_version = "1"
            detector_family = "flaky-family"

            def __init__(self):
                self.calls = 0

            def detect(self, text):
                from textforensics.detectors import DetectorPrediction

                self.calls += 1
                if self.calls > 1:
                    raise RuntimeError("probe failure")
                return DetectorPrediction(
                    schema="textforensics.detector-result/v1",
                    detector_id=self.detector_id,
                    detector_version=self.detector_version,
                    detector_family=self.detector_family,
                    execution="local",
                    score=0.5,
                    score_semantics="test",
                    verdict="ai_like",
                    threshold=0.5,
                    calibrated_ai_probability=None,
                    calibration_id=None,
                )

        detector = Flaky()
        original = detector.detect(TEXT)
        row = _robustness_for_detector(detector, TEXT, original)
        self.assertGreaterEqual(len(row["failures"]), 1)


class IntegrityTests(unittest.TestCase):
    def test_integrity_status_is_alpha_unvalidated(self):
        bundle = build_forensic_bundle(TEXT, include_legacy=True).to_dict()
        self.assertEqual(
            bundle["legacy"]["verdict_integrity"]["status"],
            "alpha_unvalidated_heuristic",
        )

    def test_integrity_serializes(self):
        predictions = [BuiltinHeuristicDetector().detect(TEXT)]
        robustness = [_robustness_for_detector(BuiltinHeuristicDetector(), TEXT, predictions[0])]
        integrity = _integrity(predictions, len(TEXT.split()), robustness)
        self.assertIsInstance(integrity, VerdictIntegrity)
        self.assertTrue(0.0 <= integrity.score <= 1.0)
        self.assertIn(integrity.grade, {"A", "B", "C", "D", "INSUFFICIENT"})


class LimitationsTests(unittest.TestCase):
    def test_bundle_always_states_text_only_is_not_proof(self):
        data = build_forensic_bundle(TEXT).to_dict()
        self.assertTrue(
            any(
                "not proof of authorship" in limitation.lower()
                for limitation in data["limitations"]
            )
        )

    def test_bundle_always_states_scores_are_not_probabilities(self):
        data = build_forensic_bundle(TEXT).to_dict()
        self.assertTrue(
            any(
                "not treated as comparable probabilities" in limitation.lower()
                for limitation in data["limitations"]
            )
        )

    def test_bundle_states_trust_map_is_not_probability(self):
        data = build_forensic_bundle(TEXT).to_dict()
        self.assertTrue(
            any(
                "not an authorship probability" in limitation.lower()
                for limitation in data["limitations"]
            )
        )


if __name__ == "__main__":
    unittest.main()
