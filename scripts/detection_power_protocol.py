"""Deterministic cohort selection and selective-decision research primitives."""

from __future__ import annotations

import hashlib
import json
import math
from collections import Counter
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from decimal import ROUND_CEILING, Decimal
from pathlib import Path
from typing import Any

PARTITIONS = ("fit", "fusion", "calibration", "evaluation")
ENDPOINTS = (0, 8)
REPO = Path(__file__).resolve().parents[1]
SPEC_DIR = REPO / "benchmarks" / "detection-power"


def file_digest(path: Path) -> str:
    """Hash a file's exact bytes."""
    with path.open("rb") as handle:
        return hashlib.file_digest(handle, "sha256").hexdigest()


def json_digest(value: Any) -> str:
    """Hash a value using the study's canonical compact JSON encoding."""
    return hashlib.sha256(
        json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()
    ).hexdigest()


def read_json(path: Path) -> Any:
    """Read a UTF-8 JSON file."""
    return json.loads(path.read_text(encoding="utf-8"))


def write_json(path: Path, value: Any) -> None:
    """Write a new JSON evidence file without overwriting existing work."""
    payload = json.dumps(value, indent=2, sort_keys=True, allow_nan=False) + "\n"
    with path.open("x", encoding="utf-8", newline="\n") as handle:
        handle.write(payload)


def require_external_work(path: Path) -> Path:
    """Return a scratch path outside the source checkout.

    Args:
        path: Directory for raw cohorts, fitted weights, and model caches.

    Returns:
        Resolved directory path.

    Raises:
        ValueError: The directory is inside the repository.
    """
    resolved = path.resolve()
    if resolved.is_relative_to(REPO):
        raise ValueError("Research scratch data must remain outside the repository.")
    return resolved


def rank(seed: str, value: str) -> tuple[str, str]:
    """Return a seeded, deterministic ordering key with a stable tie-breaker."""
    return hashlib.sha256((seed + value).encode("utf-8")).hexdigest(), value


@dataclass(frozen=True, slots=True)
class Trajectory:
    """A complete upstream trajectory and its exact row location."""

    source: str
    domain: str
    generator: str
    shard: str
    offset: int


def allocate_sources(
    development: Iterable[Trajectory],
    evaluation: Iterable[Trajectory],
    reserved: set[str],
    protocol: Mapping[str, Any],
) -> dict[str, list[Trajectory]]:
    """Allocate unique original sources without reading model scores.

    Args:
        development: Eligible trajectories from the upstream development split.
        evaluation: Eligible trajectories from the upstream test split.
        reserved: Source identifiers previously used in known studies.
        protocol: Predeclared quotas, domains, generator and seed.

    Returns:
        Four disjoint lists in deterministic domain/source order. The
        evaluation allocation includes every available unseen-generator
        source before filling the remaining domain quota.

    Raises:
        ValueError: A split leaks sources, includes conflicting domains, or
            cannot meet its fixed quota.
    """
    domains = protocol["domains"]
    seed = protocol["selection_seed"]
    unseen = protocol["unseen_generator"]

    def group(items: Iterable[Trajectory]) -> dict[str, dict[str, list[Trajectory]]]:
        by_domain: dict[str, dict[str, list[Trajectory]]] = {d: {} for d in domains}
        source_domains: dict[str, str] = {}
        for item in items:
            if item.source in reserved:
                continue
            if item.domain not in by_domain:
                raise ValueError(f"Unexpected domain: {item.domain}")
            if source_domains.setdefault(item.source, item.domain) != item.domain:
                raise ValueError("A source appears in more than one domain.")
            by_domain[item.domain].setdefault(item.source, []).append(item)
        return by_domain

    fit_groups, test_groups = group(development), group(evaluation)
    if {s for rows in fit_groups.values() for s in rows} & {
        s for rows in test_groups.values() for s in rows
    }:
        raise ValueError("Upstream development and evaluation source groups overlap.")
    result: dict[str, list[Trajectory]] = {name: [] for name in PARTITIONS}
    for domain in domains:
        dev = fit_groups[domain]
        ordered = sorted(dev, key=lambda s: rank(seed + "dev:", s))
        offset = 0
        for partition in PARTITIONS[:-1]:
            count = protocol[f"{partition}_sources_per_domain"]
            sources = ordered[offset : offset + count]
            if len(sources) != count:
                raise ValueError(f"Insufficient {domain} {partition} source groups.")
            for source in sources:
                choices = [item for item in dev[source] if item.generator != unseen]
                if not choices:
                    raise ValueError("Development source has no seen-generator trajectory.")
                result[partition].append(
                    min(
                        choices,
                        key=lambda item: (
                            rank(seed + source + ":", item.generator),
                            item.shard,
                            item.offset,
                        ),
                    )
                )
            offset += count
        test = test_groups[domain]
        unseen_sources = sorted(
            (s for s, items in test.items() if any(t.generator == unseen for t in items)),
            key=lambda s: rank(seed + "unseen:", s),
        )
        count = protocol["evaluation_sources_per_domain"]
        if len(unseen_sources) > count:
            raise ValueError("The unseen-generator census exceeds the evaluation quota.")
        unseen_set = set(unseen_sources)
        seen_sources = sorted(set(test) - unseen_set, key=lambda s: rank(seed + "test:", s))
        chosen = unseen_sources + seen_sources[: count - len(unseen_sources)]
        if len(chosen) != count:
            raise ValueError(f"Insufficient {domain} evaluation source groups.")
        for source in chosen:
            choices = test[source]
            if source in unseen_set:
                choices = [item for item in choices if item.generator == unseen]
            result["evaluation"].append(
                min(
                    choices,
                    key=lambda item: (
                        rank(seed + source + ":", item.generator),
                        item.shard,
                        item.offset,
                    ),
                )
            )
    return result


def conformal_upper_cutoff(scores: Sequence[float], alpha: float) -> float | None:
    """Select a finite-sample upper score cutoff, or withhold it.

    Args:
        scores: Finite calibration scores, higher meaning more positive.
        alpha: Target upper-tail error probability in (0, 1).

    Returns:
        The ceil((n+1)*(1-alpha))-th order statistic, or None when the
        requested rank exceeds the available calibration observations.
        A subsequent score must be strictly above this cutoff to flag.

    Raises:
        ValueError: A score or error target is invalid.

    The marginal rank guarantee requires exchangeable observations.
    It is not a distribution-shift or per-subgroup guarantee.
    """
    if isinstance(alpha, bool) or not 0 < alpha < 1:
        raise ValueError("alpha must lie strictly between zero and one.")
    if any(type(score) not in (int, float) for score in scores):
        raise ValueError("Calibration scores must be finite numbers.")
    try:
        ordered = sorted(float(score) for score in scores)
    except OverflowError as exc:
        raise ValueError("Calibration scores must be finite numbers.") from exc
    if not all(math.isfinite(score) for score in ordered):
        raise ValueError("Calibration scores must be finite.")
    # Decimal arithmetic avoids a floating-point error at integer ranks.
    index = int(
        ((len(ordered) + 1) * (1 - Decimal(str(alpha)))).to_integral_value(rounding=ROUND_CEILING)
    )
    return ordered[index - 1] if 1 <= index <= len(ordered) else None


@dataclass(frozen=True, slots=True)
class DecisionRule:
    """Two independently calibrated strict score bounds."""

    ai_above: float | None
    human_below: float | None
    n_human: int
    n_ai: int

    def verdict(self, score: float) -> str:
        """Return a directional verdict only if exactly one bound fires."""
        if not math.isfinite(score):
            raise ValueError("Decision score must be finite.")
        ai = self.ai_above is not None and score > self.ai_above
        human = self.human_below is not None and score < self.human_below
        if ai and not human:
            return "ai_like"
        if human and not ai:
            return "human_like"
        return "abstain"


def fit_decision_rule(
    scores: Sequence[float], labels: Sequence[str], ai_alpha: float, human_alpha: float
) -> DecisionRule:
    """Fit one-sided bounds using human and AI calibration scores separately."""
    human, ai = [], []
    for score, label in zip(scores, labels, strict=True):
        if label == "human":
            human.append(score)
        elif label == "ai":
            ai.append(score)
        else:
            raise ValueError("Only exact binary reference labels can calibrate decisions.")
    upper = conformal_upper_cutoff(human, ai_alpha)
    lower = conformal_upper_cutoff([-score for score in ai], human_alpha)
    return DecisionRule(upper, None if lower is None else -lower, len(human), len(ai))


def verdict_counts(labels: Sequence[str], verdicts: Sequence[str]) -> dict[str, Any]:
    """Count all attempted binary endpoints, including abstentions and failures."""
    counts = {label: Counter() for label in ("human", "ai")}
    outcomes = ("ai_like", "human_like", "abstain", "failed")
    for label, verdict in zip(labels, verdicts, strict=True):
        if label not in counts or verdict not in outcomes:
            raise ValueError("Unknown binary label or verdict.")
        counts[label][verdict] += 1
    result = {}
    for label, rows in counts.items():
        n = sum(rows.values())
        decided = rows["ai_like"] + rows["human_like"]
        result[label] = {
            "attempted": n,
            **{outcome: rows[outcome] for outcome in outcomes},
            "decision_coverage": decided / n if n else None,
            "ai_like_rate": rows["ai_like"] / n if n else None,
        }
    return result
