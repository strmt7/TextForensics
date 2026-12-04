"""Versioned validation-evidence registry and input-conditioned coverage.

This module is the heart of the TextForensics audit layer. It answers a
different question from a detector: *which validation evidence covers this
exact input regime, for this exact detector version?*

Design rules
------------
* Evidence is immutable-by-ID and carries a reproducible artifact reference.
* A missing or stale artifact is never silently upgraded to ``supported``.
* Sample-size thresholds and confidence intervals are required for
  ``supported`` states. Aggregate accuracy alone is not enough.
* Input conditions that cannot be observed (editing regime, generator,
  human population) are ``unknown`` unless declared.
* The registry is untrusted input. Loading verifies the registry hash and
  all field invariants before use.

Support-eligibility model (audit W2, CORE-01)
---------------------------------------------
Whether a record may establish ``supported`` is decided by ONE predicate,
:func:`check_record_eligibility`, applied identically by V2 coverage
(:func:`assess_detector_coverage`), the U1/V3 engine
(:mod:`textforensics.validation`) and the mixed-origin segment bar
(:mod:`textforensics.mixed_origin`). A record is eligible only when ALL
of these hold:

* exact identity — the record's ``detector_id`` and ``detector_version``
  equal the caller's :class:`InferenceIdentity` exactly (a stored
  wildcard ``"*"`` version never matches a versioned query, and
  :meth:`EvidenceRegistry.records_for` no longer treats ``"*"`` as a
  match); when the identity carries a ``calibration_id`` the record must
  list it; when it carries a ``regime`` some slice must declare it;
* approved held-out role — ``benchmark.split`` is in
  :data:`APPROVED_HELD_OUT_SPLITS` (``test`` / ``heldout`` / ``held-out``).
  A ``train`` / ``fit`` / selection split is not held-out evidence;
* contamination state — the caller supplies a :class:`DisjointnessProof`
  (Worker B's proof type) with status ``"verified"``, zero sample
  overlap, group overlap evaluated and zero (a sample-only proof,
  ``group_overlap_count == -1``, never confers held-out eligibility),
  and an ``evaluation_hash`` equal to the record's benchmark fingerprint.
  No proof, or any other status, means the contamination state is
  unknown and the record is ineligible;
* applicable conditions — per slice, via :meth:`SliceConditions.matches`
  (a slice whose editing regime does not cover the input cannot support
  the editing dimension, and an inapplicable slice never supports);
* freshness — the run and evaluation have occurred, and the evaluation
  age is at most ``max_age_days``;
* sufficient samples — at least one slice with ``n_human >= 100`` and
  ``n_ai >= 100``. The floor is 100/100: the Wilson 95% upper bound for
  zero observed false positives is ``z^2 / (n + z^2)`` — 0.0714 at n=50
  (above the 0.05 FPR ceiling, so even perfect performance could not
  support) and 0.0370 at n=100 (below the ceiling). The project
  requires 100 per class. For zero flags, the mathematical minimum
  that clears the 0.05 ceiling is 73 independent human observations;
* resolved artifact integrity — the caller supplies an artifact
  verification (see :meth:`EvidenceRegistry.verify_artifacts`) whose row
  for the record is ``ok``. Unverified artifacts are never promoted.

Trust policy (caller-supplied vs verified records): a record that is
present in a registry but fails any eligibility check is preserved as
``partial`` / ``unknown`` evidence — visible, citable, never deleted —
and its ineligibility reasons are recorded on the capped dimension's
limitations. It can never raise a dimension to ``supported``. There is
no silent conversion of old artifacts into verified evidence: a record
sealed before this model existed is judged by the same predicate, and
only passes if its own fields satisfy it.

Identity components the v1 record schema cannot carry (``provider``,
``model``, ``config_hash``, ``native_score_semantics``) are reported in
:attr:`EligibilityVerdict.unbound_identity_fields` whenever the caller
supplies them: the record does not attest them, and the gap is disclosed
on supported dimensions rather than assumed. Binding those components
requires a record schema that carries them (a later schema version, not
a silent reinterpretation of v1 records).

Required slices for human-FPR support (audit W2, CORE-02): every
applicable slice of an eligible record is a required slice. Support
requires every required slice to carry an FPR confidence interval whose
upper bound meets the ceiling; the reported statistic is the WORST
(largest) upper bound across required slices, never the best (``min``).
See :func:`assess_detector_coverage` and the V3 engine for the
cross-record veto rule.

The module has no third-party dependencies.
"""

from __future__ import annotations

import hashlib
import json
import math
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path, PurePosixPath
from types import MappingProxyType
from typing import Any

from .atomic_io import atomic_write_text
from .conditions import EDITING_REGIMES, HUMAN_THEN_MACHINE_EDITED, InputConditions

EVIDENCE_SCHEMA = "textforensics.validation-evidence/v1"
REGISTRY_SCHEMA = "textforensics.evidence-registry/v1"
ASSESSMENT_V1 = "textforensics.evidence-assessment/v1"
ASSESSMENT_V2 = "textforensics.evidence-assessment/v2"

TRUST_STATES = ("supported", "partial", "unknown", "out_of_scope")
_STATE_RANK = {"out_of_scope": 0, "unknown": 1, "partial": 2, "supported": 3}

MIN_HUMAN_SAMPLES = 100
MIN_AI_SAMPLES = 100
DEFAULT_MAX_AGE_DAYS = 365
DEFAULT_FPR_CEILING = 0.05

#: Benchmark splits that count as approved held-out roles (CORE-01).
#: Only a final held-out evaluation split may establish support. ``test``
#: is the canonical held-out role; ``heldout`` / ``held-out`` are the
#: accepted spellings of the same role. ``train``, ``fit``, ``dev``,
#: ``validation`` and selection splits are never held-out evidence: a
#: threshold/selection split was used to choose the operating point, so
#: performance on it is not generalisation evidence.
APPROVED_HELD_OUT_SPLITS = frozenset({"test", "heldout", "held-out"})

ALLOWED_METRICS = frozenset(
    {
        "accuracy",
        "auprc",
        "auroc",
        "brier",
        "ece",
        "fpr",
        "precision",
        "specificity",
        "tpr",
    }
)

ALLOWED_EDITING_REGIMES = EDITING_REGIMES - {"unknown"} | {"*"}

ALLOWED_GENERATOR_SCOPES = frozenset({"single", "multi", "representative", "unknown"})


class EvidenceError(ValueError):
    """Raised when evidence or registry data violates the public contract."""


class EvidenceArtifactError(EvidenceError):
    """A referenced local measurement could not be verified against its registry."""


# ---------------------------------------------------------------------------
# Primitive helpers
# ---------------------------------------------------------------------------


def _require_object(value: Any, field_name: str) -> Mapping[str, Any]:
    if not isinstance(value, Mapping):
        raise EvidenceError(f"{field_name} must be an object.")
    return value


def _require_array(value: Any, field_name: str) -> tuple[Any, ...]:
    if not isinstance(value, (list, tuple)):
        raise EvidenceError(f"{field_name} must be an array.")
    return tuple(value)


def _require_nonempty_string(value: Any, field_name: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise EvidenceError(f"{field_name} must be a non-empty string.")
    return value.strip()


def _require_hex(value: Any, field_name: str, *, lengths: tuple[int, ...] = (64,)) -> str:
    text = _require_nonempty_string(value, field_name)
    if len(text) not in lengths or any(char not in "0123456789abcdef" for char in text):
        expected = " or ".join(str(length) for length in lengths)
        raise EvidenceError(f"{field_name} must be {expected} lowercase hex characters.")
    return text


def _require_number(value: Any, field_name: str, *, minimum: float | None = None) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise EvidenceError(f"{field_name} must be a finite number.")
    number = float(value)
    if not math.isfinite(number):
        raise EvidenceError(f"{field_name} must be finite.")
    if minimum is not None and number < minimum:
        raise EvidenceError(f"{field_name} must be >= {minimum}.")
    return number


def _require_int(value: Any, field_name: str, *, minimum: int = 0) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise EvidenceError(f"{field_name} must be an integer.")
    if value < minimum:
        raise EvidenceError(f"{field_name} must be >= {minimum}.")
    return value


def _as_utc(value: datetime) -> datetime:
    """Normalize an assessment instant, interpreting naive values in UTC."""
    if value.utcoffset() is None:
        return value.replace(tzinfo=UTC)
    return value.astimezone(UTC)


def _parse_iso8601(value: Any, field_name: str) -> datetime:
    text = _require_nonempty_string(value, field_name)
    try:
        return _as_utc(datetime.fromisoformat(text.replace("Z", "+00:00")))
    except ValueError as exc:
        raise EvidenceError(f"{field_name} must be an ISO-8601 timestamp.") from exc
    except OverflowError as exc:
        raise EvidenceError(f"{field_name} must represent a UTC timestamp.") from exc


def _now_utc() -> datetime:
    return datetime.now(UTC)


def _coerce_now(now: datetime | str | None) -> datetime:
    if now is None:
        return _now_utc()
    if isinstance(now, str):
        return _parse_iso8601(now, "now")
    if not isinstance(now, datetime):
        raise EvidenceError("now must be an ISO-8601 datetime string or a datetime.")
    try:
        return _as_utc(now)
    except OverflowError as exc:
        raise EvidenceError("now must represent a UTC timestamp.") from exc


def _safe_relative_path(value: Any, field_name: str) -> str:
    text = _require_nonempty_string(value, field_name).replace("\\", "/")
    path = PurePosixPath(text)
    if path.is_absolute() or ".." in path.parts or (len(path.parts) > 0 and ":" in path.parts[0]):
        raise EvidenceError(f"{field_name} must be a portable relative path.")
    return path.as_posix()


def sha256_file(path: str | Path) -> str:
    """Hash a local evidence artifact.

    Args:
        path: File to read in binary mode.

    Returns:
        The lowercase hexadecimal SHA-256 digest.

    Raises:
        OSError: The file could not be opened or read.
    """
    digest = hashlib.sha256()
    with Path(path).open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def canonical_json_bytes(payload: Any) -> bytes:
    """Encode evidence data as deterministic UTF-8 JSON.

    Args:
        payload: A JSON-serializable value, using string keys for objects.

    Returns:
        Compact JSON bytes with sorted object keys.

    Raises:
        TypeError: A value cannot be serialized as JSON.
        ValueError: A number is nonfinite, or the input has a cyclic reference.
    """
    return json.dumps(
        payload,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
        allow_nan=False,
    ).encode("utf-8")


def _sha256_payload(payload: Any) -> str:
    return hashlib.sha256(canonical_json_bytes(payload)).hexdigest()


# ---------------------------------------------------------------------------
# Metrics and slices
# ---------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class MetricEstimate:
    """A bounded metric with an optional confidence interval."""

    value: float
    n: int
    ci_lower: float | None = None
    ci_upper: float | None = None
    method: str | None = None

    def __post_init__(self) -> None:
        value = _require_number(self.value, "metric.value")
        if not 0.0 <= value <= 1.0:
            raise EvidenceError("metric.value must be between 0 and 1.")
        _require_int(self.n, "metric.n", minimum=1)
        if self.ci_lower is not None:
            _require_number(self.ci_lower, "metric.ci_lower")
            if not 0.0 <= self.ci_lower <= 1.0:
                raise EvidenceError("metric.ci_lower must be between 0 and 1.")
        if self.ci_upper is not None:
            _require_number(self.ci_upper, "metric.ci_upper")
            if not 0.0 <= self.ci_upper <= 1.0:
                raise EvidenceError("metric.ci_upper must be between 0 and 1.")
        if (self.ci_lower is None) != (self.ci_upper is None):
            raise EvidenceError("metric confidence interval requires both bounds.")
        if self.ci_lower is not None and self.ci_upper is not None:
            if self.ci_lower > self.ci_upper:
                raise EvidenceError("metric.ci_lower must not exceed metric.ci_upper.")
            if not self.ci_lower <= value <= self.ci_upper:
                raise EvidenceError("metric value must lie inside its confidence interval.")
        if self.method is not None and (
            not isinstance(self.method, str) or not self.method.strip()
        ):
            raise EvidenceError("metric.method must be a non-empty string or null.")

    @property
    def has_ci(self) -> bool:
        """Indicate whether the estimate includes both confidence bounds.

        Returns:
            Whether both confidence interval bounds are present.
        """
        return self.ci_lower is not None and self.ci_upper is not None

    def to_dict(self) -> dict[str, Any]:
        """Serialize the estimate and its sample count.

        Returns:
            The metric value, observation count, and optional confidence
            bounds and measurement method.
        """
        return {
            "value": self.value,
            "n": self.n,
            "ci_lower": self.ci_lower,
            "ci_upper": self.ci_upper,
            "method": self.method,
        }

    @classmethod
    def from_dict(cls, payload: Mapping[str, Any]) -> MetricEstimate:
        """Read a bounded estimate from an evidence record.

        Args:
            payload: Metric value in [0, 1], positive sample count, and
                optional method and pair of confidence bounds. The bounds
                must contain the metric value.

        Returns:
            The validated metric estimate.

        Raises:
            EvidenceError: The estimate, sample count, or bounds are invalid.
        """
        _require_object(payload, "metric")
        return cls(
            value=payload.get("value"),
            n=payload.get("n"),
            ci_lower=payload.get("ci_lower"),
            ci_upper=payload.get("ci_upper"),
            method=payload.get("method"),
        )


@dataclass(frozen=True, slots=True)
class SliceMatch:
    """The result of matching an input condition against a slice."""

    language: str
    length: str
    domain: str
    editing: str
    applicable: bool
    reasons: tuple[str, ...] = ()

    def to_dict(self) -> dict[str, Any]:
        """Serialize the match between input conditions and an evidence slice.

        Returns:
            The per-condition outcomes, applicability flag, and reasons.
        """
        return {
            "language": self.language,
            "length": self.length,
            "domain": self.domain,
            "editing": self.editing,
            "applicable": self.applicable,
            "reasons": list(self.reasons),
        }


@dataclass(frozen=True, slots=True)
class SliceConditions:
    """The conditions under which one validation slice applies."""

    languages: tuple[str, ...]
    domains: tuple[str, ...]
    editing_regimes: tuple[str, ...]
    min_words: int | None = None
    max_words: int | None = None
    generators: tuple[str, ...] = ()
    generator_scope: str = "unknown"
    human_populations: tuple[str, ...] = ()
    notes: str | None = None

    def __post_init__(self) -> None:
        for name in ("languages", "domains", "editing_regimes", "generators", "human_populations"):
            object.__setattr__(self, name, _require_array(getattr(self, name), f"slice {name}"))
        if not self.languages:
            raise EvidenceError("slice conditions require at least one language.")
        if not self.domains:
            raise EvidenceError("slice conditions require at least one domain.")
        if not self.editing_regimes:
            raise EvidenceError("slice conditions require at least one editing regime.")
        for language in self.languages:
            _require_nonempty_string(language, "slice language")
        for domain in self.domains:
            _require_nonempty_string(domain, "slice domain")
        for regime in self.editing_regimes:
            if not isinstance(regime, str) or regime not in ALLOWED_EDITING_REGIMES:
                raise EvidenceError(f"Unsupported editing regime: {regime!r}.")
        if self.min_words is not None:
            _require_int(self.min_words, "slice min_words")
        if self.max_words is not None:
            _require_int(self.max_words, "slice max_words")
        if (
            self.min_words is not None
            and self.max_words is not None
            and self.min_words > self.max_words
        ):
            raise EvidenceError("slice min_words must not exceed max_words.")
        for generator in self.generators:
            _require_nonempty_string(generator, "slice generator")
        if (
            not isinstance(self.generator_scope, str)
            or self.generator_scope not in ALLOWED_GENERATOR_SCOPES
        ):
            raise EvidenceError(f"Unsupported generator_scope: {self.generator_scope!r}.")
        for population in self.human_populations:
            _require_nonempty_string(population, "slice human population")
        if self.notes is not None and (not isinstance(self.notes, str)):
            raise EvidenceError("slice notes must be a string or null.")

    def _covers_editing_regime(self, regime: str) -> bool:
        # Older wildcard slices did not attest this newly explicit direction.
        return regime in self.editing_regimes or (
            regime != HUMAN_THEN_MACHINE_EDITED and "*" in self.editing_regimes
        )

    def matches(self, conditions: InputConditions) -> SliceMatch:
        """Compare input language, length, domain, and editing regime.

        Args:
            conditions: Input conditions with their effective labels and
                measured word count.

        Returns:
            The outcome and reasons for each checked condition. The slice
            remains applicable unless language or length explicitly differs.
        """
        reasons: list[str] = []

        language = "unknown"
        effective_language = conditions.effective_language
        if effective_language == "und":
            reasons.append("input language is unknown or low confidence")
        elif "*" in self.languages or effective_language in self.languages:
            language = "match"
        else:
            language = "mismatch"
            reasons.append("input language is not in the slice languages")

        length = "match"
        if self.min_words is not None and conditions.word_count < self.min_words:
            length = "mismatch"
            reasons.append("input is shorter than the slice minimum")
        if self.max_words is not None and conditions.word_count > self.max_words:
            length = "mismatch"
            reasons.append("input is longer than the slice maximum")

        domain = "unknown"
        effective_domain = conditions.effective_domain
        if effective_domain == "unknown":
            reasons.append("input domain is unknown or low confidence")
        elif "*" in self.domains or effective_domain in self.domains:
            domain = "match"
        else:
            domain = "mismatch"
            reasons.append("input domain is not in the slice domains")

        editing = "unknown"
        effective_editing = conditions.effective_editing_regime
        if effective_editing == "unknown":
            reasons.append("input editing regime is undeclared")
        elif self._covers_editing_regime(effective_editing):
            editing = "match"
        else:
            editing = "mismatch"
            reasons.append("input editing regime is not in the slice regimes")

        applicable = language != "mismatch" and length != "mismatch"
        return SliceMatch(
            language=language,
            length=length,
            domain=domain,
            editing=editing,
            applicable=applicable,
            reasons=tuple(reasons),
        )

    def to_dict(self) -> dict[str, Any]:
        """Serialize the conditions declared by an evidence slice.

        Returns:
            Languages, domains, editing regimes, word bounds, generator
            and population labels, and optional notes.
        """
        return {
            "languages": list(self.languages),
            "domains": list(self.domains),
            "editing_regimes": list(self.editing_regimes),
            "min_words": self.min_words,
            "max_words": self.max_words,
            "generators": list(self.generators),
            "generator_scope": self.generator_scope,
            "human_populations": list(self.human_populations),
            "notes": self.notes,
        }

    @classmethod
    def from_dict(cls, payload: Mapping[str, Any]) -> SliceConditions:
        """Read the declared conditions for an evidence slice.

        Args:
            payload: Languages, domains, and editing regimes, with optional
                word bounds, generator and population labels, and notes.

        Returns:
            The validated slice conditions.

        Raises:
            EvidenceError: The condition fields are invalid.
        """
        _require_object(payload, "slice conditions")
        return cls(
            languages=payload.get("languages"),
            domains=payload.get("domains"),
            editing_regimes=payload.get("editing_regimes"),
            min_words=payload.get("min_words"),
            max_words=payload.get("max_words"),
            generators=payload.get("generators", ()),
            generator_scope=payload.get("generator_scope", "unknown"),
            human_populations=payload.get("human_populations", ()),
            notes=payload.get("notes"),
        )


@dataclass(frozen=True, slots=True)
class ValidationSlice:
    """One benchmark slice for one detector version."""

    slice_id: str
    conditions: SliceConditions
    n_human: int
    n_ai: int
    metrics: Mapping[str, MetricEstimate]
    threshold: float | None = None
    calibration_id: str | None = None
    limitations: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        _require_nonempty_string(self.slice_id, "slice_id")
        if not isinstance(self.conditions, SliceConditions):
            raise EvidenceError("slice conditions must be a SliceConditions.")
        _require_int(self.n_human, "n_human")
        _require_int(self.n_ai, "n_ai")
        if self.n_human + self.n_ai <= 0:
            raise EvidenceError("slice must contain at least one sample.")
        if self.threshold is not None:
            _require_number(self.threshold, "threshold")
        if self.calibration_id is not None:
            _require_nonempty_string(self.calibration_id, "calibration_id")
        metrics = _require_object(self.metrics, "metrics")
        object.__setattr__(self, "metrics", MappingProxyType(dict(metrics)))
        object.__setattr__(
            self, "limitations", _require_array(self.limitations, "slice limitations")
        )
        for name, metric in self.metrics.items():
            if name not in ALLOWED_METRICS:
                raise EvidenceError(f"Unsupported metric: {name!r}.")
            if not isinstance(metric, MetricEstimate):
                raise EvidenceError(f"metric {name!r} must be a MetricEstimate.")
        if "fpr" in self.metrics and self.threshold is None:
            raise EvidenceError("fpr requires an explicit threshold.")
        if "tpr" in self.metrics and self.threshold is None:
            raise EvidenceError("tpr requires an explicit threshold.")
        if "fpr" in self.metrics and self.metrics["fpr"].n > self.n_human:
            raise EvidenceError("fpr sample count cannot exceed n_human.")
        if "tpr" in self.metrics and self.metrics["tpr"].n > self.n_ai:
            raise EvidenceError("tpr sample count cannot exceed n_ai.")
        for limitation in self.limitations:
            _require_nonempty_string(limitation, "slice limitation")

    @property
    def total_samples(self) -> int:
        """Return the combined human and AI sample count.

        Returns:
            The sum of human and AI sample counts.
        """
        return self.n_human + self.n_ai

    @property
    def adequate_samples(self) -> bool:
        """Indicate whether both cohorts meet their minimum sample counts.

        Returns:
            Whether both classes meet the declared sample floors.
        """
        return self.n_human >= MIN_HUMAN_SAMPLES and self.n_ai >= MIN_AI_SAMPLES

    def metric(self, name: str) -> MetricEstimate | None:
        """Look up one recorded metric by its exact name.

        Args:
            name: Metric key used by the evidence registry.

        Returns:
            The estimate if the slice has that metric, otherwise ``None``.
        """
        return self.metrics.get(name)

    def to_dict(self) -> dict[str, Any]:
        """Serialize a measured slice for one detector version.

        Returns:
            The conditions, cohort counts, metrics ordered by name, and
            recorded threshold, calibration, and limitations.
        """
        return {
            "slice_id": self.slice_id,
            "conditions": self.conditions.to_dict(),
            "n_human": self.n_human,
            "n_ai": self.n_ai,
            "metrics": {name: metric.to_dict() for name, metric in sorted(self.metrics.items())},
            "threshold": self.threshold,
            "calibration_id": self.calibration_id,
            "limitations": list(self.limitations),
        }

    @classmethod
    def from_dict(cls, payload: Mapping[str, Any]) -> ValidationSlice:
        """Read a benchmark slice and its measured metrics.

        Args:
            payload: Slice ID, conditions, cohort counts, and optional metrics,
                threshold, calibration ID, and limitations. Score-based
                ``fpr`` and ``tpr`` require an explicit threshold.

        Returns:
            The validated slice with typed metric estimates.

        Raises:
            EvidenceError: The slice, conditions, or estimates are invalid.
        """
        _require_object(payload, "slice")
        return cls(
            slice_id=payload.get("slice_id"),
            conditions=SliceConditions.from_dict(payload.get("conditions")),
            n_human=payload.get("n_human"),
            n_ai=payload.get("n_ai"),
            metrics={
                name: MetricEstimate.from_dict(metric)
                for name, metric in _require_object(payload.get("metrics", {}), "metrics").items()
            },
            threshold=payload.get("threshold"),
            calibration_id=payload.get("calibration_id"),
            limitations=payload.get("limitations", ()),
        )


# ---------------------------------------------------------------------------
# Provenance
# ---------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class BenchmarkProvenance:
    """Provenance for the benchmark/dataset used by an evidence record."""

    name: str
    version: str
    fingerprint_sha256: str
    split: str
    license: str
    artifact_path: str
    artifact_sha256: str
    citation: str = ""
    contamination_controls: tuple[str, ...] = ()
    notes: str | None = None

    def __post_init__(self) -> None:
        _require_nonempty_string(self.name, "benchmark.name")
        _require_nonempty_string(self.version, "benchmark.version")
        _require_hex(self.fingerprint_sha256, "benchmark.fingerprint_sha256")
        _require_nonempty_string(self.split, "benchmark.split")
        _require_nonempty_string(self.license, "benchmark.license")
        _safe_relative_path(self.artifact_path, "benchmark.artifact_path")
        _require_hex(self.artifact_sha256, "benchmark.artifact_sha256")
        if not isinstance(self.citation, str):
            raise EvidenceError("benchmark.citation must be a string.")
        object.__setattr__(
            self,
            "contamination_controls",
            _require_array(self.contamination_controls, "benchmark.contamination_controls"),
        )
        if not self.contamination_controls:
            raise EvidenceError("benchmark.contamination_controls must not be empty.")
        for control in self.contamination_controls:
            _require_nonempty_string(control, "benchmark.contamination_control")
        if self.notes is not None and not isinstance(self.notes, str):
            raise EvidenceError("benchmark.notes must be a string or null.")

    def to_dict(self) -> dict[str, Any]:
        """Serialize the provenance of the evaluated dataset.

        Returns:
            Dataset identity, split, license, artifact reference, and recorded
            contamination controls.
        """
        return {
            "name": self.name,
            "version": self.version,
            "fingerprint_sha256": self.fingerprint_sha256,
            "split": self.split,
            "license": self.license,
            "citation": self.citation,
            "artifact_path": self.artifact_path,
            "artifact_sha256": self.artifact_sha256,
            "contamination_controls": list(self.contamination_controls),
            "notes": self.notes,
        }

    @classmethod
    def from_dict(cls, payload: Mapping[str, Any]) -> BenchmarkProvenance:
        """Read the provenance of a benchmark dataset.

        Args:
            payload: Dataset identity and fingerprint, split, license, relative
                artifact path and digest, and at least one contamination control.

        Returns:
            The validated provenance record.

        Raises:
            EvidenceError: The provenance fields are invalid.
        """
        _require_object(payload, "benchmark")
        return cls(
            name=payload.get("name"),
            version=payload.get("version"),
            fingerprint_sha256=payload.get("fingerprint_sha256"),
            split=payload.get("split"),
            license=payload.get("license"),
            citation=payload.get("citation", ""),
            artifact_path=payload.get("artifact_path"),
            artifact_sha256=payload.get("artifact_sha256"),
            contamination_controls=payload.get("contamination_controls", ()),
            notes=payload.get("notes"),
        )


@dataclass(frozen=True, slots=True)
class RunProvenance:
    """Reproducible provenance for the run that produced an evidence record."""

    git_sha: str
    command: str
    environment_sha256: str
    executed_at_utc: str
    run_artifact_path: str
    run_artifact_sha256: str
    hardware: str | None = None
    runtime_seconds: float | None = None

    def __post_init__(self) -> None:
        _require_hex(self.git_sha, "provenance.git_sha", lengths=tuple(range(7, 65)))
        _require_nonempty_string(self.command, "provenance.command")
        _require_hex(self.environment_sha256, "provenance.environment_sha256")
        _parse_iso8601(self.executed_at_utc, "provenance.executed_at_utc")
        _safe_relative_path(self.run_artifact_path, "provenance.run_artifact_path")
        _require_hex(self.run_artifact_sha256, "provenance.run_artifact_sha256")
        if self.hardware is not None and not isinstance(self.hardware, str):
            raise EvidenceError("provenance.hardware must be a string or null.")
        if self.runtime_seconds is not None:
            _require_number(self.runtime_seconds, "provenance.runtime_seconds", minimum=0.0)

    def to_dict(self) -> dict[str, Any]:
        """Serialize the invocation that produced the evidence.

        Returns:
            The code and environment identifiers, command, execution time, and
            artifact reference, with optional hardware and elapsed seconds.
        """
        return {
            "git_sha": self.git_sha,
            "command": self.command,
            "environment_sha256": self.environment_sha256,
            "executed_at_utc": self.executed_at_utc,
            "run_artifact_path": self.run_artifact_path,
            "run_artifact_sha256": self.run_artifact_sha256,
            "hardware": self.hardware,
            "runtime_seconds": self.runtime_seconds,
        }

    @classmethod
    def from_dict(cls, payload: Mapping[str, Any]) -> RunProvenance:
        """Read the recorded invocation of an evaluation.

        Args:
            payload: Source revision, command, environment digest, ISO execution
                time, and relative run artifact path and digest.

        Returns:
            The validated run provenance.

        Raises:
            EvidenceError: The run provenance fields are invalid.
        """
        _require_object(payload, "provenance")
        return cls(
            git_sha=payload.get("git_sha"),
            command=payload.get("command"),
            environment_sha256=payload.get("environment_sha256"),
            executed_at_utc=payload.get("executed_at_utc"),
            run_artifact_path=payload.get("run_artifact_path"),
            run_artifact_sha256=payload.get("run_artifact_sha256"),
            hardware=payload.get("hardware"),
            runtime_seconds=payload.get("runtime_seconds"),
        )


# ---------------------------------------------------------------------------
# Evidence records
# ---------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class EvidenceRecord:
    """A versioned validation evidence record for one detector version."""

    evidence_id: str
    detector_id: str
    detector_version: str
    detector_family: str
    evaluated_at_utc: str
    benchmark: BenchmarkProvenance
    slices: tuple[ValidationSlice, ...]
    provenance: RunProvenance
    calibration_ids: tuple[str, ...] = ()
    limitations: tuple[str, ...] = ()
    status: str = "active"
    supersedes: str | None = None

    def __post_init__(self) -> None:
        _require_nonempty_string(self.evidence_id, "evidence_id")
        _require_nonempty_string(self.detector_id, "detector_id")
        _require_nonempty_string(self.detector_version, "detector_version")
        _require_nonempty_string(self.detector_family, "detector_family")
        _parse_iso8601(self.evaluated_at_utc, "evaluated_at_utc")
        if not isinstance(self.benchmark, BenchmarkProvenance) or not isinstance(
            self.provenance, RunProvenance
        ):
            raise EvidenceError("record requires benchmark and run provenance.")
        object.__setattr__(self, "slices", _require_array(self.slices, "slices"))
        object.__setattr__(
            self, "calibration_ids", _require_array(self.calibration_ids, "calibration_ids")
        )
        object.__setattr__(self, "limitations", _require_array(self.limitations, "limitations"))
        if not all(isinstance(item, ValidationSlice) for item in self.slices):
            raise EvidenceError("slices must contain validation slices.")
        if not self.slices:
            raise EvidenceError("evidence record requires at least one slice.")
        slice_ids = [item.slice_id for item in self.slices]
        if len(set(slice_ids)) != len(slice_ids):
            raise EvidenceError("slice_id values must be unique within a record.")
        for calibration_id in self.calibration_ids:
            _require_nonempty_string(calibration_id, "calibration_id")
        for limitation in self.limitations:
            _require_nonempty_string(limitation, "limitation")
        if self.status not in ("active", "retracted"):
            raise EvidenceError("status must be 'active' or 'retracted'.")
        if self.supersedes is not None:
            _require_nonempty_string(self.supersedes, "supersedes")

    @property
    def evaluated_at(self) -> datetime:
        """Return the recorded evaluation instant in UTC.

        Returns:
            The record’s parsed evaluation instant.
        """
        return _parse_iso8601(self.evaluated_at_utc, "evaluated_at_utc")

    @property
    def available_at(self) -> datetime:
        """Earliest instant at which the recorded run and evaluation have both occurred.

        Returns:
            The first instant at which the record is available for assessment.
        """
        executed = _parse_iso8601(self.provenance.executed_at_utc, "executed_at_utc")
        return max(self.evaluated_at, executed)

    def age_days(self, now: datetime | str | None = None) -> float:
        """Measure the time elapsed since evaluation.

        Args:
            now: Comparison datetime or ISO-8601 timestamp. Defaults to
                the current UTC time. Naive values are interpreted as UTC.

        Returns:
            Elapsed days, with zero used before the evaluation instant.

        Raises:
            EvidenceError: The supplied timestamp is invalid.
        """
        current = _coerce_now(now)
        return max(0.0, (current - self.evaluated_at).total_seconds() / 86400.0)

    def is_fresh(self, now: datetime | str | None = None, *, max_age_days: int) -> bool:
        """Check whether evidence was available and recent at a given instant.

        Args:
            now: Comparison datetime or ISO-8601 timestamp. Defaults to
                the current UTC time. Naive values are interpreted as UTC.
            max_age_days: Inclusive maximum age since evaluation in days.

        Returns:
            Whether the run and evaluation had occurred by the comparison
            instant and the evaluation's age is within the limit.

        Raises:
            EvidenceError: The supplied timestamp is invalid.
        """
        current = _coerce_now(now)
        return self.available_at <= current and self.age_days(current) <= max_age_days

    def to_dict(self) -> dict[str, Any]:
        """Serialize the versioned evidence registry record.

        Returns:
            The detector identity, evaluation time, nested benchmark and
            run provenance, measured slices, and recorded lifecycle fields.
        """
        return {
            "schema": EVIDENCE_SCHEMA,
            "evidence_id": self.evidence_id,
            "detector_id": self.detector_id,
            "detector_version": self.detector_version,
            "detector_family": self.detector_family,
            "evaluated_at_utc": self.evaluated_at_utc,
            "benchmark": self.benchmark.to_dict(),
            "slices": [item.to_dict() for item in self.slices],
            "calibration_ids": list(self.calibration_ids),
            "provenance": self.provenance.to_dict(),
            "limitations": list(self.limitations),
            "status": self.status,
            "supersedes": self.supersedes,
        }

    @classmethod
    def from_dict(cls, payload: Mapping[str, Any]) -> EvidenceRecord:
        """Read an evidence record for one detector version.

        Args:
            payload: Versioned record with detector identity, evaluation time,
                benchmark and run provenance, and at least one measured slice.

        Returns:
            The validated record with nested provenance and slices.

        Raises:
            EvidenceError: The schema, record fields, or nested records are invalid.
        """
        _require_object(payload, "record")
        if payload.get("schema") != EVIDENCE_SCHEMA:
            raise EvidenceError("Unsupported validation-evidence schema.")
        return cls(
            evidence_id=payload.get("evidence_id"),
            detector_id=payload.get("detector_id"),
            detector_version=payload.get("detector_version"),
            detector_family=payload.get("detector_family"),
            evaluated_at_utc=payload.get("evaluated_at_utc"),
            benchmark=BenchmarkProvenance.from_dict(payload.get("benchmark")),
            slices=tuple(
                ValidationSlice.from_dict(item)
                for item in _require_array(payload.get("slices"), "slices")
            ),
            calibration_ids=payload.get("calibration_ids", ()),
            provenance=RunProvenance.from_dict(payload.get("provenance")),
            limitations=payload.get("limitations", ()),
            status=payload.get("status", "active"),
            supersedes=payload.get("supersedes"),
        )


# ---------------------------------------------------------------------------
# Coverage models
# ---------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class DimensionCoverage:
    """Coverage of one Trust Map dimension for one detector."""

    dimension: str
    state: str
    reason: str
    evidence_refs: tuple[str, ...] = ()
    observed: dict[str, Any] = field(default_factory=dict)
    limitations: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        if self.state not in TRUST_STATES:
            raise EvidenceError(f"Invalid coverage state: {self.state!r}.")
        _require_nonempty_string(self.dimension, "dimension")
        _require_nonempty_string(self.reason, "reason")

    def to_dict(self) -> dict[str, Any]:
        """Serialize the evidence assessment for one Trust Map dimension.

        Returns:
            The state, reason, references, limitations, and the original
            observed-details mapping.
        """
        return {
            "dimension": self.dimension,
            "state": self.state,
            "reason": self.reason,
            "evidence_refs": list(self.evidence_refs),
            "observed": self.observed,
            "limitations": list(self.limitations),
        }


@dataclass(frozen=True, slots=True)
class DetectorCoverage:
    """All dimension coverage for one detector observation."""

    detector_id: str
    detector_version: str
    detector_family: str
    dimensions: dict[str, DimensionCoverage]
    record_ids: tuple[str, ...] = ()
    matched_slice_ids: tuple[str, ...] = ()
    registry_id: str | None = None
    limitations: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        _require_nonempty_string(self.detector_id, "detector_id")
        _require_nonempty_string(self.detector_version, "detector_version")
        _require_nonempty_string(self.detector_family, "detector_family")
        missing = {
            "language",
            "text_length",
            "domain_genre",
            "editing_revision",
            "generator_scope",
            "human_population",
            "human_false_positive_evidence",
            "temporal_version_stability",
        } - set(self.dimensions)
        if missing:
            raise EvidenceError(f"Missing coverage dimensions: {', '.join(sorted(missing))}.")

    def to_dict(self) -> dict[str, Any]:
        """Serialize one detector's Trust Map coverage.

        Returns:
            The detector identity, dimensions ordered by name, and registry
            references, matched slices, and limitations.
        """
        return {
            "detector_id": self.detector_id,
            "detector_version": self.detector_version,
            "detector_family": self.detector_family,
            "dimensions": {
                name: dimension.to_dict() for name, dimension in sorted(self.dimensions.items())
            },
            "record_ids": list(self.record_ids),
            "matched_slice_ids": list(self.matched_slice_ids),
            "registry_id": self.registry_id,
            "limitations": list(self.limitations),
        }


@dataclass(frozen=True, slots=True)
class RegistryVerification:
    """Result of verifying a registry against files on disk."""

    verified: bool
    errors: tuple[str, ...]
    records: dict[str, dict[str, Any]]
    checked_at_utc: str

    def to_dict(self) -> dict[str, Any]:
        """Serialize a registry artifact verification result.

        Returns:
            The result, diagnostic messages, verification time, and the
            original per-record results mapping.
        """
        return {
            "verified": self.verified,
            "errors": list(self.errors),
            "records": self.records,
            "checked_at_utc": self.checked_at_utc,
        }


# ---------------------------------------------------------------------------
# Support-eligibility model (audit W2, CORE-01/CORE-02)
#
# This is the ONE eligibility predicate for V2 evidence. The U1/V3 engine
# (validation.py) and the mixed-origin segment bar (mixed_origin.py) apply
# the same components through their own record types; the components are
# defined once here so the bar cannot drift between surfaces.
# ---------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class InferenceIdentity:
    """Exact inference identity a caller claims ran (audit W2, CORE-01/05).

    Field list agreed with Worker B (calibration.py): the identity Worker
    B's calibration binding consumes. Defined here, in the import-base
    evidence module, so calibration.py can import it without a cycle;
    calibration.py must import this type, not define a second one.

    ``detector_id`` / ``detector_version`` are always bound exactly.
    ``calibration_id`` is bound when set (the record must list it).
    ``regime`` is bound when set (some slice must declare that editing
    regime). ``provider`` / ``model`` / ``config_hash`` /
    ``native_score_semantics`` cannot be bound by a v1 evidence record —
    the schema carries no such fields — and are reported as unbound by
    :func:`check_record_eligibility` rather than assumed.

    Field-contract reconciliation (W2 defect fix, 2026-11-12): the two
    pre-fix definitions disagreed — this module's (2 required fields,
    6 optional, ``None`` = unbound) vs calibration.py's (all 8 required
    ``str``, ``config_hash`` a 64-char SHA-256 hex string). The canonical
    type keeps THIS module's optional-field shape, because the
    eligibility predicate must be able to represent "unbound", and the
    constructor validates a bound field only as a non-empty string. The
    calibration strictness is NOT dropped: it lives at the application
    point, in :mod:`textforensics.calibration` — a
    :class:`CalibrationManager` only selects an artifact for emitting a
    validated probability from a fully-bound identity (see
    :attr:`is_fully_bound` and
    ``CalibrationManager.get_for_identity``), and a partially-bound
    identity never matches an artifact. A bound ``config_hash`` that is
    not a SHA-256 digest is therefore refused exactly where a
    probability would be emitted, never silently accepted.
    """

    detector_id: str
    detector_version: str
    provider: str | None = None
    model: str | None = None
    config_hash: str | None = None
    native_score_semantics: str | None = None
    calibration_id: str | None = None
    regime: str | None = None

    def __post_init__(self) -> None:
        _require_nonempty_string(self.detector_id, "identity.detector_id")
        _require_nonempty_string(self.detector_version, "identity.detector_version")
        for name in (
            "provider",
            "model",
            "config_hash",
            "native_score_semantics",
            "calibration_id",
            "regime",
        ):
            value = getattr(self, name)
            if value is not None:
                _require_nonempty_string(value, f"identity.{name}")

    @property
    def is_fully_bound(self) -> bool:
        """True when every field is bound (no ``None``).

        Only a fully-bound identity can select a calibration artifact
        for emitting a validated probability; a partially-bound identity
        is a statement about what ran, not a calibration binding.

        Returns:
            Whether all fields required for artifact matching are populated.
        """
        return all(
            getattr(self, name) is not None
            for name in (
                "provider",
                "model",
                "config_hash",
                "native_score_semantics",
                "calibration_id",
                "regime",
            )
        )

    def to_dict(self) -> dict[str, Any]:
        """Serialize the detector and inference identity.

        Returns:
            The detector ID and version plus the optional bindings, with
            unbound fields represented by ``None``.
        """
        return {
            "detector_id": self.detector_id,
            "detector_version": self.detector_version,
            "provider": self.provider,
            "model": self.model,
            "config_hash": self.config_hash,
            "native_score_semantics": self.native_score_semantics,
            "calibration_id": self.calibration_id,
            "regime": self.regime,
        }

    @classmethod
    def from_dict(cls, payload: Mapping[str, Any]) -> InferenceIdentity:
        """Read the identity of a detector invocation.

        Args:
            payload: Detector ID and version, with optional provider, model,
                configuration digest, score semantics, calibration, and regime.

        Returns:
            The supplied identity, including any unbound fields.

        Raises:
            EvidenceError: The payload is invalid or a supplied field is empty.
        """
        if not isinstance(payload, Mapping):
            raise EvidenceError("inference identity must be an object.")
        return cls(
            detector_id=payload.get("detector_id"),
            detector_version=payload.get("detector_version"),
            provider=payload.get("provider"),
            model=payload.get("model"),
            config_hash=payload.get("config_hash"),
            native_score_semantics=payload.get("native_score_semantics"),
            calibration_id=payload.get("calibration_id"),
            regime=payload.get("regime"),
        )


DISJOINTNESS_PROOF_V1 = "textforensics.disjointness-proof/v1"
DISJOINTNESS_PROOF_V2 = "textforensics.disjointness-proof/v2"


@dataclass(frozen=True, slots=True)
class DisjointnessProof:
    """Sample/group-level disjointness proof (audit W2, CORE-01/CORE-06).

    The ONE canonical proof type. Defined here, in the import-base
    evidence module, so the evidence module and the evaluation modules
    share one type; producers must import this type, not define a
    second one. (W2 defect fix, 2026-11-12: benchmark.py defined a
    second 8-field proof while this module defined a 6-field one, so
    the eligibility predicate could not see ``group_overlap_count``.)

    Field list agreed with Worker B (calibration.py / benchmark.py):
    the contamination state CORE-01's predicate consumes, plus the two
    fields only benchmark.py carried: ``group_overlap_count`` and
    ``errors``.

    ``status`` is ``"verified"`` only when the producer compared
    immutable training and evaluation manifests and found no overlap;
    ``"unknown"`` when the check was not run or could not be run;
    ``"contaminated"`` when overlap was found. ``evaluation_hash`` must
    equal the evaluated record's benchmark fingerprint for the proof to
    bind to that record.

    ``group_overlap_count`` is ``-1`` when group-level overlap was
    never evaluated (a sample-only proof, e.g. the proof attached by
    :func:`textforensics.benchmark.check_disjointness`, which checks
    sample hashes only). A sample-only proof is a legitimate object —
    it says "no sample overlap; groups not checked" — but it NEVER
    confers held-out eligibility: ``"verified"`` authorises a held-out
    label only when group overlap was evaluated and is zero. Consumers
    that confer held-out status (:func:`check_record_eligibility`,
    :func:`textforensics.calibration.evaluate_threshold`,
    :func:`textforensics.benchmark.benchmark_with_calibration_jsonl`)
    must refuse a sample-only proof; see their docstrings.

    ``training_hash`` / ``evaluation_hash`` are ``None`` when unbound
    (this module's pre-fix shape) or ``""`` when the file could not be
    hashed at all (benchmark.py's ``prove_disjointness`` sentinel for
    an unreadable file). The constructor accepts string or null bindings.
    The eligibility predicate treats a missing or empty training hash as
    unbound. Version 1 uses the primary group and normalized text.
    Version 2 counts source components linked by any declared identifier
    or normalized text across the two input files.
    """

    status: str
    overlap_count: int
    training_count: int
    evaluation_count: int
    training_hash: str | None
    evaluation_hash: str | None
    group_overlap_count: int = 0
    errors: tuple[str, ...] = ()
    schema: str = field(default=DISJOINTNESS_PROOF_V1, repr=False)

    def __post_init__(self) -> None:
        for name in ("training_hash", "evaluation_hash"):
            value = getattr(self, name)
            if value is not None and not isinstance(value, str):
                raise EvidenceError(f"DisjointnessProof {name} must be a string or null.")
        errors = _require_array(self.errors, "disjointness proof errors")
        for error in errors:
            _require_nonempty_string(error, "disjointness proof error")
        object.__setattr__(self, "errors", errors)
        if self.schema not in (DISJOINTNESS_PROOF_V1, DISJOINTNESS_PROOF_V2):
            raise EvidenceError("Unsupported disjointness proof schema.")
        if self.status not in ("verified", "unknown", "contaminated"):
            raise EvidenceError(
                "DisjointnessProof status must be 'verified', 'unknown' or 'contaminated'."
            )
        if (
            self.schema == DISJOINTNESS_PROOF_V2
            and self.status == "verified"
            and (self.errors or self.group_overlap_count == -1)
        ):
            raise EvidenceError("A verified v2 split proof must check source groups for all rows.")
        for field_name in ("overlap_count", "group_overlap_count"):
            value = getattr(self, field_name)
            if isinstance(value, bool) or not isinstance(value, int) or value < -1:
                raise EvidenceError(f"DisjointnessProof {field_name} must be an integer >= -1.")
        for field_name in ("training_count", "evaluation_count"):
            value = getattr(self, field_name)
            if isinstance(value, bool) or not isinstance(value, int) or value < 0:
                raise EvidenceError(
                    f"DisjointnessProof {field_name} must be a non-negative integer."
                )
        if self.status == "verified" and self.overlap_count != 0:
            raise EvidenceError("A verified DisjointnessProof must have zero sample overlap.")
        if self.status == "verified" and self.group_overlap_count not in (0, -1):
            raise EvidenceError(
                "A verified DisjointnessProof must have zero group overlap "
                "or unevaluated group overlap (-1, sample-only proof)."
            )
        if (
            self.status == "contaminated"
            and self.overlap_count == 0
            and self.group_overlap_count == 0
        ):
            raise EvidenceError("A contaminated DisjointnessProof must record overlap.")

    def to_dict(self) -> dict[str, Any]:
        """Serialize the versioned comparison of two dataset splits.

        Returns:
            The comparison status, sample and group counts, split digests,
            and diagnostic errors.
        """
        return {
            "schema": self.schema,
            "status": self.status,
            "overlap_count": self.overlap_count,
            "group_overlap_count": self.group_overlap_count,
            "training_count": self.training_count,
            "evaluation_count": self.evaluation_count,
            "training_hash": self.training_hash,
            "evaluation_hash": self.evaluation_hash,
            "errors": list(self.errors),
        }

    @classmethod
    def from_dict(cls, payload: Mapping[str, Any]) -> DisjointnessProof:
        """Read a recorded sample and group overlap comparison.

        Args:
            payload: Status, split sizes, and overlap count, with optional
                split digests, group counts, errors, and schema version.
                Older records without a group count use the unknown value
                ``-1``.

        Returns:
            The validated split comparison.

        Raises:
            KeyError: A required field is missing.
            EvidenceError: The comparison fields are invalid or inconsistent.
        """
        if not isinstance(payload, Mapping):
            raise EvidenceError("disjointness proof must be an object.")
        # Older payloads can describe sample overlap alone. Missing
        # group measurements are unknown and cannot establish eligibility.
        return cls(
            status=payload["status"],
            overlap_count=payload["overlap_count"],
            training_count=payload["training_count"],
            evaluation_count=payload["evaluation_count"],
            training_hash=payload.get("training_hash"),
            evaluation_hash=payload.get("evaluation_hash"),
            group_overlap_count=payload.get("group_overlap_count", -1),
            errors=payload.get("errors", ()),
            schema=payload.get("schema", DISJOINTNESS_PROOF_V1),
        )


EvidenceProofs = DisjointnessProof | Mapping[str, DisjointnessProof]


def split_proof_digest(proofs: EvidenceProofs | None, *, legacy_form: bool = False) -> str | None:
    """Identify the supplied split comparisons for portable cases.

    Args:
        proofs: A split proof, a mapping from evidence IDs to split proofs,
            or ``None`` when no comparisons were supplied.
        legacy_form: Encode the v1 schema identifier when comparing a proof
            against an archived case. Counts, status, and file digests are retained.

    Returns:
        The proof data's SHA-256 digest, or ``None`` for an absent proof.

    Raises:
        EvidenceError: The input is neither a proof nor a valid proof mapping.
    """

    def payload(proof: DisjointnessProof) -> dict[str, Any]:
        data = proof.to_dict()
        if legacy_form:
            data["schema"] = DISJOINTNESS_PROOF_V1
        return data

    if proofs is None:
        return None
    if isinstance(proofs, DisjointnessProof):
        return _sha256_payload(payload(proofs))
    if not isinstance(proofs, Mapping) or not all(
        isinstance(key, str) and isinstance(proof, DisjointnessProof)
        for key, proof in proofs.items()
    ):
        raise EvidenceError("Expected a split proof or a mapping of evidence IDs to split proofs.")
    return _sha256_payload({key: payload(proof) for key, proof in proofs.items()})


def validate_assessment_policy(max_age_days: int, fpr_ceiling: float) -> None:
    """Validate the freshness window and false-positive ceiling for an assessment.

    Args:
        max_age_days: Positive integer number of days since evaluation.
        fpr_ceiling: Maximum human false-positive rate in the interval (0, 1].

    Raises:
        EvidenceError: The freshness window or false-positive ceiling is invalid.
    """
    _require_int(max_age_days, "max_age_days", minimum=1)
    try:
        ceiling = _require_number(fpr_ceiling, "fpr_ceiling")
    except OverflowError as exc:
        raise EvidenceError("fpr_ceiling must be finite.") from exc
    if not 0 < ceiling <= 1:
        raise EvidenceError("fpr_ceiling must be in (0, 1].")


@dataclass(frozen=True, slots=True)
class EvidenceAssessment:
    """Portable inputs to an assessment of an EvidenceRegistry snapshot."""

    assessed_at_utc: str
    max_age_days: int
    fpr_ceiling: float
    requires_artifact_verification: bool
    split_proof_sha256: str | None
    schema: str = ASSESSMENT_V2

    def __post_init__(self) -> None:
        if self.schema not in (ASSESSMENT_V1, ASSESSMENT_V2):
            raise EvidenceError("Unsupported evidence assessment.")
        instant = _parse_iso8601(self.assessed_at_utc, "assessed_at_utc")
        object.__setattr__(self, "assessed_at_utc", instant.isoformat())
        validate_assessment_policy(self.max_age_days, self.fpr_ceiling)
        if not isinstance(self.requires_artifact_verification, bool):
            raise EvidenceError("requires_artifact_verification must be a boolean.")
        if self.split_proof_sha256 is not None:
            _require_hex(self.split_proof_sha256, "split_proof_sha256")

    @property
    def native_verdict_fpr(self) -> bool:
        """V1 assessed the recorded cutoffs. V2 assesses the detector's native verdict.

        Returns:
            Whether the assessment measures native categorical false positives.
        """
        return self.schema == ASSESSMENT_V2

    def to_dict(self) -> dict[str, Any]:
        """Serialize the settings used to assess an evidence registry.

        Returns:
            The assessment version, UTC cutoff, freshness and false-positive
            limits, required verification mode, and split proof reference.
        """
        return {
            "schema": self.schema,
            "assessed_at_utc": self.assessed_at_utc,
            "max_age_days": self.max_age_days,
            "fpr_ceiling": self.fpr_ceiling,
            "requires_artifact_verification": self.requires_artifact_verification,
            "split_proof_sha256": self.split_proof_sha256,
        }

    @classmethod
    def from_dict(cls, payload: Mapping[str, Any]) -> EvidenceAssessment:
        """Read the settings for replaying an evidence assessment.

        Args:
            payload: The version, comparison time, freshness window, FPR ceiling,
                artifact verification flag, and split proof digest or null.

        Returns:
            The validated settings with the comparison time normalized to UTC.

        Raises:
            KeyError: A required field is missing.
            EvidenceError: The assessment version or settings are invalid.
        """
        if not isinstance(payload, Mapping):
            raise EvidenceError("Unsupported evidence assessment.")
        return cls(
            schema=payload["schema"],
            assessed_at_utc=payload["assessed_at_utc"],
            max_age_days=payload["max_age_days"],
            fpr_ceiling=payload["fpr_ceiling"],
            requires_artifact_verification=payload["requires_artifact_verification"],
            split_proof_sha256=payload["split_proof_sha256"],
        )


@dataclass(frozen=True, slots=True)
class EligibilityVerdict:
    """Result of :func:`check_record_eligibility`.

    ``eligible`` is True only when every eligibility component holds.
    ``reasons`` lists every failed component (empty when eligible) so a
    capped dimension can name exactly why. ``unbound_identity_fields``
    lists identity components the caller supplied that this record type
    cannot attest (v1 records carry no provider/model/config_hash/
    native-score-semantics fields); they are disclosed, not assumed.
    """

    eligible: bool
    reasons: tuple[str, ...] = ()
    unbound_identity_fields: tuple[str, ...] = ()

    def to_dict(self) -> dict[str, Any]:
        """Serialize the findings of a record eligibility check.

        Returns:
            The eligibility flag, reasons for a failed check, and names of
            supplied identity fields the record could not attest.
        """
        return {
            "eligible": self.eligible,
            "reasons": list(self.reasons),
            "unbound_identity_fields": list(self.unbound_identity_fields),
        }


def _verification_row_ok(
    artifact_verification: RegistryVerification | Mapping[str, Any] | None,
    evidence_id: str,
) -> tuple[bool, str | None]:
    """Resolve one record's artifact-verification row.

    Returns ``(True, None)`` only when a row exists and says ``ok``.
    Accepts a :class:`RegistryVerification` or a mapping of
    ``evidence_id -> row`` where a row is a bool or a mapping with an
    ``"ok"`` key. Any other shape is unresolved, never silently ok.
    """
    if artifact_verification is None:
        return False, "artifact integrity is unverified (no verification supplied)"
    if isinstance(artifact_verification, RegistryVerification):
        rows: Mapping[str, Any] = artifact_verification.records
    elif isinstance(artifact_verification, Mapping):
        rows = artifact_verification
    else:
        return False, "artifact verification has an unsupported shape"
    if evidence_id not in rows:
        return False, f"no artifact verification row for record {evidence_id!r}"
    row = rows[evidence_id]
    if isinstance(row, bool):
        ok = row
        detail = None
    elif isinstance(row, Mapping):
        ok = row.get("ok") is True
        errors = row.get("errors")
        detail = "; ".join(errors) if isinstance(errors, list) and errors else None
    else:
        return False, f"artifact verification row for {evidence_id!r} is malformed"
    if ok:
        return True, None
    return False, (
        f"artifact verification failed for record {evidence_id!r}"
        + (f": {detail}" if detail else "")
    )


def check_record_eligibility(
    record: EvidenceRecord,
    *,
    identity: InferenceIdentity,
    disjointness: DisjointnessProof | None = None,
    artifact_verification: RegistryVerification | Mapping[str, Any] | None = None,
    now: datetime | str | None = None,
    max_age_days: int = DEFAULT_MAX_AGE_DAYS,
) -> EligibilityVerdict:
    """Check whether one runtime evidence record can establish support.

    Args:
        record: The detector evidence and benchmark record to check.
        identity: The caller's account of which detector and configuration ran.
        disjointness: Comparison of sample and group overlap for the held-out
            split. Missing comparisons block support.
        artifact_verification: Verification results for the referenced files.
            Missing results block support.
        now: Assessment instant. Defaults to the current UTC time. Naive
            times are read as UTC.
        max_age_days: Maximum age in days, measured from evaluation.

    Returns:
        The eligibility decision with all failed checks and the supplied
        inference identity fields the record cannot attest.

    Raises:
        EvidenceError: The assessment timestamp is invalid.
    """
    reasons: list[str] = []

    if record.status != "active":
        reasons.append(f"record status is {record.status!r}, not 'active'")
    if record.detector_version == "*":
        reasons.append("record detector_version is a wildcard '*', not an exact version")
    if identity.detector_id != record.detector_id:
        reasons.append(
            f"identity detector_id {identity.detector_id!r} does not match "
            f"record detector_id {record.detector_id!r}"
        )
    if identity.detector_version != record.detector_version:
        reasons.append(
            f"identity detector_version {identity.detector_version!r} does not "
            f"match record detector_version {record.detector_version!r}"
        )
    if identity.calibration_id is not None and (
        identity.calibration_id not in record.calibration_ids
    ):
        reasons.append(
            f"identity calibration_id {identity.calibration_id!r} is not listed by the record"
        )
    if identity.regime is not None and not any(
        slice_.conditions._covers_editing_regime(identity.regime) for slice_ in record.slices
    ):
        reasons.append(f"identity regime {identity.regime!r} is not declared by any record slice")
    if record.benchmark.split not in APPROVED_HELD_OUT_SPLITS:
        reasons.append(
            f"benchmark split {record.benchmark.split!r} is not an approved "
            f"held-out role (expected one of {sorted(APPROVED_HELD_OUT_SPLITS)})"
        )
    if disjointness is None:
        reasons.append("no disjointness proof supplied (contamination state unknown)")
    else:
        if disjointness.status != "verified":
            reasons.append(f"disjointness status is {disjointness.status!r}, not 'verified'")
        if disjointness.overlap_count > 0:
            reasons.append(f"disjointness overlap_count is {disjointness.overlap_count}, not 0")
        if disjointness.group_overlap_count == -1:
            # Sample-only proof: group-level disjointness was never
            # evaluated, so "verified" covers samples only and cannot
            # authorise held-out support (W2 defect fix, 2026-11-12).
            reasons.append("disjointness group overlap was not evaluated (sample-only proof)")
        if disjointness.training_count <= 0 or disjointness.evaluation_count <= 0:
            reasons.append("disjointness proof has an empty training or evaluation set")
        if (
            disjointness.evaluation_hash is None
            or disjointness.evaluation_hash != record.benchmark.fingerprint_sha256
        ):
            reasons.append(
                "disjointness proof does not bind to this record's benchmark fingerprint"
            )
        if (
            not disjointness.training_hash
            or disjointness.training_hash == disjointness.evaluation_hash
        ):
            reasons.append("disjointness training and evaluation hashes are not distinct")
    ok, verification_reason = _verification_row_ok(artifact_verification, record.evidence_id)
    if not ok and verification_reason is not None:
        reasons.append(verification_reason)
    current = _coerce_now(now)
    if record.available_at > current:
        reasons.append("the recorded run or evaluation occurs after the assessment time")
    if record.age_days(current) > max_age_days:
        reasons.append(
            f"record is stale (age {record.age_days(current):.1f} days exceeds "
            f"max_age_days {max_age_days})"
        )
    if not any(
        slice_.n_human >= MIN_HUMAN_SAMPLES and slice_.n_ai >= MIN_AI_SAMPLES
        for slice_ in record.slices
    ):
        reasons.append(
            f"no slice meets the sample floor ({MIN_HUMAN_SAMPLES} human + "
            f"{MIN_AI_SAMPLES} AI samples)"
        )

    unbound = tuple(
        name
        for name in (
            "provider",
            "model",
            "config_hash",
            "native_score_semantics",
        )
        if getattr(identity, name) is not None
    )
    return EligibilityVerdict(
        eligible=not reasons,
        reasons=tuple(reasons),
        unbound_identity_fields=unbound,
    )


# ---------------------------------------------------------------------------
# Coverage engine
# ---------------------------------------------------------------------------


def _metric_candidate(
    metric: MetricEstimate | None,
    *,
    required: bool = True,
) -> str:
    if metric is None:
        return "unknown" if required else "partial"
    if metric.has_ci:
        return "supported"
    return "partial"


def _sample_state(slice_: ValidationSlice) -> str:
    return "supported" if slice_.adequate_samples else "partial"


def _freshness_state(record: EvidenceRecord, now: datetime, max_age_days: int) -> str:
    """Classify the age of a record already available at the assessment time."""
    age = record.age_days(now)
    if age <= max_age_days:
        return "supported"
    if age <= max_age_days * 2:
        return "partial"
    return "unknown"


def _combine_states(states: Iterable[str]) -> str:
    values = list(states)
    if not values:
        return "unknown"
    return max(values, key=lambda state: _STATE_RANK.get(state, -1))


def _base_dimension(dimension: str, reason: str) -> DimensionCoverage:
    return DimensionCoverage(dimension=dimension, state="unknown", reason=reason)


def _metadata_language(
    supported_languages: Iterable[str],
    conditions: InputConditions,
) -> DimensionCoverage:
    languages = tuple(sorted({item for item in supported_languages if item}))
    effective = conditions.effective_language
    if effective == "und":
        return DimensionCoverage(
            dimension="language",
            state="unknown",
            reason="Input language is unknown or low confidence; no language slice can be matched.",
            observed={"supported_languages": list(languages)},
            limitations=("Declared language metadata is not validation evidence.",),
        )
    if not languages:
        return DimensionCoverage(
            dimension="language",
            state="unknown",
            reason="Detector did not declare supported languages and no evidence registry is available.",
            observed={"input_language": effective},
        )
    if "*" in languages or effective in languages:
        return DimensionCoverage(
            dimension="language",
            state="partial",
            reason="Detector metadata lists the input language, but no validation slice is registered.",
            observed={
                "input_language": effective,
                "supported_languages": list(languages),
                "metadata_only": True,
            },
            limitations=("Capability metadata is not held-out validation evidence.",),
        )
    return DimensionCoverage(
        dimension="language",
        state="out_of_scope",
        reason="Detector metadata does not list the input language.",
        observed={
            "input_language": effective,
            "supported_languages": list(languages),
        },
        limitations=(
            "Language detection itself is heuristic; declare the language when it matters.",
        ),
    )


def _metadata_length(
    min_words: int | None,
    max_words: int | None,
    conditions: InputConditions,
) -> DimensionCoverage:
    if min_words is None and max_words is None:
        return DimensionCoverage(
            dimension="text_length",
            state="unknown",
            reason="Detector did not declare a supported text length and no evidence registry is available.",
            observed={"word_count": conditions.word_count},
        )
    if min_words is not None and conditions.word_count < min_words:
        return DimensionCoverage(
            dimension="text_length",
            state="out_of_scope",
            reason="Input is below the detector's declared minimum word count.",
            observed={
                "word_count": conditions.word_count,
                "min_words": min_words,
                "max_words": max_words,
            },
            limitations=(
                "Declared minimum length is capability metadata, not held-out performance.",
            ),
        )
    if max_words is not None and conditions.word_count > max_words:
        return DimensionCoverage(
            dimension="text_length",
            state="out_of_scope",
            reason="Input is above the detector's declared maximum word count.",
            observed={
                "word_count": conditions.word_count,
                "min_words": min_words,
                "max_words": max_words,
            },
        )
    return DimensionCoverage(
        dimension="text_length",
        state="partial",
        reason="Detector metadata admits this length, but no validation slice is registered.",
        observed={
            "word_count": conditions.word_count,
            "min_words": min_words,
            "max_words": max_words,
            "metadata_only": True,
        },
        limitations=("Capability metadata is not held-out validation evidence.",),
    )


class _Candidate:
    __slots__ = ("state", "reason", "refs", "observed", "limitations", "rank")

    def __init__(
        self,
        *,
        state: str,
        reason: str,
        refs: Iterable[str] = (),
        observed: Mapping[str, Any] | None = None,
        limitations: Iterable[str] = (),
    ) -> None:
        self.state = state
        self.reason = reason
        self.refs = tuple(dict.fromkeys(refs))
        self.observed = dict(observed or {})
        self.limitations = tuple(dict.fromkeys(limitations))
        self.rank = _STATE_RANK[state]


def _best_candidate(candidates: list[_Candidate], dimension: str) -> DimensionCoverage:
    if not candidates:
        return _base_dimension(dimension, "No registered validation evidence covers this input.")
    candidates.sort(key=lambda item: (-item.rank, item.reason))
    best = candidates[0]
    refs: list[str] = []
    limitations: list[str] = []
    for candidate in candidates:
        if candidate.rank == best.rank:
            refs.extend(candidate.refs)
        limitations.extend(candidate.limitations)
    observed = dict(best.observed)
    if len(candidates) > 1:
        observed["candidate_count"] = len(candidates)
        observed["states"] = sorted({item.state for item in candidates})
    return DimensionCoverage(
        dimension=dimension,
        state=best.state,
        reason=best.reason,
        evidence_refs=tuple(dict.fromkeys(refs)),
        observed=observed,
        limitations=tuple(dict.fromkeys(limitations)),
    )


def _record_candidate_for_dimension(
    *,
    record: EvidenceRecord,
    slice_: ValidationSlice,
    match: SliceMatch,
    now: datetime,
    max_age_days: int,
    dimension: str,
    fpr_ceiling: float,
) -> _Candidate | None:
    fresh = _freshness_state(record, now, max_age_days)
    sample = _sample_state(slice_)
    ref = record.evidence_id
    base_observed = {
        "evidence_id": record.evidence_id,
        "slice_id": slice_.slice_id,
        "evaluated_at_utc": record.evaluated_at_utc,
        "age_days": round(record.age_days(now), 2),
        "freshness": fresh,
        "sample_state": sample,
        "n_human": slice_.n_human,
        "n_ai": slice_.n_ai,
        "match": match.to_dict(),
        "benchmark": record.benchmark.name,
        "benchmark_split": record.benchmark.split,
    }
    base_limitations = tuple(record.limitations) + tuple(slice_.limitations)

    if dimension == "language":
        if match.language == "unknown":
            return _Candidate(
                state="unknown",
                reason="Input language is unknown; a language match cannot be established.",
                refs=(ref,),
                observed=base_observed,
                limitations=base_limitations,
            )
        if match.language == "mismatch":
            return None
        states = [match.language == "match", fresh, sample]
        state = (
            "supported"
            if all(item == "supported" or item is True for item in states)
            else "partial"
        )
        if fresh == "unknown":
            state = "unknown"
        return _Candidate(
            state=state,
            reason=(
                "A matching language slice has adequate held-out samples and is fresh."
                if state == "supported"
                else "Language evidence exists but is partial or stale."
            ),
            refs=(ref,),
            observed=base_observed,
            limitations=base_limitations,
        )

    if dimension == "text_length":
        if match.length == "mismatch":
            return None
        state = "supported" if fresh == "supported" and sample == "supported" else "partial"
        if fresh == "unknown":
            state = "unknown"
        return _Candidate(
            state=state,
            reason=(
                "A matching length slice has adequate held-out samples and is fresh."
                if state == "supported"
                else "Length evidence exists but is partial or stale."
            ),
            refs=(ref,),
            observed=base_observed,
            limitations=base_limitations,
        )

    if dimension == "domain_genre":
        if match.domain == "unknown":
            return _Candidate(
                state="unknown",
                reason="Input domain is unknown or low confidence; a domain match cannot be established.",
                refs=(ref,),
                observed=base_observed,
                limitations=base_limitations,
            )
        if match.domain == "mismatch":
            return _Candidate(
                state="unknown",
                reason="No registered slice covers the input domain.",
                refs=(ref,),
                observed=base_observed,
                limitations=base_limitations,
            )
        state = "supported" if fresh == "supported" and sample == "supported" else "partial"
        if fresh == "unknown":
            state = "unknown"
        return _Candidate(
            state=state,
            reason=(
                "A matching domain slice has adequate held-out samples and is fresh."
                if state == "supported"
                else "Domain evidence exists but is partial or stale."
            ),
            refs=(ref,),
            observed=base_observed,
            limitations=base_limitations,
        )

    if dimension == "editing_revision":
        if match.editing == "unknown":
            return _Candidate(
                state="unknown",
                reason="Editing regime is undeclared; evidence cannot be matched to it.",
                refs=(ref,),
                observed=base_observed,
                limitations=base_limitations
                + ("Declare the editing regime to evaluate this dimension.",),
            )
        if match.editing == "mismatch":
            return _Candidate(
                state="unknown",
                reason="No registered slice covers the declared editing regime.",
                refs=(ref,),
                observed=base_observed,
                limitations=base_limitations,
            )
        state = "supported" if fresh == "supported" and sample == "supported" else "partial"
        if fresh == "unknown":
            state = "unknown"
        return _Candidate(
            state=state,
            reason=(
                "A matching editing-regime slice has adequate held-out samples and is fresh."
                if state == "supported"
                else "Editing-regime evidence exists but is partial or stale."
            ),
            refs=(ref,),
            observed=base_observed,
            limitations=base_limitations,
        )

    if dimension == "generator_scope":
        if match.language == "mismatch" or match.length == "mismatch":
            return None
        if match.domain == "mismatch":
            return None
        generators = slice_.conditions.generators
        scope = slice_.conditions.generator_scope
        if scope == "representative" or (scope == "multi" and len(generators) >= 3):
            state = "supported" if fresh == "supported" and sample == "supported" else "partial"
            reason = "Evidence covers multiple generators."
        elif generators:
            state = "partial"
            reason = "Evidence covers a limited generator set; scope is not representative."
        else:
            state = "unknown"
            reason = "Evidence does not declare generator scope."
        if fresh == "unknown" and state != "unknown":
            state = "unknown"
        return _Candidate(
            state=state,
            reason=reason,
            refs=(ref,),
            observed={**base_observed, "generators": list(generators), "generator_scope": scope},
            limitations=base_limitations,
        )

    if dimension == "human_population":
        if match.language == "mismatch" or match.length == "mismatch":
            return None
        if match.domain == "mismatch":
            return None
        populations = slice_.conditions.human_populations
        if len(set(populations)) >= 2 or "representative" in populations:
            state = "supported" if fresh == "supported" and sample == "supported" else "partial"
            reason = "Evidence covers multiple human populations."
        elif populations:
            state = "partial"
            reason = "Evidence covers only one human population."
        else:
            state = "unknown"
            reason = "Evidence does not declare human-population coverage."
        if fresh == "unknown" and state != "unknown":
            state = "unknown"
        return _Candidate(
            state=state,
            reason=reason,
            refs=(ref,),
            observed={**base_observed, "human_populations": list(populations)},
            limitations=base_limitations,
        )

    if dimension == "human_false_positive_evidence":
        if match.language == "mismatch" or match.length == "mismatch":
            return None
        if match.domain == "unknown":
            return _Candidate(
                state="unknown",
                reason="Input domain is unknown; human false-positive evidence cannot be matched.",
                refs=(ref,),
                observed=base_observed,
                limitations=base_limitations,
            )
        if match.domain == "mismatch":
            return None
        fpr = slice_.metric("fpr")
        if fpr is None:
            return _Candidate(
                state="unknown",
                reason="Matching slice does not report a human false-positive rate.",
                refs=(ref,),
                observed=base_observed,
                limitations=base_limitations,
            )
        enough_humans = slice_.n_human >= MIN_HUMAN_SAMPLES
        acceptable = (
            enough_humans
            and fpr.has_ci
            and fpr.ci_upper is not None
            and fpr.ci_upper <= fpr_ceiling
        )
        if fresh == "unknown":
            state = "unknown"
        elif acceptable and fresh == "supported":
            state = "supported"
        else:
            state = "partial"
        return _Candidate(
            state=state,
            reason=(
                f"Human FPR {fpr.value:.3f} with 95% CI upper {fpr.ci_upper:.3f} "
                f"is at or below the {fpr_ceiling:.2f} ceiling."
                if state == "supported"
                else "Human false-positive evidence is present but is insufficient, stale, or above the ceiling."
            ),
            refs=(ref,),
            observed={
                **base_observed,
                "fpr": fpr.to_dict(),
                "fpr_ceiling": fpr_ceiling,
                "enough_humans": enough_humans,
            },
            limitations=base_limitations,
        )

    if dimension == "temporal_version_stability":
        if fresh == "supported":
            return _Candidate(
                state="partial",
                reason="Current evidence is fresh, but no longitudinal drift snapshots are registered.",
                refs=(ref,),
                observed=base_observed,
                limitations=base_limitations
                + ("Temporal stability requires repeated snapshots over time.",),
            )
        return _Candidate(
            state="unknown",
            reason="Evidence is stale and no longitudinal drift snapshots are registered.",
            refs=(ref,),
            observed=base_observed,
            limitations=base_limitations,
        )

    raise EvidenceError(f"Unknown coverage dimension: {dimension!r}.")


def _record_candidate(
    *,
    record: EvidenceRecord,
    slice_: ValidationSlice,
    match: SliceMatch,
    now: datetime,
    max_age_days: int,
    dimension: str,
    fpr_ceiling: float,
    eligible: bool = True,
    ineligibility_reasons: tuple[str, ...] = (),
) -> _Candidate | None:
    """Per-slice candidate, capped by the eligibility predicate (CORE-01).

    The underlying dimension logic is unchanged; the cap is applied
    here, once: an ineligible record's candidate can never be
    ``supported`` — it is capped at ``partial`` with the ineligibility
    reasons recorded, so the evidence stays visible without raising a
    supported dimension. ``unknown`` / ``out_of_scope`` outcomes are
    not upgraded by the cap (they stay as the dimension logic decided).
    """
    candidate = _record_candidate_for_dimension(
        record=record,
        slice_=slice_,
        match=match,
        now=now,
        max_age_days=max_age_days,
        dimension=dimension,
        fpr_ceiling=fpr_ceiling,
    )
    if candidate is None or eligible or candidate.state != "supported":
        if candidate is not None and not eligible:
            candidate.limitations = tuple(candidate.limitations) + tuple(
                f"ineligible for support: {reason}" for reason in ineligibility_reasons
            )
        return candidate
    return _Candidate(
        state="partial",
        reason=(
            "Evidence exists but is ineligible for support: "
            + "; ".join(ineligibility_reasons)
            + ". "
            + candidate.reason
        ),
        refs=candidate.refs,
        observed=candidate.observed,
        limitations=tuple(candidate.limitations)
        + tuple(f"ineligible for support: {reason}" for reason in ineligibility_reasons),
    )


def _worst_fpr_dimension(
    dimension: DimensionCoverage,
    fpr_pairs: list[tuple[EvidenceRecord, ValidationSlice, MetricEstimate | None]],
    *,
    fpr_ceiling: float,
) -> DimensionCoverage:
    """Apply the worst-required-slice FPR rule to one V2 dimension (CORE-02).

    ``fpr_pairs`` holds the applicable slices of eligible records that
    meet the sample floor — every one of them is a required slice. When
    the best-candidate state is ``supported`` it is re-checked here:
    any required slice without an FPR confidence interval, or with a
    CI upper above the ceiling, vetoes support (the dimension drops to
    ``partial`` with the worst slice named). When support stands, the
    reported statistic is the WORST upper bound across required slices,
    never the best. Non-supported states pass through unchanged; the
    worst statistic is still recorded in ``observed`` when computable
    so conflicting evidence stays visible.
    """
    # Slice IDs are local to an evidence record. Keep the highest bound
    # for each label in the existing report field and retain its record ID.
    uppers: dict[str, tuple[float, str]] = {}
    missing: list[str] = []
    for record, slice_, fpr in fpr_pairs:
        if fpr is None or not fpr.has_ci or fpr.ci_upper is None:
            missing.append(slice_.slice_id)
            continue
        previous = uppers.get(slice_.slice_id)
        if previous is None or fpr.ci_upper > previous[0]:
            uppers[slice_.slice_id] = (fpr.ci_upper, record.evidence_id)
    observed = dict(dimension.observed)
    worst_slice = max(uppers, key=lambda name: uppers[name][0], default=None)
    if worst_slice is not None:
        worst, worst_evidence_id = uppers[worst_slice]
        observed["fpr_ci_upper"] = worst
        observed["fpr_ci_upper_worst_slice"] = worst_slice
        observed["fpr_ci_uppers_by_slice"] = {name: upper for name, (upper, _) in uppers.items()}
        observed["fpr_ceiling"] = fpr_ceiling
    if dimension.state != "supported":
        return DimensionCoverage(
            dimension=dimension.dimension,
            state=dimension.state,
            reason=dimension.reason,
            evidence_refs=dimension.evidence_refs,
            observed=observed,
            limitations=dimension.limitations,
        )
    if missing or worst_slice is None:
        return DimensionCoverage(
            dimension=dimension.dimension,
            state="partial",
            reason=(
                "Human false-positive evidence is present but required "
                f"slice(s) {', '.join(sorted(set(missing)))} carry no FPR "
                "confidence interval, so support cannot be established."
                if missing
                else (
                    "Human false-positive evidence is present but no "
                    "required slice reports an FPR confidence interval, so "
                    "support cannot be established."
                )
            ),
            evidence_refs=dimension.evidence_refs,
            observed=observed,
            limitations=dimension.limitations,
        )
    evidence_refs = tuple(dict.fromkeys((*dimension.evidence_refs, worst_evidence_id)))
    if worst > fpr_ceiling:
        return DimensionCoverage(
            dimension=dimension.dimension,
            state="partial",
            reason=(
                "Worst required-slice human FPR CI upper is "
                f"{worst:.3f} (slice {worst_slice}), which exceeds the "
                f"{fpr_ceiling:.2f} ceiling; a better slice cannot substitute."
            ),
            evidence_refs=evidence_refs,
            observed=observed,
            limitations=dimension.limitations,
        )
    return DimensionCoverage(
        dimension=dimension.dimension,
        state="supported",
        reason=(
            dimension.reason + f" Worst required-slice FPR CI upper is {worst:.3f} "
            f"(slice {worst_slice}; ceiling {fpr_ceiling:.2f})."
        ),
        evidence_refs=evidence_refs,
        observed=observed,
        limitations=dimension.limitations,
    )


def assess_detector_coverage(
    *,
    detector_id: str,
    detector_version: str,
    detector_family: str,
    supported_languages: Iterable[str],
    min_words: int | None,
    max_words: int | None,
    conditions: InputConditions,
    registry: EvidenceRegistry | None = None,
    now: datetime | str | None = None,
    max_age_days: int = DEFAULT_MAX_AGE_DAYS,
    fpr_ceiling: float = DEFAULT_FPR_CEILING,
    identity: InferenceIdentity | None = None,
    disjointness: EvidenceProofs | None = None,
    artifact_verification: RegistryVerification | Mapping[str, Any] | None = None,
    native_decision: Mapping[str, Any] | None = None,
) -> DetectorCoverage:
    """Assess one detector's evidence coverage for an input regime.

    Each record must pass the eligibility checks before it can support a
    dimension. The human false-positive dimension reports the largest
    upper confidence bound across the required qualifying slices.

    Args:
        detector_id: Identifier of the detector that ran.
        detector_version: Version of that detector.
        detector_family: Method family recorded for the detector.
        supported_languages: Language tags declared by the detector.
        min_words: Declared minimum word count, if available.
        max_words: Declared maximum word count, if available.
        conditions: Conditions of the analyzed input.
        registry: Optional registry containing validation for this detector.
        now: Assessment time as an ISO-8601 datetime or date string, or a
            datetime. Naive values use UTC. Defaults to the current UTC time.
        max_age_days: Maximum age of qualifying evidence, in days.
        fpr_ceiling: Human false-positive upper bound required for support.
        identity: Complete observed inference identity, when available.
            The detector ID and version are used when it is omitted.
        disjointness: Split proof or proofs associated with evidence records.
        artifact_verification: Artifact check results associated with
            evidence records.
        native_decision: Observed native rule for interpreting registered
            operating points alongside the detector decision.

    Returns:
        Coverage states and measurements for the detector, with the
        evidence references and reasons behind the assessment.

    Raises:
        EvidenceError: The assessment time or policy limits are invalid.
    """
    current = _coerce_now(now)
    validate_assessment_policy(max_age_days, fpr_ceiling)
    effective_identity = identity or InferenceIdentity(
        detector_id=detector_id,
        detector_version=detector_version,
    )

    dimensions: dict[str, DimensionCoverage] = {}
    records = registry.records_for(detector_id, detector_version) if registry else []
    record_ids = tuple(record.evidence_id for record in records)
    matched_slice_ids: list[str] = []
    ineligible_records: list[tuple[str, tuple[str, ...]]] = []
    unbound_fields: set[str] = set()
    # (record, slice, fpr metric) for the worst-required-slice FPR gate:
    # only applicable slices of eligible records that meet the sample
    # floor count as required slices.
    fpr_pairs: list[tuple[EvidenceRecord, ValidationSlice, MetricEstimate | None]] = []
    registered_thresholds: list[dict[str, Any]] = []
    threshold_limitations: list[str] = []

    if not records:
        dimensions["language"] = _metadata_language(supported_languages, conditions)
        dimensions["text_length"] = _metadata_length(min_words, max_words, conditions)
        for name, reason in (
            ("domain_genre", "No validation evidence covers this domain."),
            ("editing_revision", "No validation evidence covers this editing regime."),
            ("generator_scope", "No validation evidence declares generator scope."),
            ("human_population", "No validation evidence declares human-population coverage."),
            (
                "human_false_positive_evidence",
                "No held-out human false-positive evidence is registered.",
            ),
            ("temporal_version_stability", "No longitudinal drift evidence is registered."),
        ):
            dimensions[name] = _base_dimension(name, reason)
    else:
        all_candidates: dict[str, list[_Candidate]] = {
            name: []
            for name in (
                "language",
                "text_length",
                "domain_genre",
                "editing_revision",
                "generator_scope",
                "human_population",
                "human_false_positive_evidence",
                "temporal_version_stability",
            )
        }
        if native_decision is not None:
            del all_candidates["human_false_positive_evidence"]
        for record in records:
            verdict = check_record_eligibility(
                record,
                identity=effective_identity,
                disjointness=(
                    disjointness.get(record.evidence_id)
                    if isinstance(disjointness, Mapping)
                    else disjointness
                ),
                artifact_verification=artifact_verification,
                now=current,
                max_age_days=max_age_days,
            )
            unbound_fields.update(verdict.unbound_identity_fields)
            if not verdict.eligible:
                ineligible_records.append((record.evidence_id, verdict.reasons))
            if record.status != "active":
                continue
            if record.available_at > current:
                continue
            for slice_ in record.slices:
                match = slice_.conditions.matches(conditions)
                if not match.applicable:
                    continue
                matched_slice_ids.append(slice_.slice_id)
                if native_decision is not None:
                    metric = slice_.metric("fpr")
                    if (
                        metric is not None
                        and record.detector_family == detector_family
                        and slice_.calibration_id == effective_identity.calibration_id
                        and _matches_fpr_regime(slice_.conditions, match, conditions)
                    ):
                        threshold_limitations.extend((*record.limitations, *slice_.limitations))
                        registered_thresholds.append(
                            {
                                "evidence_id": record.evidence_id,
                                "slice_id": slice_.slice_id,
                                "threshold": slice_.threshold,
                                "fpr": metric.to_dict(),
                                "record_eligible": verdict.eligible,
                            }
                        )
                elif verdict.eligible and slice_.adequate_samples:
                    fpr_pairs.append((record, slice_, slice_.metric("fpr")))
                for dimension in all_candidates:
                    candidate = _record_candidate(
                        record=record,
                        slice_=slice_,
                        match=match,
                        now=current,
                        max_age_days=max_age_days,
                        dimension=dimension,
                        fpr_ceiling=fpr_ceiling,
                        eligible=verdict.eligible,
                        ineligibility_reasons=verdict.reasons,
                    )
                    if candidate is not None:
                        all_candidates[dimension].append(candidate)

        for dimension, candidates in all_candidates.items():
            dimensions[dimension] = _best_candidate(candidates, dimension)

        if native_decision is None:
            dimensions["human_false_positive_evidence"] = _worst_fpr_dimension(
                dimensions["human_false_positive_evidence"],
                fpr_pairs,
                fpr_ceiling=fpr_ceiling,
            )

        # Metadata can only downgrade, never upgrade, an evidence-backed state.
        metadata_language = _metadata_language(supported_languages, conditions)
        if metadata_language.state == "out_of_scope":
            dimensions["language"] = metadata_language
        metadata_length = _metadata_length(min_words, max_words, conditions)
        if metadata_length.state == "out_of_scope":
            dimensions["text_length"] = metadata_length

    if native_decision is not None:
        threshold_limitations.extend(
            f"ineligible for support: {reason}"
            for _, reasons in ineligible_records
            for reason in reasons
        )
        dimensions["human_false_positive_evidence"] = DimensionCoverage(
            dimension="human_false_positive_evidence",
            state="unknown",
            reason=(
                "The registered thresholds do not identify the detector's native decision and "
                "abstention rules. Its human false-positive rate is unknown."
                if registered_thresholds
                else "No registered human false-positive measurement matches the input regime and detector identity."
            ),
            evidence_refs=tuple(dict.fromkeys(row["evidence_id"] for row in registered_thresholds)),
            observed={
                "scope": "detector_native_verdict",
                "native_decision": dict(native_decision),
                "registered_thresholds": registered_thresholds,
            },
            limitations=tuple(dict.fromkeys(threshold_limitations)),
        )

    limitations: list[str] = []
    if not records:
        limitations.append("No registered validation evidence for this detector version.")
    for evidence_id, reasons in ineligible_records:
        limitations.append(
            f"Record {evidence_id} is ineligible for support: " + "; ".join(reasons) + "."
        )
    if unbound_fields:
        limitations.append(
            "Identity components not attested by v1 records: "
            + ", ".join(sorted(unbound_fields))
            + "."
        )
    if any(item.state in {"unknown", "partial", "out_of_scope"} for item in dimensions.values()):
        limitations.append("At least one Trust Map dimension is not fully supported.")
    limitations.append(
        "Coverage states describe evidence applicability, not authorship probability."
    )

    return DetectorCoverage(
        detector_id=detector_id,
        detector_version=detector_version,
        detector_family=detector_family,
        dimensions=dimensions,
        record_ids=record_ids,
        matched_slice_ids=tuple(sorted(set(matched_slice_ids))),
        registry_id=registry.registry_id if registry else None,
        limitations=tuple(limitations),
    )


# ---------------------------------------------------------------------------
# Registry
# ---------------------------------------------------------------------------


class EvidenceRegistry:
    """A versioned, hash-identified collection of validation evidence records."""

    def __init__(
        self,
        records: Iterable[EvidenceRecord] = (),
        *,
        created_at_utc: str | None = None,
    ) -> None:
        """Create a registry from evaluated detector evidence.

        Args:
            records: Evidence records with unique IDs. Defaults to empty.
            created_at_utc: ISO-8601 creation timestamp. Defaults to the
                current UTC time.

        Raises:
            EvidenceError: A record ID is repeated or the timestamp is invalid.
        """
        self._records: tuple[EvidenceRecord, ...] = tuple(records)
        ids = [record.evidence_id for record in self._records]
        if len(set(ids)) != len(ids):
            raise EvidenceError("evidence_id values must be unique within a registry.")
        self._created_at_utc = _now_utc().isoformat() if created_at_utc is None else created_at_utc
        _parse_iso8601(self._created_at_utc, "created_at_utc")
        self._registry_id = self._compute_registry_id()

    def _compute_registry_id(self) -> str:
        payload = {
            "schema": REGISTRY_SCHEMA,
            "records": [record.to_dict() for record in self._ordered_records()],
        }
        return _sha256_payload(payload)

    def _ordered_records(self) -> tuple[EvidenceRecord, ...]:
        return tuple(sorted(self._records, key=lambda record: record.evidence_id))

    @property
    def registry_id(self) -> str:
        """Return the content ID computed from the schema and records.

        Returns:
            The canonical digest identifying these evidence records.
        """
        return self._registry_id

    @property
    def created_at_utc(self) -> str:
        """Return the recorded creation timestamp.

        Returns:
            The registry creation time in its serialized UTC form.
        """
        return self._created_at_utc

    @property
    def records(self) -> tuple[EvidenceRecord, ...]:
        """Return all records ordered by evidence ID.

        Returns:
            An immutable sequence of the registered evidence records.
        """
        return self._ordered_records()

    def records_for(
        self,
        detector_id: str,
        detector_version: str | None = None,
    ) -> tuple[EvidenceRecord, ...]:
        """Find evidence records for a detector.

        Args:
            detector_id: Nonempty detector identifier to match exactly.
            detector_version: Exact version to match. Omit to inspect all
                versions, including any stored wildcard-version records.

        Returns:
            Matching records ordered by evidence ID, including retracted records.

        Raises:
            EvidenceError: The detector identifier is empty or invalid.
        """
        _require_nonempty_string(detector_id, "detector_id")
        selected = [record for record in self._records if record.detector_id == detector_id]
        if detector_version is not None:
            # Exact match only (CORE-01): a stored wildcard version "*"
            # never matches a versioned query. A wildcard record can only
            # be inspected unversioned; it can never establish support.
            selected = [
                record for record in selected if record.detector_version == detector_version
            ]
        return tuple(sorted(selected, key=lambda record: record.evidence_id))

    def detector_ids(self) -> tuple[str, ...]:
        """List detectors represented by stored evidence records.

        Returns:
            A sorted tuple of distinct detector IDs.
        """
        return tuple(sorted({record.detector_id for record in self._records}))

    def record(self, evidence_id: str) -> EvidenceRecord | None:
        """Find one evidence record by identifier.

        Args:
            evidence_id: Exact record identifier.

        Returns:
            The record, or ``None`` if the identifier is absent.
        """
        for record in self._records:
            if record.evidence_id == evidence_id:
                return record
        return None

    def summary(self) -> dict[str, Any]:
        """Summarize evaluated evidence in the registry.

        Returns:
            Registry identity, detector and record counts, and the earliest
            and latest active evaluation timestamps in their recorded form.
        """
        detectors = self.detector_ids()
        active = [record for record in self._records if record.status == "active"]
        by_evaluation = sorted(
            active, key=lambda record: (record.evaluated_at, record.evaluated_at_utc)
        )
        return {
            "schema": REGISTRY_SCHEMA,
            "registry_id": self._registry_id,
            "created_at_utc": self._created_at_utc,
            "record_count": len(self._records),
            "active_record_count": len(active),
            "detector_ids": list(detectors),
            "detector_count": len(detectors),
            "slice_count": sum(len(record.slices) for record in self._records),
            "earliest_evaluation": by_evaluation[0].evaluated_at_utc if by_evaluation else None,
            "latest_evaluation": by_evaluation[-1].evaluated_at_utc if by_evaluation else None,
        }

    def to_dict(self) -> dict[str, Any]:
        """Serialize the registry to its runtime evidence format.

        Returns:
            A JSON-compatible mapping with the registry ID and records
            ordered by evidence ID.
        """
        return {
            "schema": REGISTRY_SCHEMA,
            "registry_id": self._registry_id,
            "created_at_utc": self._created_at_utc,
            "records": [record.to_dict() for record in self._ordered_records()],
        }

    @classmethod
    def from_dict(
        cls,
        payload: Mapping[str, Any],
        *,
        verify_id: bool = True,
    ) -> EvidenceRegistry:
        """Load runtime evidence from a decoded mapping.

        Args:
            payload: Mapping with the runtime registry schema and records.
            verify_id: Check a supplied registry ID against the loaded
                contents. Defaults to ``True``.

        Returns:
            A registry with a computed content ID.

        Raises:
            EvidenceError: The schema or a record is invalid, or the supplied
                ID fails verification.
        """
        _require_object(payload, "Evidence registry")
        if payload.get("schema") != REGISTRY_SCHEMA:
            raise EvidenceError("Unsupported evidence-registry schema.")
        records = [
            EvidenceRecord.from_dict(item)
            for item in _require_array(payload.get("records"), "records")
        ]
        registry = cls(records, created_at_utc=payload.get("created_at_utc"))
        supplied_id = payload.get("registry_id")
        if verify_id and supplied_id is not None and supplied_id != registry.registry_id:
            raise EvidenceError("Evidence registry hash does not match its contents.")
        return registry

    def save(self, path: str | Path) -> None:
        """Publish the runtime registry as UTF-8 JSON with LF line endings.

        Args:
            path: Destination file. Missing parent directories are created.
                An existing file is replaced after the new data is staged.

        Raises:
            OSError: The registry could not be staged or written.
        """
        rendered = json.dumps(self.to_dict(), indent=2, ensure_ascii=False, allow_nan=False) + "\n"
        atomic_write_text(path, rendered)

    @classmethod
    def load(cls, path: str | Path, *, verify_id: bool = True) -> EvidenceRegistry:
        """Read a runtime evidence registry from a local JSON file.

        Args:
            path: Path to the UTF-8 registry file.
            verify_id: Verify a supplied registry ID against the loaded records.

        Returns:
            The decoded registry.

        Raises:
            OSError: The registry file could not be read.
            UnicodeDecodeError: The file is not valid UTF-8.
            json.JSONDecodeError: The file is not valid JSON.
            EvidenceError: The decoded registry or its supplied ID is invalid.
        """
        payload = json.loads(Path(path).read_text(encoding="utf-8"))
        if not isinstance(payload, dict):
            raise EvidenceError("Evidence registry must be a JSON object.")
        return cls.from_dict(payload, verify_id=verify_id)

    def validate(self) -> list[str]:
        """Check the registry's record identifiers and local references.

        Returns:
            Issues for duplicate evidence IDs, missing superseded records,
            and blank calibration IDs, or an empty list when all checks pass.
        """
        issues: list[str] = []
        seen: set[str] = set()
        for record in self._records:
            if record.evidence_id in seen:
                issues.append(f"duplicate evidence_id: {record.evidence_id}")
            seen.add(record.evidence_id)
            if record.supersedes is not None and self.record(record.supersedes) is None:
                issues.append(f"{record.evidence_id} supersedes missing record {record.supersedes}")
            for calibration_id in record.calibration_ids:
                if not calibration_id.strip():
                    issues.append(f"{record.evidence_id} has an empty calibration_id")
        return issues

    def verify_artifacts(
        self,
        root: str | Path,
        *,
        now: datetime | str | None = None,
    ) -> RegistryVerification:
        """Check the files referenced by the registry against recorded digests.

        Args:
            root: Base directory for benchmark and run artifact paths.
            now: Assessment instant. Defaults to the current UTC time. Naive
                times are read as UTC.

        Returns:
            Verification results for each record, with file failures included
            in the result's diagnostics.

        Raises:
            EvidenceError: The assessment timestamp is invalid.
        """
        base = Path(root).resolve()
        current = _coerce_now(now).isoformat()
        errors: list[str] = []
        rows: dict[str, dict[str, Any]] = {}
        digests: dict[Path, str] = {}

        for record in self._records:
            record_errors: list[str] = []
            checks: dict[str, Any] = {}
            for label, path_value, hash_value in (
                (
                    "benchmark_artifact",
                    record.benchmark.artifact_path,
                    record.benchmark.artifact_sha256,
                ),
                (
                    "run_artifact",
                    record.provenance.run_artifact_path,
                    record.provenance.run_artifact_sha256,
                ),
            ):
                candidate = (base / path_value).resolve()
                try:
                    candidate.relative_to(base)
                except ValueError:
                    record_errors.append(f"{label} escapes the registry root")
                    checks[label] = {"path": path_value, "ok": False, "reason": "escapes_root"}
                    continue
                if not candidate.is_file():
                    record_errors.append(f"{label} is missing: {path_value}")
                    checks[label] = {"path": path_value, "ok": False, "reason": "missing"}
                    continue
                try:
                    if candidate not in digests:
                        digests[candidate] = sha256_file(candidate)
                except OSError:
                    record_errors.append(f"{label} could not be read: {path_value}")
                    checks[label] = {"path": path_value, "ok": False, "reason": "unreadable"}
                    continue
                actual = digests[candidate]
                ok = actual == hash_value
                checks[label] = {
                    "path": path_value,
                    "ok": ok,
                    "expected_sha256": hash_value,
                    "actual_sha256": actual,
                }
                if not ok:
                    record_errors.append(f"{label} hash mismatch: {path_value}")
            rows[record.evidence_id] = {
                "ok": not record_errors,
                "errors": record_errors,
                "checks": checks,
            }
            errors.extend(f"{record.evidence_id}: {message}" for message in record_errors)

        return RegistryVerification(
            verified=not errors,
            errors=tuple(errors),
            records=rows,
            checked_at_utc=current,
        )


# ---------------------------------------------------------------------------
# Convenience
# ---------------------------------------------------------------------------


def load_registry(path: str | Path, *, verify_id: bool = True) -> EvidenceRegistry:
    """Load an evidence registry from a JSON file.

    Args:
        path: Path to the serialized evidence registry.
        verify_id: Recompute and check the registry ID while loading.

    Returns:
        An evidence registry containing the loaded validation records.
    """
    return EvidenceRegistry.load(path, verify_id=verify_id)


def require_verified_artifacts(
    registry: EvidenceRegistry, root: str | Path
) -> RegistryVerification:
    """Require successful verification of the registry's evidence files.

    Args:
        registry: Runtime registry whose artifact references to check.
        root: Base directory for the referenced paths.

    Returns:
        The successful verification result with details for each record.

    Raises:
        EvidenceArtifactError: At least one artifact failed verification.
    """
    verification = registry.verify_artifacts(root=root)
    if not verification.verified:
        raise EvidenceArtifactError(
            "Evidence artifact verification failed: " + "; ".join(verification.errors[:5])
        )
    return verification


def empty_registry() -> EvidenceRegistry:
    """Construct an empty evidence registry.

    Returns:
        A registry with no records and a fixed creation timestamp.
    """
    return EvidenceRegistry((), created_at_utc="1970-01-01T00:00:00+00:00")


def coverage_for_predictions(
    predictions: Iterable[Any],
    conditions: InputConditions,
    *,
    registry: EvidenceRegistry | None = None,
    now: datetime | str | None = None,
    max_age_days: int = DEFAULT_MAX_AGE_DAYS,
    fpr_ceiling: float = DEFAULT_FPR_CEILING,
    disjointness: EvidenceProofs | None = None,
    artifact_verification: RegistryVerification | Mapping[str, Any] | None = None,
    native_verdict_fpr: bool = False,
) -> tuple[DetectorCoverage, ...]:
    """Assess evidence coverage for each prediction in order.

    Each prediction supplies the identity used to look up evidence.
    Split proofs and artifact verification bind to the corresponding
    evidence records before registered measurements can support a state.

    Args:
        predictions: Detector prediction objects or compatible objects
            exposing the detector identity and supported input metadata.
        conditions: Conditions shared by the analyzed input.
        registry: Optional registry containing validation records.
        now: Assessment time as an ISO-8601 datetime or date string, or a
            datetime. Naive values use UTC. Defaults to one current UTC
            instant for all predictions.
        max_age_days: Maximum age of qualifying evidence, in days.
        fpr_ceiling: Human false-positive upper bound required for support.
        disjointness: Split proof or proofs for the validation records.
        artifact_verification: Artifact check results for the same records.
        native_verdict_fpr: Include the observed native rule when assessing
            registered false-positive evidence.

    Returns:
        Coverage assessments in the same order as the supplied predictions.

    Raises:
        EvidenceError: The assessment time or policy limits are invalid.
    """
    current = _coerce_now(now)
    validate_assessment_policy(max_age_days, fpr_ceiling)
    rows: list[DetectorCoverage] = []
    for prediction in predictions:
        supported_length = getattr(prediction, "supported_length", None) or {}
        min_words = getattr(prediction, "min_words", None)
        max_words = getattr(prediction, "max_words", None)
        if isinstance(supported_length, Mapping):
            min_words = supported_length.get("min_words", min_words)
            max_words = supported_length.get("max_words", max_words)
        rows.append(
            assess_detector_coverage(
                detector_id=str(prediction.detector_id),
                detector_version=str(prediction.detector_version),
                detector_family=str(prediction.detector_family),
                supported_languages=getattr(prediction, "supported_languages", ()),
                min_words=min_words,
                max_words=max_words,
                conditions=conditions,
                registry=registry,
                now=current,
                max_age_days=max_age_days,
                fpr_ceiling=fpr_ceiling,
                identity=InferenceIdentity(
                    detector_id=str(prediction.detector_id),
                    detector_version=str(prediction.detector_version),
                    calibration_id=getattr(prediction, "calibration_id", None),
                ),
                disjointness=disjointness,
                artifact_verification=artifact_verification,
                native_decision=(
                    {
                        "verdict": getattr(prediction, "verdict", None),
                        "threshold": getattr(prediction, "threshold", None),
                        "score_direction": getattr(prediction, "native_score_direction", "unknown"),
                    }
                    if native_verdict_fpr
                    else None
                ),
            )
        )
    return tuple(rows)


def _matches_fpr_regime(
    slice_conditions: SliceConditions, match: SliceMatch, conditions: InputConditions
) -> bool:
    """A threshold observation must cover the joint regime the holder describes."""
    if (match.language, match.length, match.domain, match.editing) != ("match",) * 4:
        return False
    if conditions.generator is not None and conditions.generator not in slice_conditions.generators:
        return False
    return (
        conditions.human_population == "unknown"
        or conditions.human_population in slice_conditions.human_populations
    )


def aggregate_coverage_states(rows: Iterable[DetectorCoverage]) -> dict[str, str]:
    """Combine the available detector coverage for each dimension.

    Args:
        rows: Per-detector coverage results.

    Returns:
        A state for every dimension present in the input. Matching states are
        retained. A mixture containing partial or supported coverage becomes
        partial. Other mixtures become unknown.
    """
    collected: dict[str, list[str]] = {}
    for row in rows:
        for name, dimension in row.dimensions.items():
            collected.setdefault(name, []).append(dimension.state)
    aggregated: dict[str, str] = {}
    for name, states in collected.items():
        if not states:
            aggregated[name] = "unknown"
            continue
        if all(state == "supported" for state in states):
            aggregated[name] = "supported"
        elif all(state == "out_of_scope" for state in states):
            aggregated[name] = "out_of_scope"
        elif all(state == "unknown" for state in states):
            aggregated[name] = "unknown"
        elif any(state == "supported" for state in states) or any(
            state in {"supported", "partial"} for state in states
        ):
            aggregated[name] = "partial"
        else:
            aggregated[name] = "unknown"
    return aggregated


def age_days_between(earlier: str, later: str | None = None) -> float:
    """Measure elapsed time between UTC instants in days.

    Args:
        earlier: Starting instant as an ISO timestamp.
        later: Comparison instant as an ISO timestamp. Defaults to the
            current UTC time. Naive times are read as UTC.

    Returns:
        Elapsed days, with zero used when the comparison precedes the start.

    Raises:
        EvidenceError: A timestamp is invalid.
    """
    start = _parse_iso8601(earlier, "earlier")
    end = _coerce_now(later)
    return max(0.0, (end - start).total_seconds() / 86400.0)


def fresh_until(evaluated_at_utc: str, *, max_age_days: int = DEFAULT_MAX_AGE_DAYS) -> str:
    """Calculate the inclusive end of the evaluation freshness window.

    Args:
        evaluated_at_utc: Evaluation time as an ISO timestamp.
        max_age_days: Number of days to add to the evaluation time.

    Returns:
        The resulting UTC timestamp in ISO format.

    Raises:
        EvidenceError: The evaluation timestamp is invalid.
    """
    evaluated = _parse_iso8601(evaluated_at_utc, "evaluated_at_utc")
    return (evaluated + timedelta(days=max_age_days)).isoformat()


__all__ = [
    "ALLOWED_EDITING_REGIMES",
    "ALLOWED_GENERATOR_SCOPES",
    "ALLOWED_METRICS",
    "APPROVED_HELD_OUT_SPLITS",
    "DEFAULT_FPR_CEILING",
    "DEFAULT_MAX_AGE_DAYS",
    "EVIDENCE_SCHEMA",
    "MIN_AI_SAMPLES",
    "MIN_HUMAN_SAMPLES",
    "REGISTRY_SCHEMA",
    "BenchmarkProvenance",
    "DetectorCoverage",
    "DimensionCoverage",
    "DisjointnessProof",
    "EligibilityVerdict",
    "EvidenceAssessment",
    "EvidenceError",
    "EvidenceProofs",
    "EvidenceRecord",
    "EvidenceRegistry",
    "InferenceIdentity",
    "MetricEstimate",
    "RegistryVerification",
    "RunProvenance",
    "SliceConditions",
    "SliceMatch",
    "ValidationSlice",
    "age_days_between",
    "aggregate_coverage_states",
    "assess_detector_coverage",
    "canonical_json_bytes",
    "check_record_eligibility",
    "coverage_for_predictions",
    "empty_registry",
    "fresh_until",
    "load_registry",
    "sha256_file",
    "split_proof_digest",
]
