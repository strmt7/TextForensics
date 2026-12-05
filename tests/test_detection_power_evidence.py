"""Check committed aggregate identities and attempted-denominator arithmetic.

These contracts need neither original texts nor optional ML dependencies.
They do not establish detector accuracy, source independence or qualification.
"""

import hashlib
import json
import math
from pathlib import Path

import pytest

EVIDENCE = Path(__file__).resolve().parents[1] / "benchmarks" / "detection-power"
RESULTS = ("document", "transfer", "segment", "precision")
DECISIONS = ("ai_like", "human_like", "abstain", "failed")


def read(name):
    """Read the repository's aggregate JSON, without model or corpus access."""
    return json.loads((EVIDENCE / f"{name}.json").read_text(encoding="utf-8"))


def digest(name):
    """Return the SHA-256 of the exact committed aggregate bytes."""
    return hashlib.sha256((EVIDENCE / f"{name}.json").read_bytes()).hexdigest()


def records(value):
    """Yield every complete attempted-count record, including nested slice reports."""
    if isinstance(value, dict):
        if set(DECISIONS) | {"attempted", "ai_like_rate", "decision_coverage"} <= value.keys():
            yield value
        for child in value.values():
            yield from records(child)
    elif isinstance(value, list):
        for child in value:
            yield from records(child)


@pytest.mark.parametrize("study", RESULTS)
def test_result_status_and_attempted_denominators(study):
    result = read(f"{study}-result")
    assert result["status"] == (
        "development_diagnostic_only" if study == "precision" else "exploratory_not_qualified"
    )
    assert len(result["source_revision"]) == 40
    count_records = list(records(result))
    if study != "precision":
        assert count_records
    for row in count_records:
        assert all(type(row[key]) is int and row[key] >= 0 for key in ("attempted", *DECISIONS))
        assert row["attempted"] == sum(row[key] for key in DECISIONS)
        n = row["attempted"]
        if n:
            assert math.isclose(row["ai_like_rate"], row["ai_like"] / n)
            assert math.isclose(row["decision_coverage"], (row["ai_like"] + row["human_like"]) / n)
        else:
            assert row["ai_like_rate"] is None
            assert row["decision_coverage"] is None


def test_executed_studies_bind_to_frozen_inputs():
    document, transfer, segment, precision = (read(f"{study}-result") for study in RESULTS)
    assert document["cohorts_sha256"] == digest("cohorts")
    assert document["protocol_sha256"] == digest("protocol")
    assert document["encoder"] == read("encoder")
    assert transfer["transfer_cohort_sha256"] == digest("transfer-cohort")
    assert segment["cohort_sha256"] == digest("segment-cohort")
    assert precision["precision_protocol_sha256"] == digest("precision-protocol")
    assert precision["selection_sha256"] == read("precision-cohort")["selected_source_ids_sha256"]
    assert (
        precision["frozen_probe_sha256"]
        == transfer["frozen_probe_sha256"]
        == document["frozen_probe_sha256"]
    )
    assert transfer["fit_and_fusion_replayed"] is True
    assert segment["frozen_probe_sha256"] != document["frozen_probe_sha256"]
    for kind in ("", "transfer-", "segment-"):
        cohort = read(f"{kind}cohort" if kind else "cohorts")
        assert cohort["protocol_sha256"] == digest(f"{kind}protocol")


def test_transfer_counts_include_every_endpoint_even_when_gated():
    transfer = read("transfer-result")
    total = transfer["attempted_endpoints"]
    assert total == 15360
    for candidate in [
        transfer["builtin_native"],
        transfer["fusion_global_ood_gated"],
        *transfer["candidates"].values(),
    ]:
        overall = candidate["overall"]["counts"]
        for label in ("human", "ai"):
            assert overall[label]["attempted"] == total // 2
            slices = candidate["slices"]["domain"].values()
            for key in ("attempted", *DECISIONS):
                assert sum(item["counts"][label][key] for item in slices) == overall[label][key]


def test_span_precision_and_recall_use_aligned_character_denominators():
    for result in read("segment-result")["localization"].values():
        totals = result["span_totals"]
        precision = (
            totals["overlapping_characters"] / totals["predicted_characters"]
            if totals["predicted_characters"]
            else None
        )
        recall = totals["overlapping_characters"] / totals["reference_characters"]
        assert result["character_precision"] == precision
        assert result["character_recall"] == recall
        assert (
            result["span_aligned_documents"] + sum(result["span_unavailable_reasons"].values())
            == result["attempted_documents"]
        )
