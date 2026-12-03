"""Synthetic checks for the CPU transfer study's input selection."""

import csv
import importlib
import json
from pathlib import Path

import pytest


@pytest.fixture
def transfer(monkeypatch):
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[1] / "scripts"))
    return importlib.import_module("reproduce_opai_mage_transfer")


def test_select_mage_rows_excludes_shared_text_across_labels_and_domains(
    transfer, monkeypatch, tmp_path
):
    monkeypatch.setattr(transfer, "DOMAINS", ("xsum", "squad"))
    monkeypatch.setattr(transfer, "PER_CLASS", 1)
    source = tmp_path / "test.csv"
    with source.open("w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.writer(handle)
        writer.writerow(("text", "label", "src"))
        writer.writerows(
            (
                ("Human story", 1, "xsum_human"),
                ("  human  STORY ", 1, "xsum_human"),
                ("Machine story", 0, "xsum_machine_specified_model"),
                ("Human answer", 1, "squad_human"),
                ("Machine answer", 0, "squad_machine_specified_model"),
                ("Ambiguous text", 1, "xsum_human"),
                ("ambiguous    text", 0, "squad_machine_specified_model"),
            )
        )
    paths, counts = transfer.select_mage_rows(source, tmp_path)
    assert counts == {"csv_records": 7, "duplicate_occurrences": 2, "ambiguous_unique_texts": 1}
    for domain, noun in (("xsum", "story"), ("squad", "answer")):
        rows = [json.loads(line) for line in paths[domain].read_text().splitlines()]
        assert [(row["label"], row["text"]) for row in rows] == [
            ("human", f"Human {noun}"),
            ("ai", f"Machine {noun}"),
        ]


def test_existing_mage_csv_must_match_the_pinned_digest(transfer, tmp_path):
    source = tmp_path / "test.csv"
    source.write_text("substituted input")
    with pytest.raises(ValueError, match="pinned test artifact"):
        transfer._test_file(source)
