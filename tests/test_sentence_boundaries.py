"""Exercise the two boundary profiles through Python and the CLI."""

import hashlib
import json
import subprocess
import sys
from unicodedata import unidata_version

import pytest

from textforensics.analysis_input import CANONICAL_LF
from textforensics.mixed_origin import build_mixed_origin_report
from textforensics.sentence_boundaries import (
    LEGACY_SENTENCE_PROFILE,
    UNICODE_SENTENCE_PROFILE,
    build_sentence_boundary_map,
)

TEXT = "  🪶 Дуб.\r\nДуб. Café! Étage. ٢ шага.  "


def test_boundary_map_uses_original_code_points():
    result = build_sentence_boundary_map(TEXT)
    assert result["sentence_profile"] == UNICODE_SENTENCE_PROFILE
    assert result["unicode_version"] == unidata_version
    assert result["offset_unit"] == "unicode_code_point"
    assert result["input"] == {
        "analysis_profile": "verbatim/v1",
        "char_count": len(TEXT),
        "sha256": hashlib.sha256(TEXT.encode()).hexdigest(),
    }
    assert [TEXT[start:end] for start, end in result["spans"]] == [
        "🪶 Дуб.",
        "Дуб.",
        "Café!",
        "Étage.",
        "٢ шага.",
    ]
    assert TEXT not in json.dumps(result, ensure_ascii=False)


def test_legacy_boundaries_match_the_mixed_origin_report():
    result = build_sentence_boundary_map(TEXT, sentence_profile=LEGACY_SENTENCE_PROFILE)
    report = build_mixed_origin_report(TEXT)
    assert report["input"]["content_hash"] == "sha256:" + result["input"]["sha256"]
    assert result["spans"] == [segment["span"] for segment in report["segments"]]
    assert result["spans"] != build_sentence_boundary_map(TEXT)["spans"]


def test_cli_preserves_newlines_in_files_and_stdin(tmp_path):
    source = tmp_path / "draft.txt"
    source.write_bytes(TEXT.encode("utf-8"))
    cli = [sys.executable, "-m", "textforensics.cli", "localize", "boundaries"]
    piped = subprocess.check_output(cli, input=source.read_bytes())
    assert json.loads(piped) == build_sentence_boundary_map(TEXT)
    target = tmp_path / "ranges.json"
    subprocess.run([*cli, str(source), "-o", str(target)], check=True, capture_output=True)
    assert target.read_bytes() == piped

    normalized = json.loads(
        subprocess.check_output(
            [
                *cli,
                "--analysis-profile",
                CANONICAL_LF,
                "--sentence-profile",
                LEGACY_SENTENCE_PROFILE,
                "--file",
                str(source),
            ]
        )
    )
    assert normalized == build_sentence_boundary_map(
        TEXT, sentence_profile=LEGACY_SENTENCE_PROFILE, analysis_profile=CANONICAL_LF
    )
    assert normalized["input"]["char_count"] == len(TEXT) - 1

    rejected = subprocess.run([*cli, str(source), "-o", str(source)], capture_output=True)
    assert rejected.returncode == 3
    assert source.read_bytes() == TEXT.encode("utf-8")


def test_boundary_map_refuses_unknown_profile():
    with pytest.raises(ValueError, match="Unsupported sentence profile"):
        build_sentence_boundary_map(TEXT, sentence_profile="unknown/v1")
