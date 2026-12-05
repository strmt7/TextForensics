"""Freeze disjoint CPU detection-power research cohorts from pinned local shards.

No model is loaded and no scoring takes place. Keep the output directory
outside the repository; only the returned aggregate manifest is publishable.
"""

from __future__ import annotations

import argparse
import json
from collections import Counter, defaultdict
from collections.abc import Iterable
from itertools import combinations
from pathlib import Path
from typing import Any

from detection_power_protocol import (
    ENDPOINTS,
    PARTITIONS,
    SPEC_DIR,
    Trajectory,
    allocate_sources,
    file_digest,
    json_digest,
    read_json,
    require_external_work,
    write_json,
)
from reproduce_native_opai import REFERENCE as PILOT_REFERENCE
from reproduce_native_opai import write_split
from reproduce_native_opai_extension import PAIRS_PER_DOMAIN, ParquetRows, select_pairs

from textforensics.benchmark import prove_disjointness
from textforensics.datasets import map_row

METADATA = (
    "document_hash_id",
    "domain",
    "generator",
    "version_index",
    "version",
    "record_id",
    "ai_sentence_ratio",
)
TEXT_COLUMNS = (*METADATA, "text", "sentences", "sentence_labels", "ai_spans_char")


def verify_shards(cache: Path, identity: dict[str, Any]) -> None:
    """Require the exact published shard roster and SHA-256 digests."""
    expected = identity["files"]
    actual = {
        str(path.relative_to(cache))
        for split in ("dev", "test")
        for path in (cache / split).glob("*.parquet")
    }
    if actual != set(expected):
        raise ValueError("The pinned local shard roster differs.")
    for name, record in expected.items():
        path = cache / name
        if path.stat().st_size != record["size_bytes"] or file_digest(path) != record["sha256"]:
            raise ValueError(f"Shard differs from the pinned identity: {name}")


def prior_sources(cache: Path, work: Path) -> set[str]:
    """Reconstruct and verify the known archived pilot and extension cohorts."""
    client = ParquetRows(cache)
    prior = work / "prior"
    prior.mkdir()
    for split in ("dev", "test"):
        write_split(client, split, prior / f"{split}.jsonl")
    proof = read_json(PILOT_REFERENCE)["disjointness_proof"]
    if (file_digest(prior / "dev.jsonl"), file_digest(prior / "test.jsonl")) != (
        proof["training_hash"],
        proof["evaluation_hash"],
    ):
        raise ValueError("Archived pilot selection did not reproduce.")
    reserved = {
        json.loads(line)["source_document_id"]
        for split in ("dev", "test")
        for line in (prior / f"{split}.jsonl").read_text(encoding="utf-8").splitlines()
    }
    extension = select_pairs(client, reserved)
    expected = read_json(PILOT_REFERENCE.with_name("opai-native-extension.json"))["slices"]
    for domain, sources in extension.items():
        path = prior / f"extension-{domain}.jsonl"
        with path.open("x", encoding="utf-8", newline="\n") as handle:
            for position in sorted(sources)[:PAIRS_PER_DOMAIN]:
                for row in sources[position]:
                    (mapped,) = map_row("opai_bench", row, "default", "test")
                    sample = mapped.to_benchmark_row()
                    reserved.add(sample["source_document_id"])
                    handle.write(
                        json.dumps(
                            sample, sort_keys=True, ensure_ascii=False, separators=(",", ":")
                        )
                        + "\n"
                    )
        if file_digest(path) != expected[domain]["evaluation_sha256"]:
            raise ValueError(f"Archived {domain} extension selection did not reproduce.")
    return reserved


def trajectories(cache: Path, split: str) -> Iterable[Trajectory]:
    """Read metadata-only trajectory locations from the pinned Parquet ordering."""
    from pyarrow.parquet import ParquetFile

    for path in sorted((cache / split).glob("*.parquet")):
        rows: list[dict[str, Any]] = []
        offset = 0
        for batch in ParquetFile(path).iter_batches(columns=METADATA, batch_size=256):
            for row in batch.to_pylist():
                rows.append(row)
                if len(rows) != 9:
                    continue
                initial = rows[0]
                source = initial["document_hash_id"]
                domain, generator = initial["domain"], initial["generator"]
                if (
                    not source
                    or any(
                        row["document_hash_id"] != source
                        or row["domain"] != domain
                        or row["generator"] != generator
                        or row["version_index"] != index
                        or row["version"] != f"v{index}"
                        or not row["record_id"]
                        for index, row in enumerate(rows)
                    )
                    or rows[0]["ai_sentence_ratio"] != 0
                    or rows[-1]["ai_sentence_ratio"] != 1
                ):
                    raise ValueError(f"Inconsistent trajectory at {path.name}:{offset}.")
                yield Trajectory(
                    "opai_bench:" + source, domain, generator, str(path.relative_to(cache)), offset
                )
                offset += len(rows)
                rows.clear()
        if rows:
            raise ValueError(f"Partial trajectory at the end of {path.name}.")


def selected_rows(
    cache: Path, allocations: dict[str, list[Trajectory]], intermediate: list[int]
) -> dict[str, list[dict[str, Any]]]:
    """Read only allocated endpoints and predeclared intermediate versions.

    The returned rows retain source and representation identity, not
    inferred document labels for intermediate trajectories.
    """
    from pyarrow.parquet import ParquetFile

    required: dict[str, dict[int, tuple[str, Trajectory, int]]] = defaultdict(dict)
    for partition, items in allocations.items():
        versions = (*ENDPOINTS, *intermediate) if partition == "evaluation" else ENDPOINTS
        for item in items:
            for version in versions:
                required[item.shard][item.offset + version] = partition, item, version
    result: dict[str, list[dict[str, Any]]] = {name: [] for name in PARTITIONS}
    for shard, positions in sorted(required.items()):
        split = Path(shard).parts[0]
        found = set()
        start = 0
        for batch in ParquetFile(cache / shard).iter_batches(columns=TEXT_COLUMNS, batch_size=128):
            end = start + batch.num_rows
            for offset in sorted(positions.keys() & range(start, end)):
                partition, item, version = positions[offset]
                row = batch.slice(offset - start, 1).to_pylist()[0]
                if (
                    "opai_bench:" + row["document_hash_id"] != item.source
                    or row["domain"] != item.domain
                    or row["generator"] != item.generator
                    or row["version_index"] != version
                ):
                    raise ValueError("Raw record differs from the selected trajectory.")
                (mapped,) = map_row("opai_bench", row, "default", split)
                label = None
                if version in ENDPOINTS:
                    expected = 0 if version == 0 else 1
                    if mapped.label != expected:
                        raise ValueError("Reference endpoint label differs.")
                    label = "human" if expected == 0 else "ai"
                result[partition].append(
                    {
                        "text": mapped.text.replace("\r\n", "\n").replace("\r", "\n"),
                        "label": label,
                        "source_id": mapped.source_id,
                        "source_document_id": item.source,
                        "domain": item.domain,
                        "generator": item.generator,
                        "version_index": version,
                        "reference_ratio": row["ai_sentence_ratio"],
                    }
                )
                found.add(offset)
            start = end
        if found != set(positions):
            raise ValueError(f"Missing allocated rows in {shard}.")
    for rows in result.values():
        rows.sort(key=lambda row: (row["domain"], row["source_document_id"], row["version_index"]))
    return result


def cohort_summary(rows: list[dict[str, Any]]) -> dict[str, Any]:
    """Describe the attempted cohort without publishing text or source identifiers."""
    endpoints = [row for row in rows if row["label"] is not None]
    sources = {row["source_document_id"] for row in endpoints}
    by_domain = Counter(row["domain"] for row in endpoints if row["label"] == "human")
    generators = Counter(row["generator"] for row in endpoints if row["label"] == "human")
    return {
        "source_groups": len(sources),
        "source_groups_sha256": json_digest(sorted(sources)),
        "human_endpoints": sum(row["label"] == "human" for row in rows),
        "ai_endpoints": sum(row["label"] == "ai" for row in rows),
        "intermediate_rows": sum(row["label"] is None for row in rows),
        "domain_source_groups": dict(by_domain),
        "generator_source_groups": dict(generators),
    }


def prepare(cache: Path, work: Path) -> dict[str, Any]:
    """Create a new immutable cohort manifest before scoring any candidate."""
    work = require_external_work(work)
    protocol = read_json(SPEC_DIR / "protocol.json")
    identity = read_json(SPEC_DIR / "opai-shards.json")
    verify_shards(cache, identity)
    work.mkdir(parents=True, exist_ok=False)
    reserved = prior_sources(cache, work)
    allocations = allocate_sources(
        trajectories(cache, "dev"), trajectories(cache, "test"), reserved, protocol
    )
    rows = selected_rows(cache, allocations, protocol["intermediate_versions"])
    paths = {}
    manifest = {
        "schema": "textforensics.detection-power-cohorts/v1",
        "protocol_sha256": file_digest(SPEC_DIR / "protocol.json"),
        "shard_identity_sha256": file_digest(SPEC_DIR / "opai-shards.json"),
        "reserved_source_groups": len(reserved),
        "reserved_source_groups_sha256": json_digest(sorted(reserved)),
        "partitions": {},
        "pairwise_disjointness": {},
    }
    for name in PARTITIONS:
        path = work / f"{name}.jsonl"
        with path.open("x", encoding="utf-8", newline="\n") as handle:
            for row in rows[name]:
                handle.write(
                    json.dumps(
                        row,
                        sort_keys=True,
                        ensure_ascii=False,
                        allow_nan=False,
                        separators=(",", ":"),
                    )
                    + "\n"
                )
        paths[name] = path
        manifest["partitions"][name] = {**cohort_summary(rows[name]), "sha256": file_digest(path)}
    for left, right in combinations(PARTITIONS, 2):
        proof = prove_disjointness(paths[left], paths[right])
        if proof.status != "verified":
            raise ValueError(f"Partition disjointness is unverified: {left}/{right}.")
        manifest["pairwise_disjointness"][f"{left}/{right}"] = {
            "status": proof.status,
            "sample_overlap_count": proof.overlap_count,
            "group_overlap_count": proof.group_overlap_count,
        }
    write_json(work / "cohorts.json", manifest)
    return manifest


def main() -> int:
    """Prepare a new scratch cohort allocation from verified local shards."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--shards", type=Path, required=True)
    parser.add_argument("--work", type=Path, required=True)
    args = parser.parse_args()
    manifest = prepare(args.shards, args.work)
    print(json.dumps(manifest, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
