"""Tests for observatory.py (live per-detector health half) — comprehensive coverage for the DetectorHealthMonitor.

This module was previously at 0% coverage. These tests exercise:
- Metric recording (latency, error, score, request_timestamp)
- Built-in health checks: error_rate, latency_p95, score_distribution_entropy, throughput
- Alert generation and callback
- Report generation, health state computation, health score
- Save/load round-trip
- High-level monitor (HighLevelDetectorHealthMonitor)
- Edge cases: empty values, no checks, max_history cap, clear_alerts
"""

from __future__ import annotations

import asyncio
import datetime
import json
import tempfile
from pathlib import Path

import pytest

from textforensics.observatory import (
    AlertSeverity,
    DetectorHealthMonitor,
    DetectorHealthReport,
    HealthCheck,
    HealthState,
    HighLevelDetectorHealthMonitor,
    _create_error_rate_check,
    _create_latency_check,
    _create_score_distribution_check,
    _create_throughput_check,
    create_detector_health_monitor,
    create_health_monitor,
)


class TestHealthMetric:
    """Tests for HealthMetric dataclass."""

    def test_to_dict(self):
        from textforensics.observatory import HealthMetric

        m = HealthMetric(
            name="latency_ms",
            value=100.5,
            unit="ms",
            timestamp="2024-01-01T00:00:00Z",
            detector_id="det1",
            metadata={"run_id": "abc"},
        )
        d = m.to_dict()
        assert d["name"] == "latency_ms"
        assert d["value"] == 100.5
        assert d["unit"] == "ms"
        assert d["detector_id"] == "det1"
        assert d["metadata"]["run_id"] == "abc"


class TestHealthAlert:
    """Tests for HealthAlert dataclass."""

    def test_to_dict(self):
        from textforensics.observatory import AlertSeverity, HealthAlert

        a = HealthAlert(
            alert_id="alert-123",
            detector_id="det1",
            severity=AlertSeverity.WARNING,
            message="latency high",
            metric_name="latency_ms",
            metric_value=5000.0,
            threshold=3000.0,
            timestamp="2024-01-01T00:00:00Z",
            metadata={"p95": 5000.0},
        )
        d = a.to_dict()
        assert d["alert_id"] == "alert-123"
        assert d["detector_id"] == "det1"
        assert d["severity"] == "warning"
        assert d["metric_name"] == "latency_ms"


class TestHealthCheck:
    """Tests for HealthCheck and built-in check factories."""

    def test_evaluate_empty_values_returns_none(self):
        check = _create_latency_check()
        assert check.evaluate([], detector_id="d1") is None

    def test_evaluate_passing_returns_none(self):
        check = _create_latency_check()
        # 25 values well under threshold
        assert check.evaluate([100.0] * 25, detector_id="d1") is None

    def test_evaluate_failing_returns_alert_with_detector_id(self):
        check = _create_latency_check()
        # 25 values over critical threshold (10000)
        alert = check.evaluate([12000.0] * 25, detector_id="d1")
        assert alert is not None
        assert alert.detector_id == "d1"
        assert alert.severity == AlertSeverity.CRITICAL

    def test_evaluate_failing_returns_alert_warning_severity(self):
        check = _create_latency_check()
        # Between warning (3000) and critical (10000)
        alert = check.evaluate([5000.0] * 25, detector_id="d1")
        assert alert is not None
        assert alert.severity == AlertSeverity.WARNING

    def test_error_rate_check_source_metric_is_error(self):
        check = _create_error_rate_check()
        assert check.source_metric == "error"

    def test_score_distribution_check_source_metric_is_score(self):
        check = _create_score_distribution_check()
        assert check.source_metric == "score"

    def test_throughput_check_source_metric_is_request_timestamp(self):
        check = _create_throughput_check()
        assert check.source_metric == "request_timestamp"


class TestDetectorHealthMonitor:
    """Tests for DetectorHealthMonitor."""

    def test_record_latency(self):
        m = DetectorHealthMonitor()
        m.record_latency("d1", 100.0)
        assert len(m._metrics["d1"]["latency_ms"]) == 1
        assert m._metrics["d1"]["latency_ms"][0].value == 100.0

    def test_record_error(self):
        m = DetectorHealthMonitor()
        m.record_error("d1", True)
        m.record_error("d1", False)
        assert len(m._metrics["d1"]["error"]) == 2
        assert m._metrics["d1"]["error"][0].value == 1.0
        assert m._metrics["d1"]["error"][1].value == 0.0

    def test_record_score(self):
        m = DetectorHealthMonitor()
        m.record_score("d1", 0.5)
        assert len(m._metrics["d1"]["score"]) == 1
        assert m._metrics["d1"]["score"][0].value == 0.5

    def test_record_request(self):
        m = DetectorHealthMonitor()
        m.record_request("d1")
        assert len(m._metrics["d1"]["request_timestamp"]) == 1

    def test_error_rate_critical_when_all_errors(self):
        m = DetectorHealthMonitor()
        for _ in range(3):
            m.record_error("d1", True)
        r = m.get_report("d1")
        assert r.overall_state == HealthState.CRITICAL
        assert len(r.alerts) >= 1

    def test_error_rate_critical_at_33_percent(self):
        # 33% > 10% critical threshold
        m = DetectorHealthMonitor()
        for _ in range(3):
            m.record_error("d1", True)
        for _ in range(6):
            m.record_error("d1", False)
        r = m.get_report("d1")
        assert r.overall_state == HealthState.CRITICAL

    def test_error_rate_degraded_at_6_percent(self):
        # 6% between warning (5%) and critical (10%)
        m = DetectorHealthMonitor()
        m.record_error("d1", True)
        for _ in range(15):
            m.record_error("d1", False)
        r = m.get_report("d1")
        assert r.overall_state == HealthState.DEGRADED

    def test_error_rate_healthy_under_5_percent(self):
        # < 5% warning threshold
        m = DetectorHealthMonitor()
        for _ in range(20):
            m.record_error("d1", False)
        m.record_error("d1", True)  # 1/21 = 4.76%
        r = m.get_report("d1")
        assert r.overall_state == HealthState.HEALTHY
        assert r.health_score == 1.0

    def test_no_errors_healthy(self):
        m = DetectorHealthMonitor()
        for _ in range(10):
            m.record_error("d1", False)
        r = m.get_report("d1")
        assert r.overall_state == HealthState.HEALTHY
        assert r.health_score == 1.0

    def test_latency_degraded_p95_over_3s(self):
        m = DetectorHealthMonitor()
        for _ in range(25):
            m.record_latency("d1", 5000.0)  # p95 = 5000 > 3000 warning
        r = m.get_report("d1")
        assert r.overall_state == HealthState.DEGRADED

    def test_latency_critical_p95_over_10s(self):
        m = DetectorHealthMonitor()
        for _ in range(25):
            m.record_latency("d1", 12000.0)  # p95 = 12000 > 10000 critical
        r = m.get_report("d1")
        assert r.overall_state == HealthState.CRITICAL

    def test_latency_healthy_under_threshold(self):
        m = DetectorHealthMonitor()
        for _ in range(25):
            m.record_latency("d1", 100.0)
        r = m.get_report("d1")
        assert r.overall_state == HealthState.HEALTHY

    def test_uniform_scores_triggers_entropy_alert(self):
        m = DetectorHealthMonitor()
        # 20 identical scores -> single bin -> entropy 0 -> alert
        for _ in range(20):
            m.record_score("d1", 0.5)
        r = m.get_report("d1")
        # May be DEGRADED or CRITICAL depending on entropy ratio
        assert r.overall_state in (HealthState.DEGRADED, HealthState.CRITICAL)

    def test_diverse_scores_healthy(self):
        m = DetectorHealthMonitor()
        import random

        random.seed(42)
        for _ in range(100):
            m.record_score("d1", random.random())
        r = m.get_report("d1")
        # High entropy should be healthy
        assert r.overall_state == HealthState.HEALTHY

    def test_insufficient_scores_skipped(self):
        m = DetectorHealthMonitor()
        for _ in range(5):  # < 10 minimum for entropy check
            m.record_score("d1", 0.5)
        r = m.get_report("d1")
        # Entropy check skipped for lack of samples, and no other
        # check has evidence: fewer-than-minimum samples count as no
        # evidence (S18), never as a pass, so the report is UNKNOWN.
        assert r.overall_state == HealthState.UNKNOWN
        assert r.health_score == 0.0

    def test_throughput_low_triggers_warning(self):
        m = DetectorHealthMonitor()
        # 2 requests in the last minute: 2/60 = 0.0333 rps, below
        # the declared 0.1 critical threshold (S17: the old test
        # expected healthy here from incorrect arithmetic).
        m.record_request("d1")
        m.record_request("d1")
        r = m.get_report("d1")
        assert r.overall_state == HealthState.CRITICAL
        # 30 requests in the last minute: 30/60 = 0.5 rps, at the
        # declared warning threshold, so the check passes.
        m2 = DetectorHealthMonitor()
        for _ in range(30):
            m2.record_request("d2")
        r2 = m2.get_report("d2")
        assert r2.overall_state == HealthState.HEALTHY

    def test_alert_callback_fires_once_per_anomaly(self):
        # A sustained anomaly is one incident: the callback fires on
        # the state transition, not on every re-evaluation while the
        # condition keeps firing (S19).
        hits = []
        m = DetectorHealthMonitor(alert_callback=lambda a: hits.append(a))
        for _ in range(5):
            m.record_error("d1", True)
        assert len(hits) == 1

    def test_clear_alerts_for_specific_detector(self):
        m = DetectorHealthMonitor()
        for _ in range(5):
            m.record_error("d1", True)
        for _ in range(3):
            m.record_error("d2", True)
        # One sustained anomaly per detector is one stored alert (S19).
        n = m.clear_alerts("d1")
        assert n == 1
        assert len(m.get_all_alerts()) == 1
        assert all(a.detector_id == "d2" for a in m.get_all_alerts())

    def test_clear_all_alerts(self):
        m = DetectorHealthMonitor()
        for _ in range(5):
            m.record_error("d1", True)
        n = m.clear_alerts()
        assert n == 1
        assert len(m.get_all_alerts()) == 0

    def test_get_all_alerts_since_filter(self):
        m = DetectorHealthMonitor()
        for _ in range(3):
            m.record_error("d1", True)
        before = datetime.datetime.now(datetime.UTC) - datetime.timedelta(seconds=1)
        alerts = m.get_all_alerts(since=before)
        assert len(alerts) == 1
        after = datetime.datetime.now(datetime.UTC) + datetime.timedelta(seconds=1)
        assert len(m.get_all_alerts(since=after)) == 0

    def test_recorded_metric_metadata_is_independent_of_the_input(self):
        monitor = DetectorHealthMonitor()
        submitted = {"slice": {"names": ["news"]}}
        monitor.record_metric("d1", "latency_ms", 25, metadata=submitted)
        submitted["slice"]["names"].append("essays")

        [metric] = monitor.get_report("d1").metrics["latency_ms"]
        assert metric.metadata == {"slice": {"names": ["news"]}}

    def test_health_report_and_its_dictionary_own_their_metadata(self):
        monitor = DetectorHealthMonitor()
        monitor.record_metric("d1", "latency_ms", 25, metadata={"slice": {"names": ["news"]}})
        report = monitor.get_report("d1")
        [metric] = report.metrics["latency_ms"]
        [exported_metric] = report.to_dict()["metrics"]["latency_ms"]
        exported_metric["metadata"]["slice"]["names"].append("essays")
        assert metric.metadata == {"slice": {"names": ["news"]}}

        metric.metadata["slice"]["names"].append("reports")
        [latest] = monitor.get_report("d1").metrics["latency_ms"]
        assert latest.metadata == {"slice": {"names": ["news"]}}

    def test_monitor_alert_consumers_own_their_metadata(self):
        def callback(alert):
            alert.metadata["reviewed"] = True

        monitor = DetectorHealthMonitor(alert_callback=callback)
        monitor.record_error("d1", True)
        [alert] = monitor.get_all_alerts()
        assert alert.metadata == {}

        alert.metadata["reviewed"] = False
        since = datetime.datetime.fromisoformat(alert.timestamp)
        [latest] = monitor.get_all_alerts(since=since)
        assert latest.metadata == {}
        [rendered] = monitor.get_report("d1").to_dict()["alerts"]
        assert rendered["metadata"] == {}

    def test_report_save_load_roundtrip(self):
        m = DetectorHealthMonitor()
        for _ in range(5):
            m.record_error("d1", True)
        r = m.get_report("d1")
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "report.json"
            assert r.save(p) is True
            loaded = DetectorHealthReport.load(p)
            assert loaded is not None
            assert loaded.detector_id == "d1"
            assert loaded.overall_state == HealthState.CRITICAL
            assert loaded.health_score == r.health_score
            assert len(loaded.alerts) == len(r.alerts)

    @pytest.mark.parametrize("value", [float("nan"), float("inf"), float("-inf")])
    def test_report_save_preserves_previous_bytes_when_metadata_is_nonfinite(
        self, tmp_path: Path, value: float
    ) -> None:
        report = DetectorHealthMonitor().get_report("d1")
        path = tmp_path / "health.json"
        assert report.save(path)
        original = path.read_bytes()

        report.metadata["review"] = {"measurements": [value]}
        assert report.save(path) is False
        assert path.read_bytes() == original

    @pytest.mark.parametrize("token", ["NaN", "Infinity", "-Infinity", "1e999"])
    def test_report_load_rejects_nonfinite_nested_metadata(
        self, tmp_path: Path, token: str
    ) -> None:
        report = DetectorHealthMonitor().get_report("d1")
        report.metadata["review"] = ["PLACEHOLDER"]
        payload = json.dumps(report.to_dict()).replace('"PLACEHOLDER"', token)
        path = tmp_path / "health.json"
        path.write_text(payload, encoding="utf-8")

        assert DetectorHealthReport.load(path) is None

    def test_report_load_nonexistent_returns_none(self):
        result = DetectorHealthReport.load(
            Path("/nonexistent_path_that_does_not_exist/report.json")
        )
        assert result is None

    def test_report_load_corrupted_returns_none(self):
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "bad.json"
            p.write_text("not json")
            result = DetectorHealthReport.load(p)
            assert result is None

    def test_max_history_cap_enforced(self):
        m = DetectorHealthMonitor(max_history=5)
        for _ in range(100):
            m.record_latency("d1", 1.0)
        assert len(m._metrics["d1"]["latency_ms"]) == 5

    def test_no_checks_returns_unknown(self):
        m = DetectorHealthMonitor()
        m._health_checks.pop("d1", None)
        m.record_metric("d1", "random", 1.0)
        r = m.get_report("d1")
        assert r.overall_state == HealthState.UNKNOWN
        assert r.health_score == 0.0

    def test_get_report_for_unobserved_detector(self):
        report = DetectorHealthMonitor().get_report("d1")

        assert report.detector_id == "d1"
        assert report.overall_state == HealthState.UNKNOWN
        assert report.health_score == 0.0
        assert report.metrics == {}
        assert report.alerts == []
        assert report.metadata["last_observation_at"] is None

    def test_multiple_get_report_calls_no_alert_duplication(self):
        m = DetectorHealthMonitor()
        for _ in range(5):
            m.record_error("d1", True)
        a1 = len(m.get_report("d1").alerts)
        a2 = len(m.get_report("d1").alerts)
        assert a1 == a2 == 1

    def test_compute_overall_health_does_not_mutate_alerts(self):
        """_compute_overall_health must not append to self._alerts."""
        m = DetectorHealthMonitor()
        for _ in range(5):
            m.record_error("d1", True)
        initial_count = len(m._alerts)
        # Call get_report multiple times
        for _ in range(5):
            m.get_report("d1")
        # Alert count should not have grown
        assert len(m._alerts) == initial_count


class TestHighLevelDetectorHealthMonitor:
    """Tests for HighLevelDetectorHealthMonitor."""

    def test_alert_callback_reads_a_complete_result(self):
        reports = []

        def capture(alert):
            reports.append(monitor.get_detector_health(alert.detector_id))

        monitor = create_detector_health_monitor(alert_callback=capture)
        monitor.record_detector_result("d1", 10100.0, score=0.5)

        first = reports[0]
        assert set(first.metrics) == {"latency_ms", "score", "error", "request_timestamp"}
        assert {items[0].timestamp for items in first.metrics.values()} == {first.last_updated}
        assert first.metrics["error"][0].value == 0.0
        assert (
            first.metrics["request_timestamp"][0].value
            == datetime.datetime.fromisoformat(first.last_updated).timestamp()
        )

    def test_invalid_result_preserves_the_existing_observations(self):
        monitor = create_detector_health_monitor()
        monitor.record_detector_result("d1", 10.0)
        before = monitor.get_detector_health("d1").to_dict()

        with pytest.raises(ValueError, match="metric 'score' value must be finite"):
            monitor.record_detector_result("d1", 10100.0, score=float("nan"), is_error=True)

        assert monitor.get_detector_health("d1").to_dict() == before

    def test_callback_failure_leaves_the_result_and_alert_history_complete(self):
        def fail(_alert):
            raise RuntimeError("callback unavailable")

        monitor = create_detector_health_monitor(alert_callback=fail)
        with pytest.raises(RuntimeError, match="callback unavailable"):
            monitor.record_detector_result("d1", 10100.0, score=0.5, is_error=True)

        report = monitor.get_detector_health("d1")
        assert set(report.metrics) == {"latency_ms", "score", "error", "request_timestamp"}
        assert report.metrics["error"][0].value == 1.0
        assert [alert.metric_name for alert in report.alerts] == [
            "latency_ms",
            "error_rate",
            "throughput_rps",
        ]
        monitor.record_detector_result("d1", 10100.0, score=0.5, is_error=True)
        assert monitor.get_alerts() == report.alerts

    def test_record_detector_result_records_both_success_and_failure(self):
        h = create_detector_health_monitor()
        h.record_detector_result("dx", 100.0, score=0.5, is_error=False)
        h.record_detector_result("dx", 100.0, score=0.5, is_error=True)
        rh = h.get_detector_health("dx")
        # 1/2 = 50% error -> CRITICAL
        assert rh.overall_state == HealthState.CRITICAL

    def test_record_detector_result_low_error_rate_healthy(self):
        h = create_detector_health_monitor()
        import random

        random.seed(42)
        # 30 results: 30 requests in the last minute is 0.5 rps, at
        # the throughput warning threshold (S17), and 1/30 = 3.33%
        # errors is under the 5% error warning threshold.
        for _ in range(29):
            h.record_detector_result("dy", 100.0, score=random.random(), is_error=False)
        h.record_detector_result("dy", 100.0, score=0.5, is_error=True)
        rh = h.get_detector_health("dy")
        assert rh.overall_state == HealthState.HEALTHY

    def test_get_all_health(self):
        h = create_detector_health_monitor()
        import random

        random.seed(7)
        # 30 results each: enough requests for the throughput check
        # to pass (30/60 = 0.5 rps, S17) while keeping d2 critical
        # on its 100% error rate. Scores vary so the entropy check
        # does not fire on a uniform series.
        for _ in range(30):
            h.record_detector_result("d1", 10.0, score=random.random(), is_error=False)
        for _ in range(30):
            h.record_detector_result("d2", 10.0, score=random.random(), is_error=True)
        all_health = h.get_all_health()
        assert "d1" in all_health
        assert "d2" in all_health
        assert all_health["d1"].overall_state == HealthState.HEALTHY
        assert all_health["d2"].overall_state == HealthState.CRITICAL

    def test_check_detector_health_returns_state_and_score(self, monkeypatch):
        h = create_detector_health_monitor()
        import random

        random.seed(11)
        for _ in range(30):
            h.record_detector_result("d1", 10.0, score=random.random(), is_error=False)

        def unexpected_report(detector_id):
            raise AssertionError(f"State-only check requested a full report for {detector_id}")

        monkeypatch.setattr(h.monitor, "get_report", unexpected_report)
        state, score = h.check_detector_health("d1")
        assert state == HealthState.HEALTHY
        assert score == 1.0


class TestFactoryFunctions:
    """Tests for create_health_monitor and create_detector_health_monitor."""

    def test_create_health_monitor_returns_detector_health_monitor(self):
        m = create_health_monitor(max_history=100, alert_callback=None)
        assert isinstance(m, DetectorHealthMonitor)
        assert m.max_history == 100

    def test_create_detector_health_monitor_returns_high_level(self):
        h = create_detector_health_monitor(max_history=200, alert_callback=None)
        assert isinstance(h, HighLevelDetectorHealthMonitor)
        assert h.monitor.max_history == 200


class TestDetectorHealthMonitorAsyncLock:
    """Tests for the asyncio lock used in DetectorHealthMonitor."""

    def test_async_lock_is_initialized(self):
        m = DetectorHealthMonitor()
        assert isinstance(m._lock, asyncio.Lock)


class TestDetectorHealthMonitorEdgeCases:
    """Edge case and regression tests."""

    def test_record_metric_with_metadata(self):
        m = DetectorHealthMonitor()
        m.record_metric("d1", "custom", 42.0, "units", {"key": "value"})
        assert m._metrics["d1"]["custom"][0].metadata == {"key": "value"}

    def test_report_includes_metrics_and_alerts(self):
        m = DetectorHealthMonitor()
        m.record_latency("d1", 100.0)
        m.record_error("d1", True)
        r = m.get_report("d1")
        assert "latency_ms" in r.metrics
        assert "error" in r.metrics
        assert len(r.alerts) >= 0

    def test_alert_contains_all_fields(self):
        m = DetectorHealthMonitor()
        m.record_latency("d1", 12000.0)  # Critical
        r = m.get_report("d1")
        alert = r.alerts[0]
        assert alert.alert_id.startswith("alert-")
        assert alert.detector_id == "d1"
        assert alert.severity == AlertSeverity.CRITICAL
        assert alert.metric_name == "latency_ms"
        assert alert.metric_value == 12000.0
        assert alert.threshold == 10000.0
        assert isinstance(alert.timestamp, str)

    def test_multiple_detectors_independent(self):
        m = DetectorHealthMonitor()
        for _ in range(10):
            m.record_error("a", True)
            m.record_error("b", False)
        ra = m.get_report("a")
        rb = m.get_report("b")
        assert ra.overall_state == HealthState.CRITICAL
        assert rb.overall_state == HealthState.HEALTHY


if __name__ == "__main__":
    pytest.main([__file__, "-v"])


@pytest.mark.parametrize("timestamp", ["not-a-date", 123])
def test_invalid_health_metric_timestamp_does_not_change_observations(timestamp):
    monitor = DetectorHealthMonitor()
    monitor.record_metric("d1", "latency_ms", 25)
    before = monitor.get_report("d1").metrics["latency_ms"]
    with pytest.raises(ValueError, match="timestamp"):
        monitor.record_metric("d1", "latency_ms", 50, timestamp=timestamp)
    assert monitor.get_report("d1").metrics["latency_ms"] == before


def test_health_check_failure_below_severity_thresholds_is_not_an_alert():
    check = HealthCheck(
        name="custom latency",
        metric_name="latency_ms",
        check_fn=lambda values: (False, max(values)),
        warning_threshold=100.0,
        critical_threshold=200.0,
    )
    assert check.evaluate([50.0], detector_id="fixture") is None
    assert check.evaluate([100.0], detector_id="fixture").severity is AlertSeverity.WARNING


def test_oversized_integer_health_metric_does_not_change_observations():
    monitor = DetectorHealthMonitor()
    monitor.record_metric("d1", "latency_ms", 25)
    before = monitor.get_report("d1").metrics["latency_ms"]
    with pytest.raises(ValueError, match="latency_ms.*finite"):
        monitor.record_metric("d1", "latency_ms", 10**400)
    assert monitor.get_report("d1").metrics["latency_ms"] == before
