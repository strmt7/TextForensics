"""Reproduce the published OpAI-Bench endpoint pilot with a CPU and the public viewer.

Run from a checkout with TextForensics installed. Raw endpoint text is used
only in a temporary directory. The checked-in result contains aggregate counts.
"""

from __future__ import annotations

import json
import sys
import tempfile
from pathlib import Path

from textforensics.analysis_input import CANONICAL_LF
from textforensics.benchmark import benchmark_native_jsonl
from textforensics.datasets import DatasetFetchError, DatasetsServerClient, get_spec, map_row
from textforensics.verify import verify_benchmark

REVISION = "072c03c7051409346aaba05168d183cf6d863ee9"
SPLIT_ROWS = {"dev": 42363, "test": 42786}
REFERENCE = Path(__file__).resolve().parents[1] / "docs" / "validation" / "opai-native-pilot.json"


def write_split(client: DatasetsServerClient, split: str, target: Path) -> None:
    """Select eight consecutive nine-version trajectories at each of 16 fixed offsets."""
    spec = get_spec("opai_bench")
    trajectories = SPLIT_ROWS[split] // 9
    seen = set()
    with target.open("x", encoding="utf-8", newline="\n") as handle:
        for block in range(16):
            offset = 9 * ((trajectories - 8) * block // 15)
            page = client.rows(spec.hf_id, "default", split, offset=offset, length=72)
            if len(page) != 72:
                raise DatasetFetchError(f"Incomplete OpAI-Bench block at {split} row {offset}.")
            for start in range(0, 72, 9):
                family = page[start : start + 9]
                source = family[0].get("document_hash_id")
                if not source or any(
                    row.get("document_hash_id") != source
                    or row.get("version") != f"v{index}"
                    or row.get("version_index") != index
                    for index, row in enumerate(family)
                ):
                    raise DatasetFetchError(
                        f"Inconsistent trajectory at {split} row {offset + start}."
                    )
                for index, expected in ((0, "human"), (8, "ai")):
                    (normalized,) = map_row("opai_bench", family[index], "default", split)
                    sample = normalized.to_benchmark_row()
                    if (
                        sample["label"] != expected
                        or not normalized.source_id
                        or normalized.source_id in seen
                    ):
                        raise DatasetFetchError(
                            f"Unexpected endpoint at {split} row {offset + start + index}."
                        )
                    seen.add(normalized.source_id)
                    handle.write(
                        json.dumps(
                            sample, sort_keys=True, ensure_ascii=False, separators=(",", ":")
                        )
                        + "\n"
                    )


def main() -> int:
    client = DatasetsServerClient(expected_revision=REVISION)
    expected = json.loads(REFERENCE.read_text(encoding="utf-8"))
    with tempfile.TemporaryDirectory(prefix="textforensics-opai-") as directory:
        dev, test = (Path(directory) / f"{name}.jsonl" for name in ("dev", "test"))
        write_split(client, "dev", dev)
        write_split(client, "test", test)
        actual = benchmark_native_jsonl(test, development_path=dev, analysis_profile=CANONICAL_LF)
        verification = verify_benchmark(actual, native_split=(dev, test))
    if actual != expected or not verification["valid"] or verification["split_files"] != "verified":
        print(
            "OpAI-Bench pilot differs from the recorded split or native verdict counts.",
            file=sys.stderr,
        )
        return 1
    print(
        "Reproduced both split fingerprints and all native verdict counts for 128 paired evaluation sources."
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
