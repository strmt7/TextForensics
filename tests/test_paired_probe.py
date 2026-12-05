"""Offline comparisons of validated frozen-corpus runs."""

import json
from hashlib import sha256

import pytest

from tests.test_probe_corpus import _full_manifest, _manifest
from tests.test_probe_runs import _manifest as _run_manifest
from textforensics import probe_corpus as pc
from textforensics.cli import _run, build_parser
from textforensics.config import Settings
from textforensics.constants import EXIT_INCOMPLETE, EXIT_OK
from textforensics.paired_probe import compare_saved_probe_runs, verify_saved_probe_diagnostic
from textforensics.schema import validate


@pytest.fixture
def saved_pair(tmp_path):
    items = _full_manifest().items
    human_ids = [item.item_id for item in items if item.slice == "human-native"]
    groups = {item.item_id: None for item in items}
    for item_id, name in zip(human_ids[:6], ("a", "a", "b", "c", "d", "e"), strict=True):
        groups[item_id] = pc.content_sha256(name)
    manifest = _manifest(
        items, version=pc.GROUPED_PROBE_CORPUS_VERSION, source_document_groups=groups
    )
    manifest_path = tmp_path / "corpus.json"
    pc.write_manifest(manifest_path, manifest)
    digest = sha256(manifest_path.read_bytes()).hexdigest()
    metadata = {
        "corpus_version": manifest.version,
        "corpus_fingerprint": manifest.items_sha256,
        "corpus_manifest_sha256": digest,
    }

    def scores(score):
        return {
            item_id: {
                "score": score,
                "verdict": "human_like" if score == 0 else "ai_like",
                "native_score_direction": "higher_means_ai",
                "score_range": [0, 1],
            }
            for item_id in human_ids[:7]
        }

    before, after = scores(0), scores(1)
    after[human_ids[4]]["native_score_direction"] = "unknown"
    after[human_ids[5]]["score"] = 2
    reference = _run_manifest(run_id="run-reference", score_series=before, **metadata)
    current = _run_manifest(run_id="run-current", score_series=after, **metadata)
    return manifest_path, manifest, digest, reference, current, human_ids


def test_saved_comparison_counts_exclusions_and_retains_unavailable_slice_in_holm_family(
    saved_pair,
):
    _, manifest, digest, reference, current, _ = saved_pair
    result = compare_saved_probe_runs(
        manifest, reference, current, manifest_sha256=digest, slices=["human-native", "human-short"]
    )
    assert validate(result, "paired-probe-diagnostic") == []
    assert result["status"] == "ok"
    assert result["corpus_fingerprint"] == manifest.items_sha256
    assert result["reference_run_id"] == "run-reference"
    measured = result["slices"]["human-native"]
    assert measured["items"] == measured["missing_score_pairs"] + 7
    assert measured["unknown_source_pairs"] == 1
    assert measured["incompatible_score_pairs"] == 2
    assert measured["comparable_pairs"] == 4
    assert measured["paired_ks"]["distance"] == 1.0
    assert measured["paired_ks"]["groups"] == 3
    assert measured["paired_ks"]["assignments"] == 8
    assert measured["paired_ks"]["p_value"] == 0.25
    assert measured["p_value_holm_adjusted"] == 0.5
    unavailable = result["slices"]["human-short"]
    assert unavailable["status"] == "unavailable"
    assert unavailable["paired_ks"] is unavailable["p_value_holm_adjusted"] is None
    assert unavailable["missing_score_pairs"] == unavailable["items"]


def test_saved_comparison_counts_scoreless_outcomes_as_missing_score_pairs(saved_pair):
    _, manifest, digest, reference, current, ids = saved_pair
    current["schema"] = "textforensics.probe-run/v2"
    current["score_series"][ids[0]].update(score=None, verdict="abstain")
    result = compare_saved_probe_runs(
        manifest, reference, current, manifest_sha256=digest, slices=["human-native"]
    )
    measured = result["slices"]["human-native"]
    assert measured["missing_score_pairs"] == measured["items"] - 6
    assert measured["comparable_pairs"] == 3
    assert validate(result, "paired-probe-diagnostic") == []


def test_sampled_saved_comparison_is_invariant_to_record_and_slice_order(saved_pair):
    _, manifest, digest, reference, current, _ = saved_pair
    options = {"manifest_sha256": digest, "assignment_budget": 4, "seed": 17}
    result = compare_saved_probe_runs(
        manifest, reference, current, slices=["human-native", "human-short"], **options
    )
    permuted = compare_saved_probe_runs(
        manifest,
        {**reference, "score_series": dict(reversed(list(reference["score_series"].items())))},
        {**current, "score_series": dict(reversed(list(current["score_series"].items())))},
        slices=["human-short", "human-native"],
        **options,
    )
    assert result == permuted
    assert validate(result, "paired-probe-diagnostic") == []
    scores = result["slices"]["human-native"]
    assert not scores["paired_ks"]["exact"]
    assert scores["paired_ks"]["seed"] == 17
    assert len(scores["paired_scores_sha256"]) == len(scores["group_assignments_sha256"]) == 64


def test_saved_comparison_withholds_a_slice_with_mixed_score_scales(saved_pair):
    _, manifest, digest, reference, current, human_ids = saved_pair
    for run in (reference, current):
        run["score_series"][human_ids[0]]["score_range"] = [0, 2]
    result = compare_saved_probe_runs(
        manifest, reference, current, manifest_sha256=digest, slices=["human-native"]
    )
    assert validate(result, "paired-probe-diagnostic") == []
    assert result["status"] == "unavailable"
    diagnostic = result["slices"]["human-native"]
    assert diagnostic["comparable_pairs"] == 4
    assert diagnostic["paired_ks"] is None
    assert "different native score scales" in diagnostic["reason"]


def test_saved_comparison_reports_legacy_unassigned_source_pairs(saved_pair):
    _, manifest, _, reference, current, _ = saved_pair
    legacy = _manifest(manifest.items)
    for run in (reference, current):
        run["corpus_version"] = legacy.version
        run["corpus_fingerprint"] = legacy.items_sha256
        run["corpus_manifest_sha256"] = None
    result = compare_saved_probe_runs(
        legacy, reference, current, manifest_sha256="a" * 64, slices=["human-native"]
    )
    assert validate(result, "paired-probe-diagnostic") == []
    assert result["status"] == "unavailable"
    assert result["reference_recorded_manifest_sha256"] is None
    assert result["slices"]["human-native"]["unknown_source_pairs"] == 7
    assert result["slices"]["human-native"]["paired_ks"] is None


@pytest.mark.parametrize(
    ("field", "value", "message"),
    [
        ("run_id", "run-reference", "distinct probe runs"),
        ("detector_version", "9.5", "share detector_version"),
        ("provider_metadata", {"provider": "different"}, "recorded provider identity"),
        ("corpus_fingerprint", "b" * 64, "frozen corpus identity"),
        ("corpus_manifest_sha256", "c" * 64, "manifest file digest"),
        ("scope", "monthly-attacked", "outside its recorded scope"),
    ],
)
def test_saved_comparison_rejects_mismatched_provenance(saved_pair, field, value, message):
    _, manifest, digest, reference, current, _ = saved_pair
    current[field] = value
    with pytest.raises(ValueError, match=message):
        compare_saved_probe_runs(
            manifest, reference, current, manifest_sha256=digest, slices=["human-native"]
        )


def test_saved_comparison_rejects_foreign_scores_and_duplicate_slices(saved_pair):
    _, manifest, digest, reference, current, human_ids = saved_pair
    options = {"manifest_sha256": digest}
    with pytest.raises(ValueError, match="Select each comparison slice once"):
        compare_saved_probe_runs(
            manifest, reference, current, slices=["human-native", "human-native"], **options
        )
    current["score_series"]["unknown-id"] = current["score_series"][human_ids[0]]
    with pytest.raises(ValueError, match="outside the frozen corpus"):
        compare_saved_probe_runs(manifest, reference, current, slices=["human-native"], **options)


@pytest.mark.parametrize(
    ("path", "value"),
    [
        (("status",), "unavailable"),
        (("schema",), "textforensics.paired-probe-diagnostic/v2"),
        (("slices", "human-short", "p_value_holm_adjusted"), 0.5),
        (("slices", "human-native", "paired_ks", "seed"), 1),
        (("slices", "human-native", "paired_scores_sha256"), "d" * 64 + "\n"),
        (("slices", "human-native", "paired_ks", "p_value"), float("nan")),
        (("slices", "human-native", "score_range"), [0, float("inf")]),
        (("assignment_budget",), 4),
        (("slices", "human-short", "items"), 51),
        (("slices", "human-native", "paired_ks", "pairs"), 5),
        (("slices", "human-native", "paired_ks", "active_groups"), 10**50),
        (("slices", "human-native", "paired_ks", "assignments"), 7),
        (("slices", "human-native", "paired_ks", "exceedances"), 9),
        (("slices", "human-native", "paired_ks", "p_value"), 0.3),
        (("slices", "human-native", "p_value_holm_adjusted"), 0.25),
    ],
)
def test_saved_comparison_schema_rejects_inconsistent_report(saved_pair, path, value):
    _, manifest, digest, reference, current, _ = saved_pair
    result = compare_saved_probe_runs(
        manifest, reference, current, manifest_sha256=digest, slices=["human-native", "human-short"]
    )
    parent = result
    for key in path[:-1]:
        parent = parent[key]
    parent[path[-1]] = value
    assert validate(result, "paired-probe-diagnostic")


def test_saved_comparison_schema_checks_sampled_seed(saved_pair):
    _, manifest, digest, reference, current, _ = saved_pair
    result = compare_saved_probe_runs(
        manifest,
        reference,
        current,
        manifest_sha256=digest,
        slices=["human-native"],
        assignment_budget=4,
        seed=17,
    )
    result["slices"]["human-native"]["paired_ks"]["seed"] = 18
    assert validate(result, "paired-probe-diagnostic") == [
        "slices.human-native.paired_ks.seed: sampled seed must match the report seed."
    ]


def test_saved_comparison_schema_accepts_whole_number_json_counts(saved_pair):
    _, manifest, digest, reference, current, _ = saved_pair
    result = compare_saved_probe_runs(
        manifest, reference, current, manifest_sha256=digest, slices=["human-native"]
    )
    result["assignment_budget"] = float(result["assignment_budget"])
    ks = result["slices"]["human-native"]["paired_ks"]
    ks["active_groups"] = float(ks["active_groups"])
    ks["assignments"] = float(ks["assignments"])
    assert validate(result, "paired-probe-diagnostic") == []


def test_saved_comparison_schema_cli_rejects_numeric_overflow(saved_pair, tmp_path, capsys):
    _, manifest, digest, reference, current, _ = saved_pair
    result = compare_saved_probe_runs(
        manifest, reference, current, manifest_sha256=digest, slices=["human-native"]
    )
    encoded = json.dumps(result).replace('"score_range": [0, 1]', '"score_range": [0, 1e400]')
    path = tmp_path / "overflow.json"
    path.write_text(encoded, encoding="utf-8")
    command = ["schema", "validate", "--type", "paired-probe-diagnostic", str(path)]
    assert _run(build_parser().parse_args(command), Settings()) == EXIT_INCOMPLETE
    report = json.loads(capsys.readouterr().out)
    assert report["valid"] is False
    assert "['slices']['human-native']['score_range'][1]" in report["errors"][0]


def test_saved_comparison_schema_cli_checks_family_adjustment(saved_pair, tmp_path, capsys):
    _, manifest, digest, reference, current, _ = saved_pair
    result = compare_saved_probe_runs(
        manifest, reference, current, manifest_sha256=digest, slices=["human-native", "human-short"]
    )
    result["slices"]["human-native"]["p_value_holm_adjusted"] = 0.25
    path = tmp_path / "wrong-adjustment.json"
    path.write_text(json.dumps(result), encoding="utf-8")
    command = ["schema", "validate", "--type", "paired-probe-diagnostic", str(path)]
    assert _run(build_parser().parse_args(command), Settings()) == EXIT_INCOMPLETE
    report = json.loads(capsys.readouterr().out)
    assert not report["valid"]
    assert "slices.human-native.p_value_holm_adjusted:" in report["errors"][0]


def test_saved_comparison_replay_requires_both_recorded_run_digests(saved_pair):
    _, manifest, digest, reference, current, _ = saved_pair
    report = compare_saved_probe_runs(
        manifest, reference, current, manifest_sha256=digest, slices=["human-native"]
    )
    assert verify_saved_probe_diagnostic(
        report,
        manifest,
        reference,
        current,
        manifest_sha256=digest,
        reference_run_sha256="a" * 64,
        current_run_sha256="b" * 64,
    ) == ["current_run_sha256", "reference_run_sha256"]


@pytest.mark.parametrize(
    ("slice_name", "budget", "expected_status", "comparison_exit"),
    [
        ("human-native", 999, "ok", EXIT_OK),
        ("human-native", 4, "ok", EXIT_OK),
        ("human-short", 999, "unavailable", EXIT_INCOMPLETE),
    ],
)
def test_paired_verify_replays_saved_report_and_reports_differences(
    saved_pair, tmp_path, capsys, slice_name, budget, expected_status, comparison_exit
):
    manifest, _, _, reference, current, _ = saved_pair
    before = tmp_path / "reference.json"
    after = tmp_path / "current.json"
    output = tmp_path / "diagnostic.json"
    before.write_text(json.dumps(reference), encoding="utf-8")
    after.write_text(json.dumps(current), encoding="utf-8")
    parser = build_parser()
    inputs = [str(before), str(after), "--manifest", str(manifest)]
    compare = [
        "drift",
        "paired-compare",
        *inputs,
        "--slice",
        slice_name,
        "--assignment-budget",
        str(budget),
        "--seed",
        "17",
        "--output",
        str(output),
    ]
    verify = ["drift", "paired-verify", str(output), *inputs]
    assert _run(parser.parse_args(compare), Settings()) == comparison_exit
    assert capsys.readouterr().out.strip() == str(output)
    report = json.loads(output.read_bytes())
    assert report["status"] == expected_status
    output.write_text(json.dumps(report, sort_keys=True, indent=2), encoding="utf-8")
    reordered = output.read_bytes()

    assert _run(parser.parse_args(verify), Settings()) == EXIT_OK
    assert json.loads(capsys.readouterr().out) == {
        "verified": True,
        "diagnostic_sha256": sha256(reordered).hexdigest(),
        "different_fields": [],
    }
    assert output.read_bytes() == reordered

    if slice_name == "human-native":
        # A numeric 0 or 1 compares equal to a boolean in Python. Replay preserves
        # the saved JSON field types as well as their values.
        measurement = report["slices"][slice_name]["paired_ks"]
        measurement["exact"] = int(measurement["exact"])
        output.write_text(json.dumps(report), encoding="utf-8")
        assert _run(parser.parse_args(verify), Settings()) == EXIT_INCOMPLETE
        assert json.loads(capsys.readouterr().out)["different_fields"] == ["slices"]
        output.write_bytes(reordered)

    before.write_bytes(before.read_bytes() + b"\n")
    assert _run(parser.parse_args(verify), Settings()) == EXIT_INCOMPLETE
    assert json.loads(capsys.readouterr().out)["different_fields"] == ["reference_run_sha256"]


def test_paired_compare_cli_uses_saved_files_and_retains_previous_output(saved_pair, tmp_path):
    manifest_path, _, digest, reference, current, _ = saved_pair
    before = tmp_path / "reference.json"
    after = tmp_path / "current.json"
    output = tmp_path / "diagnostic.json"
    before.write_text(json.dumps(reference), encoding="utf-8")
    after.write_text(json.dumps(current), encoding="utf-8")
    parser = build_parser()
    argv = [
        "drift",
        "paired-compare",
        str(before),
        str(after),
        "--manifest",
        str(manifest_path),
        "--output",
        str(output),
    ]
    assert _run(parser.parse_args([*argv, "--slice", "human-native"]), Settings()) == EXIT_OK
    report = json.loads(output.read_bytes())
    assert validate(report, "paired-probe-diagnostic") == []
    assert report["corpus_manifest_sha256"] == digest
    assert report["reference_run_sha256"] == sha256(before.read_bytes()).hexdigest()
    assert report["current_run_sha256"] == sha256(after.read_bytes()).hexdigest()
    report.pop("reference_run_sha256")
    assert validate(report, "paired-probe-diagnostic")
    with pytest.raises(ValueError, match="distinct from the input file"):
        _run(
            parser.parse_args([*argv, "--slice", "human-native", "--output", str(before)]),
            Settings(),
        )
    assert _run(parser.parse_args([*argv, "--slice", "human-short"]), Settings()) == EXIT_INCOMPLETE
    published = output.read_bytes()
    assert validate(json.loads(published), "paired-probe-diagnostic") == []
    current["corpus_manifest_sha256"] = "d" * 64
    after.write_text(json.dumps(current), encoding="utf-8")
    with pytest.raises(ValueError, match="manifest file digest"):
        _run(parser.parse_args([*argv, "--slice", "human-native"]), Settings())
    assert output.read_bytes() == published
    assert set(tmp_path.iterdir()) == {manifest_path, before, after, output}


@pytest.mark.parametrize("slices", ["human-native", [], ["unregistered"], None])
def test_comparison_requires_an_explicit_nonempty_sequence_of_known_slices(saved_pair, slices):
    _, manifest, digest, reference, current, _ = saved_pair
    with pytest.raises(ValueError, match="Select one or more corpus slices"):
        compare_saved_probe_runs(
            manifest, reference, current, manifest_sha256=digest, slices=slices
        )


def test_comparison_requires_identified_corpus_manifest(saved_pair):
    _, manifest, _, reference, current, _ = saved_pair
    with pytest.raises(ValueError, match="manifest_sha256 must be a lowercase SHA-256 digest"):
        compare_saved_probe_runs(
            manifest, reference, current, manifest_sha256="unknown", slices=["human-native"]
        )


def test_saved_comparison_refuses_invalid_corpus_metadata(saved_pair):
    from dataclasses import replace

    _, manifest, digest, reference, current, _ = saved_pair
    with pytest.raises(ValueError, match="Probe corpus validation failed"):
        compare_saved_probe_runs(
            replace(manifest, version="unknown"),
            reference,
            current,
            manifest_sha256=digest,
            slices=["human-native"],
        )


@pytest.mark.parametrize(
    ("invalid", "message"),
    [
        ([], "paired diagnostic must be an object"),
        ({"schema": "unknown"}, "Expected a .* report"),
    ],
)
def test_paired_replay_refuses_foreign_artifact_shapes(saved_pair, invalid, message):
    _, manifest, digest, reference, current, _ = saved_pair
    with pytest.raises(ValueError, match=message):
        verify_saved_probe_diagnostic(
            invalid,
            manifest,
            reference,
            current,
            manifest_sha256=digest,
            reference_run_sha256="a" * 64,
            current_run_sha256="b" * 64,
        )


def test_paired_replay_requires_named_slice_records(saved_pair):
    _, manifest, digest, reference, current, _ = saved_pair
    report = compare_saved_probe_runs(
        manifest, reference, current, manifest_sha256=digest, slices=["human-native"]
    )
    report.update(reference_run_sha256="a" * 64, current_run_sha256="b" * 64, slices=[])
    with pytest.raises(ValueError, match="diagnostic slices must be an object"):
        verify_saved_probe_diagnostic(
            report,
            manifest,
            reference,
            current,
            manifest_sha256=digest,
            reference_run_sha256="a" * 64,
            current_run_sha256="b" * 64,
        )


def test_paired_replay_requires_valid_run_digest(saved_pair):
    _, manifest, digest, reference, current, _ = saved_pair
    report = compare_saved_probe_runs(
        manifest, reference, current, manifest_sha256=digest, slices=["human-native"]
    )
    with pytest.raises(ValueError, match="reference_run_sha256 must be a lowercase SHA-256"):
        verify_saved_probe_diagnostic(
            report,
            manifest,
            reference,
            current,
            manifest_sha256=digest,
            reference_run_sha256="unknown",
            current_run_sha256="b" * 64,
        )
