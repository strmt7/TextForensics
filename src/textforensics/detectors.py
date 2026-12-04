from __future__ import annotations

import hashlib
import importlib.metadata
import math
import time
from dataclasses import asdict, dataclass, field, replace
from typing import TYPE_CHECKING, Any, Protocol, runtime_checkable

from .conditions import EDITING_REGIMES
from .engine import (
    BUILTIN_DETECTOR_ID,
    BUILTIN_DETECTOR_MODEL_ID,
    BUILTIN_DETECTOR_PROVIDER,
    BUILTIN_DETECTOR_VERSION,
    BUILTIN_SCORE_SEMANTICS,
    analyze_text,
)
from .execution_policy import (
    CancellationToken,
    ExecutionPolicy,
    assert_execution_allowed,
)


class DetectorContractError(ValueError):
    """Raised when a detector violates the public TFDP contract."""


DETECTOR_SCHEMA_V1 = "textforensics.detector-result/v1"
DETECTOR_SCHEMA_V2 = "textforensics.detector-result/v2"
DETECTOR_EVIDENCE_SCHEMA = "textforensics.detector-evidence/v1"

_NATIVE_SCORE_DIRECTIONS = frozenset(
    {"higher_means_ai", "lower_means_ai", "not_applicable", "unknown"}
)
_SUPPORTED_EDITING_REGIMES = EDITING_REGIMES - {"unknown"} | {"*"}
_CALIBRATION_METHODS = frozenset({"platt", "temperature", "isotonic", "beta", "identity"})


@dataclass(slots=True)
class DetectorPrediction:
    """Portable detector output for the TextForensics Detector Protocol.

    TFDP/2 adds explicit score direction, score range, supported-condition
    metadata, calibration provenance and runtime provenance.  TFDP/1
    predictions remain accepted and are normalized by
    :func:`normalize_prediction`.

    Attributes:
        schema: Serialized detector-result schema version.
        detector_id: Stable identifier declared by the adapter.
        detector_version: Version of the detector that ran.
        detector_family: Method family used for categorical consensus.
        execution: Declared mode of this observation.
        score: Native instrument score, when available.
        score_semantics: Meaning of the score on the adapter's scale.
        verdict: Categorical result or abstention.
        threshold: Native decision cutoff, when reported.
        calibrated_ai_probability: Probability from the applicable
            calibration artifact, when available.
        calibration_id: Identifier for the supplied calibrated probability.
        reliability: Optional adapter-specific diagnostic reliability.
        supported_languages: Language tags declared by the adapter.
        min_words: Legacy minimum text length.
        evidence: Structured analyzer evidence for this observation.
        warnings: Human-readable output limitations.
        runtime_ms: Elapsed execution time in milliseconds.
        native_score_direction: Orientation of higher native scores.
        score_range: Declared lower and upper bounds of the native scale.
        supported_length: Declared minimum and maximum word counts.
        supported_domains: Domains declared by the adapter.
        supported_editing_regimes: Editing regimes declared by the adapter.
        supported_generators: Generators declared by the adapter.
        calibration: Structured calibration provenance.
        runtime: Structured execution and provider provenance.
        evidence_schema: Version of the structured evidence contract.
        protocol_version: Version of the detector protocol used by the adapter.
        normalized_from: Earlier schema used to create a normalized result.
    """

    schema: str
    detector_id: str
    detector_version: str
    detector_family: str
    execution: str
    score: float | None
    score_semantics: str
    verdict: str
    threshold: float | None
    calibrated_ai_probability: float | None = None
    calibration_id: str | None = None
    reliability: float | None = None
    supported_languages: list[str] = field(default_factory=list)
    min_words: int | None = None
    evidence: list[dict[str, Any]] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    runtime_ms: float | None = None
    native_score_direction: str = "unknown"
    score_range: list[float] | None = None
    supported_length: dict[str, int | None] | None = None
    supported_domains: list[str] = field(default_factory=list)
    supported_editing_regimes: list[str] = field(default_factory=list)
    supported_generators: list[str] = field(default_factory=list)
    calibration: dict[str, Any] | None = None
    runtime: dict[str, Any] | None = None
    evidence_schema: str = DETECTOR_EVIDENCE_SCHEMA
    protocol_version: str = "TFDP/2"
    normalized_from: str | None = None

    def validate(self, *, detector: Detector | None = None) -> DetectorPrediction:
        """Validate and normalize this prediction in place.

        Args:
            detector: The adapter whose identity the prediction must match,
                when supplied.

        Returns:
            This prediction after contract validation.

        Raises:
            DetectorContractError: The prediction violates the detector
                protocol or the supplied adapter identity.
        """
        validate_prediction(self, detector=detector)
        return self

    def to_dict(self) -> dict[str, Any]:
        """Convert the prediction fields to a serializable dictionary.

        Returns:
            A copy of the observation, including its provenance and
            limitations.
        """
        return asdict(self)


@dataclass(slots=True)
class DetectorFailure:
    """Record a detector execution failure.

    Attributes:
        detector_id: Identifier of the adapter that failed.
        detector_version: Version declared by that adapter.
        detector_family: Method family declared by that adapter.
        error_type: Category of the failure.
        message: Human-readable failure summary.
        runtime_ms: Elapsed execution time in milliseconds.
    """

    detector_id: str
    detector_version: str
    detector_family: str
    error_type: str
    message: str
    runtime_ms: float

    def to_dict(self) -> dict[str, Any]:
        """Convert a detector failure to a serializable dictionary.

        Returns:
            The detector identity, failure category and message, and
            elapsed time.
        """
        return asdict(self)


@dataclass(slots=True)
class PluginHealth:
    entry_point: str
    status: str
    detector_id: str | None = None
    error_type: str | None = None
    message: str | None = None

    def to_dict(self) -> dict[str, Any]:
        """Convert adapter discovery status to a dictionary.

        Returns:
            The entry point's status and any detector or failure metadata.
        """
        return asdict(self)


@dataclass(slots=True)
class DetectorRegistry:
    """Hold discovered detector instances and their discovery results.

    Attributes:
        detectors: Usable detector adapters indexed by ID.
        plugin_health: Discovery status for built-in and plugin entries.
    """

    detectors: dict[str, Detector] = field(default_factory=dict)
    plugin_health: list[PluginHealth] = field(default_factory=list)


@runtime_checkable
class Detector(Protocol):
    """A detector adapter.

    A detector MAY additionally declare two optional class attributes:

    - ``deterministic: bool | None`` — ``True`` when the detector
      re-runs exactly on the same text (same score, verdict and
      version), ``False`` when it may not (for example a sampled LLM
      adapter), ``None`` (or absent) when determinism is unknown.
    - ``determinism_reason: str | None`` — why the detector is (not)
      deterministic, recorded at seal time when the detector is
      declared non-deterministic.

    These are deliberately NOT protocol members: this protocol is
    ``runtime_checkable``, and ``isinstance`` against it rejects any
    object missing a declared member, so making them members would
    break every existing detector that does not declare them.  They
    are read with :func:`detector_determinism`, which treats a
    missing or ``None`` declaration as ``"unknown"``.
    """

    detector_id: str
    detector_version: str
    detector_family: str

    def detect(self, text: str) -> DetectorPrediction:
        """Measure detector signals for one input.

        Args:
            text: The text submitted to the adapter.

        Returns:
            The detector observation in the TextForensics Detector Protocol.
        """
        ...


DETERMINISM_VALUES = frozenset({"deterministic", "non_deterministic", "unknown"})


def detector_determinism(detector: Any) -> tuple[str, str | None]:
    """Read the determinism declaration of a detector adapter.

    Args:
        detector: Adapter that may declare ``deterministic`` and
            ``determinism_reason`` attributes.

    Returns:
        The declared determinism state and optional reason. A missing or
        invalid flag yields ``unknown``.
    """
    declared = getattr(detector, "deterministic", None)
    if declared is True:
        value = "deterministic"
    elif declared is False:
        value = "non_deterministic"
    else:
        value = "unknown"
    reason = getattr(detector, "determinism_reason", None)
    if not isinstance(reason, str) or not reason.strip():
        reason = None
    return value, reason


def _require_nonempty_string(value: Any, field_name: str) -> None:
    if not isinstance(value, str) or not value.strip():
        raise DetectorContractError(f"{field_name} must be a non-empty string.")


def _require_finite_number(value: Any, field_name: str) -> None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise DetectorContractError(f"{field_name} must be a finite number.")
    if not math.isfinite(float(value)):
        raise DetectorContractError(f"{field_name} must be finite.")


_FORBIDDEN_EVIDENCE_KEYS = {
    "text",
    "raw_text",
    "source_text",
    "document_text",
    "content",
    "snippet",
    "quote",
    "excerpt",
}


def _forbidden_evidence_paths(value: Any, path: str = "evidence") -> list[str]:
    found: list[str] = []
    if isinstance(value, dict):
        for key, child in value.items():
            key_string = str(key)
            child_path = f"{path}.{key_string}"
            if key_string.strip().lower() in _FORBIDDEN_EVIDENCE_KEYS:
                found.append(child_path)
            found.extend(_forbidden_evidence_paths(child, child_path))
    elif isinstance(value, list):
        for index, child in enumerate(value):
            found.extend(_forbidden_evidence_paths(child, f"{path}[{index}]"))
    return found


def _iter_strings(value: Any):
    if isinstance(value, str):
        yield value
    elif isinstance(value, dict):
        for child in value.values():
            yield from _iter_strings(child)
    elif isinstance(value, list):
        for child in value:
            yield from _iter_strings(child)


def _normalize_for_echo_check(value: str) -> str:
    return " ".join(value.split())


def _validate_no_source_echo(prediction: DetectorPrediction, source_text: str) -> None:
    source = _normalize_for_echo_check(source_text)
    if not source:
        return

    candidates = list(prediction.warnings)
    candidates.extend(_iter_strings(prediction.evidence))
    for candidate in candidates:
        normalized = _normalize_for_echo_check(candidate)
        if not normalized:
            continue
        exact_source = normalized == source and len(source) >= 8
        long_excerpt = len(normalized) >= 32 and normalized in source
        source_embedded = len(source) >= 32 and source in normalized
        if exact_source or long_excerpt or source_embedded:
            raise DetectorContractError("Detector output appears to echo submitted source text.")


def normalize_prediction(prediction: DetectorPrediction) -> DetectorPrediction:
    """Normalize a TFDP/1 observation to the TFDP/2 fields in place.

    Args:
        prediction: Detector observation in TFDP/1 or TFDP/2.

    Returns:
        The original prediction object. Legacy observations record the
        originating version, and undeclared score direction stays unknown.

    Raises:
        DetectorContractError: The prediction type or protocol schema is
            unsupported.
    """
    if not isinstance(prediction, DetectorPrediction):
        raise DetectorContractError("Detector must return DetectorPrediction.")
    if prediction.schema == DETECTOR_SCHEMA_V2:
        return prediction
    if prediction.schema != DETECTOR_SCHEMA_V1:
        raise DetectorContractError("Unsupported detector-result schema.")

    prediction.schema = DETECTOR_SCHEMA_V2
    prediction.protocol_version = "TFDP/1"
    prediction.normalized_from = DETECTOR_SCHEMA_V1
    if prediction.native_score_direction == "unknown" and prediction.score is not None:
        # TFDP/1 did not declare direction.  ``unknown`` is retained rather
        # than guessed from score_semantics prose.
        prediction.native_score_direction = "unknown"
    if prediction.supported_length is None and prediction.min_words is not None:
        prediction.supported_length = {
            "min_words": prediction.min_words,
            "max_words": None,
        }
    if prediction.runtime is None:
        prediction.runtime = {"mode": prediction.execution}
    return prediction


def _validate_string_list(values: Any, field_name: str) -> None:
    if not isinstance(values, list) or any(
        not isinstance(item, str) or not item.strip() for item in values
    ):
        raise DetectorContractError(f"{field_name} must be a list of non-empty strings.")


def _validate_supported_length(value: Any) -> None:
    if value is None:
        return
    if not isinstance(value, dict):
        raise DetectorContractError("supported_length must be an object or null.")
    unknown = set(value) - {"min_words", "max_words"}
    if unknown:
        raise DetectorContractError(
            f"supported_length has unknown key(s): {', '.join(sorted(unknown))}."
        )
    if not value:
        raise DetectorContractError("supported_length must declare at least one bound.")
    minimum = value.get("min_words")
    maximum = value.get("max_words")
    for name, bound in (("min_words", minimum), ("max_words", maximum)):
        if bound is None:
            continue
        if isinstance(bound, bool) or not isinstance(bound, int):
            raise DetectorContractError(f"supported_length.{name} must be an integer or null.")
        if bound < 0:
            raise DetectorContractError(f"supported_length.{name} must be non-negative.")
    if minimum is not None and maximum is not None and minimum > maximum:
        raise DetectorContractError(
            "supported_length.min_words cannot exceed supported_length.max_words."
        )


def _validate_score_range(prediction: DetectorPrediction) -> None:
    if prediction.score_range is None:
        return
    if not isinstance(prediction.score_range, (list, tuple)) or len(prediction.score_range) != 2:
        raise DetectorContractError("score_range must be a two-element sequence or null.")
    minimum = prediction.score_range[0]
    maximum = prediction.score_range[1]
    _require_finite_number(minimum, "score_range[0]")
    _require_finite_number(maximum, "score_range[1]")
    if float(minimum) >= float(maximum):
        raise DetectorContractError("score_range minimum must be below maximum.")
    if prediction.score is not None and not (
        float(minimum) <= float(prediction.score) <= float(maximum)
    ):
        raise DetectorContractError("score lies outside the declared score_range.")


def _validate_calibration_metadata(prediction: DetectorPrediction) -> None:
    if prediction.calibration is None:
        return
    if not isinstance(prediction.calibration, dict):
        raise DetectorContractError("calibration must be an object or null.")
    calibration_id = prediction.calibration.get("calibration_id")
    _require_nonempty_string(calibration_id, "calibration.calibration_id")
    method = prediction.calibration.get("method")
    if method not in _CALIBRATION_METHODS:
        raise DetectorContractError(
            f"calibration.method must be one of {', '.join(sorted(_CALIBRATION_METHODS))}."
        )
    fingerprint = prediction.calibration.get("evaluation_fingerprint")
    if fingerprint is not None and (
        not isinstance(fingerprint, str)
        or len(fingerprint) != 64
        or any(character not in "0123456789abcdef" for character in fingerprint)
    ):
        raise DetectorContractError(
            "calibration.evaluation_fingerprint must be a 64-character lowercase hex digest."
        )
    # CC-17: the binding check refuses an id mismatch and any recorded identity that does not match.
    _validate_calibration_binding(prediction, calibration_id)


def _validate_runtime_metadata(prediction: DetectorPrediction) -> None:
    if prediction.runtime is None:
        return
    if not isinstance(prediction.runtime, dict):
        raise DetectorContractError("runtime must be an object or null.")
    mode = prediction.runtime.get("mode")
    if mode not in {"local", "remote"}:
        raise DetectorContractError("runtime.mode must be 'local' or 'remote'.")
    if mode != prediction.execution:
        raise DetectorContractError("runtime.mode must match execution.")
    for key in ("provider", "provider_version", "model_id", "device"):
        value = prediction.runtime.get(key)
        if value is not None and (not isinstance(value, str) or not value.strip()):
            raise DetectorContractError(f"runtime.{key} must be a non-empty string or null.")


def validate_prediction(
    prediction: DetectorPrediction,
    *,
    detector: Detector | None = None,
) -> None:
    """Check a detector observation against the protocol.

    Legacy predictions are normalized in place before validation.

    Args:
        prediction: The observation to validate.
        detector: Optional adapter whose identifier, family, and version
            must agree with the observation.

    Raises:
        DetectorContractError: The observation violates the protocol or
            the supplied detector identity.
    """
    if not isinstance(prediction, DetectorPrediction):
        raise DetectorContractError("Detector must return DetectorPrediction.")

    normalize_prediction(prediction)

    if prediction.protocol_version not in {"TFDP/1", "TFDP/2"}:
        raise DetectorContractError("Unsupported detector protocol version.")
    if prediction.evidence_schema != DETECTOR_EVIDENCE_SCHEMA:
        raise DetectorContractError("Unsupported detector-evidence schema.")
    if prediction.native_score_direction not in _NATIVE_SCORE_DIRECTIONS:
        raise DetectorContractError("Invalid native_score_direction.")

    for name in (
        "detector_id",
        "detector_version",
        "detector_family",
        "score_semantics",
    ):
        _require_nonempty_string(getattr(prediction, name), name)

    if prediction.execution not in {"local", "remote"}:
        raise DetectorContractError("execution must be 'local' or 'remote'.")

    if prediction.verdict not in {"ai_like", "human_like", "abstain"}:
        raise DetectorContractError("verdict must be 'ai_like', 'human_like', or 'abstain'.")

    if prediction.score is not None:
        _require_finite_number(prediction.score, "score")

    if prediction.threshold is not None:
        _require_finite_number(prediction.threshold, "threshold")

    if prediction.calibrated_ai_probability is not None:
        _require_finite_number(
            prediction.calibrated_ai_probability,
            "calibrated_ai_probability",
        )
        probability = float(prediction.calibrated_ai_probability)
        if not 0.0 <= probability <= 1.0:
            raise DetectorContractError("calibrated_ai_probability must be between 0 and 1.")
        _require_nonempty_string(prediction.calibration_id, "calibration_id")
    elif prediction.calibration_id is not None:
        raise DetectorContractError(
            "calibration_id cannot be set without calibrated_ai_probability."
        )

    if prediction.reliability is not None:
        _require_finite_number(prediction.reliability, "reliability")
        if not 0.0 <= float(prediction.reliability) <= 1.0:
            raise DetectorContractError("reliability must be between 0 and 1.")

    if prediction.min_words is not None:
        if isinstance(prediction.min_words, bool) or not isinstance(prediction.min_words, int):
            raise DetectorContractError("min_words must be an integer or null.")
        if prediction.min_words < 0:
            raise DetectorContractError("min_words must be non-negative.")

    if prediction.runtime_ms is not None:
        _require_finite_number(prediction.runtime_ms, "runtime_ms")
        if float(prediction.runtime_ms) < 0:
            raise DetectorContractError("runtime_ms must be non-negative.")

    if not isinstance(prediction.supported_languages, list) or any(
        not isinstance(item, str) or not item.strip() for item in prediction.supported_languages
    ):
        raise DetectorContractError("supported_languages must be a list of non-empty strings.")

    _validate_supported_length(prediction.supported_length)
    if (
        prediction.supported_length is not None
        and prediction.min_words is not None
        and prediction.supported_length.get("min_words") != prediction.min_words
    ):
        raise DetectorContractError("supported_length.min_words does not match min_words.")
    _validate_score_range(prediction)
    _validate_calibration_metadata(prediction)
    _validate_runtime_metadata(prediction)
    _validate_string_list(prediction.supported_domains, "supported_domains")
    _validate_string_list(prediction.supported_editing_regimes, "supported_editing_regimes")
    _validate_string_list(prediction.supported_generators, "supported_generators")
    invalid_editing = set(prediction.supported_editing_regimes) - _SUPPORTED_EDITING_REGIMES
    if invalid_editing:
        raise DetectorContractError(
            "supported_editing_regimes contains unsupported value(s): "
            f"{', '.join(sorted(invalid_editing))}."
        )
    if prediction.normalized_from not in {None, DETECTOR_SCHEMA_V1}:
        raise DetectorContractError("normalized_from must be null or a TFDP/1 schema.")

    if not isinstance(prediction.warnings, list) or any(
        not isinstance(item, str) for item in prediction.warnings
    ):
        raise DetectorContractError("warnings must be a list of strings.")

    if not isinstance(prediction.evidence, list) or any(
        not isinstance(item, dict) for item in prediction.evidence
    ):
        raise DetectorContractError("evidence must be a list of objects.")

    forbidden_paths = _forbidden_evidence_paths(prediction.evidence)
    if forbidden_paths:
        raise DetectorContractError("Detector evidence must not embed raw source-text fields.")

    if detector is not None:
        for attr in ("detector_id", "detector_version", "detector_family"):
            if getattr(prediction, attr) != getattr(detector, attr):
                raise DetectorContractError(
                    f"Prediction {attr} does not match the detector adapter."
                )


class BuiltinHeuristicDetector:
    detector_id = BUILTIN_DETECTOR_ID
    detector_version = BUILTIN_DETECTOR_VERSION
    detector_family = "stylometric-heuristic"
    # Pure function of the input text: re-running it returns the same
    # score, verdict and version, so replay can reproduce it exactly.
    deterministic = True
    determinism_reason = None

    def detect(self, text: str) -> DetectorPrediction:
        """Run the built-in pattern detector on local text.

        Args:
            text: Non-empty input to analyze.

        Returns:
            A native heuristic score, categorical verdict, and supporting
            analyzer summaries and warnings.

        Raises:
            ValueError: The input is invalid for analysis.
        """
        started = time.perf_counter()
        result = analyze_text(text)
        if result.verdict == "machine_like_patterns":
            verdict = "ai_like"
        elif result.verdict == "human_like_patterns":
            verdict = "human_like"
        else:
            verdict = "abstain"

        evidence = [
            {
                "analyzer": analyzer.name,
                "score": round(analyzer.score, 4),
                "reliability": round(analyzer.reliability, 4),
            }
            for analyzer in result.analyzers
        ]

        prediction = DetectorPrediction(
            schema=DETECTOR_SCHEMA_V2,
            detector_id=self.detector_id,
            detector_version=self.detector_version,
            detector_family=self.detector_family,
            execution="local",
            score=result.score,
            score_semantics=BUILTIN_SCORE_SEMANTICS,
            verdict=verdict,
            threshold=None,
            calibrated_ai_probability=None,
            calibration_id=None,
            reliability=result.diagnostic_reliability,
            supported_languages=["en"],
            min_words=80,
            evidence=evidence,
            warnings=[
                *result.warnings,
                (
                    "The reliability value is an uncalibrated heuristic diagnostic "
                    "for the built-in baseline."
                ),
            ],
            runtime_ms=round((time.perf_counter() - started) * 1000, 3),
            native_score_direction="higher_means_ai",
            score_range=[0.0, 1.0],
            supported_length={"min_words": 80, "max_words": None},
            supported_domains=[],
            supported_editing_regimes=[],
            supported_generators=[],
            calibration=None,
            runtime={
                "mode": "local",
                "provider": BUILTIN_DETECTOR_PROVIDER,
                "provider_version": self.detector_version,
                "model_id": BUILTIN_DETECTOR_MODEL_ID,
                "device": "cpu",
            },
        )
        return prediction.validate(detector=self)


_BUILTINS: dict[str, type[Detector]] = {
    BuiltinHeuristicDetector.detector_id: BuiltinHeuristicDetector,
}


def _entry_points() -> list[Any]:
    try:
        eps = importlib.metadata.entry_points()
        selected = (
            eps.select(group="textforensics.detectors")
            if hasattr(eps, "select")
            else eps.get("textforensics.detectors", [])
        )
        return list(selected)
    except Exception:
        return []


def discover_detector_registry() -> DetectorRegistry:
    """Discover the built-in and installed detector adapters.

    Returns:
        A registry of usable detector instances indexed by ID, with
        discovery diagnostics for the built-in and plugin entries.
    """
    found: dict[str, Detector] = {}
    health: list[PluginHealth] = []

    for detector_id, detector_class in _BUILTINS.items():
        detector = detector_class()
        found[detector_id] = detector
        health.append(
            PluginHealth(
                entry_point="builtin",
                status="ok",
                detector_id=detector_id,
            )
        )

    for entry_point in _entry_points():
        entry_name = getattr(entry_point, "name", repr(entry_point))
        try:
            candidate = entry_point.load()()
            if not isinstance(candidate, Detector):
                raise DetectorContractError(
                    "Plugin object does not implement the Detector protocol."
                )
            for attr in ("detector_id", "detector_version", "detector_family"):
                _require_nonempty_string(getattr(candidate, attr, None), attr)
            if candidate.detector_id in found:
                raise DetectorContractError(f"Duplicate detector_id: {candidate.detector_id}")
            found[candidate.detector_id] = candidate
            health.append(
                PluginHealth(
                    entry_point=entry_name,
                    status="ok",
                    detector_id=candidate.detector_id,
                )
            )
        except Exception as exc:
            health.append(
                PluginHealth(
                    entry_point=entry_name,
                    status="error",
                    error_type=type(exc).__name__,
                    message="Plugin could not be loaded or failed contract validation.",
                )
            )

    return DetectorRegistry(detectors=found, plugin_health=health)


def discover_detectors() -> dict[str, Detector]:
    """Discover the available detector instances.

    Returns:
        A mapping of detector IDs to instances.
    """
    return discover_detector_registry().detectors


def list_detector_metadata(*, registry: DetectorRegistry | None = None) -> list[dict[str, str]]:
    """List the identities of discovered detectors.

    Args:
        registry: Optional discovery result to reuse. Omit to discover adapters.

    Returns:
        Detector ID, detector version, and method family for each usable
        adapter, ordered by detector ID.
    """
    if registry is None:
        registry = discover_detector_registry()
    return [
        {
            "detector_id": item.detector_id,
            "detector_version": item.detector_version,
            "detector_family": item.detector_family,
        }
        for item in sorted(registry.detectors.values(), key=lambda x: x.detector_id)
    ]


def list_detector_health(*, registry: DetectorRegistry | None = None) -> list[dict[str, Any]]:
    """List the recorded discovery status of detector adapters.

    Args:
        registry: Optional discovery result to reuse. Omit to discover adapters.

    Returns:
        Serialized health rows for the built-in and plugin entries.
    """
    if registry is None:
        registry = discover_detector_registry()
    return [row.to_dict() for row in registry.plugin_health]


def list_detector_inventory(*, include_health: bool = True) -> dict[str, Any]:
    """Build the detector catalog from a single discovery result.

    Args:
        include_health: Include serialized discovery results when true.

    Returns:
        Detector identities and plugin health. The health list is empty when
        ``include_health`` is false.
    """
    registry = discover_detector_registry()
    return {
        "detectors": list_detector_metadata(registry=registry),
        "plugin_health": list_detector_health(registry=registry) if include_health else [],
    }


def detector_execution(detector: Any) -> str:
    """Read the execution mode declared by an adapter.

    Args:
        detector: Adapter that may supply an ``execution`` mode or a
            boolean ``remote`` flag.

    Returns:
        The declared ``local`` or ``remote`` mode, or ``unknown`` when the
        metadata is unavailable.
    """
    declared = getattr(detector, "execution", None)
    if declared in {"local", "remote"}:
        return str(declared)
    remote = getattr(detector, "remote", None)
    if remote is True:
        return "remote"
    if remote is False:
        return "local"
    return "unknown"


def is_remote_detector(detector: Any) -> bool:
    """Check whether an adapter declares remote execution.

    Args:
        detector: Adapter to inspect.

    Returns:
        Whether the declared mode is remote.
    """
    return detector_execution(detector) == "remote"


def filter_detectors_by_policy(
    detectors: list[Detector],
    policy: ExecutionPolicy,
) -> tuple[list[Detector], list[dict[str, str]]]:
    """Select adapters allowed by the caller's execution policy.

    Args:
        detectors: Candidate adapters in execution order.
        policy: Policy governing which adapters can run.

    Returns:
        The allowed adapters in their original order and a list of skipped
        detector IDs with reasons. The returned observations are checked
        again by the execution boundary.
    """
    allowed: list[Detector] = []
    skipped: list[dict[str, str]] = []
    for detector in detectors:
        detector_id = str(getattr(detector, "detector_id", "unknown"))
        if is_remote_detector(detector) and not policy.allows_remote(detector_id):
            skipped.append({"detector_id": detector_id, "reason": "remote_not_consented"})
        else:
            allowed.append(detector)
    return allowed, skipped


def _remote_not_consented_failure(detector: Any, started: float) -> DetectorFailure:
    """Build the failure record for a remote detector refused by policy."""
    return DetectorFailure(
        detector_id=str(getattr(detector, "detector_id", "unknown")),
        detector_version=str(getattr(detector, "detector_version", "unknown")),
        detector_family=str(getattr(detector, "detector_family", "unknown")),
        error_type="RemoteNotConsented",
        message=(
            "Remote detector execution was refused by the execution "
            "policy: no explicit consent for this detector."
        ),
        runtime_ms=round((time.perf_counter() - started) * 1000, 3),
    )


def execute_detector(
    detector: Detector,
    text: str,
    *,
    policy: ExecutionPolicy | None = None,
    cancellation: CancellationToken | None = None,
) -> tuple[DetectorPrediction | None, DetectorFailure | None]:
    """Execute one detector under the caller's execution policy.

    A stop or cancellation interrupts the operation before or after a
    detector call. The default policy uses local execution. Remote
    observations require explicit consent for the detector ID.

    Args:
        detector: Adapter to execute.
        text: Input prepared for the detector.
        policy: Execution permissions and any input byte limit.
        cancellation: Optional caller-provided cancellation token.

    Returns:
        A pair containing the validated prediction or the recorded failure,
        with the other element set to ``None``.

    Raises:
        ValueError: The input is larger than the configured byte limit.
        ExecutionCancelled: The caller cancels the operation.
        EmergencyStopError: The shared execution stop is active.
    """
    effective_policy = policy or ExecutionPolicy.default_local_only()
    assert_execution_allowed(effective_policy, cancellation=cancellation)
    started = time.perf_counter()
    if (
        effective_policy.max_input_bytes is not None
        and len(text.encode("utf-8")) > effective_policy.max_input_bytes
    ):
        raise ValueError(
            f"Text exceeds the configured input limit of {effective_policy.max_input_bytes} bytes."
        )
    detector_id = str(getattr(detector, "detector_id", "unknown"))
    if is_remote_detector(detector) and not effective_policy.allows_remote(detector_id):
        return None, _remote_not_consented_failure(detector, started)
    try:
        prediction = detector.detect(text)
        validate_prediction(prediction, detector=detector)
        _validate_no_source_echo(prediction, text)
    except Exception as exc:
        elapsed = round((time.perf_counter() - started) * 1000, 3)
        return None, DetectorFailure(
            detector_id=str(getattr(detector, "detector_id", "unknown")),
            detector_version=str(getattr(detector, "detector_version", "unknown")),
            detector_family=str(getattr(detector, "detector_family", "unknown")),
            error_type=type(exc).__name__,
            message=(
                "Detector execution failed. Raw exception text is intentionally "
                "omitted to avoid leaking submitted content."
            ),
            runtime_ms=elapsed,
        )
    # Post-call gates run outside the failure conversion above: a stop
    # or cancellation is terminal, never an ordinary detector failure.
    assert_execution_allowed(effective_policy, cancellation=cancellation)
    if prediction.execution == "remote" and not effective_policy.allows_remote(
        prediction.detector_id
    ):
        return None, _remote_not_consented_failure(detector, started)
    if prediction.runtime_ms is None:
        prediction.runtime_ms = round((time.perf_counter() - started) * 1000, 3)
    return prediction, None


def text_sha256(text: str) -> str:
    """Hash the UTF-8 bytes of input text.

    Args:
        text: Text in the representation to hash.

    Returns:
        The hexadecimal SHA-256 digest.
    """
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def run_all_detectors(
    text: str,
    *,
    policy: ExecutionPolicy | None = None,
    cancellation: CancellationToken | None = None,
) -> list[dict[str, Any]]:
    """Run the discovered detector adapters and collect their observations.

    Args:
        text: Input prepared for analysis.
        policy: Optional detector execution policy. The default uses
            local execution.
        cancellation: Optional caller-provided cancellation token.

    Returns:
        Prediction or failure mappings in detector order. Failure
        mappings set ``failed`` to true. A stop or cancellation terminates
        the operation.

    Raises:
        ValueError: The input is larger than the configured byte limit.
        ExecutionCancelled: The caller cancels the operation.
        EmergencyStopError: The shared execution stop is active.
    """
    effective_policy = policy or ExecutionPolicy.default_local_only()
    assert_execution_allowed(effective_policy, cancellation=cancellation)
    registry = discover_detector_registry()
    detector_list = list(registry.detectors.values())

    results = []
    for detector in detector_list:
        prediction, failure = execute_detector(
            detector, text, policy=effective_policy, cancellation=cancellation
        )
        if prediction is not None:
            row = prediction.to_dict()
            value, reason = detector_determinism(detector)
            row["determinism"] = value
            row["determinism_reason"] = reason
            results.append(row)
        elif failure is not None:
            results.append(
                {
                    "detector_id": failure.detector_id,
                    "detector_version": failure.detector_version,
                    "detector_family": failure.detector_family,
                    "error_type": failure.error_type,
                    "message": failure.message,
                    "runtime_ms": failure.runtime_ms,
                    "failed": True,
                }
            )

    return results


# ---------------------------------------------------------------------------
# Adapter-level calibration binding (audit W6, CC-17 / CORE-05)
# ---------------------------------------------------------------------------
# The CalibrationManager API (W2) already requires an exact
# InferenceIdentity to select or apply an artifact — but no production
# call site threaded an identity through the adapter layer, so a curve
# fitted for a stale detector version, provider, model or configuration
# could be bound to a current prediction without any check. These
# functions are that call site: the identity is derived from the
# prediction (and its adapter) itself, and any mismatch — stale
# version, provider, model, semantics, config or regime, or a
# partially-bound identity — refuses the binding fail-closed. Nothing
# here changes the uncalibrated paths: predictions without calibration
# are untouched, and a refused binding leaves the input prediction
# uncalibrated rather than silently stamping a probability on it.
#
# These functions are appended here, after all existing code, so the
# line numbers of the functions above — and the mutation-baseline
# entries pinned to them — do not move. The two imports they need
# (``evidence`` for InferenceIdentity, ``calibration`` for
# CalibrationArtifact) are deferred to call time: ``calibration``
# imports ``benchmark``, which imports this module, so a top-level
# import would be circular.


def _identity_native_score_semantics(prediction: DetectorPrediction) -> str | None:
    """Identity descriptor for a prediction's native score (CC-17).

    The calibration layer's ``native_score_semantics`` is the
    normalised ``"{input_semantics}_{direction}"`` vocabulary — an
    eligible artifact's semantics must equal its curve's input
    semantics and direction — so it is derived from the prediction's
    controlled ``native_score_direction``, NOT from the free-text
    ``score_semantics`` (which no eligible artifact can record: deriving
    from it would make every binding refuse, including a genuinely
    matching curve). A [0, 1] native score is a probability-domain
    input to the curve, hence the ``"probability_"`` prefix; "probability"
    here names the input domain, not a claim that the raw score is a
    probability. An unknown or non-applicable direction has no
    descriptor and stays unbound, so binding refuses fail-closed.
    """
    if prediction.native_score_direction in {"higher_means_ai", "lower_means_ai"}:
        return f"probability_{prediction.native_score_direction}"
    return None


def _validate_calibration_binding(prediction: DetectorPrediction, calibration_id: str) -> None:
    """Refuse calibration metadata bound to a stale identity (CC-17).

    Called from :func:`_validate_calibration_metadata`: the
    prediction's ``calibration_id`` must match the ``calibration``
    dict's, and a ``calibration`` dict may record the inference
    identity the curve was fitted for (``detector_id``,
    ``detector_version``, ``provider``, ``model``,
    ``native_score_semantics``, ``config_hash``). Any such field that
    is present must agree with the prediction's own identity: a curve
    fitted for another detector version, provider, model or score
    semantics cannot be silently bound to this prediction — the
    prediction is refused instead. A declared ``config_hash`` must
    additionally be a 64-character lowercase hex digest. Fields the
    prediction cannot determine have no prediction-side counterpart
    and are not cross-checked here: ``regime`` (the prediction declares
    supported regimes, not the regime of the text at hand) is enforced
    where a curve is applied (:func:`apply_calibration`, via the
    artifact's exact identity match), and an absent field is simply
    unbound, never assumed.
    """
    if prediction.calibration_id is not None and prediction.calibration_id != calibration_id:
        raise DetectorContractError("calibration.calibration_id does not match calibration_id.")
    calibration = prediction.calibration
    if calibration is None:
        return
    runtime = prediction.runtime if isinstance(prediction.runtime, dict) else None
    expected: dict[str, Any] = {
        "detector_id": prediction.detector_id,
        "detector_version": prediction.detector_version,
        "provider": runtime.get("provider") if runtime is not None else None,
        "model": runtime.get("model_id") if runtime is not None else None,
        "native_score_semantics": _identity_native_score_semantics(prediction),
    }
    for field_name, current in expected.items():
        declared = calibration.get(field_name)
        if declared is None:
            continue
        if not isinstance(declared, str) or not declared.strip():
            raise DetectorContractError(
                f"calibration.{field_name} must be a non-empty string or null."
            )
        if current is None or declared != current:
            raise DetectorContractError(
                f"calibration.{field_name} {declared!r} does not match the "
                f"prediction's {field_name} {current!r}: the calibration was "
                "fitted for a different inference identity and must not be "
                "bound to this prediction."
            )
    config_hash = calibration.get("config_hash")
    if config_hash is not None and (
        not isinstance(config_hash, str)
        or len(config_hash) != 64
        or any(character not in "0123456789abcdef" for character in config_hash)
    ):
        raise DetectorContractError(
            "calibration.config_hash must be a 64-character lowercase hex digest."
        )


def inference_identity_for_prediction(
    prediction: DetectorPrediction,
    *,
    detector: Detector | None = None,
    config_hash: str | None = None,
    regime: str | None = None,
) -> InferenceIdentity:
    """Derive the current inference identity of a detector prediction.

    The identity is built from the prediction's own fields — detector
    id/version, runtime provider/model, score semantics and calibration
    id — so it states exactly what ran. ``config_hash`` and ``regime``
    have no prediction-side field and must be supplied by the caller;
    leaving them ``None`` yields a partially-bound identity, which can
    never select or apply an artifact. The score semantics in the
    identity is the calibration layer's normalised descriptor derived
    from the prediction's ``native_score_direction`` (see
    :func:`_identity_native_score_semantics`), not the free-text
    ``score_semantics``. The prediction is validated first (against
    ``detector`` when given, as in :func:`execute_detector`): no identity
    is derived from a contract-violating prediction.

    Args:
        prediction: Protocol response to validate and identify.
        detector: Optional adapter to check against the response identity.
        config_hash: Digest of the inference configuration, when available.
        regime: Input regime to bind, when available.

    Returns:
        Identity combining the validated response and caller declarations.

    Raises:
        DetectorContractError: The response violates the detector protocol.
    """
    from .evidence import InferenceIdentity

    validate_prediction(prediction, detector=detector)
    runtime = prediction.runtime if isinstance(prediction.runtime, dict) else {}
    return InferenceIdentity(
        detector_id=prediction.detector_id,
        detector_version=prediction.detector_version,
        provider=runtime.get("provider"),
        model=runtime.get("model_id"),
        config_hash=config_hash,
        native_score_semantics=_identity_native_score_semantics(prediction),
        calibration_id=prediction.calibration_id,
        regime=regime,
    )


def apply_calibration(
    prediction: DetectorPrediction,
    artifact: Any,
    *,
    identity: InferenceIdentity | None = None,
    detector: Detector | None = None,
    config_hash: str | None = None,
    regime: str | None = None,
    allow_unvalidated: bool = False,
) -> DetectorPrediction:
    """Bind a calibration artifact to a prediction, or refuse (CC-17).

    Returns a NEW prediction carrying the calibrated probability, the
    calibration id and the calibration metadata recording the exact
    binding identity; the input prediction is left uncalibrated, so a
    refused binding can never leave a stale probability behind.

    The binding identity is assembled from three sources, each of
    which is authoritative for its own fields: the prediction (detector
    id/version, provider, model, score semantics), the artifact (its
    ``calibration_id`` — an uncalibrated prediction carries none yet,
    so requiring it from the prediction would make a first binding
    impossible), and the caller (``config_hash`` and ``regime``, via
    the keyword arguments or an explicit ``identity``). An explicitly
    supplied ``identity`` must agree with the prediction on every
    field the prediction determines, and its ``calibration_id`` — when
    set — must equal the artifact's; it may additionally supply the
    ``config_hash``/``regime`` the keyword arguments did not.

    Refusals (all fail-closed, nothing is stamped):

    * ``artifact`` is not a :class:`CalibrationArtifact`, or the
      prediction has no score to calibrate;
    * an explicitly supplied ``identity`` disagrees with the identity
      derived from the prediction on any field the prediction
      determines (detector id/version, provider, model, score
      semantics), or names a different ``calibration_id`` than the
      artifact's;
    * the binding identity is not fully bound (a ``config_hash`` or
      ``regime`` the caller did not supply);
    * the artifact's recorded identity does not match the binding
      identity exactly — a stale curve (old version, provider, model,
      configuration or regime) raises :class:`CalibrationError`
      instead of emitting a probability for the wrong inference;
    * the artifact is not eligible for probability emission (unless
      the caller explicitly opts into diagnostics with
      ``allow_unvalidated=True``). In that case the returned prediction
      carries a ``calibration_diagnostic`` evidence item and no calibrated
      probability.

    Args:
        prediction: Detector response with a native score.
        artifact: Calibration artifact applicable to this inference identity.
        identity: Optional caller-supplied identity. Its configuration and
            regime take precedence when set. Prediction-owned fields must
            agree with the validated prediction.
        detector: Optional adapter to check against the response identity.
        config_hash: Digest used when the explicit identity omits it.
        regime: Input regime used when the explicit identity omits it.
        allow_unvalidated: Permit diagnostic results for an ineligible artifact.

    Returns:
        A new prediction with the calibrated probability and its provenance,
        or a diagnostic result when the caller permits one.

    Raises:
        DetectorContractError: A required score or identity field is missing,
            or the provided response or identity violates the contract.
        CalibrationError: The artifact mismatches the binding identity or
            cannot yield the requested result.
    """
    from .calibration import CalibrationArtifact
    from .evidence import InferenceIdentity

    if not isinstance(artifact, CalibrationArtifact):
        raise DetectorContractError("artifact must be a CalibrationArtifact.")
    if prediction.score is None:
        raise DetectorContractError("cannot apply calibration to a prediction without a score.")
    current = inference_identity_for_prediction(
        prediction, detector=detector, config_hash=config_hash, regime=regime
    )
    if identity is not None:
        if not isinstance(identity, InferenceIdentity):
            raise DetectorContractError("identity must be an InferenceIdentity.")
        for field_name in (
            "detector_id",
            "detector_version",
            "provider",
            "model",
            "native_score_semantics",
        ):
            if getattr(identity, field_name) != getattr(current, field_name):
                raise DetectorContractError(
                    f"identity.{field_name} {getattr(identity, field_name)!r} does "
                    f"not match the prediction's current {field_name} "
                    f"{getattr(current, field_name)!r}; refusing to bind the "
                    "calibration."
                )
        if (
            identity.calibration_id is not None
            and identity.calibration_id != artifact.calibration_id
        ):
            raise DetectorContractError(
                f"identity.calibration_id {identity.calibration_id!r} does not "
                f"match the artifact's calibration_id "
                f"{artifact.calibration_id!r}; refusing to bind the calibration."
            )
        binding = InferenceIdentity(
            detector_id=current.detector_id,
            detector_version=current.detector_version,
            provider=current.provider,
            model=current.model,
            config_hash=(
                identity.config_hash if identity.config_hash is not None else current.config_hash
            ),
            native_score_semantics=current.native_score_semantics,
            calibration_id=artifact.calibration_id,
            regime=identity.regime if identity.regime is not None else current.regime,
        )
    else:
        binding = InferenceIdentity(
            detector_id=current.detector_id,
            detector_version=current.detector_version,
            provider=current.provider,
            model=current.model,
            config_hash=current.config_hash,
            native_score_semantics=current.native_score_semantics,
            calibration_id=artifact.calibration_id,
            regime=current.regime,
        )
    missing = [
        name
        for name in (
            "provider",
            "model",
            "config_hash",
            "native_score_semantics",
            "calibration_id",
            "regime",
        )
        if getattr(binding, name) is None
    ]
    if missing:
        raise DetectorContractError(
            "cannot bind calibration: the current inference identity is not "
            "fully bound (missing "
            + ", ".join(missing)
            + "); a fully-bound identity is required to apply a calibration "
            "artifact."
        )
    result = artifact.apply(
        float(prediction.score),
        identity=binding,
        allow_unvalidated=allow_unvalidated,
    )
    if not result.probability_eligible:
        diagnostic = replace(
            prediction,
            calibrated_ai_probability=None,
            calibration_id=None,
            calibration=None,
            evidence=[*prediction.evidence, {"calibration_diagnostic": result.to_dict()}],
        )
        validate_prediction(diagnostic, detector=detector)
        return diagnostic
    calibration: dict[str, Any] = {
        "calibration_id": result.calibration_id,
        "method": artifact.curve.method,
        "detector_id": binding.detector_id,
        "detector_version": binding.detector_version,
        "provider": binding.provider,
        "model": binding.model,
        "config_hash": binding.config_hash,
        "native_score_semantics": binding.native_score_semantics,
        "regime": binding.regime,
    }
    if artifact.evaluation_dataset is not None:
        calibration["evaluation_fingerprint"] = artifact.evaluation_dataset.fingerprint_sha256
    bound = replace(
        prediction,
        calibrated_ai_probability=result.value,
        calibration_id=result.calibration_id,
        calibration=calibration,
    )
    validate_prediction(bound, detector=detector)
    return bound


# TYPE_CHECKING-only import for the ``InferenceIdentity`` annotations in
# inference_identity_for_prediction / apply_calibration above. It lives
# at the end of the file (rather than with the imports at the top) so
# the line numbers of the functions above — and the mutation-baseline
# entries pinned to them — do not move; the name is only needed for
# static annotation resolution, never at runtime (the functions import
# it lazily when they need it).
if TYPE_CHECKING:
    from .evidence import InferenceIdentity
