"""Reproduce the grouped synthetic score-shift experiment."""

from __future__ import annotations

import json
from itertools import groupby
from random import Random

from textforensics.probe_metrics import ks_pvalue


def _score_events(
    pairs: list[tuple[float, float]], groups: list[int]
) -> list[tuple[tuple[int, int], ...]]:
    events = sorted(
        (score, sign, group)
        for pair, group in zip(pairs, groups, strict=True)
        for score, sign in zip(pair, (1, -1), strict=True)
    )
    return [
        tuple((sign, group) for _, sign, group in tied)
        for _, tied in groupby(events, key=lambda event: event[0])
    ]


def _gap_count(events: list[tuple[tuple[int, int], ...]], signs: list[int]) -> int:
    gap = maximum = 0
    for tied in events:
        for side, index in tied:
            gap += side * signs[index]
        maximum = max(maximum, abs(gap))
    return maximum


def _permutation_pvalue(
    events: list[tuple[tuple[int, int], ...]], assignments: list[list[int]], observed: int
) -> float:
    exceedances = sum(_gap_count(events, signs) >= observed for signs in assignments)
    return (exceedances + 1) / (len(assignments) + 1)


def main() -> None:
    """Print the one-slice breach counts for zero shift and a fixed score shift."""
    data_seed = 534205
    assignment_seed = 71444
    replicates = 200
    draw_count = 199
    group_count = 20
    items_per_group = 5
    item_count = group_count * items_per_group
    item_indices = list(range(item_count))
    group_indices = [i // items_per_group for i in item_indices]
    data_rng = Random(data_seed)
    assignment_rng = Random(assignment_seed)
    item_assignments = [
        [assignment_rng.choice((1, -1)) for _ in item_indices] for _ in range(draw_count)
    ]
    group_assignments = [
        [assignment_rng.choice((1, -1)) for _ in range(group_count)] for _ in range(draw_count)
    ]

    scenarios = []
    for shift in (0.0, 0.35):
        counts = dict(independent_approximation=0, item_permutation=0, group_permutation=0)
        for _ in range(replicates):
            sources = [data_rng.gauss(0, 1) for _ in range(group_count)]
            offsets = [(data_rng.gauss(0, 0.4), data_rng.gauss(0, 0.4)) for _ in sources]
            pairs = []
            for group in group_indices:
                location = sources[group] + data_rng.gauss(0, 0.3)
                previous, current = offsets[group]
                pairs.append(
                    (
                        location + previous + data_rng.gauss(0, 0.12),
                        location + current + data_rng.gauss(0, 0.12) + shift,
                    )
                )
            group_events = _score_events(pairs, group_indices)
            observed = _gap_count(group_events, [1] * group_count)
            distance = observed / item_count
            if distance < 0.1:
                continue
            item_events = _score_events(pairs, item_indices)
            probabilities = (
                ks_pvalue(distance, item_count, item_count),
                _permutation_pvalue(item_events, item_assignments, observed),
                _permutation_pvalue(group_events, group_assignments, observed),
            )
            for method, p in zip(counts, probabilities, strict=True):
                counts[method] += p < 0.05
        scenarios.append({"score_shift": shift, "breaches": counts})

    print(
        json.dumps(
            {
                "data_seed": data_seed,
                "assignment_seed": assignment_seed,
                "replicates_per_scenario": replicates,
                "source_groups": group_count,
                "items_per_group": items_per_group,
                "resamples": draw_count,
                "minimum_ks_distance": 0.1,
                "alpha": 0.05,
                "scenarios": scenarios,
            },
            indent=2,
        )
    )


if __name__ == "__main__":
    main()
