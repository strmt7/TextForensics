"""Read file revision evidence from a local Git repository."""

from __future__ import annotations

import hashlib
import os
import subprocess
from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path
from tempfile import TemporaryFile
from typing import Any, BinaryIO

GIT_FILE_HISTORY_SCHEMA = "textforensics.git-file-history/v1"


class GitFileHistoryError(ValueError):
    """The requested Git file history could not be collected."""


@dataclass(frozen=True, slots=True)
class GitFileRevision:
    """One observation of a repository path in Git's first-parent history."""

    commit_id: str
    first_parent_id: str | None
    authored_at: str
    committed_at: str
    kind: str
    blob_id: str | None
    size_bytes: int | None
    content_sha256: str | None

    def to_dict(self) -> dict[str, Any]:
        """Serialize the recorded revision and its optional file observation.

        Returns:
            Git object IDs, declared dates, path state, and the digest and
            size of regular file content, when present.
        """
        return {
            "commit_id": self.commit_id,
            "first_parent_id": self.first_parent_id,
            "authored_at": self.authored_at,
            "committed_at": self.committed_at,
            "kind": self.kind,
            "blob_id": self.blob_id,
            "size_bytes": self.size_bytes,
            "content_sha256": self.content_sha256,
        }


@dataclass(frozen=True, slots=True)
class GitFileHistory:
    """Commits affecting one path through a selected local Git revision."""

    path: str
    revision: str
    object_format: str
    entries: tuple[GitFileRevision, ...]
    limit: int
    truncated: bool
    shallow: bool

    def to_dict(self) -> dict[str, Any]:
        """Serialize the path history as a versioned evidence object.

        Returns:
            An independent mapping containing the resolved revision, path,
            first-parent entries and whether older entries were omitted.
        """
        return {
            "schema": GIT_FILE_HISTORY_SCHEMA,
            "path": self.path,
            "revision": self.revision,
            "object_format": self.object_format,
            "history_scope": "first-parent-path",
            "entries": [entry.to_dict() for entry in self.entries],
            "limit": self.limit,
            "truncated": self.truncated,
            "shallow": self.shallow,
        }


def _git(
    cwd: Path, *args: str, data: bytes | None = None, output: BinaryIO | int = subprocess.PIPE
) -> bytes:
    """Run one read-only query in the selected local checkout.

    Args:
        cwd: Directory in which Git should read the repository.
        *args: Git command and its arguments.
        data: Optional bytes supplied to the Git process.
        output: Destination for Git's standard output.

    Returns:
        Captured bytes, or an empty byte string when output is redirected.

    Raises:
        GitFileHistoryError: Git failed to run or complete the query.
    """
    environment = dict(os.environ)
    for key in ("GIT_DIR", "GIT_WORK_TREE", "GIT_COMMON_DIR", "GIT_INDEX_FILE"):
        environment.pop(key, None)
    environment["GIT_NO_LAZY_FETCH"] = "1"
    command = [
        "git",
        "-c",
        "protocol.allow=never",
        "--no-pager",
        "--literal-pathspecs",
        "--no-replace-objects",
        "-C",
        str(cwd),
        *args,
    ]
    try:
        result = subprocess.run(
            command,
            input=data,
            stdout=output,
            stderr=subprocess.PIPE,
            env=environment,
            timeout=30,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise GitFileHistoryError(
            f"Git {args[0]} could not read the local repository: {exc}"
        ) from exc
    if result.returncode:
        reason = result.stderr.decode("utf-8", errors="replace").strip()
        raise GitFileHistoryError(f"Git {args[0]} could not read the local repository: {reason}")
    return result.stdout or b""


def _blob_measurements(root: Path, identifiers: Iterable[str]) -> dict[str, tuple[int, str]]:
    """Measure the bytes of each distinct file blob in one Git query.

    Args:
        root: Repository root.
        identifiers: Git blob IDs in observation order.

    Returns:
        Byte count and SHA-256 digest by blob ID.

    Raises:
        GitFileHistoryError: The repository lacks a blob or its batch record.
    """
    unique = tuple(dict.fromkeys(identifiers))
    if not unique:
        return {}
    with TemporaryFile() as batch:
        _git(
            root,
            "cat-file",
            "--batch",
            data=("\n".join(unique) + "\n").encode("ascii"),
            output=batch,
        )
        batch.seek(0)
        measurements: dict[str, tuple[int, str]] = {}
        for blob_id in unique:
            header = batch.readline().split()
            if (
                len(header) != 3
                or header[:2] != [blob_id.encode("ascii"), b"blob"]
                or not header[2].isdigit()
            ):
                raise GitFileHistoryError(
                    f"Git blob {blob_id} is unavailable in the local repository."
                )
            size = int(header[2])
            digest = hashlib.sha256()
            remaining = size
            while remaining:
                chunk = batch.read(min(remaining, 1 << 20))
                if not chunk:
                    raise GitFileHistoryError(f"Git blob {blob_id} ended before its recorded size.")
                digest.update(chunk)
                remaining -= len(chunk)
            if batch.read(1) != b"\n":
                raise GitFileHistoryError(
                    f"Git blob {blob_id} is missing the batch record separator."
                )
            measurements[blob_id] = (size, digest.hexdigest())
    return measurements


def read_git_file_history(
    repository: str | Path, path: str | Path, *, revision: str = "HEAD", limit: int = 100
) -> GitFileHistory:
    """Collect local Git revisions and file-content digests along the first parent.

    Git commit dates remain as declared in the repository. The history
    follows the selected path and represents deletion and other Git entry
    types. Content digests describe the stored bytes of regular file blobs.

    Args:
        repository: Working directory of a local Git checkout.
        path: UTF-8 repository-relative file path, or absolute path within
            the Git checkout.
        revision: Commit, tag, or branch at which to start. Defaults to HEAD.
        limit: Maximum number of path changes to retain, newest first.

    Returns:
        File history for the resolved immutable revision, including whether
        older path changes were omitted. An unseen path gives no entries.

    Raises:
        GitFileHistoryError: The path, limit, or revision is invalid, Git
            cannot read the repository, or a required object is missing.
    """
    if type(limit) is not int or limit < 1:
        raise GitFileHistoryError("limit must be a positive integer.")
    root = Path(
        os.fsdecode(_git(Path(repository), "rev-parse", "--show-toplevel").removesuffix(b"\n"))
    )
    candidate = Path(path)
    if candidate.is_absolute():
        try:
            candidate = (candidate.parent.resolve() / candidate.name).relative_to(root)
        except ValueError as exc:
            raise GitFileHistoryError("path must identify a file in the Git repository.") from exc
    if not candidate.parts or ".." in candidate.parts:
        raise GitFileHistoryError("path must identify one repository-relative file.")
    git_path = candidate.as_posix()
    try:
        relative = git_path.encode("utf-8")
    except UnicodeEncodeError as exc:
        raise GitFileHistoryError("path must be representable as UTF-8.") from exc
    commit = (
        _git(root, "rev-parse", "--verify", "--end-of-options", f"{revision}^{{commit}}")
        .decode("ascii")
        .strip()
    )
    object_format = _git(root, "rev-parse", "--show-object-format").decode("ascii").strip()
    if object_format not in {"sha1", "sha256"}:
        raise GitFileHistoryError(f"Git object format {object_format!r} is unsupported.")
    shallow = _git(root, "rev-parse", "--is-shallow-repository").strip() == b"true"
    log = _git(
        root,
        "log",
        "--first-parent",
        "-z",
        "--format=%H%x00%P%x00%aI%x00%cI",
        f"--max-count={limit + 1}",
        commit,
        "--",
        git_path,
    )
    fields = iter(log.removesuffix(b"\0").decode("ascii").split("\0") if log else ())
    changes = list(zip(fields, fields, fields, fields, strict=True))
    states: list[tuple[str, str | None]] = []
    for commit_id, *_ in changes[:limit]:
        row = _git(root, "ls-tree", "-z", commit_id, "--", git_path)
        if not row:
            states.append(("absent", None))
            continue
        header, name = row.removesuffix(b"\0").split(b"\t", 1)
        if name != relative:
            raise GitFileHistoryError(
                f"Git did not identify one exact entry for path {git_path!r}."
            )
        mode, _, blob = header.split()
        if mode in {b"100644", b"100755"}:
            states.append(("file", blob.decode("ascii")))
        else:
            states.append(("non_regular", None))
    blobs = _blob_measurements(
        root, (identifier for _, identifier in states if identifier is not None)
    )
    entries = []
    for (commit_id, parents, authored, committed), (kind, blob_id) in zip(
        changes[:limit], states, strict=True
    ):
        size_bytes, content_sha256 = blobs[blob_id] if blob_id is not None else (None, None)
        entries.append(
            GitFileRevision(
                commit_id=commit_id,
                first_parent_id=next(iter(parents.split()), None),
                authored_at=authored,
                committed_at=committed,
                kind=kind,
                blob_id=blob_id,
                size_bytes=size_bytes,
                content_sha256=content_sha256,
            )
        )
    return GitFileHistory(
        path=git_path,
        revision=commit,
        object_format=object_format,
        entries=tuple(entries),
        limit=limit,
        truncated=len(changes) > limit,
        shallow=shallow,
    )
