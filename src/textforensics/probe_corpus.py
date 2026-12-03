"""Frozen probe corpus for the U3 drift observatory — corpus half only.

The probe corpus is the labelled, frozen anchor set the drift observatory
re-runs on its cadence. It is built once (``probe-corpus v1.0.0``) and never
edited in place: any change produces a new version, never a mutation of
this one (append-only versioning, research §7.6).

Design rules
------------
* Content-addressed. Every item is identified by the SHA-256 of its exact
  text bytes (UTF-8); the manifest records the SHA-256 of the canonical
  JSON of the whole item list. Re-running the build from the manifest
  must reproduce identical hashes — that is the freeze check.
* Labels live in a separate holdback file. The corpus file carries item
  id, slice, text and source metadata — never a binary label. The
  holdback file (``holdback.jsonl``) carries ``item_id -> label`` and is
  read only after scoring. Slice membership is a *selection* property
  (the cadence needs it to pick attacked slices for a monthly run); the
  binary ground-truth label is what is held back. Note the honest limit:
  slice membership leaks the coarse label for most slices (a
  ``human-native`` item is human); the holdback's job is to keep the
  exact label and its provenance out of the scoring path, and to keep
  the corpus file from being usable as a labelled training set.
* Corpus data lives in the local cache, never in the repo. Only the
  manifest (hashes, counts, slices, licences, sampling plan) is
  committed — under ``docs/probe-corpus/v1.0.0/manifest.json``. Corpus
  text is real text from licensed datasets; it is not a portable output
  and must not leak into case files, bundles, or docs. No raw corpus
  text appears in any report — item ids + hashes only.
* Licence gate. Every corpus source passes through the datasets
  licence gate (``textforensics.datasets.require_licence``) before any
  row is fetched. The sources used in v1.0.0 are exactly the resolved
  ones: RAID (MIT), MAGE (Apache-2.0), Beemo (MIT card + CC-BY-NC-4.0
  carve-out), OpAI-Bench (Apache-2.0), DetectRL-X (non-commercial
  academic research only — strictest reading governs). MixSet,
  DetectRL, M4 and M4GT-Bench have no licence anywhere and are NOT
  sourced. GhostWriter (per-domain licences) is a recorded alternate
  source, unused in v1.0.0.
* Disjoint from U1 validation samples. Corpus items are disjoint by
  content hash from every row measured for a U1 validation record (the
  cached U1 samples in ``~/.cache/textforensics/datasets``). The
  observatory is an independent check on the validation evidence, not
  a re-measurement of the same rows. The builder enforces this and
  records the verified overlap (zero) in the manifest.
* Slices. v1.0.0 ships 8 of the 9 prescribed slices at n=50 each
  (n=400 total). The ninth slice, human-non-native/ESL, is CUT in
  v1.0.0: no licensed source in the resolved set labels ESL ground
  truth, and inventing ESL labels from unlabelled text would be a lie.
  Cutting a slice is explicitly permitted by the research ("if budget
  forces cuts, cut *slices*, never below n=50 within a retained
  slice"). Resolving an ESL-labelled dataset (licence first) is a
  defined follow-up for the full U3 coordinator. Per-slice n=50 meets
  the drift-signal minimum; n>=100 per slice is required before any
  human-FPR claim is attached to that slice (Wilson CI arithmetic) —
  so v1.0.0 carries NO human-FPR claim on any slice.
* Current-generator slice. The current-generator list is dated
  ("current as of 2026-11-07") and re-checked monthly via the U3
  cadence; a fixed list is a staleness bug by construction (research
  §13 decision 8).
* No 2026 source was found prescribing an exact probe-corpus size for
  AI-text detectors specifically — n≈300–500 is judgement from
  statistical constraints (Wilson CI, n>=100 for 1% FPR), not a
  literature prescription. The report says so.

This module is the corpus half of U3 only. It does NOT implement
alerting, demotion, cadence, or any observatory run — those belong to
the full U3 coordinator (after U2 lands) and live in
``observatory.py`` / ``validation.py``, which this module never touches.
The per-run metric functions live in ``probe_metrics.py`` as pure
functions over supplied scores.
"""

from __future__ import annotations

import hashlib
import json
import re
import unicodedata
from collections.abc import Iterable
from copy import deepcopy
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from textforensics.datasets import default_cache_dir

from .atomic_io import atomic_write_text

PROBE_CORPUS_VERSION = "1.0.0"
GROUPED_PROBE_CORPUS_VERSION = "2.0.0"
_PROBE_CORPUS_FORMAT = "textforensics.probe-corpus/v1"
_GROUPED_PROBE_CORPUS_FORMAT = "textforensics.probe-corpus/v2"
PROBE_CORPUS_DIR_NAME = "probe-corpus"
CORPUS_FILE_NAME = "corpus.jsonl"
HOLDBACK_FILE_NAME = "holdback.jsonl"
MANIFEST_FILE_NAME = "manifest.json"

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
# A transform that leaves a given text byte-identical is skipped for
# that item (the builder tries the next one); the transform actually
# applied is recorded per item with its base-text hash. The first
# five fire only when the text already contains the targeted
# artifact (double spaces, newlines, curly quotes, compatibility
# characters, trailing whitespace) — clean single-paragraph ASCII
# text passes through all of them unchanged, which is why the list
# also carries high-coverage transforms (double space after a
# sentence-ending mark, curly apostrophes, unicode ellipsis/dash)
# and a universal last resort (trailing newline). Order matters: the
# builder tries them in this order and records the first one that
# changes the text.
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

_HEX_64 = frozenset("0123456789abcdef")


def canonical_json(obj: Any) -> str:
    """Serialize an object for reproducible corpus fingerprints.

    Args:
        obj: JSON-compatible Python value.

    Returns:
        Compact ASCII JSON with sorted object keys.
    """
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=True)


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
        """Serialise for the manifest (canonical JSON sorts the keys)."""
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
            data: Item metadata from the v1 manifest object.

        Returns:
            A record with normalized strings and integer counts.

        Raises:
            KeyError: Required item metadata is missing.
            TypeError: A count cannot be converted to an integer.
            ValueError: A field is unknown or a numeric value is invalid.
        """
        known = {
            "item_id",
            "slice",
            "content_sha256",
            "word_count",
            "char_count",
            "lang",
            "source_dataset",
            "source_config",
            "source_split",
            "source_id",
            "transform_name",
            "base_content_sha256",
        }
        unknown = set(data) - known
        if unknown:
            raise ValueError(f"probe corpus item has unknown keys: {sorted(unknown)}")
        return cls(
            item_id=str(data["item_id"]),
            slice=str(data["slice"]),
            content_sha256=str(data["content_sha256"]),
            word_count=int(data["word_count"]),
            char_count=int(data["char_count"]),
            lang=str(data["lang"]),
            source_dataset=str(data["source_dataset"]),
            source_config=str(data["source_config"]),
            source_split=str(data["source_split"]),
            source_id=str(data["source_id"]),
            transform_name=data.get("transform_name"),
            base_content_sha256=data.get("base_content_sha256"),
        )


def _fingerprint_ordered_items(
    items: Iterable[ProbeCorpusItem], source_document_groups: dict[str, str | None] | None
) -> str:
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
    items, so a rebuild from this manifest reproduces identical
    hashes.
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
        """
        return _fingerprint_ordered_items(
            sorted(self.items, key=lambda item: item.item_id), self.source_document_groups
        )

    def slice_counts(self) -> dict[str, int]:
        """Item count per slice (slices with zero items included)."""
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
            TypeError: A field has a type that cannot be converted.
            ValueError: The format, a field name, or a numeric value is invalid.
        """
        known = {
            "version",
            "created_at_utc",
            "format",
            "items",
            "items_sha256",
            "holdback_sha256",
            "corpus_file_sha256",
            "sources",
            "current_generators",
            "notes",
        }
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
        # Canonical order is sorted by item_id (what to_dict writes);
        # restore it so a round trip is exact.
        items = sorted(
            (ProbeCorpusItem.from_dict(item) for item in data["items"]),
            key=lambda item: item.item_id,
        )
        return cls(
            version=str(data["version"]),
            created_at_utc=str(data["created_at_utc"]),
            items=tuple(items),
            items_sha256=str(data["items_sha256"]),
            holdback_sha256=str(data["holdback_sha256"]),
            corpus_file_sha256=str(data["corpus_file_sha256"]),
            sources=dict(data["sources"]),
            current_generators=dict(data["current_generators"]),
            notes=tuple(str(note) for note in data.get("notes", [])),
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
        ValueError: Source groups are supplied in a format other than a dictionary.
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


def verify_manifest(manifest: ProbeCorpusManifest) -> list[str]:
    """Check a manifest without opening its original corpus files.

    Args:
        manifest: Frozen corpus metadata to validate.

    Returns:
        Problems with version, fingerprints, slice counts, or item metadata,
        or an empty list when the manifest passes.
    """
    problems: list[str] = []
    groups = manifest.source_document_groups
    expected_version = PROBE_CORPUS_VERSION if groups is None else GROUPED_PROBE_CORPUS_VERSION
    if manifest.version != expected_version:
        problems.append(f"version {manifest.version!r} != {expected_version!r}")
    if manifest.items_sha256 != manifest.compute_items_sha256():
        payload_name = "the item list" if groups is None else "the items and group assignments"
        problems.append(f"items_sha256 does not match {payload_name} (manifest tampered or stale)")
    for name, digest in (
        ("holdback_sha256", manifest.holdback_sha256),
        ("corpus_file_sha256", manifest.corpus_file_sha256),
        ("items_sha256", manifest.items_sha256),
    ):
        if len(digest) != 64 or not set(digest) <= _HEX_64:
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
        if len(item.content_sha256) != 64 or not set(item.content_sha256) <= _HEX_64:
            problems.append(f"item {item.item_id} has a malformed content_sha256")
        if item.word_count <= 0 or item.char_count <= 0:
            problems.append(f"item {item.item_id} has a non-positive count")
        if item.transform_name is None and item.base_content_sha256 is not None:
            problems.append(f"item {item.item_id} has a base hash but no transform")
        if item.transform_name is not None:
            if item.transform_name not in BENIGN_TRANSFORMS:
                problems.append(
                    f"item {item.item_id} has unknown transform {item.transform_name!r}"
                )
            if item.base_content_sha256 is None:
                problems.append(f"item {item.item_id} has a transform but no base hash")
        expected_id = item_id(item.slice, item.content_sha256)
        if item.item_id != expected_id:
            problems.append(
                f"item {item.item_id} does not match its content-addressed id {expected_id}"
            )
    if groups is not None:
        if set(groups) != seen:
            problems.append("source_document_groups must cover the manifest items exactly")
        for item_key, digest in groups.items():
            if digest is not None and (
                not isinstance(digest, str) or len(digest) != 64 or not set(digest) <= _HEX_64
            ):
                problems.append(f"item {item_key} has an invalid source-document group digest")
    return problems


def _read_probe_file(path: Path, expected_sha256: str | None, kind: str) -> str:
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
    for line in document.split("\n"):
        if not line.strip():
            continue
        record = json.loads(line)
        item = str(record["item_id"])
        if item in texts:
            raise ValueError(f"corpus file has duplicate item_id: {item}")
        texts[item] = str(record["text"])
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
    for line in document.split("\n"):
        if not line.strip():
            continue
        record = json.loads(line)
        item = str(record["item_id"])
        if item in labels:
            raise ValueError(f"holdback file has duplicate item_id: {item}")
        label = record["label"]
        if label is not None and label not in (0, 1):
            raise ValueError(f"holdback entry {item} has bad label {label!r}")
        labels[item] = record
    return labels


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

    The item-list fingerprint uses compact canonical JSON. This file has
    sorted keys, indentation, and a final newline for review.
    """
    atomic_write_text(
        path,
        json.dumps(manifest.to_dict(), indent=2, sort_keys=True, ensure_ascii=True) + "\n",
    )
