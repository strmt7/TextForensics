"""Shared result records for the built-in stylometric engine.

Analyzers use these types to describe individual signals. The engine
combines them into an analysis result that report adapters can serialize.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any


@dataclass(slots=True)
class Evidence:
    """Describe a feature used by one built-in analyzer.

    Attributes:
        feature: Name of the measured signal.
        value: Feature measurement or label.
        contribution: Signed contribution on the analyzer's heuristic scale.
        explanation: Human-readable interpretation of the feature.
    """

    feature: str
    value: float | int | str
    contribution: float
    explanation: str


@dataclass(slots=True)
class AnalyzerResult:
    """Hold the output of one built-in analyzer.

    Attributes:
        name: Analyzer name shown in the diagnostic output.
        score: Analyzer score on its heuristic scale.
        reliability: Analyzer weight before the engine applies its weight floor.
        evidence: Individual feature observations supporting the score.
    """

    name: str
    score: float
    reliability: float
    evidence: list[Evidence] = field(default_factory=list)


@dataclass(slots=True)
class AnalysisResult:
    """Hold aggregate engine diagnostics with their supporting features.

    Attributes:
        score: Weighted native score in [0, 1].
        verdict: Categorical interpretation or insufficient-evidence result.
        confidence: Legacy field for uncalibrated diagnostic reliability.
        disagreement: Scaled dispersion of the analyzer scores in [0, 1].
        robustness_stability: Score stability across checked formatting variants.
            A skipped robustness check uses the baseline default of 1.0.
        word_count: Word-token count under the built-in tokenizer.
        analyzers: Individual analyzer results used for the aggregate.
        features: Computed feature values.
        warnings: Limitations and warnings for this analysis.
        confidence_semantics: Explanation of diagnostic reliability for readers.
    """

    score: float
    verdict: str
    confidence: float
    disagreement: float
    robustness_stability: float
    word_count: int
    analyzers: list[AnalyzerResult]
    features: dict[str, Any]
    warnings: list[str] = field(default_factory=list)
    confidence_semantics: str = (
        "Uncalibrated heuristic diagnostic reliability for the built-in baseline; "
        "not an authorship probability or validated confidence."
    )

    @property
    def diagnostic_reliability(self) -> float:
        """Return the diagnostic reliability stored in the legacy confidence field.

        Returns:
            The analysis reliability field recorded by the scoring engine.
        """
        return self.confidence

    def to_dict(self) -> dict[str, Any]:
        """Serialize the analysis and its diagnostic reliability.

        Returns:
            A copy of all result fields with ``diagnostic_reliability`` alongside
            the legacy ``confidence`` field.
        """
        data = asdict(self)
        data["diagnostic_reliability"] = self.confidence
        return data
