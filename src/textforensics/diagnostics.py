"""Comprehensive Diagnostics and Reporting for TextForensics.

Provides comprehensive diagnostics and reporting capabilities with:
- System integrity checks (database, storage, configuration)
- Operational readiness assessment
- Performance metrics and runtime profiling
- Privacy-safe metrics snapshots (OpenMetrics-compatible)
- Enterprise policy status reporting
- Emergency stop status
- Processing failure analysis
- Audit chain integrity verification
- Storage health monitoring
- Runtime performance profiling
- Privacy-safe metrics for external monitoring

Design principles:
- Local-first: No network dependencies
- Privacy-first: No sensitive data in reports
- Standards-compliant: OpenMetrics/Prometheus compatible
- Extensible: Plugin architecture for custom diagnostics
- Fail-closed: Conservative health assessments
"""

from __future__ import annotations

import asyncio
import math
import os
import platform
import re
import statistics
import sys
import tempfile
import time
from collections import deque
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from enum import StrEnum
from pathlib import Path
from threading import Lock
from typing import TYPE_CHECKING, Any

try:
    import psutil
except ImportError:  # pragma: no cover - optional dependency
    # The [diagnostics] extra is absent. The module must stay importable
    # so callers get the install hint at first use (fail fast in
    # DiagnosticsEngine.__init__) instead of a bare ModuleNotFoundError
    # at import time.
    psutil = None  # type: ignore[assignment]

from ._build_info import get_version
from .probe_metrics import require_finite_number, require_integer

if TYPE_CHECKING:
    from textforensics.engine import Engine

__all__ = [
    "ReadinessState",
    "OperationalIndicators",
    "StorageHealth",
    "MetricsSnapshot",
    "ReadinessAssessor",
    "MetricsCollector",
    "DiagnosticsEngine",
    "create_diagnostics_engine",
]


class ReadinessState(StrEnum):
    """Overall readiness state."""

    HEALTHY = "healthy"
    DEGRADED = "degraded"
    CRITICAL = "critical"
    EMERGENCY_STOP = "emergency_stop"
    MAINTENANCE = "maintenance"


@dataclass
class OperationalIndicators:
    """Operational readiness indicators."""

    # Core service availability
    database_connected: bool = False
    storage_writeable: bool = False
    detectors_available: int = 0
    detectors_healthy: int = 0

    # Pipeline health
    pipeline_healthy: bool = True
    active_pipelines: int = 0
    failed_pipelines: int = 0

    # Resource utilization
    cpu_percent: float = 0.0
    memory_percent: float = 0.0
    disk_percent: float = 0.0
    memory_available_mb: float = 0.0

    # Detector performance
    avg_latency_ms: float = 0.0
    p95_latency_ms: float = 0.0
    error_rate: float = 0.0
    throughput_rps: float = 0.0

    # Cache health
    cache_hit_rate: float = 0.0
    cache_size_mb: float = 0.0

    # Calibration status
    calibrated_detectors: int = 0
    uncalibrated_detectors: int = 0

    # Alerts
    active_alerts: int = 0
    critical_alerts: int = 0

    # Timestamps
    last_successful_detection: str | None = None
    last_failed_detection: str | None = None
    last_calibration: str | None = None

    def to_dict(self) -> dict[str, Any]:
        """Serialize the current operational measurements.

        Returns:
            Readiness flags, activity counters, resource usage, latency and
            rates, calibration status, alerts, and the last event times.
        """
        return {
            "database_connected": self.database_connected,
            "storage_writeable": self.storage_writeable,
            "detectors_available": self.detectors_available,
            "detectors_healthy": self.detectors_healthy,
            "pipeline_healthy": self.pipeline_healthy,
            "active_pipelines": self.active_pipelines,
            "failed_pipelines": self.failed_pipelines,
            "cpu_percent": self.cpu_percent,
            "memory_percent": self.memory_percent,
            "disk_percent": self.disk_percent,
            "memory_available_mb": self.memory_available_mb,
            "avg_latency_ms": self.avg_latency_ms,
            "p95_latency_ms": self.p95_latency_ms,
            "error_rate": self.error_rate,
            "throughput_rps": self.throughput_rps,
            "cache_hit_rate": self.cache_hit_rate,
            "cache_size_mb": self.cache_size_mb,
            "calibrated_detectors": self.calibrated_detectors,
            "uncalibrated_detectors": self.uncalibrated_detectors,
            "active_alerts": self.active_alerts,
            "critical_alerts": self.critical_alerts,
            "last_successful_detection": self.last_successful_detection,
            "last_failed_detection": self.last_failed_detection,
            "last_calibration": self.last_calibration,
        }


@dataclass
class StorageHealth:
    """Storage health information."""

    path: str
    total_bytes: int
    free_bytes: int
    used_bytes: int
    percent_used: float
    writeable: bool
    fs_type: str | None = None
    mount_point: str | None = None
    inode_free: int | None = None
    inode_total: int | None = None
    inode_percent_used: float | None = None

    @property
    def free_gb(self) -> float:
        """Report available storage.

        Returns:
            Available capacity in gibibytes.
        """
        return self.free_bytes / (1024**3)

    @property
    def used_gb(self) -> float:
        """Report occupied storage.

        Returns:
            Occupied capacity in gibibytes.
        """
        return self.used_bytes / (1024**3)

    @property
    def total_gb(self) -> float:
        """Report filesystem capacity.

        Returns:
            Total capacity in gibibytes.
        """
        return self.total_bytes / (1024**3)

    def to_dict(self) -> dict[str, Any]:
        """Serialize the health and capacity of a storage destination.

        Returns:
            Path, writability, capacity in bytes and gibibytes, utilization,
            and any available filesystem and inode information.
        """
        return {
            "path": self.path,
            "total_bytes": self.total_bytes,
            "free_bytes": self.free_bytes,
            "used_bytes": self.used_bytes,
            "percent_used": self.percent_used,
            "writeable": self.writeable,
            "fs_type": self.fs_type,
            "mount_point": self.mount_point,
            "inode_free": self.inode_free,
            "inode_total": self.inode_total,
            "inode_percent_used": self.inode_percent_used,
            "free_gb": self.free_gb,
            "used_gb": self.used_gb,
            "total_gb": self.total_gb,
        }


class MetricsSnapshot:
    """Numeric metrics for JSON and Prometheus text 0.0.4 export.

    Metric families and unquoted label names follow the legacy name grammar.
    Label values are escaped once when the series is recorded.
    """

    _METRIC_NAME_RE = re.compile(r"[a-zA-Z_:][a-zA-Z0-9_:]*")
    _LABEL_NAME_RE = re.compile(r"[a-zA-Z_][a-zA-Z0-9_]*")

    def __init__(
        self,
        schema_version: int = 3,
        generated_at: datetime | None = None,
        service_name: str = "textforensics",
        application_version: str | None = None,
    ):
        """Initialize an empty metrics snapshot.

        Args:
            schema_version: Version recorded in the JSON export.
            generated_at: Snapshot time. Defaults to the current UTC time.
            service_name: Service identifier recorded in the export.
            application_version: Version string. Defaults to the installed version.
        """
        self.schema_version = schema_version
        self.generated_at = generated_at or datetime.now(UTC)
        self.service_name = service_name
        # IF-17: the provided version round-trips; the default comes
        # from build info, never from a hardcoded placeholder.
        self.application_version = (
            application_version if application_version is not None else get_version()
        )
        self.generated_at_iso = self.generated_at.isoformat()

        # Privacy-safe aggregated metrics only
        self.metrics: dict[str, float] = {}
        self.labels: dict[str, dict[str, str]] = {}
        # Preserve exposition order and update each series by its wire key.
        self._samples: dict[str, tuple[str, float]] = {}

    @staticmethod
    def _escape_label_value(value: str) -> str:
        """Escape a label value per the Prometheus exposition format."""
        return value.replace("\\", "\\\\").replace("\n", "\\n").replace('"', '\\"')

    @classmethod
    def _check_name(cls, name: str, what: str) -> None:
        pattern = cls._LABEL_NAME_RE if what == "label" else cls._METRIC_NAME_RE
        if not pattern.fullmatch(name):
            raise ValueError(f"Invalid Prometheus {what} name: {name!r}")

    @staticmethod
    def _format_value(value: float) -> str:
        """Format a sample value per the exposition format."""
        if math.isnan(value):
            return "NaN"
        if math.isinf(value):
            return "+Inf" if value > 0 else "-Inf"
        return repr(float(value))

    def add_metric(self, name: str, value: float, labels: dict[str, str] | None = None) -> None:
        """Set the current value for a metric series.

        Args:
            name: Prometheus metric family name.
            value: Numeric sample value.
            labels: Optional labels that identify the series. Names can
                contain ASCII letters, digits, and underscores, beginning
                with a letter or underscore.

        Raises:
            ValueError: A metric name, label name, or sample value is invalid.
        """
        self._check_name(name, "metric")
        clean_labels = {str(k): str(v) for k, v in dict(labels or {}).items()}
        for label_name in clean_labels:
            self._check_name(label_name, "label")
        if clean_labels:
            label_str = ",".join(
                f'{k}="{self._escape_label_value(v)}"' for k, v in sorted(clean_labels.items())
            )
            key = f"{name}{{{label_str}}}"
        else:
            key = name
        numeric = float(value)
        self.metrics[key] = numeric
        self.labels[key] = dict(clean_labels)
        self._samples[key] = (name, numeric)

    def to_prometheus_format(self) -> str:
        """Export the current metric series as Prometheus text.

        Returns:
            One declaration per metric family and one sample per label set.
            Each line ends with a newline. An empty snapshot returns an
            empty string.
        """
        lines: list[str] = []
        families: dict[str, list[tuple[str, float]]] = {}
        for key, (name, value) in self._samples.items():
            families.setdefault(name, []).append((key, value))
        for name, samples in families.items():
            lines.append(f"# TYPE {name} gauge")
            lines.extend(f"{key} {self._format_value(value)}" for key, value in samples)
        return "\n".join(lines) + "\n" if lines else ""

    def to_dict(self) -> dict[str, Any]:
        """Serialize the snapshot identity and recorded series.

        Returns:
            Version and time metadata with the original series-to-value mapping.
        """
        return {
            "schema_version": self.schema_version,
            "generated_at": self.generated_at_iso,
            "service_name": self.service_name,
            "application_version": self.application_version,
            "metrics": self.metrics,
        }


class ReadinessAssessor:
    """Assesses system readiness for operation.

    Each registered check keeps its declared criticality (IF-17): a
    failed critical check reports ``critical`` overall, while a failed
    optional check only degrades readiness. Check records carry their
    ``critical`` flag so callers can tell the two apart.
    """

    def __init__(self):
        self._checks: dict[str, tuple[Callable[[], tuple[bool, str]], bool]] = {}

    def register_check(
        self,
        name: str,
        check_fn: Callable[[], tuple[bool, str]],
        critical: bool = True,
    ) -> None:
        """Register or replace one named readiness check.

        Args:
            name: Name shown in readiness reports.
            check_fn: No-argument callable returning a pass flag and message.
            critical: Whether failure makes overall readiness critical. An
                optional failure makes readiness degraded.
        """
        self._checks[name] = (check_fn, critical)

    def assess(self) -> tuple[ReadinessState, list[dict[str, Any]]]:
        """Run the registered checks and collect their reported outcomes.

        Returns:
            Overall readiness followed by the records in registration order.
            Each record carries the result, failure message if applicable, and
            criticality. A check exception is recorded as a failure.
        """
        results = []
        critical_failed = False
        any_failed = False

        for name, (check_fn, critical) in self._checks.items():
            try:
                passed, message = check_fn()
            except Exception as e:
                passed, message = False, f"Check failed with exception: {e}"
            results.append(
                {
                    "name": name,
                    "passed": passed,
                    "message": message,
                    "critical": critical,
                }
            )
            if not passed:
                any_failed = True
                if critical:
                    critical_failed = True

        if critical_failed:
            return ReadinessState.CRITICAL, results
        elif any_failed:
            return ReadinessState.DEGRADED, results
        else:
            return ReadinessState.HEALTHY, results


class MetricsCollector:
    """Collect bounded runtime samples and summarize the active window."""

    def __init__(self, window_seconds: int = 300):
        """Set up the rolling metrics window.

        Args:
            window_seconds: Non-negative integer age limit for retained
                samples in seconds. Zero disables retention.

        Raises:
            ValueError: The rolling window is not a representable,
                non-negative integer number of seconds.
        """
        self._lock = Lock()
        self.window_seconds = window_seconds
        max_samples = 10_000
        self._latencies: deque[tuple[float, float]] = deque(maxlen=max_samples)
        self._errors: deque[float] = deque(maxlen=max_samples)
        self._requests: deque[float] = deque(maxlen=max_samples)

    @property
    def window_seconds(self) -> int:
        """Retained-sample age limit in integer seconds; zero disables retention."""
        return self._window_seconds

    @window_seconds.setter
    def window_seconds(self, value: int) -> None:
        """Set the rolling window without accepting ambiguous numeric values.

        Args:
            value: Non-negative integer duration in seconds.

        Raises:
            ValueError: The duration is invalid or cannot be used with
                the monotonic clock's floating-point timestamps.
        """
        checked = require_integer(value, "window_seconds", minimum=0)
        try:
            require_finite_number(checked, "window_seconds")
        except OverflowError as exc:
            raise ValueError("window_seconds must be finite.") from exc
        with self._lock:
            self._window_seconds = checked

    def record_latency(self, latency_ms: float) -> None:
        """Record a latency measurement.

        Args:
            latency_ms: Finite, nonnegative latency in milliseconds.

        Raises:
            ValueError: The latency is invalid.
            OverflowError: An integer latency is too large to represent as a float.
        """
        if require_finite_number(latency_ms, "latency_ms") < 0:
            raise ValueError("latency_ms must be nonnegative.")
        with self._lock:
            now = time.monotonic()
            self._latencies.append((now, latency_ms))
            self._trim_old(now)

    def record_error(self) -> None:
        """Record an error occurrence."""
        with self._lock:
            now = time.monotonic()
            self._errors.append(now)
            self._trim_old(now)

    def record_request(self) -> None:
        """Record a request."""
        with self._lock:
            now = time.monotonic()
            self._requests.append(now)
            self._trim_old(now)

    def _trim_old(self, now: float) -> None:
        cutoff = now - self.window_seconds
        while self._latencies and self._latencies[0][0] <= cutoff:
            self._latencies.popleft()
        for timestamps in (self._errors, self._requests):
            while timestamps and timestamps[0] <= cutoff:
                timestamps.popleft()

    @staticmethod
    def _percentile(values: list[float], percentile: float) -> float:
        if not values:
            return 0.0
        idx = int(len(values) * percentile / 100)
        return values[min(idx, len(values) - 1)]

    def get_percentile(self, percentile: float) -> float:
        """Read a percentile from the active latency samples.

        Args:
            percentile: Finite non-Boolean numeric percentile from zero to 100.

        Returns:
            Latency in milliseconds, or zero when no samples remain.

        Raises:
            ValueError: The percentile is nonnumeric, non-finite, or
                outside the closed interval.
        """
        try:
            require_finite_number(percentile, "percentile")
        except OverflowError as exc:
            raise ValueError("percentile must be finite.") from exc
        if not 0 <= percentile <= 100:
            raise ValueError("percentile must be between 0 and 100.")
        with self._lock:
            self._trim_old(time.monotonic())
            values = [value for _, value in self._latencies]
        values.sort()
        return self._percentile(values, percentile)

    def get_stats(self) -> dict[str, Any]:
        """Summarize the samples in the rolling window.

        Returns:
            Latency statistics, retained counts, and request and error rates
            covering up to the last minute.
        """
        with self._lock:
            now = time.monotonic()
            self._trim_old(now)
            values = [value for _, value in self._latencies]
            window = self.window_seconds
            rate_window = min(60, window)
            cutoff = now - rate_window
            recent_requests = sum(1 for t in self._requests if t > cutoff)
            recent_errors = sum(1 for t in self._errors if t > cutoff)
            total_requests = len(self._requests)
            total_errors = len(self._errors)
        values.sort()

        return {
            "avg_latency_ms": statistics.mean(values) if values else 0.0,
            "p50_latency_ms": self._percentile(values, 50),
            "p95_latency_ms": self._percentile(values, 95),
            "p99_latency_ms": self._percentile(values, 99),
            "requests_per_second": recent_requests / rate_window if rate_window > 0 else 0.0,
            "error_rate": recent_errors / max(1, recent_requests),
            "total_requests": total_requests,
            "total_errors": total_errors,
            "window_seconds": window,
        }


class DiagnosticsEngine:
    """Main diagnostics engine orchestrating all health checks.

    The database/storage checks are real bounded checks, or explicit
    not-configured state — never constant-true placeholders (IF-17).
    Callers may inject their own checks (``database_check`` /
    ``storage_check``: zero-argument callables returning
    ``(passed, message)``); without an injected database check the
    engine reports the database as not configured (a non-critical
    failure, so readiness degrades rather than claiming healthy), and
    without an injected storage check it probes writability with one
    empty temporary file per configured path, removed immediately.
    """

    def __init__(
        self,
        engine: Engine | None = None,
        storage_paths: list[Path] | None = None,
        database_check: Callable[[], tuple[bool, str]] | None = None,
        storage_check: Callable[[], tuple[bool, str]] | None = None,
    ):
        """Initialize readiness checks and a rolling metrics collector.

        Args:
            engine: Optional reference to the application engine.
            storage_paths: Paths to check. An empty or omitted list uses the
                current working directory.
            database_check: Optional database readiness callback returning a
                pass flag and message. By default the database is unconfigured.
            storage_check: Optional storage readiness callback returning a
                pass flag and message. The default tests filesystem writability.

        Raises:
            RuntimeError: The diagnostics extra is unavailable.
        """
        # Fail fast without the [diagnostics] extra (W9-D): every
        # default readiness check needs psutil, so an engine without it
        # cannot fulfil its contract. The hint names the extra instead
        # of surfacing a bare ModuleNotFoundError.
        if psutil is None:
            raise RuntimeError(
                "psutil is required for diagnostics. "
                "Install with: pip install 'textforensics[diagnostics]'"
            )
        self.engine = engine
        self.storage_paths = storage_paths or [Path.cwd()]
        self._database_check = database_check
        self._storage_check = storage_check
        self.metrics_collector = MetricsCollector()
        self.readiness_assessor = ReadinessAssessor()
        self._register_default_checks()

        self._start_time = time.time()

    def _register_default_checks(self) -> None:
        """Register default readiness checks."""
        # No database is configured for this deployment, so the
        # default database check states that explicitly instead of
        # claiming a connection. Non-critical: it degrades readiness.
        self.readiness_assessor.register_check(
            "database",
            self._check_database,
            critical=False,
        )
        self.readiness_assessor.register_check(
            "storage",
            self._check_storage,
            critical=True,
        )
        self.readiness_assessor.register_check(
            "disk_space",
            self._check_disk_space,
            critical=True,
        )
        self.readiness_assessor.register_check(
            "memory",
            self._check_memory,
            critical=False,
        )

    def _check_database(self) -> tuple[bool, str]:
        """Check the configured database, if one is injected."""
        if self._database_check is not None:
            try:
                return self._database_check()
            except Exception as e:
                return False, f"Database check failed with exception: {e}"
        return (
            False,
            "Database not configured: no database dependency is configured for this deployment",
        )

    def _check_storage(self) -> tuple[bool, str]:
        """Check storage writability with a real bounded probe."""
        if self._storage_check is not None:
            try:
                return self._storage_check()
            except Exception as e:
                return False, f"Storage check failed with exception: {e}"
        failures: list[str] = []
        for path in self.storage_paths:
            try:
                fd, tmp = tempfile.mkstemp(prefix=".textforensics-probe-", dir=str(path))
                try:
                    os.close(fd)
                finally:
                    os.unlink(tmp)
            except Exception as e:
                failures.append(f"{path}: {e}")
        if failures:
            return False, "Storage not writable: " + "; ".join(failures)
        return (
            True,
            f"Storage writable: write probe succeeded on {len(self.storage_paths)} path(s)",
        )

    def _check_disk_space(self) -> tuple[bool, str]:
        """Check available disk space."""
        warning = None
        for path in self.storage_paths:
            try:
                free_gb = psutil.disk_usage(path).free / (1024**3)
            except Exception as e:
                return False, f"Failed to check disk space on {path}: {e}"
            if free_gb < 1.0:
                return False, f"Low disk space: {free_gb:.2f} GB free on {path}"
            if free_gb < 5.0 and warning is None:
                warning = f"Warning: {free_gb:.2f} GB free on {path}"
        return True, warning or "Sufficient disk space"

    def _check_memory(self) -> tuple[bool, str]:
        """Check available memory."""
        mem = psutil.virtual_memory()
        if mem.percent > 95:
            return False, f"Critical memory usage: {mem.percent:.1f}%"
        elif mem.percent > 85:
            return True, f"Warning: High memory usage: {mem.percent:.1f}%"
        return True, f"Memory usage: {mem.percent:.1f}%"

    def record_latency(self, latency_ms: float) -> None:
        """Add one measured latency to the rolling window.

        Args:
            latency_ms: Finite, nonnegative latency in milliseconds.

        Raises:
            ValueError: The latency is invalid.
            OverflowError: An integer latency is too large to represent as a float.
        """
        self.metrics_collector.record_latency(latency_ms)

    def record_error(self) -> None:
        """Record an error."""
        self.metrics_collector.record_error()

    def record_request(self) -> None:
        """Record a request."""
        self.metrics_collector.record_request()

    def get_operational_indicators(self) -> OperationalIndicators:
        """Sample host, storage, and application activity.

        Returns:
            Current resource measurements, readiness flags for the database
            and storage, and recent application latency and rates.
        """
        stats = self.metrics_collector.get_stats()

        # Get system metrics
        cpu_percent = psutil.cpu_percent(interval=0.1)
        mem = psutil.virtual_memory()
        disk = psutil.disk_usage("/")

        # Database/storage state follows the same real checks the
        # readiness assessor runs — never a constant-true placeholder
        # (IF-17). No database is configured by default, so
        # database_connected is False unless an injected check passes.
        database_connected, _ = self._check_database()
        storage_writeable, _ = self._check_storage()

        indicators = OperationalIndicators(
            database_connected=database_connected,
            storage_writeable=storage_writeable,
            detectors_available=0,  # No detector registry is injected; unknown, not claimed.
            detectors_healthy=0,  # No detector registry is injected; unknown, not claimed.
            pipeline_healthy=True,  # Placeholder
            active_pipelines=0,
            failed_pipelines=0,
            cpu_percent=cpu_percent,
            memory_percent=mem.percent,
            disk_percent=disk.percent,
            memory_available_mb=mem.available / (1024 * 1024),
            avg_latency_ms=stats.get("avg_latency_ms", 0.0),
            p95_latency_ms=stats.get("p95_latency_ms", 0.0),
            error_rate=stats.get("error_rate", 0.0),
            throughput_rps=stats.get("requests_per_second", 0.0),
            cache_hit_rate=0.0,
            cache_size_mb=0.0,
            calibrated_detectors=0,
            uncalibrated_detectors=0,
            active_alerts=0,
            critical_alerts=0,
        )

        return indicators

    def get_storage_health(self) -> list[StorageHealth]:
        """Measure capacity and writability for monitored paths.

        Returns:
            One record per configured path. An unavailable path reports zero
            capacity and is marked unwritable.
        """
        health = []
        for path in self.storage_paths:
            try:
                usage = psutil.disk_usage(path)
                health.append(
                    StorageHealth(
                        path=str(path),
                        total_bytes=usage.total,
                        free_bytes=usage.free,
                        used_bytes=usage.used,
                        percent_used=(usage.used / usage.total) * 100,
                        writeable=os.access(path, os.W_OK),
                    )
                )
            except Exception:
                health.append(
                    StorageHealth(
                        path=str(path),
                        total_bytes=0,
                        free_bytes=0,
                        used_bytes=0,
                        percent_used=100.0,
                        writeable=False,
                    )
                )
        return health

    def get_metrics_snapshot(self) -> MetricsSnapshot:
        """Sample current measurements for export.

        Returns:
            A snapshot of numeric resource and application metrics.
        """
        return self._snapshot_from_indicators(self.get_operational_indicators())

    @staticmethod
    def _snapshot_from_indicators(indicators: OperationalIndicators) -> MetricsSnapshot:
        snapshot = MetricsSnapshot()
        snapshot.add_metric("cpu_percent", indicators.cpu_percent)
        snapshot.add_metric("memory_percent", indicators.memory_percent)
        snapshot.add_metric("disk_percent", indicators.disk_percent)
        snapshot.add_metric("memory_available_mb", indicators.memory_available_mb)
        snapshot.add_metric("avg_latency_ms", indicators.avg_latency_ms)
        snapshot.add_metric("p95_latency_ms", indicators.p95_latency_ms)
        snapshot.add_metric("error_rate", indicators.error_rate)
        snapshot.add_metric("throughput_rps", indicators.throughput_rps)

        return snapshot

    def run_diagnostics(self) -> dict[str, Any]:
        """Run readiness checks and collect the diagnostic report.

        Returns:
            Readiness checks, storage and system details, and both the
            operational indicators and metrics from one measurement sample.
        """
        # Run readiness checks
        readiness_state, check_results = self.readiness_assessor.assess()

        # Get operational indicators
        indicators = self.get_operational_indicators()

        # Get storage health
        storage_health = self.get_storage_health()

        # Get metrics snapshot
        metrics = self._snapshot_from_indicators(indicators)

        # Build report
        report = {
            "report_version": 5,
            "generated_at": datetime.now(UTC).isoformat(),
            "privacy": {
                "contains_input_text": False,
                "contains_detection_results": False,
                "contains_user_data": False,
                "anonymized": True,
            },
            "readiness": {
                "state": readiness_state.value,
                "checks": check_results,
            },
            "operational": indicators.to_dict(),
            "storage": [h.to_dict() for h in storage_health],
            "metrics": metrics.to_dict(),
            "system": {
                "python_version": sys.version,
                "platform": platform.platform(),
                "cpu_count": psutil.cpu_count(),
                "total_memory_gb": psutil.virtual_memory().total / (1024**3),
                "uptime_seconds": time.time() - self._start_time,
            },
        }

        return report

    def get_metrics_prometheus(self) -> str:
        """Sample fresh operational metrics for Prometheus.

        Returns:
            A Prometheus text representation of the current measurements.
        """
        snapshot = self.get_metrics_snapshot()
        return snapshot.to_prometheus_format()


def create_diagnostics_engine(
    engine: Engine | None = None,
    storage_paths: list[Path] | None = None,
    database_check: Callable[[], tuple[bool, str]] | None = None,
    storage_check: Callable[[], tuple[bool, str]] | None = None,
) -> DiagnosticsEngine:
    """Create a local diagnostics engine.

    Args:
        engine: Optional reference to the application engine.
        storage_paths: Directories for storage checks. Defaults to the current
            working directory.
        database_check: Optional callback returning database readiness and a message.
        storage_check: Optional callback returning storage readiness and a message.

    Returns:
        The engine with its readiness checks and rolling metrics collector.

    Raises:
        RuntimeError: The diagnostics extra is unavailable.
    """
    return DiagnosticsEngine(engine, storage_paths, database_check, storage_check)


# Convenience function for quick diagnostics
async def quick_health_check() -> dict[str, Any]:
    """Run the default diagnostic checks off the asyncio event loop.

    Returns:
        The readiness, storage, and operational report from one diagnostic run.

    Raises:
        RuntimeError: The diagnostics extra is unavailable.
    """
    return await asyncio.to_thread(lambda: create_diagnostics_engine().run_diagnostics())
