"""Local evidence inputs shared by report services and case holders."""

from __future__ import annotations

import tomllib
from dataclasses import dataclass
from pathlib import Path
from typing import Any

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


@dataclass(frozen=True, slots=True)
class LocalEvidenceContext:
    registry: EvidenceRegistry
    artifact_root: Path
    splits: dict[str, DisjointnessProof]
    max_age_days: int
    fpr_ceiling: float

    def replay_options(self) -> dict[str, Any]:
        return {
            "registry": self.registry,
            "evidence_root": str(self.artifact_root),
            "disjointness": self.splits or None,
        }

    def report_options(self) -> dict[str, Any]:
        return {
            **self.replay_options(),
            "verify_evidence": True,
            "trust_max_age_days": self.max_age_days,
            "trust_fpr_ceiling": self.fpr_ceiling,
        }


def load_evidence_context(path: str | Path) -> LocalEvidenceContext:
    """Resolve the owner's TOML file and compute each distinct fit/evaluation proof."""
    config = Path(path).resolve()
    with config.open("rb") as stream:
        settings = tomllib.load(stream)
    if type(settings.get("version")) is not int or settings["version"] != 1:
        raise ValueError("Evidence configuration requires version = 1.")
    allowed = {"version", "registry", "artifact_root", "splits", "max_age_days", "fpr_ceiling"}
    unknown = settings.keys() - allowed
    if unknown:
        raise ValueError("Unknown evidence configuration fields: " + ", ".join(sorted(unknown)))

    def local_path(value: Any, name: str) -> Path:
        if not isinstance(value, str) or not value.strip():
            raise ValueError(f"Evidence configuration requires a path for {name}.")
        return (config.parent / value).resolve()

    max_age = settings.get("max_age_days", DEFAULT_MAX_AGE_DAYS)
    ceiling = settings.get("fpr_ceiling", DEFAULT_FPR_CEILING)
    validate_assessment_policy(max_age, ceiling)
    registry = load_registry(local_path(settings.get("registry"), "registry"))
    issues = registry.validate()
    if issues:
        raise ValueError("Invalid evidence registry: " + "; ".join(issues))
    root = local_path(settings.get("artifact_root"), "artifact_root")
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
        pair = local_path(paths["fit"], "fit"), local_path(paths["evaluation"], "evaluation")
        if pair not in checked:
            proof = prove_disjointness(*pair)
            if proof.status == "unknown":
                raise ValueError(
                    f"Could not check split for {record_id}: " + "; ".join(proof.errors)
                )
            checked[pair] = proof
        splits[record_id] = checked[pair]
    return LocalEvidenceContext(registry, root, splits, max_age, ceiling)


def service_evidence_options(path: str | Path | None) -> dict[str, Any]:
    """Check original artifacts at service creation and require rechecking on each report."""
    if path is None:
        return {}
    context = load_evidence_context(path)
    require_verified_artifacts(context.registry, context.artifact_root)
    return context.report_options()
