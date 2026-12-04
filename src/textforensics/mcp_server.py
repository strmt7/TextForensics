from __future__ import annotations

import json
from argparse import ArgumentParser
from typing import Any

from . import mcp_tools
from ._bounded_json import bounded_json_loads
from .analysis_input import AnalysisProfile
from .casefile import seal_case_file
from .config import Settings, validate_text_input
from .detectors import list_detector_inventory
from .execution_policy import (
    ExecutionPolicy,
    RemoteConsentError,
    assert_execution_allowed,
)


def _policy_for_mcp(
    remote_detector_ids: list[str] | None,
    remote_consent: bool,
    settings: Settings,
) -> ExecutionPolicy:
    """Build the execution policy for an MCP report/case call (IF-01).

    Default is local-only. IDs without consent, consent without IDs,
    and unknown IDs are all rejected with ``ValueError`` (surfaced to
    the MCP caller as a tool error, with no submitted text).
    """
    ids = list(remote_detector_ids or [])
    if ids and not remote_consent:
        raise ValueError("Explicit remote consent is required to run remote detectors.")
    if remote_consent and not ids:
        raise ValueError("Remote consent requires at least one remote detector ID.")
    if ids:
        policy = ExecutionPolicy.with_remote_consent(ids, max_input_bytes=settings.max_input_bytes)
    else:
        policy = ExecutionPolicy.default_local_only(max_input_bytes=settings.max_input_bytes)
    try:
        # Resolved at call time (not bound at import) so the canonical
        # registry is always consulted.
        from .detectors import discover_detector_registry

        available = {detector_id for detector_id in discover_detector_registry().detectors}
        policy.resolve_against(available)
    except RemoteConsentError as exc:
        raise ValueError("Unknown remote detector ID.") from exc
    return policy


def _server(*, text_only: bool = False):
    try:
        from mcp.server import MCPServer
    except ImportError as exc:  # pragma: no cover - optional dependency
        raise SystemExit("Install MCP support with: pip install 'textforensics[mcp]'") from exc

    from .benchmark import prove_disjointness as _prove_disjointness
    from .engine import analyze_text, compare_texts
    from .evidence_context import service_evidence_options
    from .features import audit_naturalness
    from .localize import localize_text
    from .report import build_forensic_bundle

    settings = Settings.from_env()
    evidence = service_evidence_options(settings.evidence_config)
    from ._build_info import get_version

    mcp = MCPServer("TextForensics", version=get_version())
    tool = mcp.tool(structured_output=False if text_only else None)

    def checked(text: str) -> str:
        return validate_text_input(
            text,
            max_input_bytes=settings.max_input_bytes,
        )

    def dumped(payload: Any) -> str:
        return json.dumps(
            payload,
            separators=(",", ":"),
            ensure_ascii=False,
            allow_nan=False,
        )

    @tool
    def analyze_ai_text(text: str) -> str:
        """Run the local alpha text-pattern baseline with explicit limitations."""
        assert_execution_allowed()
        return dumped(analyze_text(checked(text)).to_dict())

    @tool
    def build_forensic_report(
        text: str,
        remote_detector_ids: list[str] | None = None,
        remote_consent: bool = False,
        analysis_profile: AnalysisProfile | None = None,
        declared_conditions: dict[str, str | None] | None = None,
    ) -> str:
        """Build detector observations, Trust Map, stability, and limitations.

        Local-only by default. Remote detectors run only when their IDs
        are listed in ``remote_detector_ids`` AND ``remote_consent`` is
        true; anything else is rejected.
        Set ``analysis_profile`` to ``canonical-lf/v1`` for portable newlines.
        Supply known language, domain or editing conditions in ``declared_conditions``.
        """
        assert_execution_allowed()
        policy = _policy_for_mcp(remote_detector_ids, remote_consent, settings)
        bundle = build_forensic_bundle(
            checked(text),
            execution_policy=policy,
            analysis_profile=analysis_profile,
            declared_conditions=declared_conditions,
            **evidence,
        ).to_dict()
        return dumped(bundle)

    @tool
    def build_case_file(
        text: str,
        remote_detector_ids: list[str] | None = None,
        remote_consent: bool = False,
        analysis_profile: AnalysisProfile | None = None,
        declared_conditions: dict[str, str | None] | None = None,
    ) -> str:
        """Build a sealed, raw-text-free case artifact for the supplied text.

        Local-only by default; see :func:`build_forensic_report` for
        remote consent and analysis input profiles.
        """
        assert_execution_allowed()
        policy = _policy_for_mcp(remote_detector_ids, remote_consent, settings)
        bundle = build_forensic_bundle(
            checked(text),
            execution_policy=policy,
            analysis_profile=analysis_profile,
            declared_conditions=declared_conditions,
            **evidence,
        ).to_dict()
        return dumped(
            seal_case_file(bundle, validation_registry=evidence.get("validation_registry"))
        )

    @tool
    def detector_health() -> str:
        """List detector adapters and plugin-loading health without analyzing text."""
        # Read-only introspection: not gated by emergency stop.
        return dumped(list_detector_inventory())

    @tool
    def localize_text_patterns(
        text: str,
        sentences_per_segment: int = 4,
    ) -> str:
        """Localize diagnostic baseline patterns; not sentence-level authorship."""
        assert_execution_allowed()
        if sentences_per_segment < 1:
            raise ValueError("sentences_per_segment must be at least 1.")
        return dumped(
            [
                row.to_dict()
                for row in localize_text(
                    checked(text),
                    sentences_per_segment=sentences_per_segment,
                )
            ]
        )

    @tool
    def compare_text_versions(before: str, after: str) -> str:
        """Compare two versions and their diagnostic baseline scores."""
        assert_execution_allowed()
        return dumped(compare_texts(checked(before), checked(after)).to_dict())

    @tool
    def audit_writing_naturalness(text: str) -> str:
        """Identify formulaic writing patterns without promising detector outcomes."""
        assert_execution_allowed()
        return dumped(audit_naturalness(checked(text)))

    # --- Capability Ledger tools ---

    @tool
    def capability_register(params: str) -> str:
        """Register a capability claim in the ledger."""
        return dumped(mcp_tools.capability_register(bounded_json_loads(params)))

    @tool
    def capability_check(params: str) -> str:
        """Check if a capability is validated."""
        return dumped(mcp_tools.capability_check(bounded_json_loads(params)))

    @tool
    def capability_list(params: str) -> str:
        """List all registered capabilities."""
        return dumped(mcp_tools.capability_list(bounded_json_loads(params)))

    # --- Verify tool ---

    @tool
    def verify_case_file(params: str) -> str:
        """Run N-version integrity replay on a case file."""
        return dumped(mcp_tools.verify_case_file(bounded_json_loads(params)))

    # --- Drift Observatory tools ---

    @tool
    def drift_snapshot(params: str) -> str:
        """Take a detector drift snapshot."""
        return dumped(mcp_tools.drift_snapshot(bounded_json_loads(params)))

    @tool
    def drift_compare(params: str) -> str:
        """Compare two drift snapshots."""
        return dumped(mcp_tools.drift_compare(bounded_json_loads(params)))

    @tool
    def drift_report(params: str) -> str:
        """Generate a drift report."""
        return dumped(mcp_tools.drift_report(bounded_json_loads(params)))

    # --- Benchmark fingerprint tools ---

    @tool
    def fingerprint_dataset(params: str) -> str:
        """Create a dataset fingerprint."""
        return dumped(mcp_tools.fingerprint_dataset(bounded_json_loads(params)))

    @tool
    def check_contamination(params: str) -> str:
        """Check for benchmark contamination."""
        return dumped(mcp_tools.check_contamination(bounded_json_loads(params)))

    @tool
    def prove_disjointness(training_path: str, evaluation_path: str, strict: bool = True) -> str:
        """Check two local JSONL files for shared samples and source groups.

        Args:
            training_path: Development or fit file.
            evaluation_path: Held-out evaluation file.
            strict: Stop on a malformed row. Skipped rows leave a clean split unverified.

        Returns:
            JSON v2 split proof with its status, counts, and file digests.
        """
        return dumped(_prove_disjointness(training_path, evaluation_path, strict=strict).to_dict())

    # --- Result Codec tools (IF-16: registered as public tools in W5) ---

    @tool
    def result_encode(params: str) -> str:
        """Encode a forensic result object with schema validation.

        ``params`` is a JSON object with ``data`` (the result object)
        and ``schema`` (e.g. ``forensic-bundle``); ``canonical`` and
        ``validate`` are optional. No text is submitted and no detector
        runs, so this tool is not emergency-stop gated — like the other
        ``params``-based tools below.
        """
        return dumped(mcp_tools.result_encode(bounded_json_loads(params)))

    @tool
    def result_decode(params: str) -> str:
        """Decode a forensic result object with schema validation.

        ``params`` is a JSON object with ``encoded`` (the encoded
        result string) and ``schema``; ``validate`` and
        ``strict_version`` are optional. No text is submitted and no
        detector runs, so this tool is not emergency-stop gated.
        """
        return dumped(mcp_tools.result_decode(bounded_json_loads(params)))

    # --- Capability Policy tools (IF-16: registered as a public tool in W5) ---

    @tool
    def capability_policy_evaluate(params: str) -> str:
        """Evaluate capability-ledger policies for a detector.

        ``params`` is a JSON object with ``ledger`` (a serialized
        capability ledger), ``detector_id``, and ``policy`` (one of
        ``production``, ``report``, ``calibration``, ``minimum``) or
        ``custom_policy`` rules. No text is submitted and no detector
        runs, so this tool is not emergency-stop gated.
        """
        return dumped(mcp_tools.capability_policy_evaluate(bounded_json_loads(params)))

    return mcp


def main(argv: list[str] | None = None) -> None:
    """Run the MCP server over standard input and output.

    Args:
        argv: Command-line arguments without the program name. Omit to use
            the process arguments. ``--text-only`` selects text-block responses.

    Raises:
        SystemExit: Argument parsing exits, or the MCP extra is unavailable.
    """
    parser = ArgumentParser(prog="textforensics-mcp")
    parser.add_argument(
        "--text-only",
        action="store_true",
        help="Return tool JSON in one text content block.",
    )
    args = parser.parse_args(argv)
    _server(text_only=args.text_only).run()


if __name__ == "__main__":
    main()
