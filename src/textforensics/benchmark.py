"""JSONL benchmarking and dataset fingerprinting for TextForensics.

Measure native decisions and fitted thresholds on held-out data.
Dataset fingerprints and source-group checks keep training, threshold
selection, calibration, and final evaluation disjoint under
AGENTS.md rule 12.
"""

from __future__ import annotations

import bisect
import hashlib
import json
import math
from collections import Counter
from collections.abc import Callable, Iterator, Sequence
from copy import deepcopy
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from ._native_study_plan import _validate_study_plan
from .analysis_input import CANONICAL_LF, AnalysisProfile, prepare_analysis_text
from .atomic_io import atomic_write_bytes
from .constants import SOURCE_GROUP_FIELDS as SOURCE_GROUP_FIELDS
from .detectors import BuiltinHeuristicDetector, Detector, execute_detector, is_remote_detector
from .engine import analyze_text
from .evidence import DISJOINTNESS_PROOF_V2, DisjointnessProof
from .ledger import canonical_text
from .probe_metrics import reject_nonfinite_value, require_finite_number, wilson_ci

CALIBRATION_SCHEMA = "textforensics.calibration/v1"
FINGERPRINT_SCHEMA = "textforensics.dataset-fingerprint/v1"


class DatasetFormatError(ValueError):
    """Raised when benchmark JSONL is malformed or ambiguous."""


def dataset_sha256(path: str | Path) -> str:
    """Hash the exact bytes of a dataset file.

    Args:
        path: The dataset file to read.

    Returns:
        The hexadecimal SHA-256 digest of the complete file.

    Raises:
        OSError: The file cannot be opened or read.
    """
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
    _validate_score_cutoff(threshold, "threshold")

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
    """Measure built-in heuristic scores at a fixed threshold.

    Args:
        path: UTF-8 JSONL with human or AI labels and nonempty text.
        threshold: Finite score cutoff. Equality is counted as AI-like.
        strict: Raise on malformed rows. When false, skip and count them.

    Returns:
        A v1 diagnostic with confusion counts, observed rates, skipped count,
        and the digest of the bytes read.

    Raises:
        OSError: The dataset could not be read.
        DatasetFormatError: A row is invalid in strict mode.
        ValueError: The cutoff is not a finite number.
    """
    _validate_score_cutoff(threshold, "threshold")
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
    """Fit a score threshold to a labeled calibration cohort.

    Args:
        path: UTF-8 JSONL with at least one valid human and one valid AI row.
        target_fpr: Maximum observed human FPR in [0, 1].
        strict: Raise on malformed rows. When false, skip and count them.

    Returns:
        A fit artifact with the built-in detector identity, selected cutoff,
        dataset digest, and observed rates. Selection maximizes recall,
        breaking ties by lower FPR and then lower cutoff.

    Raises:
        OSError: The dataset could not be read.
        DatasetFormatError: A row is invalid in strict mode.
        ValueError: The target FPR is invalid or a class has no usable rows.
    """
    _validate_score_cutoff(target_fpr, "target_fpr")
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
    """Check that a threshold-fit artifact matches the built-in detector.

    Args:
        artifact: Benchmark calibration record with the detector identity,
            finite fitted threshold, and calibration dataset digest.
            Non-null optional measured rates must be numeric and in [0, 1].

    Raises:
        ValueError: A field is absent, invalid, or targets another detector.
    """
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
    _validate_score_cutoff(threshold, "Calibration threshold")

    fingerprint = artifact["calibration_dataset_sha256"]
    if not isinstance(fingerprint, str) or len(fingerprint) != 64:
        raise ValueError("Invalid calibration dataset fingerprint.")
    if any(char not in "0123456789abcdef" for char in fingerprint):
        raise ValueError("Invalid calibration dataset fingerprint.")
    _validate_legacy_fit_metadata(artifact)


def benchmark_with_calibration_jsonl(
    path: str | Path,
    calibration: dict[str, Any],
    *,
    strict: bool = True,
    allow_same_dataset: bool = False,
    disjointness_proof: DisjointnessProof | None = None,
    diagnostic: bool = False,
) -> dict[str, Any]:
    """Evaluate a fitted threshold without fitting it again.

    Args:
        path: UTF-8 JSONL evaluation dataset with labeled text.
        calibration: Saved fit artifact with the built-in detector cutoff.
        strict: Raise on malformed rows. When false, skip and count them.
        allow_same_dataset: Permit the fit data in a diagnostic run.
        disjointness_proof: Optional comparison bound to the fit and evaluation
            dataset fingerprints.
        diagnostic: Permit incomplete or unverifiable split evidence and
            accepted lenient runs with skipped rows.

    Returns:
        Confusion counts, observed rates, file digests, and split status.
        Held-out mode requires verified sample and source-group disjointness
        and a score for every evaluation row. The proof's evaluation count
        must account for scored and skipped rows.

    Raises:
        OSError: The evaluation file could not be read.
        DatasetFormatError: The file changed during evaluation or a strict
            read found an invalid row.
        ValueError: The fit record, dataset choice, or split proof is invalid
            for the requested evaluation.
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
    """Read a benchmark threshold artifact from a JSON file.

    Args:
        path: Path to the saved UTF-8 benchmark calibration artifact.

    Returns:
        The decoded fit record after checking its detector, cutoff, and
        supplied measurement metadata.

    Raises:
        OSError: The artifact could not be read.
        ValueError: The JSON or its calibration record is invalid.
    """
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
# verification for a held-out label. Full verification checks all declared
# source identifiers as well as normalized text.


def _normalize_text_for_group(text: str) -> str:
    """Normalize case and whitespace for exact source-group matching.

    Args:
        text: Text from a dataset row.

    Returns:
        Lowercase text with internal whitespace runs reduced to a single
        space and leading and trailing whitespace removed.
    """
    return " ".join(str(text).lower().split())


def _source_identifier(value: Any) -> str | None:
    """Convert a declared identifier to its comparison form.

    Args:
        value: The value of a declared source field.

    Returns:
        The trimmed string or decimal integer form. Unsupported input
        types yield ``None``. An empty string has no link.
    """
    if type(value) is int:
        return str(value)
    return value.strip() if isinstance(value, str) else None


def _split_text_and_groups(row: Any, line_number: int) -> tuple[str, list[str]]:
    """Read the document text and every declared source link from a row.

    Args:
        row: A decoded JSONL value.
        line_number: One-based line number for errors.

    Returns:
        The original text and the nonempty identifiers qualified by
        their source field names.

    Raises:
        ValueError: The row is not an object, text is missing or blank,
            or a source field has an unsupported type.
    """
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


@dataclass(slots=True)
class _SplitSamples:
    samples: set[bytes]
    normalized_texts: set[bytes]
    source_links: set[tuple[bytes, bytes]]
    count: int
    errors: list[str]
    digest: str


def _sample_and_group_hashes(path: Path, *, strict: bool = True) -> _SplitSamples:
    """Collect unique sample hashes, normalized text hashes, and source links.

    Args:
        path: UTF-8 JSONL dataset.
        strict: Stop at a malformed row. Lenient scans collect the row errors.

    Returns:
        Hashed samples and links, the accepted row count, any skipped-row
        errors, and the digest of the complete file.

    Raises:
        ValueError: UTF-8 decoding fails or strict parsing rejects a row.
        OSError: The input file could not be read.
    """
    sample_hashes: set[bytes] = set()
    normalized_texts: set[bytes] = set()
    source_links: set[tuple[bytes, bytes]] = set()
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
            sample_hashes.add(bytes.fromhex(_compute_content_hash(text)))
            normalized = _normalize_text_for_group(text)
            normalized_hash = hashlib.sha256(normalized.encode("utf-8")).digest()
            normalized_texts.add(normalized_hash)
            source_links.update(
                (hashlib.sha256(key.encode("utf-8")).digest(), normalized_hash)
                for key in group_keys
            )
            count += 1
    return _SplitSamples(
        sample_hashes, normalized_texts, source_links, count, errors, digest.hexdigest()
    )


def _shared_source_components(training: _SplitSamples, evaluation: _SplitSamples) -> int:
    """Count linked source groups that appear in both splits.

    Args:
        training: Sample and source links from the fit or development file.
        evaluation: Sample and source links from the evaluation file.

    Returns:
        Number of connected groups spanning the two files. Each group
        contributes once, including groups connected through several links.
    """
    first_text: dict[bytes, bytes] = {}
    parents: dict[bytes, bytes] = {}

    def root(text: bytes) -> bytes:
        while text in parents:
            parent = parents[text]
            if parent in parents:
                parents[text] = parents[parent]
            text = parent
        return text

    for split in (training, evaluation):
        for group, text in split.source_links:
            previous = first_text.setdefault(group, text)
            if previous != text:
                left, right = root(previous), root(text)
                if left != right:
                    parents[right] = left
    return len(
        {root(text) for text in training.normalized_texts}
        & {root(text) for text in evaluation.normalized_texts}
    )


def prove_disjointness(
    training_path: str | Path,
    evaluation_path: str | Path,
    *,
    strict: bool = True,
) -> DisjointnessProof:
    """Check whether two JSONL datasets share samples or source groups.

    Declared source IDs link rows within the same identifier field.
    Normalized text can link rows with different or absent IDs. Each
    connected group spanning both datasets is counted once.

    Args:
        training_path: The fit or development dataset.
        evaluation_path: The held-out dataset to check.
        strict: Whether a malformed row stops the scan. A lenient scan may
            establish contamination from readable rows. Skipped rows prevent
            a verified proof.

    Returns:
        A proof containing the split digests, row counts, overlap counts,
        and status. An empty side or an unreadable input yields an unknown
        status when overlap cannot be determined.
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
    try:
        training = _sample_and_group_hashes(training_path, strict=strict)
        if training.digest != training_hash:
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
        evaluation = _sample_and_group_hashes(evaluation_path, strict=strict)
        if evaluation.digest != evaluation_hash:
            raise DatasetFormatError(
                "Evaluation dataset changed between fingerprinting and sampling."
            )
    except Exception as exc:
        return DisjointnessProof(
            schema=DISJOINTNESS_PROOF_V2,
            status="unknown",
            overlap_count=-1,
            training_count=training.count,
            evaluation_count=0,
            training_hash=training_hash,
            evaluation_hash=evaluation_hash,
            group_overlap_count=-1,
            errors=(f"Could not read evaluation samples: {exc}",),
        )
    errors = tuple(training.errors + evaluation.errors)
    if training.count == 0 or evaluation.count == 0:
        return DisjointnessProof(
            schema=DISJOINTNESS_PROOF_V2,
            status="unknown",
            overlap_count=-1,
            training_count=training.count,
            evaluation_count=evaluation.count,
            training_hash=training_hash,
            evaluation_hash=evaluation_hash,
            group_overlap_count=-1,
            errors=errors + ("An empty dataset cannot prove disjointness.",),
        )
    overlap = len(training.samples & evaluation.samples)
    # Exact sample hashes are no longer needed while linking source groups.
    training.samples.clear()
    evaluation.samples.clear()
    group_overlap = _shared_source_components(training, evaluation)
    status = "unknown" if errors else "verified"
    if overlap or group_overlap:
        status = "contaminated"
    return DisjointnessProof(
        schema=DISJOINTNESS_PROOF_V2,
        status=status,
        overlap_count=overlap,
        training_count=training.count,
        evaluation_count=evaluation.count,
        training_hash=training_hash,
        evaluation_hash=evaluation_hash,
        group_overlap_count=group_overlap,
        errors=errors,
    )


@dataclass(frozen=True, slots=True)
class DatasetFingerprint:
    """Frozen dataset identity and selection scope for a benchmark.

    The record owns its supplied filter metadata and sample hashes.
    Exported filter mappings are independent snapshots.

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
        """Snapshot filter metadata and sample hashes and set the creation time."""
        if type(self.sample_count) is not int or self.sample_count < 0:
            raise ValueError("sample_count must be a non-negative integer.")
        if not isinstance(self.content_hashes, (list, tuple)) or not all(
            isinstance(h, str) for h in self.content_hashes
        ):
            raise ValueError("content_hashes must be an array of strings.")
        if not isinstance(self.filters, dict):
            raise ValueError("filters must be an object.")
        reject_nonfinite_value(self.filters, "filters")
        object.__setattr__(self, "filters", deepcopy(self.filters))
        object.__setattr__(self, "content_hashes", tuple(self.content_hashes))
        if not self.created_at:
            object.__setattr__(self, "created_at", datetime.now(UTC).isoformat())

    def to_dict(self) -> dict[str, Any]:
        """Serialize the dataset fingerprint and its recorded scope.

        Returns:
            The versioned dataset identity, independent filter metadata,
            sample count, sample hashes, and combined dataset digest.

        Raises:
            ValueError: A filter value is nonfinite.
        """
        reject_nonfinite_value(self.filters, "filters")
        return {
            "schema": FINGERPRINT_SCHEMA,
            "name": self.name,
            "version": self.version,
            "split": self.split,
            "filters": deepcopy(self.filters),
            "sample_count": self.sample_count,
            "content_hashes": list(self.content_hashes),
            "dataset_hash": self.dataset_hash,
            "created_at": self.created_at,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> DatasetFingerprint:
        """Load a dataset fingerprint record.

        Args:
            data: Dataset name, version, split, and digest, with optional
                filters, sample hashes, counts, and creation time.

        Returns:
            The record with independent filter metadata and a sample-hash tuple.

        Raises:
            ValueError: A required field, schema, count, filter, or hash list is invalid.
        """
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
    """Fingerprint a JSONL dataset and its individual samples.

    Args:
        path: The dataset file to read.
        name: The dataset identifier stored in the fingerprint.
        version: The recorded dataset version.
        split: A descriptive split name, such as ``test`` or ``calibration``.
        filters: Recorded selection metadata. The caller applies these
            filters before writing the dataset file.
        strict: Whether malformed JSON or non-object rows raise an error.
        include_text: Include the string label as well as the text in sample
            digests for string text. The default hashes text alone for rows
            that carry a label.

    Returns:
        A fingerprint with the file digest, sorted sample digests, original
        sample multiplicities, and recorded selection metadata.

    Raises:
        FileNotFoundError: The dataset path is missing.
        ValueError: A row is malformed in strict mode or filter metadata is invalid.
        OSError: The dataset file cannot be read.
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
        "filters": {} if filters is None else filters,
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
    """Compare a dataset with its recorded fingerprint.

    Args:
        path: The JSONL dataset to verify.
        fingerprint: The reference file digest, sample count, and sample
            digests to compare.
        strict: Whether malformed rows stop sample verification.

    Returns:
        A dictionary containing ``valid``, ``errors``, and ``details``.
        File read failures and content mismatches appear in ``errors``.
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
    """Check sample overlap between two fingerprinted JSONL datasets.

    Use ``prove_disjointness`` to check related-source groups as well as
    individual samples.

    Args:
        path1: The first dataset file.
        fp1: The fingerprint expected for the first file.
        path2: The second dataset file.
        fp2: The fingerprint expected for the second file.
        strict: Whether malformed rows stop sample verification.

    Returns:
        A dictionary with the verification and disjointness flags, shared
        sample hashes and count, any errors and warnings, and a sample-level
        proof. Unverifiable inputs leave both flags false.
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
    """Compare exact sample hashes from two identified dataset files.

    Args:
        training_samples: Fit-side text hashes, including repeated samples.
        evaluation_samples: Evaluation-side text hashes, including repeated samples.
        training_hash: Digest of the complete fit-side file.
        evaluation_hash: Digest of the complete evaluation-side file.

    Returns:
        The sorted distinct shared hashes, sample counts, and a v1
        proof with the group overlap count set to unknown.
    """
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
    """Load a dataset fingerprint from a UTF-8 JSON file.

    Args:
        path: The saved fingerprint file.

    Returns:
        The fingerprint reconstructed from the file's fields.

    Raises:
        OSError: The fingerprint file cannot be opened or read.
        ValueError: The file does not describe a supported fingerprint.
    """
    path = Path(path)
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise ValueError("Fingerprint file must contain a JSON object")
    return DatasetFingerprint.from_dict(data)


def save_fingerprint(
    fingerprint: DatasetFingerprint,
    path: str | Path,
) -> Path:
    """Write a dataset fingerprint as UTF-8 JSON with LF line endings.

    Args:
        fingerprint: The dataset fingerprint to serialize.
        path: Destination path. Missing parent directories are created
            after serialization succeeds.

    Returns:
        The path the fingerprint was saved to.

    Raises:
        OSError: The fingerprint cannot be staged or written.
        TypeError: A field cannot be represented by the JSON encoder.
        ValueError: The fingerprint cannot be serialized as finite JSON.
    """
    path = Path(path)
    rendered = (
        json.dumps(
            fingerprint.to_dict(), indent=2, sort_keys=True, ensure_ascii=False, allow_nan=False
        )
        + "\n"
    ).encode("utf-8")
    path.parent.mkdir(parents=True, exist_ok=True)
    atomic_write_bytes(path, rendered)
    return path


def validate_disjointness(
    calibration_path: str | Path,
    calibration_fp: DatasetFingerprint,
    evaluation_path: str | Path,
    evaluation_fp: DatasetFingerprint,
) -> None:
    """Require sample separation between fingerprinted datasets.

    Args:
        calibration_path: The fit dataset file.
        calibration_fp: The fingerprint expected for the fit file.
        evaluation_path: The evaluation dataset file.
        evaluation_fp: The fingerprint expected for the evaluation file.

    Raises:
        ValueError: The datasets share samples or sample separation cannot be
            verified.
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
    """Add explicit rate denominators to a v1 score benchmark.

    Args:
        result: A legacy result from the fixed-threshold or calibrated
            comparison.

    Returns:
        A v2 record with confusion counts, a denominator mapping, and null
        values in rate fields with empty denominators.

    Raises:
        ValueError: The result does not have the v1 benchmark schema.
    """
    if result.get("schema") != "textforensics.benchmark-result/v1":
        raise ValueError("Benchmark v2 export requires a benchmark-result/v1 result.")
    return {
        **result,
        "schema": "textforensics.benchmark-result/v2",
        **_explicit_rate_fields(result),
    }


def _claim_pair_source_links(
    row: dict[str, Any], line_number: int, pair: str, owners: dict[str, str]
) -> None:
    """Associate every known source link in a row with one pair ID.

    Args:
        row: A validated evaluation row.
        line_number: One-based line number for reporting an invalid link.
        pair: Nonempty normalized pair identifier for the row.
        owners: Source link to pair ID mapping for the evaluation cohort.

    Raises:
        DatasetFormatError: A source link belongs to a different pair.
        ValueError: A declared source field has an invalid value.
    """
    text, groups = _split_text_and_groups(row, line_number)
    normalized = hashlib.sha256(_normalize_text_for_group(text).encode()).hexdigest()
    for key in (*groups, f"text:{normalized}"):
        if owners.setdefault(key, pair) != pair:
            raise DatasetFormatError(
                f"Line {line_number} shares a declared source or normalized text with another pair."
            )


def _native_pair_layout(
    path: str | Path,
    field: str,
    *,
    distinct_sources: bool = False,
    expected_digest: str | None = None,
) -> tuple[list[tuple[int, int]], str, str]:
    """Read and validate the human and AI endpoint positions for each pair.

    Args:
        path: Labeled evaluation JSONL file.
        field: Source identifier field used to form pairs.
        distinct_sources: Require each known source link to belong to one pair.
        expected_digest: Optional evaluation digest from a verified split proof.

    Returns:
        Sorted human and AI row positions, the assignment digest, and the
        digest of the complete evaluation file.

    Raises:
        DatasetFormatError: A row, pair, or source link is invalid.
        ValueError: A declared source field has an invalid value.
        OSError: The evaluation file could not be read.
    """
    if field not in SOURCE_GROUP_FIELDS:
        raise DatasetFormatError(f"Unknown pairing field {field!r}.")
    sources: dict[str, dict[str, int]] = {}
    owners: dict[str, str] | None = {} if distinct_sources else None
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
        if owners is not None:
            _claim_pair_source_links(row, line_number, key, owners)
        endpoints[label] = index
        index += 1

    _, file_digest = _visit_labelled_text(path, collect, strict=True)
    if not sources or any(len(endpoints) != 2 for endpoints in sources.values()):
        raise DatasetFormatError(
            "Pairing requires exactly one human and one AI endpoint per source."
        )
    if expected_digest is not None and file_digest != expected_digest:
        raise DatasetFormatError("The paired evaluation bytes differ from the verified split.")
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


def _prove_native_split(
    development: str | Path, evaluation: str | Path, *, strict: bool = True
) -> DisjointnessProof:
    """Require a verified split for native measurement or plan preparation.

    Args:
        development: Original development JSONL file.
        evaluation: Original held-out JSONL file.
        strict: Stop scanning on a malformed row.

    Returns:
        The verified development and evaluation fingerprints and row counts.

    Raises:
        DatasetFormatError: The split contains overlap or cannot be verified.
    """
    proof = prove_disjointness(development, evaluation, strict=strict)
    if proof.status == "contaminated":
        detail = _describe_overlap(proof.overlap_count, proof.group_overlap_count)
        raise DatasetFormatError(f"Development and evaluation datasets share {detail}.")
    if proof.status != "verified":
        raise DatasetFormatError(
            "Could not verify the development/evaluation split: " + "; ".join(proof.errors)
        )
    return proof


def _require_native_plan_identities(plan: dict[str, Any], **identities: str | None) -> None:
    """Require detector or split identities to match a validated study plan.

    Args:
        plan: Validated v1 native study plan.
        **identities: Detector metadata or hashes obtained from the split proof.

    Raises:
        ValueError: At least one recorded identity differs from the plan.
    """
    differences = [f"study_plan.{key}" for key, value in identities.items() if plan[key] != value]
    if differences:
        raise ValueError("Measurement differs from the study plan in " + ", ".join(differences))


def benchmark_native_jsonl(
    path: str | Path,
    *,
    detector: Detector | None = None,
    analysis_profile: AnalysisProfile | None = None,
    development_path: str | Path | None = None,
    strict: bool = True,
    pair_by: str | None = None,
    study_plan: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Measure a local detector's categorical verdicts.

    Args:
        path: UTF-8 JSONL with human or AI labels and nonempty text.
        detector: Local adapter. Omit to use the built-in heuristic.
        analysis_profile: Optional canonical line-ending profile.
        development_path: Optional development file checked for sample and
            source-group overlap.
        strict: Raise on malformed rows. When false, count skipped rows.
        pair_by: Optional source identifier field. Paired mode requires
            exactly one valid human and one valid AI endpoint per source.
        study_plan: Optional decoded v1 plan supplying the profile and pairing
            field and requiring matching detector and verified split identities.
            Planned pairs must have distinct declared sources and normalized text.
            Supply ``development_path`` and leave ``analysis_profile`` and
            ``pair_by`` unset when using a plan.

    Returns:
        Native verdict counts and measured rates for each class, including
        abstentions and failures. Include the split proof or paired verdict
        transitions when requested.

    Raises:
        OSError: An input file could not be read.
        DatasetFormatError: Input rows, paired endpoints, or the supplied split
            fail verification.
        ValueError: The detector or profile is unsupported, or the study plan
            is invalid, conflicts with manual settings, or disagrees with inputs.
    """
    adapter = BuiltinHeuristicDetector() if detector is None else detector
    if is_remote_detector(adapter):
        raise ValueError("Native verdict benchmarking requires a local detector.")
    if study_plan is not None:
        _validate_study_plan(study_plan)
        if development_path is None:
            raise ValueError("A study plan requires the original development dataset.")
        if analysis_profile is not None or pair_by is not None:
            raise ValueError(
                "A study plan cannot be combined with a manual analysis profile or pairing field."
            )
        _require_native_plan_identities(
            study_plan, detector_id=adapter.detector_id, detector_version=adapter.detector_version
        )
        analysis_profile, pair_by = study_plan["analysis_profile"], study_plan["pair_by"]
    if analysis_profile not in (None, CANONICAL_LF):
        raise ValueError("Unsupported analysis profile.")
    proof = None
    if development_path is not None:
        proof = _prove_native_split(development_path, path, strict=strict)
        if study_plan is not None:
            _require_native_plan_identities(
                study_plan,
                development_sha256=proof.training_hash,
                evaluation_sha256=proof.evaluation_hash,
            )
    layout = (
        _native_pair_layout(
            path,
            pair_by,
            distinct_sources=study_plan is not None,
            expected_digest=proof.evaluation_hash if proof is not None else None,
        )
        if pair_by is not None
        else None
    )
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


def _validate_score_cutoff(value: float, name: str) -> None:
    """Validate a finite numeric decision input without changing its stored type.

    Args:
        value: Score cutoff or target rate; booleans are not numbers.
        name: Field name used in diagnostics.

    Raises:
        ValueError: The value is not numeric or cannot be represented as a
            finite floating-point number.
    """
    try:
        require_finite_number(value, name)
    except OverflowError as exc:
        raise ValueError(f"{name} must be finite.") from exc


def _validate_unit_rate(value: float, name: str) -> None:
    """Require a finite numerical rate in the inclusive unit interval."""
    _validate_score_cutoff(value, name)
    if not 0 <= value <= 1:
        raise ValueError(f"{name} must be between 0 and 1.")


def _validate_legacy_fit_metadata(artifact: dict[str, Any]) -> None:
    """Validate optional fit rates and finite metadata in an archived record."""
    reject_nonfinite_value(artifact, "calibration")
    for name in (
        "target_false_positive_rate",
        "observed_false_positive_rate",
        "observed_true_positive_rate",
    ):
        value = artifact.get(name)
        if value is not None:
            _validate_unit_rate(value, name)
