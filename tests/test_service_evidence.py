"""Verify an operator's local evidence through services and archived case replay."""

import asyncio
import json
import sys
from dataclasses import replace
from datetime import UTC, datetime

import pytest

from tests.test_evidence_assessment import CONDITIONS, TEXT, _fpr
from tests.test_evidence_assessment import evidence as evidence
from textforensics.casefile import replay_case_file
from textforensics.evidence import (
    EvidenceArtifactError,
    EvidenceError,
    EvidenceRegistry,
    split_proof_digest,
)
from textforensics.evidence_context import load_evidence_context, service_evidence_options


@pytest.fixture
def configured(tmp_path, evidence):
    registry, proof = evidence
    record = replace(registry.records[0], evaluated_at_utc=datetime.now(UTC).isoformat())
    second = replace(record, evidence_id=record.evidence_id + "-second")
    registry = EvidenceRegistry([record, second])
    registry.save(tmp_path / "registry.json")
    config = tmp_path / "config" / "evidence.toml"
    config.parent.mkdir()
    config.write_text(
        'version = 1\nregistry = "../registry.json"\nartifact_root = ".."\n'
        "max_age_days = 7\nfpr_ceiling = 0.04\n"
        f'[splits."{record.evidence_id}"]\nfit = "../fit.jsonl"\nevaluation = "../data/raid.jsonl"\n',
        encoding="utf-8",
    )
    return config, registry, {record.evidence_id: proof}


def assert_assessment(bundle, configured):
    path, registry, proofs = configured
    assessment = bundle["evidence_registry"]["assessment"]
    assert assessment["requires_artifact_verification"]
    assert assessment["split_proof_sha256"] == split_proof_digest(proofs)
    assert (assessment["max_age_days"], assessment["fpr_ceiling"]) == (7, 0.04)
    assert str(path.parent.parent) not in json.dumps(bundle)
    dimension, observed = _fpr(bundle)
    assert dimension["state"] == "unknown"
    assert {
        row["evidence_id"]: row["record_eligible"] for row in observed["registered_thresholds"]
    } == {r.evidence_id: r.evidence_id in proofs for r in registry.records}


@pytest.mark.parametrize("command", [("report",), ("case", "export")])
def test_analysis_rejects_output_to_configured_evidence(
    configured, monkeypatch, tmp_path, capsys, command
):
    from textforensics.cli import main

    config, _, _ = configured
    registry = tmp_path / "registry.json"
    fit, evaluation = tmp_path / "fit.jsonl", tmp_path / "data" / "raid.jsonl"
    run = tmp_path / "runs" / "1.json"
    conditions = tmp_path / "conditions.json"
    conditions.write_text(json.dumps(CONDITIONS), encoding="utf-8")
    inputs = (config, registry, fit, evaluation, run, conditions)
    original = {path: path.read_bytes() for path in inputs}
    base = ["textforensics", *command, "--text", TEXT, "--declared-conditions", str(conditions)]
    direct = [
        "--evidence-registry",
        str(registry),
        "--evidence-root",
        str(tmp_path),
        "--evidence-split",
        str(fit),
        str(evaluation),
    ]
    for options, destinations in (
        (["--evidence-config", str(config)], inputs),
        (direct, (registry, fit, evaluation, run, conditions)),
    ):
        for destination in destinations:
            alias = config.parent / ".." / destination.relative_to(tmp_path)
            monkeypatch.setattr(sys, "argv", [*base, *options, "-o", str(alias)])
            assert main() == 3
            captured = capsys.readouterr()
            assert "output path distinct from the input file" in captured.err
            assert not captured.out
            assert {path: path.read_bytes() for path in inputs} == original


def test_analysis_commands_protect_validation_inputs(monkeypatch, tmp_path, capsys):
    from tests.test_validation_trustmap import make_record_dict, registry_of
    from textforensics.cli import main

    record = make_record_dict()
    registry = tmp_path / "validation.json"
    registry_of(record).save(registry)
    probes = tmp_path / "probes.json"
    probes.write_text(
        json.dumps(
            {
                "detector_id": record["detector_id"],
                "detector_version": record["detector_version"],
                "corpus_fingerprint": "a" * 64,
                "consecutive_clean_full_runs": 2,
                "clean_full_run_ids": ["full-1", "full-2"],
                "last_run_at_utc": "2026-01-02T00:00:00Z",
            }
        ),
        encoding="utf-8",
    )
    config = tmp_path / "evidence.toml"
    config.write_text(
        'version = 2\nvalidation_registry = "validation.json"\nlongitudinal = "probes.json"\n',
        encoding="utf-8",
    )
    original = {path: path.read_bytes() for path in (config, registry, probes)}
    cases = (
        (["report", "--evidence-config", str(config)], registry),
        (["report", "--evidence-config", str(config)], probes),
        (["report", "--validation-registry", str(registry)], registry),
        (["case", "export", "--evidence-config", str(config)], registry),
        (["case", "export", "--evidence-config", str(config)], probes),
        (["case", "export", "--validation-registry", str(registry)], registry),
        (["mixed-origin", "--registry", str(registry), "--no-adversarial"], registry),
    )
    for options, destination in cases:
        monkeypatch.setattr(
            sys, "argv", ["textforensics", *options, "--text", TEXT, "-o", str(destination)]
        )
        assert main() == 3
        captured = capsys.readouterr()
        assert "output path distinct from the input file" in captured.err
        assert not captured.out
        assert {path: path.read_bytes() for path in original} == original


def test_http_and_cli_replay_use_the_same_config(configured, monkeypatch, tmp_path, capsys):
    pytest.importorskip("fastapi")
    from fastapi.testclient import TestClient

    from textforensics.api import create_app
    from textforensics.cli import main
    from textforensics.config import Settings

    config, registry, proofs = configured
    payload = {"text": TEXT, "declared_conditions": CONDITIONS}
    with TestClient(
        create_app(Settings(evidence_config=str(config))), raise_server_exceptions=False
    ) as api:
        response = api.post("/v1/report", json=payload)
        assert response.status_code == 200
        assert_assessment(response.json(), configured)
        case = api.post("/v1/case", json=payload).json()
        assert_assessment(case["forensic_bundle"], configured)
        assert (
            replay_case_file(case, registry=registry, disjointness=proofs, evidence_root=tmp_path)[
                "scope"
            ]["trust_map_states"]
            == "rederived"
        )
        case_path = tmp_path / "case.json"
        case_path.write_text(json.dumps(case), encoding="utf-8")
        monkeypatch.setattr(
            sys,
            "argv",
            ["textforensics", "case", "verify", str(case_path), "--evidence-config", str(config)],
        )
        assert main() == 0
        outcome = json.loads(capsys.readouterr().out)
        assert outcome["replay"]["scope"]["trust_map_states"] == "rederived"
        (tmp_path / "runs" / "1.json").write_text("different measurements", encoding="utf-8")
        assert api.post("/v1/report", json=payload).status_code == 500
        assert main() == 1
        assert json.loads(capsys.readouterr().out)["replay"]["replay_outcome"] == "failed"
        with pytest.raises(EvidenceArtifactError):
            create_app(Settings(evidence_config=str(config)))


def test_invalid_registry_scope_is_rejected_by_service_and_cli(
    configured, monkeypatch, tmp_path, capsys
):
    from textforensics.cli import main
    from textforensics.constants import EXIT_ERROR

    config, registry, _ = configured
    data = registry.to_dict()
    data.pop("registry_id")
    data["records"][0]["slices"][0]["conditions"]["languages"] = "*en"
    (tmp_path / "registry.json").write_text(json.dumps(data), encoding="utf-8")
    with pytest.raises(EvidenceError, match="languages must be an array"):
        service_evidence_options(config)
    result = tmp_path / "report.json"
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "textforensics",
            "report",
            "--text",
            TEXT,
            "--evidence-config",
            str(config),
            "--output",
            str(result),
        ],
    )
    assert main() == EXIT_ERROR
    assert "languages must be an array" in capsys.readouterr().err
    assert not result.exists()


def test_browser_and_mcp_use_operator_context(configured, monkeypatch, tmp_path):
    pytest.importorskip("fastapi")
    pytest.importorskip("mcp")
    from fastapi.testclient import TestClient

    from textforensics.mcp_server import _server
    from textforensics.web_ui.main import create_web_app

    config, _, _ = configured
    monkeypatch.setenv("TEXTFORENSICS_EVIDENCE_CONFIG", str(config))
    payload = {"text": TEXT, "declared_conditions": CONDITIONS}
    with TestClient(create_web_app()) as browser:
        assert_assessment(browser.post("/api/report", json=payload).json(), configured)
        assert_assessment(browser.post("/api/analyze", json=payload).json()["data"], configured)
        with browser.websocket_connect("/ws/analyze") as ws:
            ws.send_json({"type": "analyze", **payload})
            assert ws.receive_json()["type"] == "started"
            frame = ws.receive_json()
            while frame["type"] == "detector_result":
                frame = ws.receive_json()
            assert frame["type"] == "complete"
            assert_assessment(frame["data"], configured)
        server = _server()
        for tool in ("build_forensic_report", "build_case_file"):
            result = asyncio.run(server.call_tool(tool, payload))
            data = json.loads(result.content[0].text)
            assert_assessment(data.get("forensic_bundle", data), configured)
        (tmp_path / "runs" / "1.json").unlink()
        for route in ("/api/report", "/api/analyze"):
            assert browser.post(route, json=payload).status_code == 500


def test_cli_config_policy_override_and_sealed_replay(configured, monkeypatch, tmp_path, capsys):
    from textforensics.cli import main

    config, _, _ = configured
    case = tmp_path / "report.json"
    base = ["textforensics", "case", "export", "--text", TEXT, "--evidence-config", str(config)]
    monkeypatch.setattr(
        sys, "argv", [*base, "--evidence-fpr-ceiling", "0.02", "--seal", "-o", str(case)]
    )
    assert main() == 0
    assessment = json.loads(case.read_bytes())["forensic_bundle"]["evidence_registry"]["assessment"]
    assert assessment["fpr_ceiling"] == 0.02 and assessment["max_age_days"] == 7
    capsys.readouterr()
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "textforensics",
            "case",
            "verify",
            str(case.with_suffix(".sealed.zip")),
            "--evidence-config",
            str(config),
        ],
    )
    assert main() == 0
    assert json.loads(capsys.readouterr().out)["replay"]["scope"]["trust_map_states"] == "rederived"
    monkeypatch.setattr(sys, "argv", [*base, "--evidence-root", str(tmp_path), "-o", str(case)])
    assert main() == 3
    assert "Choose --evidence-config" in capsys.readouterr().err


def test_context_validates_schema_paths_policy_and_record_ids(configured):
    config, registry, _ = configured
    original = config.read_text(encoding="utf-8")
    assert service_evidence_options(None) == {}
    for before, after in (
        ("version = 1", "version = true"),
        ("version = 1", "version = 2"),
        ("version = 1", "version = 1\nunknown = 3"),
        ("max_age_days = 7", "max_age_days = 0"),
        ("fpr_ceiling = 0.04", "fpr_ceiling = nan"),
        ('artifact_root = ".."', 'artifact_root = "absent"'),
        ('registry = "../registry.json"', 'registry = ""'),
        (registry.records[0].evidence_id, "missing-record"),
        ('fit = "../fit.jsonl"', 'fit = "absent.jsonl"'),
        ('fit = "../fit.jsonl"', 'fitting = "../fit.jsonl"'),
    ):
        config.write_text(original.replace(before, after), encoding="utf-8")
        with pytest.raises(ValueError):
            load_evidence_context(config)


def test_shared_inputs_are_read_once_per_check_and_rechecked_later(configured, monkeypatch):
    from unittest.mock import Mock

    import textforensics.evidence as records
    import textforensics.evidence_context as contexts

    config, registry, _ = configured
    with config.open("a", encoding="utf-8") as handle:
        handle.write(
            f'[splits."{registry.records[1].evidence_id}"]\n'
            'fit = "../fit.jsonl"\nevaluation = "../data/raid.jsonl"\n'
        )
    split = Mock(wraps=contexts.prove_disjointness)
    monkeypatch.setattr(contexts, "prove_disjointness", split)
    context = load_evidence_context(config)
    assert split.call_count == 1
    assert set(context.splits) == {r.evidence_id for r in registry.records}
    digest = Mock(wraps=records.sha256_file)
    monkeypatch.setattr(records, "sha256_file", digest)
    for call_count in (2, 4):
        assert records.require_verified_artifacts(context.registry, context.artifact_root).verified
        assert digest.call_count == call_count
    digest.side_effect = OSError("read interrupted")
    verification = context.registry.verify_artifacts(context.artifact_root)
    assert not verification.verified
    assert all(
        r["checks"]["run_artifact"]["reason"] == "unreadable" for r in verification.records.values()
    )


@pytest.mark.parametrize(
    ("regime", "record_regime", "schema_version"),
    [("human_only", "raw", "v1"), ("human_then_machine_edited", "human-then-LLM-edited", "v2")],
)
def test_v3_service_context_matches_http_browser_mcp_and_cli(
    tmp_path, monkeypatch, capsys, regime, record_regime, schema_version
):
    pytest.importorskip("fastapi")
    pytest.importorskip("mcp")
    from fastapi.testclient import TestClient

    from tests.test_validation_trustmap import compute_signature, make_record_dict, registry_of
    from textforensics.api import create_app
    from textforensics.cli import main
    from textforensics.config import Settings
    from textforensics.mcp_server import _server
    from textforensics.web_ui.main import create_web_app

    record = make_record_dict(
        domain=("general",),
        editing_regime=record_regime,
        fpr_value=0,
        fpr_ci=(0, 0),
        due="2099-12-31",
    )
    if schema_version == "v2":
        record["schema"] = "textforensics.evidence-record/v2"
        measure = record["metrics"][0]
        measure.update(
            auroc=None,
            tpr_at_fpr_0_01=None,
            tpr_at_fpr_0_05=None,
            tpr_native={
                "value": 0.1,
                "n": measure["n_ai"],
                "ci_lower": 0.05,
                "ci_upper": 0.2,
                "method": "synthetic native observations",
            },
        )
    record["run"]["run_date"] = "2026-01-01"
    record["signature"] = compute_signature(record)
    registry = registry_of(record)
    registry_path = tmp_path / "validation.json"
    registry.save(registry_path)
    probes_path = tmp_path / "probes.json"
    detector_id = record["detector_id"]
    probes_path.write_text(
        json.dumps(
            {
                "detector_id": detector_id,
                "detector_version": record["detector_version"],
                "corpus_fingerprint": "a" * 64,
                "consecutive_clean_full_runs": 2,
                "clean_full_run_ids": ["full-1", "full-2"],
                "last_run_at_utc": "2026-01-02T00:00:00Z",
            }
        )
    )
    config = tmp_path / "settings" / "evidence.toml"
    config.parent.mkdir()
    contents = f'version = 2\nvalidation_registry = "../validation.json"\ndetector_id = "{detector_id}"\nlongitudinal = "../probes.json"\nfpr_ceiling = 0.01\n'
    config.write_text(contents)
    monkeypatch.setenv("TEXTFORENSICS_EVIDENCE_CONFIG", str(config))
    payload = {"text": TEXT, "declared_conditions": {**CONDITIONS, "editing_regime": regime}}

    def check(bundle):
        assert (
            bundle["input_conditions"]["schema"]
            == f"textforensics.input-conditions/{schema_version}"
        )
        assert bundle["input_conditions"]["editing_regime"] == regime
        trust = bundle["trust_map"]
        assert trust["schema"] == "textforensics.trust-map/v3"
        assert trust["evidence_registry"]["registry_id"] == registry.registry_id
        assert trust["evidence_registry"]["derivation"]["fpr_ceiling"] == 0.01
        assert (
            trust["evidence_registry"]["derivation"]["schema"]
            == "textforensics.validation-derivation/v3"
        )
        assert trust["evidence_registry"]["derivation"]["longitudinal_sha256"]
        assert (
            next(
                row
                for row in trust["dimensions"]
                if row["dimension"] == "human_false_positive_evidence"
            )["state"]
            == "partial"
        )
        assert (
            next(
                row
                for row in trust["dimensions"]
                if row["dimension"] == "temporal_version_stability"
            )["state"]
            == "supported"
        )
        assert TEXT not in json.dumps(bundle)

    cases = []
    with TestClient(create_app(Settings(evidence_config=str(config)))) as api:
        check(api.post("/v1/report", json=payload).json())
        case = api.post("/v1/case", json=payload).json()
        cases.append(case)
    with TestClient(create_web_app()) as browser:
        check(browser.post("/api/report", json=payload).json())
        check(browser.post("/api/analyze", json=payload).json()["data"])
        with browser.websocket_connect("/ws/analyze") as ws:
            ws.send_json({"type": "analyze", **payload})
            assert ws.receive_json()["type"] == "started"
            frame = ws.receive_json()
            while frame["type"] == "detector_result":
                frame = ws.receive_json()
            assert frame["type"] == "complete"
            check(frame["data"])
    server = _server()
    result = asyncio.run(server.call_tool("build_forensic_report", payload))
    check(json.loads(result.content[0].text))
    result = asyncio.run(server.call_tool("build_case_file", payload))
    cases.append(json.loads(result.content[0].text))
    for i, case in enumerate(cases):
        check(case["forensic_bundle"])
        assert case["validation_refs"][0]["registry_id"] == registry.registry_id
        assert case["validation_refs"][0]["records"][0]["regime"]["editing_regime"] == record_regime
        path = tmp_path / f"case-{i}.json"
        path.write_text(json.dumps(case))
        args = [
            "textforensics",
            "case",
            "verify",
            str(path),
            "--evidence-config",
            str(config),
            "--text",
            TEXT,
            "--replay-local",
        ]
        monkeypatch.setattr(sys, "argv", args)
        assert main() == 0
        replay = json.loads(capsys.readouterr().out)["replay"]
        assert replay["scope"]["trust_map_states"] == "rederived"
        assert replay["scope"]["compared_observations"] == 1
    for changed in (
        contents.replace("0.01", "nan"),
        contents.replace("0.01", "true"),
        contents.replace(detector_id, "unknown-detection"),
        contents + "max_age_days = 7\n",
    ):
        config.write_text(changed)
        with pytest.raises(ValueError):
            load_evidence_context(config)
