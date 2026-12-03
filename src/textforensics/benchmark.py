"""JSONL benchmarking and dataset fingerprinting for TextForensics.

Benchmarking scores a JSONL dataset with the built-in heuristic detector,
selects operating thresholds at a target human false-positive rate, and
evaluates a fitted threshold on held-out data. Dataset fingerprinting
provides immutable per-dataset fingerprints and disjointness checks so
training, threshold selection, calibration, and final evaluation stay
disjoint (AGENTS.md rule 12).
"""

from __future__ import annotations

import bisect
import hashlib
import json
import math
from collections import Counter
from collections.abc import Callable, Iterator, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from .analysis_input import CANONICAL_LF, AnalysisProfile, prepare_analysis_text
from .atomic_io import atomic_write_bytes
from .detectors import BuiltinHeuristicDetector, Detector, execute_detector, is_remote_detector
from .engine import analyze_text
from .evidence import DISJOINTNESS_PROOF_V2, DisjointnessProof
from .ledger import canonical_text
from .probe_metrics import wilson_ci

CALIBRATION_SCHEMA = "textforensics.calibration/v1"
FINGERPRINT_SCHEMA = "textforensics.dataset-fingerprint/v1"


class DatasetFormatError(ValueError):
    """Raised when benchmark JSONL is malformed or ambiguous."""


def dataset_sha256(path: str | Path) -> str:
    digest = hashlib.sha256()
    with Path(path).open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _load_scores(
    path: str | Path,
    *,
    strict: bool = True,
) -> tuple[list[tuple[str, float]], int, str]:
    rows: list[tuple[str, float]] = []

    def score_row(label: str, row: dict[str, Any], _line_number: int) -> None:
        score = analyze_text(row["text"], include_robustness=False).score
        rows.append((label, float(score)))

    skipped, digest = _visit_labelled_text(path, score_row, strict=strict)
    return rows, skipped, digest


def _visit_labelled_text(
    path: str | Path, visit: Callable[[str, dict[str, Any], int], None], *, strict: bool
) -> tuple[int, str]:
    """Visit validated rows once and fingerprint the same bytes, including skipped lines."""
    skipped = 0
    digest = hashlib.sha256()
    # Keep the original line endings so UTF-8 round-trips to the bytes scored.
    with Path(path).open("r", encoding="utf-8", newline="") as handle:
        for line_number, line in enumerate(handle, start=1):
            digest.update(line.encode("utf-8"))
            if not line.strip():
                continue
            try:
                row = json.loads(line)
            except json.JSONDecodeError as exc:
                if strict:
                    raise DatasetFormatError(f"Line {line_number} is not valid JSON.") from exc
                skipped += 1
                continue
            if not isinstance(row, dict):
                if strict:
                    raise DatasetFormatError(f"Line {line_number} must be a JSON object.")
                skipped += 1
                continue

            label = str(row.get("label", "")).strip().lower()
            text = row.get("text")
            if label not in {"human", "ai"} or not isinstance(text, str) or not text.strip():
                if strict:
                    raise DatasetFormatError(
                        f"Line {line_number} requires label 'human'/'ai' and non-empty text."
                    )
                skipped += 1
                continue

            visit(label, row, line_number)
    return skipped, digest.hexdigest()


def _metrics(
    rows: list[tuple[str, float]],
    threshold: float,
) -> dict[str, Any]:
    if not math.isfinite(threshold):
        raise ValueError("threshold must be finite.")

    tp = fp = tn = fn = 0
    for label, score in rows:
        pred = "ai" if score >= threshold else "human"
        if label == "ai" and pred == "ai":
            tp += 1
        elif label == "ai":
            fn += 1
        elif pred == "ai":
            fp += 1
        else:
            tn += 1

    total = len(rows)
    accuracy = (tp + tn) / total if total else 0.0
    fpr = fp / (fp + tn) if (fp + tn) else 0.0
    fnr = fn / (fn + tp) if (fn + tp) else 0.0
    tpr = tp / (tp + fn) if (tp + fn) else 0.0
    specificity = tn / (tn + fp) if (tn + fp) else 0.0
    precision = tp / (tp + fp) if (tp + fp) else 0.0

    return {
        "threshold": threshold,
        "evaluated": total,
        "tp": tp,
        "fp": fp,
        "tn": tn,
        "fn": fn,
        "accuracy": round(accuracy, 4),
        "precision": round(precision, 4),
        "true_positive_rate": round(tpr, 4),
        "specificity": round(specificity, 4),
        "false_positive_rate": round(fpr, 4),
        "false_negative_rate": round(fnr, 4),
    }


def benchmark_jsonl(
    path: str | Path,
    threshold: float = 0.5,
    *,
    strict: bool = True,
) -> dict[str, Any]:
    rows, skipped, scored_sha = _load_scores(path, strict=strict)
    result = _metrics(rows, threshold)
    result.update(
        {
            "schema": "textforensics.benchmark-result/v1",
            "dataset_sha256": scored_sha,
            "skipped": skipped,
            "mode": "diagnostic_fixed_threshold",
            "warning": (
                "Built-in analyzers are heuristic baselines. This command does "
                "not make a production-performance claim."
            ),
        }
    )
    return result


def calibrate_threshold_jsonl(
    path: str | Path,
    target_fpr: float = 0.01,
    *,
    strict: bool = True,
) -> dict[str, Any]:
    if not 0 <= target_fpr <= 1:
        raise ValueError("target_fpr must be between 0 and 1.")

    rows, skipped, scored_sha = _load_scores(path, strict=strict)
    humans = [score for label, score in rows if label == "human"]
    ais = [score for label, score in rows if label == "ai"]
    if not humans or not ais:
        raise ValueError("Calibration requires at least one human and one AI sample.")

    best: tuple[tuple[float, float, float], float, float, float] | None = None
    for threshold, fpr, tpr in _threshold_points(_threshold_candidates(rows), humans, ais):
        if fpr <= target_fpr:
            candidate = (tpr, -fpr, -threshold)
            if best is None or candidate > best[0]:
                best = (candidate, threshold, fpr, tpr)

    if best is None:
        raise RuntimeError("No threshold satisfied the target false-positive rate.")

    _, threshold, fpr, tpr = best
    detector = BuiltinHeuristicDetector()
    return {
        "schema": CALIBRATION_SCHEMA,
        "created_at_utc": datetime.now(UTC).isoformat(),
        "detector_id": detector.detector_id,
        "detector_version": detector.detector_version,
        "score_semantics": "higher_means_more_machine_like; uncalibrated pattern score",
        "calibration_method": "threshold_at_target_human_fpr",
        "target_false_positive_rate": target_fpr,
        "recommended_threshold": float(threshold),
        "observed_false_positive_rate": round(float(fpr), 4),
        "observed_true_positive_rate": round(float(tpr), 4),
        "human_samples": len(humans),
        "ai_samples": len(ais),
        "skipped": skipped,
        "calibration_dataset_sha256": scored_sha,
        "classification_rule": "ai_like iff score >= recommended_threshold",
        "mode": "calibration_only_not_final_evaluation",
        "warning": (
            "This artifact is fitted to the supplied calibration corpus. "
            "Evaluate it on a separate held-out dataset before making claims."
        ),
    }


def validate_calibration_artifact(artifact: dict[str, Any]) -> None:
    required = {
        "schema",
        "detector_id",
        "detector_version",
        "recommended_threshold",
        "calibration_dataset_sha256",
    }
    missing = sorted(required - artifact.keys())
    if missing:
        raise ValueError(f"Calibration artifact is missing: {', '.join(missing)}")
    if artifact["schema"] != CALIBRATION_SCHEMA:
        raise ValueError("Unsupported calibration artifact schema.")

    detector = BuiltinHeuristicDetector()
    if artifact["detector_id"] != detector.detector_id:
        raise ValueError("Calibration artifact targets a different detector.")
    if artifact["detector_version"] != detector.detector_version:
        raise ValueError("Calibration artifact targets a different detector version.")

    threshold = artifact["recommended_threshold"]
    if isinstance(threshold, bool) or not isinstance(threshold, (int, float)):
        raise ValueError("Calibration threshold must be numeric.")
    if not math.isfinite(float(threshold)):
        raise ValueError("Calibration threshold must be finite.")

    fingerprint = artifact["calibration_dataset_sha256"]
    if not isinstance(fingerprint, str) or len(fingerprint) != 64:
        raise ValueError("Invalid calibration dataset fingerprint.")
    if any(char not in "0123456789abcdef" for char in fingerprint):
        raise ValueError("Invalid calibration dataset fingerprint.")


def benchmark_with_calibration_jsonl(
    path: str | Path,
    calibration: dict[str, Any],
    *,
    strict: bool = True,
    allow_same_dataset: bool = False,
    disjointness_proof: DisjointnessProof | None = None,
    diagnostic: bool = False,
) -> dict[str, Any]:
    """Evaluate a fitted threshold on evaluation data.

    A ``held_out_evaluation`` requires a verified sample-and-group proof
    for both file fingerprints and a score for every evaluation row.
    With no proof, the mode is ``diagnostic`` and disjointness is unknown.
    A sample-only, contaminated, or unknown proof requires
    ``diagnostic=True``, which records the available overlap. A lenient
    run with skipped rows also requires ``diagnostic=True`` when using a
    verified sample-and-group proof. ``allow_same_dataset`` requests a
    diagnostic evaluation.

    The verified evaluation count must account for both scored and
    skipped rows in a file evaluated against its split proof.
    """
    validate_calibration_artifact(calibration)
    evaluation_sha = dataset_sha256(path)
    if not allow_same_dataset and evaluation_sha == calibration["calibration_dataset_sha256"]:
        raise ValueError(
            "Evaluation dataset matches the calibration dataset. Use a separate "
            "held-out dataset for release-quality validation."
        )

    rows, skipped, scored_sha = _load_scores(path, strict=strict)
    if scored_sha != evaluation_sha:
        raise DatasetFormatError("Evaluation dataset changed between fingerprinting and scoring.")
    result = _metrics(rows, float(calibration["recommended_threshold"]))
    if disjointness_proof is not None:
        if (
            disjointness_proof.evaluation_hash
            and disjointness_proof.evaluation_hash != evaluation_sha
        ):
            raise ValueError("Disjointness proof does not match the evaluation dataset.")
        if (
            disjointness_proof.training_hash
            and disjointness_proof.training_hash != calibration["calibration_dataset_sha256"]
        ):
            raise ValueError("Disjointness proof does not match the calibration dataset.")
    if allow_same_dataset:
        if disjointness_proof is not None:
            status = disjointness_proof.status
            overlap = disjointness_proof.overlap_count
        elif evaluation_sha == calibration["calibration_dataset_sha256"]:
            status = "contaminated"
            overlap = len(rows)
        else:
            status = "unknown"
            overlap = -1
        mode = "diagnostic"
    elif disjointness_proof is None:
        mode = "diagnostic"
        status = "unknown"
        overlap = -1
    elif disjointness_proof.status == "verified":
        if disjointness_proof.group_overlap_count == -1:
            # Held-out mode requires verification at both sample and group level.
            if not diagnostic:
                raise ValueError(
                    "Disjointness group overlap was not evaluated "
                    "(sample-only proof). Refusing to treat sample-only "
                    "datasets as held out."
                )
            mode = "diagnostic"
            status = "verified"
            overlap = 0
        else:
            if not (disjointness_proof.training_hash and disjointness_proof.evaluation_hash):
                raise ValueError("Held-out evaluation requires both dataset fingerprints.")
            complete = _all_evaluation_rows_scored(
                disjointness_proof, len(rows), skipped, diagnostic=diagnostic
            )
            mode = "held_out_evaluation" if complete else "diagnostic"
            status = "verified"
            overlap = 0
    elif disjointness_proof.status == "contaminated":
        if not diagnostic:
            overlap_description = _describe_overlap(
                disjointness_proof.overlap_count, disjointness_proof.group_overlap_count
            )
            raise ValueError(
                f"Contamination detected: {overlap_description} "
                "between calibration and evaluation datasets. "
                "Use disjoint datasets to prevent data leakage."
            )
        mode = "diagnostic"
        status = "contaminated"
        overlap = disjointness_proof.overlap_count
    else:  # unknown proof
        if not diagnostic:
            raise ValueError(
                "Disjointness could not be verified for the evaluation dataset: "
                + "; ".join(disjointness_proof.errors or ("unknown reason",))
                + ". Refusing to treat unverifiable datasets as held out."
            )
        mode = "diagnostic"
        status = "unknown"
        overlap = disjointness_proof.overlap_count
    result.update(
        {
            "schema": "textforensics.benchmark-result/v1",
            "dataset_sha256": evaluation_sha,
            "calibration_dataset_sha256": calibration["calibration_dataset_sha256"],
            "detector_id": calibration["detector_id"],
            "detector_version": calibration["detector_version"],
            "skipped": skipped,
            "mode": mode,
            "disjointness_status": status,
            "overlap_count": overlap,
        }
    )
    return result


def load_calibration_artifact(path: str | Path) -> dict[str, Any]:
    payload = json.loads(Path(path).read_text(encoding="utf-8"))
    if not isinstance(payload, dict):
        raise ValueError("Calibration artifact must be a JSON object.")
    validate_calibration_artifact(payload)
    return payload


# ---------------------------------------------------------------------------
# Dataset fingerprinting and contamination prevention
# (merged from benchmark_fingerprint.py, Phase 2 wave e)
# ---------------------------------------------------------------------------
# Immutable fingerprints track dataset identity so training, threshold
# selection, calibration, and final evaluation stay disjoint (AGENTS.md
# rule 12). The per-sample hashes here are the canonical implementation
# used by the contamination gates.


# The canonical DisjointnessProof lives in evidence.py (the import-base
# module); this module imports it, it does not define a second one (W2
# defect fix, 2026-11-12: the pre-fix duplicate defined here carried
# group_overlap_count + errors while evidence.py's 6-field one did not,
# so the eligibility predicate could not see group overlap). The
# __post_init__ validation moved with the class, unchanged in substance:
# "verified" still allows group_overlap_count in (0, -1) — a sample-only
# proof is a legitimate object — but no consumer may treat it as full
# verification for a held-out label.
SOURCE_GROUP_FIELDS = ("source_document_id", "document_id", "source_id", "group_id")


def _normalize_text_for_group(text: str) -> str:
    """Canonical text form for near-duplicate grouping.

    Case and whitespace differences do not make two rows different
    source material: ``"Alpha  plain"`` and ``"  alpha plain "`` share
    a group.  This is exact matching on normalized text, not fuzzy
    similarity — genuinely reworded text is a different group.
    """
    return " ".join(str(text).lower().split())


def _source_identifier(value: Any) -> str | None:
    if type(value) is int:
        return str(value)
    return value.strip() if isinstance(value, str) else None


def _split_text_and_groups(row: Any, line_number: int) -> tuple[str, list[str]]:
    if not isinstance(row, dict):
        raise ValueError(f"Line {line_number} must be a JSON object")
    text = row.get("text")
    if not isinstance(text, str) or not text.strip():
        raise ValueError(f"Line {line_number} requires non-empty text")
    groups = []
    for field_name in SOURCE_GROUP_FIELDS:
        value = row.get(field_name)
        if value is None:
            continue
        key = _source_identifier(value)
        if key is None:
            raise ValueError(f"Line {line_number} requires a string or integer for {field_name}")
        if key:
            groups.append(f"id:{field_name}:{key}")
    return text, groups


def _sample_and_group_hashes(
    path: Path,
    *,
    strict: bool = True,
    group_pairs: set[tuple[str, bytes]] | None = None,
) -> tuple[list[str], list[str], int, list[str], str]:
    """Hash every row of a JSONL file at sample and group level.

    Returns ``(sample_hashes, group_hashes, valid_row_count, errors, dataset_sha)``.
    A sample hash covers the raw ``text`` only, so relabelling a row
    does not hide it. The primary group uses the source identifier
    (``source_document_id`` / ``document_id`` /
    ``source_id`` / ``group_id``) when present and normalized text otherwise.
    When supplied, ``group_pairs`` links every declared group identifier
    to the row's whitespace/case-normalized text hash. The returned list
    retains one primary hash per row for existing fingerprint callers.
    In strict mode an unparseable line raises. In lenient mode it is skipped
    and recorded in ``errors``.
    """
    sample_hashes: list[str] = []
    group_hashes: list[str] = []
    errors: list[str] = []
    count = 0
    digest = hashlib.sha256()
    with path.open("r", encoding="utf-8", newline="") as handle:
        for line_number, line in enumerate(handle, start=1):
            digest.update(line.encode("utf-8"))
            if not line.strip():
                continue
            try:
                row = json.loads(line)
            except json.JSONDecodeError as exc:
                if strict:
                    raise ValueError(f"Line {line_number} is not valid JSON") from exc
                errors.append(f"Line {line_number} is not valid JSON; skipped")
                continue
            try:
                text, group_keys = _split_text_and_groups(row, line_number)
            except ValueError as exc:
                if strict:
                    raise
                errors.append(f"{exc}; skipped")
                continue
            sample_hashes.append(_compute_content_hash(text))
            normalized = _normalize_text_for_group(text)
            row_groups = [
                hashlib.sha256(
                    json.dumps(
                        {"group": group_key},
                        sort_keys=True,
                        separators=(",", ":"),
                        ensure_ascii=False,
                    ).encode("utf-8")
                ).hexdigest()
                for group_key in group_keys or [f"text:{normalized}"]
            ]
            group_hashes.append(row_groups[0])
            if group_pairs is not None:
                normalized_hash = hashlib.sha256(normalized.encode("utf-8")).digest()
                group_pairs.update((group, normalized_hash) for group in row_groups)
            count += 1
    return sample_hashes, group_hashes, count, errors, digest.hexdigest()


def _shared_source_components(
    training: set[tuple[str, bytes]], evaluation: set[tuple[str, bytes]]
) -> int:
    """Count connected source groups that contain text from both splits."""
    first_text: dict[str, bytes] = {}
    parents: dict[bytes, bytes] = {}

    def root(text: bytes) -> bytes:
        while text in parents:
            parent = parents[text]
            if parent in parents:
                parents[text] = parents[parent]
            text = parent
        return text

    for pairs in (training, evaluation):
        for group, text in pairs:
            previous = first_text.setdefault(group, text)
            if previous != text:
                left, right = root(previous), root(text)
                if left != right:
                    parents[right] = left
    return len({root(text) for _, text in training} & {root(text) for _, text in evaluation})


def prove_disjointness(
    training_path: str | Path,
    evaluation_path: str | Path,
    *,
    strict: bool = True,
) -> DisjointnessProof:
    """Prove (or fail to prove) that two JSONL datasets are disjoint.

    Sample-level overlap catches reordered, relabelled and duplicated
    rows. Each declared source identifier links rows with the same value
    in the same field. Normalized text also links rows across different
    or absent identifiers. Version 2 counts each connected group that
    spans both files once.
    A read failure or empty side leaves the result unknown. With
    ``strict=False``, readable rows can establish contamination. Skipped
    malformed rows prevent a verified result even when those rows show no overlap.
    """
    training_path = Path(training_path)
    evaluation_path = Path(evaluation_path)
    training_hash = ""
    evaluation_hash = ""
    try:
        training_hash = dataset_sha256(training_path)
    except OSError as exc:
        return DisjointnessProof(
            schema=DISJOINTNESS_PROOF_V2,
            status="unknown",
            overlap_count=-1,
            training_count=0,
            evaluation_count=0,
            training_hash="",
            evaluation_hash="",
            group_overlap_count=-1,
            errors=(f"Could not hash training file: {exc}",),
        )
    try:
        evaluation_hash = dataset_sha256(evaluation_path)
    except OSError as exc:
        return DisjointnessProof(
            schema=DISJOINTNESS_PROOF_V2,
            status="unknown",
            overlap_count=-1,
            training_count=0,
            evaluation_count=0,
            training_hash=training_hash,
            evaluation_hash="",
            group_overlap_count=-1,
            errors=(f"Could not hash evaluation file: {exc}",),
        )
    train_group_pairs: set[tuple[str, bytes]] = set()
    eval_group_pairs: set[tuple[str, bytes]] = set()
    try:
        train_samples, _, train_count, train_errors, sampled_sha = _sample_and_group_hashes(
            training_path, strict=strict, group_pairs=train_group_pairs
        )
        if sampled_sha != training_hash:
            raise DatasetFormatError(
                "Training dataset changed between fingerprinting and sampling."
            )
    except Exception as exc:
        return DisjointnessProof(
            schema=DISJOINTNESS_PROOF_V2,
            status="unknown",
            overlap_count=-1,
            training_count=0,
            evaluation_count=0,
            training_hash=training_hash,
            evaluation_hash=evaluation_hash,
            group_overlap_count=-1,
            errors=(f"Could not read training samples: {exc}",),
        )
    try:
        eval_samples, _, eval_count, eval_errors, sampled_sha = _sample_and_group_hashes(
            evaluation_path, strict=strict, group_pairs=eval_group_pairs
        )
        if sampled_sha != evaluation_hash:
            raise DatasetFormatError(
                "Evaluation dataset changed between fingerprinting and sampling."
            )
    except Exception as exc:
        return DisjointnessProof(
            schema=DISJOINTNESS_PROOF_V2,
            status="unknown",
            overlap_count=-1,
            training_count=train_count,
            evaluation_count=0,
            training_hash=training_hash,
            evaluation_hash=evaluation_hash,
            group_overlap_count=-1,
            errors=(f"Could not read evaluation samples: {exc}",),
        )
    errors = tuple(train_errors + eval_errors)
    if train_count == 0 or eval_count == 0:
        return DisjointnessProof(
            schema=DISJOINTNESS_PROOF_V2,
            status="unknown",
            overlap_count=-1,
            training_count=train_count,
            evaluation_count=eval_count,
            training_hash=training_hash,
            evaluation_hash=evaluation_hash,
            group_overlap_count=-1,
            errors=errors + ("An empty dataset cannot prove disjointness.",),
        )
    overlap = len(set(train_samples) & set(eval_samples))
    group_overlap = _shared_source_components(train_group_pairs, eval_group_pairs)
    status = "unknown" if errors else "verified"
    if overlap or group_overlap:
        status = "contaminated"
    return DisjointnessProof(
        schema=DISJOINTNESS_PROOF_V2,
        status=status,
        overlap_count=overlap,
        training_count=train_count,
        evaluation_count=eval_count,
        training_hash=training_hash,
        evaluation_hash=evaluation_hash,
        group_overlap_count=group_overlap,
        errors=errors,
    )


@dataclass(frozen=True, slots=True)
class DatasetFingerprint:
    """Immutable fingerprint for a benchmark dataset.

    Tracks dataset identity, provenance, and content to ensure
    reproducibility and detect contamination.

    Attributes:
        name: Dataset identifier (e.g., "RAID", "DetectRL", "M4")
        version: Dataset version or release identifier
        split: Dataset split ("train", "calibration", "test", "evaluation")
        filters: Applied filters as a JSON-serializable dict
        sample_count: Number of samples in the dataset
        content_hashes: Per-sample content hashes for overlap detection
        dataset_hash: SHA256 hash of the entire dataset file
        created_at: UTC timestamp of fingerprint creation
    """

    name: str
    version: str
    split: str
    filters: dict[str, Any] = field(default_factory=dict)
    sample_count: int = 0
    content_hashes: tuple[str, ...] = field(default_factory=tuple)
    dataset_hash: str = ""
    created_at: str = ""

    def __post_init__(self) -> None:
        """Snapshot sample hashes and set the creation time when omitted."""
        if type(self.sample_count) is not int or self.sample_count < 0:
            raise ValueError("sample_count must be a non-negative integer.")
        if not isinstance(self.content_hashes, (list, tuple)) or not all(
            isinstance(h, str) for h in self.content_hashes
        ):
            raise ValueError("content_hashes must be an array of strings.")
        object.__setattr__(self, "content_hashes", tuple(self.content_hashes))
        if not self.created_at:
            object.__setattr__(self, "created_at", datetime.now(UTC).isoformat())

    def to_dict(self) -> dict[str, Any]:
        """Serialize fingerprint to a dictionary."""
        return {
            "schema": FINGERPRINT_SCHEMA,
            "name": self.name,
            "version": self.version,
            "split": self.split,
            "filters": self.filters,
            "sample_count": self.sample_count,
            "content_hashes": list(self.content_hashes),
            "dataset_hash": self.dataset_hash,
            "created_at": self.created_at,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> DatasetFingerprint:
        """Deserialize fingerprint from a dictionary."""
        if not isinstance(data, dict):
            raise ValueError("Dataset fingerprint must be a JSON object.")
        if data.get("schema", FINGERPRINT_SCHEMA) != FINGERPRINT_SCHEMA:
            raise ValueError("Unsupported dataset fingerprint schema.")
        required = {"name", "version", "split", "dataset_hash"}
        missing = required - set(data.keys())
        if missing:
            raise ValueError(f"Missing required fields: {', '.join(sorted(missing))}")

        return cls(
            name=data["name"],
            version=data["version"],
            split=data["split"],
            filters=data.get("filters", {}),
            sample_count=data.get("sample_count", 0),
            content_hashes=data.get("content_hashes", ()),
            dataset_hash=data["dataset_hash"],
            created_at=data.get("created_at", ""),
        )


def _compute_content_hash(text: str) -> str:
    """Compute a stable hash for text content.

    The text is normalised to canonical LF first (audit W6/ENG-08):
    the same logical text stored with CRLF newlines (Windows) and
    with LF newlines (Linux) hashes identically. LF-only text is
    unaffected, so existing fingerprints are unchanged.
    """
    # Use canonical form for stability
    canonical = json.dumps(
        {"text": canonical_text(text)},
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
    )
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def _iter_jsonl_samples(path: Path) -> Iterator[dict[str, Any]]:
    """Iterate over JSONL samples as dictionaries."""
    with path.open("r", encoding="utf-8") as handle:
        for line_number, line in enumerate(handle, start=1):
            line = line.strip()
            if not line:
                continue
            try:
                yield json.loads(line)
            except json.JSONDecodeError as exc:
                raise ValueError(f"Line {line_number} is not valid JSON: {exc}") from exc


def _compute_sample_hashes(
    path: Path,
    *,
    strict: bool = True,
    include_text: bool = False,
    update_digest: Callable[[bytes], None] | None = None,
    text_projection: list[str] | None = None,
    canonical_lf: bool = True,
) -> tuple[list[str], int]:
    """Compute sample hashes, optionally feeding the original bytes into a file digest.

    Returns:
        Tuple of (list of content hashes, count of valid samples)

    Raises:
        ValueError: If strict mode and invalid JSON is encountered.
    """
    hashes: list[str] = []
    count = 0

    with path.open("r", encoding="utf-8", newline="") as handle:
        for line_number, line in enumerate(handle, start=1):
            if update_digest is not None:
                update_digest(line.encode("utf-8"))
            line = line.strip()
            if not line:
                continue
            try:
                row = json.loads(line)
            except json.JSONDecodeError as exc:
                if strict:
                    raise ValueError(f"Line {line_number} is not valid JSON") from exc
                continue

            if not isinstance(row, dict):
                if strict:
                    raise ValueError(f"Line {line_number} must be a JSON object")
                continue

            text = row.get("text", "")
            if canonical_lf and isinstance(text, str):
                # Canonical LF before hashing (audit W6/ENG-08): the
                # same logical text hashes identically whether the
                # file stores it with CRLF or LF newlines. The stored
                # row is never rewritten — only the hash input is.
                text = canonical_text(text)
            if include_text and isinstance(text, str):
                # When including text, hash the full text content
                content = json.dumps(
                    {"label": str(row.get("label", "")), "text": text},
                    sort_keys=True,
                    separators=(",", ":"),
                    ensure_ascii=False,
                )
            elif "label" in row:
                # Otherwise just hash the text
                content = json.dumps(
                    {"text": text},
                    sort_keys=True,
                    separators=(",", ":"),
                    ensure_ascii=False,
                )
            else:
                continue

            sample_hash = hashlib.sha256(content.encode("utf-8")).hexdigest()
            hashes.append(sample_hash)
            if text_projection is not None:
                # Overlap always compares text independently of its reference label.
                text_projection.append(
                    _compute_content_hash(text) if isinstance(text, str) else sample_hash
                )
            count += 1

    return hashes, count


def fingerprint_dataset(
    path: str | Path,
    name: str,
    version: str = "1.0.0",
    split: str = "test",
    filters: dict[str, Any] | None = None,
    *,
    strict: bool = True,
    include_text: bool = False,
) -> DatasetFingerprint:
    """Create an immutable fingerprint for a dataset.

    Args:
        path: Path to the JSONL dataset file
        name: Dataset identifier (e.g., "RAID", "DetectRL")
        version: Dataset version string
        split: Dataset split type ("test", "calibration", "evaluation")
        filters: Applied filters as a dictionary
        strict: Whether to fail on invalid JSON lines
        include_text: Whether to include text in sample hashes

    Returns:
        DatasetFingerprint object

    Raises:
        ValueError: If the dataset cannot be read or parsed.
    """
    path = Path(path)

    if not path.exists():
        raise FileNotFoundError(f"Dataset file not found: {path}")

    digest = hashlib.sha256()
    hashes, count = _compute_sample_hashes(
        path, strict=strict, include_text=include_text, update_digest=digest.update
    )

    fingerprint_args = {
        "name": name,
        "version": version,
        "split": split,
        "filters": filters or {},
        "sample_count": count,
        "content_hashes": tuple(sorted(hashes)),  # Sort for determinism
        "dataset_hash": digest.hexdigest(),
    }

    return DatasetFingerprint(**fingerprint_args)


def _matching_sample_hashes(
    path: Path, fingerprint: DatasetFingerprint, text_hashes: list[str], *, strict: bool
) -> list[str] | None:
    """Return comparable text hashes if one v1 writer reproduces the complete manifest."""
    expected = Counter(fingerprint.content_hashes)
    if Counter(text_hashes) == expected:
        return text_hashes
    # V1 omitted the label option and older writers preserved CR in text.
    # Every alternate reading must still describe the identical file bytes.
    for include_label, canonical_lf in ((True, True), (False, False), (True, False)):
        digest = hashlib.sha256()
        projection: list[str] = []
        alternate, _ = _compute_sample_hashes(
            path,
            strict=strict,
            include_text=include_label,
            canonical_lf=canonical_lf,
            update_digest=digest.update,
            text_projection=projection,
        )
        if digest.hexdigest() != fingerprint.dataset_hash:
            raise DatasetFormatError("Dataset changed while checking historical sample hashes.")
        if Counter(alternate) == expected:
            return projection
    return None


def verify_fingerprint(
    path: str | Path,
    fingerprint: DatasetFingerprint,
    *,
    strict: bool = True,
) -> dict[str, Any]:
    """Verify that a dataset matches its fingerprint.

    Returns a verification result dict with:
        - valid: bool indicating if dataset matches fingerprint
        - errors: list of error messages if not valid
        - details: additional verification details
    """
    path = Path(path)
    result: dict[str, Any] = {
        "valid": False,
        "errors": [],
        "details": {},
    }

    if not path.exists():
        result["errors"].append("Dataset file not found")
        return result

    # Check file hash
    try:
        current_hash = dataset_sha256(path)
    except Exception as exc:
        result["errors"].append(f"Failed to compute file hash: {exc}")
        return result

    if current_hash != fingerprint.dataset_hash:
        result["errors"].append(
            f"File hash mismatch. Expected: {fingerprint.dataset_hash[:16]}..., "
            f"Got: {current_hash[:16]}..."
        )

    # Check sample count against the same bytes as the file hash.
    digest = hashlib.sha256()
    try:
        hashes, count = _compute_sample_hashes(path, strict=strict, update_digest=digest.update)
    except Exception as exc:
        result["errors"].append(f"Failed to count samples: {exc}")
        return result

    if digest.hexdigest() != current_hash:
        result["errors"].append("Dataset changed between fingerprinting and sample verification.")

    if not result["errors"]:
        try:
            matched = _matching_sample_hashes(path, fingerprint, hashes, strict=strict)
        except (OSError, ValueError, TypeError) as exc:
            result["errors"].append(f"Failed to verify per-sample content hashes: {exc}")
        else:
            if matched is not None:
                count = len(matched)
            elif count == fingerprint.sample_count:
                result["errors"].append("Per-sample content hashes do not match the dataset.")

    if count != fingerprint.sample_count:
        result["errors"].append(
            f"Sample count mismatch. Expected: {fingerprint.sample_count}, Got: {count}"
        )

    result["valid"] = len(result["errors"]) == 0
    return result


def check_disjointness(
    path1: str | Path,
    fp1: DatasetFingerprint,
    path2: str | Path,
    fp2: DatasetFingerprint,
    *,
    strict: bool = True,
) -> dict[str, Any]:
    """Check if two datasets are disjoint (no overlap).

    Compare sample hashes only after confirming that the rows and bytes
    read from both paths match the supplied fingerprints.

    Fail-closed: if the content hashes for either dataset cannot be
    computed, the check is unverifiable and the result must NOT claim
    disjointness. ``disjoint`` is False, ``verified`` is False, and the
    reason is recorded in ``errors`` (and ``warnings``). A caller that
    checks only ``disjoint`` therefore treats an unreadable dataset as
    contaminated, never as clean.

    Returns a result dict with:
        - disjoint: True if datasets have no overlapping samples
        - shared_samples: count of overlapping samples
        - shared_hashes: list of shared content hashes
        - warnings: list of potential issues
        - errors: list of failures that prevented verification
        - verified: True only if both datasets match the supplied fingerprints
    """
    path1 = Path(path1)
    path2 = Path(path2)

    result: dict[str, Any] = {
        "disjoint": True,
        "shared_samples": 0,
        "shared_hashes": [],
        "warnings": [],
        "errors": [],
        "verified": True,
    }

    digest1 = hashlib.sha256()
    digest2 = hashlib.sha256()

    try:
        hashes1_raw, count1 = _compute_sample_hashes(
            path1, strict=strict, update_digest=digest1.update
        )
    except Exception as exc:
        message = f"Could not compute hashes for path1: {exc}"
        result["warnings"].append(message)
        result["errors"].append(message)
        result["disjoint"] = False
        result["verified"] = False
        result["proof"] = DisjointnessProof(
            status="unknown",
            overlap_count=-1,
            training_count=0,
            evaluation_count=0,
            training_hash="",
            evaluation_hash="",
            group_overlap_count=-1,
            errors=(message,),
        ).to_dict()
        return result

    try:
        hashes2_raw, count2 = _compute_sample_hashes(
            path2, strict=strict, update_digest=digest2.update
        )
    except Exception as exc:
        message = f"Could not compute hashes for path2: {exc}"
        result["warnings"].append(message)
        result["errors"].append(message)
        result["disjoint"] = False
        result["verified"] = False
        result["proof"] = DisjointnessProof(
            status="unknown",
            overlap_count=-1,
            training_count=0,
            evaluation_count=0,
            training_hash="",
            evaluation_hash="",
            group_overlap_count=-1,
            errors=(message,),
        ).to_dict()
        return result

    training_hash = digest1.hexdigest()
    evaluation_hash = digest2.hexdigest()
    for role, fingerprint, actual_hash, count, path, hashes in (
        ("path1", fp1, training_hash, count1, path1, hashes1_raw),
        ("path2", fp2, evaluation_hash, count2, path2, hashes2_raw),
    ):
        if actual_hash != fingerprint.dataset_hash:
            result["errors"].append(f"File hash mismatch for {role}.")
        else:
            try:
                matched = _matching_sample_hashes(path, fingerprint, hashes, strict=strict)
            except (OSError, ValueError, TypeError) as exc:
                result["errors"].append(f"Could not verify sample hashes for {role}: {exc}")
            else:
                if matched is None and count == fingerprint.sample_count:
                    result["errors"].append(f"Per-sample content hash mismatch for {role}.")
                elif matched is not None and matched is not hashes:
                    hashes[:] = matched
                    count = len(hashes)
        if count != fingerprint.sample_count:
            result["errors"].append(f"Sample count mismatch for {role}.")
    if result["errors"]:
        result["warnings"] = result["errors"].copy()
        result["disjoint"] = False
        result["verified"] = False
        result["proof"] = DisjointnessProof(
            status="unknown",
            overlap_count=-1,
            training_count=len(hashes1_raw),
            evaluation_count=len(hashes2_raw),
            training_hash=training_hash,
            evaluation_hash=evaluation_hash,
            group_overlap_count=-1,
            errors=tuple(result["errors"]),
        ).to_dict()
        return result

    return _sample_overlap_result(
        hashes1_raw, hashes2_raw, training_hash=training_hash, evaluation_hash=evaluation_hash
    )


def _sample_overlap_result(
    training_samples: Sequence[str],
    evaluation_samples: Sequence[str],
    *,
    training_hash: str,
    evaluation_hash: str,
) -> dict[str, Any]:
    """Compare sample hashes taken from the inputs named by the file digests."""
    shared = set(training_samples).intersection(evaluation_samples)
    proof = DisjointnessProof(
        status="contaminated" if shared else "verified",
        overlap_count=len(shared),
        training_count=len(training_samples),
        evaluation_count=len(evaluation_samples),
        training_hash=training_hash,
        evaluation_hash=evaluation_hash,
        # Source-document groups require the full prove_disjointness check.
        group_overlap_count=-1,
    ).to_dict()
    return {
        "disjoint": not shared,
        "shared_samples": len(shared),
        "shared_hashes": sorted(shared),
        "warnings": [],
        "errors": [],
        "verified": True,
        "proof": proof,
    }


def load_fingerprint(path: str | Path) -> DatasetFingerprint:
    """Load a fingerprint from a JSON file."""
    path = Path(path)
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise ValueError("Fingerprint file must contain a JSON object")
    return DatasetFingerprint.from_dict(data)


def save_fingerprint(
    fingerprint: DatasetFingerprint,
    path: str | Path,
) -> Path:
    """Save a fingerprint to a JSON file.

    Bytes, never text mode (audit W6/ENG-08): the fingerprint carries
    the dataset and content digests, so its file bytes must be the
    same canonical LF bytes on every host.
    """
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    atomic_write_bytes(
        path,
        (
            json.dumps(fingerprint.to_dict(), indent=2, sort_keys=True, ensure_ascii=False) + "\n"
        ).encode("utf-8"),
    )
    return path


def validate_disjointness(
    calibration_path: str | Path,
    calibration_fp: DatasetFingerprint,
    evaluation_path: str | Path,
    evaluation_fp: DatasetFingerprint,
) -> None:
    """Validate that calibration and evaluation datasets are disjoint.

    Raises:
        ValueError: If datasets share samples (contamination detected),
            or if disjointness could not be verified (fail-closed: an
            unverifiable check is refused, never passed).
    """
    result = check_disjointness(
        calibration_path,
        calibration_fp,
        evaluation_path,
        evaluation_fp,
    )

    if result.get("errors"):
        raise ValueError(
            "Benchmark disjointness could not be verified: "
            + "; ".join(result["errors"])
            + ". Refusing to treat unverifiable datasets as disjoint."
        )

    if not result["disjoint"]:
        raise ValueError(
            f"Benchmark contamination detected: {result['shared_samples']} overlapping "
            f"samples between calibration and evaluation datasets. "
            f"Use disjoint datasets to prevent data leakage."
        )


def _describe_overlap(sample_overlap: int, group_overlap: int) -> str:
    """Describe the overlap after a split has been marked contaminated."""
    if sample_overlap:
        return f"{sample_overlap} overlapping samples"
    return f"source-group overlap (count {group_overlap})"


def benchmark_result_v2(result: dict[str, Any]) -> dict[str, Any]:
    """Export a result from either benchmark function with explicit denominators."""
    if result.get("schema") != "textforensics.benchmark-result/v1":
        raise ValueError("Benchmark v2 export requires a benchmark-result/v1 result.")
    return {
        **result,
        "schema": "textforensics.benchmark-result/v2",
        **_explicit_rate_fields(result),
    }


def _native_pair_layout(path: str | Path, field: str) -> tuple[list[tuple[int, int]], str, str]:
    """Return human/AI row positions per source, their assignment digest and the file digest."""
    if field not in SOURCE_GROUP_FIELDS:
        raise DatasetFormatError(f"Unknown pairing field {field!r}.")
    sources: dict[str, dict[str, int]] = {}
    index = 0

    def collect(label: str, row: dict[str, Any], line_number: int) -> None:
        nonlocal index
        key = _source_identifier(row.get(field))
        if not key:
            raise DatasetFormatError(f"Line {line_number} requires a source identifier in {field}.")
        endpoints = sources.setdefault(key, {})
        if label in endpoints:
            raise DatasetFormatError(
                f"Line {line_number} repeats the {label} endpoint for a source."
            )
        endpoints[label] = index
        index += 1

    _, file_digest = _visit_labelled_text(path, collect, strict=True)
    if not sources or any(len(endpoints) != 2 for endpoints in sources.values()):
        raise DatasetFormatError(
            "Pairing requires exactly one human and one AI endpoint per source."
        )
    positions = sorted((pair["human"], pair["ai"]) for pair in sources.values())
    digest = hashlib.sha256((field + "\n").encode("ascii"))
    for human, ai in positions:
        digest.update(f"{human},{ai}\n".encode("ascii"))
    return positions, digest.hexdigest(), file_digest


def _native_rate(numerator: int, denominator: int) -> dict[str, Any]:
    return {
        "numerator": numerator,
        "denominator": denominator,
        "value": round(numerator / denominator, 6) if denominator else None,
        "wilson_95": [round(x, 6) for x in wilson_ci(numerator, denominator)]
        if denominator
        else None,
    }


def benchmark_native_jsonl(
    path: str | Path,
    *,
    detector: Detector | None = None,
    analysis_profile: AnalysisProfile | None = None,
    development_path: str | Path | None = None,
    strict: bool = True,
    pair_by: str | None = None,
) -> dict[str, Any]:
    """Measure native decisions and optionally check the supplied development/evaluation split."""
    adapter = BuiltinHeuristicDetector() if detector is None else detector
    if is_remote_detector(adapter):
        raise ValueError("Native verdict benchmarking requires a local detector.")
    if analysis_profile not in (None, CANONICAL_LF):
        raise ValueError("Unsupported analysis profile.")
    proof = None
    if development_path is not None:
        proof = prove_disjointness(development_path, path, strict=strict)
        if proof.status == "contaminated":
            detail = _describe_overlap(proof.overlap_count, proof.group_overlap_count)
            raise DatasetFormatError(f"Development and evaluation datasets share {detail}.")
        if proof.status != "verified":
            raise DatasetFormatError(
                "Could not verify the development/evaluation split: " + "; ".join(proof.errors)
            )
    layout = _native_pair_layout(path, pair_by) if pair_by is not None else None
    outcomes_by_row: list[str] = []
    counts = {
        label: {"ai_like": 0, "human_like": 0, "abstain": 0, "failed": 0}
        for label in ("human", "ai")
    }
    directions: set[str] = set()

    def observe(label: str, row: dict[str, Any], _line_number: int) -> None:
        prediction, _ = execute_detector(
            adapter, prepare_analysis_text(row["text"], analysis_profile)
        )
        verdict = "failed" if prediction is None else prediction.verdict
        counts[label][verdict] += 1
        if prediction is not None:
            directions.add(prediction.native_score_direction)
        if layout is not None:
            outcomes_by_row.append(verdict)

    skipped, digest = _visit_labelled_text(path, observe, strict=strict)
    rates = {}
    for label, outcomes in counts.items():
        flagged = outcomes["ai_like"]
        decided = flagged + outcomes["human_like"]
        observed = decided + outcomes["abstain"]
        rates[label] = {
            "ai_like_per_observation": _native_rate(flagged, observed),
            "ai_like_per_decision": _native_rate(flagged, decided),
            "decision_coverage": _native_rate(decided, observed + outcomes["failed"]),
        }
    result = {
        "schema": "textforensics.native-verdict-benchmark/v1",
        "mode": "diagnostic_native_verdict",
        "detector_id": adapter.detector_id,
        "detector_version": adapter.detector_version,
        "detector_family": adapter.detector_family,
        "analysis_profile": analysis_profile,
        "dataset_sha256": digest,
        "skipped": skipped,
        "native_score_directions": sorted(directions),
        "counts": counts,
        "rates": rates,
    }
    if proof is not None:
        attempted = sum(sum(row.values()) for row in counts.values())
        if digest != proof.evaluation_hash or skipped or attempted != proof.evaluation_count:
            raise DatasetFormatError(
                "Scored evaluation bytes or row counts differ from the verified split."
            )
        result.update(
            schema="textforensics.native-verdict-benchmark/v2",
            mode="held_out_native_verdict",
            disjointness_proof=proof.to_dict(),
        )
    if layout is not None:
        positions, assignment_digest, file_digest = layout
        if digest != file_digest or skipped or len(outcomes_by_row) != 2 * len(positions):
            raise DatasetFormatError("Scored evaluation rows differ from the paired source layout.")
        transitions = {human: dict.fromkeys(counts["ai"], 0) for human in counts["human"]}
        for human, ai in positions:
            transitions[outcomes_by_row[human]][outcomes_by_row[ai]] += 1
        return {
            "schema": "textforensics.paired-native-verdict-benchmark/v1",
            "benchmark": result,
            "pair_by": pair_by,
            "pair_count": len(positions),
            "assignment_sha256": assignment_digest,
            "transitions": transitions,
        }
    return result


def _explicit_rate_fields(result: dict[str, Any]) -> dict[str, Any]:
    """Return recorded rates with their denominators and undefined values."""
    human = result["tn"] + result["fp"]
    ai = result["tp"] + result["fn"]
    predicted_ai = result["tp"] + result["fp"]
    rate_denominators = {
        "accuracy": result["evaluated"],
        "precision": predicted_ai,
        "true_positive_rate": ai,
        "false_negative_rate": ai,
        "specificity": human,
        "false_positive_rate": human,
    }
    return {
        "denominators": {
            "decisions": result["evaluated"],
            "human": human,
            "ai": ai,
            "predicted_ai": predicted_ai,
        },
        **{
            metric: result[metric] if count else None for metric, count in rate_denominators.items()
        },
    }


def _threshold_candidates(rows: Sequence[tuple[str, float]]) -> list[float]:
    """Include every observed cutoff and one cutoff above the largest score."""
    max_score = max(score for _, score in rows)
    return sorted({*(score for _, score in rows), math.nextafter(max_score, math.inf)})


def _threshold_points(
    candidates: Sequence[float], humans: list[float], ais: list[float]
) -> Iterator[tuple[float, float, float]]:
    """Yield cutoff, human FPR and AI recall for higher-is-positive scores."""
    humans.sort()
    ais.sort()
    human_count, ai_count = len(humans), len(ais)
    for threshold in candidates:
        # A score equal to the threshold belongs to the positive tail.
        fp = human_count - bisect.bisect_left(humans, threshold)
        tp = ai_count - bisect.bisect_left(ais, threshold)
        yield threshold, fp / human_count, tp / ai_count


def _all_evaluation_rows_scored(
    proof: DisjointnessProof, evaluated: int, skipped: int, *, diagnostic: bool
) -> bool:
    """Check that scored and skipped rows account for the verified split."""
    if evaluated + skipped != proof.evaluation_count:
        raise DatasetFormatError("Evaluation row count differs from the verified split.")
    if skipped and not diagnostic:
        raise DatasetFormatError("Held-out evaluation requires a score for every evaluation row.")
    return skipped == 0
