"""Development-only precision comparison source selection."""

from pathlib import Path

import pytest


def test_precision_selection_preserves_pairs_and_is_order_independent(monkeypatch):
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[1] / "scripts"))
    from compare_detection_encoder_precision import select_development_rows

    rows = [
        {
            "source_document_id": f"source-{index}",
            "domain": "news",
            "label": label,
            "source_id": f"{index}:{label}",
        }
        for index in range(4)
        for label in ("human", "ai")
    ]
    specification = {"selection_seed": "fixture:", "paired_sources_per_domain": 2}
    first = select_development_rows(rows, specification, ["news"])
    assert first == select_development_rows(list(reversed(rows)), specification, ["news"])
    assert len(first) == 4
    assert len({row["source_document_id"] for row in first}) == 2
    with pytest.raises(ValueError, match="Insufficient"):
        select_development_rows(rows, {**specification, "paired_sources_per_domain": 5}, ["news"])
