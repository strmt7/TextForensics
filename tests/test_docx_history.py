"""Verify retained DOCX revision metadata against synthetic Office packages."""

from __future__ import annotations

import hashlib
import json
import sys
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile

import pytest

from textforensics.cli import EXIT_ERROR, main
from textforensics.docx_history import DocxRevisionError, read_docx_revisions
from textforensics.schema import validate

WORD = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
WORD_STRICT = "http://purl.oclc.org/ooxml/wordprocessingml/main"
OFFICE = "http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument"
OFFICE_STRICT = "http://purl.oclc.org/ooxml/officeDocument/relationships/officeDocument"
RELS = "http://schemas.openxmlformats.org/package/2006/relationships"
TYPES = "http://schemas.openxmlformats.org/package/2006/content-types"
MEDIA = "application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"


def _document(body: str = "", *, namespace: str = WORD) -> bytes:
    return (
        f'<w:document xmlns:w="{namespace}" xmlns:other="urn:fixture">'
        f"<w:body>{body}</w:body></w:document>"
    ).encode()


def _relationships(target: str, *, kind: str = OFFICE, mode: str = "Internal") -> str:
    return (
        f'<Relationships xmlns="{RELS}">'
        f'<Relationship Id="main" Type="{kind}" Target="{target}" TargetMode="{mode}"/>'
        "</Relationships>"
    )


def _types(declarations: str) -> str:
    return f'<Types xmlns="{TYPES}">{declarations}</Types>'


def _package(
    path: Path,
    document: bytes,
    *,
    member: str = "word/document.xml",
    relationships: str | None = None,
    content_types: str | None = None,
) -> None:
    with ZipFile(path, "w", compression=ZIP_DEFLATED) as archive:
        archive.writestr(
            "[Content_Types].xml",
            content_types
            if content_types is not None
            else _types(f'<Override PartName="/{member}" ContentType="{MEDIA}"/>'),
        )
        archive.writestr(
            "_rels/.rels",
            relationships if relationships is not None else _relationships(member),
        )
        archive.writestr(member, document)
        archive.writestr(
            "word/comments.xml",
            _document('<w:ins w:id="123">Comment part marker</w:ins>'),
        )


@pytest.mark.parametrize(
    ("namespace", "relationship_type"), [(WORD, OFFICE), (WORD_STRICT, OFFICE_STRICT)]
)
def test_docx_reports_metadata_without_text_or_author(tmp_path, namespace, relationship_type):
    path = tmp_path / "Draft evidence.docx"
    document = _document(
        '<w:p><w:ins w:id="17" w:author="Fixture editor" w:date="2026-03-04T10:15:00Z">'
        "<w:r><w:t>Inserted sample wording.</w:t></w:r></w:ins>"
        '<w:del w:id="18"><w:r><w:delText>Deleted sample wording.</w:delText></w:r></w:del>'
        '<w:moveFrom w:id="19"/><w:moveTo w:id="20"/>'
        '<w:pPr><w:pPrChange w:id="23" w:author=""><w:pPr/></w:pPrChange></w:pPr>'
        '<other:ins w:id="24"/><w:ins/><w:bookmarkStart w:id="25"/></w:p>',
        namespace=namespace,
    )
    _package(
        path, document, relationships=_relationships("word/document.xml", kind=relationship_type)
    )
    before = path.read_bytes()
    report = read_docx_revisions(path).to_dict()
    assert report == {
        "schema": "textforensics.docx-revisions/v1",
        "document_sha256": hashlib.sha256(before).hexdigest(),
        "main_part": "word/document.xml",
        "main_part_sha256": hashlib.sha256(document).hexdigest(),
        "revisions": [
            {
                "element": "ins",
                "revision_id": "17",
                "date": "2026-03-04T10:15:00Z",
                "author_recorded": True,
            },
            {"element": "del", "revision_id": "18", "date": None, "author_recorded": False},
            {"element": "moveFrom", "revision_id": "19", "date": None, "author_recorded": False},
            {"element": "moveTo", "revision_id": "20", "date": None, "author_recorded": False},
            {"element": "pPrChange", "revision_id": "23", "date": None, "author_recorded": False},
            {"element": "ins", "revision_id": None, "date": None, "author_recorded": False},
        ],
    }
    assert path.read_bytes() == before
    assert validate(report, "docx-revisions") == []


@pytest.mark.parametrize("target", ["/draft/Résumé.xml", "./word/../draft/Résumé.xml"])
def test_docx_replays_encoded_main_part_and_default_type(tmp_path, target):
    path = tmp_path / "Draft.docx"
    xml = _document("<w:p><w:r><w:t>No tracked revisions.</w:t></w:r></w:p>")
    _package(
        path,
        xml,
        member="Draft/R%C3%A9sum%C3%A9.xml",
        relationships=_relationships(target),
        content_types=_types(f'<Default Extension="XML" ContentType="{MEDIA}"/>'),
    )
    report = read_docx_revisions(str(path))
    assert report.main_part == "Draft/R%C3%A9sum%C3%A9.xml"
    assert report.main_part_sha256 == hashlib.sha256(xml).hexdigest()
    assert report.revisions == ()


def test_docx_content_type_override_takes_priority(tmp_path):
    path = tmp_path / "Draft.docx"
    _package(
        path,
        _document(),
        content_types=_types(
            '<Default Extension="xml" ContentType="application/xml"/>'
            f'<Override PartName="/WORD/DOCUMENT.XML" ContentType="{MEDIA}"/>'
        ),
    )
    assert read_docx_revisions(path).main_part == "word/document.xml"


@pytest.mark.parametrize(
    ("replacement", "expected"),
    [
        ({"relationships": "<not-relations/>"}, "unexpected root"),
        (
            {"relationships": _relationships("https://example.test/a", mode="External")},
            "internal main",
        ),
        ({"relationships": _relationships("https://example.test/a")}, "internal package"),
        ({"relationships": _relationships("../document.xml")}, "path is invalid"),
        (
            {
                "relationships": _relationships("word/missing.xml"),
                "content_types": _types(f'<Default Extension="xml" ContentType="{MEDIA}"/>'),
            },
            "one XML part",
        ),
        ({"relationships": f'<Relationships xmlns="{RELS}"/>'}, "internal main"),
        (
            {"content_types": _types('<Default Extension="xml" ContentType="application/xml"/>')},
            "Word document content type",
        ),
        (
            {
                "content_types": _types(
                    f'<Override PartName="/Word/document.xml" ContentType="{MEDIA}"/>' * 2
                )
            },
            "Word document content type",
        ),
    ],
)
def test_docx_requires_unambiguous_word_main_part(tmp_path, replacement, expected):
    path = tmp_path / "Package.docx"
    _package(path, _document(), **replacement)
    with pytest.raises(DocxRevisionError, match=expected):
        read_docx_revisions(path)


def test_docx_rejects_case_equivalent_zip_members(tmp_path):
    path = tmp_path / "Package.docx"
    _package(path, _document())
    with ZipFile(path, "a") as archive:
        archive.writestr("WORD/Document.xml", _document())
    with pytest.raises(DocxRevisionError, match="one XML part"):
        read_docx_revisions(path)


@pytest.mark.parametrize(
    ("content", "error"),
    [
        (b"<non-word/>", "unexpected root"),
        (_document("<w:p>"), "could not be read"),
    ],
)
def test_docx_reports_malformed_main_xml(tmp_path, content, error):
    path = tmp_path / "Package.docx"
    _package(path, content)
    with pytest.raises(DocxRevisionError, match=error):
        read_docx_revisions(path)


def test_docx_cli_returns_schema_compatible_json_and_a_read_error(tmp_path, monkeypatch, capsys):
    path = tmp_path / "Draft.docx"
    document = _document(
        "<w:p><w:r><w:t>" + "draft " * 180_000 + '</w:t></w:r></w:p><w:ins w:id="2"/>'
    )
    _package(path, document)
    monkeypatch.setattr(sys, "argv", ["textforensics", "provenance", "docx-revisions", str(path)])
    assert main() == 0
    captured = capsys.readouterr()
    report = json.loads(captured.out)
    assert validate(report, "docx-revisions") == []
    assert captured.err == ""
    assert report["revisions"][0]["revision_id"] == "2"
    assert report["main_part_sha256"] == hashlib.sha256(document).hexdigest()
    path.write_text("This file is not a DOCX package.")
    assert main() == EXIT_ERROR
    assert "Could not read DOCX" in capsys.readouterr().err
