"""Compare lexical and structural variation across sentence-based text segments.

The checker measures word and sentence counts, type-token and hapax ratios,
average word length, distinct words per sentence and lexical entropy.
Finding-level confidence values are heuristic weights. Overall confidence
is undefined and the consistency score requires at least three segments.
"""

from __future__ import annotations

import hashlib
import math
import re
import statistics
import uuid
from collections import Counter
from collections.abc import Mapping
from copy import deepcopy
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any

from .conditions import LANGUAGE_TAG_PATTERN

__all__ = [
    "SemanticSegment",
    "ConsistencyFinding",
    "SemanticConsistencyReport",
    "SemanticConsistencyChecker",
    "analyze_semantic_consistency",
]


@dataclass(frozen=True, slots=True)
class SemanticSegment:
    """A text segment with its semantic features."""

    index: int
    text: str
    word_count: int
    sentence_count: int
    avg_word_length: float
    type_token_ratio: float
    hapax_ratio: float
    pos_distribution: dict[str, float]  # Empty when word classes were not measured.
    semantic_density: float  # Distinct lowercased tokens per sentence.
    entropy: float  # Lexical entropy


@dataclass(frozen=True, slots=True)
class ConsistencyFinding:
    """A detected consistency anomaly."""

    finding_id: str
    category: str  # "style", "topic", "structure", "lexical", "semantic", "coherence"
    description: str
    evidence: float  # Quantitative evidence (0-1 scale)
    severity: str  # "critical", "high", "medium", "low"
    confidence: float  # Uncalibrated heuristic weight (0-1), NOT an
    # empirically calibrated probability.
    segment_indices: tuple[int, int]  # Segment range affected
    details: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        """Convert a consistency finding to report fields.

        Returns:
            The finding's category, heuristic weights, segment range, and
            an independent copy of the details dictionary.
        """
        return {
            "finding_id": self.finding_id,
            "category": self.category,
            "description": self.description,
            "evidence": self.evidence,
            "severity": self.severity,
            "confidence": self.confidence,
            "segment_indices": list(self.segment_indices),
            "details": deepcopy(self.details),
        }


@dataclass
class SemanticConsistencyReport:
    """Complete semantic consistency analysis report.

    ``risk_level`` is ``"unknown"`` whenever the input is below the
    support floor (fewer than three segments), in an unsupported
    language, or a consistency check failed: a risk level is only
    asserted from a fully supported run. ``overall_consistency_score``
    is ``None`` (undefined) below three segments, and ``confidence``
    is always ``None`` -- no empirically calibrated confidence exists
    for this heuristic aggregate. A clean result (``risk_level ==
    "none"``) means no consistency anomalies were observed under the
    stated checks, not a probability 1 of absence.
    """

    text_sha256: str
    text_length: int
    n_segments: int
    findings: list[dict[str, Any]] = field(default_factory=list)
    # 0 = human-like variation, 1 = AI-like consistency; None when
    # undefined (fewer than three segments).
    overall_consistency_score: float | None = None
    # "none", "low", "medium", "high", "critical", "unknown". The
    # fail-closed default is "unknown": a report only claims a risk
    # level when analyze() asserts it from a supported run.
    risk_level: str = "unknown"
    # Overall confidence: always None (uncalibrated).
    confidence: float | None = None
    segments_analyzed: int = 0
    # Names of consistency checks that raised instead of returning
    # findings. A failed check is coverage loss, never evidence of
    # absence.
    checks_failed: list[str] = field(default_factory=list)
    # "sufficient" or "insufficient" (too few segments, unsupported
    # language, or incomplete check coverage). The fail-closed default
    # is "insufficient".
    support_status: str = "insufficient"
    limitations: list[str] = field(default_factory=list)
    metadata: dict[str, Any] = field(default_factory=dict)
    report_id: str = ""
    created_at: str = ""

    def to_dict(self) -> dict[str, Any]:
        """Export the complete consistency report.

        Returns:
            Report identifiers, support state, findings, and limitations.
            Findings and metadata are independent snapshots of the report.
        """
        return {
            "text_sha256": self.text_sha256,
            "text_length": self.text_length,
            "n_segments": self.n_segments,
            "findings": deepcopy(self.findings),
            "overall_consistency_score": self.overall_consistency_score,
            "risk_level": self.risk_level,
            "confidence": self.confidence,
            "segments_analyzed": self.segments_analyzed,
            "checks_failed": list(self.checks_failed),
            "support_status": self.support_status,
            "limitations": list(self.limitations),
            "metadata": deepcopy(self.metadata),
            "report_id": self.report_id,
            "created_at": self.created_at,
        }

    def summary(self) -> dict[str, Any]:
        """Summarize the consistency analysis for review.

        Returns:
            A shortened input hash, the assessment and support status,
            the finding count, and any failed check names.
        """
        return {
            "text_sha256": self.text_sha256[:16] + "...",
            "risk_level": self.risk_level,
            "consistency_score": self.overall_consistency_score,
            "confidence": self.confidence,
            "total_findings": len(self.findings),
            "checks_failed": list(self.checks_failed),
            "support_status": self.support_status,
        }


# ============================================================
# Helper Functions
# ============================================================

_SENTENCE_RE = re.compile(r"(?<=[.!?])\s+")


def _now_iso() -> str:
    return datetime.now(UTC).isoformat()


def _sha256(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _uuid() -> str:
    return str(uuid.uuid4())


def _split_into_segments(text: str, target_segment_words: int = 100) -> list[str]:
    """Split text into roughly equal semantic segments."""
    if not text or not text.strip():
        return []

    sentences = _SENTENCE_RE.split(text.strip())
    segments = []
    current_segment = []
    current_words = 0

    for sentence in sentences:
        words = sentence.split()
        if current_words + len(words) > target_segment_words and current_segment:
            segments.append(" ".join(current_segment))
            current_segment = [sentence]
            current_words = len(words)
        else:
            current_segment.append(sentence)
            current_words += len(words)

    if current_segment:
        segments.append(" ".join(current_segment))

    return segments


def _analyze_segment(text: str, index: int) -> SemanticSegment:
    """Analyze a single text segment for semantic features."""
    words = text.split()
    word_count = len(words)
    sentences = _SENTENCE_RE.split(text.strip())
    sentence_count = sum(1 for sentence in sentences if sentence)

    # Type-token ratio
    word_counts = Counter(word.lower() for word in words)
    unique_words = len(word_counts)
    type_token_ratio = unique_words / word_count if word_count > 0 else 0.0

    # Hapax ratio (words appearing exactly once)
    hapax_count = sum(1 for c in word_counts.values() if c == 1)
    hapax_ratio = hapax_count / unique_words if unique_words > 0 else 0.0

    # Average word length
    avg_word_length = sum(len(w) for w in words) / word_count if word_count > 0 else 0.0

    # Lexical entropy
    if word_count > 0:
        probs = [count / word_count for count in word_counts.values()]
        entropy = -sum(p * math.log2(p) for p in probs if p > 0)
    else:
        entropy = 0.0

    semantic_density = unique_words / sentence_count if sentence_count > 0 else 0.0

    return SemanticSegment(
        index=index,
        text=text[:200],  # Truncate for storage
        word_count=word_count,
        sentence_count=sentence_count,
        avg_word_length=avg_word_length,
        type_token_ratio=type_token_ratio,
        hapax_ratio=hapax_ratio,
        pos_distribution={},
        semantic_density=semantic_density,
        entropy=entropy,
    )


# ============================================================
# Consistency Detectors
# ============================================================


def _detect_excessive_coherence(segments: list[SemanticSegment]) -> list[dict]:
    """Detect unnaturally high semantic coherence across segments."""
    if len(segments) < 3:
        return []

    findings = []

    # Check type-token ratio consistency (too consistent = suspicious)
    ttr_values = [s.type_token_ratio for s in segments]
    ttr_mean = statistics.mean(ttr_values)
    ttr_stdev = statistics.stdev(ttr_values) if len(ttr_values) > 1 else 0.0

    # Too low variance in TTR = suspiciously consistent
    if ttr_stdev < 0.02 and ttr_mean > 0.3:
        findings.append(
            {
                "finding_id": f"excessive_ttr_consistency_{_sha256('ttr')[:8]}",
                "category": "lexical",
                "description": "Type-token ratios vary little across segments",
                "evidence": round(ttr_stdev, 4),
                "severity": "medium",
                "confidence": 0.7,
                "segment_indices": (0, len(segments) - 1),
                "details": {
                    "ttr_mean": round(ttr_mean, 4),
                    "ttr_stdev": round(ttr_stdev, 4),
                    "threshold": 0.02,
                },
            }
        )

    # Check entropy consistency
    entropy_values = [s.entropy for s in segments]
    entropy_mean = statistics.mean(entropy_values)
    entropy_stdev = statistics.stdev(entropy_values) if len(entropy_values) > 1 else 0.0

    if entropy_stdev < 0.15 and entropy_mean > 2.0:
        findings.append(
            {
                "finding_id": f"excessive_entropy_consistency_{_sha256('entropy')[:8]}",
                "category": "lexical",
                "description": "Lexical entropy varies little across segments",
                "evidence": round(entropy_stdev, 4),
                "severity": "medium",
                "confidence": 0.65,
                "segment_indices": (0, len(segments) - 1),
                "details": {
                    "entropy_mean": round(entropy_mean, 4),
                    "entropy_stdev": round(entropy_stdev, 4),
                },
            }
        )

    return findings


def _detect_structural_rigidity(segments: list[SemanticSegment]) -> list[dict]:
    """Detect unnaturally rigid structure (same sentence/word counts, etc.)."""
    if len(segments) < 3:
        return []

    findings = []

    # Check word count consistency
    word_counts = [s.word_count for s in segments]
    wc_mean = statistics.mean(word_counts)
    wc_stdev = statistics.stdev(word_counts) if len(word_counts) > 1 else 0.0

    if wc_stdev < 5.0 and wc_mean > 20:
        findings.append(
            {
                "finding_id": f"structural_word_count_rigidity_{_sha256('wc')[:8]}",
                "category": "structure",
                "description": "Word counts vary little across segments",
                "evidence": round(wc_stdev, 2),
                "severity": "medium",
                "confidence": 0.65,
                "segment_indices": (0, len(segments) - 1),
                "details": {"mean": round(wc_mean, 1), "stdev": round(wc_stdev, 2)},
            }
        )

    # Check sentence count consistency
    sentence_counts = [s.sentence_count for s in segments]
    sc_mean = statistics.mean(sentence_counts)
    sc_stdev = statistics.stdev(sentence_counts) if len(sentence_counts) > 1 else 0.0

    if sc_stdev < 1.0 and sc_mean > 2:
        findings.append(
            {
                "finding_id": f"structural_sentence_rigidity_{_sha256('sc')[:8]}",
                "category": "structure",
                "description": "Sentence counts vary little across segments",
                "evidence": round(sc_stdev, 2),
                "severity": "medium",
                "confidence": 0.6,
                "segment_indices": (0, len(segments) - 1),
                "details": {"mean": round(sc_mean, 1), "stdev": round(sc_stdev, 2)},
            }
        )

    return findings


def _detect_semantic_overcoherence(segments: list[SemanticSegment]) -> list[dict]:
    """Detect semantic overcoherence - too smooth transitions between topics."""
    if len(segments) < 4:
        return []

    findings = []

    # Check hapax ratio consistency (too consistent = AI)
    hapax_values = [s.hapax_ratio for s in segments]
    hapax_mean = statistics.mean(hapax_values)
    hapax_stdev = statistics.stdev(hapax_values) if len(hapax_values) > 1 else 0.0

    if hapax_stdev < 0.03 and hapax_mean > 0.2:
        findings.append(
            {
                "finding_id": f"semantic_hapax_overcoherence_{_sha256('hapax')[:8]}",
                "category": "semantic",
                "description": "The proportion of distinct words occurring once varies little across segments",
                "evidence": round(hapax_stdev, 4),
                "severity": "medium",
                "confidence": 0.65,
                "segment_indices": (0, len(segments) - 1),
                "details": {"mean": round(hapax_mean, 4), "stdev": round(hapax_stdev, 4)},
            }
        )

    # Check semantic density consistency
    density_values = [s.semantic_density for s in segments]
    density_mean = statistics.mean(density_values)
    density_stdev = statistics.stdev(density_values) if len(density_values) > 1 else 0.0

    if density_stdev < 0.1 and density_mean > 1.0:
        findings.append(
            {
                "finding_id": f"semantic_density_overcoherence_{_sha256('density')[:8]}",
                "category": "semantic",
                "description": "Distinct words per sentence vary little across segments",
                "evidence": round(density_stdev, 4),
                "severity": "medium",
                "confidence": 0.6,
                "segment_indices": (0, len(segments) - 1),
                "details": {"mean": round(density_mean, 4), "stdev": round(density_stdev, 4)},
            }
        )

    return findings


def _detect_lack_of_digression(segments: list[SemanticSegment]) -> list[dict]:
    """Detect lack of natural digressions or topic shifts."""
    if len(segments) < 5:
        return []

    findings = []

    # Check for unnatural consistency in avg word length
    awl_values = [s.avg_word_length for s in segments]
    awl_stdev = statistics.stdev(awl_values) if len(awl_values) > 1 else 0.0

    if awl_stdev < 0.15:
        findings.append(
            {
                "finding_id": f"no_digression_awl_{_sha256('awl')[:8]}",
                "category": "style",
                "description": "Average word length varies little across segments",
                "evidence": round(awl_stdev, 4),
                "severity": "low",
                "confidence": 0.55,
                "segment_indices": (0, len(segments) - 1),
                "details": {"awl_stdev": round(awl_stdev, 4)},
            }
        )

    return findings


def _detect_repetitive_structures(segments: list[SemanticSegment]) -> list[dict]:
    """Detect repetitive sentence/paragraph structures."""
    if len(segments) < 3:
        return []

    findings = []

    # Check for repetitive sentence starts (simplified)
    # This is a simplified check - in practice would use NLP
    # For now, check word count patterns that might indicate template use
    word_counts = [s.word_count for s in segments]
    if len(set(word_counts)) == 1 and len(segments) > 2:
        findings.append(
            {
                "finding_id": f"repetitive_word_counts_{_sha256('wc')[:8]}",
                "category": "structure",
                "description": "All segments have the same word count",
                "evidence": 1.0,
                "severity": "high",
                "confidence": 0.85,
                "segment_indices": (0, len(segments) - 1),
                "details": {"word_count": segments[0].word_count, "count": len(segments)},
            }
        )

    return findings


# ============================================================
# Main Checker Class
# ============================================================

# Minimum segments for a consistency assessment (IF-12). Every
# consistency detector below requires at least three segments, and a
# consistency aggregate over one or two segments has no meaning, so
# fewer segments abstain with an undefined (None) score.
MIN_SEGMENTS_FOR_ASSESSMENT = 3

_LATIN_RE = re.compile(r"[A-Za-z]")


def _language_support(text: str, language: str | None) -> tuple[bool, str | None]:
    """Check whether the text is in this checker's supported language.

    The checks are English-specific. A caller-declared non-English
    language abstains; without a declaration, text with no
    Latin-script letters at all is treated as unsupported. Returns
    ``(supported, reason)`` with ``reason`` set only when unsupported.
    """
    if language is not None:
        tag = language.strip().lower()
        if tag != "english" and not (
            re.fullmatch(LANGUAGE_TAG_PATTERN, tag) and tag.partition("-")[0] in {"en", "eng"}
        ):
            return False, (
                f"Unsupported language: declared language {language!r} is not English; "
                "checks are English-specific."
            )
    if not _LATIN_RE.search(text):
        return False, (
            "Unsupported language: no Latin-script text detected; checks are English-specific."
        )
    return True, None


class SemanticConsistencyChecker:
    """Measure variation across segments of English text."""

    def __init__(self, segment_word_target: int = 100):
        """Configure a local consistency check.

        Args:
            segment_word_target: Approximate target words per segment.

        Raises:
            ValueError: The target is not a positive integer.
        """
        self.segment_word_target = segment_word_target

    @property
    def segment_word_target(self) -> int:
        """Return the configured positive integer segment target."""
        return self._segment_word_target

    @segment_word_target.setter
    def segment_word_target(self, segment_word_target: int) -> None:
        """Update the target without changing the previous value on error.

        Args:
            segment_word_target: Approximate positive integer words per segment.

        Raises:
            ValueError: The target is not a positive integer.
        """
        if type(segment_word_target) is not int or segment_word_target < 1:
            raise ValueError("segment_word_target must be a positive integer.")
        self._segment_word_target = segment_word_target

    def analyze(
        self, text: str, *, metadata: dict[str, Any] | None = None, language: str | None = None
    ) -> SemanticConsistencyReport:
        """Analyze variation across segments of English text.

        Args:
            text: Source text to segment and analyze.
            metadata: Optional mapping with string keys, copied independently
                before recording the configured target and declared language.
            language: Optional caller-declared language code such as ``"en"``.
                The English-specific checks require text with ASCII Latin
                letters and a compatible declaration when one is supplied.

        Returns:
            The observed findings and assessment. Inputs with fewer than
            three segments, unsupported languages, or failed checks carry
            unknown risk and no consistency score. The confidence field
            has no calibrated value.

        Raises:
            ValueError: Text or language has an invalid type, or metadata is
                not a mapping with string keys.
        """
        if not isinstance(text, str):
            raise ValueError("text must be a string.")
        if language is not None and not isinstance(language, str):
            raise ValueError("language must be a string or None.")
        if metadata is not None:
            if not isinstance(metadata, Mapping):
                raise ValueError("metadata must be a mapping with string keys.")
            if any(not isinstance(key, str) for key in metadata):
                raise ValueError("metadata must be a mapping with string keys.")
        report_metadata = deepcopy(dict(metadata or {}))
        report_metadata["segment_word_target"] = self.segment_word_target
        if language is None:
            report_metadata.pop("declared_language", None)
        else:
            report_metadata["declared_language"] = language.strip().lower()

        if not text or not text.strip():
            return SemanticConsistencyReport(
                text_sha256=_sha256(text or ""),
                text_length=len(text or ""),
                n_segments=0,
                risk_level="unknown",
                confidence=None,
                support_status="insufficient",
                metadata=report_metadata,
                limitations=[
                    "Empty input text",
                    "Insufficient support: empty input -- no consistency assessment.",
                ],
            )

        language_ok, language_reason = _language_support(text, language)

        # Split into segments
        raw_segments = _split_into_segments(text, self.segment_word_target)
        segments = [_analyze_segment(segment, i) for i, segment in enumerate(raw_segments)]

        support_reasons: list[str] = []
        if len(segments) < MIN_SEGMENTS_FOR_ASSESSMENT:
            support_reasons.append(
                f"Insufficient support: {len(segments)} segment(s) (minimum "
                f"{MIN_SEGMENTS_FOR_ASSESSMENT}) -- consistency aggregates are "
                "undefined and no risk level is asserted."
            )
        if not language_ok and language_reason is not None:
            support_reasons.append(language_reason)

        # Run all detectors, tracking failures explicitly instead of
        # silently treating a raised check as "no finding".
        checks: list[tuple[str, Any]] = [
            ("excessive_coherence", _detect_excessive_coherence),
            ("structural_rigidity", _detect_structural_rigidity),
            ("semantic_overcoherence", _detect_semantic_overcoherence),
            ("lack_of_digression", _detect_lack_of_digression),
            ("repetitive_structures", _detect_repetitive_structures),
        ]
        all_findings: list[dict] = []
        checks_failed: list[str] = []
        for check_name, check_fn in checks:
            try:
                all_findings.extend(check_fn(segments))
            except Exception:
                checks_failed.append(check_name)
        if checks_failed:
            support_reasons.append(
                "Incomplete check coverage: "
                f"{len(checks_failed)} check(s) failed and were excluded "
                f"from the assessment: {', '.join(sorted(checks_failed))}. "
                "A failed check is not evidence of absence."
            )

        # Compute overall consistency score (0 = human-like, 1 = AI-like).
        # Undefined (None) below the segment floor.
        consistency_score = self._compute_consistency_score(segments)
        risk_level, confidence = self._assess_risk(all_findings)

        # Support gating: any coverage gap fails the assessment closed
        # to "unknown" -- the observed findings stay visible, but no
        # risk level or score is asserted from an unsupported/partial run.
        support_status = "sufficient" if not support_reasons else "insufficient"
        if support_status == "insufficient":
            risk_level, confidence = "unknown", None
            consistency_score = None

        limitations = [
            "Semantic consistency is a heuristic, not proof of AI authorship.",
            "Highly edited human text may appear consistent.",
            "Technical/formal writing naturally has higher consistency.",
            "Short texts (< 3 segments) have reduced reliability.",
        ]
        limitations.extend(support_reasons)
        if support_status == "sufficient" and not all_findings:
            limitations.append(
                f"No consistency anomalies observed across {len(segments)} segments "
                "under the stated checks; this is not a probability of absence."
            )

        return SemanticConsistencyReport(
            text_sha256=_sha256(text),
            text_length=len(text),
            n_segments=len(segments),
            findings=all_findings,
            overall_consistency_score=consistency_score,
            risk_level=risk_level,
            confidence=confidence,
            segments_analyzed=len(segments),
            checks_failed=sorted(checks_failed),
            support_status=support_status,
            limitations=limitations,
            metadata=report_metadata,
            report_id=_sha256(_uuid())[:16],
            created_at=_now_iso(),
        )

    def _compute_consistency_score(self, segments: list[SemanticSegment]) -> float | None:
        """Compute overall consistency score (0 = human-like, 1 = AI-like).

        Returns ``None`` (undefined) when fewer than three segments
        are available: a consistency aggregate over one or two
        segments has no meaning, and 0.0 must not be read as
        human-like.
        """
        if len(segments) < MIN_SEGMENTS_FOR_ASSESSMENT:
            return None

        scores = []

        # TTR consistency
        ttr_values = [s.type_token_ratio for s in segments]
        ttr_stdev = statistics.stdev(ttr_values) if len(ttr_values) > 1 else 0.0
        ttr_score = max(0, 1.0 - (ttr_stdev / 0.05))  # Normalize: stdev 0.05 = 0, 0 = 1
        scores.append(max(0.0, min(1.0, ttr_score)))

        # Entropy consistency
        entropy_values = [s.entropy for s in segments]
        entropy_stdev = statistics.stdev(entropy_values) if len(entropy_values) > 1 else 0.0
        entropy_score = max(0.0, 1.0 - (entropy_stdev / 0.3))
        scores.append(max(0.0, min(1.0, entropy_score)))

        # Hapax consistency
        hapax_values = [s.hapax_ratio for s in segments]
        hapax_stdev = statistics.stdev(hapax_values) if len(hapax_values) > 1 else 0.0
        hapax_score = max(0.0, 1.0 - (hapax_stdev / 0.05))
        scores.append(max(0.0, min(1.0, hapax_score)))

        # Structural rigidity
        word_counts = [s.word_count for s in segments]
        wc_stdev = statistics.stdev(word_counts) if len(word_counts) > 1 else 0.0
        wc_score = max(0.0, 1.0 - (wc_stdev / 10.0))
        scores.append(max(0.0, min(1.0, wc_score)))

        # Hapax consistency
        hapax_values = [s.hapax_ratio for s in segments]
        hapax_stdev = statistics.stdev(hapax_values) if len(hapax_values) > 1 else 0.0
        hapax_score = max(0.0, 1.0 - (hapax_stdev / 0.05))
        scores.append(max(0.0, min(1.0, hapax_score)))

        return statistics.mean(scores) if scores else 0.0

    def _assess_risk(
        self,
        findings: list[dict],
    ) -> tuple[str, float | None]:
        """Assess overall risk from observed findings.

        The risk level is a heuristic summary of observed finding
        counts and severities, NOT an empirically calibrated
        probability: the returned confidence is always ``None``
        because no versioned held-out calibration artifact exists
        for this assessment. A clean result (no findings) means no
        anomalies were observed under the stated checks, not a
        probability 1 of absence.
        """
        if not findings:
            return "none", None

        total_weight = sum(
            {"critical": 1.5, "high": 1.0, "medium": 0.6, "low": 0.3}.get(
                f.get("severity", "low"), 0.3
            )
            * f.get("confidence", 0.5)
            for f in findings
        )
        max_possible = len(findings) * 1.5

        risk_score = total_weight / max_possible if max_possible > 0 else 0.0

        if risk_score >= 0.7:
            return "critical", None
        elif risk_score >= 0.5:
            return "high", None
        elif risk_score >= 0.3:
            return "medium", None
        elif risk_score >= 0.15:
            return "low", None
        else:
            return "low", None


def analyze_semantic_consistency(
    text: str,
    *,
    segment_word_target: int = 100,
    metadata: dict[str, Any] | None = None,
    language: str | None = None,
) -> SemanticConsistencyReport:
    """Analyze consistency with a one-shot checker.

    Args:
        text: Source text to segment and analyze.
        segment_word_target: Approximate target words per segment.
        metadata: Optional mapping with string keys, copied independently into
            the report.
        language: Optional caller-declared language code, with the same
            support rules as :meth:`SemanticConsistencyChecker.analyze`.

    Returns:
        The heuristic consistency report with support and observed findings.

    Raises:
        ValueError: The target, text, language, or metadata is invalid.
    """
    checker = SemanticConsistencyChecker(segment_word_target=segment_word_target)
    return checker.analyze(text, metadata=metadata, language=language)
