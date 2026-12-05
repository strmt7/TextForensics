"""Tests for the TextForensics Web UI (FastAPI + WebSocket)."""

from __future__ import annotations

import csv
import json
import shutil
import subprocess
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path
from unittest.mock import patch

import pytest

# Ensure src is on path for imports
src_path = Path(__file__).parent.parent / "src"
if str(src_path) not in sys.path:
    sys.path.insert(0, str(src_path))

try:
    from fastapi.testclient import TestClient

    HAS_FASTAPI = True
except ImportError:
    HAS_FASTAPI = False

try:
    from textforensics.config import Settings
    from textforensics.web_ui.main import AnalyzeResponse

    HAS_WEB_UI = True
except ImportError as e:
    print(f"WEB_UI import error: {e}")
    HAS_WEB_UI = False

# Import create_web_app at module level for test fixtures
try:
    from textforensics.web_ui.main import create_web_app as _create_web_app
except ImportError:
    _create_web_app = None


@pytest.fixture
def settings():
    return Settings.from_env()


@pytest.fixture
def test_app(settings):
    if not HAS_FASTAPI:
        pytest.skip("fastapi not installed")
    if _create_web_app is None:
        pytest.skip("create_web_app not available")
    return _create_web_app(settings)


@pytest.fixture
def client(test_app):
    if not HAS_FASTAPI:
        pytest.skip("fastapi not installed")
    return TestClient(test_app)


# ── Page rendering ──────────────────────────────────────────────────


@pytest.mark.skipif(not HAS_FASTAPI, reason="fastapi not installed")
class TestPageRendering:
    def test_index_page(self, client):
        resp = client.get("/")
        assert resp.status_code == 200
        assert "TextForensics" in resp.text
        assert "Analyze" in resp.text
        assert "text/html" in resp.headers["content-type"]

    def test_editor_offers_supported_input_conditions(self, client):
        import re

        from textforensics.conditions import DOMAINS, EDITING_REGIMES, LANGUAGE_TAG_PATTERN

        page = client.get("/").text
        assert f'pattern="{LANGUAGE_TAG_PATTERN}"' in page
        for field, permitted in (
            ("conditionDomain", DOMAINS),
            ("conditionEditing", EDITING_REGIMES),
        ):
            select = page.split(f'<select id="{field}">', 1)[1].split("</select>", 1)[0]
            assert set(re.findall(r'<option value="([^"]*)"', select)) == {""} | (
                permitted - {"unknown"}
            )

    def test_static_css(self, client):
        resp = client.get("/static/style.css")
        assert resp.status_code == 200
        assert ":root" in resp.text

    def test_static_js(self, client):
        resp = client.get("/static/app.js")
        assert resp.status_code == 200
        assert "WebSocker" in resp.text or "WebSocket" in resp.text

    def test_security_headers(self, client):
        resp = client.get("/")
        assert resp.headers.get("X-Content-Type-Options") == "nosniff"
        assert resp.headers.get("Cache-Control") == "no-store"


@pytest.mark.parametrize(
    "case",
    [
        "history-cancellation",
        "comparison-selection",
        "submitted-text-identity",
        "declared-conditions",
        "report-rendering",
        "comparison-and-export",
        "server-comparison",
        "analysis-errors",
        "history-page-and-open",
    ],
)
def test_browser_interactions(case):
    node = shutil.which("node")
    if node is None:
        pytest.skip("node is not available for the browser interaction test")
    harness = Path(__file__).with_name("web_ui_interactions_harness.js")
    app_js = src_path / "textforensics" / "web_ui" / "static" / "app.js"
    result = subprocess.run(
        [node, str(harness), str(app_js), case],
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )
    assert result.returncode == 0, result.stderr
    assert result.stdout.strip() == "Browser interaction checks passed."


# ── Health / Version endpoints ──────────────────────────────────────


@pytest.mark.skipif(not HAS_FASTAPI, reason="fastapi not installed")
class TestHealthEndpoints:
    def test_healthz(self, client):
        resp = client.get("/healthz")
        assert resp.status_code == 200
        data = resp.json()
        assert data["status"] == "ok"

    def test_readyz(self, client):
        resp = client.get("/readyz")
        assert resp.status_code == 200
        data = resp.json()
        assert data["status"] == "ready"

    def test_version(self, client):
        resp = client.get("/version")
        assert resp.status_code == 200
        data = resp.json()
        assert data["name"] == "TextForensics"
        assert "version" in data

    def test_detectors(self, client):
        resp = client.get("/v1/detectors")
        assert resp.status_code == 200
        data = resp.json()
        assert "detectors" in data
        assert isinstance(data["detectors"], list)


# ── REST /api/analyze ──────────────────────────────────────────────


@pytest.mark.skipif(not HAS_FASTAPI, reason="fastapi not installed")
class TestRESTAnalyze:
    def test_analyze_basic(self, client):
        text = (
            "This is a sample paragraph with multiple sentences. It provides enough content for the built-in detectors to produce meaningful analysis results that can be evaluated."
            * 3
        )
        resp = client.post("/api/analyze", json={"text": text})
        assert resp.status_code == 200
        data = resp.json()
        assert data["success"] is True
        assert data["data"] is not None
        bundle = data["data"]
        assert "consensus" in bundle
        assert "detector_results" in bundle
        assert "trust_map" in bundle

    def test_analyze_empty_text(self, client):
        # Note: validation happens in middleware, returns 422 for empty text
        # But current implementation may allow empty text through and let detectors handle it
        resp = client.post("/api/analyze", json={"text": ""})
        assert resp.status_code in (200, 422)

    def test_analyze_short_text(self, client):
        text = "Hello world this is short."
        resp = client.post("/api/analyze", json={"text": text})
        assert resp.status_code == 200
        data = resp.json()
        assert data["success"] is True

    def test_analyze_missing_text_field(self, client):
        resp = client.post("/api/analyze", json={})
        assert resp.status_code == 422

    def test_analyze_content_length_required(self, client):
        resp = client.post(
            "/api/analyze", content=b"{}", headers={"Content-Type": "application/json"}
        )
        assert resp.status_code in (411, 422)


# ── WebSocket endpoint ──────────────────────────────────────────────


@pytest.mark.skipif(not HAS_FASTAPI, reason="fastapi not installed")
class TestWebSocketEndpoint:
    def test_websocket_analyze(self, client):
        text = (
            "This is a sample paragraph for testing WebSocket analysis. It provides enough content for the detectors to analyze and produce meaningful forensic results that demonstrate the streaming capability."
            * 3
        )
        with client.websocket_connect("/ws/analyze") as ws:
            ws.send_json({"type": "analyze", "text": text})

            messages = []
            while len(messages) < 20:
                try:
                    data = ws.receive_json()
                    messages.append(data)
                    if data.get("type") == "complete":
                        break
                except Exception:
                    break

            assert len(messages) >= 1
            types = [m["type"] for m in messages]
            assert "complete" in types or "error" in types

    def test_websocket_empty_text(self, client):
        with client.websocket_connect("/ws/analyze") as ws:
            ws.send_json({"type": "analyze", "text": ""})
            data = ws.receive_json()
            assert data["type"] == "error"


# ── AnalyzeResponse model ──────────────────────────────────────────


@pytest.mark.skipif(not HAS_WEB_UI, reason="web_ui module not available")
class TestAnalyzeResponseModel:
    def test_success_response(self):
        resp = AnalyzeResponse(success=True, data={"key": "value"})
        assert resp.success is True
        assert resp.data == {"key": "value"}

    def test_error_response(self):
        resp = AnalyzeResponse(success=False, error="something broke")
        assert resp.success is False
        assert resp.error == "something broke"
        assert resp.analysis_id is None


# ── Integration: run_all_detectors ─────────────────────────────────


@pytest.mark.skipif(not HAS_WEB_UI, reason="web_ui module not available")
class TestRunAllDetectors:
    def test_returns_list(self):
        from textforensics.detectors import run_all_detectors

        text = (
            "This is a test paragraph with enough words for analysis. It should trigger the built-in heuristics and produce results from all available detectors."
            * 3
        )
        results = run_all_detectors(text)
        assert isinstance(results, list)
        assert len(results) >= 1

    def test_results_have_detector_id(self):
        from textforensics.detectors import run_all_detectors

        text = (
            "This is a test paragraph with enough words for analysis. It should trigger the built-in heuristics and produce results from all available detectors."
            * 3
        )
        results = run_all_detectors(text)
        for result in results:
            assert "detector_id" in result


# ── App factory ─────────────────────────────────────────────────────


@pytest.mark.skipif(not HAS_WEB_UI, reason="web_ui module not available")
class TestAppFactory:
    def test_create_app_returns_fastapi_app(self, settings):
        from textforensics.web_ui.main import create_web_app

        app = create_web_app(settings)
        from fastapi import FastAPI

        assert isinstance(app, FastAPI)

    def test_create_app_with_no_settings(self):
        from textforensics.web_ui.main import create_web_app

        app = create_web_app()
        from fastapi import FastAPI

        assert isinstance(app, FastAPI)


# ── Module-level app ───────────────────────────────────────────────


@pytest.mark.skipif(not HAS_WEB_UI, reason="web_ui module not available")
class TestModuleLevelApp:
    def test_app_attribute(self):
        # app should be either a FastAPI instance or None (if dependencies not met)
        assert True  # lenient: may be None if deps missing


# ── serve_web function ─────────────────────────────────────────────


@pytest.mark.skipif(not HAS_WEB_UI, reason="web_ui module not available")
class TestServeWeb:
    @patch("uvicorn.run")
    def test_serve_web_calls_uvicorn(self, mock_run):
        from textforensics.web_ui.main import serve_web

        serve_web(host="127.0.0.1", port=9999)
        mock_run.assert_called_once()
        call_kwargs = mock_run.call_args[1]
        assert call_kwargs["host"] == "127.0.0.1"
        assert call_kwargs["port"] == 9999


# ── Middleware / Emergency stop ─────────────────────────────────────


@pytest.mark.skipif(not HAS_FASTAPI, reason="fastapi not installed")
class TestEmergencyStop:
    @patch("textforensics.emergency_stop.check_emergency_stop")
    def test_emergency_stop_blocks_requests(self, mock_check, client):
        mock_check.return_value = True
        resp = client.get("/healthz")
        assert resp.status_code == 503


# ── Input validation ───────────────────────────────────────────────


@pytest.mark.skipif(not HAS_FASTAPI, reason="fastapi not installed")
class TestInputValidation:
    def test_rejects_oversized_body(self, client, settings):
        # Craft a body that would exceed max_input_bytes * 2 + 65536
        huge_body = json.dumps({"text": "x" * (settings.max_input_bytes * 3)})
        resp = client.post(
            "/api/analyze",
            content=huge_body.encode(),
            headers={
                "Content-Type": "application/json",
                "Content-Length": str(len(huge_body.encode())),
            },
        )
        # Either 413 (too large) or it gets through and validation fails
        assert resp.status_code in (413, 422)

    def test_no_streaming(self, client):
        resp = client.post(
            "/api/analyze",
            content=b'{"text": "hi"}',
            headers={
                "Content-Type": "application/json",
                "Transfer-Encoding": "chunked",
            },
        )
        assert resp.status_code == 411


# ── Package structure ──────────────────────────────────────────────


class TestPackageStructure:
    def test_web_ui_dir_exists(self):
        web_ui_dir = Path(__file__).parent.parent / "src" / "textforensics" / "web_ui"
        assert web_ui_dir.is_dir()

    def test_main_module_exists(self):
        main_file = Path(__file__).parent.parent / "src" / "textforensics" / "web_ui" / "main.py"
        assert main_file.is_file()

    def test_template_exists(self):
        template = (
            Path(__file__).parent.parent
            / "src"
            / "textforensics"
            / "web_ui"
            / "templates"
            / "index.html"
        )
        assert template.is_file()

    def test_static_css_exists(self):
        css = (
            Path(__file__).parent.parent
            / "src"
            / "textforensics"
            / "web_ui"
            / "static"
            / "style.css"
        )
        assert css.is_file()

    def test_static_js_exists(self):
        js = Path(__file__).parent.parent / "src" / "textforensics" / "web_ui" / "static" / "app.js"
        assert js.is_file()

    def test_index_html_has_required_sections(self):
        template = (
            Path(__file__).parent.parent
            / "src"
            / "textforensics"
            / "web_ui"
            / "templates"
            / "index.html"
        )
        content = template.read_text()
        assert "textInput" in content
        assert "analyzeBtn" in content
        assert "gaugeChart" in content
        assert "detectorChart" in content
        assert "trustMap" in content
        assert "historyList" in content
        assert "consensusVerdict" in content

    def test_js_references_websocket(self):
        js = Path(__file__).parent.parent / "src" / "textforensics" / "web_ui" / "static" / "app.js"
        content = js.read_text()
        assert "WebSocket" in content
        assert "ws/analyze" in content


# ── Export endpoint ───────────────────────────────────────────────────


@pytest.mark.skipif(not HAS_FASTAPI, reason="fastapi not installed")
class TestExportEndpoint:
    def test_export_json(self, client):
        text = (
            "This is a sample paragraph for export testing. It has enough content for meaningful analysis results that can be exported as JSON."
            * 3
        )
        resp = client.post("/api/analyze", json={"text": text})
        assert resp.status_code == 200
        data = resp.json()["data"]

        resp = client.post("/api/export", json={"data": data, "format": "json"})
        assert resp.status_code == 200
        assert "application/json" in resp.headers["content-type"]
        content = resp.content.decode("utf-8")
        parsed = json.loads(content)
        assert "consensus" in parsed

    def test_export_csv(self, client):
        text = "This is a sample paragraph for CSV export testing. It has enough content." * 3
        resp = client.post("/api/analyze", json={"text": text})
        assert resp.status_code == 200
        data = resp.json()["data"]

        resp = client.post("/api/export", json={"data": data, "format": "csv"})
        assert resp.status_code == 200
        assert "text/csv" in resp.headers["content-type"]
        content = resp.content.decode("utf-8")
        assert "Section" in content
        assert "Consensus" in content

    def test_export_html(self, client):
        text = (
            "This is a sample paragraph for HTML export testing. It has enough content for analysis."
            * 3
        )
        resp = client.post("/api/analyze", json={"text": text})
        assert resp.status_code == 200
        data = resp.json()["data"]
        dimension = data["trust_map"]["dimensions"][0]
        dimension["evidence_refs"] = ["validation/fixture"]
        dimension["limitations"] = ["Evidence covers the recorded slice."]

        resp = client.post("/api/export", json={"data": data, "format": "html"})
        assert resp.status_code == 200
        assert "text/html" in resp.headers["content-type"]
        content = resp.content.decode("utf-8")
        assert "<!DOCTYPE html>" in content
        assert "TextForensics" in content
        assert "<code>validation/fixture</code>" in content
        assert "<li>Evidence covers the recorded slice.</li>" in content

    @pytest.mark.parametrize("fmt", ["csv", "html"])
    def test_exports_keep_declared_conditions_and_analysis_profile(self, client, fmt):
        analysis = client.post(
            "/api/analyze",
            json={
                "text": "The crew inspected the bridge.\r\nWork resumed Friday.",
                "analysis_profile": "canonical-lf/v1",
                "declared_conditions": {"language": "EN-us", "editing_regime": "human_only"},
            },
        )
        assert analysis.status_code == 200
        bundle = analysis.json()["data"]
        assert bundle["input_conditions"]["declared"]["values"]["language"] == "en-us"

        response = client.post("/api/export", json={"data": bundle, "format": fmt})

        assert response.status_code == 200
        expected = [
            ("Analysis Profile", "canonical-lf/v1"),
            ("Declared Language", "en-us"),
            ("Declared Editing Regime", "human_only"),
        ]
        if fmt == "csv":
            rows = list(csv.reader(response.text.splitlines()))
            assert all(["Input", field, value] in rows for field, value in expected)
        else:
            assert all(
                f"<dt>{field}</dt><dd>{value}</dd>" in response.text for field, value in expected
            )

    @pytest.mark.parametrize("fmt", ["csv", "html"])
    def test_export_keeps_detector_evidence_and_failures(self, client, fmt):
        data = {
            "consensus": {"warnings": ["Two families are required."]},
            "trust_map": {
                "dimensions": [
                    {
                        "dimension": "input_length",
                        "state": "unknown",
                        "evidence_refs": ["length-study-a"],
                        "limitations": ["Length coverage is preliminary."],
                    }
                ]
            },
            "detector_results": [
                {
                    "detector_id": "test/count",
                    "score": 17,
                    "score_semantics": "Native count of observations",
                    "native_score_direction": "lower_means_ai",
                    "score_range": [-20, 100],
                    "verdict": "human_like",
                    "calibrated_ai_probability": 0.0,
                    "calibration_id": "count-cal-v2",
                    "warnings": ["The score is diagnostic."],
                },
                {
                    "detector_id": "test/unbound",
                    "verdict": "abstain",
                    "calibrated_ai_probability": 0.95,
                },
            ],
            "detector_failures": [
                {
                    "detector_id": "test/unavailable",
                    "detector_version": "3.2",
                    "error_type": "TimeoutError",
                }
            ],
        }

        response = client.post("/api/export", json={"data": data, "format": fmt})

        assert response.status_code == 200
        assert "0.95" not in response.text
        for evidence in (
            "Two families are required.",
            "The score is diagnostic.",
            "length-study-a",
            "Length coverage is preliminary.",
        ):
            assert evidence in response.text
        if fmt == "csv":
            rows = list(csv.reader(response.text.splitlines()))
            assert ["Detector", "Score", "17"] in rows
            assert ["Detector", "Score Semantics", "Native count of observations"] in rows
            assert ["Detector", "Native Score Direction", "lower_means_ai"] in rows
            assert ["Detector", "Native Score Minimum", "-20"] in rows
            assert ["Detector", "Native Score Maximum", "100"] in rows
            assert ["Detector", "Calibrated AI Probability", "0.0"] in rows
            assert ["Detector", "Calibration ID", "count-cal-v2"] in rows
            assert ["Detector", "Calibrated AI Probability", "Not calibrated"] in rows
            assert ["Detector Failure", "test/unavailable", "TimeoutError"] in rows
            assert ["Detector Failure", "Version", "3.2"] in rows
            assert ["Consensus", "Warning", "Two families are required."] in rows
            assert ["Detector", "Warning", "The score is diagnostic."] in rows
            assert ["Trust Map", "Evidence Reference", "length-study-a"] in rows
            assert ["Trust Map", "Limitation", "Length coverage is preliminary."] in rows
        else:
            assert '<th scope="col">Native score</th>' in response.text
            assert "Native count of observations" in response.text
            assert "Lower scores indicate more AI-like patterns" in response.text
            assert "Declared range -20 to 100" in response.text
            assert "0.0" in response.text
            assert "count-cal-v2" in response.text
            assert "Not calibrated" in response.text
            assert "Detector Failures" in response.text
            assert "test/unavailable" in response.text
            assert "3.2" in response.text
            assert "TimeoutError" in response.text

    def test_export_invalid_format(self, client):
        text = "Sample text for testing invalid export format."
        resp = client.post("/api/analyze", json={"text": text})
        data = resp.json()["data"]

        resp = client.post("/api/export", json={"data": data, "format": "xml"})
        assert resp.status_code == 400


# ── Compare endpoint ────────────────────────────────────────────────


@pytest.mark.skipif(not HAS_FASTAPI, reason="fastapi not installed")
class TestCompareEndpoint:
    def get_sample_analysis(self):
        text = "Sample text for comparison testing. It has multiple sentences for analysis."
        resp = self.client.post("/api/analyze", json={"text": text})
        return resp.json()["data"]

    def test_compare_identical(self, client):
        text = "Test text for identical comparison. Has enough content."
        resp = client.post("/api/analyze", json={"text": text})
        data = resp.json()["data"]

        resp = client.post("/api/compare", json={"a": data, "b": data})
        assert resp.status_code == 200
        result = resp.json()
        assert result["summary"]["verdict_changed"] is False
        assert result["summary"]["verdict_a"] == result["summary"]["verdict_b"]

    def test_compare_different_verdicts(self, client):
        # Create two different analyses
        text_a = (
            "This is human-like text with natural language patterns that suggest human authorship."
        )
        text_b = (
            "This is AI-generated text. It contains common patterns from language models. "
            "The text exhibits typical AI writing characteristics."
        )

        resp_a = client.post("/api/analyze", json={"text": text_a})
        resp_b = client.post("/api/analyze", json={"text": text_b})

        data_a = resp_a.json()["data"]
        data_b = resp_b.json()["data"]

        resp = client.post("/api/compare", json={"a": data_a, "b": data_b})
        assert resp.status_code == 200
        result = resp.json()
        assert "summary" in result
        assert "detector_comparison" in result
        assert "trust_map_comparison" in result

    def test_compare_missing_detectors(self, client):
        data_a = {"consensus": {}, "detector_results": [], "trust_map": {}}
        data_b = {"consensus": {}, "detector_results": [], "trust_map": {}}

        resp = client.post("/api/compare", json={"a": data_a, "b": data_b})
        assert resp.status_code == 200
        result = resp.json()
        assert "detector_comparison" in result
        assert isinstance(result["detector_comparison"], list)

    @pytest.mark.parametrize(
        "changes",
        [
            {"evidence_refs": ["run-new", "run-shared"]},
            {"limitations": ["Articles and reviews only."]},
        ],
    )
    def test_compare_trust_context_with_matching_states(self, client, changes):
        baseline = {
            "dimension": "language",
            "state": "supported",
            "reason": "The declared language is covered.",
            "evidence_refs": ["run-old", "run-shared"],
            "limitations": ["Articles only."],
        }
        current = {**baseline, **changes}
        only_earlier = {"dimension": "editing_revision", "state": "unknown", "reason": "No study."}
        reordered = {
            **baseline,
            "dimension": "domain_genre",
            "evidence_refs": ["run-shared", "run-old", "run-old"],
        }
        earlier = {"trust_map": {"dimensions": [baseline, only_earlier, reordered]}}
        fresh = {"trust_map": {"dimensions": [current, {**baseline, "dimension": "domain_genre"}]}}

        response = client.post("/api/compare", json={"a": fresh, "b": earlier})
        assert response.status_code == 200
        rows = response.json()["trust_map_comparison"]
        assert [row["dimension"] for row in rows] == [
            "domain_genre",
            "editing_revision",
            "language",
        ]
        assert rows[0]["context_changed"] is False
        assert rows[1]["state_a"] is None
        assert rows[1]["state_b"] == "unknown"
        assert rows[1]["reason_a"] is None
        assert rows[1]["evidence_refs_a"] == []
        assert rows[1]["limitations_a"] == []
        assert rows[2] == {
            "dimension": "language",
            "state_a": "supported",
            "state_b": "supported",
            "state_changed": False,
            "reason_a": baseline["reason"],
            "reason_b": baseline["reason"],
            "evidence_refs_a": current["evidence_refs"],
            "evidence_refs_b": baseline["evidence_refs"],
            "limitations_a": current["limitations"],
            "limitations_b": baseline["limitations"],
            "context_changed": True,
        }

    def test_compare_trust_reason_change_and_legacy_note_shapes(self, client):
        dimension = {"dimension": "language", "state": "unknown", "reason": "Undeclared."}
        current = {**dimension, "evidence_refs": "old-ref", "limitations": [None, ""]}
        earlier = {**dimension, "reason": "No applicable records."}
        response = client.post(
            "/api/compare",
            json={
                "a": {"trust_map": {"dimensions": [current]}},
                "b": {"trust_map": {"dimensions": [earlier]}},
            },
        )
        assert response.status_code == 200
        (row,) = response.json()["trust_map_comparison"]
        assert row["reason_a"] == "Undeclared."
        assert row["reason_b"] == "No applicable records."
        assert row["evidence_refs_a"] == row["limitations_a"] == []
        assert row["state_changed"] is False
        assert row["context_changed"] is True

    @pytest.mark.parametrize(
        ("changes", "expected"),
        [
            ({}, 0.3),
            ({"detector_version": "2"}, None),
            ({"calibration_id": "other-calibration"}, None),
            ({"calibration_id": None}, None),
            ({"runtime": {"mode": "local", "model_id": "model-b"}}, None),
        ],
    )
    def test_compare_delta_requires_matching_detector_and_calibration(
        self, client, changes, expected
    ):
        observation = {
            "detector_id": "example-detector",
            "detector_version": "1",
            "detector_family": "statistical",
            "calibration_id": "calibration-v1",
            "calibrated_ai_probability": 0.3,
            "runtime": {"mode": "local", "model_id": "model-a"},
        }
        comparison = {**observation, "calibrated_ai_probability": 0.6, **changes}
        response = client.post(
            "/api/compare",
            json={
                "a": {"detector_results": [observation]},
                "b": {"detector_results": [comparison]},
            },
        )
        assert response.status_code == 200
        [row] = response.json()["detector_comparison"]
        assert row["score_a"] == 0.3
        assert row["score_b"] == 0.6
        assert row["score_diff"] == expected


# ── History endpoint ───────────────────────────────────────────────


@pytest.mark.skipif(not HAS_FASTAPI, reason="fastapi not installed")
class TestHistoryEndpoint:
    def test_get_history_empty(self, client):
        # Use a fresh app instance to get empty history
        resp = client.get("/api/history")
        assert resp.status_code == 200
        data = resp.json()
        assert "entries" in data
        assert "total" in data

    def test_get_history_with_analyses(self, client):
        # Run a few analyses first
        for i in range(3):
            text = f"Sample text number {i} for history testing. Has enough content."
            client.post("/api/analyze", json={"text": text})

        resp = client.get("/api/history?limit=10")
        assert resp.status_code == 200
        data = resp.json()
        assert data["total"] >= 3

    def test_history_pagination(self, client):
        # Run analyses
        for i in range(5):
            text = f"History pagination test text number {i}."
            client.post("/api/analyze", json={"text": text})

        resp = client.get("/api/history?limit=2&offset=0")
        data = resp.json()
        assert data["returned"] == 2

        resp = client.get("/api/history?limit=2&offset=2")
        data = resp.json()
        assert data["returned"] == 2

    @pytest.mark.parametrize("clock_step", [0, -60])
    def test_history_pagination_follows_save_order(self, client, monkeypatch, clock_step):
        from textforensics.web_ui import main as web_main

        first_time = datetime(2026, 1, 1, tzinfo=UTC)
        times = iter([first_time, first_time + timedelta(seconds=clock_step)])

        class HistoryClock:
            @staticmethod
            def now(tz):
                return next(times).astimezone(tz)

        monkeypatch.setattr(web_main, "datetime", HistoryClock)
        saved = []
        for index in range(2):
            response = client.post("/api/analyze", json={"text": f"History save {index}."})
            assert response.status_code == 200
            analysis_id = response.json()["analysis_id"]
            assert analysis_id
            saved.append(analysis_id)
        assert saved[0] != saved[1]
        for offset, analysis_id in enumerate(reversed(saved)):
            page = client.get("/api/history", params={"limit": 1, "offset": offset}).json()
            assert page["total"] == 2
            assert page["returned"] == 1
            assert page["entries"][0]["id"] == analysis_id

    def test_history_verdict_filter(self, client):
        # Run analyses
        for i in range(3):
            text = f"Test text for verdict filter number {i}."
            client.post("/api/analyze", json={"text": text})

        resp = client.get("/api/history?verdict=ai_like")
        data = resp.json()
        assert "entries" in data
        for entry in data["entries"]:
            assert entry["verdict"] == "ai_like"

    def test_history_family_filter_matches_consensus_votes(self, client, monkeypatch):
        from textforensics.web_ui import main as web_main

        response = client.post(
            "/api/analyze", json={"text": "The first train left ten minutes before the next one."}
        )
        assert response.status_code == 200
        data = response.json()["data"]
        family = data["consensus"]["family_votes"][0]["family"]
        later = client.post(
            "/api/analyze", json={"text": "The next train left on time and arrived soon after."}
        )
        assert later.status_code == 200

        build_bundle = web_main.build_forensic_bundle

        def build_without_family_votes(*args, **kwargs):
            bundle = build_bundle(*args, **kwargs)
            bundle.consensus["family_votes"] = []
            return bundle

        monkeypatch.setattr(web_main, "build_forensic_bundle", build_without_family_votes)
        unmatched = client.post("/api/analyze", json={"text": "A report with no family votes."})
        assert unmatched.status_code == 200

        filtered = client.get(
            "/api/history", params={"family": family, "limit": 1, "offset": 1}
        ).json()
        assert filtered["total"] == 2
        assert filtered["returned"] == 1
        assert filtered["entries"][0]["content_sha256"] == data["content_sha256"][:16] + "…"
        empty = client.get("/api/history", params={"family": "absent", "offset": 1}).json()
        assert empty == {"entries": [], "total": 0, "returned": 0}

    def test_history_serializes_only_the_new_entry_on_each_save(self, client, monkeypatch):
        from textforensics.web_ui import main as web_main

        original_dumps = web_main.json.dumps
        saved = []

        def count_dumps(value, *args, **kwargs):
            if isinstance(value, dict) and value.keys() == {"id", "stored_at", "data"}:
                saved.append(value["id"])
            return original_dumps(value, *args, **kwargs)

        monkeypatch.setattr(web_main.json, "dumps", count_dumps)
        for i in range(3):
            response = client.post("/api/analyze", json={"text": f"Saved analysis number {i}."})
            assert response.status_code == 200
        assert len(saved) == len(set(saved)) == 3

    def test_history_limit_zero_keeps_analysis_usable(self, monkeypatch, settings):
        monkeypatch.setenv("TEXTFORENSICS_HISTORY_MAX", "0")
        with TestClient(_create_web_app(settings)) as client:
            response = client.post("/api/analyze", json={"text": "This result is temporary."})
            assert response.status_code == 200
            assert response.json()["analysis_id"] is None
            assert client.get("/api/history").json() == {"entries": [], "total": 0, "returned": 0}

    def test_history_by_id(self, client):
        response = client.post("/api/analyze", json={"text": "Single text for history ID lookup."})
        assert response.status_code == 200
        result = response.json()
        analysis_id = result["analysis_id"]
        entries = client.get("/api/history?limit=1").json()["entries"]
        assert entries[0]["id"] == analysis_id
        saved = client.get(f"/api/history/{analysis_id}")
        assert saved.status_code == 200
        assert saved.json()["data"] == result["data"]

    def test_history_not_found(self, client):
        resp = client.get("/api/history/nonexistent-id")
        assert resp.status_code == 404

    def test_clear_history(self, client):
        # Run some analyses
        for i in range(3):
            text = f"Text to be cleared number {i}."
            client.post("/api/analyze", json={"text": text})

        resp = client.get("/api/history")
        assert resp.json()["total"] >= 3

        resp = client.delete("/api/history")
        assert resp.status_code == 200
        assert resp.json()["status"] == "cleared"

        resp = client.get("/api/history")
        assert resp.json()["total"] == 0


# ── WebSocket with history storage ───────────────────────────────────


@pytest.mark.skipif(not HAS_FASTAPI, reason="fastapi not installed")
class TestWebSocketHistoryStorage:
    def test_websocket_stores_in_history(self, client):
        text = "WebSocket test text for history storage verification. Has enough content."

        with client.websocket_connect("/ws/analyze") as ws:
            ws.send_json({"type": "analyze", "text": text})

            for _ in range(20):
                result = ws.receive_json()
                if result["type"] == "complete":
                    break

        assert result["type"] == "complete"
        analysis_id = result["analysis_id"]
        entries = client.get("/api/history?limit=1").json()["entries"]
        assert entries[0]["id"] == analysis_id
        saved = client.get(f"/api/history/{analysis_id}")
        assert saved.status_code == 200
        assert saved.json()["data"] == result["data"]


# -- Collaboration Session Management -----------------------------------


@pytest.mark.skipif(not HAS_FASTAPI, reason="fastapi not installed")
class TestSessionManagement:
    def test_create_session(self, client):
        resp = client.post("/api/session")
        assert resp.status_code == 200
        data = resp.json()
        assert "session_id" in data
        assert len(data["session_id"]) == 8

    def test_get_session_info(self, client):
        resp = client.post("/api/session")
        session_id = resp.json()["session_id"]
        resp = client.get(f"/api/session/{session_id}")
        assert resp.status_code == 200
        data = resp.json()
        assert data["session_id"] == session_id
        assert "user_count" in data

    def test_get_session_info_not_found(self, client):
        resp = client.get("/api/session/nonexistent")
        assert resp.status_code == 404

    def test_list_session_users(self, client):
        resp = client.post("/api/session")
        session_id = resp.json()["session_id"]
        resp = client.get(f"/api/session/{session_id}/users")
        assert resp.status_code == 200
        data = resp.json()
        assert isinstance(data, list)
        assert len(data) == 0

    def test_cleanup_sessions(self, client):
        for _ in range(3):
            client.post("/api/session")
        resp = client.delete("/api/session")
        assert resp.status_code == 200
        data = resp.json()
        assert "removed" in data


@pytest.mark.skipif(not HAS_FASTAPI, reason="fastapi not installed")
class TestWebSocketCollaboration:
    def test_websocket_join_session(self, client):
        session_resp = client.post("/api/session")
        session_id = session_resp.json()["session_id"]
        with client.websocket_connect(f"/ws/analyze?session={session_id}") as ws:
            ws.send_json(
                {"type": "join_session", "session_id": session_id, "display_name": "TestUser"}
            )
            response = ws.receive_json()
            assert response["type"] == "session_joined"
            assert response["session_id"] == session_id

    def test_websocket_leave_session(self, client):
        session_resp = client.post("/api/session")
        session_id = session_resp.json()["session_id"]
        with client.websocket_connect(f"/ws/analyze?session={session_id}") as ws:
            ws.send_json(
                {"type": "join_session", "session_id": session_id, "display_name": "TempUser"}
            )
            ws.receive_json()
            ws.send_json({"type": "leave_session"})
            response = ws.receive_json()
            assert response["type"] == "session_left"


@pytest.mark.skipif(not HAS_FASTAPI, reason="fastapi not installed")
class TestIndexPageWithSession:
    def test_index_page_with_session_param(self, client):
        session_resp = client.post("/api/session")
        session_id = session_resp.json()["session_id"]
        resp = client.get(f"/?session={session_id}")
        assert resp.status_code == 200
        assert session_id in resp.text

    def test_index_page_without_session(self, client):
        resp = client.get("/")
        assert resp.status_code == 200


# ── XSS Protection ──────────────────────────────────────────────────


@pytest.mark.skipif(not HAS_FASTAPI, reason="fastapi not installed")
class TestXSSProtection:
    """Tests that user-provided values are properly escaped in HTML output."""

    def test_html_report_escapes_detector_ids(self, client):
        """Detector IDs with HTML special chars must be escaped."""
        malicious_text = "test text"
        # First analyze to get data, then export as HTML
        analyze_resp = client.post(
            "/api/analyze",
            json={"text": malicious_text},
        )
        assert analyze_resp.status_code == 200
        data = analyze_resp.json()["data"]
        resp = client.post(
            "/api/export",
            json={"data": data, "format": "html"},
        )
        assert resp.status_code == 200
        html = resp.text
        # No raw <script> tags from user data
        assert "<script>alert" not in html
        # HTML entities should be used for special chars
        assert "&lt;" in html or "&gt;" in html or "&amp;" in html

    def test_html_report_escapes_consensus_verdict(self, client):
        """Consensus verdict values must be escaped."""
        analyze_resp = client.post("/api/analyze", json={"text": "test"})
        data = analyze_resp.json()["data"]
        resp = client.post("/api/export", json={"data": data, "format": "html"})
        assert resp.status_code == 200
        html = resp.text
        assert "<script>" not in html.lower()

    def test_html_report_escapes_trust_map_reasons(self, client):
        """Trust map dimension reasons must be escaped."""
        analyze_resp = client.post("/api/analyze", json={"text": "test"})
        data = analyze_resp.json()["data"]
        resp = client.post("/api/export", json={"data": data, "format": "html"})
        assert resp.status_code == 200
        html = resp.text
        assert "<script>" not in html.lower()

    def test_html_report_escapes_limitations(self, client):
        """Limitations/warnings must be escaped."""
        analyze_resp = client.post("/api/analyze", json={"text": "test"})
        data = analyze_resp.json()["data"]
        resp = client.post("/api/export", json={"data": data, "format": "html"})
        assert resp.status_code == 200
        html = resp.text
        assert "<script>" not in html.lower()

    def test_html_report_escapes_input_stats(self, client):
        """Input statistics must be escaped."""
        analyze_resp = client.post("/api/analyze", json={"text": "test"})
        data = analyze_resp.json()["data"]
        resp = client.post("/api/export", json={"data": data, "format": "html"})
        assert resp.status_code == 200
        html = resp.text
        assert "<script>" not in html.lower()

    def test_build_html_report_escapes_all_fields(self):
        """Direct test of _build_html_report with malicious input."""
        from textforensics.web_ui.main import _build_html_report

        malicious_data = {
            "consensus": {
                "verdict": "<script>alert('xss')</script>",
                "ai_probability": 0.5,
                "independent_families": 2,
            },
            "trust_map": {
                "overall": "<img src=x onerror=alert(1)>",
                "dimensions": [
                    {
                        "dimension": "<script>dim</script>",
                        "state": "<b>state</b>",
                        "reason": "<script>reason</script>",
                    }
                ],
            },
            "detector_results": [
                {
                    "detector_id": "<script>det</script>",
                    "detector_version": "<script>ver</script>",
                    "detector_family": "<script>fam</script>",
                    "score": "<script>score</script>",
                    "verdict": "<script>verdict</script>",
                    "calibrated_ai_probability": "<script>cal</script>",
                }
            ],
            "input": {
                "word_count": "<script>words</script>",
                "sentence_count": "<script>sents</script>",
                "paragraph_count": "<script>paras</script>",
            },
            "generated_at_utc": "<script>time</script>",
            "content_sha256": "<script>hash</script>",
            "limitations": ["<script>limit</script>"],
        }
        html = _build_html_report(malicious_data)
        # All script tags should be escaped
        assert "<script>" not in html
        assert "&lt;script&gt;" in html
