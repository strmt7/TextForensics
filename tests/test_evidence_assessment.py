"""Archived assessment times, record-specific split proofs, and CLI replay."""

from __future__ import annotations

import hashlib
import json
import subprocess
import sys
from dataclasses import replace

import pytest

from tests.test_audit_w2_worker_a import _v2_record
from textforensics.benchmark import prove_disjointness
from textforensics.casefile import replay_case_file, seal_case_file
from textforensics.detectors import BuiltinHeuristicDetector
from textforensics.evidence import EvidenceRegistry, split_proof_digest
from textforensics.report import build_forensic_bundle
from textforensics.schema import validate_forensic_bundle
from textforensics.sealed_bundle import pack_sealed_bundle, verify_sealed_bundle

TEXT = "We counted the samples again before writing the measurements in the station notebook. " * 12
WHEN = "2026-11-06T00:00:00+00:00"
CONDITIONS = {"language": "en", "domain_genre": "general", "editing_regime": "human_only"}


@pytest.fixture
def evidence(tmp_path):
    detector = BuiltinHeuristicDetector()
    evaluation = tmp_path / "data" / "raid.jsonl"
    evaluation.parent.mkdir()
    fit = tmp_path / "fit.jsonl"
    for path, count in ((evaluation, 400), (fit, 20)):
        rows = (
            {"text": f"{path.stem} document number {i}.", "label": "human" if i % 2 else "ai"}
            for i in range(count)
        )
        path.write_text("".join(json.dumps(row) + "\n" for row in rows), encoding="utf-8")
    run = tmp_path / "runs" / "1.json"
    run.parent.mkdir()
    run.write_text('{"run":"synthetic"}', encoding="utf-8")
    proof = prove_disjointness(fit, evaluation)
    assert proof.status == "verified" and proof.evaluation_count == 400
    record = _v2_record(
        detector_id=detector.detector_id,
        detector_version=detector.detector_version,
        evaluated_at=WHEN,
        benchmark_fingerprint=proof.evaluation_hash,
        benchmark_hash=hashlib.sha256(evaluation.read_bytes()).hexdigest(),
        run_hash=hashlib.sha256(run.read_bytes()).hexdigest(),
    )
    registry = EvidenceRegistry([replace(record, detector_family=detector.detector_family)])
    registry.save(tmp_path / "registry.json")
    return registry, proof


def test_resealed_case_uses_original_clock_policy_and_rechecks_local_inputs(evidence, tmp_path):
    registry, proof = evidence
    by_id = {registry.records[0].evidence_id: proof}
    bundle = build_forensic_bundle(
        TEXT,
        detectors=[BuiltinHeuristicDetector()],
        declared_conditions=CONDITIONS,
        registry=registry,
        verify_evidence=True,
        evidence_root=str(tmp_path),
        disjointness=by_id,
        deterministic=True,
        evidence_as_of="2026-11-06T02:00:00+02:00",
        trust_max_age_days=1,
        trust_fpr_ceiling=0.04,
    ).to_dict()
    assert not validate_forensic_bundle(bundle)
    assessment = bundle["evidence_registry"]["assessment"]
    assert assessment["assessed_at_utc"] == WHEN
    assert assessment["split_proof_sha256"] == split_proof_digest(by_id)
    assert str(tmp_path) not in json.dumps(assessment)
    fpr = next(
        d
        for d in bundle["trust_map"]["dimensions"]
        if d["dimension"] == "human_false_positive_evidence"
    )
    assert fpr["state"] == "supported"
    case = seal_case_file(bundle, deterministic=True, fixed_timestamp="2040-01-01T00:00:00Z")
    archive, _ = pack_sealed_bundle(case)
    options = dict(registry=registry, evidence_root=tmp_path, disjointness=by_id)
    for result in (
        replay_case_file(case, **options),
        verify_sealed_bundle(archive, **options)["replay"],
    ):
        assert result["scope"]["trust_map_states"] == "rederived"
    missing = replay_case_file(case, registry=registry)
    assert missing["replay_outcome"] == "inconclusive"
    assert missing["checks"]["trust_map"]["trust_map"]["missing"] == [
        "split_proof",
        "evidence_root",
    ]
    swapped = {registry.records[0].evidence_id: replace(proof, training_hash="a" * 64)}
    wrong = replay_case_file(case, registry=registry, disjointness=swapped, evidence_root=tmp_path)
    assert wrong["replay_outcome"] == "failed"
    assert wrong["checks"]["trust_map"]["trust_map"]["reason"] == "split_proof_digest_mismatch"
    (tmp_path / "runs" / "1.json").write_text("replaced", encoding="utf-8")
    changed = verify_sealed_bundle(archive, **options)
    assert changed["exit_code"] == 1
    assert (
        changed["replay"]["checks"]["trust_map"]["trust_map"]["reason"]
        == "evidence_artifact_verification_failed"
    )


def test_registry_only_cli_replay_and_selection_of_original_inputs(evidence, tmp_path):
    def run(*args, expected=0):
        result = subprocess.run(
            [sys.executable, "-m", "textforensics.cli", *map(str, args)],
            capture_output=True,
            text=True,
        )
        assert result.returncode == expected, (result.stdout, result.stderr)
        return result.stdout

    common = [
        "--evidence-registry",
        tmp_path / "registry.json",
        "--evidence-root",
        tmp_path,
        "--evidence-split",
        tmp_path / "fit.jsonl",
        tmp_path / "data" / "raid.jsonl",
    ]
    conditions_path = tmp_path / "conditions.json"
    conditions_path.write_text(json.dumps(CONDITIONS), encoding="utf-8")
    options = [
        "--text",
        TEXT,
        "--deterministic",
        "--evidence-as-of",
        WHEN,
        "--declared-conditions",
        conditions_path,
        *common,
    ]
    report = json.loads(run("report", *options))
    assert report["evidence_registry"]["assessment"]["assessed_at_utc"] == WHEN
    assert report["input_conditions"]["declared"]["values"] == CONDITIONS
    fpr = next(
        d
        for d in report["trust_map"]["dimensions"]
        if d["dimension"] == "human_false_positive_evidence"
    )
    assert fpr["state"] == "supported"
    path = tmp_path / "case.json"
    run("case", "export", *options, "--seal", "-o", path)
    for case in (path, tmp_path / "case.sealed.zip"):
        verified = json.loads(run("case", "verify", case, *common))
        assert verified["replay"]["scope"]["trust_map_states"] == "rederived"
        missing = json.loads(run("case", "verify", case, *common[:2], expected=2))
        assert missing["replay"]["scope"]["trust_map_states"] == "not_rederived"


def test_each_record_uses_its_own_split_and_verification_outcome(evidence, tmp_path):
    from tests.test_audit_w2_worker_a import _eligible_inputs, _v2_coverage
    from textforensics.evidence import check_record_eligibility

    registry, first_proof = evidence
    original = registry.records[0]
    first = replace(original, detector_id="a", detector_version="1", evidence_id="first")
    second = replace(
        first, evidence_id="second", benchmark=replace(first.benchmark, fingerprint_sha256="b" * 64)
    )
    registry = EvidenceRegistry([first, second])
    second_proof = replace(first_proof, evaluation_hash=second.benchmark.fingerprint_sha256)
    by_id = {"second": second_proof, "first": first_proof}
    inputs = _eligible_inputs(registry, tmp_path)
    inputs["disjointness"] = by_id
    matched = _v2_coverage(registry, **inputs)
    assert set(matched.dimensions["language"].evidence_refs) == {"first", "second"}
    inputs["disjointness"] = {"first": first_proof}
    partial = _v2_coverage(registry, **inputs)
    assert set(partial.dimensions["language"].evidence_refs) == {"first"}
    assert any("second" in s and "no disjointness proof" in s for s in partial.limitations)
    assert split_proof_digest(by_id) == split_proof_digest(dict(reversed(by_id.items())))
    verdict = check_record_eligibility(
        first,
        identity=inputs["identity"],
        disjointness=first_proof,
        artifact_verification={"first": {"ok": "false"}},
        now=WHEN,
    )
    assert not verdict.eligible


def test_registry_assessment_requires_valid_portable_policy(evidence):
    registry, _ = evidence
    with pytest.raises(ValueError, match="requires an evidence registry"):
        build_forensic_bundle(TEXT, detectors=[], evidence_as_of=WHEN)
    for options in (
        {"trust_fpr_ceiling": float("nan")},
        {"trust_max_age_days": False},
        {"evidence_as_of": "yesterday"},
    ):
        with pytest.raises(ValueError):
            build_forensic_bundle(TEXT, detectors=[], registry=registry, **options)
