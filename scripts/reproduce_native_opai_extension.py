"""Reproduce the 512-source CPU follow-up from the pinned OpAI-Bench Parquet shards.

Install pyarrow for this research script. Downloaded shards and raw endpoints
stay in a temporary directory unless --shards points at an existing cache.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import shutil
import sys
import tempfile
from functools import lru_cache
from pathlib import Path
from urllib.request import urlopen

from reproduce_native_opai import DOMAINS, OUTCOMES, REVISION, SPLIT_ROWS, write_split
from reproduce_native_opai import REFERENCE as PILOT_REFERENCE

from textforensics.analysis_input import CANONICAL_LF
from textforensics.benchmark import benchmark_native_jsonl, dataset_sha256
from textforensics.datasets import get_spec, map_row
from textforensics.verify import verify_benchmark

SHARDS_PER_SPLIT = {"dev": 12, "test": 16}
BLOCKS = 160
PAIRS_PER_DOMAIN = 128
SELECTION_SEED = "textforensics-opai-extension-20261203:"
REFERENCE = PILOT_REFERENCE.with_name("opai-native-extension.json")


def load_shards(root: Path) -> None:
    """Fetch missing shards at the pinned revision and check their published digests."""
    dataset = get_spec("opai_bench").hf_id
    host = "https://huggingface.co"
    with urlopen(
        f"{host}/api/datasets/{dataset}/tree/{REVISION}?recursive=true", timeout=60
    ) as response:
        files = json.load(response)
    for split in SPLIT_ROWS:
        prefix = f"viewer/default/{split}/"
        shards = sorted(
            (
                item
                for item in files
                if item["path"].startswith(prefix) and item["path"].endswith(".parquet")
            ),
            key=lambda item: item["path"],
        )
        expected_shards = SHARDS_PER_SPLIT[split]
        if len(shards) != expected_shards:
            raise ValueError(
                f"Expected {expected_shards} pinned shards for {split}, found {len(shards)}."
            )
        directory = root / split
        directory.mkdir(parents=True, exist_ok=True)
        for entry in shards:
            path = directory / Path(entry["path"]).name
            if not path.exists():
                url = f"{host}/datasets/{dataset}/resolve/{REVISION}/{entry['path']}?download=true"
                with tempfile.TemporaryDirectory(dir=directory) as staging:
                    staged = Path(staging) / path.name
                    with urlopen(url, timeout=60) as response, staged.open("xb") as handle:
                        shutil.copyfileobj(response, handle)
                    if dataset_sha256(staged) != entry["lfs"]["oid"]:
                        raise ValueError(
                            f"Downloaded shard differs from the pinned digest: {path.name}."
                        )
                    staged.replace(path)
            elif dataset_sha256(path) != entry["lfs"]["oid"]:
                raise ValueError(f"Cached shard differs from the pinned digest: {path.name}.")


class ParquetRows:
    """Read exact viewer row spans from the original shard order."""

    def __init__(self, path: Path) -> None:
        try:
            from pyarrow.parquet import ParquetFile
        except ImportError as exc:
            raise ValueError("Install pyarrow to reproduce the pinned Parquet study.") from exc
        self.groups = {}
        for split, expected in SPLIT_ROWS.items():
            boundaries = []
            count = 0
            for shard in sorted((path / split).glob("*.parquet")):
                parquet = ParquetFile(shard)
                for i in range(parquet.num_row_groups):
                    end = count + parquet.metadata.row_group(i).num_rows
                    boundaries.append((count, end, parquet, i))
                    count = end
            if count != expected:
                raise ValueError(f"Expected {expected} pinned {split} rows, found {count}.")
            self.groups[split] = boundaries

    @staticmethod
    @lru_cache(maxsize=2)
    def _row_group(parquet, index):
        return parquet.read_row_group(index)

    def rows(
        self, dataset: str, config: str, split: str, *, offset: int, length: int
    ) -> list[dict]:
        if dataset != get_spec("opai_bench").hf_id or config != "default":
            raise ValueError(
                "The local shards contain the pinned OpAI-Bench default configuration."
            )
        rows = []
        for start, end, parquet, index in self.groups[split]:
            lower, upper = max(start, offset), min(end, offset + length)
            if lower < upper:
                rows.extend(
                    self._row_group(parquet, index).slice(lower - start, upper - lower).to_pylist()
                )
        return rows


def select_pairs(
    client: ParquetRows, reserved: set[str]
) -> dict[str, dict[str, tuple[dict, dict]]]:
    groups: dict[str, dict[str, tuple[dict, dict]]] = {name: {} for name in DOMAINS}
    dataset = get_spec("opai_bench").hf_id
    for block in range(BLOCKS):
        offset = 9 * ((SPLIT_ROWS["test"] // 9 - 8) * block // (BLOCKS - 1))
        rows = client.rows(dataset, "default", "test", offset=offset, length=72)
        for start in range(0, 72, 9):
            family = rows[start : start + 9]
            source, domain = family[0]["document_hash_id"], family[0]["domain"]
            if any(
                row["document_hash_id"] != source
                or row["domain"] != domain
                or row["version_index"] != i
                for i, row in enumerate(family)
            ):
                raise ValueError(f"Inconsistent trajectory at test row {offset + start}.")
            if f"opai_bench:{source}" not in reserved:
                rank = hashlib.sha256((SELECTION_SEED + source).encode()).hexdigest()
                groups[domain].setdefault(rank, (family[0], family[-1]))
    if any(len(sources) < PAIRS_PER_DOMAIN for sources in groups.values()):
        raise ValueError("The selection must contain 128 eligible sources in every domain.")
    return groups


def measure_extension(client: ParquetRows, work: Path) -> dict:
    dev, test, reserved_path = (work / f"{name}.jsonl" for name in ("dev", "test", "reserved"))
    write_split(client, "dev", dev)
    write_split(client, "test", test)
    original = json.loads(PILOT_REFERENCE.read_text(encoding="utf-8"))["disjointness_proof"]
    if (dataset_sha256(dev), dataset_sha256(test)) != (
        original["training_hash"],
        original["evaluation_hash"],
    ):
        raise ValueError("Pinned Parquet shards did not reproduce both archived pilot files.")
    reserved_path.write_bytes(dev.read_bytes() + test.read_bytes())
    reserved = {
        json.loads(line)["source_document_id"]
        for line in reserved_path.read_text(encoding="utf-8").splitlines()
    }
    groups = select_pairs(client, reserved)
    report = {
        "dataset_revision": REVISION,
        "outcomes": list(OUTCOMES),
        "reserved_sha256": dataset_sha256(reserved_path),
        "slices": {},
    }
    for name, sources in groups.items():
        evaluation = work / f"{name}.jsonl"
        with evaluation.open("x", encoding="utf-8", newline="\n") as handle:
            for rank in sorted(sources)[:PAIRS_PER_DOMAIN]:
                for expected, endpoint in zip(("human", "ai"), sources[rank], strict=True):
                    (sample,) = map_row("opai_bench", endpoint, "default", "test")
                    row = sample.to_benchmark_row()
                    if row["label"] != expected:
                        raise ValueError(f"Unexpected {name} endpoint label.")
                    handle.write(
                        json.dumps(row, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
                        + "\n"
                    )
        result = benchmark_native_jsonl(
            evaluation,
            development_path=reserved_path,
            analysis_profile=CANONICAL_LF,
            pair_by="source_document_id",
        )
        verification = verify_benchmark(
            result, native_split=(reserved_path, evaluation), rerun_native=True
        )
        if not verification["valid"]:
            raise ValueError(f"Could not reproduce the {name} benchmark: {verification['errors']}")
        report["slices"][name] = {
            "pairs": result["pair_count"],
            "evaluation_sha256": result["benchmark"]["dataset_sha256"],
            "assignment_sha256": result["assignment_sha256"],
            "transitions": [
                [result["transitions"][human][ai] for ai in OUTCOMES] for human in OUTCOMES
            ],
        }
    return report


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--shards",
        type=Path,
        help="Use this directory to cache the pinned dev and test Parquet shards.",
    )
    args = parser.parse_args()
    expected = json.loads(REFERENCE.read_text(encoding="utf-8"))
    with tempfile.TemporaryDirectory(prefix="textforensics-opai-extension-") as temporary:
        work = Path(temporary)
        shards = work / "shards" if args.shards is None else args.shards
        load_shards(shards)
        actual = measure_extension(ParquetRows(shards), work)
    if actual != expected:
        print("The follow-up differs from the recorded split or paired verdicts.", file=sys.stderr)
        return 1
    print("Reproduced all four verdict matrices for 512 additional OpAI-Bench source pairs.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
