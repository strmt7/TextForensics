"""Archived assessment times, record-specific split proofs, and CLI replay."""

from __future__ import annotations

import hashlib
import json
import subprocess
import sys
from dataclasses import replace
from datetime import datetime, timedelta, timezone, tzinfo
from unittest.mock import patch

import pytest

from tests.test_audit_w2_worker_a import _v2_record
from textforensics import atomic_io
from textforensics.benchmark import prove_disjointness
from textforensics.casefile import replay_case_file, seal_case_file
from textforensics.conditions import extract_conditions
from textforensics.detectors import BuiltinHeuristicDetector
from textforensics.evidence import (
    ALLOWED_EDITING_REGIMES,
    ALLOWED_GENERATOR_SCOPES,
    ALLOWED_METRICS,
    ASSESSMENT_V1,
    ASSESSMENT_V2,
    DISJOINTNESS_PROOF_V1,
    DisjointnessProof,
    EvidenceAssessment,
    EvidenceError,
    EvidenceRegistry,
    InferenceIdentity,
    assess_detector_coverage,
    coverage_for_predictions,
    empty_registry,
    split_proof_digest,
)
from textforensics.report import build_forensic_bundle
from textforensics.schema import load_schema, validate, validate_forensic_bundle
from textforensics.sealed_bundle import pack_sealed_bundle, verify_sealed_bundle
from textforensics.trust import assess_trust_map, build_trust_map
from textforensics.validation import ValidationError, ValidationRegistry, derive_trust_map

TEXT = "We counted the samples again before writing the measurements in the station notebook. " * 12
WHEN = "2026-11-06T00:00:00+00:00"
CONDITIONS = {"language": "en", "domain_genre": "general", "editing_regime": "human_only"}


def _fpr(bundle):
    dimension = next(
        d
        for d in bundle["trust_map"]["dimensions"]
        if d["dimension"] == "human_false_positive_evidence"
    )
    return dimension, dimension["observed"]["detector_observed"][
        BuiltinHeuristicDetector.detector_id
    ]


@pytest.mark.parametrize(
    ("path", "value"),
    [
        (("evidence_id",), None),
        (("detector_id",), []),
        (("detector_version",), 1),
        (("detector_family",), False),
        (("benchmark", "name"), None),
        (("benchmark", "version"), 2),
        (("benchmark", "split"), {}),
        (("benchmark", "license"), None),
        (("benchmark", "citation"), []),
        (("benchmark", "artifact_path"), False),
        (("provenance", "command"), None),
        (("provenance", "run_artifact_path"), 9),
        (("benchmark", "contamination_controls"), "none"),
        (("slices", 0, "slice_id"), None),
        (("slices", 0, "conditions", "languages"), "*en"),
        (("slices", 0, "conditions", "domains"), {"*": True}),
        (("slices", 0, "conditions", "editing_regimes"), "*"),
        (("slices", 0, "conditions", "editing_regimes"), [{}]),
        (("slices", 0, "conditions", "generator_scope"), []),
        (("slices", 0, "conditions", "generators"), "g1"),
        (("slices", 0, "conditions", "human_populations"), "authors"),
        (("slices", 0, "metrics"), []),
        (("slices", 0, "metrics", "fpr"), None),
        (("slices", 0, "limitations"), "English only"),
        (("slices", 0, "conditions"), []),
        (("slices",), {"s1": True}),
        (("benchmark",), 1),
        (("provenance",), []),
        (("limitations",), "observational"),
        (("calibration_ids",), {"id": 1}),
        (("status",), []),
    ],
)
def test_malformed_record_cannot_establish_coverage_or_provenance(path, value):
    registry = EvidenceRegistry([_v2_record()]).to_dict()
    registry.pop("registry_id")
    parent = registry["records"][0]
    for key in path[:-1]:
        parent = parent[key]
    parent[path[-1]] = value
    with pytest.raises(EvidenceError):
        EvidenceRegistry.from_dict(registry)


def test_runtime_registry_schema_accepts_the_writer_and_distinguishes_other_registry_types():
    pytest.importorskip("jsonschema")
    runtime = EvidenceRegistry([_v2_record()]).to_dict()
    name = "runtime-evidence-registry"
    assert validate(runtime, name) == []
    assert EvidenceRegistry.from_dict(runtime).to_dict() == runtime
    assert validate(runtime, "evidence-registry")
    assert validate(runtime, "validation-registry")

    index = {
        "schema": runtime["schema"],
        "records": [
            {
                "evidence_record_id": "EV-20261106-demo",
                "run_artifact": "runs/demo.json",
                "run_artifact_sha256": "a" * 64,
            }
        ],
    }
    assert validate(index, "evidence-registry") == []
    assert validate(index, name)
    empty = {"schema": runtime["schema"], "records": []}
    assert validate(empty, name) == validate(empty, "evidence-registry") == []

    fields = load_schema(name)["$defs"]
    assert set(fields["slice"]["properties"]["metrics"]["propertyNames"]["enum"]) == ALLOWED_METRICS
    conditions = fields["conditions"]["properties"]
    assert set(conditions["editing_regimes"]["items"]["enum"]) == ALLOWED_EDITING_REGIMES
    assert set(conditions["generator_scope"]["enum"]) == ALLOWED_GENERATOR_SCOPES
    runtime["registry_id"] = "0" * 64
    assert validate(runtime, name) == []
    with pytest.raises(EvidenceError, match="hash"):
        EvidenceRegistry.from_dict(runtime)


def test_runtime_editing_scope_requires_the_explicit_direction():
    pytest.importorskip("jsonschema")
    declared = extract_conditions(
        TEXT, declared={**CONDITIONS, "editing_regime": "human_then_machine_edited"}
    )
    broad = replace(_v2_record().slices[0].conditions, editing_regimes=("*",))
    assert broad.matches(declared).editing == "mismatch"
    assert broad.matches(extract_conditions(TEXT, declared=CONDITIONS)).editing == "match"

    original = _v2_record()
    scoped = replace(broad, editing_regimes=(declared.effective_editing_regime,))
    record = replace(original, slices=(replace(original.slices[0], conditions=scoped),))
    payload = EvidenceRegistry([record]).to_dict()
    assert validate(payload, "runtime-evidence-registry") == []
    loaded = EvidenceRegistry.from_dict(payload)
    assert loaded.records[0].slices[0].conditions.matches(declared).editing == "match"


@pytest.mark.parametrize(
    ("path", "value"),
    [
        (("conditions", "languages"), "*en"),
        (("conditions",), None),
        (("metrics", "fpr", "ci_upper"), None),
        (("threshold",), None),
        (("n_human",), -1),
    ],
)
def test_runtime_registry_schema_rejects_malformed_measurements(path, value):
    pytest.importorskip("jsonschema")
    payload = EvidenceRegistry([_v2_record()]).to_dict()
    del payload["registry_id"]
    field = payload["records"][0]["slices"][0]
    for key in path[:-1]:
        field = field[key]
    field[path[-1]] = value
    assert validate(payload, "runtime-evidence-registry")
    with pytest.raises(EvidenceError):
        EvidenceRegistry.from_dict(payload)


def test_registry_summary_orders_active_evaluations_by_instant_and_preserves_spelling():
    times = (
        "2026-03-01T00:15:00+02:00",
        "2026-02-28T23:15:00Z",
        "2026-02-28T23:15:00.500Z",
        "2026-02-28T18:15:00.500-05:00",
    )
    base = _v2_record()
    records = [replace(base, evidence_id=str(i), evaluated_at_utc=t) for i, t in enumerate(times)]
    records.append(
        replace(
            base, evidence_id="retired", evaluated_at_utc="2020-01-01T00:00:00Z", status="retracted"
        )
    )
    for order in (records, reversed(records)):
        summary = EvidenceRegistry(order).summary()
        assert summary["earliest_evaluation"] == times[0]
        assert summary["latest_evaluation"] == times[2]
    no_active = EvidenceRegistry([records[-1]]).summary()
    assert no_active["earliest_evaluation"] is no_active["latest_evaluation"] is None


@pytest.mark.parametrize("registry_type", [EvidenceRegistry, ValidationRegistry])
def test_registry_publication_sync_and_retry(registry_type, tmp_path, monkeypatch):
    target = tmp_path / "registry.json"
    original = registry_type((), created_at_utc="2026-11-06T00:00:00Z")
    legacy = json.dumps(original.to_dict(), indent=2).replace("\n", "\r\n") + "\r\n"
    target.write_bytes(legacy.encode("utf-8"))
    assert registry_type.load(target).to_dict() == original.to_dict()

    updated = registry_type((), created_at_utc="2026-11-07T00:00:00Z")
    expected = (json.dumps(updated.to_dict(), indent=2, ensure_ascii=False) + "\n").encode()
    synced = []

    def observe_directory_sync(directory):
        synced.append((directory, target.read_bytes()))

    monkeypatch.setattr(atomic_io, "sync_directory", observe_directory_sync)
    updated.save(target)
    assert target.read_bytes() == expected
    assert synced == [(target.parent, expected)]

    def fail_replacement(*args):
        raise OSError("replacement blocked")

    with monkeypatch.context() as patches:
        patches.setattr(atomic_io.os, "replace", fail_replacement)
        with pytest.raises(OSError, match="replacement blocked"):
            original.save(target)

    assert target.read_bytes() == expected
    assert synced == [(target.parent, expected)]
    assert list(target.parent.iterdir()) == [target]
    original.save(target)
    assert registry_type.load(target).to_dict() == original.to_dict()
    assert len(synced) == 2


def test_registry_snapshot_owns_slice_metrics_and_declared_sequences():
    from textforensics.conditions import extract_conditions

    record = _v2_record()
    languages = ["*"]
    conditions = replace(record.slices[0].conditions, languages=languages)
    metrics = dict(record.slices[0].metrics)
    slices = [replace(record.slices[0], conditions=conditions, metrics=metrics)]
    controls = ["checked sample identifiers"]
    benchmark = replace(record.benchmark, contamination_controls=controls)
    registry = EvidenceRegistry([replace(record, slices=slices, benchmark=benchmark)])
    original = registry.to_dict()
    languages.clear()
    controls.clear()
    slices.clear()
    metrics.clear()

    stored = registry.records[0].slices[0]
    assert (
        stored.conditions.matches(extract_conditions("文", declared={"language": "ja"})).language
        == "match"
    )
    with pytest.raises(TypeError):
        stored.metrics["fpr"] = stored.metrics["auroc"]
    assert registry.to_dict() == original
    assert EvidenceRegistry.from_dict(original).to_dict() == original
    with pytest.raises(EvidenceError, match="array"):
        replace(conditions, languages="*en")
    with pytest.raises(EvidenceError, match="detector_version"):
        InferenceIdentity.from_dict({"detector_id": "example", "detector_version": None})


@pytest.mark.parametrize("records", [None, "", {}, [None]])
def test_registry_requires_an_explicit_record_array(records):
    registry = EvidenceRegistry().to_dict()
    with pytest.raises(EvidenceError):
        EvidenceRegistry.from_dict({**registry, "records": records})
    del registry["records"]
    with pytest.raises(EvidenceError):
        EvidenceRegistry.from_dict(registry)


@pytest.mark.parametrize(
    ("field", "value"),
    [("training_hash", True), ("evaluation_hash", []), ("errors", ""), ("errors", [False])],
)
def test_split_proof_preserves_binding_and_error_types(field, value):
    original = DisjointnessProof("unknown", -1, 0, 0, None, "", -1, ("file unavailable",))
    assert DisjointnessProof.from_dict(original.to_dict()) == original
    with pytest.raises(EvidenceError):
        DisjointnessProof.from_dict({**original.to_dict(), field: value})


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
    assert assessment["schema"] == ASSESSMENT_V2
    fpr, observed = _fpr(bundle)
    record = registry.records[0]
    assert fpr["state"] == "unknown"
    assert observed["scope"] == "detector_native_verdict"
    assert observed["native_decision"] == {
        "threshold": None,
        "score_direction": "higher_means_ai",
        "verdict": bundle["detector_results"][0]["verdict"],
    }
    assert observed["registered_thresholds"] == [
        {
            "evidence_id": record.evidence_id,
            "slice_id": "s1",
            "threshold": 0.5,
            "fpr": record.slices[0].metrics["fpr"].to_dict(),
            "record_eligible": True,
        }
    ]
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


@pytest.mark.parametrize("per_record", [False, True])
def test_archived_split_proof_accepts_matching_new_measurements_only(
    evidence, tmp_path, per_record
):
    registry, current = evidence
    legacy = replace(current, schema=DISJOINTNESS_PROOF_V1)

    def supplied(proof):
        return {registry.records[0].evidence_id: proof} if per_record else proof

    def sealed(proof):
        bundle = build_forensic_bundle(
            TEXT,
            registry=registry,
            disjointness=supplied(proof),
            evidence_as_of=WHEN,
            declared_conditions=CONDITIONS,
            verify_evidence=True,
            evidence_root=str(tmp_path),
        )
        return seal_case_file(bundle.to_dict())

    archived = sealed(legacy)
    options = {"registry": registry, "evidence_root": tmp_path}
    assert (
        replay_case_file(archived, disjointness=supplied(current), **options)["replay_outcome"]
        == "reproduced"
    )
    contaminated = replace(current, status="contaminated", group_overlap_count=1)
    for case, proof in ((archived, contaminated), (sealed(current), legacy)):
        result = replay_case_file(case, disjointness=supplied(proof), **options)
        assert result["replay_outcome"] == "failed"
        assert result["checks"]["trust_map"]["trust_map"]["reason"] == "split_proof_digest_mismatch"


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
    fpr, observed = _fpr(report)
    assert fpr["state"] == "unknown"
    assert observed["registered_thresholds"][0]["fpr"]["n"] == 200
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


def test_evidence_as_of_requires_a_registry():
    with pytest.raises(ValueError, match="requires an evidence registry"):
        build_forensic_bundle(TEXT, detectors=[], evidence_as_of=WHEN)


@pytest.mark.parametrize("entry", ["trust_map", "compatibility", "coverage"])
@pytest.mark.parametrize(
    ("invalid", "diagnostic"),
    [
        ({"now": "not a date"}, "now"),
        ({"now": 0}, "now"),
        ({"now": "0001-01-01T00:00:00+00:01"}, "now"),
        ({"max_age_days": 0}, "max_age_days"),
        ({"fpr_ceiling": -0.5}, "fpr_ceiling"),
        ({"fpr_ceiling": 10**400}, "fpr_ceiling"),
    ],
)
def test_direct_v2_assessments_validate_before_reading_predictions(entry, invalid, diagnostic):
    class Observations:
        def __iter__(self):
            raise AssertionError("Invalid assessment settings reached the observations.")

    conditions = extract_conditions(TEXT)
    options = dict(registry=empty_registry(), **invalid)
    with pytest.raises(EvidenceError, match=diagnostic):
        if entry == "trust_map":
            assess_trust_map(conditions, Observations(), **options)
        elif entry == "compatibility":
            build_trust_map(Observations(), word_count=conditions.word_count, **options)
        else:
            coverage_for_predictions(Observations(), conditions, **options)


@pytest.mark.parametrize(
    ("invalid", "diagnostic"),
    [
        ({"max_age_days": True}, "max_age_days"),
        ({"fpr_ceiling": True}, "fpr_ceiling"),
        ({"fpr_ceiling": 10**400}, "fpr_ceiling"),
        ({"now": False}, "now"),
    ],
)
def test_direct_detector_coverage_uses_the_same_assessment_policy(invalid, diagnostic):
    with pytest.raises(EvidenceError, match=diagnostic):
        assess_detector_coverage(
            detector_id="test",
            detector_version="1",
            detector_family="sample",
            supported_languages=("en",),
            min_words=None,
            max_words=None,
            conditions=extract_conditions(TEXT),
            **invalid,
        )


def test_v2_batch_uses_one_assessment_time_at_record_availability():
    detector = BuiltinHeuristicDetector()
    prediction = detector.detect(TEXT)
    record = _v2_record(
        detector_id=detector.detector_id,
        detector_version=detector.detector_version,
        evaluated_at=WHEN,
    )
    registry = EvidenceRegistry((replace(record, detector_family=detector.detector_family),))
    available = record.available_at
    before = available - timedelta(microseconds=1)
    conditions = extract_conditions(TEXT, declared=CONDITIONS)
    with patch("textforensics.evidence._now_utc", side_effect=[before, available]) as clock:
        first, second = coverage_for_predictions(
            (prediction, prediction), conditions, registry=registry
        )
    clock.assert_called_once_with()
    assert first == second
    assert any("occurs after the assessment time" in note for note in first.limitations)


def test_assessment_clock_uses_utc_when_timezone_metadata_has_no_offset():
    class FloatingTime(tzinfo):
        def utcoffset(self, instant):
            return None

    class FloatingDatetime(datetime):
        def astimezone(self, tz):
            if self.utcoffset() is None:
                raise AssertionError("Naive assessment time reached local-time conversion.")
            return super().astimezone(tz)

    now = FloatingDatetime(2026, 11, 6, 12, 15, tzinfo=FloatingTime())
    conditions = extract_conditions(TEXT)
    detector = BuiltinHeuristicDetector()
    rows = coverage_for_predictions((detector.detect(TEXT),), conditions, now=now)
    trust_map = derive_trust_map(
        conditions,
        ValidationRegistry(),
        detector_id=detector.detector_id,
        detector_version=detector.detector_version,
        now=now,
    )
    assert len(rows) == 1
    assert trust_map.generated_at_utc == "2026-11-06T12:15:00+00:00"


@pytest.mark.parametrize("timestamp", ["0001-01-01T00:00:00+00:01", "9999-12-31T23:59:00-00:01"])
def test_v2_replay_returns_an_error_for_out_of_range_archived_assessment_time(timestamp):
    registry = empty_registry()
    bundle = build_forensic_bundle(TEXT, deterministic=True, registry=registry).to_dict()
    bundle["evidence_registry"]["assessment"]["assessed_at_utc"] = timestamp
    case = seal_case_file(bundle)
    result = replay_case_file(case, text=TEXT, registry=registry, replay_local=True)
    assert result["scope"]["artifact"] == "valid"
    assert result["scope"]["compared_observations"] == 1
    assert result["replay_outcome"] == "failed"
    assert "invalid_evidence_assessment" in result["errors"]


@pytest.mark.parametrize(
    ("timestamp", "utc"),
    [
        ("0001-01-01T00:01:00+00:01", "0001-01-01T00:00:00+00:00"),
        ("9999-12-31T23:58:00-00:01", "9999-12-31T23:59:00+00:00"),
    ],
)
def test_valid_assessment_range_edges_preserve_the_utc_instant(timestamp, utc):
    assert EvidenceAssessment(timestamp, 1, 0.05, False, None).assessed_at_utc == utc


@pytest.mark.parametrize(
    ("registry_type", "error"),
    [(EvidenceRegistry, EvidenceError), (ValidationRegistry, ValidationError)],
)
@pytest.mark.parametrize("timestamp", [False, "0001-01-01T00:00:00+00:01"])
def test_registry_creation_rejects_an_invalid_explicit_time(registry_type, error, timestamp):
    with pytest.raises(error, match="created_at_utc"):
        registry_type(created_at_utc=timestamp)


def test_validation_registry_blank_creation_time_uses_the_current_utc_time():
    current = datetime.fromisoformat(WHEN)
    with patch("textforensics.validation._now_utc", return_value=current):
        assert ValidationRegistry(created_at_utc="").created_at_utc == WHEN


@pytest.mark.parametrize(
    ("mode", "invalid", "diagnostic"),
    [
        ("runtime", {"evidence_as_of": "last Thursday"}, "evidence_as_of"),
        ("validation", {"evidence_as_of": "last Thursday"}, "evidence_as_of"),
        ("validation", {"evidence_as_of": 0}, "evidence_as_of"),
        ("runtime", {"evidence_as_of": "0001-01-01T00:00:00+00:01"}, "evidence_as_of"),
        ("runtime", {"trust_max_age_days": False}, "max_age_days"),
        ("runtime", {"trust_fpr_ceiling": float("nan")}, "fpr_ceiling"),
        ("runtime", {"trust_fpr_ceiling": 10**400}, "fpr_ceiling"),
        ("runtime", {"trust_fpr_ceiling": 0}, "fpr_ceiling"),
        ("validation", {"trust_fpr_ceiling": False}, "fpr_ceiling"),
        ("validation", {"trust_fpr_ceiling": 10**400}, "fpr_ceiling"),
    ],
)
def test_invalid_assessment_settings_stop_before_detector_execution(mode, invalid, diagnostic):
    profile = (
        {"registry": EvidenceRegistry()}
        if mode == "runtime"
        else {"validation_registry": ValidationRegistry()}
    )
    detector = BuiltinHeuristicDetector()
    with patch.object(detector, "detect", wraps=detector.detect) as detect:
        with pytest.raises((ValueError, TypeError), match=diagnostic):
            build_forensic_bundle(
                TEXT, detectors=[detector], deterministic=True, **profile, **invalid
            )
        detect.assert_not_called()


def test_invalid_assessment_time_precedes_detector_discovery():
    with patch("textforensics.detectors.discover_detector_registry") as discover:
        with pytest.raises(ValueError, match="evidence_as_of"):
            build_forensic_bundle(
                TEXT, validation_registry=ValidationRegistry(), evidence_as_of="last Thursday"
            )
        discover.assert_not_called()


@pytest.mark.parametrize(
    ("supplied", "expected"),
    [
        ("2026-01-03", "2026-01-03T00:00:00+00:00"),
        ("2026-01-03T12:15:00+02:00", "2026-01-03T10:15:00+00:00"),
        (
            datetime(2026, 1, 3, 12, 15, tzinfo=timezone(timedelta(hours=2))),
            "2026-01-03T10:15:00+00:00",
        ),
    ],
)
def test_explicit_assessment_times_are_normalized_independently_of_report_time(supplied, expected):
    v2 = build_forensic_bundle(
        TEXT, deterministic=True, evidence_as_of=supplied, registry=EvidenceRegistry()
    ).to_dict()
    v3 = build_forensic_bundle(
        TEXT,
        deterministic=True,
        evidence_as_of=supplied,
        validation_registry=ValidationRegistry(),
        trust_fpr_ceiling=0,
    ).to_dict()
    assert v2["evidence_registry"]["assessment"]["assessed_at_utc"] == expected
    assert v3["trust_map"]["generated_at_utc"] == expected
    assert v2["generated_at_utc"] == v3["generated_at_utc"] == "1970-01-01T00:00:00+00:00"


def test_threshold_diagnostics_require_one_joint_regime_and_keep_each_cutoff(evidence):
    from textforensics.conditions import extract_conditions
    from textforensics.evidence import coverage_for_predictions

    registry, _ = evidence
    record = registry.records[0]
    original = record.slices[0]
    slices = (
        original,
        replace(original, slice_id="lower-cutoff", threshold=0.25),
        replace(
            original,
            slice_id="other-edit",
            conditions=replace(original.conditions, editing_regimes=("mixed",)),
        ),
        replace(
            original,
            slice_id="other-domain",
            conditions=replace(original.conditions, domains=("news",)),
        ),
        replace(original, slice_id="other-calibration", calibration_id="another-calibration"),
        replace(original, slice_id="missing-metric", metrics={}),
    )
    registry = EvidenceRegistry(
        [
            replace(record, slices=slices),
            replace(record, evidence_id="other-family", detector_family="other"),
            replace(record, evidence_id="later", evaluated_at_utc="2027-01-01T00:00:00Z"),
            replace(record, evidence_id="retracted", status="retracted"),
        ]
    )
    detector = BuiltinHeuristicDetector()
    prediction = replace(
        detector.detect(TEXT), threshold=0.5, native_score_direction="lower_means_ai"
    )

    def assess(declared):
        (row,) = coverage_for_predictions(
            [prediction],
            extract_conditions(TEXT, declared=declared),
            registry=registry,
            now=WHEN,
            native_verdict_fpr=True,
        )
        return row.dimensions["human_false_positive_evidence"]

    matched = assess({**CONDITIONS, "generator": "g1", "human_population": "pop_a"})
    assert matched.state == "unknown"
    assert matched.evidence_refs == (record.evidence_id,)
    rows = matched.observed["registered_thresholds"]
    assert [(row["slice_id"], row["threshold"]) for row in rows] == [
        ("s1", 0.5),
        ("lower-cutoff", 0.25),
    ]
    assert all(row["record_eligible"] is False for row in rows)
    assert matched.observed["native_decision"]["score_direction"] == "lower_means_ai"
    for conditions in (
        {"language": "en", "domain_genre": "general"},
        {**CONDITIONS, "language": "fr"},
        {**CONDITIONS, "generator": "different"},
        {**CONDITIONS, "human_population": "different"},
    ):
        assert assess(conditions).observed["registered_thresholds"] == []


def test_archived_v1_assessment_replays_registered_cutoff_policy(evidence, tmp_path):
    from textforensics.conditions import extract_conditions
    from textforensics.trust import assess_trust_map

    registry, proof = evidence
    detector = BuiltinHeuristicDetector()
    bundle = build_forensic_bundle(
        TEXT,
        detectors=[detector],
        registry=registry,
        disjointness=proof,
        verify_evidence=True,
        evidence_root=str(tmp_path),
        deterministic=True,
        fixed_timestamp=WHEN,
        declared_conditions=CONDITIONS,
    ).to_dict()
    assert _fpr(bundle)[0]["state"] == "unknown"
    bundle["evidence_registry"]["assessment"]["schema"] = ASSESSMENT_V1
    bundle["trust_map"] = assess_trust_map(
        extract_conditions(TEXT, declared=CONDITIONS),
        [detector.detect(TEXT)],
        registry=registry,
        disjointness=proof,
        artifact_verification=registry.verify_artifacts(tmp_path),
        registry_verified=True,
        now=WHEN,
        generated_at_utc=WHEN,
        robustness=bundle["robustness"]["detectors"],
    ).to_dict()
    assert _fpr(bundle)[0]["state"] == "supported"
    case = seal_case_file(bundle, deterministic=True, fixed_timestamp=WHEN)
    archive, _ = pack_sealed_bundle(case)
    options = dict(registry=registry, disjointness=proof, evidence_root=tmp_path)
    for result in (
        replay_case_file(case, **options),
        verify_sealed_bundle(archive, **options)["replay"],
    ):
        assert result["scope"]["trust_map_states"] == "rederived"
        assert not result["errors"]


def test_cli_exports_v3_report_and_replays_both_case_formats_at_the_assessment_time(tmp_path):
    from tests.test_validation_trustmap import make_record_dict, registry_of

    registry = registry_of(make_record_dict(domain=("news",), fpr_value=0, fpr_ci=(0, 0)))
    registry_path, probes_path, cases_path, report_path, conditions_path = (
        tmp_path / name
        for name in ("registry.json", "probes.json", "case.json", "report.json", "conditions.json")
    )
    registry.save(registry_path)
    conditions_path.write_text(
        json.dumps({"language": "en", "domain_genre": "news", "editing_regime": "human_only"})
    )
    probes_path.write_text(
        json.dumps(
            {
                "detector_id": BuiltinHeuristicDetector.detector_id,
                "detector_version": BuiltinHeuristicDetector.detector_version,
                "corpus_fingerprint": "a" * 64,
                "consecutive_clean_full_runs": 2,
                "clean_full_run_ids": ["full-1", "full-2"],
                "last_run_at_utc": "2026-11-07T00:00:00Z",
            }
        )
    )
    cli = [sys.executable, "-m", "textforensics.cli"]
    options = [
        "--text",
        TEXT,
        "--declared-conditions",
        str(conditions_path),
        "--validation-registry",
        str(registry_path),
        "--longitudinal-evidence",
        str(probes_path),
        "--evidence-as-of",
        "2026-11-07T01:00:00+01:00",
        "--evidence-fpr-ceiling",
        "0.01",
        "--deterministic",
    ]
    subprocess.run(
        [*cli, "report", *options, "-o", str(report_path)], check=True, capture_output=True
    )
    report = json.loads(report_path.read_text())
    trust = report["trust_map"]
    assert trust["schema"] == "textforensics.trust-map/v3"
    dims = {dim["dimension"]: dim["state"] for dim in trust["dimensions"]}
    assert dims["human_false_positive_evidence"] == "partial"
    assert dims["temporal_version_stability"] == "supported"
    assert trust["generated_at_utc"] == "2026-11-07T00:00:00+00:00"
    assert trust["evidence_registry"]["registry_id"] == registry.registry_id
    assert trust["evidence_registry"]["derivation"]["fpr_ceiling"] == 0.01
    assert (
        trust["evidence_registry"]["derivation"]["schema"]
        == "textforensics.validation-derivation/v3"
    )
    assert report["evidence_registry"] == trust["evidence_registry"]
    assert TEXT not in report_path.read_text()
    subprocess.run(
        [*cli, "case", "export", *options, "-o", str(cases_path), "--seal"],
        check=True,
        capture_output=True,
    )
    case = json.loads(cases_path.read_text())
    assert (
        case["forensic_bundle"]["trust_map"]["evidence_registry"]["assessed_at_utc"]
        == trust["generated_at_utc"]
    )
    assert case["validation_refs"][0]["records"][0]["effective_status"] == "supported"
    for path in (cases_path, cases_path.with_suffix(".sealed.zip")):
        command = [
            *cli,
            "case",
            "verify",
            str(path),
            "--validation-registry",
            str(registry_path),
            "--replay-local",
            "--text",
            TEXT,
        ]
        missing = subprocess.run(command, capture_output=True)
        assert missing.returncode == 2
        verified = subprocess.run(
            [*command, "--longitudinal-evidence", str(probes_path)], check=True, capture_output=True
        )
        replay = json.loads(verified.stdout)["replay"]
        assert replay["scope"]["trust_map_states"] == "rederived"
        assert replay["scope"]["compared_observations"] == 1
    original = report_path.read_bytes()
    probes = json.loads(probes_path.read_bytes())
    probes["last_run_at_utc"] = "2026-11-06T23:59:59Z"
    probes_path.write_text(json.dumps(probes))
    changed = subprocess.run(
        [
            *cli,
            "case",
            "verify",
            str(cases_path),
            "--validation-registry",
            str(registry_path),
            "--longitudinal-evidence",
            str(probes_path),
        ],
        capture_output=True,
    )
    assert changed.returncode == 1
    assert "validation_derivation_mismatch" in json.loads(changed.stdout)["replay"]["errors"]
    probes["last_run_at_utc"] = "2026-11-07T00:00:00.000001Z"
    probes_path.write_text(json.dumps(probes))
    future = subprocess.run([*cli, "report", *options, "-o", str(report_path)], capture_output=True)
    assert future.returncode and b"after the evidence assessment time" in future.stderr
    assert report_path.read_bytes() == original
    for flag in ("--evidence-registry", "--evidence-config", "--evidence-max-age-days"):
        conflict = subprocess.run([*cli, "report", *options, flag, "90"], capture_output=True)
        assert conflict.returncode and b"own validation options" in conflict.stderr


def test_report_selects_one_configured_detector_for_v3_measurements():
    class AnotherDetector(BuiltinHeuristicDetector):
        detector_id = "example/second"

    registry = ValidationRegistry()
    detectors = [BuiltinHeuristicDetector(), AnotherDetector()]
    with pytest.raises(ValueError, match="Select one available detector"):
        build_forensic_bundle(TEXT, detectors=detectors, validation_registry=registry)
    bundle = build_forensic_bundle(
        TEXT,
        detectors=detectors,
        validation_registry=registry,
        validation_detector_id=AnotherDetector.detector_id,
    ).to_dict()
    assert (
        bundle["trust_map"]["evidence_registry"]["derivation"]["detector_id"]
        == AnotherDetector.detector_id
    )
    assert len(bundle["detector_results"]) == 2
