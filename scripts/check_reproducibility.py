#!/usr/bin/env python3
"""Executable reproducibility check (ENG-03, W6).

Builds the TextForensics wheel + sdist TWICE from two independent
clean checkouts of one source commit, using that commit's tools lockfile, with
``SOURCE_DATE_EPOCH=1704067200`` and ``PYTHONHASHSEED=0``, using the
exact audited build profile (the pinned build/setuptools/wheel from
``requirements-tools-hashed.txt``, installed into a throwaway venv),
with build outputs outside both source trees. Then compares the
artifacts byte-for-byte, FATALLY: any difference exits non-zero and
the member-level diff is printed (which archive member differs and
how — never a blanket "timestamps" diagnosis).

This is the executable property behind the ``deterministic_builds``
claim in docs/CLAIMS.yaml: the claims gate runs
``python scripts/check_reproducibility.py`` and the reproducibility
workflow's build-reproducibility job runs it as its gating step.

Usage:
    python scripts/check_reproducibility.py [--source PATH]
        [--outdir PATH] [--container-context PATH] [--keep] [--sde SECONDS]

Exit codes: 0 = both builds byte-identical; 1 = any difference, or
the builds could not be performed.
"""

from __future__ import annotations

import argparse
import hashlib
import io
import json
import os
import shutil
import subprocess
import sys
import tarfile
import tempfile
import zipfile
from contextlib import nullcontext
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
TOOLS_LOCKFILE = "requirements-tools-hashed.txt"
DEFAULT_SDE = 1704067200
BUILD_UMASK = 0o022


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(65536), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _run(
    cmd: list[str], cwd: Path, env: dict[str, str] | None = None
) -> subprocess.CompletedProcess[str]:
    merged = dict(os.environ)
    merged["PYTHONDONTWRITEBYTECODE"] = "1"
    if env:
        merged.update(env)
    return subprocess.run(
        cmd,
        cwd=str(cwd),
        env=merged,
        capture_output=True,
        text=True,
        umask=BUILD_UMASK if os.name == "posix" else -1,
    )


def _tools_lockfile_pins(path: Path) -> dict[str, str]:
    """The pinned build profile, read from the tools lockfile."""
    import re

    pins: dict[str, str] = {}
    for match in re.finditer(
        r"^([A-Za-z0-9_.\-]+)==([^\s\\]+)",
        path.read_text(encoding="utf-8"),
        re.M,
    ):
        pins[match.group(1).lower().replace("_", "-")] = match.group(2)
    return pins


def _git_toplevel(source: Path) -> Path:
    result = subprocess.run(
        ["git", "-C", str(source), "rev-parse", "--show-toplevel"],
        capture_output=True,
        text=True,
        check=False,
    )
    if result.returncode != 0:
        raise RuntimeError(f"{source} is not inside a git checkout: {result.stderr.strip()}")
    return Path(result.stdout.strip())


def _export_clean_copy(source_root: Path, revision: str, dest: Path) -> None:
    """Fetch only the selected Git revision into an independent, clean checkout."""
    dest.mkdir(parents=True)
    for args in (
        ["init", "--quiet", "--initial-branch=main"],
        ["config", "core.autocrlf", "false"],
        ["fetch", "--quiet", "--no-tags", "--depth=1", str(source_root), revision],
        ["checkout", "--quiet", "-B", "main", "FETCH_HEAD"],
    ):
        result = _run(["git", *args], cwd=dest)
        if result.returncode:
            raise RuntimeError(f"git {args[0]} for {revision} failed: {result.stderr.strip()}")


def _normalize_mtimes(root: Path, epoch: int) -> None:
    """Set every file mtime under root to the source-date epoch.

    Wheel entries are already clamped by the wheel package when
    SOURCE_DATE_EPOCH is set, but sdist tar entries carry file mtimes,
    so both clean copies must start from identical mtimes for the
    byte comparison to be meaningful.
    """
    for dirpath, dirnames, filenames in os.walk(root):
        if Path(dirpath) == root and ".git" in dirnames:
            dirnames.remove(".git")
        for name in filenames:
            os.utime(Path(dirpath) / name, (epoch, epoch), follow_symlinks=False)
        for name in dirnames:
            os.utime(Path(dirpath) / name, (epoch, epoch), follow_symlinks=False)


def _make_build_venv(workdir: Path, lockfile: Path) -> Path:
    """Create a venv with the pinned build tools (ENG-10 profile)."""
    venv = workdir / "build-venv"
    result = _run([sys.executable, "-m", "venv", str(venv)], cwd=workdir)
    if result.returncode != 0:
        raise RuntimeError(f"could not create build venv: {result.stderr[-1000:]}")
    python = venv / "bin" / "python"
    if not python.exists():  # Windows layout
        python = venv / "Scripts" / "python.exe"
    result = _run(
        [
            str(python),
            "-m",
            "pip",
            "install",
            "--quiet",
            "--require-hashes",
            "-r",
            str(lockfile),
        ],
        cwd=workdir,
    )
    if result.returncode != 0:
        raise RuntimeError(
            "could not install pinned build tools from "
            f"requirements-tools-hashed.txt: {result.stderr[-1500:]}"
        )
    return python


def _build_once(build_python: Path, source_dir: Path, outdir: Path, epoch: int) -> dict[str, Path]:
    """Build wheel + sdist from source_dir into outdir; return artifacts."""
    outdir.mkdir(parents=True, exist_ok=True)
    env = {"SOURCE_DATE_EPOCH": str(epoch), "PYTHONHASHSEED": "0"}
    result = _run(
        [str(build_python), "-m", "build", "--no-isolation", "--outdir", str(outdir)],
        cwd=source_dir,
        env=env,
    )
    if result.returncode != 0:
        raise RuntimeError(
            f"build failed in {source_dir}:\n{result.stdout[-1500:]}\n{result.stderr[-1500:]}"
        )
    wheels = sorted(outdir.glob("*.whl"))
    sdists = sorted(outdir.glob("*.tar.gz"))
    if len(wheels) != 1 or len(sdists) != 1:
        raise RuntimeError(
            f"expected exactly one wheel and one sdist in {outdir}: {wheels} {sdists}"
        )
    return {"wheel": wheels[0], "sdist": sdists[0]}


def _wheel_members(path: Path) -> dict[str, tuple[int, int, tuple[int, ...]]]:
    """Map member name -> (compressed size, CRC32, ZIP date_time)."""
    members: dict[str, tuple[int, int, tuple[int, ...]]] = {}
    with zipfile.ZipFile(path) as archive:
        for info in archive.infolist():
            members[info.filename] = (
                info.compress_size,
                info.CRC,
                info.date_time,
            )
    return members


def compare_wheels(first: Path, second: Path) -> list[str]:
    """Explain member-level differences between two wheels.

    Returns [] when the members are identical (same names, same
    compressed bytes, same CRCs, same recorded timestamps). The
    comparison is on content, not on a guess about timestamps: a
    differing member is reported by name with its CRCs.
    """
    diffs: list[str] = []
    a = _wheel_members(first)
    b = _wheel_members(second)
    for name in sorted(set(a) | set(b)):
        if name not in a:
            diffs.append(f"member {name!r} present only in {second.name}")
        elif name not in b:
            diffs.append(f"member {name!r} present only in {first.name}")
        elif a[name] != b[name]:
            diffs.append(
                f"member {name!r} differs: "
                f"{first.name} (size={a[name][0]}, crc={a[name][1]:08x}, date={a[name][2]}) vs "
                f"{second.name} (size={b[name][0]}, crc={b[name][1]:08x}, date={b[name][2]})"
            )
    return diffs


def _sdist_members(path: Path) -> dict[str, tuple[str, int, str, int]]:
    """Map member name -> (type, size, sha256 of content, mtime).

    Every member is compared, including directories: a directory
    mtime difference changes the tar bytes just as a file mtime does,
    and a file-only comparison would hide it.
    """
    members: dict[str, tuple[str, int, str, int]] = {}
    with tarfile.open(path, "r:gz") as archive:
        for member in archive.getmembers():
            if member.isfile():
                data = archive.extractfile(member).read()
                members[member.name] = (
                    "file",
                    member.size,
                    hashlib.sha256(data).hexdigest(),
                    member.mtime,
                )
            else:
                members[member.name] = (member.type, member.size, "", member.mtime)
    return members


def compare_sdists(first: Path, second: Path) -> list[str]:
    """Explain member-level differences between two sdists (see compare_wheels)."""
    diffs: list[str] = []
    a = _sdist_members(first)
    b = _sdist_members(second)
    for name in sorted(set(a) | set(b)):
        if name not in a:
            diffs.append(f"member {name!r} present only in {second.name}")
        elif name not in b:
            diffs.append(f"member {name!r} present only in {first.name}")
        elif a[name] != b[name]:
            kind = a[name][0]
            if kind == "file":
                diffs.append(
                    f"member {name!r} differs: "
                    f"{first.name} (size={a[name][1]}, sha256={a[name][2][:12]}..., mtime={a[name][3]}) vs "
                    f"{second.name} (size={b[name][1]}, sha256={b[name][2][:12]}..., mtime={b[name][3]})"
                )
            else:
                diffs.append(
                    f"member {name!r} ({kind}) differs: "
                    f"{first.name} (mtime={a[name][3]}) vs "
                    f"{second.name} (mtime={b[name][3]})"
                )
    return diffs


def _verify_build_revision(wheel: Path, sdist: Path, revision: str) -> None:
    """Check the build hook's source identity in both matching distributions."""
    root = sdist.name.removesuffix(".tar.gz")
    try:
        with zipfile.ZipFile(wheel) as wheel_archive:
            wheel_info = json.loads(wheel_archive.read("textforensics/_build_info.json"))
        with tarfile.open(sdist, "r:gz") as sdist_archive:
            member = sdist_archive.extractfile(f"{root}/src/textforensics/_sdist_provenance.json")
            if member is None:
                raise ValueError("the sdist provenance member is not a file")
            with member:
                sdist_info = json.load(member)
    except (KeyError, ValueError, tarfile.TarError, zipfile.BadZipFile) as exc:
        raise RuntimeError(f"could not read embedded build revision: {exc}") from exc
    for path, info in ((wheel, wheel_info), (sdist, sdist_info)):
        if not (
            isinstance(info, dict)
            and info.get("source_commit") == revision
            and info.get("source_commit_verified") is True
        ):
            raise RuntimeError(f"{path.name} does not verify the selected source commit {revision}")


def _stage_container_context(source: Path, revision: str, wheel: Path, dest: Path) -> None:
    """Stage the committed root build files and the reproduced wheel for Docker."""
    # Docker uses root-level package metadata and the dependency lock. Omit
    # source directories so this context can install only the selected wheel.
    result = subprocess.run(
        ["git", "-C", str(source), "archive", revision, "--", ":(top,glob)*"],
        capture_output=True,
    )
    if result.returncode:
        raise RuntimeError(
            f"git archive for container failed: {result.stderr.decode(errors='replace')}"
        )
    dest.mkdir(parents=True)
    with tarfile.open(fileobj=io.BytesIO(result.stdout), mode="r:") as archive:
        archive.extractall(dest, filter="data")
    package_dir = dest / "package-wheel"
    package_dir.mkdir()
    shutil.copyfile(wheel, package_dir / wheel.name)


def check_reproducibility(
    source: Path,
    epoch: int,
    workdir: Path,
    *,
    keep_checkouts: bool = True,
) -> dict[str, object]:
    """Compare two independent builds of the same committed source.

    Args:
        source: Path inside the repository whose HEAD identifies the inputs.
        epoch: Timestamp applied to both sets of build inputs.
        workdir: Directory for the build environment and output files.
        keep_checkouts: Retain both source trees for inspection. When false,
            discard each source tree after its build finishes.

    Returns:
        The source commit, tools lockfile digest, artifact hashes, and
        any member-level differences.

    Raises:
        OSError: An input file could not be read or a build file written.
        RuntimeError: Git, a build tool, or artifact verification failed.
    """
    source_root = _git_toplevel(source)
    revision = _run(["git", "rev-parse", "--verify", "HEAD^{commit}"], cwd=source_root)
    if revision.returncode:
        raise RuntimeError(f"could not resolve HEAD in {source_root}: {revision.stderr.strip()}")
    source_sha = revision.stdout.strip()
    workdir.mkdir(parents=True, exist_ok=True)
    with (
        nullcontext(workdir) if keep_checkouts else tempfile.TemporaryDirectory(dir=workdir)
    ) as checkout_parent:
        copy_a = Path(checkout_parent) / "copy-a"
        _export_clean_copy(source_root, source_sha, copy_a)
        lockfile = copy_a / TOOLS_LOCKFILE
        pins = _tools_lockfile_pins(lockfile)
        profile_tools = ("build", "setuptools", "wheel")
        missing_pins = [name for name in profile_tools if name not in pins]
        if missing_pins:
            raise RuntimeError(
                f"{TOOLS_LOCKFILE} at {source_sha} lacks pins for {', '.join(missing_pins)}"
            )
        lockfile_sha256 = _sha256_file(lockfile)
        _normalize_mtimes(copy_a, epoch)
        build_python = _make_build_venv(workdir, lockfile)
        artifacts_a = _build_once(build_python, copy_a, workdir / "dist-a", epoch)

    with (
        nullcontext(workdir) if keep_checkouts else tempfile.TemporaryDirectory(dir=workdir)
    ) as checkout_parent:
        copy_b = Path(checkout_parent) / "copy-b"
        _export_clean_copy(source_root, source_sha, copy_b)
        _normalize_mtimes(copy_b, epoch)
        artifacts_b = _build_once(build_python, copy_b, workdir / "dist-b", epoch)
    diffs: list[str] = []
    artifact_hashes: dict[str, str] = {}
    for kind in ("wheel", "sdist"):
        hash_a = _sha256_file(artifacts_a[kind])
        hash_b = _sha256_file(artifacts_b[kind])
        artifact_hashes[f"{kind}_a_sha256"] = hash_a
        artifact_hashes[f"{kind}_b_sha256"] = hash_b
        if hash_a != hash_b:
            diffs.append(f"{kind} differs: {artifacts_a[kind].name} sha256={hash_a} vs {hash_b}")
            if kind == "wheel":
                diffs.extend(compare_wheels(artifacts_a[kind], artifacts_b[kind]))
            else:
                diffs.extend(compare_sdists(artifacts_a[kind], artifacts_b[kind]))
    if not diffs:
        _verify_build_revision(artifacts_a["wheel"], artifacts_a["sdist"], source_sha)
    report: dict[str, object] = {
        "source_root": str(source_root),
        "source_sha": source_sha,
        "source_date_epoch": epoch,
        "build_umask": f"{BUILD_UMASK:04o}" if os.name == "posix" else None,
        "build_profile": {name: pins[name] for name in profile_tools},
        "tools_lockfile_sha256": lockfile_sha256,
        **artifact_hashes,
        "identical": not diffs,
        "diffs": diffs,
    }
    return report


def main(argv: list[str] | None = None) -> int:
    """Run the reproducibility command and report its result.

    Args:
        argv: Command arguments, or None to read the process arguments.

    Returns:
        Zero when both builds match and one for a build or comparison failure.
    """
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--source",
        type=Path,
        default=REPO_ROOT,
        help="source checkout to reproduce from (default: this repo)",
    )
    parser.add_argument(
        "--sde",
        type=int,
        default=DEFAULT_SDE,
        help=f"SOURCE_DATE_EPOCH for both builds (default {DEFAULT_SDE})",
    )
    parser.add_argument(
        "--outdir",
        type=Path,
        default=None,
        help="copy the four built artifacts and report.json here",
    )
    parser.add_argument(
        "--container-context",
        type=Path,
        help="stage the verified wheel and committed Docker build inputs in a new directory",
    )
    parser.add_argument(
        "--keep",
        action="store_true",
        help="keep the working directory (under --outdir or a temp dir) for inspection",
    )
    args = parser.parse_args(argv)

    try:
        if args.outdir is not None:
            args.outdir.mkdir(parents=True, exist_ok=True)
        if args.keep:
            kept_dir = tempfile.mkdtemp(prefix="textforensics-repro-", dir=args.outdir)
            print(f"Keeping work directory: {kept_dir}")
            temporary = nullcontext(kept_dir)
        else:
            temporary = tempfile.TemporaryDirectory(prefix="textforensics-repro-")
        with temporary as temp_dir:
            workdir = Path(temp_dir).resolve()
            report = check_reproducibility(
                args.source,
                args.sde,
                workdir,
                keep_checkouts=args.keep or args.container_context is not None,
            )
            if args.outdir is not None:
                # Both builds produce the same file names, so keep them apart.
                for label, name in (("build-a", "dist-a"), ("build-b", "dist-b")):
                    dest_dir = args.outdir / label
                    dest_dir.mkdir(parents=True, exist_ok=True)
                    for artifact in (workdir / name).glob("*"):
                        shutil.copy2(artifact, dest_dir / artifact.name)
                (args.outdir / "report.json").write_text(
                    json.dumps(report, indent=2, sort_keys=True) + "\n", encoding="utf-8"
                )
            if args.container_context is not None and report["identical"]:
                wheel = next((workdir / "dist-a").glob("*.whl"))
                _stage_container_context(
                    workdir / "copy-a", str(report["source_sha"]), wheel, args.container_context
                )
    except (OSError, RuntimeError) as exc:
        print(f"FAIL: {exc}", file=sys.stderr)
        return 1

    if report["identical"]:
        print(
            "PASS: two clean builds are byte-identical "
            f"(wheel sha256={report['wheel_a_sha256']}, "
            f"sdist sha256={report['sdist_a_sha256']})"
        )
        return 0

    print("FAIL: two clean builds differ", file=sys.stderr)
    for diff in report["diffs"]:  # type: ignore[union-attr]
        print(f"  - {diff}", file=sys.stderr)
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
