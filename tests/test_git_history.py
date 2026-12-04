"""Read and validate local Git path evidence with synthetic histories."""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from textforensics.cli import main
from textforensics.git_history import GitFileHistoryError, read_git_file_history
from textforensics.schema import list_schemas, validate

pytestmark = pytest.mark.skipif(shutil.which("git") is None, reason="Git is unavailable")


def _git(repository: Path, *args: str, days: int = 0) -> str:
    env = {
        **os.environ,
        "GIT_AUTHOR_NAME": "Draft history fixture",
        "GIT_AUTHOR_EMAIL": "fixture@example.com",
        "GIT_COMMITTER_NAME": "Draft history fixture",
        "GIT_COMMITTER_EMAIL": "fixture@example.com",
        "GIT_AUTHOR_DATE": f"2026-11-{7 + days:02}T08:30:00+05:00",
        "GIT_COMMITTER_DATE": f"2026-11-{7 + days:02}T05:30:00Z",
    }
    result = subprocess.run(
        ["git", "-C", repository, *args], env=env, check=True, capture_output=True, timeout=15
    )
    return result.stdout.decode("utf-8").strip()


def _init(repository: Path, *options: str) -> None:
    repository.mkdir()
    _git(repository, "init", "-q", "-b", "main", *options)
    _git(repository, "config", "core.autocrlf", "false")
    _git(repository, "config", "commit.gpgsign", "false")


def _commit(repository: Path, path: str, contents: bytes, *, days: int = 0) -> str:
    target = repository / path
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(contents)
    _git(repository, "--literal-pathspecs", "add", "--", path)
    _git(repository, "commit", "-qm", "Synthetic document change", days=days)
    return _git(repository, "rev-parse", "HEAD")


@pytest.fixture
def revisions(tmp_path):
    repository = tmp_path / "draft repository"
    _init(repository, "--object-format=sha1")
    path = "Draft folder/Café [notes].txt"
    first_bytes = "First document paragraph.\r\n".encode("utf-8-sig")
    first = _commit(repository, path, first_bytes)
    other = _commit(repository, "unrelated.txt", b"Another document.\n", days=1)
    _git(repository, "tag", "draft-preview", other)
    edited_bytes = b"A revised document paragraph.\n" + b"An additional line.\n" * 80_000
    edited = _commit(repository, path, edited_bytes, days=2)
    _git(repository, "--literal-pathspecs", "rm", "--", path)
    _git(repository, "commit", "-qm", "Remove the draft from this path", days=3)
    removed = _git(repository, "rev-parse", "HEAD")
    (repository / path).parent.mkdir(parents=True, exist_ok=True)
    (repository / path).write_text("A change outside the recorded history.")
    return repository, path, (first, other, edited, removed), (first_bytes, edited_bytes)


def test_git_history_uses_exact_blob_bytes_and_preserves_deletion(revisions):
    repository, path, (first, other, edited, removed), (first_bytes, edited_bytes) = revisions
    before = _git(repository, "status", "--porcelain")
    report = read_git_file_history(repository / "Draft folder", repository / path)
    assert report.path == path and report.revision == removed and report.object_format == "sha1"
    assert not report.truncated and not report.shallow
    assert [row.commit_id for row in report.entries] == [removed, edited, first]
    assert [row.first_parent_id for row in report.entries] == [edited, other, None]
    assert [row.kind for row in report.entries] == ["absent", "file", "file"]
    assert report.entries[0].blob_id is None and report.entries[0].content_sha256 is None
    for row, content in zip(report.entries[1:], (edited_bytes, first_bytes), strict=True):
        assert row.size_bytes == len(content)
        assert row.content_sha256 == hashlib.sha256(content).hexdigest()
    assert report.entries[-1].authored_at == "2026-11-07T08:30:00+05:00"
    assert report.entries[-1].committed_at == "2026-11-07T05:30:00Z"
    assert _git(repository, "status", "--porcelain") == before
    assert read_git_file_history(repository, path, limit=2).truncated
    assert not read_git_file_history(repository, path, limit=3).truncated
    earlier = read_git_file_history(repository, path, revision="draft-preview")
    assert earlier.revision == other
    assert [entry.commit_id for entry in earlier.entries] == [first]
    directory_history = read_git_file_history(repository, "Draft folder", revision=edited)
    assert directory_history.entries[0].kind == "non_regular"
    assert directory_history.entries[0].content_sha256 is None


def test_git_history_cli_uses_named_schema(revisions, monkeypatch, capsys):
    repository, path, (_, _, _, removed), _ = revisions
    args = ["textforensics", "provenance", "git-history", path, "--repository", str(repository)]
    monkeypatch.setattr(sys, "argv", [*args, "--limit", "1"])
    assert main() == 0
    data = capsys.readouterr().out
    payload = json.loads(data)
    assert payload["revision"] == removed and payload["truncated"] and payload["limit"] == 1
    assert "git-file-history" in list_schemas()
    pytest.importorskip("jsonschema")
    assert validate(payload, "git-file-history") == []
    payload["entries"][0]["content_sha256"] = "a" * 64
    assert validate(payload, "git-file-history")
    monkeypatch.setattr(sys, "argv", [*args, "--limit", "0"])
    assert main() != 0
    assert "limit" in capsys.readouterr().err


def test_git_history_reports_missing_paths_and_invalid_requests(revisions, tmp_path):
    repository, path, _, _ = revisions
    assert read_git_file_history(repository, "never-tracked.txt").entries == ()
    with pytest.raises(GitFileHistoryError, match="path"):
        read_git_file_history(repository, tmp_path / "outside.txt")
    with pytest.raises(GitFileHistoryError, match="path"):
        read_git_file_history(repository, "../outside.txt")
    with pytest.raises(GitFileHistoryError, match="limit"):
        read_git_file_history(repository, path, limit=True)
    with pytest.raises(GitFileHistoryError, match="rev-parse"):
        read_git_file_history(repository, path, revision="invalid-branch")
    with pytest.raises(GitFileHistoryError, match="rev-parse"):
        read_git_file_history(tmp_path, path)


def test_git_history_carries_the_shallow_repository_state(revisions, tmp_path):
    repository, path, _, _ = revisions
    _git(tmp_path, "clone", "-q", "--depth", "1", repository.as_uri(), "shallow")
    report = read_git_file_history(tmp_path / "shallow", path)
    assert report.shallow and not report.truncated


def test_git_history_records_sha256_git_object_identifiers(tmp_path):
    repository = tmp_path / "sha256 repository"
    try:
        _init(repository, "--object-format=sha256")
    except subprocess.CalledProcessError:
        pytest.skip("This Git version lacks SHA-256 repositories")
    revision = _commit(repository, "draft.txt", b"A versioned local draft.\n")
    result = read_git_file_history(repository, "draft.txt")
    [entry] = result.entries
    assert result.object_format == "sha256" and result.revision == revision
    assert len(entry.blob_id) == 64
    pytest.importorskip("jsonschema")
    assert validate(result.to_dict(), "git-file-history") == []


def test_git_history_preserves_path_scope_across_a_rename(tmp_path):
    repository = tmp_path / "drafts"
    _init(repository)
    payload = b"A draft kept through a file rename.\n"
    first = _commit(repository, "old.txt", payload)
    _git(repository, "mv", "old.txt", "new.txt")
    _git(repository, "commit", "-qm", "Move the draft", days=1)
    renamed = _git(repository, "rev-parse", "HEAD")
    old = read_git_file_history(repository, "old.txt")
    new = read_git_file_history(repository, "new.txt")
    assert [(entry.commit_id, entry.kind) for entry in old.entries] == [
        (renamed, "absent"),
        (first, "file"),
    ]
    assert [(entry.commit_id, entry.kind) for entry in new.entries] == [(renamed, "file")]
    assert old.entries[-1].content_sha256 == new.entries[0].content_sha256
