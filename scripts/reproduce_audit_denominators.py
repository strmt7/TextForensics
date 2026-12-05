"""Reproduce a synthetic measurement-contract comparison, not model accuracy."""

from __future__ import annotations

import argparse
import json
import platform
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any, TypedDict

import textforensics
from textforensics.benchmark import benchmark_native_jsonl
from textforensics.detectors import DETECTOR_SCHEMA_V2, DetectorPrediction
from textforensics.native_assessment import assess_native_operating_point_from_plan
from textforensics.native_study import prepare_native_study_plan

PAIR_COUNT = 500
SCORED_PAIRS = 25


class FixtureRow(TypedDict):
    """One synthetic source endpoint and its available native score."""

    source_document_id: str
    label: str
    text: str
    score: float | None


def clean_revision(root: Path) -> str:
    """Read the exact revision of a clean local checkout.

    Args:
        root: Path to the Git checkout.

    Returns:
        Its full current commit identifier.

    Raises:
        ValueError: The checkout has uncommitted changes.
        subprocess.CalledProcessError: Git cannot read the checkout.
    """
    if subprocess.check_output(["git", "-C", str(root), "status", "--porcelain"], text=True):
        raise ValueError(f"Checkout must be clean: {root}")
    return subprocess.check_output(["git", "-C", str(root), "rev-parse", "HEAD"], text=True).strip()


class SyntheticDetector:
    """Replay declared fixture outcomes instead of classifying text."""

    detector_id = "fixture/denominator-comparison"
    detector_version = "1"
    detector_family = "synthetic-fixture"
    execution = "local"

    def __init__(self, responses: dict[str, tuple[str, float | None]]) -> None:
        """Initialize a fixture with fixed observations.

        Args:
            responses: Mapping of synthetic text to verdict and available score.
        """
        self.responses = responses.copy()

    def detect(self, text: str) -> DetectorPrediction:
        """Return the fixture outcome for one synthetic endpoint.

        Args:
            text: Exact synthetic text key.

        Returns:
            The declared categorical observation and available raw score.

        Raises:
            RuntimeError: The fixture specifies a failed observation.
            KeyError: The input is not a fixture endpoint.
        """
        verdict, score = self.responses[text]
        if verdict == "failed":
            raise RuntimeError("Synthetic missing observation")
        return DetectorPrediction(
            schema=DETECTOR_SCHEMA_V2,
            detector_id=self.detector_id,
            detector_version=self.detector_version,
            detector_family=self.detector_family,
            execution=self.execution,
            score=score,
            score_semantics="synthetic_fixture_score",
            verdict=verdict,
            threshold=0.5 if score is not None else None,
            native_score_direction="higher_means_ai",
            score_range=[0.0, 1.0],
        )


def fixture_rows() -> list[FixtureRow]:
    """Create the common synthetic input roster.

    Returns:
        500 unique human/AI source pairs, with scores for 25 pairs.
    """
    return [
        {
            "source_document_id": str(pair),
            "label": label,
            "text": f"Synthetic endpoint {pair} {label}.",
            "score": (0.1 if label == "human" else 0.9) if pair < SCORED_PAIRS else None,
        }
        for pair in range(PAIR_COUNT)
        for label in ("human", "ai")
    ]


def native_assessments(root: Path, rows: list[FixtureRow]) -> dict[str, Any]:
    """Measure complete abstentions and failed observations separately.

    Args:
        root: Scratch directory for the paired synthetic files.
        rows: Common synthetic endpoint roster.

    Returns:
        Native counts, coverage, assessment outcomes and check denominators
        for both missing-score interpretations.
    """
    development = root / "development.jsonl"
    evaluation = root / "evaluation.jsonl"
    development.write_text(
        '{"text":"Independent synthetic development record."}\n', encoding="utf-8"
    )
    evaluation.write_text(
        "".join(json.dumps({k: v for k, v in row.items() if k != "score"}) + "\n" for row in rows),
        encoding="utf-8",
    )
    result = {}
    for missing_outcome in ("abstain", "failed"):
        responses = {
            row["text"]: (
                ("human_like" if row["label"] == "human" else "ai_like")
                if row["score"] is not None
                else missing_outcome,
                row["score"],
            )
            for row in rows
        }
        detector = SyntheticDetector(responses)
        plan = prepare_native_study_plan(
            evaluation,
            development_path=development,
            detector=detector,
            pair_by="source_document_id",
            human_fpr_ceiling=0.01,
            minimum_ai_recall=0.8,
            minimum_decision_coverage=0.8,
        )
        benchmark = benchmark_native_jsonl(
            evaluation, development_path=development, detector=detector, study_plan=plan
        )
        assessment = assess_native_operating_point_from_plan(
            benchmark, (development, evaluation), plan
        )
        result[missing_outcome] = {
            "counts": benchmark["benchmark"]["counts"],
            "decision_coverage": {
                label: benchmark["benchmark"]["rates"][label]["decision_coverage"]
                for label in ("human", "ai")
            },
            "assessment_outcome": assessment["outcome"],
            "checks": {
                name: {k: check[k] for k in ("numerator", "denominator", "value", "passed")}
                for name, check in assessment["checks"].items()
            },
        }
    return result


def comparison(root: Path, competitor: Path, rows: list[FixtureRow]) -> dict[str, Any]:
    """Invoke the pinned comparator's offline score evaluation API.

    Args:
        root: Scratch directory for the comparator score store.
        competitor: Local AITextJury source checkout.
        rows: The same synthetic endpoint roster.

    Returns:
        The comparator's full sample count and candidate score-ranking row.
    """
    # Import the supplied source only for this standalone research run.
    sys.path.insert(0, str(competitor / "apps" / "api"))
    try:
        from aitextjury.evidence import ScoreStore, evaluate
    finally:
        sys.path.pop(0)

    store = ScoreStore(root / "scores")
    roster = [
        {
            "key": row["text"],
            "raw": 0.5,
            "label": int(row["label"] == "ai"),
            "language": "en",
        }
        for row in rows
    ]
    available = [
        {**item, "raw": row["score"]}
        for item, row in zip(roster, rows, strict=True)
        if row["score"] is not None
    ]
    store.put("fixture", "roster", roster)
    store.put("fixture", "candidate", available)
    evaluated = evaluate(store, "fixture", {})
    return {
        "all_samples": evaluated["n_samples"],
        "scored_candidate": next(
            row
            for row in evaluated["rows"]
            if row["detector_id"] == "candidate" and row["language"] == "all"
        ),
    }


def main() -> None:
    """Print a reproducible synthetic comparison, without model inference."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("competitor", type=Path, help="Clean pinned AITextJury source checkout")
    parser.add_argument("--comparator-revision", required=True, help="Expected exact commit")
    args = parser.parse_args()
    competitor = args.competitor.resolve()
    project = Path(__file__).resolve().parents[1]
    if not Path(textforensics.__file__).resolve().is_relative_to(project / "src"):
        parser.error("Use TextForensics from this source checkout")
    try:
        project_revision = clean_revision(project)
        comparator_revision = clean_revision(competitor)
    except (ValueError, subprocess.CalledProcessError) as exc:
        parser.error(str(exc))
    if comparator_revision != args.comparator_revision:
        parser.error(f"AITextJury must be at {args.comparator_revision}")
    rows = fixture_rows()
    with TemporaryDirectory() as directory:
        root = Path(directory)
        score_report = comparison(root, competitor, rows)
        native_reports = native_assessments(root, rows)
    import numpy

    print(
        json.dumps(
            {
                "kind": "synthetic_measurement_contract_only",
                "comparator_revision": comparator_revision,
                "textforensics_revision": project_revision,
                "python_version": platform.python_version(),
                "numpy_version": numpy.__version__,
                "pairs": PAIR_COUNT,
                "scored_pairs": SCORED_PAIRS,
                "aitextjury": score_report,
                "textforensics": native_reports,
            },
            indent=2,
            sort_keys=True,
            allow_nan=False,
        )
    )


if __name__ == "__main__":
    main()
