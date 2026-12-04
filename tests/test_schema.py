"""Tests for schema validation module."""

from __future__ import annotations

import hashlib
import importlib.util
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from types import ModuleType

import pytest

from textforensics import calibration, cli
from textforensics import schema as schema_module
from textforensics.casefile import seal_case_file
from textforensics.constants import EXIT_ERROR
from textforensics.evidence import canonical_json_bytes
from textforensics.report import build_forensic_bundle
from textforensics.schema import (
    _SCHEMA_NAMES,
    list_schemas,
    load_schema,
    validate,
    validate_case_file,
    validate_detector_result,
    validate_evidence_record,
    validate_forensic_bundle,
    validate_trust_map,
    validate_validation_registry,
)
from textforensics.verify import verify_benchmark, verify_calibration

TEXT = (
    "I tested the device twice yesterday and wrote down what changed. "
    "The second run was warmer, so I plan to repeat it before drawing conclusions."
)


def minimal_evidence_record() -> dict:
    """A minimal well-formed synthetic U1 evidence record (no real data)."""
    metric = {
        "value": 0.8,
        "n": 240,
        "ci_lower": 0.7,
        "ci_upper": 0.9,
        "method": "bootstrap, 1000 resamples, seed 20261106",
    }
    fpr_native = {
        "value": 0.02,
        "n": 120,
        "ci_lower": 0.0,
        "ci_upper": 0.05,
        "method": "bootstrap, 1000 resamples, seed 20261106",
        "operating_point": "builtin-heuristic native verdict (analyze_text); no score threshold",
    }
    return {
        "schema": "textforensics.evidence-record/v1",
        "record_id": "evr-20261106-synthetic-test-builtin-heuristic",
        "detector_id": "textforensics/builtin-heuristic",
        "detector_version": "0.1.0",
        "detector_family": "stylometric-heuristic",
        "calibration_id": None,
        "status": "partial",
        "supersedes": None,
        "regime": {
            "language": "en",
            "script": "Latn",
            "language_variety": None,
            "length_bucket": {
                "min_words": 80,
                "max_words": None,
                "floor_words": 80,
                "measured_min_words": 85,
                "measured_median_words": 120,
                "measured_max_words": 400,
            },
            "domain": ["synthetic"],
            "genre": "synthetic-test",
            "generator": {
                "families": ["synthetic"],
                "vintage": "synthetic",
                "current_as_of": "2026-11-06",
            },
            "editing_regime": "raw",
            "human_population": {
                "populations": ["synthetic"],
                "determined_how": "synthetic test fixture",
            },
            "attack_slice": None,
        },
        "data": {
            "dataset_name": "synthetic-test",
            "dataset_version": "1.0",
            "file_sha256": "a" * 64,
            "row_hash_method": "sha256 of normalised text (benchmark fingerprint)",
            "split": "test",
            "split_role": "test",
            "n_human": 120,
            "n_ai": 120,
            "licence": "MIT",
            "licence_reference": "https://example.invalid/synthetic-test-licence",
            "contamination_flag": "no",
            "near_duplicate_rate": None,
            "near_duplicate_method": None,
        },
        "run": {
            "run_id": "EV-20261106-synthetic-test",
            "run_artifact": "docs/evidence/runs/EV-20261106-synthetic-test.json",
            "run_artifact_sha256": "b" * 64,
            "run_date": "2026-11-06",
            "runner": "synthetic-test",
            "code_version": "a" * 40,
            "dependency_lock_sha": None,
            "hardware": "synthetic-test",
            "runtime": "CPython 3.12.3 on Linux",
            "seeds": {"bootstrap_seed": 20261106},
            "command": "python -m pytest tests/test_schema.py",
            "drops_manifest": [],
            "reporting_rules": "synthetic test fixture",
        },
        "metrics": [
            {
                "slice_id": "synthetic-test",
                "n_human": 120,
                "n_ai": 120,
                "auroc": dict(metric),
                "tpr_at_fpr_0_01": dict(metric, value=0.5, n=120, ci_lower=0.4, ci_upper=0.6),
                "tpr_at_fpr_0_05": dict(metric, value=0.7, n=120, ci_lower=0.6, ci_upper=0.8),
                "fpr_native": fpr_native,
                "coverage": 1.0,
                "abstention_rate": 0.0,
                "worst_slice": True,
            }
        ],
        "limits": {
            "known_failure_modes": ["synthetic test fixture"],
            "limitations": ["not validated for anything real"],
            "next_revalidation_due": "2027-02-04",
            "appeal_note": "synthetic test fixture",
            "reviewer": None,
            "review_date": None,
            "demoted_by": None,
        },
        "signature": "c" * 64,
    }


class SchemaLoaderTests(unittest.TestCase):
    def test_all_packaged_schemas_load(self):
        for name in ("detector-result", "forensic-bundle", "case-file", "trust-map"):
            schema = load_schema(name)
            self.assertIsInstance(schema, dict)
            self.assertTrue(schema.get("title"))

    def test_unknown_schema_raises_with_available_list(self):
        with self.assertRaises(ValueError) as ctx:
            load_schema("does-not-exist")
        self.assertIn("Available:", str(ctx.exception))
        self.assertIn("trust-map", str(ctx.exception))

    def test_list_schemas_returns_all(self):
        schemas = list_schemas()
        self.assertEqual(schemas, sorted(_SCHEMA_NAMES.keys()))
        self.assertIn("trust-map", schemas)
        self.assertIn("evidence-record", schemas)
        self.assertIn("validation-registry", schemas)

    def test_evidence_record_schema_loads(self):
        schema = load_schema("evidence-record")
        self.assertEqual(schema["title"], "TextForensics validation evidence record (U1)")
        self.assertEqual(
            schema["properties"]["schema"]["enum"],
            ["textforensics.evidence-record/v1", "textforensics.evidence-record/v2"],
        )
        self.assertIn("supported", schema["properties"]["status"]["enum"])
        self.assertIn("contested", schema["properties"]["status"]["enum"])

    def test_validation_registry_schema_loads(self):
        schema = load_schema("validation-registry")
        self.assertEqual(schema["title"], "TextForensics validation registry (U1)")
        self.assertEqual(
            schema["properties"]["schema"]["const"], "textforensics.validation-registry/v1"
        )
        self.assertIn("records", schema["required"])

    def test_load_schema_caching(self):
        # Call twice - should use cache on second call
        schema1 = load_schema("forensic-bundle")
        schema2 = load_schema("forensic-bundle")
        self.assertIs(schema1, schema2)


class SchemaValidationTests(unittest.TestCase):
    def setUp(self):
        self.bundle = build_forensic_bundle(TEXT).to_dict()
        self.case = seal_case_file(self.bundle)

    @unittest.skipUnless(
        importlib.util.find_spec("jsonschema"),
        "jsonschema is a development dependency",
    )
    def test_valid_forensic_bundle_passes(self):
        errors = validate_forensic_bundle(self.bundle)
        self.assertEqual(errors, [])

    @unittest.skipUnless(
        importlib.util.find_spec("jsonschema"),
        "jsonschema is a development dependency",
    )
    def test_valid_case_file_passes(self):
        errors = validate_case_file(self.case)
        self.assertEqual(errors, [])

    @unittest.skipUnless(
        importlib.util.find_spec("jsonschema"),
        "jsonschema is a development dependency",
    )
    def test_detector_results_validate(self):
        for detector in self.bundle["detector_results"]:
            errors = validate_detector_result(detector)
            self.assertEqual(errors, [], f"Detector {detector.get('detector_id')} failed: {errors}")

    @unittest.skipUnless(
        importlib.util.find_spec("jsonschema"),
        "jsonschema is a development dependency",
    )
    def test_trust_map_validates(self):
        trust_map = self.bundle["trust_map"]
        errors = validate_trust_map(trust_map)
        self.assertEqual(errors, [])

    @unittest.skipUnless(
        importlib.util.find_spec("jsonschema"),
        "jsonschema is a development dependency",
    )
    def test_invalid_forensic_bundle_fails(self):
        invalid_bundle = self.bundle.copy()
        # Remove required field
        del invalid_bundle["schema"]
        errors = validate_forensic_bundle(invalid_bundle)
        self.assertGreater(len(errors), 0)
        self.assertTrue(any("schema" in e for e in errors))

    @unittest.skipUnless(
        importlib.util.find_spec("jsonschema"),
        "jsonschema is a development dependency",
    )
    def test_invalid_case_file_fails(self):
        invalid_case = self.case.copy()
        del invalid_case["schema"]
        errors = validate_case_file(invalid_case)
        self.assertGreater(len(errors), 0)

    @unittest.skipUnless(
        importlib.util.find_spec("jsonschema"),
        "jsonschema is a development dependency",
    )
    def test_invalid_detector_result_fails(self):
        detector = self.bundle["detector_results"][0].copy()
        del detector["schema"]
        errors = validate_detector_result(detector)
        self.assertGreater(len(errors), 0)

    @unittest.skipUnless(
        importlib.util.find_spec("jsonschema"),
        "jsonschema is a development dependency",
    )
    def test_invalid_trust_map_fails(self):
        trust_map = self.bundle["trust_map"].copy()
        del trust_map["schema"]
        errors = validate_trust_map(trust_map)
        self.assertGreater(len(errors), 0)

    @unittest.skipUnless(
        importlib.util.find_spec("jsonschema"),
        "jsonschema is a development dependency",
    )
    def test_validate_function_dispatches_correctly(self):
        errors = validate(self.bundle, "forensic-bundle")
        self.assertEqual(errors, [])

        errors = validate(self.case, "case-file")
        self.assertEqual(errors, [])

        errors = validate(self.bundle["trust_map"], "trust-map")
        self.assertEqual(errors, [])

        for det in self.bundle["detector_results"]:
            errors = validate(det, "detector-result")
            self.assertEqual(errors, [])

    @unittest.skipUnless(
        importlib.util.find_spec("jsonschema"),
        "jsonschema is a development dependency",
    )
    def test_valid_evidence_record_passes(self):
        errors = validate_evidence_record(minimal_evidence_record())
        self.assertEqual(errors, [])

    @unittest.skipUnless(
        importlib.util.find_spec("jsonschema"),
        "jsonschema is a development dependency",
    )
    def test_invalid_evidence_record_fails(self):
        record = minimal_evidence_record()
        record["status"] = "definitely-supported"
        del record["signature"]
        errors = validate_evidence_record(record)
        self.assertGreater(len(errors), 0)
        self.assertTrue(any("status" in e for e in errors))
        self.assertTrue(any("signature" in e for e in errors))

    @unittest.skipUnless(
        importlib.util.find_spec("jsonschema"),
        "jsonschema is a development dependency",
    )
    def test_invalid_contamination_flag_fails(self):
        record = minimal_evidence_record()
        record["data"]["contamination_flag"] = "maybe"
        errors = validate_evidence_record(record)
        self.assertGreater(len(errors), 0)
        self.assertTrue(any("contamination_flag" in e for e in errors))

    @unittest.skipUnless(
        importlib.util.find_spec("jsonschema"),
        "jsonschema is a development dependency",
    )
    def test_validate_dispatches_evidence_record(self):
        errors = validate(minimal_evidence_record(), "evidence-record")
        self.assertEqual(errors, [])

    @unittest.skipUnless(
        importlib.util.find_spec("jsonschema"),
        "jsonschema is a development dependency",
    )
    def test_valid_validation_registry_passes(self):
        import jsonschema

        schema = load_schema("validation-registry")
        registry = {
            "schema": "textforensics.validation-registry/v1",
            "registry_id": "d" * 64,
            "created_at_utc": "2026-11-06T00:00:00+00:00",
            "records": [minimal_evidence_record()],
        }
        validator = jsonschema.Draft202012Validator(schema)
        self.assertEqual(list(validator.iter_errors(registry)), [])
        self.assertEqual(validate(registry, "validation-registry"), [])

    @unittest.skipUnless(
        importlib.util.find_spec("jsonschema"),
        "jsonschema is a development dependency",
    )
    def test_validation_registry_checks_nested_records_by_version(self):
        legacy = minimal_evidence_record()
        native = minimal_evidence_record()
        native["schema"] = "textforensics.evidence-record/v2"
        metric = native["metrics"][0]
        metric.update(
            auroc=None,
            tpr_at_fpr_0_01=None,
            tpr_at_fpr_0_05=None,
            tpr_native={"value": 0.6, "n": 120},
        )
        registry = {
            "schema": "textforensics.validation-registry/v1",
            "registry_id": "d" * 64,
            "created_at_utc": "2026-11-06T00:00:00+00:00",
            "records": [legacy, native],
        }
        self.assertEqual(validate(registry, "validation-registry"), [])
        self.assertEqual(validate_validation_registry(registry), [])

        legacy["metrics"][0]["auroc"] = None
        del metric["tpr_native"]
        errors = validate(registry, "validation-registry")
        self.assertEqual(validate_validation_registry(registry), errors)
        self.assertTrue(any(error.startswith("records.0.metrics.0.auroc:") for error in errors))
        self.assertTrue(any("records.1.metrics.0: 'tpr_native'" in error for error in errors))

    def test_validate_unknown_schema_raises(self):
        with self.assertRaises(ValueError) as ctx:
            validate(self.bundle, "unknown-schema")
        self.assertIn("Unknown schema", str(ctx.exception))


class SchemaCLITests(unittest.TestCase):
    """Tests for CLI schema commands."""

    def setUp(self):
        self.bundle = build_forensic_bundle(TEXT).to_dict()
        self.case = seal_case_file(self.bundle)

    @unittest.skipUnless(
        importlib.util.find_spec("jsonschema"),
        "jsonschema is a development dependency",
    )
    def test_cli_schema_validate_forensic_bundle(self):
        """Test CLI schema validate command for forensic bundle."""
        import subprocess

        with tempfile.NamedTemporaryFile(mode="w", suffix=".json", delete=False) as f:
            json.dump(self.bundle, f)
            temp_path = f.name

        try:
            result = subprocess.run(
                ["textforensics", "schema", "validate", temp_path, "--type", "forensic-bundle"],
                capture_output=True,
                text=True,
                cwd=Path(__file__).parent.parent,
            )
            self.assertEqual(result.returncode, 0, f"stderr: {result.stderr}")
            output = json.loads(result.stdout)
            self.assertTrue(output["valid"])
            self.assertEqual(output["errors"], [])
        finally:
            Path(temp_path).unlink()

    @unittest.skipUnless(
        importlib.util.find_spec("jsonschema"),
        "jsonschema is a development dependency",
    )
    def test_cli_schema_validate_invalid(self):
        """Test CLI schema validate command fails for invalid data."""
        import subprocess

        invalid_bundle = self.bundle.copy()
        del invalid_bundle["schema"]

        with tempfile.NamedTemporaryFile(mode="w", suffix=".json", delete=False) as f:
            json.dump(invalid_bundle, f)
            temp_path = f.name

        try:
            result = subprocess.run(
                ["textforensics", "schema", "validate", temp_path, "--type", "forensic-bundle"],
                capture_output=True,
                text=True,
                cwd=Path(__file__).parent.parent,
            )
            self.assertEqual(result.returncode, 2)  # EXIT_INCOMPLETE
            output = json.loads(result.stdout)
            self.assertFalse(output["valid"])
            self.assertGreater(len(output["errors"]), 0)
        finally:
            Path(temp_path).unlink()

    def test_cli_schema_list(self):
        """Test CLI schema list command."""
        import subprocess

        result = subprocess.run(
            ["textforensics", "schema", "list"],
            capture_output=True,
            text=True,
            cwd=Path(__file__).parent.parent,
        )
        self.assertEqual(result.returncode, 0)
        output = json.loads(result.stdout)
        self.assertIn("schemas", output)
        schemas = output["schemas"]
        self.assertIn("forensic-bundle", schemas)
        self.assertIn("detector-result", schemas)
        self.assertIn("case-file", schemas)
        self.assertIn("trust-map", schemas)

    def test_cli_schema_show(self):
        """Test CLI schema show command."""
        import subprocess

        result = subprocess.run(
            ["textforensics", "schema", "show", "forensic-bundle"],
            capture_output=True,
            text=True,
            cwd=Path(__file__).parent.parent,
        )
        self.assertEqual(result.returncode, 0)
        schema = json.loads(result.stdout)
        self.assertEqual(schema["title"], "TextForensics Forensic Bundle")

    def test_cli_schema_show_unknown(self):
        """Test CLI schema show command for unknown schema."""
        import subprocess

        result = subprocess.run(
            ["textforensics", "schema", "show", "unknown"],
            capture_output=True,
            text=True,
            cwd=Path(__file__).parent.parent,
        )
        self.assertNotEqual(result.returncode, 0)


# ---------------------------------------------------------------------------
# W2 Worker C (CORE-10 / C23): one explicit, complete, version-aware
# schema registry.  New API is reached through the module so these tests
# fail (AttributeError) on the pre-fix registry instead of failing at
# collection time.
# ---------------------------------------------------------------------------

REPO_ROOT = Path(__file__).resolve().parent.parent
SCHEMAS_DIR = REPO_ROOT / "src" / "textforensics" / "schemas"


def _threshold_payloads(folder: Path, *, result_version: int = 2) -> dict[str, dict]:
    fit = folder / "threshold-fit.jsonl"
    held_out = folder / "threshold-held-out.jsonl"
    fit.write_text(
        '{"label":"human","text":"The red notebook is on my desk."}\n'
        '{"label":"ai","text":"Furthermore, these considerations facilitate planning."}\n',
        encoding="utf-8",
    )
    held_out.write_text(
        '{"label":"ai","text":"In conclusion, a comprehensive approach is essential."}\n',
        encoding="utf-8",
    )
    saved = calibration.run_calibration_evaluation(
        fit, held_out, selection_version=result_version, result_version=result_version
    )
    return {
        "threshold-selection": saved["calibration_result"],
        "evaluation-result": saved["evaluation_result"],
    }


@pytest.fixture
def threshold_payloads(tmp_path):
    return _threshold_payloads(tmp_path)


def test_threshold_artifact_schema_accepts_ai_only_and_diagnostic_evaluation(
    threshold_payloads, tmp_path
):
    evaluation = threshold_payloads["evaluation-result"]
    assert evaluation["false_positive_rate"] is None
    assert evaluation["denominators"]["human"] == 0
    assert validate(evaluation, "evaluation-result") == []

    diagnostic_path = tmp_path / "empty.jsonl"
    diagnostic_path.write_bytes(b"")
    diagnostic = calibration.evaluate_threshold(diagnostic_path, 2.0).to_dict(result_version=2)
    assert diagnostic["evaluation_mode"] == "diagnostic"
    assert diagnostic["evaluated"] == 0
    assert diagnostic["accuracy"] is None
    assert diagnostic["calibration_dataset_hash"] == diagnostic["training_hash"] == ""
    assert validate(diagnostic, "evaluation-result") == []


@pytest.mark.parametrize(
    ("name", "path", "value"),
    [
        ("threshold-selection", ("human_samples",), 0),
        ("threshold-selection", ("false_positives",), 0.5),
        ("threshold-selection", ("operating_point", "positive_rule"), "score_gt_threshold"),
        ("threshold-selection", ("selection_policy", "tie_break"), "highest_threshold"),
        ("threshold-selection", ("calibration_record_hash",), "f" * 64 + "\n"),
        ("evaluation-result", ("denominators", "human"), True),
        ("evaluation-result", ("false_positive_rate",), 1.01),
        ("evaluation-result", ("operating_point", "score_direction"), "lower_means_ai"),
        ("evaluation-result", ("training_hash",), ""),
        ("evaluation-result", ("contamination_detected",), True),
        ("evaluation-result", ("evaluated",), 0),
        ("evaluation-result", ("skipped",), 1),
    ],
)
def test_threshold_artifact_schema_rejects_malformed_fields(threshold_payloads, name, path, value):
    record = threshold_payloads[name]
    target = record
    for key in path[:-1]:
        target = target[key]
    target[path[-1]] = value
    errors = validate(record, name)
    assert any(error.startswith(".".join(path) + ":") for error in errors), errors


@pytest.mark.parametrize("name", ["threshold-selection", "evaluation-result"])
def test_threshold_artifact_schema_rejects_nonfinite_numbers(threshold_payloads, name):
    record = threshold_payloads[name]
    record["threshold"] = float("nan")
    assert any("non-finite number" in error for error in validate(record, name))


def test_threshold_schema_and_verifier_have_distinct_checks(threshold_payloads):
    selection = threshold_payloads["threshold-selection"]
    selection["calibration_record_hash"] = "9" * 64
    assert validate(selection, "threshold-selection") == []
    assert verify_calibration(selection)["valid"] is False

    evaluation = threshold_payloads["evaluation-result"]
    evaluation["denominators"]["human"] = 1
    assert validate(evaluation, "evaluation-result") == []
    assert verify_benchmark(evaluation)["valid"] is False


def test_archived_v1_threshold_artifacts_remain_verifiable(tmp_path):
    artifacts = _threshold_payloads(tmp_path, result_version=1)
    assert verify_calibration(artifacts["threshold-selection"])["valid"]
    assert verify_benchmark(artifacts["evaluation-result"])["valid"]
    for name, artifact in artifacts.items():
        assert any("unsupported schema version" in error for error in validate(artifact, name))


@pytest.mark.parametrize("schema_name", ["evaluation-result", "enterprise-policy"])
@pytest.mark.parametrize("installation", ["absent", "incomplete", "noncallable"])
def test_schema_cli_reports_unusable_optional_validator(
    schema_name, installation, tmp_path, monkeypatch, capsys
):
    artifact = tmp_path / "artifact.json"
    artifact.write_text("{}", encoding="utf-8")
    backend = ModuleType("jsonschema")
    if installation == "noncallable":
        backend.Draft202012Validator = None
        errors = ModuleType("jsonschema.exceptions")

        class FixtureSchemaError(Exception):
            pass

        errors.SchemaError = FixtureSchemaError
        monkeypatch.setitem(sys.modules, "jsonschema.exceptions", errors)
    else:
        monkeypatch.delitem(sys.modules, "jsonschema.exceptions", raising=False)
    monkeypatch.setitem(sys.modules, "jsonschema", None if installation == "absent" else backend)
    monkeypatch.setattr(
        sys, "argv", ["textforensics", "schema", "validate", str(artifact), "--type", schema_name]
    )
    assert cli.main() == EXIT_ERROR
    captured = capsys.readouterr()
    assert captured.out == ""
    assert captured.err.startswith("error: jsonschema is required")
    assert ">=4.23,<5" in captured.err
    assert "Traceback" not in captured.err


@pytest.mark.parametrize("command", [("list",), ("show", "evaluation-result")])
def test_schema_cli_discovery_leaves_optional_validator_unloaded(command):
    script = """
import builtins
import sys

original_import = builtins.__import__

def refuse_validator(name, *args, **kwargs):
    if name == "jsonschema" or name.startswith("jsonschema."):
        raise AssertionError("Schema discovery tried to import its optional validator.")
    return original_import(name, *args, **kwargs)

builtins.__import__ = refuse_validator
from textforensics.cli import main
sys.argv = ["textforensics", "schema", *sys.argv[1:]]
raise SystemExit(main())
"""
    result = subprocess.run(
        [sys.executable, "-c", script, *command], capture_output=True, text=True, check=True
    )
    payload = json.loads(result.stdout)
    if command[0] == "list":
        assert "evaluation-result" in payload["schemas"]
    else:
        assert payload["properties"]["schema"]["const"] == "textforensics.evaluation-result/v2"


def _valid_payloads() -> dict[str, dict]:
    """One minimal valid synthetic payload per shipped schema."""
    from tests.test_native_assessment import _assess, _holdout, _measure, _study_plan
    from tests.test_probe_corpus import _full_manifest
    from tests.test_probe_runs import _manifest as _run_manifest
    from textforensics.conditions import extract_conditions
    from textforensics.localize import assess_segment_anomalies
    from textforensics.paired_probe import compare_saved_probe_runs
    from textforensics.sentence_boundaries import build_sentence_boundary_map

    manifest = _full_manifest()
    with tempfile.TemporaryDirectory() as work:
        paths = _holdout(Path(work))
        threshold_artifacts = _threshold_payloads(Path(work))
        benchmark = _measure(paths)
        assessment = _assess(benchmark, paths)
        study_plan = _study_plan(benchmark)
    digest = "c" * 64
    run_fields = {
        "corpus_fingerprint": manifest.items_sha256,
        "corpus_manifest_sha256": digest,
    }
    docx_revisions = {
        "schema": "textforensics.docx-revisions/v1",
        "document_sha256": digest,
        "main_part": "word/document.xml",
        "main_part_sha256": digest,
        "revisions": [],
    }
    return {
        **threshold_artifacts,
        "process-provenance": {
            "schema": "textforensics.process-provenance/v1",
            "sources": [
                {
                    "payload_sha256": hashlib.sha256(
                        canonical_json_bytes(docx_revisions)
                    ).hexdigest(),
                    "payload": docx_revisions,
                }
            ],
        },
        "input-conditions": extract_conditions("One sentence.").to_dict(),
        "segment-anomaly-assessment": assess_segment_anomalies("One sentence.", threshold=0),
        "sentence-boundary-map": build_sentence_boundary_map("One sentence."),
        "runtime-evidence-registry": {
            "schema": "textforensics.evidence-registry/v1",
            "records": [],
        },
        "evidence-registry": {
            "schema": "textforensics.evidence-registry/v1",
            "records": [],
        },
        "validation-registry": {
            "schema": "textforensics.validation-registry/v1",
            "registry_id": "d" * 64,
            "created_at_utc": "2026-11-06T00:00:00+00:00",
            "records": [],
        },
        "run-artifact": {
            "schema": "textforensics.run-artifact/v1",
            "evidence_record_id": "EV-20261106-synthetic-test",
            "kind": "test",
            "command": "pytest",
            "environment": {"python": "3.12.3"},
            "code_version": "a" * 40,
            "run_date": "2026-11-06",
            "results": {},
            "drops": [],
            "badge": "available",
        },
        "sealed-bundle-manifest": {
            "schema": "textforensics.sealed-bundle-manifest/v1",
            "context": {
                "tool_version": "0.1.0",
                "case_id": "a" * 64,
                "input_sha256": "b" * 64,
                "registry_sha256": None,
                "signature": None,
                "signer": None,
                "timestamp_token_sha256": None,
                "timestamp_imprint": None,
                "appeal_checklist_digest": None,
            },
            "files": [],
        },
        "evidence-manifest": {
            "schema": "textforensics.evidence-manifest/v1",
            "manifest_version": "1",
            "candidate_source_sha": "a" * 40,
            "source_tree_digest": {"method": "git-tree", "value": "a" * 40},
            "package_inputs": [
                {
                    "name": "textforensics",
                    "version": "0.2.0",
                    "digest": {"algorithm": "sha256", "value": "a" * 64},
                }
            ],
            "schema_versions": {"forensic-bundle": "textforensics.forensic-bundle/v2"},
            "test_suites": [{"suite": "core", "run_id": "local-synthetic"}],
            "scientific_run_ids": [],
            "artifacts": [
                {"path": "docs/evidence/report-card.md", "sha256": "a" * 64, "role": "report"}
            ],
            "gate_results": {
                "verify_release_output": {"path": "verify-release.json", "sha256": "a" * 64},
                "gates": {"core": {"status": "pass"}},
                "required_gates": ["core"],
            },
            "recorded_at_utc": "2026-11-06T00:00:00+00:00",
        },
        "docx-revisions": docx_revisions,
        "git-file-history": {
            "schema": "textforensics.git-file-history/v1",
            "path": "draft.txt",
            "revision": "a" * 40,
            "object_format": "sha1",
            "history_scope": "first-parent-path",
            "entries": [],
            "limit": 100,
            "truncated": False,
            "shallow": False,
        },
        "native-operating-point-assessment": assessment,
        "native-study-family": {
            "schema": "textforensics.native-study-family/v1",
            "alpha": 0.05,
            "slices": [{"slice_id": "synthetic", "study_plan_sha256": digest}],
        },
        "native-study-plan": study_plan,
        "paired-probe-diagnostic": compare_saved_probe_runs(
            manifest,
            _run_manifest(run_id="run-reference", **run_fields),
            _run_manifest(run_id="run-current", **run_fields),
            manifest_sha256=digest,
            slices=["human-native"],
        ),
        "probe-run": {
            "schema": "textforensics.probe-run/v1",
            "run_id": "run-1",
            "run_at_utc": "2026-11-06T00:00:00+00:00",
            "scope": "full",
            "corpus_version": "1.0.0",
            "corpus_fingerprint": "a" * 64,
            "detector_id": "synthetic-detector",
            "detector_version": "0.1.0",
            "code_sha": "a" * 40,
            "baseline_run_id": None,
            "is_baseline": True,
            "previous_run_id": None,
            "alpha_per_run": 0.01,
            "thresholds": {
                "psi_action": 0.1,
                "ks_effect_size": 0.1,
                "ks_p_threshold": 0.01,
                "flip_rate_tier2": 0.1,
                "flip_rate_tier1": 0.2,
                "ece_increase_tier2": 0.05,
                "coverage_shortfall_tier2_pp": 5.0,
                "coverage_shortfall_tier1_pp": 10.0,
                "version_change_stale_days": 30,
                "min_clean_full_runs_for_temporal_support": 3,
                "min_slice_n": 100,
                "min_slice_n_for_fpr_claim": 100,
                "fpr_cap": 0.05,
            },
            "metrics": {},
            "alerts": [],
            "breaches": [],
            "demotions_applied": {},
            "demotions_cleared": {},
            "watches": [],
            "gaps": [],
            "scope_statement": "synthetic",
            "limitations": [],
        },
        "mixed-origin-report": {
            "schema": "textforensics.mixed-origin-report/v1",
            "input": {
                "char_count": 10,
                "word_count": 3,
                "segment_count": 1,
                "content_hash": "sha256:" + "a" * 64,
            },
            "detector": {"id": "synthetic-detector", "version": "0.1.0"},
            "verdict": "withheld",
            "withheld_reasons": ["synthetic"],
            "collaboration_type": "unknown",
            "collaboration_confidence": "low",
            "degree_of_change": {
                "estimate": 0.5,
                "tiers": "human",
                "method": "synthetic",
                "calibration": "none",
            },
            "operation_hypothesis": {
                "operation": "unknown",
                "direction": "unknown",
                "confidence": "low",
                "evidence": [],
            },
            "segments": [],
            "non_monotonicity_warning": (
                "Intermediate mixtures are the hardest regime to detect "
                "(OpAI-Bench 2026); a low AI score here does not mean human."
            ),
            "idea_provenance_note": (
                "Prose evidence cannot determine who originated the ideas (IdeaLens 2026)."
            ),
            "regime": {"language": "en", "domain": "synthetic", "validation_slice_covered": False},
            "limitations": ["synthetic"],
        },
        "candidate-manifest": {
            "schema": "textforensics.candidate-manifest/v1",
            "candidate": {
                "name": "textforensics",
                "version": "0.2.0",
                "source_branch": "synthetic-branch",
                "source_sha": "a" * 40,
                "source_date_epoch": 1704067200,
                "build_profile": {
                    "build": "1.6.1",
                    "setuptools": "84.2.1",
                    "wheel": "0.48.0",
                    "tools_lockfile": "requirements-tools-hashed.txt",
                    "tools_lockfile_sha256": "c" * 64,
                },
                "build_commands": ["python scripts/check_reproducibility.py --source ."],
                "notes": ["synthetic"],
            },
            "assets": [
                {
                    "kind": "wheel",
                    "filename": "textforensics-0.2.0-py3-none-any.whl",
                    "path": "dist/textforensics-0.2.0-py3-none-any.whl",
                    "sha256": "d" * 64,
                    "size_bytes": 1,
                    "role": "synthetic wheel",
                    "verification": "synthetic",
                    "derivation": "python -m build --wheel",
                },
                {
                    "kind": "sdist",
                    "filename": "textforensics-0.2.0.tar.gz",
                    "path": "dist/textforensics-0.2.0.tar.gz",
                    "sha256": "e" * 64,
                    "size_bytes": 1,
                    "role": "synthetic sdist",
                    "verification": "synthetic",
                    "derivation": "python -m build --sdist",
                },
                {
                    "kind": "source-archive",
                    "filename": "textforensics-0.2.0-source.tar",
                    "path": "dist/textforensics-0.2.0-source.tar",
                    "sha256": "f" * 64,
                    "size_bytes": 1,
                    "role": "synthetic source archive",
                    "verification": "synthetic",
                    "derivation": "git archive HEAD",
                },
                {
                    "kind": "license",
                    "filename": "LICENSE",
                    "path": "LICENSE",
                    "sha256": "0" * 64,
                    "size_bytes": 1,
                    "role": "synthetic licence",
                    "verification": "synthetic",
                    "spdx_license_id": "AGPL-3.0-or-later",
                },
                {
                    "kind": "license-notice",
                    "filename": "THIRD-PARTY-NOTICES.txt",
                    "path": "src/textforensics/web_ui/static/THIRD-PARTY-NOTICES.txt",
                    "sha256": "1" * 64,
                    "size_bytes": 1,
                    "role": "synthetic notices",
                    "verification": "synthetic",
                },
                {
                    "kind": "sbom",
                    "filename": "textforensics.cdx.json",
                    "path": "sbom/textforensics.cdx.json",
                    "sha256": "2" * 64,
                    "size_bytes": 1,
                    "role": "synthetic SBOM",
                    "verification": "synthetic",
                    "sbom_serial_number": "urn:uuid:"
                    + "3" * 8
                    + "-"
                    + "3" * 4
                    + "-"
                    + "3" * 4
                    + "-"
                    + "3" * 4
                    + "-"
                    + "3" * 12,
                    "sbom_components": 122,
                },
            ],
            "reproducibility": {
                "builds": 2,
                "identical": True,
                "wheel": {"build_a_sha256": "4" * 64, "build_b_sha256": "4" * 64},
                "sdist": {"build_a_sha256": "5" * 64, "build_b_sha256": "5" * 64},
                "source_archive": {
                    "method": "git archive HEAD",
                    "build_a_sha256": "6" * 64,
                    "build_b_sha256": "6" * 64,
                    "identical": True,
                },
            },
            "verification": {
                "commands": ["python scripts/validate_schemas.py"],
                "notes": ["synthetic"],
            },
        },
    }


class SchemaRegistryCompletenessTests(unittest.TestCase):
    """CORE-10: discovery, dispatch and versioning must agree with the tree."""

    def test_registry_lists_every_shipped_schema(self):
        shipped = sorted(p.name.removesuffix(".schema.json") for p in SCHEMAS_DIR.glob("*.json"))
        self.assertEqual(shipped, sorted(list_schemas()))
        self.assertIn("evidence-manifest", list_schemas())
        self.assertIn("mixed-origin-report", list_schemas())
        self.assertIn("probe-run", list_schemas())

    def test_sentence_boundary_map_checks_source_bounds_and_order(self):
        from textforensics.sentence_boundaries import build_sentence_boundary_map

        actual = build_sentence_boundary_map("Вход. Выход.")
        self.assertEqual(validate(actual, "sentence-boundary-map"), [])
        for bad in ([2, 1], [1, 7], [6, 100]):
            with self.subTest(bad=bad):
                unsafe = {**actual, "spans": [actual["spans"][0], bad]}
                self.assertTrue(
                    any(
                        error.startswith("spans.1:")
                        for error in validate(unsafe, "sentence-boundary-map")
                    )
                )

    def test_every_listed_schema_loads(self):
        for name in list_schemas():
            schema = load_schema(name)
            self.assertIsInstance(schema, dict)
            self.assertIn("$schema", schema)

    def test_validate_dispatches_every_listed_name(self):
        # An invalid payload must produce schema errors, never an
        # "Unknown schema" ValueError: dispatch must exist for every
        # listed name, including the four CORE-10 names.
        for name in list_schemas():
            with self.subTest(name=name):
                errors = validate({}, name)
                self.assertIsInstance(errors, list)
                self.assertGreater(len(errors), 0)

    def test_validate_accepts_valid_payload_for_every_listed_name(self):
        payloads = _valid_payloads()
        payloads["evidence-record"] = minimal_evidence_record()
        bundle = build_forensic_bundle(TEXT).to_dict()
        payloads["forensic-bundle"] = bundle
        payloads["case-file"] = seal_case_file(bundle)
        payloads["trust-map"] = bundle["trust_map"]
        payloads["detector-result"] = bundle["detector_results"][0]
        payloads["enterprise-policy"] = {
            "revision": 1,
            "settings": {},
            "rules": [
                {
                    "id": "synthetic-rule",
                    "description": "synthetic",
                    "action": "warn",
                    "scope": "global",
                }
            ],
        }
        self.assertEqual(set(payloads), set(list_schemas()))
        for name, payload in payloads.items():
            with self.subTest(name=name):
                self.assertEqual(validate(payload, name), [], f"{name} failed to validate")

    def test_supported_versions_come_from_the_schema_files(self):
        supported_versions = schema_module.supported_versions
        self.assertEqual(
            supported_versions("trust-map"),
            frozenset(
                {
                    "textforensics.trust-map/v1",
                    "textforensics.trust-map/v2",
                    "textforensics.trust-map/v3",
                }
            ),
        )
        self.assertEqual(
            supported_versions("forensic-bundle"),
            frozenset({"textforensics.forensic-bundle/v1", "textforensics.forensic-bundle/v2"}),
        )
        self.assertEqual(
            supported_versions("case-file"),
            frozenset(
                {
                    "textforensics.case-file/v1",
                    "textforensics.case-file/v2",
                    "textforensics.case-file/v3",
                    "textforensics.case-file/v4",
                }
            ),
        )
        self.assertEqual(
            supported_versions("evidence-record"),
            frozenset({"textforensics.evidence-record/v1", "textforensics.evidence-record/v2"}),
        )
        # enterprise-policy carries no top-level version: unversioned.
        self.assertEqual(supported_versions("enterprise-policy"), frozenset())
        with self.assertRaises(ValueError):
            supported_versions("does-not-exist")

    def test_unsupported_version_is_refused_deliberately(self):
        bundle = build_forensic_bundle(TEXT).to_dict()
        bundle["schema"] = "textforensics.forensic-bundle/v99"
        errors = validate(bundle, "forensic-bundle")
        self.assertTrue(any("v99" in e and "unsupported" in e.lower() for e in errors), errors)
        trust_map = bundle["trust_map"]
        trust_map["schema"] = "textforensics.trust-map/v9"
        errors = validate(trust_map, "trust-map")
        self.assertTrue(any("unsupported" in e.lower() for e in errors), errors)
        with self.assertRaises(ValueError):
            load_schema("trust-map", version="textforensics.trust-map/v9")
        # A supported version loads.
        self.assertIsInstance(load_schema("trust-map", version="textforensics.trust-map/v3"), dict)

    def test_declared_trust_map_dimensions_are_the_single_set(self):
        from textforensics.trust import TRUST_DIMENSIONS

        declared = schema_module.DECLARED_TRUST_MAP_DIMENSIONS
        self.assertEqual(declared, frozenset(TRUST_DIMENSIONS))
        self.assertEqual(
            declared,
            {
                "language",
                "text_length",
                "domain_genre",
                "editing_revision",
                "generator_scope",
                "human_population",
                "human_false_positive_evidence",
                "detector_diversity",
                "benign_stability",
                "temporal_version_stability",
            },
        )
        trust_schema = load_schema("trust-map")
        for version in ("v2", "v3"):
            branch = next(
                item["then"]["properties"]["dimensions"]["items"]["properties"]["dimension"]["enum"]
                for item in trust_schema["allOf"]
                if item["if"]["properties"]["schema"]["const"]
                == f"textforensics.trust-map/{version}"
            )
            self.assertEqual(set(branch), set(declared))

    def test_bundle_trust_map_version_pairs(self):
        # C23 compatibility decision: a bundle accepts its own map
        # version and the next one; nothing else.
        check_pair = schema_module.validate_bundle_trust_map_pair
        for bundle_version, map_version in (
            ("textforensics.forensic-bundle/v1", "textforensics.trust-map/v1"),
            ("textforensics.forensic-bundle/v1", "textforensics.trust-map/v2"),
            ("textforensics.forensic-bundle/v2", "textforensics.trust-map/v2"),
            ("textforensics.forensic-bundle/v2", "textforensics.trust-map/v3"),
        ):
            with self.subTest(bundle=bundle_version, trust_map=map_version):
                self.assertEqual(check_pair(bundle_version, map_version), [])
        for bundle_version, map_version in (
            ("textforensics.forensic-bundle/v1", "textforensics.trust-map/v3"),
            ("textforensics.forensic-bundle/v2", "textforensics.trust-map/v1"),
            ("textforensics.forensic-bundle/v2", "textforensics.trust-map/v9"),
            ("textforensics.forensic-bundle/v9", "textforensics.trust-map/v2"),
        ):
            with self.subTest(bundle=bundle_version, trust_map=map_version):
                self.assertGreater(len(check_pair(bundle_version, map_version)), 0)


@pytest.fixture
def complete_trust_map():
    return build_forensic_bundle(TEXT, deterministic=True).to_dict()["trust_map"]


@pytest.mark.parametrize("identifier", [None, False, 1, [], {}])
def test_trust_map_semantic_checks_report_invalid_schema_type(complete_trust_map, identifier):
    complete_trust_map["schema"] = identifier
    expected = ["trust_map schema must be a string"]
    assert schema_module.validate_trust_map_dimensions(complete_trust_map) == expected
    assert schema_module.validate_trust_map_completeness(complete_trust_map) == expected


@pytest.mark.parametrize("identifier", [None, "textforensics.trust-map/v1", "unknown-version"])
def test_trust_map_semantic_checks_skip_missing_or_other_schema_versions(identifier):
    payload = {"dimensions": []}
    if identifier is not None:
        payload["schema"] = identifier
    assert schema_module.validate_trust_map_dimensions(payload) == []
    assert schema_module.validate_trust_map_completeness(payload) == []


@pytest.mark.parametrize("state", [None, True, 2, [], {}, "invalid"])
def test_trust_map_semantic_checks_report_malformed_dimension_states(complete_trust_map, state):
    dim = complete_trust_map["dimensions"][0]
    dim["state"] = state
    expected = (
        f"trust_map dimension {dim['dimension']!r} has invalid state {state!r} for trust-map/v2"
    )
    assert schema_module.validate_trust_map_dimensions(complete_trust_map) == [expected]
    errors = schema_module.validate_trust_map_completeness(complete_trust_map)
    assert errors[0] == expected
    assert all("dimensions carry that state" in error for error in errors[1:])


def test_trust_map_completeness_reports_malformed_coverage_in_order(complete_trust_map):
    coverage = complete_trust_map["coverage"]
    coverage.update({3: 0, "zeta": 0, "alpha": 0, "supported": [], "unknown": True})
    assert schema_module.validate_trust_map_completeness(complete_trust_map) == [
        "trust_map coverage keys must be strings",
        "trust_map coverage has unexpected keys for trust-map/v2: alpha, zeta",
        "trust_map coverage['supported'] is not a non-negative integer",
        "trust_map coverage['unknown'] is not a non-negative integer",
    ]


@pytest.mark.parametrize("identifier", [None, True, 2, [], {}])
def test_bundle_trust_map_pair_reports_malformed_identifiers(identifier):
    bundle = "textforensics.forensic-bundle/v2"
    trust_map = "textforensics.trust-map/v3"
    for pair in ((bundle, identifier), (identifier, trust_map)):
        (error,) = schema_module.validate_bundle_trust_map_pair(*pair)
        assert error.startswith("unsupported forensic-bundle/trust-map version pair:")
        assert "accepted pairs are:" in error


if __name__ == "__main__":
    unittest.main()
