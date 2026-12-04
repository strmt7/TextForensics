"""RED regression tests for ENG-13: benchmark comparison must be honest.

- Disjoint benchmark names must fail, never "No significant changes
  detected" with a compared count of 1 and zero shared benchmarks.
- Missing means / missing baseline benchmarks must fail when comparison
  is required.
- A missing baseline file must fail cleanly (exit 1, explicit error).
- Baseline comparison is REQUIRED by default on push/schedule/dispatch:
  the workflow condition logic is tested via resolve_baseline_requirement
  and via structural assertions on .github/workflows/benchmark.yml.
"""

import importlib.util
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest
import yaml

SCRIPTS_DIR = Path(__file__).parent.parent / "scripts"
REPO_ROOT = Path(__file__).parent.parent
WORKFLOW = REPO_ROOT / ".github" / "workflows" / "benchmark.yml"

# Validated 2026-11-10 with read-only `gh api
# repos/actions/download-artifact/commits/<sha>` (HTTP 200).
# The old pin cf430e030ddbb5b0abf93d22962f4752f3646cd9 is an
# upload-artifact commit: the same endpoint returns HTTP 422 for it
# in actions/download-artifact.
VALIDATED_DOWNLOAD_ARTIFACT_SHA = "9000827ccba6bdab643e8b6fd33ac0654aef8333"  # v8.0.2
INVALID_DOWNLOAD_ARTIFACT_SHA = "cf430e030ddbb5b0abf93d22962f4752f3646cd9"


def _load_baseline_module():
    spec = importlib.util.spec_from_file_location(
        "performance_baseline", SCRIPTS_DIR / "performance_baseline.py"
    )
    module = importlib.util.module_from_spec(spec)
    sys.modules["performance_baseline"] = module
    spec.loader.exec_module(module)
    return module


@pytest.fixture(scope="module")
def baseline_mod():
    return _load_baseline_module()


def _write_json(path: Path, data: dict) -> Path:
    path.write_text(json.dumps(data), encoding="utf-8")
    return path


def _bench(name: str, mean: float | None) -> dict:
    stats: dict = {}
    if mean is not None:
        stats["mean"] = mean
    return {"name": name, "stats": stats}


# ENG-13 (W7): a comparison is only meaningful for identical pinned
# code/environment. Fixtures carry a matching stamped identity block
# (the workflow stamps pytest-performance.json with
# `performance_baseline.py stamp` before comparing); tests that omit
# the identity must fail (see test_compare_*_identity_* below).
def _identity(
    code_sha: str = "a" * 40,
    python_version: str = "3.12.3",
    lockfile_sha256: str = "b" * 64,
) -> dict:
    return {
        "environment": {
            "code_sha": code_sha,
            "python_version": python_version,
            "lockfile": "requirements-hashed.txt",
            "lockfile_sha256": lockfile_sha256,
            "platform": "linux",
        }
    }


def _doc(benchmarks: list, **identity_overrides) -> dict:
    data: dict = {"benchmarks": benchmarks}
    data.update(_identity(**identity_overrides))
    return data


def test_archived_baseline_validation_checks_identity_without_comparing_timings(
    baseline_mod, tmp_path, capsys
):
    baseline = _write_json(tmp_path / "archived.json", _doc([_bench("test_alpha", 0.1)]))
    current = _write_json(tmp_path / "current.json", _doc([_bench("test_alpha", 0.2)]))
    command = [
        "compare",
        "--baseline",
        str(baseline),
        "--current",
        str(current),
        "--expected-benchmarks",
        "test_alpha",
    ]

    assert baseline_mod.main([*command, "--validate-only"]) == 0
    output = capsys.readouterr().out
    assert "Validated 1 matched benchmark workload" in output
    assert "Total benchmarks compared" not in output
    assert (
        baseline_mod.main([*command, "--validate-only", "--expected-baseline-code-sha", "c" * 40])
        == 1
    )
    assert "code_sha mismatch" in capsys.readouterr().err
    assert baseline_mod.main(command) == 1
    assert "Performance regression detected" in capsys.readouterr().out


@pytest.mark.parametrize("archived_python", ["3.11.11", "3.12.11"])
def test_archived_baseline_can_be_remeasured_on_new_python(
    baseline_mod, tmp_path, capsys, archived_python
):
    archived = _write_json(
        tmp_path / "archived.json",
        _doc([_bench("test_alpha", 0.1)], python_version=archived_python),
    )
    current = _write_json(
        tmp_path / "current.json",
        _doc([_bench("test_alpha", 0.2)], code_sha="b" * 40, python_version="3.12.12"),
    )
    paired = _write_json(
        tmp_path / "paired.json", _doc([_bench("test_alpha", 0.19)], python_version="3.12.12")
    )
    command = [
        "compare",
        "--current",
        str(current),
        "--expected-benchmarks",
        "test_alpha",
        "--expected-baseline-code-sha",
        "a" * 40,
    ]

    assert baseline_mod.main([*command, "--baseline", str(archived), "--validate-only"]) == 0
    assert "Validated 1 matched benchmark workload" in capsys.readouterr().out
    assert baseline_mod.main([*command, "--baseline", str(archived)]) == 1
    assert "python_version mismatch" in capsys.readouterr().err
    assert baseline_mod.main([*command, "--baseline", str(paired)]) == 0
    assert "Total benchmarks compared: 1" in capsys.readouterr().out


def test_create_stamps_benchmark_json_even_with_pytest_console_output(
    baseline_mod, tmp_path, monkeypatch
):
    def run_pytest(args, *, cwd, **kwargs):
        assert cwd == REPO_ROOT
        json_path = next(
            arg.removeprefix("--benchmark-json=")
            for arg in args
            if arg.startswith("--benchmark-json=")
        )
        _write_json(Path(json_path), {"benchmarks": [_bench("test_alpha", 1.0)]})
        return subprocess.CompletedProcess(args, 0, stdout="1 passed in 1.0s\n", stderr="")

    monkeypatch.setattr(baseline_mod, "_git_head_sha", lambda **kwargs: "a" * 40)
    monkeypatch.setattr(baseline_mod.subprocess, "run", run_pytest)
    monkeypatch.chdir(tmp_path)
    output = Path("baseline.json")

    assert baseline_mod.create_baseline(output=output) == 0
    data = baseline_mod.load_json(output)
    assert data["benchmarks"] == [_bench("test_alpha", 1.0)]
    assert data["environment"]["code_sha"] == "a" * 40
    assert list(tmp_path.iterdir()) == [tmp_path / output]


@pytest.mark.parametrize(
    "returncode, contents", [(1, '{"benchmarks": [1]}'), (0, '{"benchmarks": []}'), (0, "[]")]
)
def test_create_preserves_baseline_if_benchmark_results_fail(
    baseline_mod, tmp_path, monkeypatch, returncode, contents
):
    def run_pytest(args, **kwargs):
        json_path = next(
            arg.removeprefix("--benchmark-json=")
            for arg in args
            if arg.startswith("--benchmark-json=")
        )
        Path(json_path).write_text(contents, encoding="utf-8")
        return subprocess.CompletedProcess(args, returncode, stdout="pytest summary\n", stderr="")

    monkeypatch.setattr(baseline_mod.subprocess, "run", run_pytest)
    original = _doc([_bench("test_existing", 2.0)])
    output = _write_json(tmp_path / "baseline.json", original)

    assert baseline_mod.create_baseline(output=output) == 1
    assert baseline_mod.load_json(output) == original
    assert list(tmp_path.iterdir()) == [output]


# ---------------------------------------------------------------------------
# compare_baselines: zero-overlap / missing / invalid results
# ---------------------------------------------------------------------------


def test_compare_zero_overlap_names_fails(baseline_mod, tmp_path, capsys):
    """ENG-13: wholly disjoint names must fail, not report 'no changes'."""
    base = _write_json(tmp_path / "baseline.json", _doc([_bench("test_alpha", 1.0)]))
    curr = _write_json(tmp_path / "current.json", _doc([_bench("test_beta", 1.0)]))
    code = baseline_mod.compare_baselines(baseline=base, current=curr)
    captured = capsys.readouterr()
    out = captured.out + captured.err
    assert code != 0
    assert "zero" in out.lower() and "overlap" in out.lower()
    assert "No significant changes detected" not in out


def test_compare_missing_baseline_benchmark_in_current_fails(baseline_mod, tmp_path, capsys):
    """A baseline benchmark renamed/absent in current results must fail."""
    base = _write_json(
        tmp_path / "baseline.json",
        _doc([_bench("test_alpha", 1.0), _bench("test_gamma", 2.0)]),
    )
    curr = _write_json(tmp_path / "current.json", _doc([_bench("test_alpha", 1.0)]))
    code = baseline_mod.compare_baselines(baseline=base, current=curr)
    captured = capsys.readouterr()
    out = captured.out + captured.err
    assert code != 0
    assert "test_gamma" in out


def test_compare_missing_mean_fails(baseline_mod, tmp_path, capsys):
    """A benchmark without a mean in either file must fail, not be skipped."""
    base = _write_json(tmp_path / "baseline.json", _doc([_bench("test_alpha", 1.0)]))
    curr = _write_json(tmp_path / "current.json", _doc([_bench("test_alpha", None)]))
    code = baseline_mod.compare_baselines(baseline=base, current=curr)
    captured = capsys.readouterr()
    out = captured.out + captured.err
    assert code != 0
    assert "test_alpha" in out
    assert "mean" in out.lower()


@pytest.mark.parametrize("mean", [float("nan"), float("inf"), -1.0, 0.0, True])
def test_compare_invalid_mean_fails(baseline_mod, tmp_path, capsys, mean):
    base = _write_json(tmp_path / "baseline.json", _doc([_bench("test_alpha", 1.0)]))
    curr = _write_json(tmp_path / "current.json", _doc([_bench("test_alpha", mean)]))

    assert baseline_mod.compare_baselines(baseline=base, current=curr) == 1
    assert "invalid mean" in capsys.readouterr().err


def test_compare_duplicate_workload_names_fail(baseline_mod, tmp_path, capsys):
    base = _write_json(tmp_path / "baseline.json", _doc([_bench("test_alpha", 1.0)]))
    curr = _write_json(
        tmp_path / "current.json", _doc([_bench("test_alpha", 1.5), _bench("test_alpha", 1.0)])
    )

    assert baseline_mod.compare_baselines(baseline=base, current=curr) == 1
    assert "duplicate benchmark name" in capsys.readouterr().err


def test_compare_nonfinite_threshold_fails(baseline_mod, tmp_path, capsys):
    base = _write_json(tmp_path / "baseline.json", _doc([_bench("test_alpha", 1.0)]))
    curr = _write_json(tmp_path / "current.json", _doc([_bench("test_alpha", 2.0)]))

    assert baseline_mod.compare_baselines(baseline=base, current=curr, threshold=float("nan")) == 1
    assert "threshold must be" in capsys.readouterr().err


def test_compare_platform_mismatch_fails(baseline_mod, tmp_path, capsys):
    baseline = _doc([_bench("test_alpha", 1.0)])
    current = _doc([_bench("test_alpha", 1.0)])
    current["environment"]["platform"] = "win32"
    base = _write_json(tmp_path / "baseline.json", baseline)
    curr = _write_json(tmp_path / "current.json", current)

    assert baseline_mod.compare_baselines(baseline=base, current=curr) == 1
    assert "platform mismatch" in capsys.readouterr().err


def test_compare_missing_baseline_file_fails_cleanly(baseline_mod, tmp_path, capsys):
    """A failed/missing baseline download must fail with an explicit error."""
    curr = _write_json(tmp_path / "current.json", _doc([_bench("test_alpha", 1.0)]))
    code = baseline_mod.compare_baselines(baseline=tmp_path / "no-such-baseline.json", current=curr)
    captured = capsys.readouterr()
    out = captured.out + captured.err
    assert code != 0
    assert "baseline" in out.lower()


def test_compare_matching_names_reports_matched_count(baseline_mod, tmp_path, capsys):
    """Clean control: overlapping names compare, and the count is matched."""
    base = _write_json(
        tmp_path / "baseline.json",
        _doc([_bench("test_alpha", 1.0), _bench("test_beta", 2.0)]),
    )
    curr = _write_json(
        tmp_path / "current.json",
        _doc([_bench("test_alpha", 1.05), _bench("test_beta", 2.0)]),
    )
    code = baseline_mod.compare_baselines(baseline=base, current=curr)
    out = capsys.readouterr().out
    assert code == 0
    assert "Total benchmarks compared: 2" in out
    assert "No significant changes detected" in out


def test_compare_regression_still_fails(baseline_mod, tmp_path, capsys):
    """A >20% slowdown on a matched benchmark still fails the gate."""
    base = _write_json(tmp_path / "baseline.json", _doc([_bench("test_alpha", 1.0)]))
    curr = _write_json(tmp_path / "current.json", _doc([_bench("test_alpha", 1.5)]))
    code = baseline_mod.compare_baselines(baseline=base, current=curr)
    assert code != 0


# ---------------------------------------------------------------------------
# ENG-13 (W7): identical pinned code/environment is required
# ---------------------------------------------------------------------------


def test_compare_python_version_mismatch_fails(baseline_mod, tmp_path, capsys):
    """A baseline measured on a different Python is incomparable: refuse."""
    base = _write_json(
        tmp_path / "baseline.json", _doc([_bench("test_alpha", 1.0)], python_version="3.11.0")
    )
    curr = _write_json(
        tmp_path / "current.json", _doc([_bench("test_alpha", 1.0)], python_version="3.12.3")
    )
    code = baseline_mod.compare_baselines(baseline=base, current=curr)
    captured = capsys.readouterr()
    out = captured.out + captured.err
    assert code != 0
    assert "python" in out.lower()


def test_compare_lockfile_mismatch_fails(baseline_mod, tmp_path, capsys):
    """A baseline measured against a different pinned lockfile is stale: refuse."""
    base = _write_json(
        tmp_path / "baseline.json", _doc([_bench("test_alpha", 1.0)], lockfile_sha256="b" * 64)
    )
    curr = _write_json(
        tmp_path / "current.json", _doc([_bench("test_alpha", 1.0)], lockfile_sha256="c" * 64)
    )
    code = baseline_mod.compare_baselines(baseline=base, current=curr)
    captured = capsys.readouterr()
    out = captured.out + captured.err
    assert code != 0
    assert "lockfile" in out.lower()


def test_compare_missing_identity_fails(baseline_mod, tmp_path, capsys):
    """A baseline without any environment identity is incomparable: refuse."""
    base = _write_json(tmp_path / "baseline.json", {"benchmarks": [_bench("test_alpha", 1.0)]})
    curr = _write_json(tmp_path / "current.json", _doc([_bench("test_alpha", 1.0)]))
    code = baseline_mod.compare_baselines(baseline=base, current=curr)
    captured = capsys.readouterr()
    out = captured.out + captured.err
    assert code != 0
    assert "identity" in out.lower()


def test_compare_baseline_without_lockfile_digest_fails(baseline_mod, tmp_path, capsys):
    """A pre-stamp baseline (no lockfile digest) cannot prove an identical
    environment: refuse, naming the remedy (re-publish a stamped baseline)."""
    baseline_data = _doc([_bench("test_alpha", 1.0)])
    del baseline_data["environment"]["lockfile_sha256"]
    base = _write_json(tmp_path / "baseline.json", baseline_data)
    curr = _write_json(tmp_path / "current.json", _doc([_bench("test_alpha", 1.0)]))
    code = baseline_mod.compare_baselines(baseline=base, current=curr)
    captured = capsys.readouterr()
    out = captured.out + captured.err
    assert code != 0
    assert "lockfile" in out.lower()


def test_compare_expected_baseline_code_sha_mismatch_fails(baseline_mod, tmp_path, capsys):
    """The baseline must come from the resolved immutable run: a code SHA
    that is not the resolved run's head SHA is refused, not plotted."""
    base = _write_json(tmp_path / "baseline.json", _doc([_bench("test_alpha", 1.0)]))
    curr = _write_json(
        tmp_path / "current.json", _doc([_bench("test_alpha", 1.0)], code_sha="d" * 40)
    )
    code = baseline_mod.compare_baselines(
        baseline=base, current=curr, expected_baseline_code_sha="e" * 40
    )
    captured = capsys.readouterr()
    out = captured.out + captured.err
    assert code != 0
    assert "code_sha" in out or "baseline" in out.lower()


def test_compare_expected_baseline_code_sha_match_passes(baseline_mod, tmp_path, capsys):
    """Control: baseline code SHA equal to the resolved run's SHA compares.
    (Baseline and current code SHAs legitimately differ: the baseline is
    the older main commit; only the environment must be identical.)"""
    base = _write_json(tmp_path / "baseline.json", _doc([_bench("test_alpha", 1.0)]))
    curr = _write_json(
        tmp_path / "current.json", _doc([_bench("test_alpha", 1.0)], code_sha="d" * 40)
    )
    code = baseline_mod.compare_baselines(
        baseline=base, current=curr, expected_baseline_code_sha="a" * 40
    )
    assert code == 0


def test_compare_pytest_benchmark_native_identity_is_read(baseline_mod, tmp_path, capsys):
    """Real pytest-benchmark JSON carries identity as machine_info /
    commit_info (no stamped block): that native identity is honoured."""
    base_data = {
        "machine_info": {"python_version": "3.12.3"},
        "commit_info": {"id": "a" * 40},
        "benchmarks": [_bench("test_alpha", 1.0)],
    }
    curr_data = {
        "machine_info": {"python_version": "3.12.3"},
        "commit_info": {"id": "d" * 40},
        "benchmarks": [_bench("test_alpha", 1.0)],
    }
    base = _write_json(tmp_path / "baseline.json", base_data)
    curr = _write_json(tmp_path / "current.json", curr_data)
    code = baseline_mod.compare_baselines(
        baseline=base, current=curr, expected_baseline_code_sha="a" * 40
    )
    # No lockfile digest in either file: the stamped lockfile check cannot
    # run, so this fails closed on the missing lockfile identity.
    assert code != 0
    captured = capsys.readouterr()
    assert "lockfile" in (captured.out + captured.err).lower()


# ---------------------------------------------------------------------------
# ENG-13 (W7): predeclared slices
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("validate_only", [False, True])
def test_compare_missing_predeclared_slice_fails(baseline_mod, tmp_path, capsys, validate_only):
    """A predeclared slice absent from BOTH files is still a failure: the
    compared set must cover the declared slices, not just the overlap."""
    base = _write_json(tmp_path / "baseline.json", _doc([_bench("test_alpha", 1.0)]))
    curr = _write_json(tmp_path / "current.json", _doc([_bench("test_alpha", 1.0)]))
    code = baseline_mod.compare_baselines(
        baseline=base,
        current=curr,
        expected_benchmarks=["test_alpha", "test_missing_slice"],
        validate_only=validate_only,
    )
    captured = capsys.readouterr()
    out = captured.out + captured.err
    assert code != 0
    assert "test_missing_slice" in out


def test_compare_all_predeclared_slices_present_passes(baseline_mod, tmp_path, capsys):
    base = _write_json(
        tmp_path / "baseline.json",
        _doc([_bench("test_alpha", 1.0), _bench("test_beta", 2.0)]),
    )
    curr = _write_json(
        tmp_path / "current.json",
        _doc([_bench("test_alpha", 1.0), _bench("test_beta", 2.0)]),
    )
    code = baseline_mod.compare_baselines(
        baseline=base, current=curr, expected_benchmarks=["test_alpha", "test_beta"]
    )
    assert code == 0


def test_benchmark_slices_match_test_file():
    """The predeclared slice manifest must equal the benchmark tests in
    tests/test_performance.py, so the manifest cannot drift from the suite."""
    import re

    manifest = SCRIPTS_DIR / "benchmark-slices.txt"
    declared = {
        line.strip()
        for line in manifest.read_text(encoding="utf-8").splitlines()
        if line.strip() and not line.strip().startswith("#")
    }
    test_file = REPO_ROOT / "tests" / "test_performance.py"
    found = set(
        re.findall(r"def (test_\w+)\(self, benchmark", test_file.read_text(encoding="utf-8"))
    )
    assert declared, "slice manifest is empty"
    assert declared == found, (
        f"slice manifest drifted from tests/test_performance.py: "
        f"only-in-manifest={sorted(declared - found)}, only-in-tests={sorted(found - declared)}"
    )


# ---------------------------------------------------------------------------
# ENG-13 (W7): stamp subcommand records the identity
# ---------------------------------------------------------------------------


def test_stamp_records_identity(baseline_mod, tmp_path):
    """stamp adds an environment block with code SHA, Python and the
    pinned-lockfile digest, so the artifact is comparable later."""
    measured = baseline_mod.build_environment_identity(repo_root=REPO_ROOT)
    results = _write_json(
        tmp_path / "pytest-performance.json",
        {
            "machine_info": {"python_version": measured["python_version"]},
            "commit_info": {"id": measured["code_sha"]},
            "benchmarks": [_bench("test_alpha", 1.0)],
        },
    )
    code = baseline_mod.stamp_identity(results=results, repo_root=REPO_ROOT)
    assert code == 0
    stamped = json.loads(results.read_text(encoding="utf-8"))
    env = stamped["environment"]
    assert env["python_version"].startswith("3.")
    assert env["code_sha"]
    assert env["lockfile"] == "requirements-hashed.txt"
    import hashlib

    assert (
        env["lockfile_sha256"]
        == hashlib.sha256((REPO_ROOT / "requirements-hashed.txt").read_bytes()).hexdigest()
    )
    assert stamped["benchmarks"] == [_bench("test_alpha", 1.0)]


def test_stamp_preserves_results_from_a_different_revision(
    baseline_mod, tmp_path, monkeypatch, capsys
):
    monkeypatch.setattr(baseline_mod, "_git_head_sha", lambda **kwargs: "b" * 40)
    results = _write_json(
        tmp_path / "pytest-performance.json",
        {"commit_info": {"id": "a" * 40}, "benchmarks": [_bench("test_alpha", 1.0)]},
    )
    original = results.read_bytes()
    assert baseline_mod.stamp_identity(results=results) == 1
    assert results.read_bytes() == original
    assert "code_sha" in capsys.readouterr().err


@pytest.mark.parametrize("action", ["stamp", "update"])
def test_failed_benchmark_replacement_preserves_the_original(
    baseline_mod, tmp_path, monkeypatch, capsys, action
):
    old = _write_json(tmp_path / "baseline.json", _doc([_bench("test_existing", 2.0)]))
    candidate = _write_json(tmp_path / "current.json", _doc([_bench("test_alpha", 1.0)]))
    original = old.read_bytes()
    real_replace = Path.replace

    def reject_output(path, target):
        if Path(target) == old:
            raise OSError("simulated replacement failure")
        return real_replace(path, target)

    monkeypatch.setattr(Path, "replace", reject_output)
    monkeypatch.setattr(baseline_mod, "_git_head_sha", lambda **kwargs: "a" * 40)
    monkeypatch.setattr(
        baseline_mod, "build_environment_identity", lambda **opts: _identity()["environment"]
    )
    if action == "stamp":
        assert baseline_mod.stamp_identity(results=old) == 1
    else:
        assert baseline_mod.update_baseline(baseline=old, current=candidate) == 1
    assert old.read_bytes() == original
    assert sorted(tmp_path.iterdir()) == [old, candidate]
    assert "simulated replacement failure" in capsys.readouterr().err


def test_stamp_is_idempotent(baseline_mod, tmp_path):
    results = _write_json(
        tmp_path / "pytest-performance.json",
        {"benchmarks": [_bench("test_alpha", 1.0)]},
    )
    assert baseline_mod.stamp_identity(results=results, repo_root=REPO_ROOT) == 0
    first = json.loads(results.read_text(encoding="utf-8"))
    assert baseline_mod.stamp_identity(results=results, repo_root=REPO_ROOT) == 0
    second = json.loads(results.read_text(encoding="utf-8"))
    assert first == second


def test_stamp_missing_file_fails(baseline_mod, tmp_path, capsys):
    assert baseline_mod.stamp_identity(results=tmp_path / "no-such.json", repo_root=REPO_ROOT) != 0
    captured = capsys.readouterr()
    assert "error" in (captured.out + captured.err).lower()


def test_stamp_empty_benchmarks_fails(baseline_mod, tmp_path, capsys):
    results = _write_json(tmp_path / "empty.json", {"benchmarks": []})
    assert baseline_mod.stamp_identity(results=results, repo_root=REPO_ROOT) != 0
    captured = capsys.readouterr()
    assert "benchmark" in (captured.out + captured.err).lower()


# ---------------------------------------------------------------------------
# Event-payload logic: comparison required by default
# ---------------------------------------------------------------------------


def test_resolve_baseline_requirement_event_payloads(baseline_mod):
    """push/schedule/dispatch must require comparison by default.

    A manual bootstrap on main reports a skipped comparison.
    """
    resolve = baseline_mod.resolve_baseline_requirement
    assert resolve(event_name="push", baseline_ref_input=None) == ("required", "main")
    assert resolve(event_name="schedule", baseline_ref_input=None) == ("required", "main")
    assert resolve(event_name="workflow_dispatch", baseline_ref_input="main") == (
        "required",
        "main",
    )
    assert resolve(event_name="workflow_dispatch", baseline_ref_input="HEAD~1") == (
        "required",
        "HEAD~1",
    )
    assert resolve(event_name="workflow_dispatch", baseline_ref_input="") == ("required", "main")
    assert resolve(
        event_name="workflow_dispatch", baseline_ref_input="main", bootstrap_baseline=True
    ) == ("skipped", "")
    assert resolve(event_name="schedule", baseline_ref_input="main", bootstrap_baseline=True) == (
        "required",
        "main",
    )
    with pytest.raises(ValueError, match="must run on main"):
        resolve(
            event_name="workflow_dispatch",
            baseline_ref_input="main",
            bootstrap_baseline=True,
            workflow_ref="refs/heads/review",
        )
    # No event may resolve to "passed" without a baseline.
    for event in ("push", "schedule", "workflow_dispatch"):
        status, _ref = resolve(event_name=event, baseline_ref_input=None)
        assert status == "required"


# ---------------------------------------------------------------------------
# Workflow structure: benchmark.yml
# ---------------------------------------------------------------------------


def _workflow_steps():
    data = yaml.safe_load(WORKFLOW.read_text(encoding="utf-8"))
    return data["jobs"]["benchmark"]["steps"]


def _step_by_name(name_fragment: str):
    for step in _workflow_steps():
        if name_fragment in str(step.get("name", "")):
            return step
    raise AssertionError(f"no step matching {name_fragment!r} in benchmark.yml")


@pytest.mark.skipif(shutil.which("bash") is None, reason="GitHub Actions uses Bash")
@pytest.mark.parametrize(
    ("event", "flag", "ref", "status"),
    [
        ("workflow_dispatch", "true", "refs/heads/main", "skipped"),
        ("workflow_dispatch", "false", "refs/heads/main", "required"),
        ("schedule", "true", "refs/heads/main", "required"),
        ("workflow_dispatch", "true", "refs/heads/review", "error"),
    ],
)
def test_benchmark_resolver_uses_explicit_bootstrap_flag(tmp_path, event, flag, ref, status):
    script = str(_step_by_name("Resolve baseline run")["run"])
    output = tmp_path / "github-output"
    env = {
        **os.environ,
        "GITHUB_EVENT_NAME": event,
        "GITHUB_REF": ref,
        "GITHUB_OUTPUT": output.name,
        "GITHUB_REPOSITORY": "owner/example",
        "BOOTSTRAP_BASELINE": flag,
        "RAW_REF": "main",
    }
    gh_stub = r"""gh() {
  case "$*" in
    *'/artifacts?per_page=100'*) printf '1\n' ;;
    *) printf '123\tabcdef\n' ;;
  esac
}
"""
    result = subprocess.run(
        ["bash", "-e", "-o", "pipefail", "-c", gh_stub + script],
        cwd=tmp_path,
        env=env,
        capture_output=True,
        text=True,
        timeout=15,
    )
    if status == "error":
        assert result.returncode == 1
        assert "main" in result.stdout
        assert not output.exists()
    else:
        assert result.returncode == 0, result.stderr
        metadata = dict(line.split("=", 1) for line in output.read_text().splitlines())
        assert metadata["status"] == status
        if status == "skipped":
            assert "bootstrap-baseline" in metadata["reason"]
            assert "run_id" not in metadata
        else:
            assert metadata["run_id"] == "123"
            assert metadata["baseline_sha"] == "abcdef"


def test_benchmark_download_pin_is_valid_download_artifact_commit():
    """ENG-13: the download step must pin a real download-artifact commit."""
    step = _step_by_name("Download performance baseline")
    uses = step["uses"]
    assert INVALID_DOWNLOAD_ARTIFACT_SHA not in uses
    assert uses == f"actions/download-artifact@{VALIDATED_DOWNLOAD_ARTIFACT_SHA}"


def test_benchmark_comparison_not_conditioned_on_dispatch_input():
    """ENG-13: comparison must run on push/schedule, not only on dispatch."""
    compare = _step_by_name("Compare performance against baseline")
    condition = str(compare.get("if", ""))
    assert "github.event.inputs.baseline-ref != ''" not in condition
    download = _step_by_name("Download performance baseline")
    assert "github.event.inputs.baseline-ref != ''" not in str(download.get("if", ""))


def test_benchmark_download_step_is_not_optional():
    """A failed baseline download must fail the job (no fail-on-error opt-out)."""
    step = _step_by_name("Download performance baseline")
    assert "continue-on-error" not in step
    assert step.get("with", {}).get("fail-on-error") is not False
    assert "fail-on-error" not in step.get("with", {})


def test_benchmark_compare_step_fails_when_baseline_missing():
    step = _step_by_name("Measure baseline revision on current runner")
    assert "required" in step["if"]
    script = str(step["run"])
    assert script.startswith("python scripts/performance_baseline.py compare --validate-only")
    assert "--baseline baseline/pytest-performance.json" in script


# ---------------------------------------------------------------------------
# Workflow structure (ENG-13, W7): the workflow must compare through the
# fail-closed helper, on a stamped identity, against a verified artifact.
# ---------------------------------------------------------------------------


def _step_index(name_fragment: str) -> int:
    for index, step in enumerate(_workflow_steps()):
        if name_fragment in str(step.get("name", "")):
            return index
    raise AssertionError(f"no step matching {name_fragment!r} in benchmark.yml")


def test_benchmark_download_step_skipped_when_comparison_skipped():
    """An explicit dispatch opt-out must not attempt a download: with an
    empty resolved run id the download would fail the job instead of
    skipping. The download step runs only when comparison is required."""
    step = _step_by_name("Download performance baseline")
    condition = str(step.get("if", ""))
    assert "resolve-baseline" in condition
    assert "required" in condition


def test_benchmark_resolve_step_verifies_baseline_artifact_and_sha():
    """Resolving a run id is not enough: the step must verify the
    performance-baseline-main artifact exists on that run and record
    the run's head SHA, so the comparison can prove the artifact came
    from the resolved immutable run."""
    step = _step_by_name("Resolve baseline run")
    script = str(step.get("run", ""))
    assert "artifacts" in script
    assert "performance-baseline-main" in script
    assert "baseline_sha=" in script
    assert "head_sha" in script


def test_benchmark_results_are_stamped_before_compare():
    """pytest-performance.json must carry its environment identity
    (code SHA, Python, pinned-lockfile digest) before it is compared
    or uploaded as a baseline, or the comparison cannot prove an
    identical environment."""
    stamp_index = _step_index("Stamp")
    compare_index = _step_index("Compare performance against baseline")
    upload_index = _step_index("Upload performance baseline")
    assert stamp_index < compare_index
    assert stamp_index < upload_index
    step = _step_by_name("Stamp")
    script = str(step.get("run", ""))
    assert "performance_baseline.py stamp" in script
    assert "pytest-performance.json" in script


def test_end_to_end_assertions_are_collected_by_the_benchmark_workflow():
    step = _step_by_name("Run end-to-end performance assertions")
    script = str(step["run"])
    assert "-m pytest tests/test_benchmarks.py" in script
    assert "--benchmark-only" not in script


def test_workflow_uses_one_sampling_profile_for_both_revisions():
    job = yaml.safe_load(WORKFLOW.read_text(encoding="utf-8"))["jobs"]["benchmark"]
    profile = job["env"]["BENCHMARK_PYTEST_ARGS"].split()
    assert "--benchmark-min-rounds=100" in profile
    assert "--benchmark-max-time=3" in profile
    assert "--benchmark-warmup=on" in profile
    assert "--benchmark-warmup-iterations=10" in profile
    for name in (
        "Run pytest-benchmark suite",
        "Measure baseline revision on current runner",
    ):
        script = _step_by_name(name)["run"]
        assert 'read -r -a benchmark_args <<< "$BENCHMARK_PYTEST_ARGS"' in script
        assert 'pytest tests/test_performance.py "${benchmark_args[@]}"' in script


def test_benchmark_compare_step_uses_fail_closed_helper():
    measure = "Measure baseline revision on current runner"
    compare = "Compare performance against baseline"
    assert (
        _step_index("Download performance baseline") < _step_index(measure) < _step_index(compare)
    )
    measure_script = str(_step_by_name(measure)["run"])
    assert measure_script.index("--validate-only") < measure_script.index("git worktree add")
    assert measure_script.index("git worktree add") < measure_script.index("-m pytest")
    assert '"$baseline_dir" "$BASELINE_SHA"' in measure_script
    assert (
        '--benchmark-json="$GITHUB_WORKSPACE/pytest-performance-paired-baseline.json"'
        in measure_script
    )
    for script in (measure_script, str(_step_by_name(compare)["run"])):
        assert "performance_baseline.py compare" in script
        assert "--expected-benchmarks-file scripts/benchmark-slices.txt" in script
        assert "--expected-baseline-code-sha" in script
    compare_script = str(_step_by_name(compare)["run"])
    assert "--baseline pytest-performance-paired-baseline.json" in compare_script
    assert "-m pytest" not in compare_script


def test_benchmark_compare_step_still_fails_on_regression():
    """The workflow and release verifier use the configured 20% limit."""
    from pytest_benchmark.utils import parse_compare_fail

    step = _step_by_name("Compare performance against baseline")
    assert "--threshold 1.20" in step["run"]
    release_verifier = (SCRIPTS_DIR / "verify_release.py").read_text(encoding="utf-8")
    baseline = {"mean": 0.1}
    match = re.search(r"--benchmark-compare-fail=([^\s\"']+)", release_verifier)
    assert match is not None
    check = parse_compare_fail(match[1])
    assert check.fails({"mean": 0.119}, baseline) is None
    assert check.fails({"mean": 0.121}, baseline) is not None
