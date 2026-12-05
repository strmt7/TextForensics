"""Check the read-only mutation coordinate planner on synthetic source."""

from __future__ import annotations

import ast
import importlib
import json
import subprocess
from pathlib import Path

import pytest

MODULE = "textforensics.sample"
BEFORE = '''from __future__ import annotations

def sample(value: int | None) -> int | None:
    """Original description."""
    unused = 1
    return value
'''
AFTER = '''"""Module documentation."""
from __future__ import annotations

def sample(value: int | None) -> int | None:
    """Expanded description.

    Return the supplied value.
    """
    unused = 1
    return value
'''


@pytest.fixture
def planner(monkeypatch):
    scripts = Path(__file__).resolve().parents[1] / "scripts"
    monkeypatch.syspath_prepend(str(scripts))
    return importlib.import_module("plan_mutation_reanchors")


def _entries(planner):
    context = planner.mutation._ModuleContext(BEFORE, ast.parse(BEFORE))
    annotation_operator = "core/ReplaceBinaryOperator_BitOr_Add"
    runtime_operator = "core/NumberReplacer"
    annotation_span = context.mutation_spans(annotation_operator)[0]
    runtime_span = context.mutation_spans(runtime_operator)[0]
    _, node = context.enclosing_function(*runtime_span[0])
    return [
        {
            "id": "synthetic:annotation",
            "module": MODULE,
            "operator": annotation_operator,
            "occurrence": 0,
            "start_pos": list(annotation_span[0]),
            "end_pos": list(annotation_span[1]),
            "function": "sample",
            "kind": "arg",
            "annotation": "int | None",
            "reason": "Synthetic postponed annotation fixture",
        },
        {
            "id": "synthetic:runtime",
            "module": MODULE,
            "operator": runtime_operator,
            "occurrence": 0,
            "start_pos": list(runtime_span[0]),
            "end_pos": list(runtime_span[1]),
            "function": "sample",
            "kind": "unobservable-value",
            "source_text": "1",
            "source_fingerprint": context.fingerprint(node),
            "reason": "Synthetic unused local assignment fixture",
        },
    ]


def test_reanchor_plan_preserves_entries_and_occurrences(planner):
    entries = _entries(planner)
    original = json.loads(json.dumps(entries))
    changes = planner.plan_module_reanchors(BEFORE, AFTER, entries)
    assert entries == original
    assert [item["id"] for item in changes] == [entry["id"] for entry in entries]
    assert set(changes[0]["changes"]) == {"start_pos", "end_pos"}
    assert set(changes[1]["changes"]) == {"start_pos", "end_pos", "source_fingerprint"}
    current = planner.mutation._ModuleContext(AFTER, ast.parse(AFTER))
    for entry, proposal in zip(entries, changes, strict=True):
        updated = {**entry, **{key: value["after"] for key, value in proposal["changes"].items()}}
        assert updated["occurrence"] == entry["occurrence"]
        assert planner.mutation._validate_entry_in_context(updated, current) == (True, "ok")


def test_reanchor_plan_noop_and_executable_change(planner):
    entries = _entries(planner)
    assert planner.plan_module_reanchors(BEFORE, BEFORE, entries) == []
    with pytest.raises(ValueError, match="Executable source changed"):
        planner.plan_module_reanchors(BEFORE, AFTER.replace("return value", "return None"), entries)


def test_reanchor_plan_refuses_stale_prior_proof(planner):
    entries = _entries(planner)
    entries[0]["start_pos"] = [1, 0]
    with pytest.raises(ValueError, match="prior proof is invalid"):
        planner.plan_module_reanchors(BEFORE, AFTER, entries)
    del entries[0]["operator"]
    with pytest.raises(ValueError, match="missing field"):
        planner.plan_module_reanchors(BEFORE, AFTER, entries)


def test_checkout_plan_is_read_only(planner, tmp_path, monkeypatch, capsys):
    root = tmp_path / "fixture"
    root.mkdir()
    source = root / "src" / "textforensics" / "sample.py"
    source.parent.mkdir(parents=True)
    source.write_text(BEFORE, encoding="utf-8")
    entries = _entries(planner)
    baseline = root / "mutation-baseline.toml"
    baseline.write_text(
        "version = 1\n"
        + "\n".join(
            "[[equivalent]]\n"
            + "\n".join(f"{key} = {json.dumps(value)}" for key, value in entry.items())
            for entry in entries
        )
        + "\n",
        encoding="utf-8",
    )
    original = baseline.read_bytes()
    for args in (
        ("init", "-q", "-b", "main"),
        ("config", "user.name", "Mutation fixture"),
        ("config", "user.email", "fixture@example.invalid"),
        ("add", "."),
        ("-c", "commit.gpgsign=false", "commit", "-qm", "Synthetic source"),
    ):
        subprocess.run(["git", "-C", str(root), *args], check=True)
    source.write_text(AFTER, encoding="utf-8")
    report = planner.plan_checkout(root, "HEAD", [MODULE, MODULE])
    assert report["review_required"] is True
    revision = subprocess.check_output(
        ["git", "-C", str(root), "rev-parse", "HEAD"], text=True
    ).strip()
    assert report["base_revision"] == revision
    assert len(report["modules"]) == 1
    assert report["modules"][0]["entries_checked"] == 2
    assert len(report["modules"][0]["proposals"]) == 2
    assert baseline.read_bytes() == original
    assert source.read_text(encoding="utf-8") == AFTER
    with pytest.raises(ValueError, match="At least one module"):
        planner.plan_checkout(root, "HEAD", [])
    monkeypatch.setattr(planner, "__file__", str(root / "scripts" / "plan_mutation_reanchors.py"))
    assert planner.main(["--module", MODULE]) == 0
    assert json.loads(capsys.readouterr().out) == report
    assert planner.main(["--module", "../source"]) == 1
    failure = capsys.readouterr()
    assert not failure.out and "Invalid TextForensics module" in failure.err
    assert baseline.read_bytes() == original
