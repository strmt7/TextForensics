#!/usr/bin/env python3
"""
Pytest-compatible fuzz test wrappers for CI integration.
These tests exercise fuzz targets with deterministic seed inputs and
report coverage without requiring atheris to be present at test time.
"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

# Add src to path for imports
sys.path.insert(0, str(Path(__file__).parent.parent.parent / "src"))

from textforensics.probe_metrics import MAX_JSON_DEPTH

# ---------------------------------------------------------------------------
# Import fuzz target TestOneInput functions (lazy — graceful skip if missing)
# ---------------------------------------------------------------------------

try:
    from tests.fuzz.fuzz_text_parsing import TestOneInput as TextParsingTest
except ImportError:
    TextParsingTest = None

try:
    from tests.fuzz.fuzz_json_parsing import TestOneInput as JsonParsingTest
except ImportError:
    JsonParsingTest = None

try:
    from tests.fuzz.fuzz_score_boundaries import TestOneInput as ScoreBoundariesTest
except ImportError:
    ScoreBoundariesTest = None

try:
    from tests.fuzz.fuzz_detector_input import TestOneInput as DetectorInputTest
except ImportError:
    DetectorInputTest = None

try:
    from tests.fuzz.fuzz_ledger_parsing import TestOneInput as LedgerParsingTest
except ImportError:
    LedgerParsingTest = None

try:
    from tests.fuzz.fuzz_schema_validation import TestOneInput as SchemaValidationTest
except ImportError:
    SchemaValidationTest = None

try:
    from tests.fuzz.fuzz_trust_map import TestOneInput as TrustMapTest
except ImportError:
    TrustMapTest = None

try:
    from tests.fuzz.fuzz_engine_analysis import TestOneInput as EngineAnalysisTest
except ImportError:
    EngineAnalysisTest = None

try:
    from tests.fuzz.fuzz_api_validation import TestOneInput as ApiValidationTest
except ImportError:
    ApiValidationTest = None

try:
    from tests.fuzz.fuzz_detector_registry import TestOneInput as DetectorRegistryTest
except ImportError:
    DetectorRegistryTest = None

try:
    from tests.fuzz.fuzz_calibration import TestOneInput as CalibrationTest
except ImportError:
    CalibrationTest = None

try:
    from tests.fuzz.fuzz_drift import TestOneInput as DriftTest
except ImportError:
    DriftTest = None

try:
    from tests.fuzz.fuzz_enterprise_policy import TestOneInput as EnterprisePolicyTest
except ImportError:
    EnterprisePolicyTest = None

try:
    from tests.fuzz.fuzz_web_ui import TestOneInput as WebUITest
except ImportError:
    WebUITest = None

try:
    from tests.fuzz.fuzz_mcp import TestOneInput as McpTest
except ImportError:
    McpTest = None

# ---------------------------------------------------------------------------
# Shared test inputs
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "target",
    [
        ApiValidationTest,
        CalibrationTest,
        EnterprisePolicyTest,
        LedgerParsingTest,
        McpTest,
        SchemaValidationTest,
        WebUITest,
    ],
    ids=["api", "calibration", "policy", "ledger", "mcp", "schema", "web"],
)
def test_json_targets_handle_the_first_unsupported_depth(target):
    assert target is not None
    document = b'{"extra":' + b"[" * MAX_JSON_DEPTH + b"null" + b"]" * MAX_JSON_DEPTH + b"}"
    target(document)


COMMON_INPUTS = [
    pytest.param(b"", id="empty"),
    pytest.param(b"test", id="simple"),
    pytest.param(b"x" * 100, id="short"),
    pytest.param(b"x" * 1000, id="medium"),
    pytest.param(b"\x00\x01\x02", id="control_chars"),
    pytest.param("🚀🌟🎉".encode(), id="emoji"),
]

TEXT_INPUTS = COMMON_INPUTS + [
    pytest.param(b"   \t\n   ", id="whitespace"),
    pytest.param(b"x" * 10000, id="long_text"),
    pytest.param(b"A" * 5000, id="substantial"),
    pytest.param(
        b"This is a paragraph. " * 20,
        id="paragraph_text",
    ),
]

JSON_INPUTS = [
    pytest.param(b'{"text": "test"}', id="simple_json"),
    pytest.param(b'{"before": "t1", "after": "t2"}', id="compare"),
    pytest.param(b'{"text": ""}', id="empty_text"),
    pytest.param(b'{"text": "' + b"x" * 5000 + b'"}', id="long_text"),
    pytest.param(b'{"text": "\\x00\\x01"}', id="null_bytes"),
    pytest.param(b'{"nested": {"deep": {"key": "val"}}}', id="nested"),
    pytest.param(b"not json", id="not_json"),
    pytest.param(b"{invalid}", id="malformed"),
    pytest.param('{"text": "🚀🌟"}'.encode(), id="unicode_json"),
    # CI-FIX-3 (Worker B): deeply nested inputs crashed the Fuzz
    # Regression job with RecursionError (atheris status 77) — JSON is
    # also valid YAML, so the same input crashed PyYAML's recursive
    # composer in _fuzz_yaml, and the recursive nonfinite walk in
    # strict_json_loads. TestOneInput must reject them cleanly.
    pytest.param(b"[" * 2000 + b"]" * 2000, id="deeply_nested_list"),
    pytest.param(b'{"a": ' * 500 + b"1" + b"}" * 500, id="deeply_nested_dict"),
    pytest.param(
        ("\n".join("  " * i + f"k{i}:" for i in range(500)) + "\n" + "  " * 500 + "1").encode(),
        id="deeply_nested_yaml",
    ),
]

SCORE_INPUTS = [
    pytest.param(b"", id="empty"),
    pytest.param(b"\x00\x00\x00\x00", id="zero_bytes"),
    pytest.param(b"\xff\xff\xff\xff", id="max_bytes"),
    pytest.param(b"nan", id="nan_text"),
    pytest.param(b"inf", id="inf_text"),
    pytest.param(b"-1.5e10", id="large_negative"),
    pytest.param(b"1e308", id="near_max_float"),
]

# ---------------------------------------------------------------------------
# 1. Text Parsing
# ---------------------------------------------------------------------------


class TestTextParsing:
    """Fuzz tests for text input parsing (UTF-8, null bytes, control chars)."""

    @pytest.mark.parametrize("input_data", TEXT_INPUTS)
    def test_text_parsing(self, input_data: bytes) -> None:
        if TextParsingTest is None:
            pytest.skip("fuzz_text_parsing module not available")
        TextParsingTest(input_data)


# ---------------------------------------------------------------------------
# 2. JSON Parsing
# ---------------------------------------------------------------------------


class TestJsonParsing:
    """Fuzz tests for JSON/YAML config parsing."""

    @pytest.mark.parametrize("input_data", JSON_INPUTS)
    def test_json_parsing(self, input_data: bytes) -> None:
        if JsonParsingTest is None:
            pytest.skip("fuzz_json_parsing module not available")
        JsonParsingTest(input_data)


# ---------------------------------------------------------------------------
# 3. Score Boundaries
# ---------------------------------------------------------------------------


class TestScoreBoundaries:
    """Fuzz tests for score boundary conditions (NaN, infinity, out-of-range)."""

    @pytest.mark.parametrize("input_data", SCORE_INPUTS)
    def test_score_boundaries(self, input_data: bytes) -> None:
        if ScoreBoundariesTest is None:
            pytest.skip("fuzz_score_boundaries module not available")
        ScoreBoundariesTest(input_data)


# ---------------------------------------------------------------------------
# 4. Detector Input
# ---------------------------------------------------------------------------


class TestDetectorInput:
    """Fuzz tests for detector input validation."""

    @pytest.mark.parametrize("input_data", TEXT_INPUTS)
    def test_detector_input(self, input_data: bytes) -> None:
        if DetectorInputTest is None:
            pytest.skip("fuzz_detector_input module not available")
        DetectorInputTest(input_data)


# ---------------------------------------------------------------------------
# 5. Ledger Parsing
# ---------------------------------------------------------------------------


class TestLedgerParsing:
    """Fuzz tests for ledger parsing."""

    @pytest.mark.parametrize(
        "input_data",
        [
            pytest.param(b"", id="empty"),
            pytest.param(b'{"schema": "textforensics-ledger/v1"}', id="minimal"),
            pytest.param(b"not json", id="not_json"),
            pytest.param(
                b'{"schema": "textforensics-ledger/v1", "timestamp_utc": "2024-01-01T00:00:00+00:00", "file_name": "test.txt", "file_size": 100, "file_sha256": "'
                + b"0" * 64
                + b'", "previous_record_sha256": null, "record_sha256": "'
                + b"0" * 64
                + b'"}',
                id="valid_record",
            ),
            pytest.param(b'{"schema": "wrong"}', id="wrong_schema"),
        ],
    )
    def test_ledger_parsing(self, input_data: bytes) -> None:
        if LedgerParsingTest is None:
            pytest.skip("fuzz_ledger_parsing module not available")
        LedgerParsingTest(input_data)


# ---------------------------------------------------------------------------
# 6. Schema Validation
# ---------------------------------------------------------------------------


class TestSchemaValidation:
    """Fuzz tests for schema validation."""

    @pytest.mark.parametrize(
        "input_data",
        [
            pytest.param(b"detector-result", id="valid_name"),
            pytest.param(b"invalid\x00schema", id="invalid_chars"),
            pytest.param(b"", id="empty"),
            pytest.param(b'{"schema": "unknown/v1"}', id="unknown_schema"),
        ],
    )
    def test_schema_validation(self, input_data: bytes) -> None:
        if SchemaValidationTest is None:
            pytest.skip("fuzz_schema_validation module not available")
        SchemaValidationTest(input_data)


# ---------------------------------------------------------------------------
# 7. Trust Map
# ---------------------------------------------------------------------------


class TestTrustMap:
    """Fuzz tests for trust map computation."""

    @pytest.mark.parametrize("input_data", COMMON_INPUTS)
    def test_trust_map(self, input_data: bytes) -> None:
        if TrustMapTest is None:
            pytest.skip("fuzz_trust_map module not available")
        TrustMapTest(input_data)


# ---------------------------------------------------------------------------
# 8. Engine Analysis
# ---------------------------------------------------------------------------


class TestEngineAnalysis:
    """Fuzz tests for engine analysis functions."""

    @pytest.mark.parametrize("input_data", TEXT_INPUTS)
    def test_engine_analysis(self, input_data: bytes) -> None:
        if EngineAnalysisTest is None:
            pytest.skip("fuzz_engine_analysis module not available")
        EngineAnalysisTest(input_data)


# ---------------------------------------------------------------------------
# 9. API Validation
# ---------------------------------------------------------------------------


class TestApiValidation:
    """Fuzz tests for API validation middleware."""

    @pytest.mark.parametrize(
        "input_data",
        COMMON_INPUTS
        + [
            pytest.param(b'{"text": "test"}', id="json_request"),
            pytest.param(b'{"text": "' + b"x" * 5000 + b"}", id="oversized_json"),
        ],
    )
    def test_api_validation(self, input_data: bytes) -> None:
        if ApiValidationTest is None:
            pytest.skip("fuzz_api_validation module not available")
        ApiValidationTest(input_data)


# ---------------------------------------------------------------------------
# 10. Detector Registry
# ---------------------------------------------------------------------------


class TestDetectorRegistry:
    """Fuzz tests for detector registry and plugin discovery."""

    @pytest.mark.parametrize(
        "input_data",
        COMMON_INPUTS
        + [
            pytest.param(b"textforensics/builtin-heuristic", id="builtin_id"),
            pytest.param((b"a" * 200), id="long_id"),
        ],
    )
    def test_detector_registry(self, input_data: bytes) -> None:
        if DetectorRegistryTest is None:
            pytest.skip("fuzz_detector_registry module not available")
        DetectorRegistryTest(input_data)


# ---------------------------------------------------------------------------
# 11. Calibration
# ---------------------------------------------------------------------------


class TestCalibration:
    """Fuzz tests for calibration artifact parsing, validation, and threshold selection."""

    @pytest.mark.parametrize(
        "input_data",
        COMMON_INPUTS
        + [
            pytest.param(b'{"label": "human", "text": "test"}', id="calib_line"),
            pytest.param(b'{"label": "ai", "text": "machine"}', id="ai_line"),
            pytest.param(
                b'{"threshold": 0.5, "schema": "textforensics.threshold-selection/v1"}',
                id="artifact",
            ),
            pytest.param(b'{"schema": "wrong"}', id="wrong_schema"),
        ],
    )
    def test_calibration(self, input_data: bytes) -> None:
        if CalibrationTest is None:
            pytest.skip("fuzz_calibration module not available")
        CalibrationTest(input_data)


# ---------------------------------------------------------------------------
# 12. Drift Observatory
# ---------------------------------------------------------------------------


class TestDrift:
    """Fuzz tests for DriftObservatory corpus loading, snapshot creation, and comparison."""

    @pytest.mark.parametrize(
        "input_data",
        COMMON_INPUTS
        + [
            pytest.param(
                b'{"schema": "textforensics.drift-corpus/v1", "samples": []}', id="empty_corpus"
            ),
            pytest.param(
                b'{"schema": "textforensics.drift-snapshot/v1", "records": []}', id="empty_snapshot"
            ),
            pytest.param(b'{"schema": "textforensics.drift-report/v1"}', id="empty_report"),
        ],
    )
    def test_drift(self, input_data: bytes) -> None:
        if DriftTest is None:
            pytest.skip("fuzz_drift module not available")
        DriftTest(input_data)


# ---------------------------------------------------------------------------
# 13. Enterprise Policy
# ---------------------------------------------------------------------------


class TestEnterprisePolicy:
    """Fuzz tests for enterprise policy parsing, validation, and revision floor."""

    @pytest.mark.parametrize(
        "input_data",
        COMMON_INPUTS
        + [
            pytest.param(b'{"revision": 0, "settings": {}, "rules": []}', id="minimal_policy"),
            pytest.param(b'{"revision": -1}', id="negative_revision"),
            pytest.param(b'{"revision": 1, "digest": "0" * 64}', id="bad_digest_len"),
        ],
    )
    def test_enterprise_policy(self, input_data: bytes) -> None:
        if EnterprisePolicyTest is None:
            pytest.skip("fuzz_enterprise_policy module not available")
        EnterprisePolicyTest(input_data)


# ---------------------------------------------------------------------------
# 14. Web UI
# ---------------------------------------------------------------------------


class TestWebUI:
    """Fuzz tests for WebSocket message handling and REST API inputs."""

    @pytest.mark.parametrize(
        "input_data",
        COMMON_INPUTS
        + [
            pytest.param(b'{"type": "analyze", "text": "test"}', id="ws_analyze"),
            pytest.param(b'{"text": "test"}', id="rest_analyze"),
            pytest.param(b'{"before": "a", "after": "b"}', id="rest_compare"),
        ],
    )
    def test_web_ui(self, input_data: bytes) -> None:
        if WebUITest is None:
            pytest.skip("fuzz_web_ui module not available")
        WebUITest(input_data)


# ---------------------------------------------------------------------------
# 15. MCP
# ---------------------------------------------------------------------------


class TestMCP:
    """Fuzz tests for MCP tool inputs and serialization."""

    @pytest.mark.parametrize(
        "input_data",
        COMMON_INPUTS
        + [
            pytest.param(
                b'{"detector_id": "x", "capability": "y", "tier": "readable"}', id="cap_register"
            ),
            pytest.param(b'{"case_file": {}}', id="verify_case"),
            pytest.param(b'{"corpus": {}, "observations": []}', id="drift_snapshot"),
        ],
    )
    def test_mcp(self, input_data: bytes) -> None:
        if McpTest is None:
            pytest.skip("fuzz_mcp module not available")
        McpTest(input_data)
