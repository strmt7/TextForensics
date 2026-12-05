"""Frozen cross-corpus selection contracts for the CPU research study."""

from __future__ import annotations

import csv
from pathlib import Path

import pytest


@pytest.fixture
def transfer(monkeypatch):
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[1] / "scripts"))
    import research_detection_transfer

    return research_detection_transfer


def test_mage_origin_uses_native_metadata_without_inventing_groups(transfer):
    assert transfer.mage_origin("news_human", "human") == ("news", "human")
    assert transfer.mage_origin("news_machine_model-v2", "ai") == ("news", "model-v2")
    with pytest.raises(ValueError, match="origin"):
        transfer.mage_origin("news_human", "ai")


def test_mage_transfer_selection_excludes_prior_duplicate_and_ambiguous_rows(transfer, tmp_path):
    path = tmp_path / "fixture.csv"
    raw = [
        ("Previously measured", 1, "cmv_human"),
        ("Previously MEASURED", 1, "cmv_human"),
        ("Ambiguous text", 1, "cmv_human"),
        ("ambiguous   text", 0, "cmv_machine_model"),
        ("An original human paragraph", 1, "cmv_human"),
        ("A distinct human paragraph", 1, "cmv_human"),
        ("An original machine paragraph", 0, "cmv_machine_model"),
        ("A distinct machine paragraph", 0, "cmv_machine_model"),
    ]
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.writer(handle)
        writer.writerow(("text", "label", "src"))
        writer.writerows(raw)
    spec = {"domains": ["cmv"], "per_class_per_domain": 2, "selection_seed": "fixture:"}
    excluded = {transfer.normalized_key("previously measured")}
    rows, counts = transfer.select_rows(path, excluded, spec)
    assert [row["label"] for row in rows] == ["human", "human", "ai", "ai"]
    assert all("source_document_id" not in row for row in rows)
    assert len({transfer.normalized_key(row["text"]) for row in rows}) == 4
    assert not excluded.intersection(transfer.normalized_key(row["text"]) for row in rows)
    assert counts["duplicate_occurrences"] == 2
    assert counts["ambiguous_normalized_texts"] == 1
    assert transfer.select_rows(path, excluded, spec) == (rows, counts)
    with pytest.raises(ValueError, match="Insufficient"):
        transfer.select_rows(path, excluded, {**spec, "per_class_per_domain": 3})
