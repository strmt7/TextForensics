"""Reproduce the published OpAI-Bench endpoint pilot with a CPU and the public viewer.

Run from a checkout with TextForensics installed. Raw endpoint text is used
only in a temporary directory. The checked-in result contains aggregate counts.
"""

from __future__ import annotations

import argparse
import json
import sys
import tempfile
from contextlib import ExitStack
from pathlib import Path
from typing import Any, Protocol, TextIO

from textforensics.analysis_input import CANONICAL_LF
from textforensics.atomic_io import write_text_output
from textforensics.benchmark import benchmark_native_jsonl
from textforensics.datasets import DatasetFetchError, DatasetsServerClient, get_spec, map_row
from textforensics.verify import verify_benchmark

REVISION = "072c03c7051409346aaba05168d183cf6d863ee9"
SPLIT_ROWS = {"dev": 42363, "test": 42786}
DOMAINS = ("abstracts", "essays", "news", "reports")
OUTCOMES = ("ai_like", "human_like", "abstain", "failed")
REFERENCE = Path(__file__).resolve().parents[1] / "docs" / "validation" / "opai-native-pilot.json"


class DatasetRows(Protocol):
    def rows(
        self, dataset: str, config: str, split: str, *, offset: int, length: int
    ) -> list[dict]: ...


def write_split(
    client: DatasetRows,
    split: str,
    target: Path,
    *,
    domains: dict[str, TextIO] | None = None,
) -> None:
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
                    line = (
                        json.dumps(
                            sample, sort_keys=True, ensure_ascii=False, separators=(",", ":")
                        )
                        + "\n"
                    )
                    handle.write(line)
                    if domains is not None:
                        domain = normalized.meta.get("domain")
                        if not isinstance(domain, str) or domain not in domains:
                            raise DatasetFetchError(
                                f"Unknown domain at {split} row {offset + start + index}."
                            )
                        domains[domain].write(line)


def measure_pairs(
    client: DatasetsServerClient, directory: Path
) -> tuple[dict[str, Any], dict[str, Any]]:
    """Measure the complete cohort and its four upstream domains with the same rule."""
    dev, test = directory / "dev.jsonl", directory / "test.jsonl"
    write_split(client, "dev", dev)
    slices = {domain: directory / f"{domain}.jsonl" for domain in DOMAINS}
    with ExitStack() as stack:
        handles = {
            domain: stack.enter_context(path.open("x", encoding="utf-8", newline="\n"))
            for domain, path in slices.items()
        }
        write_split(client, "test", test, domains=handles)
    results = {}
    for name, path in {"all": test, **slices}.items():
        result = benchmark_native_jsonl(
            path, development_path=dev, analysis_profile=CANONICAL_LF, pair_by="source_document_id"
        )
        checked = verify_benchmark(result, native_split=(dev, path))
        if not checked["valid"] or checked["pair_files"] != "verified":
            raise ValueError(f"Could not reproduce the {name} split and source assignments.")
        results[name] = result
    summary = {
        "dataset_revision": REVISION,
        "pair_by": "source_document_id",
        "outcomes": list(OUTCOMES),
        "slices": {
            name: {
                "pairs": result["pair_count"],
                "evaluation_sha256": result["benchmark"]["dataset_sha256"],
                "assignment_sha256": result["assignment_sha256"],
                "transitions": [
                    [result["transitions"][human][ai] for ai in OUTCOMES] for human in OUTCOMES
                ],
            }
            for name, result in results.items()
        },
    }
    return results["all"], summary


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--paired-output",
        type=Path,
        help="Write the verified full-cohort paired benchmark JSON to this file.",
    )
    args = parser.parse_args()
    client = DatasetsServerClient(expected_revision=REVISION)
    expected = json.loads(REFERENCE.read_text(encoding="utf-8"))
    expected_pairs = json.loads(
        REFERENCE.with_name("opai-native-pairs.json").read_text(encoding="utf-8")
    )
    with tempfile.TemporaryDirectory(prefix="textforensics-opai-") as directory:
        paired, summary = measure_pairs(client, Path(directory))
    if paired["benchmark"] != expected or summary != expected_pairs:
        print(
            "OpAI-Bench differs from the recorded splits, pair assignments or native verdict counts.",
            file=sys.stderr,
        )
        return 1
    if args.paired_output is not None:
        write_text_output(args.paired_output, json.dumps(paired, indent=2) + "\n")
    print(
        "Reproduced the native verdicts and all four domain transition tables for 128 paired evaluation sources."
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
