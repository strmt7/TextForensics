"""Declared input conditions travel with each report and case."""

import asyncio
import json

import pytest

from textforensics.conditions import extract_conditions
from textforensics.report import build_forensic_bundle

TEXT = "We measured the level at the bridge and recorded it in the notebook."
DECLARED = {
    "language": " FR-ca ",
    "domain_genre": "email",
    "editing_regime": "human_only",
    "human_population": "volunteer observers",
    "generator": None,
}


def test_invalid_declaration_precedes_detector_execution(monkeypatch):
    def unexpected(*args, **kwargs):
        pytest.fail("A detector ran for an invalid declaration")

    monkeypatch.setattr("textforensics.report.execute_detector", unexpected)
    with pytest.raises(ValueError, match="Unknown declared condition"):
        build_forensic_bundle(TEXT, declared_conditions={"unsupported": "value"})


def test_stream_recovers_after_invalid_conditions_and_profile():
    pytest.importorskip("fastapi")
    from textforensics.web_ui.main import create_web_app

    requests = [
        {"declared_conditions": {"language": "invalid tag"}},
        {"analysis_profile": "unknown"},
        {"declared_conditions": DECLARED},
    ]
    events = iter(
        [
            {"type": "websocket.connect"},
            *(
                {
                    "type": "websocket.receive",
                    "text": json.dumps({"type": "analyze", "text": TEXT, **r}),
                }
                for r in requests
            ),
            {"type": "websocket.disconnect", "code": 1000},
        ]
    )
    replies = []

    async def receive():
        return next(events)

    async def send(event):
        if event["type"] == "websocket.send":
            replies.append(json.loads(event["text"]))

    scope = {
        "type": "websocket",
        "path": "/ws/analyze",
        "scheme": "ws",
        "query_string": b"",
        "headers": [(b"host", b"testserver")],
    }
    asyncio.run(create_web_app()(scope, receive, send))
    assert [r["error_code"] for r in replies if r["type"] == "error"] == [
        "invalid_request",
        "invalid_request",
    ]
    assert [r["type"] for r in replies[:3]] == ["error", "error", "started"]
    assert replies[-1]["type"] == "complete"
    assert (
        replies[-1]["data"]["input_conditions"]
        == extract_conditions(TEXT, declared=DECLARED).to_dict()
    )


@pytest.mark.parametrize("declared", [DECLARED, {"language": None}])
def test_report_and_case_conditions_across_http_and_browser(declared):
    pytest.importorskip("fastapi")
    from fastapi.testclient import TestClient

    from textforensics.api import create_app
    from textforensics.web_ui.main import create_web_app

    expected = extract_conditions(TEXT, declared=declared).to_dict()
    payload = {"text": TEXT, "declared_conditions": declared}
    bad = {"text": TEXT, "declared_conditions": {"language": "not a language tag"}}
    with TestClient(create_app()) as api:
        for route in ("/v1/report", "/v1/case"):
            assert api.post(route, json=bad).status_code == 422
            response = api.post(route, json=payload)
            assert response.status_code == 200
            data = response.json()
            assert data.get("forensic_bundle", data)["input_conditions"] == expected

    with TestClient(create_web_app()) as browser:
        for route, status in (("/api/report", 400), ("/api/analyze", 422)):
            assert browser.post(route, json=bad).status_code == status
            response = browser.post(route, json=payload)
            assert response.status_code == 200
            data = response.json()
            assert data.get("data", data)["input_conditions"] == expected
        with browser.websocket_connect("/ws/analyze") as ws:
            for invalid in (bad, {"text": TEXT, "declared_conditions": []}):
                ws.send_json({"type": "analyze", **invalid})
                assert ws.receive_json()["type"] == "error"
            ws.send_json({"type": "analyze", **payload})
            assert ws.receive_json()["type"] == "started"
            frame = ws.receive_json()
            while frame["type"] == "detector_result":
                frame = ws.receive_json()
            assert frame["type"] == "complete"
            assert frame["data"]["input_conditions"] == expected


def test_mcp_conditions_match_python_reports_and_cases():
    pytest.importorskip("mcp")
    from textforensics.mcp_server import _server

    server = _server()
    expected = extract_conditions(TEXT, declared=DECLARED).to_dict()
    for tool in ("build_forensic_report", "build_case_file"):
        result = asyncio.run(
            server.call_tool(tool, {"text": TEXT, "declared_conditions": DECLARED})
        )
        data = json.loads(result.content[0].text)
        assert data.get("forensic_bundle", data)["input_conditions"] == expected
