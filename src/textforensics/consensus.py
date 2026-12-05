"""Combine detector verdicts by declared family and summarize agreement.

Each declared detector family contributes at most one categorical vote.
A top-level probability requires a separately calibrated ensemble
probability and calibration ID supplied by the caller.

Agreement statistics summarize verdict sharing on the supplied cohort.
Family assignments come from detector metadata. Evaluating statistical
dependence and shared errors requires separate evidence.
"""

from __future__ import annotations

import math
from collections import Counter
from collections.abc import Mapping, Sequence
from dataclasses import asdict, dataclass, field
from typing import Any

from .detectors import DetectorPrediction
from .probe_metrics import require_finite_number

__all__ = [
    "FamilyVote",
    "ConsensusResult",
    "family_balanced_consensus",
    "PairwiseAgreement",
    "AgreementMatrix",
    "cohens_kappa",
    "fleiss_kappa",
    "percent_agreement",
    "build_agreement_matrix",
]


@dataclass(slots=True)
class FamilyVote:
    """One declared family's verdict and the detectors that contributed."""

    family: str
    detector_count: int
    verdict: str
    calibrated_ai_probability: float | None
    members: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)


@dataclass(slots=True)
class ConsensusResult:
    """Categorical consensus and any separately supplied calibration."""

    verdict: str
    family_agreement: float | None
    independent_families: int
    voting_families: int
    calibrated_ai_probability: float | None
    ensemble_calibration_id: str | None
    family_votes: list[FamilyVote]
    warnings: list[str] = field(default_factory=list)

    def to_dict(self) -> dict:
        """Serialize the result with independent family votes and warnings.

        Returns:
            Consensus verdict, contributing detector evidence, and limitations.
        """
        return asdict(self)


def _family_vote(
    family: str,
    predictions: list[DetectorPrediction],
) -> FamilyVote:
    usable = [
        prediction.verdict
        for prediction in predictions
        if prediction.verdict in {"ai_like", "human_like"}
    ]
    if not usable:
        verdict = "abstain"
    else:
        ai = usable.count("ai_like")
        human = usable.count("human_like")
        verdict = "ai_like" if ai > human else "human_like" if human > ai else "abstain"

    warnings: list[str] = []
    probability = None
    if len(predictions) == 1:
        probability = predictions[0].calibrated_ai_probability
    elif any(prediction.calibrated_ai_probability is not None for prediction in predictions):
        warnings.append(
            "Family probability withheld: combining component probabilities "
            "requires an independently calibrated family fusion model."
        )

    return FamilyVote(
        family=family,
        detector_count=len(predictions),
        verdict=verdict,
        calibrated_ai_probability=probability,
        members=[prediction.detector_id for prediction in predictions],
        warnings=warnings,
    )


def family_balanced_consensus(
    predictions: list[DetectorPrediction],
    *,
    ensemble_probability: float | None = None,
    ensemble_calibration_id: str | None = None,
) -> ConsensusResult:
    """Build categorical consensus from detector families.

    Args:
        predictions: Predictions for one text, grouped by declared family.
        ensemble_probability: Separately calibrated finite, non-Boolean
            ensemble probability in the closed unit interval. Supply its
            calibration ID as well.
        ensemble_calibration_id: Nonblank string identifier of the calibration for the
            provided ensemble probability.

    Returns:
        Family votes, agreement, warnings, and the overall verdict.
        Ties or fewer than two voting families produce an abstention.

    Raises:
        ValueError: The probability is invalid or its companion calibration
            identifier is missing or invalid.
    """
    if (ensemble_probability is None) != (ensemble_calibration_id is None):
        raise ValueError(
            "ensemble_probability and ensemble_calibration_id must be provided together."
        )
    if ensemble_probability is not None:
        try:
            require_finite_number(ensemble_probability, "ensemble_probability")
        except OverflowError as exc:
            raise ValueError("ensemble_probability must be finite.") from exc
        if not isinstance(ensemble_calibration_id, str) or not ensemble_calibration_id.strip():
            raise ValueError("ensemble_calibration_id must be a nonblank string.")
    if ensemble_probability is not None and not 0.0 <= ensemble_probability <= 1.0:
        raise ValueError("ensemble_probability must be between 0 and 1.")

    grouped: dict[str, list[DetectorPrediction]] = {}
    for prediction in predictions:
        grouped.setdefault(prediction.detector_family, []).append(prediction)

    family_votes = [_family_vote(family, rows) for family, rows in sorted(grouped.items())]
    voting = [vote for vote in family_votes if vote.verdict in {"ai_like", "human_like"}]

    warnings: list[str] = []
    if len(grouped) < 2:
        warnings.append(
            "Consensus requires multiple methodologically independent detector "
            "families; fewer than two families are available."
        )

    if len(voting) < 2:
        consensus_verdict = "abstain"
        agreement = None
    else:
        ai = sum(vote.verdict == "ai_like" for vote in voting)
        human = sum(vote.verdict == "human_like" for vote in voting)
        consensus_verdict = "abstain" if ai == human else "ai_like" if ai > human else "human_like"
        agreement = max(ai, human) / len(voting)
        if agreement < 1.0:
            warnings.append("Independent detector families disagree on the categorical verdict.")

    if ensemble_probability is None and any(
        prediction.calibrated_ai_probability is not None for prediction in predictions
    ):
        warnings.append(
            "Component calibrated probabilities are not fused. A separately "
            "validated ensemble calibration is required for a top-level probability."
        )

    return ConsensusResult(
        verdict=consensus_verdict,
        family_agreement=round(agreement, 4) if agreement is not None else None,
        independent_families=len(grouped),
        voting_families=len(voting),
        calibrated_ai_probability=(
            round(ensemble_probability, 4) if ensemble_probability is not None else None
        ),
        ensemble_calibration_id=ensemble_calibration_id,
        family_votes=family_votes,
        warnings=warnings,
    )


# ---------------------------------------------------------------------------
# Inter-detector agreement statistics (merged from agreement.py, Phase 2 wave e)
# ---------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class PairwiseAgreement:
    """Agreement statistics between two detectors over shared texts.

    Attributes:
        detector_a: First detector ID.
        detector_b: Second detector ID.
        paired_n: Number of texts where BOTH detectors emitted a non-abstain verdict.
        percent_agreement: Raw fraction of agreeing pairs (0-1).
        cohens_kappa: Chance-corrected agreement (-1 to 1); None when undefined.
        kappa_interpretation: Human-readable interpretation of kappa.
        confusion: Counts keyed by f"{verdict_a}|{verdict_b}".
    """

    detector_a: str
    detector_b: str
    paired_n: int
    percent_agreement: float
    cohens_kappa: float | None
    kappa_interpretation: str
    confusion: dict[str, int]

    def to_dict(self) -> dict[str, Any]:
        """Serialize pairwise statistics with a copy of the confusion counts.

        Returns:
            The detector pair and its agreement counts and statistics.
        """
        return {
            "detector_a": self.detector_a,
            "detector_b": self.detector_b,
            "paired_n": self.paired_n,
            "percent_agreement": self.percent_agreement,
            "cohens_kappa": self.cohens_kappa,
            "kappa_interpretation": self.kappa_interpretation,
            "confusion": self.confusion.copy(),
        }


@dataclass
class AgreementMatrix:
    """Multi-detector agreement analysis results."""

    detectors: list[str]
    pairwise: list[PairwiseAgreement]
    fleiss_kappa: float | None
    fleiss_n_texts: int
    fleiss_n_raters: int
    warnings: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        """Serialize the agreement matrix as an independent snapshot.

        Returns:
            Detector IDs, pairwise agreement, and aggregate statistics.
        """
        return {
            "detectors": list(self.detectors),
            "pairwise": [p.to_dict() for p in self.pairwise],
            "fleiss_kappa": self.fleiss_kappa,
            "fleiss_n_texts": self.fleiss_n_texts,
            "fleiss_n_raters": self.fleiss_n_raters,
            "warnings": list(self.warnings),
        }

    def summary(self) -> dict[str, Any]:
        """Summarize the observed agreement across detector pairs.

        Returns:
            Detector and pair counts, mean defined pairwise kappa, Fleiss'
            kappa, and a threshold-based label for the mean pairwise kappa
            under the historical ``independence_hint`` key.
        """
        valid_kappas = [p.cohens_kappa for p in self.pairwise if p.cohens_kappa is not None]
        mean_kappa = sum(valid_kappas) / len(valid_kappas) if valid_kappas else None
        if mean_kappa is None:
            independence = "undetermined"
        elif mean_kappa >= 0.8:
            independence = "highly_correlated"
        elif mean_kappa >= 0.6:
            independence = "substantially_correlated"
        elif mean_kappa >= 0.4:
            independence = "moderate_agreement"
        else:
            independence = "weakly_correlated"

        return {
            "n_detectors": len(self.detectors),
            "n_pairwise_comparisons": len(self.pairwise),
            "mean_pairwise_kappa": mean_kappa,
            "fleiss_kappa": self.fleiss_kappa,
            "independence_hint": independence,
        }


def _interpret_kappa(kappa: float) -> str:
    """Landis & Koch interpretation scale."""
    if kappa < 0:
        return "poor (less than chance)"
    if kappa < 0.20:
        return "slight"
    if kappa < 0.40:
        return "fair"
    if kappa < 0.60:
        return "moderate"
    if kappa < 0.80:
        return "substantial"
    return "almost perfect"


def _validate_sequence(values: object, name: str) -> None:
    """Require an ordered sequence rather than a string or unordered container.

    Args:
        values: Unvalidated collection supplied to an agreement function.
        name: Field name used in validation diagnostics.

    Raises:
        ValueError: The supplied object is not an ordered sequence.
    """
    if not isinstance(values, Sequence) or isinstance(values, (str, bytes, bytearray)):
        raise ValueError(f"{name} must be a sequence.")


def _validate_verdicts(values: Sequence[object], name: str) -> None:
    """Check category inputs before they become agreement observations.

    Args:
        values: Ordered sequence of textual verdicts or None.
        name: Field name used in validation diagnostics.

    Raises:
        ValueError: The collection or a label is invalid. A literal pipe
            is reserved as the separator in serialized confusion keys.
    """
    _validate_sequence(values, name)
    for index, value in enumerate(values):
        if value is not None and (not isinstance(value, str) or "|" in value):
            raise ValueError(f"{name}[{index}] must be a string without '|' or None.")


def _is_abstain(verdict: str | None) -> bool:
    """Treat None and 'abstain' as missing observations (never agreement)."""
    if verdict is None:
        return True
    return str(verdict).strip().lower() in {"abstain", "insufficient_evidence", ""}


def percent_agreement(
    verdicts_a: Sequence[str | None],
    verdicts_b: Sequence[str | None],
) -> tuple[float, int]:
    """Measure observed agreement between detectors.

    Args:
        verdicts_a: First detector's string or None verdicts in text order.
            A literal pipe is reserved for confusion keys.
        verdicts_b: Second detector's verdicts in the same order and form.

    Returns:
        Agreement as a fraction and the number of pairs with two verdicts.
        An empty paired cohort returns zero for both values.

    Raises:
        ValueError: The sequences or labels are invalid or have different lengths.
    """
    _validate_verdicts(verdicts_a, "verdicts_a")
    _validate_verdicts(verdicts_b, "verdicts_b")
    if len(verdicts_a) != len(verdicts_b):
        raise ValueError("verdict sequences must have equal length")

    paired = 0
    agreed = 0
    for a, b in zip(verdicts_a, verdicts_b, strict=False):
        if _is_abstain(a) or _is_abstain(b):
            continue
        paired += 1
        if str(a).strip().lower() == str(b).strip().lower():
            agreed += 1

    if paired == 0:
        return 0.0, 0
    return agreed / paired, paired


def cohens_kappa(
    verdicts_a: Sequence[str | None],
    verdicts_b: Sequence[str | None],
) -> tuple[float | None, float, int, dict[str, int]]:
    """Measure Cohen's kappa over paired detector verdicts.

    Args:
        verdicts_a: First detector's string or None verdicts in text order.
            A literal pipe is reserved for confusion keys.
        verdicts_b: Second detector's verdicts in the same order and form.

    Returns:
        Kappa, observed agreement fraction, paired count, and confusion
        counts keyed by normalized verdict pairs. Kappa is None when no
        pairs remain after abstentions or chance agreement is one.

    Raises:
        ValueError: The sequences or labels are invalid or have different lengths.
    """
    _validate_verdicts(verdicts_a, "verdicts_a")
    _validate_verdicts(verdicts_b, "verdicts_b")
    if len(verdicts_a) != len(verdicts_b):
        raise ValueError("verdict sequences must have equal length")

    confusion: dict[str, int] = {}
    counts_a: Counter[str] = Counter()
    counts_b: Counter[str] = Counter()
    paired = 0
    agreed = 0

    for a, b in zip(verdicts_a, verdicts_b, strict=False):
        if _is_abstain(a) or _is_abstain(b):
            continue
        va = str(a).strip().lower()
        vb = str(b).strip().lower()
        paired += 1
        counts_a[va] += 1
        counts_b[vb] += 1
        if va == vb:
            agreed += 1
        confusion[f"{va}|{vb}"] = confusion.get(f"{va}|{vb}", 0) + 1

    p_o = agreed / paired if paired else 0.0

    if paired == 0:
        return None, 0.0, 0, confusion

    # Chance agreement from marginals
    p_e = sum(
        (counts_a.get(cat, 0) / paired) * (counts_b.get(cat, 0) / paired)
        for cat in set(counts_a) | set(counts_b)
    )

    if math.isclose(p_e, 1.0):
        # Degenerate: both raters constant — kappa undefined
        return None, p_o, paired, confusion

    kappa = (p_o - p_e) / (1.0 - p_e)
    return kappa, p_o, paired, confusion


def fleiss_kappa(
    verdict_matrix: Sequence[Sequence[str | None]],
) -> tuple[float | None, int, int, list[str]]:
    """Measure multi-detector agreement with Fleiss' kappa.

    Args:
        verdict_matrix: Rectangular matrix with a row per text and a column
            per detector. Values are strings without the confusion-key
            separator or None. Retain texts with at least two usable verdicts.

    Returns:
        Kappa, usable text count, detector column count, and warnings.
        Kappa is None when fewer than two texts qualify or when chance
        agreement is one.

    Raises:
        ValueError: The matrix or its labels are invalid or rows have
            different numbers of detector columns.

    With abstentions, observed agreement averages the available verdicts'
    agreement fractions per text. Expected agreement uses the pooled
    verdicts of the retained texts.
    """
    warnings: list[str] = []
    _validate_sequence(verdict_matrix, "verdict_matrix")
    if not verdict_matrix:
        return None, 0, 0, ["empty matrix"]

    for index, row in enumerate(verdict_matrix):
        _validate_verdicts(row, f"verdict_matrix[{index}]")
    n_raters = len(verdict_matrix[0])
    for i, row in enumerate(verdict_matrix):
        if len(row) != n_raters:
            raise ValueError(f"Row {i} has {len(row)} raters, expected {n_raters}")

    n_items = 0
    totals: Counter[str] = Counter()
    p_bar_sum = 0.0
    for row in verdict_matrix:
        counts: Counter[str] = Counter()
        for v in row:
            if not _is_abstain(v):
                counts[str(v).strip().lower()] += 1
        n_i = sum(counts.values())
        if n_i < 2:
            continue
        n_items += 1
        totals.update(counts)
        agree_pairs = sum(cnt * (cnt - 1) for cnt in counts.values())
        p_i = agree_pairs / (n_i * (n_i - 1))
        p_bar_sum += p_i

    if n_items < 2:
        warnings.append("fewer than 2 usable items with >=2 non-abstaining raters")
        return None, n_items, n_raters, warnings

    total_ratings = sum(totals.values())
    categories = sorted(totals)
    p_j = {cat: totals[cat] / total_ratings for cat in categories}
    p_bar = p_bar_sum / n_items

    p_e = sum(p**2 for p in p_j.values())

    if math.isclose(p_e, 1.0):
        warnings.append("degenerate marginals: all raters constant")
        return None, n_items, n_raters, warnings

    kappa = (p_bar - p_e) / (1.0 - p_e)
    return kappa, n_items, n_raters, warnings


def build_agreement_matrix(
    detector_verdicts: dict[str, Sequence[str | None]],
) -> AgreementMatrix:
    """Measure pairwise and multi-detector agreement.

    Args:
        detector_verdicts: Nonblank string detector IDs mapped to ordered
            sequences of textual verdicts without literal pipes or None,
            with one slot per text. Use an abstention or None for a missing
            verdict.

    Returns:
        Pairwise statistics and Fleiss' kappa, with detector IDs sorted.

    Raises:
        ValueError: The mapping, detector IDs, or verdict sequences are
            invalid or the sequences have different lengths.
    """
    if not isinstance(detector_verdicts, Mapping):
        raise ValueError("detector_verdicts must be a mapping.")
    if not detector_verdicts:
        return AgreementMatrix(
            detectors=[],
            pairwise=[],
            fleiss_kappa=None,
            fleiss_n_texts=0,
            fleiss_n_raters=0,
            warnings=["no detectors provided"],
        )

    for det_id, verdicts in detector_verdicts.items():
        if not isinstance(det_id, str) or not det_id.strip():
            raise ValueError("detector_verdicts keys must be nonblank detector IDs.")
        _validate_verdicts(verdicts, f"detector_verdicts[{det_id!r}]")
    detector_ids = sorted(detector_verdicts.keys())
    n_texts = len(next(iter(detector_verdicts.values())))

    for det_id, verdicts in detector_verdicts.items():
        if len(verdicts) != n_texts:
            raise ValueError(
                f"Detector {det_id!r} has {len(verdicts)} verdicts, expected {n_texts}"
            )

    pairwise: list[PairwiseAgreement] = []
    for i, det_a in enumerate(detector_ids):
        for det_b in detector_ids[i + 1 :]:
            kappa, p_o, paired, confusion = cohens_kappa(
                detector_verdicts[det_a], detector_verdicts[det_b]
            )
            interpretation = _interpret_kappa(kappa) if kappa is not None else "undefined"
            pairwise.append(
                PairwiseAgreement(
                    detector_a=det_a,
                    detector_b=det_b,
                    paired_n=paired,
                    percent_agreement=p_o,
                    cohens_kappa=kappa,
                    kappa_interpretation=interpretation,
                    confusion=confusion,
                )
            )

    # Fleiss' kappa over the full matrix (texts as rows)
    matrix = [
        list(detector_veroids)
        for detector_veroids in zip(*(detector_verdicts[d] for d in detector_ids), strict=False)
    ]
    fleiss, n_usable, n_raters, warnings = fleiss_kappa(matrix)

    if len(detector_ids) < 2:
        warnings.append("fewer than 2 detectors: no pairwise or Fleiss statistics")
        fleiss = None

    return AgreementMatrix(
        detectors=detector_ids,
        pairwise=pairwise,
        fleiss_kappa=fleiss,
        fleiss_n_texts=n_usable,
        fleiss_n_raters=n_raters,
        warnings=warnings,
    )
