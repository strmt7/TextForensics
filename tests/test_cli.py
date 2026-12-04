import hashlib
import io
import json
import subprocess
import sys
import tempfile
import unittest
from importlib.resources import files
from pathlib import Path
from unittest.mock import patch

from textforensics.cli import _read_text
from textforensics.config import Settings
from textforensics.constants import (
    EXIT_DOWNGRADED,
    EXIT_ERROR,
    EXIT_INCOMPLETE,
    EXIT_OK,
)

TEXT = (
    "I ran this test yesterday. The first result looked odd, so I "
    "changed one cable, repeated it, and wrote down the second result."
)


class CliTests(unittest.TestCase):
    def run_cli(self, *args, input_text=None):
        return subprocess.run(
            [sys.executable, "-m", "textforensics.cli", *args],
            input=input_text,
            text=True,
            capture_output=True,
            check=False,
        )

    def test_version(self):
        result = self.run_cli("--version")
        self.assertEqual(result.returncode, EXIT_OK)
        self.assertIn("textforensics", result.stdout.lower())

    def test_check_source_groups_emits_reusable_proof_and_status(self):
        from textforensics import prove_disjointness

        with tempfile.TemporaryDirectory() as tmp:
            fit = Path(tmp) / "fit.jsonl"
            evaluation = Path(tmp) / "evaluation.jsonl"
            fit.write_text(
                '{"text":"The original source.","label":"human","source_document_id":"original"}\n',
                encoding="utf-8",
            )
            cases = (
                ('{"text":"An independent source.","label":"human"}\n', EXIT_OK, "verified"),
                (
                    '{"text":"A revised source.","label":"human","source_document_id":"original"}\n',
                    EXIT_DOWNGRADED,
                    "contaminated",
                ),
                ("invalid JSON\n", EXIT_INCOMPLETE, "unknown"),
            )
            for data, exit_code, status in cases:
                with self.subTest(status=status):
                    evaluation.write_text(data, encoding="utf-8")
                    result = self.run_cli("check", str(fit), str(evaluation), "--source-groups")
                    self.assertEqual(result.returncode, exit_code, result.stderr)
                    proof = json.loads(result.stdout)
                    self.assertEqual(proof["status"], status)
                    self.assertEqual(proof, prove_disjointness(fit, evaluation).to_dict())
                    if status == "contaminated":
                        self.assertEqual(proof["overlap_count"], 0)
                        self.assertEqual(proof["group_overlap_count"], 1)
                        sample_only = self.run_cli("check", str(fit), str(evaluation))
                        self.assertEqual(sample_only.returncode, EXIT_OK, sample_only.stderr)
                        self.assertTrue(json.loads(sample_only.stdout)["disjoint"])

    def test_mixed_origin_spans_bind_to_the_selected_source_across_transports(self):
        sentences = ["First 🪶 e\u0301 entry.", "Repeated line.", "Repeated line.", "Last line."]
        source = f"\u2003 {sentences[0]}\r\n{sentences[1]}\r{sentences[2]}\n\t{sentences[3]}\r\n"
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "mixed.txt"
            path.write_bytes(source.encode("utf-8"))
            for profile in ([], ["--analysis-profile", "canonical-lf/v1"]):
                text = source.replace("\r\n", "\n").replace("\r", "\n") if profile else source
                reports = []
                for args in (["--file", str(path)], ["--text", source], []):
                    with self.subTest(profile=profile, transport=args[:1] or "stdin"):
                        result = subprocess.run(
                            [
                                sys.executable,
                                "-m",
                                "textforensics.cli",
                                "mixed-origin",
                                "--json",
                                "--no-adversarial",
                                *profile,
                                *args,
                            ],
                            input=None if args else source.encode("utf-8"),
                            capture_output=True,
                        )
                        self.assertEqual(result.returncode, EXIT_DOWNGRADED, result.stderr)
                        report = json.loads(result.stdout)
                        reports.append(report)
                        self.assertEqual(report["input"]["char_count"], len(text))
                        self.assertEqual(
                            report["input"]["content_hash"],
                            "sha256:" + hashlib.sha256(text.encode()).hexdigest(),
                        )
                        cursor = 0
                        for item, sentence in zip(report["segments"], sentences, strict=True):
                            start = text.index(sentence, cursor)
                            cursor = start + len(sentence)
                            self.assertEqual(item["span"], [start, cursor])
                            self.assertEqual(
                                item["text_hash"],
                                "sha256:" + hashlib.sha256(sentence.encode()).hexdigest(),
                            )
                self.assertEqual(reports[0], reports[1])
                self.assertEqual(reports[0], reports[2])

    def test_scan_json_from_stdin(self):
        result = self.run_cli("scan", "--json", input_text=TEXT)
        self.assertEqual(result.returncode, EXIT_OK, result.stderr)
        payload = json.loads(result.stdout)
        self.assertIn("diagnostic_reliability", payload)
        self.assertIn("confidence_semantics", payload)

    def test_drift_reports_refuse_to_replace_corpus_or_snapshots(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            corpus = root / "corpus.json"
            samples = files("textforensics").joinpath("data", "drift_corpus.json").read_bytes()
            corpus.write_bytes(samples)
            baseline, current = root / "baseline.json", root / "current.json"
            for path in (baseline, current):
                result = self.run_cli("drift", "snapshot", "--corpus", str(corpus), "-o", str(path))
                self.assertEqual(result.returncode, EXIT_OK, result.stderr)
            originals = {path: path.read_bytes() for path in (corpus, baseline, current)}
            cases = [(["snapshot"], corpus)] + [
                ([command, str(baseline), str(current)], destination)
                for command in ("compare", "report")
                for destination in originals
            ]
            for command, destination in cases:
                with self.subTest(command=command, destination=destination):
                    result = self.run_cli(
                        "drift", *command, "--corpus", str(corpus), "-o", str(destination)
                    )
                    self.assertEqual(result.returncode, EXIT_ERROR, result.stderr)
                    self.assertIn("output path distinct from the input file", result.stderr)
                    self.assertEqual(result.stdout, "")
                    self.assertEqual({path: path.read_bytes() for path in originals}, originals)

    def test_analysis_outputs_refuse_to_replace_input_files(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            draft = root / "draft.txt"
            fit, evaluation = root / "fit.jsonl", root / "evaluation.jsonl"
            draft.write_bytes(TEXT.encode())
            for path in (fit, evaluation):
                path.write_bytes(
                    "".join(
                        json.dumps({"label": label, "text": f"{path.stem}. {text}"}) + "\n"
                        for label, text in (
                            ("human", TEXT),
                            ("ai", "Furthermore, a robust approach."),
                        )
                    ).encode()
                )
            cases = [
                (["report", "--file", str(draft)], draft),
                (["case", "export", "--file", str(draft)], draft),
                (["mixed-origin", "--file", str(draft), "--no-adversarial"], draft),
                (["calibrate", str(fit)], fit),
                (["fingerprint", str(fit), "--name", "fixture"], fit),
                (["select-threshold", str(fit)], fit),
                (["benchmark-native", str(evaluation)], evaluation),
                (["benchmark-native", str(evaluation), "--development-dataset", str(fit)], fit),
                (["check", str(fit), str(evaluation)], fit),
                (["check", str(fit), str(evaluation)], evaluation),
            ]
            original = {path: path.read_bytes() for path in (draft, fit, evaluation)}
            for args, destination in cases:
                with self.subTest(args=args, destination=destination):
                    result = self.run_cli(*args, "-o", str(destination))
                    self.assertEqual(result.returncode, EXIT_ERROR, result.stderr)
                    self.assertIn("output path distinct from the input file", result.stderr)
                    self.assertEqual(result.stdout, "")
                    self.assertEqual({path: path.read_bytes() for path in original}, original)

    def test_localize_reports_refuse_to_replace_either_input(self):
        with tempfile.TemporaryDirectory() as tmp:
            before, after = Path(tmp) / "before.txt", Path(tmp) / "after.txt"
            originals = (TEXT.encode(), (TEXT + " The revised version ends here.").encode())
            for path, data in zip((before, after), originals, strict=True):
                path.write_bytes(data)
            cases = [
                (["diff", str(before), str(after)], before),
                (["diff", str(before), str(after)], after),
                (["segments", str(before)], before),
                (["--file", str(before)], before),
                (["anomalies", "--file", str(before), "--include-reference"], before),
            ]
            for args, destination in cases:
                with self.subTest(args=args, destination=destination):
                    result = self.run_cli("localize", *args, "-o", str(destination))
                    self.assertEqual(result.returncode, EXIT_ERROR, result.stderr)
                    self.assertIn("output path distinct from the input file", result.stderr)
                    self.assertEqual(result.stdout, "")
                    self.assertEqual((before.read_bytes(), after.read_bytes()), originals)

    def test_localize_rejects_an_output_symlink_to_the_source(self):
        with tempfile.TemporaryDirectory() as tmp:
            source, alias = Path(tmp) / "source.txt", Path(tmp) / "alias.json"
            source.write_bytes(TEXT.encode())
            try:
                alias.symlink_to(source.name)
            except (OSError, NotImplementedError):
                self.skipTest("This environment cannot create file symlinks.")
            result = self.run_cli("localize", "segments", str(source), "-o", str(alias))
            self.assertEqual(result.returncode, EXIT_ERROR, result.stderr)
            self.assertIn("output path distinct from the input file", result.stderr)
            self.assertTrue(alias.is_symlink())
            self.assertEqual(source.read_bytes(), TEXT.encode())

    def test_exact_stdin_counts_utf8_bytes_before_decoding(self):
        text = "é\r\n"
        settings = Settings(max_input_bytes=4)
        with (
            io.TextIOWrapper(io.BytesIO(text.encode()), encoding="utf-8", newline=None) as stream,
            patch.object(sys, "stdin", stream),
        ):
            self.assertEqual(_read_text(None, settings, preserve_newlines=True), text)
        with (
            io.TextIOWrapper(io.BytesIO(b"abcd\xc3\xa9"), encoding="utf-8") as stream,
            patch.object(sys, "stdin", stream),
            self.assertRaisesRegex(ValueError, "input limit of 4 bytes"),
        ):
            _read_text(None, settings, preserve_newlines=True)
        with patch.object(sys, "stdin", io.StringIO(text)):
            self.assertEqual(_read_text(None, settings, preserve_newlines=True), text)

    def test_case_export_verify_and_tamper(self):
        with tempfile.TemporaryDirectory() as tmp:
            source = Path(tmp) / "source.txt"
            case = Path(tmp) / "case.json"
            source.write_text(TEXT, encoding="utf-8")

            exported = self.run_cli(
                "case",
                "export",
                "--file",
                str(source),
                "--output",
                str(case),
            )
            self.assertEqual(exported.returncode, EXIT_OK, exported.stderr)
            self.assertTrue(case.exists())
            self.assertNotIn(TEXT, case.read_text(encoding="utf-8"))

            verified = self.run_cli("case", "verify", str(case))
            self.assertEqual(verified.returncode, EXIT_OK, verified.stderr)
            self.assertTrue(json.loads(verified.stdout)["valid"])

            payload = json.loads(case.read_text(encoding="utf-8"))
            payload["forensic_bundle"]["content_sha256"] = "0" * 64
            case.write_text(json.dumps(payload), encoding="utf-8")

            tampered = self.run_cli("case", "verify", str(case))
            # Tampered case: MPL exit 1 (seal failed), not 2 (incomplete).
            self.assertEqual(tampered.returncode, EXIT_DOWNGRADED)
            self.assertFalse(json.loads(tampered.stdout)["valid"])

    def test_remote_bind_guard_surfaces_clean_error(self):
        result = self.run_cli(
            "web",
            "--host",
            "0.0.0.0",
            "--no-browser",
        )
        self.assertEqual(result.returncode, EXIT_ERROR)
        self.assertIn("Refusing to bind", result.stderr)

    def test_verify_command_with_case_file(self):
        """The verify command should verify a case file through N-version replay."""
        with tempfile.TemporaryDirectory() as tmp:
            source = Path(tmp) / "source.txt"
            case = Path(tmp) / "case.json"
            source.write_text(TEXT, encoding="utf-8")

            # Export a case file
            export = self.run_cli(
                "case",
                "export",
                "--file",
                str(source),
                "--output",
                str(case),
            )
            self.assertEqual(export.returncode, EXIT_OK, export.stderr)

            # Verify it with the new verify command
            result = self.run_cli("verify", str(case))
            self.assertEqual(result.returncode, EXIT_OK, result.stderr)
            payload = json.loads(result.stdout)
            self.assertTrue(payload.get("overall_valid", False))

    def test_verify_command_with_tampered_case_file(self):
        """Tampered case file should fail verification."""
        with tempfile.TemporaryDirectory() as tmp:
            source = Path(tmp) / "source.txt"
            case = Path(tmp) / "case.json"
            source.write_text(TEXT, encoding="utf-8")

            # Export a case file
            export = self.run_cli(
                "case",
                "export",
                "--file",
                str(source),
                "--output",
                str(case),
            )
            self.assertEqual(export.returncode, EXIT_OK)

            # Tamper with it
            payload = json.loads(case.read_text(encoding="utf-8"))
            payload["forensic_bundle"]["trust_map"]["overall"] = "strong"
            case.write_text(json.dumps(payload), encoding="utf-8")

            # Verify should fail
            result = self.run_cli("verify", str(case))
            self.assertEqual(result.returncode, EXIT_INCOMPLETE)
            self.assertFalse(json.loads(result.stdout).get("overall_valid", True))

    def test_verify_requires_artifacts(self):
        for args in (("verify",), ("verify", "--all")):
            with self.subTest(args=args):
                result = self.run_cli(*args)
                self.assertEqual(result.returncode, EXIT_ERROR)
                self.assertIn("No artifacts provided", result.stdout)

    def test_exit_codes_match_constants(self):
        """Exit codes should match the defined constants."""
        self.assertEqual(EXIT_OK, 0)
        self.assertEqual(EXIT_DOWNGRADED, 1)
        self.assertEqual(EXIT_INCOMPLETE, 2)
        self.assertEqual(EXIT_ERROR, 3)

    def test_build_info_outputs_json(self):
        """build-info should output valid JSON with required fields."""
        result = self.run_cli("build-info")
        self.assertEqual(result.returncode, EXIT_OK, result.stderr)
        payload = json.loads(result.stdout)
        # Required fields
        self.assertIn("source_commit", payload)
        self.assertIn("source_commit_verified", payload)
        self.assertIn("python_version", payload)
        self.assertIn("dependencies_sha256", payload)
        self.assertIn("api_version", payload)
        self.assertIn("api_spec_sha256", payload)
        self.assertIn("detector_adapter_api_sha256", payload)
        self.assertIn("calibration_format_version", payload)
        self.assertIn("benchmark_format_version", payload)
        self.assertIn("contract_info", payload)
        # source_commit should be a non-empty string
        self.assertIsInstance(payload["source_commit"], str)
        self.assertGreater(len(payload["source_commit"]), 0)

    def test_build_info_verify_returns_valid(self):
        """build-info --verify should return a verification report."""
        result = self.run_cli("build-info", "--verify")
        self.assertEqual(result.returncode, EXIT_OK, result.stderr)
        payload = json.loads(result.stdout)
        self.assertIn("valid", payload)
        self.assertIn("checks", payload)
        self.assertIn("errors", payload)
        self.assertIsInstance(payload["valid"], bool)
        self.assertIsInstance(payload["checks"], list)
        self.assertIsInstance(payload["errors"], list)


if __name__ == "__main__":
    unittest.main()
