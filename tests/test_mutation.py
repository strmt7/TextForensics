#!/usr/bin/env python3
"""
Integration tests for Cosmic Ray mutation testing setup (8.x).

These tests verify that:
1. Cosmic Ray 8.x is properly installed and configured
2. The TOML configuration file is valid and loadable by cosmic-ray itself
3. The mutation runner script works correctly
4. Mutation testing can execute without errors
5. The workflow and the runner agree on the target module list, and the
   no-op case (no relevant module changed) passes instead of failing
"""

import hashlib
import importlib.util
import json
import subprocess
import sys
import tempfile
import tomllib
import unittest
from pathlib import Path
from unittest.mock import patch


def _load_runner(runner_path: Path):
    """Load scripts/run_mutation.py as a module (scripts/ is not a package)."""
    spec = importlib.util.spec_from_file_location("run_mutation", runner_path)
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


class CosmicRayIntegrationTests(unittest.TestCase):
    """Test Cosmic Ray mutation testing integration."""

    @classmethod
    def setUpClass(cls):
        """Set up test environment."""
        cls.project_root = Path(__file__).parent.parent
        cls.config_path = cls.project_root / ".cosmic-ray.toml"
        cls.runner_path = cls.project_root / "scripts" / "run_mutation.py"
        cls.runner = _load_runner(cls.runner_path)

    def test_cosmic_ray_installed(self):
        """Verify cosmic-ray 8.x is installed and accessible."""
        # Prefer the module invocation (works even when the venv bin dir is
        # not on PATH); fall back to the console script as CI installs it.
        for cmd in (
            [sys.executable, "-m", "cosmic_ray.cli", "--version"],
            ["cosmic-ray", "--version"],
        ):
            result = subprocess.run(cmd, capture_output=True, text=True)
            if result.returncode == 0:
                self.assertIn("8.", result.stdout, f"Expected cosmic-ray 8.x, got: {result.stdout}")
                return
        self.fail("cosmic-ray not installed: neither module nor console script works")

    def test_config_file_exists(self):
        """Verify .cosmic-ray.toml configuration exists and the YAML one is gone."""
        self.assertTrue(self.config_path.exists(), "Configuration file not found")
        self.assertFalse(
            (self.project_root / ".cosmic-ray.yml").exists(),
            "Stale .cosmic-ray.yml must be removed: cosmic-ray 8.x is TOML-only",
        )

    def test_config_file_valid_toml(self):
        """Verify configuration file is valid TOML with the 8.x keys."""
        with open(self.config_path, "rb") as f:
            config = tomllib.load(f)

        self.assertIn("cosmic-ray", config)
        cosmic_ray = config["cosmic-ray"]

        # 8.x keys (not the 7.x `mutation` / `test_runner` sections).
        self.assertIn("module-path", cosmic_ray)
        self.assertIn("excluded-modules", cosmic_ray)
        self.assertIn("test-command", cosmic_ray)
        self.assertIn("timeout", cosmic_ray)
        self.assertIn("distributor", cosmic_ray)
        self.assertNotIn("mutation", config)
        self.assertNotIn("test_runner", config)

        # Check target modules are present (as filesystem paths).
        module_paths = cosmic_ray["module-path"]
        expected_paths = [
            "src/textforensics/benchmark.py",
            "src/textforensics/trust.py",
            "src/textforensics/consensus.py",
            "src/textforensics/calibration.py",
        ]
        for path in expected_paths:
            self.assertIn(path, module_paths, f"Expected module path {path} not in config")
        for path in module_paths:
            self.assertTrue(
                (self.project_root / path).is_file(), f"Configured module path missing: {path}"
            )

        # Check excluded modules
        self.assertIn("textforensics.cli", cosmic_ray["excluded-modules"])

        # Check distributor and timeout
        self.assertEqual(cosmic_ray["distributor"]["name"], "local")
        self.assertEqual(cosmic_ray["timeout"], 30)

    def test_config_loadable_by_cosmic_ray(self):
        """Verify cosmic-ray 8.x itself can parse the checked-in config."""
        from cosmic_ray.config import load_config

        config = load_config(str(self.config_path))
        self.assertEqual(config.distributor_name, "local")
        self.assertEqual(config.timeout, 30.0)
        self.assertIn("src/textforensics/trust.py", config["module-path"])

    def test_runner_generated_config_loadable(self):
        """Verify the runner's generated per-run TOML loads in cosmic-ray."""
        from cosmic_ray.config import deserialize_config

        toml_text = self.runner.build_toml_config(
            ["textforensics.trust"], self.project_root, timeout=10
        )
        config = deserialize_config(toml_text)
        self.assertEqual(
            config["module-path"], [str(self.project_root / "src/textforensics/trust.py")]
        )
        self.assertIn("tests/test_trust.py", config["test-command"])
        self.assertEqual(config.distributor_name, "local")

    def test_test_command_scoping(self):
        """Verify the per-mutant test command is scoped to the module's tests."""
        scoped = self.runner.test_command_for(["textforensics.trust"], self.project_root)
        self.assertEqual(
            scoped,
            "python -m pytest tests/test_trust.py "
            "tests/test_w1_worker_d.py::TestIF11DefaultRedaction "
            "tests/test_w1_worker_d.py::TestIF11ExplicitOptIn "
            "tests/test_w1_worker_d.py::TestC03WholeCasePrivacy "
            "tests/test_w1_worker_d.py::TestC06SealRecordAfterRejection "
            "tests/test_w1_worker_d.py::TestC12MalformedShapes "
            "tests/test_w1_worker_d.py::TestCore07TrustCompleteness "
            "tests/test_w1_worker_d.py::TestCasefileReplayMalformedRobustness "
            "tests/test_w1_worker_d.py::TestObservatoryCallTimeRegistry "
            "tests/test_audit_w2_worker_a.py tests/test_audit_w2_worker_f_trust.py -x -q",
        )
        shared = "tests/test_w1_worker_d.py"
        combined = self.runner.test_command_for(
            ["textforensics.trust", "textforensics.datasets"], self.project_root
        ).split()
        self.assertEqual(combined.count(shared), 1)
        self.assertFalse(any(target.startswith(shared + "::") for target in combined))
        # Policy tests live in test_enterprise_policy.py, not test_policy.py;
        # the override map scopes them instead of falling back to the full
        # suite (whose ~3-minute runtime exceeds the per-test-run timeout
        # and fails the cosmic-ray baseline before any mutant runs).
        policy = self.runner.test_command_for(["textforensics.policy"], self.project_root)
        self.assertEqual(
            policy,
            "python -m pytest tests/test_enterprise_policy.py "
            "tests/test_execution_policy.py tests/test_audit_w2_worker_a.py "
            "tests/test_audit_w2_worker_f_policy.py "
            "tests/test_audit_w4_worker_f_policy.py -x -q",
        )
        # W2 worker test files are part of the per-mutant command for the
        # modules they cover (audit-w2-f §10 follow-up).
        casefile = self.runner.test_command_for(["textforensics.casefile"], self.project_root)
        self.assertEqual(
            casefile,
            "python -m pytest tests/test_casefile.py tests/test_evidence_assessment.py "
            "tests/test_w1_worker_d.py::TestIF11DefaultRedaction "
            "tests/test_w1_worker_d.py::TestIF11ExplicitOptIn "
            "tests/test_w1_worker_d.py::TestC03WholeCasePrivacy "
            "tests/test_w1_worker_d.py::TestC06SealRecordAfterRejection "
            "tests/test_w1_worker_d.py::TestC12MalformedShapes "
            "tests/test_w1_worker_d.py::TestCore07TrustCompleteness "
            "tests/test_w1_worker_d.py::TestCasefileReplayMalformedRobustness "
            "tests/test_w1_worker_d.py::TestObservatoryCallTimeRegistry "
            "tests/test_analysis_profile.py::test_canonical_profile_matches_lf_in_reports_and_case_replay "
            "tests/test_analysis_profile.py::test_legacy_replay_preserves_bare_cr_even_when_lf_matches_the_hash "
            "tests/test_analysis_profile.py::test_explicit_invalid_profile_is_rejected_by_both_case_verifiers "
            "tests/test_casefile_v3.py tests/test_casefile_v4.py "
            "tests/test_audit_w2_worker_f_casefile.py "
            "tests/test_audit_w3_worker_b.py "
            "tests/test_audit_w3_worker_f_casefile.py -x -q",
        )
        probe_runs = self.runner.test_command_for(["textforensics.probe_runs"], self.project_root)
        self.assertEqual(
            probe_runs,
            "python -m pytest tests/test_probe_runs.py tests/test_w2_worker_d.py "
            "tests/test_audit_w2_worker_f_probe_runs.py "
            "tests/test_audit_w4_worker_f_probe_runs.py "
            "tests/test_audit_w5_worker_f_probe_runs.py -x -q",
        )
        verify = self.runner.test_command_for(["textforensics.verify"], self.project_root)
        self.assertEqual(
            verify,
            "python -m pytest tests/test_verify.py tests/test_native_verdict_benchmark.py "
            "tests/test_casefile_v3.py "
            "tests/test_verify_consolidation.py "
            "tests/test_audit_w2_worker_f_verify.py "
            "tests/test_audit_w3_worker_b.py tests/test_audit_w3_worker_c.py "
            "tests/test_audit_w3_worker_f_verify.py "
            "tests/test_audit_w3_worker_f4_verify.py -x -q",
        )
        adversarial = self.runner.test_command_for(["textforensics.adversarial"], self.project_root)
        self.assertEqual(
            adversarial,
            "python -m pytest tests/test_adversarial.py tests/test_w2_worker_e_if12.py "
            "tests/test_audit_w2_worker_f_adversarial.py -x -q",
        )
        # The W2 kill-test files are part of the per-mutant command for
        # every module they cover (audit-w2 decision (c.1)); modules
        # without a prior map entry get one (dedicated file + kill tests).
        calibration = self.runner.test_command_for(["textforensics.calibration"], self.project_root)
        self.assertEqual(
            calibration,
            "python -m pytest tests/test_calibration.py "
            "tests/test_threshold_selection.py "
            "tests/test_audit_w2_worker_f_calibration.py "
            "tests/test_audit_w4_worker_f_calibration.py -x -q",
        )
        benchmark = self.runner.test_command_for(["textforensics.benchmark"], self.project_root)
        self.assertEqual(
            benchmark,
            "python -m pytest tests/test_benchmark.py tests/test_benchmark_fingerprint.py "
            "tests/test_native_assessment.py tests/test_native_verdict_benchmark.py "
            "tests/test_audit_w2_worker_f_benchmark.py -x -q",
        )
        validation = self.runner.test_command_for(["textforensics.validation"], self.project_root)
        self.assertEqual(
            validation,
            "python -m pytest tests/test_validation.py tests/test_audit_w2_worker_a.py::Core02V3Tests "
            "tests/test_audit_w2_worker_f_validation.py -x -q",
        )
        report = self.runner.test_command_for(["textforensics.report"], self.project_root)
        self.assertEqual(
            report,
            "python -m pytest tests/test_report.py tests/test_evidence_assessment.py "
            "tests/test_report_conditions.py::test_invalid_declaration_precedes_detector_execution "
            "tests/test_audit_w2_worker_f_report.py "
            "tests/test_audit_w5_worker_f_report.py -x -q",
        )
        mixed_origin = self.runner.test_command_for(
            ["textforensics.mixed_origin"], self.project_root
        )
        self.assertEqual(
            mixed_origin,
            "python -m pytest tests/test_mixed_origin.py "
            "tests/test_audit_w2_worker_f_mixed_origin.py -x -q",
        )
        schema = self.runner.test_command_for(["textforensics.schema"], self.project_root)
        self.assertEqual(
            schema,
            "python -m pytest tests/test_schema.py tests/test_audit_w2_worker_f_schema.py -x -q",
        )
        standalone_verify = self.runner.test_command_for(
            ["textforensics._standalone_verify"], self.project_root
        )
        self.assertEqual(
            standalone_verify,
            "python -m pytest tests/test_standalone_verify.py "
            "tests/test_audit_w2_worker_f__standalone_verify.py "
            "tests/test_audit_w3_worker_f__standalone_verify.py -x -q",
        )
        probe_metrics = self.runner.test_command_for(
            ["textforensics.probe_metrics"], self.project_root
        )
        self.assertEqual(
            probe_metrics,
            "python -m pytest tests/test_probe_metrics.py tests/test_w2_worker_d.py "
            "tests/test_audit_w2_worker_f_probe_metrics.py -x -q",
        )
        model_card = self.runner.test_command_for(["textforensics.model_card"], self.project_root)
        self.assertEqual(
            model_card,
            "python -m pytest tests/test_model_card.py tests/test_w2_worker_d.py "
            "tests/test_audit_w2_worker_f_model_card.py -x -q",
        )
        result_codec = self.runner.test_command_for(
            ["textforensics.result_codec"], self.project_root
        )
        self.assertEqual(
            result_codec,
            "python -m pytest tests/test_result_codec.py tests/test_w2_worker_d.py "
            "tests/test_audit_w2_worker_f_result_codec.py "
            "tests/test_audit_w3_worker_f_result_codec.py "
            "tests/test_audit_w5_worker_f_result_codec.py -x -q",
        )
        # W3 kill-test files are part of the per-mutant command for the
        # modules they cover (audit-w3): watermarking, ledger and
        # timestamp each get their W3 kill-test file.
        watermarking = self.runner.test_command_for(
            ["textforensics.watermarking"], self.project_root
        )
        self.assertEqual(
            watermarking,
            "python -m pytest tests/test_watermarking.py "
            "tests/test_audit_w3_worker_f_watermarking.py -x -q",
        )
        ledger = self.runner.test_command_for(["textforensics.ledger"], self.project_root)
        self.assertEqual(
            ledger,
            "python -m pytest tests/test_audit_log.py tests/test_audit_w3_worker_f_ledger.py "
            "tests/test_audit_w4_worker_f_ledger.py "
            "tests/test_audit_w6_worker_f_ledger.py -x -q",
        )
        # Ledger deliberately does NOT scope to test_audit_anchor.py:
        # its 9 C08/C09 tests are red by design for W4 (audit-w3).
        # The W4 kill-test files are part of the per-mutant command for
        # the modules they cover (audit-w4-f2): cli, detection_cache,
        # emergency_stop, retry and workspace_integrity each get a new
        # map entry (dedicated file + W4 kill-test file).
        cli = self.runner.test_command_for(["textforensics.cli"], self.project_root)
        self.assertEqual(
            cli,
            "python -m pytest tests/test_cli.py tests/test_native_assessment.py "
            "tests/test_native_verdict_benchmark.py "
            "tests/test_evidence_assessment.py tests/test_audit_w4_worker_f_cli.py "
            "tests/test_audit_w5_worker_f_cli.py -x -q",
        )
        detection_cache = self.runner.test_command_for(
            ["textforensics.detection_cache"], self.project_root
        )
        self.assertEqual(
            detection_cache,
            "python -m pytest tests/test_detection_cache.py "
            "tests/test_audit_w4_worker_f_detection_cache.py -x -q",
        )
        emergency_stop = self.runner.test_command_for(
            ["textforensics.emergency_stop"], self.project_root
        )
        self.assertEqual(
            emergency_stop,
            "python -m pytest tests/test_emergency_stop.py "
            "tests/test_audit_w4_worker_f_emergency_stop.py -x -q",
        )
        retry = self.runner.test_command_for(["textforensics.retry"], self.project_root)
        self.assertEqual(
            retry,
            "python -m pytest tests/test_retry.py tests/test_audit_w4_worker_f_retry.py -x -q",
        )
        workspace_integrity = self.runner.test_command_for(
            ["textforensics.workspace_integrity"], self.project_root
        )
        self.assertEqual(
            workspace_integrity,
            "python -m pytest tests/test_workspace_integrity.py "
            "tests/test_audit_w4_worker_f_workspace_integrity.py -x -q",
        )
        timestamp = self.runner.test_command_for(["textforensics.timestamp"], self.project_root)
        self.assertEqual(
            timestamp,
            "python -m pytest tests/test_timestamp.py "
            "tests/test_audit_w3_worker_c.py "
            "tests/test_audit_w3_worker_f_timestamp.py -x -q",
        )
        bundle = self.runner.test_command_for(["textforensics.bundle"], self.project_root)
        self.assertEqual(
            bundle,
            "python -m pytest tests/test_bundle.py "
            "tests/test_audit_w3_worker_c.py "
            "tests/test_audit_w3_worker_f_bundle.py "
            "tests/test_audit_w6_worker_f_bundle.py -x -q",
        )
        sealing = self.runner.test_command_for(["textforensics.sealing"], self.project_root)
        self.assertEqual(
            sealing,
            "python -m pytest tests/test_sealing.py "
            "tests/test_audit_w3_worker_b.py "
            "tests/test_audit_w3_worker_f_sealing.py -x -q",
        )
        sealed_bundle = self.runner.test_command_for(
            ["textforensics.sealed_bundle"], self.project_root
        )
        self.assertEqual(
            sealed_bundle,
            "python -m pytest tests/test_sealed_bundle.py tests/test_evidence_assessment.py "
            "tests/test_audit_w3_worker_c.py "
            "tests/test_audit_w3_worker_f_sealed_bundle.py "
            "tests/test_audit_w6_worker_f_sealed_bundle.py -x -q",
        )
        semantic = self.runner.test_command_for(["textforensics.semantic"], self.project_root)
        # Datasets gets its entry with the F4 re-proof (audit-w3-f4):
        # the W1 DetectRLX / Core-09 tests in test_w1_worker_d.py and
        # the F4 kill tests are part of the per-mutant command.
        datasets = self.runner.test_command_for(["textforensics.datasets"], self.project_root)
        self.assertEqual(
            datasets,
            "python -m pytest tests/test_datasets.py tests/test_w1_worker_d.py "
            "tests/test_audit_w3_worker_f4_datasets.py "
            "tests/test_audit_w4_worker_f_datasets.py "
            "tests/test_audit_w6_worker_f_datasets.py -x -q",
        )
        self.assertEqual(
            semantic,
            "python -m pytest tests/test_semantic.py tests/test_w2_worker_e_if12.py "
            "tests/test_audit_w2_worker_f_semantic.py -x -q",
        )
        explain = self.runner.test_command_for(["textforensics.explain"], self.project_root)
        self.assertEqual(
            explain,
            "python -m pytest tests/test_explain.py tests/test_w2_worker_e_if19.py "
            "tests/test_audit_w2_worker_f_explain.py -x -q",
        )
        # The W5 kill-test files are part of the per-mutant command for
        # the modules they cover (audit-w5-f): atomic_io,
        # bundle_consistency, diagnostics, mcp_server, ollama,
        # probe_corpus and rich_output each get a new map entry (the
        # files the W5 proof driver ran for the module, plus its W5
        # kill-test file); cli, probe_runs, report and result_codec
        # get their W5 file appended above.
        atomic_io = self.runner.test_command_for(["textforensics.atomic_io"], self.project_root)
        self.assertEqual(
            atomic_io,
            "python -m pytest tests/test_audit_w5_worker_d.py tests/test_model_card.py "
            "tests/test_drift.py tests/test_detector_health.py tests/test_probe_corpus.py "
            "tests/test_result_codec.py tests/test_probe_runs.py "
            "tests/test_audit_w5_worker_f_atomic_io.py -x -q",
        )
        bundle_consistency = self.runner.test_command_for(
            ["textforensics.bundle_consistency"], self.project_root
        )
        self.assertEqual(
            bundle_consistency,
            "python -m pytest tests/test_audit_w5_worker_a.py tests/test_bundle_consistency.py "
            "tests/test_bundle_consistency_properties.py "
            "tests/test_audit_w5_worker_f_bundle_consistency.py -x -q",
        )
        diagnostics = self.runner.test_command_for(["textforensics.diagnostics"], self.project_root)
        self.assertEqual(
            diagnostics,
            "python -m pytest tests/test_diagnostics.py tests/test_w5_worker_c_if17.py "
            "tests/test_audit_w5_worker_f_diagnostics.py -x -q",
        )
        mcp_server = self.runner.test_command_for(["textforensics.mcp_server"], self.project_root)
        self.assertEqual(
            mcp_server,
            "python -m pytest tests/test_emergency_stop.py tests/test_mcp.py "
            "tests/test_w1_consent_stop.py tests/test_w5_worker_c_if16.py "
            "tests/test_audit_w5_worker_f_mcp_server.py -x -q",
        )
        ollama = self.runner.test_command_for(["textforensics.ollama"], self.project_root)
        self.assertEqual(
            ollama,
            "python -m pytest tests/test_audit_w5_worker_b_ollama.py tests/test_casefile_v4.py "
            "tests/test_ollama.py tests/test_w1_ollama_transport.py "
            "tests/test_audit_w5_worker_f_ollama.py -x -q",
        )
        probe_corpus = self.runner.test_command_for(
            ["textforensics.probe_corpus"], self.project_root
        )
        self.assertEqual(
            probe_corpus,
            "python -m pytest tests/test_audit_w5_worker_d.py tests/test_probe_corpus.py "
            "tests/test_audit_w5_worker_f_probe_corpus.py -x -q",
        )
        rich_output = self.runner.test_command_for(["textforensics.rich_output"], self.project_root)
        self.assertEqual(
            rich_output,
            "python -m pytest tests/test_rich_output.py tests/test_w5_worker_c_if18.py "
            "tests/test_audit_w5_worker_f_rich_output.py -x -q",
        )
        # The W6 kill-test files are part of the per-mutant command for
        # the modules they cover (audit-w6-f): detectors gets its W6
        # Worker E file (CC-17) plus its W6 kill-test file, and
        # _build_info gets a new map entry (the files the W6 proof
        # driver ran for it, plus its W6 kill-test file).
        detectors = self.runner.test_command_for(["textforensics.detectors"], self.project_root)
        self.assertEqual(
            detectors,
            "python -m pytest tests/test_detectors.py tests/test_w1_consent_stop.py "
            "tests/test_audit_w6_worker_e.py "
            "tests/test_audit_w6_worker_f_detectors.py -x -q",
        )
        build_info = self.runner.test_command_for(["textforensics._build_info"], self.project_root)
        self.assertEqual(
            build_info,
            "python -m pytest tests/test_audit_w6_b_build_identity.py "
            "tests/test_schema_version.py tests/test_version_extra.py "
            "tests/test_w5_worker_c_if17.py "
            "tests/test_audit_w6_worker_f__build_info.py -x -q",
        )
        # The W7 kill-test files are part of the per-mutant command for
        # the modules they cover (audit-w7-f): dsse and ed25519 each
        # get a new map entry (their W7 kill-test file only).
        dsse = self.runner.test_command_for(["textforensics.dsse"], self.project_root)
        self.assertEqual(
            dsse,
            "python -m pytest tests/test_audit_w7_worker_f_dsse.py -x -q",
        )
        ed25519 = self.runner.test_command_for(["textforensics.ed25519"], self.project_root)
        self.assertEqual(
            ed25519,
            "python -m pytest tests/test_audit_w7_worker_f_ed25519.py -x -q",
        )
        # web_ui.main is deliberately NOT in _MODULE_TEST_FILES: the W5
        # proof driver's command for it needs node-level scoping which
        # the map cannot express, so it still falls back to the full
        # suite (which collects its W5 kill-test file).
        web_ui_main = self.runner.test_command_for(["textforensics.web_ui.main"], self.project_root)
        self.assertEqual(web_ui_main, "python -m pytest tests/ -x -q --tb=short")
        # Observatory is deliberately NOT in _MODULE_TEST_FILES: eight
        # test files import it, so a bare override would narrow coverage;
        # it still falls back to the full suite.
        observatory = self.runner.test_command_for(["textforensics.observatory"], self.project_root)
        self.assertEqual(observatory, "python -m pytest tests/ -x -q --tb=short")
        # A module without a dedicated test file still falls back to the
        # full suite.
        full = self.runner.test_command_for(["textforensics.nonexistent"], self.project_root)
        self.assertEqual(full, "python -m pytest tests/ -x -q --tb=short")

    def test_runner_script_exists(self):
        """Verify mutation runner script exists."""
        self.assertTrue(self.runner_path.exists(), "Runner script not found")
        # On Windows, executable bit check doesn't apply the same way
        # On CI, the file may not have executable bit set due to git checkout
        if sys.platform != "win32":
            is_executable = bool(self.runner_path.stat().st_mode & 0o111)
            if not is_executable:
                # In CI environments, the executable bit may not be preserved
                # Skip this check but log a message instead of warning
                import logging

                logging.getLogger(__name__).info(
                    "Runner script missing executable bit (CI environment)"
                )
            # We don't fail the test if executable bit is missing in CI
            # but we verify the file exists and is readable
            self.assertTrue(self.runner_path.is_file(), "Runner script should be a file")

    def test_runner_help(self):
        """Verify runner script shows help."""
        result = subprocess.run(
            [sys.executable, str(self.runner_path), "--help"],
            capture_output=True,
            text=True,
        )
        self.assertEqual(result.returncode, 0)
        self.assertIn("mutation", result.stdout.lower())
        self.assertIn("diff", result.stdout)
        self.assertIn("full", result.stdout)
        self.assertIn("safety-critical", result.stdout)
        self.assertIn("budget", result.stdout)

    def test_runner_check_results(self):
        """Verify runner can check results."""
        # Create a temporary summary file
        with tempfile.NamedTemporaryFile(mode="w", suffix=".json", delete=False) as f:
            json.dump(
                {"total": 10, "killed": 10, "surviving": 0, "timeout": 0, "error": 0, "skipped": 0},
                f,
            )
            temp_path = f.name

        try:
            result = subprocess.run(
                [sys.executable, str(self.runner_path), "--check-results", temp_path],
                capture_output=True,
                text=True,
            )
            self.assertEqual(result.returncode, 0, f"Check results failed: {result.stderr}")
            self.assertIn("All mutations caught", result.stdout)
        finally:
            Path(temp_path).unlink(missing_ok=True)

    def test_runner_check_results_surviving(self):
        """Verify runner detects surviving mutants."""
        with tempfile.NamedTemporaryFile(mode="w", suffix=".json", delete=False) as f:
            json.dump(
                {"total": 10, "killed": 8, "surviving": 2, "timeout": 0, "error": 0, "skipped": 0},
                f,
            )
            temp_path = f.name

        try:
            result = subprocess.run(
                [sys.executable, str(self.runner_path), "--check-results", temp_path],
                capture_output=True,
                text=True,
            )
            self.assertEqual(result.returncode, 2, "Should return 2 for surviving mutants")
            self.assertIn("surviving mutant", result.stdout.lower())
        finally:
            Path(temp_path).unlink(missing_ok=True)

    def test_runner_check_results_budget_exceeded(self):
        """Verify runner detects budget exceeded (high timeout ratio)."""
        with tempfile.NamedTemporaryFile(mode="w", suffix=".json", delete=False) as f:
            json.dump(
                {
                    "total": 100,
                    "killed": 50,
                    "surviving": 0,
                    "timeout": 20,  # 20% timeout ratio
                    "error": 0,
                    "skipped": 0,
                },
                f,
            )
            temp_path = f.name

        try:
            result = subprocess.run(
                [sys.executable, str(self.runner_path), "--check-results", temp_path],
                capture_output=True,
                text=True,
            )
            self.assertEqual(result.returncode, 3, "Should return 3 for budget exceeded")
        finally:
            Path(temp_path).unlink(missing_ok=True)

    def test_runner_check_results_no_op_passes(self):
        """Verify the legitimate no-op summary passes (defect 5 fix)."""
        with tempfile.NamedTemporaryFile(mode="w", suffix=".json", delete=False) as f:
            json.dump(self.runner._no_op_summary(), f)
            temp_path = f.name

        try:
            result = subprocess.run(
                [sys.executable, str(self.runner_path), "--check-results", temp_path],
                capture_output=True,
                text=True,
            )
            self.assertEqual(result.returncode, 0, f"No-op summary must pass: {result.stdout}")
        finally:
            Path(temp_path).unlink(missing_ok=True)

    def test_unavailable_git_comparison_fails_and_records_error(self):
        with tempfile.TemporaryDirectory() as directory:
            result = subprocess.run(
                [sys.executable, str(self.runner_path), "--base-sha", "missing-ref"],
                cwd=directory,
                capture_output=True,
                text=True,
            )
            self.assertEqual(result.returncode, 1)
            self.assertIn("Could not determine changed modules", result.stderr)
            path = Path(directory) / "mutation-results" / "summary.json"
            summary = json.loads(path.read_text(encoding="utf-8"))
            self.assertEqual(summary["error"], 1)
            self.assertNotIn("skipped_reason", summary)
            self.assertEqual(self.runner.check_results(path), 1)

    def test_no_change_marker_requires_an_empty_successful_comparison(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "summary.json"
            for field in ("error", "pending", "total", "surviving", "stale_baseline_entries"):
                with self.subTest(field=field):
                    value = ["stale"] if field == "stale_baseline_entries" else 1
                    path.write_text(json.dumps({**self.runner._no_op_summary(), field: value}))
                    self.assertEqual(self.runner.check_results(path), 1)

    def test_baseline_sets_the_resumable_timeout_and_honors_an_explicit_limit(self):
        seen = {}

        def invoke(cmd, **kwargs):
            seen[cmd[1]] = tomllib.loads(Path(cmd[2]).read_text())["cosmic-ray"]
            return subprocess.CompletedProcess(cmd, 0, stdout="", stderr="")

        for requested, elapsed, expected in ((None, 34.1, 69), (None, 1.0, 30), (47, 21.3, 47)):
            with (
                self.subTest(requested=requested, elapsed=elapsed),
                tempfile.TemporaryDirectory() as directory,
            ):
                root = Path(directory)
                (root / "tests").mkdir()
                (root / "tests/test_benchmark.py").touch()
                seen.clear()
                with (
                    patch.object(self.runner, "run_command", side_effect=invoke),
                    patch.object(self.runner, "time") as clock,
                    patch.object(self.runner, "_trim_session_to_budget", return_value=(8, 1)),
                    patch.object(self.runner, "_exec_session", return_value=(0, [])),
                ):
                    clock.monotonic.side_effect = (1000.0, 1000.0 + elapsed)
                    code, _ = self.runner.run_cosmic_ray(
                        ["textforensics.benchmark"],
                        root / "missing.toml",
                        "sample",
                        timeout=requested,
                        project_root=root,
                    )
                self.assertEqual(code, 0)
                self.assertEqual(seen["baseline"]["timeout"], requested or 600)
                self.assertEqual(seen["init"]["timeout"], expected)
                self.assertEqual(seen["baseline"]["test-command"], seen["init"]["test-command"])
                config = tomllib.loads((root / "mutation-results/sample.toml").read_text())
                self.assertEqual(config["cosmic-ray"], seen["init"])

    def test_runner_check_results_bare_zero_fails(self):
        """Verify a zero summary WITHOUT the marker still fails (not a vacuous pass)."""
        with tempfile.NamedTemporaryFile(mode="w", suffix=".json", delete=False) as f:
            json.dump(
                {"total": 0, "killed": 0, "surviving": 0, "timeout": 0, "error": 0, "skipped": 0},
                f,
            )
            temp_path = f.name

        try:
            result = subprocess.run(
                [sys.executable, str(self.runner_path), "--check-results", temp_path],
                capture_output=True,
                text=True,
            )
            self.assertEqual(result.returncode, 1, "Bare zero summary must fail")
            self.assertIn("No mutations were run", result.stdout)
        finally:
            Path(temp_path).unlink(missing_ok=True)

    def test_exec_timeout_for_budget_zero_has_no_cap(self):
        """A budget-0 (full) session has no wall-clock exec cap.

        The old hard 3600 s kill died mid-mutant on a ~20 h full session,
        left a mutant baked into the source, and produced no dump and no
        summary. Budget 0 must return None (no subprocess timeout).
        """
        self.assertIsNone(self.runner.exec_timeout_for(0, 30))
        self.assertIsNone(self.runner.exec_timeout_for(0, 30, None))

    def test_exec_timeout_for_budget_scales(self):
        """A budgeted run keeps the old scaled cap."""
        self.assertEqual(self.runner.exec_timeout_for(200, 30), 200 * 45)
        self.assertEqual(self.runner.exec_timeout_for(10, 10), 10 * 25)

    def test_exec_timeout_for_explicit_overrides(self):
        """An explicit --exec-timeout wins; 0 means no cap; negative fails."""
        self.assertEqual(self.runner.exec_timeout_for(0, 30, 120), 120)
        self.assertEqual(self.runner.exec_timeout_for(200, 30, 120), 120)
        self.assertIsNone(self.runner.exec_timeout_for(200, 30, 0))
        with self.assertRaises(ValueError):
            self.runner.exec_timeout_for(200, 30, -5)

    def test_check_results_partial_run_with_pending_fails(self):
        """A summary with pending work items must never pass.

        Even when every completed mutant was killed, unexecuted items are
        not kills: gating on the partial summary would be a vacuous pass.
        The operator must resume the session and gate on the finished run.
        """
        with tempfile.NamedTemporaryFile(mode="w", suffix=".json", delete=False) as f:
            json.dump(
                {
                    "total": 10,
                    "killed": 10,
                    "surviving": 0,
                    "timeout": 0,
                    "error": 0,
                    "skipped": 0,
                    "pending": 5,
                },
                f,
            )
            temp_path = f.name

        try:
            result = subprocess.run(
                [sys.executable, str(self.runner_path), "--check-results", temp_path],
                capture_output=True,
                text=True,
            )
            self.assertEqual(result.returncode, 1, "Partial run must fail")
            self.assertIn("never executed", result.stdout)
        finally:
            Path(temp_path).unlink(missing_ok=True)

    def test_runner_help_documents_resume(self):
        """--help documents the resume procedure (fix/runner-timeout-resume)."""
        result = subprocess.run(
            [sys.executable, str(self.runner_path), "--help"],
            capture_output=True,
            text=True,
        )
        self.assertEqual(result.returncode, 0)
        self.assertIn("--resume", result.stdout)
        self.assertIn("--exec-timeout", result.stdout)
        self.assertIn("git checkout", result.stdout)
        self.assertIn("index.lock", result.stdout)
        self.assertIn("no wall-clock cap", result.stdout.lower())

    def test_exec_session_timeout_dumps_partial_and_returns_error(self):
        """On exec timeout the partial session is dumped, not lost.

        The old path let subprocess.TimeoutExpired propagate as a
        traceback: no dump, no summary, exit by exception. The new path
        dumps the partial session (completed items kept, rest pending),
        appends an exec_timeout error record so the gate fails loudly,
        and returns exit 1.
        """
        from unittest import mock

        killed = {
            "work_item": {"job_id": "a", "mutations": []},
            "result": {"worker_outcome": "normal", "test_outcome": "killed"},
        }
        pending = {"work_item": {"job_id": "b", "mutations": []}, "result": None}
        # Dump JSONL is [work_item, work_result] pairs, not records.
        dump_stdout = (
            json.dumps([killed["work_item"], killed["result"]])
            + "\n"
            + json.dumps([pending["work_item"], None])
            + "\n"
        )

        def fake_run_command(cmd, cwd=None, timeout=None):
            if cmd[1] == "exec":
                raise subprocess.TimeoutExpired(cmd, timeout)
            if cmd[1] == "dump":
                return subprocess.CompletedProcess(cmd, 0, stdout=dump_stdout, stderr="")
            raise AssertionError(f"unexpected command: {cmd}")

        with tempfile.TemporaryDirectory() as tmpdir:
            dump_path = Path(tmpdir) / "sess.json"
            with mock.patch.object(self.runner, "run_command", side_effect=fake_run_command):
                exit_code, records = self.runner._exec_session(
                    Path("cfg.toml"),
                    Path("sess.sqlite"),
                    dump_path,
                    5,
                    "sess",
                    Path("mutation-results/sess.toml"),
                )
            self.assertEqual(exit_code, 1)
            self.assertTrue(dump_path.is_file(), "partial dump must be written")
            self.assertEqual(records[-1].get("error"), "exec_timeout")
            summary = self.runner.parse_results(records)
            self.assertEqual(summary["total"], 1)
            self.assertEqual(summary["killed"], 1)
            self.assertEqual(summary["pending"], 1)
            self.assertEqual(summary["error"], 1)

    def test_dirty_target_modules_parses_porcelain(self):
        """The resume dirty-source guard reads git porcelain correctly.

        A modified tracked module blocks the resume; untracked files and
        files outside src/textforensics/ do not.
        """
        from unittest import mock

        porcelain = (
            " M src/textforensics/trust.py\n"
            "?? src/textforensics/new.py\n"
            " M README.md\n"
            "D  src/textforensics/old.py\n"
        )
        fake = subprocess.CompletedProcess(["git", "status"], 0, stdout=porcelain, stderr="")
        with mock.patch.object(self.runner, "run_command", return_value=fake):
            dirty, error = self.runner._dirty_target_modules(self.project_root)
        self.assertIsNone(error)
        self.assertEqual(dirty, ["src/textforensics/trust.py", "src/textforensics/old.py"])

    def test_parse_dump_records(self):
        """Verify 8.x dump JSONL records parse into killed/survived/pending."""
        records = [
            {
                "work_item": {"job_id": "a", "mutations": []},
                "result": {
                    "worker_outcome": "normal",
                    "test_outcome": "killed",
                    "output": None,
                    "diff": None,
                },
            },
            {
                "work_item": {"job_id": "b", "mutations": []},
                "result": {
                    "worker_outcome": "normal",
                    "test_outcome": "survived",
                    "output": None,
                    "diff": None,
                },
            },
            {
                "work_item": {"job_id": "c", "mutations": []},
                "result": {
                    "worker_outcome": "normal",
                    "test_outcome": "incompetent",
                    "output": None,
                    "diff": None,
                },
            },
            {
                "work_item": {"job_id": "d", "mutations": []},
                "result": {
                    "worker_outcome": "exception",
                    "test_outcome": None,
                    "output": None,
                    "diff": None,
                },
            },
            {"work_item": {"job_id": "e", "mutations": []}, "result": None},
        ]
        summary = self.runner.parse_results(records)
        self.assertEqual(summary["total"], 4)
        self.assertEqual(summary["killed"], 1)
        self.assertEqual(summary["surviving"], 1)
        self.assertEqual(summary["incompetent"], 1)
        self.assertEqual(summary["error"], 1)
        self.assertEqual(summary["pending"], 1)

    def test_diff_mode_no_changes(self):
        """Test diff mode when no relevant modules changed (exit 0 + marker)."""
        result = subprocess.run(
            [sys.executable, str(self.runner_path), "--mode", "diff", "--base-sha", "HEAD"],
            capture_output=True,
            text=True,
            cwd=self.project_root,
            timeout=60,
        )
        self.assertEqual(result.returncode, 0, f"Unexpected exit code: {result.returncode}")
        summary_path = self.project_root / "mutation-results" / "summary.json"
        self.assertTrue(summary_path.exists(), "Diff no-op must write a summary")
        with open(summary_path) as f:
            summary = json.load(f)
        self.assertEqual(summary.get("skipped_reason"), "no-relevant-changes")

    def test_baseline_tests_pass(self):
        """Verify baseline tests pass (required for mutation testing)."""
        result = subprocess.run(
            [sys.executable, "-m", "pytest", "tests/test_benchmark.py", "-x", "-q", "--tb=short"],
            capture_output=True,
            text=True,
            cwd=self.project_root,
            timeout=60,
        )
        self.assertEqual(
            result.returncode, 0, f"Baseline tests failed: {result.stdout}\n{result.stderr}"
        )

    def test_target_modules_importable(self):
        """Verify all target modules can be imported."""
        target_modules = [
            "textforensics.benchmark",
            "textforensics.trust",
            "textforensics.consensus",
            "textforensics.calibration",
            "textforensics.detectors",
            "textforensics.analyzers",
            "textforensics.engine",
            "textforensics.policy",
            "textforensics.casefile",
            "textforensics.execution_policy",
        ]

        # The subprocess resolves imports from this worktree's src/
        # (PYTHONPATH), not from whatever copy of the package the venv
        # happens to have installed: a fresh worktree's new modules
        # (e.g. execution_policy, added by W1) do not exist in the
        # installed copy yet, and the test must verify the code under
        # test, not the installed one.
        import os

        env = {**os.environ, "PYTHONPATH": str(self.project_root / "src")}
        for module in target_modules:
            with self.subTest(module=module):
                result = subprocess.run(
                    [sys.executable, "-c", f"import {module}"],
                    capture_output=True,
                    text=True,
                    cwd=self.project_root,
                    env=env,
                )
                self.assertEqual(
                    result.returncode, 0, f"Failed to import {module}: {result.stderr}"
                )


class EquivalentBaselineTests(unittest.TestCase):
    """Tests for the equivalent-mutant baseline (mutation-baseline.toml).

    The baseline accepts only mutants verified equivalent (see the baseline
    file's header for the proof); the gate still fails on any unexplained
    survivor (exit 2) and on any stale entry (exit 1).
    """

    # Each snapshot covers the sorted, distinct [line, column] pairs for one module.
    # Review coordinate changes against live source before updating a tuple.
    EXPECTED_POSITION_SNAPSHOTS = {
        "textforensics._build_info": (
            32,
            "4b275f69987ec499ebc46d5fbc5e230a3e96dc094e1bf34ce157f2cebe9d2c24",
        ),
        "textforensics._standalone_verify": (
            87,
            "8597937b41242c2a94b66b33a16de593cb64eea192b7628883526c2721979b45",
        ),
        "textforensics.adversarial": (
            21,
            "3f3f107566d41cd17e8aa57e00dd2ea0d9b276be14ff12f7eb2cb284e90fec3b",
        ),
        "textforensics.analyzers": (
            4,
            "1f853c13f00251d2913d6be9e648d74c558246ad80be6e1f95910adf1e8b3f27",
        ),
        "textforensics.atomic_io": (
            6,
            "cbcd7d048a3e9a574f3514ada3a9e33cc7cae5f44380ce8476b478cfdc03d1e8",
        ),
        "textforensics.benchmark": (
            44,
            "e3d0b66b97d10ec5b4a37a508fe75684e19c68cc66ef149cc1c1ddf91b329f53",
        ),
        "textforensics.bundle": (
            13,
            "210f87f58abe5cec9989023473058191886abc0e60e600abedb74e6b7d12e267",
        ),
        "textforensics.bundle_consistency": (
            6,
            "c67b53f9f676e7b88efb519733c07da569ab5ce7162ee36efbb59e7481e55fbb",
        ),
        "textforensics.calibration": (
            105,
            "49e8924770e95d74dec879976f0613f30c247a1c2e17e0b74591680a2369dc1f",
        ),
        "textforensics.casefile": (
            96,
            "e1d38e989000f35fb1cd572947321fe8884f8cafa018cc256dd0069466236cf4",
        ),
        "textforensics.cli": (
            10,
            "2c606439a08981e916e53197b60484f4bea0adf18e81dfa3d63ab72489ed08bc",
        ),
        "textforensics.consensus": (
            26,
            "6ffc4ab59827802940d6a9a8666084ce45073049315963f468630fd70b42f70d",
        ),
        "textforensics.datasets": (
            18,
            "50573963a903908632c4205c0374b946300c771375ea53268560f59230ee5045",
        ),
        "textforensics.detection_cache": (
            21,
            "e646755dbd3c87758feb207d560c973678d3f8742f71b31cd004b8f0f909f867",
        ),
        "textforensics.detectors": (
            23,
            "4e3001d61858f128630bbb98fa308d08c3aca1b96b3f3c0f8c3cca7b1962c0bd",
        ),
        "textforensics.diagnostics": (
            11,
            "db790fe8304398bfec291c01a31b32596553a580e5e7221cb9bcd8ff799b5360",
        ),
        "textforensics.dsse": (
            4,
            "2e7443c391fe78ec2990c85f9029022991f7af3114ffb7fe2733cad6ed50fe42",
        ),
        "textforensics.ed25519": (
            20,
            "1d441ce56c36fec9a69167ed5e65344906f6d8d8f8d505de644ce648ab133c48",
        ),
        "textforensics.emergency_stop": (
            4,
            "a5df67f458716b27d42ce4a181989b8d6730863958ff451f665e15bd8cc0d9b7",
        ),
        "textforensics.engine": (
            8,
            "de54c4f5091daeb9a948ba211085c032d9df99f01a52715bae2864b04b34f2ee",
        ),
        "textforensics.evidence": (
            71,
            "5e6ada119b99bc66d6f79ddf10159f6096d916e4f8f6153617bb608cf21a7df4",
        ),
        "textforensics.execution_policy": (
            24,
            "07be0954cce0ff0715aa9b02759a7e903b93f074a43f2a7a4c063d96b1de6425",
        ),
        "textforensics.explain": (
            12,
            "183b60ac101bb516d34c26021c80c5be09fd7c419dc9f4b0da199c2000b4c6c1",
        ),
        "textforensics.ledger": (
            24,
            "dbc1d006b57696ac476e43f3c8863f9dc443370b028079249b09b81f00cc1837",
        ),
        "textforensics.mixed_origin": (
            11,
            "876cb236b5d6c37bd750475345f2439376d7af91433b081f7acf232f64f0b8d0",
        ),
        "textforensics.model_card": (
            8,
            "e7305ced865fa36126cd7b1978cceb8493fa2a90f902144711bf7a44123e6e0f",
        ),
        "textforensics.observatory": (
            49,
            "d0b5d48a9298f6a36efa773a434dabb436fc710b4db9c62e58e999c9b7c36a21",
        ),
        "textforensics.ollama": (
            3,
            "3b1f679a6212c680d0fb3686ea2c5d0349abd29db127dbb288005bb9ac536d42",
        ),
        "textforensics.policy": (
            60,
            "2b38224b0c600aebf60dcf716049aeab0352d85aa5a9de011f0ae229de782ce3",
        ),
        "textforensics.probe_metrics": (
            62,
            "6ed97a6785c93750189f23880a009d3e099e30483090cd40d4b4d130801af6d6",
        ),
        "textforensics.probe_runs": (
            91,
            "b3ee7a64c4f5b271b69920b59994fd04ffa7199b621117dbbdaaac118d0182c4",
        ),
        "textforensics.report": (
            18,
            "a1cd61248b04925112c9ea2ed175ff0cf1aec4a2e11da718cf7d3d0c325901df",
        ),
        "textforensics.result_codec": (
            24,
            "33ae4461c8987ca965dfbdffc662f5596d9dc16732776d7aa4eabc7da8e0f926",
        ),
        "textforensics.retry": (
            18,
            "7393d01d09fc4f17d784d3801c71050839b98d51099f357e98b4187df09645ae",
        ),
        "textforensics.rich_output": (
            8,
            "54e3cd6aebf0da5693f4e30ca196b4bccc2327320d3730a45053abdb9d996f1c",
        ),
        "textforensics.schema": (
            6,
            "e29f718c88e3b5091e86f95c5d1d04958ac1563b1e3e01de98185cd85b27a190",
        ),
        "textforensics.sealed_bundle": (
            34,
            "6d33c63982da9ce1b4d73fe61c2b659e070b7bd28295da2cdfa9f72a0960426a",
        ),
        "textforensics.sealing": (
            30,
            "45042d1570c7b978fca5f1a410a5681a4fe6904f76bdd7a60e2a4f9ceb9066bd",
        ),
        "textforensics.semantic": (
            48,
            "b43a2b3f86bbeb6a2ca973898db40484b3fda83f82f8f19400a3a7d95538fd74",
        ),
        "textforensics.timestamp": (
            8,
            "8548da7f6d55b83282f35998191ec5f55b1e43adf0345d548f9bdec9a24c1fe1",
        ),
        "textforensics.trust": (
            38,
            "c8e155cf4b0f64734e9e2c27726b1e555e191d9dc7c4ae2fb416c249ca11b93a",
        ),
        "textforensics.validation": (
            27,
            "1b5ffa0d8d7e6241c288d85be5862b1f6fb96e79d0f27d1f02e10baaec9c31b0",
        ),
        "textforensics.verify": (
            32,
            "67f3b5e86f4d6fb1c7dc3b9127bd6fc61e31189b1dbec06b2a788ac46d2dbec1",
        ),
        "textforensics.watermarking": (
            17,
            "75a96718927ca2b4be9e9f03004a422fc778a0bb93239c5f72c39ec2ff578825",
        ),
        "textforensics.web_ui.main": (
            14,
            "3fe296e6122e28f6e38c4a9daa93f2ddb2e57295e54eaa6f4787ad59804b7ed9",
        ),
        "textforensics.workspace_integrity": (
            9,
            "e52273d4bab615de1dbc1620f61110185f284f7d766ff29652bd1ebbb9880ec2",
        ),
    }

    @classmethod
    def setUpClass(cls):
        cls.project_root = Path(__file__).parent.parent
        cls.runner = _load_runner(cls.project_root / "scripts" / "run_mutation.py")
        cls.baseline_path = cls.project_root / "mutation-baseline.toml"
        cls.baseline = cls.runner.load_baseline(cls.baseline_path)
        cls.trust_module_path = str(cls.project_root / "src" / "textforensics" / "trust.py")

    def _record(self, *, operator, occurrence, start_pos, end_pos, outcome, module_path=None):
        return {
            "work_item": {
                "job_id": f"test-{operator}-{occurrence}",
                "mutations": [
                    {
                        "module_path": module_path or self.trust_module_path,
                        "operator_name": operator,
                        "occurrence": occurrence,
                        "start_pos": list(start_pos),
                        "end_pos": list(end_pos),
                        "operator_args": {},
                        "definition_name": "test",
                    }
                ],
            },
            "result": {
                "worker_outcome": "normal",
                "test_outcome": outcome,
                "output": None,
                "diff": None,
            },
        }

    def _record_for_entry(self, entry, outcome):
        return self._record(
            operator=entry["operator"],
            occurrence=entry["occurrence"],
            start_pos=entry["start_pos"],
            end_pos=entry["end_pos"],
            outcome=outcome,
            module_path=str(
                self.project_root / "src" / (entry["module"].replace(".", "/") + ".py")
            ),
        )

    def _check_summary(self, summary):
        """Run --check-results on a summary dict; return the process result."""
        with tempfile.NamedTemporaryFile(mode="w", suffix=".json", delete=False) as f:
            json.dump(summary, f)
            temp_path = f.name
        try:
            return subprocess.run(
                [
                    sys.executable,
                    str(self.project_root / "scripts" / "run_mutation.py"),
                    "--check-results",
                    temp_path,
                ],
                capture_output=True,
                text=True,
            )
        finally:
            Path(temp_path).unlink(missing_ok=True)

    def test_baseline_file_loads_with_6977_entries(self):
        """The baseline has exactly 6977 verified equivalent mutants.

        69 annotation BitOr mutants + 4 unreachable-condition
        NumberReplacer mutants for trust (see the baseline file's header
        for both proofs), plus 78 annotation BitOr mutants + 4
        unobservable-value NumberReplacer mutants for policy (wave 4E),
        plus 21 annotation BitOr mutants (3 Pow + 9 RShift + 9 Sub) +
        10 domain-equivalent mutants + 1 unreachable-condition mutant
        for policy (Phase 5 policy-298, full 506-item session at
        928dbc0; the 40 killable survivors are killed by tests in
        tests/test_enterprise_policy.py, class
        TestPolicyMutationKills298).
        plus 165 annotation BitOr mutants + 4 unobservable-value
        NumberReplacer mutants + 27 domain-equivalent mutants for
        benchmark (Phase 5 survivors wave, full 909-item session at
        8e6ffd1; the 27 baselined 2026-11-08 in the kind wave).
        plus 121 annotation BitOr mutants + 7 runtime mutants (6
        unobservable-value, 1 unreachable-condition) + 11
        domain-equivalent mutants for consensus (mutation-survivors
        wave, full run on 8e6ffd1; the 11 domain-equivalent entries
        were baselined by the kind wave, 2026-11-08).
        plus 5 unobservable-value mutants and 330
        annotation BitOr mutants for calibration (prefix-200 wave and
        full-session remainder wave).
        plus 56 domain-equivalent mutants + 6 ulp-equivalent mutants
        for calibration (Phase 5 mutation-survivors kind wave, full
        1937-item session at 884f590; kinds landed on
        fix/mutation-kinds).
        plus 66 annotation BitOr mutants + 1 domain-equivalent
        mutant for detectors (Phase 2, full 606-item session at
        dd8bd83; the 1 domain-equivalent entry is the
        normalize_prediction IsNot_Is no-op guard, baselined on
        fix/mutation-p2-detectors).
        plus 4 domain-equivalent mutants for analyzers (Phase 5
        mutation-survivors wave 2, full 516-item session at dd8bd83;
        the 4 baselined 2026-11-08 on fix/mutation-p2-analyzers).
        plus the W3 re-proof appends (audit-w3-f, 2026-11-13,
        647 entries: watermarking 98, ledger 11, result_codec 2,
        timestamp 18, bundle 67, casefile 33, sealing 75, verify
        86, sealed_bundle 149, _standalone_verify 108) on top of
        the F2 refresh (4362 -> 4315, 47 entries dropped), taking
        the baseline 4315 -> 4962 with 0 unexplained and 0 stale.
        plus 4 unobservable-value NumberReplacer mutants + 1
        domain-equivalent ReplaceFalseWithTrue mutant for engine
        (Phase 5 survivors wave 2, full 322-item session at dd8bd83;
        the 5 baselined 2026-11-08 in the kind wave).
        plus 649 arg + 22 return annotation BitOr mutants + 25
        domain-equivalent mutants + 6 unobservable-value mutants
        for casefile (Phase 2, re-derived 2026-11-09 against main
        e75a773: the Phase-1 full-session dump was lost when its
        worktree was deleted, so the 671 annotation survivors were
        re-derived structurally from the 2118-item work list with
        the runner's own annotation machinery — 61 positions (59
        arg + 2 return) x 11 operators — and each entry re-validated
        with validate_baseline_entry; the 117 runtime survivors
        (25 domain + 6 unobservable + 86 gaps) were re-derived by
        hand-applying each candidate's exact diff against the 154
        committed kill tests, and each of the 31 baselined entries
        carries a hand-applied differential probe with 0 diffs.
        The one fluke is included: BitOr_BitXor occurrence 32 at
        L1277:25 was recorded KILLED in the lost dump only because
        /tmp filled up (Errno 28) — it is an equivalent annotation
        survivor like the other 10 mutants at that position. One
        annotation `|` generates NO mutant and is NOT a missing
        survivor: L1648:19 (`temp_path: str | None = None`, an
        AnnAssign in `write_case_file`) — cosmic-ray 8.7.0
        deliberately skips a `|` in an assignment annotation.
        Match keys include occurrence: two entries share the
        (module, operator, start_pos, end_pos) of L628:76 and differ
        only by occurrence (50 vs 51) — renumbered from L553:76 /
        44 vs 45 by the W1 refresh (see below).
        W1 (audit-w1, head 0da6013): the audit's source changes
        shifted line positions in trust, policy, detectors and
        casefile, so 956 entries were re-derived onto the new
        positions (line-text anchoring; 191 occurrences renumbered,
        12 entries in changed functions hand-re-verified with
        differential batteries, 0 stale afterwards) and their ids
        renamed to the current occurrence (the refresh had left ids
        at the old occurrence, which collided with the new W1
        annotation mutants). The W1 proof then ran the 1285 new /
        changed-code mutants (516 execution_policy + 161 policy +
        207 detectors + 107 trust + 294 casefile): 840 killed,
        445 survived; 297 survivors are baselined here (281
        annotation BitOr + 16 domain-equivalent: 11 Mul_Div
        keyword-only markers, 4 CompletenessAccounting comparisons
        and 1 detectors post-call gate, the last 5 verified by
        differential probe). The other 148 survivors were PROVEN
        killable by new tests (148/148 probe kills) and are NOT
        baselined — they stay unexplained pending the coordinator's
        decision on the follow-up tests. Per-module W1 additions:
        execution_policy 175 (165 annotation + 10 domain, new
        module), policy +57 (55 annotation + 2 domain), detectors
        +47 (44 annotation + 3 domain), trust +18 (17 annotation +
        1 domain), casefile +0 (no new equivalents; its 294 new
        mutants were 291 killed / 3 proven killable).
        W2 (audit-w2, head 739efc0): the audit's source changes
        shifted lines in calibration.py, benchmark.py, casefile.py,
        policy.py and trust.py and added new mutation points, so all
        1425 stale entries were re-derived from the live cosmic-ray
        enumeration on that head by line-text-anchored matching
        (identical source line + columns + enclosing function +
        annotation text), never by blind line shifting; 1399 entries
        were refreshed, 26 were DROPPED (22 policy `date | None`
        annotation entries whose annotation W2 changed to
        `date | datetime | None`, and 4 entries whose recorded
        equivalence W2 broke — calibration ReplaceFalseWithTrue:24
        and trust NumberReplacer:48/50/51, all proven killable by
        differential probe), and 737 ids were renamed to the current
        occurrence. The W2 proof then ran the 10,983-item proof set
        over the 20 W2-changed modules and appended 2179 new entries
        (1976 annotation BitOr + 203 domain-equivalent), taking the
        baseline 1994 -> 1968 -> 4147. The 2288 remaining
        new/changed-code mutants were proven killable (1154 in the
        first reprove) and are NOT baselined.
        F2 (audit-w2-f2, 2026-11-11): the re-proof of the 1134
        first-reprove survivors against the Batch 6c-strengthened
        kill tests killed 891 and left 243; the 29 killable survivors
        were killed by Batch 6d follow-up tests (29/29 disk-verified
        DISTINGUISHED, then 29/29 KILLED in the re-proof), and the
        214 proven-equivalent survivors were appended here (208
        domain-equivalent + 6 unobservable-value, each with a
        source-verified reason), taking the baseline 4147 -> 4361
        with 0 unexplained.
        W2 defect fix (audit-w2-fix, 2026-11-12): the parent-caught
        duplicate InferenceIdentity / DisjointnessProof types were
        unified into evidence.py and sample-only proofs were refused
        for held-out support, shifting lines in evidence.py,
        calibration.py and benchmark.py. The first position refresh
        (line-text-anchored zip) mispaired 103 runtime entries in
        unchanged functions — false-OK entries and killed sites shift
        the zip by whole sites, which validation cannot see because
        the fingerprint pins the whole enclosing function — so the
        baseline was re-derived a second time from the F2 baseline
        by pairing live SITES F2<->current (function-start shift;
        occurrence order within a site): 421 entries corrected (98
        occurrence changes), 15 entries dropped (3 benchmark
        DisjointnessProof.__post_init__ + 12 runtime entries in the
        changed functions), taking the baseline 4361 -> 4346 with 0
        stale. The targeted cosmic-ray proof over the 683 live
        mutants in the 9 changed functions then killed 546 (535 by
        the owning F probes / DefectFixTypesTests / module test
        classes, 11 by the DefectFixKillTests follow-ups), left 121
        survivors already covered by existing annotation entries,
        and proved 16 equivalent with closed-domain reasons appended
        here, taking the baseline 4346 -> 4362 with 0 unexplained.
        The W3 F2 refresh then dropped 47 entries (4362 -> 4315)
        and the W3 F3 re-proof appends added 647 (4315 -> 4962).
        The W3 F4 refresh re-derived 204 entries on the rebased head
        f856cd0 (0 dropped) and the F4 datasets re-proof append added
        31 (4962 -> 4993). The W4 refresh re-derived 1292 entries on
        the audit-w4 head 85d75d9 and dropped 42 (4993 -> 4951), and
        the W4 F2 re-proof append added 1210 (4951 -> 6161): 1001
        postponed-evaluation annotations + 209 runtime equivalents
        across the 11 W4 modules, hand re-proved mutant by mutant
        with 0 gaps and 0 unexplained. The W5 refresh re-derived
        1097 entries on the audit-w5 head 068ecf8 and dropped 45
        (6161 -> 6116), and the W5 F re-proof append added 464
        (6116 -> 6580): 376 postponed-evaluation annotations + 88
        runtime equivalents across the 14 W5 modules, hand
        re-proved mutant by mutant with 0 gaps and 0 unexplained.
        The W6 refresh re-derived 1616 entries on the audit-w6 head
        5db75e1 and dropped 5 (6580 -> 6575), and the W6 F re-proof
        append added 363 (6575 -> 6938): 330 postponed-evaluation
        annotations + 33 runtime equivalents across the 9 W6 modules,
        hand re-proved mutant by mutant with 0 gaps and 0 unexplained.
        The parent then dropped the read_sample_cache NotEq_IsNot
        twin (6938 -> 6937): its W4 justification was the same wrong
        identity argument as the write_sample_cache occ 6 entry, and
        the mutant is killed by
        tests/test_audit_w6_worker_f_datasets.py.
        The W7 F re-proof append added 73 (6937 -> 7010): 44
        postponed-evaluation annotations + 29 runtime equivalents
        across the 2 CC-18 modules (dsse + ed25519), hand
        re-proved mutant by mutant with 0 gaps and 0 unexplained.
        The CI-FIX-3 refresh re-anchored 154 probe_metrics entries
        on head 8446546 (Worker B's depth bound; 0 dropped, 73 ids
        renumbered) and appended 24 proven-equivalent entries
        (7010 -> 7034): 22 postponed-evaluation annotation `|`s in
        _check_json_nesting_depth and 2 `*,` -> `/` Mul_Div markers,
        survivors of the 164-item new-mutant proof run (117 killed,
        23 killed by new kill tests in tests/test_probe_metrics.py,
        0 unexplained, 0 incompetent).
        (The refresh also exposed 2 _metrics guard entries whose old
        position was re-occupied by a different-occurrence live mutant;
        their positions were corrected to the live (105, 32) sites —
        see hidden_files/audit-w6-f-proof-state.md section 5.)
        The web history refactor removed the redundant total-byte product
        and its single equivalent mutant (7034 -> 7033). Shared atomic
        writes removed the redundant calibration mkdir and its equivalent
        mutant (7033 -> 7032).
        Shared localization output removed a duplicate JSON encoder option
        and the separate Rich unified-style comparison (7032 -> 7030).
        The drift terminal report removed two fallback expressions for fields
        that drift reports cannot contain (7030 -> 7028).
        Sample overlap proofs hash the parsed bytes and no longer need
        two separate file-read exception handlers (7028 -> 7026).
        Terminal reports read the parsed Rich flags directly and retire
        two unused fallback values (7026 -> 7024). Detector health output now
        shares the same Rich fallback (7024 -> 7023). Four WebSocket error-path
        mutations are now distinguished by the invalid-then-valid stream (7023 -> 7019).
        Passing text by keyword distinguishes two public semantic signatures (7019 -> 7017).
        Inferring one legacy detector/version pair retires two redundant comparisons (7017 -> 7015).
        Shared FPR observation aggregation removes two duplicate checks (7015 -> 7013).
        The compact split reader removes one group-key JSON sort flag (7013 -> 7012).
        Reusing the archive reader removes six redundant format and size sites (7012 -> 7006).
        The shared score histogram removes 23 sites from the two former histogram paths.
        Building health snapshots with the computed score removes two placeholder mutations.
        The result decoder checks migration output and retires its redundant pre-migration handler.
        Sharing native score bounds retires one manifest-only equivalent range check.
        """
        self.assertEqual(self.baseline["version"], 1)
        self.assertEqual(self.baseline["source_run"], "42393966895")
        self.assertEqual(self.baseline["source_commit"], "153b5ab")
        entries = self.baseline["entries"]
        self.assertEqual(len(entries), 6977)
        self.assertEqual(len({e["id"] for e in entries}), 6977, "entry ids must be unique")
        keys = {
            (
                e["module"],
                e["operator"],
                tuple(e["start_pos"]),
                tuple(e["end_pos"]),
                e["occurrence"],
            )
            for e in entries
        }
        self.assertEqual(len(keys), 6977, "match keys must be unique")
        from collections import Counter

        self.assertEqual(
            Counter(e["operator"] for e in entries),
            {
                "core/AddNot": 13,
                "core/ExceptionReplacer": 20,
                "core/NumberReplacer": 209,
                "core/ReplaceAndWithOr": 12,
                "core/ReplaceBinaryOperator_Add_BitOr": 14,
                "core/ReplaceBinaryOperator_Add_BitXor": 4,
                "core/ReplaceBinaryOperator_Add_FloorDiv": 1,
                "core/ReplaceBinaryOperator_Add_LShift": 12,
                "core/ReplaceBinaryOperator_Add_Mul": 1,
                "core/ReplaceBinaryOperator_Add_Pow": 1,
                "core/ReplaceBinaryOperator_BitAnd_Mod": 1,
                "core/ReplaceBinaryOperator_BitOr_Add": 539,
                "core/ReplaceBinaryOperator_BitOr_BitAnd": 541,
                "core/ReplaceBinaryOperator_BitOr_BitXor": 548,
                "core/ReplaceBinaryOperator_BitOr_Div": 541,
                "core/ReplaceBinaryOperator_BitOr_FloorDiv": 544,
                "core/ReplaceBinaryOperator_BitOr_LShift": 539,
                "core/ReplaceBinaryOperator_BitOr_Mod": 540,
                "core/ReplaceBinaryOperator_BitOr_Mul": 540,
                "core/ReplaceBinaryOperator_BitOr_Pow": 540,
                "core/ReplaceBinaryOperator_BitOr_RShift": 541,
                "core/ReplaceBinaryOperator_BitOr_Sub": 541,
                "core/ReplaceBinaryOperator_Div_Add": 1,
                "core/ReplaceBinaryOperator_Div_BitAnd": 1,
                "core/ReplaceBinaryOperator_Div_BitOr": 1,
                "core/ReplaceBinaryOperator_Div_BitXor": 1,
                "core/ReplaceBinaryOperator_Div_FloorDiv": 1,
                "core/ReplaceBinaryOperator_Div_LShift": 1,
                "core/ReplaceBinaryOperator_Div_Mod": 1,
                "core/ReplaceBinaryOperator_Div_Mul": 1,
                "core/ReplaceBinaryOperator_Div_Pow": 1,
                "core/ReplaceBinaryOperator_Div_RShift": 1,
                "core/ReplaceBinaryOperator_Div_Sub": 1,
                "core/ReplaceBinaryOperator_FloorDiv_Add": 1,
                "core/ReplaceBinaryOperator_FloorDiv_BitAnd": 1,
                "core/ReplaceBinaryOperator_FloorDiv_BitOr": 1,
                "core/ReplaceBinaryOperator_FloorDiv_BitXor": 1,
                "core/ReplaceBinaryOperator_FloorDiv_LShift": 1,
                "core/ReplaceBinaryOperator_FloorDiv_Mod": 1,
                "core/ReplaceBinaryOperator_FloorDiv_Mul": 1,
                "core/ReplaceBinaryOperator_FloorDiv_Pow": 1,
                "core/ReplaceBinaryOperator_FloorDiv_RShift": 1,
                "core/ReplaceBinaryOperator_FloorDiv_Sub": 1,
                "core/ReplaceBinaryOperator_Mod_Add": 4,
                "core/ReplaceBinaryOperator_Mod_Sub": 4,
                "core/ReplaceBinaryOperator_Mul_Add": 2,
                "core/ReplaceBinaryOperator_Mul_BitAnd": 2,
                "core/ReplaceBinaryOperator_Mul_BitOr": 2,
                "core/ReplaceBinaryOperator_Mul_BitXor": 1,
                "core/ReplaceBinaryOperator_Mul_Div": 71,
                "core/ReplaceBinaryOperator_Mul_FloorDiv": 3,
                "core/ReplaceBinaryOperator_Mul_Mod": 1,
                "core/ReplaceBinaryOperator_Mul_RShift": 1,
                "core/ReplaceBinaryOperator_Mul_Sub": 1,
                "core/ReplaceBinaryOperator_Sub_Add": 3,
                "core/ReplaceBinaryOperator_Sub_BitAnd": 1,
                "core/ReplaceBinaryOperator_Sub_BitOr": 3,
                "core/ReplaceBinaryOperator_Sub_BitXor": 7,
                "core/ReplaceBinaryOperator_Sub_Div": 2,
                "core/ReplaceBinaryOperator_Sub_FloorDiv": 3,
                "core/ReplaceBinaryOperator_Sub_LShift": 2,
                "core/ReplaceBinaryOperator_Sub_Mod": 1,
                "core/ReplaceBinaryOperator_Sub_Mul": 3,
                "core/ReplaceBinaryOperator_Sub_Pow": 3,
                "core/ReplaceBinaryOperator_Sub_RShift": 3,
                "core/ReplaceBreakWithContinue": 4,
                "core/ReplaceComparisonOperator_Eq_Gt": 2,
                "core/ReplaceComparisonOperator_Eq_GtE": 113,
                "core/ReplaceComparisonOperator_Eq_Is": 32,
                "core/ReplaceComparisonOperator_Eq_IsNot": 5,
                "core/ReplaceComparisonOperator_Eq_Lt": 8,
                "core/ReplaceComparisonOperator_Eq_LtE": 134,
                "core/ReplaceComparisonOperator_Eq_NotEq": 1,
                "core/ReplaceComparisonOperator_GtE_Eq": 8,
                "core/ReplaceComparisonOperator_GtE_Gt": 8,
                "core/ReplaceComparisonOperator_GtE_Is": 2,
                "core/ReplaceComparisonOperator_GtE_IsNot": 1,
                "core/ReplaceComparisonOperator_GtE_Lt": 3,
                "core/ReplaceComparisonOperator_GtE_LtE": 4,
                "core/ReplaceComparisonOperator_GtE_NotEq": 4,
                "core/ReplaceComparisonOperator_Gt_GtE": 15,
                "core/ReplaceComparisonOperator_Gt_Is": 6,
                "core/ReplaceComparisonOperator_Gt_NotEq": 27,
                "core/ReplaceComparisonOperator_IsNot_Is": 2,
                "core/ReplaceComparisonOperator_IsNot_NotEq": 1,
                "core/ReplaceComparisonOperator_Is_Eq": 6,
                "core/ReplaceComparisonOperator_Is_IsNot": 1,
                "core/ReplaceComparisonOperator_Is_LtE": 1,
                "core/ReplaceComparisonOperator_LtE_Eq": 4,
                "core/ReplaceComparisonOperator_LtE_Lt": 3,
                "core/ReplaceComparisonOperator_Lt_Eq": 1,
                "core/ReplaceComparisonOperator_Lt_Gt": 3,
                "core/ReplaceComparisonOperator_Lt_Is": 1,
                "core/ReplaceComparisonOperator_Lt_IsNot": 3,
                "core/ReplaceComparisonOperator_Lt_LtE": 4,
                "core/ReplaceComparisonOperator_Lt_NotEq": 11,
                "core/ReplaceComparisonOperator_NotEq_Eq": 2,
                "core/ReplaceComparisonOperator_NotEq_Gt": 31,
                "core/ReplaceComparisonOperator_NotEq_GtE": 2,
                "core/ReplaceComparisonOperator_NotEq_Is": 1,
                "core/ReplaceComparisonOperator_NotEq_IsNot": 17,
                "core/ReplaceComparisonOperator_NotEq_Lt": 33,
                "core/ReplaceComparisonOperator_NotEq_LtE": 4,
                "core/ReplaceContinueWithBreak": 7,
                "core/ReplaceFalseWithTrue": 21,
                "core/ReplaceOrWithAnd": 11,
                "core/ReplaceTrueWithFalse": 29,
                "core/ReplaceUnaryOperator_Delete_Not": 2,
                "core/ReplaceUnaryOperator_Delete_USub": 3,
                "core/ReplaceUnaryOperator_USub_Invert": 2,
                "core/ReplaceUnaryOperator_USub_Not": 3,
                "core/ReplaceUnaryOperator_USub_UAdd": 3,
                "core/ZeroIterationForLoop": 2,
            },
        )
        positions_by_module = {}
        for entry in entries:
            positions_by_module.setdefault(entry["module"], set()).add(tuple(entry["start_pos"]))
        self.assertEqual(positions_by_module.keys(), self.EXPECTED_POSITION_SNAPSHOTS.keys())
        for module, positions in sorted(positions_by_module.items()):
            with self.subTest(module=module):
                encoded = json.dumps(sorted(positions), separators=(",", ":")).encode("ascii")
                snapshot = (len(positions), hashlib.sha256(encoded).hexdigest())
                self.assertEqual(snapshot, self.EXPECTED_POSITION_SNAPSHOTS[module])
        for entry in entries:
            self.assertIn(
                entry["module"],
                {
                    "textforensics._build_info",
                    "textforensics._standalone_verify",
                    "textforensics.adversarial",
                    "textforensics.analyzers",
                    "textforensics.atomic_io",
                    "textforensics.benchmark",
                    "textforensics.bundle",
                    "textforensics.bundle_consistency",
                    "textforensics.calibration",
                    "textforensics.casefile",
                    "textforensics.cli",
                    "textforensics.consensus",
                    "textforensics.datasets",
                    "textforensics.detection_cache",
                    "textforensics.detectors",
                    "textforensics.diagnostics",
                    "textforensics.dsse",
                    "textforensics.ed25519",
                    "textforensics.emergency_stop",
                    "textforensics.engine",
                    "textforensics.evidence",
                    "textforensics.execution_policy",
                    "textforensics.explain",
                    "textforensics.ledger",
                    "textforensics.mixed_origin",
                    "textforensics.model_card",
                    "textforensics.observatory",
                    "textforensics.ollama",
                    "textforensics.policy",
                    "textforensics.probe_metrics",
                    "textforensics.probe_runs",
                    "textforensics.report",
                    "textforensics.result_codec",
                    "textforensics.retry",
                    "textforensics.rich_output",
                    "textforensics.schema",
                    "textforensics.sealed_bundle",
                    "textforensics.sealing",
                    "textforensics.semantic",
                    "textforensics.timestamp",
                    "textforensics.trust",
                    "textforensics.validation",
                    "textforensics.verify",
                    "textforensics.watermarking",
                    "textforensics.web_ui.main",
                    "textforensics.workspace_integrity",
                },
            )
            self.assertTrue(entry["reason"], f"entry {entry['id']} needs a reason")
            self.assertIn(entry["function"], entry["reason"])
            if entry["kind"] in self.runner.BASELINE_ANNOTATION_KINDS:
                self.assertIn(entry["annotation"], entry["reason"])
            else:
                self.assertIn(
                    entry["kind"],
                    {
                        "unreachable-condition",
                        "unobservable-value",
                        "domain-equivalent",
                        "ulp-equivalent",
                    },
                )
                self.assertIn(entry["source_text"], entry["reason"])
                self.assertEqual(len(entry["source_fingerprint"]), 64)

    def test_runtime_entries(self):
        """The 1041 runtime entries carry their equivalence proofs."""
        runtime = [
            e for e in self.baseline["entries"] if e["kind"] in self.runner.BASELINE_RUNTIME_KINDS
        ]
        self.assertEqual(len(runtime), 1041)
        unreachable = [e for e in runtime if e["kind"] == "unreachable-condition"]
        self.assertEqual(len(unreachable), 22)
        by_id = {e["id"]: e for e in runtime}
        self.assertEqual(
            {e["occurrence"] for e in unreachable},
            {0, 1, 2, 3, 4, 6, 7, 13, 14, 15, 16, 57},
            "occurrences must match the W2 refresh plus the W3 sealing "
            "platform-gated entries (the W1 set was {12, 45, 48, 50, 51, "
            "95}; the trust entries 48/50/51 were DROPPED in the W2 "
            "refresh because W2 broke their recorded equivalence — see "
            "the baseline header note — and 12 was renumbered to 15 by "
            "the same refresh: it is the PolicyRevisionFloor."
            "_atomic_write_bytes missing_ok entry; the 16 sealing "
            "entries (occurrences 1, 2, 6, 7, 13, 14, 15, 16) are the "
            "Windows-only _restrict_to_owner_windows conditions, "
            "unreachable on POSIX — see the W3 sealing reasons; the W3 "
            "F4 refresh renumbered the sealing AddNot chain 12/13/14/15 "
            "-> 13/14/15/16 because the iterative "
            "find_forbidden_raw_text_keys added one AddNot mutant); the "
            "4 W4 detection_cache entries (occurrences 0, 1, 3, 4) are "
            "the unreachable loop-guard breaks/continues: the "
            "_ensure_capacity/_load_from_disk max-entries and size "
            "loops are entered only with a non-empty cache, so their "
            "`if not ...: break` guards never fire, and the "
            "invalidate detector-index loop never sees a None entry "
            "by the index/cache invariant — see the W4 "
            "detection_cache reasons",
        )
        # The two entries that shared L628:76 (occurrences 50 and 51)
        # are gone: they were among the trust entries dropped in the
        # W2 refresh, so no unreachable-condition entry sits there now.
        at_628_76 = [e for e in unreachable if tuple(e["start_pos"]) == (628, 76)]
        self.assertEqual(len(at_628_76), 0)
        self.assertEqual(
            by_id["textforensics.trust:core/NumberReplacer:45"]["function"],
            "build_trust_map",
        )
        self.assertEqual(by_id["textforensics.trust:core/NumberReplacer:45"]["source_text"], "0")
        unobservable = [e for e in runtime if e["kind"] == "unobservable-value"]
        self.assertEqual(len(unobservable), 216)
        self.assertEqual(
            {e["occurrence"] for e in unobservable},
            {
                0,
                1,
                2,
                3,
                4,
                5,
                6,
                7,
                8,
                9,
                10,
                11,
                12,
                13,
                14,
                15,
                16,
                17,
                18,
                19,
                20,
                21,
                22,
                23,
                24,
                25,
                26,
                27,
                28,
                29,
                30,
                31,
                32,
                33,
                34,
                35,
                36,
                37,
                38,
                42,
                51,
                52,
                54,
                55,
                56,
                57,
                58,
                59,
                60,
                62,
                63,
                64,
                65,
                73,
                93,
                100,
                101,
                103,
                105,
                130,
                172,
                190,
                191,
                214,
                215,
                510,
                511,
                548,
                549,
                550,
                551,
                554,
                555,
            },
            "occurrences must match the W2 refresh + W2 proof + F2 "
            "re-proof append + W2 defect-fix repair + W3 re-proof "
            "appends + W4 refresh + W4 re-proof append (the W1 set was "
            "{0, 1, 2, 3, 4, 8, 9, 10, 19, 22, 23, 24, 25, 27, 36, 37, "
            "38, 48, 64, 65, 81, 95, 118}; W2 renumbered the calibration "
            "_coerce_label entries 9 -> 11 and 118 -> 128 and the "
            "casefile entry 48 -> 50, dropped the trust 95 entry, and "
            "added 80/81 (probe_runs abstention n), 105 (casefile), "
            "172/173 (probe_metrics holm_adjusted) and 486/487 "
            "(_standalone_verify exit_code); the defect-fix repair "
            "renumbered the calibration _coerce_label "
            "ReplaceFalseWithTrue entry 11 -> 12, because the "
            "unification added a False literal earlier in the "
            "function; the W3 appends added the sealing "
            "platform-gated values, the verify/sealed_bundle/"
            "_standalone_verify unobservable values, and the "
            "casefile/sealing/verify NumberReplacer sites; the W4 "
            "append added 62 (detection_cache), 94/95 (ledger "
            "DIRECTORY_HASH_VERSION), 127 (cli) and 230-251 plus "
            "312/313 (observatory NumberReplacer values); the W5 refresh "
            "dropped the cli 127 entry and the W5 re-proof append "
            "added 52/53/55 (web_ui.main query_history), 83 (cli "
            "_run) and 129 (web_ui.main websocket_analyze); the W6 refresh "
            "dropped 4 domain-equivalent entries (3 benchmark "
            "sort_keys + 1 datasets write_sample_cache IsNot) and 1 "
            "unobservable-value entry (casefile allow_nan), and the "
            "W6 re-proof append added 26 unobservable-value entries "
            "(20 _build_info, 3 benchmark sort_keys re-proven as "
            "unobservable, 1 casefile allow_nan, 1 ledger "
            "save_to_file, 1 detectors TYPE_CHECKING — occ 99 is "
            "the only new occurrence); the W7 F re-proof append added 11 "
            "unobservable-value entries (1 dsse _b64decode_strict "
            "validate flag, 2 _x_recover %, 1 _scalar_mult [2:], 2 "
            "sign challenge %, 5 verify length-guard/or); extracting localize "
            "moved the CLI scan AddNot occurrence from 118 to 134, and "
            "extracting report and checking input paths moved it to 140, "
            "extracting drift moved it to 145, and choosing its registry moved "
            "it to 148. Source-group and paired diagnostic dispatch moved it to 150. "
            "Paired diagnostic replay moved it to 151, applying a study plan to 157, "
            "loading a registered slice to 162, and writing a held-out "
            "threshold evaluation moved it to 166. Explicit historical "
            "registry snapshots moved it to 168, corpus preflight to 169, "
            "and export preflight to 174. Scanning the default cache moved it to 172. "
            "Reusing the build identity "
            "in probe runs moved the abstention sites from 80/81 to 76/77. "
            "Sharing score scale validation moved them to 92/93. "
            "Sharing the alert rule moved them to 94/95, and using integer "
            "KS ranks moved the probe-metric sites from 192/193 to 190/191. "
            "Keeping the measured confidence bounds moved the abstention sites to 96/97. "
            "Sharing the elapsed time calculation moved them to 100/101 and the "
            "timestamp parsing diagnostic to 40. Counting distinct clean "
            "observations and ordering registry updates moved the diagnostic to 42. "
            "Dataset integer count validation moved its two number sites "
            "from 210/211 to 214/215.)",
        )
        self.assertEqual(
            {e["function"] for e in unobservable},
            {
                "<module>",
                "CalibrationChain.save_to_file",
                "CalibrationCurve._validate_parameters",
                "CapabilityPolicyEngine.evaluate",
                "DatasetReference.from_dict",
                "ResultCodec._iter_encode_chunks",
                "_ChunkedReader.read",
                "_analyze_text_internal",
                "_b64decode_strict",
                "_coerce_label",
                "_compare_scores",
                "_compute_content_hash",
                "_compute_contract_info",
                "_compute_sample_hashes",
                "_disagreement",
                "_family_vote",
                "_get_api_version",
                "_get_format_versions",
                "_get_source_commit",
                "_git_toplevel",
                "_load_enterprise_policy_schema",
                "_register_capability",
                "_restrict_to_owner_windows",
                "_run",
                "_run_localize",
                "_scalar_mult",
                "_slice_metrics",
                "_validate_entry_dict",
                "_verify_timestamp_token",
                "_x_recover",
                "build_agreement_matrix",
                "build_forensic_bundle",
                "check_bundle_consistency",
                "cohens_kappa",
                "create_web_app.query_history",
                "dataset_sha256",
                "holm_adjusted",
                "iter_detectrl_x_rows",
                "percent_agreement",
                "perform_probe_run",
                "print_diff",
                "replay_case_file",
                "save_run",
                "save_sealing_key",
                "sign",
                "verify",
                "verify_bundle_bytes",
                "verify_case_file_combined",
                "verify_sealed_bundle",
                "write_case_file",
            },
        )
        self.assertEqual(
            {e["source_text"] for e in unobservable},
            {
                "!=",
                '"benchmark" in line.lower() and "schema" in line.lower()',
                '"calibration" in line.lower() and "schema" in line.lower()',
                "%",
                "+",
                "-",
                "//",
                "0",
                "0.0",
                "0x00000004",
                "0x0008",
                "0x10000000",
                "0x80000000",
                "1",
                "1.0",
                "10",
                "1024",
                "2",
                "4",
                "50",
                "<",
                "==",
                ">",
                ">=",
                "False",
                "IndexError",
                "OSError",
                "RecursionError",
                "SealedBundleError",
                "TYPE_CHECKING",
                "True",
                "ValueError",
                "_DerError",
                "and",
                "content.splitlines()",
                "engineering_toml.exists()",
                'hasattr(args, "deterministic") and args.deterministic',
                "infos",
                "is",
                "is not",
                "or",
                "root is None",
                "source_root is not None",
                "tail",
                "|",
            },
        )
        # The two lru_cache entries share one position and function.
        # (W2 moved the decorator L668:19 -> L821:19; W4 moved it
        # L821:19 -> L955:19 and renumbered the pair 22/23 -> 12/13;
        # CI-FIX-2 moved it L955:19 -> L977:19, occurrences unchanged.)
        at_1022_19 = [e for e in unobservable if tuple(e["start_pos"]) == (1022, 19)]
        self.assertEqual(len(at_1022_19), 2)
        self.assertEqual({e["occurrence"] for e in at_1022_19}, {12, 13})
        self.assertEqual(len({e["source_fingerprint"] for e in at_1022_19}), 1)
        # The seven benchmark unobservable entries: the four chunk-size
        # entries share one function (dataset_sha256) across two positions,
        # plus the three sort_keys entries in _compute_content_hash /
        # _compute_sample_hashes (W6 re-proof, re-proven as
        # unobservable-value after the W6 refresh dropped them from
        # domain-equivalent; all seven positions moved +2 lines).
        bench = [e for e in unobservable if e["module"] == "textforensics.benchmark"]
        self.assertEqual(len(bench), 7)
        self.assertEqual({e["occurrence"] for e in bench}, {0, 1, 2, 3, 9, 12, 13})
        self.assertEqual(
            {tuple(e["start_pos"]) for e in bench},
            {(55, 46), (55, 53), (879, 18), (949, 30), (957, 30)},
        )
        self.assertEqual({e["source_text"] for e in bench}, {"1024", "True"})
        self.assertEqual(len({e["source_fingerprint"] for e in bench}), 3)
        # The two cohens_kappa p_o else-branch entries share one position
        # and function (consensus).
        cohen_fallback = [
            e
            for e in unobservable
            if e["module"] == "textforensics.consensus" and tuple(e["start_pos"]) == (423, 41)
        ]
        self.assertEqual(len(cohen_fallback), 2)
        self.assertEqual({e["occurrence"] for e in cohen_fallback}, {64, 65})
        self.assertEqual({e["source_text"] for e in cohen_fallback}, {"0.0"})
        self.assertEqual(len({e["source_fingerprint"] for e in cohen_fallback}), 1)
        # The three zip strict=False entries (consensus). Scoped to
        # consensus: calibration's _coerce_label entry also has
        # source_text "False" (see below) and must not be counted here.
        strict_false = [
            e
            for e in unobservable
            if e["source_text"] == "False" and e["module"] == "textforensics.consensus"
        ]
        self.assertEqual(len(strict_false), 3)
        self.assertEqual(
            {e["function"] for e in strict_false},
            {"percent_agreement", "cohens_kappa", "build_agreement_matrix"},
        )
        self.assertEqual(
            {e["id"] for e in strict_false},
            {
                "textforensics.consensus:core/ReplaceFalseWithTrue:0",
                "textforensics.consensus:core/ReplaceFalseWithTrue:1",
                "textforensics.consensus:core/ReplaceFalseWithTrue:2",
            },
        )
        # The two calibration entries share one position and function.
        beta_defaults = [
            e
            for e in unobservable
            if e["module"] == "textforensics.calibration"
            and e["function"] == "CalibrationCurve._validate_parameters"
        ]
        self.assertEqual(len(beta_defaults), 2)
        self.assertEqual(len({tuple(e["start_pos"]) for e in beta_defaults}), 1)
        self.assertEqual({e["occurrence"] for e in beta_defaults}, {36, 37})
        self.assertEqual({e["source_text"] for e in beta_defaults}, {"0.0"})
        self.assertEqual(len({e["source_fingerprint"] for e in beta_defaults}), 1)
        # The calibration _coerce_label False entry (remainder wave).
        coerce_false = [
            e
            for e in unobservable
            if e["source_text"] == "False" and e["module"] == "textforensics.calibration"
        ]
        self.assertEqual(len(coerce_false), 1)
        self.assertEqual({e["occurrence"] for e in coerce_false}, {9})
        self.assertEqual({e["function"] for e in coerce_false}, {"_coerce_label"})
        self.assertEqual({tuple(e["start_pos"]) for e in coerce_false}, {(1784, 20)})
        # The two _coerce_label entries share one function (and hence
        # one fingerprint) but sit at different positions in it.
        # (W2 renumbered 9 -> 11 and 118 -> 128 and moved the False
        # entry L942:20 -> L1479:20; the defect-fix repair renumbered
        # the False entry 11 -> 12 — see the occurrences assertion
        # message above.)
        coerce = [e for e in unobservable if e["function"] == "_coerce_label"]
        self.assertEqual(len(coerce), 2)
        self.assertEqual({e["occurrence"] for e in coerce}, {9, 130})
        self.assertEqual({e["source_text"] for e in coerce}, {"0", "False"})
        self.assertEqual(len({e["source_fingerprint"] for e in coerce}), 1)
        # The four engine entries (full 322-item session at dd8bd83):
        # occ 3 in _disagreement, occ 19/37/38 in _analyze_text_internal.
        engine_unobs = [e for e in unobservable if e["module"] == "textforensics.engine"]
        self.assertEqual(len(engine_unobs), 4)
        self.assertEqual({e["occurrence"] for e in engine_unobs}, {3, 19, 37, 38})
        self.assertEqual(
            {e["function"] for e in engine_unobs},
            {"_disagreement", "_analyze_text_internal"},
        )
        self.assertEqual(
            {tuple(e["start_pos"]) for e in engine_unobs},
            {(39, 22), (150, 16), (159, 8), (160, 12)},
        )
        self.assertEqual({e["source_text"] for e in engine_unobs}, {"2", "0.0", "1.0"})
        # Two functions, hence two fingerprints (the three
        # _analyze_text_internal entries share one).
        self.assertEqual(len({e["source_fingerprint"] for e in engine_unobs}), 2)
        # The six casefile entries (re-derived 2026-11-09 against main
        # e75a773; Phase 2, full 2118-item session — the Phase-1 dump
        # was lost, so the survivor set was re-derived structurally;
        # positions/occurrences re-derived again by the W3 F2 refresh):
        # occ 17 in write_case_file, occ 89 in _compare_scores,
        # The paired v3 detector/version comparisons were retired when replay began using a tuple.
        # (W6: the refresh moved all six positions — write_case_file +9
        # lines, the replay functions -9 lines; occ 17 was dropped and
        # re-appended as the same unobservable-value entry.)
        casefile_unobs = [e for e in unobservable if e["module"] == "textforensics.casefile"]
        self.assertEqual(len(casefile_unobs), 4)
        self.assertEqual({e["occurrence"] for e in casefile_unobs}, {17, 32, 52, 93})
        self.assertEqual(
            {e["function"] for e in casefile_unobs},
            {"_compare_scores", "replay_case_file", "write_case_file"},
        )
        self.assertEqual(
            {tuple(e["start_pos"]) for e in casefile_unobs},
            {(1910, 73), (1985, 24), (2761, 16), (2763, 63)},
        )
        self.assertEqual(
            {e["source_text"] for e in casefile_unobs},
            {"1", "==", "False", "or"},
        )
        # The four sites are in three functions.
        self.assertEqual(len({e["source_fingerprint"] for e in casefile_unobs}), 3)
        # The fourteen datasets entries (F4 re-proof append
        # 2026-11-13): 11 Sub_* + 2 NumberReplacer in the dead
        # `if not expect_element` branch message at datasets.py:2480
        # (occ 7/200/201) and 1 ReplaceFalseWithTrue for the
        # write-only expect_element flag at datasets.py:2523 (occ 8),
        # all in iter_detectrl_x_rows, hence one fingerprint.
        # (W6: the refresh moved the sites +10 lines.)
        # (CI-FIX-2: Worker B moved the sites +14 lines
        # 2466 -> 2480, 2509 -> 2523.)
        datasets_unobs = [e for e in unobservable if e["module"] == "textforensics.datasets"]
        self.assertEqual(len(datasets_unobs), 14)
        self.assertEqual({e["occurrence"] for e in datasets_unobs}, {7, 8, 214, 215})
        self.assertEqual({e["function"] for e in datasets_unobs}, {"iter_detectrl_x_rows"})
        self.assertEqual(
            {tuple(e["start_pos"]) for e in datasets_unobs},
            {(2696, 71), (2696, 73), (2739, 29)},
        )
        self.assertEqual({e["source_text"] for e in datasets_unobs}, {"-", "1", "False"})
        self.assertEqual(len({e["source_fingerprint"] for e in datasets_unobs}), 1)
        # The 562 domain-equivalent entries (151 from the pre-W2
        # waves — kind wave 2026-11-08 + casefile Phase 2 2026-11-09
        # + policy-298 2026-11-09 + the W1 proof 2026-11-11 — plus
        # 203 from the W2 proof append 2026-11-11, plus 208 from the
        # F2 re-proof append 2026-11-11, minus 1 dropped in the W2
        # refresh, minus 15 dropped in the W2 defect-fix re-derivation
        # 2026-11-12, plus 16 appended by the defect-fix targeted
        # proof 2026-11-12: 151 + 203 + 208 - 1 - 15 + 16 = 562).
        # Final per-module counts: _build_info 3,
        # _standalone_verify 95, adversarial 19, analyzers 4,
        # atomic_io 3, benchmark 34, bundle 12, bundle_consistency
        # 4, calibration 82, casefile 27, cli 3, consensus 11,
        # datasets 10, detection_cache 15, detectors 4, dsse 1,
        # ed25519 17, engine 1, evidence 45, execution_policy 10,
        # explain 11, ledger 6, mixed_origin 6, model_card 5,
        # observatory 36, policy 26, probe_metrics 66, probe_runs
        # 43, report 2, result_codec 3, retry 20, rich_output 6,
        # schema 4, sealed_bundle 18, sealing 7, semantic 64,
        # timestamp 7, trust 19, validation 22, verify 27,
        # watermarking 10, web_ui.main 2, workspace_integrity 2.
        # (W3: _standalone_verify 43 -> 95 and verify 25 -> 27
        # after the F2 refresh dropped 29/3 domain entries there
        # and the W3 appends added 81/5; casefile and result_codec
        # kept their counts (11/2 dropped, 11/2 added).)
        # (W4: the refresh dropped the calibration
        # CalibrationArtifact.validation_issues entry (84 -> 83)
        # and renumbered policy entries; the F2 re-proof append
        # added cli 16, detection_cache 15, ledger 6,
        # observatory 36, retry 20 and workspace_integrity 2
        # (new modules), datasets 6 -> 8, policy 20 -> 26 and
        # probe_runs 25 -> 49.)
        # (W5: the refresh dropped 15 cli, 11 probe_runs, 6 report
        # and 4 result_codec domain entries; the F re-proof append
        # added atomic_io 3, bundle_consistency 4, rich_output 6
        # and web_ui.main 2 (new modules), cli 2, probe_runs 5,
        # report 2 and result_codec 3.)
        # (W6: the refresh dropped the 3 benchmark sort_keys domain
        # entries (re-proven as unobservable-value) and the datasets
        # write_sample_cache IsNot entry (its W4 justification was
        # wrong — see the datasets note below); the F re-proof append
        # added _build_info 3 (new module) and datasets 4 (_map_mage).)
        # (Parent: the read_sample_cache NotEq_IsNot twin (occ 7) was
        # dropped after the W6 hand-back — same wrong W4 justification
        # as occ 6; the mutant is now killed. Datasets 11 -> 10.)
        # (W7: the F re-proof append added dsse 1 and ed25519 17
        # (new modules): 795 -> 813.)
        domain = [e for e in runtime if e["kind"] == "domain-equivalent"]
        self.assertEqual(len(domain), 797)
        self.assertEqual(
            {e["module"] for e in domain},
            {
                "textforensics._build_info",
                "textforensics._standalone_verify",
                "textforensics.adversarial",
                "textforensics.analyzers",
                "textforensics.atomic_io",
                "textforensics.benchmark",
                "textforensics.bundle",
                "textforensics.bundle_consistency",
                "textforensics.calibration",
                "textforensics.casefile",
                "textforensics.cli",
                "textforensics.consensus",
                "textforensics.datasets",
                "textforensics.detection_cache",
                "textforensics.detectors",
                "textforensics.dsse",
                "textforensics.ed25519",
                "textforensics.engine",
                "textforensics.evidence",
                "textforensics.execution_policy",
                "textforensics.explain",
                "textforensics.ledger",
                "textforensics.mixed_origin",
                "textforensics.model_card",
                "textforensics.observatory",
                "textforensics.policy",
                "textforensics.probe_metrics",
                "textforensics.probe_runs",
                "textforensics.report",
                "textforensics.result_codec",
                "textforensics.retry",
                "textforensics.rich_output",
                "textforensics.schema",
                "textforensics.sealed_bundle",
                "textforensics.sealing",
                "textforensics.semantic",
                "textforensics.timestamp",
                "textforensics.trust",
                "textforensics.validation",
                "textforensics.verify",
                "textforensics.watermarking",
                "textforensics.web_ui.main",
                "textforensics.workspace_integrity",
            },
        )
        self.assertTrue(all("ulp_bound_ulps" not in e for e in domain))
        # Datasets' 8 (F4 re-proof append 2026-11-13: 2 Mul_Div
        # `*,` markers (occ 18/19), Eq_LtE (occ 18), Gt_GtE (occ 3),
        # Gt_NotEq (occ 5) and ReplaceAndWithOr (occ 21) — all
        # source-verified domain-equivalent, see
        # hidden_files/audit-w3-worker-f4.md section 6; plus the
        # W4 re-proof append 2026-11-15: 2 NotEq_IsNot filename
        # checks (occ 6/7) in write/read_sample_cache — the W4
        # refresh moved the F4 sites (2184 -> 2290, 2209 -> 2315,
        # 2228 -> 2334, 2236 -> 2342, 2340 -> 2446, 2396 -> 2502)
        # and renumbered the ReplaceAndWithOr entry 21 -> 24
        # (the W4 sample-cache code added `or` sites above it)).
        # (W6 CORRECTION: the W4 justification for the write_sample_cache
        # NotEq_IsNot entry (occ 6) was WRONG — `Path(x).name is x` is
        # not identity-stable (CPython interning); a join-built filename
        # is rejected by the mutant and accepted by the original, so the
        # entry was dropped in the W6 refresh and the mutant is now killed
        # by tests/test_audit_w6_worker_f_datasets.py. The read_sample_cache
        # twin (occ 7) carried the same justification. PARENT DECISION
        # (2026-11-16): dropped the same way — the mutant is killed by
        # tests/test_audit_w6_worker_f_datasets.py
        # (test_read_sample_cache_accepts_runtime_built_plain_filename).
        # The W6 append added 4 _map_mage entries (occ 6/7) and the
        # refresh moved the F4 sites +10 lines: 8 - 1 + 4 = 11, then
        # the parent drop took it to 10.)
        datasets_domain = [e for e in domain if e["module"] == "textforensics.datasets"]
        self.assertEqual(len(datasets_domain), 10)
        self.assertEqual({e["occurrence"] for e in datasets_domain}, {4, 6, 9, 10, 18, 19, 22, 26})
        self.assertEqual(
            {e["function"] for e in datasets_domain},
            {
                "_check_raw_json_nesting_depth",
                "_json_value_depth",
                "_map_mage",
                "iter_detectrl_x_rows",
            },
        )
        self.assertEqual(
            {tuple(e["start_pos"]) for e in datasets_domain},
            {
                (1745, 41),
                (1747, 37),
                (1752, 20),
                (2545, 45),
                (2570, 21),
                (2589, 21),
                (2597, 43),
                (2686, 25),
                (2742, 19),
            },
        )
        self.assertEqual(
            {e["source_text"] for e in datasets_domain}, {"!=", "*", "-", "==", ">", "and"}
        )
        self.assertEqual(len({e["source_fingerprint"] for e in datasets_domain}), 4)
        # Benchmark's 37 (27 from the full 909-item session — 13
        # round-1 + 14 round-2 genuinely-equivalent survivors — plus
        # 9 from the W2 proof and 3 from the F2 re-proof append, minus
        # 3 DisjointnessProof.__post_init__ entries — the class moved
        # to evidence.py in the W2 defect fix and is re-proven there
        # as new evidence entries — minus 2 benchmark_with_calibration_
        # jsonl entries in the changed function, plus 3 appended by
        # the defect-fix targeted proof: 27 + 9 + 3 - 3 - 2 + 3 = 37).
        # (W6: the refresh dropped the 3 sort_keys domain entries
        # (_compute_content_hash/_compute_sample_hashes, re-proven as
        # unobservable-value) and moved the rest +2 lines: 37 - 3 = 34.)
        bench_domain = [e for e in domain if e["module"] == "textforensics.benchmark"]
        self.assertEqual(len(bench_domain), 31)
        self.assertEqual(
            {e["occurrence"] for e in bench_domain},
            {0, 1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 16},
            "occurrences must match the benchmark full-session dump "
            "(13 round-1 + 14 round-2 genuinely-equivalent survivors) "
            "plus the W2 proof and F2 re-proof appends, as re-derived "
            "by the W2 defect fix: occurrences 14-17 leave the set "
            "(the 3 moved DisjointnessProof.__post_init__ entries and "
            "the 2 dropped benchmark_with_calibration_jsonl entries), "
            "the surviving later entries were renumbered by the repair "
            "(ReplaceTrueWithFalse 14/15 -> 12/13, Eq_LtE 15/16/17 -> "
            "11/12/13) after the duplicate class's removal, and the 3 "
            "targeted-proof appends reuse occurrences 8/9/10",
        )
        self.assertEqual(
            {e["function"] for e in bench_domain},
            {
                "_load_scores.score_row",
                "_metrics",
                "_sample_and_group_hashes",
                "benchmark_with_calibration_jsonl",
                "calibrate_threshold_jsonl",
                "dataset_sha256",
                "prove_disjointness",
                "verify_fingerprint",
            },
        )
        self.assertEqual(
            {tuple(e["start_pos"]) for e in bench_domain},
            {
                (55, 51),
                (68, 61),
                (123, 34),
                (127, 18),
                (134, 32),
                (135, 32),
                (136, 32),
                (137, 40),
                (138, 38),
                (224, 54),
                (225, 51),
                (232, 36),
                (233, 41),
                (378, 35),
                (379, 50),
                (399, 35),
                (552, 41),
                (644, 4),
                (734, 22),
                (734, 47),
                (1128, 44),
            },
        )
        # The six chunk-size Mul entries share one position and function
        # (and hence one fingerprint) with the four baselined
        # NumberReplacer entries at the same line, plus two more at
        # their own positions (W2 proof).
        mul = [
            e for e in bench_domain if e["operator"].startswith("core/ReplaceBinaryOperator_Mul_")
        ]
        self.assertEqual(len(mul), 6)
        self.assertEqual({tuple(e["start_pos"]) for e in mul}, {(55, 51), (552, 41), (644, 4)})
        self.assertEqual({e["source_text"] for e in mul}, {"*"})
        self.assertEqual(len({e["source_fingerprint"] for e in mul}), 3)
        # The ten _metrics denominator-guard entries (Add_LShift / Add_BitOr
        # at the same five positions) share one function and fingerprint.
        guard = [
            e
            for e in bench_domain
            if e["function"] == "_metrics"
            and e["operator"].startswith("core/ReplaceBinaryOperator_Add_")
        ]
        self.assertEqual(len(guard), 10)
        self.assertEqual(
            {tuple(e["start_pos"]) for e in guard},
            {(134, 32), (135, 32), (136, 32), (137, 40), (138, 38)},
        )
        self.assertEqual({e["source_text"] for e in guard}, {"+"})
        self.assertEqual(len({e["source_fingerprint"] for e in guard}), 1)
        # Streaming Fleiss agreement removed a redundant continue and its proof.
        cons_domain = [e for e in domain if e["module"] == "textforensics.consensus"]
        self.assertEqual(len(cons_domain), 10)
        self.assertEqual(
            {e["occurrence"] for e in cons_domain},
            {0, 1, 2, 5, 7, 8},
            "occurrences must match the retained consensus proofs",
        )
        self.assertEqual(
            {e["function"] for e in cons_domain},
            {
                "_family_vote",
                "family_balanced_consensus",
                "percent_agreement",
                "cohens_kappa",
            },
        )
        self.assertEqual(
            {e["source_text"] for e in cons_domain},
            {">", "==", "!=", "<", "|"},
        )
        self.assertEqual(
            {e["module"] for e in cons_domain},
            {"textforensics.consensus"},
        )
        # Calibration's 84: the 56 domain equivalents from the full
        # 1937-item calibration session, plus 22 from the W2 proof
        # and 5 from the F2 re-proof append, minus 3 evaluate_threshold
        # entries in the changed function, plus 4 appended by the
        # defect-fix targeted proof: 56 + 22 + 5 - 3 + 4 = 84.
        calib_domain = [e for e in domain if e["module"] == "textforensics.calibration"]
        self.assertEqual(len(calib_domain), 82)
        self.assertEqual(
            {e["occurrence"] for e in calib_domain},
            {
                0,
                1,
                2,
                3,
                4,
                5,
                7,
                8,
                9,
                10,
                11,
                12,
                13,
                14,
                15,
                16,
                17,
                18,
                19,
                20,
                21,
                22,
                23,
                24,
                25,
                29,
                34,
                35,
                36,
                39,
                40,
                41,
                42,
                44,
            },
            "occurrences must match the calibration full-session dump (1937/1539/397/335/62) "
            "plus the W2 proof and F2 re-proof appends, as re-derived by the W2 defect fix: "
            "the targeted-proof appends added occurrence 40 (the new Eq_LtE site in "
            "evaluate_threshold) and renumbered the later validate_no_contamination Eq_LtE "
            "entry 42 -> 43, while the repair renumbered the _save_artifact ReplaceTrueWithFalse "
            "entry 13 -> 11 (and _probability_metrics 17/18/19 -> 15/16/17) when the duplicate "
            "InferenceIdentity class's @dataclass(frozen=True, slots=True) decorator — two True "
            "sites — was deleted; the other three targeted-proof appends reuse occurrences "
            "37/38/39; the W4 refresh dropped the CalibrationArtifact.validation_issues "
            "domain entry (84 -> 83) because worker C rewrote validation_issues for the "
            "CORE-04 content-hash tamper check; shared atomic writes removed the old "
            "mkdir and moved the later ReplaceTrueWithFalse sites",
        )
        self.assertEqual(
            {e["function"] for e in calib_domain},
            {
                "CalibrationCurve.__post_init__",
                "CalibrationCurve._calibrate_beta",
                "CalibrationCurve._calibrate_isotonic",
                "CalibrationCurve._validate_parameters",
                "CalibrationCurve.calibrate",
                "CalibrationCurve.from_dict",
                "CalibrationCurve.is_legacy",
                "CalibrationManager._load_all",
                "CalibrationManager.get_calibrated_result_for_identity",
                "CalibrationManager.get_calibrated_score_for_identity",
                "_probability_metrics",
                "evaluate_threshold",
                "migrate_legacy_temperature_curve",
                "select_threshold",
                "validate_no_contamination",
            },
        )
        self.assertEqual(
            {e["module"] for e in calib_domain},
            {"textforensics.calibration"},
        )
        # Detectors' 4: the normalize_prediction IsNot_Is no-op guard
        # (Phase 2, full 606-item session at dd8bd83; its position
        # moved L260:75 -> L265:75 in the W1 refresh) plus 3 W1 proof
        # entries — 2 Mul_Div `*,` keyword-only markers
        # (execute_detector, run_all_detectors) and the Eq_GtE
        # post-call gate (validate_prediction narrows execution to
        # {'local', 'remote'} first, so == and >= coincide;
        # verified by differential probe). The mutated span of the
        # IsNot_Is entry is `is not` (L265:75-81), not `is not None`:
        # the operator replaces the `is not` comparison, so the
        # source text is the two-word operator.
        det_domain = [e for e in domain if e["module"] == "textforensics.detectors"]
        self.assertEqual(len(det_domain), 4)
        self.assertEqual({e["occurrence"] for e in det_domain}, {0, 6, 7, 10})
        self.assertEqual(
            {e["function"] for e in det_domain},
            {"normalize_prediction", "execute_detector", "run_all_detectors"},
        )
        self.assertEqual({e["source_text"] for e in det_domain}, {"is not", "*", "=="})
        self.assertEqual(
            {e["operator"] for e in det_domain},
            {
                "core/ReplaceComparisonOperator_IsNot_Is",
                "core/ReplaceBinaryOperator_Mul_Div",
                "core/ReplaceComparisonOperator_Eq_GtE",
            },
        )
        self.assertEqual(
            {tuple(e["start_pos"]) for e in det_domain},
            {(359, 75), (888, 4), (946, 28), (969, 4)},
        )
        self.assertEqual(
            {e["id"] for e in det_domain},
            {
                "textforensics.detectors:core/ReplaceComparisonOperator_IsNot_Is:0",
                "textforensics.detectors:core/ReplaceBinaryOperator_Mul_Div:4",
                "textforensics.detectors:core/ReplaceBinaryOperator_Mul_Div:7",
                "textforensics.detectors:core/ReplaceComparisonOperator_Eq_GtE:6",
            },
        )
        # Analyzers's 4: the boundary equivalences in the linear
        # interpolation helpers, from the full 516-item session
        # (512 killed / 4 surviving / 0 error) at dd8bd83.
        analyzers_domain = [e for e in domain if e["module"] == "textforensics.analyzers"]
        self.assertEqual(len(analyzers_domain), 4)
        self.assertEqual(
            {e["occurrence"] for e in analyzers_domain},
            {0, 1},
            "occurrences must match the analyzers full-session dump "
            "(LtE_Lt occ 0/1, GtE_Gt occ 0/1)",
        )
        self.assertEqual(
            {e["function"] for e in analyzers_domain},
            {"_high_when_low", "_high_when_high"},
        )
        self.assertEqual(
            {tuple(e["start_pos"]) for e in analyzers_domain},
            {(60, 13), (62, 13), (80, 13), (82, 13)},
        )
        self.assertEqual(
            {e["source_text"] for e in analyzers_domain},
            {"<=", ">="},
        )
        # The two entries in each helper share one function (and hence
        # one fingerprint).
        self.assertEqual(len({e["source_fingerprint"] for e in analyzers_domain}), 2)
        # Engine's 1: the zip strict=False entry in _weighted_score
        # (full 322-item session at dd8bd83).
        engine_domain = [e for e in domain if e["module"] == "textforensics.engine"]
        self.assertEqual(len(engine_domain), 1)
        self.assertEqual({e["occurrence"] for e in engine_domain}, {0})
        self.assertEqual({e["function"] for e in engine_domain}, {"_weighted_score"})
        self.assertEqual({tuple(e["start_pos"]) for e in engine_domain}, {(25, 81)})
        self.assertEqual({e["source_text"] for e in engine_domain}, {"False"})
        self.assertEqual(
            {e["operator"] for e in engine_domain},
            {"core/ReplaceFalseWithTrue"},
        )
        # Casefile's 27: the 25 domain equivalents from the re-derived
        # 2118-item session (1330 killed / 788 surviving, probe-proven
        # 2026-11-09; the Phase-1 dump was lost, so the survivor set
        # was re-derived structurally and each entry re-validated).
        # 13 Mul_Div `*,` -> `/,` keyword-only-marker no-ops, 5 Eq_GtE
        # + 3 Eq_LtE + 1 NotEq_Gt + 2 NotEq_Lt `==`/`!=` coincidences
        # on validated domains, and 1 NumberReplacer maxsplit 1 -> 2.
        # Every entry carries a hand-applied differential probe with
        # 0 diffs (specs casefile-mut-tools/p2/probes/spec-<idx>.json).
        casefile_domain = [e for e in domain if e["module"] == "textforensics.casefile"]
        self.assertEqual(len(casefile_domain), 27)
        self.assertEqual(
            {e["occurrence"] for e in casefile_domain},
            {1, 2, 4, 5, 6, 7, 8, 9, 10, 12, 13, 14, 15, 16, 17, 19, 20, 21, 22, 24, 25},
            "occurrences must match the casefile re-derived survivor list "
            "(2118-item session, 1330 killed / 788 surviving) plus the "
            "W2 proof and F2 re-proof appends",
        )
        self.assertEqual(
            {e["function"] for e in casefile_domain},
            {
                "_checklist_item",
                "_compare_scores",
                "_observations_match",
                "_replay_trust_map_inner",
                "_validate_portable_bundle",
                "_verify_case_sections",
                "append_custody_entry",
                "build_case_input",
                "build_checklist",
                "build_detector_observations",
                "build_limitations",
                "build_validation_refs",
                "chain_custody_entry",
                "seal_case_file",
                "verify_case_file",
                "verify_case_file_path",
            },
        )
        self.assertEqual(
            {e["source_text"] for e in casefile_domain},
            {"!=", "*", "0", "1", "=="},
        )
        # The fourteen Mul_Div entries share the `*,` marker (and one
        # source text) across fourteen functions, hence fourteen
        # fingerprints.
        mul_div = [
            e for e in casefile_domain if e["operator"] == "core/ReplaceBinaryOperator_Mul_Div"
        ]
        self.assertEqual(len(mul_div), 14)
        self.assertEqual({e["source_text"] for e in mul_div}, {"*"})
        self.assertEqual(len({e["source_fingerprint"] for e in mul_div}), 14)
        # Sixteen functions, hence sixteen fingerprints overall.
        self.assertEqual(len({e["source_fingerprint"] for e in casefile_domain}), 16)
        # Policy's 20: the 12 domain equivalents from the full 506-item
        # policy-298 session (352 killed / 154 surviving / 0 error) at
        # 928dbc0, classified in hidden_files/policy-298-classification.md
        # (positions refreshed by the W1 refresh: 137->231, 209->313,
        # 210->314, 242->370, 243->371, 381->509, 384->512, 848->976,
        # 876->1004), plus 2 W1 proof Mul_Div `*,` keyword-only
        # markers (claim_is_expired, _claim_is_effective), plus 8 from
        # the W2 proof (6 more Mul_Div markers and the Eq_Is /
        # Eq_LtE / NotEq_IsNot coincidences; the W2 refresh
        # renumbered the policy-298 occurrences, e.g. Eq_Is 1-5 ->
        # 0/2/3/4/5/6 and Eq_LtE 6/7/11/12 -> 7/8/12/13).
        policy_domain = [e for e in domain if e["module"] == "textforensics.policy"]
        self.assertEqual(len(policy_domain), 26)
        self.assertEqual(
            {e["occurrence"] for e in policy_domain},
            {0, 1, 2, 3, 4, 5, 6, 7, 8, 10, 11, 13, 14, 17},
            "occurrences must match the policy-298 full-session dump "
            "as renumbered by the W2 refresh plus the W1 Mul_Div 0/1 "
            "and the W2 proof Mul_Div 2-7, as re-derived by the W4 "
            "refresh (which dropped the Mul_Div 1/6/7, Eq_LtE 12 "
            "and USub_Invert 1 entries — the old "
            "PolicyRevisionFloor.check_policy/advance_floor sites, "
            "rewritten by worker D as _advanced_state/_check_against/"
            "_persist) "
            "plus the W4 re-proof append (ExceptionReplacer 11, "
            "NumberReplacer 1/6/7, Eq_LtE 10/14, ReplaceTrueWithFalse "
            "17, Delete_USub 0, USub_Not 0, USub_UAdd 0, and the new "
            "USub_Invert 0 at (747, 48) in "
            "CapabilityPolicyEngine.evaluate)",
        )
        self.assertEqual(
            {e["function"] for e in policy_domain},
            {
                "CapabilityLedger.enforce",
                "CapabilityLedger.get",
                "CapabilityLedger.is_validated",
                "CapabilityPolicyEngine.evaluate",
                "EnterprisePolicyEngine.load_policy",
                "PolicyRevisionFloor._advanced_state",
                "PolicyRevisionFloor._check_against",
                "PolicyRevisionFloor._persist",
                "_claim_is_effective",
                "_policy_floor_lock",
                "claim_is_expired",
                "ledger_to_trust_dimension",
                "validate_claim",
            },
        )
        self.assertEqual(
            {tuple(e["start_pos"]) for e in policy_domain},
            {
                (195, 45),
                (255, 18),
                (257, 59),
                (366, 8),
                (391, 8),
                (405, 48),
                (411, 8),
                (518, 43),
                (536, 18),
                (537, 35),
                (615, 31),
                (616, 33),
                (780, 32),
                (792, 48),
                (792, 49),
                (795, 34),
                (795, 53),
                (1186, 29),
                (1396, 40),
                (1436, 29),
                (1469, 32),
                (1672, 15),
            },
        )
        self.assertEqual(
            {e["source_text"] for e in policy_domain},
            {"!=", "*", "-", "0", "1", "==", "True", "ValueError"},
        )
        self.assertEqual(
            {e["operator"] for e in policy_domain},
            {
                "core/ExceptionReplacer",
                "core/NumberReplacer",
                "core/ReplaceBinaryOperator_Mul_Div",
                "core/ReplaceComparisonOperator_Eq_Is",
                "core/ReplaceComparisonOperator_Eq_LtE",
                "core/ReplaceComparisonOperator_NotEq_IsNot",
                "core/ReplaceTrueWithFalse",
                "core/ReplaceUnaryOperator_Delete_USub",
                "core/ReplaceUnaryOperator_USub_Invert",
                "core/ReplaceUnaryOperator_USub_Not",
                "core/ReplaceUnaryOperator_USub_UAdd",
            },
        )
        self.assertEqual(
            {e["id"] for e in policy_domain},
            {
                "textforensics.policy:core/ExceptionReplacer:11",
                "textforensics.policy:core/NumberReplacer:1",
                "textforensics.policy:core/NumberReplacer:6",
                "textforensics.policy:core/NumberReplacer:7",
                "textforensics.policy:core/ReplaceBinaryOperator_Mul_Div:0",
                "textforensics.policy:core/ReplaceBinaryOperator_Mul_Div:2",
                "textforensics.policy:core/ReplaceBinaryOperator_Mul_Div:3",
                "textforensics.policy:core/ReplaceBinaryOperator_Mul_Div:4",
                "textforensics.policy:core/ReplaceBinaryOperator_Mul_Div:5",
                "textforensics.policy:core/ReplaceComparisonOperator_Eq_Is:0",
                "textforensics.policy:core/ReplaceComparisonOperator_Eq_Is:2",
                "textforensics.policy:core/ReplaceComparisonOperator_Eq_Is:3",
                "textforensics.policy:core/ReplaceComparisonOperator_Eq_Is:4",
                "textforensics.policy:core/ReplaceComparisonOperator_Eq_Is:5",
                "textforensics.policy:core/ReplaceComparisonOperator_Eq_Is:6",
                "textforensics.policy:core/ReplaceComparisonOperator_Eq_LtE:7",
                "textforensics.policy:core/ReplaceComparisonOperator_Eq_LtE:8",
                "textforensics.policy:core/ReplaceComparisonOperator_Eq_LtE:10",
                "textforensics.policy:core/ReplaceComparisonOperator_Eq_LtE:13",
                "textforensics.policy:core/ReplaceComparisonOperator_Eq_LtE:14",
                "textforensics.policy:core/ReplaceComparisonOperator_NotEq_IsNot:0",
                "textforensics.policy:core/ReplaceTrueWithFalse:17",
                "textforensics.policy:core/ReplaceUnaryOperator_Delete_USub:0",
                "textforensics.policy:core/ReplaceUnaryOperator_USub_Invert:0",
                "textforensics.policy:core/ReplaceUnaryOperator_USub_Not:0",
                "textforensics.policy:core/ReplaceUnaryOperator_USub_UAdd:0",
            },
        )
        # Execution_policy's 10 (W1 proof, new module): 6 Mul_Div
        # `*,` keyword-only markers + 3 Eq_GtE + 1 Eq_LtE
        # CompletenessAccounting comparisons (the 4 comparisons were
        # verified by differential probe over the full 0..3 sweep).
        exec_domain = [e for e in domain if e["module"] == "textforensics.execution_policy"]
        self.assertEqual(len(exec_domain), 10)
        self.assertEqual({e["occurrence"] for e in exec_domain}, {0, 1, 2, 3, 4, 5})
        self.assertEqual(
            {e["function"] for e in exec_domain},
            {
                "ExecutionPolicy.default_local_only",
                "ExecutionPolicy.with_remote_consent",
                "CompletenessAccounting.is_complete",
                "assert_execution_allowed",
                "CompletenessAccounting.support_eligible",
                "check_execution_allowed",
                "public_error_body",
                "diagnostic_record",
            },
        )
        self.assertEqual(
            {tuple(e["start_pos"]) for e in exec_domain},
            {
                (171, 8),
                (193, 8),
                (346, 30),
                (351, 48),
                (351, 72),
                (398, 4),
                (429, 4),
                (483, 4),
                (530, 42),
            },
        )
        self.assertEqual({e["source_text"] for e in exec_domain}, {"*", "=="})
        self.assertEqual(
            {e["operator"] for e in exec_domain},
            {
                "core/ReplaceBinaryOperator_Mul_Div",
                "core/ReplaceComparisonOperator_Eq_GtE",
                "core/ReplaceComparisonOperator_Eq_LtE",
            },
        )
        # The two support_eligible entries at (351, 48) share one
        # position and function (hence one fingerprint); the six
        # Mul_Div entries sit in six functions (six fingerprints).
        self.assertEqual(len({e["source_fingerprint"] for e in exec_domain}), 8)
        # Trust's 19: the 1 Mul_Div `*,` keyword-only marker from the
        # W1 proof in _stability_dimension, plus 17 from the W2 proof
        # and 1 from the F2 re-proof append (the Eq_Lt:18
        # out_of_scope-minimum entry).
        trust_domain = [e for e in domain if e["module"] == "textforensics.trust"]
        self.assertEqual(len(trust_domain), 19)
        self.assertEqual(
            {e["occurrence"] for e in trust_domain},
            {0, 1, 2, 7, 8, 10, 11, 12, 13, 14, 18, 19, 20},
        )
        self.assertEqual(
            {e["function"] for e in trust_domain},
            {
                "_overall_state",
                "_stability_dimension",
                "assess_trust_map",
                "build_trust_map",
                "trust_map_from_capability_ledger",
            },
        )
        self.assertEqual(
            {tuple(e["start_pos"]) for e in trust_domain},
            {
                (235, 4),
                (416, 24),
                (427, 20),
                (427, 67),
                (431, 17),
                (431, 34),
                (433, 17),
                (482, 4),
                (577, 25),
                (595, 37),
                (597, 37),
                (616, 4),
                (756, 32),
                (759, 32),
                (786, 39),
                (787, 44),
                (788, 39),
            },
        )
        self.assertEqual({e["source_text"] for e in trust_domain}, {"*", "==", "is"})
        self.assertEqual(
            {e["operator"] for e in trust_domain},
            {
                "core/ReplaceBinaryOperator_Mul_Div",
                "core/ReplaceComparisonOperator_Eq_GtE",
                "core/ReplaceComparisonOperator_Eq_Is",
                "core/ReplaceComparisonOperator_Eq_Lt",
                "core/ReplaceComparisonOperator_Eq_LtE",
                "core/ReplaceComparisonOperator_Is_Eq",
            },
        )
        # The 6 ulp-equivalent entries (kind wave, calibration only).
        ulp = [e for e in runtime if e["kind"] == "ulp-equivalent"]
        self.assertEqual(len(ulp), 6)
        self.assertEqual({e["module"] for e in ulp}, {"textforensics.calibration"})
        self.assertEqual(
            {e["ulp_bound_ulps"] for e in ulp},
            {0, 1, 2, 3},
            "bounds are the measured per-entry maxima, not a blanket cap",
        )
        for entry in ulp:
            self.assertTrue(entry["swept_domain"], f"{entry['id']} needs a swept domain")
        for entry in runtime:
            with self.subTest(entry=entry["id"]):
                ok, reason = self.runner.validate_baseline_entry(entry, self.project_root)
                self.assertTrue(ok, f"{entry['id']} failed re-validation: {reason}")

    def test_all_baseline_entries_validate_against_current_source(self):
        """Every entry re-validates (AST position + annotation text + owner)."""
        for entry in self.baseline["entries"]:
            with self.subTest(entry=entry["id"]):
                ok, reason = self.runner.validate_baseline_entry(entry, self.project_root)
                self.assertTrue(ok, f"{entry['id']} failed re-validation: {reason}")

    def test_postponed_evaluation_precondition_benchmark(self):
        """benchmark.py still uses `from __future__ import annotations` (PEP 563)."""
        import ast as _ast

        source = (self.project_root / "src" / "textforensics" / "benchmark.py").read_text()
        self.assertTrue(self.runner._has_postponed_evaluation(_ast.parse(source)))

    def test_postponed_evaluation_precondition(self):
        """trust.py still uses `from __future__ import annotations` (PEP 563)."""
        import ast as _ast

        source = (self.project_root / "src" / "textforensics" / "trust.py").read_text()
        self.assertTrue(self.runner._has_postponed_evaluation(_ast.parse(source)))

    def test_postponed_evaluation_precondition_policy(self):
        """policy.py still uses `from __future__ import annotations` (PEP 563)."""
        import ast as _ast

        source = (self.project_root / "src" / "textforensics" / "policy.py").read_text()
        self.assertTrue(self.runner._has_postponed_evaluation(_ast.parse(source)))

    def test_postponed_evaluation_precondition_consensus(self):
        """consensus.py still uses `from __future__ import annotations` (PEP 563)."""
        import ast as _ast

        source = (self.project_root / "src" / "textforensics" / "consensus.py").read_text()
        self.assertTrue(self.runner._has_postponed_evaluation(_ast.parse(source)))

    def test_postponed_evaluation_precondition_detectors(self):
        """detectors.py still uses `from __future__ import annotations` (PEP 563)."""
        import ast as _ast

        source = (self.project_root / "src" / "textforensics" / "detectors.py").read_text()
        self.assertTrue(self.runner._has_postponed_evaluation(_ast.parse(source)))

    def test_postponed_evaluation_precondition_casefile(self):
        """casefile.py still uses `from __future__ import annotations` (PEP 563)."""
        import ast as _ast

        source = (self.project_root / "src" / "textforensics" / "casefile.py").read_text()
        self.assertTrue(self.runner._has_postponed_evaluation(_ast.parse(source)))

    def test_postponed_evaluation_precondition_execution_policy(self):
        """execution_policy.py still uses `from __future__ import annotations` (PEP 563)."""
        import ast as _ast

        source = (self.project_root / "src" / "textforensics" / "execution_policy.py").read_text()
        self.assertTrue(self.runner._has_postponed_evaluation(_ast.parse(source)))

    def test_no_annotation_evaluation_in_repo(self):
        """Nothing in src/ or tests/ evaluates annotations.

        This is the repo-wide invariant the equivalence proof rests on: if
        any code called get_type_hints / read __annotations__ / used
        eval_str / TypeAdapter on these types, a mutated annotation string
        could change runtime behaviour. This test file itself names the
        APIs, so it is excluded from the search.
        """
        import re

        patterns = [
            re.compile(r"get_type_hints"),
            re.compile(r"__annotations__"),
            re.compile(r"eval_str"),
            re.compile(r"get_annotations"),
            re.compile(r"ForwardRef"),
            re.compile(r"TypeAdapter"),
        ]
        hits = []
        for base in (self.project_root / "src", self.project_root / "tests"):
            for path in sorted(base.rglob("*.py")):
                if path.resolve() == Path(__file__).resolve():
                    continue
                text = path.read_text()
                for pattern in patterns:
                    if pattern.search(text):
                        hits.append(f"{path.relative_to(self.project_root)}: {pattern.pattern}")
        self.assertEqual(hits, [], f"annotation-evaluating code found: {hits}")

    def test_equivalent_mutant_accepted(self):
        """Survivors matching re-validated entries are accepted (exit 0)."""
        entries = self.baseline["entries"][:2]
        records = [self._record_for_entry(e, "survived") for e in entries]
        records.append(
            self._record(
                operator="core/AddNot",
                occurrence=0,
                start_pos=(124, 19),
                end_pos=(124, 27),
                outcome="killed",
            )
        )
        summary = self.runner.parse_results(records, self.baseline, self.project_root)
        self.assertEqual(summary["total"], 3)
        self.assertEqual(summary["surviving"], 2)
        self.assertEqual(summary["equivalent"], 2)
        self.assertEqual(summary["unexplained_surviving"], 0)
        self.assertEqual(summary["equivalent_mutants"], [e["id"] for e in entries])
        result = self._check_summary(summary)
        self.assertEqual(result.returncode, 0, result.stdout)
        self.assertIn("accepted as equivalent", result.stdout)

    def test_non_baseline_survivor_still_fails(self):
        """A survivor with no baseline entry still fails (exit 2)."""
        records = [
            self._record(
                operator="core/AddNot",
                occurrence=8,
                start_pos=(124, 19),
                end_pos=(124, 27),
                outcome="survived",
            ),
            self._record(
                operator="core/AddNot",
                occurrence=9,
                start_pos=(126, 19),
                end_pos=(126, 27),
                outcome="killed",
            ),
        ]
        summary = self.runner.parse_results(records, self.baseline, self.project_root)
        self.assertEqual(summary["surviving"], 1)
        self.assertEqual(summary["equivalent"], 0)
        self.assertEqual(summary["unexplained_surviving"], 1)
        self.assertEqual(
            summary["unexplained_mutants"],
            [
                {
                    "module": "textforensics.trust",
                    "operator": "core/AddNot",
                    "occurrence": 8,
                    "start_pos": [124, 19],
                }
            ],
        )
        result = self._check_summary(summary)
        self.assertEqual(result.returncode, 2, result.stdout)
        self.assertIn("1 unexplained", result.stdout)
        self.assertIn("textforensics.trust:124:19 (core/AddNot:8)", result.stdout)
        self.assertIn("Full mutation results in", result.stdout)
        self.assertEqual(len(summary["equivalent_dormant_ids"]), 6977)
        self.assertNotIn(summary["equivalent_dormant_ids"][0], result.stdout)

    def test_summary_reports_excluded_count(self):
        """The summary reports equivalent/dormant/superseded/stale transparently."""
        entries = self.baseline["entries"][:2]
        records = [self._record_for_entry(e, "survived") for e in entries]
        summary = self.runner.parse_results(records, self.baseline, self.project_root)
        for key in (
            "equivalent",
            "equivalent_mutants",
            "equivalent_dormant",
            "equivalent_dormant_ids",
            "equivalent_superseded",
            "equivalent_superseded_ids",
            "unexplained_surviving",
            "stale_baseline_entries",
            "baseline_entries",
        ):
            self.assertIn(key, summary, f"summary is missing {key}")
        self.assertEqual(summary["baseline_entries"], 6977)
        self.assertEqual(summary["equivalent"], 2)
        self.assertEqual(summary["equivalent_dormant"], len(self.baseline["entries"]) - 2)
        self.assertEqual(summary["equivalent_superseded"], 0)
        self.assertEqual(summary["stale_baseline_entries"], [])
        # Raw counts are never relabelled: the survivors stay in `surviving`.
        self.assertEqual(summary["surviving"], 2)
        self.assertEqual(summary["killed"], 0)

    def test_dormant_and_superseded_reported(self):
        """An entry whose mutant was killed is superseded, not equivalent."""
        entries = self.baseline["entries"][:2]
        records = [
            self._record_for_entry(entries[0], "survived"),
            self._record_for_entry(entries[1], "killed"),
        ]
        summary = self.runner.parse_results(records, self.baseline, self.project_root)
        self.assertEqual(summary["equivalent"], 1)
        self.assertEqual(summary["equivalent_mutants"], [entries[0]["id"]])
        self.assertEqual(summary["equivalent_superseded"], 1)
        self.assertEqual(summary["equivalent_superseded_ids"], [entries[1]["id"]])
        self.assertEqual(summary["equivalent_dormant"], len(self.baseline["entries"]) - 2)
        self.assertEqual(summary["unexplained_surviving"], 0)
        result = self._check_summary(summary)
        self.assertEqual(result.returncode, 0, result.stdout)

    def test_runtime_baseline_occurrence_must_match_the_recorded_span(self):
        import ast
        import tempfile

        source = "def repeated(value):\n    return (value + 0, value + 0)\n"
        line = source.splitlines()[1]
        first, second = line.index("+"), line.rindex("+")
        operator = "core/ReplaceBinaryOperator_Add_Sub"
        entry = {
            "id": f"textforensics.repeated:{operator}:1",
            "module": "textforensics.repeated",
            "operator": operator,
            "occurrence": 1,
            "start_pos": [2, second],
            "end_pos": [2, second + 1],
            "function": "repeated",
            "kind": "domain-equivalent",
            "source_text": "+",
            "source_fingerprint": self.runner._function_fingerprint(
                source, ast.parse(source).body[0]
            ),
            "reason": "Adding or subtracting zero from an integer preserves its value.",
        }
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            path = self.runner.module_path(entry["module"], root)
            path.parent.mkdir(parents=True)
            path.write_text(source, encoding="utf-8")
            valid, reason = self.runner.validate_baseline_entry(entry, root)
            self.assertTrue(valid, reason)
            wrong_span = dict(entry, start_pos=[2, first], end_pos=[2, first + 1])
            valid, reason = self.runner.validate_baseline_entry(wrong_span, root)
            self.assertFalse(valid)
            self.assertIn("occurrence 1", reason)

    def test_module_level_runtime_entry_validates(self):
        """A runtime entry on a module-level statement (no enclosing
        function) validates against the enclosing top-level
        statement's fingerprint, and goes stale when the statement
        changes. (W3: the watermarking ``_WINDOWS_RESERVED_NAMES``
        ``BitOr_BitXor`` mutants — ``|`` -> ``^`` is equivalent
        because the three sets are pairwise disjoint, but the
        assignment sits at module level, so no function fingerprint
        exists to pin it.)"""
        import ast

        runner = self.runner
        source_path = self.project_root / "src" / "textforensics" / "watermarking.py"
        source = source_path.read_text(encoding="utf-8")
        tree = ast.parse(source)
        # The top-level Assign statement containing line 132.
        assign = next(
            node
            for node in tree.body
            if isinstance(node, ast.Assign)
            and (node.lineno, node.col_offset)
            <= (132, 4)
            < (node.end_lineno or node.lineno, node.end_col_offset or 0)
        )
        fingerprint = runner._function_fingerprint(source, assign)
        entry = {
            "id": "textforensics.watermarking:core/ReplaceBinaryOperator_BitOr_BitXor:0",
            "module": "textforensics.watermarking",
            "operator": "core/ReplaceBinaryOperator_BitOr_BitXor",
            "occurrence": 0,
            "start_pos": [132, 4],
            "end_pos": [132, 5],
            "function": "<module>",
            "kind": "domain-equivalent",
            "source_text": "|",
            "source_fingerprint": fingerprint,
            "reason": (
                "The three sets are pairwise disjoint (literal reserved "
                "names, COM1-9, LPT1-9), so union and symmetric difference "
                "coincide on every input."
            ),
        }
        ok, reason = runner.validate_baseline_entry(entry, self.project_root)
        self.assertTrue(ok, reason)
        # A stale statement fingerprint must fail loudly.
        tampered = dict(entry, source_fingerprint="0" * 64)
        ok, reason = runner.validate_baseline_entry(tampered, self.project_root)
        self.assertFalse(ok, "changed statement fingerprint must not validate")
        self.assertIn("fingerprint mismatch", reason)
        # A module-level entry naming a real function must fail.
        wrong_fn = dict(entry, function="_is_valid_key_id")
        ok, reason = runner.validate_baseline_entry(wrong_fn, self.project_root)
        self.assertFalse(ok, "module-level entry with a function must not validate")
        self.assertIn("enclosing function changed", reason)

    def test_stale_baseline_entry_fails_loudly(self):
        """An entry whose position moved out of an annotation fails (exit 1)."""
        import copy

        entry = copy.deepcopy(self.baseline["entries"][0])
        # Move the entry onto the runtime condition in the current source.
        source = self.runner.module_path(entry["module"], self.project_root).read_text()
        line_number, line = next(
            (index, line)
            for index, line in enumerate(source.splitlines(), 1)
            if line.strip() == "if excluded_incomplete:"
        )
        column = line.index("excluded_incomplete")
        entry["start_pos"] = [line_number, column]
        entry["end_pos"] = [line_number, column + 1]
        ok, reason = self.runner.validate_baseline_entry(entry, self.project_root)
        self.assertFalse(ok, "moved entry must not validate")
        self.assertIn("no longer holds `|`", reason)

        tampered = copy.deepcopy(self.baseline)
        tampered["entries"] = [entry] + self.baseline["entries"][1:]
        records = [self._record_for_entry(entry, "survived")]
        summary = self.runner.parse_results(records, tampered, self.project_root)
        self.assertEqual(len(summary["stale_baseline_entries"]), 1)
        self.assertEqual(summary["stale_baseline_entries"][0]["id"], entry["id"])
        # A stale entry never excuses its survivor: it counts as unexplained
        # too, but the stale failure (exit 1) takes precedence over exit 2.
        self.assertEqual(summary["unexplained_surviving"], 1)
        self.assertEqual(summary["equivalent"], 0)
        result = self._check_summary(summary)
        self.assertEqual(result.returncode, 1, result.stdout)
        self.assertIn("stale baseline", result.stdout.lower())

    def test_changed_annotation_text_is_stale(self):
        """An entry whose annotation text changed fails re-validation."""
        import copy

        entry = copy.deepcopy(self.baseline["entries"][0])
        entry["annotation"] = "TrustDimension | str | None"
        ok, reason = self.runner.validate_baseline_entry(entry, self.project_root)
        self.assertFalse(ok, "changed annotation text must not validate")
        self.assertIn("annotation text changed", reason)

    def test_annotation_spans_preserve_python_source_segments(self):
        """UTF-8 offsets and original line endings apply to annotation text."""
        sample = (
            "from __future__ import annotations\n"
            "def café(élève: tuple[\n"
            "    'a\u2028b',\n"
            "    str], /, *, λ: int) -> (\n"
            "    str | None\n"
            "):\n"
            "\f    état: list[str] = []\n"
            "    return None\n"
        )
        runner = self.runner
        for newline in ("\n", "\r\n", "\r"):
            with self.subTest(newline=repr(newline)):
                source = sample.replace("\n", newline)
                tree = runner.ast.parse(source)
                reference = {
                    (
                        node.lineno,
                        node.col_offset,
                        node.end_lineno,
                        node.end_col_offset,
                    ): runner.ast.get_source_segment(source, node)
                    for node in runner.ast.walk(tree)
                    if hasattr(node, "lineno")
                }
                spans = runner._annotation_spans(tree, source)
                self.assertEqual(len(spans), 4)
                for span in spans:
                    key = (
                        span["start_line"],
                        span["start_col"],
                        span["end_line"],
                        span["end_col"],
                    )
                    self.assertEqual(span["text"], reference[key])

    def test_classify_baseline_parses_each_module_once(self):
        """Full-baseline re-validation parses each module exactly once.

        Regression test for the Core 3.11 CI stall (test 2562 exceeded
        10 minutes on CPython 3.11.18): ``validate_baseline_entry``
        used to re-read, re-parse and re-walk the module for every one
        of the 6977 entries. The per-module context cache must parse
        each of the 46 modules once, and a second full classify must
        parse nothing. (The cache cap in scripts/run_mutation.py is
        64: at the W3 cap of 32 the 37-module W4 baseline evicted
        policy and parsed it twice.)
        """
        runner = self.runner
        real_parse = runner.ast.parse
        calls = {"n": 0}

        def counting_parse(source, *args, **kwargs):
            calls["n"] += 1
            return real_parse(source, *args, **kwargs)

        runner._clear_module_context_cache()
        try:
            runner.ast.parse = counting_parse
            summary = runner.classify_baseline([], self.baseline, self.project_root)
            self.assertEqual(summary["baseline_entries"], 6977)
            self.assertEqual(len(summary["stale_baseline_entries"]), 0)
            self.assertEqual(calls["n"], 46, "one parse per distinct module")
            # A second full classify hits the cache: no further parses,
            # and the result is identical.
            summary2 = runner.classify_baseline([], self.baseline, self.project_root)
            self.assertEqual(summary2, summary)
            self.assertEqual(calls["n"], 46, "second classify must parse nothing")
        finally:
            runner.ast.parse = real_parse
            runner._clear_module_context_cache()

    def test_module_context_cache_returns_same_object(self):
        """Two loads of the same unchanged module return one context."""
        runner = self.runner
        path = self.project_root / "src" / "textforensics" / "trust.py"
        runner._clear_module_context_cache()
        try:
            first, err1 = runner._load_module_context(path)
            second, err2 = runner._load_module_context(path)
            self.assertIsNone(err1)
            self.assertIsNone(err2)
            self.assertIs(first, second, "same file must return the cached context")
            self.assertEqual(len(runner._MODULE_CONTEXT_CACHE), 1)
        finally:
            runner._clear_module_context_cache()

    def test_module_context_cache_invalidated_on_source_change(self):
        """Editing a module re-parses it instead of serving a stale tree."""
        import tempfile

        runner = self.runner
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            src = root / "src" / "textforensics"
            src.mkdir(parents=True)
            module = src / "synthetic.py"
            module.write_text(
                "from __future__ import annotations\n\n\n"
                "def f(x: float | None) -> float | None:\n"
                "    return x\n"
            )
            entry = {
                "id": "textforensics.synthetic:core/ReplaceBinaryOperator_BitOr_Add:0",
                "module": "textforensics.synthetic",
                "operator": "core/ReplaceBinaryOperator_BitOr_Add",
                "occurrence": 0,
                "start_pos": [4, 15],
                "end_pos": [4, 16],
                "function": "f",
                "kind": "arg",
                "annotation": "float | None",
                "reason": "synthetic",
            }
            ok, reason = runner.validate_baseline_entry(entry, root)
            self.assertTrue(ok, reason)
            # Change the annotation so the entry no longer matches: the
            # cache must notice the edit (mtime/size) and re-parse, not
            # serve the stale tree that still validates.
            module.write_text(
                "from __future__ import annotations\n\n\n"
                "def f(x: float | int) -> float | int:\n"
                "    return x\n"
            )
            ok, reason = runner.validate_baseline_entry(entry, root)
            self.assertFalse(ok, "edited module must re-validate against the new source")
            self.assertIn("annotation text changed", reason)
        runner._clear_module_context_cache()

    def test_unreachable_condition_mutants_accepted(self):
        """Survivors matching re-validated runtime entries are accepted (exit 0)."""
        runtime = [e for e in self.baseline["entries"] if e["kind"] == "unreachable-condition"]
        self.assertEqual(len(runtime), 22)
        records = [self._record_for_entry(e, "survived") for e in runtime]
        summary = self.runner.parse_results(records, self.baseline, self.project_root)
        self.assertEqual(summary["total"], 22)
        self.assertEqual(summary["surviving"], 22)
        self.assertEqual(summary["equivalent"], 22)
        self.assertEqual(summary["unexplained_surviving"], 0)
        self.assertEqual(summary["equivalent_mutants"], [e["id"] for e in runtime])
        result = self._check_summary(summary)
        self.assertEqual(result.returncode, 0, result.stdout)
        self.assertIn("accepted as equivalent", result.stdout)

    def test_domain_equivalent_mutants_accepted(self):
        """Survivors matching re-validated domain-equivalent entries are accepted (exit 0)."""
        runtime = [e for e in self.baseline["entries"] if e["kind"] == "domain-equivalent"]
        self.assertEqual(len(runtime), 797)
        self.assertEqual(
            {e["module"] for e in runtime},
            {
                "textforensics._build_info",
                "textforensics._standalone_verify",
                "textforensics.adversarial",
                "textforensics.analyzers",
                "textforensics.atomic_io",
                "textforensics.benchmark",
                "textforensics.bundle",
                "textforensics.bundle_consistency",
                "textforensics.calibration",
                "textforensics.casefile",
                "textforensics.cli",
                "textforensics.consensus",
                "textforensics.datasets",
                "textforensics.detection_cache",
                "textforensics.detectors",
                "textforensics.dsse",
                "textforensics.ed25519",
                "textforensics.engine",
                "textforensics.evidence",
                "textforensics.execution_policy",
                "textforensics.explain",
                "textforensics.ledger",
                "textforensics.mixed_origin",
                "textforensics.model_card",
                "textforensics.observatory",
                "textforensics.policy",
                "textforensics.probe_metrics",
                "textforensics.probe_runs",
                "textforensics.report",
                "textforensics.result_codec",
                "textforensics.retry",
                "textforensics.rich_output",
                "textforensics.schema",
                "textforensics.sealed_bundle",
                "textforensics.sealing",
                "textforensics.semantic",
                "textforensics.timestamp",
                "textforensics.trust",
                "textforensics.validation",
                "textforensics.verify",
                "textforensics.watermarking",
                "textforensics.web_ui.main",
                "textforensics.workspace_integrity",
            },
        )
        records = [self._record_for_entry(e, "survived") for e in runtime]
        summary = self.runner.parse_results(records, self.baseline, self.project_root)
        self.assertEqual(summary["total"], 797)
        self.assertEqual(summary["surviving"], 797)
        self.assertEqual(summary["equivalent"], 797)
        self.assertEqual(summary["unexplained_surviving"], 0)
        self.assertEqual(summary["equivalent_mutants"], [e["id"] for e in runtime])
        result = self._check_summary(summary)
        self.assertEqual(result.returncode, 0, result.stdout)
        self.assertIn("accepted as equivalent", result.stdout)

    def test_unobservable_value_mutants_accepted(self):
        """Survivors matching re-validated unobservable-value entries are accepted (exit 0)."""
        runtime = [e for e in self.baseline["entries"] if e["kind"] == "unobservable-value"]
        self.assertEqual(len(runtime), 216)
        module_paths = {
            "textforensics.policy": str(self.project_root / "src" / "textforensics" / "policy.py"),
            "textforensics.benchmark": str(
                self.project_root / "src" / "textforensics" / "benchmark.py"
            ),
            "textforensics.consensus": str(
                self.project_root / "src" / "textforensics" / "consensus.py"
            ),
            "textforensics.calibration": str(
                self.project_root / "src" / "textforensics" / "calibration.py"
            ),
            "textforensics.engine": str(self.project_root / "src" / "textforensics" / "engine.py"),
            "textforensics.casefile": str(
                self.project_root / "src" / "textforensics" / "casefile.py"
            ),
            "textforensics._standalone_verify": str(
                self.project_root / "src" / "textforensics" / "_standalone_verify.py"
            ),
            "textforensics.sealing": str(
                self.project_root / "src" / "textforensics" / "sealing.py"
            ),
            "textforensics.sealed_bundle": str(
                self.project_root / "src" / "textforensics" / "sealed_bundle.py"
            ),
            "textforensics.verify": str(self.project_root / "src" / "textforensics" / "verify.py"),
            "textforensics.probe_runs": str(
                self.project_root / "src" / "textforensics" / "probe_runs.py"
            ),
            "textforensics.probe_metrics": str(
                self.project_root / "src" / "textforensics" / "probe_metrics.py"
            ),
            "textforensics.datasets": str(
                self.project_root / "src" / "textforensics" / "datasets.py"
            ),
            "textforensics.cli": str(self.project_root / "src" / "textforensics" / "cli.py"),
            "textforensics.detection_cache": str(
                self.project_root / "src" / "textforensics" / "detection_cache.py"
            ),
            "textforensics.ledger": str(self.project_root / "src" / "textforensics" / "ledger.py"),
            "textforensics.observatory": str(
                self.project_root / "src" / "textforensics" / "observatory.py"
            ),
            "textforensics.detectors": str(
                self.project_root / "src" / "textforensics" / "detectors.py"
            ),
            "textforensics._build_info": str(
                self.project_root / "src" / "textforensics" / "_build_info.py"
            ),
            "textforensics.web_ui.main": str(
                self.project_root / "src" / "textforensics" / "web_ui/main.py"
            ),
            "textforensics.report": str(self.project_root / "src" / "textforensics" / "report.py"),
            "textforensics.rich_output": str(
                self.project_root / "src" / "textforensics" / "rich_output.py"
            ),
            "textforensics.result_codec": str(
                self.project_root / "src" / "textforensics" / "result_codec.py"
            ),
            "textforensics.bundle_consistency": str(
                self.project_root / "src" / "textforensics" / "bundle_consistency.py"
            ),
            "textforensics.dsse": str(self.project_root / "src" / "textforensics" / "dsse.py"),
            "textforensics.ed25519": str(
                self.project_root / "src" / "textforensics" / "ed25519.py"
            ),
        }
        records = [
            self._record(
                operator=e["operator"],
                occurrence=e["occurrence"],
                start_pos=e["start_pos"],
                end_pos=e["end_pos"],
                outcome="survived",
                module_path=module_paths[e["module"]],
            )
            for e in runtime
        ]
        summary = self.runner.parse_results(records, self.baseline, self.project_root)
        self.assertEqual(summary["total"], 216)
        self.assertEqual(summary["surviving"], 216)
        self.assertEqual(summary["equivalent"], 216)
        self.assertEqual(summary["unexplained_surviving"], 0)
        self.assertEqual(summary["equivalent_mutants"], [e["id"] for e in runtime])
        result = self._check_summary(summary)
        self.assertEqual(result.returncode, 0, result.stdout)
        self.assertIn("accepted as equivalent", result.stdout)

    def test_occurrence_disambiguates_same_position_mutants(self):
        """Two entries at one position differ only by occurrence — and match only their own mutant.

        L1712:21 in verify_bundle_bytes carries occurrences 510 (`2` ->
        `3`, unobservable-value) and 511 (`2` -> `1`, unobservable-value)
        — the report dict's initial exit_code, overwritten on every path
        before return. A survivor with an occurrence that matches neither
        entry (e.g. a hypothetical `2` -> `0`) must stay unexplained
        even though its position matches both entries.
        (The W1 pair at L628:76, occurrences 50/51, is gone: those trust
        entries were dropped in the W2 refresh, so the test moved to the
        F2 re-proof pair; that pair is gone too — the W3 F2 refresh
        re-derived the exit_code position 1365 -> 1686 and renumbered
        the occurrences 486/487 -> 510/511 — so the test moved again;
        the W3 F4 refresh re-derived the exit_code position 1686 -> 1707
        with occurrences unchanged — so the test moved again; the W9
        refresh re-derived the exit_code position 1707 -> 1712 with
        occurrences unchanged — so the test moved again.)
        """
        runtime = {
            e["occurrence"]: e
            for e in self.baseline["entries"]
            if e["kind"] == "unobservable-value"
            and e["module"] == "textforensics._standalone_verify"
            and tuple(e["start_pos"]) == (1712, 21)
        }
        entry_510 = runtime[510]
        entry_511 = runtime[511]
        self.assertEqual(tuple(entry_510["start_pos"]), tuple(entry_511["start_pos"]))
        self.assertEqual(tuple(entry_510["end_pos"]), tuple(entry_511["end_pos"]))

        records = [
            self._record_for_entry(entry_510, "survived"),
            self._record_for_entry(entry_511, "survived"),
            self._record(
                operator="core/NumberReplacer",
                occurrence=99,
                start_pos=(1712, 21),
                end_pos=(1712, 22),
                outcome="survived",
                module_path=str(
                    self.project_root / "src" / "textforensics" / "_standalone_verify.py"
                ),
            ),
        ]
        summary = self.runner.parse_results(records, self.baseline, self.project_root)
        self.assertEqual(summary["surviving"], 3)
        self.assertEqual(summary["equivalent"], 2)
        self.assertEqual(summary["equivalent_mutants"], [entry_510["id"], entry_511["id"]])
        self.assertEqual(summary["unexplained_surviving"], 1)
        result = self._check_summary(summary)
        self.assertEqual(result.returncode, 2, result.stdout)

    def test_stale_runtime_entry_fails_loudly(self):
        """A runtime entry whose function changed fails re-validation (exit 1)."""
        import copy

        runtime = [e for e in self.baseline["entries"] if e["kind"] == "unreachable-condition"]
        cases = {
            "changed fingerprint": (
                "source_fingerprint",
                "0" * 64,
                "fingerprint mismatch",
            ),
            "changed source text": ("source_text", "9", "no longer holds"),
            "changed function": (
                "function",
                "assess_trust_map",
                "enclosing function changed",
            ),
        }
        for name, (field, value, fragment) in cases.items():
            with self.subTest(case=name):
                entry = copy.deepcopy(runtime[0])
                entry[field] = value
                ok, reason = self.runner.validate_baseline_entry(entry, self.project_root)
                self.assertFalse(ok, f"{name} must not validate")
                self.assertIn(fragment, reason)

        entry = copy.deepcopy(runtime[0])
        entry["source_fingerprint"] = "0" * 64
        tampered = copy.deepcopy(self.baseline)
        tampered["entries"] = [entry] + [
            e for e in self.baseline["entries"] if e["id"] != entry["id"]
        ]
        records = [self._record_for_entry(entry, "survived")]
        summary = self.runner.parse_results(records, tampered, self.project_root)
        self.assertEqual(len(summary["stale_baseline_entries"]), 1)
        self.assertEqual(summary["stale_baseline_entries"][0]["id"], entry["id"])
        self.assertEqual(summary["unexplained_surviving"], 1)
        self.assertEqual(summary["equivalent"], 0)
        result = self._check_summary(summary)
        self.assertEqual(result.returncode, 1, result.stdout)
        self.assertIn("stale baseline", result.stdout.lower())

    def test_runtime_entry_fields_required(self):
        """Runtime entries need source_text + source_fingerprint; unknown kinds fail."""
        base = (
            "version = 1\n"
            '[[equivalent]]\nid = "x"\nmodule = "textforensics.trust"\n'
            'operator = "core/NumberReplacer"\noccurrence = 39\n'
            'start_pos = [437, 24]\nend_pos = [437, 25]\nfunction = "build_trust_map"\n'
            'reason = "r"\n'
        )
        cases = {
            "runtime entry missing source_text": (
                base + 'kind = "unreachable-condition"\nsource_fingerprint = "' + "0" * 64 + '"\n'
            ),
            "runtime entry missing source_fingerprint": (
                base + 'kind = "unreachable-condition"\nsource_text = "0"\n'
            ),
            "unobservable-value entry missing source_text": (
                base + 'kind = "unobservable-value"\nsource_fingerprint = "' + "0" * 64 + '"\n'
            ),
            "unobservable-value entry missing source_fingerprint": (
                base + 'kind = "unobservable-value"\nsource_text = "0"\n'
            ),
            "domain-equivalent entry missing source_text": (
                base + 'kind = "domain-equivalent"\nsource_fingerprint = "' + "0" * 64 + '"\n'
            ),
            "domain-equivalent entry missing source_fingerprint": (
                base + 'kind = "domain-equivalent"\nsource_text = "0"\n'
            ),
            "ulp-equivalent entry missing source_text": (
                base
                + 'kind = "ulp-equivalent"\nsource_fingerprint = "'
                + "0" * 64
                + '"\nulp_bound_ulps = 2\nswept_domain = "[-20, 20]"\n'
            ),
            "unknown kind": base + 'kind = "magic"\nannotation = "x"\n',
            "annotation entry missing annotation": (base + 'kind = "arg"\n'),
        }
        for name, text in cases.items():
            with (
                self.subTest(case=name),
                tempfile.NamedTemporaryFile(mode="w", suffix=".toml", delete=False) as f,
            ):
                f.write(text)
                temp_path = f.name
            try:
                with self.assertRaises(ValueError):
                    self.runner.load_baseline(Path(temp_path))
            finally:
                Path(temp_path).unlink(missing_ok=True)

    def test_unobservable_value_entry_validates(self):
        """A well-formed "unobservable-value" entry re-validates.

        The entry is built with the runner's own helpers (enclosing
        function + fingerprint from the current policy.py source) at
        the real position of the `2` in `"validated": 2`
        (CapabilityPolicyEngine.evaluate, L782:33) — the dispatch for
        the new runtime kind must accept it exactly like an
        unreachable-condition entry.
        """
        import ast

        source = (self.project_root / "src" / "textforensics" / "policy.py").read_text()
        tree = ast.parse(source)
        name, node = self.runner._enclosing_function(tree, 782, 33)
        self.assertEqual(name, "CapabilityPolicyEngine.evaluate")
        entry = {
            "id": "test:unobservable-value",
            "module": "textforensics.policy",
            "operator": "core/NumberReplacer",
            "occurrence": 4,
            "start_pos": [782, 33],
            "end_pos": [782, 34],
            "function": name,
            "kind": "unobservable-value",
            "reason": "synthetic test entry",
            "source_text": "2",
            "source_fingerprint": self.runner._function_fingerprint(source, node),
        }
        ok, reason = self.runner.validate_baseline_entry(entry, self.project_root)
        self.assertTrue(ok, f"unobservable-value entry must validate: {reason}")

    def _synthetic_domain_equivalent_entry(self):
        """A well-formed synthetic "domain-equivalent" entry.

        Built with the runner's own helpers at the real position of the
        `2` in `"validated": 2` (CapabilityPolicyEngine.evaluate,
        L782:33); the reason names the proof shape (closed-domain value
        identity), as the kind requires.
        """
        import ast

        source = (self.project_root / "src" / "textforensics" / "policy.py").read_text()
        tree = ast.parse(source)
        name, node = self.runner._enclosing_function(tree, 782, 33)
        self.assertEqual(name, "CapabilityPolicyEngine.evaluate")
        return {
            "id": "test:domain-equivalent",
            "module": "textforensics.policy",
            "operator": "core/NumberReplacer",
            # The other NumberReplacer variant at this literal is
            # already in the baseline at occurrence 4.
            "occurrence": 5,
            "start_pos": [782, 33],
            "end_pos": [782, 34],
            "function": name,
            "kind": "domain-equivalent",
            "reason": (
                "closed-domain value identity in CapabilityPolicyEngine.evaluate: "
                "the replacement coincides with the original on every value "
                "the expression can take (source_text 2)"
            ),
            "source_text": "2",
            "source_fingerprint": self.runner._function_fingerprint(source, node),
        }

    def _synthetic_ulp_equivalent_entry(self):
        """A well-formed synthetic "ulp-equivalent" entry.

        Built with the runner's own helpers at the real position of the
        `>=` in `_sigmoid`'s `if value >= 0.0:`, with a sweep bound
        and domain for the synthetic record.
        """
        import ast

        source = (self.project_root / "src" / "textforensics" / "calibration.py").read_text()
        tree = ast.parse(source)
        condition = "    if value >= 0.0:"
        line = source.splitlines().index(condition) + 1
        column = condition.index(">=")
        name, node = self.runner._enclosing_function(tree, line, column)
        self.assertEqual(name, "_sigmoid")
        return {
            "id": "test:ulp-equivalent",
            "module": "textforensics.calibration",
            "operator": "core/ReplaceComparisonOperator_GtE_LtE",
            "occurrence": 0,
            "start_pos": [line, column],
            "end_pos": [line, column + 2],
            "function": name,
            "kind": "ulp-equivalent",
            "reason": ("synthetic measured bound in _sigmoid for validator tests (source_text >=)"),
            "source_text": ">=",
            "source_fingerprint": self.runner._function_fingerprint(source, node),
            "ulp_bound_ulps": 2,
            "swept_domain": "[-20, 20], 40,000 points",
        }

    def test_domain_equivalent_entry_validates(self):
        """A well-formed "domain-equivalent" entry re-validates.

        The kind reuses `_validate_runtime_entry` exactly (source_text
        + enclosing-function fingerprint + function name), mirroring
        "unobservable-value"; no new fields are required for it.
        """
        entry = self._synthetic_domain_equivalent_entry()
        self.assertNotIn("ulp_bound_ulps", entry)
        self.assertNotIn("swept_domain", entry)
        ok, reason = self.runner.validate_baseline_entry(entry, self.project_root)
        self.assertTrue(ok, f"domain-equivalent entry must validate: {reason}")

    def test_ulp_equivalent_entry_validates(self):
        """A well-formed "ulp-equivalent" entry re-validates.

        Same runtime pinning as the other runtime kinds, plus the two
        required per-entry fields (bound + swept domain).
        """
        entry = self._synthetic_ulp_equivalent_entry()
        ok, reason = self.runner.validate_baseline_entry(entry, self.project_root)
        self.assertTrue(ok, f"ulp-equivalent entry must validate: {reason}")

    def test_stale_new_kind_entry_fails_loudly(self):
        """A new-kind entry whose source no longer matches fails (exit 1)."""
        import copy

        for entry in (
            self._synthetic_domain_equivalent_entry(),
            self._synthetic_ulp_equivalent_entry(),
        ):
            with self.subTest(kind=entry["kind"]):
                stale = copy.deepcopy(entry)
                stale["source_fingerprint"] = "0" * 64
                ok, reason = self.runner.validate_baseline_entry(stale, self.project_root)
                self.assertFalse(ok, f"stale {entry['kind']} entry must not validate")
                self.assertIn("fingerprint mismatch", reason)

                tampered = copy.deepcopy(self.baseline)
                tampered["entries"] = [stale] + self.baseline["entries"]
                records = [self._record_for_entry(stale, "survived")]
                summary = self.runner.parse_results(records, tampered, self.project_root)
                self.assertEqual(len(summary["stale_baseline_entries"]), 1)
                self.assertEqual(summary["stale_baseline_entries"][0]["id"], entry["id"])
                self.assertEqual(summary["unexplained_surviving"], 1)
                self.assertEqual(summary["equivalent"], 0)
                result = self._check_summary(summary)
                self.assertEqual(result.returncode, 1, result.stdout)
                self.assertIn("stale baseline", result.stdout.lower())

    def test_ulp_equivalent_fields_required(self):
        """An "ulp-equivalent" entry without bound/domain is rejected.

        Both at load time (ValueError from `load_baseline`) and at
        re-validation time (a synthetic dict that bypasses the loader
        still fails `validate_baseline_entry`). Other kinds must NOT
        require these fields: a "domain-equivalent" entry without them
        loads and validates (see
        `test_domain_equivalent_entry_validates`).
        """
        import copy
        import tempfile

        base = (
            "version = 1\n"
            '[[equivalent]]\nid = "x"\nmodule = "textforensics.calibration"\n'
            'operator = "core/ReplaceComparisonOperator_GtE_Gt"\noccurrence = 2\n'
            'start_pos = [160, 16]\nend_pos = [160, 19]\nfunction = "_sigmoid"\n'
            'reason = "r"\nsource_text = "0.0"\nsource_fingerprint = "' + "0" * 64 + '"\n'
        )
        cases = {
            "missing ulp_bound_ulps": (
                base + 'kind = "ulp-equivalent"\nswept_domain = "[-20, 20]"\n'
            ),
            "missing swept_domain": (base + 'kind = "ulp-equivalent"\nulp_bound_ulps = 2\n'),
            "negative bound": (
                base
                + 'kind = "ulp-equivalent"\nulp_bound_ulps = -1\n'
                + 'swept_domain = "[-20, 20]"\n'
            ),
            "non-integer bound": (
                base
                + 'kind = "ulp-equivalent"\nulp_bound_ulps = "2"\n'
                + 'swept_domain = "[-20, 20]"\n'
            ),
            "empty swept_domain": (
                base + 'kind = "ulp-equivalent"\nulp_bound_ulps = 2\n' + 'swept_domain = ""\n'
            ),
        }
        for name, text in cases.items():
            with (
                self.subTest(case=name),
                tempfile.NamedTemporaryFile(mode="w", suffix=".toml", delete=False) as f,
            ):
                f.write(text)
                temp_path = f.name
            try:
                with self.assertRaises(ValueError, msg=name):
                    self.runner.load_baseline(Path(temp_path))
            finally:
                Path(temp_path).unlink(missing_ok=True)

        # Re-validation rejects them too, even without the loader.
        entry = self._synthetic_ulp_equivalent_entry()
        tampered_cases = {
            "missing ulp_bound_ulps": ("ulp_bound_ulps", None),
            "missing swept_domain": ("swept_domain", None),
            "negative bound": ("ulp_bound_ulps", -1),
            "non-integer bound": ("ulp_bound_ulps", "2"),
            "boolean bound": ("ulp_bound_ulps", True),
            "empty swept_domain": ("swept_domain", ""),
        }
        for name, (field, value) in tampered_cases.items():
            with self.subTest(case=name):
                tampered = copy.deepcopy(entry)
                if value is None:
                    del tampered[field]
                else:
                    tampered[field] = value
                ok, reason = self.runner.validate_baseline_entry(tampered, self.project_root)
                self.assertFalse(ok, f"{name} must not validate")
                self.assertIn(field, reason)

    def test_ulp_equivalent_zero_bound_accepted(self):
        """An "ulp-equivalent" entry with bound 0 loads and validates.

        A bound of 0 is a measured value — no observed difference over
        the swept domain (e.g. the `_sigmoid` `>=` -> `>` mutant, whose
        two branches compute exactly 0.5 at value == 0.0) — not a
        missing bound. Both at load time (no ValueError from
        `load_baseline`) and at re-validation time
        (`validate_baseline_entry` on a synthetic dict).
        """
        import tempfile

        text = (
            "version = 1\n"
            '[[equivalent]]\nid = "x"\nmodule = "textforensics.calibration"\n'
            'operator = "core/ReplaceComparisonOperator_GtE_Gt"\noccurrence = 2\n'
            'start_pos = [160, 16]\nend_pos = [160, 19]\nfunction = "_sigmoid"\n'
            'reason = "r"\nsource_text = "0.0"\nsource_fingerprint = "' + "0" * 64 + '"\n'
            'kind = "ulp-equivalent"\nulp_bound_ulps = 0\n'
            'swept_domain = "[-20, 20]"\n'
        )
        with tempfile.NamedTemporaryFile(mode="w", suffix=".toml", delete=False) as f:
            f.write(text)
            temp_path = f.name
        try:
            baseline = self.runner.load_baseline(Path(temp_path))
        finally:
            Path(temp_path).unlink(missing_ok=True)
        self.assertEqual(len(baseline["entries"]), 1)
        self.assertEqual(baseline["entries"][0]["ulp_bound_ulps"], 0)

        # Re-validation accepts it too.
        entry = self._synthetic_ulp_equivalent_entry()
        entry["ulp_bound_ulps"] = 0
        ok, reason = self.runner.validate_baseline_entry(entry, self.project_root)
        self.assertTrue(ok, f"bound-0 ulp-equivalent entry must validate: {reason}")

    def test_incompetent_with_worker_exception_is_not_an_error(self):
        """A worker exception with test_outcome "incompetent" parses as incompetent.

        Regression test for the calibration prefix error-1: cosmic-ray
        8.7.0's ExceptionReplacer crashed inside the operator (before
        any mutant code existed), arriving as worker_outcome="exception"
        with test_outcome="incompetent". There is no behaviour to kill
        or baseline, so it must not count as an error — but a worker
        exception with any other test_outcome stays an error.
        """
        incompetent = self._record(
            operator="core/ExceptionReplacer",
            occurrence=5,
            start_pos=(727, 10),
            end_pos=(727, 20),
            outcome="incompetent",
        )
        incompetent["result"]["worker_outcome"] = "exception"
        summary = self.runner.parse_results([incompetent], self.baseline, self.project_root)
        self.assertEqual(summary["total"], 1)
        self.assertEqual(summary["incompetent"], 1)
        self.assertEqual(summary["error"], 0)
        self.assertEqual(summary["killed"], 0)
        self.assertEqual(summary["surviving"], 0)

        for outcome in ("killed", "survived", "timeout"):
            with self.subTest(outcome=outcome):
                record = self._record(
                    operator="core/ExceptionReplacer",
                    occurrence=5,
                    start_pos=(727, 10),
                    end_pos=(727, 20),
                    outcome=outcome,
                )
                record["result"]["worker_outcome"] = "exception"
                summary = self.runner.parse_results([record], self.baseline, self.project_root)
                self.assertEqual(summary["error"], 1, f"{outcome} + exception must stay an error")
                self.assertEqual(summary["incompetent"], 0)

    def test_decorator_position_entry_validates(self):
        """A runtime entry on a decorator line re-validates.

        The `4` in `@lru_cache(maxsize=4)` (L1022:19) sits on the
        decorator line, above the `def` line: the enclosing-function
        lookup and the function fingerprint must both cover the
        decorator, or the entry for it could never validate.
        """
        import ast

        source = (self.project_root / "src" / "textforensics" / "policy.py").read_text()
        tree = ast.parse(source)
        name, node = self.runner._enclosing_function(tree, 1022, 19)
        self.assertEqual(name, "_load_enterprise_policy_schema")
        entry = {
            "id": "test:decorator-position",
            "module": "textforensics.policy",
            "operator": "core/NumberReplacer",
            "occurrence": 12,
            "start_pos": [1022, 19],
            "end_pos": [1022, 20],
            "function": name,
            "kind": "unobservable-value",
            "reason": "synthetic test entry",
            "source_text": "4",
            "source_fingerprint": self.runner._function_fingerprint(source, node),
        }
        ok, reason = self.runner.validate_baseline_entry(entry, self.project_root)
        self.assertTrue(ok, f"decorator-position entry must validate: {reason}")
        # The fingerprint pins the decorator: changing maxsize must
        # change the fingerprint.
        changed = source.replace("@lru_cache(maxsize=4)", "@lru_cache(maxsize=9)", 1)
        changed_tree = ast.parse(changed)
        _, changed_node = self.runner._enclosing_function(changed_tree, 1022, 19)
        self.assertNotEqual(
            self.runner._function_fingerprint(changed, changed_node),
            entry["source_fingerprint"],
        )

    def test_malformed_baseline_rejected(self):
        """Wrong version / missing field / duplicate id fail loudly at load."""
        cases = {
            "wrong version": "version = 2\n",
            "missing field": (
                'version = 1\n[[equivalent]]\nid = "x"\nmodule = "textforensics.trust"\n'
            ),
            "duplicate id": (
                "version = 1\n"
                '[[equivalent]]\nid = "dup"\nmodule = "textforensics.trust"\n'
                'operator = "core/ReplaceBinaryOperator_BitOr_Add"\noccurrence = 0\n'
                'start_pos = [130, 53]\nend_pos = [130, 54]\nfunction = "TrustMap.dimension"\n'
                'kind = "return"\nannotation = "TrustDimension | None"\nreason = "r"\n'
                '[[equivalent]]\nid = "dup"\nmodule = "textforensics.trust"\n'
                'operator = "core/ReplaceBinaryOperator_BitOr_BitAnd"\noccurrence = 0\n'
                'start_pos = [130, 53]\nend_pos = [130, 54]\nfunction = "TrustMap.dimension"\n'
                'kind = "return"\nannotation = "TrustDimension | None"\nreason = "r"\n'
            ),
        }
        for name, text in cases.items():
            with (
                self.subTest(case=name),
                tempfile.NamedTemporaryFile(mode="w", suffix=".toml", delete=False) as f,
            ):
                f.write(text)
                temp_path = f.name
            try:
                with self.assertRaises(ValueError):
                    self.runner.load_baseline(Path(temp_path))
            finally:
                Path(temp_path).unlink(missing_ok=True)

    def test_explicit_missing_baseline_file_fails(self):
        """--baseline pointing at a missing file fails loudly (exit 1)."""
        result = subprocess.run(
            [
                sys.executable,
                str(self.project_root / "scripts" / "run_mutation.py"),
                "--baseline",
                "/tmp/definitely-not-a-baseline.toml",
                "--mode",
                "diff",
                "--base-sha",
                "HEAD",
            ],
            capture_output=True,
            text=True,
            cwd=self.project_root,
            timeout=60,
        )
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertIn("Baseline file not found", result.stderr)


class MutationWorkflowTests(unittest.TestCase):
    """Test that the workflow and the runner agree (defects 1–3 regressions)."""

    @classmethod
    def setUpClass(cls):
        cls.project_root = Path(__file__).parent.parent
        cls.workflow = cls.project_root / ".github" / "workflows" / "mutation.yml"
        cls.runner = _load_runner(cls.project_root / "scripts" / "run_mutation.py")

    def test_workflow_module_filter_matches_runner(self):
        """The workflow grep list must match run_mutation.py target_modules."""
        import yaml

        with open(self.workflow) as f:
            workflow = yaml.safe_load(f)
        get_changed = next(
            s
            for s in workflow["jobs"]["mutation-diff"]["steps"]
            if s["name"] == "Get changed files"
        )
        script = get_changed["run"]
        for module in self.runner.TARGET_MODULES:
            stem = module.split(".")[-1]
            self.assertIn(stem, script, f"Workflow filter omits target module {module}")
        for stale in ("threshold_selection", "robustness"):
            self.assertNotIn(stale, script, f"Workflow filter still lists stale module {stale}")

    def test_workflow_writes_changed_files_output(self):
        """The Get changed files step must write changed_files to $GITHUB_OUTPUT."""
        import yaml

        with open(self.workflow) as f:
            workflow = yaml.safe_load(f)
        get_changed = next(
            s
            for s in workflow["jobs"]["mutation-diff"]["steps"]
            if s["name"] == "Get changed files"
        )
        script = get_changed["run"]
        self.assertIn("changed_files<<EOF", script)
        self.assertIn("$GITHUB_OUTPUT", script)

    def test_workflow_push_base_is_event_before(self):
        """Push events must diff against github.event.before, not origin/main."""
        import yaml

        with open(self.workflow) as f:
            workflow = yaml.safe_load(f)
        get_changed = next(
            s
            for s in workflow["jobs"]["mutation-diff"]["steps"]
            if s["name"] == "Get changed files"
        )
        script = get_changed["run"]
        self.assertEqual(get_changed["env"]["PUSH_BASE_SHA"], "${{ github.event.before }}")
        self.assertIn('push) BASE_SHA="$PUSH_BASE_SHA"', script)
        self.assertNotIn('BASE_SHA="origin/main"', script)
        self.assertEqual(
            get_changed["env"]["PR_BASE_SHA"], "${{ github.event.pull_request.base.sha }}"
        )
        self.assertIn('pull_request) BASE_SHA="$PR_BASE_SHA"', script)

    def test_workflow_dispatch_diff_selects_diff_job_and_base(self):
        import yaml

        workflow = yaml.safe_load(self.workflow.read_text(encoding="utf-8"))
        diff = workflow["jobs"]["mutation-diff"]
        full = workflow["jobs"]["mutation-full"]
        self.assertIn("inputs.mode == 'diff'", diff["if"])
        self.assertIn("inputs.mode != 'diff'", full["if"])
        get_changed = next(s for s in diff["steps"] if s["name"] == "Get changed files")
        self.assertEqual(get_changed["env"]["MANUAL_BASE_SHA"], "${{ inputs.base-sha }}")
        self.assertIn('workflow_dispatch) BASE_SHA="$MANUAL_BASE_SHA"', get_changed["run"])

    def test_workflow_no_mutation_summary_has_marker(self):
        """The No mutation needed step must write the skipped_reason marker."""
        import yaml

        with open(self.workflow) as f:
            workflow = yaml.safe_load(f)
        no_mutation = next(
            s
            for s in workflow["jobs"]["mutation-diff"]["steps"]
            if s["name"] == "No mutation needed"
        )
        self.assertIn("no-relevant-changes", no_mutation["run"])


if __name__ == "__main__":
    unittest.main()
