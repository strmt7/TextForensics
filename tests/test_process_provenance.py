"""Verify portable process reports against independently encoded revision exports."""

from __future__ import annotations

import hashlib
import json
import sys

import pytest

from textforensics.cli import EXIT_ERROR, EXIT_OK, main
from textforensics.process_provenance import build_process_provenance
from textforensics.schema import validate

GIT = {
    "schema": "textforensics.git-file-history/v1",
    "path": "notes/Café.txt",
    "revision": "a" * 40,
    "object_format": "sha1",
    "history_scope": "first-parent-path",
    "entries": [],
    "limit": 50,
    "shallow": False,
    "truncated": False,
}
DOCX = {
    "schema": "textforensics.docx-revisions/v1",
    "document_sha256": "b" * 64,
    "main_part": "word/document.xml",
    "main_part_sha256": "c" * 64,
    "revisions": [
        {"element": "ins", "revision_id": "2", "date": None, "author_recorded": True},
    ],
}


@pytest.fixture
def saved_exports(tmp_path):
    git = tmp_path / "git.json"
    git.write_text(json.dumps(GIT, indent=2, ensure_ascii=False), encoding="utf-8")
    docx = tmp_path / "docx.json"
    docx.write_text(json.dumps(DOCX, indent=2), encoding="utf-8")
    return git, docx


def _digest(payload):
    data = json.dumps(payload, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
    return hashlib.sha256(data.encode("utf-8")).hexdigest()


def test_process_report_combines_distinct_exports_by_digest(saved_exports, tmp_path):
    git, docx = saved_exports
    copied = tmp_path / "export.json"
    copied.write_text(json.dumps(GIT, sort_keys=True), encoding="utf-8")
    original = build_process_provenance([git, docx, copied])
    assert original == build_process_provenance([docx, git])
    assert original["schema"] == "textforensics.process-provenance/v1"
    assert original["sources"] == [
        {"payload_sha256": _digest(payload), "payload": payload}
        for payload in sorted((GIT, DOCX), key=_digest)
    ]
    assert validate(original, "process-provenance") == []
    encoded = json.dumps(original)
    assert git.name not in encoded and docx.name not in encoded and copied.name not in encoded


def test_process_report_schema_rejects_bad_digests_and_nested_objects(saved_exports):
    report = build_process_provenance(saved_exports)
    source = report["sources"][0]
    source["payload_sha256"] = "0" * 64
    errors = validate(report, "process-provenance")
    assert errors == ["sources.0.payload_sha256: digest differs from the source report."]
    payload = source["payload"]
    payload["raw_text"] = "Synthetic extra field"
    source["payload_sha256"] = _digest(payload)
    errors = validate(report, "process-provenance")
    assert any("sources.0.payload" in error and "raw_text" in error for error in errors)


@pytest.mark.parametrize("operation", ["duplicate", "reverse"])
def test_process_report_schema_checks_uniqueness_and_order(saved_exports, operation):
    report = build_process_provenance(saved_exports)
    sources = report["sources"]
    if operation == "duplicate":
        sources.insert(0, sources[0])
    else:
        sources.reverse()
    assert any(
        "unique digests in ascending order" in error
        for error in validate(report, "process-provenance")
    )


@pytest.mark.parametrize(
    ("payload", "message"),
    [
        ("null", "Expected a supported"),
        ('{"schema": []}', "Expected a supported"),
        ('{"schema": "textforensics.future/v1"}', "Expected a supported"),
        ('{"schema": "textforensics.docx-revisions/v1"}', "required property"),
        ('{"field": NaN}', "non-finite JSON"),
    ],
)
def test_process_report_names_an_invalid_source(tmp_path, payload, message):
    path = tmp_path / "bad export.json"
    path.write_text(payload, encoding="utf-8")
    with pytest.raises(ValueError, match=message) as error:
        build_process_provenance([path])
    assert path.name in str(error.value)


def test_process_report_uses_existing_schema_validator_in_cli(
    saved_exports, tmp_path, monkeypatch, capsys
):
    git, docx = saved_exports
    process = tmp_path / "process.json"
    monkeypatch.setattr(sys, "argv", ["textforensics", "provenance", "report", str(git), str(docx)])
    assert main() == EXIT_OK
    captured = capsys.readouterr()
    assert captured.err == ""
    process.write_text(captured.out, encoding="utf-8")
    monkeypatch.setattr(
        sys,
        "argv",
        ["textforensics", "schema", "validate", "--type", "process-provenance", str(process)],
    )
    assert main() == EXIT_OK
    capsys.readouterr()
    git.write_text("invalid", encoding="utf-8")
    monkeypatch.setattr(sys, "argv", ["textforensics", "provenance", "report", str(git), str(docx)])
    assert main() == EXIT_ERROR
    captured = capsys.readouterr()
    assert not captured.out and git.name in captured.err


def test_process_report_requires_at_least_one_export():
    with pytest.raises(ValueError, match="at least one"):
        build_process_provenance([])
