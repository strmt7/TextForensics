"""Compare detector behavior over time and record live operational health.

The drift observatory compares repeat measurements of a frozen probe
corpus. Its snapshots retain probe IDs and hashes. Comparisons describe
score shifts, verdict flips, changes in calibration and human false
positives, and detector revisions.

The live monitor records latency, error rate, score distribution, and
throughput. Its reports and alerts describe recent operating conditions.
Adapter availability is reported by ``detectors.list_detector_health``,
and ``diagnostics`` reports on the process and host.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import math
import statistics
import time
import uuid
from bisect import bisect_right
from collections import Counter, defaultdict, deque
from collections.abc import Callable, Iterable, Mapping, Sequence
from copy import deepcopy
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime
from enum import StrEnum
from pathlib import Path
from typing import Any

from .atomic_io import atomic_write_text
from .detectors import (
    Detector,
    DetectorPrediction,
    execute_detector,
    is_remote_detector,
    text_sha256,
)
from .execution_policy import (
    CancellationToken,
    ExecutionPolicy,
    assert_execution_allowed,
)
from .probe_metrics import (
    normalize_score_direction,
    require_finite_number,
    require_integer,
    strict_json_dumps,
    strict_json_loads,
)

__all__ = [
    # Longitudinal drift observatory (from drift.py)
    "DRIFT_CORPUS_SCHEMA",
    "DRIFT_SNAPSHOT_SCHEMA",
    "DRIFT_SNAPSHOT_STORE_SCHEMA",
    "DRIFT_REPORT_SCHEMA",
    "ProbeSample",
    "DriftObservatory",
    "DriftAlert",
    "generate_drift_alerts",
    "filter_alerts",
    "summarize_alerts",
    # Live per-detector health (from detector_health.py)
    "HealthState",
    "AlertSeverity",
    "HealthMetric",
    "HealthAlert",
    "DetectorHealthReport",
    "HealthCheck",
    "DetectorHealthMonitor",
    "create_health_monitor",
]

DRIFT_CORPUS_SCHEMA = "textforensics.drift-corpus/v1"
DRIFT_SNAPSHOT_SCHEMA = "textforensics.drift-snapshot/v1"
DRIFT_SNAPSHOT_STORE_SCHEMA = "textforensics.drift-snapshot-store/v1"
DRIFT_REPORT_SCHEMA = "textforensics.drift-report/v1"

VERDICTS = {"ai_like", "human_like", "abstain"}
EXECUTIONS = {"local", "remote"}

REPORT_LIMITATIONS = [
    "Drift metrics compare detector observations on a fixed probe corpus; they do not prove authorship for real-world documents.",
    "Uncalibrated detector scores are instrument outputs, not probabilities.",
    "Remote provider observations are not ground truth and may change without notice.",
    "A single probe sample cannot establish provider drift.",
    "Raw probe text is intentionally omitted from drift reports.",
]


def _now_iso() -> str:
    return datetime.now(UTC).isoformat()


def _canonical_bytes(value: Any) -> bytes:
    return json.dumps(
        value,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
        allow_nan=False,
    ).encode("utf-8")


def _sha256_hex(value: bytes) -> str:
    return hashlib.sha256(value).hexdigest()


def _is_hex64(value: Any) -> bool:
    if not isinstance(value, str) or len(value) != 64:
        return False
    return all(char in "0123456789abcdef" for char in value.lower())


def _require_iso_timestamp(value: Any, field_name: str) -> str:
    """Require an ISO-8601 timestamp string (S05 import validation)."""
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{field_name} must be an ISO-8601 timestamp string.")
    try:
        datetime.fromisoformat(value)
    except ValueError as exc:
        raise ValueError(f"{field_name} must be an ISO-8601 timestamp: {value!r}.") from exc
    return value


def _require_nonempty_string(value: Any, field_name: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{field_name} must be a non-empty string.")
    return value


def _validate_score_range(value: Any) -> list[float] | None:
    """Validate a declared native score range (S09 shared contract).

    ``None`` means the native range is unbounded (or undeclared) and
    is valid. Otherwise the range must be exactly two finite numbers
    with ``lo < hi``. Raises ``ValueError`` naming ``score_range``.
    """
    if value is None:
        return None
    if not isinstance(value, (list, tuple)) or len(value) != 2:
        raise ValueError("score_range must be a two-element sequence or null.")
    lo = _coerce_float(value[0], "score_range[0]")
    hi = _coerce_float(value[1], "score_range[1]")
    if lo is None or hi is None:  # pragma: no cover - _coerce_float never returns None here
        raise ValueError("score_range endpoints must be numbers.")
    if not lo < hi:
        raise ValueError(f"score_range minimum {lo} must be below maximum {hi}.")
    return [lo, hi]


def _coerce_float(
    value: Any,
    field_name: str,
    *,
    minimum: float | None = None,
    maximum: float | None = None,
    allow_none: bool = True,
) -> float | None:
    if value is None:
        if allow_none:
            return None
        raise ValueError(f"{field_name} must not be null.")
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError(f"{field_name} must be a finite number.")
    try:
        number = float(value)
    except OverflowError as exc:
        raise ValueError(f"{field_name} must be finite.") from exc
    if not math.isfinite(number):
        raise ValueError(f"{field_name} must be finite.")
    if minimum is not None and number < minimum:
        raise ValueError(f"{field_name} must be >= {minimum}.")
    if maximum is not None and number > maximum:
        raise ValueError(f"{field_name} must be <= {maximum}.")
    return number


def _coerce_int_or_none(value: Any, field_name: str) -> int | None:
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, int):
        raise ValueError(f"{field_name} must be an integer or null.")
    if value < 0:
        raise ValueError(f"{field_name} must be non-negative.")
    return value


def _round(value: float | None, digits: int = 6) -> float | None:
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    number = float(value)
    if not math.isfinite(number):
        return None
    return round(number, digits)


def _percentile(sorted_values: Sequence[float], q: float) -> float | None:
    if not sorted_values:
        return None
    if len(sorted_values) == 1:
        return sorted_values[0]
    position = (len(sorted_values) - 1) * q
    lower = math.floor(position)
    upper = math.ceil(position)
    if lower == upper:
        return sorted_values[lower]
    return sorted_values[lower] * (upper - position) + sorted_values[upper] * (position - lower)


def _distribution_summary(values: Iterable[float]) -> dict[str, int | float | None]:
    """Compute distribution statistics before applying display precision.

    Args:
        values: Native scores or probabilities. Missing and nonfinite values
            are ignored.

    Returns:
        The usable count and statistics at their calculated precision.
    """
    clean: list[float] = []
    for value in values:
        if value is None:
            continue
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            continue
        number = float(value)
        if not math.isfinite(number):
            continue
        clean.append(number)
    clean.sort()
    count = len(clean)
    if count == 0:
        return {
            "n": 0,
            "mean": None,
            "median": None,
            "stdev": None,
            "min": None,
            "max": None,
            "p10": None,
            "p90": None,
        }
    try:
        stdev = statistics.pstdev(clean) if count > 1 else 0.0
    except statistics.StatisticsError:
        stdev = 0.0
    return {
        "n": count,
        "mean": statistics.mean(clean),
        "median": _percentile(clean, 0.5),
        "stdev": stdev,
        "min": clean[0],
        "max": clean[-1],
        "p10": _percentile(clean, 0.10),
        "p90": _percentile(clean, 0.90),
    }


def _display_distribution(
    summary: Mapping[str, int | float | None],
) -> dict[str, int | float | None]:
    """Apply report precision to a calculated distribution.

    Args:
        summary: Distribution statistics and observation count.

    Returns:
        Rounded statistics with the exact integer count.
    """
    return {name: value if name == "n" else _round(value) for name, value in summary.items()}


def _sort_key(value: Any) -> tuple[int, float, str]:
    if value is None:
        return (0, 0.0, "")
    if isinstance(value, bool):
        return (3, 0.0, str(value))
    if isinstance(value, (int, float)):
        return (1, float(value), "")
    return (2, 0.0, str(value))


def _unique_scalars(values: Iterable[Any]) -> list[Any]:
    seen = list(dict.fromkeys(values))
    return sorted(seen, key=_sort_key)


def _finding(code: str, severity: str, detail: str, **extra: Any) -> dict[str, Any]:
    return {"code": code, "severity": severity, "detail": detail, **extra}


def _compute_corpus_sha256(samples: Iterable[ProbeSample]) -> str:
    payload = sorted(
        ({"sample_id": sample.sample_id, "text_sha256": sample.text_sha256} for sample in samples),
        key=lambda row: row["sample_id"],
    )
    return _sha256_hex(_canonical_bytes(payload))


def _is_human_sample(metadata: Mapping[str, Any]) -> bool:
    label = metadata.get("label", metadata.get("expected_label", metadata.get("ground_truth", "")))
    return str(label).strip().lower() in {"human", "true_human", "person"}


def _human_sample_ids(samples: Mapping[str, ProbeSample]) -> frozenset[str]:
    """Collect probe IDs classified as human references for FPR comparisons.

    Args:
        samples: Corpus samples keyed by their IDs.

    Returns:
        The subset after applying the observatory's label aliases.
    """
    return frozenset(
        sample_id for sample_id, sample in samples.items() if _is_human_sample(sample.metadata)
    )


def _human_reference_sha256(human_ids: frozenset[str]) -> str:
    """Hash the ordered membership of the corpus's human reference set.

    Args:
        human_ids: IDs of the probes labeled as human.

    Returns:
        SHA-256 digest of the canonical JSON array of sorted IDs.
    """
    return _sha256_hex(_canonical_bytes(sorted(human_ids)))


def _validate_human_reference(snapshot: Mapping[str, Any]) -> None:
    """Validate a snapshot's human reference digest when recorded.

    Args:
        snapshot: Snapshot header, with optional historical label provenance.

    Raises:
        ValueError: A present digest is malformed.
    """
    if "human_reference_sha256" in snapshot:
        digest = snapshot["human_reference_sha256"]
        if not _is_hex64(digest) or digest != digest.lower():
            raise ValueError(
                "Drift snapshot human_reference_sha256 must be a lowercase SHA-256 digest."
            )


def _records_by_detector(snapshot: Mapping[str, Any]) -> dict[str, list[dict[str, Any]]]:
    grouped: dict[str, list[dict[str, Any]]] = {}
    for record in snapshot.get("records", []):
        detector_id = record.get("detector_id")
        if not isinstance(detector_id, str) or not detector_id:
            raise ValueError("Drift snapshot records require detector_id.")
        grouped.setdefault(detector_id, []).append(record)
    return grouped


def _index_by_sample(records: Sequence[Mapping[str, Any]]) -> dict[str, dict[str, Any]]:
    indexed: dict[str, dict[str, Any]] = {}
    for record in records:
        sample_id = record.get("sample_id")
        if not isinstance(sample_id, str) or not sample_id:
            raise ValueError("Drift snapshot records require sample_id.")
        if sample_id in indexed:
            raise ValueError(f"Duplicate drift record for sample {sample_id}.")
        indexed[sample_id] = dict(record)
    return indexed


def _native_score_contract(
    observation: Mapping[str, Any],
) -> tuple[str | None, str | None, tuple[float, ...]]:
    return (
        observation.get("score_semantics"),
        observation.get("native_score_direction"),
        tuple(observation.get("score_range") or ()),
    )


def _compare_score_distribution(
    pairs: Sequence[tuple[dict[str, Any], dict[str, Any], str]],
    *,
    claim_allowed: bool,
    shift_threshold: float,
    min_samples: int,
) -> dict[str, Any]:
    """Measure paired native score change for one compatible score contract.

    Args:
        pairs: Baseline observation, current observation, and sample ID triples.
        claim_allowed: Whether the comparison has enough overall coverage.
        shift_threshold: Minimum absolute mean change in native score units.
        min_samples: Minimum number of pairs with scores on both sides.

    Returns:
        Score summaries, paired changes, and eligibility for a drift finding.
        Paired changes are unavailable if any delta exceeds the float range.
    """
    baseline_values: list[float] = []
    current_values: list[float] = []
    deltas: list[float] = []
    contracts = set()
    contract_changed = False
    for baseline, current, _ in pairs:
        baseline_score = _coerce_float(baseline.get("score"), "score")
        current_score = _coerce_float(current.get("score"), "score")
        if baseline_score is None or current_score is None:
            continue
        baseline_contract = _native_score_contract(baseline)
        current_contract = _native_score_contract(current)
        contracts.update((baseline_contract, current_contract))
        contract_changed = contract_changed or baseline_contract != current_contract
        baseline_values.append(baseline_score)
        current_values.append(current_score)
        deltas.append(current_score - baseline_score)

    incompatible_contracts = len(contracts) > 1
    if not deltas or incompatible_contracts:
        return {
            "n_paired": 0,
            "baseline": _distribution_summary(()),
            "current": _distribution_summary(()),
            "delta_mean": None,
            "mean_abs_delta": None,
            "max_abs_delta": None,
            "standardized_mean_difference": None,
            "shift_magnitude": None,
            "significant": False,
            "status": "incompatible_score_contract"
            if incompatible_contracts
            else "no_paired_scores",
            "native_score_contract_changed": contract_changed,
        }

    baseline_summary = _distribution_summary(baseline_values)
    current_summary = _distribution_summary(current_values)
    deltas_representable = all(math.isfinite(delta) for delta in deltas)
    delta_mean = statistics.mean(deltas) if deltas_representable else None
    mean_abs_delta = statistics.mean(map(abs, deltas)) if deltas_representable else None
    max_abs_delta = max(map(abs, deltas)) if deltas_representable else None
    sd_baseline = baseline_summary["stdev"] or 0.0
    sd_current = current_summary["stdev"] or 0.0
    pooled_sd = math.hypot(sd_baseline / math.sqrt(2.0), sd_current / math.sqrt(2.0))
    standardized = delta_mean / pooled_sd if delta_mean is not None and pooled_sd > 0.0 else None
    shift_magnitude = abs(delta_mean) if delta_mean is not None else None
    significant = bool(
        claim_allowed
        and len(deltas) >= min_samples
        and shift_magnitude is not None
        and shift_magnitude > 0.0
        and shift_magnitude >= shift_threshold
    )
    return {
        "n_paired": len(deltas),
        "baseline": _display_distribution(baseline_summary),
        "current": _display_distribution(current_summary),
        "delta_mean": _round(delta_mean),
        "mean_abs_delta": _round(mean_abs_delta),
        "max_abs_delta": _round(max_abs_delta),
        "standardized_mean_difference": _round(standardized),
        "shift_magnitude": _round(shift_magnitude),
        "significant": significant,
        "status": (
            "unrepresentable_score_change"
            if not deltas_representable
            else "score_distribution_shift"
            if significant
            else "stable"
        ),
        "native_score_contract_changed": contract_changed,
    }


def _compare_verdict_flips(
    pairs: Sequence[tuple[dict[str, Any], dict[str, Any], str]],
    *,
    claim_allowed: bool,
    flip_rate_threshold: float,
    min_samples: int,
) -> dict[str, Any]:
    """Measure verdict changes among samples observed in both snapshots.

    Args:
        pairs: Baseline and current observations joined by sample ID.
        claim_allowed: Whether the overall detector comparison has enough observations.
        flip_rate_threshold: Minimum fraction of changed verdicts to flag.
        min_samples: Minimum paired verdict count needed to flag a change.

    Returns:
        Transition counts, a flip rate when observed, and a comparison status.
    """
    total = len(pairs)
    flip_count = 0
    severe_flip_count = 0
    transitions: dict[str, int] = {}
    for baseline, current, _ in pairs:
        baseline_verdict = baseline.get("verdict")
        current_verdict = current.get("verdict")
        if baseline_verdict == current_verdict:
            continue
        flip_count += 1
        key = f"{baseline_verdict}->{current_verdict}"
        transitions[key] = transitions.get(key, 0) + 1
        if {baseline_verdict, current_verdict} == {"ai_like", "human_like"}:
            severe_flip_count += 1

    flip_rate = flip_count / total if total else None
    significant = bool(
        claim_allowed
        and total >= min_samples
        and flip_rate is not None
        and flip_count > 0
        and flip_rate >= flip_rate_threshold
    )
    return {
        "n": total,
        "flip_count": flip_count,
        "severe_flip_count": severe_flip_count,
        "flip_rate": _round(flip_rate),
        "transitions": dict(sorted(transitions.items())),
        "significant": significant,
        "status": (
            "verdict_flip_change" if significant else "stable" if total else "no_paired_verdicts"
        ),
    }


def _compare_thresholds(
    pairs: Sequence[tuple[dict[str, Any], dict[str, Any], str]],
    baseline_records: Sequence[Mapping[str, Any]],
    current_records: Sequence[Mapping[str, Any]],
) -> dict[str, Any]:
    baseline_thresholds = _unique_scalars(record.get("threshold") for record in baseline_records)
    current_thresholds = _unique_scalars(record.get("threshold") for record in current_records)
    global_changed = baseline_thresholds != current_thresholds
    per_sample_changed = sum(
        1 for baseline, current, _ in pairs if baseline.get("threshold") != current.get("threshold")
    )
    threshold_changed = bool(global_changed or per_sample_changed)
    return {
        "baseline_thresholds": baseline_thresholds,
        "current_thresholds": current_thresholds,
        "global_threshold_changed": global_changed,
        "per_sample_threshold_changes": per_sample_changed,
        "threshold_changed": threshold_changed,
    }


def _calibration_comparison_identity(observation: Mapping[str, Any]) -> tuple[Any, ...] | None:
    """Read the recorded context required to compare a calibrated probability.

    Args:
        observation: One normalized detector observation in a snapshot.

    Returns:
        A comparison key, or ``None`` when the calibration ID or a remote
        provider version is unavailable.
    """
    calibration_id = observation.get("calibration_id")
    execution = observation.get("execution")
    provider_version = observation.get("provider_version")
    if not calibration_id or (execution == "remote" and not provider_version):
        return None
    return (
        calibration_id,
        observation.get("detector_version"),
        observation.get("detector_family"),
        execution,
        provider_version,
        _native_score_contract(observation),
    )


def _compare_calibration(
    pairs: Sequence[tuple[dict[str, Any], dict[str, Any], str]],
    *,
    claim_allowed: bool,
    shift_threshold: float,
    min_samples: int,
) -> dict[str, Any]:
    """Compare calibration metadata and probabilities in paired observations.

    Args:
        pairs: Baseline and current observations joined by sample ID.
        claim_allowed: Whether enough paired observations support a drift claim.
        shift_threshold: Minimum absolute probability change to flag.
        min_samples: Minimum compatible probability pairs required for a shift alert.

    Returns:
        Calibration changes, distribution metrics for compatible pairs,
        and the count of numeric pairs excluded for incompatible context.
    """
    baseline_values: list[float] = []
    current_values: list[float] = []
    deltas: list[float] = []
    id_changes: list[dict[str, Any]] = []
    baseline_ids: list[Any] = []
    current_ids: list[Any] = []
    incompatible_pairs = 0

    for baseline, current, sample_id in pairs:
        baseline_id = baseline.get("calibration_id")
        current_id = current.get("calibration_id")
        baseline_ids.append(baseline_id)
        current_ids.append(current_id)
        if baseline_id != current_id:
            id_changes.append(
                {
                    "sample_id": sample_id,
                    "baseline_calibration_id": baseline_id,
                    "current_calibration_id": current_id,
                }
            )
        baseline_probability = _coerce_float(
            baseline.get("calibrated_ai_probability"),
            "calibrated_ai_probability",
            minimum=0.0,
            maximum=1.0,
        )
        current_probability = _coerce_float(
            current.get("calibrated_ai_probability"),
            "calibrated_ai_probability",
            minimum=0.0,
            maximum=1.0,
        )
        if baseline_probability is None or current_probability is None:
            continue
        identity = _calibration_comparison_identity(baseline)
        if identity is None or identity != _calibration_comparison_identity(current):
            incompatible_pairs += 1
            continue
        baseline_values.append(baseline_probability)
        current_values.append(current_probability)
        deltas.append(current_probability - baseline_probability)

    baseline_summary = _distribution_summary(baseline_values)
    current_summary = _distribution_summary(current_values)
    mean_abs_delta = sum(abs(delta) for delta in deltas) / len(deltas) if deltas else None
    max_abs_delta = max(abs(delta) for delta in deltas) if deltas else None
    probability_shift_significant = bool(
        claim_allowed
        and len(deltas) >= min_samples
        and max_abs_delta is not None
        and max_abs_delta > 0.0
        and max_abs_delta >= shift_threshold
    )
    calibration_id_changed = bool(id_changes)
    significant = bool(claim_allowed and (calibration_id_changed or probability_shift_significant))
    return {
        "n_paired_probabilities": len(deltas),
        "n_incompatible_probability_pairs": incompatible_pairs,
        "baseline": _display_distribution(baseline_summary),
        "current": _display_distribution(current_summary),
        "mean_abs_delta": _round(mean_abs_delta),
        "max_abs_delta": _round(max_abs_delta),
        "baseline_calibration_ids": _unique_scalars(baseline_ids),
        "current_calibration_ids": _unique_scalars(current_ids),
        "calibration_id_changed": calibration_id_changed,
        "calibration_id_change_count": len(id_changes),
        "calibration_id_change_examples": id_changes[:10],
        "probability_shift_significant": probability_shift_significant,
        "significant": significant,
        "status": (
            "calibration_drift"
            if significant
            else "incompatible_calibration_context"
            if not deltas and incompatible_pairs
            else "no_calibrated_probabilities"
            if not deltas and not id_changes
            else "stable"
        ),
    }


def _compare_human_fpr(
    pairs: Sequence[tuple[dict[str, Any], dict[str, Any], str]],
    *,
    claim_allowed: bool,
    min_slice_samples: int,
    increase_threshold: float,
    human_ids: frozenset[str] | None,
) -> dict[str, Any]:
    """Measure false positives on the matched human reference probes.

    Args:
        pairs: Baseline and current observations joined by sample ID.
        claim_allowed: Whether enough paired observations support a drift claim.
        min_slice_samples: Minimum paired human reference count for an alert.
        increase_threshold: Minimum increase in the rate to flag.
        human_ids: IDs of the human references, or ``None`` when the set
            disagrees with a snapshot.

    Returns:
        Counts, rates, and the result status for the human reference subset.
    """
    human_pairs = [pair for pair in pairs if pair[2] in human_ids] if human_ids is not None else []
    count = len(human_pairs)
    if count == 0:
        empty_count = 0 if human_ids is not None else None
        return {
            "human_sample_count": empty_count,
            "baseline_false_positives": empty_count,
            "current_false_positives": empty_count,
            "baseline_fpr": None,
            "current_fpr": None,
            "delta": None,
            "baseline_decided": empty_count,
            "current_decided": empty_count,
            "significant_increase": False,
            "status": "no_human_samples" if human_ids is not None else "human_reference_mismatch",
        }

    baseline_fp = sum(1 for baseline, _, _ in human_pairs if baseline.get("verdict") == "ai_like")
    current_fp = sum(1 for _, current, _ in human_pairs if current.get("verdict") == "ai_like")
    baseline_decided = sum(
        1 for baseline, _, _ in human_pairs if baseline.get("verdict") != "abstain"
    )
    current_decided = sum(1 for _, current, _ in human_pairs if current.get("verdict") != "abstain")
    baseline_fpr = baseline_fp / count
    current_fpr = current_fp / count
    delta = (current_fp - baseline_fp) / count
    slice_claim_allowed = bool(claim_allowed and count >= min_slice_samples)
    significant_increase = bool(slice_claim_allowed and delta > 0.0 and delta >= increase_threshold)
    return {
        "human_sample_count": count,
        "baseline_false_positives": baseline_fp,
        "current_false_positives": current_fp,
        "baseline_fpr": _round(baseline_fpr),
        "current_fpr": _round(current_fpr),
        "delta": _round(delta),
        "baseline_decided": baseline_decided,
        "current_decided": current_decided,
        "slice_claim_allowed": slice_claim_allowed,
        "significant_increase": significant_increase,
        "status": (
            "human_fpr_increase"
            if significant_increase
            else "insufficient_human_samples"
            if not slice_claim_allowed
            else "stable"
        ),
    }


def _compare_provider_metadata(
    baseline_records: Sequence[Mapping[str, Any]],
    current_records: Sequence[Mapping[str, Any]],
    *,
    pairs: Sequence[tuple[Mapping[str, Any], Mapping[str, Any], str]] = (),
) -> dict[str, Any]:
    """Compare provider and detector configuration across two snapshots.

    Args:
        baseline_records: All recorded baseline observations for a detector.
        current_records: All recorded current observations for the same detector.
        pairs: Baseline and current observations joined by sample ID.

    Returns:
        Recorded values, change counts on matched probes, and findings flags.
        A lost provider version requires a matching current observation.
    """
    fields = ("provider_version", "detector_version", "execution")
    baseline_values = {
        key: _unique_scalars(record.get(key) for record in baseline_records) for key in fields
    }
    current_values = {
        key: _unique_scalars(record.get(key) for record in current_records) for key in fields
    }
    paired_changes = {
        key: sum(baseline.get(key) != current.get(key) for baseline, current, _ in pairs)
        for key in fields
    }
    changed = {
        key: baseline_values[key] != current_values[key] or paired_changes[key] > 0
        for key in fields
    }
    missing_provider_version = any(
        record.get("execution") == "remote" and record.get("provider_version") is None
        for record in current_records
    )
    lost_provider_version = any(
        baseline.get("provider_version") is not None and current.get("provider_version") is None
        for baseline, current, _ in pairs
    )
    return {
        "baseline_provider_versions": baseline_values["provider_version"],
        "current_provider_versions": current_values["provider_version"],
        "baseline_detector_versions": baseline_values["detector_version"],
        "current_detector_versions": current_values["detector_version"],
        "baseline_executions": baseline_values["execution"],
        "current_executions": current_values["execution"],
        "paired_changes": paired_changes,
        "missing_provider_version": missing_provider_version,
        "lost_provider_version": lost_provider_version,
        "changed_provider_version": changed["provider_version"],
        "changed_detector_version": changed["detector_version"],
        "execution_changed": changed["execution"],
        "provider_metadata_changed": (
            any(changed.values()) or missing_provider_version or lost_provider_version
        ),
    }


def _compare_supported_regime(
    baseline_records: Sequence[Mapping[str, Any]],
    current_records: Sequence[Mapping[str, Any]],
) -> dict[str, Any]:
    baseline_languages = sorted(
        {
            language
            for record in baseline_records
            for language in record.get("supported_languages", [])
            if isinstance(language, str) and language
        }
    )
    current_languages = sorted(
        {
            language
            for record in current_records
            for language in record.get("supported_languages", [])
            if isinstance(language, str) and language
        }
    )
    baseline_min_words = _unique_scalars(record.get("min_words") for record in baseline_records)
    current_min_words = _unique_scalars(record.get("min_words") for record in current_records)
    language_changed = baseline_languages != current_languages
    min_words_changed = baseline_min_words != current_min_words
    return {
        "baseline_supported_languages": baseline_languages,
        "current_supported_languages": current_languages,
        "added_languages": sorted(set(current_languages) - set(baseline_languages)),
        "removed_languages": sorted(set(baseline_languages) - set(current_languages)),
        "baseline_min_words": baseline_min_words,
        "current_min_words": current_min_words,
        "language_changed": language_changed,
        "min_words_changed": min_words_changed,
        "supported_regime_changed": bool(language_changed or min_words_changed),
    }


def _overall_summary(reports: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    """Summarize detector outcomes and incomplete probe coverage.

    Args:
        reports: Per-detector comparison results for one corpus.

    Returns:
        Overall status and counts of compared, drifting, insufficient,
        missing, and stable detectors.
    """
    compared = len(reports)
    statuses = Counter(report.get("status") for report in reports)
    drift_detected = statuses["drift_detected"]
    insufficient = statuses["insufficient_evidence"]
    missing = statuses["missing_in_baseline"] + statuses["missing_in_current"]
    stable = statuses["stable"]
    partial_coverage = any(
        report.get("comparable_samples", 0)
        < report.get("probe_coverage", {}).get("corpus_samples", 0)
        for report in reports
        if report.get("status") == "stable"
    )

    if compared == 0:
        status = "no_detectors_compared"
    elif drift_detected:
        status = "drift_detected"
    elif missing == compared:
        status = "no_comparable_detectors"
    elif insufficient == compared:
        status = "insufficient_evidence"
    elif stable and (insufficient or missing or partial_coverage):
        status = "stable_with_coverage_gaps"
    elif stable:
        status = "stable"
    else:
        status = "mixed"

    return {
        "status": status,
        "detectors_compared": compared,
        "detectors_with_drift": drift_detected,
        "detectors_insufficient": insufficient,
        "detectors_missing": missing,
        "detectors_stable": stable,
    }


def _validate_snapshot_records_structural(snapshot: Mapping[str, Any]) -> None:
    """Structural per-record validation without corpus linkage (S05/S10).

    Used by :meth:`DriftObservatory.read_snapshot_file`, which has no
    observatory to link records against: directions and ranges must
    be well-formed, numeric fields finite, and timestamps ISO-8601,
    so a structurally invalid file is rejected at read time instead
    of failing later — or never. Corpus membership is checked by the
    import paths that do have an observatory
    (:meth:`DriftObservatory._validate_imported_snapshot`).
    """
    _validate_human_reference(snapshot)
    taken_at = snapshot.get("taken_at")
    if taken_at is not None:
        _require_iso_timestamp(taken_at, "taken_at")
    for record in snapshot.get("records", []):
        if not isinstance(record, Mapping):
            raise ValueError("Drift snapshot records must be objects.")
        if "native_score_direction" in record:
            normalize_score_direction(record.get("native_score_direction"))
        if "score_range" in record:
            _validate_score_range(record.get("score_range"))
        for numeric_field in ("score", "threshold"):
            if record.get(numeric_field) is not None:
                _coerce_float(record.get(numeric_field), numeric_field)
        if record.get("calibrated_ai_probability") is not None:
            _coerce_float(
                record.get("calibrated_ai_probability"),
                "calibrated_ai_probability",
                minimum=0.0,
                maximum=1.0,
            )
        if record.get("observed_at") is not None:
            _require_iso_timestamp(record.get("observed_at"), "observed_at")


@dataclass(slots=True)
class ProbeSample:
    sample_id: str
    text_sha256: str
    text: str | None = None
    metadata: dict[str, Any] = field(default_factory=dict)


def _validate_drift_cutoff(value: float, name: str) -> float:
    """Return a finite, nonnegative cutoff in its native comparison units."""
    try:
        cutoff = require_finite_number(value, name)
    except OverflowError as exc:
        raise ValueError(f"{name} must be finite.") from exc
    if cutoff < 0:
        raise ValueError(f"{name} must be non-negative.")
    return cutoff


class DriftObservatory:
    """Longitudinal detector reliability tracking over a stable probe corpus."""

    def __init__(
        self,
        corpus_path: str | Path | None = None,
        corpus: Mapping[str, Any] | Sequence[Mapping[str, Any]] | None = None,
        *,
        min_samples_for_drift_claim: int = 2,
        min_slice_samples: int = 2,
        score_shift_threshold: float = 0.05,
        verdict_flip_rate_threshold: float = 0.10,
        calibration_shift_threshold: float = 0.05,
        human_fpr_increase_threshold: float = 0.05,
    ) -> None:
        """Set up longitudinal tracking for a fixed probe corpus.

        Args:
            corpus_path: Path to a UTF-8 JSON probe corpus.
            corpus: In-memory corpus object or sequence of probe samples.
                Supply either this or ``corpus_path``.
            min_samples_for_drift_claim: Positive integer number of comparable
                observations required for a detector drift claim.
            min_slice_samples: Positive integer number of observations required
                in a slice.
            score_shift_threshold: Finite, nonnegative cutoff for the magnitude
                of the mean score change in native detector units.
            verdict_flip_rate_threshold: Finite, nonnegative cutoff for the
                fraction of changed categorical verdicts.
            calibration_shift_threshold: Finite, nonnegative cutoff for the
                largest absolute change in calibrated probability.
            human_fpr_increase_threshold: Finite, nonnegative cutoff for an
                increase in human false-positive rate in a comparable slice.

        Raises:
            ValueError: The corpus or comparison settings are invalid.
            OSError: The corpus file cannot be read.
        """
        if corpus_path is not None and corpus is not None:
            raise ValueError("Provide either corpus_path or corpus, not both.")
        self.min_samples_for_drift_claim = require_integer(
            min_samples_for_drift_claim, "min_samples_for_drift_claim", minimum=1
        )
        self.min_slice_samples = require_integer(min_slice_samples, "min_slice_samples", minimum=1)
        self.score_shift_threshold = _validate_drift_cutoff(
            score_shift_threshold, "score_shift_threshold"
        )
        self.verdict_flip_rate_threshold = _validate_drift_cutoff(
            verdict_flip_rate_threshold, "verdict_flip_rate_threshold"
        )
        self.calibration_shift_threshold = _validate_drift_cutoff(
            calibration_shift_threshold, "calibration_shift_threshold"
        )
        self.human_fpr_increase_threshold = _validate_drift_cutoff(
            human_fpr_increase_threshold, "human_fpr_increase_threshold"
        )

        self.samples: dict[str, ProbeSample] = {}
        if corpus is not None:
            self._load_corpus(corpus)
        elif corpus_path is not None:
            self._load_corpus_path(corpus_path)

        self.corpus_sha256 = _compute_corpus_sha256(self.samples.values())
        self.snapshots: list[dict[str, Any]] = []

    def _load_corpus_path(self, corpus_path: str | Path) -> None:
        path = Path(corpus_path)
        data = strict_json_loads(path.read_text(encoding="utf-8"))
        self._load_corpus(data)

    def _load_corpus(self, corpus: Mapping[str, Any] | Sequence[Mapping[str, Any]]) -> None:
        if isinstance(corpus, Mapping):
            schema = corpus.get("schema")
            if schema is not None and schema != DRIFT_CORPUS_SCHEMA:
                raise ValueError(f"Unsupported drift corpus schema: {schema}")
            raw_samples = corpus.get("samples")
            if raw_samples is None:
                raise ValueError("Drift corpus must contain a samples list.")
            if not isinstance(raw_samples, (list, tuple)):
                raise ValueError("Drift corpus samples must be a list.")
        elif isinstance(corpus, (list, tuple)):
            raw_samples = corpus
        else:
            raise ValueError("Drift corpus must be a list or an object with samples.")

        for raw_sample in raw_samples:
            self._add_sample(raw_sample)

    def _add_sample(self, raw_sample: Any) -> None:
        if not isinstance(raw_sample, Mapping):
            raise ValueError("Drift corpus samples must be objects.")
        sample_id = raw_sample.get("id", raw_sample.get("sample_id"))
        _require_nonempty_string(sample_id, "sample id")
        sample_id = str(sample_id)
        if sample_id in self.samples:
            raise ValueError(f"Duplicate drift corpus sample id: {sample_id}")

        text = raw_sample.get("text")
        if text is not None and (not isinstance(text, str) or not text.strip()):
            raise ValueError(f"Sample {sample_id}: text must be a non-empty string when present.")

        text_sha = raw_sample.get("text_sha256")
        if text_sha is None:
            if text is None:
                raise ValueError(f"Sample {sample_id}: requires text_sha256 or text.")
            text_sha = text_sha256(text)
        if not _is_hex64(text_sha):
            raise ValueError(f"Sample {sample_id}: text_sha256 must be a 64-character hex digest.")
        if text is not None and text_sha256(text) != text_sha:
            raise ValueError(f"Sample {sample_id}: text_sha256 does not match text.")

        metadata = raw_sample.get("metadata") or {}
        if not isinstance(metadata, Mapping):
            raise ValueError(f"Sample {sample_id}: metadata must be an object.")
        self.samples[sample_id] = ProbeSample(
            sample_id=sample_id,
            text_sha256=str(text_sha),
            text=text,
            metadata=dict(metadata),
        )

    def _settings_dict(self) -> dict[str, Any]:
        return {
            "min_samples_for_drift_claim": self.min_samples_for_drift_claim,
            "min_slice_samples": self.min_slice_samples,
            "score_shift_threshold": self.score_shift_threshold,
            "verdict_flip_rate_threshold": self.verdict_flip_rate_threshold,
            "calibration_shift_threshold": self.calibration_shift_threshold,
            "human_fpr_increase_threshold": self.human_fpr_increase_threshold,
        }

    def _normalize_observation(self, observation: Mapping[str, Any]) -> dict[str, Any]:
        if not isinstance(observation, Mapping):
            raise ValueError("Drift observations must be objects.")
        data = dict(observation)

        sample_id = _require_nonempty_string(data.get("sample_id"), "sample_id")
        sample = self.samples.get(sample_id)
        if sample is None:
            raise ValueError(f"Unknown probe sample: {sample_id}")

        text_sha = data.get("text_sha256", sample.text_sha256)
        if not _is_hex64(text_sha):
            raise ValueError(f"Sample {sample_id}: text_sha256 must be a 64-character hex digest.")
        if text_sha != sample.text_sha256:
            raise ValueError(f"Sample {sample_id}: text_sha256 does not match the probe corpus.")

        detector_id = _require_nonempty_string(data.get("detector_id"), "detector_id")
        detector_version = _require_nonempty_string(
            data.get("detector_version"), "detector_version"
        )
        detector_family = _require_nonempty_string(data.get("detector_family"), "detector_family")
        execution = _require_nonempty_string(data.get("execution"), "execution")
        if execution not in EXECUTIONS:
            raise ValueError("execution must be 'local' or 'remote'.")
        verdict = _require_nonempty_string(data.get("verdict"), "verdict")
        if verdict not in VERDICTS:
            raise ValueError("verdict must be 'ai_like', 'human_like', or 'abstain'.")

        score = _coerce_float(data.get("score"), "score")
        threshold = _coerce_float(data.get("threshold"), "threshold")
        calibrated = _coerce_float(
            data.get("calibrated_ai_probability"),
            "calibrated_ai_probability",
            minimum=0.0,
            maximum=1.0,
        )
        calibration_id = data.get("calibration_id")
        if calibrated is not None:
            _require_nonempty_string(calibration_id, "calibration_id")
        elif calibration_id is not None:
            raise ValueError("calibration_id cannot be set without calibrated_ai_probability.")
        reliability = _coerce_float(
            data.get("reliability"), "reliability", minimum=0.0, maximum=1.0
        )
        min_words = _coerce_int_or_none(data.get("min_words"), "min_words")

        supported_languages = data.get("supported_languages") or []
        if not isinstance(supported_languages, (list, tuple)):
            raise ValueError("supported_languages must be a list of strings.")
        normalized_languages: list[str] = []
        for language in supported_languages:
            normalized_languages.append(
                _require_nonempty_string(language, "supported_languages item")
            )

        provider_version = data.get("provider_version")
        if provider_version is not None:
            provider_version = _require_nonempty_string(provider_version, "provider_version")

        score_semantics = data.get("score_semantics") or "unspecified"
        _require_nonempty_string(score_semantics, "score_semantics")

        # S09: preserve the shared score-direction contract in the
        # snapshot. A missing declaration stays "unknown" (never
        # guessed from prose); an invalid value is rejected. The
        # native range is preserved alongside it (None = unbounded),
        # and a score outside its own declared range is contradictory
        # evidence and is rejected.
        try:
            direction = normalize_score_direction(data.get("native_score_direction"))
        except ValueError as exc:
            raise ValueError(f"Sample {sample_id}: {exc}") from exc
        score_range = _validate_score_range(data.get("score_range"))
        if (
            score is not None
            and score_range is not None
            and not (score_range[0] <= score <= score_range[1])
        ):
            raise ValueError(
                f"Sample {sample_id}: score {score} is outside its declared "
                f"score_range {score_range}."
            )

        # S05: a malformed observation timestamp is not silently
        # replaced — an imported record that claims a time it cannot
        # name is rejected, so drift timelines stay trustworthy.
        observed_at = _require_iso_timestamp(data.get("observed_at") or _now_iso(), "observed_at")

        return {
            "sample_id": sample_id,
            "text_sha256": str(text_sha),
            "detector_id": detector_id,
            "detector_version": detector_version,
            "detector_family": detector_family,
            "execution": execution,
            "observed_at": observed_at,
            "score": score,
            "score_semantics": score_semantics,
            "native_score_direction": direction,
            "score_range": score_range,
            "verdict": verdict,
            "threshold": threshold,
            "calibrated_ai_probability": calibrated,
            "calibration_id": calibration_id,
            "reliability": reliability,
            "supported_languages": normalized_languages,
            "min_words": min_words,
            "provider_version": provider_version,
        }

    def _normalize_failure(self, failure: Mapping[str, Any]) -> dict[str, Any]:
        if not isinstance(failure, Mapping):
            raise ValueError("Drift failures must be objects.")
        data = dict(failure)
        sample_id = data.get("sample_id")
        text_sha = data.get("text_sha256")
        if sample_id is not None:
            sample_id = _require_nonempty_string(sample_id, "sample_id")
            sample = self.samples.get(sample_id)
            if sample is None:
                raise ValueError(f"Unknown probe sample in failure: {sample_id}")
            if text_sha is None:
                text_sha = sample.text_sha256
            if text_sha != sample.text_sha256:
                raise ValueError(f"Sample {sample_id}: failure text_sha256 does not match corpus.")
        if text_sha is not None and not _is_hex64(text_sha):
            raise ValueError("Failure text_sha256 must be a 64-character hex digest.")
        # S05: same timestamp discipline as observations.
        observed_at = _require_iso_timestamp(data.get("observed_at") or _now_iso(), "observed_at")
        return {
            "sample_id": sample_id,
            "text_sha256": text_sha,
            "detector_id": data.get("detector_id"),
            "detector_version": data.get("detector_version"),
            "detector_family": data.get("detector_family"),
            "error_type": data.get("error_type"),
            "observed_at": observed_at,
        }

    def _observation_from_prediction(
        self,
        sample: ProbeSample,
        detector: Detector,
        prediction: DetectorPrediction,
    ) -> dict[str, Any]:
        """Record the validated observation and its measurement provenance.

        Args:
            sample: Frozen corpus item whose result was measured.
            detector: Adapter that produced the observation.
            prediction: Validated protocol response for the sample.

        Returns:
            Snapshot record using the provider version reported by the
            observation, or the adapter declaration when unavailable.
        """
        provider_version = (prediction.runtime or {}).get("provider_version")
        if provider_version is None:
            provider_version = getattr(detector, "provider_version", None)
        return {
            "sample_id": sample.sample_id,
            "text_sha256": sample.text_sha256,
            "detector_id": prediction.detector_id,
            "detector_version": prediction.detector_version,
            "detector_family": prediction.detector_family,
            "execution": prediction.execution,
            "observed_at": _now_iso(),
            "score": prediction.score,
            "score_semantics": prediction.score_semantics,
            # S09: the prediction's declared direction and native range
            # are stored verbatim; a missing declaration stays
            # "unknown" (see normalize_score_direction).
            "native_score_direction": normalize_score_direction(prediction.native_score_direction),
            "score_range": (
                list(prediction.score_range) if prediction.score_range is not None else None
            ),
            "verdict": prediction.verdict,
            "threshold": prediction.threshold,
            "calibrated_ai_probability": prediction.calibrated_ai_probability,
            "calibration_id": prediction.calibration_id,
            "reliability": prediction.reliability,
            "supported_languages": list(prediction.supported_languages),
            "min_words": prediction.min_words,
            "provider_version": provider_version,
        }

    def snapshot_from_observations(
        self,
        observations: Iterable[Mapping[str, Any]],
        *,
        failures: Iterable[Mapping[str, Any]] | None = None,
        taken_at: str | None = None,
        snapshot_id: str | None = None,
        label: str | None = None,
        detector_ids: Sequence[str] | None = None,
    ) -> dict[str, Any]:
        """Add a snapshot from observations already collected for the corpus.

        Args:
            observations: Observations identified by probe sample and
                detector.
            failures: Any recorded detector failures for the same corpus.
            taken_at: Optional timestamp to record for the snapshot.
            snapshot_id: Optional identifier, generated when omitted.
            label: Optional operator label.
            detector_ids: Optional list of selected detectors. The recorded
                observations supply the defaults.

        Returns:
            The stored snapshot mapping with normalized observations,
            failures, and the corpus fingerprint.

        Raises:
            ValueError: An observation or failure cannot be linked to
                the loaded corpus or has an invalid value.
        """
        records = [self._normalize_observation(observation) for observation in observations]
        normalized_failures = [self._normalize_failure(failure) for failure in (failures or [])]
        snapshot_detector_ids = (
            sorted({record["detector_id"] for record in records})
            if detector_ids is None
            else sorted(set(detector_ids))
        )
        snapshot: dict[str, Any] = {
            "schema": DRIFT_SNAPSHOT_SCHEMA,
            "snapshot_id": snapshot_id or uuid.uuid4().hex,
            "taken_at": taken_at or _now_iso(),
            "corpus_sha256": self.corpus_sha256,
            "human_reference_sha256": _human_reference_sha256(_human_sample_ids(self.samples)),
            "label": label,
            "detector_ids": snapshot_detector_ids,
            "record_count": len(records),
            "failure_count": len(normalized_failures),
            "records": records,
            "failures": normalized_failures,
            "limitations": [
                "Snapshots store detector observations and probe IDs, not raw probe text.",
                "Remote provider observations are not ground truth.",
            ],
        }
        self.snapshots.append(snapshot)
        return snapshot

    def take_snapshot(
        self,
        *,
        detectors: Sequence[Detector] | None = None,
        detector_ids: Sequence[str] | None = None,
        allow_remote: bool = False,
        taken_at: str | None = None,
        snapshot_id: str | None = None,
        label: str | None = None,
        execution_policy: ExecutionPolicy | None = None,
        cancellation: CancellationToken | None = None,
    ) -> dict[str, Any]:
        """Run detectors on the loaded probe corpus and store the results.

        Args:
            detectors: Detector instances to run. The default comes from
                the configured registry.
            detector_ids: Optional selection of detector identifiers.
            allow_remote: Use the legacy opt-in for selected remote
                detectors when no execution policy is supplied.
            taken_at: Optional timestamp to record for the snapshot.
            snapshot_id: Optional identifier, generated when omitted.
            label: Optional operator label.
            execution_policy: Detector execution policy.
            cancellation: Optional cooperative cancellation token.

        Returns:
            A snapshot with observations, recorded execution failures, and
            any detectors skipped by policy.

        Raises:
            ValueError: A selected probe lacks the text required to
                execute its detector.
        """
        # S08 / IF-03: the canonical stop gate runs before any execution
        # and between sample/detector operations. A stop raises
        # EmergencyStopError — an explicit terminal/incomplete condition,
        # never a stored observation and never an ordinary suppressed
        # detector failure. Cancellation is cooperative: a detector
        # already running is not forcibly terminated, but no further
        # sample/detector operation starts after it is requested.
        policy_supplied = execution_policy is not None
        effective_policy = execution_policy or ExecutionPolicy.default_local_only()
        assert_execution_allowed(effective_policy, cancellation=cancellation)

        if not self.samples:
            snapshot = self.snapshot_from_observations(
                [],
                taken_at=taken_at,
                snapshot_id=snapshot_id,
                label=label,
                detector_ids=detector_ids or [],
            )
            snapshot["skipped_detectors"] = []
            return snapshot

        if detectors is None:
            # Resolved at call time (W1: same convention as api/mcp/cli/
            # report): a module-level import binds at import time, so
            # patching the canonical name would have no effect.
            from .detectors import discover_detector_registry

            registry = discover_detector_registry()
            selected_detectors: list[Detector] = list(registry.detectors.values())
        else:
            selected_detectors = list(detectors)

        if detector_ids is not None:
            wanted = set(detector_ids)
            selected_detectors = [
                detector for detector in selected_detectors if detector.detector_id in wanted
            ]

        # Legacy caller opt-in: when no explicit policy was supplied,
        # allow_remote=True consents to exactly the remote detectors
        # selected for this snapshot. An explicit policy always wins.
        if not policy_supplied and allow_remote:
            effective_policy = ExecutionPolicy.with_remote_consent(
                [
                    detector.detector_id
                    for detector in selected_detectors
                    if is_remote_detector(detector)
                ]
            )

        records: list[dict[str, Any]] = []
        failures: list[dict[str, Any]] = []
        skipped: list[dict[str, Any]] = []

        for detector in selected_detectors:
            assert_execution_allowed(effective_policy, cancellation=cancellation)
            if is_remote_detector(detector) and not effective_policy.allows_remote(
                detector.detector_id
            ):
                skipped.append(
                    {
                        "detector_id": detector.detector_id,
                        "reason": "remote_not_allowed",
                    }
                )
                continue
            for sample in self.samples.values():
                assert_execution_allowed(effective_policy, cancellation=cancellation)
                if sample.text is None:
                    raise ValueError(
                        f"Sample {sample.sample_id} has no text; cannot execute detectors."
                    )
                prediction, failure = execute_detector(
                    detector,
                    sample.text,
                    policy=effective_policy,
                    cancellation=cancellation,
                )
                if failure is not None:
                    failures.append(
                        {
                            "sample_id": sample.sample_id,
                            "text_sha256": sample.text_sha256,
                            "detector_id": failure.detector_id,
                            "detector_version": failure.detector_version,
                            "detector_family": failure.detector_family,
                            "error_type": failure.error_type,
                            "observed_at": _now_iso(),
                        }
                    )
                elif prediction is not None:
                    records.append(self._observation_from_prediction(sample, detector, prediction))

        snapshot = self.snapshot_from_observations(
            records,
            failures=failures,
            taken_at=taken_at,
            snapshot_id=snapshot_id,
            label=label,
            detector_ids=detector_ids,
        )
        snapshot["skipped_detectors"] = skipped
        return snapshot

    def add_snapshot(self, snapshot: Mapping[str, Any]) -> dict[str, Any]:
        """Validate and store a previously recorded snapshot.

        Args:
            snapshot: Snapshot mapping to link with the loaded corpus.

        Returns:
            The normalized copy appended to the in-memory snapshot store.

        Raises:
            ValueError: The snapshot schema, records, or corpus link is
                invalid.
        """
        # S05: an imported snapshot is validated against this
        # observatory's corpus before it is stored — foreign sample
        # IDs, changed text hashes, duplicates and bad counts are
        # rejected here, not discovered at comparison time.
        stored = self._validate_imported_snapshot(snapshot)
        self.snapshots.append(stored)
        return stored

    def save_snapshots(self, path: str | Path) -> None:
        """Write the in-memory snapshot store as UTF-8 JSON.

        Args:
            path: Destination for the complete store.

        Raises:
            OSError: The store cannot be staged or written.
            ValueError: A stored value cannot be represented in the store's
                JSON format.
        """
        payload = {
            "schema": DRIFT_SNAPSHOT_STORE_SCHEMA,
            "snapshots": self.snapshots,
        }
        output = Path(path)
        # W5 item 4: atomic publication — a failed save leaves the
        # previous snapshot store untouched, never half-written.
        atomic_write_text(
            output,
            json.dumps(payload, indent=2, ensure_ascii=False, allow_nan=False) + "\n",
        )

    def load_snapshots(
        self,
        path: str | Path,
        *,
        replace: bool = True,
        expected_corpus_sha256: str | None = None,
    ) -> list[dict[str, Any]]:
        """Read and validate a snapshot store against the loaded corpus.

        Args:
            path: Path to a single snapshot or a snapshot store.
            replace: Replace the in-memory snapshots. Set to false to append
                the loaded snapshots.
            expected_corpus_sha256: Optional additional corpus digest
                requirement.

        Returns:
            The complete in-memory snapshot list after loading.

        Raises:
            ValueError: The file's shape, schema, corpus link, or record
                contents are invalid.
            OSError: The file cannot be read.
        """
        data = strict_json_loads(Path(path).read_text(encoding="utf-8"))
        if not isinstance(data, dict):
            raise ValueError("Drift snapshot input must be a JSON object.")
        if data.get("schema") == DRIFT_SNAPSHOT_STORE_SCHEMA:
            snapshots = data.get("snapshots", [])
        elif data.get("schema") == DRIFT_SNAPSHOT_SCHEMA:
            snapshots = [data]
        else:
            raise ValueError("Unrecognized drift snapshot store schema.")
        if not isinstance(snapshots, list):
            raise ValueError("Drift snapshot store snapshots must be a list.")

        loaded: list[dict[str, Any]] = []
        for snapshot in snapshots:
            self._validate_snapshot_schema(snapshot)
            if (
                expected_corpus_sha256 is not None
                and snapshot.get("corpus_sha256") != expected_corpus_sha256
            ):
                raise ValueError(
                    "Drift snapshot corpus hash does not match the loaded probe corpus."
                )
            # S05: full import validation (corpus linkage, per-record
            # hashes, duplicates, counts) before anything is stored.
            loaded.append(self._validate_imported_snapshot(snapshot))

        if replace:
            self.snapshots = loaded
        else:
            self.snapshots.extend(loaded)
        return self.snapshots

    @staticmethod
    def read_snapshot_file(path: str | Path) -> dict[str, Any]:
        """Read one snapshot and check its record structure.

        Args:
            path: Path to a snapshot file or a store containing exactly
                one snapshot.

        Returns:
            The snapshot mapping. Use an observatory with the original
            probe corpus to check its corpus linkage.

        Raises:
            ValueError: The file's shape or schema is invalid or it does
                not contain exactly one snapshot.
            OSError: The file cannot be read.
        """
        # S10: strict parse — a NaN token in a snapshot file is not
        # valid JSON and must be rejected, not silently loaded.
        data = strict_json_loads(Path(path).read_text(encoding="utf-8"))
        if not isinstance(data, dict):
            raise ValueError("Drift snapshot input must be a JSON object.")
        if data.get("schema") == DRIFT_SNAPSHOT_STORE_SCHEMA:
            snapshots = data.get("snapshots", [])
            if not isinstance(snapshots, list):
                raise ValueError("Drift snapshot store snapshots must be a list.")
            if len(snapshots) != 1:
                raise ValueError(
                    "Snapshot file must contain exactly one snapshot; use drift report for stores."
                )
            snapshot = snapshots[0]
        elif data.get("schema") == DRIFT_SNAPSHOT_SCHEMA:
            snapshot = data
        else:
            raise ValueError("Unrecognized drift snapshot schema.")
        if not isinstance(snapshot, dict) or snapshot.get("schema") != DRIFT_SNAPSHOT_SCHEMA:
            raise ValueError("Unrecognized drift snapshot schema.")
        # S05: structural record validation (direction/range/finite
        # numbers/timestamps) without corpus linkage — this reader has
        # no observatory to link against.
        _validate_snapshot_records_structural(snapshot)
        return snapshot

    def _validate_snapshot_schema(self, snapshot: Mapping[str, Any]) -> None:
        if not isinstance(snapshot, Mapping) or snapshot.get("schema") != DRIFT_SNAPSHOT_SCHEMA:
            raise ValueError("Unrecognized drift snapshot schema.")
        _validate_human_reference(snapshot)
        if not isinstance(snapshot.get("records", []), list):
            raise ValueError("Drift snapshot records must be a list.")
        if not isinstance(snapshot.get("failures", []), list):
            raise ValueError("Drift snapshot failures must be a list.")
        # S09: a stored direction/range that contradicts the shared
        # contract is rejected on read, so an imported snapshot cannot
        # silently reintroduce an orientation the writer never
        # declared. (Full per-record import validation is S05/W4.)
        for record in snapshot.get("records", []):
            if not isinstance(record, Mapping):
                raise ValueError("Drift snapshot records must be objects.")
            if "native_score_direction" in record:
                normalize_score_direction(record.get("native_score_direction"))
            if "score_range" in record:
                _validate_score_range(record.get("score_range"))

    def _validate_imported_snapshot(self, snapshot: Mapping[str, Any]) -> dict[str, Any]:
        """Validate an imported snapshot against this observatory (S05).

        The construction path (``snapshot_from_observations``) already
        normalizes every record through :meth:`_normalize_observation`;
        imports previously only schema-checked, so a foreign file
        could carry records for samples that do not exist, text hashes
        that do not match the corpus, duplicate records, or counts
        that do not match its own lists — and ``compare_snapshots``
        would then report ``stable`` on unlinked data.

        Returns a normalized copy (records/failures re-validated, all
        other top-level keys preserved). Raises ``ValueError`` on the
        first unlinked or malformed element. Verdicts are NOT checked
        for consistency with score/threshold: the verdict is the
        detector's own decision and may legitimately vary at a fixed
        score (drift tests rely on that).
        """
        self._validate_snapshot_schema(snapshot)

        corpus_sha = snapshot.get("corpus_sha256")
        if not _is_hex64(corpus_sha):
            raise ValueError("Drift snapshot corpus_sha256 must be a 64-character hex digest.")
        if corpus_sha != self.corpus_sha256:
            raise ValueError("Drift snapshot corpus_sha256 does not match the loaded probe corpus.")

        taken_at = snapshot.get("taken_at")
        if taken_at is not None:
            _require_iso_timestamp(taken_at, "taken_at")

        records = snapshot.get("records", [])
        failures = snapshot.get("failures", [])
        for count_field, items in (("record_count", records), ("failure_count", failures)):
            expected = snapshot.get(count_field)
            if expected is not None:
                if isinstance(expected, bool) or not isinstance(expected, int):
                    raise ValueError(f"Drift snapshot {count_field} must be an integer.")
                if expected != len(items):
                    raise ValueError(
                        f"Drift snapshot {count_field} is {expected} but the "
                        f"snapshot contains {len(items)} items."
                    )

        normalized_records = [self._normalize_observation(record) for record in records]
        normalized_failures = [self._normalize_failure(failure) for failure in failures]

        seen: set[tuple[str, str]] = set()
        for record in normalized_records:
            key = (record["detector_id"], record["sample_id"])
            if key in seen:
                raise ValueError(f"Duplicate drift record for detector {key[0]} sample {key[1]}.")
            seen.add(key)

        validated = dict(snapshot)
        validated["records"] = normalized_records
        validated["failures"] = normalized_failures
        return validated

    def compare_snapshots(
        self, baseline: Mapping[str, Any], current: Mapping[str, Any]
    ) -> dict[str, Any]:
        """Compare two detector snapshots over the same probe corpus.

        Args:
            baseline: Earlier snapshot mapping.
            current: Snapshot to compare with the baseline.

        Returns:
            A report with detector comparisons, probe coverage, the applied
            comparison settings, and an overall status. Different corpus
            digests produce a corpus mismatch report.

        Raises:
            ValueError: A snapshot schema or record is invalid.
        """
        self._validate_snapshot_schema(baseline)
        self._validate_snapshot_schema(current)
        baseline_dict = dict(baseline)
        current_dict = dict(current)
        generated_at = _now_iso()
        baseline_corpus = baseline_dict.get("corpus_sha256")
        current_corpus = current_dict.get("corpus_sha256")

        if baseline_corpus != current_corpus or baseline_corpus != self.corpus_sha256:
            return {
                "schema": DRIFT_REPORT_SCHEMA,
                "generated_at": generated_at,
                "baseline_snapshot_id": baseline_dict.get("snapshot_id"),
                "current_snapshot_id": current_dict.get("snapshot_id"),
                "corpus_sha256": {
                    "baseline": baseline_corpus,
                    "current": current_corpus,
                    "observatory": self.corpus_sha256,
                },
                "settings": self._settings_dict(),
                "detectors": [],
                "overall": {
                    "status": "corpus_mismatch",
                    "detectors_compared": 0,
                    "detectors_with_drift": 0,
                    "detectors_insufficient": 0,
                    "detectors_missing": 0,
                    "detectors_stable": 0,
                },
                "limitations": [
                    "Snapshots must refer to the same probe corpus and the observatory's loaded corpus.",
                    *REPORT_LIMITATIONS,
                ],
            }

        # S05: both snapshots are fully import-validated (corpus
        # linkage, per-record hashes, duplicates, counts) once the
        # corpus-hash equality check above has passed, so the
        # corpus_mismatch report contract is preserved. Comparison
        # runs on the normalized copies.
        baseline_dict = self._validate_imported_snapshot(baseline_dict)
        current_dict = self._validate_imported_snapshot(current_dict)

        human_ids = _human_sample_ids(self.samples)
        loaded_reference = _human_reference_sha256(human_ids)
        baseline_reference = baseline_dict.get("human_reference_sha256")
        current_reference = current_dict.get("human_reference_sha256")
        known_references = {baseline_reference, current_reference} - {None}
        limitations = REPORT_LIMITATIONS
        if known_references - {loaded_reference}:
            reference_status = "mismatch"
            limitations = [
                "The loaded human reference set differs from a snapshot. Human false-positive results are unavailable.",
                *REPORT_LIMITATIONS,
            ]
        elif baseline_reference is None or current_reference is None:
            reference_status = "unverified"
            limitations = [
                "A snapshot has no recorded human reference digest. Human false-positive results use the loaded corpus labels.",
                *REPORT_LIMITATIONS,
            ]
        else:
            reference_status = "matched"

        baseline_by_detector = _records_by_detector(baseline_dict)
        current_by_detector = _records_by_detector(current_dict)
        # Include every detector that returned an observation or recorded a failure.
        baseline_failures: Counter[str] = Counter()
        current_failures: Counter[str] = Counter()
        for snapshot, counts in (
            (baseline_dict, baseline_failures),
            (current_dict, current_failures),
        ):
            for failure in snapshot["failures"]:
                detector_id = failure.get("detector_id")
                if isinstance(detector_id, str) and detector_id:
                    counts[detector_id] += 1
        detector_ids = sorted(
            set(baseline_by_detector).union(
                current_by_detector, baseline_failures, current_failures
            )
        )
        detector_reports = [
            self._compare_detector(
                detector_id,
                baseline_by_detector.get(detector_id, []),
                current_by_detector.get(detector_id, []),
                baseline_failures=baseline_failures[detector_id],
                current_failures=current_failures[detector_id],
                human_ids=None if reference_status == "mismatch" else human_ids,
            )
            for detector_id in detector_ids
        ]

        return {
            "schema": DRIFT_REPORT_SCHEMA,
            "generated_at": generated_at,
            "baseline_snapshot_id": baseline_dict.get("snapshot_id"),
            "current_snapshot_id": current_dict.get("snapshot_id"),
            "baseline_taken_at": baseline_dict.get("taken_at"),
            "current_taken_at": current_dict.get("taken_at"),
            "corpus_sha256": self.corpus_sha256,
            "human_reference": {
                "status": reference_status,
                "baseline_sha256": baseline_reference,
                "current_sha256": current_reference,
                "loaded_sha256": loaded_reference,
            },
            "settings": self._settings_dict(),
            "detectors": detector_reports,
            "overall": _overall_summary(detector_reports),
            "limitations": limitations,
        }

    def _compare_detector(
        self,
        detector_id: str,
        baseline_records: Sequence[Mapping[str, Any]],
        current_records: Sequence[Mapping[str, Any]],
        *,
        baseline_failures: int,
        current_failures: int,
        human_ids: frozenset[str] | None,
    ) -> dict[str, Any]:
        """Compare one detector's observations from two verified snapshots.

        Args:
            detector_id: Identifier present in at least one observation or failure.
            baseline_records: Baseline observations for this detector.
            current_records: Current observations for this detector.
            baseline_failures: Baseline failure event count.
            current_failures: Current failure event count.
            human_ids: IDs of the human references, or ``None`` for a mismatch.

        Returns:
            Scope counts, paired metrics, and findings for this detector.
        """

        baseline_index = _index_by_sample(baseline_records)
        current_index = _index_by_sample(current_records)
        common_ids = sorted(set(baseline_index) & set(current_index))
        comparable = len(common_ids)
        baseline_only = len(baseline_index) - comparable
        current_only = len(current_index) - comparable
        coverage = {
            "corpus_samples": len(self.samples),
            "baseline_observations": len(baseline_index),
            "current_observations": len(current_index),
            "baseline_failures": baseline_failures,
            "current_failures": current_failures,
            "baseline_only_samples": baseline_only,
            "current_only_samples": current_only,
            "unobserved_samples": len(self.samples) - comparable - baseline_only - current_only,
        }
        claim_allowed = comparable >= self.min_samples_for_drift_claim
        pairs = [
            (baseline_index[sample_id], current_index[sample_id], sample_id)
            for sample_id in common_ids
        ]

        score = _compare_score_distribution(
            pairs,
            claim_allowed=claim_allowed,
            shift_threshold=self.score_shift_threshold,
            min_samples=self.min_samples_for_drift_claim,
        )
        verdict = _compare_verdict_flips(
            pairs,
            claim_allowed=claim_allowed,
            flip_rate_threshold=self.verdict_flip_rate_threshold,
            min_samples=self.min_samples_for_drift_claim,
        )
        threshold = _compare_thresholds(pairs, baseline_records, current_records)
        calibration = _compare_calibration(
            pairs,
            claim_allowed=claim_allowed,
            shift_threshold=self.calibration_shift_threshold,
            min_samples=self.min_samples_for_drift_claim,
        )
        human = _compare_human_fpr(
            pairs,
            claim_allowed=claim_allowed,
            min_slice_samples=self.min_slice_samples,
            increase_threshold=self.human_fpr_increase_threshold,
            human_ids=human_ids,
        )
        provider = _compare_provider_metadata(baseline_records, current_records, pairs=pairs)
        regime = _compare_supported_regime(baseline_records, current_records)
        summary = {
            "detector_id": detector_id,
            "comparable_samples": comparable,
            "probe_coverage": coverage,
            "drift_claim_allowed": claim_allowed,
        }
        metrics = {
            "score_distribution": score,
            "verdict_flips": verdict,
            "threshold_changes": threshold,
            "calibration_drift": calibration,
            "human_slice_fpr": human,
            "provider_metadata": provider,
            "supported_regime": regime,
        }
        if not baseline_records or not current_records:
            status = "missing_in_baseline" if not baseline_records else "missing_in_current"
            detail = f"Detector {detector_id} is missing from one snapshot."
            if not baseline_records and not current_records:
                detail = f"Detector {detector_id} returned no observations in either snapshot."
            return {
                **summary,
                "status": status,
                "drift_detected": False,
                "behavioral_drift_detected": False,
                "configuration_drift_detected": False,
                **metrics,
                "findings": [_finding(status, "warning", detail)],
            }

        findings: list[dict[str, Any]] = []
        if not claim_allowed:
            findings.append(
                _finding(
                    "insufficient_sample_count",
                    "info",
                    f"Only {comparable} comparable probe samples; drift claims require at least {self.min_samples_for_drift_claim}.",
                    comparable_samples=comparable,
                )
            )
        score_range_exceeded = score["status"] == "unrepresentable_score_change"
        if score_range_exceeded:
            findings.append(
                _finding(
                    "unrepresentable_score_change",
                    "warning",
                    "Some native score changes exceed the numeric range of the drift comparison.",
                )
            )
        if score["significant"]:
            findings.append(
                _finding(
                    "score_distribution_shift",
                    "warning",
                    f"Mean score shifted by {score['delta_mean']} across {score['n_paired']} paired samples.",
                    shift_magnitude=score["shift_magnitude"],
                )
            )
        if score["status"] == "incompatible_score_contract":
            findings.append(
                _finding(
                    "incompatible_score_contract",
                    "warning",
                    "Score comparisons require one native score definition, direction, and range "
                    "across the paired observations.",
                )
            )
        if verdict["significant"]:
            findings.append(
                _finding(
                    "verdict_flip_change",
                    "critical" if verdict["severe_flip_count"] else "warning",
                    f"{verdict['flip_count']} of {verdict['n']} verdicts changed; {verdict['severe_flip_count']} severe AI/human flips.",
                    flip_rate=verdict["flip_rate"],
                )
            )
        if threshold["threshold_changed"]:
            findings.append(
                _finding(
                    "threshold_changed",
                    "warning",
                    f"Detector threshold changed from {threshold['baseline_thresholds']} to {threshold['current_thresholds']}.",
                )
            )
        if calibration["calibration_id_changed"]:
            findings.append(
                _finding(
                    "calibration_artifact_changed",
                    "warning",
                    f"Calibration artifact changed on {calibration['calibration_id_change_count']} samples.",
                )
            )
        if calibration["n_incompatible_probability_pairs"]:
            findings.append(
                _finding(
                    "incompatible_calibration_context",
                    "info",
                    f"Excluded {calibration['n_incompatible_probability_pairs']} probability pairs with different or unavailable calibration context.",
                )
            )
        if calibration["probability_shift_significant"]:
            findings.append(
                _finding(
                    "calibrated_probability_shift",
                    "warning",
                    f"Maximum calibrated probability delta was {calibration['max_abs_delta']}.",
                )
            )
        if human["significant_increase"]:
            findings.append(
                _finding(
                    "human_false_positive_rate_increase",
                    "critical",
                    f"Human-slice false-positive rate changed from {human['baseline_fpr']} to {human['current_fpr']} across {human['human_sample_count']} samples.",
                    delta=human["delta"],
                )
            )
        if provider["missing_provider_version"]:
            findings.append(
                _finding(
                    "missing_provider_version",
                    "warning",
                    "Remote provider version metadata is missing in the current snapshot.",
                )
            )
        if provider["lost_provider_version"]:
            findings.append(
                _finding(
                    "lost_provider_version",
                    "warning",
                    "Provider version metadata from the baseline is missing on a matched current probe.",
                )
            )
        if provider["changed_provider_version"]:
            findings.append(
                _finding(
                    "changed_provider_version",
                    "warning",
                    f"Provider versions were {provider['baseline_provider_versions']} in the baseline and "
                    f"{provider['current_provider_versions']} in the current snapshot. "
                    f"{provider['paired_changes']['provider_version']} matched probes changed provider version.",
                )
            )
        if provider["changed_detector_version"]:
            findings.append(
                _finding(
                    "changed_detector_version",
                    "warning",
                    f"Detector versions were {provider['baseline_detector_versions']} in the baseline and "
                    f"{provider['current_detector_versions']} in the current snapshot. "
                    f"{provider['paired_changes']['detector_version']} matched probes changed detector version.",
                )
            )
        if provider["execution_changed"]:
            findings.append(
                _finding(
                    "execution_mode_changed",
                    "warning",
                    f"Execution modes were {provider['baseline_executions']} in the baseline and "
                    f"{provider['current_executions']} in the current snapshot. "
                    f"{provider['paired_changes']['execution']} matched probes changed mode.",
                )
            )
        if regime["language_changed"]:
            findings.append(
                _finding(
                    "supported_language_change",
                    "warning",
                    f"Supported languages changed; added={regime['added_languages']}, removed={regime['removed_languages']}.",
                )
            )
        if regime["min_words_changed"]:
            findings.append(
                _finding(
                    "min_words_change",
                    "warning",
                    f"Declared minimum word count changed from {regime['baseline_min_words']} to {regime['current_min_words']}.",
                )
            )

        behavioral = bool(
            claim_allowed
            and (
                score["significant"]
                or verdict["significant"]
                or calibration["probability_shift_significant"]
                or human["significant_increase"]
            )
        )
        configuration = bool(
            threshold["threshold_changed"]
            or score["native_score_contract_changed"]
            or calibration["calibration_id_changed"]
            or provider["provider_metadata_changed"]
            or regime["supported_regime_changed"]
        )
        configuration_drift = bool(configuration and claim_allowed)
        drift_detected = bool(behavioral or configuration_drift)

        if claim_allowed and drift_detected:
            status = "drift_detected"
        elif not claim_allowed or score_range_exceeded:
            status = "insufficient_evidence"
        else:
            status = "stable"

        return {
            **summary,
            "status": status,
            "drift_detected": drift_detected,
            "behavioral_drift_detected": behavioral,
            "configuration_drift_detected": configuration_drift,
            **metrics,
            "findings": findings,
        }


def _is_remote_detector(detector: Detector) -> bool:
    # Kept for internal callers; delegates to the shared classifier in
    # detectors.py (the execution-policy boundary).
    return is_remote_detector(detector)


# ---------------------------------------------------------------------------
# Drift alerting
# ---------------------------------------------------------------------------


@dataclass
class DriftAlert:
    """A detected drift alert with severity and recommended action."""

    detector_id: str
    severity: str  # "critical", "warning", "info"
    category: str  # "behavioral", "configuration", "calibration", "human_fpr"
    message: str
    recommended_action: str
    snapshot_id: str | None = None

    def to_dict(self) -> dict[str, Any]:
        """Serialize a detector drift alert.

        Returns:
            The detector, severity, category, recommended action, and snapshot ID
            when available.
        """
        return {
            "detector_id": self.detector_id,
            "severity": self.severity,
            "category": self.category,
            "message": self.message,
            "recommended_action": self.recommended_action,
            "snapshot_id": self.snapshot_id,
        }


def generate_drift_alerts(
    reports: Sequence[Mapping[str, Any]],
    *,
    critical_severity: str = "critical",
) -> list[DriftAlert]:
    """Build alerts from per-detector snapshot comparisons.

    Args:
        reports: Per-detector comparisons. A report with status
            ``drift_detected`` can emit alerts for its reported findings.
        critical_severity: Label used for significant calibrated-probability
            shifts or human false-positive-rate increases.

    Returns:
        Drift alerts in report order, including reported changes to
        thresholds, calibration, provider metadata, and input coverage.
    """
    alerts: list[DriftAlert] = []

    for report in reports:
        detector_id = str(report.get("detector_id", "unknown"))
        status = str(report.get("status", "unknown"))

        if status == "drift_detected":
            score = report.get("score_distribution", {})
            if score.get("significant"):
                alerts.append(
                    DriftAlert(
                        detector_id=detector_id,
                        severity="warning",
                        category="behavioral",
                        message=f"Score distribution shift detected for {detector_id}",
                        recommended_action="Review detector performance on recent data.",
                        snapshot_id=report.get("snapshot_id"),
                    )
                )
            if score.get("native_score_contract_changed"):
                alerts.append(
                    DriftAlert(
                        detector_id=detector_id,
                        severity="warning",
                        category="configuration",
                        message=f"Native score definition changed for {detector_id}",
                        recommended_action="Verify the change and collect a comparable baseline.",
                        snapshot_id=report.get("snapshot_id"),
                    )
                )

            verdict = report.get("verdict_flips", {})
            if verdict.get("significant"):
                alerts.append(
                    DriftAlert(
                        detector_id=detector_id,
                        severity="warning",
                        category="behavioral",
                        message=f"Verdict flip rate increased for {detector_id}",
                        recommended_action="Investigate changes in verdict consistency.",
                        snapshot_id=report.get("snapshot_id"),
                    )
                )

            calibration = report.get("calibration_drift", {})
            if calibration.get("probability_shift_significant"):
                alerts.append(
                    DriftAlert(
                        detector_id=detector_id,
                        severity=critical_severity,
                        category="calibration",
                        message=f"Calibration probability shift detected for {detector_id}",
                        recommended_action="Re-calibrate detector immediately.",
                        snapshot_id=report.get("snapshot_id"),
                    )
                )
            if calibration.get("calibration_id_changed"):
                alerts.append(
                    DriftAlert(
                        detector_id=detector_id,
                        severity="warning",
                        category="calibration",
                        message=f"Calibration artifact changed for {detector_id}",
                        recommended_action="Confirm the new calibration applies to the current detector.",
                        snapshot_id=report.get("snapshot_id"),
                    )
                )

            human = report.get("human_slice_fpr", {})
            if human.get("significant_increase"):
                alerts.append(
                    DriftAlert(
                        detector_id=detector_id,
                        severity=critical_severity,
                        category="human_fpr",
                        message=f"Human false positive rate increased for {detector_id}",
                        recommended_action="Investigate false positive triggers.",
                        snapshot_id=report.get("snapshot_id"),
                    )
                )

            threshold = report.get("threshold_changes", {})
            if threshold.get("threshold_changed"):
                alerts.append(
                    DriftAlert(
                        detector_id=detector_id,
                        severity="info",
                        category="configuration",
                        message=f"Threshold changed for {detector_id}",
                        recommended_action="Verify threshold change was intentional.",
                        snapshot_id=report.get("snapshot_id"),
                    )
                )

            provider = report.get("provider_metadata", {})
            if provider.get("provider_metadata_changed"):
                alerts.append(
                    DriftAlert(
                        detector_id=detector_id,
                        severity="info",
                        category="configuration",
                        message=f"Provider metadata changed for {detector_id}",
                        recommended_action="Verify provider version is correct.",
                        snapshot_id=report.get("snapshot_id"),
                    )
                )

            regime = report.get("supported_regime", {})
            if regime.get("supported_regime_changed"):
                alerts.append(
                    DriftAlert(
                        detector_id=detector_id,
                        severity="warning",
                        category="configuration",
                        message=f"Supported input conditions changed for {detector_id}",
                        recommended_action="Review the current language and minimum-length coverage.",
                        snapshot_id=report.get("snapshot_id"),
                    )
                )

    return alerts


def filter_alerts(
    alerts: Sequence[DriftAlert],
    *,
    severity: str | None = None,
    category: str | None = None,
    detector_id: str | None = None,
) -> list[DriftAlert]:
    """Select drift alerts matching all supplied filters.

    Args:
        alerts: Alerts to inspect.
        severity: Exact severity label to include, or None for any severity.
        category: Exact category to include, or None for any category.
        detector_id: Exact detector identifier to include, or None for any ID.

    Returns:
        Matching alert objects in their original order.
    """
    filtered = list(alerts)

    if severity is not None:
        filtered = [a for a in filtered if a.severity == severity]

    if category is not None:
        filtered = [a for a in filtered if a.category == category]

    if detector_id is not None:
        filtered = [a for a in filtered if a.detector_id == detector_id]

    return filtered


def summarize_alerts(alerts: Sequence[DriftAlert]) -> dict[str, Any]:
    """Count drift alerts by severity and category.

    Args:
        alerts: Alerts to count, including any custom severity labels.

    Returns:
        The total, counts by category and severity, and convenience counts
        for the exact ``critical``, ``warning``, and ``info`` labels.
    """
    by_severity: Counter[str] = Counter()
    by_category: Counter[str] = Counter()
    for alert in alerts:
        by_severity[alert.severity] += 1
        by_category[alert.category] += 1
    return {
        "total": len(alerts),
        "by_severity": dict(by_severity),
        "by_category": dict(by_category),
        "critical_count": by_severity["critical"],
        "warning_count": by_severity["warning"],
        "info_count": by_severity["info"],
    }


# ---------------------------------------------------------------------------
# Live per-detector operational health (merged from detector_health.py,
# Phase 2 wave e)
# ---------------------------------------------------------------------------
class HealthState(StrEnum):
    """Overall health state of a detector."""

    HEALTHY = "healthy"
    DEGRADED = "degraded"
    CRITICAL = "critical"
    UNKNOWN = "unknown"
    OFFLINE = "offline"


class AlertSeverity(StrEnum):
    """Severity level of health alerts."""

    INFO = "info"
    WARNING = "warning"
    CRITICAL = "critical"


@dataclass(frozen=True, slots=True)
class HealthMetric:
    """A single health metric measurement."""

    name: str
    value: float
    unit: str
    timestamp: str
    detector_id: str
    metadata: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        """Serialize the stored measurement.

        Returns:
            Measurement fields, including an independent copy of metadata.
        """
        return {
            "name": self.name,
            "value": self.value,
            "unit": self.unit,
            "timestamp": self.timestamp,
            "detector_id": self.detector_id,
            "metadata": deepcopy(self.metadata),
        }


@dataclass(frozen=True, slots=True)
class HealthAlert:
    """A health alert triggered by anomaly detection."""

    alert_id: str
    detector_id: str
    severity: AlertSeverity
    message: str
    metric_name: str
    metric_value: float
    threshold: float
    timestamp: str
    metadata: dict[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        # S19: persistence stores the severity as a plain string, so
        # rehydration must restore the enum — otherwise to_dict()
        # fails on ``str.value``. Coerce here so every construction
        # path (including HealthAlert(**loaded_dict)) round-trips.
        if not isinstance(self.severity, AlertSeverity):
            object.__setattr__(self, "severity", AlertSeverity(self.severity))
        if not math.isfinite(self.metric_value) or not math.isfinite(self.threshold):
            raise ValueError("HealthAlert metric_value and threshold must be finite")

    def to_dict(self) -> dict[str, Any]:
        """Serialize the stored alert.

        Returns:
            Alert fields with the severity string and a copy of metadata.
        """
        return {
            "alert_id": self.alert_id,
            "detector_id": self.detector_id,
            "severity": self.severity.value,
            "message": self.message,
            "metric_name": self.metric_name,
            "metric_value": self.metric_value,
            "threshold": self.threshold,
            "timestamp": self.timestamp,
            "metadata": deepcopy(self.metadata),
        }

    def _copy(self) -> HealthAlert:
        """Copy the alert and its mutable metadata for a caller."""
        return replace(self, metadata=deepcopy(self.metadata) if self.metadata else {})


@dataclass
class DetectorHealthReport:
    """Comprehensive health report for a detector."""

    detector_id: str
    overall_state: HealthState
    health_score: float  # 0.0 - 1.0
    metrics: dict[str, list[HealthMetric]] = field(default_factory=dict)
    alerts: list[HealthAlert] = field(default_factory=list)
    last_updated: str = field(default_factory=lambda: datetime.now(UTC).isoformat())
    metadata: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        """Serialize the report and its retained measurements and alerts.

        Returns:
            A report dictionary with independent lists and metadata.
        """
        return {
            "detector_id": self.detector_id,
            "overall_state": self.overall_state.value,
            "health_score": self.health_score,
            "metrics": {k: [m.to_dict() for m in v] for k, v in self.metrics.items()},
            "alerts": [a.to_dict() for a in self.alerts],
            "last_updated": self.last_updated,
            "metadata": deepcopy(self.metadata),
        }

    def save(self, path: Path) -> bool:
        """Write the health report to a strict UTF-8 JSON file.

        Args:
            path: Destination file for the report.

        Returns:
            Whether serialization and atomic publication succeeded. Invalid
            JSON values leave any previous report file intact.
        """
        try:
            # W5 item 4: atomic publication — a failed save returns
            # False with the previous report untouched, never half-written.
            atomic_write_text(
                path,
                strict_json_dumps(self.to_dict(), indent=2, ensure_ascii=False),
            )
            return True
        except Exception:
            return False

    @classmethod
    def load(cls, path: Path) -> DetectorHealthReport | None:
        """Read a stored health report and reconstruct its records.

        Args:
            path: Path to the UTF-8 JSON report.

        Returns:
            The restored report, or ``None`` when the file is absent, unreadable,
            or contains invalid JSON, a health score outside zero to one, or
            invalid measurements or alerts.
        """
        try:
            data = strict_json_loads(path.read_text(encoding="utf-8"))
            # The codec checks finite JSON numbers. These fields also
            # need a numeric type and must fit their measurement ranges.
            health_score = data["health_score"]
            if (
                not isinstance(health_score, (int, float))
                or isinstance(health_score, bool)
                or not math.isfinite(health_score)
                or not 0.0 <= health_score <= 1.0
            ):
                return None
            metrics = {
                k: [HealthMetric(**m) for m in v] for k, v in data.get("metrics", {}).items()
            }
            for series in metrics.values():
                for metric in series:
                    if not math.isfinite(metric.value):
                        return None
            return cls(
                detector_id=data["detector_id"],
                overall_state=HealthState(data["overall_state"]),
                health_score=health_score,
                metrics=metrics,
                alerts=[HealthAlert(**a) for a in data.get("alerts", [])],
                last_updated=data.get("last_updated", datetime.now(UTC).isoformat()),
                metadata=data.get("metadata", {}),
            )
        except Exception:
            return None


class HealthCheck:
    """A single health check definition."""

    def __init__(
        self,
        name: str,
        metric_name: str,
        check_fn: Callable[[list[float]], tuple[bool, float]],
        warning_threshold: float,
        critical_threshold: float,
        severity: AlertSeverity = AlertSeverity.WARNING,
        description: str = "",
        source_metric: str | None = None,
        inverted: bool = False,
        min_samples: int = 1,
    ):
        """Define a check over one series of detector measurements.

        Args:
            name: Check identifier and alert label.
            metric_name: Metric identifier written to emitted alerts.
            check_fn: Function returning a pass flag and a measured value.
                Only a failing value proceeds to severity classification.
            warning_threshold: Measured value that can trigger a warning.
            critical_threshold: Measured value that can trigger a critical
                alert. Critical severity takes precedence when both apply.
            severity: Default severity descriptor stored on the definition.
                Emitted severity comes from the measured value.
            description: Optional explanatory text for the definition.
            source_metric: Metric series the monitor supplies to the check.
                Defaults to metric_name.
            inverted: Treat lower values as worse when true.
            min_samples: Positive number of values required for evaluation.

        Raises:
            ValueError: The minimum sample count is an invalid integer.
        """
        self.name = name
        self.metric_name = metric_name
        self.check_fn = check_fn
        self.warning_threshold = warning_threshold
        self.critical_threshold = critical_threshold
        self.severity = severity
        self.description = description
        # The raw per-event series this check reads. Defaults to metric_name
        # when the check consumes the same series it reports on.
        self.source_metric = source_metric or metric_name
        # If True, LOWER values are worse (e.g., entropy ratio).
        # If False (default), HIGHER values are worse (e.g., error rate, latency).
        self.inverted = inverted
        # Minimum samples for the check to mean anything (S18). Fewer
        # samples is "no evidence", never a pass: callers must skip
        # the check rather than count it as healthy.
        if not isinstance(min_samples, int) or isinstance(min_samples, bool):
            raise ValueError("min_samples must be an integer")
        if min_samples < 1:
            raise ValueError("min_samples must be at least 1")
        self.min_samples = min_samples

    def evaluate(self, values: list[float], detector_id: str = "") -> HealthAlert | None:
        """Evaluate the check against a series of observations.

        Args:
            values: Observations supplied to the check function.
            detector_id: Detector identifier written to an emitted alert.

        Returns:
            A warning or critical alert for a failing value that meets its
            severity threshold, or None for a pass, insufficient values,
            or a failing value outside both thresholds.

        Threshold comparisons include equality. The check function decides
        whether a boundary measurement proceeds to those comparisons.
        """
        if len(values) < self.min_samples:
            return None

        passed, value = self.check_fn(values)
        if passed:
            return None

        # For inverted checks (e.g., entropy), LOWER value is worse
        if self.inverted:
            if value <= self.critical_threshold:
                severity = AlertSeverity.CRITICAL
            elif value <= self.warning_threshold:
                severity = AlertSeverity.WARNING
            else:
                return None
            cmp_word = "below"
        else:
            # Normal: HIGHER value is worse
            if value >= self.critical_threshold:
                severity = AlertSeverity.CRITICAL
            elif value >= self.warning_threshold:
                severity = AlertSeverity.WARNING
            else:
                return None
            cmp_word = "exceeds"

        return HealthAlert(
            alert_id=f"alert-{hashlib.sha256(f'{self.name}{time.time()}'.encode()).hexdigest()[:8]}",
            detector_id=detector_id,
            severity=severity,
            message=f"{self.name}: {value} {cmp_word} {self.critical_threshold if severity == AlertSeverity.CRITICAL else self.warning_threshold}",
            metric_name=self.metric_name,
            metric_value=value,
            threshold=self.critical_threshold
            if severity == AlertSeverity.CRITICAL
            else self.warning_threshold,
            timestamp=datetime.now(UTC).isoformat(),
        )


# Built-in health checks
#
# S17: a check_fn is the check's own pass/fail gate and MUST implement
# the check's declared warning threshold. A separate, wider threshold
# inside check_fn (the old 5000 ms latency / 0.3 entropy / 0.1
# throughput gates) made the declared warning interval unreachable:
# values between the warning and the check_fn threshold were returned
# healthy. HealthCheck.evaluate then maps the failing value to
# WARNING vs CRITICAL from the declared thresholds, so check_fn only
# has to decide pass/fail at the warning boundary.
def _create_latency_check() -> HealthCheck:
    def check(values: list[float]) -> tuple[bool, float]:
        p95 = statistics.quantiles(values, n=20)[18] if len(values) >= 20 else max(values)
        return p95 < 3000.0, p95  # warning threshold: 3 second p95

    return HealthCheck(
        name="latency_p95",
        metric_name="latency_ms",
        check_fn=check,
        warning_threshold=3000.0,
        critical_threshold=10000.0,
        severity=AlertSeverity.WARNING,
        description="P95 latency exceeds threshold",
    )


def _create_error_rate_check() -> HealthCheck:
    def check(values: list[float]) -> tuple[bool, float]:
        error_rate = sum(1 for v in values if v > 0) / len(values)
        return error_rate < 0.05, error_rate  # 5% error rate threshold

    return HealthCheck(
        name="error_rate",
        metric_name="error_rate",
        check_fn=check,
        warning_threshold=0.05,
        critical_threshold=0.10,
        severity=AlertSeverity.CRITICAL,
        description="Error rate exceeds threshold",
        source_metric="error",
    )


_SCORE_ENTROPY_BIN_COUNT = 10
_SCORE_ENTROPY_EDGES = tuple(
    index / _SCORE_ENTROPY_BIN_COUNT for index in range(1, _SCORE_ENTROPY_BIN_COUNT)
)


def _is_unit_score(value: float) -> bool:
    return 0.0 <= value <= 1.0


def _create_score_distribution_check() -> HealthCheck:
    def check(values: list[float]) -> tuple[bool, float]:
        # Check for suspicious score distributions (too uniform = low entropy)
        # Returns (passed, entropy_ratio) where passed=True means healthy (high entropy)
        values = [value for value in values if _is_unit_score(value)]
        if len(values) < 10:
            return True, 1.0
        # Calculate entropy of score distribution
        hist = [0] * _SCORE_ENTROPY_BIN_COUNT
        for value in values:
            idx = bisect_right(_SCORE_ENTROPY_EDGES, value)
            hist[idx] += 1
        total = sum(hist)
        if total == 0:
            return True, 1.0
        probs = [h / total for h in hist if h > 0]
        entropy = -sum(p * math.log2(p) for p in probs)
        max_entropy = math.log2(len([h for h in hist if h > 0]))
        entropy_ratio = entropy / max_entropy if max_entropy > 0 else 0.0
        # Healthy if entropy_ratio > 0.5 (the declared warning
        # threshold); at or below it the check fails and evaluate()
        # maps the value to WARNING (<= 0.5) or CRITICAL (<= 0.3).
        return entropy_ratio > 0.5, entropy_ratio

    return HealthCheck(
        name="score_distribution_entropy",
        metric_name="score_entropy_ratio",
        check_fn=check,
        warning_threshold=0.5,
        critical_threshold=0.3,
        severity=AlertSeverity.WARNING,
        description="Score distribution entropy too low (suspiciously uniform)",
        source_metric="score",
        inverted=True,
        min_samples=10,
    )


def _create_throughput_check() -> HealthCheck:
    def check(values: list[float]) -> tuple[bool, float]:
        # values are timestamps of requests
        # Calculate requests per second over last window
        now = time.time()
        recent = [v for v in values if now - v < 60 and v <= now]  # Last minute
        throughput = len(recent) / 60.0  # req/s
        # Healthy at or above the declared warning threshold (0.5
        # rps); below it the check fails and evaluate() maps the
        # value to WARNING (< 0.5) or CRITICAL (<= 0.1). A single
        # request is a measurable rate (1/60 rps), not a pass.
        return throughput >= 0.5, throughput

    return HealthCheck(
        name="throughput",
        metric_name="throughput_rps",
        check_fn=check,
        warning_threshold=0.5,
        critical_threshold=0.1,
        severity=AlertSeverity.WARNING,
        source_metric="request_timestamp",
        description="Throughput below threshold",
        # Lower throughput is worse: the direction is inverted.
        inverted=True,
    )


# S18: an observation older than this is stale evidence. It is
# excluded from health evaluation, and a report whose only
# observations are stale is UNKNOWN — never healthy. One hour keeps
# the throughput check's 60 s window, the latency/error checks'
# retained history, and ordinary infrequent-but-live detectors
# inside the fresh window, while a 2000-dated observation is
# unambiguously stale.
HEALTH_OBSERVATION_MAX_AGE_SECONDS = 3600.0
# Tolerance for a metric timestamp slightly in the future (clock skew).
HEALTH_OBSERVATION_FUTURE_TOLERANCE_SECONDS = 60.0


class DetectorHealthMonitor:
    """Monitors detector health with anomaly detection and alerting."""

    def __init__(
        self,
        max_history: int = 10000,
        alert_callback: Callable[[HealthAlert], None] | None = None,
    ):
        """Create a monitor with empty histories.

        Args:
            max_history: Positive bound for each detector's metric series
                and the monitor's shared alert history.
            alert_callback: Optional callback receiving a copy of each
                newly emitted alert synchronously after it is stored.

        Raises:
            ValueError: The history bound is an invalid integer.
        """
        # S19: the history bound must be a real bound — it caps both
        # retained metric points and retained alerts.
        if not isinstance(max_history, int) or isinstance(max_history, bool):
            raise ValueError("max_history must be an integer")
        if max_history < 1:
            raise ValueError("max_history must be at least 1")
        self.max_history = max_history
        self.alert_callback = alert_callback
        self._metrics: dict[str, dict[str, deque]] = defaultdict(lambda: defaultdict(deque))
        self._health_checks: dict[str, list[HealthCheck]] = defaultdict(list)
        self._alerts: list[HealthAlert] = []
        # S19: alert keys currently firing, per detector. An alert is
        # stored (and the callback fired) only on a state transition
        # — when a (check, severity) condition starts firing — not on
        # every re-evaluation while it keeps firing.
        self._active_alert_keys: dict[str, set[tuple[str, AlertSeverity]]] = defaultdict(set)
        self._lock = asyncio.Lock()

        # Register default health checks
        self._register_default_checks()

    def _register_default_checks(self) -> None:
        """Register default health checks for all detectors."""
        # These will be added per-detector when first metric is recorded
        pass

    def _ensure_detector_checks(self, detector_id: str) -> None:
        if detector_id not in self._health_checks:
            self._health_checks[detector_id] = [
                _create_latency_check(),
                _create_error_rate_check(),
                _create_score_distribution_check(),
                _create_throughput_check(),
            ]

    @staticmethod
    def _parse_metric_timestamp(timestamp: str) -> datetime | None:
        """Parse a metric timestamp to an aware UTC datetime, or None."""
        try:
            parsed = datetime.fromisoformat(timestamp.replace("Z", "+00:00"))
        except (ValueError, TypeError, AttributeError):
            return None
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=UTC)
        return parsed.astimezone(UTC)

    @classmethod
    def _observation_time(cls, timestamp: str | datetime | None) -> datetime:
        if timestamp is None:
            return datetime.now(UTC)
        if isinstance(timestamp, datetime):
            if timestamp.tzinfo is None:
                timestamp = timestamp.replace(tzinfo=UTC)
            return timestamp.astimezone(UTC)
        if isinstance(timestamp, str):
            parsed = cls._parse_metric_timestamp(timestamp)
            if parsed is None:
                raise ValueError(f"unparseable metric timestamp: {timestamp!r}")
            return parsed
        raise ValueError("timestamp must be an ISO string or datetime")

    def _fresh_values(
        self, detector_id: str, source_metric: str, *, now: datetime | None = None
    ) -> list[float]:
        """Fresh, finite values for one check's source series (S18).

        Stale observations (older than
        ``HEALTH_OBSERVATION_MAX_AGE_SECONDS``), unparseable
        timestamps, and nonfinite values are excluded: they are not
        evidence, and must never make a report healthy.
        The score entropy check uses observations on the unit scale.
        """
        now = now or datetime.now(UTC)
        values: list[float] = []
        for metric in self._metrics.get(detector_id, {}).get(source_metric, []):
            if not math.isfinite(metric.value):
                continue
            if source_metric == "score" and not _is_unit_score(metric.value):
                continue
            observed_at = self._parse_metric_timestamp(metric.timestamp)
            if observed_at is None:
                continue
            age = (now - observed_at).total_seconds()
            if age > HEALTH_OBSERVATION_MAX_AGE_SECONDS:
                continue
            if age < -HEALTH_OBSERVATION_FUTURE_TOLERANCE_SECONDS:
                continue
            values.append(metric.value)
        return values

    def _checks_without_fresh_data(
        self, detector_id: str, *, now: datetime | None = None
    ) -> list[str]:
        """Names of registered checks with no fresh, sufficient data."""
        now = now or datetime.now(UTC)
        missing: list[str] = []
        for check in self._health_checks.get(detector_id, []):
            if (
                len(self._fresh_values(detector_id, check.source_metric, now=now))
                < check.min_samples
            ):
                missing.append(check.name)
        return missing

    def record_metric(
        self,
        detector_id: str,
        metric_name: str,
        value: float,
        unit: str = "",
        metadata: dict[str, Any] | None = None,
        timestamp: str | datetime | None = None,
    ) -> None:
        """Record a metric value for a detector.

        Args:
            detector_id: Identifier for the measured detector.
            metric_name: Name of the series to update.
            value: Finite measurement. Latency must be nonnegative.
            unit: Unit recorded alongside the measurement.
            metadata: Optional additional fields copied into the observation.
            timestamp: Observation time as a datetime or ISO-8601 string.
                Defaults to the current UTC time. Naive times are read as UTC.

        Raises:
            ValueError: The measurement or timestamp is invalid.
        """
        self._record_measurements(
            detector_id, [(metric_name, value, unit)], timestamp=timestamp, metadata=metadata
        )

    def _record_measurements(
        self,
        detector_id: str,
        measurements: Sequence[tuple[str, float, str]],
        *,
        timestamp: str | datetime | None,
        metadata: dict[str, Any] | None = None,
    ) -> None:
        for metric_name, value, _ in measurements:
            if not isinstance(value, (int, float)) or isinstance(value, bool):
                raise ValueError(f"metric {metric_name!r} value must be a number")
            try:
                finite = math.isfinite(value)
            except OverflowError as exc:
                raise ValueError(f"metric {metric_name!r} value must be finite") from exc
            if not finite:
                raise ValueError(f"metric {metric_name!r} value must be finite")
            if metric_name == "latency_ms" and value < 0:
                raise ValueError("latency_ms must be non-negative")

        observed_at = self._observation_time(timestamp).isoformat()
        readings = [
            HealthMetric(
                name=metric_name,
                value=value,
                unit=unit,
                timestamp=observed_at,
                detector_id=detector_id,
                metadata=deepcopy(metadata) if metadata else {},
            )
            for metric_name, value, unit in measurements
        ]
        for reading in readings:
            series = self._metrics[detector_id][reading.name]
            series.append(reading)
            if len(series) > self.max_history:
                series.popleft()

        self._evaluate_health_checks(detector_id)

    def record_latency(
        self,
        detector_id: str,
        latency_ms: float,
        timestamp: str | datetime | None = None,
    ) -> None:
        """Record one latency measurement.

        Args:
            detector_id: Identifier for the measured detector.
            latency_ms: Nonnegative latency in milliseconds.
            timestamp: Observation time with the same rules as :meth:`record_metric`.
        """
        self.record_metric(detector_id, "latency_ms", latency_ms, "ms", timestamp=timestamp)

    def record_error(
        self,
        detector_id: str,
        is_error: bool,
        timestamp: str | datetime | None = None,
    ) -> None:
        """Record the outcome of one call for the error-rate check.

        Args:
            detector_id: Identifier for the measured detector.
            is_error: Whether the call failed. Record success and failure alike.
            timestamp: Observation time with the same rules as :meth:`record_metric`.
        """
        self.record_metric(
            detector_id, "error", 1.0 if is_error else 0.0, "count", timestamp=timestamp
        )

    def record_score(
        self,
        detector_id: str,
        score: float,
        timestamp: str | datetime | None = None,
    ) -> None:
        """Record a detector score for inspection and operational checks.

        Args:
            detector_id: Identifier for the measured detector.
            score: Finite score. The entropy check uses scores from zero to
                one, inclusive. Scores on other scales remain in the report.
            timestamp: Observation time as a datetime or ISO-8601 string.
                Defaults to the current UTC time.
        """
        self.record_metric(detector_id, "score", score, "ratio", timestamp=timestamp)

    def record_request(self, detector_id: str, timestamp: str | datetime | None = None) -> None:
        """Record one request for throughput measurements.

        Args:
            detector_id: Identifier for the detector that handled the request.
            timestamp: Request time as a datetime or ISO-8601 string. Defaults
                to the current UTC time. Naive times are read as UTC.

        Raises:
            ValueError: The supplied timestamp is invalid.
        """
        observed_at = self._observation_time(timestamp)
        self.record_metric(
            detector_id,
            "request_timestamp",
            observed_at.timestamp(),
            "timestamp",
            timestamp=observed_at,
        )

    def _append_alert(self, alert: HealthAlert) -> None:
        """Store one alert, bounding history at ``max_history`` (S19)."""
        self._alerts.append(alert)
        if len(self._alerts) > self.max_history:
            del self._alerts[: len(self._alerts) - self.max_history]

    def _evaluate_health_checks(self, detector_id: str) -> None:
        self._ensure_detector_checks(detector_id)
        emitted: list[HealthAlert] = []

        for check in self._health_checks[detector_id]:
            values = self._fresh_values(detector_id, check.source_metric)
            active = self._active_alert_keys[detector_id]
            if len(values) < check.min_samples:
                # No evidence for this check: it neither fires nor
                # counts as passed. Clear any firing state it had.
                active.difference_update({key for key in active if key[0] == check.name})
                continue

            alert = check.evaluate(values, detector_id=detector_id)
            if alert:
                # S19: store and notify only on a state transition —
                # a (check, severity) condition starting to fire.
                # Re-evaluating the same sustained condition (or an
                # unrelated metric update) appends nothing. A severity
                # change replaces the check's active key, so a later
                # return to the old severity alerts again.
                key = (check.name, alert.severity)
                if key not in active:
                    active.difference_update({k for k in active if k[0] == check.name})
                    active.add(key)
                    self._append_alert(alert)
                    emitted.append(alert)
            else:
                active.difference_update({key for key in active if key[0] == check.name})

        for alert in emitted:
            if self.alert_callback:
                self.alert_callback(alert._copy())

    def get_report(self, detector_id: str) -> DetectorHealthReport:
        """Take a snapshot of a detector's operational health.

        Args:
            detector_id: Identifier for the detector to inspect.

        Returns:
            A report with the current state and copies of retained observations
            and alerts. Its metadata records the latest observation time when
            available and names checks without sufficient fresh data.
        """
        now = datetime.now(UTC)
        state, score = self._compute_overall_health(detector_id, now=now)
        report = DetectorHealthReport(
            detector_id=detector_id,
            overall_state=state,
            health_score=score,
            last_updated=now.isoformat(),
        )
        report.metrics = {
            name: [
                replace(metric, metadata=deepcopy(metric.metadata) if metric.metadata else {})
                for metric in series
            ]
            for name, series in self._metrics.get(detector_id, {}).items()
        }
        report.alerts = [
            alert._copy() for alert in self._alerts if alert.detector_id == detector_id
        ]
        all_metrics = [m for series in report.metrics.values() for m in series]
        if all_metrics:
            latest = max(
                all_metrics,
                key=lambda m: (
                    self._parse_metric_timestamp(m.timestamp) or datetime.min.replace(tzinfo=UTC)
                ),
            )
            report.last_updated = latest.timestamp
            report.metadata["last_observation_at"] = latest.timestamp
        else:
            report.metadata["last_observation_at"] = None
        report.metadata["checks_without_fresh_data"] = self._checks_without_fresh_data(
            detector_id, now=now
        )

        return report

    def _compute_overall_health(
        self, detector_id: str, *, now: datetime | None = None
    ) -> tuple[HealthState, float]:
        """Compute overall health state and score.

        Evaluates the checks for state/scoring only — it must not append to
        ``self._alerts``. ``_evaluate_health_checks`` is the single place that
        records alerts; re-firing here on every report call would duplicate
        them indefinitely. Only fresh values count (S18); a check with
        fewer than its minimum samples contributes no evidence and is
        not counted as passed.
        """
        checks = self._health_checks.get(detector_id, [])
        if not checks:
            return HealthState.UNKNOWN, 0.0

        now = now or datetime.now(UTC)
        critical_count = 0
        warning_count = 0
        total_checks = 0

        for check in checks:
            values = self._fresh_values(detector_id, check.source_metric, now=now)
            if len(values) < check.min_samples:
                continue
            total_checks += 1
            alert = check.evaluate(values, detector_id=detector_id)
            if alert:
                if alert.severity == AlertSeverity.CRITICAL:
                    critical_count += 1
                elif alert.severity == AlertSeverity.WARNING:
                    warning_count += 1

        if total_checks == 0:
            return HealthState.UNKNOWN, 0.0

        if critical_count > 0:
            return HealthState.CRITICAL, max(0.0, 1.0 - (critical_count / total_checks) * 0.8)
        elif warning_count > 0:
            return HealthState.DEGRADED, max(0.5, 1.0 - (warning_count / total_checks) * 0.5)
        else:
            return HealthState.HEALTHY, 1.0

    def get_all_alerts(self, since: datetime | None = None) -> list[HealthAlert]:
        """Read retained alerts in emission order.

        Args:
            since: Inclusive cutoff. Naive times are read as UTC.

        Returns:
            Copies of retained alerts at or after the cutoff, or copies of all
            retained alerts when the cutoff is omitted.
        """
        if since is None:
            return [alert._copy() for alert in self._alerts]
        cutoff = self._observation_time(since)
        return [
            alert._copy()
            for alert in self._alerts
            if (emitted_at := self._parse_metric_timestamp(alert.timestamp)) is not None
            and emitted_at >= cutoff
        ]

    def clear_alerts(self, detector_id: str | None = None) -> int:
        """Clear retained alerts and active alert markers.

        Args:
            detector_id: Detector whose alerts to clear. An omitted or empty
                identifier clears all detectors.

        Returns:
            Number of retained alerts removed.
        """
        if detector_id:
            before = len(self._alerts)
            self._alerts = [a for a in self._alerts if a.detector_id != detector_id]
            self._active_alert_keys.pop(detector_id, None)
            return before - len(self._alerts)
        else:
            count = len(self._alerts)
            self._alerts.clear()
            self._active_alert_keys.clear()
            return count


class HighLevelDetectorHealthMonitor:
    """High-level detector health monitor with orchestration integration."""

    def __init__(
        self,
        max_history: int = 10000,
        alert_callback: Callable[[HealthAlert], None] | None = None,
    ):
        """Create a monitor for complete detector calls.

        Args:
            max_history: Positive bound for each detector's metric series
                and the monitor's shared alert history.
            alert_callback: Optional callback receiving a copy of each
                newly emitted alert synchronously after it is stored.

        Raises:
            ValueError: The history bound is an invalid integer.
        """
        self.monitor = DetectorHealthMonitor(max_history, alert_callback)

    def record_detector_result(
        self,
        detector_id: str,
        latency_ms: float,
        score: float | None = None,
        verdict: str | None = None,
        is_error: bool = False,
    ) -> None:
        """Record all measurements for one detector call before checking health.

        Args:
            detector_id: Identifier for the measured detector.
            latency_ms: Nonnegative latency in milliseconds.
            score: Optional finite score returned by the detector.
            verdict: Optional adapter verdict accepted for caller compatibility.
            is_error: Whether the call failed. Both outcomes count toward the
                error rate.

        Raises:
            ValueError: A measurement is invalid. The result is discarded.

        Alert callbacks run after the measurements and alerts have been
        recorded. Callback exceptions propagate to the caller.
        """
        observed_at = datetime.now(UTC)
        measurements = [("latency_ms", latency_ms, "ms")]
        if score is not None:
            measurements.append(("score", score, "ratio"))
        measurements.append(("error", 1.0 if is_error else 0.0, "count"))
        measurements.append(("request_timestamp", observed_at.timestamp(), "timestamp"))
        self.monitor._record_measurements(detector_id, measurements, timestamp=observed_at)

    def get_detector_health(self, detector_id: str) -> DetectorHealthReport:
        """Read an operational health snapshot.

        Args:
            detector_id: Identifier for the detector to inspect.

        Returns:
            Current state, measurements, and retained alerts for the detector.
        """
        return self.monitor.get_report(detector_id)

    def get_all_health(self) -> dict[str, DetectorHealthReport]:
        """Read health snapshots for the detectors known to the monitor.

        Returns:
            A mapping from detector IDs to operational health reports.
        """
        all_ids = set(self.monitor._metrics.keys()) | set(self.monitor._health_checks.keys())
        return {d: self.monitor.get_report(d) for d in all_ids}

    def get_alerts(self, since: datetime | None = None) -> list[HealthAlert]:
        """Read retained alerts in emission order.

        Args:
            since: Inclusive alert time cutoff. Naive times are read as UTC.

        Returns:
            Alerts at or after the cutoff, or all alerts when it is omitted.
        """
        return self.monitor.get_all_alerts(since)

    def check_detector_health(self, detector_id: str) -> tuple[HealthState, float]:
        """Read the current operational health state and score.

        Args:
            detector_id: Identifier for the detector to assess.

        Returns:
            The state and operational health score, in that order.
        """
        return self.monitor._compute_overall_health(detector_id)


def create_health_monitor(
    max_history: int = 10000,
    alert_callback: Callable[[HealthAlert], None] | None = None,
) -> DetectorHealthMonitor:
    """Create a monitor for individual detector measurements.

    Args:
        max_history: Positive limit for each metric series and alert history.
        alert_callback: Optional callback receiving each newly emitted alert.

    Returns:
        A new monitor with empty histories.
    """
    return DetectorHealthMonitor(max_history=max_history, alert_callback=alert_callback)


def create_detector_health_monitor(
    max_history: int = 10000,
    alert_callback: Callable[[HealthAlert], None] | None = None,
) -> HighLevelDetectorHealthMonitor:
    """Create a monitor that records complete detector results.

    Args:
        max_history: Positive limit for each metric series and alert history.
        alert_callback: Optional callback receiving each newly emitted alert.

    Returns:
        A new result monitor with empty histories.
    """
    return HighLevelDetectorHealthMonitor(max_history=max_history, alert_callback=alert_callback)
