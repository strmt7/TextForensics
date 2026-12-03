"""Offline paired score diagnostics for saved frozen-corpus runs."""

from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from dataclasses import asdict
from typing import Any

from .paired_shift import paired_ks_test
from .probe_corpus import (
    SLICES,
    ProbeCorpusManifest,
    canonical_json,
    content_sha256,
    verify_manifest,
)
from .probe_metrics import holm_adjusted, normalize_score_direction, require_integer
from .probe_runs import _scoped_slices, validate_run_manifest

_ScoreScale = tuple[str, tuple[float, ...] | None]


def _score_scale(entry: Mapping[str, Any]) -> _ScoreScale:
    """Normalize the recorded native score scale of one observation.

    Args:
        entry: Validated score-series entry.

    Returns:
        Canonical score direction and the recorded bounds, if supplied.
    """
    direction = normalize_score_direction(entry.get("native_score_direction"))
    bounds = entry.get("score_range")
    return direction, tuple(bounds) if bounds is not None else None


def _slice_diagnostic(
    ids: list[str],
    reference: Mapping[str, Any],
    current: Mapping[str, Any],
    groups: Mapping[str, str | None],
    *,
    assignment_budget: int,
    seed: int,
) -> dict[str, Any]:
    """Prepare and measure paired scores for one corpus slice.

    Args:
        ids: Slice item IDs in canonical order.
        reference: Reference score-series entries keyed by item ID.
        current: Current score-series entries keyed by item ID.
        groups: Source group assignments keyed by item ID.
        assignment_budget: Maximum source-group assignments to evaluate.
        seed: Seed used for sampled assignments.

    Returns:
        Exclusion counts and either the measured diagnostic or its
        reason for unavailability.
    """
    missing = unknown = incompatible = 0
    rows: list[tuple[str, float, float, str]] = []
    scales: set[_ScoreScale] = set()
    for item_id in ids:
        before, after = reference.get(item_id), current.get(item_id)
        if before is None or after is None:
            missing += 1
            continue
        group = groups.get(item_id)
        if group is None:
            unknown += 1
            continue
        scale = _score_scale(before)
        before_score, after_score = float(before["score"]), float(after["score"])
        if scale[0] not in ("higher_means_ai", "lower_means_ai") or scale != _score_scale(after):
            incompatible += 1
            continue
        bounds = scale[1]
        if bounds is not None and (
            min(before_score, after_score) < bounds[0] or max(before_score, after_score) > bounds[1]
        ):
            incompatible += 1
            continue
        scales.add(scale)
        rows.append((item_id, before_score, after_score, group))

    result: dict[str, Any] = {
        "items": len(ids),
        "missing_score_pairs": missing,
        "unknown_source_pairs": unknown,
        "incompatible_score_pairs": incompatible,
        "comparable_pairs": len(rows),
        "status": "unavailable",
        "reason": None,
        "native_score_direction": None,
        "score_range": None,
        "paired_scores_sha256": None,
        "group_assignments_sha256": None,
        "paired_ks": None,
        "p_value_holm_adjusted": None,
    }
    if not rows:
        result["reason"] = "No score pairs have a known source group and comparable scale."
        return result
    if len(scales) != 1:
        result["reason"] = "The eligible pairs use different native score scales within the slice."
        return result

    direction, bounds = next(iter(scales))
    measured = paired_ks_test(
        [(before, after) for _, before, after, _ in rows],
        [group for _, _, _, group in rows],
        assignment_budget=assignment_budget,
        seed=seed,
    )
    result.update(
        status="ok",
        native_score_direction=direction,
        score_range=list(bounds) if bounds is not None else None,
        paired_scores_sha256=content_sha256(
            canonical_json([(item_id, before, after) for item_id, before, after, _ in rows])
        ),
        group_assignments_sha256=content_sha256(
            canonical_json([(item_id, group) for item_id, _, _, group in rows])
        ),
        paired_ks=asdict(measured),
    )
    return result


def compare_saved_probe_runs(
    manifest: ProbeCorpusManifest,
    reference: Mapping[str, Any],
    current: Mapping[str, Any],
    *,
    manifest_sha256: str,
    slices: Sequence[str],
    assignment_budget: int = 999,
    seed: int = 0,
) -> dict[str, Any]:
    """Compare matched native scores from two stored runs by corpus slice.

    Args:
        manifest: Frozen probe manifest identifying items and source groups.
        reference: Saved probe run used as the reference observation.
        current: Saved probe run used as the current observation.
        manifest_sha256: SHA-256 of the exact frozen manifest bytes loaded.
        slices: Nonempty sequence of distinct slice names defining the
            comparison family.
        assignment_budget: Maximum source-group assignments per slice.
        seed: Seed used for sampled source-group assignments.

    Returns:
        An aggregate report with run identity, per-slice exclusions,
        paired KS results, Holm-adjusted tails, and input digests. Slices
        without a result retain their place in the comparison family
        and report an unavailable status.

    Raises:
        ValueError: The manifest, run linkage, comparison slices, or
            randomization controls are invalid.

    The caller establishes exchangeability of the declared source groups
    and comparability of the recorded scores. The report is a diagnostic
    for reviewing those comparisons.
    """
    problems = verify_manifest(manifest)
    if problems:
        raise ValueError("Probe corpus validation failed.\n" + "\n".join(problems))
    if not isinstance(manifest_sha256, str) or not re.fullmatch(r"[0-9a-f]{64}", manifest_sha256):
        raise ValueError("manifest_sha256 must be a lowercase SHA-256 digest.")
    if isinstance(slices, str) or not isinstance(slices, Sequence) or not slices:
        raise ValueError(f"Select one or more corpus slices from {', '.join(SLICES)}.")
    selected = tuple(slices)
    if any(name not in SLICES for name in selected):
        raise ValueError(f"Select one or more corpus slices from {', '.join(SLICES)}.")
    if len(set(selected)) != len(selected):
        raise ValueError("Select each comparison slice once.")
    budget = require_integer(assignment_budget, "assignment_budget", minimum=1)
    seed = require_integer(seed, "seed")
    validate_run_manifest(reference)
    validate_run_manifest(current)
    if reference["run_id"] == current["run_id"]:
        raise ValueError("Select two distinct probe runs.")
    for field in ("detector_id", "detector_version"):
        if reference[field] != current[field]:
            raise ValueError(f"The two runs must share {field}.")
    if (reference.get("provider_metadata") or {}) != (current.get("provider_metadata") or {}):
        raise ValueError("The two runs must share the recorded provider identity.")

    item_slices = {item.item_id: item.slice for item in manifest.items}
    for role, run in (("reference", reference), ("current", current)):
        if (
            run["corpus_fingerprint"] != manifest.items_sha256
            or run["corpus_version"] != manifest.version
        ):
            raise ValueError(f"The {role} run does not match the frozen corpus identity.")
        digest = run.get("corpus_manifest_sha256")
        if digest is not None and digest != manifest_sha256:
            raise ValueError(f"The {role} run does not match the frozen manifest file digest.")
        scores = run.get("score_series") or {}
        if not item_slices.keys() >= scores.keys():
            raise ValueError(f"The {role} run contains scores for items outside the frozen corpus.")
        scope = _scoped_slices(run["scope"])
        if scope is not None and any(item_slices[item_id] not in scope for item_id in scores):
            raise ValueError(f"The {role} run contains scores outside its recorded scope.")

    ids_by_slice: dict[str, list[str]] = {name: [] for name in selected}
    for item in manifest.items:
        if item.slice in ids_by_slice:
            ids_by_slice[item.slice].append(item.item_id)
    by_slice = {
        name: _slice_diagnostic(
            sorted(ids_by_slice[name]),
            reference.get("score_series") or {},
            current.get("score_series") or {},
            manifest.source_document_groups or {},
            assignment_budget=budget,
            seed=seed,
        )
        for name in SLICES
        if name in ids_by_slice
    }
    raw = [
        entry["paired_ks"]["p_value"] if entry["paired_ks"] else 1.0 for entry in by_slice.values()
    ]
    for entry, adjusted in zip(by_slice.values(), holm_adjusted(raw), strict=True):
        if entry["paired_ks"] is not None:
            entry["p_value_holm_adjusted"] = adjusted
    return {
        "schema": "textforensics.paired-probe-diagnostic/v1",
        "status": "ok"
        if any(entry["paired_ks"] is not None for entry in by_slice.values())
        else "unavailable",
        "corpus_version": manifest.version,
        "corpus_fingerprint": manifest.items_sha256,
        "corpus_manifest_sha256": manifest_sha256,
        "detector_id": reference["detector_id"],
        "detector_version": reference["detector_version"],
        "reference_run_id": reference["run_id"],
        "current_run_id": current["run_id"],
        "reference_code_sha": reference["code_sha"],
        "current_code_sha": current["code_sha"],
        "reference_recorded_manifest_sha256": reference.get("corpus_manifest_sha256"),
        "current_recorded_manifest_sha256": current.get("corpus_manifest_sha256"),
        "reference_scope": reference["scope"],
        "current_scope": current["scope"],
        "assignment_budget": budget,
        "seed": seed,
        "slices": by_slice,
    }
