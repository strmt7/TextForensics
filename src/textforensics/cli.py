from __future__ import annotations

import argparse
import hashlib
import json
import sys
from collections.abc import Callable
from contextlib import nullcontext
from dataclasses import replace
from importlib.resources import as_file, files
from pathlib import Path
from typing import TYPE_CHECKING, Any

from ._bounded_json import bounded_json_loads
from ._build_info import (
    _source_root,
    get_build_info,
    get_version,
    verify_build_identity,
)
from .analysis_input import CANONICAL_LF, prepare_analysis_text
from .atomic_io import atomic_write_bytes, file_lock, write_text_output
from .benchmark import (
    SOURCE_GROUP_FIELDS,
    DatasetFormatError,
    _sample_overlap_result,
    benchmark_jsonl,
    benchmark_native_jsonl,
    benchmark_result_v2,
    benchmark_with_calibration_jsonl,
    calibrate_threshold_jsonl,
    dataset_sha256,
    fingerprint_dataset,
    load_calibration_artifact,
    prove_disjointness,
)
from .bundle import list_bundle, pack_bundle, read_bundle, verify_bundle
from .bundle_consistency import check_bundle_consistency
from .casefile import write_case_file
from .config import Settings, ensure_bind_allowed, read_text_file, validate_text_input
from .constants import (
    DRIFT_INCOMPLETE_STATES,
    EXIT_DOWNGRADED,
    EXIT_ERROR,
    EXIT_INCOMPLETE,
    EXIT_OK,
)
from .detectors import BuiltinHeuristicDetector, list_detector_inventory
from .emergency_stop import EmergencyStopSentinel
from .engine import analyze_text, compare_texts
from .execution_policy import ExecutionPolicy, is_execution_stopped
from .features import audit_naturalness
from .ledger import (
    AuditAnchor,
    CalibrationChain,
    RollbackError,
    export_audit_anchor,
    snapshot_file,
    verify_audit_anchor,
    verify_ledger,
)
from .localize import (
    assess_segment_anomalies,
    localize_text,
    segment_to_dict,
    visual_diff,
)
from .observatory import DriftObservatory
from .policy import (
    CapabilityClaim,
    CapabilityLedger,
    EvidenceLabel,
    EvidenceRef,
    EvidenceTier,
    create_calibration_policy,
    create_minimum_viable_policy,
    create_production_policy,
    create_report_generation_policy,
)
from .probe_metrics import strict_json_loads
from .report import build_forensic_bundle
from .sentence_boundaries import (
    SENTENCE_PROFILES,
    UNICODE_SENTENCE_PROFILE,
    build_sentence_boundary_map,
)
from .verify import _decode_case_file_bytes, _verify_loaded_case, verify_all

if TYPE_CHECKING:
    from .probe_corpus import ProbeCorpusManifest


# Lazy imports for enterprise features (dependency optional)
def _import_enterprise():
    """Lazily import enterprise policy module."""
    from . import policy as ep

    return ep


def _read_text(
    path: str | None,
    settings: Settings,
    text: str | None = None,
    *,
    preserve_newlines: bool = False,
) -> str:
    """Read input text from --file, --text, or stdin (in that order).

    ``--text`` is validated like file/stdin input (non-empty, within the
    configured byte limit). Kept from the former Typer CLI, which offered
    the same convenience flag on scan/report/case export/audit.
    """
    if path:
        return read_text_file(
            path,
            max_input_bytes=settings.max_input_bytes,
            preserve_newlines=preserve_newlines,
        )
    if text is not None:
        return validate_text_input(
            text,
            max_input_bytes=settings.max_input_bytes,
        )
    if sys.stdin.isatty():
        raise ValueError("Provide --file, --text, or pipe text through stdin.")
    binary_stdin = getattr(sys.stdin, "buffer", None) if preserve_newlines else None
    if binary_stdin is None:
        text = sys.stdin.read(settings.max_input_bytes + 1)
    else:
        data = binary_stdin.read(settings.max_input_bytes + 1)
        if len(data) > settings.max_input_bytes:
            raise ValueError(
                f"Text exceeds the configured input limit of {settings.max_input_bytes} bytes."
            )
        text = data.decode("utf-8")
    return validate_text_input(
        text,
        max_input_bytes=settings.max_input_bytes,
    )


def _read_file_text(path: str, settings: Settings) -> str:
    return read_text_file(
        path,
        max_input_bytes=settings.max_input_bytes,
    )


def _write_rendered(path: str | None, rendered: str) -> None:
    if path:
        write_text_output(path, rendered + "\n")
        print(path)
    else:
        print(rendered)


def _write_json(path: str | None, payload: Any, *, compact: bool = False) -> None:
    encoded = json.dumps(
        payload,
        indent=None if compact else 2,
        separators=(",", ":") if compact else None,
        ensure_ascii=False,
        allow_nan=False,
    )
    _write_rendered(path, encoded)


def _write_rich_or_json(
    path: str | None, payload: dict[str, Any], summary: Callable[[], None]
) -> None:
    from .rich_output import HAS_RICH

    if HAS_RICH:
        if path:
            _write_json(path, payload)
        summary()
    else:
        _write_json(path, payload)
        print(
            "Warning: Rich is not installed. Install with pip install 'textforensics[cli-rich]'",
            file=sys.stderr,
        )


def _pretty_analysis(result) -> None:
    print("TextForensics")
    print("=" * 60)
    print(f"Verdict                {result.verdict}")
    print(f"Pattern score          {result.score:.1%}")
    print(f"Diagnostic reliability {result.diagnostic_reliability:.1%}")
    print(f"Analyzer disagreement  {result.disagreement:.1%}")
    print(f"Robustness stability   {result.robustness_stability:.1%}")
    print(f"Words                  {result.word_count}")
    print("\nAnalyzers")
    for item in result.analyzers:
        print(f"  {item.name:24s} {item.score:.1%}  diagnostic reliability {item.reliability:.1%}")
    if result.warnings:
        print("\nWarnings")
        for warning in result.warnings:
            print(f"  - {warning}")


def _strip_runtime_ms(data: dict) -> dict:
    """Remove runtime_ms from all dicts in detector_results recursively."""
    if "detector_results" in data and isinstance(data["detector_results"], list):
        for result in data["detector_results"]:
            if isinstance(result, dict):
                result.pop("runtime_ms", None)
    if "detector_failures" in data and isinstance(data["detector_failures"], list):
        for failure in data["detector_failures"]:
            if isinstance(failure, dict):
                failure.pop("runtime_ms", None)
    return data


# ---------------------------------------------------------------------------
# Sealed case files (Phase 3 U2): key loading, scope statement, verify/seal
# ---------------------------------------------------------------------------

_SEAL_SCOPE_TEMPLATE = (
    "seal: integrity since sealing only — origin: {origin} — "
    "time: {time_part} — replay: {replay_status}"
)


def _load_public_key_arg(value: str) -> bytes:
    """Load a 32-byte Ed25519 public key for ``case verify --public-key``.

    Accepts, in order:

    - a sealing-key file (``textforensics.sealing-key/v1`` JSON — the
      seed is validated against the public key on load, and only the
      public half is used),
    - a public-key file (JSON with a ``public_key_b64`` field, as
      written by ``case keygen --public-out``),
    - a file holding 64 hex characters or exactly 32 raw bytes,
    - a bare 64-hex-character string.

    Raises ``ValueError`` on anything else.  A private key is never
    printed or returned — only the 32 public bytes.
    """
    import base64

    candidate = value.strip()
    if Path(candidate).exists():
        raw = Path(candidate).read_bytes()
        try:
            parsed = json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError):
            parsed = None
        if isinstance(parsed, dict) and parsed.get("public_key_b64"):
            try:
                key = base64.b64decode(parsed["public_key_b64"], validate=True)
            except (ValueError, TypeError) as exc:
                raise ValueError(
                    f"public key file {candidate} has an invalid public_key_b64"
                ) from exc
            if len(key) != 32:
                raise ValueError(f"public key file {candidate} does not hold a 32-byte key")
            if parsed.get("seed_b64"):
                # A full sealing-key file: validate seed/public/keyid
                # (and the POSIX mode) before trusting the public half.
                from .sealing import load_sealing_key

                load_sealing_key(candidate)
            return key
        if len(raw) == 32:
            return raw
        candidate = raw.decode("ascii", "ignore").strip()
    try:
        key = bytes.fromhex(candidate)
    except ValueError as exc:
        raise ValueError(
            "--public-key must be a sealing-key file, a public-key file, "
            "a file holding 64 hex characters, or a 64-hex-character string"
        ) from exc
    if len(key) != 32:
        raise ValueError("--public-key must hold a 32-byte Ed25519 public key")
    return key


def _case_scope_statement(
    case: dict[str, Any],
    result: dict[str, Any],
    *,
    token_report: dict[str, Any] | None = None,
    replay_status: str = "not requested",
    replay_outcome: str | None = None,
) -> str:
    """One-line scope statement for a bare case-file verification.

    Same shape as the standalone verifier's statement: the seal proves
    integrity since sealing only (never authorship, never that the
    analysis was run), the origin is authenticated only when a T2
    signature verified, and the time is a local claim unless a
    timestamp token verified.  When a replay ran, its outcome
    (``reproduced`` / ``inconclusive`` / ``failed``) is stated next
    to the replay status: an inconclusive replay — a declared
    non-deterministic detector that could not be reproduced — is
    valid-but-inconclusive, never presented as a clean reproduction.
    """
    primary = result.get("primary") or {}
    warnings = primary.get("warnings") or []
    errors = primary.get("errors") or []
    seal = case.get("seal") or {}
    if any(str(w).startswith("signature_invalid") for w in errors):
        origin = "signature failed"
    elif any(str(w).startswith("signature_present_public_key_not_supplied") for w in warnings):
        origin = "not checked (no public key supplied)"
    elif seal.get("signature") is not None:
        origin = "signature verified"
    else:
        origin = "T1 hash seal only (origin not authenticated)"
    if token_report is not None and token_report.get("valid"):
        time_part = "RFC 3161 genTime {} (non-qualified)".format(token_report.get("gen_time"))
    else:
        time_part = "local claim only"
    replay_part = replay_status
    if replay_outcome is not None:
        replay_part += f" (replay_outcome: {replay_outcome})"
    return _SEAL_SCOPE_TEMPLATE.format(
        origin=origin, time_part=time_part, replay_status=replay_part
    )


def _local_evidence_options(
    args: argparse.Namespace, *, replay: bool = False, output: str | None = None
) -> dict[str, Any]:
    from .evidence import load_registry

    creation = (
        {}
        if replay
        else {
            key: value
            for key, value in (
                ("evidence_as_of", args.evidence_as_of),
                ("trust_max_age_days", args.evidence_max_age_days),
                ("trust_fpr_ceiling", args.evidence_fpr_ceiling),
            )
            if value is not None
        }
    )
    if args.evidence_config:
        from .evidence_context import load_evidence_context

        if args.evidence_registry or args.evidence_root or args.evidence_split:
            raise ValueError("Choose --evidence-config or individual evidence paths.")
        context = load_evidence_context(args.evidence_config)
        if output:
            _check_output_path(output, *context.input_paths, label=args.command)
        if replay:
            return context.replay_options()
        return {**context.report_options(), **creation}
    if not args.evidence_registry:
        if args.evidence_root or args.evidence_split or creation:
            raise ValueError("Evidence options require --evidence-registry.")
        return {}
    options = {**creation, "registry": load_registry(args.evidence_registry)}
    if args.evidence_root:
        options["evidence_root"] = args.evidence_root
        if not replay:
            options["verify_evidence"] = True
    if args.evidence_split:
        proof = prove_disjointness(*args.evidence_split)
        if proof.status == "unknown":
            raise ValueError(
                "Could not check the supplied evidence split: " + "; ".join(proof.errors)
            )
        options["disjointness"] = proof
    return options


def _validation_options(args: argparse.Namespace) -> dict[str, Any]:
    options: dict[str, Any] = {}
    if args.validation_registry:
        from .validation import load_validation_registry

        options["validation_registry"] = load_validation_registry(args.validation_registry)
    if args.longitudinal_evidence:
        if not args.validation_registry:
            raise ValueError("--longitudinal-evidence requires --validation-registry.")
        summary = bounded_json_loads(Path(args.longitudinal_evidence).read_bytes())
        if not isinstance(summary, dict):
            raise ValueError("--longitudinal-evidence requires a JSON object.")
        options["longitudinal"] = summary
    return options


def _report_evidence_options(
    args: argparse.Namespace, *, output: str | None = None
) -> dict[str, Any]:
    if not args.validation_registry:
        if args.validation_detector:
            raise ValueError("--validation-detector requires --validation-registry.")
        evidence = {**_local_evidence_options(args, output=output), **_validation_options(args)}
        if output and evidence.get("verify_evidence"):
            root = Path(evidence["evidence_root"])
            paths = (
                root / path
                for record in evidence["registry"].records
                for path in (record.benchmark.artifact_path, record.provenance.run_artifact_path)
            )
            _check_output_path(output, *paths, label=args.command)
        return evidence
    if any(
        value is not None
        for value in (
            args.evidence_config,
            args.evidence_registry,
            args.evidence_root,
            args.evidence_split,
            args.evidence_max_age_days,
        )
    ):
        raise ValueError("Use --validation-registry with its own validation options.")
    return {
        **_validation_options(args),
        "validation_detector_id": args.validation_detector,
        "evidence_as_of": args.evidence_as_of,
        "trust_fpr_ceiling": args.evidence_fpr_ceiling,
    }


def _read_declared_conditions(path: str | None) -> dict[str, Any] | None:
    if path is None:
        return None
    data = bounded_json_loads(Path(path).read_bytes())
    if not isinstance(data, dict):
        raise ValueError("--declared-conditions requires a JSON object.")
    return data


def _verify_case_cli(args: argparse.Namespace, settings: Settings) -> int:
    """``case verify``: bare case file or sealed bundle.

    Exit codes follow the MPL contract: 0 = seal verified, 1 = seal
    failed (tamper, mismatch, invalid token), 2 = checks could not run
    (signature present but no public key supplied, replay unavailable).
    """
    import hashlib

    from .casefile import replay_case_file
    from .sealed_bundle import canonical_json_bytes, verify_sealed_bundle
    from .timestamp import verify_timestamp_token

    path = Path(args.case_file)
    data = path.read_bytes()
    public_key = _load_public_key_arg(args.public_key) if args.public_key else None
    replay_text: str | None = None
    if args.text is not None and args.text_file is not None:
        raise ValueError("Use only one of --text and --text-file.")
    if args.text is not None:
        replay_text = validate_text_input(args.text, max_input_bytes=settings.max_input_bytes)
    elif args.text_file is not None:
        replay_text = read_text_file(
            args.text_file,
            max_input_bytes=settings.max_input_bytes,
            preserve_newlines=args.replay_local,
        )

    evidence = _local_evidence_options(args, replay=True)
    if "validation_registry" in evidence and (
        args.validation_registry or args.longitudinal_evidence
    ):
        raise ValueError("Choose --evidence-config or individual validation paths.")
    evidence.update(_validation_options(args))
    if data[:4] == b"PK\x03\x04":
        if args.timestamp_token is not None:
            raise ValueError(
                "--timestamp-token is for bare case files; a sealed bundle "
                "carries its token inside."
            )
        report = verify_sealed_bundle(
            data,
            expected_digest=args.expect_digest,
            public_key=public_key,
            text=replay_text,
            replay_local=args.replay_local,
            **evidence,
        )
        _write_json(None, report)
        return report["exit_code"]

    # Bare case file (JSON).
    case, error = _decode_case_file_bytes(data, path)
    result = _verify_loaded_case(case, error, public_key=public_key)
    if args.expect_digest is not None:
        digest = args.expect_digest.strip().lower()
        if len(digest) != 64 or any(c not in "0123456789abcdef" for c in digest):
            raise ValueError("--expect-digest must be a 64-character hex digest")
        if hashlib.sha256(data).hexdigest() != digest:
            result["errors"] = [
                "expected digest mismatch: the case file bytes do not match --expect-digest"
            ] + list(result.get("errors") or [])
            result["valid"] = False
            _write_json(None, result)
            return EXIT_DOWNGRADED
    if not isinstance(case, dict):
        case = {}
    gaps = case.get("gaps") if isinstance(case.get("gaps"), list) else []

    token_report: dict[str, Any] | None = None
    if args.timestamp_token is not None:
        token = Path(args.timestamp_token).read_bytes()
        token_report = verify_timestamp_token(
            token,
            expected_digest=hashlib.sha256(canonical_json_bytes(case)).digest(),
        )
        result["timestamp"] = token_report
        if not token_report["valid"]:
            result["valid"] = False
            result["errors"] = list(result.get("errors") or []) + [
                "timestamp token does not verify: " + "; ".join(token_report["errors"])
            ]

    replay_status = "not requested"
    replay_outcome: str | None = None
    replay_requested = replay_text is not None or args.replay_local or bool(evidence)
    warnings = (result.get("primary") or {}).get("warnings") or []
    incomplete = any(
        str(w).startswith("signature_present_public_key_not_supplied") for w in warnings
    )
    if replay_requested and result["valid"] and not (args.replay_local and incomplete):
        replay = replay_case_file(
            case, text=replay_text, replay_local=args.replay_local, **evidence
        )
        result["replay"] = replay
        replay_outcome = replay.get("replay_outcome")
        scope = replay["scope"]
        replay_status = (
            f"input hash {scope['input_hash']}, compared {scope['compared_observations']}"
            f"/{scope['recorded_observations']} detector observations, "
            f"Trust Map states {scope['trust_map_states']}"
        )
        if not replay.get("valid"):
            result["valid"] = False
            result["errors"] = list(result.get("errors") or []) + list(replay.get("errors") or [])
    elif replay_requested:
        reason = "case_verification_incomplete" if result["valid"] else "case_verification_failed"
        result["replay"] = {"status": "unavailable", "reason": reason}
        replay_status = "unavailable"
    result["gaps"] = gaps
    result["scope"] = _case_scope_statement(
        case,
        result,
        token_report=token_report,
        replay_status=replay_status,
        replay_outcome=replay_outcome,
    )
    _write_json(None, result)
    if not result.get("valid"):
        return EXIT_DOWNGRADED
    if incomplete or replay_outcome == "inconclusive":
        return EXIT_INCOMPLETE
    return EXIT_OK


def _sealed_bundle_paths(output: str) -> tuple[Path, Path]:
    """Bundle + seal-record paths derived from a ``case export`` output."""
    out = Path(output)
    bundle = (
        out.with_suffix(".sealed.zip") if out.suffix == ".json" else Path(str(out) + ".sealed.zip")
    )
    return bundle, Path(str(bundle) + ".seal.json")


def _seal_exported_case(
    args: argparse.Namespace,
    case: dict[str, Any],
    *,
    signing_seed: bytes | None = None,
    signer: dict[str, Any] | None = None,
) -> None:
    """Pack the just-exported case into a sealed bundle (``--seal``)."""
    import hashlib

    from .sealed_bundle import canonical_json_bytes, write_sealed_bundle
    from .timestamp import request_timestamp

    bundle_path, record_path = _sealed_bundle_paths(args.output)
    token: bytes | None = None
    if args.timestamp_url is not None:
        # Fail closed: a requested timestamp that cannot be obtained is
        # an error, never a silent T1/T2 bundle the user thinks is T3.
        report = request_timestamp(
            hashlib.sha256(canonical_json_bytes(case)).digest(),
            args.timestamp_url,
        )
        token = report["token_der"]
    write_sealed_bundle(
        case,
        bundle_path,
        record_path,
        signing_seed=signing_seed,
        signer=signer,
        timestamp_token=token,
        tsa_url=args.timestamp_url,
    )
    print(str(bundle_path))
    print(str(record_path))


def _keygen_cli(args: argparse.Namespace) -> int:
    """``case keygen``: generate a sealing-key file (Ed25519, mode 0600)."""
    import base64
    import getpass

    from .sealing import generate_sealing_key, public_key_info, save_sealing_key

    identity = args.identity or getpass.getuser()
    key = generate_sealing_key(identity, args.role)
    save_sealing_key(args.output, key)
    public_out = getattr(args, "public_out", None)
    if public_out is not None:
        info = public_key_info(key)
        Path(public_out).write_text(
            json.dumps(info, indent=2, sort_keys=True) + "\n", encoding="utf-8"
        )
    _write_json(
        None,
        {
            "key_file": args.output,
            "keyid": key["keyid"],
            "public_key_hex": base64.b64decode(key["public_key_b64"]).hex(),
            "identity": key["identity"],
            "role": key["role"],
            "public_key_file": public_out,
        },
    )
    return EXIT_OK


def _add_native_study_options(parser: argparse.ArgumentParser) -> None:
    """Add the plan and optional family registration selectors.

    Args:
        parser: Native benchmark or assessment command parser.
    """
    parser.add_argument("--study-plan", help="Predeclared v1 study plan JSON.")
    parser.add_argument(
        "--registered-slice",
        nargs=2,
        metavar=("FAMILY", "ID"),
        help="Check the plan file against this family registration and slice ID.",
    )


def build_parser() -> argparse.ArgumentParser:
    """Build the CLI parser and register its commands.

    Returns:
        A fresh parser with the options, help, and schema choices for the
        installed package.
    """
    parser = argparse.ArgumentParser(
        prog="textforensics",
        description="Audit AI-text detector evidence and reliability locally.",
    )
    parser.add_argument(
        "--version",
        action="version",
        version=f"%(prog)s {get_version()}",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    scan = sub.add_parser("scan", help="Run the local alpha pattern baseline.")
    scan.add_argument("--file", "-f")
    scan.add_argument("--text", "-t", help="Provide text directly instead of --file or stdin.")
    scan.add_argument("--json", action="store_true")
    scan.add_argument("--compact", action="store_true", help="Write compact JSON.")
    scan.add_argument("--rich", action="store_true", help="Use Rich-formatted terminal output")
    scan.add_argument(
        "--deterministic",
        action="store_true",
        help="Use fixed timestamp and remove runtime_ms for reproducible output",
    )

    mixed_origin = sub.add_parser(
        "mixed-origin",
        help="Build a mixed-origin / co-authorship report for a text (U4).",
    )
    mixed_origin.add_argument("--file", "-f")
    mixed_origin.add_argument(
        "--text", "-t", help="Provide text directly instead of --file or stdin."
    )
    mixed_origin.add_argument("--json", action="store_true", help="Print the full report as JSON.")
    mixed_origin.add_argument("--out", "-o", help="Write the report JSON to this file.")
    mixed_origin.add_argument(
        "--analysis-profile",
        choices=(CANONICAL_LF,),
        help="Normalize line endings to LF before locating spans. The default uses the original text.",
    )
    mixed_origin.add_argument(
        "--language",
        help="Input language code (e.g. en). Without it no validation slice can cover the regime and the verdict is withheld.",
    )
    mixed_origin.add_argument(
        "--domain",
        help="Input domain/genre (e.g. news, essays, reports, abstracts).",
    )
    mixed_origin.add_argument(
        "--registry",
        help="U1 validation registry path (default: docs/validation/registry.json).",
    )
    mixed_origin.add_argument(
        "--segment-slice",
        action="append",
        default=None,
        help="Segment slice ID to treat as mixed-origin coverage (repeatable; default: opai_bench_segments-builtin-heuristic).",
    )
    mixed_origin.add_argument(
        "--no-adversarial",
        action="store_true",
        help="Skip the adversarial humanisation-artifact evidence family.",
    )

    natural = sub.add_parser(
        "audit",
        help="Audit formulaic/naturalness patterns, or manage audit anchors via subcommands (export/verify).",
    )
    natural.add_argument("--file", "-f")
    natural.add_argument("--text", "-t", help="Provide text directly instead of --file or stdin.")
    natural.add_argument("--json", action="store_true")
    # Optional subcommand for audit-anchor management (backward compatible:
    # no subcommand keeps the legacy naturalness-audit behavior)
    natural.add_argument(
        "anchor_command",
        nargs="?",
        choices=["export", "verify"],
        help=argparse.SUPPRESS,  # Hide from help, handled manually
    )
    natural.add_argument("anchor_arg", nargs="?", help=argparse.SUPPRESS)
    natural.add_argument("--base-dir", help="Override the project root directory.")
    natural.add_argument(
        "--chain",
        help="Path to a calibration chain JSON file.",
    )

    localize = sub.add_parser(
        "localize",
        help="Inspect sentence boundaries, score segments, compare texts or detect anomalous segments.",
    )
    # Add old-style arguments for backward compatibility
    localize.add_argument("--file", "-f")
    localize.add_argument(
        "--sentences", type=int, help="Sentences per segment (segments: 4, anomalies: automatic)."
    )
    # Add new subcommand as optional positional
    localize.add_argument(
        "subcommand",
        nargs="?",
        choices=["diff", "anomalies", "segments", "boundaries"],
        help="Operation to perform (default: segments).",
    )
    # Diff arguments
    localize.add_argument("file1", nargs="?", help="Input text file.")
    localize.add_argument("file2", nargs="?", help="Second text file for a diff.")
    localize.add_argument(
        "--style",
        choices=["side_by_side", "unified", "inline"],
        default="side_by_side",
        help="Diff rendering style (default: side_by_side).",
    )
    localize.add_argument("--output", "-o", help="Write the result to this path.")
    # Anomalies arguments
    localize.add_argument(
        "--threshold", type=float, default=2.0, help="Z-score threshold (default: 2.0)."
    )
    localize.add_argument(
        "--include-reference",
        action="store_true",
        help="Include the within-document reference and attainable z-score bound for anomalies.",
    )
    localize.add_argument("--rich", action="store_true", help="Use Rich-formatted terminal output")
    localize.add_argument(
        "--sentence-profile",
        choices=SENTENCE_PROFILES,
        help=f"Sentence rule for boundaries (default: {UNICODE_SENTENCE_PROFILE}).",
    )
    localize.add_argument(
        "--analysis-profile",
        choices=(CANONICAL_LF,),
        help="Normalize line endings to LF before locating boundaries.",
    )

    compare = sub.add_parser("compare", help="Compare two text versions.")
    compare.add_argument("before")
    compare.add_argument("after")
    compare.add_argument("--json", action="store_true")

    snapshot = sub.add_parser(
        "snapshot",
        help="Append a tamper-evident draft snapshot to a local ledger.",
    )
    snapshot.add_argument("file")
    snapshot.add_argument("--ledger", default=".textforensics-ledger.jsonl")

    verify = sub.add_parser(
        "verify-ledger",
        help="Verify the local provenance ledger hash chain.",
    )
    verify.add_argument("ledger", nargs="?", default=".textforensics-ledger.jsonl")

    calibrate = sub.add_parser(
        "calibrate",
        help="Fit a threshold artifact on calibration-only JSONL.",
    )
    calibrate.add_argument("dataset")
    calibrate.add_argument("--target-fpr", type=float, default=0.01)
    calibrate.add_argument("--output", "-o")

    native = sub.add_parser(
        "benchmark-native",
        help="Measure the built-in adapter's decisions, abstentions and failures on labeled JSONL.",
    )
    native.add_argument("dataset")
    native.add_argument(
        "--development-dataset",
        help="Check this development JSONL for sample and source-group overlap before scoring the evaluation file.",
    )
    native.add_argument(
        "--pair-by",
        choices=SOURCE_GROUP_FIELDS,
        help="Compare one human and one AI endpoint for each value of this source field.",
    )
    native.add_argument("--analysis-profile", choices=(CANONICAL_LF,))
    _add_native_study_options(native)
    native.add_argument("--output", "-o")

    native_assessment = sub.add_parser(
        "assess-native",
        help="Check a paired native holdout against predeclared FPR, recall and coverage targets.",
    )
    native_assessment.add_argument("benchmark", help="Paired native verdict benchmark JSON.")
    native_assessment.add_argument(
        "--native-split", nargs=2, required=True, metavar=("DEV", "EVAL")
    )
    _add_native_study_options(native_assessment)
    manual = native_assessment.add_argument_group("manual policy (without --study-plan)")
    manual.add_argument("--human-fpr-ceiling", type=float, help="Required human FPR ceiling.")
    manual.add_argument("--minimum-ai-recall", type=float, help="Required AI recall floor.")
    manual.add_argument(
        "--minimum-decision-coverage", type=float, help="Required decision coverage floor."
    )
    manual.add_argument("--alpha", type=float, help="Familywise error allowance (default: 0.05).")
    manual.add_argument(
        "--family-slices",
        type=int,
        help="Planned number of slices in the comparison family (default: 1).",
    )
    manual.add_argument(
        "--rerun-native",
        action="store_true",
        default=None,
        help="Reproduce the recorded decisions with the installed built-in detector.",
    )
    native_assessment.add_argument("--output", "-o")

    verify_native_assessment = sub.add_parser(
        "verify-native-assessment",
        help="Replay a saved operating-point assessment using its original benchmark and split.",
    )
    verify_native_assessment.add_argument("assessment", help="Saved native assessment JSON.")
    verify_native_assessment.add_argument(
        "benchmark", help="Original paired native benchmark JSON."
    )
    verify_native_assessment.add_argument(
        "--native-split", nargs=2, required=True, metavar=("DEV", "EVAL")
    )
    verify_native_assessment.add_argument("--study-plan", help="Predeclared v1 study plan JSON.")
    verify_native_assessment.add_argument(
        "--evidence-record",
        nargs=2,
        metavar=("RECORD", "SLICE"),
        help="Compare native measurements with this slice of a draft v2 evidence record.",
    )

    prepare_native_plan = sub.add_parser(
        "prepare-native-study-plan",
        help="Prepare a native study plan from a held-out split and prespecified targets.",
    )
    prepare_native_plan.add_argument("dataset", help="Original labeled evaluation JSONL.")
    prepare_native_plan.add_argument(
        "--development-dataset", required=True, help="Original development JSONL."
    )
    prepare_native_plan.add_argument("--pair-by", choices=SOURCE_GROUP_FIELDS, required=True)
    prepare_native_plan.add_argument("--analysis-profile", choices=(CANONICAL_LF,))
    prepare_native_plan.add_argument("--human-fpr-ceiling", type=float, required=True)
    prepare_native_plan.add_argument("--minimum-ai-recall", type=float, required=True)
    prepare_native_plan.add_argument("--minimum-decision-coverage", type=float, required=True)
    prepare_native_plan.add_argument(
        "--alpha", type=float, default=0.05, help="Familywise error allowance."
    )
    prepare_native_plan.add_argument(
        "--family-slices", type=int, default=1, help="Prespecified number of slices."
    )
    prepare_native_plan.add_argument(
        "--rerun-native",
        action="store_true",
        help="Require built-in detector replay at assessment.",
    )
    prepare_native_plan.add_argument("-o", "--output", help="Write the study plan to this path.")

    check_native_feasibility = sub.add_parser(
        "check-native-study-feasibility",
        help="Check if the planned sample could meet its targets with perfect outcomes.",
    )
    check_native_feasibility.add_argument("study_plan", help="Predeclared v1 study plan JSON.")
    check_native_feasibility.add_argument(
        "--native-split", nargs=2, required=True, metavar=("DEV", "EVAL")
    )
    check_native_feasibility.add_argument("-o", "--output", help="Write the report to this path.")

    prepare_native_family = sub.add_parser(
        "prepare-native-study-family",
        help="Build a family registration from its prespecified study plan files.",
    )
    prepare_native_family.add_argument(
        "--plan",
        required=True,
        action="append",
        nargs=2,
        metavar=("ID", "PLAN"),
        help="A registered slice ID and its plan JSON. Repeat for each slice.",
    )
    prepare_native_family.add_argument(
        "-o", "--output", help="Write the registration to this path."
    )

    check_native_family = sub.add_parser(
        "check-native-study-family",
        help="Check every registered plan file before measurement.",
    )
    check_native_family.add_argument("registration", help="Frozen study family registration JSON.")
    check_native_family.add_argument(
        "--plan",
        action="append",
        nargs=2,
        metavar=("ID", "PLAN"),
        help="A registered slice ID and its plan JSON. Repeat for each supplied slice.",
    )

    verify_native_family = sub.add_parser(
        "verify-native-study-family",
        help="Replay every supplied slice against its registered study plan.",
    )
    verify_native_family.add_argument("registration", help="Frozen study family registration JSON.")
    verify_native_family.add_argument(
        "--slice",
        action="append",
        nargs=6,
        metavar=("ID", "PLAN", "ASSESSMENT", "BENCHMARK", "DEV", "EVAL"),
        help="Original files for one registered slice. Repeat for each slice.",
    )

    # Original benchmark command (backward compatible)
    bench = sub.add_parser(
        "benchmark",
        help="Evaluate the built-in baseline on labeled JSONL.",
    )
    bench.add_argument("dataset")
    bench.add_argument(
        "--result-version",
        type=int,
        choices=(1, 2),
        default=1,
        help="Benchmark JSON version. Version 2 includes denominators and null for undefined rates.",
    )
    group = bench.add_mutually_exclusive_group()
    group.add_argument("--threshold", type=float)
    group.add_argument("--calibration", help="Calibration artifact JSON.")
    bench.add_argument(
        "--calibration-dataset",
        help="Calibration dataset JSONL. The CLI fits (or, with "
        "--calibration, verifies) the threshold on this dataset, "
        "proves it disjoint from the evaluation dataset, and labels "
        "the run held_out_evaluation only when the proof verifies. "
        "Without it the run stays diagnostic: the artifact alone "
        "carries only a file hash, not a disjointness proof.",
    )
    bench.add_argument(
        "--allow-same-dataset",
        action="store_true",
        help="Diagnostic only: permit evaluation on the calibration dataset.",
    )

    # Separate commands for contamination prevention (AGENTS.md #12)
    # These are distinct commands to avoid argparse positional/subparser conflicts
    fp_cmd = sub.add_parser(
        "fingerprint",
        help="Create a dataset fingerprint for contamination tracking.",
    )
    fp_cmd.add_argument("dataset", help="Path to the JSONL dataset file.")
    fp_cmd.add_argument("--name", required=True, help="Dataset identifier.")
    fp_cmd.add_argument("--version", default="1.0.0", help="Dataset version.")
    fp_cmd.add_argument("--split", default="test", help="Dataset split.")
    fp_cmd.add_argument("--output", "-o", help="Path to write fingerprint JSON (default: stdout).")
    fp_cmd.add_argument("--strict", action="store_true", default=True)
    fp_cmd.add_argument("--no-strict", dest="strict", action="store_false")

    check_cmd = sub.add_parser(
        "check",
        help="Check for benchmark contamination between datasets.",
    )
    check_cmd.add_argument("calibration", help="Path to calibration dataset.")
    check_cmd.add_argument("evaluation", help="Path to evaluation dataset.")
    check_cmd.add_argument(
        "--source-groups",
        action="store_true",
        help="Check samples and related-source groups and emit a v2 split proof.",
    )
    check_cmd.add_argument(
        "--output",
        "-o",
        help="Path to write check result JSON (default: stdout).",
    )

    select_cmd = sub.add_parser(
        "select-threshold",
        help="Select operating threshold on calibration-only data.",
    )
    select_cmd.add_argument("dataset", help="Path to calibration JSONL dataset.")
    select_cmd.add_argument(
        "--target-fpr",
        type=float,
        default=0.01,
        help="Target false positive rate (default: 0.01).",
    )
    select_cmd.add_argument(
        "--detector-id",
        default=BuiltinHeuristicDetector.detector_id,
        help="Require this built-in scorer identifier.",
    )
    select_cmd.add_argument(
        "--detector-version",
        default=BuiltinHeuristicDetector.detector_version,
        help="Require this built-in scorer version.",
    )
    select_cmd.add_argument(
        "--result-version",
        type=int,
        choices=(1, 2),
        default=1,
        help="Threshold artifact version. Version 2 records the fit counts and tie policy.",
    )
    select_cmd.add_argument(
        "--output",
        "-o",
        help="Path to write threshold artifact JSON (default: stdout).",
    )

    evaluate_cmd = sub.add_parser(
        "evaluate-threshold",
        help="Evaluate a saved v2 threshold selection on a held-out dataset.",
    )
    evaluate_cmd.add_argument("dataset", help="Path to the held-out JSONL dataset.")
    evaluate_cmd.add_argument(
        "--selection", required=True, help="Path to a v2 threshold selection JSON artifact."
    )
    evaluate_cmd.add_argument(
        "--fit-dataset", required=True, help="Path to the original fit JSONL dataset."
    )
    evaluate_cmd.add_argument(
        "--output", "-o", help="Path to write the v2 evaluation JSON (default: stdout)."
    )

    detectors = sub.add_parser(
        "detectors",
        help="List installed detector adapters.",
    )
    detectors.add_argument("--health", action="store_true")
    detectors.add_argument("--rich", action="store_true", help="Show detector health as a table.")

    # Schema validation commands
    schema_cmd = sub.add_parser("schema", help="Validate and inspect JSON schemas.")
    schema_sub = schema_cmd.add_subparsers(dest="schema_command", required=True)

    # The --type choices are the packaged schema registry itself
    # (W5 item 2): every shipped schema is validatable by name, and an
    # unknown name fails in argparse with the full valid list.
    from .schema import list_schemas as _list_schemas

    schema_validate = schema_sub.add_parser(
        "validate", help="Validate a JSON file against a schema."
    )
    schema_validate.add_argument("file", help="Path to the JSON file to validate.")
    schema_validate.add_argument(
        "--type",
        choices=_list_schemas(),
        required=True,
        help="Schema type to validate against.",
    )

    schema_sub.add_parser("list", help="List available schemas.")

    schema_show = schema_sub.add_parser("show", help="Show a schema definition.")
    schema_show.add_argument("name", help="Schema name (e.g., forensic-bundle).")

    report = sub.add_parser(
        "report",
        help="Build a reproducible detector-evidence bundle.",
    )
    report.add_argument("--file", "-f")
    report.add_argument("--text", "-t", help="Provide text directly instead of --file or stdin.")
    report.add_argument("--from-bundle", metavar="PATH", help="Render a saved JSON bundle as HTML.")
    report.add_argument(
        "--analysis-profile", choices=(CANONICAL_LF,), help="Use LF newlines for analysis."
    )
    report.add_argument("--ledger")
    report.add_argument("--output", "-o")
    report.add_argument(
        "--deterministic", action="store_true", help="Use fixed timestamp for reproducible output"
    )
    report.add_argument("--fixed-timestamp", help="ISO-8601 timestamp used with --deterministic.")
    report_format = report.add_mutually_exclusive_group()
    report_format.add_argument("--compact", action="store_true", help="Write compact JSON.")
    report_format.add_argument(
        "--html", action="store_true", help="Render a standalone HTML report."
    )
    report_format.add_argument(
        "--rich", action="store_true", help="Show a terminal summary. Add --output to save JSON."
    )
    report.add_argument(
        "--remote-detector",
        action="append",
        default=None,
        metavar="<detector_id>",
        help="Explicitly consent to one remote detector ID for this "
        "report (repeatable). Local-only by default; remote detectors "
        "run only when listed here. Unknown IDs are rejected.",
    )

    case = sub.add_parser("case", help="Export or verify a sealed case file.")
    case_sub = case.add_subparsers(dest="case_command", required=True)
    case_export = case_sub.add_parser("export", help="Export a sealed case file.")
    case_export.add_argument("--file", "-f")
    case_export.add_argument(
        "--text", "-t", help="Provide text directly instead of --file or stdin."
    )
    case_export.add_argument(
        "--analysis-profile", choices=(CANONICAL_LF,), help="Use LF newlines for analysis."
    )
    case_export.add_argument("--ledger")
    case_export.add_argument("--output", "-o", required=True)
    case_export.add_argument(
        "--deterministic", action="store_true", help="Use fixed timestamp for reproducible output"
    )
    case_export.add_argument(
        "--fixed-timestamp", help="Fixed ISO timestamp for reproducible output"
    )
    case_export.add_argument(
        "--determinism",
        action="append",
        default=None,
        metavar="<detector_id>:<value>",
        help="Seal-time determinism declaration for one detector, "
        "repeatable: <detector_id>:deterministic | non_deterministic | "
        "unknown. An explicit declaration wins over the value the "
        "analysis recorded; absent everywhere, the detector is "
        "unknown. A declared non_deterministic detector whose replay "
        "differs is reported not_reproducible instead of failing.",
    )
    case_export.add_argument(
        "--remote-detector",
        action="append",
        default=None,
        metavar="<detector_id>",
        help="Explicitly consent to one remote detector ID for this "
        "case export (repeatable). Local-only by default; remote "
        "detectors run only when listed here. Unknown IDs are rejected.",
    )
    case_export.add_argument(
        "--rich", action="store_true", help="Use Rich-formatted terminal output"
    )
    case_export.add_argument(
        "--seal",
        action="store_true",
        help="Also pack a sealed MPL bundle next to the case file.",
    )
    case_export.add_argument(
        "--signing-key",
        help="Path to a sealing-key file (Ed25519, T2 signature for the "
        "case and the bundle). Requires --seal.",
    )
    case_export.add_argument(
        "--timestamp-url",
        help="RFC 3161 TSA URL for a T3 timestamp token (https; http "
        "only on loopback). Requires --seal; "
        "a token that cannot be obtained fails the seal.",
    )
    case_verify = case_sub.add_parser("verify", help="Verify case-file integrity.")
    case_verify.add_argument("case_file")
    case_verify.add_argument(
        "--validation-registry",
        metavar="FILE",
        help="Original U1 validation registry for a v3 Trust Map.",
    )
    case_verify.add_argument(
        "--longitudinal-evidence",
        metavar="FILE",
        help="Original probe summary for a v3 Trust Map with longitudinal evidence.",
    )
    case_verify.add_argument(
        "--expect-digest",
        help="Expected SHA-256 digest: the bundle archive for a sealed "
        "bundle, the case-file bytes for a bare case file.",
    )
    case_verify.add_argument("--text", "-t", help="Holder-supplied text for replay.")
    case_verify.add_argument("--text-file", help="File holding holder-supplied text for replay.")
    case_verify.add_argument(
        "--replay-local",
        action="store_true",
        help="Compare recorded observations using the installed built-in CPU detector. "
        "Supply the original text with --text or --text-file.",
    )
    case_verify.add_argument(
        "--public-key",
        help="Path to a sealing-key file, a public-key file, or a hex "
        "public key (verifies a T2 signature).",
    )
    case_verify.add_argument(
        "--timestamp-token",
        help="Path to a DER RFC 3161 token to verify against the case file (bare case files only).",
    )
    case_keygen = case_sub.add_parser(
        "keygen", help="Generate a sealing-key file (Ed25519, mode 0600)."
    )
    case_keygen.add_argument(
        "--output",
        "-o",
        required=True,
        help="Path for the new sealing-key file (refuses to overwrite).",
    )
    case_keygen.add_argument("--identity", help="Key holder identity (default: current username).")
    case_keygen.add_argument("--role", default="sealer", help="Key role (default: sealer).")
    case_keygen.add_argument(
        "--public-out",
        help="Also write the public half (public key + keyid) to this path.",
    )

    bundle_cmd = sub.add_parser(
        "bundle",
        help="Pack, verify, and list case file bundles.",
    )
    bundle_sub = bundle_cmd.add_subparsers(dest="bundle_command", required=True)

    bundle_pack = bundle_sub.add_parser("pack", help="Pack a case file into a bundle.")
    bundle_pack.add_argument("case_file", help="Path to a case file or case file directory.")
    bundle_pack.add_argument("output", help="Output bundle path (.tar.gz or .zip).")

    bundle_verify = bundle_sub.add_parser("verify", help="Verify bundle integrity.")
    bundle_verify.add_argument("bundle", help="Path to the bundle archive.")
    bundle_verify.add_argument(
        "--expect-digest",
        help="Expected SHA-256 digest of the bundle archive.",
    )

    bundle_list = bundle_sub.add_parser("list", help="List contents of a bundle.")
    bundle_list.add_argument("bundle", help="Path to the bundle archive.")

    bundle_check = bundle_sub.add_parser(
        "check", help="Check internal consistency of a forensic bundle."
    )
    bundle_check.add_argument(
        "bundle", help="Path to the bundle JSON file, sealed case file, or bundle archive."
    )
    bundle_check.add_argument("--json", "-j", action="store_true", help="Output as JSON.")

    verify_cmd = sub.add_parser(
        "verify",
        help="N-version integrity replay: re-derive Trust Map, calibration, and benchmark metrics.",
    )
    verify_cmd.add_argument(
        "case_file",
        nargs="?",
        help="Path to a sealed case file to verify.",
    )
    verify_cmd.add_argument(
        "--calibration",
        help="Path to a calibration artifact JSON to verify.",
    )
    verify_cmd.add_argument(
        "--benchmark",
        help="Path to a benchmark or threshold evaluation result JSON to verify.",
    )
    verify_cmd.add_argument(
        "--native-split",
        nargs=2,
        metavar=("DEVELOPMENT", "EVALUATION"),
        help="Recheck the recorded held-out native benchmark split against its original JSONL files.",
    )
    verify_cmd.add_argument(
        "--rerun-native",
        action="store_true",
        help="Repeat the built-in CPU detector's verdicts on the supplied native split files.",
    )
    verify_cmd.add_argument(
        "--threshold-fit",
        metavar="FIT",
        help="Replay a v2 threshold selection on its original fit file.",
    )
    verify_cmd.add_argument(
        "--threshold-split",
        nargs=2,
        metavar=("FIT", "EVALUATION"),
        help="Replay a held-out v2 threshold evaluation on its original files.",
    )
    verify_cmd.add_argument(
        "--all",
        action="store_true",
        help="Run all available verifications and report.",
    )

    web = sub.add_parser("web", help="Run the browser UI.")
    web.add_argument("--host")
    web.add_argument("--port", type=int)
    web.add_argument("--no-browser", action="store_true")
    web.add_argument("--allow-remote", action="store_true")

    web_fastapi = sub.add_parser(
        "web-fastapi", help="Run the FastAPI WebSocket UI with real-time analysis."
    )
    web_fastapi.add_argument("--host")
    web_fastapi.add_argument("--port", type=int)
    web_fastapi.add_argument("--allow-remote", action="store_true")
    web_fastapi.add_argument("--access-log", action="store_true")

    serve = sub.add_parser("serve", help="Run the optional ASGI API server.")
    serve.add_argument("--host")
    serve.add_argument("--port", type=int)
    serve.add_argument("--allow-remote", action="store_true")
    serve.add_argument("--access-log", action="store_true")

    drift = sub.add_parser(
        "drift",
        help="Run the drift observatory: longitudinal detector reliability tracking.",
    )
    drift_sub = drift.add_subparsers(dest="drift_command", required=True)

    drift_snapshot = drift_sub.add_parser("snapshot", help="Take a detector snapshot.")
    drift_snapshot.add_argument(
        "--corpus",
        help="Path to a drift corpus JSON file (defaults to the bundled probes).",
    )
    drift_snapshot.add_argument("--label", help="Optional human-readable snapshot label.")
    drift_snapshot.add_argument(
        "--allow-remote",
        action="store_true",
        help="Allow remote detector adapters to run during snapshotting.",
    )
    drift_snapshot.add_argument("--output", "-o", help="Write the snapshot to this JSON file.")
    drift_snapshot.add_argument("--snapshot-id", help="Optional explicit snapshot ID.")

    drift_compare = drift_sub.add_parser("compare", help="Compare two drift snapshots.")
    drift_compare.add_argument("baseline", help="Path to the baseline snapshot JSON.")
    drift_compare.add_argument("current", help="Path to the current snapshot JSON.")
    drift_compare.add_argument(
        "--corpus",
        help="Path to a drift corpus JSON file (defaults to the bundled probes).",
    )
    drift_compare.add_argument("--output", "-o", help="Write the drift report to this JSON file.")

    drift_report = drift_sub.add_parser(
        "report", help="Generate a drift report from two snapshots."
    )
    drift_report.add_argument("baseline", help="Path to the baseline snapshot JSON.")
    drift_report.add_argument("current", help="Path to the current snapshot JSON.")
    drift_report.add_argument(
        "--corpus",
        help="Path to a drift corpus JSON file (defaults to the bundled probes).",
    )
    drift_report.add_argument("--output", "-o", help="Write the drift report to this JSON file.")
    drift_report.add_argument(
        "--rich", action="store_true", help="Show a terminal summary. Add --output to save JSON."
    )

    corpus_audit = drift_sub.add_parser(
        "corpus-audit", help="Measure source-group coverage from a frozen manifest."
    )
    corpus_audit.add_argument(
        "--manifest", required=True, help="Frozen probe-corpus manifest JSON."
    )
    corpus_audit.add_argument(
        "--output", "-o", help="Write the source-group audit to this JSON file."
    )

    corpus_check = drift_sub.add_parser(
        "corpus-check", help="Verify the frozen manifest, texts, and labels without scoring."
    )
    corpus_check.add_argument(
        "--manifest", required=True, help="Frozen probe-corpus manifest JSON."
    )
    corpus_check.add_argument("--texts", required=True, help="Frozen corpus text JSONL.")
    corpus_check.add_argument("--holdback", required=True, help="Frozen holdback label JSONL.")

    paired_compare = drift_sub.add_parser(
        "paired-compare", help="Compare matched scores in two saved probe runs."
    )
    paired_compare.add_argument("reference", help="Reference probe run JSON.")
    paired_compare.add_argument("current", help="Current probe run JSON.")
    paired_compare.add_argument(
        "--manifest", required=True, help="Frozen probe-corpus manifest JSON."
    )
    paired_compare.add_argument(
        "--slice",
        action="append",
        required=True,
        dest="slices",
        metavar="NAME",
        help="Select a corpus slice. Repeat for the planned comparison family.",
    )
    paired_compare.add_argument(
        "--assignment-budget",
        type=int,
        default=999,
        help="Maximum source-group assignments per slice (default: 999).",
    )
    paired_compare.add_argument(
        "--seed", type=int, default=0, help="Seed for sampled assignments (default: 0)."
    )
    paired_compare.add_argument(
        "--output", "-o", help="Write the paired diagnostic to this JSON file."
    )

    paired_verify = drift_sub.add_parser(
        "paired-verify", help="Replay a saved paired diagnostic and report differences."
    )
    paired_verify.add_argument("diagnostic", help="Saved paired diagnostic JSON.")
    paired_verify.add_argument("reference", help="Recorded reference probe run JSON.")
    paired_verify.add_argument("current", help="Recorded current probe run JSON.")
    paired_verify.add_argument(
        "--manifest", required=True, help="Recorded frozen probe-corpus manifest JSON."
    )

    drift_run = drift_sub.add_parser(
        "run",
        help="Run one U3 probe run over the frozen probe corpus.",
    )
    drift_run.add_argument(
        "--manifest",
        required=True,
        help="Path to the frozen probe-corpus manifest JSON.",
    )
    drift_run.add_argument(
        "--texts",
        required=True,
        help="Path to the corpus JSONL file (item_id -> text).",
    )
    drift_run.add_argument(
        "--holdback",
        required=True,
        help="Holdback label JSONL. The runner joins labels to observations after scoring.",
    )
    drift_run.add_argument(
        "--scope",
        choices=["full", "monthly-attacked", "monthly-current-generator", "event-driven"],
        default="full",
        help="Run scope (default: full). Monthly scopes score only their slices.",
    )
    drift_run.add_argument(
        "--detector-id",
        default=BuiltinHeuristicDetector.detector_id,
        help="Detector to score with (default: %(default)s).",
    )
    drift_run.add_argument(
        "--detector-version",
        help="Expected detector version; fails if it does not match the detector.",
    )
    drift_run.add_argument(
        "--runs-dir",
        help="Run-history directory (default: ~/.cache/textforensics/probe-runs/<corpus version>).",
    )
    drift_run.add_argument(
        "--registry",
        help="U1 validation registry path (defaults to the source checkout's registry when present).",
    )
    drift_run.add_argument(
        "--output",
        "-o",
        help="Also write the run manifest to this JSON file.",
    )
    drift_run.add_argument(
        "--allow-remote",
        action="store_true",
        help="Allow remote detector adapters to run (off by default; core is local-first).",
    )
    drift_run.add_argument(
        "--dry-run",
        action="store_true",
        help="Compute and report only; do not save the run or apply demotions.",
    )
    drift_run.add_argument(
        "--fail-on-tier1",
        action="store_true",
        help="Exit 1 when a Tier-1 alert fires (for scheduled runs).",
    )

    drift_status = drift_sub.add_parser(
        "status",
        help="Show U3 longitudinal status for a detector.",
    )
    drift_status.add_argument("--detector-id", required=True, help="Detector ID.")
    drift_status.add_argument(
        "--as-of",
        metavar="UTC_TIMESTAMP",
        help="Include only probe runs timestamped on or before this UTC instant.",
    )
    drift_status.add_argument(
        "--detector-version",
        help="Detector version (default: the latest run's version for the detector).",
    )
    drift_status.add_argument(
        "--runs-dir",
        help="Run-history directory (default: all corpus histories under the probe-run cache).",
    )
    drift_status.add_argument(
        "--registry",
        help="U1 validation registry path. Supply the archived registry for historical demotions.",
    )

    provenance = sub.add_parser("provenance", help="Collect local revision evidence.")
    provenance_sub = provenance.add_subparsers(dest="provenance_command", required=True)
    git_history = provenance_sub.add_parser(
        "git-history", help="Collect first-parent file history from a local Git checkout."
    )
    git_history.add_argument("path", type=Path, help="File path relative to the repository root.")
    git_history.add_argument(
        "--repository", type=Path, default=Path("."), help="Local Git checkout."
    )
    git_history.add_argument(
        "--revision", default="HEAD", help="Commit, tag, or branch to start from."
    )
    git_history.add_argument(
        "--limit", type=int, default=100, help="Maximum path changes to retain."
    )
    docx_revisions = provenance_sub.add_parser(
        "docx-revisions", help="Collect retained tracked revision metadata from a local DOCX file."
    )
    docx_revisions.add_argument("path", type=Path, help="Local DOCX file.")
    process_report = provenance_sub.add_parser(
        "report", help="Combine saved local revision reports into portable JSON."
    )
    process_report.add_argument(
        "sources", nargs="+", type=Path, help="Saved Git file history or DOCX revisions exports."
    )

    cap = sub.add_parser(
        "capability",
        help="Inspect detector capability claims in the capability ledger.",
    )
    cap_sub = cap.add_subparsers(dest="capability_command", required=True)

    cap_list = cap_sub.add_parser("list", help="List all registered capabilities.")
    cap_list.add_argument("--detector", help="Filter by detector ID.")

    cap_check = cap_sub.add_parser(
        "check",
        help="Check whether a capability claim is validated.",
    )
    cap_check.add_argument("detector", help="Detector ID.")
    cap_check.add_argument("capability", help="Capability name.")

    cap_export = cap_sub.add_parser(
        "export",
        help="Export the capability ledger as JSON.",
    )
    cap_export.add_argument(
        "--output",
        "-o",
        help="Path to write JSON (default: stdout).",
    )

    cap_register = cap_sub.add_parser(
        "register",
        help="Register a capability claim in the ledger.",
    )
    cap_register.add_argument("detector", help="Detector ID.")
    cap_register.add_argument("capability", help="Capability name (e.g., language_coverage.en).")
    cap_register.add_argument(
        "tier",
        choices=["validated", "tool_backed", "readable"],
        help="Evidence tier: validated, tool_backed, or readable.",
    )
    cap_register.add_argument("artifact", help="Evidence artifact path or run ID.")
    cap_register.add_argument(
        "--label",
        choices=["reported", "calculated", "proposed", "executed"],
        default="calculated",
        help="Evidence label (default: calculated).",
    )
    cap_register.add_argument("--detail", help="Optional detail about the evidence.")
    cap_register.add_argument("--valid-until", help="Optional expiration date (ISO format).")

    cap_policy = cap_sub.add_parser(
        "policy",
        help="Evaluate capability ledger policies for a detector.",
    )
    cap_policy.add_argument("detector", help="Detector ID to check policies for.")
    cap_policy.add_argument(
        "--policy",
        "-p",
        default="production",
        choices=["production", "report", "calibration", "minimum"],
        help="Policy bundle (default: production).",
    )
    cap_policy.add_argument("--json", "-j", action="store_true", help="Output as JSON.")
    for command in (cap_list, cap_check, cap_export, cap_register, cap_policy):
        command.add_argument(
            "--ledger", help="Path to the capability ledger (default: ./capability_ledger.json)."
        )

    build_info_cmd = sub.add_parser(
        "build-info",
        help="Display embedded build identity information (source commit, dependencies hash, contract info).",
    )
    build_info_cmd.add_argument(
        "--verify",
        action="store_true",
        help="Verify build identity against expected values.",
    )
    build_info_cmd.add_argument(
        "--expected-commit",
        default=None,
        help="Expected source commit hash for verification.",
    )

    # Enterprise policy commands
    policy_cmd = sub.add_parser(
        "policy",
        help="Enterprise policy management with revision-floor enforcement.",
    )
    policy_sub = policy_cmd.add_subparsers(dest="policy_command", required=True)

    policy_load = policy_sub.add_parser(
        "load",
        help="Load and validate an enterprise policy file.",
    )
    policy_load.add_argument(
        "file",
        help="Path to the enterprise policy JSON file.",
    )
    policy_load.add_argument(
        "--state-path",
        help="Path to the encrypted policy state file.",
    )
    policy_load.add_argument(
        "--key-path",
        help="Path to the Fernet key file.",
    )
    policy_load.add_argument(
        "--no-advance",
        action="store_true",
        help="Validate the policy but do not advance the revision floor.",
    )

    policy_check = policy_sub.add_parser(
        "check",
        help="Check the current policy against the revision floor.",
    )
    policy_check.add_argument(
        "file",
        nargs="?",
        help="Path to the enterprise policy JSON file (optional).",
    )
    policy_check.add_argument(
        "--state-path",
        help="Path to the encrypted policy state file.",
    )
    policy_check.add_argument(
        "--key-path",
        help="Path to the Fernet key file.",
    )

    policy_advance = policy_sub.add_parser(
        "advance",
        help="Advance the revision floor to the given policy.",
    )
    policy_advance.add_argument(
        "file",
        help="Path to the enterprise policy JSON file.",
    )
    policy_advance.add_argument(
        "--state-path",
        help="Path to the encrypted policy state file.",
    )
    policy_advance.add_argument(
        "--key-path",
        help="Path to the Fernet key file.",
    )

    policy_export = policy_sub.add_parser(
        "export",
        help="Export the current policy state.",
    )
    policy_export.add_argument(
        "--state-path",
        help="Path to the encrypted policy state file.",
    )
    policy_export.add_argument(
        "--key-path",
        help="Path to the Fernet key file.",
    )
    policy_export.add_argument(
        "--policy-file",
        help="Path to the enterprise policy JSON file.",
    )

    # Audit anchor subcommands are handled via the existing "audit" parser
    # (optional anchor_command positional for backward compatibility).

    # --- Emergency stop commands ---
    emergency = sub.add_parser(
        "emergency",
        help="Manage the out-of-band emergency stop sentinel.",
    )
    emergency_sub = emergency.add_subparsers(dest="emergency_command", required=True)

    emergency_status = emergency_sub.add_parser(
        "status",
        help="Check the current emergency stop status.",
    )
    emergency_status.add_argument(
        "--path",
        help="Override the sentinel path (defaults to $TEXTFORENSICS_EMERGENCY_STOP).",
    )

    emergency_activate = emergency_sub.add_parser(
        "activate",
        help="Activate the emergency stop by creating the sentinel file.",
    )
    emergency_activate.add_argument(
        "--path",
        help="Override the sentinel path (defaults to $TEXTFORENSICS_EMERGENCY_STOP).",
    )

    emergency_deactivate = emergency_sub.add_parser(
        "deactivate",
        help="Deactivate the emergency stop by removing the sentinel file.",
    )
    emergency_deactivate.add_argument(
        "--path",
        help="Override the sentinel path (defaults to $TEXTFORENSICS_EMERGENCY_STOP).",
    )

    for command in (report, case_export, case_verify):
        command.add_argument(
            "--evidence-config",
            metavar="TOML",
            help="Use a local registry, artifact directory and per-record splits from this file.",
        )
        command.add_argument(
            "--evidence-registry", metavar="FILE", help="Local validation evidence registry."
        )
        command.add_argument(
            "--evidence-root", metavar="DIR", help="Verify the registry's referenced files here."
        )
        command.add_argument(
            "--evidence-split",
            nargs=2,
            metavar=("FIT", "EVALUATION"),
            help="Compute the split proof from these two JSONL files.",
        )
    for command in (report, case_export):
        command.add_argument(
            "--validation-registry",
            metavar="FILE",
            help="Use a U1 validation registry to derive a v3 Trust Map.",
        )
        command.add_argument(
            "--validation-detector",
            metavar="ID",
            help="Select the detector assessed against the validation registry when more than one can run.",
        )
        command.add_argument(
            "--longitudinal-evidence",
            metavar="FILE",
            help="Include a matching probe summary in the v3 Trust Map.",
        )
        command.add_argument(
            "--declared-conditions",
            metavar="FILE",
            help="JSON object describing the input language, domain or editing regime.",
        )
        command.add_argument(
            "--evidence-as-of",
            metavar="TIME",
            help="Assess registered evidence at this ISO-8601 time.",
        )
        command.add_argument(
            "--evidence-max-age-days",
            type=int,
            metavar="DAYS",
            help="Maximum age of a supporting evaluation.",
        )
        command.add_argument(
            "--evidence-fpr-ceiling",
            type=float,
            metavar="RATE",
            help="Maximum supported human false-positive upper bound.",
        )
    return parser


def _settings_with_overrides(
    base: Settings,
    *,
    host: str | None = None,
    port: int | None = None,
    allow_remote: bool | None = None,
    access_log: bool | None = None,
) -> Settings:
    return replace(
        base,
        host=host or base.host,
        port=port if port is not None else base.port,
        allow_remote=(allow_remote if allow_remote is not None else base.allow_remote),
        access_log=access_log if access_log is not None else base.access_log,
    )


def _load_capability_ledger(path: Path, *, use_legacy: bool) -> CapabilityLedger:
    """Read the selected ledger, including a previous installation's default on upgrade."""
    try:
        raw = path.read_bytes()
    except FileNotFoundError:
        if not use_legacy:
            return CapabilityLedger()
        legacy = Path(__file__).resolve().parents[2] / "capability_ledger.json"
        if legacy == path:
            return CapabilityLedger()
        try:
            raw = legacy.read_bytes()
        except FileNotFoundError:
            return CapabilityLedger()
        print(
            f"Reading earlier capability ledger {legacy}. New registrations go to {path}.",
            file=sys.stderr,
        )
        path = legacy
    try:
        data = strict_json_loads(raw.decode("utf-8"))
        schema = "textforensics.capability-ledger/v1"
        if (
            not isinstance(data, dict)
            or data.get("schema", schema) != schema
            or (data and not isinstance(data.get("claims"), dict))
        ):
            raise ValueError("expected a v1 capability ledger with a claims object")
        return CapabilityLedger.from_dict(data)
    except (ValueError, KeyError, TypeError, AttributeError) as exc:
        raise ValueError(f"cannot load capability ledger {path}: {exc}") from exc


def _register_capability(args: argparse.Namespace, path: Path, ledger: CapabilityLedger) -> int:
    tier = EvidenceTier[args.tier.upper()]
    claim = CapabilityClaim(
        detector_id=args.detector,
        capability=args.capability,
        tier=tier,
        evidence=[
            EvidenceRef(
                label=EvidenceLabel[args.label.upper()],
                tier=tier,
                artifact=args.artifact,
                detail=args.detail,
            )
        ],
        valid_until=args.valid_until,
    )
    issues = ledger.register(claim)
    data = (json.dumps(ledger.to_dict(), indent=2, ensure_ascii=False) + "\n").encode("utf-8")
    atomic_write_bytes(path, data, preserve_mode=True)
    effective = ledger.get(args.detector, args.capability) is claim
    payload = {
        "detector_id": args.detector,
        "capability": args.capability,
        "tier": tier.value,
        "artifact": args.artifact,
        "registered": True,
        "issues": issues,
        "effective": effective,
    }
    _write_json(None, payload)
    print(f"Registered: {args.detector}/{args.capability} ({tier.value})", file=sys.stderr)
    if issues or not effective:
        detail = (
            "; ".join(issues)
            if issues
            else ("claim is not currently effective (expired or missing executed evidence)")
        )
        print(
            f"warning: registered claim {args.detector}/{args.capability} "
            f"is not effective: {detail}",
            file=sys.stderr,
        )
    return EXIT_OK


def _run_capability(args: argparse.Namespace) -> int:
    path = Path(args.ledger or "capability_ledger.json").resolve()
    registering = args.capability_command == "register"
    with file_lock(path) if registering else nullcontext():
        try:
            ledger = _load_capability_ledger(path, use_legacy=args.ledger is None)
        except ValueError as exc:
            print(f"error: {exc}", file=sys.stderr)
            return EXIT_ERROR
        if registering:
            return _register_capability(args, path, ledger)

    if args.capability_command == "list":
        claims = ledger.to_dict()["claims"]
        if args.detector:
            claims = {args.detector: claims.get(args.detector, [])}
        _write_json(None, claims)
    elif args.capability_command == "check":
        claim = ledger.enforce(args.detector, args.capability)
        validated = claim.tier == EvidenceTier.VALIDATED
        payload = {
            "detector_id": args.detector,
            "capability": args.capability,
            "tier": claim.tier.value,
            "validated": validated,
            "evidence": [
                {
                    "label": e.label.value,
                    "tier": e.tier.value,
                    "artifact": e.artifact,
                    "detail": e.detail,
                }
                for e in claim.evidence
            ],
            "valid_until": claim.valid_until,
        }
        _write_json(None, payload)
        if not validated:
            print(
                f"warning: {args.detector}/{args.capability} is {claim.tier.value}, not VALIDATED.",
                file=sys.stderr,
            )
    elif args.capability_command == "export":
        _write_json(args.output, ledger.to_dict())
    elif args.capability_command == "policy":
        policy_map = {
            "production": create_production_policy,
            "report": create_report_generation_policy,
            "calibration": create_calibration_policy,
            "minimum": create_minimum_viable_policy,
        }
        if args.policy not in policy_map:  # pragma: no cover - argparse choices= guards this
            print(
                f"error: unknown policy '{args.policy}'. Use one of: {', '.join(policy_map)}",
                file=sys.stderr,
            )
            return EXIT_ERROR
        engine = policy_map[args.policy]()
        results = engine.evaluate(ledger, args.detector)
        all_passed = all(result.passed for result in results)
        if args.json:
            _write_json(None, [result.to_dict() for result in results])
        else:
            print(f"Policy evaluation: {args.policy} for {args.detector}")
            for result in results:
                status = "PASS" if result.passed else result.rule_id.upper()
                print(f"  [{status}] {result.message}")
                for missing in result.missing_claims:
                    print(f"    MISSING: {missing}")
                for gap in result.evidence_gaps:
                    print(f"    GAP: {gap}")
        return EXIT_OK if all_passed else EXIT_INCOMPLETE
    return EXIT_OK


def _pretty_mixed_origin(report: dict[str, Any]) -> None:
    """Human-readable summary of a mixed-origin report (no raw text)."""
    print("TextForensics mixed-origin report")
    print("=" * 60)
    print(f"Verdict                {report['verdict']}")
    for reason in report["withheld_reasons"]:
        print(f"  withheld: {reason}")
    print(
        f"Collaboration type     {report['collaboration_type']} "
        f"(confidence {report['collaboration_confidence']})"
    )
    degree = report["degree_of_change"]
    print(f"Degree of change       {degree['tiers']} (estimate: none — uncalibrated)")
    operation = report["operation_hypothesis"]
    print(
        f"Operation hypothesis   {operation['operation']} "
        f"({operation['direction']}, confidence {operation['confidence']})"
    )
    for item in operation["evidence"]:
        print(f"  evidence: {item}")
    counts = {"ai-consistent": 0, "human-consistent": 0, "insufficient": 0}
    for segment in report["segments"]:
        counts[segment["evidence"]] += 1
    print(
        f"Segments               {len(report['segments'])} total: "
        f"{counts['ai-consistent']} AI-consistent, "
        f"{counts['human-consistent']} human-consistent, "
        f"{counts['insufficient']} insufficient"
    )
    print(f"Input hash             {report['input']['content_hash']}")
    print("Limitations")
    for item in report["limitations"]:
        print(f"  - {item}")


def _mixed_origin(args: argparse.Namespace, settings: Settings) -> int:
    """Build a U4 mixed-origin report (``tf mixed-origin``).

    Exit codes: 0 when a verdict (human/ai) is given; 1 when the
    verdict is withheld (analysis complete, evidence insufficient);
    3 on input or configuration errors (raised ValueError/OSError
    are converted by ``main``).
    """
    from .mixed_origin import build_mixed_origin_report

    repo_root = Path(__file__).resolve().parent.parent.parent
    registry_path = args.registry or str(repo_root / "docs" / "validation" / "registry.json")
    has_registry = args.registry or Path(registry_path).exists()
    _check_output_path(
        args.out, args.file, registry_path if has_registry else None, label="mixed-origin"
    )
    text = prepare_analysis_text(
        _read_text(args.file, settings, text=args.text, preserve_newlines=True),
        args.analysis_profile,
    )
    slice_ids = tuple(args.segment_slice) if args.segment_slice else None
    registry = None
    from .validation import load_validation_registry

    if args.registry:
        # An explicitly given registry must load; a missing or
        # invalid file is a configuration error, not silent
        # no-coverage.
        registry = load_validation_registry(registry_path)
    elif has_registry:
        try:
            registry = load_validation_registry(registry_path)
        except (ValueError, OSError) as exc:
            print(
                f"warning: could not load validation registry ({exc}); "
                "treating the regime as uncovered, verdict withheld.",
                file=sys.stderr,
            )
    else:
        print(
            "warning: no validation registry found at "
            f"{registry_path}; treating the regime as uncovered, "
            "verdict withheld.",
            file=sys.stderr,
        )

    findings = None
    document_analysis = None
    if not args.no_adversarial:
        from .adversarial import AdversarialDetector

        findings = AdversarialDetector().analyze(text).findings
        document_analysis = analyze_text(text)

    report = build_mixed_origin_report(
        text,
        language=args.language,
        domain=args.domain,
        validation_registry=registry,
        segment_slice_ids=slice_ids,
        adversarial_findings=findings,
        document_analysis=document_analysis,
    )
    if args.out:
        _write_json(args.out, report)
    elif args.json:
        _write_json(None, report)
    else:
        _pretty_mixed_origin(report)
    return EXIT_OK if report["verdict"] in ("human", "ai") else EXIT_DOWNGRADED


def _render_saved_report(args: argparse.Namespace) -> int:
    from ._report_render import load_saved_bundle, render_html_report

    analysis_options = (
        args.file,
        args.text,
        args.ledger,
        args.fixed_timestamp,
        args.remote_detector,
        args.analysis_profile,
        args.evidence_config,
        args.validation_registry,
        args.validation_detector,
        args.longitudinal_evidence,
        args.evidence_registry,
        args.evidence_root,
        args.evidence_split,
        args.evidence_as_of,
        args.evidence_max_age_days,
        args.evidence_fpr_ceiling,
        args.declared_conditions,
    )
    if (
        args.rich
        or args.compact
        or args.deterministic
        or any(option is not None for option in analysis_options)
    ):
        raise ValueError("For a saved bundle, use --from-bundle PATH [--html] [-o PATH].")
    source = Path(args.from_bundle)
    if args.output is not None and Path(args.output).resolve() == source.resolve():
        raise ValueError("Choose a different output path for the HTML report.")
    _write_rendered(args.output, render_html_report(load_saved_bundle(source)))
    return EXIT_OK


def _drift_observatory(corpus_path: str | None, *, output: str | None = None) -> DriftObservatory:
    if corpus_path is not None:
        _check_output_path(output, corpus_path, label="drift")
        return DriftObservatory(corpus_path=corpus_path)
    resource = files("textforensics").joinpath("data", "drift_corpus.json")
    with as_file(resource) as packaged_path:
        _check_output_path(output, packaged_path, label="drift")
        return DriftObservatory(corpus_path=packaged_path)


def _check_drift_history_output(output: str, runs_dir: str, *, dry_run: bool = False) -> None:
    """Check the optional probe export destination before scoring.

    Args:
        output: The requested JSON file or stream.
        runs_dir: Directory reserved for saved run manifests.
        dry_run: Whether scoring will leave the history directory absent.

    Raises:
        ValueError: The export would use a reserved path or directory.
        OSError: The destination or its parent could not be inspected.
    """
    from stat import S_ISDIR

    from .probe_runs import RUN_HISTORY_GLOB

    history = Path(runs_dir).resolve()
    requested = Path(output)
    destination = requested.resolve()
    if destination == history or destination in history.parents:
        raise ValueError(f"Drift output path {destination} is reserved as a run-history directory.")
    if (
        (requested.parent.resolve() == history and requested.match(RUN_HISTORY_GLOB))
        or (destination.parent == history and destination.match(RUN_HISTORY_GLOB))
        or any(path.resolve() == destination for path in history.glob(RUN_HISTORY_GLOB))
    ):
        raise ValueError("Choose a drift output path outside the run-history manifest namespace.")

    try:
        mode = destination.stat().st_mode
    except FileNotFoundError:
        pass
    else:
        if S_ISDIR(mode):
            raise ValueError(f"Drift output path {destination} is a directory.")
        return

    parent = destination.parent
    try:
        parent_mode = parent.stat().st_mode
    except FileNotFoundError:
        if not dry_run and (parent == history or parent in history.parents):
            return
        raise
    if not S_ISDIR(parent_mode):
        raise ValueError(f"Drift output parent {parent} must be a directory.")


def _drift_registry_path(configured: str | None) -> Path | None:
    if configured:
        return Path(configured)
    source = _source_root()
    if source is None:
        return None
    registry = source / "docs" / "validation" / "registry.json"
    return registry if registry.is_file() else None


def _read_frozen_probe_manifest(path: str) -> tuple[dict[str, Any], ProbeCorpusManifest, str]:
    """Read a frozen manifest and fingerprint the exact bytes parsed.

    Args:
        path: Frozen probe-corpus manifest JSON.

    Returns:
        Original mapping, parsed manifest, and file SHA-256 digest.

    Raises:
        OSError: The manifest could not be read.
        ValueError: The JSON or manifest fields are malformed.
    """
    from . import probe_corpus

    manifest_bytes = Path(path).read_bytes()
    manifest = json.loads(manifest_bytes.decode("utf-8"))
    try:
        parsed = probe_corpus.ProbeCorpusManifest.from_dict(manifest)
    except (KeyError, TypeError) as exc:
        raise ValueError(f"invalid probe corpus manifest: {exc}") from exc
    return manifest, parsed, hashlib.sha256(manifest_bytes).hexdigest()


def _drift_corpus_audit(args: argparse.Namespace) -> int:
    """Verify and summarize frozen source-group assignments.

    Args:
        args: Corpus audit command arguments.

    Returns:
        Success exit status once the audit has been written.

    Raises:
        OSError: An input or output file could not be accessed.
        ValueError: The manifest is invalid or the output would overwrite it.
    """
    from .probe_corpus import audit_source_groups

    _check_output_path(args.output, args.manifest, label="corpus audit")
    _, manifest, digest = _read_frozen_probe_manifest(args.manifest)
    summary = audit_source_groups(manifest)
    summary["corpus_manifest_sha256"] = digest
    _write_json(args.output, summary)
    return EXIT_OK


def _drift_corpus_check(args: argparse.Namespace) -> int:
    """Verify the complete frozen probe input before starting a run.

    Args:
        args: Paths to the frozen manifest, corpus texts, and holdback labels.

    Returns:
        Success after reporting the verified corpus. The command creates
        no run, history, or registry records.

    Raises:
        OSError: An input file could not be read.
        ValueError: The manifest is malformed or an input fails verification.
    """
    from .probe_corpus import verify_corpus_files

    _, manifest, _ = _read_frozen_probe_manifest(args.manifest)
    problems = verify_corpus_files(Path(args.texts), Path(args.holdback), manifest)
    if problems:
        raise ValueError("probe corpus verification failed:\n  - " + "\n  - ".join(problems))
    print(f"Verified probe corpus {manifest.version} ({len(manifest.items)} items).")
    print(f"Corpus fingerprint: {manifest.items_sha256}")
    return EXIT_OK


def _read_hashed_json(path: str) -> tuple[Any, str]:
    """Read a saved JSON artifact and hash the exact parsed bytes.

    Args:
        path: UTF-8 JSON artifact file.

    Returns:
        Decoded JSON value and the file's SHA-256 digest.

    Raises:
        OSError: The file could not be read.
        ValueError: The input is malformed.
    """
    data = Path(path).read_bytes()
    return strict_json_loads(data.decode("utf-8")), hashlib.sha256(data).hexdigest()


def _drift_paired_compare(args: argparse.Namespace) -> int:
    """Compute a paired diagnostic from saved run and corpus manifests.

    Args:
        args: Input paths, slices, randomization options, and output path.

    Returns:
        Success after reporting a comparison, or incomplete if every
        selected slice is unavailable.

    Raises:
        OSError: An input or output file could not be accessed.
        ValueError: An input is invalid or the output would overwrite it.
    """
    from .paired_probe import compare_saved_probe_runs

    _check_output_path(
        args.output, args.reference, args.current, args.manifest, label="paired comparison"
    )
    _, manifest, manifest_digest = _read_frozen_probe_manifest(args.manifest)
    reference, reference_digest = _read_hashed_json(args.reference)
    current, current_digest = _read_hashed_json(args.current)
    report = compare_saved_probe_runs(
        manifest,
        reference,
        current,
        manifest_sha256=manifest_digest,
        slices=args.slices,
        assignment_budget=args.assignment_budget,
        seed=args.seed,
    )
    report["reference_run_sha256"] = reference_digest
    report["current_run_sha256"] = current_digest
    _write_json(args.output, report)
    return EXIT_OK if report["status"] == "ok" else EXIT_INCOMPLETE


def _drift_paired_verify(args: argparse.Namespace) -> int:
    """Replay an archived paired diagnostic and write its verification result.

    Args:
        args: Diagnostic, reference run, current run, and manifest paths.

    Returns:
        Success for a reproduced diagnostic, or incomplete for differences.

    Raises:
        OSError: An input file could not be read.
        ValueError: A report or replay input is malformed.
    """
    from .paired_probe import verify_saved_probe_diagnostic

    diagnostic, diagnostic_digest = _read_hashed_json(args.diagnostic)
    _, manifest, manifest_digest = _read_frozen_probe_manifest(args.manifest)
    reference, reference_digest = _read_hashed_json(args.reference)
    current, current_digest = _read_hashed_json(args.current)
    differences = verify_saved_probe_diagnostic(
        diagnostic,
        manifest,
        reference,
        current,
        manifest_sha256=manifest_digest,
        reference_run_sha256=reference_digest,
        current_run_sha256=current_digest,
    )
    _write_json(
        None,
        {
            "verified": not differences,
            "diagnostic_sha256": diagnostic_digest,
            "different_fields": differences,
        },
    )
    return EXIT_INCOMPLETE if differences else EXIT_OK


def _drift_run(args: argparse.Namespace) -> int:
    """Score the selected cohort and report the resulting drift checks.

    Args:
        args: Frozen input paths, detector selection, run scope, registry,
            publication settings, and optional output path.

    Returns:
        The CLI status for completion, a requested Tier-1 gate failure,
        an unavailable corpus module, or an input verification error.

    Raises:
        OSError: An input or output file could not be accessed.
        ValueError: A path or run input is invalid.
        RuntimeError: The run could not complete.
    """
    try:
        from . import probe_corpus
    except ImportError:
        print(
            "error: the probe-corpus module (textforensics.probe_corpus) "
            "is not available — the frozen probe corpus could not be "
            "imported.",
            file=sys.stderr,
        )
        return EXIT_INCOMPLETE

    registry_path = _drift_registry_path(args.registry)
    _check_output_path(
        args.output, args.manifest, args.texts, args.holdback, registry_path, label="drift"
    )
    manifest, parsed, corpus_manifest_sha256 = _read_frozen_probe_manifest(args.manifest)
    problems = probe_corpus.verify_corpus_files(Path(args.texts), Path(args.holdback), parsed)
    if problems:
        print("error: probe corpus verification failed:", file=sys.stderr)
        for problem in problems:
            print(f"  - {problem}", file=sys.stderr)
        return EXIT_ERROR

    from .detectors import discover_detector_registry
    from .probe_runs import (
        default_probe_runs_dir,
        load_run_history,
        perform_probe_run,
        summarize_longitudinal,
    )

    runs_dir = args.runs_dir or str(default_probe_runs_dir(corpus_version=parsed.version))
    if args.output:
        _check_drift_history_output(args.output, runs_dir, dry_run=args.dry_run)

    registry = discover_detector_registry()
    detector = registry.detectors.get(args.detector_id)
    if detector is None:
        print(
            f"error: unknown detector {args.detector_id!r}; "
            f"known detectors: {sorted(registry.detectors)}",
            file=sys.stderr,
        )
        return EXIT_ERROR
    if args.detector_version is not None and args.detector_version != detector.detector_version:
        print(
            f"error: detector {args.detector_id} is version "
            f"{detector.detector_version}, not {args.detector_version!r}.",
            file=sys.stderr,
        )
        return EXIT_ERROR

    run = perform_probe_run(
        manifest=manifest,
        texts=probe_corpus.load_corpus_texts(
            Path(args.texts), expected_sha256=parsed.corpus_file_sha256
        ),
        holdback_loader=lambda: probe_corpus.load_holdback(
            Path(args.holdback), expected_sha256=parsed.holdback_sha256
        ),
        detector=detector,
        scope=args.scope,
        runs_dir=runs_dir,
        registry_path=registry_path,
        corpus_manifest_sha256=corpus_manifest_sha256,
        dry_run=bool(args.dry_run),
        allow_remote=bool(args.allow_remote),
    )
    manifest_path = f"{runs_dir}/run-{run['run_id']}.json"
    if args.output:
        try:
            _write_json(args.output, run)
        except OSError:
            if not args.dry_run:
                print(f"Probe run saved at {manifest_path}", file=sys.stderr)
            raise

    history = load_run_history(runs_dir)
    summary = summarize_longitudinal(
        history,
        detector_id=run["detector_id"],
        detector_version=run["detector_version"],
        corpus_fingerprint=run["corpus_fingerprint"],
    )
    tier1 = [a for a in run["alerts"] if a["tier"] == 1]
    tier2 = [a for a in run["alerts"] if a["tier"] == 2]
    tier3 = [a for a in run["alerts"] if a["tier"] == 3]
    print(
        f"Probe run {run['run_id']} ({run['scope']}, {run['detector_id']} {run['detector_version']})"
    )
    print(
        f"  baseline: {'yes' if run['is_baseline'] else 'no'}"
        f"{' (rebaselined from ' + run['rebaselined_from'] + ')' if run.get('rebaselined_from') else ''}"
    )
    print(f"  alerts: {len(tier1)} Tier-1, {len(tier2)} Tier-2, {len(tier3)} Tier-3")
    for alert in run["alerts"]:
        print(f"  - Tier {alert['tier']} {alert['rule']} on {alert['slice']}: {alert['detail']}")
    if run["demotions_applied"]:
        print(f"  demotions applied: {run['demotions_applied'].get('demoted_record_ids')}")
    if run["demotions_cleared"]:
        print(f"  demotions cleared: {run['demotions_cleared'].get('cleared_record_ids')}")
    print(
        f"  longitudinal: {summary['consecutive_clean_full_runs']} consecutive clean full run(s)"
        f" (temporal support needs {summary['clean_full_runs_needed_for_temporal_support']})"
    )
    if summary["watch"]:
        print(f"  active watch: {summary['watch']['run_id']}")
    if not args.dry_run:
        print(f"  manifest: {manifest_path}")
    elif args.output:
        print(f"  dry run preview: {args.output}")
    else:
        print("  dry run: preview only.")
    if tier1 and args.fail_on_tier1:
        return EXIT_DOWNGRADED
    return EXIT_OK


def _drift_status(args: argparse.Namespace) -> int:
    """Report longitudinal history and the applicable registry snapshot.

    Args:
        args: Parsed drift status options, including the detector and any
            history cutoff or caller-supplied registry path.

    Returns:
        CLI exit status after writing the JSON summary and display output.

    Raises:
        OSError: History or the registry could not be read.
        ValueError: The cutoff, registry, or a saved run is invalid.
    """
    from datetime import UTC, datetime

    from .probe_runs import (
        _parse_run_at_utc,
        _run_at_sort_key,
        _scan_run_history,
        default_probe_runs_dir,
        has_u3_demotion,
        load_run_history,
        summarize_longitudinal,
    )
    from .validation import ValidationRegistry, effective_status

    runs_dir = args.runs_dir
    history: list[dict] = []
    if runs_dir is not None:
        history = load_run_history(runs_dir)
    else:
        # Search the default run-history dirs for every corpus version
        # present under the cache root.
        cache_root = default_probe_runs_dir(corpus_version="1.0.0").parent
        with _scan_run_history(cache_root) as entries:
            version_dirs = sorted(cache_root / entry.name for entry in entries if entry.is_dir())
        for version_dir in version_dirs:
            history.extend(load_run_history(version_dir))
    as_of = _parse_run_at_utc(args.as_of) if args.as_of is not None else None
    detector_runs = [
        run
        for run in history
        if run.get("detector_id") == args.detector_id
        and (as_of is None or _run_at_sort_key(run) <= as_of)
    ]
    detector_runs.sort(key=_run_at_sort_key)
    assessment: dict[str, Any] = {}
    if as_of is not None:
        assessment = {
            "assessed_at_utc": as_of.isoformat(),
            "demotion_registry": {"status": "unavailable"},
        }
    if not detector_runs:
        payload = {
            **assessment,
            "detector_id": args.detector_id,
            "status": "no_runs",
            "consecutive_clean_full_runs": 0,
            "temporal_support": False,
            "watch": None,
            "demotions": [],
        }
        _write_json(None, payload)
        print(f"No probe runs recorded for detector {args.detector_id!r}.", file=sys.stderr)
        return EXIT_OK

    detector_version = args.detector_version or str(detector_runs[-1].get("detector_version"))
    corpus_fingerprint = str(detector_runs[-1].get("corpus_fingerprint"))
    summary = summarize_longitudinal(
        detector_runs,
        detector_id=args.detector_id,
        detector_version=detector_version,
        corpus_fingerprint=corpus_fingerprint,
    )
    demotions: list[dict] = []
    registry_path = _drift_registry_path(args.registry) if as_of is None or args.registry else None
    if registry_path is not None and registry_path.exists():
        registry = ValidationRegistry.load(registry_path)
        if as_of is not None:
            assessment["demotion_registry"] = {
                "status": "supplied_snapshot",
                "registry_id": registry.registry_id,
            }
        now = as_of if as_of is not None else datetime.now(UTC)
        for record in registry.records:
            if record.detector_id != args.detector_id:
                continue
            if record.limits.demoted_by and has_u3_demotion(record.limits.demoted_by):
                demotions.append(
                    {
                        "record_id": record.record_id,
                        "demoted_by": record.limits.demoted_by,
                        "effective_status": effective_status(
                            record, detector_version=detector_version, now=now
                        ),
                    }
                )
    payload = {**summary, **assessment, "status": "ok", "demotions": demotions}
    _write_json(None, payload)
    # Human summary goes to stderr so stdout stays pure JSON.
    print(
        f"Detector {args.detector_id} {detector_version}: "
        f"{summary['consecutive_clean_full_runs']} consecutive clean full run(s), "
        f"temporal support: {'yes' if summary['temporal_support'] else 'no'}, "
        f"{summary['total_runs']} run(s) total, last run {summary['last_run_at_utc']}.",
        file=sys.stderr,
    )
    if summary["watch"]:
        print(f"Active watch from run {summary['watch']['run_id']}.", file=sys.stderr)
    if demotions:
        print(f"Active U3 demotions: {len(demotions)} record(s) stale.", file=sys.stderr)
    return EXIT_OK


def _run_drift(args: argparse.Namespace) -> int:
    if args.drift_command == "snapshot":
        observatory = _drift_observatory(args.corpus, output=args.output)
        snapshot = observatory.take_snapshot(
            allow_remote=bool(args.allow_remote),
            snapshot_id=args.snapshot_id,
            label=args.label,
        )
        _write_json(args.output, snapshot)
    elif args.drift_command == "run":
        return _drift_run(args)
    elif args.drift_command == "status":
        return _drift_status(args)
    elif args.drift_command == "corpus-audit":
        return _drift_corpus_audit(args)
    elif args.drift_command == "corpus-check":
        return _drift_corpus_check(args)
    elif args.drift_command == "paired-compare":
        return _drift_paired_compare(args)
    elif args.drift_command == "paired-verify":
        return _drift_paired_verify(args)
    else:
        _check_output_path(args.output, args.baseline, args.current, label="drift")
        observatory = _drift_observatory(args.corpus, output=args.output)
        baseline = DriftObservatory.read_snapshot_file(args.baseline)
        current = DriftObservatory.read_snapshot_file(args.current)
        report = observatory.compare_snapshots(baseline, current)
        if args.drift_command == "report" and args.rich:
            from .rich_output import print_drift_report

            _write_rich_or_json(args.output, report, lambda: print_drift_report(report))
        else:
            _write_json(args.output, report)
        if report["overall"]["status"] in DRIFT_INCOMPLETE_STATES:
            return EXIT_INCOMPLETE
    return EXIT_OK


def _check_output_path(output: str | None, *sources: str | Path | None, label: str) -> None:
    if not output or not any(sources):
        return
    destination = Path(output).resolve()
    if any(Path(source).resolve() == destination for source in sources if source):
        raise ValueError(f"Choose a {label} output path distinct from the input file.")


def _run_evaluate_threshold(args: argparse.Namespace) -> int:
    """Write a held-out threshold evaluation from a reproduced v2 selection.

    Args:
        args: Selection, original fit dataset, held-out dataset, and optional
            JSON destination from the CLI.

    Returns:
        The success exit code after the evaluation record is published.

    Raises:
        ValueError: The selection, split, or output destination is invalid.
        OSError: An input or output file cannot be accessed.
    """
    from .benchmark import _describe_overlap
    from .calibration import evaluate_threshold
    from .verify import verify_calibration

    _check_output_path(
        args.output, args.selection, args.fit_dataset, args.dataset, label="threshold evaluation"
    )
    selection = bounded_json_loads(Path(args.selection).read_bytes())
    verification = verify_calibration(selection, threshold_fit=args.fit_dataset)
    if not verification["valid"]:
        raise ValueError(
            "Could not reproduce threshold selection: " + "; ".join(verification["errors"])
        )

    proof = prove_disjointness(args.fit_dataset, args.dataset)
    if proof.status == "contaminated":
        overlap = _describe_overlap(proof.overlap_count, proof.group_overlap_count)
        raise DatasetFormatError(f"Fit and evaluation datasets share {overlap}.")
    if proof.status != "verified":
        raise DatasetFormatError(
            "Could not verify the fit/evaluation split: " + "; ".join(proof.errors)
        )
    fit_hash = selection["calibration_dataset_hash"]
    if proof.training_hash != fit_hash:
        raise DatasetFormatError(
            "Fit dataset changed between threshold replay and split verification."
        )

    result = evaluate_threshold(
        args.dataset,
        selection["threshold"],
        calibration_dataset_hash=fit_hash,
        disjointness_proof=proof,
    )
    _write_json(args.output, result.to_dict(result_version=2))
    return EXIT_OK


def _run_localize(args: argparse.Namespace, settings: Settings) -> int:
    subcommand = args.subcommand
    if subcommand is None:
        subcommand = "diff" if not args.file and args.file1 and args.file2 else "segments"

    if args.include_reference and subcommand != "anomalies":
        raise ValueError("--include-reference requires localize anomalies.")
    if subcommand != "boundaries" and (args.sentence_profile or args.analysis_profile):
        raise ValueError("Sentence and analysis profiles require localize boundaries.")
    if subcommand == "boundaries":
        if args.file2 or (args.file and args.file1):
            raise ValueError("Choose one input file for localize boundaries.")
        source = args.file or args.file1
        _check_output_path(args.output, source, label="boundary-map")
        result = build_sentence_boundary_map(
            _read_text(source, settings, preserve_newlines=True),
            sentence_profile=args.sentence_profile or UNICODE_SENTENCE_PROFILE,
            analysis_profile=args.analysis_profile,
        )
        _write_json(args.output, result, compact=True)
    elif subcommand == "diff":
        if not args.file1 or not args.file2:
            raise ValueError("diff requires file1 and file2 arguments")
        _check_output_path(args.output, args.file1, args.file2, label="localize")
        text1 = _read_file_text(args.file1, settings)
        text2 = _read_file_text(args.file2, settings)
        if not args.output and getattr(args, "rich", False):
            from .rich_output import HAS_RICH as _has_rich
            from .rich_output import print_diff

            if _has_rich:
                print_diff(text1, text2, style=args.style)
                return EXIT_OK
            print(
                "Warning: Rich is not installed. Install with: pip install textforensics[cli-rich]"
            )
        diff_text = visual_diff(text1, text2, style=args.style)
        if args.output:
            write_text_output(args.output, diff_text)
            print(args.output)
        else:
            print(diff_text)
    elif subcommand == "anomalies":
        # Use --file or positional file
        file_arg = args.file or args.file1
        if not file_arg:
            raise ValueError("anomalies requires --file or positional file argument")
        _check_output_path(args.output, file_arg, label="localize")
        text = _read_text(file_arg, settings)
        assessment = assess_segment_anomalies(
            text, threshold=args.threshold, sentences_per_segment=args.sentences
        )
        _write_json(
            args.output,
            assessment if args.include_reference else assessment["flagged_segments"],
        )
    elif subcommand == "segments":
        sentences = 4 if args.sentences is None else args.sentences
        if sentences < 1:
            raise ValueError("--sentences must be at least 1.")
        source = args.file or args.file1
        _check_output_path(args.output, source, label="localize")
        result = [
            segment_to_dict(row)
            for row in localize_text(_read_text(source, settings), sentences_per_segment=sentences)
        ]
        _write_json(args.output, result)
    else:
        raise ValueError(f"Unknown localize command: {subcommand}")
    return EXIT_OK


def _check_analysis_inputs(args: argparse.Namespace) -> None:
    _check_output_path(
        args.output,
        args.file,
        args.ledger,
        args.declared_conditions,
        args.validation_registry,
        args.longitudinal_evidence,
        args.evidence_config,
        args.evidence_registry,
        *(args.evidence_split or ()),
        label=args.command,
    )


def _run_report(args: argparse.Namespace, settings: Settings) -> int:
    if args.from_bundle is not None:
        return _render_saved_report(args)
    _check_analysis_inputs(args)
    text = _read_text(args.file, settings, text=args.text)
    policy = _policy_for_cli(args, settings)
    conditions = _read_declared_conditions(args.declared_conditions)
    evidence = _report_evidence_options(args, output=args.output)
    bundle = build_forensic_bundle(
        text,
        ledger_path=args.ledger,
        deterministic=args.deterministic,
        fixed_timestamp=args.fixed_timestamp,
        execution_policy=policy,
        analysis_profile=args.analysis_profile,
        declared_conditions=conditions,
        **evidence,
    )
    data = bundle.to_dict()
    if args.deterministic:
        data = _strip_runtime_ms(data)
    if args.html:
        from ._report_render import render_html_report

        _write_rendered(args.output, render_html_report(data))
    elif args.rich:
        from .rich_output import print_report_summary

        _write_rich_or_json(args.output, data, lambda: print_report_summary(bundle))
    else:
        _write_json(args.output, data, compact=args.compact)
    return EXIT_OK


def _policy_for_cli(args: argparse.Namespace, settings: Settings) -> ExecutionPolicy:
    """Build the execution policy for a CLI report/case command (IF-01).

    Local-only by default. ``--remote-detector`` lists the remote IDs
    explicitly consented for this run; an unknown ID raises
    :class:`ValueError` (reported by ``main()`` as an error).
    """
    ids = list(getattr(args, "remote_detector", None) or [])
    if not ids:
        return ExecutionPolicy.default_local_only(max_input_bytes=settings.max_input_bytes)
    policy = ExecutionPolicy.with_remote_consent(ids, max_input_bytes=settings.max_input_bytes)
    # Resolved at call time (not bound at import) so the canonical
    # registry is always consulted.
    from .detectors import discover_detector_registry

    available = {detector_id for detector_id in discover_detector_registry().detectors}
    return policy.resolve_against(available)


def _load_native_study_plan(
    path: str | None, registered_slice: list[str] | None
) -> dict[str, Any] | None:
    """Load a CLI study plan and check its optional family registration.

    Args:
        path: Plan file path supplied to the command.
        registered_slice: Optional registration path and exact slice ID.

    Returns:
        Decoded plan or ``None`` for manual settings.

    Raises:
        argparse.ArgumentError: A registration selector requires a plan file.
        ValueError: The plan or registered slice cannot be used.
        OSError: An input path could not be read.
    """
    if registered_slice is not None:
        if path is None:
            raise argparse.ArgumentError(None, "--registered-slice requires --study-plan.")
        from .native_study import load_registered_native_study_plan

        family, slice_id = registered_slice
        return load_registered_native_study_plan(family, slice_id, path)
    if path is None:
        return None
    plan = bounded_json_loads(Path(path).read_bytes())
    if not isinstance(plan, dict):
        raise ValueError("The study plan must be a JSON object.")
    return plan


def _run_assess_native(args: argparse.Namespace) -> int:
    """Produce a native assessment from a study plan or manual settings.

    Args:
        args: Parsed benchmark, split, policy, and output arguments.

    Returns:
        Success when the assessment passes, or the incomplete exit code.

    Raises:
        argparse.ArgumentError: Policy arguments are missing or conflict.
        ValueError: Inputs cannot be verified or output would replace an input.
        OSError: An input or output file could not be accessed.
    """
    from .native_assessment import (
        assess_native_operating_point,
        assess_native_operating_point_from_plan,
    )

    targets = {
        "human_fpr_ceiling": args.human_fpr_ceiling,
        "minimum_ai_recall": args.minimum_ai_recall,
        "minimum_decision_coverage": args.minimum_decision_coverage,
    }
    provided = {
        name: value
        for name, value in {
            **targets,
            "alpha": args.alpha,
            "family_slices": args.family_slices,
            "rerun_native": args.rerun_native,
        }.items()
        if value is not None
    }
    if args.study_plan is not None or args.registered_slice is not None:
        if provided:
            raise argparse.ArgumentError(
                None, "--study-plan cannot be combined with manual policy options."
            )
    else:
        missing = ["--" + name.replace("_", "-") for name in targets if name not in provided]
        if missing:
            raise argparse.ArgumentError(None, "assess-native requires " + ", ".join(missing))

    registration = args.registered_slice[0] if args.registered_slice else None
    if args.output is not None and Path(args.output).resolve() in {
        Path(path).resolve()
        for path in (args.benchmark, *args.native_split, args.study_plan, registration)
        if path is not None
    }:
        raise ValueError("Choose an assessment output path distinct from its input files.")
    plan = _load_native_study_plan(args.study_plan, args.registered_slice)
    benchmark = bounded_json_loads(Path(args.benchmark).read_bytes())
    split = (args.native_split[0], args.native_split[1])
    if plan is None:
        result = assess_native_operating_point(benchmark, split, **provided)
    else:
        result = assess_native_operating_point_from_plan(benchmark, split, plan)
    _write_json(args.output, result)
    return EXIT_OK if result["outcome"] == "passed" else EXIT_INCOMPLETE


def _run(args: argparse.Namespace, settings: Settings) -> int:
    # Emergency stop gate: checked at dispatch entry for all analysis
    # commands. The emergency management command bypasses this gate so
    # the sentinel can always be inspected/removed.
    if args.command != "emergency" and is_execution_stopped():
        print(
            "error: emergency stop is active. All analysis, report, "
            "audit, compare, benchmark, drift, and serve commands are blocked.",
            file=sys.stderr,
        )
        return EXIT_ERROR

    if args.command == "scan":
        result = analyze_text(_read_text(args.file, settings, text=args.text))
        if args.json or args.compact:
            data = result.to_dict()
            if hasattr(args, "deterministic") and args.deterministic:
                data = _strip_runtime_ms(data)
            _write_json(None, data, compact=args.compact)
        elif getattr(args, "rich", False):
            from .rich_output import HAS_RICH as _has_rich
            from .rich_output import print_scan_results

            if _has_rich:
                print_scan_results(result)
            else:
                print(
                    "Warning: Rich is not installed. Install with: pip install textforensics[cli-rich]"
                )
                print("Falling back to plain output.\n")
                _pretty_analysis(result)
        else:
            _pretty_analysis(result)

    elif args.command == "mixed-origin":
        return _mixed_origin(args, settings)

    elif args.command == "audit":
        anchor_command = getattr(args, "anchor_command", None)
        if anchor_command in ("export", "verify"):
            return _run_audit_anchor_command(args)
        result = audit_naturalness(_read_text(args.file, settings, text=args.text))
        _write_json(None, result)

    elif args.command == "localize":
        return _run_localize(args, settings)

    elif args.command == "compare":
        result = compare_texts(
            _read_file_text(args.before, settings),
            _read_file_text(args.after, settings),
        )
        if args.json:
            _write_json(None, result.to_dict())
        else:
            print(result)

    elif args.command == "snapshot":
        _write_json(None, snapshot_file(args.file, args.ledger))

    elif args.command == "verify-ledger":
        result = verify_ledger(args.ledger)
        _write_json(None, result)
        return EXIT_OK if result.get("valid") else EXIT_INCOMPLETE

    elif args.command == "calibrate":
        _check_output_path(args.output, args.dataset, label="calibration")
        artifact = calibrate_threshold_jsonl(
            args.dataset,
            target_fpr=args.target_fpr,
        )
        _write_json(args.output, artifact)

    elif args.command == "benchmark-native":
        registration = args.registered_slice[0] if args.registered_slice else None
        _check_output_path(
            args.output,
            args.dataset,
            args.development_dataset,
            args.study_plan,
            registration,
            label="benchmark",
        )
        plan = _load_native_study_plan(args.study_plan, args.registered_slice)
        result = benchmark_native_jsonl(
            args.dataset,
            analysis_profile=args.analysis_profile,
            development_path=args.development_dataset,
            pair_by=args.pair_by,
            study_plan=plan,
        )
        _write_json(args.output, result)
        if any(row["failed"] for row in result.get("benchmark", result)["counts"].values()):
            return EXIT_INCOMPLETE

    elif args.command == "assess-native":
        return _run_assess_native(args)

    elif args.command == "prepare-native-study-plan":
        from .native_study import prepare_native_study_plan

        _check_output_path(args.output, args.dataset, args.development_dataset, label="study plan")
        plan = prepare_native_study_plan(
            args.dataset,
            development_path=args.development_dataset,
            pair_by=args.pair_by,
            analysis_profile=args.analysis_profile,
            human_fpr_ceiling=args.human_fpr_ceiling,
            minimum_ai_recall=args.minimum_ai_recall,
            minimum_decision_coverage=args.minimum_decision_coverage,
            alpha=args.alpha,
            family_slices=args.family_slices,
            native_observations="reproduced" if args.rerun_native else "not_checked",
        )
        _write_json(args.output, plan)

    elif args.command == "check-native-study-feasibility":
        from .native_study import check_native_study_feasibility

        _check_output_path(args.output, args.study_plan, *args.native_split, label="feasibility")
        result = check_native_study_feasibility(args.study_plan, tuple(args.native_split))
        _write_json(args.output, result)
        return EXIT_OK if result["feasible"] else EXIT_INCOMPLETE

    elif args.command == "prepare-native-study-family":
        from .native_study import prepare_native_study_family

        _check_output_path(args.output, *(path for _, path in args.plan), label="study family")
        _write_json(args.output, prepare_native_study_family(args.plan))

    elif args.command == "check-native-study-family":
        from .native_study import check_native_study_family_plans

        result = check_native_study_family_plans(args.registration, args.plan or ())
        _write_json(None, result)
        return EXIT_OK if result["verified"] else EXIT_INCOMPLETE

    elif args.command == "verify-native-study-family":
        from .native_study import NativeStudySliceInputs, verify_native_study_family

        slices = (
            NativeStudySliceInputs(slice_id, plan, assessment, benchmark, (dev, evaluation))
            for slice_id, plan, assessment, benchmark, dev, evaluation in (args.slice or ())
        )
        result = verify_native_study_family(args.registration, slices)
        _write_json(None, result)
        return EXIT_OK if result["verified"] else EXIT_INCOMPLETE

    elif args.command == "verify-native-assessment":
        from .native_assessment import verify_native_evidence_record, verify_native_operating_point

        assessment, digest = _read_hashed_json(args.assessment)
        benchmark = bounded_json_loads(Path(args.benchmark).read_bytes())
        plan = None
        references: dict[str, Any] = {}
        if args.study_plan is not None:
            plan, plan_digest = _read_hashed_json(args.study_plan)
            if not isinstance(plan, dict):
                raise ValueError("The study plan must be a JSON object.")
            references["study_plan_sha256"] = plan_digest
        split = (args.native_split[0], args.native_split[1])
        if args.evidence_record is not None:
            path, slice_id = args.evidence_record
            record, record_digest = _read_hashed_json(path)
            differences = verify_native_evidence_record(
                record, assessment, benchmark, split, slice_id=slice_id, study_plan=plan
            )
            references.update(evidence_record_sha256=record_digest, slice_id=slice_id)
        else:
            differences = verify_native_operating_point(
                assessment, benchmark, split, study_plan=plan
            )
        _write_json(
            None,
            {
                "verified": not differences,
                "assessment_sha256": digest,
                "different_fields": differences,
                **references,
            },
        )
        return EXIT_INCOMPLETE if differences else EXIT_OK

    elif args.command == "benchmark":
        if args.calibration_dataset is not None:
            if args.threshold is not None:
                raise ValueError(
                    "--calibration-dataset cannot be combined with --threshold: "
                    "a fixed threshold needs no calibration dataset."
                )
            if args.calibration:
                # The artifact must describe exactly this dataset:
                # a fingerprint mismatch fails closed instead of
                # proving disjointness for the wrong corpus.
                calibration = load_calibration_artifact(args.calibration)
                calibration_sha = dataset_sha256(args.calibration_dataset)
                if calibration["calibration_dataset_sha256"] != calibration_sha:
                    raise ValueError(
                        "Calibration artifact fingerprint does not match the "
                        f"calibration dataset {args.calibration_dataset!r}: the "
                        "artifact was fitted on a different dataset. Refit "
                        "the artifact on this dataset or pass the dataset "
                        "it was fitted on."
                    )
            else:
                # No artifact: fit the threshold on the calibration
                # dataset itself (target FPR 0.01, as in `calibrate`).
                calibration = calibrate_threshold_jsonl(args.calibration_dataset)
            # Full sample+group proof (not the sample-only proof from
            # `check`): only a proof with group overlap evaluated can
            # authorise a held-out label.
            proof = prove_disjointness(args.calibration_dataset, args.dataset)
            result = benchmark_with_calibration_jsonl(
                args.dataset,
                calibration,
                allow_same_dataset=args.allow_same_dataset,
                disjointness_proof=proof,
            )
            result["disjointness_proof"] = proof.to_dict()
            fingerprint = fingerprint_dataset(
                args.calibration_dataset, name="calibration", split="calibration"
            )
            if fingerprint.dataset_hash != calibration["calibration_dataset_sha256"]:
                raise DatasetFormatError("Calibration dataset changed after threshold selection.")
            result["calibration_dataset_fingerprint"] = fingerprint.to_dict()
        elif args.calibration:
            calibration = load_calibration_artifact(args.calibration)
            result = benchmark_with_calibration_jsonl(
                args.dataset,
                calibration,
                allow_same_dataset=args.allow_same_dataset,
            )
        else:
            result = benchmark_jsonl(
                args.dataset,
                threshold=args.threshold if args.threshold is not None else 0.5,
            )
        if args.result_version == 2:
            result = benchmark_result_v2(result)
        _write_json(None, result)

    elif args.command == "fingerprint":
        _check_output_path(args.output, args.dataset, label="fingerprint")
        fp = fingerprint_dataset(
            args.dataset,
            name=args.name,
            version=args.version,
            split=args.split,
            strict=args.strict,
        )
        _write_json(args.output, fp.to_dict())

    elif args.command == "check":
        _check_output_path(args.output, args.calibration, args.evaluation, label="comparison")
        if args.source_groups:
            proof = prove_disjointness(args.calibration, args.evaluation)
            _write_json(args.output, proof.to_dict())
            return {
                "verified": EXIT_OK,
                "contaminated": EXIT_DOWNGRADED,
                "unknown": EXIT_INCOMPLETE,
            }[proof.status]
        calibration = fingerprint_dataset(args.calibration, name="calibration", split="calibration")
        evaluation = fingerprint_dataset(args.evaluation, name="evaluation", split="evaluation")
        result = _sample_overlap_result(
            calibration.content_hashes,
            evaluation.content_hashes,
            training_hash=calibration.dataset_hash,
            evaluation_hash=evaluation.dataset_hash,
        )
        _write_json(args.output, result)

    elif args.command == "select-threshold":
        from .calibration import create_threshold_selection_artifact as _create_artifact
        from .calibration import select_threshold as _select_threshold

        _check_output_path(args.output, args.dataset, label="threshold")
        result = _select_threshold(
            args.dataset,
            target_fpr=args.target_fpr,
            detector_id=args.detector_id,
            detector_version=args.detector_version,
        )

        if args.output:
            _create_artifact(result, args.output, result_version=args.result_version)
            print(args.output)
        else:
            _write_json(None, result.to_dict(result_version=args.result_version))

    elif args.command == "evaluate-threshold":
        return _run_evaluate_threshold(args)

    elif args.command == "detectors":
        payload = list_detector_inventory(include_health=args.health or args.rich)
        if args.rich:
            from .rich_output import print_detector_health

            _write_rich_or_json(
                None, payload, lambda: print_detector_health(payload["plugin_health"])
            )
        else:
            _write_json(None, payload)

    elif args.command == "schema":
        from .schema import (
            list_schemas,
            load_schema,
            validate,
        )

        if args.schema_command == "list":
            _write_json(None, {"schemas": list_schemas()})
        elif args.schema_command == "show":
            schema = load_schema(args.name)
            _write_json(None, schema)
        elif args.schema_command == "validate":
            with open(args.file, encoding="utf-8") as f:
                data = json.load(f)

            if args.type == "enterprise-policy":
                errors = _import_enterprise().validate_enterprise_policy(data)
            else:
                # Generic dispatch: the single published contract per
                # name (schema.validate), so every registry name works.
                errors = validate(data, args.type)

            result = {
                "valid": len(errors) == 0,
                "errors": errors,
            }
            _write_json(None, result)
            if errors:
                return EXIT_INCOMPLETE

    elif args.command == "report":
        return _run_report(args, settings)

    elif args.command == "case":
        if args.case_command == "export":
            if (args.signing_key is not None or args.timestamp_url is not None) and (not args.seal):
                raise ValueError("--signing-key and --timestamp-url require --seal")
            _check_analysis_inputs(args)
            signing_seed: bytes | None = None
            signer: dict[str, Any] | None = None
            if args.signing_key is not None:
                import base64

                from .sealing import load_sealing_key

                key = load_sealing_key(args.signing_key)
                signing_seed = base64.b64decode(key["seed_b64"])
                signer = {"identity": key["identity"], "role": key["role"]}
            evidence = _report_evidence_options(args, output=args.output)
            bundle = build_forensic_bundle(
                _read_text(args.file, settings, text=args.text),
                ledger_path=args.ledger,
                deterministic=args.deterministic,
                fixed_timestamp=args.fixed_timestamp,
                execution_policy=_policy_for_cli(args, settings),
                analysis_profile=args.analysis_profile,
                declared_conditions=_read_declared_conditions(args.declared_conditions),
                **evidence,
            )
            bundle_dict = bundle.to_dict()
            if args.deterministic:
                bundle_dict = _strip_runtime_ms(bundle_dict)
            determinism: dict[str, str] | None = None
            for item in getattr(args, "determinism", None) or []:
                if ":" not in item:
                    raise ValueError(
                        "--determinism expects <detector_id>:<value> with value "
                        "deterministic, non_deterministic or unknown."
                    )
                detector_id, value = item.split(":", 1)
                detector_id = detector_id.strip()
                value = value.strip()
                if not detector_id or value not in {
                    "deterministic",
                    "non_deterministic",
                    "unknown",
                }:
                    raise ValueError(
                        "--determinism expects <detector_id>:<value> with value "
                        "deterministic, non_deterministic or unknown."
                    )
                if determinism is None:
                    determinism = {}
                determinism[detector_id] = value
            write_case_file(
                args.output,
                bundle_dict,
                deterministic=args.deterministic,
                fixed_timestamp=args.fixed_timestamp,
                signing_seed=signing_seed,
                signer=signer,
                determinism=determinism,
                validation_registry=evidence.get("validation_registry"),
            )
            print(args.output)
            case_data = json.loads(Path(args.output).read_text(encoding="utf-8"))
            if args.seal:
                _seal_exported_case(args, case_data, signing_seed=signing_seed, signer=signer)
            if getattr(args, "rich", False):
                from .rich_output import HAS_RICH as _has_rich
                from .rich_output import print_case_summary

                if _has_rich:
                    print_case_summary(case_data)
                else:
                    print(
                        "Warning: Rich is not installed. Install with: pip install textforensics[cli-rich]"
                    )
        elif args.case_command == "keygen":
            return _keygen_cli(args)
        else:
            return _verify_case_cli(args, settings)

    elif args.command == "web":
        # The remote-bind guard runs before the optional web-UI import:
        # in a core-only install the import fails, and the guard error
        # (exit 3, "Refusing to bind") must surface first.
        active = _settings_with_overrides(
            settings,
            host=args.host,
            port=args.port,
            allow_remote=True if args.allow_remote else settings.allow_remote,
        )
        ensure_bind_allowed(active.host, allow_remote=active.allow_remote)
        try:
            from .web_ui.main import serve_web
        except ImportError as exc:
            raise RuntimeError(
                "Install web UI support with: pip install 'textforensics[api]'"
            ) from exc
        serve_web(
            active.host,
            active.port,
            allow_remote=active.allow_remote,
            access_log=active.access_log,
            log_level=active.log_level,
            max_input_bytes=active.max_input_bytes,
            open_browser=not args.no_browser,
        )

    elif args.command == "web-fastapi":
        active = _settings_with_overrides(
            settings,
            host=args.host,
            port=args.port,
            allow_remote=True if args.allow_remote else settings.allow_remote,
            access_log=True if args.access_log else settings.access_log,
        )
        ensure_bind_allowed(active.host, allow_remote=active.allow_remote)
        try:
            from .web_ui.main import serve_web
        except ImportError as exc:
            raise RuntimeError(
                "Install web UI support with: pip install 'textforensics[api]'"
            ) from exc
        serve_web(
            active.host,
            active.port,
            allow_remote=active.allow_remote,
            access_log=active.access_log,
            log_level=active.log_level,
        )

    elif args.command == "serve":
        active = _settings_with_overrides(
            settings,
            host=args.host,
            port=args.port,
            allow_remote=True if args.allow_remote else settings.allow_remote,
            access_log=True if args.access_log else settings.access_log,
        )
        ensure_bind_allowed(active.host, allow_remote=active.allow_remote)
        from .api import serve_api

        serve_api(active)

    elif args.command == "provenance":
        if args.provenance_command == "git-history":
            from .git_history import read_git_file_history

            report = read_git_file_history(
                args.repository, args.path, revision=args.revision, limit=args.limit
            ).to_dict()
        elif args.provenance_command == "docx-revisions":
            from .docx_history import read_docx_revisions

            report = read_docx_revisions(args.path).to_dict()
        else:
            from .process_provenance import build_process_provenance

            report = build_process_provenance(args.sources)
        _write_json(None, report)
        return EXIT_OK
    elif args.command == "drift":
        return _run_drift(args)

    elif args.command == "capability":
        return _run_capability(args)

    elif args.command == "bundle":
        if args.bundle_command == "pack":
            manifest = pack_bundle(args.case_file, args.output)
            _write_json(None, manifest.to_dict())
        elif args.bundle_command == "verify":
            result = verify_bundle(args.bundle, expected_digest=args.expect_digest)
            _write_json(None, result.to_dict())
            return EXIT_OK if result.valid else EXIT_INCOMPLETE
        elif args.bundle_command == "list":
            entries = list_bundle(args.bundle)
            _write_json(None, entries)
        elif args.bundle_command == "check":
            # Ported from the former Typer CLI (bundle check). The Typer
            # version imported a read_bundle that never existed, so the
            # command crashed on every invocation; bundle.read_bundle is
            # the implementation that was missing.
            data = read_bundle(args.bundle)
            report = check_bundle_consistency(data)
            result = {
                "is_consistent": report.is_consistent,
                "issues": [
                    {
                        "field": issue.field,
                        "type": issue.issue_type,
                        "message": issue.message,
                        "severity": issue.severity,
                    }
                    for issue in report.issues
                ],
                "checked_fields": report.checked_fields,
            }
            if args.json:
                _write_json(None, result)
            else:
                print(f"Bundle consistency: {'PASS' if report.is_consistent else 'FAIL'}")
                if report.issues:
                    for issue in report.issues:
                        print(f"  [{issue.severity.upper()}] {issue.field}: {issue.message}")
                else:
                    print("  No issues found.")
            return EXIT_OK if report.is_consistent else EXIT_INCOMPLETE

    elif args.command == "verify":
        case_payload = None
        calibration_artifact = None
        benchmark_result = None

        if args.case_file:
            case_payload = json.loads(Path(args.case_file).read_text(encoding="utf-8"))
        if args.calibration:
            calibration_artifact = json.loads(Path(args.calibration).read_text(encoding="utf-8"))
        if args.benchmark:
            benchmark_result = json.loads(Path(args.benchmark).read_text(encoding="utf-8"))

        if not (args.case_file or args.calibration or args.benchmark):
            _write_json(
                None,
                {
                    "valid": False,
                    "errors": ["No artifacts provided for verification"],
                },
            )
            return EXIT_ERROR

        report = verify_all(
            case_payload=case_payload,
            calibration_artifact=calibration_artifact,
            benchmark_result=benchmark_result,
            native_split=tuple(args.native_split) if args.native_split else None,
            rerun_native=args.rerun_native,
            threshold_split=tuple(args.threshold_split) if args.threshold_split else None,
            threshold_fit=args.threshold_fit,
        )
        _write_json(None, report.to_dict())
        return EXIT_OK if report.overall_valid else EXIT_INCOMPLETE

    elif args.command == "build-info":
        if args.verify:
            result = verify_build_identity(expected_commit=args.expected_commit)
            _write_json(None, result)
            return EXIT_OK if result.get("valid") else EXIT_INCOMPLETE
        else:
            _write_json(None, get_build_info())

    elif args.command == "policy":
        return _run_policy_command(args)

    elif args.command == "audit":
        return _run_audit_anchor_command(args)

    elif args.command == "emergency":
        return _run_emergency_command(args)

    return EXIT_OK


def _run_audit_anchor_command(args: argparse.Namespace) -> int:
    """Handle audit anchor CLI commands (export/verify) for rollback detection."""
    base_dir = Path(args.base_dir) if getattr(args, "base_dir", None) else None

    if args.anchor_command == "export":
        output = args.anchor_arg
        if not output:
            print("error: audit export requires an output path", file=sys.stderr)
            return EXIT_ERROR

        chain = None
        if getattr(args, "chain", None):
            chain = CalibrationChain()
            chain.load_from_file(Path(args.chain))

        anchor = export_audit_anchor(
            base_dir=base_dir,
            calibration_chain=chain.hashes if chain else None,
        )
        anchor_data = anchor.to_dict()
        Path(output).write_text(
            json.dumps(anchor_data, indent=2, ensure_ascii=False) + "\n",
            encoding="utf-8",
        )
        print(output)
        return EXIT_OK

    elif args.anchor_command == "verify":
        anchor_path = args.anchor_arg
        if not anchor_path:
            print("error: audit verify requires an anchor file path", file=sys.stderr)
            return EXIT_ERROR

        try:
            anchor_data = json.loads(Path(anchor_path).read_text(encoding="utf-8"))
        except (json.JSONDecodeError, OSError) as exc:
            print(f"error: failed to read anchor file: {exc}", file=sys.stderr)
            return EXIT_ERROR

        anchor = AuditAnchor.from_dict(anchor_data)

        current_chain = None
        if getattr(args, "chain", None):
            current_chain = CalibrationChain()
            current_chain.load_from_file(Path(args.chain))

        try:
            status = verify_audit_anchor(
                anchor,
                current_chain=current_chain,
                base_dir=base_dir,
            )
        except RollbackError as exc:
            print(f"error: rollback detected: {exc}", file=sys.stderr)
            _write_json(
                None,
                {
                    "valid": False,
                    "error": str(exc),
                    "anchor": anchor_data,
                },
            )
            return EXIT_ERROR

        result = {
            "valid": True,
            "status": status,
            "anchor": anchor_data,
        }
        _write_json(None, result)
        return EXIT_OK

    return EXIT_ERROR


def _run_policy_command(args: argparse.Namespace) -> int:
    """Handle enterprise policy CLI commands."""
    # Lazy import for enterprise features
    ep = _import_enterprise()

    state_path = Path(args.state_path) if getattr(args, "state_path", None) else None
    key_path = Path(args.key_path) if getattr(args, "key_path", None) else None

    try:
        floor = ep.PolicyRevisionFloor(
            state_path=state_path,
            key_path=key_path,
        )
    except (ep.PolicyStateCorruptError, ep.PolicyKeyError) as exc:
        # Fail closed: a corrupt state or invalid key must never silently
        # reset the revision floor. Report it and stop (exit 3).
        print(f"error: {exc}", file=sys.stderr)
        return EXIT_ERROR

    if args.policy_command == "load":
        # Read and validate the policy file
        try:
            policy_data = bounded_json_loads(Path(args.file).read_text(encoding="utf-8"))
        except (json.JSONDecodeError, OSError) as exc:
            print(f"error: failed to read policy file: {exc}", file=sys.stderr)
            return EXIT_ERROR

        # Schema validation
        schema_errors = ep.validate_enterprise_policy(policy_data)
        if schema_errors:
            print("error: policy schema validation failed:", file=sys.stderr)
            for err in schema_errors:
                print(f"  - {err}", file=sys.stderr)
            return EXIT_INCOMPLETE

        # Compute digest (single implementation: ep.compute_policy_digest)
        computed_digest = ep.compute_policy_digest(
            ep.EnterprisePolicy(
                revision=int(policy_data["revision"]),
                digest="",
                settings=dict(policy_data.get("settings", {})),
                rules=[dict(r) for r in policy_data.get("rules", [])],
            )
        )

        # Check digest if provided
        if "digest" in policy_data and policy_data["digest"] != computed_digest:
            print(
                f"error: digest mismatch: stored {policy_data['digest'][:16]}... "
                f"computed {computed_digest[:16]}...",
                file=sys.stderr,
            )
            return EXIT_ERROR

        policy = ep.EnterprisePolicy(
            revision=int(policy_data["revision"]),
            digest=computed_digest,
            settings=dict(policy_data.get("settings", {})),
            rules=[dict(r) for r in policy_data.get("rules", [])],
        )

        # Check floor (+ advance in one transaction, S02) unless the
        # caller asked for a check-only load.
        if args.no_advance:
            rejections = floor.check_policy(policy)
        else:
            rejections = floor.check_and_advance(policy)
        if rejections:
            print("error: policy rejected by revision floor:", file=sys.stderr)
            for rej in rejections:
                print(f"  - {rej}", file=sys.stderr)
            return EXIT_INCOMPLETE

        payload = {
            "accepted": True,
            "revision": policy.revision,
            "digest": policy.digest,
            "floor_revision": floor.floor_revision,
            "floor_digest": floor.floor_digest,
        }
        _write_json(None, payload)
        return EXIT_OK

    elif args.policy_command == "check":
        # Check current floor against a provided policy (if any)
        if args.file:
            try:
                policy_data = bounded_json_loads(Path(args.file).read_text(encoding="utf-8"))
            except (json.JSONDecodeError, OSError) as exc:
                print(f"error: failed to read policy file: {exc}", file=sys.stderr)
                return EXIT_ERROR

            # Compute digest (single implementation: ep.compute_policy_digest)
            computed_digest = ep.compute_policy_digest(
                ep.EnterprisePolicy(
                    revision=int(policy_data["revision"]),
                    digest="",
                    settings=dict(policy_data.get("settings", {})),
                    rules=[dict(r) for r in policy_data.get("rules", [])],
                )
            )

            policy = ep.EnterprisePolicy(
                revision=int(policy_data["revision"]),
                digest=computed_digest,
                settings=dict(policy_data.get("settings", {})),
                rules=[dict(r) for r in policy_data.get("rules", [])],
            )
            rejections = floor.check_policy(policy)
            result = {
                "floor_revision": floor.floor_revision,
                "floor_digest": floor.floor_digest,
                "policy_revision": policy.revision,
                "policy_digest": policy.digest,
                "rejections": rejections,
                "valid": len(rejections) == 0,
            }
        else:
            result = {
                "floor_revision": floor.floor_revision,
                "floor_digest": floor.floor_digest,
                "rejections": [],
                "valid": True,
            }

        _write_json(None, result)
        return EXIT_OK if result["valid"] else EXIT_INCOMPLETE

    elif args.policy_command == "advance":
        try:
            policy_data = bounded_json_loads(Path(args.file).read_text(encoding="utf-8"))
        except (json.JSONDecodeError, OSError) as exc:
            print(f"error: failed to read policy file: {exc}", file=sys.stderr)
            return EXIT_ERROR

        # Schema validation
        schema_errors = ep.validate_enterprise_policy(policy_data)
        if schema_errors:
            print("error: policy schema validation failed:", file=sys.stderr)
            for err in schema_errors:
                print(f"  - {err}", file=sys.stderr)
            return EXIT_INCOMPLETE

        # Compute digest (single implementation: ep.compute_policy_digest)
        computed_digest = ep.compute_policy_digest(
            ep.EnterprisePolicy(
                revision=int(policy_data["revision"]),
                digest="",
                settings=dict(policy_data.get("settings", {})),
                rules=[dict(r) for r in policy_data.get("rules", [])],
            )
        )

        if "digest" in policy_data and policy_data["digest"] != computed_digest:
            print(
                f"error: digest mismatch: stored {policy_data['digest'][:16]}... "
                f"computed {computed_digest[:16]}...",
                file=sys.stderr,
            )
            return EXIT_ERROR

        policy = ep.EnterprisePolicy(
            revision=int(policy_data["revision"]),
            digest=computed_digest,
            settings=dict(policy_data.get("settings", {})),
            rules=[dict(r) for r in policy_data.get("rules", [])],
        )

        # Check + advance in one transaction (S02): the floor cannot
        # move between this instance's check and its commit.
        rejections = floor.check_and_advance(policy)
        if rejections:
            print("error: cannot advance floor:", file=sys.stderr)
            for rej in rejections:
                print(f"  - {rej}", file=sys.stderr)
            return EXIT_INCOMPLETE

        payload = {
            "advanced": True,
            "revision": policy.revision,
            "digest": policy.digest,
            "floor_revision": floor.floor_revision,
            "floor_digest": floor.floor_digest,
        }
        _write_json(None, payload)
        return EXIT_OK

    elif args.policy_command == "export":
        result = {
            "floor_revision": floor.floor_revision,
            "floor_digest": floor.floor_digest,
            "history": floor.state.history,
        }
        _write_json(None, result)
        return EXIT_OK

    return EXIT_ERROR


def _run_emergency_command(args: argparse.Namespace) -> int:
    """Handle emergency stop CLI subcommands (status/activate/deactivate)."""
    sentinel = EmergencyStopSentinel()
    if getattr(args, "path", None):
        sentinel.configure(args.path)

    if args.emergency_command == "status":
        active = sentinel.is_active()
        payload = {
            "active": active,
            "path": str(sentinel._resolve()) if sentinel._resolve() else None,
            "env_var": "TEXTFORENSICS_EMERGENCY_STOP",
        }
        _write_json(None, payload)
        print("EMERGENCY STOP: ACTIVE" if active else "Emergency stop: not active")
        return EXIT_OK

    elif args.emergency_command == "activate":
        try:
            path = sentinel.activate()
        except ValueError as exc:
            print(f"error: {exc}", file=sys.stderr)
            return EXIT_ERROR
        payload = {
            "activated": True,
            "path": str(path),
            "active": True,
        }
        _write_json(None, payload)
        print(f"Emergency stop activated: {path}")
        return EXIT_OK

    elif args.emergency_command == "deactivate":
        try:
            removed = sentinel.deactivate()
        except ValueError as exc:
            print(f"error: {exc}", file=sys.stderr)
            return EXIT_ERROR
        payload = {
            "deactivated": True,
            "removed": removed,
            "active": sentinel.is_active(),
        }
        _write_json(None, payload)
        print("Emergency stop deactivated." if removed else "No sentinel file was present.")
        return EXIT_OK

    return EXIT_ERROR


def main() -> int:
    """Parse the process arguments and run the selected command.

    Returns:
        The command's exit code. Invalid settings, unreadable inputs, and
        runtime errors return the general error code and write to stderr.

    Raises:
        SystemExit: Argument parsing exits after help, version, or an error.
    """
    parser = build_parser()
    args = parser.parse_args()
    try:
        settings = Settings.from_env()
        return _run(args, settings)
    except argparse.ArgumentError as exc:
        parser.error(str(exc))
    except (ValueError, OSError, json.JSONDecodeError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return EXIT_ERROR
    except RuntimeError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return EXIT_ERROR


if __name__ == "__main__":
    raise SystemExit(main())
