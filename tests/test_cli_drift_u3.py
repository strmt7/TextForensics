"""CLI tests for ``tf drift run`` / ``tf drift status`` (U3).

The tests inject small fake ``textforensics.probe_corpus`` /
``textforensics.probe_metrics`` modules (built from the same closed-form
helpers as tests/test_probe_runs.py) so the CLI dispatch stays hermetic
and fast, including the missing-module exit path. The real modules have
merged (frozen probe corpus v1.0.0); the fakes exist only to keep these
tests independent of the corpus data.
"""

from __future__ import annotations

import hashlib
import json
import sys
import types
from importlib.resources import files
from pathlib import Path

import pytest

from tests.test_probe_runs import (
    _abstention_rate,
    _brier,
    _coverage_shortfall_pp,
    _ece,
    _flip_summary,
    _fpr_at_threshold,
    _holm_adjusted,
    _ks_pvalue,
    _ks_statistic,
    _metadata_diff,
    _psi,
    _set_coverage,
    _tpr_at_fpr,
    _wilson_ci,
    _worst_slice_fpr,
)
from tests.test_probe_runs_e2e import StubDetector, _build_corpus
from textforensics.cli import _run, build_parser, main
from textforensics.config import Settings
from textforensics.constants import EXIT_ERROR
from textforensics.probe_corpus import load_corpus_texts, load_holdback
from textforensics.validation import ValidationRegistry

BUILTIN_ID = "textforensics/builtin-heuristic"


def _write_fixture_files(tmp_path: Path):
    manifest, texts, holdback = _build_corpus()
    manifest_path = tmp_path / "manifest.json"
    texts_path = tmp_path / "corpus.jsonl"
    holdback_path = tmp_path / "holdback.jsonl"
    texts_path.write_text(
        "".join(json.dumps({"item_id": k, "text": v}) + "\n" for k, v in texts.items()),
        encoding="utf-8",
    )
    holdback_path.write_text(
        "".join(json.dumps({"item_id": k, **v}) + "\n" for k, v in holdback.items()),
        encoding="utf-8",
    )
    manifest["corpus_file_sha256"] = hashlib.sha256(texts_path.read_bytes()).hexdigest()
    manifest["holdback_sha256"] = hashlib.sha256(holdback_path.read_bytes()).hexdigest()
    manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
    return manifest, manifest_path, texts_path, holdback_path


def _fake_probe_corpus_module(*, fail_verification: bool = False):
    module = types.ModuleType("textforensics.probe_corpus")

    class FakeManifest:
        def __init__(self, data):
            self._data = data
            self.version = data["version"]
            self.corpus_file_sha256 = data["corpus_file_sha256"]
            self.holdback_sha256 = data["holdback_sha256"]

        @classmethod
        def from_dict(cls, data):
            return cls(data)

    def verify_corpus_files(corpus_path, holdback_path, manifest):
        if fail_verification:
            return ["synthetic verification failure (test double)"]
        texts = load_corpus_texts(corpus_path)
        labels = load_holdback(holdback_path)
        problems = []
        for item in manifest._data["items"]:
            if item["item_id"] not in texts:
                problems.append(f"missing text for {item['item_id']}")
            if item["item_id"] not in labels:
                problems.append(f"missing holdback for {item['item_id']}")
        return problems

    module.ProbeCorpusManifest = FakeManifest
    module.verify_corpus_files = verify_corpus_files
    module.load_corpus_texts = load_corpus_texts
    module.load_holdback = load_holdback
    return module


def _fake_probe_metrics_module():
    module = types.ModuleType("textforensics.probe_metrics")
    for name, fn in {
        "wilson_ci": _wilson_ci,
        "ks_statistic": _ks_statistic,
        "ks_pvalue": _ks_pvalue,
        "psi": _psi,
        "flip_summary": _flip_summary,
        "ece": _ece,
        "brier": _brier,
        "set_coverage": _set_coverage,
        "coverage_shortfall_pp": _coverage_shortfall_pp,
        "fpr_at_threshold": _fpr_at_threshold,
        "worst_slice_fpr": _worst_slice_fpr,
        "tpr_at_fpr": _tpr_at_fpr,
        "abstention_rate": _abstention_rate,
        "metadata_diff": _metadata_diff,
        "holm_adjusted": _holm_adjusted,
    }.items():
        setattr(module, name, fn)
    return module


@pytest.fixture
def fake_modules(monkeypatch):
    fake_corpus = _fake_probe_corpus_module()
    fake_metrics = _fake_probe_metrics_module()
    monkeypatch.setitem(sys.modules, "textforensics.probe_corpus", fake_corpus)
    monkeypatch.setitem(sys.modules, "textforensics.probe_metrics", fake_metrics)
    # `from . import probe_corpus` prefers the package attribute over
    # sys.modules once the real module was imported (e.g. by the
    # corpus tests in the same process), so patch the attribute too.
    import textforensics

    monkeypatch.setattr(textforensics, "probe_corpus", fake_corpus, raising=False)
    monkeypatch.setattr(textforensics, "probe_metrics", fake_metrics, raising=False)


def _cli(argv: list[str]) -> int:
    args = build_parser().parse_args(argv)
    return _run(args, Settings())


@pytest.mark.parametrize("invalid", ["manifest-array", "item-null", "missing-digest", "null-count"])
def test_drift_run_reports_malformed_manifest(tmp_path, monkeypatch, capsys, invalid):
    manifest, manifest_path, texts, holdback = _write_fixture_files(tmp_path)
    if invalid == "manifest-array":
        manifest = []
    elif invalid == "item-null":
        manifest["items"][0] = None
    elif invalid == "missing-digest":
        del manifest["items_sha256"]
    else:
        manifest["items"][0]["word_count"] = None
    manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
    result = tmp_path / "result.json"
    history = tmp_path / "runs"
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "textforensics",
            "drift",
            "run",
            "--manifest",
            str(manifest_path),
            "--texts",
            str(texts),
            "--holdback",
            str(holdback),
            "--output",
            str(result),
            "--runs-dir",
            str(history),
        ],
    )

    assert main() == EXIT_ERROR
    expected = {
        "manifest-array": "probe corpus manifest",
        "item-null": "probe corpus item",
        "missing-digest": "probe corpus manifest",
        "null-count": "word_count must be an integer",
    }[invalid]
    assert expected in capsys.readouterr().err
    assert not result.exists()
    assert not history.exists()


def _registry_file(tmp_path: Path, detector_id: str = BUILTIN_ID) -> Path:
    from tests.test_validation_trustmap import make_record_dict, registry_of

    path = tmp_path / "registry.json"
    record = make_record_dict(detector_id=detector_id, detector_version="0.1.0")
    registry_of(record).save(path)
    return path


def test_drift_snapshot_protects_the_default_corpus(tmp_path, monkeypatch):
    original = files("textforensics").joinpath("data", "drift_corpus.json").read_bytes()
    corpus = tmp_path / "data" / "drift_corpus.json"
    corpus.parent.mkdir()
    corpus.write_bytes(original)
    monkeypatch.setattr("textforensics.cli.files", lambda package: tmp_path)

    with pytest.raises(ValueError, match="Choose a drift output path distinct from the input file"):
        _cli(["drift", "snapshot", "--output", str(corpus)])
    assert corpus.read_bytes() == original


def test_drift_run_without_corpus_module_exits_2(tmp_path, monkeypatch, capsys):
    manifest, manifest_path, texts_path, holdback_path = _write_fixture_files(tmp_path)
    # Block the import: a None entry in sys.modules makes `import`
    # raise ImportError, and the package attribute must go too or
    # `from . import probe_corpus` returns the already-imported module
    # without importing (and the test would proceed past the guard).
    import textforensics

    monkeypatch.setitem(sys.modules, "textforensics.probe_corpus", None)
    monkeypatch.delattr(textforensics, "probe_corpus", raising=False)
    code = _cli(
        [
            "drift",
            "run",
            "--manifest",
            str(manifest_path),
            "--texts",
            str(texts_path),
            "--holdback",
            str(holdback_path),
            "--runs-dir",
            str(tmp_path / "runs"),
        ]
    )
    assert code == 2
    captured = capsys.readouterr()
    assert "is not available" in captured.err
    assert list((tmp_path / "runs").glob("run-*.json")) == []


def test_drift_run_full_succeeds(tmp_path, fake_modules, capsys):
    manifest, manifest_path, texts_path, holdback_path = _write_fixture_files(tmp_path)
    runs_dir = tmp_path / "runs"
    registry_path = _registry_file(tmp_path)
    code = _cli(
        [
            "drift",
            "run",
            "--manifest",
            str(manifest_path),
            "--texts",
            str(texts_path),
            "--holdback",
            str(holdback_path),
            "--runs-dir",
            str(runs_dir),
            "--registry",
            str(registry_path),
        ]
    )
    assert code == 0
    runs = list(runs_dir.glob("run-*.json"))
    assert len(runs) == 1
    run = json.loads(runs[0].read_text(encoding="utf-8"))
    # The builtin detector abstains on every synthetic lorem-ipsum item
    # (verified on main): the run is complete (every item attempted)
    # but support-ineligible, so it is NOT a baseline and cannot clear
    # demotions or advance temporal support (audit W4/S01).
    assert run["completeness"]["selected"] == 470
    assert run["completeness"]["attempted"] == 470
    assert run["completeness"]["succeeded"] == 0
    assert run["completeness"]["abstained"] == 470
    assert run["completeness"]["support_eligible"] is False
    assert run["is_baseline"] is False
    assert run["metrics"]["overall"]["n"] == 470
    assert "lorem ipsum" not in json.dumps(run)
    captured = capsys.readouterr()
    assert "baseline: no" in captured.out
    assert "longitudinal: 0 consecutive clean full run(s)" in captured.out


@pytest.mark.parametrize("changed", ["corpus", "holdback"])
def test_drift_run_requires_the_verified_input_bytes(
    tmp_path, fake_modules, monkeypatch, capsys, changed
):
    from textforensics import probe_corpus
    from textforensics.detectors import DetectorRegistry

    _, manifest, texts, holdback = _write_fixture_files(tmp_path)
    registry = _registry_file(tmp_path, detector_id=StubDetector.detector_id)
    saved_registry = registry.read_bytes()
    runs_dir = tmp_path / "runs"
    output = tmp_path / "output.json"
    detector = StubDetector()

    if changed == "corpus":
        verify = probe_corpus.verify_corpus_files

        def changed_after_verification(*args):
            problems = verify(*args)
            if not problems:
                texts.write_bytes(texts.read_bytes() + b"\n")
            return problems

        monkeypatch.setattr(probe_corpus, "verify_corpus_files", changed_after_verification)
    else:
        detect = detector.detect
        original = holdback.read_bytes()

        def changed_during_scoring(text):
            if holdback.read_bytes() == original:
                rows = original.splitlines()
                first = json.loads(rows[0])
                first["label"] = 1 if first["label"] == 0 else 0
                rows[0] = json.dumps(first).encode("utf-8")
                holdback.write_bytes(b"\n".join(rows) + b"\n")
            return detect(text)

        monkeypatch.setattr(detector, "detect", changed_during_scoring)

    monkeypatch.setattr(
        "textforensics.detectors.discover_detector_registry",
        lambda: DetectorRegistry(detectors={detector.detector_id: detector}),
    )
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "textforensics",
            "drift",
            "run",
            "--manifest",
            str(manifest),
            "--texts",
            str(texts),
            "--holdback",
            str(holdback),
            "--runs-dir",
            str(runs_dir),
            "--registry",
            str(registry),
            "--detector-id",
            detector.detector_id,
            "--output",
            str(output),
        ],
    )
    assert main() == 3
    assert f"{changed} file SHA-256 does not match the manifest" in capsys.readouterr().err
    assert not output.exists()
    assert not list(runs_dir.glob("run-*.json"))
    assert registry.read_bytes() == saved_registry


@pytest.mark.parametrize("registry_source", ["installed", "checkout-missing", "checkout-present"])
def test_complete_drift_run_resolves_its_default_registry(
    tmp_path, fake_modules, monkeypatch, capsys, registry_source
):
    from textforensics.detectors import DetectorRegistry

    _, manifest, texts, holdback = _write_fixture_files(tmp_path)
    history = tmp_path / "runs"
    source = tmp_path / "source"
    path = source / "docs" / "validation" / "registry.json"
    original = None
    if registry_source != "installed":
        source.mkdir()
    if registry_source == "checkout-present":
        path.parent.mkdir(parents=True)
        original = _registry_file(tmp_path, detector_id=StubDetector.detector_id).read_bytes()
        path.write_bytes(original)
    monkeypatch.setattr(
        "textforensics.cli._source_root", lambda: None if registry_source == "installed" else source
    )
    monkeypatch.setattr(
        "textforensics.detectors.discover_detector_registry",
        lambda: DetectorRegistry(detectors={StubDetector.detector_id: StubDetector()}),
    )
    assert (
        _cli(
            [
                "drift",
                "run",
                "--manifest",
                str(manifest),
                "--texts",
                str(texts),
                "--holdback",
                str(holdback),
                "--runs-dir",
                str(history),
                "--detector-id",
                StubDetector.detector_id,
            ]
        )
        == 0
    )
    (saved,) = history.glob("run-*.json")
    run = json.loads(saved.read_bytes())
    assert run["completeness"]["support_eligible"] is True
    assert run["is_baseline"] is True
    if registry_source == "checkout-present":
        assert path.read_bytes() == original
        assert path.with_name("registry.json.lock").exists()
    else:
        assert not path.parent.exists()
    capsys.readouterr()
    assert (
        _cli(
            [
                "drift",
                "status",
                "--detector-id",
                StubDetector.detector_id,
                "--runs-dir",
                str(history),
            ]
        )
        == 0
    )
    assert json.loads(capsys.readouterr().out)["total_runs"] == 1


def test_drift_run_protects_inputs_and_history_before_scoring(
    tmp_path, fake_modules, monkeypatch, capsys
):
    from textforensics.cli import main

    _, manifest, texts, holdback = _write_fixture_files(tmp_path)
    registry = _registry_file(tmp_path)
    history = tmp_path / "runs"
    destination = tmp_path / "run-export.json"
    base = [
        "drift",
        "run",
        "--manifest",
        str(manifest),
        "--texts",
        str(texts),
        "--holdback",
        str(holdback),
        "--registry",
        str(registry),
        "--runs-dir",
        str(history),
    ]
    assert _cli([*base, "-o", str(destination)]) == 0
    (saved,) = history.glob("run-*.json")
    assert destination.read_bytes() == saved.read_bytes()
    assert _cli([*base, "--dry-run", "-o", str(history / "summary.json")]) == 0
    capsys.readouterr()
    protected = {path: path.read_bytes() for path in (manifest, texts, holdback, registry, saved)}
    reserved = history / "run-duplicate.json"

    def unexpected_run(**options):
        pytest.fail("A rejected destination must stop the run before scoring.")

    monkeypatch.setattr("textforensics.probe_runs.perform_probe_run", unexpected_run)
    for path in (*protected, reserved):
        monkeypatch.setattr(sys, "argv", ["textforensics", *base, "--dry-run", "-o", str(path)])
        assert main() == 3
        captured = capsys.readouterr()
        assert "output path" in captured.err
        assert not captured.out
        assert {file: file.read_bytes() for file in protected} == protected
    assert not reserved.exists()
    assert list(history.glob("run-*.json")) == [saved]


@pytest.fixture
def drift_output_base(tmp_path, fake_modules):
    _, manifest, texts, holdback = _write_fixture_files(tmp_path)
    registry = _registry_file(tmp_path)
    return [
        "drift",
        "run",
        "--manifest",
        str(manifest),
        "--texts",
        str(texts),
        "--holdback",
        str(holdback),
        "--registry",
        str(registry),
    ]


@pytest.mark.parametrize(
    ("kind", "dry_run"),
    [
        ("directory", False),
        ("missing-parent", False),
        ("file-parent", False),
        ("shared-parent", True),
    ],
)
def test_drift_run_rejects_unusable_export_before_scoring(
    tmp_path, drift_output_base, monkeypatch, capsys, kind, dry_run
):
    history = tmp_path / "shared-parent" / "history"
    obstacle = tmp_path / kind
    if kind == "directory":
        obstacle.mkdir()
        output = obstacle
    else:
        if kind == "file-parent":
            obstacle.write_bytes(b"original")
        output = obstacle / "report.json"

    def unexpected_run(**options):
        pytest.fail("an unusable export destination must stop before scoring")

    monkeypatch.setattr("textforensics.probe_runs.perform_probe_run", unexpected_run)
    command = ["textforensics", *drift_output_base, "--runs-dir", str(history), "-o", str(output)]
    if dry_run:
        command.append("--dry-run")
    monkeypatch.setattr(sys, "argv", command)

    assert main() == EXIT_ERROR
    captured = capsys.readouterr()
    assert not captured.out
    assert obstacle.name in captured.err
    assert not history.exists()
    if kind == "file-parent":
        assert obstacle.read_bytes() == b"original"


@pytest.mark.parametrize("dry_run", [False, True])
@pytest.mark.parametrize("use_ancestor", [False, True])
def test_drift_run_reserves_future_history_directories(
    tmp_path, drift_output_base, monkeypatch, capsys, dry_run, use_ancestor
):
    parent = tmp_path / "new-parent"
    history = parent / "history"
    output = parent if use_ancestor else history
    if not use_ancestor:
        parent.mkdir()

    def unexpected_run(**options):
        pytest.fail("a reserved history directory must be rejected before scoring")

    monkeypatch.setattr("textforensics.probe_runs.perform_probe_run", unexpected_run)
    command = ["textforensics", *drift_output_base, "--runs-dir", str(history), "-o", str(output)]
    if dry_run:
        command.append("--dry-run")
    monkeypatch.setattr(sys, "argv", command)

    assert main() == EXIT_ERROR
    captured = capsys.readouterr()
    assert not captured.out
    assert str(output) in captured.err
    assert "run-history directory" in captured.err
    assert not output.exists()


@pytest.mark.parametrize("within_history", [False, True])
def test_live_drift_run_can_create_parent_shared_with_export(
    tmp_path, drift_output_base, capsys, within_history
):
    parent = tmp_path / "new-parent"
    history = parent / "history"
    output = (history if within_history else parent) / "report.json"

    assert not parent.exists()
    assert _cli([*drift_output_base, "--runs-dir", str(history), "-o", str(output)]) == 0

    (saved,) = history.glob("run-*.json")
    assert saved.read_bytes() == output.read_bytes()
    assert saved.name in capsys.readouterr().out


@pytest.mark.parametrize("dry_run", [False, True])
def test_drift_run_reports_saved_manifest_if_export_fails(
    tmp_path, drift_output_base, monkeypatch, capsys, dry_run
):
    history, output = tmp_path / "history", tmp_path / "report.json"

    def fail_export(path, payload):
        assert path == str(output)
        raise OSError("export interrupted")

    monkeypatch.setattr("textforensics.cli._write_json", fail_export)
    command = ["textforensics", *drift_output_base, "--runs-dir", str(history), "-o", str(output)]
    if dry_run:
        command.append("--dry-run")
    monkeypatch.setattr(sys, "argv", command)

    assert main() == EXIT_ERROR
    captured = capsys.readouterr()
    assert captured.out == ""
    assert "export interrupted" in captured.err
    assert not output.exists()
    if dry_run:
        assert not history.exists()
        assert "Probe run saved" not in captured.err
    else:
        (saved,) = history.glob("run-*.json")
        assert str(history) in captured.err and saved.name in captured.err


def test_drift_run_history_protects_symlinks_in_both_directions(tmp_path):
    from textforensics.cli import _check_drift_history_output

    history = tmp_path / "runs"
    history.mkdir()
    outside = tmp_path / "export.json"
    outside.write_bytes(b"outside history")
    saved = history / "run-existing.json"
    saved.write_bytes(b"existing history")
    alias = tmp_path / "alias.json"
    stored_alias = history / "run-linked.json"
    try:
        alias.symlink_to(saved)
        stored_alias.symlink_to(outside)
    except (OSError, NotImplementedError):
        pytest.skip("This environment cannot create file symlinks.")
    for source in (alias, stored_alias, outside):
        with pytest.raises(ValueError, match="run-history manifest namespace"):
            _check_drift_history_output(str(source), str(history))
    _check_drift_history_output(str(history / "export.json"), str(history))
    assert saved.read_bytes() == b"existing history"
    assert outside.read_bytes() == b"outside history"


def test_drift_run_unknown_detector_exits_3(tmp_path, fake_modules, capsys):
    _, manifest_path, texts_path, holdback_path = _write_fixture_files(tmp_path)
    code = _cli(
        [
            "drift",
            "run",
            "--manifest",
            str(manifest_path),
            "--texts",
            str(texts_path),
            "--holdback",
            str(holdback_path),
            "--detector-id",
            "test/no-such-detector",
            "--runs-dir",
            str(tmp_path / "runs"),
        ]
    )
    assert code == 3
    assert "unknown detector" in capsys.readouterr().err


def test_drift_run_wrong_detector_version_exits_3(tmp_path, fake_modules, capsys):
    _, manifest_path, texts_path, holdback_path = _write_fixture_files(tmp_path)
    code = _cli(
        [
            "drift",
            "run",
            "--manifest",
            str(manifest_path),
            "--texts",
            str(texts_path),
            "--holdback",
            str(holdback_path),
            "--detector-version",
            "9.9.9",
            "--runs-dir",
            str(tmp_path / "runs"),
        ]
    )
    assert code == 3
    assert "not '9.9.9'" in capsys.readouterr().err


def test_drift_run_corpus_verification_failure_exits_3(tmp_path, monkeypatch, capsys):
    _, manifest_path, texts_path, holdback_path = _write_fixture_files(tmp_path)
    fake_corpus = _fake_probe_corpus_module(fail_verification=True)
    fake_metrics = _fake_probe_metrics_module()
    monkeypatch.setitem(sys.modules, "textforensics.probe_corpus", fake_corpus)
    monkeypatch.setitem(sys.modules, "textforensics.probe_metrics", fake_metrics)
    # See fake_modules: the package attribute wins over sys.modules.
    import textforensics

    monkeypatch.setattr(textforensics, "probe_corpus", fake_corpus, raising=False)
    monkeypatch.setattr(textforensics, "probe_metrics", fake_metrics, raising=False)
    code = _cli(
        [
            "drift",
            "run",
            "--manifest",
            str(manifest_path),
            "--texts",
            str(texts_path),
            "--holdback",
            str(holdback_path),
            "--runs-dir",
            str(tmp_path / "runs"),
        ]
    )
    assert code == 3
    assert "verification failed" in capsys.readouterr().err


def test_drift_run_fail_on_tier1(tmp_path, fake_modules, monkeypatch, capsys):
    """A Tier-1 run exits 0 normally and 1 with --fail-on-tier1."""
    from textforensics.detectors import DetectorRegistry

    _, manifest_path, texts_path, holdback_path = _write_fixture_files(tmp_path)
    runs_dir = tmp_path / "runs"
    registry_path = _registry_file(tmp_path, detector_id=StubDetector.detector_id)

    def fake_registry():
        return DetectorRegistry(detectors={StubDetector.detector_id: StubDetector(flip_human=True)})

    monkeypatch.setattr("textforensics.detectors.discover_detector_registry", fake_registry)
    base = [
        "drift",
        "run",
        "--manifest",
        str(manifest_path),
        "--texts",
        str(texts_path),
        "--holdback",
        str(holdback_path),
        "--detector-id",
        StubDetector.detector_id,
        "--runs-dir",
        str(runs_dir),
        "--registry",
        str(registry_path),
    ]
    # The flip detector's first run is its own baseline, but the FPR
    # cap rule is absolute: human FPR 1.0 on the claimable
    # human-native slice already fires Tier 1 and demotes. Exit 0
    # either way without --fail-on-tier1 (a Tier-1 demotion is an
    # expected outcome, not a CLI failure).
    assert _cli(base) == 0
    # Second run: human FPR 1.0 again, Tier 1 again.
    assert _cli(base) == 0
    capsys.readouterr()
    assert _cli([*base, "--fail-on-tier1"]) == 1
    captured = capsys.readouterr()
    assert "Tier-1" in captured.out


def test_drift_run_requires_a_registry_to_apply_a_tier1_alert(tmp_path, fake_modules, monkeypatch):
    from textforensics.detectors import DetectorRegistry
    from textforensics.probe_runs import ProbeRunError

    _, manifest, texts, holdback = _write_fixture_files(tmp_path)
    history = tmp_path / "runs"
    monkeypatch.setattr("textforensics.cli._source_root", lambda: None)
    monkeypatch.setattr(
        "textforensics.detectors.discover_detector_registry",
        lambda: DetectorRegistry(
            detectors={StubDetector.detector_id: StubDetector(flip_human=True)}
        ),
    )
    args = [
        "drift",
        "run",
        "--manifest",
        str(manifest),
        "--texts",
        str(texts),
        "--holdback",
        str(holdback),
        "--runs-dir",
        str(history),
        "--detector-id",
        StubDetector.detector_id,
    ]
    assert _cli([*args, "--dry-run"]) == 0
    with pytest.raises(ProbeRunError, match="Tier-1 alert fired but no validation registry path"):
        _cli(args)
    assert list(history.glob("run-*.json")) == []


def test_drift_status_no_runs(tmp_path, capsys):
    code = _cli(
        [
            "drift",
            "status",
            "--detector-id",
            BUILTIN_ID,
            "--runs-dir",
            str(tmp_path / "runs"),
        ]
    )
    assert code == 0
    captured = capsys.readouterr()
    payload = json.loads(captured.out)
    assert payload["status"] == "no_runs"
    assert payload["consecutive_clean_full_runs"] == 0


def test_drift_status_diagnoses_history_file_path(tmp_path, capsys, monkeypatch):
    path = tmp_path / "manifest.json"
    path.write_text("{}", encoding="utf-8")

    monkeypatch.setattr(
        sys,
        "argv",
        ["textforensics", "drift", "status", "--detector-id", BUILTIN_ID, "--runs-dir", str(path)],
    )
    code = main()

    captured = capsys.readouterr()
    assert code == EXIT_ERROR
    assert captured.out == ""
    assert path.name in captured.err


def test_drift_status_defaults_to_empty_when_cache_root_is_absent(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("TEXTFORENSICS_DATASETS_DIR", str(tmp_path / "datasets"))

    assert _cli(["drift", "status", "--detector-id", BUILTIN_ID]) == 0

    assert json.loads(capsys.readouterr().out)["status"] == "no_runs"
    assert not (tmp_path / "probe-runs").exists()


@pytest.mark.parametrize("kind", ["file", "inaccessible"])
def test_drift_status_reports_invalid_default_cache_root(tmp_path, monkeypatch, capsys, kind):
    from textforensics import probe_runs

    monkeypatch.setenv("TEXTFORENSICS_DATASETS_DIR", str(tmp_path / "datasets"))
    cache_root = tmp_path / "probe-runs"
    if kind == "file":
        cache_root.write_text("ordinary file", encoding="utf-8")
    else:
        cache_root.mkdir()
        scan = probe_runs.os.scandir

        def deny_cache(path):
            if path in (cache_root, str(cache_root)):
                raise PermissionError(f"cannot list {cache_root}")
            return scan(path)

        monkeypatch.setattr(probe_runs.os, "scandir", deny_cache)
    monkeypatch.setattr(
        sys, "argv", ["textforensics", "drift", "status", "--detector-id", BUILTIN_ID]
    )

    assert main() == EXIT_ERROR

    captured = capsys.readouterr()
    assert not captured.out
    assert str(cache_root) in captured.err
    if kind == "file":
        assert cache_root.read_text(encoding="utf-8") == "ordinary file"


def test_drift_status_with_runs(tmp_path, fake_modules, capsys):
    _, manifest_path, texts_path, holdback_path = _write_fixture_files(tmp_path)
    runs_dir = tmp_path / "runs"
    base = [
        "drift",
        "run",
        "--manifest",
        str(manifest_path),
        "--texts",
        str(texts_path),
        "--holdback",
        str(holdback_path),
        "--runs-dir",
        str(runs_dir),
        "--registry",
        str(_registry_file(tmp_path)),
    ]
    assert _cli(base) == 0
    assert _cli(base) == 0
    capsys.readouterr()  # drain the drift-run human output
    code = _cli(["drift", "status", "--detector-id", BUILTIN_ID, "--runs-dir", str(runs_dir)])
    assert code == 0
    captured = capsys.readouterr()
    payload = json.loads(captured.out)
    # Both runs are all-abstain runs (the builtin detector abstains on
    # every synthetic lorem-ipsum item): complete but
    # support-ineligible, so neither counts toward the clean-full-run
    # streak and temporal support stays false (audit W4/S01).
    assert payload["consecutive_clean_full_runs"] == 0
    assert payload["temporal_support"] is False
    assert payload["total_runs"] == 2
    assert payload["demotions"] == []
    assert "temporal support: no" in captured.err


def test_drift_status_shows_demotions(tmp_path, fake_modules, monkeypatch, capsys):
    from textforensics.detectors import DetectorRegistry

    _, manifest_path, texts_path, holdback_path = _write_fixture_files(tmp_path)
    runs_dir = tmp_path / "runs"
    registry_path = _registry_file(tmp_path, detector_id=StubDetector.detector_id)

    def fake_registry():
        return DetectorRegistry(detectors={StubDetector.detector_id: StubDetector(flip_human=True)})

    monkeypatch.setattr("textforensics.detectors.discover_detector_registry", fake_registry)
    base = [
        "drift",
        "run",
        "--manifest",
        str(manifest_path),
        "--texts",
        str(texts_path),
        "--holdback",
        str(holdback_path),
        "--detector-id",
        StubDetector.detector_id,
        "--runs-dir",
        str(runs_dir),
        "--registry",
        str(registry_path),
    ]
    assert _cli(base) == 0
    assert _cli(base) == 0
    reloaded = ValidationRegistry.load(registry_path)
    assert any(r.limits.demoted_by for r in reloaded.records)
    capsys.readouterr()  # drain the drift-run human output
    code = _cli(
        [
            "drift",
            "status",
            "--detector-id",
            StubDetector.detector_id,
            "--runs-dir",
            str(runs_dir),
            "--registry",
            str(registry_path),
        ]
    )
    assert code == 0
    captured = capsys.readouterr()
    payload = json.loads(captured.out)
    assert len(payload["demotions"]) == 1
    assert payload["demotions"][0]["effective_status"] == "stale"
    assert "Active U3 demotions: 1 record(s) stale." in captured.err


def test_drift_status_requires_two_clean_observation_times(tmp_path, capsys):
    from tests.test_probe_runs import _history_run, _manifest
    from textforensics.probe_runs import save_run

    instant = "2026-11-07T00:00:00Z"
    same_instant = "2026-11-07T00:00:00.000+00:00"
    later = "2026-11-07T00:00:00.000001Z"
    completeness = _history_run("sample", instant)["completeness"]
    for run_id, at in (("a" * 32, instant), ("b" * 32, same_instant), ("c" * 32, later)):
        save_run(_manifest(run_id=run_id, run_at_utc=at, completeness=completeness), tmp_path)

    command = [
        "drift",
        "status",
        "--detector-id",
        BUILTIN_ID,
        "--runs-dir",
        str(tmp_path),
        "--registry",
        str(tmp_path / "absent.json"),
    ]
    assert _cli([*command, "--as-of", instant]) == 0
    archived = json.loads(capsys.readouterr().out)
    assert archived["clean_full_run_ids"] == ["b" * 32]
    assert archived["total_runs"] == 2
    assert not archived["temporal_support"]
    assert _cli([*command, "--as-of", later]) == 0
    active = json.loads(capsys.readouterr().out)
    assert active["clean_full_run_ids"] == ["c" * 32, "b" * 32]
    assert active["total_runs"] == 3
    assert active["temporal_support"]


def test_drift_status_historical_demotions_require_a_supplied_registry(
    tmp_path, monkeypatch, capsys
):
    from tests.test_probe_runs import _manifest
    from tests.test_validation_trustmap import make_record_dict, registry_of
    from textforensics import cli, probe_runs

    monkeypatch.setattr(cli, "_source_root", lambda: tmp_path)
    early, late = "2026-11-07T00:00:00Z", "2026-11-08T00:00:00Z"
    history = tmp_path / "runs"
    for ident, instant in (("a" * 32, early), ("b" * 32, late)):
        probe_runs.save_run(_manifest(run_id=ident, run_at_utc=instant), history)
    checkout_registry = tmp_path / "docs" / "validation" / "registry.json"
    checkout_registry.parent.mkdir(parents=True)
    current = registry_of(make_record_dict(demoted_by="U3 probe run " + "b" * 32 + ": alert"))
    current.save(checkout_registry)
    original = registry_of(make_record_dict())
    archived_registry = tmp_path / "archived-registry.json"
    original.save(archived_registry)

    command = ["drift", "status", "--detector-id", BUILTIN_ID, "--runs-dir", str(history)]
    assert _cli(command) == 0
    live = json.loads(capsys.readouterr().out)
    assert live["demotions"][0]["effective_status"] == "stale"
    assert _cli([*command, "--as-of", early]) == 0
    historical = json.loads(capsys.readouterr().out)
    assert historical["total_runs"] == 1
    assert historical["demotions"] == []
    assert historical["demotion_registry"] == {"status": "unavailable"}
    assert _cli([*command, "--as-of", early, "--registry", str(archived_registry)]) == 0
    old = json.loads(capsys.readouterr().out)
    assert old["demotions"] == []
    assert old["demotion_registry"] == {
        "status": "supplied_snapshot",
        "registry_id": original.registry_id,
    }
    assert _cli([*command, "--as-of", late, "--registry", str(checkout_registry)]) == 0
    new = json.loads(capsys.readouterr().out)
    assert new["demotions"] == live["demotions"]
    assert new["demotion_registry"]["registry_id"] == current.registry_id


def test_drift_status_uses_instants_across_corpora_and_can_reproduce_a_prior_snapshot(
    tmp_path, monkeypatch, capsys
):
    from tests.test_probe_runs import _manifest
    from textforensics import probe_runs

    monkeypatch.setattr(
        probe_runs, "default_probe_runs_dir", lambda *, corpus_version: tmp_path / corpus_version
    )
    (tmp_path / "README.txt").write_text("cache notes", encoding="utf-8")
    early, late = "2026-11-07T00:00:00Z", "2026-11-07T00:00:00.000001+00:00"
    for i, instant in enumerate((early, late)):
        directory = tmp_path / f"{i + 1}.0.0"
        probe_runs.save_run(
            _manifest(
                run_id=str(i) * 32,
                run_at_utc=instant,
                detector_id=BUILTIN_ID,
                detector_version=f"v{i + 1}",
                corpus_fingerprint=str(i) * 64,
                metrics={"detector_id": BUILTIN_ID},
            ),
            directory,
        )
    command = [
        "drift",
        "status",
        "--detector-id",
        BUILTIN_ID,
        "--registry",
        str(tmp_path / "absent.json"),
    ]
    assert _cli(command) == 0
    active = json.loads(capsys.readouterr().out)
    assert active["detector_version"] == "v2"
    assert active["corpus_fingerprint"] == "1" * 64
    assert active["last_run_at_utc"] == late
    assert _cli([*command, "--as-of", early]) == 0
    archived = json.loads(capsys.readouterr().out)
    assert archived["detector_version"] == "v1"
    assert archived["corpus_fingerprint"] == "0" * 64
    assert archived["last_run_at_utc"] == early
    assert archived["assessed_at_utc"] == "2026-11-07T00:00:00+00:00"
    assert _cli([*command, "--as-of", "2026-11-06T23:59:59.999999Z"]) == 0
    empty = json.loads(capsys.readouterr().out)
    assert empty["status"] == "no_runs"
    assert empty["assessed_at_utc"] == "2026-11-06T23:59:59.999999+00:00"
