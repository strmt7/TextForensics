"""Per-run drift metrics for the U3 observatory — pure functions only.

Every function here takes supplied scores / verdicts / labels and
returns numbers. Nothing here reads the probe corpus, runs a
detector, touches ``observatory.py`` or ``validation.py``, or decides
an alert tier: those are the full U3 coordinator's job (after U2
lands). These functions are the *measurement* half of §7.6 metrics
1–7, kept deliberately free of any policy so they are testable in
isolation and reusable by the observatory run.

Design notes
------------
* No scipy. The research (§7.6) says "implement the ~5 tests in
  scipy — do not take the dependency", but scipy is not a dependency
  of this repo at all, and AGENTS.md rule 14 keeps heavy dependencies
  out of the core. The tests below are small closed forms implemented
  in the standard library: two-sample KS (with the Kolmogorov
  asymptotic p-value series), PSI over quantile bins, Wilson score
  intervals, ECE/Brier, empirical ROC thresholds, Holm-Bonferroni.
  Formulas are cited in the docstrings.
* Verdict vocabulary is exactly ``observatory.VERDICTS``:
  ``{"ai_like", "human_like", "abstain"}``. Any other verdict value
  fails closed.
* Scores are native detector scores in [0, 1] where a function needs
  a probability (ECE/Brier/conformal coverage). The builtin heuristic
  detector's native score is NOT a probability (AGENTS.md rule 2);
  callers must pass calibrated probabilities to those functions, or
  record the metric as ``unavailable`` — never silently relabel a
  native score as a probability.
* Report the statistic + CI, not just a flag (research §7.2): at
  probe scale (n≈50/slice) p-values are underpowered for small
  shifts, so every function that can returns its interval alongside
  the point estimate.

Shared contracts defined here (audit W2, findings S09/S10/S22)
-------------------------------------------------------------
This module is the ONE home of two shared contracts, so the three
consumers (``observatory.py``, ``probe_runs.py``, ``probe_metrics.py``
itself) and the transport/model-card surfaces (``result_codec.py``,
``model_card.py``) cannot define them independently:

* Score direction (S09): ``SCORE_DIRECTIONS`` is the TFDP vocabulary
  (``higher_means_ai`` / ``lower_means_ai`` / ``not_applicable`` /
  ``unknown``). ``normalize_score_direction`` canonicalises it,
  ``is_ai_like`` is the one decision predicate, and
  ``oriented_scores`` maps any known direction onto the canonical
  higher-means-AI orientation (negation for lower-means-AI, an
  affine-equivalent transform, so TPR/FPR are identical). Unknown or
  not-applicable direction never yields a metric: callers report the
  metric as ``unavailable`` instead of guessing an orientation.
* Nonfinite / strict-JSON rejection (S10/S22): ``require_finite_number``,
  ``require_integer``, ``reject_nonfinite_value``,
  ``strict_json_loads`` and ``strict_json_dumps``. Every public
  function below rejects nonfinite inputs *before* sorting or
  comparison (a NaN must raise ``ValueError``, never hang a scan or
  fabricate a finite metric), and validates integer cardinalities /
  types / bounds. ``probe_runs.py`` reuses the same helpers for
  snapshot scores; ``result_codec.py`` and ``model_card.py`` reuse
  the strict-JSON helpers; W4 reuses them for run-manifest
  validation (S20) instead of redefining them.
"""

from __future__ import annotations

import bisect
import json
import math
import re
from collections.abc import Mapping
from typing import Any

VERDICTS = ("ai_like", "human_like", "abstain")
DEFAULT_Z = 1.96  # 95% two-sided normal quantile, Wilson intervals.
_PSI_EPSILON = 1e-4  # Smoothing for empty PSI bins (Evidently convention).

# ---------------------------------------------------------------------------
# Shared contracts (S09 score direction; S10/S22 nonfinite + strict JSON)
# ---------------------------------------------------------------------------

SCORE_DIRECTIONS = ("higher_means_ai", "lower_means_ai", "not_applicable", "unknown")

MAX_JSON_DEPTH = 100
"""Maximum JSON nesting depth accepted by the strict-JSON helpers.

The bound is enforced explicitly, independent of the ``json``
module's recursion behaviour, which is Python-version-dependent:
on 3.11 the C scanner shares the ~1000 Python recursion limit, on
3.12+ it has its own, much larger C budget, and on 3.14+ deeply
nested input no longer raises ``RecursionError`` at all — so
relying on ``RecursionError`` to bound depth silently accepts
hostile nesting on newer Pythons. A limit of 100 is far above any
legitimate input this tool produces (case files, manifests and
calibration artifacts nest a handful of levels; the deepest
legitimate structures are roughly ten levels) and far below every
Python's recursion budget, so the same input is rejected on every
supported version. Same value as ``verify.MAX_JSON_DEPTH`` (C12),
``_standalone_verify.MAX_JSON_DEPTH`` and
``datasets._DETECTRL_X_MAX_NESTING_DEPTH`` — one convention,
not a per-module tuning.
"""


def normalize_score_direction(value: Any) -> str:
    """Normalize a detector's declared native score direction.

    Args:
        value: A supported score direction, or None for a legacy observation
            without a direction.

    Returns:
        The supplied direction, or "unknown" for a missing direction.

    Raises:
        ValueError: The declared direction is outside the vocabulary.
    """
    if value is None:
        return "unknown"
    if isinstance(value, str) and value in SCORE_DIRECTIONS:
        return value
    raise ValueError(
        f"unknown native_score_direction {value!r}; expected one of {SCORE_DIRECTIONS}"
    )


def require_finite_number(value: Any, name: str) -> float:
    """Check a numeric input before comparing or sorting it.

    Args:
        value: Finite integer or float.
        name: Field name used in diagnostics.

    Returns:
        The value as a float.

    Raises:
        ValueError: The value is nonfinite, Boolean, or outside the numeric types.
        OverflowError: An integer is too large to convert to a float.
    """
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError(f"{name} must be a finite number, got {value!r}.")
    number = float(value)
    if not math.isfinite(number):
        raise ValueError(f"{name} must be finite, got {value!r}.")
    return number


def require_integer(
    value: Any, name: str, *, minimum: int | None = None, maximum: int | None = None
) -> int:
    """Check a count and its optional bounds.

    Args:
        value: Integer count, excluding booleans and floats.
        name: Field name used in diagnostics.
        minimum: Inclusive lower bound when supplied.
        maximum: Inclusive upper bound when supplied.

    Returns:
        The validated count.

    Raises:
        ValueError: The value is outside the integer count contract.
    """
    if isinstance(value, bool) or not isinstance(value, int):
        raise ValueError(f"{name} must be an integer, got {value!r}.")
    if minimum is not None and value < minimum:
        raise ValueError(f"{name} must be >= {minimum}, got {value}.")
    if maximum is not None and value > maximum:
        raise ValueError(f"{name} must be <= {maximum}, got {value}.")
    return value


def reject_nonfinite_value(value: Any, name: str = "value", _path: str | None = None) -> None:
    """Reject nonfinite floats anywhere in ``value``.

    Walks mappings, sequences and sets; every float must be finite.
    Booleans, ``None`` and strings are not numbers and pass. Raises
    ``ValueError`` naming the offending path, or returns ``None``.

    Iterative (explicit stack, no recursion) and depth-bounded: a
    value nested past :const:`MAX_JSON_DEPTH` raises ``ValueError``
    instead of a ``RecursionError``. The walk used to recurse once
    per nesting level, so on Python 3.12 — where ``json.loads``
    accepts nesting far deeper than the ~1000-frame Python recursion
    limit — a 1000+-deep input parsed fine and then crashed this
    walk; that crash escaped the ``json_parsing`` fuzz target
    (CI-FIX-3). The traversal order is the same depth-first
    pre-order as the recursive version, so the first nonfinite float
    reported (and its path) is unchanged.
    """
    root_path = _path if _path is not None else name
    stack: list[tuple[Any, str, int]] = [(value, root_path, 1)]
    while stack:
        current, path, depth = stack.pop()
        if isinstance(current, float):
            if not math.isfinite(current):
                raise ValueError(f"non-finite number at {path}: {current!r}.")
            continue
        if isinstance(current, Mapping):
            if depth > MAX_JSON_DEPTH:
                raise ValueError(
                    f"JSON nesting depth exceeds the {MAX_JSON_DEPTH}-level limit at {path}."
                )
            children = [(item, f"{path}[{key!r}]", depth + 1) for key, item in current.items()]
            stack.extend(reversed(children))
            continue
        if isinstance(current, (list, tuple, set, frozenset)):
            if depth > MAX_JSON_DEPTH:
                raise ValueError(
                    f"JSON nesting depth exceeds the {MAX_JSON_DEPTH}-level limit at {path}."
                )
            children = [(item, f"{path}[{index}]", depth + 1) for index, item in enumerate(current)]
            stack.extend(reversed(children))
            continue
    return None


def _reject_json_constant(token: str) -> Any:
    raise ValueError(f"non-finite JSON constant {token!r} is not valid JSON.")


# A JSON string literal, or an unterminated string running to the end
# of the (possibly partial) buffer. Used to strip string contents
# before counting bracket depth, so brackets inside strings are not
# mistaken for structure. Same technique as
# ``datasets._check_raw_json_nesting_depth``.
_JSON_STRING_RE = re.compile(r'"(?:\\.|[^"\\])*"' r'|"(?:\\.|[^"\\])*$')
_JSON_BRACKET_RE = re.compile(r"[{}\[\]]")


def _check_json_nesting_depth(
    text: str | bytes | bytearray, *, max_depth: int = MAX_JSON_DEPTH
) -> None:
    """Reject raw JSON text whose bracket nesting exceeds ``max_depth``.

    Runs before ``json`` decodes the text, so a hostile deeply nested
    document is rejected without the decoder first building the
    nested structure in memory. The bound is enforced explicitly,
    independent of the ``json`` module's recursion behaviour, which
    is Python-version-dependent: on 3.11 the C scanner shares the
    ~1000 Python recursion limit, on 3.12+ it has its own, much
    larger C budget, and on 3.14+ deeply nested input no longer
    raises ``RecursionError`` at all — so relying on ``RecursionError``
    to bound depth silently accepts hostile nesting on newer
    Pythons. A ``ValueError`` here is a structured rejection, never
    a bare recursion exception escaping the parser.
    """
    if isinstance(text, (bytes, bytearray)):
        # Bracket and quote bytes are ASCII, and ASCII bytes never
        # occur inside a multi-byte UTF-8 sequence, so decoding with
        # errors ignored cannot mis-count structure.
        scan = bytes(text).decode("utf-8", errors="ignore")
    else:
        scan = text
    stripped = _JSON_STRING_RE.sub("", scan)
    depth = 0
    for match in _JSON_BRACKET_RE.finditer(stripped):
        if match.group() in "[{":
            depth += 1
            if depth > max_depth:
                raise ValueError(f"JSON nesting depth exceeds the {max_depth}-level limit.")
        else:
            depth -= 1
    return None


def _check_json_value_depth(value: Any, *, max_depth: int = MAX_JSON_DEPTH) -> None:
    """Reject a decoded/in-memory value nested past ``max_depth``.

    Backstop for the raw-text scan: if a value ever reaches this
    point deeper than the limit (built in memory, or decoded by a
    non-strict loader), it is still rejected. Iterative, so the
    check itself cannot recurse. A flat object has depth 1; each
    nested container adds one level.
    """
    stack: list[tuple[Any, int]] = [(value, 1)]
    while stack:
        current, depth = stack.pop()
        if isinstance(current, Mapping):
            if depth > max_depth:
                raise ValueError(f"JSON nesting depth exceeds the {max_depth}-level limit.")
            stack.extend((child, depth + 1) for child in current.values())
        elif isinstance(current, (list, tuple, set, frozenset)):
            if depth > max_depth:
                raise ValueError(f"JSON nesting depth exceeds the {max_depth}-level limit.")
            stack.extend((child, depth + 1) for child in current)
    return None


def strict_json_loads(text: str | bytes | bytearray) -> Any:
    """Parse JSON, rejecting nonfinite tokens (S10/S22 shared contract).

    Python's ``json`` accepts the literal tokens ``NaN`` /
    ``Infinity`` / ``-Infinity`` and silently overflows ``1e999`` to
    ``inf``. Both are rejected here: a nonfinite token is never valid
    JSON, so it raises ``ValueError`` instead of producing a float
    that later fabricates a finite metric.

    Nesting depth is bounded explicitly at :const:`MAX_JSON_DEPTH`
    (100 levels): the raw text is scanned before decoding, and the
    decoded value is re-checked by the iterative
    :func:`reject_nonfinite_value` walk. An over-nested document
    raises ``ValueError``, never ``RecursionError``.
    """
    _check_json_nesting_depth(text)
    result = json.loads(text, parse_constant=_reject_json_constant)
    reject_nonfinite_value(result)
    return result


def strict_json_dumps(value: Any, **kwargs: Any) -> str:
    """Serialise to JSON with ``allow_nan=False`` (S22 shared contract).

    A nonfinite float raises ``ValueError`` instead of emitting a
    literal ``NaN`` / ``Infinity`` token that no strict parser accepts.

    Nesting depth is bounded explicitly at :const:`MAX_JSON_DEPTH`
    (100 levels), checked iteratively before encoding: the C encoder
    recurses on nesting too, so an over-nested value raises
    ``ValueError`` here instead of a version-dependent
    ``RecursionError`` from the encoder.
    """
    _check_json_value_depth(value)
    return json.dumps(value, allow_nan=False, **kwargs)


def is_ai_like(score: float, threshold: float, *, direction: str = "higher_means_ai") -> bool:
    """Compare a native score to the declared AI decision threshold.

    Args:
        score: Finite detector score.
        threshold: Finite threshold on the same native scale.
        direction: Use "higher_means_ai" for an inclusive upper tail or
            "lower_means_ai" for an inclusive lower tail.

    Returns:
        Whether the score falls in the declared AI decision tail.

    Raises:
        ValueError: A number or the declared score direction is invalid.
    """
    score = require_finite_number(score, "score")
    threshold = require_finite_number(threshold, "threshold")
    direction = normalize_score_direction(direction)
    if direction == "higher_means_ai":
        return score >= threshold
    if direction == "lower_means_ai":
        return score <= threshold
    raise ValueError(
        f"cannot decide ai_like with score direction {direction!r}: "
        "direction is unknown or not applicable; report unavailable."
    )


def oriented_scores(scores: list[float], *, direction: str = "higher_means_ai") -> list[float]:
    """Express native scores on a higher-means-AI scale.

    Args:
        scores: Finite detector scores in observation order.
        direction: "higher_means_ai" keeps the values. "lower_means_ai"
            reverses their signs.

    Returns:
        A new list of oriented floats in observation order.

    Raises:
        ValueError: A score is invalid or the direction has no usable orientation.
    """
    direction = normalize_score_direction(direction)
    checked = [require_finite_number(s, "score") for s in scores]
    if direction == "higher_means_ai":
        return checked
    if direction == "lower_means_ai":
        return [-s for s in checked]
    raise ValueError(
        f"cannot orient scores with score direction {direction!r}: "
        "direction is unknown or not applicable; report unavailable."
    )


def wilson_ci(k: int, n: int, *, z: float = DEFAULT_Z) -> tuple[float, float]:
    """Calculate a Wilson score interval for a proportion.

    Args:
        k: Nonnegative number of observed events, including zero.
        n: Positive number of trials, at least as large as k.
        z: Positive normal quantile. The default 1.96 gives an approximately
            95% two-sided interval.

    Returns:
        The lower and upper bounds in [0, 1] without continuity correction.

    Raises:
        ValueError: The count, denominator, or quantile is invalid.
    """
    k = require_integer(k, "k", minimum=0)
    n = require_integer(n, "n", minimum=1)
    if k > n:
        raise ValueError(f"wilson_ci needs 0 <= k <= n, got k={k}, n={n}")
    z = require_finite_number(z, "z")
    if z <= 0:
        raise ValueError("wilson_ci needs z > 0")
    p = k / n
    denom = 1.0 + z * z / n
    centre = (p + z * z / (2 * n)) / denom
    half = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / denom
    return (max(0.0, centre - half), min(1.0, centre + half))


def ks_statistic(sample_a: list[float], sample_b: list[float]) -> float:
    """Calculate the two-sample Kolmogorov–Smirnov distance.

    Args:
        sample_a: Nonempty reference sample of finite scores.
        sample_b: Nonempty comparison sample of finite scores.

    Returns:
        The largest absolute gap between the empirical cumulative
        distributions. Both distributions advance together at tied values.

    Raises:
        ValueError: A sample is empty or contains an invalid score.
    """
    if not sample_a or not sample_b:
        raise ValueError("ks_statistic needs two non-empty samples")
    a = sorted(require_finite_number(v, "sample_a value") for v in sample_a)
    b = sorted(require_finite_number(v, "sample_b value") for v in sample_b)
    n, m = len(a), len(b)
    i = j = 0
    cdf_a = cdf_b = 0.0
    d = 0.0
    while i < n or j < m:
        if j == m or (i < n and a[i] < b[j]):
            i += 1
            cdf_a = i / n
        elif i == n or b[j] < a[i]:
            j += 1
            cdf_b = j / m
        else:  # tied values: advance both before measuring the gap
            value = a[i]
            while i < n and a[i] == value:
                i += 1
            while j < m and b[j] == value:
                j += 1
            cdf_a = i / n
            cdf_b = j / m
        d = max(d, abs(cdf_a - cdf_b))
    return d


def ks_pvalue(d: float, n: int, m: int) -> float:
    """Approximate a two-sided KS p-value for independent samples.

    Args:
        d: Empirical KS distance in [0, 1].
        n: Positive reference sample size.
        m: Positive comparison sample size.

    Returns:
        The asymptotic p-value in [0, 1], using effective sample size
        n * m / (n + m). The approximation assumes independent samples
        from continuous distributions. The observatory uses it as a
        screening diagnostic for repeated probe measurements.

    Raises:
        ValueError: The distance or a sample size is invalid.
    """
    d = require_finite_number(d, "d")
    if not 0.0 <= d <= 1.0:
        raise ValueError(f"ks_pvalue needs 0 <= d <= 1, got {d}")
    n = require_integer(n, "n", minimum=1)
    m = require_integer(m, "m", minimum=1)
    if d == 0.0:
        return 1.0
    ne = n * m / (n + m)
    lam = (math.sqrt(ne) + 0.12 + 0.11 / math.sqrt(ne)) * d
    total = 0.0
    j = 1
    while True:
        term = 2.0 * ((-1.0) ** (j - 1)) * math.exp(-2.0 * j * j * lam * lam)
        total += term
        if abs(term) < 1e-12 or j > 100:
            break
        j += 1
    return max(0.0, min(1.0, total))


def psi(expected: list[float], actual: list[float], *, bins: int = 10) -> float:
    """Calculate the population stability index for two score samples.

    Args:
        expected: Nonempty reference sample of finite scores. Its quantiles
            determine the bin edges.
        actual: Nonempty current sample of finite scores.
        bins: Positive number of bins.

    Returns:
        The sum of each bin's difference in fractions times the log of their
        ratio, using a minimum fraction of 0.0001. Identical samples yield zero.

    Raises:
        ValueError: A sample is empty or invalid, or the bin count is invalid.
    """
    if not expected or not actual:
        raise ValueError("psi needs two non-empty samples")
    bins = require_integer(bins, "bins", minimum=1)
    ref = sorted(require_finite_number(v, "expected value") for v in expected)
    expected_checked = [require_finite_number(v, "expected value") for v in expected]
    actual_checked = [require_finite_number(v, "actual value") for v in actual]
    n_ref = len(ref)
    # Interior cut points: the quantiles of the reference run. A value
    # equal to a cut goes to the higher bin (bisect_right) — deterministic
    # even with duplicated cut points.
    cuts = [ref[min(n_ref - 1, i * n_ref // bins)] for i in range(1, bins)]

    def _counts(sample: list[float]) -> list[int]:
        counts = [0] * bins
        for value in sample:
            counts[min(bisect.bisect_right(cuts, value), bins - 1)] += 1
        return counts

    ref_counts = _counts(expected_checked)
    act_counts = _counts(actual_checked)
    total = 0.0
    for e, a in zip(ref_counts, act_counts, strict=True):
        e_pct = max(e / len(expected), _PSI_EPSILON)
        a_pct = max(a / len(actual), _PSI_EPSILON)
        total += (a_pct - e_pct) * math.log(a_pct / e_pct)
    return total


def _check_verdicts(verdicts: list[str]) -> None:
    for verdict in verdicts:
        if verdict not in VERDICTS:
            raise ValueError(f"unknown verdict {verdict!r}; expected one of {VERDICTS}")


def flip_summary(
    previous: list[str], current: list[str]
) -> dict[str, int | float | tuple[float, float]]:
    """Measure verdict changes between runs on the same items.

    Args:
        previous: Reference verdicts in item order.
        current: Current verdicts in the same item order.

    Returns:
        The number of compared items, flip count and rate, its Wilson
        interval, and counts of human-to-AI, AI-to-human, to-abstain, and
        from-abstain transitions.

    Raises:
        ValueError: The lists are empty, differ in length, or use invalid verdicts.
    """
    if len(previous) != len(current):
        raise ValueError("flip_summary needs equal-length verdict lists")
    if not previous:
        raise ValueError("flip_summary needs a non-empty verdict list")
    _check_verdicts(previous)
    _check_verdicts(current)
    flips = human_to_ai = ai_to_human = to_abstain = from_abstain = 0
    for prev, curr in zip(previous, current, strict=True):
        if prev == curr:
            continue
        flips += 1
        if prev == "human_like" and curr == "ai_like":
            human_to_ai += 1
        elif prev == "ai_like" and curr == "human_like":
            ai_to_human += 1
        if curr == "abstain":
            to_abstain += 1
        if prev == "abstain":
            from_abstain += 1
    n = len(previous)
    return {
        "n": n,
        "flips": flips,
        "flip_rate": flips / n,
        "flip_rate_ci": wilson_ci(flips, n),
        "human_to_ai": human_to_ai,
        "ai_to_human": ai_to_human,
        "to_abstain": to_abstain,
        "from_abstain": from_abstain,
    }


def ece(probs: list[float], labels: list[int], *, n_bins: int = 10) -> float:
    """Calculate expected calibration error using equal-width bins.

    Args:
        probs: AI-authorship probabilities in [0, 1] from a calibrated artifact.
        labels: Corresponding class labels, with 1 for AI and 0 for human.
        n_bins: Positive number of bins. The final bin includes probability 1.

    Returns:
        The sample-weighted mean absolute gap between bin confidence and
        observed AI frequency.

    Raises:
        ValueError: The probabilities, labels, bin count, or input sizes are invalid.
    """
    if len(probs) != len(labels):
        raise ValueError("ece needs equal-length probs and labels")
    if not probs:
        raise ValueError("ece needs a non-empty sample")
    n_bins = require_integer(n_bins, "n_bins", minimum=1)
    probs = [require_finite_number(p, "prob") for p in probs]
    for prob in probs:
        if not 0.0 <= prob <= 1.0:
            raise ValueError(f"ece needs probs in [0, 1], got {prob}")
    for label in labels:
        if isinstance(label, bool) or not isinstance(label, int) or label not in (0, 1):
            raise ValueError(f"ece needs labels in {{0, 1}}, got {label!r}")
    total = 0.0
    for b in range(n_bins):
        lo, hi = b / n_bins, (b + 1) / n_bins
        members = [
            (p, y)
            for p, y in zip(probs, labels, strict=True)
            if (lo <= p < hi) or (b == n_bins - 1 and p == hi)
        ]
        if not members:
            continue
        mean_prob = sum(p for p, _ in members) / len(members)
        mean_label = sum(y for _, y in members) / len(members)
        total += abs(mean_prob - mean_label) * len(members) / len(probs)
    return total


def brier(probs: list[float], labels: list[int]) -> float:
    """Measure the Brier score over probability and label pairs.

    Args:
        probs: AI-authorship probabilities in [0, 1] from a calibrated artifact.
        labels: Corresponding class labels, with 1 for AI and 0 for human.

    Returns:
        The mean squared difference between each probability and label.

    Raises:
        ValueError: The probabilities, labels, or input sizes are invalid.
    """
    if len(probs) != len(labels):
        raise ValueError("brier needs equal-length probs and labels")
    if not probs:
        raise ValueError("brier needs a non-empty sample")
    probs = [require_finite_number(p, "prob") for p in probs]
    for prob in probs:
        if not 0.0 <= prob <= 1.0:
            raise ValueError(f"brier needs probs in [0, 1], got {prob}")
    for label in labels:
        if isinstance(label, bool) or not isinstance(label, int) or label not in (0, 1):
            raise ValueError(f"brier needs labels in {{0, 1}}, got {label!r}")
    return sum((p - y) ** 2 for p, y in zip(probs, labels, strict=True)) / len(probs)


def set_coverage(prediction_sets: list[set[int]], true_labels: list[int]) -> dict[str, int | float]:
    """Measure how often prediction sets contain the true class.

    Args:
        prediction_sets: One set of predicted labels per observation.
        true_labels: Corresponding integer labels. Select this metric when the
            detector supplies prediction sets.

    Returns:
        The covered count, total count, and covered fraction.

    Raises:
        ValueError: The inputs are empty, differ in length, or use invalid labels.
    """
    if len(prediction_sets) != len(true_labels):
        raise ValueError("set_coverage needs equal-length sets and labels")
    if not prediction_sets:
        raise ValueError("set_coverage needs a non-empty sample")
    for label in true_labels:
        if isinstance(label, bool) or not isinstance(label, int):
            raise ValueError(f"set_coverage needs integer labels, got {label!r}")
    covered = sum(1 for s, y in zip(prediction_sets, true_labels, strict=True) if y in s)
    return {"covered": covered, "n": len(true_labels), "rate": covered / len(true_labels)}


def coverage_shortfall_pp(empirical_rate: float, nominal_rate: float) -> float:
    """Measure the shortfall from nominal prediction-set coverage.

    Args:
        empirical_rate: Measured coverage fraction in [0, 1].
        nominal_rate: Target coverage fraction in [0, 1].

    Returns:
        The target minus the measured rate, in percentage points. Negative
        values indicate coverage above the target.

    Raises:
        ValueError: A rate is invalid.
    """
    empirical_rate = require_finite_number(empirical_rate, "empirical_rate")
    nominal_rate = require_finite_number(nominal_rate, "nominal_rate")
    if not 0.0 <= empirical_rate <= 1.0:
        raise ValueError("coverage_shortfall_pp needs empirical_rate in [0, 1]")
    if not 0.0 <= nominal_rate <= 1.0:
        raise ValueError("coverage_shortfall_pp needs nominal_rate in [0, 1]")
    return (nominal_rate - empirical_rate) * 100.0


def fpr_at_threshold(
    scores: list[float], labels: list[int], threshold: float, *, direction: str = "higher_means_ai"
) -> dict[str, int | float | tuple[float, float]]:
    """Measure human false positives at a fixed score threshold.

    Args:
        scores: Finite native scores in observation order.
        labels: Corresponding class labels, with 1 for AI and 0 for human.
        threshold: Finite cutoff on the native score scale.
        direction: "higher_means_ai" or "lower_means_ai". Scores exactly at
            the threshold are flagged on either tail.

    Returns:
        The human count, false-positive count, rate, and Wilson interval.

    Raises:
        ValueError: The scores, cutoff, labels, or direction are invalid,
            or the cohort has no human labels.
    """
    if len(scores) != len(labels):
        raise ValueError("fpr_at_threshold needs equal-length scores and labels")
    if not scores:
        raise ValueError("fpr_at_threshold needs a non-empty sample")
    scores = [require_finite_number(s, "score") for s in scores]
    threshold = require_finite_number(threshold, "threshold")
    for y in labels:
        if isinstance(y, bool) or not isinstance(y, int) or y not in (0, 1):
            raise ValueError(f"fpr_at_threshold needs labels in {{0, 1}}, got {y!r}")
    humans = [s for s, y in zip(scores, labels, strict=True) if y == 0]
    if not humans:
        raise ValueError("fpr_at_threshold needs at least one human item")
    false_positives = sum(1 for s in humans if is_ai_like(s, threshold, direction=direction))
    n = len(humans)
    return {
        "n_human": n,
        "false_positives": false_positives,
        "fpr": false_positives / n,
        "fpr_ci": wilson_ci(false_positives, n),
    }


def worst_slice_fpr(
    per_slice: dict[str, dict[str, int | float | tuple[float, float]]],
) -> dict[str, str | float | tuple[float, float]]:
    """Identify the slice with the highest observed human false-positive rate.

    Args:
        per_slice: A mapping from slice names to fpr_at_threshold results.

    Returns:
        The slice name, rate, interval, and human sample count. Ties use the
        first slice in mapping order.

    Raises:
        ValueError: The mapping is empty.
        KeyError: A result lacks a required field.
    """
    if not per_slice:
        raise ValueError("worst_slice_fpr needs at least one slice")
    worst_name, worst = None, None
    for name, result in per_slice.items():
        if worst is None or float(result["fpr"]) > float(worst["fpr"]):
            worst_name, worst = name, result
    assert worst is not None and worst_name is not None
    return {
        "slice": worst_name,
        "fpr": float(worst["fpr"]),
        "fpr_ci": worst["fpr_ci"],
        "n_human": worst["n_human"],
    }


def tpr_at_fpr(
    scores: list[float],
    labels: list[int],
    *,
    target_fpr: float = 0.01,
    direction: str = "higher_means_ai",
) -> dict[str, float]:
    """Find the highest empirical recall under a false-positive target.

    Args:
        scores: Finite native scores in observation order.
        labels: Corresponding class labels, with at least one 1 (AI) and one 0 (human).
        target_fpr: Maximum empirical FPR, strictly between zero and one.
        direction: "higher_means_ai" or "lower_means_ai".

    Returns:
        The threshold in native units, its achieved FPR, its recall, and the
        score direction. The comparison considers observed scores and the
        next value beyond the AI end of the range. Ties favor a lower FPR,
        then a lower cutoff on the higher-means-AI scale.

    Raises:
        ValueError: A score, label, direction, or target is invalid, or either
            class has no observations.
    """
    if len(scores) != len(labels):
        raise ValueError("tpr_at_fpr needs equal-length scores and labels")
    if not scores:
        raise ValueError("tpr_at_fpr needs a non-empty sample")
    target_fpr = require_finite_number(target_fpr, "target_fpr")
    if not 0.0 < target_fpr < 1.0:
        raise ValueError("tpr_at_fpr needs 0 < target_fpr < 1")
    for y in labels:
        if isinstance(y, bool) or not isinstance(y, int) or y not in (0, 1):
            raise ValueError(f"tpr_at_fpr needs labels in {{0, 1}}, got {y!r}")
    direction = normalize_score_direction(direction)
    oriented = oriented_scores(scores, direction=direction)
    humans = [s for s, y in zip(oriented, labels, strict=True) if y == 0]
    machines = [s for s, y in zip(oriented, labels, strict=True) if y == 1]
    if not humans or not machines:
        raise ValueError("tpr_at_fpr needs at least one human and one machine item")
    humans.sort()
    machines.sort()
    max_score = max(oriented)
    candidates = sorted(set(oriented) | {math.nextafter(max_score, math.inf)})
    best: tuple[tuple[float, float, float], float, float, float] | None = None
    for threshold in candidates:
        fpr = (len(humans) - bisect.bisect_left(humans, threshold)) / len(humans)
        tpr = (len(machines) - bisect.bisect_left(machines, threshold)) / len(machines)
        if fpr <= target_fpr:
            key = (tpr, -fpr, -threshold)
            if best is None or key > best[0]:
                best = (key, threshold, fpr, tpr)
    assert best is not None  # the just-above-max candidate always qualifies
    _, threshold, achieved_fpr, tpr = best
    native_threshold = -threshold if direction == "lower_means_ai" else threshold
    return {
        "threshold": native_threshold,
        "achieved_fpr": achieved_fpr,
        "tpr": tpr,
        "direction": direction,
    }


def abstention_rate(verdicts: list[str]) -> dict[str, int | float]:
    """Measure the share of verdicts that abstain.

    Args:
        verdicts: Nonempty sequence of supported categorical verdicts.

    Returns:
        The total count, abstention count, and abstention fraction.

    Raises:
        ValueError: The input is empty or contains an invalid verdict.
    """
    if not verdicts:
        raise ValueError("abstention_rate needs a non-empty verdict list")
    _check_verdicts(verdicts)
    abstained = sum(1 for v in verdicts if v == "abstain")
    return {"n": len(verdicts), "abstained": abstained, "rate": abstained / len(verdicts)}


def metadata_diff(previous: dict[str, Any], current: dict[str, Any]) -> dict[str, tuple[Any, Any]]:
    """Compare recorded detector metadata between runs.

    Args:
        previous: Recorded metadata for the reference run.
        current: Recorded metadata for the comparison run.

    Returns:
        Changed values as pairs in previous, current order, keyed by field
        name. An absent key has value None for the comparison.
    """
    diff: dict[str, tuple[Any, Any]] = {}
    for key in sorted(set(previous) | set(current)):
        prev, curr = previous.get(key), current.get(key)
        if prev != curr:
            diff[key] = (prev, curr)
    return diff


def holm_adjusted(p_values: list[float]) -> list[float]:
    """Apply Holm–Bonferroni correction across a comparison family.

    Args:
        p_values: Nonempty list of raw p-values in [0, 1] for the family.

    Returns:
        Adjusted p-values in the original input order.

    Raises:
        ValueError: The input is empty or contains an invalid p-value.
    """
    if not p_values:
        raise ValueError("holm_adjusted needs a non-empty p-value list")
    p_values = [require_finite_number(p, "p-value") for p in p_values]
    for p in p_values:
        if not 0.0 <= p <= 1.0:
            raise ValueError(f"holm_adjusted needs p-values in [0, 1], got {p}")
    order = sorted(range(len(p_values)), key=lambda i: p_values[i])
    adjusted = [0.0] * len(p_values)
    running_max = 0.0
    remaining = len(p_values)
    for rank, idx in enumerate(order):
        value = p_values[idx] * (remaining - rank)
        running_max = max(running_max, value)
        adjusted[idx] = min(1.0, running_max)
    return adjusted
