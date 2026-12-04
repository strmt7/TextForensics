#!/usr/bin/env python3
"""Exercise the threshold workflow through an installed TextForensics CLI."""

import argparse
import json
import subprocess
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any


def _run_cli(*arguments: str | Path) -> str:
    """Run one installed CLI operation with a bounded wait.

    Args:
        *arguments: Command and arguments to pass to `textforensics`.

    Returns:
        The command's standard output.

    Raises:
        RuntimeError: The command returned an error.
        OSError: The installed command could not be started.
        subprocess.TimeoutExpired: The command exceeded 30 seconds.
    """
    completed = subprocess.run(
        ["textforensics", *arguments], capture_output=True, text=True, timeout=30
    )
    if completed.returncode:
        detail = completed.stderr.strip() or completed.stdout.strip()
        raise RuntimeError(f"textforensics {arguments[0]} exited {completed.returncode}: {detail}")
    return completed.stdout


def check_threshold_artifacts() -> dict[str, Any]:
    """Select, evaluate and replay thresholds using synthetic datasets.

    The installed CLI owns the result and verification formats. Temporary
    input and output files are removed when the check ends.

    Returns:
        Schema discovery and threshold replay results for the installed CLI.

    Raises:
        RuntimeError: A command failed or a required observation differed.
        ValueError: A command returned invalid JSON.
        OSError: A command or temporary file could not be accessed.
        subprocess.TimeoutExpired: An installed command exceeded its timeout.
    """
    catalog = json.loads(_run_cli("schema", "list"))["schemas"]
    versions = {
        "threshold-selection": "textforensics.threshold-selection/v2",
        "evaluation-result": "textforensics.evaluation-result/v2",
    }
    for name, version in versions.items():
        if name not in catalog:
            raise RuntimeError(f"Installed schema catalog is missing {name}.")
        schema = json.loads(_run_cli("schema", "show", name))
        if schema["properties"]["schema"]["const"] != version:
            raise RuntimeError(f"Installed schema {name} must describe {version}.")

    with TemporaryDirectory(prefix="textforensics-threshold-check.") as work:
        path = Path(work)
        fit, held_out, selection, evaluation = (
            path / name
            for name in ("fit.jsonl", "held-out.jsonl", "selection.json", "evaluation.json")
        )
        fit.write_text(
            '{"label":"human","text":"I put two folded shirts on the chair."}\n'
            '{"label":"ai","text":"Furthermore, these considerations facilitate planning."}\n',
            encoding="utf-8",
        )
        held_out.write_text(
            '{"label":"ai","text":"In conclusion, a comprehensive approach is essential."}\n',
            encoding="utf-8",
        )
        _run_cli("select-threshold", fit, "--result-version", "2", "-o", selection)
        _run_cli(
            "evaluate-threshold",
            held_out,
            "--selection",
            selection,
            "--fit-dataset",
            fit,
            "-o",
            evaluation,
        )
        record = json.loads(evaluation.read_text(encoding="utf-8"))
        if (
            record["schema"] != versions["evaluation-result"]
            or record["evaluated"] != 1
            or record["denominators"]["human"] != 0
            or record["false_positive_rate"] is not None
        ):
            raise RuntimeError("The AI-only evaluation did not record an undefined human FPR.")
        report = json.loads(
            _run_cli(
                "verify",
                "--calibration",
                selection,
                "--threshold-fit",
                fit,
                "--benchmark",
                evaluation,
                "--threshold-split",
                fit,
                held_out,
            )
        )

    fit_status = report["calibration"]["fit_observations"]
    result = report["benchmark"]
    if (
        report["overall_valid"] is not True
        or fit_status != "reproduced"
        or result["threshold_selection"] != "matched"
        or result["threshold_observations"] != "reproduced"
    ):
        raise RuntimeError(f"Installed threshold artifacts did not replay: {report}")
    return {
        "schema_count": len(catalog),
        "schema_versions": versions,
        "fit_observations": fit_status,
        "threshold_selection": result["threshold_selection"],
        "threshold_observations": result["threshold_observations"],
        "human_denominator": record["denominators"]["human"],
        "human_false_positive_rate": record["false_positive_rate"],
    }


def main(argv: list[str] | None = None) -> int:
    """Verify the installed source revision and exercise threshold replay.

    Args:
        argv: Command arguments, or the process arguments when omitted.

    Returns:
        Zero after the checks produce a JSON summary.
    """
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("expected_commit", help="Full source revision of the installed artifact.")
    args = parser.parse_args(argv)
    try:
        identity = json.loads(
            _run_cli("build-info", "--verify", "--expected-commit", args.expected_commit)
        )
        if identity["valid"] is not True:
            raise RuntimeError(f"Installed build identity failed: {identity}")
        report = check_threshold_artifacts()
    except (OSError, subprocess.TimeoutExpired, ValueError, RuntimeError) as exc:
        parser.exit(1, f"installed threshold check: {exc}\n")
    print(json.dumps({"source_commit": args.expected_commit, **report}, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
