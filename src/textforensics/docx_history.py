"""Read retained tracked revision metadata from a local DOCX package."""

from __future__ import annotations

import hashlib
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from tempfile import TemporaryFile
from typing import Any
from urllib.parse import quote, urlsplit
from xml.parsers import expat
from zipfile import BadZipFile, ZipFile
from zlib import error as ZlibError

DOCX_REVISION_SCHEMA = "textforensics.docx-revisions/v1"

_PACKAGE_RELATIONSHIPS = "http://schemas.openxmlformats.org/package/2006/relationships"
_CONTENT_TYPES = "http://schemas.openxmlformats.org/package/2006/content-types"
_WORD_DOCUMENT = "application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"
_OFFICE_DOCUMENT_TYPES = frozenset(
    {
        "http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument",
        "http://purl.oclc.org/ooxml/officeDocument/relationships/officeDocument",
    }
)
_WORD_NAMESPACES = frozenset(
    {
        "http://schemas.openxmlformats.org/wordprocessingml/2006/main",
        "http://purl.oclc.org/ooxml/wordprocessingml/main",
    }
)
_REVISION_ELEMENTS = frozenset(
    {
        "ins",
        "del",
        "moveFrom",
        "moveTo",
        "pPrChange",
        "rPrChange",
        "sectPrChange",
        "tblPrChange",
        "tblGridChange",
        "trPrChange",
        "tcPrChange",
        "cellIns",
        "cellDel",
        "cellMerge",
    }
)


class DocxRevisionError(ValueError):
    """The selected DOCX package could not supply a revision inventory."""


@dataclass(frozen=True, slots=True)
class DocxRevision:
    """Metadata read from one revision element in the main document part."""

    element: str
    revision_id: str | None
    date: str | None
    author_recorded: bool

    def to_dict(self) -> dict[str, Any]:
        """Serialize the declared revision metadata.

        Returns:
            The markup element name, optional revision ID and declared date,
            and whether the markup includes an author value.
        """
        return {
            "element": self.element,
            "revision_id": self.revision_id,
            "date": self.date,
            "author_recorded": self.author_recorded,
        }


@dataclass(frozen=True, slots=True)
class DocxRevisionReport:
    """Revision inventory tied to one snapshot of a DOCX package."""

    document_sha256: str
    main_part: str
    main_part_sha256: str
    revisions: tuple[DocxRevision, ...]

    def to_dict(self) -> dict[str, Any]:
        """Serialize the retained revision inventory.

        Returns:
            Package and main-part digests plus revision metadata in XML order.
        """
        return {
            "schema": DOCX_REVISION_SCHEMA,
            "document_sha256": self.document_sha256,
            "main_part": self.main_part,
            "main_part_sha256": self.main_part_sha256,
            "revisions": [revision.to_dict() for revision in self.revisions],
        }


def _scan_xml_part(
    archive: ZipFile,
    part: str,
    roots: frozenset[str],
    on_element: Callable[[int, str, dict[str, str]], None],
) -> tuple[str, str]:
    """Read an Open XML part and calculate its raw SHA-256 digest.

    Args:
        archive: Snapshot of the local DOCX package.
        part: ZIP member containing the XML to inspect.
        roots: Expected expanded XML root element names.
        on_element: Callback receiving depth, expanded element and attribute names.

    Returns:
        The physical member name and digest of the bytes parsed.

    Raises:
        DocxRevisionError: The part is missing, ambiguous, or malformed.
    """
    matches = [item for item in archive.infolist() if item.filename.lower() == part.lower()]
    if len(matches) != 1 or matches[0].is_dir():
        raise DocxRevisionError(f"DOCX requires one XML part at {part!r}.")

    def reject_doctype(*_declaration: object) -> None:
        raise DocxRevisionError(f"DOCX part {part!r} declares a document type.")

    depth = 0

    def start_element(name: str, attrs: dict[str, str]) -> None:
        nonlocal depth
        if depth == 0 and name not in roots:
            raise DocxRevisionError(f"DOCX XML part {part!r} has an unexpected root element.")
        on_element(depth, name, attrs)
        depth += 1

    def end_element(_name: str) -> None:
        nonlocal depth
        depth -= 1

    parser = expat.ParserCreate(namespace_separator=" ")
    parser.StartElementHandler = start_element
    parser.EndElementHandler = end_element
    parser.StartDoctypeDeclHandler = reject_doctype
    digest = hashlib.sha256()
    try:
        with archive.open(matches[0]) as stream:
            while chunk := stream.read(1 << 20):
                digest.update(chunk)
                parser.Parse(chunk, False)
            parser.Parse(b"", True)
    except (BadZipFile, RuntimeError, expat.ExpatError, ZlibError) as exc:
        raise DocxRevisionError(f"DOCX XML part {part!r} could not be read: {exc}") from exc
    return matches[0].filename, digest.hexdigest()


def _main_document_part(archive: ZipFile) -> str:
    """Resolve the local main document part from the package relationships.

    Args:
        archive: Snapshot of the local DOCX package.

    Returns:
        Main part's encoded package path without its leading slash.

    Raises:
        DocxRevisionError: The package lacks a single declared Word main part.
    """
    primary: list[dict[str, str]] = []

    def relationship(depth: int, name: str, attrs: dict[str, str]) -> None:
        if (
            depth == 1
            and name == f"{_PACKAGE_RELATIONSHIPS} Relationship"
            and attrs.get("Type") in _OFFICE_DOCUMENT_TYPES
        ):
            primary.append(attrs)

    _scan_xml_part(
        archive, "_rels/.rels", frozenset({f"{_PACKAGE_RELATIONSHIPS} Relationships"}), relationship
    )
    if len(primary) != 1 or primary[0].get("TargetMode", "Internal") != "Internal":
        raise DocxRevisionError("DOCX requires one internal main document relationship.")
    target = _package_part_path(primary[0].get("Target", ""), resolve_dots=True)
    overrides: list[str | None] = []
    defaults: list[str | None] = []
    _, _, extension = target.rsplit("/", 1)[-1].rpartition(".")

    def content_type(depth: int, name: str, attrs: dict[str, str]) -> None:
        if depth != 1:
            return
        if name == f"{_CONTENT_TYPES} Override":
            if _package_part_path(attrs.get("PartName", "")).lower() == target.lower():
                overrides.append(attrs.get("ContentType"))
        elif (
            name == f"{_CONTENT_TYPES} Default"
            and extension
            and attrs.get("Extension", "").lower() == extension.lower()
        ):
            defaults.append(attrs.get("ContentType"))

    _scan_xml_part(
        archive, "[Content_Types].xml", frozenset({f"{_CONTENT_TYPES} Types"}), content_type
    )
    if (overrides or defaults) != [_WORD_DOCUMENT]:
        raise DocxRevisionError("DOCX requires the Word document content type for its main part.")
    return target


def _package_part_path(value: str, *, resolve_dots: bool = False) -> str:
    """Resolve a package-root URI to its encoded ZIP member name.

    Args:
        value: Relationship target or content type override part name.
        resolve_dots: Resolve dot segments in a relationship target.

    Returns:
        Encoded ZIP member name without its leading slash.

    Raises:
        DocxRevisionError: The target is external or has an invalid part path.
    """
    try:
        target = urlsplit(value)
    except ValueError as exc:
        raise DocxRevisionError("DOCX package part path is invalid.") from exc
    if target.scheme or target.netloc or "?" in value or "#" in value:
        raise DocxRevisionError("DOCX requires an internal package part path.")
    path = target.path.removeprefix("/")
    segments = path.split("/")
    if not all(segments) or segments[-1] in {".", ".."} or "\\" in path:
        raise DocxRevisionError("DOCX package part path is invalid.")
    resolved: list[str] = []
    for segment in segments:
        if segment not in {".", ".."}:
            resolved.append(segment)
        elif not resolve_dots or (segment == ".." and not resolved):
            raise DocxRevisionError("DOCX package part path is invalid.")
        elif segment == "..":
            resolved.pop()
    return quote("/".join(resolved), safe="/!$&'()*+,;=:@%")


def read_docx_revisions(path: str | Path) -> DocxRevisionReport:
    """Inspect the tracked revision elements retained in a local DOCX document.

    Args:
        path: Local Office Open XML Word document to read.

    Returns:
        Package and main document digests with retained revision metadata
        from the document in XML order. A document without retained revision
        elements has an empty revision inventory.

    Raises:
        DocxRevisionError: The package cannot be read or its main document
            relationship or XML part is invalid.
    """
    digest = hashlib.sha256()
    revisions: list[DocxRevision] = []

    def collect(_depth: int, name: str, attrs: dict[str, str]) -> None:
        namespace, _, element = name.partition(" ")
        if namespace in _WORD_NAMESPACES and element in _REVISION_ELEMENTS:
            revisions.append(
                DocxRevision(
                    element=element,
                    revision_id=attrs.get(f"{namespace} id"),
                    date=attrs.get(f"{namespace} date"),
                    author_recorded=bool(attrs.get(f"{namespace} author")),
                )
            )

    try:
        with Path(path).open("rb") as source, TemporaryFile() as snapshot:
            while chunk := source.read(1 << 20):
                digest.update(chunk)
                snapshot.write(chunk)
            snapshot.seek(0)
            with ZipFile(snapshot) as archive:
                main_part = _main_document_part(archive)
                main_part, part_digest = _scan_xml_part(
                    archive,
                    main_part,
                    frozenset(f"{namespace} document" for namespace in _WORD_NAMESPACES),
                    collect,
                )
    except (OSError, BadZipFile, UnicodeError) as exc:
        raise DocxRevisionError(f"Could not read DOCX {path!s}: {exc}") from exc
    return DocxRevisionReport(digest.hexdigest(), main_part, part_digest, tuple(revisions))
