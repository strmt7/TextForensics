"""Tests for scripts/seed_evidence.py helpers (U7 evidence seeding)."""

import hashlib
import importlib.util
import json
import sys
from pathlib import Path

import pytest

SCRIPTS_DIR = Path(__file__).parent.parent / "scripts"


def _load_seed_module():
    spec = importlib.util.spec_from_file_location("seed_evidence", SCRIPTS_DIR / "seed_evidence.py")
    module = importlib.util.module_from_spec(spec)
    sys.modules["seed_evidence"] = module
    spec.loader.exec_module(module)
    return module


@pytest.fixture(scope="module")
def seed():
    return _load_seed_module()


def test_registry_rebuild_tolerates_typed_companions_and_preserves_existing_index(
    seed, monkeypatch, tmp_path
):
    source = seed.RUNS_DIR / "EV-20261115-reproducibility.json"
    run = tmp_path / source.name
    run.write_bytes(source.read_bytes())
    companion = tmp_path / "EV-companion.json"
    companion.write_text('{"schema":"textforensics.w0-baseline/v1"}')
    index = tmp_path / "registry.json"
    monkeypatch.setattr(seed, "RUNS_DIR", tmp_path)
    monkeypatch.setattr(seed, "REGISTRY_FILE", index)
    seed.rebuild_registry()
    before = index.read_bytes()
    (row,) = json.loads(before)["records"]
    assert row["evidence_record_id"] == run.stem
    assert row["run_artifact_sha256"] == hashlib.sha256(run.read_bytes()).hexdigest()
    seed.rebuild_registry()
    assert index.read_bytes() == before
    companion.write_bytes(run.read_bytes())
    with pytest.raises(ValueError, match="Duplicate or changed"):
        seed.rebuild_registry()
    assert index.read_bytes() == before
    companion.write_text('{"schema":"textforensics.run-artifact/v1"}')
    with pytest.raises(ValueError, match="run artifact schema"):
        seed.rebuild_registry()
    assert index.read_bytes() == before
    companion.unlink()
    run.unlink()
    with pytest.raises(ValueError, match="Missing registered"):
        seed.rebuild_registry()
    assert index.read_bytes() == before


def test_registry_rebuild_preserves_historical_catalog_id_for_exact_bytes(
    seed, monkeypatch, tmp_path
):
    source = seed.RUNS_DIR / "EV-20261116-reproduction-raid.json"
    run = tmp_path / source.name
    run.write_bytes(source.read_bytes())
    row = {
        "evidence_record_id": run.stem,
        "run_artifact": f"docs/evidence/runs/{run.name}",
        "run_artifact_sha256": hashlib.sha256(run.read_bytes()).hexdigest(),
    }
    assert json.loads(run.read_bytes())["evidence_record_id"] != row["evidence_record_id"]
    index = tmp_path / "registry.json"
    index.write_text(json.dumps({"schema": "textforensics.evidence-registry/v1", "records": [row]}))
    monkeypatch.setattr(seed, "RUNS_DIR", tmp_path)
    monkeypatch.setattr(seed, "REGISTRY_FILE", index)
    seed.rebuild_registry()
    before = index.read_bytes()
    assert json.loads(before)["records"] == [row]
    run.write_bytes(run.read_bytes() + b"\n")
    with pytest.raises(ValueError, match="Changed artifact behind catalog ID"):
        seed.rebuild_registry()
    assert index.read_bytes() == before


def test_parse_pytest_summary_all_pass(seed):
    out = "some output\n2336 passed in 5.00s\n"
    result = seed._parse_pytest_summary(out)
    assert result["tests_passed"] == 2336
    assert result["tests_failed"] == 0
    assert result["tests_skipped"] == 0
    assert result["duration_s"] == 5.00


def test_parse_pytest_summary_failures_first(seed):
    # Pytest lists failures before passes.
    out = "2 failed, 2335 passed in 128.18s\n"
    result = seed._parse_pytest_summary(out)
    assert result["tests_passed"] == 2335
    assert result["tests_failed"] == 2


def test_parse_pytest_summary_long_run_suffix(seed):
    # Runs over 60s get a "(H:MM:SS)" suffix after the duration.
    out = (
        "FAILED tests/test_diagnostics.py::TestDiagnosticsEngine::test_memory_check\n"
        "1 failed, 2336 passed in 128.46s (0:02:08)\n"
    )
    result = seed._parse_pytest_summary(out)
    assert result["tests_passed"] == 2336
    assert result["tests_failed"] == 1
    assert result["duration_s"] == 128.46
    assert result["failed_tests"] == [
        "tests/test_diagnostics.py::TestDiagnosticsEngine::test_memory_check"
    ]


def test_parse_pytest_summary_with_skips(seed):
    out = "2224 passed, 1 failed, 112 skipped in 103.02s (0:01:43)\n"
    result = seed._parse_pytest_summary(out)
    assert result["tests_passed"] == 2224
    assert result["tests_failed"] == 1
    assert result["tests_skipped"] == 112
