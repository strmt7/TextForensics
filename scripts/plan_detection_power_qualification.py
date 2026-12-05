"""Plan future source-grouped qualification denominators before seeing any scores.

The binomial calculation assumes independent Bernoulli observations. It
does not establish that assumption, select an operating point, acquire a
dataset, or turn the existing exploratory aggregates into qualification.
"""

from __future__ import annotations

import argparse
import json
import math


def minimum_human_sources(
    false_flags: int, fpr_ceiling: float, alpha: float, *, limit: int = 10_000_000
) -> int:
    """Find the smallest attempted human denominator meeting an exact upper bound.

    Args:
        false_flags: Hypothetical number of AI-like human verdicts.
        fpr_ceiling: Prespecified maximum human false-positive rate.
        alpha: One-sided confidence tail after multiplicity allocation.
        limit: Maximum denominator to search; raise if it is insufficient.

    Returns:
        The minimum count of independently sampled human observations
        for which the one-sided exact binomial upper bound is no greater
        than the ceiling at the hypothetical error count.
    """
    from scipy.stats import binom

    if type(false_flags) is not int or false_flags < 0:
        raise ValueError("False flags must be a nonnegative integer.")
    if type(limit) is not int or limit <= false_flags:
        raise ValueError("Search limit must exceed false flags.")
    if not 0 < fpr_ceiling < 1 or not 0 < alpha < 1:
        raise ValueError("Ceiling and alpha must lie strictly between zero and one.")

    # Invert the binomial test rather than repeatedly computing beta quantiles.
    # For fixed k the CDF P(X <= k | n, ceiling) decreases with n.
    target = math.log(alpha)

    def passes(n: int) -> bool:
        return float(binom.logcdf(false_flags, n, fpr_ceiling)) <= target

    low, high = false_flags, false_flags + 1
    while not passes(high):
        if high == limit:
            raise ValueError("Required denominator exceeds the search limit.")
        high = min(limit, high * 2)
    while high - low > 1:
        middle = (low + high) // 2
        if passes(middle):
            high = middle
        else:
            low = middle
    return high


def qualification_plan(
    slices: int, criteria_per_slice: int, familywise_alpha: float, ceiling: float, flags: int
) -> dict:
    """Return prospective minimum counts without reading scores, labels or corpus data."""
    if type(slices) is not int or slices < 1:
        raise ValueError("At least one slice is required.")
    if type(criteria_per_slice) is not int or criteria_per_slice < 1:
        raise ValueError("At least one criterion per slice is required.")
    if type(flags) is not int or not 0 <= flags <= 100:
        raise ValueError("Hypothetical flag allowance must be from zero to 100.")
    alpha = familywise_alpha / (slices * criteria_per_slice)
    if not 0 < familywise_alpha < 1:
        raise ValueError("Familywise alpha must lie strictly between zero and one.")
    return {
        "status": "prospective_planning_only",
        "slices": slices,
        "criteria_per_slice": criteria_per_slice,
        "familywise_alpha": familywise_alpha,
        "per_criterion_alpha": alpha,
        "human_fpr_ceiling": ceiling,
        "minimum_independent_human_observations_per_slice": {
            str(k): minimum_human_sources(k, ceiling, alpha) for k in range(flags + 1)
        },
        "limitations": [
            "Counts assume independent Bernoulli observations, not multiple edits of one source.",
            "The counts are conditional on hypothetical observed flag totals, not prospective power guarantees.",
            "Plan separate calibration and untouched evaluation; do not add samples after seeing outcomes.",
            "Overlapping slices cannot simply be summed into a distinct-source requirement.",
            "Recall and coverage must separately pass their own prespecified lower confidence bounds.",
        ],
    }


def main() -> int:
    """Print a prospective JSON denominator table using the requested design."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--slices", type=int, required=True)
    parser.add_argument("--criteria-per-slice", type=int, default=4)
    parser.add_argument("--familywise-alpha", type=float, default=0.05)
    parser.add_argument("--human-fpr-ceiling", type=float, default=0.01)
    parser.add_argument("--hypothetical-flags", type=int, default=3)
    args = parser.parse_args()
    result = qualification_plan(
        args.slices,
        args.criteria_per_slice,
        args.familywise_alpha,
        args.human_fpr_ceiling,
        args.hypothetical_flags,
    )
    print(json.dumps(result, indent=2, allow_nan=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
