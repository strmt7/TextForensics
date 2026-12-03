"""Measure score ranking for fixed targets in pinned LLMTrace validation."""

from __future__ import annotations

import argparse
import json
from collections import Counter, defaultdict
from dataclasses import dataclass
from pathlib import Path
from random import Random
from statistics import fmean, quantiles

from reproduce_llmtrace_spans import verify_splits
from reproduce_llmtrace_window_diagnostic import (
    CONTEXT_RADII,
    eligible_targets,
    english_validation_rows,
    score_target_contexts,
    validation_metadata,
)
from score_metrics import auroc

from textforensics.sentence_boundaries import LEGACY_SENTENCE_PROFILE, iter_sentence_spans
from textforensics.span_evaluation import Span, span_overlap_lengths

BOOTSTRAP_SEED = 20261203
BOOTSTRAP_RESAMPLES = 2000


@dataclass(frozen=True)
class RankedDocument:
    topic: str
    counts: Counter
    labels: list[int]
    scores: dict[int, list[float]]


def project_targets(
    text: str, sentences: list[Span], reference: list[Span]
) -> tuple[Counter, list[int], list[int]]:
    """Keep eligible targets with complete or zero annotated overlap."""
    targets = eligible_targets(text, sentences)
    counts = Counter(too_short=len(sentences) - len(targets))
    ranges = [sentences[index] for index, _ in targets]
    overlaps = span_overlap_lengths(reference, ranges)
    labels = []
    indices = []
    for (index, _), (start, end), overlap in zip(targets, ranges, overlaps, strict=True):
        if 0 < overlap < end - start:
            counts["partially_covered"] += 1
            continue
        positive = int(overlap > 0)
        counts["fully_covered" if positive else "no_overlap"] += 1
        labels.append(positive)
        indices.append(index)
    return counts, labels, indices


def paired_change(differences: list[float]) -> dict:
    estimate = fmean(differences) if differences else None
    interval = None
    if len(differences) > 1:
        rng = Random(BOOTSTRAP_SEED)
        n = len(differences)
        boot = [
            fmean(differences[rng.randrange(n)] for _ in range(n))
            for _ in range(BOOTSTRAP_RESAMPLES)
        ]
        percentiles = quantiles(boot, n=40, method="inclusive")
        interval = [round(percentiles[0], 6), round(percentiles[-1], 6)]
    return {"estimate": None if estimate is None else round(estimate, 6), "interval_95": interval}


def summarize_rankings(documents: list[RankedDocument], *, paired_interval: bool) -> dict:
    labels = [label for document in documents for label in document.labels]
    comparable = [
        document for document in documents if 0 in document.labels and 1 in document.labels
    ]
    baseline = {}
    radii = {}
    targets = Counter(
        dict.fromkeys(("too_short", "partially_covered", "fully_covered", "no_overlap"), 0)
    )
    for document in documents:
        targets.update(document.counts)
    for radius in CONTEXT_RADII:
        pooled = [score for document in documents for score in document.scores[radius]]
        by_topic = defaultdict(list)
        for document in comparable:
            by_topic[document.topic].append(auroc(document.labels, document.scores[radius]))
        means = {topic: fmean(document_aucs) for topic, document_aucs in by_topic.items()}
        if radius == 0:
            baseline = means
        summary = {
            "pooled_auroc": round(auroc(labels, pooled), 6)
            if 0 in labels and 1 in labels
            else None,
            "source_mean_within_document_auroc": round(fmean(means.values()), 6) if means else None,
        }
        if radius > 0 and paired_interval:
            summary["paired_change_from_no_context"] = paired_change(
                [means[topic] - baseline[topic] for topic in sorted(means)]
            )
        radii[str(radius)] = summary
    return {
        "documents": len(documents),
        "documents_with_both_classes": len(comparable),
        "topics_with_comparable_documents": len(baseline),
        "target_counts": dict(targets),
        "radii": radii,
    }


def measure_rankings(validation: Path, test: Path) -> dict:
    validation_topics, test_topics = verify_splits(validation, test)
    exclusions = Counter()
    documents = []
    genres = defaultdict(list)
    for row, reference in english_validation_rows(validation, exclusions):
        if row["label"] != "mixed":
            exclusions["outside_mixed_class"] += 1
            continue
        text = row["text"]
        sentences = list(iter_sentence_spans(text, sentence_profile=LEGACY_SENTENCE_PROFILE))
        counts, labels, indices = project_targets(text, sentences, reference)
        scores = dict(score_target_contexts(text, sentences, indices))
        document = RankedDocument(row["topic_id"], counts, labels, scores)
        documents.append(document)
        genres[row.get("data_type") or "unknown"].append(document)
    return {
        "schema": "textforensics.llmtrace-target-ranking/v1",
        **validation_metadata(validation_topics, test_topics),
        "scored_reference_class": "mixed",
        "target_labels": {"0": "no_annotated_overlap", "1": "fully_covered_by_annotations"},
        "excluded_validation_rows": dict(exclusions),
        "paired_interval": {
            "unit": "topic",
            "resamples": BOOTSTRAP_RESAMPLES,
            "seed": BOOTSTRAP_SEED,
        },
        "mixed": summarize_rankings(documents, paired_interval=True),
        "by_genre": {
            genre: summarize_rankings(members, paired_interval=False)
            for genre, members in genres.items()
        },
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("validation", type=Path, help="Pinned valid.jsonl")
    parser.add_argument("test", type=Path, help="Pinned test.jsonl, checked for split overlap")
    args = parser.parse_args()
    print(json.dumps(measure_rankings(args.validation, args.test), indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
