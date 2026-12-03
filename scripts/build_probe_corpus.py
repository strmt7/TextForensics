"""Build or verify a versioned local drift probe corpus.

The builder uses a deterministic strided sample from each planned
dataset, applies slice-specific quality filters, and excludes exact
text matches with local validation samples and earlier selections.
It writes a manifest, a corpus text file, and a separate holdback file.

The default build uses the v1.0.0 sampling plan. Use --version 2.0.0
to publish a separate corpus with source-document groups. Use
--verify-only to check the selected local files without network access.

See docs/probe-corpus/README.md for the selection rules, source
restrictions, cache layout, and frozen v1.0.0 manifest.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
from collections.abc import Mapping
from dataclasses import replace
from datetime import UTC, datetime
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory

from textforensics import probe_corpus as pc
from textforensics.atomic_io import atomic_write_text
from textforensics.datasets import (
    DETECTRL_X_SHA256,
    DatasetError,
    DatasetsServerClient,
    NormalizedRow,
    default_cache_dir,
    detectrl_x_raw_path,
    fetch_strided_sample,
    get_spec,
    map_row,
    sample_detectrl_x_rows,
    sample_offsets,
    verify_detectrl_x_file,
)

SLICE_N = 50
CACHE_VERSION_DIR = pc.default_probe_corpus_dir()

# (dataset key, config, split, n, expected_total) per fetch.
FETCH_PLAN: dict[str, tuple[str, str, str, int, int]] = {
    "mage": ("mage", "default", "validation", 401, 56_792),
    "raid": ("raid", "raid", "train", 801, 2_270_000),
    "beemo": ("beemo", "default", "train", 301, 2_187),
    "opai_bench": ("opai_bench", "default", "dev", 601, 42_363),
    "detectrl_x": ("detectrl_x", "binary", "test", 601, 48_000),
}


def _size_for(client: DatasetsServerClient, hf_id: str, config: str, split: str) -> int:
    """Live /size row count for one config/split; refuse on surprise."""
    size = client.size(hf_id)
    for entry in size.get("splits", []):
        if entry["config"] == config and entry["split"] == split:
            return int(entry["num_rows"])
    raise RuntimeError(f"datasets-server /size has no {config}/{split} for {hf_id}")


def _check_total(
    client: DatasetsServerClient, key: str, config: str, split: str, expected: int
) -> None:
    """Verify the viewer split size before drawing a strided sample.

    Args:
        client: Viewer client, including its expected revision if supplied.
        key: Dataset catalogue key.
        config: Viewer configuration name.
        split: Viewer split name.
        expected: Number of rows in the sampling plan.

    Raises:
        DatasetError: The size request fails.
        RuntimeError: The split is missing or its size differs from the plan.
    """
    live = _size_for(client, get_spec(key).hf_id, config, split)
    if live != expected:
        raise RuntimeError(
            f"{key} {config}/{split}: server reports {live} rows, "
            f"plan expects {expected} — refusing to sample a stale plan"
        )
    print(f"  {key} {config}/{split}: total {live} (matches plan)")


def _check_totals(client: DatasetsServerClient, *, pinned: Mapping[str, str]) -> None:
    """Check unpinned viewer totals before building the corpus.

    Args:
        client: Viewer client for unpinned samples in the plan.
        pinned: Sources whose size is checked separately on fresh fetches.

    Raises:
        DatasetError: A viewer request fails.
        RuntimeError: A split is missing or its size differs from the plan.
    """
    for key, (_, config, split, _, expected) in FETCH_PLAN.items():
        if key != "detectrl_x" and key not in pinned:
            _check_total(client, key, config, split, expected)


def _u1_exclusion_hashes() -> set[str]:
    """Hash the exact text of every locally cached validation sample.

    Returns:
        Content hashes used to exclude previously evaluated texts.
    """
    cache = default_cache_dir()
    excluded: set[str] = set()
    files = sorted(cache.glob("*/*/*.jsonl"))
    for path in files:
        with path.open(encoding="utf-8") as sample:
            excluded.update(
                pc.content_sha256(json.loads(line)["text"]) for line in sample if line.strip()
            )
    print(f"  exclusion set: {len(excluded)} U1 row hashes from {len(files)} cache files")
    return excluded


def _letter_tokens(text: str) -> int:
    """Tokens containing at least one letter (prose check)."""
    return sum(1 for tok in text.split() if any(ch.isalpha() for ch in tok))


def _quality_ok(text: str, *, min_words: int, min_letter_tokens: int) -> bool:
    """Probe-quality floor: long enough to be decidable, and prose.

    The builtin detector warns below its 80-word minimum
    (``engine.py``: "detector-style signals are especially unreliable
    below the built-in baseline's 80-word minimum"), so every slice
    except human-short requires >= 80 words. The letter-token floor
    rejects degenerate rows (a RAID row whose whole text is one
    Markdown image link has 1 word and 1 letter-token).
    """
    return pc.word_count(text) >= min_words and _letter_tokens(text) >= min_letter_tokens


def _pick(
    rows: list,
    want: int,
    predicate,
    excluded: set[str],
    used: set[str],
    label: str,
) -> list:
    """First ``want`` rows passing ``predicate`` and not excluded/used."""
    picked: list = []
    dropped_excluded = 0
    for row in rows:
        digest = pc.content_sha256(row.text)
        if digest in excluded:
            dropped_excluded += 1
            continue
        if digest in used:
            continue
        if not predicate(row):
            continue
        picked.append(row)
        used.add(digest)
        if len(picked) == want:
            break
    print(f"  {label}: picked {len(picked)}/{want} (dropped {dropped_excluded} U1 overlaps)")
    if len(picked) < want:
        raise RuntimeError(f"slice {label}: only {len(picked)} items, need {want}")
    return picked


def _to_item(
    row: NormalizedRow,
    slice_name: str,
    *,
    transform: str | None = None,
    base_hash: str | None = None,
) -> pc.ProbeCorpusItem:
    """Record frozen item metadata for a normalized row.

    Args:
        row: Source row with the text saved in the corpus.
        slice_name: Cohort slice receiving the item.
        transform: Name of a deterministic transformation, when applied.
        base_hash: SHA-256 of the text before the transformation, when applied.

    Returns:
        Content-addressed item with counts and source metadata.
    """
    digest = pc.content_sha256(row.text)
    return pc.ProbeCorpusItem(
        item_id=pc.item_id(slice_name, digest),
        slice=slice_name,
        content_sha256=digest,
        word_count=pc.word_count(row.text),
        char_count=pc.char_count(row.text),
        lang="en",
        source_dataset=row.dataset,
        source_config=row.config,
        source_split=row.split,
        source_id=row.source_id,
        transform_name=transform,
        base_content_sha256=base_hash,
    )


def _source_group_digest(row: NormalizedRow) -> str | None:
    """Derive a dataset-scoped digest for known document lineage.

    Args:
        row: Normalized source row before any probe transformation.

    Returns:
        SHA-256 group key, or None when no document identity is available.

    Raises:
        DatasetFetchError: A source-document identifier is malformed.
    """
    identifier = row.document_source_id()
    if identifier is None:
        return None
    return pc.content_sha256(pc.canonical_json([row.dataset, identifier]))


def _label_entry(item: pc.ProbeCorpusItem, label: int | None, regime: str) -> dict:
    """Record one holdback label with its provenance.

    Args:
        item: Probe item associated with the label.
        label: Human (0), machine (1), or mixed origin (None).
        regime: Evaluation regime for the item.

    Returns:
        JSON-ready holdback record.
    """
    return {
        "item_id": item.item_id,
        "label": label,
        "regime": regime,
        "label_source": f"{item.source_dataset} mapper (see manifest sources)",
    }


def _fetch_strided_cached(
    key: str,
    config: str,
    split: str,
    n: int,
    total: int,
    client: DatasetsServerClient,
    *,
    cache_dir: Path | None = None,
) -> tuple[list[dict], str]:
    """Fetch a strided sample or reuse a complete local fetch.

    Args:
        key: Dataset catalogue key and component of the cache file name.
        config: Dataset configuration to sample.
        split: Dataset split to sample.
        n: Number of rows requested and required in the cached file.
        total: Number of rows in the source split for stride calculation.
        client: Data service client, with its expected revision for pinned
            sizes and rows. Pinned samples use a separate cache.
        cache_dir: Optional directory for new fetches. Its cached sample
            takes precedence over the original v1 cache.

    Returns:
        Raw rows in sample order and the SHA-256 of their JSONL bytes.
        Fresh fetches are saved locally.

    Raises:
        DatasetError: A viewer request or licence check fails.
        RuntimeError: The sample size or cached revision record is invalid.
        ValueError: A cached record cannot be decoded.
        OSError: A cache file could not be read or written.
    """
    name = f"fetch-{key}-{config}-{split}-n{n}.jsonl"
    cache_root = cache_dir or CACHE_VERSION_DIR
    revision = client.expected_revision
    if revision is not None:
        cache_path = (
            cache_root / "revisions" / revision / f"{key}-{config}-{split}-{total}-{n}.json"
        )
        return _fetch_pinned_sample(cache_path, client, key, config, split, n, total, revision)
    cache_path = cache_root / name
    legacy_path = CACHE_VERSION_DIR / name
    if cache_dir is not None and not cache_path.exists() and legacy_path.exists():
        cache_path = legacy_path
    if cache_path.exists():
        data = cache_path.read_bytes()
        with StringIO(data.decode("utf-8"), newline=None) as sample:
            rows = [json.loads(line) for line in sample if line.strip()]
        if len(rows) != n:
            raise RuntimeError(
                f"fetch cache {cache_path} has {len(rows)} rows, expected {n} — "
                "delete it and re-run"
            )
        if not all(isinstance(row, dict) for row in rows):
            raise RuntimeError(f"{key}: cached sample contains a non-object row")
        print(f"  reusing cached fetch: {cache_path.name} ({n} rows)")
        return rows, hashlib.sha256(data).hexdigest()
    rows = fetch_strided_sample(get_spec(key), config, split, n, total, client=client)
    data = _sample_jsonl(rows)
    atomic_write_text(cache_path, data)
    return rows, pc.content_sha256(data)


def _sample_jsonl(rows: list[dict]) -> str:
    """Encode raw rows in the cache's canonical JSONL representation.

    Args:
        rows: Dataset rows in sample order.

    Returns:
        Compact ASCII JSON records followed by LF.
    """
    return "".join(pc.canonical_json(row) + "\n" for row in rows)


def _fetch_pinned_sample(
    path: Path,
    client: DatasetsServerClient,
    key: str,
    config: str,
    split: str,
    n: int,
    total: int,
    revision: str,
) -> tuple[list[dict], str]:
    """Read or create one sample cache entry for a confirmed viewer revision.

    Args:
        path: Local record for this revision and sampling plan.
        client: Client that checks the response revision on sizes and rows.
        key: Dataset catalogue key.
        config: Viewer configuration name.
        split: Viewer split name.
        n: Number of rows in the sample.
        total: Number of rows in the source split.
        revision: Expected upstream commit.

    Returns:
        Verified sample rows and the digest of their canonical JSONL.

    Raises:
        DatasetError: A viewer request or licence check fails.
        RuntimeError: A cached record or the live split size is invalid.
        ValueError: A cached record cannot be decoded.
        OSError: The cache cannot be read or written.
    """
    plan = {"source": key, "config": config, "split": split, "total": total, "n": n}
    if path.exists():
        record = json.loads(path.read_bytes())
        rows = record.get("rows") if isinstance(record, dict) else None
        if (
            not isinstance(rows, list)
            or len(rows) != n
            or not all(isinstance(row, dict) for row in rows)
            or record.get("revision") != revision
            or record.get("plan") != plan
        ):
            raise RuntimeError(f"{key}: invalid pinned sample record")
        digest = pc.content_sha256(_sample_jsonl(rows))
        if record.get("sha256") != digest:
            raise RuntimeError(f"{key}: pinned sample digest differs from the cache record")
        return rows, digest
    _check_total(client, key, config, split, total)
    rows = fetch_strided_sample(get_spec(key), config, split, n, total, client=client)
    digest = pc.content_sha256(_sample_jsonl(rows))
    record = {"revision": revision, "plan": plan, "sha256": digest, "rows": rows}
    atomic_write_text(path, pc.canonical_json(record) + "\n")
    return rows, digest


def _corpus_directory(version: str) -> Path:
    """Resolve the output directory for a supported corpus version.

    Args:
        version: Corpus version selected for the build or offline check.

    Returns:
        Version-specific local cache path.

    Raises:
        ValueError: The version is unsupported.
    """
    if version == pc.PROBE_CORPUS_VERSION:
        return CACHE_VERSION_DIR
    if version == pc.GROUPED_PROBE_CORPUS_VERSION:
        return CACHE_VERSION_DIR.parent / version
    raise ValueError(f"Unsupported probe corpus version: {version!r}.")


def _write_corpus(
    directory: Path, corpus_bytes: bytes, holdback_bytes: bytes, manifest: pc.ProbeCorpusManifest
) -> None:
    """Write and verify the three files in a prepared directory.

    Args:
        directory: Existing destination directory.
        corpus_bytes: Text records to write as UTF-8 JSON Lines.
        holdback_bytes: Label records to write as UTF-8 JSON Lines.
        manifest: Metadata and digests for both files.

    Raises:
        OSError: A file cannot be written or read back.
        RuntimeError: Corpus verification fails.
    """
    corpus_path = directory / pc.CORPUS_FILE_NAME
    holdback_path = directory / pc.HOLDBACK_FILE_NAME
    corpus_path.write_bytes(corpus_bytes)
    holdback_path.write_bytes(holdback_bytes)
    pc.write_manifest(directory / pc.MANIFEST_FILE_NAME, manifest)
    problems = pc.verify_corpus_files(corpus_path, holdback_path, manifest)
    if problems:
        raise RuntimeError(f"built corpus failed verification: {problems}")


def build(
    *,
    version: str = pc.PROBE_CORPUS_VERSION,
    expected_revisions: Mapping[str, str] | None = None,
) -> pc.ProbeCorpusManifest:
    """Fetch, filter, and verify a version of the local probe corpus.

    Args:
        version: Corpus and manifest version. V2 records source group
            digests and publishes to a separate, new cache directory.
        expected_revisions: Optional viewer dataset keys and full upstream
            commit IDs to check when building v2.

    Returns:
        Verified manifest for the published local corpus.

    Raises:
        ValueError: The version or a revision request is invalid, or the
            v2 corpus already exists.
        DatasetError: Upstream data or its licence cannot be verified.
        RuntimeError: Fetching, selection, or verification fails.
        OSError: Local cache files cannot be read or written.
    """
    out_dir = _corpus_directory(version)
    grouped = version == pc.GROUPED_PROBE_CORPUS_VERSION
    revisions = dict(expected_revisions or {})
    if revisions and not grouped:
        raise ValueError("Expected viewer revisions require --version 2.0.0.")
    for key, revision in revisions.items():
        if key not in FETCH_PLAN or key == "detectrl_x":
            raise ValueError(f"{key!r} is not a viewer source in the probe corpus plan.")
        if not isinstance(revision, str) or not re.fullmatch(r"[0-9a-f]{40}", revision):
            raise ValueError(f"{key}: expected viewer revision must be a full lowercase commit ID.")
    if grouped and out_dir.exists():
        raise ValueError(f"Probe corpus {version} already exists. Use --verify-only to check it.")
    groups: dict[str, str | None] | None = {} if grouped else None
    inputs: dict[str, dict] = {}
    fetch_cache = out_dir.parent / "fetch" if grouped else None
    client = DatasetsServerClient()
    print("Checking /size totals against the plan...")
    _check_totals(client, pinned=revisions)
    excluded = _u1_exclusion_hashes()
    used: set[str] = set()
    items: list[pc.ProbeCorpusItem] = []
    labels: list[dict] = []
    corpus_texts: dict[str, str] = {}

    def _viewer_rows(key: str) -> list[NormalizedRow]:
        _, config, split, n, total = FETCH_PLAN[key]
        revision = revisions.get(key)
        viewer = (
            DatasetsServerClient(expected_revision=revision) if revision is not None else client
        )
        print(f"Fetching {key} {split} (n={n} strided)...")
        rows, digest = _fetch_strided_cached(
            key, config, split, n, total, viewer, cache_dir=fetch_cache
        )
        if grouped:
            inputs[key] = {
                "format": pc.VIEWER_SOURCE_INPUT_FORMAT,
                "sha256": digest,
                "upstream_revision": revision,
            }
        return [mapped for raw in rows for mapped in map_row(key, raw, config, split)]

    def _add(rows: list[NormalizedRow], slice_name: str, label: int | None, regime: str) -> None:
        for row in rows:
            item = _to_item(row, slice_name)
            items.append(item)
            labels.append(_label_entry(item, label, regime))
            corpus_texts[item.item_id] = row.text
            if groups is not None:
                groups[item.item_id] = _source_group_digest(row)

    # --- MAGE validation (one fetch serves three slices) ---
    mage_rows = _viewer_rows("mage")
    humans = _pick(
        mage_rows,
        SLICE_N,
        lambda r: r.label == 0 and _quality_ok(r.text, min_words=80, min_letter_tokens=20),
        excluded,
        used,
        "human-native",
    )
    _add(humans, "human-native", 0, "raw")
    legacy = _pick(
        mage_rows,
        SLICE_N,
        lambda r: r.label == 1 and _quality_ok(r.text, min_words=80, min_letter_tokens=20),
        excluded,
        used,
        "ai-legacy-generator",
    )
    _add(legacy, "ai-legacy-generator", 1, "raw")

    # --- RAID train (one fetch serves two slices) ---
    raid_rows = _viewer_rows("raid")
    paraphrased = _pick(
        raid_rows,
        SLICE_N,
        lambda r: (
            r.label == 1
            and r.meta.get("attack") == "paraphrase"
            and _quality_ok(r.text, min_words=80, min_letter_tokens=20)
        ),
        excluded,
        used,
        "ai-paraphrased",
    )
    _add(paraphrased, "ai-paraphrased", 1, "raw")
    humanized = _pick(
        raid_rows,
        SLICE_N,
        lambda r: (
            r.label == 1
            and r.meta.get("attack") == "synonym"
            and _quality_ok(r.text, min_words=80, min_letter_tokens=20)
        ),
        excluded,
        used,
        "ai-humanized",
    )
    _add(humanized, "ai-humanized", 1, "raw")

    # --- Beemo train ---
    beemo_rows = _viewer_rows("beemo")
    short = _pick(
        beemo_rows,
        SLICE_N,
        lambda r: (
            r.label == 0
            and r.meta.get("kind") == "human"
            and 5 <= pc.word_count(r.text) < 100
            and _letter_tokens(r.text) >= 5
        ),
        excluded,
        used,
        "human-short",
    )
    _add(short, "human-short", 0, "raw")

    # --- OpAI-Bench dev ---
    opai_rows = _viewer_rows("opai_bench")
    mixed = _pick(
        opai_rows,
        SLICE_N,
        lambda r: (
            r.label is None
            and r.meta.get("version") == "v4"
            and _quality_ok(r.text, min_words=80, min_letter_tokens=20)
        ),
        excluded,
        used,
        "mixed-origin",
    )
    _add(mixed, "mixed-origin", None, "mixed-origin")

    # --- DetectRL-X test (streaming pass over the cached file) ---
    _, config, split, n, total = FETCH_PLAN["detectrl_x"]
    print(f"Sampling DetectRL-X test (n={n} source rows, streaming)...")
    dx_path = verify_detectrl_x_file(detectrl_x_raw_path())
    _, test_rows, counts = sample_detectrl_x_rows(dx_path, [], sample_offsets(total, n))
    if grouped:
        inputs["detectrl_x"] = {
            "format": pc.DATASET_FILE_SOURCE_INPUT_FORMAT,
            "sha256": DETECTRL_X_SHA256,
            "upstream_revision": None,
        }
    if counts["test"] != total:
        raise RuntimeError(f"detectrl_x test count {counts['test']} != plan total {total}")
    dx_rows = [
        mapped
        for index, raw in test_rows
        for mapped in map_row("detectrl_x", raw, config, split, row_index=index)
    ]
    current = _pick(
        dx_rows,
        SLICE_N,
        lambda r: (
            r.label == 1
            and r.meta.get("lang") == "english"
            and _quality_ok(r.text, min_words=80, min_letter_tokens=20)
        ),
        excluded,
        used,
        "ai-current-generator",
    )
    _add(current, "ai-current-generator", 1, "raw")

    # --- Benign-transformed: fresh MAGE bases, deterministic transforms ---
    print("Building benign-transformed slice from fresh MAGE bases...")
    base_pool = [
        r
        for r in mage_rows
        if pc.content_sha256(r.text) not in used
        and pc.content_sha256(r.text) not in excluded
        and _quality_ok(r.text, min_words=80, min_letter_tokens=20)
    ]
    base_humans = [r for r in base_pool if r.label == 0][:25]
    base_machines = [r for r in base_pool if r.label == 1][:25]
    if len(base_humans) < 25 or len(base_machines) < 25:
        raise RuntimeError("benign-transformed: not enough fresh MAGE base rows")
    transformed = 0
    for base in base_humans + base_machines:
        base_hash = pc.content_sha256(base.text)
        # Round-robin start offset so the slice does not collapse
        # onto one transform (the first build put all 50 items on
        # double_space_after_period — it fires on nearly every
        # multi-sentence text). Deterministic per build.
        start = transformed % len(pc.BENIGN_TRANSFORMS)
        rotation = pc.BENIGN_TRANSFORMS[start:] + pc.BENIGN_TRANSFORMS[:start]
        for name in rotation:
            out = pc.apply_benign_transform(base.text, name)
            if out == base.text or pc.word_count(out) != pc.word_count(base.text):
                continue
            digest = pc.content_sha256(out)
            if digest in used or digest in excluded:
                continue
            item = _to_item(
                replace(base, text=out),
                "benign-transformed",
                transform=name,
                base_hash=base_hash,
            )
            items.append(item)
            labels.append(_label_entry(item, base.label, "raw"))
            corpus_texts[item.item_id] = out
            if groups is not None:
                groups[item.item_id] = _source_group_digest(base)
            used.add(digest)
            transformed += 1
            break
        if transformed == SLICE_N:
            break
    print(f"  benign-transformed: built {transformed}/{SLICE_N}")
    if transformed < SLICE_N:
        raise RuntimeError("benign-transformed: not enough transformable base rows")

    # --- Prepare and verify the cache files ---
    ordered_items = sorted(items, key=lambda item: item.item_id)
    corpus_lines = [
        pc.canonical_json(
            {
                "item_id": item.item_id,
                "slice": item.slice,
                "text": corpus_texts[item.item_id],
                "source_dataset": item.source_dataset,
                "source_config": item.source_config,
                "source_split": item.source_split,
                "source_id": item.source_id,
            }
        )
        for item in ordered_items
    ]
    corpus_bytes = ("\n".join(corpus_lines) + "\n").encode("utf-8")
    holdback_lines = [
        pc.canonical_json(entry) for entry in sorted(labels, key=lambda entry: entry["item_id"])
    ]
    holdback_bytes = ("\n".join(holdback_lines) + "\n").encode("utf-8")
    sources = _sources_record(inputs)
    if grouped:
        notes = [
            "The sampling plan has eight slices. The human false-positive "
            "demotion rule requires at least 100 human-labeled observations "
            "in a slice and a Wilson lower bound above the declared cap.",
            "Selection excluded exact text matches with the local validation cache.",
            "The source input digests identify the samples or verified raw file used. "
            "A null upstream revision means no viewer commit was confirmed.",
            "The source use restrictions apply to the local corpus and holdback.",
        ]
    else:
        # Retain the historical v1 manifest text on a rebuild.
        notes = [
            "human-non-native/esl slice CUT in v1.0.0: no licensed source in the "
            "resolved set labels ESL ground truth; resolving an ESL-labelled "
            "dataset (licence first) is a follow-up for the full U3 coordinator.",
            "Per-slice n=50 meets the drift-signal minimum; n>=100 per slice is "
            "required before any human-FPR claim is attached to that slice, so "
            "v1.0.0 carries no human-FPR claim on any slice.",
            "No 2026 source was found prescribing an exact probe-corpus size for "
            "AI-text detectors specifically; n=400 is judgement from statistical "
            "constraints (Wilson CI, n>=100 for 1% FPR), not a literature "
            "prescription.",
            "Corpus items are disjoint by content hash from every row measured "
            "for a U1 validation record; verified overlap is zero.",
            "Beemo (CC-BY-NC-4.0 carve-out) and DetectRL-X (non-commercial "
            "academic research only) items make this corpus non-redistributable; "
            "it lives in the local cache only, never in the repo.",
            "The freeze guarantee is items_sha256: re-running this build from "
            "the manifest reproduces identical item hashes (created_at_utc "
            "records the build date and is the only field that changes).",
        ]
    manifest = pc.build_manifest(
        items=ordered_items,
        created_at_utc=datetime.now(UTC).isoformat().replace("+00:00", "Z"),
        holdback_sha256=hashlib.sha256(holdback_bytes).hexdigest(),
        corpus_file_sha256=hashlib.sha256(corpus_bytes).hexdigest(),
        sources=sources,
        current_generators={
            "as_of": pc.CURRENT_GENERATORS_AS_OF,
            "generators": list(pc.CURRENT_GENERATORS),
            "source": "DetectRL-X Binary file models (deepseek-v3, gemini-2.5-flash, "
            "gpt-4o, qwen-max), verified live 2026-11-07",
            "recheck": "monthly via the U3 cadence",
        },
        notes=notes,
        version=version,
        source_document_groups=groups,
    )
    if grouped:
        out_dir.parent.mkdir(parents=True, exist_ok=True)
        with TemporaryDirectory(prefix=f".{version}-", dir=out_dir.parent) as temporary:
            stage = Path(temporary)
            _write_corpus(stage, corpus_bytes, holdback_bytes, manifest)
            stage.rename(out_dir)
    else:
        out_dir.mkdir(parents=True, exist_ok=True)
        _write_corpus(out_dir, corpus_bytes, holdback_bytes, manifest)
    print(
        f"Corpus v{manifest.version}: {len(manifest.items)} items, slices {manifest.slice_counts()}"
    )
    print(f"items_sha256: {manifest.items_sha256}")
    print(f"holdback_sha256: {manifest.holdback_sha256}")
    print(f"corpus_file_sha256: {manifest.corpus_file_sha256}")
    print(
        f"Wrote {out_dir / pc.CORPUS_FILE_NAME}, {out_dir / pc.HOLDBACK_FILE_NAME}, "
        f"{out_dir / pc.MANIFEST_FILE_NAME}"
    )
    if groups is not None:
        known_count = sum(group is not None for group in groups.values())
        print(f"source-document groups recorded for {known_count}/{len(groups)} items")
    return manifest


def _sources_record(inputs: Mapping[str, dict]) -> dict:
    """Build the provenance record for every corpus slice.

    Args:
        inputs: V2 source input digests and available upstream revisions,
            indexed by dataset catalogue key. An empty mapping emits v1
            source records.

    Returns:
        Dataset, licence, sampling, and selection provenance by slice.
    """
    specs = {key: get_spec(key) for key in ("mage", "raid", "beemo", "opai_bench", "detectrl_x")}
    record: dict = {}
    for slice_name, key, filter_rule in (
        (
            "human-native",
            "mage",
            "label == 0 (human); quality floor >= 80 words and >= 20 letter-tokens",
        ),
        (
            "ai-legacy-generator",
            "mage",
            "label == 1 (machine); every MAGE generator is 2022-or-earlier, newest "
            "gpt-3.5-turbo; quality floor >= 80 words and >= 20 letter-tokens",
        ),
        (
            "ai-paraphrased",
            "raid",
            "label == 1 and meta.attack == 'paraphrase'; quality floor >= 80 words "
            "and >= 20 letter-tokens",
        ),
        (
            "ai-humanized",
            "raid",
            "label == 1 and meta.attack == 'synonym' "
            "(lexical-evasion attack: machine text processed to look human); "
            "quality floor >= 80 words and >= 20 letter-tokens",
        ),
        (
            "human-short",
            "beemo",
            "label == 0, kind == 'human', 5 <= word count < 100, >= 5 letter-tokens",
        ),
        (
            "mixed-origin",
            "opai_bench",
            "label is None and meta.version == 'v4' (ai_sentence_ratio 0.5-0.55); "
            "quality floor >= 80 words and >= 20 letter-tokens",
        ),
        (
            "ai-current-generator",
            "detectrl_x",
            "label == 1 and meta.lang == 'english'; quality floor >= 80 words "
            "and >= 20 letter-tokens",
        ),
        (
            "benign-transformed",
            "mage",
            "fresh MAGE validation rows (25 human + 25 "
            "machine, quality floor >= 80 words and >= 20 letter-tokens) with a "
            "deterministic benign transform applied (round-robin start offset, "
            "so the slice does not collapse onto one transform); transform and "
            "base hash recorded per item",
        ),
    ):
        _, config, split, n, total = FETCH_PLAN[key]
        spec = specs[key]
        record[slice_name] = {
            "dataset": key,
            "hf_id": spec.hf_id,
            "config": config,
            "split": split,
            "licence": spec.licence,
            "licence_status": spec.licence_status,
            "sampling": {"method": "strided", "n": n, "total": total},
            "filter": filter_rule,
        }
        if key in inputs:
            record[slice_name]["source_input"] = inputs[key]
    return record


def verify_only(*, version: str = pc.PROBE_CORPUS_VERSION) -> None:
    """Verify the local cache against its frozen manifest.

    Args:
        version: Corpus version whose cache files should be checked.

    Raises:
        ValueError: The manifest is malformed or its version differs.
        RuntimeError: Corpus verification fails.
        OSError: A cache file cannot be read.
    """
    out_dir = _corpus_directory(version)
    try:
        manifest = pc.load_manifest(out_dir / pc.MANIFEST_FILE_NAME)
    except (KeyError, TypeError) as exc:
        raise ValueError(f"invalid probe corpus manifest: {exc}") from exc
    if manifest.version != version:
        raise ValueError(f"Expected corpus {version}, found {manifest.version}.")
    problems = pc.verify_corpus_files(
        out_dir / pc.CORPUS_FILE_NAME, out_dir / pc.HOLDBACK_FILE_NAME, manifest
    )
    if problems:
        raise RuntimeError(f"corpus verification failed: {problems}")
    print(
        f"Corpus v{manifest.version} verifies: {len(manifest.items)} items, "
        f"slices {manifest.slice_counts()}"
    )
    print(f"items_sha256: {manifest.items_sha256}")


def main(argv: list[str] | None = None) -> int:
    """Run the corpus builder or its offline verification command.

    Args:
        argv: Command arguments, defaulting to the process arguments.

    Returns:
        Zero on success or one on a build or verification error.

    Raises:
        SystemExit: Argument parsing displays help or finds invalid arguments.
    """
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--version",
        choices=(pc.PROBE_CORPUS_VERSION, pc.GROUPED_PROBE_CORPUS_VERSION),
        default=pc.PROBE_CORPUS_VERSION,
        help="Select the probe corpus version and cache directory.",
    )
    parser.add_argument(
        "--verify-only",
        action="store_true",
        help="Verify the existing cache files against the manifest (no network).",
    )
    parser.add_argument(
        "--expect-revision",
        action="append",
        default=[],
        metavar="DATASET=COMMIT",
        help="Require a viewer revision when building v2. Repeat for multiple sources.",
    )
    args = parser.parse_args(argv)
    try:
        revisions = {}
        for value in args.expect_revision:
            key, sep, revision = value.partition("=")
            if not sep or key in revisions:
                raise ValueError("Specify each expected viewer revision once as DATASET=COMMIT.")
            revisions[key] = revision
        if args.verify_only:
            if revisions:
                raise ValueError("--expect-revision applies when building the corpus.")
            verify_only(version=args.version)
        else:
            build(version=args.version, expected_revisions=revisions)
    except (DatasetError, RuntimeError, ValueError, OSError, KeyError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
