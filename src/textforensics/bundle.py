"""Bundle packing and verification for case file bundles.

Provides a pack/verify system analogous to model-protocol-lab:
seal a case-file directory with a per-file SHA-256 manifest, archive it
into a ``.tar.gz`` or ``.zip`` bundle, and later verify bit-integrity.

The seal is unsigned — it proves bit-integrity, not attestation.
The bundle digest is kept separately so a consumer may store or supply it
out-of-band.
"""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import stat
import tarfile
import zipfile
from contextlib import ExitStack, suppress
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime
from os.path import samestat
from pathlib import Path
from typing import Any, BinaryIO

from .atomic_io import atomic_write_bytes, file_lock, sync_directory

BUNDLE_SCHEMA = "textforensics.bundle-manifest/v1"
_ArchiveReader = tarfile.TarFile | zipfile.ZipFile


# ---------------------------------------------------------------------------
# Canonical helpers (reused from casefile.py concepts)
# ---------------------------------------------------------------------------


def _canonical_json_bytes(payload: Any) -> bytes:
    """Return canonical JSON bytes for deterministic hashing."""
    return json.dumps(
        payload,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
        allow_nan=False,
    ).encode("utf-8")


def _sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


# Decompression-bomb guards. Bundles are sealed case files; a legitimate
# bundle is small. Anything exceeding these bounds is rejected rather
# than decompressed — a crafted archive must never exhaust memory.
MAX_BUNDLE_COMPRESSED_BYTES = 100 * 1024 * 1024  # archive file on disk
MAX_BUNDLE_FILE_BYTES = 10 * 1024 * 1024  # one member, decompressed
MAX_BUNDLE_TOTAL_BYTES = 100 * 1024 * 1024  # all members, decompressed
MAX_MANIFEST_BYTES = 1 * 1024 * 1024  # companion manifest JSON


def _read_capped(stream: Any, *, limit: int, what: str) -> bytes:
    """Read *stream* fully, raising if it exceeds *limit* bytes.

    Reads in 1 MiB chunks so a lying size header cannot make us allocate
    the claimed size up front.
    """
    data = bytearray()
    while True:
        chunk = stream.read(1024 * 1024)
        if not chunk:
            return bytes(data)
        data += chunk
        if len(data) > limit:
            raise ValueError(f"{what} exceeds the {limit}-byte cap")


# ---------------------------------------------------------------------------
# Data classes
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class BundleManifest:
    """Identify a plain archive and its members by their digests.

    The companion file is named after the archive with ``.manifest.json``
    appended. It records canonical JSON digests for JSON members that can be
    canonicalized and raw byte digests for the other members.

    Attributes:
        schema: Version of the companion manifest contract.
        created_at: UTC timestamp identifying when the manifest was made.
        bundle_filename: Requested archive filename without its directory.
        format: Container format, either ``tar.gz`` or ``zip``.
        per_file_digests: SHA-256 digests indexed by archive member name.
        bundle_digest: SHA-256 digest of the complete archive bytes.
    """

    schema: str = BUNDLE_SCHEMA
    created_at: str = field(default_factory=lambda: datetime.now(UTC).isoformat())
    bundle_filename: str = ""
    format: str = ""  # "tar.gz" | "zip"
    per_file_digests: dict[str, str] = field(default_factory=dict)
    bundle_digest: str = ""  # SHA-256 of the archive bytes

    def to_dict(self) -> dict[str, Any]:
        """Convert the manifest fields to a JSON-compatible dictionary.

        Returns:
            A new dictionary with a copy of the per-member digest mapping.
        """
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> BundleManifest:
        """Construct a manifest from fields already read into a dictionary.

        Args:
            data: Mapping of manifest fields. Extra keys are discarded and
                omitted fields use their dataclass defaults.

        Returns:
            A manifest object carrying the supplied field values.
        """
        return cls(**{k: v for k, v in data.items() if k in cls.__dataclass_fields__})

    def to_canonical_json(self) -> bytes:
        """Encode the manifest in canonical JSON.

        Returns:
            UTF-8 bytes with sorted keys and compact separators.
        """
        return _canonical_json_bytes(asdict(self))


@dataclass(frozen=True)
class BundleVerificationResult:
    """Describe the outcome of checking a plain archive and its manifest.

    Attributes:
        valid: Whether all applicable archive and manifest checks passed.
        per_file_status: Verification status indexed by archive member name.
        bundle_digest_match: Whether the archive matches the manifest digest.
        expected_digest: Caller-supplied digest, or an empty string.
        actual_digest: Digest of the archive bytes, when calculated.
        errors: Diagnostics from unsuccessful checks.
    """

    valid: bool
    per_file_status: dict[str, str] = field(default_factory=dict)
    bundle_digest_match: bool = False
    expected_digest: str = ""
    actual_digest: str = ""
    errors: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        """Convert the verification result to a JSON-compatible dictionary.

        Returns:
            A copy of the result fields for serialization.
        """
        return asdict(self)


# ---------------------------------------------------------------------------
# Core operations
# ---------------------------------------------------------------------------


def _detect_format(output_path: str | Path) -> str:
    path = str(output_path)
    if path.endswith(".tar.gz") or path.endswith(".tgz"):
        return "tar.gz"
    if path.endswith(".zip"):
        return "zip"
    raise ValueError(
        f"Unsupported bundle format for path: {output_path}\nUse .tar.gz or .zip extension."
    )


def _collect_files(case_file_path: str | Path, outputs: tuple[Path, ...]) -> dict[str, bytes]:
    """Read a single case-file or a directory and return path->bytes mapping.

    When *case_file_path* is a directory, all files are collected recursively
    using sorted relative paths for determinism.
    """
    source = Path(case_file_path)
    is_directory = source.is_dir()
    if not is_directory and not source.is_file():
        raise FileNotFoundError(f"Case file or directory not found: {source}")

    root = source.resolve()
    destinations = {path.resolve() for path in outputs}
    requested_paths = {path.parent.resolve() / path.name for path in outputs}
    if any(path.is_relative_to(root) for path in destinations.union(requested_paths)):
        raise ValueError("Choose bundle archive and manifest locations outside the source.")

    existing = [path.stat() for path in destinations if path.is_file()]
    relative_root = source if is_directory else source.parent
    children = sorted(source.rglob("*")) if is_directory else [source]
    files: dict[str, bytes] = {}
    for child in children:
        if not child.is_file():
            continue
        if existing:
            child_stat = child.stat()
            if any(samestat(child_stat, output_stat) for output_stat in existing):
                raise ValueError(
                    "Choose bundle archive and manifest locations distinct from the inputs."
                )
        files[str(child.relative_to(relative_root))] = child.read_bytes()
    return files


def _create_archive(files: dict[str, bytes], fmt: str) -> bytes:
    """Render a deterministic archive for digest computation and staging."""
    if fmt == "tar.gz":
        return _create_tar_gz(files)
    if fmt == "zip":
        return _create_zip(files)
    raise ValueError(f"Unknown format: {fmt}")


def _create_tar_gz(files: dict[str, bytes]) -> bytes:
    """Stream a deterministic tar archive into gzip.

    Archive members and the gzip header have fixed timestamps. Only the
    compressed archive is buffered in addition to the member bytes.
    """
    import gzip
    import io

    buf = io.BytesIO()
    with (
        gzip.GzipFile(fileobj=buf, mode="wb", mtime=0, compresslevel=9) as gz,
        tarfile.open(fileobj=gz, mode="w|", format=tarfile.PAX_FORMAT) as tar,
    ):
        for name in sorted(files):
            data = files[name]
            info = tarfile.TarInfo(name=name)
            info.size = len(data)
            info.mtime = 0  # deterministic timestamp
            info.uid = 0
            info.gid = 0
            info.uname = ""
            info.gname = ""
            tar.addfile(info, io.BytesIO(data))
    return buf.getvalue()


def _create_zip(files: dict[str, bytes]) -> bytes:
    """Create a deterministic zip archive in memory."""
    import io

    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for name in sorted(files):
            info = zipfile.ZipInfo(filename=name, date_time=(2020, 1, 1, 0, 0, 0))
            info.compress_type = zipfile.ZIP_DEFLATED
            zf.writestr(info, files[name])
    return buf.getvalue()


def _copy_recovery_archive(source: Path, destination: Path) -> None:
    try:
        os.link(source, destination)
    except OSError:
        with source.open("rb") as original, destination.open("wb") as copy:
            shutil.copyfileobj(original, copy, length=1024 * 1024)
            copy.flush()
            shutil.copystat(source, destination)
            os.fsync(copy.fileno())


def _stage_archive(archive: Path, data: bytes, staged: Path, backup: Path) -> bool:
    """Stage an archive and retain the original file if it exists."""
    try:
        mode = archive.stat().st_mode
    except FileNotFoundError:
        mode = None
    if mode is not None:
        if not stat.S_ISREG(mode):
            raise OSError(f"Bundle archive destination must be a regular file: {archive}")
        _copy_recovery_archive(archive, backup)

    with staged.open("wb") as stream:
        stream.write(data)
        if mode is not None:
            staged.chmod(stat.S_IMODE(mode))
        stream.flush()
        os.fsync(stream.fileno())
    return mode is not None


def _bundle_stage_directories(archive: Path, manifest: Path) -> tuple[Path, Path]:
    archive_key = os.fsencode(os.path.normcase(archive))
    manifest_key = os.fsencode(os.path.normcase(manifest))
    key = _sha256(archive_key + b"\0" + manifest_key)
    return (
        archive.parent / f".bundle-archive-{_sha256(archive_key)}",
        manifest.parent / f".bundle-manifest-{key}",
    )


def _claim_bundle_stage(folder: Path) -> None:
    """Open a workspace owned by this bundle writer."""
    try:
        folder.mkdir(mode=0o700)
    except FileExistsError:
        if not folder.is_dir() or folder.is_symlink():
            raise OSError(f"Bundle staging location is unavailable: {folder}") from None
    owner = folder / "textforensics-bundle-stage-v1"
    if owner.is_dir() and not owner.is_symlink():
        return
    if next(folder.iterdir(), None) is not None:
        raise OSError(f"Bundle staging directory contains unrelated files: {folder}")
    owner.mkdir()
    sync_directory(folder)
    sync_directory(folder.parent)


def _claim_bundle_destination(archive_folder: Path, manifest_folder: Path) -> None:
    _claim_bundle_stage(archive_folder)
    pair = archive_folder / f"destination-{manifest_folder.name}"
    for previous in archive_folder.glob("destination-*"):
        if previous != pair:
            raise OSError(
                f"Retry the interrupted bundle with its original companion destination. "
                f"Recovery files are in {archive_folder}"
            )
    pair.mkdir(exist_ok=True)
    sync_directory(archive_folder)
    _claim_bundle_stage(manifest_folder)


def _finish_bundle_stage(
    archive: Path, manifest: Path, archive_folder: Path, manifest_folder: Path
) -> None:
    """Resolve an interrupted publication and clear its readiness marker."""
    staged_archive = archive_folder / "archive"
    staged_manifest = manifest_folder / "manifest.json"
    backup = archive_folder / "previous"
    ready_existing = archive_folder / "publish-existing"
    ready_new = archive_folder / "publish-new"
    ready = ready_existing if ready_existing.is_dir() else ready_new
    if ready.is_dir():
        if not staged_archive.exists() and staged_manifest.exists():
            if ready == ready_existing:
                if not backup.is_file():
                    raise OSError(f"Previous bundle archive is missing from {archive_folder}")
                restored = archive_folder / "restore"
                restored.unlink(missing_ok=True)
                try:
                    _copy_recovery_archive(backup, restored)
                    restored.replace(archive)
                except OSError as exc:
                    raise OSError(
                        f"{exc}. The previous bundle archive is saved at {backup}"
                    ) from exc
            else:
                archive.unlink(missing_ok=True)
        sync_directory(archive.parent)
        sync_directory(manifest.parent)
        ready.rmdir()
        sync_directory(archive_folder)


def _clear_bundle_stage(archive_folder: Path, manifest_folder: Path) -> None:
    for folder in (manifest_folder, archive_folder):
        owner = folder / "textforensics-bundle-stage-v1"
        for staged in folder.iterdir():
            if staged != owner and not staged.name.startswith("destination-"):
                staged.unlink()
        for pair in folder.glob("destination-*"):
            pair.rmdir()
        owner.rmdir()
        folder.rmdir()
        sync_directory(folder.parent)


def _publish_bundle_pair(
    archive: Path, archive_data: bytes, manifest: Path, manifest_data: bytes
) -> None:
    """Publish a staged bundle under the writer lock, recovering a prior interruption."""
    archive_folder, manifest_folder = _bundle_stage_directories(archive, manifest)
    staged_archive = archive_folder / "archive"
    staged_manifest = manifest_folder / "manifest.json"
    backup = archive_folder / "previous"
    with file_lock(archive):
        if archive_folder.exists() or manifest_folder.exists():
            _claim_bundle_destination(archive_folder, manifest_folder)
            _finish_bundle_stage(archive, manifest, archive_folder, manifest_folder)
            _clear_bundle_stage(archive_folder, manifest_folder)
        _claim_bundle_destination(archive_folder, manifest_folder)
        try:
            atomic_write_bytes(staged_manifest, manifest_data)
            existed = _stage_archive(archive, archive_data, staged_archive, backup)
            ready = archive_folder / ("publish-existing" if existed else "publish-new")
            ready.mkdir()
            sync_directory(archive_folder)
            sync_directory(manifest_folder)
            staged_archive.replace(archive)
            sync_directory(archive.parent)
            staged_manifest.replace(manifest)
        finally:
            _finish_bundle_stage(archive, manifest, archive_folder, manifest_folder)
            with suppress(OSError):
                _clear_bundle_stage(archive_folder, manifest_folder)


def pack_bundle(case_file_path: str | Path, output_path: str | Path) -> BundleManifest:
    """Package a case file or a directory with a companion manifest.

    Packing uses a deterministic archive layout. The writer stages the
    archive and companion before publishing them under the destination lock.

    Args:
        case_file_path: A single input file or a directory of input files.
            Directory members use paths relative to that directory.
        output_path: Archive destination ending in ``.zip``, ``.tar.gz``, or
            ``.tgz``. Its companion manifest is saved beside the requested
            path. Keep both outputs outside the input directory.

    Returns:
        The published manifest, including the archive and member digests.

    Raises:
        FileNotFoundError: The source file or directory cannot be found.
        ValueError: The source is empty, the extension is unsupported, or a
            destination also identifies a source file or directory.
        OSError: Reading, staging, publishing, or recovering local files fails.
    """
    fmt = _detect_format(output_path)
    target = Path(output_path)
    archive_path = target.resolve()
    manifest_path = target.parent.resolve() / (target.name + ".manifest.json")
    if manifest_path == archive_path:
        raise ValueError("Choose distinct locations for the bundle and companion manifest.")
    lock_path = archive_path.with_name(archive_path.name + ".lock")
    archives, manifests = _bundle_stage_directories(archive_path, manifest_path)
    source = Path(case_file_path).resolve()
    if source.is_relative_to(archives) or source.is_relative_to(manifests):
        raise ValueError("Choose a bundle source outside the previous publication workspace.")
    files = _collect_files(
        case_file_path,
        (target, manifest_path, lock_path, archives, manifests, archives / "previous"),
    )

    if not files:
        raise ValueError("No files found to bundle.")

    # Compute per-file digests (canonical for JSON files, raw for others)
    per_file: dict[str, str] = {}
    for rel, data in sorted(files.items()):
        if rel.endswith(".json"):
            try:
                obj = json.loads(data)
                per_file[rel] = _sha256(_canonical_json_bytes(obj))
            except (json.JSONDecodeError, ValueError):
                per_file[rel] = _sha256(data)
        else:
            per_file[rel] = _sha256(data)

    # Create archive and compute digest
    archive_bytes = _create_archive(files, fmt)
    archive_digest = _sha256(archive_bytes)

    bundle_filename = target.name
    manifest = BundleManifest(
        schema=BUNDLE_SCHEMA,
        created_at=datetime.now(UTC).isoformat(),
        bundle_filename=bundle_filename,
        format=fmt,
        per_file_digests=per_file,
        bundle_digest=archive_digest,
    )

    # Write companion manifest as bytes, never text mode (audit
    # W6/ENG-08): a text-mode write persists CRLF on a Windows host
    # with autocrlf on, so the manifest file bytes would differ per
    # host for the same bundle. The manifest carries the archive
    # digest; its bytes must be the same LF bytes everywhere.
    _publish_bundle_pair(
        archive_path,
        archive_bytes,
        manifest_path,
        (json.dumps(manifest.to_dict(), indent=2, ensure_ascii=False) + "\n").encode("utf-8"),
    )

    return manifest


def _is_hex_digest(value: Any) -> bool:
    return (
        isinstance(value, str) and len(value) == 64 and all(c in "0123456789abcdef" for c in value)
    )


def _validate_manifest_contract(manifest_data: Any) -> tuple[BundleManifest | None, list[str]]:
    """Validate the legacy bundle manifest contract (C18).

    Returns ``(manifest, errors)``.  The contract is checked FIRST,
    before the archive is opened: the schema must be the legacy
    bundle-manifest schema, the format one of the two supported
    values, the per-file map a non-empty dict of non-empty names to
    64-hex digests, and the bundle digest a 64-hex digest.  A
    legitimately empty bundle is NOT a supported artifact (the
    packer refuses to create one — ``pack_bundle`` raises on no
    files), so an empty per-file map is malformed, not a valid
    empty bundle.
    """
    errors: list[str] = []
    if not isinstance(manifest_data, dict):
        return None, ["Manifest is not a JSON object"]
    if manifest_data.get("schema") != BUNDLE_SCHEMA:
        errors.append(f"Manifest schema is not {BUNDLE_SCHEMA}: {manifest_data.get('schema')!r}")
    if manifest_data.get("format") not in ("tar.gz", "zip"):
        errors.append(f"Unsupported bundle format: {manifest_data.get('format')!r}")
    if not isinstance(manifest_data.get("bundle_filename"), str) or not manifest_data.get(
        "bundle_filename"
    ):
        errors.append("Manifest bundle_filename is missing or not a string")
    if not isinstance(manifest_data.get("created_at"), str) or not manifest_data.get("created_at"):
        errors.append("Manifest created_at is missing or not a string")
    per_file = manifest_data.get("per_file_digests")
    if not isinstance(per_file, dict):
        errors.append("Manifest per_file_digests is not an object")
    elif not per_file:
        errors.append("Manifest per_file_digests is empty: an empty bundle is not supported")
    else:
        for name, digest in per_file.items():
            if not isinstance(name, str) or not name:
                errors.append("Manifest per_file_digests has a non-string or empty file name")
            if not _is_hex_digest(digest):
                errors.append(f"Manifest digest for {name!r} is not a 64-character hex digest")
    if not _is_hex_digest(manifest_data.get("bundle_digest")):
        errors.append("Manifest bundle_digest is not a 64-character hex digest")
    if errors:
        return None, errors
    try:
        return BundleManifest.from_dict(manifest_data), []
    except (TypeError, ValueError) as exc:
        return None, [f"Failed to parse manifest: {exc}"]


def _open_archive_members(
    source: BinaryIO, fmt: str, handles: ExitStack
) -> tuple[_ArchiveReader | None, list[tuple[str, int]], str | None]:
    """Open one reader and list its members before verifying their contents.

    The caller owns the reader through ``handles``. Duplicate names and
    case-insensitive collisions remain errors in both formats.
    """
    archive: _ArchiveReader
    try:
        if fmt == "tar.gz":
            # The caller's ExitStack closes the reader after verification.
            archive = handles.enter_context(tarfile.open(mode="r:gz", fileobj=source))  # noqa: SIM115
            members = [(m.name, m.size) for m in archive.getmembers() if m.isfile()]
        elif fmt == "zip":
            archive = handles.enter_context(zipfile.ZipFile(source, "r"))
            members = [(info.filename, info.file_size) for info in archive.infolist()]
        else:  # pragma: no cover - format validated before this call
            return None, [], f"Unsupported format: {fmt}"
    except (tarfile.TarError, zipfile.BadZipFile, EOFError, OSError, ValueError) as exc:
        return None, [], f"Bundle is not a readable {fmt} archive: {exc}"
    names = [name for name, _ in members]
    seen: dict[str, str] = {}
    duplicates: list[str] = []
    for name in names:
        if name in seen and name not in duplicates:
            duplicates.append(name)
        seen[name] = name
    if duplicates:
        return None, [], "Duplicate member names in archive: " + ", ".join(sorted(duplicates))
    folded_seen: dict[str, str] = {}
    collisions: list[str] = []
    for name in names:
        folded = name.casefold()
        if folded in folded_seen and name not in collisions:
            collisions.append(name)
        folded_seen[folded] = name
    if collisions:
        return None, [], "Member names collide case-insensitively: " + ", ".join(sorted(collisions))
    return archive, members, None


def verify_bundle(
    bundle_path: str | Path,
    expected_digest: str | None = None,
) -> BundleVerificationResult:
    """Check a plain archive against its companion manifest.

    Verification compares the archive digest, member inventory, and each
    corresponding member digest. Contract and content mismatches are
    available in the returned result.

    Args:
        bundle_path: Path to the archive. Its companion manifest must be
            adjacent and named with the ``.manifest.json`` suffix.
        expected_digest: An independently supplied archive SHA-256 digest,
            compared with the same archive bytes if supplied.

    Returns:
        A verification result with validity, digest comparisons, member
        statuses, and any diagnostics.

    Raises:
        OSError: An operating-system error prevents checking or reading the
            requested files.
    """
    bundle_file = Path(bundle_path)
    if not bundle_file.exists():
        return BundleVerificationResult(
            valid=False,
            errors=[f"Bundle not found: {bundle_file}"],
        )

    if bundle_file.stat().st_size > MAX_BUNDLE_COMPRESSED_BYTES:
        return BundleVerificationResult(
            valid=False,
            errors=[f"Bundle exceeds the {MAX_BUNDLE_COMPRESSED_BYTES}-byte cap: {bundle_file}"],
        )

    # Locate manifest
    candidate = bundle_file.with_name(bundle_file.name + ".manifest.json")
    if not candidate.exists():
        return BundleVerificationResult(
            valid=False,
            errors=[f"Manifest not found: {candidate}"],
        )

    if candidate.stat().st_size > MAX_MANIFEST_BYTES:
        return BundleVerificationResult(
            valid=False,
            errors=[f"Manifest exceeds the {MAX_MANIFEST_BYTES}-byte cap: {candidate}"],
        )

    try:
        manifest_data = json.loads(candidate.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, UnicodeDecodeError, RecursionError) as exc:
        return BundleVerificationResult(
            valid=False,
            errors=[f"Failed to parse manifest: {exc}"],
        )

    # 0. Validate the manifest contract first (C18).
    manifest, contract_errors = _validate_manifest_contract(manifest_data)
    if manifest is None:
        return BundleVerificationResult(
            valid=False,
            errors=contract_errors,
        )

    errors: list[str] = []
    per_file_status: dict[str, str] = {}

    with bundle_file.open("rb") as source, ExitStack() as handles:
        # 1. Verify archive-level digest
        digest = hashlib.sha256()
        for block in iter(lambda: source.read(1024 * 1024), b""):
            digest.update(block)
        actual_digest = digest.hexdigest()
        source.seek(0)
        bundle_match = actual_digest == manifest.bundle_digest
        if not bundle_match:
            errors.append(
                f"Archive digest mismatch: expected {manifest.bundle_digest}, got {actual_digest}"
            )

        # 2. Optional: compare against supplied expected digest
        if expected_digest is not None and actual_digest != expected_digest:
            errors.append(
                f"Digest does not match expected: expected {expected_digest}, got {actual_digest}"
            )

        # 3. Open and validate the container (C18): the member set must
        # match the manifest map exactly, and every member must respect
        # the per-file and total caps — before any member is read.
        archive, members, member_error = _open_archive_members(source, manifest.format, handles)
        if member_error is not None:
            errors.append(member_error)
            return BundleVerificationResult(
                valid=False,
                per_file_status=per_file_status,
                bundle_digest_match=bundle_match,
                expected_digest=expected_digest or "",
                actual_digest=actual_digest,
                errors=errors,
            )
        assert archive is not None
        member_sizes = dict(members)
        for name in sorted(set(member_sizes) - set(manifest.per_file_digests)):
            per_file_status[name] = "extra"
            errors.append(f"Archive contains {name}, which the manifest does not list")
        for name in sorted(set(manifest.per_file_digests) - set(member_sizes)):
            per_file_status[name] = "missing"
            errors.append(f"File not found in archive: {name}")
        for name, size in members:
            if size > MAX_BUNDLE_FILE_BYTES:
                per_file_status[name] = "error"
                errors.append(f"{name} exceeds the {MAX_BUNDLE_FILE_BYTES}-byte per-file cap")
        if sum(size for _, size in members) > MAX_BUNDLE_TOTAL_BYTES:
            errors.append(f"Bundle exceeds the {MAX_BUNDLE_TOTAL_BYTES}-byte total cap")

        # 4. Verify per-file digests
        total_decompressed = 0
        for rel, expected in sorted(manifest.per_file_digests.items()):
            if rel in per_file_status:
                continue
            try:
                if isinstance(archive, tarfile.TarFile):
                    member = archive.getmember(rel)
                    if member.size > MAX_BUNDLE_FILE_BYTES:
                        per_file_status[rel] = "error"
                        errors.append(
                            f"{rel} exceeds the {MAX_BUNDLE_FILE_BYTES}-byte per-file cap"
                        )
                        continue
                    stream = archive.extractfile(member)
                    if stream is None:
                        per_file_status[rel] = "missing"
                        errors.append(f"Cannot extract {rel} (not a regular file)")
                        continue
                else:
                    stream = archive.open(rel)
                with stream:
                    data = _read_capped(stream, limit=MAX_BUNDLE_FILE_BYTES, what=rel)

                total_decompressed += len(data)
                if total_decompressed > MAX_BUNDLE_TOTAL_BYTES:
                    per_file_status[rel] = "error"
                    errors.append(f"Bundle exceeds the {MAX_BUNDLE_TOTAL_BYTES}-byte total cap")
                    break

                # Compute digest
                if rel.endswith(".json"):
                    try:
                        obj = json.loads(data)
                        file_digest = _sha256(_canonical_json_bytes(obj))
                    except (json.JSONDecodeError, ValueError):
                        file_digest = _sha256(data)
                else:
                    file_digest = _sha256(data)

                if file_digest == expected:
                    per_file_status[rel] = "ok"
                else:
                    per_file_status[rel] = "tampered"
                    errors.append(
                        f"File digest mismatch for {rel}: expected {expected}, got {file_digest}"
                    )
            except KeyError:
                per_file_status[rel] = "missing"
                errors.append(f"File not found in archive: {rel}")
            except Exception as exc:
                per_file_status[rel] = "error"
                errors.append(f"Error verifying {rel}: {exc}")

    return BundleVerificationResult(
        valid=len(errors) == 0,
        per_file_status=per_file_status,
        bundle_digest_match=bundle_match,
        expected_digest=expected_digest or "",
        actual_digest=actual_digest,
        errors=errors,
    )


def list_bundle(bundle_path: str | Path) -> list[dict[str, Any]]:
    """List the members and sizes of a plain archive.

    Args:
        bundle_path: Archive path ending in ``.zip``, ``.tar.gz``, or ``.tgz``.

    Returns:
        A list of dictionaries containing ``name``, ``size``, and
        ``compressed_size`` in archive order. Sizes are in bytes. Tar entries
        report their original size in both size fields.

    Raises:
        FileNotFoundError: The archive is missing.
        ValueError: The suffix is unsupported or an archive size limit is
            exceeded.
        OSError: An operating-system error prevents opening or reading the
            archive.
        tarfile.TarError: The tar container cannot be read.
        zipfile.BadZipFile: The ZIP container cannot be read.
    """
    bundle_file = Path(bundle_path)
    if not bundle_file.exists():
        raise FileNotFoundError(f"Bundle not found: {bundle_file}")

    if bundle_file.stat().st_size > MAX_BUNDLE_COMPRESSED_BYTES:
        raise ValueError(
            f"Bundle exceeds the {MAX_BUNDLE_COMPRESSED_BYTES}-byte cap: {bundle_file}"
        )

    entries: list[dict[str, Any]] = []
    name = bundle_file.name
    if name.endswith(".tar.gz") or name.endswith(".tgz"):
        with tarfile.open(bundle_file, "r:gz") as tar:
            total = 0
            for member in tar.getmembers():
                if member.size > MAX_BUNDLE_FILE_BYTES:
                    raise ValueError(
                        f"Member {member.name} exceeds the "
                        f"{MAX_BUNDLE_FILE_BYTES}-byte per-file cap"
                    )
                total += member.size
                if total > MAX_BUNDLE_TOTAL_BYTES:
                    raise ValueError(f"Bundle exceeds the {MAX_BUNDLE_TOTAL_BYTES}-byte total cap")
                entries.append(
                    {
                        "name": member.name,
                        "size": member.size,
                        "compressed_size": member.size,  # tar:gz doesn't expose per-member compressed
                    }
                )
    elif name.endswith(".zip"):
        with zipfile.ZipFile(bundle_file, "r") as zf:
            total = 0
            for info in zf.infolist():
                if info.file_size > MAX_BUNDLE_FILE_BYTES:
                    raise ValueError(
                        f"Member {info.filename} exceeds the "
                        f"{MAX_BUNDLE_FILE_BYTES}-byte per-file cap"
                    )
                total += info.file_size
                if total > MAX_BUNDLE_TOTAL_BYTES:
                    raise ValueError(f"Bundle exceeds the {MAX_BUNDLE_TOTAL_BYTES}-byte total cap")
                entries.append(
                    {
                        "name": info.filename,
                        "size": info.file_size,
                        "compressed_size": info.compress_size,
                    }
                )
    else:
        raise ValueError(f"Unsupported bundle format: {name}")

    return entries


def _unwrap_bundle_dict(data: Any) -> dict[str, Any] | None:
    """Return the forensic-bundle dict inside *data*, or None.

    Accepts a bare forensic bundle (a dict carrying ``schema``,
    ``consensus``, ``trust_map`` or ``detector_results``) or a sealed case
    file (a dict whose ``forensic_bundle`` member is a dict). Anything else
    returns None, so callers can distinguish "not a bundle" from a bundle
    that merely fails validation.
    """
    if not isinstance(data, dict):
        return None
    inner = data.get("forensic_bundle")
    if isinstance(inner, dict):
        return inner
    if any(key in data for key in ("schema", "consensus", "trust_map", "detector_results")):
        return data
    return None


def _try_parse_json(data: bytes) -> Any | None:
    """Parse *data* as JSON, returning None instead of raising on bad input."""
    try:
        return json.loads(data)
    except (json.JSONDecodeError, UnicodeDecodeError, ValueError):
        return None


def _read_bundle_from_archive(bundle_file: Path) -> dict[str, Any]:
    """Extract the first JSON member that parses to a bundle or case file.

    Members are scanned in archive order; non-JSON members are skipped.
    The same decompression-bomb caps as :func:`verify_bundle` apply.
    """
    name = bundle_file.name
    total = 0
    if name.endswith(".tar.gz") or name.endswith(".tgz"):
        with tarfile.open(bundle_file, "r:gz") as tar:
            for member in tar.getmembers():
                if not member.isfile() or not member.name.endswith(".json"):
                    continue
                if member.size > MAX_BUNDLE_FILE_BYTES:
                    raise ValueError(
                        f"Member {member.name} exceeds the "
                        f"{MAX_BUNDLE_FILE_BYTES}-byte per-file cap"
                    )
                stream = tar.extractfile(member)
                if stream is None:
                    continue
                data = _read_capped(stream, limit=MAX_BUNDLE_FILE_BYTES, what=member.name)
                total += len(data)
                if total > MAX_BUNDLE_TOTAL_BYTES:
                    raise ValueError(f"Bundle exceeds the {MAX_BUNDLE_TOTAL_BYTES}-byte total cap")
                bundle = _unwrap_bundle_dict(_try_parse_json(data))
                if bundle is not None:
                    return bundle
    elif name.endswith(".zip"):
        with zipfile.ZipFile(bundle_file, "r") as zf:
            for info in zf.infolist():
                if info.is_dir() or not info.filename.endswith(".json"):
                    continue
                if info.file_size > MAX_BUNDLE_FILE_BYTES:
                    raise ValueError(
                        f"Member {info.filename} exceeds the "
                        f"{MAX_BUNDLE_FILE_BYTES}-byte per-file cap"
                    )
                with zf.open(info) as stream:
                    data = _read_capped(stream, limit=MAX_BUNDLE_FILE_BYTES, what=info.filename)
                total += len(data)
                if total > MAX_BUNDLE_TOTAL_BYTES:
                    raise ValueError(f"Bundle exceeds the {MAX_BUNDLE_TOTAL_BYTES}-byte total cap")
                bundle = _unwrap_bundle_dict(_try_parse_json(data))
                if bundle is not None:
                    return bundle
    else:  # pragma: no cover - guarded by read_bundle's suffix check
        raise ValueError(f"Unsupported bundle format: {name}")
    raise ValueError(f"No forensic bundle found in archive: {bundle_file}")


def read_bundle(bundle_path: str | Path) -> dict[str, Any]:
    """Read the report mapping from a JSON file or a plain archive.

    Args:
        bundle_path: Path to a forensic report JSON file, a JSON case file,
            or a plain ZIP or tar.gz archive. Archive members are inspected
            in archive order and the first recognized JSON mapping is used.

    Returns:
        The inner ``forensic_bundle`` from a case file, or the recognized
        report mapping itself. Read the mapping before running any separate
        consistency or digest verification.

    Raises:
        FileNotFoundError: The input path is missing.
        ValueError: A size limit is exceeded or no report mapping is found.
        json.JSONDecodeError: The plain JSON document is malformed.
        OSError: An operating-system error prevents reading the input.
    """
    bundle_file = Path(bundle_path)
    if not bundle_file.exists():
        raise FileNotFoundError(f"Bundle not found: {bundle_file}")

    if bundle_file.stat().st_size > MAX_BUNDLE_COMPRESSED_BYTES:
        raise ValueError(
            f"Bundle exceeds the {MAX_BUNDLE_COMPRESSED_BYTES}-byte cap: {bundle_file}"
        )

    name = bundle_file.name
    if name.endswith(".tar.gz") or name.endswith(".tgz") or name.endswith(".zip"):
        return _read_bundle_from_archive(bundle_file)

    data = json.loads(bundle_file.read_text(encoding="utf-8"))
    bundle = _unwrap_bundle_dict(data)
    if bundle is None:
        raise ValueError(f"File does not contain a forensic bundle: {bundle_file}")
    return bundle
