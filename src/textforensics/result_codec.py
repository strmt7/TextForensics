"""Result serialization codec with schema validation and version migration.

This module provides a codec for serializing and deserializing forensic
results with schema validation, version detection, and automatic
migration for forward compatibility.

Features:
- Schema-validated encoding/decoding
- Automatic version detection and migration (via configured callbacks)
- Canonical JSON for deterministic hashing
- Bounded streaming for large results (the serialized byte string is
  never fully materialized)

Version-map contract (W5 item 5)
---------------------------------
:data:`_SCHEMA_VERSIONS` lists the formats transported by the codec.
Each entry has a packaged schema, and versioned entries use versions
accepted by that schema. Encoding or decoding a format outside this map
raises :class:`CodecError`. The generic validator in
:mod:`textforensics.schema` also checks other packaged formats such as
saved paired diagnostics. The codec transports enterprise policy
without a version stamp and uses v3 as the current Trust Map version.

Migration contract (W5 item 5)
-------------------------------
A legacy version outside a format's accepted set is migrated only by
a callback registered in :class:`CodecConfig.migrations`
(``migrations[from_version][to_version]``). A migration that cannot
run — no callback, a callback that raises, a non-object result, or a
result that does not declare the target version — raises
:class:`VersionMigrationError` loudly. It never warns and returns the
data unchanged: that would silently relabel an artifact the codec
cannot migrate. Strict mode rejects any non-current version before
callbacks are consulted.

Streaming contract (W5 item 5)
-------------------------------
:func:`ResultCodec.iter_encode` yields the canonical JSON in chunks of
at most ``chunk_size`` bytes without materializing the serialized byte
string; :func:`ResultCodec.stream_encode` returns a lazy binary stream
over the same iterator. The bound is on the serialized output: the
input dict is in memory (canonical JSON with sorted keys is a
whole-object operation), and a single indivisible string value is
re-chunked after encoding, so no yielded chunk exceeds the bound.
``decode`` still operates on an already-materialized payload — that is
an explicit limitation, not a streaming decode.
"""

from __future__ import annotations

import codecs
import io
import json
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from .atomic_io import atomic_write_bytes
from .probe_metrics import reject_nonfinite_value, strict_json_loads
from .schema import validate

__all__ = [
    "ResultCodec",
    "CodecError",
    "VersionMigrationError",
    "encode_result",
    "decode_result",
    "validate_result",
]


class CodecError(Exception):
    """Base exception for codec errors."""

    pass


class VersionMigrationError(CodecError):
    """Raised when version migration fails."""

    pass


@dataclass(frozen=True, slots=True)
class CodecConfig:
    """Configure JSON formatting, validation and migrations.

    Attributes:
        validate_on_encode: Validate objects before encoding by default.
        validate_on_decode: Validate objects after decoding by default.
        canonical_json: Use compact JSON with sorted object keys when true.
        strict_version: Reject versions outside the codec's accepted set
            instead of looking for a migration callback.
        migrations: Callbacks indexed by source and target schema identifiers.
            Each callback returns an object declaring the target version.
    """

    validate_on_encode: bool = True
    validate_on_decode: bool = True
    canonical_json: bool = True
    strict_version: bool = False  # If True, reject unknown versions

    # Version migration callbacks, keyed ``migrations[from_version]``
    # ``[to_version]`` — each value is a callable taking the decoded
    # dict and returning the migrated dict, which MUST declare the
    # target version in its ``schema`` field (the codec never relabels
    # an artifact itself). A legacy version with no callback registered
    # fails loudly on decode; see :func:`_migrate_result`.
    migrations: dict[str, dict[str, callable]] = None  # type: ignore[assignment]

    def __post_init__(self):
        if self.migrations is None:
            object.__setattr__(self, "migrations", {})


# Default configuration
DEFAULT_CONFIG = CodecConfig()


# Schema version mapping — the CURRENT version of each format the
# generic validator can validate. The case file is v4 here (v4 is what
# the system produces everywhere else since the U2 not_reproducible
# follow-up: casefile.py seals v4 by default); the remaining v2 formats
# stay v2 (v2 is what the system produces everywhere else: report.py,
# trust.py); the trust map is v3 (v3 is what derive_trust_map produces
# now); the enterprise-policy schema is unversioned, so its entry is
# ``None`` — the codec stamps no version it does not have. The codec
# must not maintain a parallel v1 dialect of a current format:
# previously this map was v1-only, so decoding a current v2 artifact
# silently relabelled it v1. Legacy v1/v2/v3 artifacts still decode
# (with a migration callback, or via the accepted set); they keep
# their label — see decode().
#
# Deliberately NOT listed (W5 item 5): drift-report, calibration,
# threshold-selection, bundle-manifest. Those formats have no packaged
# JSON Schema, so the generic validator cannot validate them and the
# codec refuses to transport them — advertising them here used to
# stamp versions nobody could check.
_SCHEMA_VERSIONS: dict[str, str | None] = {
    "forensic-bundle": "textforensics.forensic-bundle/v2",
    "detector-result": "textforensics.detector-result/v2",
    "case-file": "textforensics.case-file/v4",
    "trust-map": "textforensics.trust-map/v3",
    "enterprise-policy": None,
}

# Names whose versions are all live simultaneously (W3: C23).  The
# trust map is the one format the codec must transport in every
# registry-supported version (v1/v2/v3 all appear inside bundles under
# the accepted pair table), so its accepted set comes from the schema
# registry.  Every other name keeps the single-current-version
# strictness pinned by tests/test_result_codec.py,
# tests/test_verify_consolidation.py, tests/test_mcp_tools_new.py and
# the W2 mutation kill grid: strict mode refuses any version other
# than the current one.
_MULTI_VERSION_NAMES = frozenset({"trust-map"})


def _accepted_versions(schema_name: str) -> frozenset[str]:
    """Read the versions the codec accepts without migration.

    Args:
        schema_name: Codec format name.

    Returns:
        Versions from the schema registry for multi-version formats,
        or the codec's current version. An unversioned format gives
        an empty set.
    """
    current = _SCHEMA_VERSIONS.get(schema_name)
    if schema_name in _MULTI_VERSION_NAMES:
        try:
            from .schema import supported_versions

            registered = supported_versions(schema_name)
        except ValueError:
            registered = frozenset()
        if registered:
            return registered
    return frozenset({current}) if current else frozenset()


def _extract_schema_version(data: dict[str, Any]) -> str | None:
    """Read the recorded schema version.

    Args:
        data: Decoded result dictionary.

    Returns:
        The recorded nonblank version, or None for a missing or null field.

    Raises:
        VersionMigrationError: The version field has an invalid type or
            contains only whitespace.
    """
    version = data.get("schema")
    if version is not None and (not isinstance(version, str) or not version.strip()):
        raise VersionMigrationError("The schema version must be a nonblank string.")
    return version


def _migrate_result(
    data: dict[str, Any],
    from_version: str,
    to_version: str,
    migrations: dict[str, dict[str, callable]] | None = None,
) -> dict[str, Any]:
    """Run a configured migration for a decoded result.

    Args:
        data: Decoded result dictionary. The callback receives a shallow copy.
        from_version: Version recorded in the input.
        to_version: Required version of the migrated result.
        migrations: Optional callbacks indexed by source and target version.

    Returns:
        The original object when both versions match, or the object
        produced by the registered callback.

    Raises:
        VersionMigrationError: A callback is missing or failed, or the
            returned object does not declare the required version.
    """
    if from_version == to_version:
        return data
    callback = (migrations or {}).get(from_version, {}).get(to_version)
    if callback is None:
        raise VersionMigrationError(
            f"No migration path from {from_version} to {to_version}: no "
            "migration callback is registered in CodecConfig.migrations. "
            "Refusing to return the data unchanged."
        )
    try:
        migrated = callback(dict(data))
    except VersionMigrationError:
        raise
    except Exception as exc:
        raise VersionMigrationError(
            f"Migration from {from_version} to {to_version} failed: {exc}"
        ) from exc
    if not isinstance(migrated, dict):
        raise VersionMigrationError(
            f"Migration from {from_version} to {to_version} did not produce an object."
        )
    if migrated.get("schema") != to_version:
        raise VersionMigrationError(
            f"Migration from {from_version} to {to_version} did not produce "
            f"the target version: got {migrated.get('schema')!r}. The codec "
            "does not silently relabel artifacts."
        )
    return migrated


class ResultCodec:
    """Codec for encoding/decoding forensic results with schema validation."""

    def __init__(self, config: CodecConfig | None = None):
        """Set the options shared by the codec operations.

        Args:
            config: Overrides for the default formatting, validation, and
                migration options.
        """
        self.config = config or DEFAULT_CONFIG

    @staticmethod
    def _require_known_schema(schema_name: str) -> None:
        """Check the codec's transport format name.

        Args:
            schema_name: Name to look up in the codec version map.

        Raises:
            CodecError: The codec cannot transport the requested format.
        """
        if schema_name not in _SCHEMA_VERSIONS:
            raise CodecError(
                f"Unknown schema name {schema_name!r}. Available: "
                f"{', '.join(sorted(_SCHEMA_VERSIONS))}. The codec only "
                "transports formats with a packaged JSON Schema."
            )

    def _prepare_for_encode(
        self,
        data: dict[str, Any],
        schema_name: str,
        *,
        validate: bool | None = None,
    ) -> dict[str, Any]:
        """Check and prepare the result before producing encoded bytes.

        Args:
            data: Result dictionary to encode.
            schema_name: Codec format name.
            validate: Override the encoder's structural check.

        Returns:
            The data, with a missing version stamped on a shallow copy.

        Raises:
            CodecError: The format, numeric values, or structure failed
                the selected checks.
        """
        self._require_known_schema(schema_name)
        if validate is None:
            validate = self.config.validate_on_encode

        # S22: nonfinite numerics are rejected at the transport
        # boundary, before schema validation and before serialisation
        # — a NaN is never valid JSON content, whatever the schema
        # says about the surrounding object.
        try:
            reject_nonfinite_value(data, "result")
        except ValueError as exc:
            raise CodecError(f"Non-finite numeric value: {exc}") from exc

        _extract_schema_version(data)

        # Add schema version if not present (before validation).
        # Unversioned formats (enterprise-policy: None) get no stamp:
        # their schema forbids the property.
        current_version = _SCHEMA_VERSIONS[schema_name]
        if "schema" not in data and current_version is not None:
            data = dict(data)
            data["schema"] = current_version

        if validate:
            errors = self._validate(data, schema_name, check_finite=False)
            if errors:
                raise CodecError(f"Validation failed: {'; '.join(errors)}")
        return data

    def encode(
        self,
        data: dict[str, Any],
        schema_name: str,
        *,
        validate: bool | None = None,
    ) -> bytes:
        """Encode a result as UTF-8 JSON.

        Args:
            data: Result dictionary to encode.
            schema_name: Codec format name, such as ``"forensic-bundle"``.
            validate: Override the encoder's default schema validation.

        Returns:
            JSON bytes in the selected compact sorted-key or default format.

        Raises:
            CodecError: The schema, version, or result cannot be encoded.
        """
        prepared = self._prepare_for_encode(data, schema_name, validate=validate)
        try:
            if self.config.canonical_json:
                return json.dumps(
                    prepared,
                    allow_nan=False,
                    ensure_ascii=False,
                    sort_keys=True,
                    separators=(",", ":"),
                ).encode("utf-8")
            else:
                return json.dumps(prepared, allow_nan=False, ensure_ascii=False).encode("utf-8")
        except ValueError as exc:
            raise CodecError(f"Non-finite numeric value: {exc}") from exc

    def iter_encode(
        self,
        data: dict[str, Any],
        schema_name: str,
        *,
        validate: bool | None = None,
        chunk_size: int = 65536,
    ) -> Iterator[bytes]:
        """Prepare an iterator over UTF-8 JSON chunks.

        Schema validation and version checks run before the iterator is
        returned. The JSON encoder can build individual string tokens in
        memory before their encoded bytes are returned in smaller pieces.

        Args:
            data: Result dictionary to encode.
            schema_name: Codec format name.
            validate: Override the encoder's default schema validation.
            chunk_size: Positive maximum size of each returned byte chunk.

        Returns:
            An iterator over the encoding in output order.

        Raises:
            CodecError: The chunk size, schema, version, or result is invalid.
        """
        if not isinstance(chunk_size, int) or isinstance(chunk_size, bool) or chunk_size <= 0:
            raise CodecError(f"chunk_size must be a positive integer, got {chunk_size!r}.")
        prepared = self._prepare_for_encode(data, schema_name, validate=validate)
        return self._iter_encode_chunks(prepared, chunk_size=chunk_size)

    def _iter_encode_chunks(self, data: dict[str, Any], *, chunk_size: int) -> Iterator[bytes]:
        """Incrementally serialize ``data`` into ``chunk_size``-bounded chunks."""
        if self.config.canonical_json:
            encoder = json.JSONEncoder(
                ensure_ascii=False,
                sort_keys=True,
                separators=(",", ":"),
                allow_nan=False,
            )
        else:
            encoder = json.JSONEncoder(ensure_ascii=False, allow_nan=False)
        incremental = codecs.getincrementalencoder("utf-8")()
        pending = bytearray()
        # A single iterencode piece can be one huge string value; feed
        # the UTF-8 encoder in bounded slices (a character is at most
        # 4 bytes) so no single encode call can blow the chunk bound.
        step = max(1, chunk_size // 4)
        try:
            for piece in encoder.iterencode(data):
                for start in range(0, len(piece), step):
                    pending += incremental.encode(piece[start : start + step])
                    while len(pending) >= chunk_size:
                        yield bytes(pending[:chunk_size])
                        del pending[:chunk_size]
            tail = incremental.encode("", final=True)
        except ValueError as exc:
            raise CodecError(f"Non-finite numeric value: {exc}") from exc
        if tail:
            pending += tail
        while len(pending) >= chunk_size:
            yield bytes(pending[:chunk_size])
            del pending[:chunk_size]
        if pending:
            yield bytes(pending)

    def decode(
        self,
        data: bytes | str,
        schema_name: str,
        *,
        validate: bool | None = None,
    ) -> dict[str, Any]:
        """Decode a UTF-8 JSON result and check its version.

        Args:
            data: UTF-8 bytes or a JSON string containing the result.
            schema_name: Expected codec format.
            validate: Override the decoder's default schema validation.

        Returns:
            The decoded result dictionary.

        Raises:
            CodecError: The input has invalid UTF-8, invalid JSON, or fails
                the selected schema and numeric checks.
            VersionMigrationError: The declared version is malformed, or it
                requires a migration that cannot produce a current result.
        """
        self._require_known_schema(schema_name)
        if validate is None:
            validate = self.config.validate_on_decode

        try:
            if isinstance(data, bytes):
                data = data.decode("utf-8")

            # S22: strict parsing — literal NaN/Infinity tokens and
            # overflowing floats (1e999) are rejected here, before any
            # schema validation. This rejection is transport-level: it
            # applies even when validate=False, because a nonfinite
            # token is never valid JSON.
            result = strict_json_loads(data)
        except ValueError as exc:
            raise CodecError(f"Invalid JSON: {exc}") from exc

        if not isinstance(result, dict):
            raise CodecError("Decoded JSON must be an object")

        # Extract and check schema version.  A found version in the
        # accepted set for this format is kept as-is (no migration, no
        # relabelling): for trust-map that is v1/v2/v3 (W3: C23 — all
        # three appear inside bundles under the accepted pair table),
        # for every other format exactly the current version.  An
        # unaccepted version is refused under strict mode, and migrated
        # via a registered callback otherwise — a migration that cannot
        # run raises VersionMigrationError instead of warning and
        # returning the data unchanged (W5 item 5).
        found_version = _extract_schema_version(result)
        expected_version = _SCHEMA_VERSIONS.get(schema_name)
        accepted_versions = _accepted_versions(schema_name)

        if expected_version and found_version and found_version not in accepted_versions:
            if self.config.strict_version:
                raise VersionMigrationError(
                    f"Schema version mismatch: expected {expected_version}, got {found_version}"
                )
            result = _migrate_result(
                result, found_version, expected_version, self.config.migrations
            )
            try:
                reject_nonfinite_value(result, "result")
            except ValueError as exc:
                prefix = "Validation failed: " if validate else ""
                raise CodecError(f"{prefix}Non-finite numeric value: {exc}") from exc

        if validate:
            errors = self._validate(result, schema_name, check_finite=False)
            if errors:
                raise CodecError(f"Validation failed: {'; '.join(errors)}")

        return result

    def _validate(
        self, data: dict[str, Any], schema_name: str, *, check_finite: bool = True
    ) -> list[str]:
        """Check a result against a named schema.

        Args:
            data: Decoded result object.
            schema_name: Published schema name.
            check_finite: Inspect numeric values when the caller has yet to
                check the object with the strict JSON codec.

        Returns:
            Validation errors, or an empty list when the result passes.
        """
        if check_finite:
            try:
                reject_nonfinite_value(data, "result")
            except ValueError as exc:
                return [f"Non-finite numeric value: {exc}"]
        try:
            return validate(data, schema_name)
        except ValueError as exc:
            return [f"Schema error: {exc}"]
        except RuntimeError as exc:
            return [f"Validation unavailable: {exc}"]

    def encode_file(
        self,
        data: dict[str, Any],
        path: str | Path,
        schema_name: str,
        *,
        validate: bool | None = None,
    ) -> None:
        """Encode a result and publish it with atomic file replacement.

        Args:
            data: Result dictionary to encode.
            path: Destination file.
            schema_name: Codec format name.
            validate: Override the encoder's default schema validation.

        Raises:
            CodecError: The schema, version, or result cannot be encoded.
            OSError: The destination could not be written or replaced.
        """
        encoded = self.encode(data, schema_name, validate=validate)
        atomic_write_bytes(path, encoded)

    def decode_file(
        self,
        path: str | Path,
        schema_name: str,
        *,
        validate: bool | None = None,
    ) -> dict[str, Any]:
        """Read and decode a UTF-8 JSON artifact.

        Args:
            path: Existing result file to read.
            schema_name: Expected codec format.
            validate: Override the decoder's default schema validation.

        Returns:
            The decoded result dictionary.

        Raises:
            OSError: The source file could not be read.
            CodecError: The payload cannot be decoded or validated.
        """
        data = Path(path).read_bytes()
        return self.decode(data, schema_name, validate=validate)

    def stream_encode(
        self,
        data: dict[str, Any],
        schema_name: str,
        *,
        validate: bool | None = None,
        chunk_size: int = 65536,
    ) -> io.RawIOBase:
        """Expose the JSON encoding as a readable binary stream.

        Args:
            data: Result dictionary to encode.
            schema_name: Codec format name.
            validate: Override the encoder's default schema validation.
            chunk_size: Positive maximum size of the underlying byte chunks.

        Returns:
            A stream supporting sized reads and ``readinto``. An unsized
            read consumes and returns all remaining bytes.

        Raises:
            CodecError: The chunk size, schema, version, or result is invalid.
        """
        chunks = self.iter_encode(data, schema_name, validate=validate, chunk_size=chunk_size)
        return _ChunkedReader(chunks)


class _ChunkedReader(io.RawIOBase):
    """A readable binary stream backed by a bounded-chunk iterator.

    Pulls from the iterator as the caller reads. An unbounded read
    assembles all remaining chunks.
    """

    def __init__(self, chunks: Iterator[bytes]):
        super().__init__()
        self._chunks = iter(chunks)
        self._pending = b""
        self._exhausted = False

    def readable(self) -> bool:
        return True

    def _fill(self) -> None:
        if self._pending or self._exhausted:
            return
        try:
            self._pending = next(self._chunks)
        except StopIteration:
            self._exhausted = True

    def readinto(self, buffer: bytearray | memoryview) -> int | None:
        if len(buffer) == 0:
            return 0
        self._fill()
        if not self._pending:
            return 0
        take = self._pending[: len(buffer)]
        buffer[: len(take)] = take
        self._pending = self._pending[len(take) :]
        return len(take)

    def read(self, size: int = -1) -> bytes:
        if size is None or size < 0:
            parts = []
            if self._pending:
                parts.append(self._pending)
                self._pending = b""
            parts.extend(self._chunks)
            self._exhausted = True
            return b"".join(parts)
        if size == 0:
            return b""
        out = bytearray()
        while len(out) < size:
            if not self._pending:
                self._fill()
                if not self._pending:
                    break
            take = self._pending[: size - len(out)]
            out += take
            self._pending = self._pending[len(take) :]
        return bytes(out)


# Convenience functions for common operations


def encode_result(
    data: dict[str, Any],
    schema_name: str,
    *,
    config: CodecConfig | None = None,
) -> bytes:
    """Encode a result using the supplied or default codec configuration.

    Args:
        data: Result dictionary to encode.
        schema_name: Codec format name.
        config: Optional formatting, validation, and migration options.

    Returns:
        UTF-8 JSON bytes.

    Raises:
        CodecError: The schema, version, or result cannot be encoded.
    """
    codec = ResultCodec(config)
    return codec.encode(data, schema_name)


def decode_result(
    data: bytes | str,
    schema_name: str,
    *,
    config: CodecConfig | None = None,
) -> dict[str, Any]:
    """Decode a result using the supplied or default codec configuration.

    Args:
        data: UTF-8 bytes or a JSON string containing the result.
        schema_name: Expected codec format.
        config: Optional formatting, validation, and migration options.

    Returns:
        The decoded result dictionary.

    Raises:
        CodecError: The payload cannot be decoded or validated.
    """
    codec = ResultCodec(config)
    return codec.decode(data, schema_name)


def validate_result(
    data: dict[str, Any],
    schema_name: str,
) -> list[str]:
    """Check a result object against its named packaged schema.

    Args:
        data: Result dictionary to validate.
        schema_name: Published schema name.

    Returns:
        Errors from the schema and numeric checks, or an empty list when
        the result passes. An unavailable validator is reported as an error.
    """
    codec = ResultCodec()
    return codec._validate(data, schema_name)
