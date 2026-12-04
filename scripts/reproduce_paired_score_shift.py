"""Reproduce the grouped synthetic score-shift experiment."""

from __future__ import annotations

import argparse
import json
from random import Random
from typing import Any

from textforensics import probe_corpus as pc
from textforensics.paired_probe import compare_saved_probe_runs
from textforensics.paired_shift import _gap_count, _score_events
from textforensics.probe_metrics import ks_pvalue, require_integer
from textforensics.probe_runs import build_run_manifest


def _permutation_pvalue(
    events: list[tuple[tuple[int, int], ...]], assignments: list[list[int]], observed: int
) -> float:
    """Estimate a permutation tail with the observed assignment included.

    Args:
        events: Grouped score events used to recompute the KS gap.
        assignments: Sampled exchange signs for each source group.
        observed: Maximum cumulative count gap in the original comparison.

    Returns:
        Fraction of sampled and observed assignments at least as extreme
        as the observed gap.
    """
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


def _family_corpus(n_groups: int) -> tuple[pc.ProbeCorpusManifest, dict[str, int]]:
    """Construct a synthetic corpus with groups spanning every slice.

    Args:
        n_groups: Number of distinct synthetic document sources.

    Returns:
        A frozen manifest and the source index of each item.
    """
    items = []
    group_indices = {}
    assignments = {}
    for slice_name in pc.SLICES:
        for i in range(pc.MIN_SLICE_N):
            text = f"Synthetic score-shift example {slice_name} {i}."
            digest = pc.content_sha256(text)
            item_id = pc.item_id(slice_name, digest)
            items.append(
                pc.ProbeCorpusItem(
                    item_id=item_id,
                    slice=slice_name,
                    content_sha256=digest,
                    word_count=pc.word_count(text),
                    char_count=pc.char_count(text),
                    lang="en",
                    source_dataset="synthetic",
                    source_config="default",
                    source_split="test",
                    source_id=item_id,
                )
            )
            group_indices[item_id] = group = i % n_groups
            assignments[item_id] = pc.content_sha256(f"synthetic source {group}")
    manifest = pc.build_manifest(
        items=items,
        created_at_utc="2026-12-03T00:00:00Z",
        holdback_sha256=pc.content_sha256("synthetic holdback"),
        corpus_file_sha256=pc.content_sha256("synthetic corpus"),
        sources={},
        current_generators={},
        notes=["Synthetic model for the paired score diagnostic."],
        version=pc.GROUPED_PROBE_CORPUS_VERSION,
        source_document_groups=assignments,
    )
    return manifest, group_indices


def _family_run(
    manifest: pc.ProbeCorpusManifest,
    manifest_digest: str,
    role: str,
    scores: dict[str, float],
) -> dict[str, Any]:
    """Encode one synthetic observation as a saved-run record.

    Args:
        manifest: Synthetic frozen corpus for the experiment.
        manifest_digest: Digest of its canonical JSON bytes.
        role: Reference or current run label.
        scores: Native synthetic scores keyed by probe item.

    Returns:
        A validated probe-run manifest for the supplied scores.
    """
    return build_run_manifest(
        run_id=f"run-{role}",
        run_at_utc="2026-12-03T00:00:00Z",
        scope="full",
        corpus_version=manifest.version,
        corpus_fingerprint=manifest.items_sha256,
        corpus_manifest_sha256=manifest_digest,
        detector_id="synthetic/score-shift",
        detector_version="1",
        baseline_run_id=None,
        is_baseline=role == "reference",
        previous_run_id=None,
        metrics={},
        alerts=[],
        breaches=[],
        score_series={
            item_id: {
                "score": score,
                "verdict": "abstain",
                "native_score_direction": "higher_means_ai",
            }
            for item_id, score in scores.items()
        },
    )


def reproduce_family(*, group_count: int = 8, assignment_budget: int = 256) -> dict[str, Any]:
    """Measure per-family rejection counts in a shared-source simulation.

    Args:
        group_count: Number of distinct source groups per slice, from one
            through the number of items in each slice.
        assignment_budget: Maximum assignments to evaluate per comparison.
            Exact enumeration uses every active-group exchange when it
            fits. Sampled comparisons use seed zero.

    Returns:
        The simulation design and raw and Holm-adjusted rejection counts
        for stationary scores and a fixed shift in one slice.

    Raises:
        ValueError: A group count or assignment budget is invalid.
    """
    require_integer(group_count, "group count", minimum=1, maximum=pc.MIN_SLICE_N)
    require_integer(assignment_budget, "assignment budget", minimum=1)
    data_seed = 634205
    replicates = 200
    alpha = 0.05
    slices = ("human-native", "human-short", "ai-current-generator")
    shifted_slice = "ai-current-generator"
    shifts = (0.0, 0.55)
    rng = Random(data_seed)
    manifest, groups = _family_corpus(group_count)
    digest = pc.content_sha256(pc.canonical_json(manifest.to_dict()))
    scenarios = [
        {
            "shift": shift,
            "raw_any_slice": 0,
            "holm_any_slice": 0,
            "raw_shifted_slice": 0,
            "holm_shifted_slice": 0,
        }
        for shift in shifts
    ]

    for _ in range(replicates):
        sources = [rng.gauss(0, 1) for _ in range(group_count)]
        offsets = [(rng.gauss(0, 0.4), rng.gauss(0, 0.4)) for _ in sources]
        before, after = {}, {}
        for item in manifest.items:
            group = groups[item.item_id]
            location = sources[group] + rng.gauss(0, 0.3)
            previous, current = offsets[group]
            before[item.item_id] = location + previous + rng.gauss(0, 0.12)
            after[item.item_id] = location + current + rng.gauss(0, 0.12)
        reference = _family_run(manifest, digest, "reference", before)
        for shift, counts in zip(shifts, scenarios, strict=True):
            shifted = {
                item.item_id: after[item.item_id] + (shift if item.slice == shifted_slice else 0.0)
                for item in manifest.items
            }
            report = compare_saved_probe_runs(
                manifest,
                reference,
                _family_run(manifest, digest, "current", shifted),
                manifest_sha256=digest,
                slices=slices,
                assignment_budget=assignment_budget,
                seed=0,
            )
            results = report["slices"]
            raw = {name: result["paired_ks"]["p_value"] < alpha for name, result in results.items()}
            adjusted = {
                name: result["p_value_holm_adjusted"] < alpha for name, result in results.items()
            }
            counts["raw_any_slice"] += any(raw.values())
            counts["holm_any_slice"] += any(adjusted.values())
            counts["raw_shifted_slice"] += raw[shifted_slice]
            counts["holm_shifted_slice"] += adjusted[shifted_slice]

    return {
        "data_seed": data_seed,
        "replicates_per_scenario": replicates,
        "source_groups": group_count,
        "items_per_slice": pc.MIN_SLICE_N,
        "slices": list(slices),
        "shifted_slice": shifted_slice,
        "assignment_budget": assignment_budget,
        "alpha": alpha,
        "scenarios": scenarios,
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--family", action="store_true", help="Run the saved multi-slice simulation."
    )
    parser.add_argument(
        "--group-count",
        type=int,
        default=argparse.SUPPRESS,
        help="Independent source groups per slice in the family simulation.",
    )
    parser.add_argument(
        "--assignment-budget",
        type=int,
        default=argparse.SUPPRESS,
        help="Maximum exchanges per slice in the family simulation.",
    )
    options = vars(parser.parse_args())
    if options.pop("family"):
        try:
            result = reproduce_family(**options)
        except ValueError as exc:
            parser.error(str(exc))
        print(json.dumps(result, indent=2))
    elif options:
        parser.error("--group-count and --assignment-budget require --family.")
    else:
        main()
