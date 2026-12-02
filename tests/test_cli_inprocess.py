from __future__ import annotations

import argparse
import hashlib
import json
import sys
import tempfile
import unittest
from html import escape
from io import StringIO
from pathlib import Path
from unittest.mock import patch

from textforensics.cli import build_parser, main
from textforensics.constants import (
    EXIT_DOWNGRADED,
    EXIT_ERROR,
    EXIT_OK,
)

TEXT = (
    "I ran this test yesterday. The first result looked odd, so I "
    "changed one cable, repeated it, and wrote down the second result."
)

FORMULAIC = (
    "Furthermore, it is important to note that this robust solution "
    "seamlessly unlocks the potential."
)


class CliInProcessTests(unittest.TestCase):
    """In-process CLI tests for line coverage (not subprocess)."""

    def _run_main(self, argv: list[str], stdin: str | None = None) -> tuple[int, str, str]:
        """Run main() with given argv and stdin, return (exit_code, stdout, stderr)."""
        old_argv = sys.argv
        old_stdin = sys.stdin
        old_stdout = sys.stdout
        old_stderr = sys.stderr
        try:
            sys.argv = ["textforensics", *argv]
            if stdin is not None:
                sys.stdin = StringIO(stdin)
            sys.stdout = StringIO()
            sys.stderr = StringIO()
            exit_code = main()
            return exit_code, sys.stdout.getvalue(), sys.stderr.getvalue()
        except SystemExit as e:
            return e.code, sys.stdout.getvalue(), sys.stderr.getvalue()
        finally:
            sys.argv = old_argv
            sys.stdin = old_stdin
            sys.stdout = old_stdout
            sys.stderr = old_stderr

    def test_version(self):
        code, out, err = self._run_main(["--version"])
        self.assertEqual(code, EXIT_OK)
        self.assertIn("textforensics", out.lower())

    def test_scan_json_from_stdin(self):
        code, out, err = self._run_main(["scan", "--json"], stdin=TEXT)
        self.assertEqual(code, EXIT_OK, err)
        payload = json.loads(out)
        self.assertIn("diagnostic_reliability", payload)
        self.assertIn("confidence_semantics", payload)

    def test_scan_json_from_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            source = Path(tmp) / "source.txt"
            source.write_text(TEXT, encoding="utf-8")
            code, out, err = self._run_main(["scan", "--json", "--file", str(source)])
            self.assertEqual(code, EXIT_OK, err)
            payload = json.loads(out)
            self.assertIn("diagnostic_reliability", payload)

    def test_audit_json_from_stdin(self):
        # audit outputs JSON by default (no --json flag)
        code, out, err = self._run_main(["audit"], stdin=FORMULAIC)
        self.assertEqual(code, EXIT_OK, err)
        issues = json.loads(out)
        self.assertTrue(any("stock_phrasing" in i["issue"] for i in issues))

    def test_localize_json(self):
        # localize outputs JSON by default
        code, out, err = self._run_main(["localize", "--sentences", "2"], stdin=TEXT * 2)
        self.assertEqual(code, EXIT_OK, err)
        segments = json.loads(out)
        self.assertGreaterEqual(len(segments), 1)

    def test_localize_rich_honors_the_inline_style_without_a_plain_prerender(self):
        from textforensics.rich_output import HAS_RICH

        if not HAS_RICH:
            self.skipTest("Rich is an optional dependency")
        with tempfile.TemporaryDirectory() as tmp:
            before, after = Path(tmp) / "before.txt", Path(tmp) / "after.txt"
            before.write_text("Gate opens on Monday.", encoding="utf-8")
            after.write_text("Gate opens on Tuesday.", encoding="utf-8")
            argv = ["localize", "diff", str(before), str(after), "--style", "inline", "--rich"]
            with patch("textforensics.cli.visual_diff") as plain_render:
                code, out, err = self._run_main(argv)
            self.assertEqual(code, EXIT_OK, err)
            plain_render.assert_not_called()
            self.assertIn("<del>", out)
            self.assertIn("<ins>", out)

    def test_interrupted_localize_exports_preserve_previous_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            before, after = Path(tmp) / "before.txt", Path(tmp) / "after.txt"
            before.write_text("Gate opens on Monday.", encoding="utf-8")
            after.write_text("Gate opens on Tuesday.", encoding="utf-8")
            target = Path(tmp) / "output.txt"
            previous = b"previous output\n"
            for args in (
                ["diff", str(before), str(after)],
                ["anomalies", "--file", str(before)],
            ):
                with self.subTest(command=args[0]):
                    target.write_bytes(previous)
                    with patch(
                        "textforensics.atomic_io.os.replace", side_effect=OSError("publish failed")
                    ):
                        code, out, err = self._run_main(
                            ["localize", *args, "--output", str(target)]
                        )
                    self.assertEqual(code, EXIT_ERROR)
                    self.assertEqual(out, "")
                    self.assertTrue(err)
                    self.assertEqual(target.read_bytes(), previous)

    def test_compare_output(self):
        # compare outputs human-readable text (no --json flag)
        with tempfile.TemporaryDirectory() as tmp:
            before = Path(tmp) / "before.txt"
            after = Path(tmp) / "after.txt"
            before.write_text(TEXT, encoding="utf-8")
            after.write_text(TEXT + " extra.", encoding="utf-8")
            code, out, err = self._run_main(["compare", str(before), str(after)])
            self.assertEqual(code, EXIT_OK, err)
            self.assertIn("similarity", out)
            self.assertIn("score_delta", out)
            self.assertIn("before_verdict", out)
            self.assertIn("after_verdict", out)

    def test_snapshot_verify_ledger(self):
        with tempfile.TemporaryDirectory() as tmp:
            ledger = Path(tmp) / "ledger.jsonl"
            source = Path(tmp) / "draft.txt"
            source.write_text("first draft", encoding="utf-8")
            code, out, err = self._run_main(["snapshot", str(source), "--ledger", str(ledger)])
            self.assertEqual(code, EXIT_OK, err)
            code, out, err = self._run_main(["verify-ledger", str(ledger)])
            self.assertEqual(code, EXIT_OK, err)

    def test_case_export_verify_and_tamper(self):
        with tempfile.TemporaryDirectory() as tmp:
            source = Path(tmp) / "source.txt"
            case = Path(tmp) / "case.json"
            source.write_text(TEXT, encoding="utf-8")

            code, out, err = self._run_main(
                [
                    "case",
                    "export",
                    "--file",
                    str(source),
                    "--output",
                    str(case),
                ]
            )
            self.assertEqual(code, EXIT_OK, err)
            self.assertTrue(case.exists())
            self.assertNotIn(TEXT, case.read_text(encoding="utf-8"))

            code, out, err = self._run_main(["case", "verify", str(case)])
            self.assertEqual(code, EXIT_OK, err)
            self.assertTrue(json.loads(out)["valid"])

            payload = json.loads(case.read_text(encoding="utf-8"))
            payload["forensic_bundle"]["content_sha256"] = "0" * 64
            case.write_text(json.dumps(payload), encoding="utf-8")

            code, out, err = self._run_main(["case", "verify", str(case)])
            # Tampered case: MPL exit 1 (seal failed), not 2 (incomplete).
            self.assertEqual(code, EXIT_DOWNGRADED, err)
            self.assertFalse(json.loads(out)["valid"])

    def test_calibrate_benchmark_roundtrip(self):
        with tempfile.TemporaryDirectory() as tmp:
            cal = Path(tmp) / "cal.jsonl"
            evalf = Path(tmp) / "eval.jsonl"
            # Use different content for calibration and evaluation to avoid dataset fingerprint collision
            cal_human = "I tested the device this morning and it worked."
            cal_ai = "Furthermore, this robust solution seamlessly unlocks potential."
            eval_human = "I tested the device this afternoon and it failed."
            eval_ai = "Moreover, this approach is fundamentally flawed and fails."
            for p, h, a in [(cal, cal_human, cal_ai), (evalf, eval_human, eval_ai)]:
                p.write_text(
                    json.dumps({"label": "human", "text": h, "source_document_id": "shared"})
                    + "\n"
                    + json.dumps({"label": "ai", "text": a})
                    + "\n",
                    encoding="utf-8",
                )
            cal_out = Path(tmp) / "cal.json"
            code, out, err = self._run_main(
                ["calibrate", str(cal), "--target-fpr", "0.0", "--output", str(cal_out)]
            )
            self.assertEqual(code, EXIT_OK, err)
            cal_artifact = json.loads(cal_out.read_text(encoding="utf-8"))
            self.assertIn("recommended_threshold", cal_artifact)

            # Use evalf (different file with different content) for evaluation
            code, out, err = self._run_main(
                ["benchmark", str(evalf), "--calibration", str(cal_out)]
            )
            self.assertEqual(code, EXIT_OK, err)
            # The artifact alone supports a diagnostic comparison.
            result = json.loads(out)
            self.assertEqual(result["mode"], "diagnostic")
            self.assertEqual(result["disjointness_status"], "unknown")

            code, out, err = self._run_main(
                [
                    "benchmark",
                    str(evalf),
                    "--calibration",
                    str(cal_out),
                    "--calibration-dataset",
                    str(cal),
                ]
            )
            self.assertEqual(code, EXIT_ERROR, err)
            self.assertEqual(out, "")
            self.assertIn("source-group overlap (count 1)", err)

    def test_benchmark_v2_ai_only_held_out_roundtrip(self):
        with tempfile.TemporaryDirectory() as tmp:
            cal = Path(tmp) / "cal.jsonl"
            evaluation = Path(tmp) / "eval.jsonl"
            report = Path(tmp) / "report.json"
            cal.write_text(
                json.dumps({"label": "human", "text": TEXT})
                + "\n"
                + json.dumps({"label": "ai", "text": FORMULAIC})
                + "\n",
                encoding="utf-8",
            )
            evaluation.write_text(
                json.dumps({"label": "ai", "text": "Furthermore, the next example is distinctive."})
                + "\n",
                encoding="utf-8",
            )
            args = ["benchmark", str(evaluation), "--calibration-dataset", str(cal)]
            code, out, err = self._run_main(args)
            self.assertEqual(code, EXIT_OK, err)
            legacy = json.loads(out)
            self.assertEqual(legacy["schema"], "textforensics.benchmark-result/v1")
            self.assertEqual(legacy["false_positive_rate"], 0.0)
            code, out, err = self._run_main([*args, "--result-version", "2"])
            self.assertEqual(code, EXIT_OK, err)
            result = json.loads(out)
            self.assertEqual(result["schema"], "textforensics.benchmark-result/v2")
            self.assertEqual(result["mode"], "held_out_evaluation")
            self.assertEqual(result["disjointness_proof"], legacy["disjointness_proof"])
            self.assertEqual(result["denominators"]["human"], 0)
            self.assertIsNone(result["false_positive_rate"])
            report.write_text(out, encoding="utf-8")
            code, out, err = self._run_main(["verify", "--benchmark", str(report)])
            self.assertEqual(code, EXIT_OK, err)
            verification = json.loads(out)
            self.assertTrue(verification["overall_valid"])
            self.assertIsNone(
                verification["benchmark"]["recomputed_metrics"]["false_positive_rate"]
            )

    def test_benchmark_same_dataset_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "data.jsonl"
            path.write_text(
                json.dumps({"label": "human", "text": "hi"})
                + "\n"
                + json.dumps({"label": "ai", "text": "ai text"})
                + "\n",
                encoding="utf-8",
            )
            cal_out = Path(tmp) / "cal.json"
            self._run_main(
                ["calibrate", str(path), "--target-fpr", "0.0", "--output", str(cal_out)]
            )
            code, out, err = self._run_main(["benchmark", str(path), "--calibration", str(cal_out)])
            # Same-dataset rejection is a configuration/runtime error
            self.assertEqual(code, EXIT_ERROR, err)
            self.assertIn("matches the calibration dataset", err)

    def test_detectors_list(self):
        code, out, err = self._run_main(["detectors"])
        self.assertEqual(code, 0, err)
        payload = json.loads(out)
        self.assertIn("detectors", payload)
        self.assertTrue(payload["detectors"])

    def test_detectors_health(self):
        code, out, err = self._run_main(["detectors", "--health"])
        self.assertEqual(code, 0, err)
        payload = json.loads(out)
        self.assertIn("plugin_health", payload)
        self.assertTrue(payload["plugin_health"])

    def test_detectors_rich_shows_health(self):
        from textforensics.rich_output import HAS_RICH

        if not HAS_RICH:
            self.skipTest("Rich is an optional dependency")
        code, out, err = self._run_main(["detectors", "--rich"])
        self.assertEqual(code, EXIT_OK, err)
        self.assertIn("Detector Health", out)
        self.assertIn("builtin-heuristic", out)
        self.assertNotIn('"detectors"', out)

    def test_detectors_rich_fallback_keeps_stdout_json(self):
        with patch("textforensics.rich_output.HAS_RICH", False):
            code, out, err = self._run_main(["detectors", "--rich"])
        self.assertEqual(code, EXIT_OK, err)
        self.assertTrue(json.loads(out)["plugin_health"])
        self.assertIn("Rich is not installed", err)

    def test_incompatible_drift_snapshots_keep_the_diagnostic_report(self):
        from importlib.resources import files

        from textforensics.constants import EXIT_INCOMPLETE

        corpus_path = files("textforensics").joinpath("data", "drift_corpus.json")
        corpus = json.loads(corpus_path.read_text(encoding="utf-8"))
        with tempfile.TemporaryDirectory() as tmp:
            baseline = Path(tmp) / "baseline.json"
            current = Path(tmp) / "current.json"
            smaller = Path(tmp) / "smaller.json"
            corpus["samples"].pop()
            smaller.write_text(json.dumps(corpus), encoding="utf-8")
            code, _, err = self._run_main(["drift", "snapshot", "-o", str(baseline)])
            self.assertEqual(code, EXIT_OK, err)
            code, _, err = self._run_main(
                ["drift", "snapshot", "--corpus", str(smaller), "-o", str(current)]
            )
            self.assertEqual(code, EXIT_OK, err)
            for operation in ("compare", "report"):
                with self.subTest(operation=operation):
                    code, out, err = self._run_main(
                        ["drift", operation, str(baseline), str(current)]
                    )
                    self.assertEqual(code, EXIT_INCOMPLETE, err)
                    result = json.loads(out)
                    self.assertEqual(result["overall"]["status"], "corpus_mismatch")
                    self.assertEqual(result["overall"]["detectors_compared"], 0)

    def test_report_json(self):
        # report outputs JSON by default
        code, out, err = self._run_main(["report"], stdin=TEXT)
        self.assertEqual(code, 0, err)
        payload = json.loads(out)
        self.assertIn("trust_map", payload)
        self.assertFalse(payload["input"]["raw_text_included"])

    def test_threshold_rejects_another_detector_before_writing(self):
        with tempfile.TemporaryDirectory() as tmp:
            dataset = Path(tmp) / "dataset.jsonl"
            output = Path(tmp) / "threshold.json"
            output.write_text("existing artifact", encoding="utf-8")
            code, out, err = self._run_main(
                [
                    "select-threshold",
                    str(dataset),
                    "--detector-id",
                    "example/other",
                    "-o",
                    str(output),
                ]
            )
            self.assertEqual(code, EXIT_ERROR)
            self.assertEqual(out, "")
            self.assertIn("Threshold selection uses textforensics/builtin-heuristic", err)
            self.assertEqual(output.read_text(encoding="utf-8"), "existing artifact")

    def test_compact_analysis_preserves_every_json_field(self):
        for command, pretty in (("scan", ["--json"]), ("report", [])):
            with self.subTest(command=command):
                args = [command, "--deterministic", "--text", TEXT]
                code, complete, err = self._run_main([*args, *pretty])
                self.assertEqual(code, EXIT_OK, err)
                code, compact, err = self._run_main([*args, "--compact"])
                self.assertEqual(code, EXIT_OK, err)
                self.assertEqual(json.loads(compact), json.loads(complete))
                self.assertEqual(len(compact.splitlines()), 1)
                self.assertLess(len(compact), len(complete))

    def test_report_with_invalid_fixed_timestamp_keeps_existing_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            output = Path(tmp) / "existing.json"
            previous = b'{"previous": true}\n'
            output.write_bytes(previous)
            code, out, err = self._run_main(
                [
                    "report",
                    "--text",
                    TEXT,
                    "--deterministic",
                    "--fixed-timestamp",
                    "2026-02-31T12:00:00Z",
                    "-o",
                    str(output),
                ]
            )
            self.assertEqual(code, EXIT_ERROR)
            self.assertEqual(out, "")
            self.assertIn("fixed_timestamp must be an ISO-8601 timestamp", err)
            self.assertEqual(output.read_bytes(), previous)

    def test_report_html_is_reproducible_and_omits_raw_text(self):
        timestamp = "2026-11-25T10:00:00+00:00"
        argv = ["report", "--html", "--deterministic", "--fixed-timestamp", timestamp]
        code, html, err = self._run_main(argv, stdin=TEXT)
        self.assertEqual(code, EXIT_OK, err)
        self.assertTrue(html.startswith("<!DOCTYPE html>"))
        self.assertIn(f"<title>TextForensics Report — {timestamp}</title>", html)
        self.assertIn("<h2>Trust Map</h2>", html)
        self.assertIn("Not calibrated", html)
        self.assertIn(hashlib.sha256(TEXT.encode("utf-8")).hexdigest(), html)
        self.assertIn("Higher scores indicate more AI-like patterns", html)
        self.assertIn("Declared range 0.0 to 1.0", html)
        self.assertIn("Local execution", html)
        self.assertNotIn(TEXT, html)
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp) / "report.html"
            code, out, err = self._run_main([*argv, "--output", str(target)], stdin=TEXT)
            self.assertEqual(code, EXIT_OK, err)
            self.assertEqual(out.strip(), str(target))
            self.assertEqual(target.read_text(encoding="utf-8"), html)

    def test_report_renders_a_saved_bundle_without_analysis(self):
        fixed_time = "2026-12-01T10:00:00+00:00"
        argv = ["report", "--deterministic", "--fixed-timestamp", fixed_time]
        code, json_report, err = self._run_main(argv, stdin=TEXT)
        self.assertEqual(code, EXIT_OK, err)
        code, direct_html, err = self._run_main([*argv, "--html"], stdin=TEXT)
        self.assertEqual(code, EXIT_OK, err)
        payload = json.loads(json_report)
        consensus_warnings = payload["consensus"]["warnings"]
        detector_warnings = payload["detector_results"][0]["warnings"]
        self.assertTrue(consensus_warnings)
        self.assertTrue(detector_warnings)
        for warning in [*consensus_warnings, *detector_warnings]:
            self.assertIn(f"<li>{escape(warning)}</li>", direct_html)

        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "saved.json"
            path.write_text(json_report, encoding="utf-8")
            with patch("textforensics.cli.build_forensic_bundle", side_effect=AssertionError):
                code, html, err = self._run_main(["report", "--from-bundle", str(path)])
                self.assertEqual(code, EXIT_OK, err)
                self.assertEqual(html, direct_html)

                legacy = json.loads(json_report)
                legacy["schema"] = "textforensics.forensic-bundle/v1"
                legacy["trust_map"]["schema"] = "textforensics.trust-map/v1"
                legacy["consensus"]["ai_probability"] = 0.93
                path.write_text(json.dumps(legacy), encoding="utf-8")
                code, html, err = self._run_main(["report", "--from-bundle", str(path), "--html"])
                self.assertEqual(code, EXIT_OK, err)
                self.assertEqual(html, direct_html)
                self.assertNotIn(TEXT, html)

                observation = legacy["detector_results"][0]
                observation.pop("warnings")
                legacy["consensus"].pop("warnings")
                observation["native_score_direction"] = "lower_means_ai"
                observation["score_range"] = [-4.0, 4.0]
                observation["execution"] = "remote"
                dimension = legacy["trust_map"]["dimensions"][0]
                dimension["evidence_refs"] = ["validation/check<1>"]
                dimension["limitations"] = ["Applies to samples with >100 words."]
                path.write_text(json.dumps(legacy), encoding="utf-8")
                code, html, err = self._run_main(["report", "--from-bundle", str(path)])
                self.assertEqual(code, EXIT_OK, err)
                self.assertIn("Lower scores indicate more AI-like patterns", html)
                self.assertIn("Declared range -4.0 to 4.0", html)
                self.assertIn("Remote execution", html)
                self.assertIn("<dt>Evidence references</dt>", html)
                self.assertIn("<code>validation/check&lt;1&gt;</code>", html)
                self.assertIn("<li>Applies to samples with &gt;100 words.</li>", html)

    def test_report_preserves_the_saved_bundle_and_existing_output(self):
        with tempfile.TemporaryDirectory() as tmp:
            source = Path(tmp) / "saved.json"
            existing_html = Path(tmp) / "report.html"
            code, saved, err = self._run_main(["report", "--deterministic"], stdin=TEXT)
            self.assertEqual(code, EXIT_OK, err)
            source.write_text(saved, encoding="utf-8")
            existing_html.write_text("Existing report", encoding="utf-8")
            command = ["report", "--from-bundle", str(source)]

            code, out, err = self._run_main([*command, "-o", str(source)])
            self.assertEqual(code, EXIT_ERROR)
            self.assertEqual(out, "")
            self.assertIn("different output path", err)
            self.assertEqual(source.read_text(encoding="utf-8"), saved)

            code, out, err = self._run_main([*command, "--text", TEXT])
            self.assertEqual(code, EXIT_ERROR)
            self.assertEqual(out, "")
            self.assertIn("For a saved bundle", err)

            for field, invalid, expected in (
                ("schema", "textforensics.forensic-bundle/v99", "unsupported forensic-bundle"),
                ("detector_results", [42], "detector_results must be a list of objects"),
            ):
                with self.subTest(field=field):
                    malformed = json.loads(saved)
                    malformed[field] = invalid
                    source.write_text(json.dumps(malformed), encoding="utf-8")
                    code, out, err = self._run_main([*command, "-o", str(existing_html)])
                    self.assertEqual(code, EXIT_ERROR)
                    self.assertEqual(out, "")
                    self.assertIn(expected, err)
                    self.assertEqual(existing_html.read_text(encoding="utf-8"), "Existing report")

    def test_interrupted_report_save_preserves_previous_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp) / "report.json"
            previous = b'{"previous_report": true}\n'
            target.write_bytes(previous)
            write_text = Path.write_text

            def partial_write(path, data, *args, **kwargs):
                if path == target:
                    write_text(path, data[:3], *args, **kwargs)
                    raise OSError("simulated report write failure")
                return write_text(path, data, *args, **kwargs)

            with (
                patch.object(Path, "write_text", partial_write),
                patch("textforensics.atomic_io.os.replace", side_effect=OSError("publish failed")),
            ):
                code, out, err = self._run_main(["report", "--output", str(target)], stdin=TEXT)

            self.assertEqual(code, EXIT_ERROR)
            self.assertEqual(out, "")
            self.assertTrue(err)
            self.assertEqual(target.read_bytes(), previous)
            self.assertEqual(list(target.parent.iterdir()), [target])

    def test_report_output_updates_symlink_destination(self):
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp) / "report.json"
            alias = target.with_name("latest.json")
            target.write_text("{}", encoding="utf-8")
            try:
                alias.symlink_to(target.name)
            except (OSError, NotImplementedError) as exc:
                self.skipTest(f"Symlinks are unavailable: {exc}")

            code, out, err = self._run_main(["report", "--output", str(alias)], stdin=TEXT)

            self.assertEqual(code, EXIT_OK, err)
            self.assertEqual(out.strip(), str(alias))
            self.assertTrue(alias.is_symlink())
            self.assertIn("trust_map", json.loads(target.read_text(encoding="utf-8")))

    def test_web_remote_bind_guard(self):
        code, out, err = self._run_main(["web", "--host", "0.0.0.0", "--no-browser"])
        self.assertEqual(code, EXIT_ERROR, err)
        self.assertIn("Refusing to bind", err)

    def test_remote_bind_guard_serve(self):
        code, out, err = self._run_main(["serve", "--host", "0.0.0.0"])
        self.assertEqual(code, EXIT_ERROR, err)
        self.assertIn("Refusing to bind", err)

    def test_invalid_command(self):
        code, out, err = self._run_main(["notacommand"])
        self.assertEqual(code, 2)  # argparse error, not our contract

    def test_scan_short_text_warning(self):
        # Short text triggers warning but still exits 0
        code, out, err = self._run_main(["scan", "--json"], stdin="hi")
        self.assertEqual(code, EXIT_OK, err)

    def test_scan_pretty_analysis_output(self):
        # Run scan without --json to test _pretty_analysis output (lines 60-77)
        code, out, err = self._run_main(["scan"], stdin="hi")
        self.assertEqual(code, EXIT_OK, err)
        self.assertIn("TextForensics", out)
        self.assertIn("Verdict", out)
        self.assertIn("Pattern score", out)
        self.assertIn("Warnings", out)

    def test_read_text_no_file_stdin_tty(self):
        # Line 35: _read_text raises ValueError when no --file and stdin is a tty
        import unittest.mock as mock

        with mock.patch.object(sys.stdin, "isatty", return_value=True):
            code, out, err = self._run_main(["scan"])
            # Configuration error
            self.assertEqual(code, EXIT_ERROR, out)
            self.assertIn("Provide --file, --text, or pipe text through stdin", err)

    def test_localize_sentences_zero(self):
        # Line 222: localize with --sentences 0 raises ValueError
        import unittest.mock as mock

        # Patch _read_text to return valid text (localize uses --file or stdin)
        with (
            mock.patch("textforensics.cli._read_text", return_value="test text"),
            mock.patch("textforensics.cli.localize_text", return_value=[]),
        ):
            code, out, err = self._run_main(["localize", "--sentences", "0"])
            # Configuration error
            self.assertEqual(code, EXIT_ERROR, out)
            self.assertIn("--sentences must be at least 1", err)


class CliParserTests(unittest.TestCase):
    def test_parser_has_all_subcommands(self):
        parser = build_parser()
        subparsers_actions = [
            a for a in parser._actions if isinstance(a, argparse._SubParsersAction)
        ]
        self.assertTrue(subparsers_actions)
        subcommands = set()
        for sp in subparsers_actions:
            subcommands.update(sp.choices.keys())
        expected = {
            "scan",
            "audit",
            "localize",
            "compare",
            "snapshot",
            "verify-ledger",
            "calibrate",
            "benchmark",
            "detectors",
            "report",
            "case",
            "web",
            "serve",
        }
        self.assertTrue(expected.issubset(subcommands))


class BenchmarkSubcommandTests(unittest.TestCase):
    """Tests for benchmark contamination prevention commands."""

    def _run_main(self, argv: list[str]) -> tuple[int, str, str]:
        """Run main() with given argv, return (exit_code, stdout, stderr)."""
        old_argv = sys.argv
        old_stdout = sys.stdout
        old_stderr = sys.stderr
        try:
            sys.argv = ["textforensics", *argv]
            sys.stdout = StringIO()
            sys.stderr = StringIO()
            exit_code = main()
            return exit_code, sys.stdout.getvalue(), sys.stderr.getvalue()
        except SystemExit as e:
            return e.code, sys.stdout.getvalue(), sys.stderr.getvalue()
        finally:
            sys.argv = old_argv
            sys.stdout = old_stdout
            sys.stderr = old_stderr

    def test_fingerprint_command(self):
        """Test fingerprint command."""
        with tempfile.TemporaryDirectory() as tmp:
            dataset = Path(tmp) / "test.jsonl"
            dataset.write_text(
                json.dumps({"label": "human", "text": "human text"})
                + "\n"
                + json.dumps({"label": "ai", "text": "ai text"})
                + "\n",
                encoding="utf-8",
            )

            code, out, err = self._run_main(
                [
                    "fingerprint",
                    str(dataset),
                    "--name",
                    "TestDataset",
                    "--version",
                    "1.0.0",
                    "--split",
                    "test",
                ]
            )
            self.assertEqual(code, EXIT_OK, err)
            payload = json.loads(out)
            self.assertEqual(payload["name"], "TestDataset")
            self.assertEqual(payload["schema"], "textforensics.dataset-fingerprint/v1")

    def test_fingerprint_with_output_file(self):
        """Test fingerprint command with output file."""
        with tempfile.TemporaryDirectory() as tmp:
            dataset = Path(tmp) / "test.jsonl"
            dataset.write_text(
                json.dumps({"label": "human", "text": "human text"}) + "\n",
                encoding="utf-8",
            )

            output = Path(tmp) / "fingerprint.json"
            code, out, err = self._run_main(
                [
                    "fingerprint",
                    str(dataset),
                    "--name",
                    "TestDataset",
                    "--output",
                    str(output),
                ]
            )
            self.assertEqual(code, EXIT_OK, err)
            self.assertTrue(output.exists())

    def test_check_command_disjoint(self):
        """Test check command with disjoint datasets."""
        with tempfile.TemporaryDirectory() as tmp:
            cal = Path(tmp) / "cal.jsonl"
            eval = Path(tmp) / "eval.jsonl"
            cal.write_text(
                json.dumps({"label": "human", "text": "calibration human"}) + "\n",
                encoding="utf-8",
            )
            eval.write_text(
                json.dumps({"label": "human", "text": "evaluation human"}) + "\n",
                encoding="utf-8",
            )

            code, out, err = self._run_main(
                [
                    "check",
                    str(cal),
                    str(eval),
                ]
            )
            self.assertEqual(code, 0, err)
            payload = json.loads(out)
            self.assertTrue(payload["disjoint"])

    def test_check_command_contamination(self):
        """Check detects shared samples without reading either dataset again."""
        from textforensics import benchmark

        with tempfile.TemporaryDirectory() as tmp:
            cal = Path(tmp) / "cal.jsonl"
            eval = Path(tmp) / "eval.jsonl"
            # Same sample in both
            cal.write_text(
                json.dumps({"label": "human", "text": "shared text"}) + "\n",
                encoding="utf-8",
            )
            eval.write_text(
                json.dumps({"label": "human", "text": "shared text"}) + "\n",
                encoding="utf-8",
            )

            with patch.object(
                benchmark, "_compute_sample_hashes", wraps=benchmark._compute_sample_hashes
            ) as read_samples:
                code, out, err = self._run_main(["check", str(cal), str(eval)])
            self.assertEqual(code, 0, err)
            payload = json.loads(out)
            self.assertFalse(payload["disjoint"])
            self.assertEqual(payload["shared_samples"], 1)
            self.assertEqual(payload["proof"]["group_overlap_count"], -1)
            self.assertEqual([call.args[0] for call in read_samples.call_args_list], [cal, eval])

    def test_select_threshold_command(self):
        """Test select-threshold command."""
        with tempfile.TemporaryDirectory() as tmp:
            dataset = Path(tmp) / "cal.jsonl"
            dataset.write_text(
                json.dumps({"label": "human", "text": "human text for calibration"})
                + "\n"
                + json.dumps({"label": "ai", "text": "ai text for calibration"})
                + "\n",
                encoding="utf-8",
            )

            code, out, err = self._run_main(
                [
                    "select-threshold",
                    str(dataset),
                    "--target-fpr",
                    "0.01",
                ]
            )
            self.assertEqual(code, 0, err)
            payload = json.loads(out)
            self.assertIn("threshold", payload)
            self.assertIn("calibration_dataset_hash", payload)

    def test_select_threshold_with_output(self):
        """Test select-threshold command with artifact output."""
        with tempfile.TemporaryDirectory() as tmp:
            dataset = Path(tmp) / "cal.jsonl"
            dataset.write_text(
                json.dumps({"label": "human", "text": "human content"})
                + "\n"
                + json.dumps({"label": "ai", "text": "ai content"})
                + "\n",
                encoding="utf-8",
            )

            artifact = Path(tmp) / "artifact.json"
            code, out, err = self._run_main(
                [
                    "select-threshold",
                    str(dataset),
                    "--target-fpr",
                    "0.01",
                    "--output",
                    str(artifact),
                ]
            )
            self.assertEqual(code, 0, err)
            self.assertTrue(artifact.exists())


if __name__ == "__main__":
    unittest.main()
