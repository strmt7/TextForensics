from __future__ import annotations

import asyncio
import io
import json

import pytest

from textforensics.analysis_input import CANONICAL_LF, prepare_analysis_text
from textforensics.casefile import replay_case_file, seal_case_file, verify_case_file
from textforensics.cli import main
from textforensics.detectors import BuiltinHeuristicDetector, run_all_detectors
from textforensics.report import build_forensic_bundle
from textforensics.verify import verify_case_file as verify_independently

TEXT = (
    "I tested the device twice yesterday and wrote down what changed. "
    "The second run was warmer, so I plan to repeat it before drawing conclusions.\n\n"
    "My notes mention cafe\u0301, and the sample included a Japanese phrase. "
    "観察はまだ終わっていません。 I will compare the readings tomorrow."
)
BARE_CR = TEXT.replace("\n", "\r")
CRLF = TEXT.replace("\n", "\r\n")


def _assert_same_analysis(bundle, expected):
    assert bundle["content_sha256"] == expected["content_sha256"]
    assert bundle["input"] == expected["input"]
    assert bundle["input_conditions"] == expected["input_conditions"]
    assert [
        (row["detector_id"], row["score"], row["verdict"]) for row in bundle["detector_results"]
    ] == [
        (row["detector_id"], row["score"], row["verdict"]) for row in expected["detector_results"]
    ]


@pytest.fixture
def canonical_bundle():
    return build_forensic_bundle(TEXT, analysis_profile=CANONICAL_LF).to_dict()


@pytest.mark.parametrize("text", [BARE_CR, CRLF])
def test_canonical_profile_matches_lf_in_reports_and_case_replay(text, canonical_bundle):
    bundle = build_forensic_bundle(text, analysis_profile=CANONICAL_LF).to_dict()
    _assert_same_analysis(bundle, canonical_bundle)
    assert bundle["input"]["analysis_profile"] == CANONICAL_LF
    assert bundle["input"]["paragraph_count"] == 2
    assert bundle["robustness"] == canonical_bundle["robustness"]
    case = seal_case_file(bundle)
    assert verify_case_file(case)["valid"]
    assert verify_independently(case)["valid"]
    for equivalent in (TEXT, BARE_CR, CRLF):
        replay = replay_case_file(case, text=equivalent, detectors=[BuiltinHeuristicDetector()])
        assert replay["replay_outcome"] == "reproduced", replay
        assert replay["checks"]["text"]["status"] == "matched"


def test_legacy_replay_preserves_bare_cr_even_when_lf_matches_the_hash():
    lf = f"{TEXT}\n{TEXT}"
    bare_cr = lf.replace("\n", "\r")
    bundle = build_forensic_bundle(bare_cr).to_dict()
    assert "analysis_profile" not in bundle["input"]
    assert bundle["input"]["paragraph_count"] == 1
    assert bundle["content_sha256"] == build_forensic_bundle(lf).content_sha256
    case = seal_case_file(bundle)
    assert verify_independently(case)["valid"]
    assert replay_case_file(case, text=bare_cr, detectors=[BuiltinHeuristicDetector()])["valid"]
    replay = replay_case_file(case, text=lf, detectors=[BuiltinHeuristicDetector()])
    assert replay["checks"]["text"]["status"] == "matched"
    assert replay["replay_outcome"] == "failed"
    assert (
        replay["checks"]["detectors"]["detectors"][BuiltinHeuristicDetector.detector_id][
            "score_match"
        ]
        is False
    )


@pytest.mark.parametrize("profile", [None, "canonical-lf/v2", {}])
def test_explicit_invalid_profile_is_rejected_by_both_case_verifiers(profile, canonical_bundle):
    case = seal_case_file(canonical_bundle)
    bundle = case["forensic_bundle"]
    bundle["input"]["analysis_profile"] = profile
    with pytest.raises(ValueError, match="unsupported analysis profile"):
        seal_case_file(bundle)
    assert "invalid_or_nonportable_forensic_bundle" in verify_case_file(case)["errors"]
    assert "input.analysis_profile is unsupported" in verify_independently(case)["errors"]
    replay = replay_case_file(case, text=BARE_CR, detectors=[BuiltinHeuristicDetector()])
    assert replay["checks"]["detectors"]["reason"] == "unsupported_analysis_profile"


def test_canonical_profile_requires_prepared_text_with_precomputed_rows(canonical_bundle):
    observations = run_all_detectors(TEXT)
    with pytest.raises(ValueError, match="Precomputed observations require text prepared"):
        build_forensic_bundle(BARE_CR, observations=observations, analysis_profile=CANONICAL_LF)
    bundle = build_forensic_bundle(TEXT, observations=observations, analysis_profile=CANONICAL_LF)
    _assert_same_analysis(bundle.to_dict(), canonical_bundle)
    with pytest.raises(ValueError, match="Unsupported analysis profile"):
        build_forensic_bundle(TEXT, analysis_profile="canonical-lf/v2")


def test_canonical_profile_preserves_unicode_codepoints_and_spacing():
    assert (
        prepare_analysis_text(" cafe\u0301\r\n\u2029観察\r.", CANONICAL_LF)
        == " cafe\u0301\n\u2029観察\n."
    )


def test_cli_profile_matches_for_file_stdin_and_case_export(
    tmp_path, monkeypatch, capsys, canonical_bundle
):
    path = tmp_path / "input.txt"
    path.write_bytes(BARE_CR.encode())
    args = ["report", "--analysis-profile", CANONICAL_LF]
    monkeypatch.setattr("sys.argv", ["textforensics", *args, "--file", str(path)])
    assert main() == 0
    _assert_same_analysis(json.loads(capsys.readouterr().out), canonical_bundle)
    monkeypatch.setattr("sys.stdin", io.StringIO(BARE_CR))
    monkeypatch.setattr("sys.argv", ["textforensics", *args])
    assert main() == 0
    _assert_same_analysis(json.loads(capsys.readouterr().out), canonical_bundle)
    output = tmp_path / "case.json"
    monkeypatch.setattr(
        "sys.argv",
        [
            "textforensics",
            "case",
            "export",
            "--file",
            str(path),
            "--output",
            str(output),
            "--analysis-profile",
            CANONICAL_LF,
        ],
    )
    assert main() == 0
    _assert_same_analysis(json.loads(output.read_text())["forensic_bundle"], canonical_bundle)


def test_http_profile_matches_for_report_and_case(canonical_bundle):
    pytest.importorskip("fastapi")
    from fastapi.testclient import TestClient

    from textforensics.api import create_app

    payload = {"text": CRLF, "analysis_profile": CANONICAL_LF}
    with TestClient(create_app()) as client:
        report = client.post("/v1/report", json=payload)
        assert report.status_code == 200
        _assert_same_analysis(report.json(), canonical_bundle)
        case = client.post("/v1/case", json=payload)
        assert case.status_code == 200
        _assert_same_analysis(case.json()["forensic_bundle"], canonical_bundle)
        assert (
            client.post("/v1/report", json={**payload, "analysis_profile": []}).status_code == 422
        )


def test_browser_profile_uses_prepared_observations_in_streaming(canonical_bundle):
    pytest.importorskip("fastapi")
    from fastapi.testclient import TestClient

    from textforensics.web_ui.main import create_web_app

    payload = {"text": BARE_CR, "analysis_profile": CANONICAL_LF}
    with TestClient(create_web_app()) as client:
        report = client.post("/api/report", json=payload)
        assert report.status_code == 200
        _assert_same_analysis(report.json(), canonical_bundle)
        batch = client.post("/api/analyze", json=payload)
        assert batch.status_code == 200
        _assert_same_analysis(batch.json()["data"], canonical_bundle)
        with client.websocket_connect("/ws/analyze") as ws:
            ws.send_json({"type": "analyze", **payload, "analysis_profile": []})
            assert ws.receive_json()["type"] == "error"
            ws.send_json({"type": "analyze", **payload})
            assert ws.receive_json()["type"] == "started"
            rows = []
            for _ in canonical_bundle["detector_results"]:
                frame = ws.receive_json()
                assert frame["type"] == "detector_result"
                rows.append(frame["data"])
            frame = ws.receive_json()
            assert frame["type"] == "complete"
            _assert_same_analysis(frame["data"], canonical_bundle)
            assert [(row["score"], row["verdict"]) for row in rows] == [
                (row["score"], row["verdict"]) for row in frame["data"]["detector_results"]
            ]


def test_mcp_profile_matches_for_report_and_case(canonical_bundle):
    pytest.importorskip("mcp")
    from textforensics.mcp_server import _server

    server = _server()

    async def call(tool):
        result = await server.call_tool(tool, {"text": BARE_CR, "analysis_profile": CANONICAL_LF})
        return json.loads(result.content[0].text)

    _assert_same_analysis(asyncio.run(call("build_forensic_report")), canonical_bundle)
    _assert_same_analysis(asyncio.run(call("build_case_file"))["forensic_bundle"], canonical_bundle)
