"""Compare the exact pretrained quantized and full-precision CPU artifacts."""

from __future__ import annotations

import argparse
import subprocess
from copy import copy
from pathlib import Path

from detection_power_models import replay_dense_margins
from detection_power_protocol import SPEC_DIR, file_digest, json_digest, rank, read_json, write_json
from research_detection_power import encoder_from_protocol, read_rows


def select_development_rows(
    rows: list[dict], specification: dict, domains: list[str]
) -> list[dict]:
    """Choose paired fit sources by fixed metadata-only rank before any inference."""
    result = []
    for domain in domains:
        groups = {
            row["source_document_id"]
            for row in rows
            if row["domain"] == domain and row["label"] == "human"
        }
        chosen = sorted(groups, key=lambda source: rank(specification["selection_seed"], source))[
            : specification["paired_sources_per_domain"]
        ]
        if len(chosen) != specification["paired_sources_per_domain"]:
            raise ValueError("Insufficient paired development sources.")
        for source in chosen:
            pair = [row for row in rows if row["source_document_id"] == source]
            if len(pair) != 2 or {row["label"] for row in pair} != {"human", "ai"}:
                raise ValueError("Expected one binary endpoint of each class.")
            result.extend(sorted(pair, key=lambda row: row["label"]))
    return result


def full_precision_peer(quantized, directory: Path, identity: dict, protocol: dict):
    """Reuse exact document pooling while replacing only the verified encoder session."""
    import onnxruntime as ort

    if set(identity["files"]) != {"onnx/model.onnx", "tokenizer.json"}:
        raise ValueError("Unexpected full-precision artifact inventory.")
    for name, record in identity["files"].items():
        path = directory / Path(name).name
        if path.stat().st_size != record["size_bytes"] or file_digest(path) != record["sha256"]:
            raise ValueError("Full-precision artifact identity differs.")
    expected = read_json(SPEC_DIR / "encoder.json")
    if (
        identity["model_id"] != expected["model_id"]
        or identity["revision"] != expected["revision"]
        or identity["files"]["tokenizer.json"] != expected["files"]["tokenizer.json"]
    ):
        raise ValueError("The peer must preserve the exact tokenizer and model revision.")
    peer = copy(quantized)
    options = ort.SessionOptions()
    options.intra_op_num_threads = protocol["cpu_threads"]
    options.inter_op_num_threads = 1
    options.execution_mode = ort.ExecutionMode.ORT_SEQUENTIAL
    peer.session = ort.InferenceSession(
        str(directory / "model.onnx"), sess_options=options, providers=["CPUExecutionProvider"]
    )
    if (
        peer.session.get_providers() != ["CPUExecutionProvider"]
        or {item.name for item in peer.session.get_inputs()}
        != {item.name for item in quantized.session.get_inputs()}
        or [(item.name, item.shape[-1]) for item in peer.session.get_outputs()]
        != [(item.name, item.shape[-1]) for item in quantized.session.get_outputs()]
    ):
        raise ValueError("Full-precision peer interface differs.")
    return peer


def compare(work: Path, quant_directory: Path, float_directory: Path, output: Path) -> dict:
    """Measure numerical fidelity and repeated CPU inference on fixed fit pairs."""
    import numpy as np
    from threadpoolctl import threadpool_limits

    protocol = read_json(SPEC_DIR / "protocol.json")
    specification = read_json(SPEC_DIR / "precision-protocol.json")
    cohort = read_json(SPEC_DIR / "cohorts.json")
    fit = work / "fit.jsonl"
    if file_digest(fit) != cohort["partitions"]["fit"]["sha256"]:
        raise ValueError("Frozen fit partition differs.")
    frozen = read_json(work / "frozen-probe.json")
    if frozen["cohorts_sha256"] != file_digest(SPEC_DIR / "cohorts.json"):
        raise ValueError("Frozen probe belongs to another cohort.")
    rows = select_development_rows(read_rows(fit), specification, protocol["domains"])
    selection = json_digest([row["source_id"] for row in rows])
    expected = read_json(SPEC_DIR / "precision-cohort.json")
    if selection != expected["selected_source_ids_sha256"] or len(rows) != expected["documents"]:
        raise ValueError("Precision allocation differs from preregistration.")
    quant_identity = read_json(SPEC_DIR / "encoder.json")
    float_identity = read_json(SPEC_DIR / "encoder-fp32.json")
    enc = encoder_from_protocol(quant_directory, protocol, quant_identity)
    peer = full_precision_peer(enc, float_directory, float_identity, protocol)
    encoders = {"quantized": enc, "full_precision": peer}
    picks = {name: [] for name in encoders}
    with threadpool_limits(limits=protocol["cpu_threads"]):
        for model in encoders.values():
            model.embed(["A synthetic field observation."])
        for name in specification["execution_order"]:
            picks[name].append(encoders[name].embed([row["text"] for row in rows]))
    for batches in picks.values():
        if len(batches) != specification["repetitions"]:
            raise ValueError("Precision repetition inventory differs.")
        if not all(np.array_equal(batch.vectors, batches[0].vectors) for batch in batches):
            raise ValueError("Repeated representation vectors differ in the fixed CPU context.")
    quant, precise = picks["quantized"][0], picks["full_precision"][0]
    if (quant.tokens, quant.covered_tokens, quant.windows) != (
        precise.tokens,
        precise.covered_tokens,
        precise.windows,
    ):
        raise ValueError("Precision encoders measured different token windows.")
    cosine = np.sum(quant.vectors * precise.vectors, axis=1)
    weights = frozen["base_models"]["representation"]
    raw_delta = np.abs(
        replay_dense_margins(weights, quant.vectors)
        - replay_dense_margins(weights, precise.vectors)
    )
    result = {
        "schema": "textforensics.research-encoder-precision-result/v1",
        "status": "development_diagnostic_only",
        "source_revision": subprocess.check_output(
            ["git", "-C", str(SPEC_DIR.parents[1]), "rev-parse", "HEAD"], text=True
        ).strip(),
        "implementation_sha256": file_digest(Path(__file__).resolve()),
        "precision_protocol_sha256": file_digest(SPEC_DIR / "precision-protocol.json"),
        "selection_sha256": selection,
        "frozen_probe_sha256": file_digest(work / "frozen-probe.json"),
        "documents": len(rows),
        "windows": quant.windows,
        "content_tokens": sum(quant.tokens),
        "covered_content_tokens": sum(quant.covered_tokens),
        "quantized_model_bytes": quant_identity["files"]["onnx/model_quint8_avx2.onnx"][
            "size_bytes"
        ],
        "full_precision_model_bytes": float_identity["files"]["onnx/model.onnx"]["size_bytes"],
        "encoding_seconds": {
            name: [batch.seconds for batch in batches] for name, batches in picks.items()
        },
        "cosine_similarity": {
            "min": float(cosine.min()),
            "mean": float(cosine.mean()),
            "p05": float(np.quantile(cosine, 0.05)),
        },
        "maximum_vector_component_difference": float(np.abs(quant.vectors - precise.vectors).max()),
        "same_head_absolute_margin_delta": {
            "mean": float(raw_delta.mean()),
            "p95": float(np.quantile(raw_delta, 0.95)),
            "max": float(raw_delta.max()),
        },
        "repeat_vectors_identical": True,
        "limitations": specification["limits"],
    }
    write_json(output, result)
    return result


def main() -> int:
    """Run the pinned development-only experiment."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--work", type=Path, required=True)
    parser.add_argument("--quantized", type=Path, required=True)
    parser.add_argument("--full-precision", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    compare(args.work, args.quantized, args.full_precision, args.output)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
