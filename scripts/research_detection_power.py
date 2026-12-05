"""Execute the preregistered, local CPU representation-probe experiment.

Prepare and commit the aggregate cohort manifest before running. The
research output is not a production detector qualification.
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
from collections import defaultdict
from collections.abc import Sequence
from dataclasses import asdict
from importlib.metadata import version
from pathlib import Path
from typing import Any

from detection_power_models import (
    BASE_CANDIDATES,
    FUSION_FEATURES,
    FrozenEncoder,
    RepresentationBatch,
    all_margins,
    base_margins,
    class_centroids,
    dense_weights,
    fit_base_models,
    fit_fusion_models,
    replay_dense_margins,
    unit_centroid_distances,
)
from detection_power_protocol import (
    PARTITIONS,
    SPEC_DIR,
    DecisionRule,
    conformal_upper_cutoff,
    file_digest,
    fit_decision_rule,
    json_digest,
    read_json,
    require_external_work,
    verdict_counts,
    write_json,
)

from textforensics.features import text_counts


def read_rows(path: Path) -> list[dict[str, Any]]:
    """Read the exact frozen cohort, adding observed word counts locally."""
    rows = []
    with path.open(encoding="utf-8") as handle:
        for line in handle:
            row = json.loads(line)
            row["word_count"] = text_counts(row["text"])["word_count"]
            rows.append(row)
    return rows


def binary_labels(rows: Sequence[dict]) -> list[int]:
    """Translate exact reference endpoint labels; reject intermediate rows."""
    if any(row["label"] not in ("human", "ai") for row in rows):
        raise ValueError("Only reference endpoints can fit a binary candidate.")
    return [int(row["label"] == "ai") for row in rows]


def length_band(words: int, edges: Sequence[int]) -> str:
    """Determine a predeclared word-count condition."""
    low, high = edges
    if words < low:
        return f"under_{low}"
    if words < high:
        return f"{low}_to_{high - 1}"
    return f"{high}_plus"


def condition(row: dict, rule: str, protocol: dict) -> str:
    """Return the calibration cell for an attempted document."""
    if rule == "global":
        return "all"
    if rule == "domain":
        return row["domain"]
    if rule == "domain_length":
        return (
            row["domain"]
            + "/"
            + length_band(row["word_count"], protocol["length_band_edges_words"])
        )
    raise ValueError("Unknown decision rule.")


def fit_rules(rows: list[dict], scores: Sequence[float], protocol: dict) -> dict:
    """Fit the fixed global/domain/length rules on calibration endpoints only."""
    binary_labels(rows)
    result = {}
    for rule in protocol["rules"]:
        cells = defaultdict(list)
        for row, score in zip(rows, scores, strict=True):
            cells[condition(row, rule, protocol)].append((row["label"], float(score)))
        result[rule] = {
            cell: fit_decision_rule(
                [score for _, score in items],
                [label for label, _ in items],
                protocol["ai_like_human_error_target"],
                protocol["human_like_ai_error_target"],
            )
            for cell, items in sorted(cells.items())
        }
    return result


def apply_rule(
    rows: list[dict],
    scores: Sequence[float],
    cells: dict[str, DecisionRule],
    name: str,
    protocol: dict,
) -> list[str]:
    """Withhold both directions when a condition lacks either calibrated bound."""
    results = []
    for row, score in zip(rows, scores, strict=True):
        cell = cells.get(condition(row, name, protocol))
        if cell is None or cell.ai_above is None or cell.human_below is None:
            results.append("abstain")
        else:
            results.append(cell.verdict(float(score)))
    return results


def exact_bounds(successes: int, n: int, alpha: float) -> tuple[float | None, float | None]:
    """Compute one-sided exact binomial lower and upper confidence bounds."""
    from scipy.stats import beta

    if type(n) is not int or type(successes) is not int or not 0 <= successes <= n:
        raise ValueError("Invalid binomial counts.")
    if not 0 < alpha < 1:
        raise ValueError("Invalid binomial confidence level.")
    if n == 0:
        return None, None
    lower = 0.0 if successes == 0 else float(beta.ppf(alpha, successes, n - successes + 1))
    upper = 1.0 if successes == n else float(beta.ppf(1 - alpha, successes + 1, n - successes))
    return lower, upper


def summarize(
    rows: list[dict], scores: Sequence[float], verdicts: Sequence[str], protocol: dict
) -> dict[str, Any]:
    """Report exact attempted counts, conditional ranking, and declared slices."""
    from sklearn.metrics import roc_auc_score

    if len(rows) != len(scores) or len(rows) != len(verdicts):
        raise ValueError("Evaluation dimensions disagree.")
    indexes = [i for i, row in enumerate(rows) if row["label"] is not None]

    def metrics(indices: list[int]) -> dict[str, Any]:
        labels = [rows[i]["label"] for i in indices]
        margins = [float(scores[i]) for i in indices]
        counts = verdict_counts(labels, [verdicts[i] for i in indices])
        result = {"counts": counts, "auroc": None}
        if len(set(labels)) == 2:
            result["auroc"] = float(roc_auc_score([label == "ai" for label in labels], margins))
        return result

    slices = {}
    for name, key in (
        ("domain", lambda row: row["domain"]),
        ("generator", lambda row: row["generator"]),
        ("length", lambda row: length_band(row["word_count"], protocol["length_band_edges_words"])),
        (
            "unseen_generator",
            lambda row: "unseen" if row["generator"] == protocol["unseen_generator"] else "seen",
        ),
    ):
        groups = defaultdict(list)
        for index in indexes:
            groups[key(rows[index])].append(index)
        slices[name] = {cell: metrics(ids) for cell, ids in sorted(groups.items())}

    # Separate, exploratory confidence calculations per candidate/rule.
    # No multiple-candidate selection or qualification claim is made.
    criteria = protocol["criteria"]
    alpha = criteria["familywise_alpha"] / (4 * len(protocol["domains"]))
    for value in slices["domain"].values():
        human, ai = value["counts"]["human"], value["counts"]["ai"]
        _, fpr = exact_bounds(human["ai_like"], human["attempted"], alpha)
        recall, _ = exact_bounds(ai["ai_like"], ai["attempted"], alpha)
        human_cov, _ = exact_bounds(
            human["ai_like"] + human["human_like"], human["attempted"], alpha
        )
        ai_cov, _ = exact_bounds(ai["ai_like"] + ai["human_like"], ai["attempted"], alpha)
        checks = (
            (fpr, criteria["human_fpr_ceiling"], "upper"),
            (recall, criteria["ai_recall_floor"], "lower"),
            (human_cov, criteria["human_decision_coverage_floor"], "lower"),
            (ai_cov, criteria["ai_decision_coverage_floor"], "lower"),
        )
        value["exploratory_domain_bounds"] = {
            "alpha_per_check": alpha,
            "human_fpr_upper": fpr,
            "ai_recall_lower": recall,
            "human_coverage_lower": human_cov,
            "ai_coverage_lower": ai_cov,
            "all_criteria_met": all(
                bound is not None and (bound <= target if side == "upper" else bound >= target)
                for bound, target, side in checks
            ),
        }
    return {"overall": metrics(indexes), "slices": slices}


def intermediate_diagnostics(rows: list[dict], scores: Sequence[float]) -> dict[str, Any]:
    """Measure raw score ordering across matched endpoint/intermediate trajectories."""
    groups = defaultdict(dict)
    for row, score in zip(rows, scores, strict=True):
        groups[row["source_document_id"]][row["version_index"]] = float(score)
    n = len(groups)
    if any(set(values) != {0, 4, 8} for values in groups.values()):
        raise ValueError("Incomplete predeclared trajectory.")
    return {
        "source_groups": n,
        "strictly_increasing": sum(v[0] < v[4] < v[8] for v in groups.values()),
        "intermediate_between_endpoints_inclusive": sum(
            min(v[0], v[8]) <= v[4] <= max(v[0], v[8]) for v in groups.values()
        ),
        "ai_endpoint_above_human_endpoint": sum(v[8] > v[0] for v in groups.values()),
        "interpretation": "Raw margin ordering, not an AI fraction or localization qualification.",
    }


def cached_embeddings(
    name: str, rows: list[dict], work: Path, encoder: FrozenEncoder, identity: dict
) -> RepresentationBatch:
    """Use only a cache whose exact corpus, encoder and protocol identities match."""
    import numpy as np

    cache = work / f"{name}-representations.npz"
    metadata = work / f"{name}-representations.json"
    if cache.exists() or metadata.exists():
        if not cache.is_file() or not metadata.is_file():
            raise ValueError(f"Incomplete representation cache: {name}")
        record = read_json(metadata)
        if record["identity"] != identity or record["array_sha256"] != file_digest(cache):
            raise ValueError(f"Representation cache identity differs: {name}")
        with np.load(cache, allow_pickle=False) as data:
            vectors = data["vectors"]
        batch = RepresentationBatch(
            vectors,
            record["tokens"],
            record["covered_tokens"],
            record["windows"],
            record["seconds"],
        )
        if (
            vectors.shape != (len(rows), 384)
            or not np.isfinite(vectors).all()
            or len(batch.tokens) != len(rows)
            or len(batch.covered_tokens) != len(rows)
        ):
            raise ValueError("Cached representation dimensions differ.")
        print(f"{name}: verified cached {len(rows)} document vectors", file=sys.stderr, flush=True)
        return batch
    batch = encoder.embed([row["text"] for row in rows])
    with cache.open("xb") as handle:
        np.savez_compressed(handle, vectors=batch.vectors)
    write_json(
        metadata,
        {
            "identity": identity,
            "array_sha256": file_digest(cache),
            "tokens": batch.tokens,
            "covered_tokens": batch.covered_tokens,
            "windows": batch.windows,
            "seconds": batch.seconds,
        },
    )
    print(
        f"{name}: encoded {len(rows)} documents, {batch.windows} windows in {batch.seconds:.1f}s",
        file=sys.stderr,
        flush=True,
    )
    return batch


def lexical_fingerprint(model: Any) -> str:
    """Fingerprint fitted lexical features without publishing their vocabulary."""
    vectorizer, classifier = (
        model.named_steps["tfidfvectorizer"],
        model.named_steps["logisticregression"],
    )
    return json_digest(
        {
            "vocabulary": {key: int(value) for key, value in vectorizer.vocabulary_.items()},
            "idf": vectorizer.idf_.tolist(),
            "coefficients": classifier.coef_[0].tolist(),
            "intercept": float(classifier.intercept_[0]),
        }
    )


def encoder_from_protocol(directory: Path, protocol: dict, identity: dict) -> FrozenEncoder:
    """Load the exact predeclared document-independent CPU encoder."""
    if protocol["encoder_batch_scope"] != "within_document":
        raise ValueError("The protocol must isolate encoder batches within documents.")
    return FrozenEncoder(
        directory,
        identity,
        content_tokens=protocol["window_content_tokens"],
        max_windows=protocol["max_document_windows"],
        batch_windows=protocol["encoder_batch_windows"],
        threads=protocol["cpu_threads"],
    )


def fit_unseen_domain_folds(rows: dict, features: dict, protocol: dict) -> dict:
    """Freeze models and cutoffs without any observations from their target domain."""
    folds = {}
    for domain in protocol["domains"]:
        indices = {
            name: [i for i, row in enumerate(rows[name]) if row["domain"] != domain]
            for name in ("fit", "fusion", "calibration")
        }

        def subset(name, indexes=indices):
            selected = indexes[name]
            return (
                [rows[name][i] for i in selected],
                features[name].vectors[selected].astype("float64"),
            )

        fit_rows, fit_vectors = subset("fit")
        models = fit_base_models(
            [row["text"] for row in fit_rows], binary_labels(fit_rows), fit_vectors, protocol
        )
        fusion_rows, fusion_vectors = subset("fusion")
        base = base_margins(models, [row["text"] for row in fusion_rows], fusion_vectors)
        fusion = fit_fusion_models(base, binary_labels(fusion_rows), protocol["logistic_C"])
        calibration_rows, calibration_vectors = subset("calibration")
        margins = all_margins(
            models, fusion, [row["text"] for row in calibration_rows], calibration_vectors
        )
        rules = {
            name: fit_decision_rule(
                margins[name].tolist(),
                [row["label"] for row in calibration_rows],
                protocol["ai_like_human_error_target"],
                protocol["human_like_ai_error_target"],
            )
            for name in protocol["leave_one_domain_out_candidates"]
        }
        folds[domain] = {
            "models": models,
            "fusion": fusion,
            "rules": rules,
            "source_groups": {
                name: len({rows[name][i]["source_document_id"] for i in ids})
                for name, ids in indices.items()
            },
        }
        print(f"Frozen unseen-domain fold: {domain}", file=sys.stderr, flush=True)
    return folds


def frozen_fold_record(fold: dict) -> dict:
    """Record model identities and global calibrated bounds before evaluation."""
    models = fold["models"]
    return {
        "source_groups": fold["source_groups"],
        "word_sha256": lexical_fingerprint(models["word"]),
        "character_sha256": lexical_fingerprint(models["character"]),
        "stylometry": dense_weights(models["stylometry"]),
        "representation": dense_weights(models["representation"]),
        "fusion": dense_weights(fold["fusion"]["fusion"]),
        "rules": {name: asdict(rule) for name, rule in fold["rules"].items()},
    }


def evaluate_unseen_domain_folds(
    folds: dict, evaluation: list[dict], vectors: Any, protocol: dict
) -> dict:
    """Evaluate each target domain with its already-frozen out-of-domain models."""
    results = {}
    for domain, fold in folds.items():
        indices = [index for index, row in enumerate(evaluation) if row["domain"] == domain]
        rows = [evaluation[index] for index in indices]
        margins = all_margins(
            fold["models"],
            fold["fusion"],
            [row["text"] for row in rows],
            vectors[indices].astype("float64"),
        )
        candidates = {}
        for name, rule in fold["rules"].items():
            verdicts = apply_rule(rows, margins[name], {"all": rule}, "global", protocol)
            candidates[name] = {
                "calibration_rule": asdict(rule),
                "metrics": summarize(rows, margins[name], verdicts, protocol),
                "intermediate_diagnostics": intermediate_diagnostics(rows, margins[name]),
            }
        results[domain] = {"fit_source_groups": fold["source_groups"], "candidates": candidates}
    return results


def evaluate_builtin(evaluation: list[dict], protocol: dict) -> dict:
    """Measure the unmodified native heuristic on the same attempted documents."""
    from textforensics.detectors import BuiltinHeuristicDetector

    detector = BuiltinHeuristicDetector()
    scores, verdicts = [], []
    for row in evaluation:
        observation = detector.detect(row["text"])
        if observation.score is None:
            raise ValueError("Unexpected scoreless built-in comparison observation.")
        scores.append(observation.score)
        verdicts.append(observation.verdict)
    return {
        "detector_id": detector.detector_id,
        "detector_version": detector.detector_version,
        "metrics": summarize(evaluation, scores, verdicts, protocol),
        "intermediate_diagnostics": intermediate_diagnostics(evaluation, scores),
    }


def verify_frozen_replay(previous: dict, current: dict, *, reporting_replay: bool) -> bool:
    """Require exact scientific parameters; explicitly permit a reporting-only code identity change."""
    if previous == current:
        return False
    scientific_previous = {
        key: value for key, value in previous.items() if key != "implementation_files"
    }
    scientific_current = {
        key: value for key, value in current.items() if key != "implementation_files"
    }
    if not reporting_replay or scientific_previous != scientific_current:
        raise ValueError("Fitted model parameters differ from the frozen pre-evaluation artifact.")
    return True


def run_study(
    work: Path, encoder_directory: Path, output: Path, *, reporting_replay: bool = False
) -> dict:
    """Run the immutable cohort plan; fit, fuse and calibrate before evaluation."""
    import numpy as np
    from threadpoolctl import threadpool_limits

    work = require_external_work(work)
    protocol = read_json(SPEC_DIR / "protocol.json")
    encoder_identity = read_json(SPEC_DIR / "encoder.json")
    manifest = read_json(work / "cohorts.json")
    if manifest != read_json(SPEC_DIR / "cohorts.json"):
        raise ValueError("The cohort manifest differs from the preregistered allocation.")
    if manifest["protocol_sha256"] != file_digest(SPEC_DIR / "protocol.json"):
        raise ValueError("The predeclared protocol differs.")
    for name in PARTITIONS:
        if file_digest(work / f"{name}.jsonl") != manifest["partitions"][name]["sha256"]:
            raise ValueError(f"Frozen cohort differs: {name}")
    if tuple(protocol["candidates"]) != (*BASE_CANDIDATES, *FUSION_FEATURES):
        raise ValueError("The candidate inventory differs from the protocol.")
    encoder = encoder_from_protocol(encoder_directory, protocol, encoder_identity)
    features: dict[str, RepresentationBatch] = {}
    rows: dict[str, list[dict]] = {}
    margins: dict[str, dict] = {}
    script_directory = Path(__file__).resolve().parent
    implementation_files = {
        name: file_digest(script_directory / name)
        for name in (
            "detection_power_protocol.py",
            "prepare_detection_power.py",
            "detection_power_models.py",
            "research_detection_power.py",
        )
    }
    source_revision = subprocess.check_output(
        ["git", "-C", str(script_directory.parent), "rev-parse", "HEAD"], text=True
    ).strip()
    cache_identity = {
        "encoder_identity_sha256": file_digest(SPEC_DIR / "encoder.json"),
        "protocol_sha256": manifest["protocol_sha256"],
    }

    def load(name: str) -> None:
        rows[name] = read_rows(work / f"{name}.jsonl")
        features[name] = cached_embeddings(
            name,
            rows[name],
            work,
            encoder,
            {**cache_identity, "cohort_sha256": manifest["partitions"][name]["sha256"]},
        )

    def texts(name: str) -> list[str]:
        return [row["text"] for row in rows[name]]

    with threadpool_limits(limits=protocol["cpu_threads"]):
        load("fit")
        models = fit_base_models(
            texts("fit"),
            binary_labels(rows["fit"]),
            features["fit"].vectors.astype(np.float64),
            protocol,
        )
        load("fusion")
        margins["fusion"] = base_margins(
            models, texts("fusion"), features["fusion"].vectors.astype(np.float64)
        )
        fusion_models = fit_fusion_models(
            margins["fusion"], binary_labels(rows["fusion"]), protocol["logistic_C"]
        )
        load("calibration")
        margins["calibration"] = all_margins(
            models,
            fusion_models,
            texts("calibration"),
            features["calibration"].vectors.astype(np.float64),
        )
        rules = {
            name: fit_rules(rows["calibration"], scores, protocol)
            for name, scores in margins["calibration"].items()
        }
        centroids = class_centroids(features["fit"].vectors, binary_labels(rows["fit"]))
        ood_cutoff = conformal_upper_cutoff(
            unit_centroid_distances(centroids, features["calibration"].vectors).tolist(),
            protocol["ood_distance_tail"],
        )
        if ood_cutoff is None:
            raise ValueError("Insufficient calibration data for the predeclared OOD diagnostic.")
        folds = fit_unseen_domain_folds(rows, features, protocol)
        frozen = {
            "schema": "textforensics.research-frozen-probe/v1",
            "research_only": True,
            "encoder": encoder_identity,
            "protocol": protocol,
            "cohorts_sha256": file_digest(work / "cohorts.json"),
            "implementation_files": implementation_files,
            "base_models": {
                "word": lexical_fingerprint(models["word"]),
                "character": lexical_fingerprint(models["character"]),
                "representation": dense_weights(models["representation"]),
                "stylometry": dense_weights(models["stylometry"]),
            },
            "fusion_models": {
                name: {"features": list(FUSION_FEATURES[name]), **dense_weights(model)}
                for name, model in fusion_models.items()
            },
            "calibration_rules": {
                name: {
                    rule: {cell: asdict(value) for cell, value in cells.items()}
                    for rule, cells in candidate.items()
                }
                for name, candidate in rules.items()
            },
            "unseen_domain_folds": {
                domain: frozen_fold_record(fold) for domain, fold in folds.items()
            },
            "ood_centroids": centroids.tolist(),
            "ood_cutoff": ood_cutoff,
        }
        artifact = work / "frozen-probe.json"
        replayed_reporting = False
        if artifact.exists():
            original_frozen = read_json(artifact)
            replayed_reporting = verify_frozen_replay(
                original_frozen, frozen, reporting_replay=reporting_replay
            )
            frozen = original_frozen
        else:
            if reporting_replay:
                raise ValueError("Reporting replay requires an existing frozen artifact.")
            write_json(artifact, frozen)
        # Only now open evaluation rows and perform model inference.
        load("evaluation")
        margins["evaluation"] = all_margins(
            models,
            fusion_models,
            texts("evaluation"),
            features["evaluation"].vectors.astype(np.float64),
        )
        replay = replay_dense_margins(
            frozen["base_models"]["representation"], features["evaluation"].vectors
        )
        if not np.allclose(replay, margins["evaluation"]["representation"], rtol=1e-10, atol=1e-10):
            raise ValueError(
                "Transparent numeric representation replay differs from the fitted probe."
            )

    evaluation = rows["evaluation"]
    result = {
        "schema": "textforensics.research-detection-power-result/v1",
        "status": "exploratory_not_qualified",
        "source_revision": source_revision,
        "implementation_files": implementation_files,
        "frozen_implementation_files": frozen["implementation_files"],
        "reporting_only_replay": replayed_reporting,
        "protocol_sha256": manifest["protocol_sha256"],
        "cohorts_sha256": file_digest(work / "cohorts.json"),
        "frozen_probe_sha256": file_digest(artifact),
        "encoder": encoder_identity,
        "versions": {
            name: version(name)
            for name in ("numpy", "scipy", "scikit-learn", "onnxruntime", "tokenizers", "pyarrow")
        },
        "cpu_threads": protocol["cpu_threads"],
        "observations": {
            name: {
                "documents": len(batch.tokens),
                "windows": batch.windows,
                "content_tokens": sum(batch.tokens),
                "covered_content_tokens": sum(batch.covered_tokens),
                "encoding_seconds": batch.seconds,
            }
            for name, batch in features.items()
        },
        "candidates": {},
        "fusion_base_margin_correlation": {
            "features": list(BASE_CANDIDATES),
            "matrix": np.corrcoef([margins["fusion"][name] for name in BASE_CANDIDATES]).tolist(),
        },
        "fusion_weights": {
            name: {
                "features": value["features"],
                "standardized_coefficients": value["coefficients"],
            }
            for name, value in frozen["fusion_models"].items()
        },
        "criteria": protocol["criteria"],
        "limitations": protocol["scientific_limits"],
    }
    for name, scores in margins["evaluation"].items():
        candidate = {
            "decision_rules": {},
            "intermediate_diagnostics": intermediate_diagnostics(evaluation, scores),
        }
        for rule, cells in rules[name].items():
            verdicts = apply_rule(evaluation, scores, cells, rule, protocol)
            candidate["decision_rules"][rule] = {
                "cells": {key: asdict(value) for key, value in cells.items()},
                "metrics": summarize(evaluation, scores, verdicts, protocol),
            }
        result["candidates"][name] = candidate
    distances = unit_centroid_distances(centroids, features["evaluation"].vectors)
    base = apply_rule(
        evaluation, margins["evaluation"]["fusion"], rules["fusion"]["domain"], "domain", protocol
    )
    gated = [
        verdict if distance <= ood_cutoff else "abstain"
        for verdict, distance in zip(base, distances, strict=True)
    ]
    result["ood_diagnostic"] = {
        "cutoff": ood_cutoff,
        "evaluation_endpoints_withheld_by_distance": int(
            sum(
                row["label"] is not None and distance > ood_cutoff
                for row, distance in zip(evaluation, distances, strict=True)
            )
        ),
        "fusion_domain_ood_gated": summarize(
            evaluation, margins["evaluation"]["fusion"], gated, protocol
        ),
    }
    with threadpool_limits(limits=protocol["cpu_threads"]):
        result["unseen_domain_folds"] = evaluate_unseen_domain_folds(
            folds, evaluation, features["evaluation"].vectors, protocol
        )
        result["builtin_native"] = evaluate_builtin(evaluation, protocol)
    write_json(output, result)
    return result


def score_research_probe(artifact: Path, encoder_directory: Path, text: str) -> dict:
    """Replay a local frozen representation probe without issuing a production verdict."""
    saved = read_json(artifact)
    if (
        saved["schema"] != "textforensics.research-frozen-probe/v1"
        or saved["research_only"] is not True
    ):
        raise ValueError("Expected an explicitly research-only frozen probe.")
    if saved["encoder"] != read_json(SPEC_DIR / "encoder.json"):
        raise ValueError("The saved encoder differs from the preregistered identity.")
    if saved["protocol"] != read_json(SPEC_DIR / "protocol.json"):
        raise ValueError("The saved protocol differs from the preregistered research protocol.")
    encoder = encoder_from_protocol(encoder_directory, saved["protocol"], saved["encoder"])
    batch = encoder.embed([text])
    score = float(replay_dense_margins(saved["base_models"]["representation"], batch.vectors)[0])
    return {
        "research_only": True,
        "score": score,
        "score_semantics": "raw frozen-representation decision margin; not an authorship probability",
        "verdict": "abstain",
        "reason": "This research candidate has not been independently qualified.",
        "content_tokens": batch.tokens[0],
        "covered_content_tokens": batch.covered_tokens[0],
    }


def main() -> int:
    """Run or replay the explicit research-only local candidate."""
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    study = sub.add_parser("run")
    study.add_argument("--work", type=Path, required=True)
    study.add_argument("--encoder", type=Path, required=True)
    study.add_argument("--output", type=Path, required=True)
    study.add_argument("--reporting-replay", action="store_true")
    score = sub.add_parser("score")
    score.add_argument("--artifact", type=Path, required=True)
    score.add_argument("--encoder", type=Path, required=True)
    score.add_argument("--text-file", type=Path, required=True)
    args = parser.parse_args()
    for variable in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS"):
        os.environ[variable] = "1"
    if args.command == "run":
        result = run_study(
            args.work, args.encoder, args.output, reporting_replay=args.reporting_replay
        )
        print(json.dumps({"status": result["status"], "candidates": list(result["candidates"])}))
    else:
        print(
            json.dumps(
                score_research_probe(
                    args.artifact, args.encoder, args.text_file.read_text(encoding="utf-8")
                ),
                indent=2,
            )
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
