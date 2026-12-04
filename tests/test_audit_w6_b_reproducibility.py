"""W6 Worker B regression tests: ENG-03 (reproducibility non-gating).

Red-first tests, written from the audit finding before the source fix:

- ENG-03: the reproducibility workflow builds twice and compares the
  wheel hashes, but the compare step only prints ``NOTE: Wheel builds
  differ (known limitation ...)`` and exits 0 — a differing build can
  never fail the job, so ``deterministic_builds`` was never established
  and the claim is unverified. The fix is an executable
  reproducibility check (``scripts/check_reproducibility.py``) that
  builds twice from independent clean source copies with
  ``SOURCE_DATE_EPOCH=1704067200``, compares bytes FATALLY, and
  explains member diffs instead of diagnosing every difference as a
  timestamp.

- The workflow's build-reproducibility job must invoke that check (no
  soft-fail, no ``|| true``, no ``continue-on-error`` on the compare).
"""

from __future__ import annotations

import hashlib
import importlib.util
import io
import json
import os
import subprocess
import sys
import tarfile
import zipfile
from pathlib import Path

import pytest
import yaml

REPO_ROOT = Path(__file__).parent.parent
SCRIPTS_DIR = REPO_ROOT / "scripts"
WORKFLOW = REPO_ROOT / ".github" / "workflows" / "reproducibility.yml"
CHECK_SCRIPT = SCRIPTS_DIR / "check_reproducibility.py"


def _load_check_script():
    spec = importlib.util.spec_from_file_location("check_reproducibility", CHECK_SCRIPT)
    module = importlib.util.module_from_spec(spec)
    sys.modules["check_reproducibility"] = module
    spec.loader.exec_module(module)
    return module


def _make_wheel(path: Path, members: dict[str, bytes]) -> None:
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as archive:
        for name in sorted(members):
            info = zipfile.ZipInfo(name, date_time=(1980, 1, 1, 0, 0, 0))
            archive.writestr(info, members[name])


def _make_sdist(path: Path, members: dict[str, bytes]) -> None:
    # Deterministic gzip: tarfile's "w:gz" mode writes the current time
    # into the gzip header, so build the tar in memory and gzip it with
    # a fixed mtime (the same rule the real build follows).
    import gzip

    buffer = io.BytesIO()
    with tarfile.open(fileobj=buffer, mode="w") as archive:
        for name in sorted(members):
            data = members[name]
            info = tarfile.TarInfo(name)
            info.size = len(data)
            info.mtime = 1704067200
            archive.addfile(info, io.BytesIO(data))
    # filename="" so no FNAME is stored in the gzip header (two files
    # with different names must still hash identically).
    with (
        open(path, "wb") as raw,
        gzip.GzipFile("", "wb", compresslevel=9, mtime=1704067200, fileobj=raw) as out,
    ):
        out.write(buffer.getvalue())


@pytest.fixture(scope="module")
def check_module():
    return _load_check_script()


@pytest.fixture
def build_source(tmp_path):
    source = tmp_path / "source"
    source.mkdir()
    lockfile = source / "requirements-tools-hashed.txt"
    lockfile.write_bytes(b"build==1.2.3\nsetuptools==80.0.0\nwheel==0.45.0\n")
    subprocess.run(["git", "init", "-q"], cwd=source, check=True)
    (source / "src").mkdir()
    (source / "src" / "module.py").write_text("# package source\n")
    subprocess.run(["git", "add", lockfile.name, "src"], cwd=source, check=True)
    subprocess.run(
        [
            "git",
            "-c",
            "user.name=Build Test",
            "-c",
            "user.email=build-test@example.invalid",
            "-c",
            "commit.gpgsign=false",
            "commit",
            "-qm",
            "Lock the build profile",
        ],
        cwd=source,
        check=True,
    )
    return source


class TestCompareFunctions:
    def test_identical_wheels_compare_clean(self, tmp_path, check_module):
        members = {
            "pkg/__init__.py": b"print('x')\n",
            "pkg-0.2.0.dist-info/METADATA": b"Name: pkg\n",
        }
        a = tmp_path / "a.whl"
        b = tmp_path / "b.whl"
        _make_wheel(a, members)
        _make_wheel(b, members)
        assert check_module.compare_wheels(a, b) == []

    def test_differing_wheel_member_is_explained(self, tmp_path, check_module):
        a = tmp_path / "a.whl"
        b = tmp_path / "b.whl"
        _make_wheel(a, {"pkg/__init__.py": b"print('x')\n"})
        _make_wheel(b, {"pkg/__init__.py": b"print('y')\n"})
        diffs = check_module.compare_wheels(a, b)
        assert diffs, "a differing member must be reported, not hidden"
        assert any("pkg/__init__.py" in d for d in diffs)

    def test_missing_wheel_member_is_explained(self, tmp_path, check_module):
        a = tmp_path / "a.whl"
        b = tmp_path / "b.whl"
        _make_wheel(a, {"pkg/__init__.py": b"x", "pkg/extra.py": b"y"})
        _make_wheel(b, {"pkg/__init__.py": b"x"})
        diffs = check_module.compare_wheels(a, b)
        assert any("pkg/extra.py" in d for d in diffs)

    def test_identical_sdists_compare_clean(self, tmp_path, check_module):
        members = {"pkg-0.2.0/PKG-INFO": b"Name: pkg\n"}
        a = tmp_path / "a.tar.gz"
        b = tmp_path / "b.tar.gz"
        _make_sdist(a, members)
        _make_sdist(b, members)
        assert check_module.compare_sdists(a, b) == []

    def test_differing_sdist_member_is_explained(self, tmp_path, check_module):
        a = tmp_path / "a.tar.gz"
        b = tmp_path / "b.tar.gz"
        _make_sdist(a, {"pkg-0.2.0/setup.py": b"a"})
        _make_sdist(b, {"pkg-0.2.0/setup.py": b"b"})
        diffs = check_module.compare_sdists(a, b)
        assert diffs
        assert any("setup.py" in d for d in diffs)

    def test_compare_does_not_blame_timestamps_for_content_diffs(self, tmp_path, check_module):
        # Member diffs must name the differing member and its bytes, not
        # diagnose every difference as a timestamp (the old workflow's
        # failure mode was to wave differences away as timestamps).
        a = tmp_path / "a.whl"
        b = tmp_path / "b.whl"
        _make_wheel(a, {"pkg/code.py": b"v1"})
        _make_wheel(b, {"pkg/code.py": b"v2"})
        diffs = check_module.compare_wheels(a, b)
        joined = "\n".join(diffs).lower()
        assert "pkg/code.py" in joined
        assert "timestamp" not in joined

    def test_check_reproducibility_reports_difference_fatally(
        self, tmp_path, check_module, monkeypatch, build_source
    ):
        # The fatal path: when the two builds differ, the check must
        # report identical=False with member diffs (main() turns that
        # into exit 1). Proven by feeding two differing artifacts
        # through the real comparison path, not by asserting on text.
        wheel_a = tmp_path / "a.whl"
        wheel_b = tmp_path / "b.whl"
        sdist_a = tmp_path / "a.tar.gz"
        sdist_b = tmp_path / "b.tar.gz"
        _make_wheel(wheel_a, {"pkg/code.py": b"v1"})
        _make_wheel(wheel_b, {"pkg/code.py": b"v2"})
        _make_sdist(sdist_a, {"pkg-0.2.0/setup.py": b"a"})
        _make_sdist(sdist_b, {"pkg-0.2.0/setup.py": b"a"})
        calls = {"n": 0}

        def fake_build_once(build_python, source_dir, outdir, epoch):
            calls["n"] += 1
            if calls["n"] == 1:
                return {"wheel": wheel_a, "sdist": sdist_a}
            return {"wheel": wheel_b, "sdist": sdist_b}

        monkeypatch.setattr(check_module, "_build_once", fake_build_once)
        monkeypatch.setattr(check_module, "_normalize_mtimes", lambda *a: None)
        monkeypatch.setattr(check_module, "_make_build_venv", lambda *a: Path("python"))
        report = check_module.check_reproducibility(build_source, 1704067200, tmp_path / "repro")
        assert report["identical"] is False
        assert report["wheel_a_sha256"] != report["wheel_b_sha256"]
        assert report["sdist_a_sha256"] == report["sdist_b_sha256"]
        assert any("pkg/code.py" in d for d in report["diffs"])


def test_clean_reproduction_inputs_keep_exact_revision(check_module, build_source, tmp_path):
    revision = subprocess.check_output(
        ["git", "rev-parse", "HEAD"], cwd=build_source, text=True
    ).strip()
    tracked = build_source / "requirements-tools-hashed.txt"
    original = tracked.read_bytes()
    tracked.write_text("uncommitted edit\n")
    (build_source / "local-input").write_text("untracked\n")
    copy = tmp_path / "input"
    check_module._export_clean_copy(build_source, revision, copy)
    check_module._normalize_mtimes(copy, 0)
    assert (
        subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=copy, text=True).strip()
        == revision
    )
    assert subprocess.check_output(["git", "status", "--porcelain"], cwd=copy) == b""
    assert (copy / tracked.name).read_bytes() == original
    assert not (copy / "local-input").exists()
    assert tracked.read_text() == "uncommitted edit\n"


@pytest.mark.skipif(os.name != "posix", reason="POSIX umask")
def test_build_subprocess_uses_documented_umask(check_module, tmp_path):
    previous = os.umask(0o077)
    try:
        result = check_module._run(
            [sys.executable, "-c", "import os; print(oct(os.umask(0)))"], cwd=tmp_path
        )
        assert result.returncode == 0
        assert result.stdout.strip() == "0o22"
    finally:
        assert os.umask(previous) == 0o077


@pytest.mark.parametrize("keep_checkouts", [True, False])
def test_build_profile_comes_from_archived_source(
    tmp_path, check_module, monkeypatch, build_source, keep_checkouts
):
    lockfile = build_source / "requirements-tools-hashed.txt"
    archived_lock = lockfile.read_bytes()
    source_sha = subprocess.check_output(
        ["git", "rev-parse", "HEAD"], cwd=build_source, text=True
    ).strip()
    lockfile.write_text("build==9.9.9\n", encoding="utf-8")

    workdir = tmp_path / "repro"
    used_locks = []

    def fake_build_venv(workdir, lockfile):
        used_locks.append(lockfile.read_bytes())
        return Path("python")

    wheel = tmp_path / "build.whl"
    sdist = tmp_path / "build.tar.gz"
    identity = json.dumps({"source_commit": source_sha, "source_commit_verified": True}).encode()
    _make_wheel(wheel, {"textforensics/_build_info.json": identity})
    _make_sdist(sdist, {"build/src/textforensics/_sdist_provenance.json": identity})
    build_directories = []

    def fake_build_once(build_python, source_dir, outdir, epoch):
        build_directories.append(source_dir.name)
        assert (source_dir / lockfile.name).read_bytes() == archived_lock
        if source_dir.name == "copy-b":
            assert (workdir / "copy-a").is_dir() is keep_checkouts
        return {"wheel": wheel, "sdist": sdist}

    monkeypatch.setattr(check_module, "_make_build_venv", fake_build_venv)
    monkeypatch.setattr(check_module, "_build_once", fake_build_once)

    report = check_module.check_reproducibility(
        build_source, 1704067200, workdir, keep_checkouts=keep_checkouts
    )

    assert build_directories == ["copy-a", "copy-b"]
    assert (workdir / "copy-a").is_dir() is keep_checkouts
    assert (workdir / "copy-b").is_dir() is keep_checkouts
    assert used_locks == [archived_lock]
    assert report["source_sha"] == source_sha
    assert report["tools_lockfile_sha256"] == hashlib.sha256(archived_lock).hexdigest()
    assert report["build_profile"] == {"build": "1.2.3", "setuptools": "80.0.0", "wheel": "0.45.0"}


@pytest.mark.parametrize("bad_artifact", ["wheel", "sdist"])
@pytest.mark.parametrize(
    "bad_identity",
    [
        None,
        b"[]",
        b"{}",
        b'{"source_commit":"abc","source_commit_verified":"true"}',
        b'{"source_commit":"other","source_commit_verified":true}',
    ],
)
def test_identical_artifacts_require_embedded_revision(
    check_module, tmp_path, bad_artifact, bad_identity
):
    good = b'{"source_commit":"abc","source_commit_verified":true}'

    def members(kind, member):
        data = bad_identity if kind == bad_artifact else good
        return {member: data} if data is not None else {}

    wheel = tmp_path / "build.whl"
    sdist = tmp_path / "build.tar.gz"
    _make_wheel(wheel, members("wheel", "textforensics/_build_info.json"))
    _make_sdist(sdist, members("sdist", "build/src/textforensics/_sdist_provenance.json"))
    with pytest.raises(
        RuntimeError, match="embedded build revision|verify the selected source commit"
    ):
        check_module._verify_build_revision(wheel, sdist, "abc")


def test_container_context_uses_committed_root_files_and_verified_wheel(
    check_module, build_source, tmp_path
):
    lock = build_source / "requirements-tools-hashed.txt"
    committed = lock.read_bytes()
    lock.write_text("local edits")
    (build_source / "local-note.txt").touch()
    wheel = tmp_path / "textforensics-0.2.0-py3-none-any.whl"
    wheel.write_bytes(b"selected wheel")
    dest = tmp_path / "candidate"
    check_module._stage_container_context(build_source, "HEAD", wheel, dest)
    assert sorted(p.name for p in dest.iterdir()) == ["package-wheel", lock.name]
    assert (dest / lock.name).read_bytes() == committed
    assert (dest / "package-wheel" / wheel.name).read_bytes() == wheel.read_bytes()
    with pytest.raises(FileExistsError):
        check_module._stage_container_context(build_source, "HEAD", wheel, dest)
    assert lock.read_text() == "local edits"


@pytest.mark.parametrize("keep", [True, False])
@pytest.mark.parametrize("stage_context", [True, False])
def test_cli_preserves_work_directory_only_when_requested(
    tmp_path, check_module, monkeypatch, keep, stage_context
):
    workdirs = []
    contexts = []

    def fake_check(source, epoch, workdir, *, keep_checkouts):
        assert keep_checkouts is (keep or stage_context)
        workdirs.append(workdir)
        (workdir / "build-note.txt").write_text("build note", encoding="utf-8")
        wheel_dir = workdir / "dist-a"
        wheel_dir.mkdir()
        (wheel_dir / "test.whl").touch()
        return {
            "identical": True,
            "source_sha": "selected-revision",
            "wheel_a_sha256": "wheel",
            "sdist_a_sha256": "sdist",
        }

    def fake_context(source, revision, wheel, dest):
        assert source == workdirs[0] / "copy-a"
        assert revision == "selected-revision"
        assert wheel == workdirs[0] / "dist-a" / "test.whl"
        contexts.append(dest)

    monkeypatch.setattr(check_module, "check_reproducibility", fake_check)
    monkeypatch.setattr(check_module, "_stage_container_context", fake_context)
    outdir = tmp_path / "output"
    context = tmp_path / "container"
    args = ["--outdir", str(outdir)]
    if keep:
        args.append("--keep")
    if stage_context:
        args.extend(("--container-context", str(context)))

    assert check_module.main(args) == 0
    [workdir] = workdirs
    assert contexts == ([context] if stage_context else [])
    assert workdir.exists() is keep
    if keep:
        assert workdir.parent == outdir
        assert (workdir / "build-note.txt").read_text(encoding="utf-8") == "build note"
    assert (outdir / "report.json").is_file()


class TestReproducibilityWorkflowIsFatal:
    def test_workflow_invokes_the_executable_check(self):
        text = WORKFLOW.read_text(encoding="utf-8")
        assert "scripts/check_reproducibility.py" in text, (
            "the build-reproducibility job must run the executable "
            "reproducibility check, not an inline hash echo"
        )

    def test_workflow_has_no_soft_fail_compare(self):
        # Scoped to the build-reproducibility job: the CLI/detector
        # determinism jobs legitimately use `diff ... || true` to print
        # a diagnostic diff while recording failure separately in FAIL.
        # The build comparison itself must have no soft-fail path.
        data = yaml.safe_load(WORKFLOW.read_text(encoding="utf-8"))
        job = data["jobs"]["build-reproducibility"]
        job_text = "\n".join(str(step) for step in job["steps"])
        lowered = job_text.lower()
        assert "known limitation" not in lowered
        assert "note: wheel builds differ" not in lowered
        assert "|| true" not in job_text

    def test_build_reproducibility_job_is_gating(self):
        data = yaml.safe_load(WORKFLOW.read_text(encoding="utf-8"))
        job = data["jobs"]["build-reproducibility"]
        assert job.get("continue-on-error") is not True
        steps = job["steps"]
        assert any("check_reproducibility.py" in str(step.get("run", "")) for step in steps), (
            "no step runs scripts/check_reproducibility.py"
        )
        assert not any(step.get("continue-on-error") is True for step in steps), (
            "a compare step with continue-on-error cannot gate"
        )

    def test_summary_job_fails_when_build_reproducibility_fails(self):
        data = yaml.safe_load(WORKFLOW.read_text(encoding="utf-8"))
        summary = data["jobs"]["reproducibility-summary"]
        assert "build-reproducibility" in summary["needs"]
        run_text = "\n".join(str(step.get("run", "")) for step in summary["steps"])
        assert "build-reproducibility" in run_text
        assert "exit 1" in run_text
