"""Explain detector score sensitivity to sentence removal.

The explainer uses a caller-supplied scorer for the full input and each
sentence-removal perturbation. Use a local scorer to keep those texts on the
same machine. Ranked deltas describe the behavior of that scorer for this
input.

Portable reports carry segment indices, hashes and lengths by default.
The report serializers use ``include_raw_text=True`` to retain available
segment text and record the choice as ``raw_text_included``.
"""

from __future__ import annotations

import hashlib
import json
import re
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from datetime import UTC
from typing import Any

from .atomic_io import write_text_output
from .execution_policy import CompletenessAccounting

__all__ = [
    "SegmentAttribution",
    "ExplanationReport",
    "CounterfactualExplainer",
    "split_sentences",
    "explain_verdict",
]


@dataclass(frozen=True, slots=True)
class SegmentAttribution:
    """Attribution of detector score change to one text segment.

    Attributes:
        segment_index: 0-based index of the segment in the original text.
        segment_text: Text available for local review and explicit export.
        segment_sha256: SHA-256 of the segment's UTF-8 bytes.
        segment_length: Stored character count for an attribution loaded
            without its original segment text.
        original_score: Detector score for the full text.
        perturbed_score: Detector score with this segment removed.
        delta: perturbed_score - original_score. Positive means removing this
               segment *increased* the score (segment was pulling the score down);
               negative means removing it *decreased* the score (segment pushed
               score up, i.e. contributed AI-likeness).
        abs_delta: Absolute contribution magnitude.
        direction: "pushes_ai" if delta < 0, "pushes_human" if delta > 0, "neutral" otherwise.
    """

    segment_index: int
    segment_text: str
    original_score: float
    perturbed_score: float
    delta: float
    abs_delta: float
    direction: str
    segment_sha256: str = ""
    segment_length: int | None = field(default=None, kw_only=True)

    def _segment_sha256(self) -> str:
        if self.segment_sha256:
            return self.segment_sha256
        return hashlib.sha256(self.segment_text.encode("utf-8")).hexdigest()

    def to_dict(self, *, include_raw_text: bool = False) -> dict[str, Any]:
        """Serialize this attribution.

        Args:
            include_raw_text: Include the stored segment text when true.

        Returns:
            The index, hash, character count, and score change. The text
            field is present when requested.
        """
        data: dict[str, Any] = {
            "segment_index": self.segment_index,
            "segment_sha256": self._segment_sha256(),
            "segment_length": (
                len(self.segment_text)
                if self.segment_text or self.segment_length is None
                else self.segment_length
            ),
            "original_score": self.original_score,
            "perturbed_score": self.perturbed_score,
            "delta": self.delta,
            "abs_delta": self.abs_delta,
            "direction": self.direction,
        }
        if include_raw_text:
            data["segment_text"] = self.segment_text
        return data


@dataclass
class ExplanationReport:
    """Full counterfactual explanation report for a detector verdict.

    ``n_scored`` counts only perturbations that returned a valid
    score (``completeness.succeeded``). Attempted, abstained and
    failed perturbations are tracked separately in ``completeness``
    (W1's shared :class:`CompletenessAccounting` from
    ``execution_policy`` -- never re-derived here) and in
    ``unscored_segments``, which records the reason for every
    unscored segment. An unscored segment is unknown, not zero
    contribution.
    """

    detector_id: str
    detector_version: str
    text_sha256: str
    original_score: float | None
    verdict: str
    n_segments: int
    n_scored: int
    segment_attribution: list[SegmentAttribution] = field(default_factory=list)
    top_ai_driving: list[SegmentAttribution] = field(default_factory=list)
    top_human_driving: list[SegmentAttribution] = field(default_factory=list)
    limitations: list[str] = field(default_factory=list)
    explanation_id: str = ""
    created_at: str = ""
    completeness: CompletenessAccounting | None = None
    unscored_segments: list[dict[str, Any]] = field(default_factory=list)

    def to_dict(self, *, include_raw_text: bool = False) -> dict[str, Any]:
        """Serialize the full report.

        Args:
            include_raw_text: Include the stored text in each attribution
                when true and record the choice in ``raw_text_included``.

        Returns:
            Report identity, limitations, attribution lists, and separate
            counts of attempted, scored, abstained, and failed perturbations.
        """
        return {
            "detector_id": self.detector_id,
            "detector_version": self.detector_version,
            "text_sha256": self.text_sha256,
            "original_score": self.original_score,
            "verdict": self.verdict,
            "n_segments": self.n_segments,
            "n_scored": self.n_scored,
            "n_attempted": self.completeness.attempted if self.completeness else 0,
            "n_abstained": self.completeness.abstained if self.completeness else 0,
            "n_failed": self.completeness.failed if self.completeness else 0,
            "completeness": self.completeness.to_dict() if self.completeness else None,
            "explanation_coverage": _coverage_label(self.completeness),
            "unscored_segments": [dict(u) for u in self.unscored_segments],
            "segment_attribution": [
                s.to_dict(include_raw_text=include_raw_text) for s in self.segment_attribution
            ],
            "top_ai_driving": [
                s.to_dict(include_raw_text=include_raw_text) for s in self.top_ai_driving
            ],
            "top_human_driving": [
                s.to_dict(include_raw_text=include_raw_text) for s in self.top_human_driving
            ],
            "limitations": list(self.limitations),
            "explanation_id": self.explanation_id,
            "created_at": self.created_at,
            "raw_text_included": bool(include_raw_text),
        }

    def summary(self, *, include_raw_text: bool = False) -> dict[str, Any]:
        """Summarize the report and its strongest score changes.

        Args:
            include_raw_text: Include up to 80 characters from each top
                segment when true.

        Returns:
            Verdict context, accounting, and the index and hash of the
            strongest available segment in each direction.
        """
        top_ai = self.top_ai_driving[0] if self.top_ai_driving else None
        top_human = self.top_human_driving[0] if self.top_human_driving else None
        return {
            "detector_id": self.detector_id,
            "verdict": self.verdict,
            "n_segments": self.n_segments,
            "n_scored": self.n_scored,
            "n_attempted": self.completeness.attempted if self.completeness else 0,
            "n_abstained": self.completeness.abstained if self.completeness else 0,
            "n_failed": self.completeness.failed if self.completeness else 0,
            "explanation_coverage": _coverage_label(self.completeness),
            "top_ai_driving_count": len(self.top_ai_driving),
            "top_human_driving_count": len(self.top_human_driving),
            "most_ai_driving_segment": (
                top_ai.segment_text[:80] if include_raw_text and top_ai is not None else None
            ),
            "most_ai_driving_segment_index": (top_ai.segment_index if top_ai is not None else None),
            "most_ai_driving_segment_sha256": (
                top_ai._segment_sha256() if top_ai is not None else None
            ),
            "most_human_driving_segment": (
                top_human.segment_text[:80] if include_raw_text and top_human is not None else None
            ),
            "most_human_driving_segment_index": (
                top_human.segment_index if top_human is not None else None
            ),
            "most_human_driving_segment_sha256": (
                top_human._segment_sha256() if top_human is not None else None
            ),
            "raw_text_included": bool(include_raw_text),
        }


def _coverage_label(completeness: CompletenessAccounting | None) -> str:
    """Coverage label for an explanation: "complete", "partial" or "absent".

    "complete" iff every selected perturbation scored; "absent" iff
    none scored (including when no perturbation was selected);
    "partial" otherwise.
    """
    if completeness is None or completeness.succeeded == 0:
        return "absent"
    if completeness.succeeded == completeness.selected:
        return "complete"
    return "partial"


_SENTENCE_SPLIT_RE = re.compile(r"(?<=[.!?])\s+")


def split_sentences(text: str, min_words: int = 2) -> list[str]:
    """Split text into sentence segments for counterfactual analysis.

    Args:
        text: Source text to split.
        min_words: Merge a fragment smaller than this with the preceding
            segment when one exists. Use one to retain every fragment.

    Returns:
        Non-empty, stripped segments in source order.
    """
    if not text or not text.strip():
        return []

    raw = _SENTENCE_SPLIT_RE.split(text.strip())
    segments: list[str] = []
    for part in raw:
        part = part.strip()
        if not part:
            continue
        # Merge very short fragments with previous segment
        if segments and len(part.split()) < min_words:
            segments[-1] = segments[-1] + " " + part
        else:
            segments.append(part)
    return segments


# Default limitations for explanation reports
EXPLANATION_LIMITATIONS = [
    "Counterfactual attribution measures score sensitivity, not causal proof of authorship.",
    "Sentence-level attribution does not constitute a sentence-level authorship probability.",
    "Attribution deltas depend on detector internals and may not generalise across detectors.",
    "Explanations are computed on the exact detector version recorded; results may differ after detector updates.",
]


def _noop_progress(completed: int, total: int) -> None:
    pass


class CounterfactualExplainer:
    """Counterfactual explainer for any score_fn-based detector.

    The explainer is detector-agnostic: it accepts a scoring function
    ``score_fn(text) -> float | None`` and produces per-segment attribution
    by removing each segment and re-scoring.
    """

    def __init__(
        self,
        score_fn: Callable[[str], float | None],
        *,
        detector_id: str = "unknown",
        detector_version: str = "0.0.0",
        top_k: int = 3,
        merge_short_segments: bool = True,
    ) -> None:
        """Configure a sentence-removal explanation.

        Args:
            score_fn: Function returning a finite score on a scale where
                higher means stronger machine-generation signals, or
                ``None`` for abstention.
            detector_id: Detector identifier for the report.
            detector_version: Detector version for the report.
            top_k: Number of top segments to retain in each direction.
            merge_short_segments: Attach one-word fragments to the preceding
                segment when true.

        Raises:
            ValueError: The score function is not callable.
        """
        if not callable(score_fn):
            raise ValueError("score_fn must be callable")
        self.score_fn = score_fn
        self.detector_id = detector_id
        self.detector_version = detector_version
        self.top_k = max(1, int(top_k))
        self.merge_short_segments = merge_short_segments

    def explain(
        self,
        text: str,
        *,
        progress: Callable[[int, int], None] | None = None,
    ) -> ExplanationReport:
        """Measure score changes when individual segments are removed.

        A scorer exception on a perturbation records its exception type
        as a failed attempt. Exceptions from scoring the original or
        reporting progress propagate to the caller.

        Args:
            text: Original text to score and perturb.
            progress: Optional callback with completed attempts and the
                total number of selected perturbations.

        Returns:
            Per-segment score changes and their completeness accounting.
        """
        if progress is None:
            progress = _noop_progress

        segments = split_sentences(text, min_words=2 if self.merge_short_segments else 1)
        original_score = self.score_fn(text)

        attributions: list[SegmentAttribution] = []
        unscored: list[dict[str, Any]] = []
        # One perturbation is selected per segment when removal is
        # meaningful (at least two segments). The counters below
        # partition the attempts; only `succeeded` becomes n_scored.
        selected = len(segments) if len(segments) > 1 else 0
        attempted = 0
        succeeded = 0
        abstained = 0
        failed = 0

        if original_score is not None and len(segments) > 1:
            for idx, segment in enumerate(segments):
                # Remove this segment
                remaining = [s for i, s in enumerate(segments) if i != idx]
                perturbed_text = " ".join(remaining)
                attempted += 1
                try:
                    perturbed_score = self.score_fn(perturbed_text)
                except Exception as exc:  # noqa: BLE001 - recorded, not swallowed
                    failed += 1
                    unscored.append(
                        {
                            "segment_index": idx,
                            "outcome": "failed",
                            "reason": (
                                f"score function raised {type(exc).__name__} on the perturbed text"
                            ),
                        }
                    )
                    progress(idx + 1, selected)
                    continue

                if perturbed_score is None:
                    # Detector abstained on the perturbed text; the
                    # segment stays unknown, not zero contribution.
                    abstained += 1
                    unscored.append(
                        {
                            "segment_index": idx,
                            "outcome": "abstained",
                            "reason": "detector abstained on the perturbed text (score None)",
                        }
                    )
                    progress(idx + 1, selected)
                    continue

                succeeded += 1
                delta = perturbed_score - original_score
                if delta < 0:
                    direction = "pushes_ai"
                elif delta > 0:
                    direction = "pushes_human"
                else:
                    direction = "neutral"

                attributions.append(
                    SegmentAttribution(
                        segment_index=idx,
                        segment_text=segment,
                        segment_sha256=hashlib.sha256(segment.encode("utf-8")).hexdigest(),
                        original_score=original_score,
                        perturbed_score=perturbed_score,
                        delta=round(delta, 6),
                        abs_delta=round(abs(delta), 6),
                        direction=direction,
                    )
                )
                progress(idx + 1, selected)

        completeness = CompletenessAccounting(
            selected=selected,
            attempted=attempted,
            succeeded=succeeded,
            abstained=abstained,
            failed=failed,
        )

        limitations = list(EXPLANATION_LIMITATIONS)
        if original_score is None:
            limitations.append(
                "Detector abstained on the full text; no counterfactual explanation is available."
            )
        elif len(segments) <= 1:
            limitations.append(
                "Only one segment: counterfactual removal requires at least "
                "two segments, so no perturbation was attempted."
            )
        elif succeeded == 0:
            limitations.append(
                f"No segment attributions: all {selected} perturbations were "
                f"unscored ({abstained} abstained, {failed} failed); absence "
                "of attribution is unknown, not zero contribution."
            )
        elif abstained or failed:
            limitations.append(
                f"Explanation coverage partial: {succeeded} of {selected} "
                f"perturbations scored ({abstained} abstained, {failed} "
                "failed); unscored segments are unknown, not zero contribution."
            )

        # Rank by |delta| descending, split by direction
        ranked = sorted(attributions, key=lambda a: a.abs_delta, reverse=True)
        top_ai = [a for a in ranked if a.direction == "pushes_ai"][: self.top_k]
        top_human = [a for a in ranked if a.direction == "pushes_human"][: self.top_k]

        report = ExplanationReport(
            detector_id=self.detector_id,
            detector_version=self.detector_version,
            text_sha256=hashlib.sha256(text.encode("utf-8")).hexdigest(),
            original_score=original_score,
            verdict="",  # Filled by caller if known
            n_segments=len(segments),
            n_scored=succeeded,
            segment_attribution=attributions,
            top_ai_driving=top_ai,
            top_human_driving=top_human,
            limitations=limitations,
            completeness=completeness,
            unscored_segments=unscored,
        )
        report.explanation_id = _explanation_id(report)
        report.created_at = _now_iso()
        return report

    def explain_ranked(self, text: str) -> list[SegmentAttribution]:
        """Rank scored segments by descending absolute score change.

        Args:
            text: Original text to score and perturb.

        Returns:
            Attribution records for successful perturbations.
        """
        report = self.explain(text)
        return sorted(report.segment_attribution, key=lambda a: a.abs_delta, reverse=True)


def _now_iso() -> str:
    from datetime import datetime

    return datetime.now(UTC).isoformat()


def _explanation_id(report: ExplanationReport) -> str:
    """Deterministic explanation ID from detector + text + attribution."""
    canonical = json.dumps(
        {
            "detector_id": report.detector_id,
            "text_sha256": report.text_sha256,
            "n_scored": report.n_scored,
            "deltas": [a.delta for a in report.segment_attribution],
        },
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
    )
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()[:16]


def explain_verdict(
    text: str,
    score_fn: Callable[[str], float | None],
    *,
    detector_id: str = "unknown",
    detector_version: str = "0.0.0",
    verdict: str = "",
    top_k: int = 3,
) -> ExplanationReport:
    """Build a sentence-removal explanation for an existing verdict.

    Args:
        text: Original text to score and perturb.
        score_fn: Function returning a finite score on a scale where
            higher means stronger machine-generation signals, or ``None``
            for abstention.
        detector_id: Detector identifier for the report.
        detector_version: Detector version for the report.
        verdict: Verdict label to carry forward from the caller.
        top_k: Number of top segments to retain in each direction.

    Returns:
        A report with attribution, coverage, and limitations.
    """
    explainer = CounterfactualExplainer(
        score_fn,
        detector_id=detector_id,
        detector_version=detector_version,
        top_k=top_k,
    )
    report = explainer.explain(text)
    # Record the verdict for provenance
    report.verdict = verdict
    report.explanation_id = _explanation_id(report)
    return report


def save_explanation_report(
    report: ExplanationReport, path: str, *, include_raw_text: bool = False
) -> None:
    """Write a UTF-8 explanation report as JSON.

    Regular files are replaced after the new report has been serialized
    and staged. An error before replacement preserves the previous file.

    Args:
        report: Explanation report to serialize.
        path: Output path with an existing parent directory. Symlinks
            to regular files are followed and existing access bits are kept.
        include_raw_text: Include stored segment text when true.

    Raises:
        TypeError: The report contains a value that cannot be serialized as JSON.
        UnicodeError: The output cannot be encoded as UTF-8.
        OSError: The destination could not be staged or written.
    """
    payload = report.to_dict(include_raw_text=include_raw_text)
    text = json.dumps(payload, indent=2, ensure_ascii=False)
    write_text_output(path, text + "\n", preserve_mode=True, native_newlines=True)


def _attribution_from_dict(data: Mapping[str, Any]) -> SegmentAttribution:
    """Rebuild an attribution, preserving its stored length after redaction."""
    raw_text = data.get("segment_text")
    segment_text = raw_text if isinstance(raw_text, str) else ""
    stored_length = data.get("segment_length")
    segment_length = None
    if not segment_text and type(stored_length) is int and stored_length >= 0:
        segment_length = stored_length
    segment_sha256 = (
        data.get("segment_sha256") if isinstance(data.get("segment_sha256"), str) else ""
    )
    if not segment_sha256 and segment_text:
        segment_sha256 = hashlib.sha256(segment_text.encode("utf-8")).hexdigest()
    return SegmentAttribution(
        segment_index=int(data["segment_index"]),
        segment_text=segment_text,
        segment_sha256=segment_sha256,
        segment_length=segment_length,
        original_score=data["original_score"],
        perturbed_score=data["perturbed_score"],
        delta=data["delta"],
        abs_delta=data["abs_delta"],
        direction=data["direction"],
    )


def _load_attribution_list(data: Mapping[str, Any], field: str) -> list[SegmentAttribution]:
    """Decode one optional attribution array.

    Args:
        data: The decoded explanation report object.
        field: The name of the attribution array in the report.

    Returns:
        Attributions in file order. An omitted array gives an empty list.

    Raises:
        ValueError: The field is not an array of attribution objects.
    """
    entries = data.get(field, [])
    if not isinstance(entries, list):
        raise ValueError(f"{field} must be a JSON array.")
    attributions = []
    for index, entry in enumerate(entries):
        if not isinstance(entry, dict):
            raise ValueError(f"{field}[{index}] must be a JSON object.")
        attributions.append(_attribution_from_dict(entry))
    return attributions


def load_explanation_report(path: str) -> ExplanationReport:
    """Read an explanation report from a UTF-8 JSON file.

    Args:
        path: Existing report file.

    Returns:
        The stored attribution and coverage. Older reports without
        completeness retain their original scored count.

    Raises:
        OSError: The source could not be opened or read.
        json.JSONDecodeError: The source contains invalid JSON.
        KeyError: A required report or attribution field is missing.
        ValueError: The JSON root or an attribution array has an invalid shape.
    """
    with open(path, encoding="utf-8") as f:
        data = json.load(f)
    if not isinstance(data, dict):
        raise ValueError("Explanation report must be a JSON object.")
    completeness_data = data.get("completeness")
    completeness = (
        CompletenessAccounting.from_dict(completeness_data)
        if isinstance(completeness_data, dict)
        else None
    )
    return ExplanationReport(
        detector_id=data["detector_id"],
        detector_version=data["detector_version"],
        text_sha256=data["text_sha256"],
        original_score=data.get("original_score"),
        verdict=data.get("verdict", ""),
        n_segments=data["n_segments"],
        n_scored=data["n_scored"],
        segment_attribution=_load_attribution_list(data, "segment_attribution"),
        top_ai_driving=_load_attribution_list(data, "top_ai_driving"),
        top_human_driving=_load_attribution_list(data, "top_human_driving"),
        limitations=list(data.get("limitations", [])),
        explanation_id=data.get("explanation_id", ""),
        created_at=data.get("created_at", ""),
        completeness=completeness,
        unscored_segments=[
            dict(u) for u in data.get("unscored_segments", []) if isinstance(u, dict)
        ],
    )
