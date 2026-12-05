"""Frozen corpus manifests and input files for the drift observatory.

A corpus version fixes its cohort. Each item records the SHA-256 of
its original UTF-8 text, and its item ID includes the slice and a
digest prefix. The v1 manifest fingerprints the sorted item list.
V2 also fingerprints a dataset-scoped source-document group map
with explicit null values for unknown document identity.

The local corpus file holds text and source metadata. The separate
holdback file holds ground-truth labels, including null for mixed-origin
items. Slice membership can reveal coarse origin. The CLI verifies both
files against their recorded digests, then the run joins labels to
observations after scoring. Portable results identify the corpus by its
fingerprint and the digest of the manifest used for the run.

The builder draws from the documented, use-restricted data sources and
checks local validation samples for exact text overlap. Only the v1
manifest is tracked in the repository. See ``docs/probe-corpus/README.md``
for the frozen cohort, data restrictions, and grouped build procedure.
The observatory's monitoring and alert rules live in ``probe_runs.py``.
"""

from __future__ import annotations

import hashlib
import json
import re
import unicodedata
from collections import Counter, defaultdict
from collections.abc import Iterable, Iterator
from copy import deepcopy
from dataclasses import dataclass
from datetime import datetime, timedelta
from itertools import combinations
from pathlib import Path
from typing import Any

from textforensics.datasets import default_cache_dir

from .atomic_io import atomic_write_text
from .probe_metrics import reject_nonfinite_value, require_integer

PROBE_CORPUS_VERSION = "1.0.0"
GROUPED_PROBE_CORPUS_VERSION = "2.0.0"
_PROBE_CORPUS_FORMAT = "textforensics.probe-corpus/v1"
_GROUPED_PROBE_CORPUS_FORMAT = "textforensics.probe-corpus/v2"
PROBE_CORPUS_DIR_NAME = "probe-corpus"
CORPUS_FILE_NAME = "corpus.jsonl"
HOLDBACK_FILE_NAME = "holdback.jsonl"
MANIFEST_FILE_NAME = "manifest.json"
VIEWER_SOURCE_INPUT_FORMAT = "viewer-jsonl"
DATASET_FILE_SOURCE_INPUT_FORMAT = "dataset-file"

# The 8 slices shipped in v1.0.0, in manifest order. The ninth
# prescribed slice (human-non-native/esl) is cut — see the module
# docstring. Slice names are stable identifiers; never rename one.
SLICES: tuple[str, ...] = (
    "human-native",
    "human-short",
    "ai-current-generator",
    "ai-legacy-generator",
    "ai-paraphrased",
    "ai-humanized",
    "mixed-origin",
    "benign-transformed",
)

# Per-slice minimum for drift-signal purposes (research §7.6).
MIN_SLICE_N = 50
# Per-slice minimum before any human-FPR claim on that slice.
MIN_SLICE_N_FOR_FPR_CLAIM = 100

# Current-generator list, dated. Source: DetectRL-X Binary file
# (models verified live 2026-11-07). Re-checked monthly via the U3
# cadence; this list going stale is a known failure mode, not a
# surprise.
CURRENT_GENERATORS_AS_OF = "2026-11-07"
CURRENT_GENERATORS: tuple[str, ...] = (
    "deepseek-v3",
    "gemini-2.5-flash",
    "gpt-4o",
    "qwen-max",
)

# Benign transforms for the benign-transformed slice. Each is a
# formatting-only change: it must never alter word count or meaning.
# The builder rotates this order for each selected item. It takes the
# first transform that changes the bytes, preserves the word count, and
# yields a usable new item. The manifest names the applied transform
# and retains the original item's digest.
BENIGN_TRANSFORMS: tuple[str, ...] = (
    "whitespace_collapse",
    "linebreak_normalise",
    "quote_straighten",
    "nfkc_normalise",
    "trailing_strip",
    "double_space_after_period",
    "apostrophe_curly",
    "ellipsis_unicode",
    "em_dash",
    "trailing_newline",
)

_HEX_DIGITS = frozenset("0123456789abcdef")


def _is_lower_hex(value: Any, *, length: int = 64) -> bool:
    """Check the canonical representation of a recorded hex identifier.

    Args:
        value: Candidate identifier.
        length: Required number of lowercase hexadecimal characters.

    Returns:
        True when the value matches that representation.
    """
    return isinstance(value, str) and len(value) == length and set(value) <= _HEX_DIGITS


def canonical_json(obj: Any) -> str:
    """Serialize an object for reproducible corpus fingerprints.

    Args:
        obj: JSON-compatible Python value.

    Returns:
        Compact ASCII JSON with sorted object keys.

    Raises:
        TypeError: The supplied value cannot be serialized with sorted JSON keys.
        ValueError: A numeric value is nonfinite or a reference is circular.
    """
    return json.dumps(
        obj, sort_keys=True, separators=(",", ":"), ensure_ascii=True, allow_nan=False
    )


def content_sha256(text: str) -> str:
    """Hash an item's UTF-8 text as supplied.

    Args:
        text: Item text in its recorded representation.

    Returns:
        Hexadecimal SHA-256 of the UTF-8 bytes.

    Raises:
        UnicodeError: The supplied text cannot be encoded as UTF-8.
    """
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def word_count(text: str) -> int:
    """Count whitespace-delimited tokens in one item.

    Args:
        text: Item text.

    Returns:
        Number of tokens produced by Python's whitespace split.
    """
    return len(text.split())


def char_count(text: str) -> int:
    """Count Unicode code points in one item.

    Args:
        text: Item text.

    Returns:
        Number of code points in the supplied representation.
    """
    return len(text)


def item_id(slice_name: str, text_hash: str) -> str:
    """Build one stable item identifier.

    Args:
        slice_name: Corpus slice assigned to the item.
        text_hash: Hexadecimal SHA-256 of the item's text bytes.

    Returns:
        A ``pc100-<slice>-<sha16>`` identifier using the first 16 digest
        characters.
    """
    return f"pc100-{slice_name}-{text_hash[:16]}"


def default_probe_corpus_dir(
    *, version: str = PROBE_CORPUS_VERSION, cache_dir: Path | None = None
) -> Path:
    """Locate a local frozen corpus directory.

    Args:
        version: Corpus version used as the directory name.
        cache_dir: Optional cache root containing the probe corpus directory.

    Returns:
        The cache path for the requested version.
    """
    base = cache_dir or default_cache_dir().parent
    return Path(base) / PROBE_CORPUS_DIR_NAME / version


def apply_benign_transform(text: str, name: str) -> str:
    """Apply one of the recorded formatting transformations.

    Args:
        text: Original probe text.
        name: Transformation identifier from ``BENIGN_TRANSFORMS``.

    Returns:
        Transformed text. The corpus builder checks for a byte change and
        unchanged word count before recording an item.

    Raises:
        ValueError: The transformation name is unknown.
    """
    if name == "whitespace_collapse":
        return " ".join(text.split())
    if name == "linebreak_normalise":
        return text.replace("\r\n", "\n").replace("\r", "\n").replace("\n", " ")
    if name == "quote_straighten":
        return (
            text.replace("\u201c", '"')
            .replace("\u201d", '"')
            .replace("\u2018", "'")
            .replace("\u2019", "'")
        )
    if name == "nfkc_normalise":
        return unicodedata.normalize("NFKC", text)
    if name == "trailing_strip":
        return "\n".join(line.rstrip() for line in text.split("\n"))
    if name == "double_space_after_period":
        return re.sub(r"([.!?]) ", r"\1  ", text)
    if name == "apostrophe_curly":
        return text.replace("'", "\u2019")
    if name == "ellipsis_unicode":
        return text.replace("...", "\u2026")
    if name == "em_dash":
        return text.replace(" -- ", " \u2014 ")
    if name == "trailing_newline":
        return text if text.endswith("\n") else text + "\n"
    raise ValueError(f"unknown benign transform: {name!r}")


@dataclass(frozen=True)
class ProbeCorpusItem:
    """One frozen probe-corpus item (metadata only — no label, no text).

    ``text`` itself lives only in the cache corpus file; this record
    carries the content hash so the item is verifiable without the
    text. ``transform_name`` / ``base_content_sha256`` are set only
    for benign-transformed items (the transform applied + the hash of
    the untransformed base text).
    """

    item_id: str
    slice: str
    content_sha256: str
    word_count: int
    char_count: int
    lang: str
    source_dataset: str
    source_config: str
    source_split: str
    source_id: str
    transform_name: str | None = None
    base_content_sha256: str | None = None

    def to_dict(self) -> dict[str, Any]:
        """Serialize the item metadata for a frozen corpus manifest.

        Returns:
            A new dictionary with the item ID, source, counts, digest,
            and optional transformation metadata.
        """
        return {
            "item_id": self.item_id,
            "slice": self.slice,
            "content_sha256": self.content_sha256,
            "word_count": self.word_count,
            "char_count": self.char_count,
            "lang": self.lang,
            "source_dataset": self.source_dataset,
            "source_config": self.source_config,
            "source_split": self.source_split,
            "source_id": self.source_id,
            "transform_name": self.transform_name,
            "base_content_sha256": self.base_content_sha256,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> ProbeCorpusItem:
        """Parse one item from a stored corpus manifest.

        Args:
            data: Item metadata from a frozen manifest object.

        Returns:
            A record with string metadata and integer counts.

        Raises:
            KeyError: Required item metadata is missing.
            ValueError: The item is not an object, a field is unknown, or a
                field has the wrong type.
        """
        if not isinstance(data, dict):
            raise ValueError("probe corpus item must be a JSON object")
        string_fields = (
            "item_id",
            "slice",
            "content_sha256",
            "lang",
            "source_dataset",
            "source_config",
            "source_split",
            "source_id",
        )
        optional_fields = ("transform_name", "base_content_sha256")
        known = {*string_fields, "word_count", "char_count", *optional_fields}
        unknown = set(data) - known
        if unknown:
            raise ValueError(f"probe corpus item has unknown keys: {sorted(unknown)}")
        for field in string_fields:
            if not isinstance(data[field], str):
                raise ValueError(f"probe corpus item {field} must be a string")
        word_count = require_integer(data["word_count"], "probe corpus item word_count")
        char_count = require_integer(data["char_count"], "probe corpus item char_count")
        for field in optional_fields:
            value = data.get(field)
            if value is not None and not isinstance(value, str):
                raise ValueError(f"probe corpus item {field} must be a string or null")
        return cls(
            item_id=data["item_id"],
            slice=data["slice"],
            content_sha256=data["content_sha256"],
            word_count=word_count,
            char_count=char_count,
            lang=data["lang"],
            source_dataset=data["source_dataset"],
            source_config=data["source_config"],
            source_split=data["source_split"],
            source_id=data["source_id"],
            transform_name=data.get("transform_name"),
            base_content_sha256=data.get("base_content_sha256"),
        )


def _fingerprint_ordered_items(
    items: Iterable[ProbeCorpusItem], source_document_groups: dict[str, str | None] | None
) -> str:
    """Fingerprint item metadata in its supplied order.

    Args:
        items: Corpus items already ordered by item ID.
        source_document_groups: V2 source group assignments, or None for v1.

    Returns:
        Lowercase SHA-256 digest of the canonical versioned payload.
    """
    entries = [item.to_dict() for item in items]
    payload = (
        entries
        if source_document_groups is None
        else {
            "format": _GROUPED_PROBE_CORPUS_FORMAT,
            "items": entries,
            "source_document_groups": source_document_groups,
        }
    )
    return hashlib.sha256(canonical_json(payload).encode("utf-8")).hexdigest()


@dataclass(frozen=True)
class ProbeCorpusManifest:
    """The frozen manifest for one probe-corpus version.

    ``items_sha256`` fingerprints the ordered item list. In v2 it
    also binds the source-document group map to the frozen corpus.
    A new corpus version gets a separate manifest. ``holdback_sha256`` is the
    SHA-256 of the holdback file bytes; ``corpus_file_sha256`` the
    SHA-256 of the corpus file bytes. ``sources`` records, per slice,
    the dataset, licence, sampling plan and filter that produced the
    items. V2 sources can also record a digest and an upstream commit
    for the input used by the builder.
    """

    version: str
    created_at_utc: str
    items: tuple[ProbeCorpusItem, ...]
    items_sha256: str
    holdback_sha256: str
    corpus_file_sha256: str
    sources: dict[str, Any]
    current_generators: dict[str, Any]
    notes: tuple[str, ...] = ()
    source_document_groups: dict[str, str | None] | None = None

    def __post_init__(self) -> None:
        object.__setattr__(self, "sources", deepcopy(self.sources))
        object.__setattr__(self, "current_generators", deepcopy(self.current_generators))
        if self.source_document_groups is not None:
            if not isinstance(self.source_document_groups, dict):
                raise ValueError("source_document_groups must be an object.")
            object.__setattr__(self, "source_document_groups", self.source_document_groups.copy())

    def compute_items_sha256(self) -> str:
        """Recompute the freeze fingerprint from item and grouping metadata.

        Returns:
            Lowercase SHA-256 digest of the canonical versioned payload.

        Raises:
            ValueError: A fingerprint value cannot be encoded as finite JSON.
        """
        return _fingerprint_ordered_items(
            sorted(self.items, key=lambda item: item.item_id), self.source_document_groups
        )

    def slice_counts(self) -> dict[str, int]:
        """Count the items belonging to each corpus slice.

        Returns:
            Counts by slice name, including zero for empty configured slices.
        """
        counts = {name: 0 for name in SLICES}
        for item in self.items:
            counts[item.slice] = counts.get(item.slice, 0) + 1
        return counts

    def to_dict(self) -> dict[str, Any]:
        """Serialize the manifest with its canonical item order.

        Returns:
            A manifest dictionary with independent provenance metadata.
        """
        grouped = self.source_document_groups is not None
        payload = {
            "version": self.version,
            "created_at_utc": self.created_at_utc,
            "format": _GROUPED_PROBE_CORPUS_FORMAT if grouped else _PROBE_CORPUS_FORMAT,
            "items": [item.to_dict() for item in sorted(self.items, key=lambda i: i.item_id)],
            "items_sha256": self.items_sha256,
            "holdback_sha256": self.holdback_sha256,
            "corpus_file_sha256": self.corpus_file_sha256,
            "sources": deepcopy(self.sources),
            "current_generators": deepcopy(self.current_generators),
            "notes": list(self.notes),
        }
        if self.source_document_groups is not None:
            payload["source_document_groups"] = self.source_document_groups.copy()
        return payload

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> ProbeCorpusManifest:
        """Load a stored corpus manifest.

        Args:
            data: Manifest fields, items, and provenance metadata.

        Returns:
            A manifest ordered by item ID with independent provenance.

        Raises:
            KeyError: Required manifest or item metadata is missing.
            ValueError: The manifest object, format, field name, field type,
                or nested numeric value is invalid.
        """
        if not isinstance(data, dict):
            raise ValueError("probe corpus manifest must be a JSON object")
        string_fields = (
            "version",
            "created_at_utc",
            "items_sha256",
            "holdback_sha256",
            "corpus_file_sha256",
        )
        object_fields = ("sources", "current_generators")
        known = {*string_fields, *object_fields, "format", "items", "notes"}
        schema = data.get("format")
        if schema == _GROUPED_PROBE_CORPUS_FORMAT:
            known.add("source_document_groups")
            groups = data.get("source_document_groups")
            if not isinstance(groups, dict):
                raise ValueError("A v2 probe corpus requires a source_document_groups object.")
        else:
            groups = None
        unknown = set(data) - known
        if unknown:
            raise ValueError(f"probe corpus manifest has unknown keys: {sorted(unknown)}")
        if schema not in (_PROBE_CORPUS_FORMAT, _GROUPED_PROBE_CORPUS_FORMAT):
            raise ValueError(f"unsupported probe corpus format: {data.get('format')!r}")
        for field in string_fields:
            if not isinstance(data[field], str):
                raise ValueError(f"probe corpus manifest {field} must be a string")
        for field in object_fields:
            if not isinstance(data[field], dict):
                raise ValueError(f"probe corpus manifest {field} must be an object")
        raw_items = data["items"]
        if not isinstance(raw_items, (list, tuple)):
            raise ValueError("probe corpus manifest items must be an array")
        notes = data.get("notes", ())
        if not isinstance(notes, (list, tuple)):
            raise ValueError("probe corpus notes must be an array of strings")
        for index, note in enumerate(notes):
            if not isinstance(note, str):
                raise ValueError(f"probe corpus notes[{index}] must be a string")
        # Canonical order is sorted by item_id (what to_dict writes);
        # restore it so a round trip is exact.
        items = sorted(
            (ProbeCorpusItem.from_dict(item) for item in raw_items),
            key=lambda item: item.item_id,
        )
        reject_nonfinite_value(data, "probe corpus manifest")
        return cls(
            version=data["version"],
            created_at_utc=data["created_at_utc"],
            items=tuple(items),
            items_sha256=data["items_sha256"],
            holdback_sha256=data["holdback_sha256"],
            corpus_file_sha256=data["corpus_file_sha256"],
            sources=dict(data["sources"]),
            current_generators=dict(data["current_generators"]),
            notes=tuple(notes),
            source_document_groups=groups,
        )


def build_manifest(
    *,
    items: list[ProbeCorpusItem],
    created_at_utc: str,
    holdback_sha256: str,
    corpus_file_sha256: str,
    sources: dict[str, Any],
    current_generators: dict[str, Any],
    notes: list[str],
    version: str = PROBE_CORPUS_VERSION,
    source_document_groups: dict[str, str | None] | None = None,
) -> ProbeCorpusManifest:
    """Assemble a corpus manifest with its version-specific fingerprint.

    Args:
        items: Metadata for each member of the frozen corpus.
        created_at_utc: Timestamp recorded for this build.
        holdback_sha256: Digest of the exact holdback file bytes.
        corpus_file_sha256: Digest of the exact corpus file bytes.
        sources: Dataset provenance and sampling details keyed by slice.
        current_generators: Recorded generator selection for the build.
        notes: Coverage or construction notes to retain.
        version: Frozen corpus version identifier.
        source_document_groups: V2 mapping from every item ID to a scoped
            group digest or None for unknown group identity.

    Returns:
        A manifest ordered by item ID with the computed fingerprint and
        independent copies of the supplied provenance metadata.

    Raises:
        ValueError: Source groups are supplied in a format other than a
            dictionary, or a fingerprint value is nonfinite.
    """
    ordered_items = tuple(sorted(items, key=lambda item: item.item_id))
    return ProbeCorpusManifest(
        version=version,
        created_at_utc=created_at_utc,
        items=ordered_items,
        items_sha256=_fingerprint_ordered_items(ordered_items, source_document_groups),
        holdback_sha256=holdback_sha256,
        corpus_file_sha256=corpus_file_sha256,
        sources=sources,
        current_generators=current_generators,
        notes=tuple(notes),
        source_document_groups=source_document_groups,
    )


def _verify_source_inputs(manifest: ProbeCorpusManifest) -> list[str]:
    """Check the shape and slice assignments of optional v2 source records.

    Args:
        manifest: Grouped corpus metadata and selected items.

    Returns:
        Diagnostics for invalid source input records or item assignments.
    """
    locations: dict[str, set[tuple[str, str, str]]] = {}
    for item in manifest.items:
        locations.setdefault(item.slice, set()).add(
            (item.source_dataset, item.source_config, item.source_split)
        )
    problems: list[str] = []
    for slice_name, source in manifest.sources.items():
        if not isinstance(source, dict) or "source_input" not in source:
            continue
        prefix = f"slice {slice_name!r} source_input"
        receipt = source["source_input"]
        if (
            not isinstance(receipt, dict)
            or not {"format", "sha256", "upstream_revision"} <= receipt.keys()
        ):
            problems.append(f"{prefix} requires format, sha256, and upstream_revision")
            continue
        if receipt["format"] not in (VIEWER_SOURCE_INPUT_FORMAT, DATASET_FILE_SOURCE_INPUT_FORMAT):
            problems.append(f"{prefix} has an unsupported format")
        digest = receipt["sha256"]
        if not _is_lower_hex(digest):
            problems.append(f"{prefix} sha256 must be a 64-char lowercase hex digest")
        revision = receipt["upstream_revision"]
        if revision is not None and not _is_lower_hex(revision, length=40):
            problems.append(
                f"{prefix} upstream_revision must be null or a full lowercase commit ID"
            )
        location = (source.get("dataset"), source.get("config"), source.get("split"))
        if not all(isinstance(part, str) and part.strip() for part in location):
            problems.append(f"{prefix} requires non-empty dataset, config, and split fields")
        elif locations.get(slice_name) != {location}:
            problems.append(f"{prefix} source does not match the slice's items")
    return problems


def verify_manifest(manifest: ProbeCorpusManifest) -> list[str]:
    """Check a manifest without opening its original corpus files.

    Args:
        manifest: Frozen corpus metadata to validate.

    Returns:
        Problems with version, creation time, fingerprints, slice counts,
        item metadata, provenance numbers, or v2 source input records. An
        empty list means the manifest passes.
    """
    problems: list[str] = []
    groups = manifest.source_document_groups
    expected_version = PROBE_CORPUS_VERSION if groups is None else GROUPED_PROBE_CORPUS_VERSION
    if manifest.version != expected_version:
        problems.append(f"version {manifest.version!r} != {expected_version!r}")
    try:
        created_at = datetime.fromisoformat(manifest.created_at_utc)
    except (TypeError, ValueError):
        problems.append("created_at_utc is not a valid ISO-8601 timestamp")
    else:
        if created_at.utcoffset() != timedelta(0):
            problems.append("created_at_utc must carry a zero UTC offset")
    for name, metadata in (
        ("sources", manifest.sources),
        ("current_generators", manifest.current_generators),
    ):
        try:
            reject_nonfinite_value(metadata, name)
        except ValueError as exc:
            problems.append(str(exc))
    try:
        computed_fingerprint = manifest.compute_items_sha256()
    except ValueError as exc:
        problems.append(f"items_sha256 cannot be computed: {exc}")
    else:
        if manifest.items_sha256 != computed_fingerprint:
            payload_name = "the item list" if groups is None else "the items and group assignments"
            problems.append(
                f"items_sha256 does not match {payload_name} (manifest tampered or stale)"
            )
    for name, digest in (
        ("holdback_sha256", manifest.holdback_sha256),
        ("corpus_file_sha256", manifest.corpus_file_sha256),
        ("items_sha256", manifest.items_sha256),
    ):
        if not _is_lower_hex(digest):
            problems.append(f"{name} is not a 64-char lowercase hex SHA-256")
    counts = manifest.slice_counts()
    for name in SLICES:
        if counts[name] < MIN_SLICE_N:
            problems.append(f"slice {name!r} has {counts[name]} items, below minimum {MIN_SLICE_N}")
    seen: set[str] = set()
    for item in manifest.items:
        if item.item_id in seen:
            problems.append(f"duplicate item_id: {item.item_id}")
        seen.add(item.item_id)
        if item.slice not in SLICES:
            problems.append(f"item {item.item_id} has unknown slice {item.slice!r}")
        if not _is_lower_hex(item.content_sha256):
            problems.append(f"item {item.item_id} has a malformed content_sha256")
        if type(item.word_count) is not int or type(item.char_count) is not int:
            problems.append(f"item {item.item_id} counts must be integers")
        elif item.word_count <= 0 or item.char_count <= 0:
            problems.append(f"item {item.item_id} has a non-positive count")
        elif item.word_count > item.char_count:
            problems.append(f"item {item.item_id} word_count exceeds char_count")
        if item.transform_name is None and item.base_content_sha256 is not None:
            problems.append(f"item {item.item_id} has a base hash but no transform")
        if item.transform_name is not None:
            if item.transform_name not in BENIGN_TRANSFORMS:
                problems.append(
                    f"item {item.item_id} has unknown transform {item.transform_name!r}"
                )
            if item.base_content_sha256 is None:
                problems.append(f"item {item.item_id} has a transform but no base hash")
            elif not _is_lower_hex(item.base_content_sha256):
                problems.append(f"item {item.item_id} has a malformed base_content_sha256")
            elif item.base_content_sha256 == item.content_sha256:
                problems.append(f"item {item.item_id} base_content_sha256 equals content_sha256")
        expected_id = item_id(item.slice, item.content_sha256)
        if item.item_id != expected_id:
            problems.append(
                f"item {item.item_id} does not match its content-addressed id {expected_id}"
            )
    if groups is not None:
        if set(groups) != seen:
            problems.append("source_document_groups must cover the manifest items exactly")
        for item_key, digest in groups.items():
            if digest is not None and not _is_lower_hex(digest):
                problems.append(f"item {item_key} has an invalid source-document group digest")
        problems.extend(_verify_source_inputs(manifest))
    return problems


def _group_coverage(total: int, group_counts: Counter[str]) -> dict[str, Any]:
    """Summarize the known group sizes and unassigned items in a cohort.

    Args:
        total: Number of items in the cohort.
        group_counts: Item counts keyed by known source group digest.

    Returns:
        Item and group counts with a histogram keyed by group size.
    """
    known = sum(group_counts.values())
    sizes = Counter(group_counts.values())
    return {
        "items": total,
        "known_group_items": known,
        "unknown_group_items": total - known,
        "known_groups": len(group_counts),
        "group_size_histogram": {str(size): sizes[size] for size in sorted(sizes)},
    }


def audit_source_groups(manifest: ProbeCorpusManifest) -> dict[str, Any]:
    """Measure the source-group coverage declared by a frozen manifest.

    Args:
        manifest: Frozen corpus metadata to verify and summarize.

    Returns:
        A JSON-compatible audit of corpus and slice coverage, group sizes,
        and counts of known groups shared across slices. V1 items are all
        counted as unassigned. Individual group digests are omitted.

    Raises:
        ValueError: The manifest fails verification.
    """
    problems = verify_manifest(manifest)
    if problems:
        raise ValueError("Probe corpus validation failed.\n" + "\n".join(problems))

    assignments = manifest.source_document_groups or {}
    totals: Counter[str] = Counter()
    all_groups: Counter[str] = Counter()
    by_slice: dict[str, Counter[str]] = {name: Counter() for name in SLICES}
    for item in manifest.items:
        totals[item.slice] += 1
        group = assignments.get(item.item_id)
        if group is not None:
            all_groups[group] += 1
            by_slice[item.slice][group] += 1

    group_slices: dict[str, list[str]] = defaultdict(list)
    for name, counts in by_slice.items():
        for group in counts:
            group_slices[group].append(name)
    paired_slices: Counter[tuple[str, str]] = Counter()
    cross_slice_groups = 0
    for names in group_slices.values():
        if len(names) > 1:
            cross_slice_groups += 1
            paired_slices.update(combinations(names, 2))

    return {
        "schema": "textforensics.probe-group-audit/v1",
        "corpus_version": manifest.version,
        "corpus_fingerprint": manifest.items_sha256,
        "group_assignments_declared": manifest.source_document_groups is not None,
        "overall": _group_coverage(len(manifest.items), all_groups),
        "slices": {name: _group_coverage(totals[name], by_slice[name]) for name in SLICES},
        "cross_slice_groups": cross_slice_groups,
        "slice_overlaps": [
            {"slices": [left, right], "known_groups": count}
            for (left, right), count in sorted(paired_slices.items())
        ],
    }


def _read_probe_file(path: Path, expected_sha256: str | None, kind: str) -> str:
    """Read and optionally check the exact bytes of a probe input.

    Args:
        path: Local file containing UTF-8 records.
        expected_sha256: Expected byte digest, or None to skip the comparison.
        kind: Input role included in a digest mismatch diagnostic.

    Returns:
        Decoded file contents with original line endings.

    Raises:
        OSError: The file could not be read.
        ValueError: Its digest differs or its bytes are invalid UTF-8.
    """
    data = Path(path).read_bytes()
    if expected_sha256 is not None and hashlib.sha256(data).hexdigest() != expected_sha256:
        raise ValueError(f"{kind} file SHA-256 does not match the manifest")
    return data.decode("utf-8")


def load_corpus_texts(corpus_path: Path, *, expected_sha256: str | None = None) -> dict[str, str]:
    """Load scoring text from the probe corpus file.

    Args:
        corpus_path: UTF-8 JSONL corpus path.
        expected_sha256: Optional manifest digest to check on the bytes
            used to read the records.

    Returns:
        Exact text keyed by probe item ID.

    Raises:
        OSError: The corpus file could not be read.
        ValueError: The bytes or records are invalid, including a digest
            mismatch or duplicate item ID.
        KeyError: A row omits its item ID or text.
    """
    return _parse_corpus_texts(_read_probe_file(corpus_path, expected_sha256, "corpus"))


def _parse_corpus_texts(document: str) -> dict[str, str]:
    """Parse LF-delimited JSON records and keep Unicode separators in the text.

    Args:
        document: Decoded corpus JSONL, with LF or CRLF record endings.

    Returns:
        Exact text keyed by probe item ID.
    """
    texts: dict[str, str] = {}
    for item, record in _probe_records(document):
        if item in texts:
            raise ValueError(f"corpus file has duplicate item_id: {item}")
        value = record["text"]
        if not isinstance(value, str):
            raise ValueError(f"corpus entry {item} requires string text")
        texts[item] = value
    return texts


def load_holdback(
    holdback_path: Path, *, expected_sha256: str | None = None
) -> dict[str, dict[str, Any]]:
    """Load observation labels for evaluation after scoring.

    Args:
        holdback_path: UTF-8 JSONL file containing labels and metadata.
        expected_sha256: Optional manifest digest to check on the bytes
            used to read the records.

    Returns:
        Entries keyed by item ID. A ``None`` label marks a mixed-origin
        item without a binary label.

    Raises:
        OSError: The holdback file could not be read.
        ValueError: The bytes or records are invalid, including a digest
            mismatch, duplicate item ID, or unsupported label.
        KeyError: A row omits its item ID or label.
    """
    return _parse_holdback(_read_probe_file(holdback_path, expected_sha256, "holdback"))


def _parse_holdback(document: str) -> dict[str, dict[str, Any]]:
    """Parse holdback labels and their accompanying metadata.

    Args:
        document: Decoded holdback JSONL, with LF or CRLF record endings.

    Returns:
        Holdback records keyed by probe item ID.
    """
    labels: dict[str, dict[str, Any]] = {}
    for item, record in _probe_records(document):
        if item in labels:
            raise ValueError(f"holdback file has duplicate item_id: {item}")
        label = record["label"]
        if label is not None and (type(label) is not int or label not in (0, 1)):
            raise ValueError(f"holdback entry {item} has bad label {label!r}")
        labels[item] = record
    return labels


def _probe_records(document: str) -> Iterator[tuple[str, dict[str, Any]]]:
    """Read probe rows with string IDs from newline-delimited JSON.

    Args:
        document: UTF-8-decoded JSONL with LF or CRLF record endings.

    Yields:
        Each item ID with its original record, in file order.

    Raises:
        KeyError: A record has no item ID.
        ValueError: A record is malformed, has an invalid item ID, or contains
            nonfinite metadata.
    """
    for number, line in enumerate(document.split("\n"), start=1):
        if not line.strip():
            continue
        record = json.loads(line)
        if not isinstance(record, dict):
            raise ValueError(f"line {number} requires a JSON object")
        item = record["item_id"]
        if not isinstance(item, str) or not item.strip():
            raise ValueError(f"line {number} requires a non-empty string item_id")
        reject_nonfinite_value(record, f"line {number}")
        yield item, record


def verify_corpus_files(
    corpus_path: Path, holdback_path: Path, manifest: ProbeCorpusManifest
) -> list[str]:
    """Verify frozen corpus and holdback files against their manifest.

    Args:
        corpus_path: UTF-8 JSONL file containing the recorded texts.
        holdback_path: UTF-8 JSONL file containing the recorded labels.
        manifest: Frozen metadata, file digests, and per-item fingerprints.

    Returns:
        Problems with byte digests, record coverage, or text counts and
        fingerprints. An empty list means the files passed verification.

    Raises:
        OSError: An input file could not be read.
    """
    problems = list(verify_manifest(manifest))
    corpus_bytes = Path(corpus_path).read_bytes()
    if hashlib.sha256(corpus_bytes).hexdigest() != manifest.corpus_file_sha256:
        problems.append("corpus file SHA-256 does not match the manifest")
    holdback_bytes = Path(holdback_path).read_bytes()
    if hashlib.sha256(holdback_bytes).hexdigest() != manifest.holdback_sha256:
        problems.append("holdback file SHA-256 does not match the manifest")
    try:
        texts = _parse_corpus_texts(corpus_bytes.decode("utf-8"))
    except (ValueError, KeyError) as exc:
        return problems + [f"corpus file unreadable: {exc}"]
    try:
        labels = _parse_holdback(holdback_bytes.decode("utf-8"))
    except (ValueError, KeyError) as exc:
        return problems + [f"holdback file unreadable: {exc}"]
    manifest_ids = {item.item_id for item in manifest.items}
    if set(texts) != manifest_ids:
        problems.append(
            "corpus file item ids do not match the manifest "
            f"(extra: {sorted(set(texts) - manifest_ids)[:3]}, "
            f"missing: {sorted(manifest_ids - set(texts))[:3]})"
        )
    if set(labels) != manifest_ids:
        problems.append("holdback entries do not cover the manifest items exactly")
    for item in manifest.items:
        text = texts.get(item.item_id)
        if text is None:
            continue
        if content_sha256(text) != item.content_sha256:
            problems.append(f"item {item.item_id} text hash mismatch (corpus tampered)")
        if word_count(text) != item.word_count or char_count(text) != item.char_count:
            problems.append(f"item {item.item_id} counts do not match its text")
    return problems


def load_manifest(path: Path) -> ProbeCorpusManifest:
    """Read the metadata for one frozen corpus.

    Args:
        path: UTF-8 JSON manifest file.

    Returns:
        Parsed corpus manifest.

    Raises:
        OSError: The manifest could not be read.
        ValueError: Its JSON or manifest format is invalid.
        KeyError: Required manifest metadata is missing.
    """
    return ProbeCorpusManifest.from_dict(json.loads(Path(path).read_text(encoding="utf-8")))


def write_manifest(path: Path, manifest: ProbeCorpusManifest) -> None:
    """Write a frozen corpus manifest as indented UTF-8 JSON.

    Args:
        path: Destination for the manifest.
        manifest: Frozen corpus metadata to publish.

    Raises:
        OSError: Staging or replacement fails. A failure before
            replacement leaves the prior manifest intact.
        TypeError: Metadata is not supported by the JSON encoder.
        ValueError: A value cannot be encoded as finite JSON.

    The item-list fingerprint uses compact canonical JSON. This file has
    sorted keys, indentation, and a final newline for review.
    """
    payload = manifest.to_dict()
    reject_nonfinite_value(payload, "probe corpus manifest")
    atomic_write_text(
        path,
        json.dumps(payload, indent=2, sort_keys=True, ensure_ascii=True, allow_nan=False) + "\n",
    )
