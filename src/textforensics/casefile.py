"""Sealed, portable case files and replay.

A case file is a machine-verifiable audit artifact.  It contains the forensic
bundle, schema versions, registry/calibration references and a SHA-256 seal.
Raw source text is excluded by default and forbidden raw-text keys are
rejected recursively.

Replay verifies:

1. the seal and schema;
2. the SHA-256 of out-of-band text, when supplied;
3. detector re-execution, when detectors are supplied;
4. re-derivation of the Trust Map from sealed conditions and a registry,
   when a registry is supplied.

Replay cannot prove authorship.  It can only establish that the recorded
process is reproducible from the recorded inputs.

Case-file versions
------------------
``v1`` is the legacy shape (no manifest, no creation timestamp).
``v2`` adds the manifest and ``created_at_utc``.  ``v3`` (the U2
legal-process format) adds the U2 legal-process sections: ``input``
(acquisition metadata), ``detector_observations`` (a normalised,
re-verifiable view of the bundle's observations), ``validation_refs``
(pointers into the U1 validation registry), ``limitations`` (mandatory
plain-language disclosure plus counterfactuals), ``process`` (the
D1–D10 due-process/appeal checklist), ``custody`` (an append-only hash
chain), ``seal`` (three-tier seal record: hash always, Ed25519/DSSE
signature, RFC 3161 timestamp reference) and ``gaps`` (absent items
declared with a reason, never silently omitted).  ``v4`` is v3 plus a
per-observation determinism declaration (``determinism`` /
``determinism_reason`` on ``detector_observations`` items, required on
``kind: "observed"`` items): a detector declared ``non_deterministic``
at seal time whose replayed score, verdict, version or calibration
differs is reported ``not_reproducible`` instead of failing replay,
so an inconclusive replay is explicit rather than silently passed.
All four versions verify; only v4 is sealed by default.

The seal record cannot hold the sealed *bundle's* own digest: the
bundle digest depends on the case file's bytes, so a case file that
contained its own bundle digest could never be self-consistent.  The
per-file manifest and the bundle digest therefore live in the sealed
bundle (``sealed_bundle`` module) and in a companion seal record, while
the case file's ``seal`` section holds the case-level signature, the
timestamp reference and the digest-publication record.
"""

from __future__ import annotations

import hashlib
import json
import math
from collections import Counter
from collections.abc import Iterable, Mapping
from copy import deepcopy
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from ._build_info import get_version
from .analysis_input import CANONICAL_LF, prepare_analysis_text
from .atomic_io import atomic_write_bytes
from .conditions import conditions_from_dict
from .detectors import (
    DETERMINISM_VALUES,
    BuiltinHeuristicDetector,
    Detector,
    DetectorPrediction,
    execute_detector,
)
from .evidence import EvidenceAssessment, EvidenceProofs, EvidenceRegistry, split_proof_digest
from .ledger import text_sha256
from .schema import validate_bundle_trust_map_pair, validate_trust_map_dimensions
from .sealing import (
    FORBIDDEN_RAW_TEXT_KEYS,
    assert_case_portable,
    find_forbidden_raw_text_keys,
)
from .trust import _validate_generation_timestamp, assess_trust_map

CASE_SCHEMA_V4 = "textforensics.case-file/v4"
CASE_SCHEMA_V3 = "textforensics.case-file/v3"
CASE_SCHEMA = "textforensics.case-file/v2"
LEGACY_CASE_SCHEMA = "textforensics.case-file/v1"
CASE_SCHEMAS = frozenset({CASE_SCHEMA_V4, CASE_SCHEMA_V3, CASE_SCHEMA, LEGACY_CASE_SCHEMA})
BUNDLE_SCHEMA = "textforensics.forensic-bundle/v2"
LEGACY_BUNDLE_SCHEMA = "textforensics.forensic-bundle/v1"
TRUST_SCHEMA = "textforensics.trust-map/v2"
TRUST_SCHEMA_V3 = "textforensics.trust-map/v3"
DETECTOR_SCHEMA = "textforensics.detector-result/v2"

# The submitted text is hashed in the repository-controlled
# representation: canonical LF newlines, encoded as UTF-8, with no case
# folding or other transformation (see ledger.canonical_text_bytes).
# CRLF and lone-CR newlines are normalised to LF before hashing, so the
# same logical text hashes identically on Windows and Linux (audit
# W6/ENG-08). Recording the rule verbatim is what makes hash-then-reveal
# replay possible: the verifier applies the same steps.
INPUT_NORMALISATION = (
    "The submitted text is hashed in canonical-LF form, encoded as UTF-8, "
    "with CRLF and lone-CR newlines normalised to LF and no case folding "
    "or other transformation."
)

CHECKLIST_ITEMS = ("D1", "D2", "D3", "D4", "D5", "D6", "D7", "D8", "D9", "D10")
CHECKLIST_STATUSES = ("satisfied", "not_satisfied", "not_applicable", "unknown")
CHECKLIST_TITLES = {
    "D1": "Evidence considered, enumerated",
    "D2": "Contrary / exculpatory evidence addressed",
    "D3": "Alternative explanations tested and recorded",
    "D4": "Human review step, named",
    "D5": "Separation of roles",
    "D6": "Limitations disclosed to the subject",
    "D7": "Subject's response recorded",
    "D8": "What would change the decision",
    "D9": "Retention, access & disposal",
    "D10": "Provenance of the process itself",
}
# Greg's decision (Phase 3, §13): the D1–D10 checklist ships with
# "template, not legal advice" framing; legal review is sought only on
# institutional adoption.  The checklist is education-grounded; it is
# not presented as employment-law-compliant.
CHECKLIST_TEMPLATE_NOTICE = (
    "Template, not legal advice. This checklist is an education-grounded "
    "template for due-process review of an AI-text detection finding. It "
    "is not a policy, not legal advice, and not a finding of admissibility "
    "or compliance. Adapt it to the institution's own code with legal "
    "review before consequential use."
)
CHECKLIST_DISPOSITIONS = ("relied_on", "considered", "discounted")

# D3 alternative explanations (research §6.4).  Each entry is recorded
# as tested / not_tested / not_applicable with an outcome.
ALTERNATIVE_EXPLANATIONS = (
    "tutoring_or_editing_assistance",
    "non_native_or_esl_writing",
    "disciplinary_conventions",
    "short_text_limits",
    "paraphrase_or_editing_regime",
    "template_or_boilerplate_text",
)

# D8 counterfactuals recorded when the sealer supplies none of their own.
DEFAULT_COUNTERFACTUALS = (
    "A longer sample of the subject's writing.",
    "Draft or revision history for the submitted text.",
    "A C2PA or other provenance manifest for the document.",
    "A second, independent detector family reaching the same conclusion.",
    "Evidence about the editing or paraphrase regime applied to the text.",
)

CUSTODY_GENESIS_PREV_HASH = "0" * 64

SCORE_NOT_PROBABILITY = (
    "The detector score is not a probability that the text was written by "
    "an AI system. Scores are detector-native values; only a documented "
    "calibration artifact can support a probability, and only for the exact "
    "output semantics it was fitted for."
)
AUTHORSHIP_WARNING = (
    "Text-only detection cannot prove authorship. A detector result is "
    "evidence about textual signals, not a finding about who wrote the text."
)

# Canonical forbidden raw-text keys live in sealing.py (the shared
# privacy helper, W1: C03); this module re-exports the name its tests
# and the bundle check rely on.  Do NOT define a second key set here.
_FORBIDDEN_RAW_KEYS = FORBIDDEN_RAW_TEXT_KEYS


def canonical_json_bytes(payload: Mapping[str, Any]) -> bytes:
    return json.dumps(
        payload,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
        allow_nan=False,
    ).encode("utf-8")


_SEAL_EXCLUDED_KEYS = frozenset({"case_sha256", "created_at_utc"})


def _hash_without_seal(payload: Mapping[str, Any]) -> str:
    """SHA-256 over the case body, excluding the seal and wall-clock fields.

    ``created_at_utc`` is excluded so that sealing the same bundle twice
    produces the same digest regardless of when the seal was created.  The
    timestamp is still recorded in the case file for auditability; it simply
    does not participate in the integrity check.
    """
    body = deepcopy(dict(payload))
    body.pop("case_sha256", None)
    for key in _SEAL_EXCLUDED_KEYS:
        body.pop(key, None)
    return hashlib.sha256(canonical_json_bytes(body)).hexdigest()


def _forbidden_paths(value: Any, path: str = "$") -> list[str]:
    """Backwards-compatible wrapper for :func:`sealing.find_forbidden_raw_text_keys`."""
    return find_forbidden_raw_text_keys(value, path)


def _strip_runtime_ms_from_bundle(bundle: dict[str, Any]) -> dict[str, Any]:
    bundle = deepcopy(bundle)
    for key in ("detector_results", "detector_failures"):
        collection = bundle.get(key)
        if isinstance(collection, list):
            for item in collection:
                if isinstance(item, dict):
                    item.pop("runtime_ms", None)
    robustness = bundle.get("robustness")
    if isinstance(robustness, dict):
        for row in robustness.get("detectors", []):
            if not isinstance(row, dict):
                continue
            for failure in row.get("failures", []):
                if isinstance(failure, dict):
                    failure.pop("runtime_ms", None)
    return bundle


def _validate_digest(value: Any, label: str) -> None:
    if (
        not isinstance(value, str)
        or len(value) != 64
        or any(character not in "0123456789abcdef" for character in value)
    ):
        raise ValueError(f"{label} must be a 64-character lowercase SHA-256 digest.")


def _validate_portable_bundle(bundle: Mapping[str, Any]) -> None:
    schema = bundle.get("schema")
    if not isinstance(schema, str):
        schema = None
    if schema not in {BUNDLE_SCHEMA, LEGACY_BUNDLE_SCHEMA}:
        raise ValueError(
            "Case files require a TextForensics forensic-bundle/v2 object "
            "(v1 is accepted for legacy verification)."
        )
    # C23: the embedded Trust Map version must be an accepted pair for
    # this bundle version (v1 bundle: v1/v2 map; v2 bundle: v2/v3 map).
    # A map without a schema string is left to the verifiers — sealing
    # must not invent a version for a map that declares none — but a
    # declared, incompatible version is refused here, at production
    # time, not only at verification time.
    trust_map = bundle.get("trust_map")
    if isinstance(trust_map, Mapping) and isinstance(trust_map.get("schema"), str):
        pair_errors = validate_bundle_trust_map_pair(schema, trust_map.get("schema"))
        if pair_errors:
            raise ValueError(pair_errors[0])
    _validate_digest(bundle.get("content_sha256"), "content_sha256")

    input_metadata = bundle.get("input")
    if (
        not isinstance(input_metadata, Mapping)
        or input_metadata.get("raw_text_included") is not False
    ):
        raise ValueError("Forensic bundle must explicitly declare raw_text_included=false.")
    if "analysis_profile" in input_metadata and input_metadata["analysis_profile"] != CANONICAL_LF:
        raise ValueError("Forensic bundle declares an unsupported analysis profile.")

    forbidden = _forbidden_paths(bundle)
    if forbidden:
        raise ValueError(
            "Portable case files reject fields that may contain raw source text: "
            + ", ".join(forbidden[:5])
        )


def _calibration_ids(bundle: Mapping[str, Any]) -> list[str]:
    found: set[str] = set()
    for result in bundle.get("detector_results", []):
        if not isinstance(result, Mapping):
            continue
        calibration_id = result.get("calibration_id")
        if isinstance(calibration_id, str) and calibration_id:
            found.add(calibration_id)
        calibration = result.get("calibration")
        if isinstance(calibration, Mapping):
            nested = calibration.get("calibration_id")
            if isinstance(nested, str) and nested:
                found.add(nested)
    return sorted(found)


def _schema_versions(bundle: Mapping[str, Any]) -> dict[str, Any]:
    trust_map = bundle.get("trust_map")
    detector_schema = None
    results = bundle.get("detector_results", [])
    if isinstance(results, list) and results and isinstance(results[0], Mapping):
        detector_schema = results[0].get("schema")
    return {
        "forensic_bundle": bundle.get("schema"),
        "trust_map": trust_map.get("schema") if isinstance(trust_map, Mapping) else None,
        "detector_result": detector_schema or DETECTOR_SCHEMA,
    }


def _manifest_for(bundle: Mapping[str, Any], tool: Mapping[str, Any]) -> dict[str, Any]:
    registry = bundle.get("evidence_registry")
    registry_id = None
    registry_sha256 = None
    if isinstance(registry, Mapping):
        value = registry.get("registry_id")
        if isinstance(value, str):
            registry_id = value
        registry_sha256 = hashlib.sha256(canonical_json_bytes(registry)).hexdigest()
    return {
        "content_sha256": bundle.get("content_sha256"),
        "registry_id": registry_id,
        "registry_sha256": registry_sha256,
        "calibration_ids": _calibration_ids(bundle),
        "schema_versions": _schema_versions(bundle),
        "git_sha": tool.get("git_sha"),
    }


# ---------------------------------------------------------------------------
# Case-file v3 sections (U2)
# ---------------------------------------------------------------------------


def _checklist_item(
    status: str = "unknown",
    *,
    evidence: list[str] | None = None,
    actor: str | None = None,
    at_utc: str | None = None,
    note: str | None = None,
) -> dict[str, Any]:
    if status not in CHECKLIST_STATUSES:
        raise ValueError(f"Invalid checklist status: {status!r}.")
    return {
        "status": status,
        "evidence": list(evidence or []),
        "actor": actor,
        "at_utc": at_utc,
        "note": note,
    }


def build_checklist(
    items: Mapping[str, Mapping[str, Any]] | None = None,
    *,
    policy_version: str | None = None,
    procedure_version: str | None = None,
    reviewer: Mapping[str, Any] | None = None,
    appeal: Mapping[str, Any] | None = None,
    retention: Mapping[str, Any] | None = None,
    contrary_evidence: list[Mapping[str, Any]] | None = None,
    evidence_dispositions: Mapping[str, Mapping[str, Any]] | None = None,
    alternative_explanations: Mapping[str, Mapping[str, Any]] | None = None,
    subject_response: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    """Build the D1–D10 due-process / appeal checklist (``process``).

    Every item defaults to ``unknown`` with a note that nothing was
    recorded at seal time — an unrecorded item is never silently
    presented as satisfied.  Callers supply per-item records (status,
    evidence pointers, actor, timestamp, note) for the items they can
    evidence.  The checklist is a template, not legal advice (see
    ``CHECKLIST_TEMPLATE_NOTICE``).
    """
    supplied = dict(items or {})
    unknown_keys = sorted(set(supplied) - set(CHECKLIST_ITEMS))
    if unknown_keys:
        raise ValueError(f"Unknown checklist items: {', '.join(unknown_keys)}.")
    built: dict[str, Any] = {}
    for item_id in CHECKLIST_ITEMS:
        record = supplied.get(item_id)
        if record is None:
            built[item_id] = _checklist_item(
                note="Not recorded at seal time; complete before consequential use."
            )
            continue
        if not isinstance(record, Mapping):
            raise ValueError(f"Checklist item {item_id} must be a mapping.")
        built[item_id] = _checklist_item(
            str(record.get("status", "unknown")),
            evidence=record.get("evidence"),
            actor=record.get("actor"),
            at_utc=record.get("at_utc"),
            note=record.get("note"),
        )
    dispositions: dict[str, Any] = {}
    for detector_id, disposition in dict(evidence_dispositions or {}).items():
        if not isinstance(disposition, Mapping):
            raise ValueError("Evidence dispositions must be mappings.")
        value = disposition.get("disposition")
        if value not in CHECKLIST_DISPOSITIONS:
            raise ValueError(
                f"Disposition for {detector_id!r} must be one of "
                f"{', '.join(CHECKLIST_DISPOSITIONS)}."
            )
        dispositions[str(detector_id)] = {
            "disposition": value,
            "reason": disposition.get("reason"),
        }
    explanations: dict[str, Any] = {}
    for name, entry in dict(alternative_explanations or {}).items():
        if name not in ALTERNATIVE_EXPLANATIONS:
            raise ValueError(f"Unknown alternative explanation: {name!r}.")
        if not isinstance(entry, Mapping):
            raise ValueError("Alternative explanations must be mappings.")
        tested = entry.get("tested")
        if tested not in {"tested", "not_tested", "not_applicable"}:
            raise ValueError(
                f"Alternative explanation {name!r} needs tested/not_tested/not_applicable."
            )
        explanations[name] = {"tested": tested, "outcome": entry.get("outcome")}
    return {
        "template_notice": CHECKLIST_TEMPLATE_NOTICE,
        "policy_version": policy_version,
        "procedure_version": procedure_version,
        "items": built,
        "reviewer": dict(reviewer) if reviewer is not None else None,
        "appeal": dict(appeal) if appeal is not None else None,
        "retention": dict(retention) if retention is not None else None,
        "contrary_evidence": [dict(entry) for entry in (contrary_evidence or [])],
        "evidence_dispositions": dispositions,
        "alternative_explanations": explanations,
        "subject_response": dict(subject_response) if subject_response is not None else None,
    }


def validate_checklist(process: Mapping[str, Any]) -> list[str]:
    """Structural validation of a ``process`` section. Returns errors."""
    errors: list[str] = []
    if not isinstance(process, Mapping):
        return ["process_not_a_mapping"]
    if process.get("template_notice") != CHECKLIST_TEMPLATE_NOTICE:
        errors.append("checklist_template_notice_missing_or_altered")
    items = process.get("items")
    if not isinstance(items, Mapping):
        return errors + ["checklist_items_missing"]
    for item_id in CHECKLIST_ITEMS:
        record = items.get(item_id)
        if not isinstance(record, Mapping):
            errors.append(f"checklist_{item_id.lower()}_missing")
            continue
        if record.get("status") not in CHECKLIST_STATUSES:
            errors.append(f"checklist_{item_id.lower()}_invalid_status")
        evidence = record.get("evidence")
        if evidence is not None and (
            not isinstance(evidence, list) or any(not isinstance(entry, str) for entry in evidence)
        ):
            errors.append(f"checklist_{item_id.lower()}_invalid_evidence")
    for detector_id, disposition in (process.get("evidence_dispositions") or {}).items():
        if (
            not isinstance(disposition, Mapping)
            or disposition.get("disposition") not in CHECKLIST_DISPOSITIONS
        ):
            errors.append(f"checklist_disposition_invalid:{detector_id}")
    for name, entry in (process.get("alternative_explanations") or {}).items():
        if name not in ALTERNATIVE_EXPLANATIONS:
            errors.append(f"checklist_alternative_explanation_unknown:{name}")
        elif not isinstance(entry, Mapping) or entry.get("tested") not in {
            "tested",
            "not_tested",
            "not_applicable",
        }:
            errors.append(f"checklist_alternative_explanation_invalid:{name}")
    return errors


def _custody_entry_hash(
    *, actor: str, action: str, at_utc: str, note: str | None, prev_hash: str
) -> str:
    payload = {
        "actor": actor,
        "action": action,
        "at_utc": at_utc,
        "note": note,
        "prev_hash": prev_hash,
    }
    return hashlib.sha256(canonical_json_bytes(payload)).hexdigest()


def chain_custody_entry(
    custody: list[dict[str, Any]],
    *,
    actor: str,
    action: str,
    at_utc: str,
    note: str | None = None,
) -> dict[str, Any]:
    """Append one entry to a custody hash chain (returns the new entry).

    Each entry hash covers the previous entry hash plus the event bytes,
    so tampering with any entry breaks every subsequent link.  The
    genesis entry chains from 32 zero bytes.
    """
    if not isinstance(actor, str) or not actor.strip():
        raise ValueError("Custody actor must be a non-empty string.")
    if not isinstance(action, str) or not action.strip():
        raise ValueError("Custody action must be a non-empty string.")
    if not isinstance(at_utc, str) or not at_utc.strip():
        raise ValueError("Custody at_utc must be a non-empty string.")
    prev_hash = custody[-1]["entry_hash"] if custody else CUSTODY_GENESIS_PREV_HASH
    entry = {
        "actor": actor,
        "action": action,
        "at_utc": at_utc,
        "note": note,
        "prev_hash": prev_hash,
        "entry_hash": _custody_entry_hash(
            actor=actor, action=action, at_utc=at_utc, note=note, prev_hash=prev_hash
        ),
    }
    return entry


def verify_custody(custody: Any) -> list[str]:
    """Verify a custody hash chain. Returns errors (empty when valid)."""
    errors: list[str] = []
    if not isinstance(custody, list) or not custody:
        return ["custody_missing_or_empty"]
    prev_hash = CUSTODY_GENESIS_PREV_HASH
    for index, entry in enumerate(custody):
        if not isinstance(entry, Mapping):
            errors.append(f"custody_entry_not_a_mapping:{index}")
            return errors
        if entry.get("prev_hash") != prev_hash:
            errors.append(f"custody_chain_broken:{index}")
            return errors
        expected = _custody_entry_hash(
            actor=str(entry.get("actor")),
            action=str(entry.get("action")),
            at_utc=str(entry.get("at_utc")),
            note=entry.get("note"),
            prev_hash=prev_hash,
        )
        if entry.get("entry_hash") != expected:
            errors.append(f"custody_entry_hash_mismatch:{index}")
            return errors
        prev_hash = str(entry.get("entry_hash"))
    return errors


def build_case_input(
    bundle: Mapping[str, Any],
    *,
    source: Mapping[str, Any] | None = None,
    acquired_by: str | None = None,
    acquisition_method: str | None = None,
    authorisation_ref: str | None = None,
    acquired_at_utc: str | None = None,
    normalisation: str | None = None,
) -> tuple[dict[str, Any], list[dict[str, str]]]:
    """Build the v3 ``input`` (acquisition) section plus its gaps.

    Returns ``(input_section, gaps)``.  Word/character counts come from
    the bundle's ``input_conditions``; sentence/paragraph counts are not
    recorded by the forensic bundle and are always declared as gaps.
    """
    gaps: list[dict[str, str]] = []
    conditions = bundle.get("input_conditions")
    word_count = None
    char_count = None
    if isinstance(conditions, Mapping):
        word_count = conditions.get("word_count")
        char_count = conditions.get("char_count")
    if not isinstance(word_count, int):
        word_count = None
        gaps.append(
            {
                "field": "input.word_count",
                "reason": "The forensic bundle carries no input_conditions word count.",
            }
        )
    if not isinstance(char_count, int):
        char_count = None
        gaps.append(
            {
                "field": "input.char_count",
                "reason": "The forensic bundle carries no input_conditions character count.",
            }
        )
    gaps.append(
        {
            "field": "input.sentence_count",
            "reason": (
                "Sentence counts are not recorded by the forensic bundle "
                "(input_conditions carries word and character counts only)."
            ),
        }
    )
    gaps.append(
        {
            "field": "input.paragraph_count",
            "reason": (
                "Paragraph counts are not recorded by the forensic bundle "
                "(input_conditions carries word and character counts only)."
            ),
        }
    )
    source_section: dict[str, Any] = {}
    if source is not None:
        if not isinstance(source, Mapping):
            raise ValueError("input source must be a mapping.")
        for key in ("system", "receipt_id"):
            value = source.get(key)
            if isinstance(value, str) and value:
                source_section[key] = value
        filename_hash = source.get("filename_sha256")
        if filename_hash is not None:
            _validate_digest(filename_hash, "source.filename_sha256")
            source_section["filename_sha256"] = filename_hash
    if not source_section:
        gaps.append(
            {
                "field": "input.source",
                "reason": "No submission-system, receipt, or filename hash was supplied at seal time.",
            }
        )
    for field_name, value in (
        ("input.acquired_by", acquired_by),
        ("input.acquisition_method", acquisition_method),
        ("input.authorisation_ref", authorisation_ref),
        ("input.acquired_at_utc", acquired_at_utc),
    ):
        if not isinstance(value, str) or not value:
            gaps.append(
                {
                    "field": field_name,
                    "reason": f"No {field_name.split('.', 1)[1]} was supplied at seal time.",
                }
            )
    return (
        {
            "content_sha256": bundle.get("content_sha256"),
            "normalisation": normalisation or INPUT_NORMALISATION,
            "word_count": word_count,
            "char_count": char_count,
            "source": source_section,
            "acquired_at_utc": acquired_at_utc,
            "acquired_by": acquired_by,
            "acquisition_method": acquisition_method,
            "authorisation_ref": authorisation_ref,
        },
        gaps,
    )


def _resolve_determinism(entry: Mapping[str, Any]) -> tuple[str, str | None]:
    """Resolve a bundle entry's determinism declaration.

    Returns ``(determinism, reason)`` where determinism is one of
    ``"deterministic"`` / ``"non_deterministic"`` / ``"unknown"``.
    An absent declaration is ``"unknown"`` with no reason.  A present
    but invalid value (or a non-string reason) raises ``ValueError``:
    sealing must fail closed on a bogus declaration, and verification
    reports it as an error rather than trusting it.
    """
    value = entry.get("determinism")
    if value is None:
        value = "unknown"
    if value not in DETERMINISM_VALUES:
        raise ValueError(f"Invalid determinism declaration: {value!r}.")
    reason = entry.get("determinism_reason")
    if reason is not None and not isinstance(reason, str):
        raise ValueError("determinism_reason must be a string or null.")
    return str(value), reason


def build_detector_observations(
    bundle: Mapping[str, Any],
    *,
    dispositions: Mapping[str, Mapping[str, Any]] | None = None,
) -> list[dict[str, Any]]:
    """Build the v3/v4 ``detector_observations`` view of the bundle.

    A normalised, re-verifiable view of ``detector_results``,
    ``detector_failures`` and ``plugin_health``: every observation
    carries detector ID/version, checkpoint/provider version, config
    hash, runtime, calibration ID and native score semantics.  Failures
    are recorded with their reason, never silently dropped.  Every
    observation also carries the seal-time determinism declaration
    (``determinism`` / ``determinism_reason``): the bundle-recorded
    value where the analysis recorded one, ``"unknown"`` otherwise.
    In v4, ``determinism`` is required on ``kind: "observed"`` items;
    on ``failed`` / ``plugin_health`` items it is optional in the
    schema (absent means unknown), but the sealer always writes it so
    a sealed file is self-describing.

    Args:
        bundle: Serialized forensic bundle with results, failures, and
            plugin health records.
        dispositions: Optional review decisions keyed by detector ID.
            Each entry may supply a disposition and its reason.

    Returns:
        Observation rows with the successful results first, followed by
        detector failures and plugin health records.
    """
    observations: list[dict[str, Any]] = []
    for result in bundle.get("detector_results", []):
        if not isinstance(result, Mapping):
            continue
        detector_id = result.get("detector_id")
        disposition = (dispositions or {}).get(str(detector_id)) or {}
        determinism, determinism_reason = _resolve_determinism(result)
        observations.append(
            {
                "kind": "observed",
                "detector_id": detector_id,
                "detector_version": result.get("detector_version"),
                "checkpoint_or_provider_version": result.get("checkpoint_version")
                or result.get("provider_version")
                or result.get("model_version"),
                "config_hash": result.get("config_hash"),
                "runtime": result.get("runtime"),
                "calibration_id": result.get("calibration_id"),
                "score": result.get("score"),
                "score_semantics": result.get("score_semantics"),
                "verdict": result.get("verdict"),
                "native_score_direction": result.get("native_score_direction"),
                "score_range": result.get("score_range"),
                "supported_languages": result.get("supported_languages"),
                "min_words": result.get("min_words"),
                "disposition": disposition.get("disposition"),
                "disposition_reason": disposition.get("reason"),
                "determinism": determinism,
                "determinism_reason": determinism_reason,
            }
        )
    for failure in bundle.get("detector_failures", []):
        if not isinstance(failure, Mapping):
            continue
        determinism, determinism_reason = _resolve_determinism(failure)
        observations.append(
            {
                "kind": "failed",
                "detector_id": failure.get("detector_id"),
                "detector_version": None,
                "checkpoint_or_provider_version": None,
                "config_hash": None,
                "runtime": None,
                "calibration_id": None,
                "score": None,
                "score_semantics": None,
                "verdict": None,
                "native_score_direction": None,
                "score_range": None,
                "supported_languages": None,
                "min_words": None,
                "disposition": None,
                "disposition_reason": None,
                "reason": failure.get("reason") or failure.get("error") or "detector failed",
                "detail": dict(failure),
                "determinism": determinism,
                "determinism_reason": determinism_reason,
            }
        )
    for row in bundle.get("plugin_health", []):
        if not isinstance(row, Mapping):
            continue
        observations.append(
            {
                "kind": "plugin_health",
                "detector_id": row.get("detector_id") or row.get("plugin"),
                "detector_version": None,
                "checkpoint_or_provider_version": None,
                "config_hash": None,
                "runtime": None,
                "calibration_id": None,
                "score": None,
                "score_semantics": None,
                "verdict": None,
                "native_score_direction": None,
                "score_range": None,
                "supported_languages": None,
                "min_words": None,
                "disposition": None,
                "disposition_reason": None,
                "reason": None,
                "detail": dict(row),
                "determinism": "unknown",
                "determinism_reason": None,
            }
        )
    return observations


def _apply_determinism_overrides(
    bundle: dict[str, Any],
    determinism: Mapping[str, str] | None,
    determinism_reasons: Mapping[str, str] | None,
) -> None:
    """Apply seal-time determinism overrides to the bundle being sealed.

    ``determinism`` / ``determinism_reasons`` are keyed by detector
    ID; an explicit override wins over the bundle-recorded value.  The
    override is written into the sealed bundle copy's
    ``detector_results`` / ``detector_failures`` entries as well as the
    observations built from them, so the sealed artifact stays
    internally consistent: verification rebuilds the observations from
    the sealed bundle and compares them exactly, and the declaration
    itself is protected by the case hash (and T2 signature, when one
    is attached).  An override for a detector ID that appears nowhere
    in the bundle, an invalid determinism value, or a non-string
    reason raises ``ValueError`` — a declaration must never be
    silently dropped.  A detector with no override and no
    bundle-recorded value stays ``"unknown"``.
    """
    if determinism is None and determinism_reasons is None:
        return
    determinism = dict(determinism or {})
    determinism_reasons = dict(determinism_reasons or {})
    for detector_id, value in determinism.items():
        if value not in DETERMINISM_VALUES:
            raise ValueError(
                f"Invalid determinism for {detector_id!r}: {value!r} "
                "(expected 'deterministic', 'non_deterministic' or 'unknown')."
            )
    for detector_id, reason in determinism_reasons.items():
        if not isinstance(reason, str):
            raise ValueError(f"determinism_reason for {detector_id!r} must be a string.")
    known_ids = {
        str(entry.get("detector_id"))
        for key in ("detector_results", "detector_failures")
        for entry in bundle.get(key, [])
        if isinstance(entry, Mapping) and entry.get("detector_id")
    }
    for detector_id in set(determinism) | set(determinism_reasons):
        if detector_id not in known_ids:
            raise ValueError(
                f"Determinism override for unknown detector: {detector_id!r} "
                "(no such detector in the bundle)."
            )
    for key in ("detector_results", "detector_failures"):
        for entry in bundle.get(key, []):
            if not isinstance(entry, Mapping):
                continue
            detector_id = str(entry.get("detector_id"))
            if detector_id in determinism:
                entry["determinism"] = determinism[detector_id]
                entry["determinism_reason"] = determinism_reasons.get(detector_id)


def build_validation_refs(
    bundle: Mapping[str, Any],
    registry: Any | None,
    *,
    now: str | None = None,
) -> tuple[list[dict[str, Any]], list[dict[str, str]]]:
    """Build the v3 ``validation_refs`` pointers into the U1 registry.

    For each observed detector, the references list matching records
    with their stored and effective statuses. The first recorded
    slice supplies a native human false-positive measurement and its
    slice ID when available. Each reference records the registry ID
    as its digest.

    Args:
        bundle: Serialized forensic bundle with input conditions and
            observed detector identities.
        registry: Validation registry that supplies matching records.
            A value of ``None`` records a missing registry as a gap.
        now: Assessment time as an ISO-8601 date or datetime string.
            Defaults to one current UTC instant for all references.

    Returns:
        The validation references and any gaps in producing them.
    """
    if registry is None:
        return [], [
            {
                "field": "validation_refs",
                "reason": "No validation registry was supplied at seal time; no evidence pointers were recorded.",
            }
        ]
    from .validation import INPUT_EDITING_REGIME_MAP, _now_utc, effective_status

    conditions_payload = bundle.get("input_conditions")
    try:
        conditions = conditions_from_dict(conditions_payload)
    except (KeyError, TypeError, ValueError):
        return [], [
            {
                "field": "validation_refs",
                "reason": "The forensic bundle's input_conditions are invalid, so no regime matching was possible.",
            }
        ]
    mapped_editing = INPUT_EDITING_REGIME_MAP.get(conditions.effective_editing_regime, "unknown")
    refs: list[dict[str, Any]] = []
    observations = {
        str(result.get("detector_id")): result
        for result in bundle.get("detector_results", [])
        if isinstance(result, Mapping) and result.get("detector_id")
    }
    assessment_time = _now_utc() if now is None else now
    for detector_id in sorted(observations):
        records = registry.matching(
            language=conditions.effective_language
            if conditions.effective_language != "und"
            else None,
            word_count=conditions.word_count,
            domain=conditions.effective_domain
            if conditions.effective_domain != "unknown"
            else None,
            editing_regime=mapped_editing if mapped_editing != "unknown" else None,
            detector_id=detector_id,
        )
        detector_version = observations[detector_id].get("detector_version")
        record_refs: list[dict[str, Any]] = []
        for record in records:
            payload = record.to_dict()
            metrics = payload.get("metrics") or []
            first_slice = metrics[0] if metrics else None
            fpr_native = None
            if isinstance(first_slice, Mapping):
                raw_fpr = first_slice.get("fpr_native")
                if isinstance(raw_fpr, Mapping):
                    fpr_native = {
                        "value": raw_fpr.get("value"),
                        "n": raw_fpr.get("n"),
                        "ci_lower": raw_fpr.get("ci_lower"),
                        "ci_upper": raw_fpr.get("ci_upper"),
                        "method": raw_fpr.get("method"),
                    }
                    slice_id = first_slice.get("slice_id")
                    if isinstance(slice_id, str) and slice_id:
                        fpr_native["slice_id"] = slice_id
            regime = payload.get("regime") or {}
            record_refs.append(
                {
                    "record_id": record.record_id,
                    "stored_status": record.status,
                    "effective_status": effective_status(
                        record, detector_version=str(detector_version), now=assessment_time
                    ),
                    "regime": regime,
                    "fpr_native": fpr_native,
                }
            )
        refs.append(
            {
                "detector_id": detector_id,
                "detector_version": detector_version,
                "registry_id": registry.registry_id,
                "registry_sha256": registry.registry_id,
                "covers_input_regime": bool(record_refs),
                "records": record_refs,
            }
        )
    return refs, []


def build_limitations(
    bundle: Mapping[str, Any],
    validation_refs: list[dict[str, Any]] | None = None,
    *,
    counterfactuals: list[str] | None = None,
) -> dict[str, Any]:
    """Build the v3 ``limitations`` section (D6 disclosure + D8).

    The human false-positive disclosure identifies the first reported
    measurement and its record's effective status when available. With
    no measurement, it reports unknown worst-slice coverage.

    Args:
        bundle: Serialized forensic bundle with its limitations.
        validation_refs: References produced by ``build_validation_refs``.
        counterfactuals: Optional list of counterfactual descriptions.
            Defaults to the standard descriptions for a case.

    Returns:
        A case limitations object with plain-language disclosures,
        counterfactuals, and the original bundle limitations.
    """
    fpr_text = (
        "No human false-positive evidence is available for this input "
        "regime in the validation records supplied at seal time; the "
        "worst-slice human false-positive rate is unknown."
    )
    records = (record for ref in validation_refs or [] for record in ref.get("records", []))
    for record in records:
        fpr = record.get("fpr_native") or {}
        value = fpr.get("value")
        if value is None:
            continue
        ci_lower = fpr.get("ci_lower")
        ci_upper = fpr.get("ci_upper")
        details: list[str] = []
        if ci_lower is not None and ci_upper is not None:
            details.append(f"CI [{ci_lower:.4f}, {ci_upper:.4f}]")
        sample_count = fpr.get("n")
        if sample_count is not None:
            details.append(f"n={sample_count}")
        estimate = f"{value:.4f}"
        if details:
            estimate += f" ({', '.join(details)})"
        reference = f"validation record {record.get('record_id')}"
        if fpr.get("slice_id"):
            reference += f", slice {fpr['slice_id']}"
        fpr_text = f"A recorded human false-positive rate of {estimate} appears in {reference}."
        status = record.get("effective_status")
        if isinstance(status, str) and status:
            fpr_text += f" The validation record's effective status was {status}."
        break
    bundle_limitations = bundle.get("limitations")
    return {
        "plain_language": {
            "score_not_probability": SCORE_NOT_PROBABILITY,
            "authorship_warning": AUTHORSHIP_WARNING,
            "human_fpr": fpr_text,
        },
        "counterfactuals": list(counterfactuals)
        if counterfactuals is not None
        else list(DEFAULT_COUNTERFACTUALS),
        "bundle_limitations": list(bundle_limitations)
        if isinstance(bundle_limitations, list)
        else [],
    }


def _checklist_consistency(case: Mapping[str, Any], bundle: Mapping[str, Any]) -> list[str]:
    """Re-derive checklist consistency from the sealed evidence.

    A ``satisfied`` item must be supported by the sealed evidence; an
    unsupported ``satisfied`` is an error, not a warning.  Items marked
    ``not_satisfied`` / ``not_applicable`` / ``unknown`` are declarations
    and are not re-derived.  The rules are deliberately narrow and
    deterministic (research §6.6, step 6).
    """
    errors: list[str] = []
    process = case.get("process")
    if not isinstance(process, Mapping):
        return ["checklist_missing"]
    errors.extend(f"checklist_invalid:{detail}" for detail in validate_checklist(process))
    items = process.get("items")
    if not isinstance(items, Mapping):
        return errors + ["checklist_items_missing"]
    observations = case.get("detector_observations") or []
    observed = [item for item in observations if isinstance(item, Mapping)]

    def _status(item_id: str) -> str | None:
        record = items.get(item_id)
        return record.get("status") if isinstance(record, Mapping) else None

    # D1: every observation needs a disposition (relied on / considered /
    # discounted + why) before the evidence can be called enumerated.
    if _status("D1") == "satisfied":
        missing = [
            str(item.get("detector_id"))
            for item in observed
            if item.get("kind") == "observed" and not item.get("disposition")
        ]
        if missing:
            errors.append(
                f"checklist_d1_unsupported:missing_disposition:{','.join(sorted(missing))}"
            )
    # D2: detector disagreement without a recorded contrary-evidence entry
    # cannot be called addressed.
    if _status("D2") == "satisfied":
        verdicts = {item.get("verdict") for item in observed if item.get("kind") == "observed"}
        if "ai_like" in verdicts and "human_like" in verdicts:
            contrary = process.get("contrary_evidence")
            if not isinstance(contrary, list) or not contrary:
                errors.append("checklist_d2_unsupported:detector_disagreement_unaddressed")
            else:
                for entry in contrary:
                    if not isinstance(entry, Mapping) or not entry.get("detector_id"):
                        errors.append("checklist_d2_unsupported:contrary_evidence_incomplete")
                        break
    # D3: every listed alternative explanation needs a tested verdict.
    if _status("D3") == "satisfied":
        explanations = process.get("alternative_explanations")
        if not isinstance(explanations, Mapping) or not explanations:
            errors.append("checklist_d3_unsupported:no_alternative_explanations_recorded")
    # D4: the reviewer must be named, with reasoning in their own words
    # and an explicit agree/disagree position.
    if _status("D4") == "satisfied":
        reviewer = process.get("reviewer")
        if not isinstance(reviewer, Mapping):
            errors.append("checklist_d4_unsupported:reviewer_missing")
        else:
            if not reviewer.get("identity") or not reviewer.get("role"):
                errors.append("checklist_d4_unsupported:reviewer_unidentified")
            if not reviewer.get("reasoning"):
                errors.append("checklist_d4_unsupported:reasoning_missing")
            if reviewer.get("agreed_with_tool") not in {True, False}:
                errors.append("checklist_d4_unsupported:position_missing")
    # D5: the appeal decider must be a different person from the decider.
    if _status("D5") == "satisfied":
        appeal = process.get("appeal")
        if not isinstance(appeal, Mapping):
            errors.append("checklist_d5_unsupported:appeal_missing")
        else:
            decider = appeal.get("decider")
            appeal_decider = appeal.get("appeal_decider")
            if not decider or not appeal_decider:
                errors.append("checklist_d5_unsupported:deciders_missing")
            elif decider == appeal_decider:
                errors.append("checklist_d5_unsupported:same_decider_for_appeal")
            if not appeal.get("route") or not appeal.get("deadline"):
                errors.append("checklist_d5_unsupported:route_or_deadline_missing")
    # D6: the plain-language disclosure must be present and complete.
    if _status("D6") == "satisfied":
        limitations = case.get("limitations")
        plain = limitations.get("plain_language") if isinstance(limitations, Mapping) else None
        if not isinstance(plain, Mapping) or not all(
            isinstance(plain.get(key), str) and plain[key].strip()
            for key in ("score_not_probability", "authorship_warning", "human_fpr")
        ):
            errors.append("checklist_d6_unsupported:limitations_disclosure_incomplete")
    # D7: the subject must have been given the opportunity to respond;
    # either the response is attached or its absence is recorded.
    if _status("D7") == "satisfied":
        response = process.get("subject_response")
        if not isinstance(response, Mapping):
            errors.append("checklist_d7_unsupported:subject_response_missing")
        elif not response.get("opportunity_given"):
            errors.append("checklist_d7_unsupported:opportunity_not_given")
        elif not response.get("response_attached") and not response.get("note"):
            errors.append("checklist_d7_unsupported:absence_not_recorded")
    # D8: counterfactuals must be recorded.
    if _status("D8") == "satisfied":
        limitations = case.get("limitations")
        counterfactuals = (
            limitations.get("counterfactuals") if isinstance(limitations, Mapping) else None
        )
        if not isinstance(counterfactuals, list) or not counterfactuals:
            errors.append("checklist_d8_unsupported:no_counterfactuals")
    # D9: retention, access and disposal terms must all be recorded.
    if _status("D9") == "satisfied":
        retention = process.get("retention")
        if not isinstance(retention, Mapping) or not all(
            isinstance(retention.get(key), str) and retention[key].strip()
            for key in ("period", "legal_basis", "access", "disposal", "expungement")
        ):
            errors.append("checklist_d9_unsupported:retention_terms_incomplete")
    # D10: policy and procedure versions must be recorded.
    if _status("D10") == "satisfied" and (
        not process.get("policy_version") or not process.get("procedure_version")
    ):
        errors.append("checklist_d10_unsupported:policy_or_procedure_version_missing")
    return errors


def _observations_match(sealed: list, expected: list, *, version: str) -> bool:
    """Compare sealed observations against the rebuilt ones.

    v4 compares exactly, determinism included.  v3 compares ignoring
    the determinism fields: determinism is optional in v3, so a v3
    file sealed before determinism existed carries no declaration to
    compare against — requiring it would break verification of
    genuine older v3 files.
    """
    if version == "v4":
        return sealed == expected

    def _strip(items: list) -> list:
        return [
            {
                key: value
                for key, value in item.items()
                if key not in ("determinism", "determinism_reason")
            }
            if isinstance(item, Mapping)
            else item
            for item in items
        ]

    return _strip(sealed) == _strip(expected)


def _is_superseded_signature(entry: Any) -> bool:
    """Shape check for one ``seal.previous_signatures`` entry (W3: C22).

    A superseded signature is the previous signature preserved verbatim
    (algorithm, key fingerprint, signer, DSSE envelope) plus the
    reason and timestamp of its supersession.  A malformed entry fails
    verification; a well-formed one is historical evidence, never the
    current seal.
    """
    if not isinstance(entry, Mapping):
        return False
    if entry.get("algorithm") != "ed25519":
        return False
    fingerprint = entry.get("key_fingerprint")
    if (
        not isinstance(fingerprint, str)
        or len(fingerprint) != 64
        or any(c not in "0123456789abcdef" for c in fingerprint)
    ):
        return False
    if not isinstance(entry.get("signer"), Mapping):
        return False
    if not isinstance(entry.get("dsse"), Mapping):
        return False
    if not isinstance(entry.get("superseded_reason"), str) or not entry["superseded_reason"]:
        return False
    return isinstance(entry.get("superseded_at_utc"), str) and bool(entry["superseded_at_utc"])


def _verify_case_sections(
    case: Mapping[str, Any], bundle: Mapping[str, Any], *, version: str = "v3"
) -> list[str]:
    """Verify the v3/v4-only sections against the sealed bundle.

    ``version`` is ``"v3"`` or ``"v4"``.  v4 additionally requires a
    ``determinism`` declaration on every ``kind: "observed"`` item
    (``failed`` / ``plugin_health`` items keep it optional: absent
    means unknown).  The observations are rebuilt from the sealed
    bundle and compared exactly, determinism included — the sealed
    bundle carries the seal-time declaration (an explicit override is
    recorded in the sealed bundle copy at seal time, so the rebuild
    sees it).
    """
    errors: list[str] = []
    prefix = "v4" if version == "v4" else "v3"
    input_section = case.get("input")
    if not isinstance(input_section, Mapping):
        errors.append("v3_input_missing")
    elif input_section.get("content_sha256") != bundle.get("content_sha256"):
        errors.append("v3_input_content_sha256_mismatch")
    observations = case.get("detector_observations")
    if not isinstance(observations, list):
        errors.append("v3_detector_observations_missing")
    else:
        # A present declaration must be a valid one, in both versions;
        # v4 additionally requires it on every observed item.
        for item in observations:
            if not isinstance(item, Mapping) or item.get("kind") != "observed":
                continue
            detector_id = item.get("detector_id")
            if "determinism" not in item:
                if version == "v4":
                    errors.append(f"v4_detector_observations_determinism_missing:{detector_id}")
            elif item.get("determinism") not in DETERMINISM_VALUES:
                errors.append(f"{prefix}_detector_observations_determinism_invalid:{detector_id}")
            reason = item.get("determinism_reason")
            if reason is not None and not isinstance(reason, str):
                errors.append(
                    f"{prefix}_detector_observations_determinism_reason_invalid:{detector_id}"
                )
        try:
            expected = build_detector_observations(
                bundle,
                dispositions=(case.get("process") or {}).get("evidence_dispositions")
                if isinstance(case.get("process"), Mapping)
                else None,
            )
        except ValueError:
            errors.append(f"{prefix}_detector_observations_invalid")
        else:
            if not _observations_match(observations, expected, version=version):
                errors.append("v3_detector_observations_mismatch")
    refs = case.get("validation_refs")
    if not isinstance(refs, list):
        errors.append("v3_validation_refs_missing")
    else:
        for ref in refs:
            if not isinstance(ref, Mapping):
                errors.append("v3_validation_ref_invalid")
                continue
            registry_id = ref.get("registry_id")
            if (
                not isinstance(registry_id, str)
                or len(registry_id) != 64
                or any(c not in "0123456789abcdef" for c in registry_id)
            ):
                errors.append("v3_validation_ref_registry_id_invalid")
            if ref.get("registry_sha256") != registry_id:
                errors.append("v3_validation_ref_registry_sha256_mismatch")
    limitations = case.get("limitations")
    if not isinstance(limitations, Mapping):
        errors.append("v3_limitations_missing")
    else:
        plain = limitations.get("plain_language")
        if not isinstance(plain, Mapping) or not all(
            isinstance(plain.get(key), str) and plain[key].strip()
            for key in ("score_not_probability", "authorship_warning", "human_fpr")
        ):
            errors.append("v3_limitations_incomplete")
        if not isinstance(limitations.get("counterfactuals"), list):
            errors.append("v3_limitations_counterfactuals_missing")
    errors.extend(_checklist_consistency(case, bundle))
    custody = case.get("custody")
    errors.extend(f"custody_{detail}" for detail in verify_custody(custody))
    seal = case.get("seal")
    if not isinstance(seal, Mapping):
        errors.append("v3_seal_missing")
    else:
        if seal.get("algorithm") != "sha256":
            errors.append("v3_seal_algorithm_invalid")
        if (
            isinstance(custody, list)
            and custody
            and seal.get("custody_head") != custody[-1].get("entry_hash")
        ):
            errors.append("v3_seal_custody_head_mismatch")
        signature = seal.get("signature")
        if signature is not None:
            if not isinstance(signature, Mapping):
                errors.append("v3_seal_signature_invalid")
            else:
                if signature.get("algorithm") != "ed25519":
                    errors.append("v3_seal_signature_algorithm_invalid")
                fingerprint = signature.get("key_fingerprint")
                if (
                    not isinstance(fingerprint, str)
                    or len(fingerprint) != 64
                    or any(c not in "0123456789abcdef" for c in fingerprint)
                ):
                    errors.append("v3_seal_signature_fingerprint_invalid")
                if not isinstance(signature.get("dsse"), Mapping):
                    errors.append("v3_seal_signature_dsse_missing")
                if not isinstance(signature.get("signer"), Mapping):
                    errors.append("v3_seal_signature_signer_missing")
        timestamp = seal.get("timestamp")
        if timestamp is not None and not isinstance(timestamp, Mapping):
            errors.append("v3_seal_timestamp_invalid")
        digest_publication = seal.get("digest_publication")
        if digest_publication is not None and not isinstance(digest_publication, Mapping):
            errors.append("v3_seal_digest_publication_invalid")
        previous = seal.get("previous_signatures")
        if previous is not None and (
            not isinstance(previous, list)
            or any(not _is_superseded_signature(entry) for entry in previous)
        ):
            errors.append("v3_seal_previous_signatures_invalid")
    gaps = case.get("gaps")
    if not isinstance(gaps, list):
        errors.append("v3_gaps_missing")
    else:
        for gap in gaps:
            if (
                not isinstance(gap, Mapping)
                or not isinstance(gap.get("field"), str)
                or not gap["field"]
                or not isinstance(gap.get("reason"), str)
                or not gap["reason"]
            ):
                errors.append("v3_gaps_invalid")
                break
    return errors


def _v3_registry_matches(trust_map: Any, validation_registry: Any) -> bool:
    if not isinstance(trust_map, Mapping) or trust_map.get("schema") != TRUST_SCHEMA_V3:
        return True
    summary = trust_map.get("evidence_registry")
    registry_id = summary.get("registry_id") if isinstance(summary, Mapping) else None
    return registry_id is None or registry_id == validation_registry.registry_id


def seal_case_file(
    forensic_bundle: Mapping[str, Any],
    deterministic: bool = False,
    fixed_timestamp: str | None = None,
    *,
    version: str = "v4",
    process: Mapping[str, Any] | None = None,
    custody: Iterable[Mapping[str, Any]] | None = None,
    validation_registry: Any | None = None,
    input_meta: Mapping[str, Any] | None = None,
    signing_seed: bytes | None = None,
    signer: Mapping[str, Any] | None = None,
    digest_publication: Mapping[str, Any] | None = None,
    limitations: Mapping[str, Any] | None = None,
    determinism: Mapping[str, str] | None = None,
    determinism_reasons: Mapping[str, str] | None = None,
    include_raw_text: bool = False,
) -> dict[str, Any]:
    """Seal a forensic bundle into a versioned case record.

    Args:
        forensic_bundle: Versioned serialized forensic report.
        deterministic: Use a fixed generation timestamp and normalize
            recorded runtime fields for reproducible output.
        fixed_timestamp: Timestamp with a UTC offset for deterministic
            output. The original spelling is retained. The default is
            ``1970-01-01T00:00:00+00:00``.
        version: Case schema version. Version 4 adds per-observation
            determinism to version 3. Legacy version 1 bundles seal as
            legacy cases. Versions 3 and 4 require a version 2 bundle.
        process: Version 3 or 4 process data. The D1–D10 checklist defaults
            to unknown.
        custody: Optional events appended to the case's genesis event.
        validation_registry: Registry snapshot for the case's validation
            references. Supply the registry identified by the Trust Map.
        input_meta: Input acquisition details including source, acquirer,
            method, authorisation reference and UTC timestamp.
        signing_seed: Optional seed for an attached case signature.
        signer: Signer metadata used with the signing seed.
        digest_publication: Reference to a separate publication of the
            sealed digest.
        limitations: Additional case limitations.
        determinism: Explicit detector determinism by detector ID for
            version 3 or 4 observations. An override wins over the
            bundle declaration. Missing declarations resolve to unknown.
        determinism_reasons: Reasons for the detector determinism declarations.
        include_raw_text: Permit raw text in case metadata. Portable case
            verification requires the default of ``False``.

    Returns:
        A new case mapping with its seal digest, copied forensic bundle,
        and the metadata supported by the selected case version.

    Raises:
        ValueError: The bundle, version, or supplied case metadata cannot
            be used to construct the selected case format.
    """
    if version not in {"v1", "v2", "v3", "v4"}:
        raise ValueError(f"Unsupported case-file version: {version!r}.")
    if deterministic and fixed_timestamp is not None:
        _validate_generation_timestamp(fixed_timestamp, "fixed_timestamp")
    bundle = deepcopy(dict(forensic_bundle))
    _validate_portable_bundle(bundle)
    if validation_registry is not None and not _v3_registry_matches(
        bundle.get("trust_map"), validation_registry
    ):
        raise ValueError("The supplied validation registry does not match the v3 Trust Map.")

    if deterministic:
        timestamp = fixed_timestamp or "1970-01-01T00:00:00+00:00"
        bundle["generated_at_utc"] = timestamp
        trust_map = bundle.get("trust_map")
        if isinstance(trust_map, dict):
            summary = trust_map.get("evidence_registry")
            original_time = trust_map.get("generated_at_utc")
            if (
                trust_map.get("schema") == TRUST_SCHEMA_V3
                and isinstance(summary, dict)
                and (summary.get("record_count") or "derivation" in summary)
                and isinstance(original_time, str)
                and original_time != timestamp
            ):
                summary.setdefault("assessed_at_utc", original_time)
            trust_map["generated_at_utc"] = timestamp
        bundle = _strip_runtime_ms_from_bundle(bundle)
    else:
        timestamp = datetime.now(UTC).isoformat()

    provenance = bundle.get("provenance")
    git_sha = provenance.get("git_sha") if isinstance(provenance, Mapping) else None
    tool = {
        "name": "TextForensics",
        "version": get_version(),
        "git_sha": git_sha if isinstance(git_sha, str) and git_sha else None,
    }

    if bundle.get("schema") == LEGACY_BUNDLE_SCHEMA:
        if version != "v1":
            raise ValueError("A legacy forensic-bundle/v1 can only seal as case-file/v1.")
        case = {
            "schema": LEGACY_CASE_SCHEMA,
            "tool": {"name": "TextForensics", "version": get_version()},
            "forensic_bundle": bundle,
            "raw_text_included": bool(include_raw_text),
            "case_sha256": None,
        }
        # Whole-case portability check (W1: C03) — the bundle alone was
        # checked on entry; the completed case is checked here.
        assert_case_portable(case, allow_raw_text=include_raw_text)
        case["case_sha256"] = _hash_without_seal(case)
        return case
    if version == "v1":
        raise ValueError("case-file/v1 requires a legacy forensic-bundle/v1.")

    if version == "v2":
        case = {
            "schema": CASE_SCHEMA,
            "tool": tool,
            "created_at_utc": timestamp,
            "raw_text_included": bool(include_raw_text),
            "forensic_bundle": bundle,
            "manifest": _manifest_for(bundle, tool),
            "case_sha256": None,
        }
        assert_case_portable(case, allow_raw_text=include_raw_text)
        case["case_sha256"] = _hash_without_seal(case)
        return case

    # --- v3/v4 ---
    _apply_determinism_overrides(bundle, determinism, determinism_reasons)
    if not isinstance(input_meta, Mapping) and input_meta is not None:
        raise ValueError("input_meta must be a mapping.")
    meta = dict(input_meta or {})
    process_section = build_checklist(
        (process or {}).get("items") if isinstance(process, Mapping) else None,
        policy_version=(process or {}).get("policy_version")
        if isinstance(process, Mapping)
        else None,
        procedure_version=(process or {}).get("procedure_version")
        if isinstance(process, Mapping)
        else None,
        reviewer=(process or {}).get("reviewer") if isinstance(process, Mapping) else None,
        appeal=(process or {}).get("appeal") if isinstance(process, Mapping) else None,
        retention=(process or {}).get("retention") if isinstance(process, Mapping) else None,
        contrary_evidence=(process or {}).get("contrary_evidence")
        if isinstance(process, Mapping)
        else None,
        evidence_dispositions=(process or {}).get("evidence_dispositions")
        if isinstance(process, Mapping)
        else None,
        alternative_explanations=(process or {}).get("alternative_explanations")
        if isinstance(process, Mapping)
        else None,
        subject_response=(process or {}).get("subject_response")
        if isinstance(process, Mapping)
        else None,
    )
    input_section, input_gaps = build_case_input(
        bundle,
        source=meta.get("source"),
        acquired_by=meta.get("acquired_by"),
        acquisition_method=meta.get("acquisition_method"),
        authorisation_ref=meta.get("authorisation_ref"),
        acquired_at_utc=meta.get("acquired_at_utc"),
        normalisation=meta.get("normalisation"),
    )
    observations = build_detector_observations(
        bundle, dispositions=process_section["evidence_dispositions"]
    )
    reference_time = timestamp
    trust_map = bundle.get("trust_map")
    if isinstance(trust_map, Mapping) and trust_map.get("schema") == TRUST_SCHEMA_V3:
        summary = trust_map.get("evidence_registry")
        if isinstance(summary, Mapping) and "derivation" in summary:
            assessed_at = summary.get("assessed_at_utc", trust_map.get("generated_at_utc"))
            if isinstance(assessed_at, str):
                reference_time = assessed_at
    validation_refs, refs_gaps = build_validation_refs(
        bundle, validation_registry, now=reference_time
    )
    if limitations is not None:
        if not isinstance(limitations, Mapping):
            raise ValueError("limitations must be a mapping.")
        limitations_section = {
            "plain_language": dict(limitations.get("plain_language") or {}),
            "counterfactuals": list(limitations.get("counterfactuals") or []),
            "bundle_limitations": list(limitations.get("bundle_limitations") or []),
        }
    else:
        limitations_section = build_limitations(bundle, validation_refs)
    custody_chain: list[dict[str, Any]] = []
    genesis = chain_custody_entry(custody_chain, actor="sealer", action="sealed", at_utc=timestamp)
    custody_chain.append(genesis)
    for entry in custody or []:
        if not isinstance(entry, Mapping):
            raise ValueError("Custody entries must be mappings.")
        if "prev_hash" in entry or "entry_hash" in entry:
            raise ValueError(
                "Supplied custody entries must not carry hashes; the sealer chains them."
            )
        custody_chain.append(
            chain_custody_entry(
                custody_chain,
                actor=str(entry.get("actor")),
                action=str(entry.get("action")),
                at_utc=str(entry.get("at_utc") or timestamp),
                note=entry.get("note"),
            )
        )
    gaps = input_gaps + refs_gaps
    if signing_seed is None and signer is not None:
        raise ValueError("A signer without a signing_seed cannot sign the case file.")
    if signing_seed is not None and signer is None:
        raise ValueError("A signing_seed without signer identity/role cannot sign.")
    publication = None
    if digest_publication is not None:
        if not isinstance(digest_publication, Mapping):
            raise ValueError("digest_publication must be a mapping.")
        publication = {
            "channel": digest_publication.get("channel"),
            "reference": digest_publication.get("reference"),
            "published_at_utc": digest_publication.get("published_at_utc"),
        }
        if not all(
            isinstance(publication[key], str) and publication[key]
            for key in ("channel", "reference", "published_at_utc")
        ):
            raise ValueError("digest_publication needs channel, reference and published_at_utc.")
    case = {
        "schema": CASE_SCHEMA_V4 if version == "v4" else CASE_SCHEMA_V3,
        "tool": tool,
        "created_at_utc": timestamp,
        "raw_text_included": bool(include_raw_text),
        "forensic_bundle": bundle,
        "manifest": _manifest_for(bundle, tool),
        "input": input_section,
        "detector_observations": observations,
        "validation_refs": validation_refs,
        "limitations": limitations_section,
        "process": process_section,
        "custody": custody_chain,
        "seal": {
            "algorithm": "sha256",
            "custody_head": custody_chain[-1]["entry_hash"],
            "signature": None,
            "timestamp": None,
            "digest_publication": publication,
        },
        "gaps": gaps,
        "case_sha256": None,
    }
    # Whole-case portability check (W1: C03) on the COMPLETED case —
    # before signing and before hashing — so no section outside the
    # forensic bundle (process/reviewer, appeal, custody, validation
    # references, limitations, nested lists) can smuggle literal source
    # text while the case declares raw text absent.
    assert_case_portable(case, allow_raw_text=include_raw_text)
    if signing_seed is not None:
        from .sealing import build_signature_record, public_key_from_seed, sign_case_body

        if not isinstance(signing_seed, (bytes, bytearray)) or len(signing_seed) != 32:
            raise ValueError("signing_seed must be 32 bytes.")
        if not isinstance(signer, Mapping) or not signer.get("identity") or not signer.get("role"):
            raise ValueError("signer needs identity and role.")
        # The signer record is placed BEFORE signing (W3: C02, v2
        # contract): it is inside the signed body, so signing first
        # and attaching the record afterwards would leave it
        # unauthenticated.
        public_key = public_key_from_seed(bytes(signing_seed))
        case["seal"]["signature"] = build_signature_record(
            public_key, signer["identity"], signer["role"]
        )
        envelope = sign_case_body(case, bytes(signing_seed))
        case["seal"]["signature"]["dsse"] = envelope
    case["case_sha256"] = _hash_without_seal(case)
    return case


def _verify_manifest(case: Mapping[str, Any], bundle: Mapping[str, Any]) -> list[str]:
    """Compare the recorded manifest with the forensic bundle metadata.

    Args:
        case: Decoded case containing the manifest and tool metadata.
        bundle: Forensic bundle stored in the case.

    Returns:
        A missing-manifest or field mismatch diagnostic for any failed check.
    """
    errors: list[str] = []
    manifest = case.get("manifest")
    if not isinstance(manifest, Mapping):
        return ["missing_manifest"]
    tool = case.get("tool")
    expected = _manifest_for(bundle, tool if isinstance(tool, Mapping) else {})
    for key in (
        "content_sha256",
        "registry_id",
        "registry_sha256",
        "calibration_ids",
        "schema_versions",
    ):
        if manifest.get(key) != expected.get(key):
            errors.append(f"manifest_mismatch:{key}")
    return errors


def verify_case_file(
    payload: Mapping[str, Any], *, public_key: bytes | None = None
) -> dict[str, Any]:
    """Verify a decoded version 1, 2, 3 or 4 case record.

    Args:
        payload: Decoded case object to check.
        public_key: Optional public key for a supplied case signature.
            Verification reports a warning when a signature has no key.

    Returns:
        A result with validity, errors, warnings, the declared schema and
        the stored case digest. A non-object input produces an invalid
        result. Verification concerns the case record's integrity.
    """
    errors: list[str] = []
    warnings: list[str] = []
    if not isinstance(payload, Mapping):
        return {
            "valid": False,
            "errors": ["case_must_be_a_mapping"],
            "warnings": warnings,
            "schema": None,
            "case_sha256": None,
            "note": (
                "Integrity verification checks this artifact's structure, seal and "
                "manifest; it does not prove an authorship conclusion."
            ),
        }
    # Whole-case portability (W1: C03): forbidden raw-text keys anywhere
    # in the case — not only in the forensic bundle — contradict a
    # raw_text_included=false declaration.
    if find_forbidden_raw_text_keys(payload):
        errors.append("raw_text_present_in_case")
    schema = payload.get("schema")
    if not isinstance(schema, str):
        schema = None
    if schema not in CASE_SCHEMAS:
        errors.append("unsupported_schema")
    if payload.get("raw_text_included") is not False:
        errors.append("raw_text_policy_violation")

    supplied_hash = payload.get("case_sha256")
    if (
        not isinstance(supplied_hash, str)
        or len(supplied_hash) != 64
        or any(character not in "0123456789abcdef" for character in supplied_hash)
    ):
        errors.append("missing_or_invalid_case_sha256")
    elif supplied_hash != _hash_without_seal(payload):
        errors.append("case_hash_mismatch")

    bundle = payload.get("forensic_bundle")
    if not isinstance(bundle, Mapping):
        errors.append("missing_forensic_bundle")
    else:
        try:
            _validate_portable_bundle(bundle)
        except ValueError:
            errors.append("invalid_or_nonportable_forensic_bundle")
        if schema in {CASE_SCHEMA, CASE_SCHEMA_V3, CASE_SCHEMA_V4}:
            errors.extend(_verify_manifest(payload, bundle))
        if schema in {CASE_SCHEMA_V3, CASE_SCHEMA_V4}:
            errors.extend(
                _verify_case_sections(
                    payload, bundle, version="v4" if schema == CASE_SCHEMA_V4 else "v3"
                )
            )
            seal = payload.get("seal")
            signature = seal.get("signature") if isinstance(seal, Mapping) else None
            if signature is None:
                warnings.append(
                    "signature_absent_t1_hash_seal_only: integrity since sealing "
                    "only — origin not authenticated."
                )
            elif public_key is None:
                warnings.append(
                    "signature_present_public_key_not_supplied: the T2 signature "
                    "was not cryptographically verified."
                )
            else:
                from .sealing import verify_case_signature

                result = verify_case_signature(payload, public_key)
                if not result["valid"]:
                    errors.extend(f"signature_invalid:{detail}" for detail in result["errors"])
                warnings.extend(result.get("warnings", []))
            previous = seal.get("previous_signatures") if isinstance(seal, Mapping) else None
            if isinstance(previous, list) and previous:
                warnings.append(
                    "prior_signature_superseded: a prior signature was superseded "
                    "by a custody append (re-sign or explicit downgrade); it is "
                    "preserved as historical evidence, not the current seal."
                )
        tool = payload.get("tool")
        if not isinstance(tool, Mapping) or tool.get("name") != "TextForensics":
            errors.append("invalid_tool_identity")

    return {
        "valid": not errors,
        "errors": errors,
        "warnings": warnings,
        "schema": schema,
        "case_sha256": supplied_hash,
        "note": (
            "Integrity verification checks this artifact's structure, seal and "
            "manifest; it does not prove an authorship conclusion."
        ),
    }


def append_custody_entry(
    case: Mapping[str, Any],
    *,
    actor: str,
    action: str,
    at_utc: str | None = None,
    note: str | None = None,
    signing_seed: bytes | None = None,
    signer: Mapping[str, Any] | None = None,
    invalidate_signature: bool = False,
) -> dict[str, Any]:
    """Append a custody event to a sealed v3/v4 case file and re-seal it.

    Returns a new case dict; the input is not mutated.  Appending
    changes ``case_sha256`` (the seal covers the whole case), so the
    custody hash chain — not the case hash — is the continuity record
    across versions: each version's seal covers that version, and the
    chain links the versions.  Only v3/v4 case files carry custody.

    Signed successors (W3: C22): a case carrying a T2 signature must
    either be re-signed (``signing_seed`` + ``signer``) or explicitly
    downgraded (``invalidate_signature=True``); otherwise appending
    is refused with ``ValueError`` — appending while keeping the old
    signature would leave an invalid signature attached as if it were
    the current seal.  In both successor modes the superseded
    signature is preserved verbatim in ``seal.previous_signatures``
    (with reason and timestamp) as historical evidence, and the
    predecessor case itself is never mutated: it remains the evidence
    for the old signature.  A downgraded successor has
    ``seal.signature`` ``None`` and verifies as a T1 hash-only seal,
    never as equivalent T2 evidence.
    """
    if case.get("schema") not in {CASE_SCHEMA_V3, CASE_SCHEMA_V4}:
        raise ValueError("Custody entries exist only on case-file/v3 and case-file/v4.")
    if signing_seed is not None and signer is None:
        raise ValueError("A signing_seed without signer identity/role cannot re-sign.")
    if signing_seed is None and signer is not None:
        raise ValueError("A signer without a signing_seed cannot re-sign.")
    if signing_seed is not None and invalidate_signature:
        raise ValueError("signing_seed and invalidate_signature contradict each other.")
    seal = case.get("seal")
    current_signature = seal.get("signature") if isinstance(seal, Mapping) else None
    if current_signature is not None and not isinstance(current_signature, Mapping):
        raise ValueError("Existing seal signature is malformed; refusing to append.")
    if current_signature is not None and signing_seed is None and not invalidate_signature:
        raise ValueError(
            "Appending custody to a signed case requires signing_seed + signer "
            "to re-sign the successor, or invalidate_signature=True to "
            "explicitly downgrade it to a hash-only (T1) seal."
        )
    if signing_seed is not None and (
        not isinstance(signing_seed, (bytes, bytearray)) or len(signing_seed) != 32
    ):
        raise ValueError("signing_seed must be 32 bytes.")
    if signing_seed is not None and (
        not isinstance(signer, Mapping) or not signer.get("identity") or not signer.get("role")
    ):
        raise ValueError("signer needs identity and role.")
    updated = deepcopy(dict(case))
    custody = list(updated.get("custody") or [])
    stamp = at_utc or datetime.now(UTC).isoformat()
    entry = chain_custody_entry(
        custody,
        actor=actor,
        action=action,
        at_utc=stamp,
        note=note,
    )
    custody.append(entry)
    updated["custody"] = custody
    updated["seal"] = dict(updated.get("seal") or {})
    updated["seal"]["custody_head"] = entry["entry_hash"]
    if current_signature is not None:
        previous = list(updated["seal"].get("previous_signatures") or [])
        superseded = dict(current_signature)
        superseded["superseded_reason"] = (
            "re-signed-after-custody-append"
            if signing_seed is not None
            else "invalidated-no-signing-key"
        )
        superseded["superseded_at_utc"] = stamp
        previous.append(superseded)
        updated["seal"]["previous_signatures"] = previous
        if signing_seed is not None:
            from .sealing import (
                build_signature_record,
                public_key_from_seed,
                sign_case_body,
            )

            public_key = public_key_from_seed(bytes(signing_seed))
            updated["seal"]["signature"] = build_signature_record(
                public_key, signer["identity"], signer["role"]
            )
            envelope = sign_case_body(updated, bytes(signing_seed))
            updated["seal"]["signature"]["dsse"] = envelope
        else:
            updated["seal"]["signature"] = None
    updated["case_sha256"] = _hash_without_seal(updated)
    return updated


def write_case_file(
    path: str | Path,
    forensic_bundle: Mapping[str, Any],
    deterministic: bool = False,
    fixed_timestamp: str | None = None,
    **kwargs: Any,
) -> dict[str, Any]:
    """Seal and write a case file as UTF-8 JSON.

    Args:
        path: Destination path. Missing parent directories are created.
        forensic_bundle: Report mapping to seal into the case.
        deterministic: Use deterministic sealing behavior.
        fixed_timestamp: Optional ISO-8601 timestamp with a UTC offset,
            used in deterministic mode.
        **kwargs: Options forwarded to ``seal_case_file``.

    Returns:
        The sealed case mapping written to disk.

    Raises:
        ValueError: The report or sealing options cannot produce a case.
        OSError: The case file cannot be staged or written.
    """
    case = seal_case_file(
        forensic_bundle,
        deterministic=deterministic,
        fixed_timestamp=fixed_timestamp,
        **kwargs,
    )
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    # Bytes, never text mode (audit W6/ENG-08): a text-mode write
    # persists CRLF on a Windows host with autocrlf on, so the same
    # case would hash differently per host wherever the file bytes are
    # digested (e.g. a sealed-bundle manifest or an archive digest).
    # The rendered JSON is LF by construction and is committed exactly
    # as encoded; atomic_write_bytes stages, fsyncs and renames it, so
    # a failed write leaves any previous file untouched.
    rendered = (json.dumps(case, ensure_ascii=False, indent=2, allow_nan=False) + "\n").encode(
        "utf-8"
    )
    atomic_write_bytes(target, rendered)
    return case


def verify_case_file_path(path: str | Path, *, public_key: bytes | None = None) -> dict[str, Any]:
    """Load and verify a case JSON file.

    Args:
        path: Path to the case file.
        public_key: Optional key passed to the case verifier.

    Returns:
        A dictionary containing verification checks and diagnostics. A JSON
        document with a non-object root produces an invalid result.

    Raises:
        OSError: The path cannot be opened or read.
        json.JSONDecodeError: The file contains malformed JSON.
    """
    payload = json.loads(Path(path).read_text(encoding="utf-8"))
    if not isinstance(payload, dict):
        return {
            "valid": False,
            "errors": ["case_file_must_be_json_object"],
            "warnings": [],
            "schema": None,
            "case_sha256": None,
            "note": "The case file must be a JSON object.",
        }
    return verify_case_file(payload, public_key=public_key)


# ---------------------------------------------------------------------------
# Replay
# ---------------------------------------------------------------------------


def _prediction_from_dict(payload: Mapping[str, Any]) -> DetectorPrediction:
    fields = {
        "schema",
        "detector_id",
        "detector_version",
        "detector_family",
        "execution",
        "score",
        "score_semantics",
        "verdict",
        "threshold",
        "calibrated_ai_probability",
        "calibration_id",
        "reliability",
        "supported_languages",
        "min_words",
        "evidence",
        "warnings",
        "runtime_ms",
        "native_score_direction",
        "score_range",
        "supported_length",
        "supported_domains",
        "supported_editing_regimes",
        "supported_generators",
        "calibration",
        "runtime",
        "evidence_schema",
        "protocol_version",
        "normalized_from",
    }
    return DetectorPrediction(**{key: value for key, value in payload.items() if key in fields})


def _compare_scores(expected: Any, actual: Any, *, atol: float) -> bool:
    if expected is None or actual is None:
        return expected is None and actual is None
    if isinstance(expected, bool) or isinstance(actual, bool):
        return expected == actual
    if not isinstance(expected, (int, float)) or not isinstance(actual, (int, float)):
        return False
    return abs(float(expected) - float(actual)) <= atol


def _replay_detectors(
    sealed_results: Iterable[Mapping[str, Any]],
    detectors: Iterable[Detector],
    text: str,
    *,
    atol: float,
    determinism_by_detector: Mapping[str, Mapping[str, Any]] | None = None,
    compare_native: bool = False,
) -> tuple[list[str], list[str], dict[str, Any]]:
    """Re-run detectors and compare against the sealed results.

    Returns ``(errors, warnings, checks)``.  When a detector's
    score, verdict, version or calibration differs from the sealed
    value AND the sealed observation declares that detector
    ``non_deterministic``, the detector's check status is
    ``"not_reproducible"``, no mismatch error is recorded, and a
    warning ``"not_reproducible:<detector_id>[:<reason>]"`` carries
    the sealed reason.  A ``"deterministic"`` or ``"unknown"``
    declaration fails closed: the mismatch is an error exactly as
    before.  A detector that fails to execute at replay is an error
    regardless of its declaration (a crash is not a mismatch), as is
    a sealed detector that was not replayed at all.
    """
    errors: list[str] = []
    warnings: list[str] = []
    checks: dict[str, Any] = {}
    expected = {
        str(item.get("detector_id")): item for item in sealed_results if isinstance(item, Mapping)
    }
    observed: dict[str, Any] = {}
    for detector in detectors:
        detector_id = str(getattr(detector, "detector_id", "unknown"))
        baseline = expected.get(detector_id)
        if baseline is None:
            errors.append(f"unexpected_detector:{detector_id}")
            observed[detector_id] = {"status": "not_in_case"}
            continue
        prediction, failure = execute_detector(detector, text)
        if prediction is None:
            errors.append(f"detector_failed:{detector_id}")
            observed[detector_id] = {
                "status": "failed",
                "failure": failure.to_dict() if failure else None,
            }
            continue
        row: dict[str, Any] = {
            "status": "observed",
            "detector_version": prediction.detector_version,
            "verdict": prediction.verdict,
            "score": prediction.score,
            "calibration_id": prediction.calibration_id,
        }
        mismatches: list[str] = []
        if prediction.detector_version != baseline.get("detector_version"):
            mismatches.append(f"detector_version_mismatch:{detector_id}")
            row["version_match"] = False
        if prediction.verdict != baseline.get("verdict"):
            mismatches.append(f"verdict_mismatch:{detector_id}")
            row["verdict_match"] = False
        if not _compare_scores(baseline.get("score"), prediction.score, atol=atol):
            mismatches.append(f"score_mismatch:{detector_id}")
            row["score_match"] = False
        if prediction.calibration_id != baseline.get("calibration_id"):
            mismatches.append(f"calibration_id_mismatch:{detector_id}")
            row["calibration_match"] = False
        if compare_native:
            for field in (
                "detector_family",
                "score_semantics",
                "native_score_direction",
                "score_range",
                "threshold",
                "calibrated_ai_probability",
            ):
                if field in baseline and baseline[field] != getattr(prediction, field):
                    errors.append(f"{field}_mismatch:{detector_id}")
                    row[f"{field}_match"] = False
            recorded_runtime = baseline.get("runtime") or {}
            runtime = prediction.runtime or {}
            for field in ("mode", "provider", "provider_version", "model_id"):
                if field in recorded_runtime and recorded_runtime[field] != runtime.get(field):
                    errors.append(f"runtime_{field}_mismatch:{detector_id}")
                    row[f"runtime_{field}_match"] = False
        if mismatches:
            declaration = (determinism_by_detector or {}).get(detector_id) or {}
            determinism = declaration.get("determinism") or "unknown"
            if determinism == "non_deterministic":
                row["status"] = "not_reproducible"
                row["determinism"] = "non_deterministic"
                reason = declaration.get("determinism_reason")
                if isinstance(reason, str) and reason:
                    row["determinism_reason"] = reason
                    warnings.append(f"not_reproducible:{detector_id}:{reason}")
                else:
                    warnings.append(f"not_reproducible:{detector_id}")
            else:
                errors.extend(mismatches)
        observed[detector_id] = row
    for detector_id in sorted(set(expected) - set(observed)):
        errors.append(f"detector_not_replayed:{detector_id}")
    checks["detectors"] = observed
    return errors, warnings, checks


def _legacy_v3_target(
    sealed_trust: Mapping[str, Any], validation_registry: Any
) -> tuple[str | None, str | None, bool]:
    """Infer the historic detector binding from the records cited by its dimensions."""
    record_ids: set[str] = set()
    for item in sealed_trust.get("dimensions", []):
        if isinstance(item, Mapping):
            for ref in item.get("evidence_refs", []) or []:
                if isinstance(ref, str):
                    record_ids.add(ref)
    targets: set[tuple[str, str]] = set()
    for record_id in record_ids:
        record = validation_registry.record(record_id)
        if record is not None:
            targets.add((record.detector_id, record.detector_version))
    if len(targets) == 1:
        detector_id, version = targets.pop()
        return detector_id, version, True
    return None, None, bool(record_ids)


def _replay_trust_map_v3(
    sealed_bundle: Mapping[str, Any],
    sealed_trust: Mapping[str, Any],
    validation_registry: Any,
    conditions: Any,
    predictions: list[DetectorPrediction],
    robustness_rows: list[Any],
    failure_count: int,
    longitudinal: Mapping[str, Any] | None = None,
) -> tuple[list[str], list[str], dict[str, Any]]:
    """Re-derive a Trust Map v3 from a U1 validation registry.

    Use the original detector, ceiling and any bound probe summary. Older
    maps identify their detector through the records cited in their dimensions.
    """
    from .validation import (
        VALIDATION_DERIVATION_V1,
        ValidationDerivation,
        ValidationError,
        _parse_iso8601,
        derive_trust_map,
    )

    errors: list[str] = []
    warnings: list[str] = []
    checks: dict[str, Any] = {}

    def not_rederived(reason: str, *, warning: str | None = None, detail: str | None = None):
        result = {"trust_map": {"status": "not_rederived", "reason": detail or reason}}
        return ([], [warning], result) if warning else ([reason], [], result)

    summary = sealed_trust.get("evidence_registry")
    summary = summary if isinstance(summary, Mapping) else {}
    if not _v3_registry_matches(sealed_trust, validation_registry):
        return not_rederived("registry_id_mismatch")

    options: dict[str, Any] = {"derivation_schema": VALIDATION_DERIVATION_V1}
    if "derivation" in summary:
        if not summary.get("registry_id"):
            return not_rederived("validation_registry_id_missing")
        try:
            context = ValidationDerivation.from_dict(summary["derivation"])
        except ValueError as exc:
            return not_rederived("invalid_validation_derivation", detail=str(exc))
        detector_id, detector_version = context.detector_id, context.detector_version
        options["fpr_ceiling"] = context.fpr_ceiling
        options["derivation_schema"] = context.schema
        if context.longitudinal_sha256 is not None:
            if longitudinal is None:
                return not_rederived(
                    "validation_longitudinal_not_supplied",
                    warning="validation_longitudinal_not_supplied:trust_map_not_rederived",
                )
            options["longitudinal"] = longitudinal
    else:
        detector_id, detector_version, had_refs = _legacy_v3_target(
            sealed_trust, validation_registry
        )
        if detector_id is None or detector_version is None:
            warnings.append(
                "trust_map_v3_derivation_detector_ambiguous"
                if had_refs
                else "validation_registry_not_supplied:trust_map_not_rederived"
            )
            checks["trust_map"] = {
                "status": "not_rederived",
                "reason": "derivation_detector_ambiguous",
            }
            return errors, warnings, checks
    has_assessment_time = "assessed_at_utc" in summary
    try:
        if has_assessment_time:
            as_of = _parse_iso8601(summary["assessed_at_utc"], "assessed_at_utc")
        else:
            as_of = _parse_iso8601(sealed_trust.get("generated_at_utc"), "generated_at_utc")
    except ValidationError:
        if has_assessment_time:
            return not_rederived(
                "invalid_validation_assessment_time", detail="invalid_assessment_time"
            )
        return not_rederived(
            "validation_assessment_time_unavailable",
            warning="validation_assessment_time_unavailable:trust_map_not_rederived",
        )
    try:
        rederived = derive_trust_map(
            conditions,
            validation_registry,
            detector_id=detector_id,
            detector_version=detector_version,
            now=as_of,
            predictions=predictions,
            robustness=robustness_rows,
            failure_count=failure_count,
            **options,
        ).to_dict()
    except (TypeError, ValueError, KeyError) as exc:
        return not_rederived("invalid_validation_derivation", detail=str(exc))
    if (
        "derivation" in summary
        and rederived["evidence_registry"]["derivation"] != summary["derivation"]
    ):
        return not_rederived("validation_derivation_mismatch")
    sealed_states = {
        item.get("dimension"): item.get("state")
        for item in sealed_trust.get("dimensions", [])
        if isinstance(item, Mapping)
    }
    rederived_states = {item["dimension"]: item["state"] for item in rederived["dimensions"]}
    if sealed_states != rederived_states:
        errors.append("trust_map_state_mismatch")
        checks["trust_map"] = {
            "status": "mismatch",
            "sealed": sealed_states,
            "rederived": rederived_states,
        }
    elif sealed_trust.get("overall") != rederived["overall"]:
        errors.append("trust_map_overall_mismatch")
        checks["trust_map"] = {
            "status": "mismatch",
            "sealed_overall": sealed_trust.get("overall"),
            "rederived_overall": rederived["overall"],
        }
    else:
        checks["trust_map"] = {"status": "rederived", "overall": rederived["overall"]}
    return errors, warnings, checks


def _replay_trust_map(
    sealed_bundle: Mapping[str, Any],
    registry: EvidenceRegistry | None,
    *,
    validation_registry: Any | None = None,
    longitudinal: Mapping[str, Any] | None = None,
    evidence_root: str | Path | None = None,
    disjointness: EvidenceProofs | None = None,
) -> tuple[list[str], list[str], dict[str, Any]]:
    """Replay a sealed Trust Map, enforcing dimension-set completeness (C10).

    The inner replay re-derives states from a registry when one is
    supplied; when no registry is supplied (or the derivation detector
    is ambiguous) it reports ``not_rederived`` — which, on its own,
    lets a one-dimension ``strong`` map pass.  So when the inner replay
    produces no errors, the sealed map's dimension set is checked
    here: a v2/v3 map must carry exactly the declared dimension set
    (unique valid names, every state in the version's vocabulary).
    A map the re-derivation already condemns (state/overall mismatch)
    keeps exactly that verdict — the completeness check is not layered
    on top of it.  Metadata/coverage consistency is enforced by the
    N-version and standalone verifiers, not here: replay fixtures
    legitimately carry maps without reason/coverage metadata, and
    replay's job is state re-derivation, not metadata acceptance.
    """
    errors, warnings, checks = _replay_trust_map_inner(
        sealed_bundle,
        registry,
        validation_registry=validation_registry,
        longitudinal=longitudinal,
        evidence_root=evidence_root,
        disjointness=disjointness,
    )
    if not errors and isinstance(sealed_bundle, Mapping):
        sealed_trust = sealed_bundle.get("trust_map")
        if isinstance(sealed_trust, Mapping):
            dimension_errors = validate_trust_map_dimensions(sealed_trust)
            if dimension_errors:
                errors.extend(dimension_errors)
                trust_checks = checks.get("trust_map")
                if isinstance(trust_checks, dict):
                    checks["trust_map"] = {
                        **trust_checks,
                        "status": "incomplete",
                        "errors": dimension_errors,
                    }
                else:
                    checks["trust_map"] = {
                        "status": "incomplete",
                        "errors": dimension_errors,
                    }
    return errors, warnings, checks


def _replay_evidence_inputs(
    assessment: EvidenceAssessment,
    registry: EvidenceRegistry,
    evidence_root: str | Path | None,
    disjointness: EvidenceProofs | None,
) -> tuple[dict[str, Any], list[str]]:
    """Reconstruct the original policy and recheck its locally supplied inputs."""
    inputs: dict[str, Any] = {
        "now": assessment.assessed_at_utc,
        "max_age_days": assessment.max_age_days,
        "fpr_ceiling": assessment.fpr_ceiling,
        "native_verdict_fpr": assessment.native_verdict_fpr,
    }
    missing: list[str] = []
    if assessment.split_proof_sha256 is not None:
        if disjointness is None:
            missing.append("split_proof")
        elif (
            split_proof_digest(disjointness) != assessment.split_proof_sha256
            and split_proof_digest(disjointness, legacy_form=True) != assessment.split_proof_sha256
        ):
            raise ValueError("split_proof_digest_mismatch")
        else:
            inputs["disjointness"] = disjointness
    if assessment.requires_artifact_verification:
        if evidence_root is None:
            missing.append("evidence_root")
        else:
            verification = registry.verify_artifacts(evidence_root)
            if not verification.verified:
                raise ValueError("evidence_artifact_verification_failed")
            inputs["registry_verified"] = True
            inputs["artifact_verification"] = verification
    return inputs, missing


def _replay_trust_map_inner(
    sealed_bundle: Mapping[str, Any],
    registry: EvidenceRegistry | None,
    *,
    validation_registry: Any | None = None,
    longitudinal: Mapping[str, Any] | None = None,
    evidence_root: str | Path | None = None,
    disjointness: EvidenceProofs | None = None,
) -> tuple[list[str], list[str], dict[str, Any]]:
    errors: list[str] = []
    warnings: list[str] = []
    checks: dict[str, Any] = {}
    conditions_payload = sealed_bundle.get("input_conditions")
    sealed_trust = sealed_bundle.get("trust_map")
    if not isinstance(conditions_payload, Mapping):
        errors.append("missing_input_conditions")
        return errors, warnings, checks
    if not isinstance(sealed_trust, Mapping):
        errors.append("missing_trust_map")
        return errors, warnings, checks
    # A present-but-malformed robustness section is itself a replay
    # error (W1 fallout item 3): silently dropping it as zero rows
    # would let a destroyed robustness section pass replay whenever
    # the stored Trust Map state already reads unknown.  An absent
    # section keeps its prior meaning (no robustness evidence).
    robustness_present = sealed_bundle.get("robustness", None)
    if robustness_present is not None:
        if not isinstance(robustness_present, Mapping):
            errors.append("trust_map_state_mismatch")
            checks["trust_map"] = {
                "status": "mismatch",
                "reason": "robustness_not_a_mapping",
            }
            return errors, warnings, checks
        detectors_section = robustness_present.get("detectors", None)
        if detectors_section is not None and not isinstance(detectors_section, list):
            errors.append("trust_map_state_mismatch")
            checks["trust_map"] = {
                "status": "mismatch",
                "reason": "robustness_detectors_not_a_list",
            }
            return errors, warnings, checks

    if sealed_trust.get("schema") == TRUST_SCHEMA_V3:
        # A v3 map is derived from U1 validation records, never from the
        # v1 EvidenceRegistry: it needs a ValidationRegistry to re-derive.
        if validation_registry is None:
            warnings.append("validation_registry_not_supplied:trust_map_not_rederived")
            checks["trust_map"] = {
                "status": "not_rederived",
                "reason": "validation_registry_not_supplied",
            }
            return errors, warnings, checks
        try:
            conditions = conditions_from_dict(conditions_payload)
        except (KeyError, TypeError, ValueError) as exc:
            errors.append("invalid_input_conditions")
            checks["trust_map"] = {"status": "not_rederived", "reason": str(exc)}
            return errors, warnings, checks
        results = sealed_bundle.get("detector_results", [])
        try:
            predictions = [
                _prediction_from_dict(item) for item in results if isinstance(item, Mapping)
            ]
        except (TypeError, ValueError) as exc:
            errors.append("invalid_detector_results_for_replay")
            checks["trust_map"] = {"status": "not_rederived", "reason": str(exc)}
            return errors, warnings, checks
        robustness = sealed_bundle.get("robustness", {})
        robustness_rows = robustness.get("detectors", []) if isinstance(robustness, Mapping) else []
        failures = sealed_bundle.get("detector_failures", [])
        return _replay_trust_map_v3(
            sealed_bundle,
            sealed_trust,
            validation_registry,
            conditions,
            predictions,
            robustness_rows,
            len(failures) if isinstance(failures, list) else 0,
            longitudinal=longitudinal,
        )

    sealed_registry = sealed_bundle.get("evidence_registry")
    sealed_registry_id = (
        sealed_registry.get("registry_id") if isinstance(sealed_registry, Mapping) else None
    )
    if sealed_registry_id and registry is None:
        warnings.append("registry_not_supplied:trust_map_not_rederived")
        checks["trust_map"] = {"status": "not_rederived", "reason": "registry_not_supplied"}
        return errors, warnings, checks
    if registry is not None and sealed_registry_id and registry.registry_id != sealed_registry_id:
        errors.append("registry_id_mismatch")
        checks["trust_map"] = {"status": "not_rederived", "reason": "registry_id_mismatch"}
        return errors, warnings, checks

    assessment_inputs: dict[str, Any] = {}
    if isinstance(sealed_registry, Mapping) and "assessment" in sealed_registry:
        try:
            if registry is None or not sealed_registry_id:
                raise ValueError("assessment_requires_registry_id")
            assessment = EvidenceAssessment.from_dict(sealed_registry["assessment"])
            assessment_inputs, missing = _replay_evidence_inputs(
                assessment, registry, evidence_root, disjointness
            )
        except (KeyError, TypeError, ValueError, OSError) as exc:
            errors.append("invalid_evidence_assessment")
            checks["trust_map"] = {"status": "not_rederived", "reason": str(exc)}
            return errors, warnings, checks
        if missing:
            warnings.append("evidence_inputs_not_supplied:trust_map_not_rederived")
            checks["trust_map"] = {
                "status": "not_rederived",
                "reason": "evidence_inputs_not_supplied",
                "missing": missing,
            }
            return errors, warnings, checks

    try:
        conditions = conditions_from_dict(conditions_payload)
    except (KeyError, TypeError, ValueError) as exc:
        errors.append("invalid_input_conditions")
        checks["trust_map"] = {"status": "not_rederived", "reason": str(exc)}
        return errors, warnings, checks

    results = sealed_bundle.get("detector_results", [])
    try:
        predictions = [_prediction_from_dict(item) for item in results if isinstance(item, Mapping)]
    except (TypeError, ValueError) as exc:
        errors.append("invalid_detector_results_for_replay")
        checks["trust_map"] = {"status": "not_rederived", "reason": str(exc)}
        return errors, warnings, checks

    robustness = sealed_bundle.get("robustness", {})
    robustness_rows = robustness.get("detectors", []) if isinstance(robustness, Mapping) else []
    failures = sealed_bundle.get("detector_failures", [])
    rederived = assess_trust_map(
        conditions,
        predictions,
        registry=registry,
        robustness=robustness_rows,
        failure_count=len(failures) if isinstance(failures, list) else 0,
        **assessment_inputs,
    ).to_dict()
    sealed_states = {
        item.get("dimension"): item.get("state")
        for item in sealed_trust.get("dimensions", [])
        if isinstance(item, Mapping)
    }
    rederived_states = {item["dimension"]: item["state"] for item in rederived["dimensions"]}
    if sealed_states != rederived_states:
        errors.append("trust_map_state_mismatch")
        checks["trust_map"] = {
            "status": "mismatch",
            "sealed": sealed_states,
            "rederived": rederived_states,
        }
    elif sealed_trust.get("overall") != rederived["overall"]:
        errors.append("trust_map_overall_mismatch")
        checks["trust_map"] = {
            "status": "mismatch",
            "sealed_overall": sealed_trust.get("overall"),
            "rederived_overall": rederived["overall"],
        }
    else:
        checks["trust_map"] = {"status": "rederived", "overall": rederived["overall"]}
    return errors, warnings, checks


def _replay_local_observations(
    results: list[Mapping[str, Any]],
    text: str,
    *,
    atol: float,
    determinism_by_detector: Mapping[str, Mapping[str, Any]],
) -> tuple[list[str], list[str], dict[str, Any]]:
    """Resolve the installed CPU adapter against recorded successful observations."""
    if not isinstance(results, list) or any(
        not isinstance(row, Mapping)
        or not isinstance(row.get("detector_id"), str)
        or not row["detector_id"]
        or (row.get("runtime") is not None and not isinstance(row["runtime"], Mapping))
        for row in results
    ):
        return ["invalid_detector_results_for_replay"], [], {"status": "not_performed"}
    detector = BuiltinHeuristicDetector()
    id_counts = Counter(row.get("detector_id") for row in results)
    selected = []
    unavailable = {}
    for row in results:
        detector_id = row.get("detector_id")
        if id_counts[detector_id] != 1:
            reason = "ambiguous_observation"
        elif detector_id != detector.detector_id or row.get("execution") != "local":
            reason = "adapter_unavailable"
        elif row.get("detector_version") != detector.detector_version:
            reason = "version_unavailable"
        elif any(
            row.get(field) is not None
            for field in (
                "calibration_id",
                "calibration",
                "config_hash",
                "checkpoint_version",
                "model_version",
                "provider_version",
            )
        ):
            reason = "configuration_unavailable"
        else:
            selected.append(row)
            continue
        unavailable[detector_id] = {"status": "unavailable", "reason": reason}
    errors, warnings, checks = _replay_detectors(
        selected,
        [detector] if selected else [],
        text,
        atol=atol,
        determinism_by_detector=determinism_by_detector,
        compare_native=True,
    )
    checks["detectors"].update(unavailable)
    warnings.extend(
        f"detector_replay_unavailable:{key}:{row['reason']}" for key, row in unavailable.items()
    )
    if not results:
        warnings.append("no_recorded_detector_observations")
    return errors, warnings, checks


def _replay_scope(checks: Mapping[str, Any], bundle: Mapping[str, Any] | None) -> dict[str, Any]:
    """Summarize performed checks without interpreting a passed hash as a detector comparison."""
    observations = bundle.get("detector_results") if bundle is not None else None
    failures = bundle.get("detector_failures", []) if bundle is not None else None
    rows = checks.get("detectors", {}).get("detectors", {})
    trust_map = checks.get("trust_map", {}).get("trust_map", {})
    return {
        "artifact": checks.get("seal", {}).get("status", "unreadable"),
        "input_hash": checks.get("text", {}).get("status", "not_checked"),
        "recorded_observations": len(observations) if isinstance(observations, list) else None,
        "compared_observations": sum(
            row["status"] in {"observed", "not_reproducible"} for row in rows.values()
        ),
        "recorded_failures": len(failures) if isinstance(failures, list) else None,
        "trust_map_states": trust_map.get("status", "not_checked"),
    }


def replay_case_file(
    case: Mapping[str, Any],
    *,
    text: str | None = None,
    detectors: Iterable[Detector] | None = None,
    registry: EvidenceRegistry | None = None,
    validation_registry: Any | None = None,
    longitudinal: Mapping[str, Any] | None = None,
    evidence_root: str | Path | None = None,
    disjointness: EvidenceProofs | None = None,
    atol: float = 1e-9,
    replay_local: bool = False,
) -> dict[str, Any]:
    """Compare a recorded analysis with the holder's text and evidence.

    Trust Map replay uses the original evidence registry for v2 or the
    validation registry and any recorded probe data for v3. Local replay
    can report an inconclusive outcome if the requested comparisons or
    applicable evidence are unavailable. Inspect ``scope`` for the actual
    comparison count, including legacy calls with no detector option.

    Args:
        case: Parsed case file to replay.
        text: Original analysis input, when available for comparison.
        detectors: Caller-supplied adapters matching recorded observations.
        registry: Original evidence registry for a v2 Trust Map.
        validation_registry: Original validation registry for a v3 Trust Map.
        longitudinal: Recorded longitudinal evidence for the v3 assessment.
        evidence_root: Directory used to resolve registered artifacts.
        disjointness: Original dataset split proofs used in the assessment.
        atol: Finite non-negative tolerance for re-scored numeric values.
        replay_local: Resolve compatible observations against the installed
            built-in detector instead of accepting explicit adapters.

    Returns:
        Checks performed, errors and warnings, ``replay_outcome``, and a
        scope summary counting recorded and compared observations.

    Raises:
        ValueError: The tolerance is invalid or both detector options are set.
    """
    if (
        isinstance(atol, bool)
        or not isinstance(atol, (int, float))
        or (isinstance(atol, float) and not math.isfinite(atol))
        or atol < 0
    ):
        raise ValueError("atol must be a finite non-negative number.")
    if replay_local and detectors is not None:
        raise ValueError("Choose replay_local or supply detectors explicitly.")

    verification = verify_case_file(case)
    errors = list(verification["errors"])
    warnings: list[str] = []
    checks: dict[str, Any] = {
        "seal": {
            "status": "valid" if verification["valid"] else "invalid",
            "errors": verification["errors"],
        }
    }

    bundle = case.get("forensic_bundle") if isinstance(case, Mapping) else None
    if not isinstance(bundle, Mapping):
        return {
            "valid": False,
            "errors": errors,
            "warnings": warnings,
            "checks": checks,
            "replay_outcome": "failed",
            "scope": _replay_scope(checks, None),
        }

    if text is not None:
        digest = text_sha256(text)
        if digest != bundle.get("content_sha256"):
            errors.append("text_hash_mismatch")
            checks["text"] = {"status": "mismatch"}
        else:
            checks["text"] = {"status": "matched", "sha256": digest}
    else:
        checks["text"] = {"status": "not_supplied"}

    input_metadata = bundle.get("input")
    profile = (
        input_metadata.get("analysis_profile") if isinstance(input_metadata, Mapping) else None
    )
    local_incomplete = False
    if detectors is not None or replay_local:
        if text is None:
            if replay_local:
                warnings.append("text_required_for_detector_replay")
                local_incomplete = True
            else:
                errors.append("text_required_for_detector_replay")
            checks["detectors"] = {"status": "not_performed", "reason": "text_not_supplied"}
        elif checks["text"]["status"] == "mismatch":
            checks["detectors"] = {"status": "not_performed", "reason": "text_hash_mismatch"}
        elif (
            isinstance(input_metadata, Mapping)
            and "analysis_profile" in input_metadata
            and profile != CANONICAL_LF
        ):
            checks["detectors"] = {
                "status": "not_performed",
                "reason": "unsupported_analysis_profile",
            }
        elif replay_local and not verification["valid"]:
            checks["detectors"] = {"status": "not_performed", "reason": "invalid_case"}
        else:
            # The sealed observation is the authoritative determinism
            # declaration; fall back to the bundle-recorded value for
            # cases whose observations carry none (v1/v2, or v3 sealed
            # before determinism existed).  Absent everywhere means
            # "unknown", which fails closed on a mismatch.
            determinism_by_detector: dict[str, dict[str, Any]] = {}
            for item in case.get("detector_observations", []) or []:
                if (
                    isinstance(item, Mapping)
                    and item.get("kind") == "observed"
                    and item.get("detector_id")
                ):
                    determinism_by_detector[str(item["detector_id"])] = {
                        "determinism": item.get("determinism") or "unknown",
                        "determinism_reason": item.get("determinism_reason"),
                    }
            for row in bundle.get("detector_results", []) or []:
                if not isinstance(row, Mapping) or not row.get("detector_id"):
                    continue
                detector_id = str(row["detector_id"])
                if detector_id not in determinism_by_detector and row.get("determinism"):
                    determinism_by_detector[detector_id] = {
                        "determinism": row.get("determinism"),
                        "determinism_reason": row.get("determinism_reason"),
                    }
            replay_text = prepare_analysis_text(text, profile)
            results = bundle.get("detector_results", [])
            if replay_local:
                detector_errors, detector_warnings, detector_checks = _replay_local_observations(
                    results,
                    replay_text,
                    atol=atol,
                    determinism_by_detector=determinism_by_detector,
                )
                local_incomplete = bool(detector_warnings)
            else:
                assert detectors is not None
                detector_errors, detector_warnings, detector_checks = _replay_detectors(
                    results,
                    detectors,
                    replay_text,
                    atol=atol,
                    determinism_by_detector=determinism_by_detector,
                )
            errors.extend(detector_errors)
            warnings.extend(detector_warnings)
            checks["detectors"] = detector_checks
    else:
        checks["detectors"] = {"status": "not_supplied"}

    trust_errors, trust_warnings, trust_checks = _replay_trust_map(
        bundle,
        registry,
        validation_registry=validation_registry,
        longitudinal=longitudinal,
        evidence_root=evidence_root,
        disjointness=disjointness,
    )
    errors.extend(trust_errors)
    warnings.extend(trust_warnings)
    checks["trust_map"] = trust_checks

    detector_rows = checks.get("detectors")
    not_reproducible = 0
    if isinstance(detector_rows, dict):
        rows = detector_rows.get("detectors")
        if isinstance(rows, dict):
            not_reproducible = sum(
                1
                for row in rows.values()
                if isinstance(row, dict) and row.get("status") == "not_reproducible"
            )
    trust_map = bundle.get("trust_map")
    validation_summary = (
        trust_map.get("evidence_registry") if isinstance(trust_map, Mapping) else None
    )
    if errors:
        replay_outcome = "failed"
    elif (
        not_reproducible
        or local_incomplete
        or (
            trust_warnings
            and (
                replay_local
                or validation_registry is not None
                or isinstance(validation_summary, Mapping)
                and "derivation" in validation_summary
                or isinstance(bundle.get("evidence_registry"), Mapping)
                and "assessment" in bundle["evidence_registry"]
            )
        )
    ):
        replay_outcome = "inconclusive"
    else:
        replay_outcome = "reproduced"

    return {
        "valid": not errors,
        "errors": errors,
        "warnings": warnings,
        "checks": checks,
        "replay_outcome": replay_outcome,
        "scope": _replay_scope(checks, bundle),
        "note": (
            "Replay establishes reproducibility of the recorded process; it "
            "does not prove authorship."
        ),
    }


def replay_case_file_path(
    path: str | Path,
    *,
    text: str | None = None,
    detectors: Iterable[Detector] | None = None,
    registry: EvidenceRegistry | None = None,
    validation_registry: Any | None = None,
    longitudinal: Mapping[str, Any] | None = None,
    evidence_root: str | Path | None = None,
    disjointness: EvidenceProofs | None = None,
    atol: float = 1e-9,
    replay_local: bool = False,
) -> dict[str, Any]:
    """Load a case from disk and replay the recorded analysis.

    Args:
        path: Path to the case JSON file.
        text: Optional original input when it is stored outside the case.
        detectors: Detector instances to use for replay, when the caller
            supplies them.
        registry: Original evidence registry used for the case.
        validation_registry: Original validation registry for a v3 Trust Map.
        longitudinal: Recorded longitudinal probe summary, when applicable.
        evidence_root: Directory for resolving referenced evidence files.
        disjointness: Any split proofs supplied with the original evidence.
        atol: Absolute tolerance for comparing numeric replay values.
        replay_local: Replay supported local observations using the local
            registry. Choose this or supply detector instances explicitly.

    Returns:
        A dictionary with the replay outcome, checks, diagnostics, and scope.

    Raises:
        OSError: The path cannot be opened or read.
        json.JSONDecodeError: The file contains malformed JSON.
        ValueError: Detector replay options conflict or are invalid.
    """
    payload = json.loads(Path(path).read_text(encoding="utf-8"))
    if not isinstance(payload, dict):
        return {
            "valid": False,
            "errors": ["case_file_must_be_json_object"],
            "warnings": [],
            "checks": {},
            "replay_outcome": "failed",
            "scope": _replay_scope({}, None),
        }
    return replay_case_file(
        payload,
        text=text,
        detectors=detectors,
        registry=registry,
        validation_registry=validation_registry,
        longitudinal=longitudinal,
        evidence_root=evidence_root,
        disjointness=disjointness,
        atol=atol,
        replay_local=replay_local,
    )
