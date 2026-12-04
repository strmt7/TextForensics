#!/usr/bin/env python
"""Performance baseline management for TextForensics.

This script helps create, update, and compare performance baselines.

Usage:
    python scripts/performance_baseline.py create --output performance_baseline.json
    python scripts/performance_baseline.py stamp --results pytest-performance.json
    python scripts/performance_baseline.py compare --baseline performance_baseline.json --current pytest-performance.json
    python scripts/performance_baseline.py update --baseline performance_baseline.json --current pytest-performance.json
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import platform
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any

REPO_ROOT = Path(__file__).resolve().parent.parent


def _git_head_sha(*, repo_root: Path) -> str | None:
    """Best-effort HEAD SHA of the checkout; None outside a git tree."""
    try:
        result = subprocess.run(
            ["git", "-C", str(repo_root), "rev-parse", "HEAD"],
            capture_output=True,
            text=True,
            check=True,
            timeout=30,
        )
    except (subprocess.SubprocessError, OSError):
        return None
    sha = result.stdout.strip()
    return sha or None


def _sha256_file(path: Path) -> str | None:
    try:
        return hashlib.sha256(path.read_bytes()).hexdigest()
    except OSError:
        return None


def build_environment_identity(
    *, repo_root: Path | None = None, lockfile: Path | None = None
) -> dict[str, Any]:
    """Capture the environment for a benchmark measured in this checkout.

    Args:
        repo_root: Checkout containing the measured code. Defaults to this repository.
        lockfile: Pinned dependency file. Defaults to ``requirements-hashed.txt``.

    Returns:
        Git revision, interpreter version, platform, lockfile name and
        digest. Missing Git and lockfile identities are recorded as None.
    """
    root = repo_root or REPO_ROOT
    lock = lockfile or (root / "requirements-hashed.txt")
    return {
        "code_sha": _git_head_sha(repo_root=root),
        "python_version": platform.python_version(),
        "platform": sys.platform,
        "lockfile": lock.name,
        "lockfile_sha256": _sha256_file(lock),
    }


def extract_identity(data: dict[str, Any]) -> dict[str, Any]:
    """Read recorded benchmark identities in the supported JSON shapes.

    Args:
        data: Raw or stamped pytest-benchmark JSON object.

    Returns:
        Recorded identity fields. Stamped fields take precedence, with
        pytest-benchmark metadata supplying missing revision and Python values.
    """
    identity: dict[str, Any] = {}
    env = data.get("environment")
    if isinstance(env, dict):
        for key in ("code_sha", "python_version", "lockfile", "lockfile_sha256", "platform"):
            if env.get(key) is not None:
                identity[key] = env[key]
    commit_info = data.get("commit_info")
    if isinstance(commit_info, dict) and commit_info.get("id"):
        identity.setdefault("code_sha", commit_info["id"])
    machine_info = data.get("machine_info")
    if isinstance(machine_info, dict) and machine_info.get("python_version"):
        identity.setdefault("python_version", machine_info["python_version"])
    return identity


def stamp_identity(
    *, results: Path, repo_root: Path | None = None, lockfile: Path | None = None
) -> int:
    """Record the environment of the checkout that measured these workloads.

    Args:
        results: Existing pytest-benchmark JSON output to stamp in place.
        repo_root: Checkout containing the measured code.
        lockfile: Dependency lock used for the measurement.

    Returns:
        Zero when the results are published, or one for an empty,
        contradictory, unreadable, or unwritable benchmark result.
    """
    try:
        data = load_json(results)
        benchmarks = _benchmark_means(data)
    except FileNotFoundError:
        print(f"error: results file not found: {results}", file=sys.stderr)
        return 1
    except (OSError, ValueError) as exc:
        print(f"error: cannot read results file {results}: {exc}", file=sys.stderr)
        return 1
    if not benchmarks:
        print(f"error: no benchmarks in {results}; refusing to stamp an empty run", file=sys.stderr)
        return 1
    env = build_environment_identity(repo_root=repo_root, lockfile=lockfile)
    captured = extract_identity({key: data.get(key) for key in ("commit_info", "machine_info")})
    prior_stamp = extract_identity({"environment": data.get("environment")})
    for identity in (captured, prior_stamp):
        for field in ("code_sha", "python_version", "lockfile_sha256"):
            if field in identity and env[field] is not None and identity[field] != env[field]:
                print(
                    f"error: cannot stamp {results}: recorded {field} {identity[field]!r} "
                    f"differs from the measurement environment {env[field]!r}",
                    file=sys.stderr,
                )
                return 1
    data["environment"] = env
    try:
        save_json(results, data)
    except (OSError, ValueError) as exc:
        print(f"error: could not stamp {results}: {exc}", file=sys.stderr)
        return 1
    print(f"Stamped environment identity into {results}")
    print(f"  code_sha: {env['code_sha']}")
    print(f"  python_version: {env['python_version']}")
    print(f"  lockfile: {env['lockfile']} sha256={env['lockfile_sha256']}")
    return 0


def load_json(path: Path) -> dict[str, Any]:
    """Read a benchmark JSON object.

    Args:
        path: UTF-8 benchmark result path.

    Returns:
        The top-level benchmark mapping.

    Raises:
        OSError: The file could not be opened or read.
        ValueError: Its content is malformed or has a different top-level shape.
    """
    with path.open("r", encoding="utf-8") as f:
        data = json.load(f)
    if not isinstance(data, dict):
        raise ValueError("expected a benchmark JSON object")
    return data


def _benchmark_means(data: dict[str, Any]) -> dict[str, float]:
    results = data.get("benchmarks", [])
    if not isinstance(results, list):
        raise ValueError("benchmarks must be a list")

    by_name: dict[str, float] = {}
    for benchmark in results:
        name = benchmark.get("name") if isinstance(benchmark, dict) else None
        if not isinstance(name, str) or not name:
            raise ValueError("each benchmark must have a nonempty name")
        if name in by_name:
            raise ValueError(f"duplicate benchmark name {name!r}")
        stats = benchmark.get("stats", {})
        if not isinstance(stats, dict):
            raise ValueError(f"benchmark {name!r} must have a stats object")
        mean = stats.get("mean")
        if mean is None:
            raise ValueError(f"missing mean for benchmark {name!r}")
        if type(mean) not in (int, float) or not 0 < mean <= sys.float_info.max:
            raise ValueError(
                f"invalid mean for benchmark {name!r}: expected a finite positive duration"
            )
        by_name[name] = mean
    return by_name


def save_json(path: Path, data: dict[str, Any]) -> None:
    """Publish the complete benchmark JSON as one file replacement.

    Args:
        path: Destination in an existing output directory.
        data: Benchmark object to serialize as UTF-8 JSON.

    Raises:
        OSError: The destination cannot be written or replaced.
        ValueError: The result contains a nonfinite number.
    """
    payload = json.dumps(data, indent=2, ensure_ascii=False, allow_nan=False)
    with TemporaryDirectory(
        dir=path.absolute().parent, prefix=".textforensics-benchmark-"
    ) as stage:
        pending = Path(stage) / "results.json"
        with pending.open("w", encoding="utf-8") as stream:
            stream.write(payload)
            stream.flush()
            os.fsync(stream.fileno())
        pending.replace(path)


def create_baseline(*, output: Path) -> int:
    """Measure the configured performance tests and publish a baseline.

    Args:
        output: Destination for the complete benchmark JSON.

    Returns:
        Zero after publishing a stamped baseline or one after an error.
    """
    try:
        # Stage and stamp the plugin's JSON before replacing an existing baseline.
        with TemporaryDirectory(
            dir=output.absolute().parent, prefix=".textforensics-benchmark-"
        ) as temp_dir:
            results = Path(temp_dir) / "results.json"
            result = subprocess.run(
                [
                    sys.executable,
                    "-m",
                    "pytest",
                    "tests/test_performance.py",
                    "--benchmark-only",
                    "--benchmark-min-rounds=5",
                    f"--benchmark-json={results}",
                    "-q",
                ],
                cwd=REPO_ROOT,
                capture_output=True,
                text=True,
                check=False,
            )
            if result.returncode:
                print(f"error: benchmarks exited with status {result.returncode}", file=sys.stderr)
                print(result.stdout + result.stderr, file=sys.stderr, end="")
                return 1
            if stamp_identity(results=results):
                return 1
            results.replace(output)
    except OSError as exc:
        print(f"error: could not create baseline at {output}: {exc}", file=sys.stderr)
        return 1

    print(f"Created baseline: {output}")
    return 0


def _timing_environment_error(
    baseline_identity: dict[str, Any], current_identity: dict[str, Any]
) -> str | None:
    baseline_platform = baseline_identity.get("platform")
    current_platform = current_identity.get("platform")
    if baseline_platform and current_platform and baseline_platform != current_platform:
        return (
            f"platform mismatch between baseline ({baseline_platform!r}) "
            f"and current results ({current_platform!r})"
        )
    if "python_version" not in baseline_identity or "python_version" not in current_identity:
        return (
            "missing environment identity: both baseline and "
            "current results must record python_version (stamp the run "
            "with `performance_baseline.py stamp`)"
        )
    if baseline_identity["python_version"] != current_identity["python_version"]:
        return (
            "python_version mismatch: baseline measured on "
            f"{baseline_identity['python_version']!r}, current run on "
            f"{current_identity['python_version']!r}"
        )
    if "lockfile_sha256" not in baseline_identity or "lockfile_sha256" not in current_identity:
        return (
            "missing lockfile identity: both baseline and "
            "current results must record lockfile_sha256 (stamp the run "
            "with `performance_baseline.py stamp`)"
        )
    if baseline_identity["lockfile_sha256"] != current_identity["lockfile_sha256"]:
        return (
            "lockfile mismatch: baseline measured against "
            f"lockfile sha256 {baseline_identity['lockfile_sha256']}, "
            f"current run against {current_identity['lockfile_sha256']}"
        )
    return None


def compare_baselines(
    *,
    baseline: Path,
    current: Path,
    threshold: float = 1.20,
    expected_benchmarks: list[str] | None = None,
    expected_baseline_code_sha: str | None = None,
    validate_only: bool = False,
) -> int:
    """Check baseline provenance and coverage before comparing timings.

    Both results must have valid means for all baseline and predeclared
    workloads. The baseline must record the expected code SHA when one
    is supplied.

    ``validate_only`` verifies the archived run's source identity and
    workload coverage before remeasuring its revision on the current
    runner. The archived environment may differ from the current one.
    Comparing timings requires matching Python and lockfile identities
    and matching platforms when both are recorded.

    Args:
        baseline: Saved results for the comparison revision.
        current: Results for the revision being assessed.
        threshold: Slowdown ratio above which a regression is flagged.
        expected_benchmarks: Optional list of workloads required in both files.
        expected_baseline_code_sha: Optional expected revision of the baseline.
        validate_only: Check recorded workload coverage and the expected
            baseline revision before comparing measured timings.

    Returns:
        Zero for a valid comparison without regressions or a successful
        validation-only check, or one for errors and detected regressions.
    """
    if not 1 <= threshold <= sys.float_info.max:
        print("error: threshold must be a finite ratio of at least 1", file=sys.stderr)
        return 1

    try:
        baseline_data = load_json(baseline)
        baseline_benchmarks = _benchmark_means(baseline_data)
    except FileNotFoundError:
        print(f"error: baseline file not found: {baseline}", file=sys.stderr)
        print(
            "error: baseline download failed or was never produced; "
            "comparison is required and cannot proceed",
            file=sys.stderr,
        )
        return 1
    except (OSError, ValueError) as exc:
        print(f"error: cannot read baseline file {baseline}: {exc}", file=sys.stderr)
        return 1
    try:
        current_data = load_json(current)
        current_benchmarks = _benchmark_means(current_data)
    except FileNotFoundError:
        print(f"error: current results file not found: {current}", file=sys.stderr)
        return 1
    except (OSError, ValueError) as exc:
        print(f"error: cannot read current results file {current}: {exc}", file=sys.stderr)
        return 1

    baseline_identity = extract_identity(baseline_data)
    if expected_baseline_code_sha is not None:
        baseline_sha = baseline_identity.get("code_sha")
        if baseline_sha is None:
            print(
                "error: baseline records no code_sha, so it cannot be "
                "proven to come from the resolved run "
                f"{expected_baseline_code_sha}; refusing the comparison",
                file=sys.stderr,
            )
            return 1
        if baseline_sha != expected_baseline_code_sha:
            print(
                "error: baseline code_sha mismatch: the baseline "
                f"artifact records code_sha {baseline_sha}, but the "
                "resolved baseline run is "
                f"{expected_baseline_code_sha}; the artifact did not "
                "come from the resolved immutable run — refusing",
                file=sys.stderr,
            )
            return 1
    if not baseline_benchmarks:
        print("error: no benchmarks in baseline", file=sys.stderr)
        return 1

    if not current_benchmarks:
        print("error: no benchmarks in current results", file=sys.stderr)
        return 1

    # Matched workload identities are required: a baseline benchmark
    # that is absent from the current results is a missing/renamed
    # result, not a skipped comparison.
    shared_names = sorted(set(baseline_benchmarks) & set(current_benchmarks))
    missing_names = sorted(set(baseline_benchmarks) - set(current_benchmarks))
    extra_names = sorted(set(current_benchmarks) - set(baseline_benchmarks))
    if missing_names:
        for name in missing_names:
            print(
                f"error: benchmark '{name}' is in the baseline but missing "
                "from the current results (renamed or dropped?)",
                file=sys.stderr,
            )
    if extra_names:
        for name in extra_names:
            print(
                f"warning: benchmark '{name}' is in the current results "
                "but not in the baseline (new workload; not compared)",
            )
    if not shared_names:
        print(
            "error: zero overlapping benchmarks between baseline and "
            f"current results ({len(baseline_benchmarks)} baseline vs "
            f"{len(current_benchmarks)} current, 0 shared names); "
            "comparison is required and cannot report 'no significant changes'",
            file=sys.stderr,
        )
        return 1
    if missing_names:
        print(
            "error: comparison is incomplete — "
            f"{len(missing_names)} baseline benchmark(s) have no current "
            "result; failing rather than reporting on a partial overlap",
            file=sys.stderr,
        )
        return 1

    # Predeclared slices (ENG-13): the compared set must cover the
    # declared slices. A slice absent from both files is invisible to
    # the overlap checks above and must still fail.
    if expected_benchmarks is not None:
        missing_expected = sorted(set(expected_benchmarks) - set(shared_names))
        if missing_expected:
            for name in missing_expected:
                print(
                    f"error: predeclared benchmark slice '{name}' has no "
                    "matched result in the comparison (missing from the "
                    "baseline, the current results, or both)",
                    file=sys.stderr,
                )
            print(
                "error: comparison does not cover the predeclared slices; "
                f"{len(missing_expected)} expected slice(s) uncompared — "
                "refusing rather than reporting on a reduced set",
                file=sys.stderr,
            )
            return 1

    if validate_only:
        print(f"Validated {len(shared_names)} matched benchmark workload(s).")
        return 0

    current_identity = extract_identity(current_data)
    environment_error = _timing_environment_error(baseline_identity, current_identity)
    if environment_error is not None:
        print(f"error: {environment_error}", file=sys.stderr)
        return 1
    print(
        "Baseline identity: code_sha="
        f"{baseline_identity.get('code_sha')} "
        f"python_version={baseline_identity['python_version']} "
        f"lockfile_sha256={baseline_identity['lockfile_sha256']}"
    )
    print(
        "Current identity: code_sha="
        f"{current_identity.get('code_sha')} "
        f"python_version={current_identity['python_version']} "
        f"lockfile_sha256={current_identity['lockfile_sha256']}"
    )

    regressions = []
    improvements = []
    for name in shared_names:
        ratio = current_benchmarks[name] / baseline_benchmarks[name]
        pct_change = (ratio - 1) * 100

        if ratio > threshold:
            regressions.append((name, ratio, pct_change))
        elif ratio < 1 / threshold:
            improvements.append((name, ratio, pct_change))

    print(f"Comparison (threshold: {threshold:.2f}x = {threshold * 100 - 100:.0f}% slower)")
    print(f"  Baseline: {baseline}")
    print(f"  Current:  {current}")
    print(f"  Total benchmarks compared: {len(shared_names)}")
    print()

    if regressions:
        print("REGRESSIONS")
        for name, ratio, pct in regressions:
            print(f"  {name}: {pct:+.1f}% (ratio: {ratio:.3f})")
        print()

    if improvements:
        print(f"IMPROVEMENTS (latency ratio below {1 / threshold:.3f})")
        for name, ratio, pct in improvements:
            print(f"  {name}: {pct:+.1f}% (ratio: {ratio:.3f})")
        print()

    if not regressions and not improvements:
        print("No significant changes detected.")
        print()

    if regressions:
        print("::error::Performance regression detected!")
        return 1

    return 0


def resolve_baseline_requirement(
    *,
    event_name: str,
    baseline_ref_input: str | None,
    bootstrap_baseline: bool = False,
    workflow_ref: str = "refs/heads/main",
) -> tuple[str, str]:
    """Resolve the comparison requirement for a workflow event.

    Args:
        event_name: Trigger name from the workflow.
        baseline_ref_input: Optional baseline reference supplied at dispatch.
        bootstrap_baseline: Whether to record the first baseline during manual dispatch.
        workflow_ref: Git reference under which the workflow is running.

    Returns:
        The comparison status and baseline reference. A manual bootstrap on
        main returns ``skipped`` and an empty reference.

    Raises:
        ValueError: A manual bootstrap was requested outside main.
    """
    ref = (baseline_ref_input or "").strip()
    if event_name == "workflow_dispatch" and bootstrap_baseline:
        if workflow_ref != "refs/heads/main":
            raise ValueError("Benchmark bootstrap must run on main.")
        return ("skipped", "")
    if ref:
        return ("required", ref)
    return ("required", "main")


def update_baseline(*, baseline: Path, current: Path) -> int:
    """Replace a baseline with current results from an identified environment.

    Args:
        baseline: Destination JSON path for the updated baseline.
        current: Results containing measured means, the Python version, and
            the dependency lock digest.

    Returns:
        Zero after publishing the updated baseline, or one if the current
        results are invalid or the destination cannot be written.
    """
    try:
        current_data = load_json(current)
        benchmarks = _benchmark_means(current_data)
    except FileNotFoundError:
        print(f"error: current results file not found: {current}", file=sys.stderr)
        return 1
    except (OSError, ValueError) as exc:
        print(f"error: cannot read current results file {current}: {exc}", file=sys.stderr)
        return 1
    if not benchmarks:
        print(
            f"error: no benchmarks in {current}; refusing to update the baseline", file=sys.stderr
        )
        return 1
    identity = extract_identity(current_data)
    if "python_version" not in identity or "lockfile_sha256" not in identity:
        print(
            f"error: {current} carries no environment identity "
            "(python_version / lockfile_sha256); stamp it with "
            "`performance_baseline.py stamp` before re-baselining",
            file=sys.stderr,
        )
        return 1
    try:
        save_json(baseline, current_data)
    except (OSError, ValueError) as exc:
        print(f"error: could not update {baseline}: {exc}", file=sys.stderr)
        return 1
    print(f"Updated baseline: {baseline}")
    print(f"  Benchmarks: {len(benchmarks)}")
    return 0


def main(argv: list[str] | None = None) -> int:
    """Parse and run one performance baseline command.

    Args:
        argv: Command-line arguments, defaulting to the process arguments.

    Returns:
        The command exit status.
    """
    parser = argparse.ArgumentParser(
        description="Manage performance baselines for TextForensics",
    )
    subparsers = parser.add_subparsers(dest="command", required=True)

    # Create command
    create_parser = subparsers.add_parser("create", help="Create new baseline")
    create_parser.add_argument(
        "--output",
        type=Path,
        default=Path("performance_baseline.json"),
        help="Output baseline file (default: performance_baseline.json)",
    )

    # Compare command
    compare_parser = subparsers.add_parser("compare", help="Compare against baseline")
    compare_parser.add_argument(
        "--baseline",
        type=Path,
        required=True,
        help="Baseline JSON file",
    )
    compare_parser.add_argument(
        "--current",
        type=Path,
        required=True,
        help="Current benchmark JSON file",
    )
    compare_parser.add_argument(
        "--threshold",
        type=float,
        default=1.20,
        help="Regression threshold as ratio (default: 1.20 = 20% slower)",
    )
    compare_parser.add_argument(
        "--expected-benchmarks",
        type=str,
        default=None,
        help="Comma-separated predeclared slice names that must all be compared",
    )
    compare_parser.add_argument(
        "--expected-benchmarks-file",
        type=Path,
        default=None,
        help="File listing predeclared slice names, one per line",
    )
    compare_parser.add_argument(
        "--expected-baseline-code-sha",
        type=str,
        default=None,
        help="Head SHA of the resolved baseline run; the baseline artifact must record it",
    )

    compare_parser.add_argument(
        "--validate-only",
        action="store_true",
        help="Validate the archived source identity and workload coverage before remeasurement",
    )

    # Stamp command
    stamp_parser = subparsers.add_parser(
        "stamp", help="Stamp benchmark results with their environment identity"
    )
    stamp_parser.add_argument(
        "--results",
        type=Path,
        required=True,
        help="pytest-benchmark JSON file to stamp in place",
    )
    stamp_parser.add_argument(
        "--lockfile",
        type=Path,
        default=None,
        help="Pinned lockfile to hash (default: requirements-hashed.txt)",
    )

    # Update command
    update_parser = subparsers.add_parser("update", help="Update baseline with current results")
    update_parser.add_argument(
        "--baseline",
        type=Path,
        required=True,
        help="Baseline JSON file to update",
    )
    update_parser.add_argument(
        "--current",
        type=Path,
        required=True,
        help="Current benchmark JSON file",
    )

    args = parser.parse_args(argv)

    if args.command == "create":
        return create_baseline(output=args.output)
    elif args.command == "compare":
        expected: list[str] | None = None
        if args.expected_benchmarks is not None and args.expected_benchmarks_file is not None:
            parser.error(
                "--expected-benchmarks and --expected-benchmarks-file are mutually exclusive"
            )
        if args.expected_benchmarks is not None:
            expected = [
                name.strip() for name in args.expected_benchmarks.split(",") if name.strip()
            ]
        elif args.expected_benchmarks_file is not None:
            try:
                expected = [
                    line.strip()
                    for line in args.expected_benchmarks_file.read_text(
                        encoding="utf-8"
                    ).splitlines()
                    if line.strip() and not line.strip().startswith("#")
                ]
            except OSError as exc:
                print(f"error: cannot read expected-benchmarks file: {exc}", file=sys.stderr)
                return 1
        return compare_baselines(
            baseline=args.baseline,
            current=args.current,
            threshold=args.threshold,
            expected_benchmarks=expected,
            expected_baseline_code_sha=args.expected_baseline_code_sha,
            validate_only=args.validate_only,
        )
    elif args.command == "stamp":
        return stamp_identity(results=args.results, lockfile=args.lockfile)
    elif args.command == "update":
        return update_baseline(baseline=args.baseline, current=args.current)

    return 1


if __name__ == "__main__":
    raise SystemExit(main())
