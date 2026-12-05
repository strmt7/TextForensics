"""Randomization diagnostics for matched scores with declared source groups."""

from __future__ import annotations

from collections import Counter
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from itertools import groupby, product
from random import Random

from .probe_metrics import require_finite_number, require_integer

_ScoreEvents = list[tuple[tuple[int, int], ...]]


@dataclass(frozen=True, slots=True)
class PairedKSResult:
    """Retain the distance, exchangeability units, and randomization counts.

    ``groups`` counts the supplied groups. ``active_groups`` counts groups
    whose swaps can change the score distributions. ``exceedances``
    counts tested assignments at or above the observed distance, including
    ties. ``seed`` identifies the random stream for sampled results.
    """

    distance: float
    p_value: float
    pairs: int
    groups: int
    active_groups: int
    assignments: int
    exceedances: int
    exact: bool
    seed: int | None


def _score_events(pairs: Iterable[tuple[float, float]], groups: Iterable[int]) -> _ScoreEvents:
    scores = sorted(
        (score, sign, group)
        for pair, group in zip(pairs, groups, strict=True)
        for score, sign in zip(pair, (1, -1), strict=True)
    )
    events = []
    for _, tied in groupby(scores, key=lambda event: event[0]):
        changes: Counter[int] = Counter()
        for _, sign, group in tied:
            changes[group] += sign
        net = tuple((change, group) for group, change in changes.items() if change)
        if net:
            events.append(net)
    return events


def _gap_count(events: _ScoreEvents, signs: Sequence[int]) -> int:
    gap = maximum = 0
    for tied in events:
        for change, group in tied:
            gap += change * signs[group]
        maximum = max(maximum, abs(gap))
    return maximum


def _finite_pairs(pairs: Iterable[Sequence[float]]) -> Iterable[tuple[float, float]]:
    """Validate paired measurements before constructing randomization events.

    Args:
        pairs: Iterable of two-item, non-text numeric score sequences.

    Yields:
        Finite reference and current scores representable as floats.

    Raises:
        ValueError: A pair or either measurement is invalid.
    """
    for index, pair in enumerate(pairs, 1):
        if (
            not isinstance(pair, Sequence)
            or isinstance(pair, (str, bytes, bytearray))
            or len(pair) != 2
        ):
            raise ValueError(f"Score pair {index} must contain two finite scores.")
        reference, current = pair
        try:
            checked = (
                require_finite_number(reference, f"reference score at pair {index}"),
                require_finite_number(current, f"current score at pair {index}"),
            )
        except OverflowError as exc:
            raise ValueError(f"Score pair {index} must contain two finite scores.") from exc
        yield checked


def paired_ks_test(
    pairs: Sequence[Sequence[float]],
    groups: Sequence[str],
    *,
    assignment_budget: int = 999,
    seed: int = 0,
) -> PairedKSResult:
    """Measure a KS distance and its two-sided tail under group exchanges.

    Args:
        pairs: Nonempty ordered sequence of two-item numeric score sequences
            in ``(reference, current)`` order, finite on a common scale.
        groups: Ordered sequence with one nonblank group identifier per pair.
            Swapping a group swaps all its items together. Use distinct
            identifiers when the design justifies exchanging pairs independently.
        assignment_budget: Maximum number of assignments to evaluate. Enumerate
            all active-group assignments when they fit. Otherwise draw this
            many independent assignments with replacement.
        seed: Integer seed for sampled assignments. Active groups are assigned
            signs in identifier order so reordering the input preserves the result.

    Returns:
        The observed distance, assignment counts, and tail probability.
        Exact enumeration uses the full tail proportion. Sampling adds the
        observed assignment to the numerator and denominator.

    Raises:
        ValueError: Scores, group identifiers, or randomization controls
            are invalid.

    The tail assumes independent run-label exchanges across the declared
    groups under the null. The caller supplies and justifies that design.
    """
    if not isinstance(pairs, Sequence) or isinstance(pairs, (str, bytes, bytearray)):
        raise ValueError("pairs must be a sequence of score pairs.")
    if not isinstance(groups, Sequence) or isinstance(groups, (str, bytes, bytearray)):
        raise ValueError("groups must be a sequence of group identifiers.")
    pair_count = len(pairs)
    if not pair_count or pair_count != len(groups):
        raise ValueError("Supply at least one score pair and one group per pair.")
    if any(not isinstance(group, str) or not group.strip() for group in groups):
        raise ValueError("Exchangeability groups must be nonblank strings.")
    budget = require_integer(assignment_budget, "assignment_budget", minimum=1)
    seed = require_integer(seed, "seed")
    group_indices = {group: index for index, group in enumerate(sorted(set(groups)))}
    events = _score_events(_finite_pairs(pairs), (group_indices[group] for group in groups))
    active = sorted({group for tied in events for _, group in tied})
    active_count = len(active)
    if active_count < len(group_indices):
        remap = {group: index for index, group in enumerate(active)}
        events = [tuple((change, remap[group]) for change, group in tied) for tied in events]
    observed = _gap_count(events, [1] * active_count)

    exact_count = 1 << active_count
    exact = exact_count <= budget
    count = exact_count if exact else budget
    if exact:
        assignments = product((1, -1), repeat=active_count)
    else:
        rng = Random(seed)
        assignments = (tuple(rng.choice((1, -1)) for _ in active) for _ in range(count))
    exceedances = sum(_gap_count(events, signs) >= observed for signs in assignments)
    adjustment = 0 if exact else 1
    return PairedKSResult(
        distance=observed / pair_count,
        p_value=(exceedances + adjustment) / (count + adjustment),
        pairs=pair_count,
        groups=len(group_indices),
        active_groups=active_count,
        assignments=count,
        exceedances=exceedances,
        exact=exact,
        seed=None if exact else seed,
    )
