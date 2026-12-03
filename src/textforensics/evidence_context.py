"""Local evidence inputs shared by report services and case holders."""

from __future__ import annotations

import tomllib
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Any

from ._bounded_json import bounded_json_loads
from .benchmark import prove_disjointness
from .evidence import (
    DEFAULT_FPR_CEILING,
    DEFAULT_MAX_AGE_DAYS,
    DisjointnessProof,
    EvidenceRegistry,
    load_registry,
    require_verified_artifacts,
    validate_assessment_policy,
)

if TYPE_CHECKING:
    from .validation import ValidationRegistry


@dataclass(frozen=True, slots=True)
class LocalEvidenceContext:
    """Hold resolved version 1 inputs and policy for a v2 Trust Map.

    Attributes:
        registry: Runtime evidence registry loaded from disk.
        artifact_root: Base directory for paths in the registry.
        splits: Verified or contaminated proofs keyed by evidence record ID.
        max_age_days: Maximum age of supporting evaluations in days.
        fpr_ceiling: Maximum qualifying human false-positive rate in [0, 1].
        input_paths: Resolved registry and dataset split paths read at load time.
    """

    registry: EvidenceRegistry
    artifact_root: Path
    splits: dict[str, DisjointnessProof]
    max_age_days: int
    fpr_ceiling: float
    input_paths: tuple[Path, ...] = field(default=(), compare=False, repr=False)

    def replay_options(self) -> dict[str, Any]:
        """Return keyword arguments for replay with the original registry.

        Returns:
            The registry, artifact directory and split proofs when supplied.
            Replay uses the policy stored in the case.
        """
        return {
            "registry": self.registry,
            "evidence_root": str(self.artifact_root),
            "disjointness": self.splits or None,
        }

    def report_options(self) -> dict[str, Any]:
        """Return keyword arguments for creating a report with this evidence.

        Returns:
            The resolved registry inputs with artifact verification enabled and
            the configured age and human false-positive rate limits.
        """
        return {
            **self.replay_options(),
            "verify_evidence": True,
            "trust_max_age_days": self.max_age_days,
            "trust_fpr_ceiling": self.fpr_ceiling,
        }


@dataclass(frozen=True, slots=True)
class LocalValidationContext:
    """Hold resolved version 2 inputs and policy for a v3 Trust Map.

    Attributes:
        registry: Validation registry loaded from disk.
        detector_id: Detector selected for the Trust Map, if specified.
        longitudinal: Optional longitudinal probe summary for this detector.
        fpr_ceiling: Maximum qualifying human false-positive rate in [0, 1].
        input_paths: Resolved registry and optional probe summary paths.
    """

    registry: ValidationRegistry
    detector_id: str | None
    longitudinal: dict[str, Any] | None
    fpr_ceiling: float
    input_paths: tuple[Path, ...] = field(default=(), compare=False, repr=False)

    def replay_options(self) -> dict[str, Any]:
        """Return keyword arguments for replay with the original validation inputs.

        Returns:
            The validation registry and optional probe summary. Replay reads the
            detector identity and assessment policy from the case.
        """
        return {"validation_registry": self.registry, "longitudinal": self.longitudinal}

    def report_options(self) -> dict[str, Any]:
        """Return keyword arguments for creating a v3 Trust Map.

        Returns:
            The validation inputs, configured detector selection, and human
            false-positive rate limit.
        """
        return {
            **self.replay_options(),
            "validation_detector_id": self.detector_id,
            "trust_fpr_ceiling": self.fpr_ceiling,
        }


def _local_path(directory: Path, value: Any, name: str) -> Path:
    """Resolve a required file or directory value from a configuration table.

    Args:
        directory: Base directory for relative paths.
        value: Non-blank path string from the configuration.
        name: Field name used in diagnostics.

    Returns:
        An absolute resolved path. The caller checks whether it exists.

    Raises:
        ValueError: The path is missing, blank or supplied as a non-string value.
    """
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"Evidence configuration requires a path for {name}.")
    return (directory / value).resolve()


def _load_validation_context(settings: dict[str, Any], directory: Path) -> LocalValidationContext:
    """Load the validation inputs for a version 2 evidence configuration.

    Args:
        settings: The parsed TOML configuration.
        directory: Base directory for its registry and optional probe summary.

    Returns:
        The validation context and paths to the files read during loading.

    Raises:
        OSError: An input file could not be read.
        ValueError: An input or a configuration field violates its contract.
    """
    from .validation import _validate_longitudinal, load_validation_registry

    unknown = settings.keys() - {
        "version",
        "validation_registry",
        "detector_id",
        "longitudinal",
        "fpr_ceiling",
    }
    if unknown:
        raise ValueError("Unknown validation configuration fields: " + ", ".join(sorted(unknown)))
    registry_path = _local_path(
        directory, settings.get("validation_registry"), "validation_registry"
    )
    registry = load_validation_registry(registry_path)
    input_paths = [registry_path]
    detector_id = settings.get("detector_id")
    if detector_id is not None and (not isinstance(detector_id, str) or not detector_id.strip()):
        raise ValueError("Validation configuration requires a non-empty detector_id when supplied.")
    ceiling = settings.get("fpr_ceiling", DEFAULT_FPR_CEILING)
    if type(ceiling) not in (int, float) or not 0 <= ceiling <= 1:
        raise ValueError("Validation fpr_ceiling must be between 0 and 1.")
    longitudinal = None
    if "longitudinal" in settings:
        longitudinal_path = _local_path(directory, settings["longitudinal"], "longitudinal")
        longitudinal = bounded_json_loads(longitudinal_path.read_bytes())
        input_paths.append(longitudinal_path)
        if not isinstance(longitudinal, dict):
            raise ValueError("Validation longitudinal evidence must be a JSON object.")
        summary_id, version = longitudinal.get("detector_id"), longitudinal.get("detector_version")
        if (
            not isinstance(summary_id, str)
            or not summary_id.strip()
            or not isinstance(version, str)
            or not version.strip()
        ):
            raise ValueError("Validation probe summary requires its detector ID and version.")
        _validate_longitudinal(
            longitudinal,
            detector_id=summary_id if detector_id is None else detector_id,
            detector_version=version,
        )
    return LocalValidationContext(registry, detector_id, longitudinal, ceiling, tuple(input_paths))


def load_evidence_context(path: str | Path) -> LocalEvidenceContext | LocalValidationContext:
    """Load the registry and evidence inputs named by an operator's TOML file.

    Args:
        path: Path to the configuration. Relative input paths inside it resolve
            from the configuration file's directory.

    Returns:
        For version 1, a runtime evidence context with one proof per distinct
        fit and evaluation path pair. For version 2, a validation context with
        its optional longitudinal probe summary.

    Raises:
        OSError: A required file could not be opened or read.
        ValueError: TOML, registry data, policy, or referenced inputs are invalid,
            including a supplied split pair whose separation cannot be measured.
    """
    config = Path(path).resolve()
    with config.open("rb") as stream:
        settings = tomllib.load(stream)
    if type(settings.get("version")) is not int or settings["version"] not in (1, 2):
        raise ValueError("Evidence configuration requires version = 1 or 2.")
    if settings["version"] == 2:
        return _load_validation_context(settings, config.parent)
    allowed = {"version", "registry", "artifact_root", "splits", "max_age_days", "fpr_ceiling"}
    unknown = settings.keys() - allowed
    if unknown:
        raise ValueError("Unknown evidence configuration fields: " + ", ".join(sorted(unknown)))

    max_age = settings.get("max_age_days", DEFAULT_MAX_AGE_DAYS)
    ceiling = settings.get("fpr_ceiling", DEFAULT_FPR_CEILING)
    validate_assessment_policy(max_age, ceiling)
    registry_path = _local_path(config.parent, settings.get("registry"), "registry")
    registry = load_registry(registry_path)
    issues = registry.validate()
    if issues:
        raise ValueError("Invalid evidence registry: " + "; ".join(issues))
    root = _local_path(config.parent, settings.get("artifact_root"), "artifact_root")
    if not root.is_dir():
        raise ValueError("The evidence artifact_root must be an existing directory.")
    declared = settings.get("splits", {})
    if not isinstance(declared, dict):
        raise ValueError("Evidence splits must be a table keyed by evidence record ID.")
    splits: dict[str, DisjointnessProof] = {}
    checked: dict[tuple[Path, Path], DisjointnessProof] = {}
    for record_id, paths in declared.items():
        if registry.record(record_id) is None:
            raise ValueError(f"Unknown evidence record in splits: {record_id}")
        if not isinstance(paths, dict) or paths.keys() != {"fit", "evaluation"}:
            raise ValueError(f"Evidence split {record_id} requires fit and evaluation paths.")
        pair = (
            _local_path(config.parent, paths["fit"], "fit"),
            _local_path(config.parent, paths["evaluation"], "evaluation"),
        )
        if pair not in checked:
            proof = prove_disjointness(*pair)
            if proof.status == "unknown":
                raise ValueError(
                    f"Could not check split for {record_id}: " + "; ".join(proof.errors)
                )
            checked[pair] = proof
        splits[record_id] = checked[pair]
    input_paths = (registry_path, *(path for pair in checked for path in pair))
    return LocalEvidenceContext(registry, root, splits, max_age, ceiling, input_paths)


def service_evidence_options(path: str | Path | None) -> dict[str, Any]:
    """Prepare evidence options for a service's report builder.

    Args:
        path: Local TOML configuration, or ``None`` for the default report.

    Returns:
        Report keyword arguments, or an empty dictionary for the default.
        Version 1 checks the artifact bytes at startup and enables repeat
        verification for each report.

    Raises:
        OSError: A required file could not be opened or read.
        ValueError: Evidence or configuration is invalid, including when a
            version 1 artifact fails verification.
    """
    if path is None:
        return {}
    context = load_evidence_context(path)
    if isinstance(context, LocalEvidenceContext):
        require_verified_artifacts(context.registry, context.artifact_root)
    return context.report_options()
