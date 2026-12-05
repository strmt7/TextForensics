"""Tests for the frozen probe corpus (U3, corpus half).

All fixtures are synthetic: no live data, no network, no cache.
The committed manifest is verified structurally by
``test_committed_manifest`` only when it exists (it is written by
the corpus build, not by this module).
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import replace
from pathlib import Path

import pytest

from textforensics import probe_corpus as pc


def _item(
    slice_name: str = "human-native",
    text: str = "Some human text here.",
    **overrides,
) -> pc.ProbeCorpusItem:
    digest = pc.content_sha256(text)
    fields = {
        "item_id": pc.item_id(slice_name, digest),
        "slice": slice_name,
        "content_sha256": digest,
        "word_count": pc.word_count(text),
        "char_count": pc.char_count(text),
        "lang": "en",
        "source_dataset": "mage",
        "source_config": "default",
        "source_split": "validation",
        "source_id": f"mage:{digest[:16]}",
    }
    fields.update(overrides)
    return pc.ProbeCorpusItem(**fields)


def _manifest(items, **overrides) -> pc.ProbeCorpusManifest:
    fields = {
        "created_at_utc": "2026-11-07T00:00:00Z",
        "holdback_sha256": "0" * 64,
        "corpus_file_sha256": "1" * 64,
        "sources": {"human-native": {"dataset": "mage", "licence": "Apache-2.0"}},
        "current_generators": {
            "as_of": pc.CURRENT_GENERATORS_AS_OF,
            "generators": list(pc.CURRENT_GENERATORS),
        },
        "notes": ["synthetic fixture"],
    }
    fields.update(overrides)
    return pc.build_manifest(items=list(items), **fields)


def _full_manifest() -> pc.ProbeCorpusManifest:
    items = [
        _item(slice_name=name, text=f"Probe text for slice {name} number {i}.")
        for name in pc.SLICES
        for i in range(pc.MIN_SLICE_N)
    ]
    return _manifest(items)


def test_word_count_and_hashes_are_stable():
    text = "one  two\nthree"
    assert pc.word_count(text) == 3
    assert pc.char_count(text) == len(text)
    assert pc.content_sha256(text) == hashlib.sha256(text.encode("utf-8")).hexdigest()
    assert pc.content_sha256(text) == pc.content_sha256(text)


def test_item_id_is_content_addressed():
    digest = pc.content_sha256("abc")
    assert pc.item_id("human-native", digest) == f"pc100-human-native-{digest[:16]}"


def test_benign_transforms_preserve_words_and_change_bytes():
    text = "“Hello”  world!\nSecond line.  "
    for name in pc.BENIGN_TRANSFORMS:
        out = pc.apply_benign_transform(text, name)
        assert pc.word_count(out) == pc.word_count(text), name
    assert pc.apply_benign_transform("a  b", "whitespace_collapse") == "a b"
    assert pc.apply_benign_transform("a\nb", "linebreak_normalise") == "a b"
    assert pc.apply_benign_transform("\u201chi\u201d", "quote_straighten") == '"hi"'
    assert pc.apply_benign_transform("a  \nb", "trailing_strip") == "a\nb"
    assert pc.apply_benign_transform("ﬁsh", "nfkc_normalise") == "fish"
    assert pc.apply_benign_transform("Hi there. You ok.", "double_space_after_period") == (
        "Hi there.  You ok."
    )
    assert pc.apply_benign_transform("don't", "apostrophe_curly") == "don\u2019t"
    assert pc.apply_benign_transform("wait...", "ellipsis_unicode") == "wait\u2026"
    assert pc.apply_benign_transform("a -- b", "em_dash") == "a \u2014 b"
    assert pc.apply_benign_transform("abc", "trailing_newline") == "abc\n"
    assert pc.apply_benign_transform("abc\n", "trailing_newline") == "abc\n"
    # Every transform preserves word count on a realistic text, and at
    # least one of them changes any ordinary English text (the builder
    # relies on this: it records the first transform that changes the
    # text, and skips the item only if none does).
    realistic = "Don't wait... the first sentence ends here. A second one follows -- truly."
    changed = [
        name
        for name in pc.BENIGN_TRANSFORMS
        if pc.apply_benign_transform(realistic, name) != realistic
    ]
    assert changed, "no benign transform fires on ordinary text"
    for name in changed:
        assert pc.word_count(pc.apply_benign_transform(realistic, name)) == pc.word_count(realistic)
    with pytest.raises(ValueError):
        pc.apply_benign_transform(text, "not-a-transform")


def test_manifest_round_trip_and_fingerprint():
    manifest = _full_manifest()
    assert manifest.items_sha256 == manifest.compute_items_sha256()
    assert pc.verify_manifest(manifest) == []
    data = json.loads(pc.canonical_json(manifest.to_dict()))
    assert pc.ProbeCorpusManifest.from_dict(data) == manifest


@pytest.mark.parametrize("reloaded", [False, True])
def test_manifest_owns_nested_provenance(reloaded):
    sources = {"human-native": {"sampling": {"domains": ["news"]}}}
    generators = {"generators": ["example/model"]}
    manifest = _manifest([_item()], sources=sources, current_generators=generators)
    if reloaded:
        data = manifest.to_dict()
        manifest = pc.ProbeCorpusManifest.from_dict(data)
        sources = data["sources"]
        generators = data["current_generators"]

    sources["human-native"]["sampling"]["domains"].append("fiction")
    generators["generators"].clear()

    assert manifest.sources == {"human-native": {"sampling": {"domains": ["news"]}}}
    assert manifest.current_generators == {"generators": ["example/model"]}


def test_manifest_export_preserves_nested_provenance():
    manifest = _manifest([_item()])
    original = pc.canonical_json(manifest.to_dict())
    data = manifest.to_dict()
    data["sources"]["human-native"]["dataset"] = "other"
    data["current_generators"]["generators"].append("example/other")

    assert pc.canonical_json(manifest.to_dict()) == original


def test_grouped_manifest_binds_group_keys_and_tracks_unknown_items(tmp_path: Path):
    items = list(_full_manifest().items)
    cohort = pc.content_sha256("upstream source")
    groups = {item.item_id: None for item in items}
    groups.update({items[0].item_id: cohort, items[1].item_id: cohort})

    manifest = _manifest(
        items, version=pc.GROUPED_PROBE_CORPUS_VERSION, source_document_groups=groups
    )
    assert pc.verify_manifest(manifest) == []
    assert manifest.to_dict()["format"] == "textforensics.probe-corpus/v2"
    original = manifest.items_sha256
    path = tmp_path / "manifest.json"
    pc.write_manifest(path, manifest)
    assert pc.load_manifest(path) == manifest
    assert manifest.to_dict()["source_document_groups"][items[2].item_id] is None

    groups[items[0].item_id] = None
    exported = manifest.to_dict()
    assert exported["source_document_groups"][items[0].item_id] == cohort
    exported["source_document_groups"][items[0].item_id] = None
    tampered = pc.ProbeCorpusManifest.from_dict(exported)
    assert tampered.compute_items_sha256() != original
    assert any("items_sha256" in issue for issue in pc.verify_manifest(tampered))


def test_grouped_manifest_requires_one_valid_entry_per_item():
    items = list(_full_manifest().items)
    groups = {item.item_id: None for item in items[1:]}
    groups["unknown item"] = "not a digest"
    manifest = _manifest(
        items, version=pc.GROUPED_PROBE_CORPUS_VERSION, source_document_groups=groups
    )

    issues = pc.verify_manifest(manifest)
    assert any("cover the manifest items" in issue for issue in issues)
    assert any("source-document group digest" in issue for issue in issues)
    raw = manifest.to_dict()
    raw["source_document_groups"] = None
    with pytest.raises(ValueError, match="source_document_groups"):
        pc.ProbeCorpusManifest.from_dict(raw)

    raw = manifest.to_dict()
    raw["format"] = "textforensics.probe-corpus/v1"
    with pytest.raises(ValueError, match="unknown keys"):
        pc.ProbeCorpusManifest.from_dict(raw)


def test_source_group_audit_reports_declared_coverage_and_overlap():
    legacy = _full_manifest()
    missing = pc.audit_source_groups(legacy)
    assert missing["group_assignments_declared"] is False
    assert missing["overall"] == {
        "items": len(legacy.items),
        "known_group_items": 0,
        "unknown_group_items": len(legacy.items),
        "known_groups": 0,
        "group_size_histogram": {},
    }
    assert missing["cross_slice_groups"] == 0
    assert missing["slice_overlaps"] == []

    native, short, mixed = (
        [item for item in legacy.items if item.slice == name]
        for name in ("human-native", "human-short", "mixed-origin")
    )
    groups = {item.item_id: None for item in legacy.items}
    first = pc.content_sha256("first source")
    second = pc.content_sha256("second source")
    third = pc.content_sha256("third source")
    for item in (native[0], native[1], short[0], mixed[0]):
        groups[item.item_id] = first
    for item in (native[2], short[1]):
        groups[item.item_id] = second
    groups[mixed[1].item_id] = third
    grouped = _manifest(
        legacy.items,
        version=pc.GROUPED_PROBE_CORPUS_VERSION,
        source_document_groups=groups,
    )
    audit = pc.audit_source_groups(grouped)
    assert audit["group_assignments_declared"] is True
    assert audit["corpus_fingerprint"] == grouped.items_sha256
    assert audit["overall"] == {
        "items": len(legacy.items),
        "known_group_items": 7,
        "unknown_group_items": len(legacy.items) - 7,
        "known_groups": 3,
        "group_size_histogram": {"1": 1, "2": 1, "4": 1},
    }
    assert audit["slices"]["human-native"] == {
        "items": len(native),
        "known_group_items": 3,
        "unknown_group_items": len(native) - 3,
        "known_groups": 2,
        "group_size_histogram": {"1": 1, "2": 1},
    }
    assert audit["cross_slice_groups"] == 2
    assert audit["slice_overlaps"] == [
        {"slices": ["human-native", "human-short"], "known_groups": 2},
        {"slices": ["human-native", "mixed-origin"], "known_groups": 1},
        {"slices": ["human-short", "mixed-origin"], "known_groups": 1},
    ]
    encoded = pc.canonical_json(audit)
    assert "first source" not in encoded
    assert first not in encoded

    grouped.source_document_groups.pop(native[0].item_id)
    with pytest.raises(ValueError, match="cover the manifest items"):
        pc.audit_source_groups(grouped)


def test_source_group_audit_distinguishes_all_unknown_v2_assignments():
    items = _full_manifest().items
    grouped = _manifest(
        items,
        version=pc.GROUPED_PROBE_CORPUS_VERSION,
        source_document_groups={item.item_id: None for item in items},
    )
    audit = pc.audit_source_groups(grouped)
    assert audit["group_assignments_declared"] is True
    assert audit["overall"]["unknown_group_items"] == len(items)
    assert audit["overall"]["group_size_histogram"] == {}
    assert audit["cross_slice_groups"] == 0


def test_source_group_audit_cli_needs_only_manifest(tmp_path: Path, capsys):
    from textforensics.cli import _run, build_parser
    from textforensics.config import Settings

    path = tmp_path / "manifest.json"
    original = _full_manifest()
    pc.write_manifest(path, original)
    raw = path.read_bytes()
    parser = build_parser()
    argv = ["drift", "corpus-audit", "--manifest", str(path)]
    assert _run(parser.parse_args(argv), Settings()) == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["corpus_manifest_sha256"] == hashlib.sha256(raw).hexdigest()
    assert payload["corpus_fingerprint"] == original.items_sha256
    assert set(entry.name for entry in tmp_path.iterdir()) == {"manifest.json"}

    with pytest.raises(ValueError, match="distinct from the input file"):
        _run(parser.parse_args([*argv, "--output", str(path)]), Settings())
    assert path.read_bytes() == raw

    output = tmp_path / "audit.json"
    assert _run(parser.parse_args([*argv, "--output", str(output)]), Settings()) == 0
    published = output.read_bytes()
    assert json.loads(published) == payload

    broken = original.to_dict()
    broken["items_sha256"] = "0" * 64
    path.write_text(json.dumps(broken), encoding="utf-8")
    with pytest.raises(ValueError, match="items_sha256"):
        _run(parser.parse_args([*argv, "--output", str(output)]), Settings())
    assert output.read_bytes() == published


@pytest.mark.parametrize(
    ("field", "value", "message"),
    [
        ("source_input", None, "requires format, sha256, and upstream_revision"),
        ("format", "unknown", "unsupported format"),
        ("sha256", "A" * 64, "sha256 must be"),
        ("upstream_revision", "abcdef", "upstream_revision must be"),
        ("upstream_revision", 123, "upstream_revision must be"),
        ("config", None, "requires non-empty dataset, config, and split"),
        ("dataset", "another-dataset", "source does not match"),
        ("split", "another-split", "source does not match"),
    ],
)
def test_grouped_manifest_validates_optional_source_inputs(field, value, message):
    items = list(_full_manifest().items)
    source = {
        "dataset": "mage",
        "config": "default",
        "split": "validation",
        "source_input": {
            "format": pc.VIEWER_SOURCE_INPUT_FORMAT,
            "sha256": pc.content_sha256("source sample"),
            "upstream_revision": "a" * 40,
        },
    }
    manifest = _manifest(
        items,
        version=pc.GROUPED_PROBE_CORPUS_VERSION,
        source_document_groups={item.item_id: None for item in items},
        sources={"human-native": source},
    )
    assert pc.verify_manifest(manifest) == []

    payload = manifest.to_dict()
    target = payload["sources"]["human-native"]
    if field in target["source_input"]:
        target = target["source_input"]
    target[field] = value
    changed = pc.ProbeCorpusManifest.from_dict(payload)
    assert changed.compute_items_sha256() == manifest.compute_items_sha256()
    assert any(message in issue for issue in pc.verify_manifest(changed))


def test_verify_manifest_catches_tamper():
    manifest = _full_manifest()
    tampered = pc.ProbeCorpusManifest(
        version=manifest.version,
        created_at_utc=manifest.created_at_utc,
        items=manifest.items,
        items_sha256="f" * 64,
        holdback_sha256=manifest.holdback_sha256,
        corpus_file_sha256=manifest.corpus_file_sha256,
        sources=manifest.sources,
        current_generators=manifest.current_generators,
        notes=manifest.notes,
    )
    problems = pc.verify_manifest(tampered)
    assert any("items_sha256" in p for p in problems)


def test_verify_manifest_catches_small_slice():
    items = [
        _item(slice_name=name, text=f"Text {name} {i}.") for name in pc.SLICES for i in range(10)
    ]
    manifest = _manifest(items)
    problems = pc.verify_manifest(manifest)
    assert any("below minimum" in p for p in problems)


def test_verify_manifest_catches_duplicate_and_bad_transform():
    first = _item(text="Same text.")
    second = _item(slice_name="human-short", text="Same text.")
    # Same text in two slices: identical content hash but different
    # item id (slice is part of the id) — allowed. A true duplicate
    # (same slice + same text) must be caught.
    dup = _item(text="Same text.")
    manifest = _manifest([first, dup, second])
    problems = pc.verify_manifest(manifest)
    assert any("duplicate item_id" in p for p in problems)

    bad = _item(
        slice_name="benign-transformed",
        text="Transformed text here.",
        transform_name="whitespace_collapse",
        base_content_sha256=None,
    )
    manifest = _manifest([bad])
    assert any("no base hash" in p for p in pc.verify_manifest(manifest))


@pytest.mark.parametrize("field", ["sources", "current_generators"])
@pytest.mark.parametrize("value", [float("nan"), float("inf"), float("-inf")])
def test_manifest_provenance_requires_finite_numbers(tmp_path, field, value):
    manifest = _full_manifest()
    path = tmp_path / "manifest.json"
    pc.write_manifest(path, manifest)
    previous = path.read_bytes()
    getattr(manifest, field)["measurements"] = {"weights": [0.125, value]}
    diagnostic = rf"{field}.*weights"

    with pytest.raises(ValueError, match=diagnostic):
        pc.ProbeCorpusManifest.from_dict(manifest.to_dict())
    assert any(field in issue and "weights" in issue for issue in pc.verify_manifest(manifest))

    with pytest.raises(ValueError, match=diagnostic):
        pc.write_manifest(path, manifest)
    assert path.read_bytes() == previous


@pytest.mark.parametrize("value", [float("nan"), float("inf"), float("-inf")])
def test_canonical_json_rejects_nonfinite_numbers(value):
    with pytest.raises(ValueError):
        pc.canonical_json({"sample_weight": value})


@pytest.mark.parametrize(
    "loader,key,value",
    [(pc.load_corpus_texts, "text", "synthetic text"), (pc.load_holdback, "label", 0)],
)
def test_probe_records_report_nonfinite_metadata(tmp_path, loader, key, value):
    path = tmp_path / "records.jsonl"
    row = {"item_id": "item-1", key: value, "sample_weight": float("nan")}
    path.write_text(json.dumps(row) + "\n", encoding="utf-8")
    with pytest.raises(ValueError, match=r"line 1.*sample_weight"):
        loader(path)


def test_manifest_preserves_finite_fractional_metadata(tmp_path):
    manifest = _full_manifest()
    manifest.sources["human-native"]["sampling_ratio"] = 0.125
    manifest.current_generators["sampling_ratio"] = 2.75
    path = tmp_path / "manifest.json"

    pc.write_manifest(path, manifest)

    assert pc.load_manifest(path).to_dict() == manifest.to_dict()
    assert pc.verify_manifest(pc.load_manifest(path)) == []


def test_invalid_group_number_returns_manifest_diagnostic():
    items = _full_manifest().items
    groups = {item.item_id: None for item in items}
    manifest = _manifest(
        items, version=pc.GROUPED_PROBE_CORPUS_VERSION, source_document_groups=groups
    )
    manifest.source_document_groups[items[0].item_id] = float("nan")

    problems = pc.verify_manifest(manifest)

    assert any("items_sha256 cannot be computed" in issue for issue in problems)
    assert any("source-document group digest" in issue for issue in problems)


def test_holdback_preserves_finite_fractional_metadata(tmp_path):
    path = tmp_path / "holdback.jsonl"
    row = {"item_id": "sample", "label": 0, "sample_weight": 0.125}
    path.write_text(pc.canonical_json(row) + "\n", encoding="utf-8")

    assert pc.load_holdback(path) == {"sample": row}


@pytest.mark.parametrize(
    ("case", "diagnostic"),
    [
        ("valid", None),
        ("malformed", "malformed base_content_sha256"),
        ("uppercase", "malformed base_content_sha256"),
        ("unchanged", "base_content_sha256 equals content_sha256"),
        ("counts", "word_count exceeds char_count"),
    ],
)
def test_manifest_audit_checks_transform_lineage_and_counts(
    tmp_path, capsys, monkeypatch, case, diagnostic
):
    import sys

    from textforensics.cli import main
    from textforensics.constants import EXIT_ERROR, EXIT_OK

    items = list(_full_manifest().items)
    index = next(i for i, item in enumerate(items) if item.slice == "benign-transformed")
    original = items[index]
    base_digest = {
        "malformed": "bad",
        "uppercase": "A" * 64,
        "unchanged": original.content_sha256,
    }.get(case, "a" * 64)
    count = original.char_count + 1 if case == "counts" else original.word_count
    items[index] = replace(
        original, transform_name="trailing_strip", base_content_sha256=base_digest, word_count=count
    )
    manifest = _manifest(items)
    problems = pc.verify_manifest(manifest)
    path, output = tmp_path / "manifest.json", tmp_path / "audit.json"
    pc.write_manifest(path, manifest)
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "textforensics",
            "drift",
            "corpus-audit",
            "--manifest",
            str(path),
            "--output",
            str(output),
        ],
    )

    if diagnostic is None:
        assert not problems
        assert main() == EXIT_OK
        assert json.loads(output.read_bytes())["corpus_fingerprint"] == manifest.items_sha256
    else:
        assert len(problems) == 1 and diagnostic in problems[0]
        assert main() == EXIT_ERROR
        captured = capsys.readouterr()
        assert not captured.out and diagnostic in captured.err
        assert not output.exists()


def test_item_from_dict_rejects_unknown_keys():
    with pytest.raises(ValueError):
        pc.ProbeCorpusItem.from_dict({**_item().to_dict(), "surprise": 1})


@pytest.mark.parametrize(
    "field",
    [
        "item_id",
        "slice",
        "content_sha256",
        "lang",
        "source_dataset",
        "source_config",
        "source_split",
        "source_id",
        "transform_name",
        "base_content_sha256",
    ],
)
def test_manifest_item_string_fields_reject_numeric_values(field):
    data = {**_item().to_dict(), field: 5}

    with pytest.raises(ValueError, match=rf"{field} must be a string"):
        pc.ProbeCorpusItem.from_dict(data)


@pytest.mark.parametrize("field", ["word_count", "char_count"])
@pytest.mark.parametrize("value", [True, 12.0, 12.5, float("inf"), float("nan"), "12", None])
def test_manifest_item_counts_require_integers(field, value):
    data = {**_item().to_dict(), field: value}

    with pytest.raises(ValueError, match=rf"{field} must be an integer"):
        pc.ProbeCorpusItem.from_dict(data)


@pytest.mark.parametrize(
    ("value", "diagnostic"),
    [
        ("note", "notes must be an array"),
        ({"note": "label"}, "notes must be an array"),
        (None, "notes must be an array"),
        (["first", 4], r"notes\[1\] must be a string"),
    ],
)
def test_manifest_notes_require_an_array_of_strings(value, diagnostic):
    data = {**_manifest([_item()]).to_dict(), "notes": value}

    with pytest.raises(ValueError, match=diagnostic):
        pc.ProbeCorpusManifest.from_dict(data)


def test_manifest_without_notes_preserves_legacy_default():
    data = _manifest([_item()]).to_dict()
    del data["notes"]

    assert pc.ProbeCorpusManifest.from_dict(data).notes == ()


def test_manifest_preserves_python_note_tuple():
    notes = ("first note", "A–B")
    data = {**_manifest([_item()]).to_dict(), "notes": notes}

    manifest = pc.ProbeCorpusManifest.from_dict(data)

    assert manifest.notes == notes
    assert manifest.to_dict()["notes"] == list(notes)


@pytest.mark.parametrize(
    ("field", "value", "kind"),
    [
        ("version", 1, "string"),
        ("created_at_utc", None, "string"),
        ("items_sha256", 5, "string"),
        ("holdback_sha256", 5, "string"),
        ("corpus_file_sha256", 5, "string"),
        ("items", {}, "array"),
        ("sources", [], "object"),
        ("current_generators", [["as_of", "2026-11-07"]], "object"),
    ],
)
def test_manifest_demands_recorded_field_types(field, value, kind):
    data = {**_manifest([_item()]).to_dict(), field: value}

    with pytest.raises(ValueError, match=rf"{field} must be an? {kind}"):
        pc.ProbeCorpusManifest.from_dict(data)


@pytest.mark.parametrize(
    "timestamp", ["2026-02-30T00:00:00Z", "2026-11-07", "2026-11-07T00:00:00+01:00"]
)
def test_manifest_verification_checks_creation_timestamp(timestamp):
    manifest = _manifest(_full_manifest().items, created_at_utc=timestamp)

    assert any("created_at_utc" in issue for issue in pc.verify_manifest(manifest))


def test_manifest_verification_accepts_zero_utc_offset():
    manifest = _manifest(_full_manifest().items, created_at_utc="2026-11-07T00:00:00+00:00")

    assert pc.verify_manifest(manifest) == []


def test_manifest_from_dict_rejects_unknown_format():
    data = _full_manifest().to_dict()
    data["format"] = "something-else/v9"
    with pytest.raises(ValueError):
        pc.ProbeCorpusManifest.from_dict(data)


def _write_frozen_probe_inputs(directory: Path, newline: str) -> pc.ProbeCorpusManifest:
    """Write matching synthetic corpus files and their manifest.

    Args:
        directory: Existing directory for the three required files.
        newline: Line delimiter for the text and holdback JSONL files.

    Returns:
        The manifest whose digests bind the written files.
    """
    items: list[pc.ProbeCorpusItem] = []
    corpus_lines: list[str] = []
    for name in pc.SLICES:
        for i in range(pc.MIN_SLICE_N):
            text = f"Exact probe text {name} {i}."
            if i == 0:
                text += " First\u0085second\u2028third\u2029fourth."
            items.append(_item(slice_name=name, text=text))
            corpus_lines.append(
                json.dumps({"item_id": items[-1].item_id, "text": text}, ensure_ascii=False)
            )
    holdback_lines = [
        json.dumps(
            {"item_id": item.item_id, "label": 0, "regime": "raw", "note": "A\u2028B"},
            ensure_ascii=False,
        )
        for item in items
    ]
    corpus_bytes = (newline.join(corpus_lines) + newline).encode("utf-8")
    holdback_bytes = (newline.join(holdback_lines) + newline).encode("utf-8")
    manifest = pc.build_manifest(
        items=items,
        created_at_utc="2026-11-07T00:00:00Z",
        holdback_sha256=hashlib.sha256(holdback_bytes).hexdigest(),
        corpus_file_sha256=hashlib.sha256(corpus_bytes).hexdigest(),
        sources={name: {"dataset": "mage"} for name in pc.SLICES},
        current_generators={"as_of": pc.CURRENT_GENERATORS_AS_OF},
        notes=[],
    )
    (directory / pc.CORPUS_FILE_NAME).write_bytes(corpus_bytes)
    (directory / pc.HOLDBACK_FILE_NAME).write_bytes(holdback_bytes)
    pc.write_manifest(directory / pc.MANIFEST_FILE_NAME, manifest)
    return manifest


@pytest.mark.parametrize("newline", ["\n", "\r\n"])
def test_corpus_files_verify_exact_match(tmp_path: Path, newline: str, capsys, monkeypatch):
    import sys

    from textforensics import detectors
    from textforensics.cli import main
    from textforensics.constants import EXIT_ERROR, EXIT_OK

    manifest = _write_frozen_probe_inputs(tmp_path, newline)
    corpus_path = tmp_path / pc.CORPUS_FILE_NAME
    holdback_path = tmp_path / pc.HOLDBACK_FILE_NAME
    corpus_bytes = corpus_path.read_bytes()
    holdback_bytes = holdback_path.read_bytes()
    items = manifest.items
    assert pc.verify_corpus_files(corpus_path, holdback_path, manifest) == []
    labels = pc.load_holdback(holdback_path)
    assert labels.keys() == {item.item_id for item in items}
    assert labels[items[0].item_id]["note"] == "A\u2028B"
    assert set(pc.load_corpus_texts(corpus_path)) == {item.item_id for item in items}

    manifest_path = tmp_path / pc.MANIFEST_FILE_NAME
    monkeypatch.setattr(detectors, "discover_detector_registry", lambda: pytest.fail("scored"))
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "textforensics",
            "drift",
            "corpus-check",
            "--manifest",
            str(manifest_path),
            "--texts",
            str(corpus_path),
            "--holdback",
            str(holdback_path),
        ],
    )
    assert main() == EXIT_OK
    assert f"Corpus fingerprint: {manifest.items_sha256}\n" in capsys.readouterr().out
    assert set(tmp_path.iterdir()) == {manifest_path, corpus_path, holdback_path}

    # Tamper with one text byte: verification must fail.
    tampered = corpus_bytes.replace(b"Exact probe", b"Exacx probe", 1)
    corpus_path.write_bytes(tampered)
    assert pc.verify_corpus_files(corpus_path, holdback_path, manifest) != []
    assert main() == EXIT_ERROR
    captured = capsys.readouterr()
    assert captured.out == ""
    assert "corpus file SHA-256 does not match the manifest" in captured.err

    corpus_path.write_bytes(corpus_bytes)
    holdback_path.write_bytes(holdback_bytes.replace(b'"label": 0', b'"label": 1', 1))
    assert main() == EXIT_ERROR
    captured = capsys.readouterr()
    assert captured.out == ""
    assert "holdback file SHA-256 does not match the manifest" in captured.err


@pytest.mark.parametrize(
    "case",
    [
        "fractional-count",
        "overflowing-count",
        "string-notes",
        "sources",
        "generators",
        "date",
        "nonfinite-source-metadata",
    ],
)
def test_corpus_check_reports_invalid_metadata_fields(tmp_path, capsys, monkeypatch, case):
    import sys

    from textforensics.cli import main
    from textforensics.constants import EXIT_ERROR

    manifest = _write_frozen_probe_inputs(tmp_path, "\n")
    path = tmp_path / pc.MANIFEST_FILE_NAME
    data = manifest.to_dict()
    invalid_fields = {
        "string-notes": ("notes", "A note"),
        "sources": ("sources", []),
        "generators": ("current_generators", []),
        "date": ("created_at_utc", "2026-02-30T00:00:00Z"),
    }
    if case in invalid_fields:
        field, value = invalid_fields[case]
        data[field] = value
    elif case == "nonfinite-source-metadata":
        field = "sampling_weight"
        data["sources"]["human-native"][field] = "out-of-range-placeholder"
    else:
        field = "word_count"
        if case == "fractional-count":
            data["items"][0][field] += 0.5
        else:
            data["items"][0][field] = "out-of-range-placeholder"
    rendered = json.dumps(data, allow_nan=False).replace('"out-of-range-placeholder"', "1e999")
    path.write_text(rendered, encoding="utf-8")
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "textforensics",
            "drift",
            "corpus-check",
            "--manifest",
            str(path),
            "--texts",
            str(tmp_path / pc.CORPUS_FILE_NAME),
            "--holdback",
            str(tmp_path / pc.HOLDBACK_FILE_NAME),
        ],
    )

    assert main() == EXIT_ERROR
    captured = capsys.readouterr()
    assert not captured.out
    assert field in captured.err
    assert path.read_text(encoding="utf-8") == rendered


@pytest.mark.parametrize(
    ("filename", "digest_field"),
    [
        (pc.CORPUS_FILE_NAME, "corpus_file_sha256"),
        (pc.HOLDBACK_FILE_NAME, "holdback_sha256"),
    ],
)
def test_corpus_check_reports_nonfinite_jsonl_metadata(
    tmp_path, capsys, monkeypatch, filename, digest_field
):
    import sys

    from textforensics.cli import main
    from textforensics.constants import EXIT_ERROR

    manifest = _write_frozen_probe_inputs(tmp_path, "\n")
    edited = tmp_path / filename
    first, remaining = edited.read_bytes().split(b"\n", 1)
    row = json.loads(first)
    row["sampling_weight"] = float("nan")
    content = json.dumps(row).encode("utf-8") + b"\n" + remaining
    edited.write_bytes(content)
    raw_manifest = manifest.to_dict()
    raw_manifest[digest_field] = hashlib.sha256(content).hexdigest()
    manifest_path = tmp_path / pc.MANIFEST_FILE_NAME
    manifest_path.write_text(json.dumps(raw_manifest), encoding="utf-8")
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "textforensics",
            "drift",
            "corpus-check",
            "--manifest",
            str(manifest_path),
            "--texts",
            str(tmp_path / pc.CORPUS_FILE_NAME),
            "--holdback",
            str(tmp_path / pc.HOLDBACK_FILE_NAME),
        ],
    )

    assert main() == EXIT_ERROR
    captured = capsys.readouterr()
    assert not captured.out
    assert "line 1" in captured.err and "sampling_weight" in captured.err
    assert edited.read_bytes() == content


def test_drift_run_reports_only_files_it_wrote(tmp_path: Path, capsys, monkeypatch):
    import sys

    from textforensics.cli import main
    from textforensics.constants import EXIT_OK

    manifest = _write_frozen_probe_inputs(tmp_path, "\n")
    history = tmp_path / "history"
    preview = tmp_path / "preview.json"
    command = [
        "textforensics",
        "drift",
        "run",
        "--manifest",
        str(tmp_path / pc.MANIFEST_FILE_NAME),
        "--texts",
        str(tmp_path / pc.CORPUS_FILE_NAME),
        "--holdback",
        str(tmp_path / pc.HOLDBACK_FILE_NAME),
        "--runs-dir",
        str(history),
        "--scope",
        "event-driven",
    ]
    monkeypatch.setattr(sys, "argv", [*command, "--dry-run"])
    assert main() == EXIT_OK
    output = capsys.readouterr().out
    assert output.splitlines()[-1] == "  dry run: preview only."
    assert "  manifest:" not in output
    assert not history.exists()

    monkeypatch.setattr(sys, "argv", [*command, "--dry-run", "--output", str(preview)])
    assert main() == EXIT_OK
    output = capsys.readouterr().out
    assert output.splitlines()[-1] == f"  dry run preview: {preview}"
    assert "  manifest:" not in output
    assert json.loads(preview.read_bytes())["corpus_fingerprint"] == manifest.items_sha256
    assert not history.exists()

    monkeypatch.setattr(sys, "argv", command)
    assert main() == EXIT_OK
    (saved,) = history.glob("run-*.json")
    assert capsys.readouterr().out.splitlines()[-1] == f"  manifest: {saved}"
    assert json.loads(saved.read_bytes())["corpus_fingerprint"] == manifest.items_sha256


@pytest.mark.parametrize(
    ("loader", "record", "message"),
    [
        (pc.load_corpus_texts, [], "requires a JSON object"),
        (pc.load_corpus_texts, {"item_id": 1, "text": "example"}, "string item_id"),
        (pc.load_corpus_texts, {"item_id": "test", "text": None}, "requires string text"),
        (pc.load_holdback, {"item_id": " ", "label": 0}, "string item_id"),
        (pc.load_holdback, {"item_id": "test", "label": True}, "has bad label"),
        (pc.load_holdback, {"item_id": "test", "label": 1.0}, "has bad label"),
    ],
)
def test_probe_file_loaders_reject_invalid_record_types(tmp_path, loader, record, message):
    path = tmp_path / "records.jsonl"
    path.write_text(json.dumps(record) + "\n", encoding="utf-8")
    with pytest.raises(ValueError, match=message):
        loader(path)


def test_holdback_labels_are_separate_from_corpus(tmp_path: Path):
    corpus_path = tmp_path / pc.CORPUS_FILE_NAME
    corpus_path.write_text(
        '{"item_id": "pc100-human-native-abc", "text": "hi"}\n', encoding="utf-8"
    )
    texts = pc.load_corpus_texts(corpus_path)
    assert "label" not in json.loads(
        (tmp_path / pc.CORPUS_FILE_NAME).read_text(encoding="utf-8").splitlines()[0]
    )
    assert texts == {"pc100-human-native-abc": "hi"}
    holdback_path = tmp_path / pc.HOLDBACK_FILE_NAME
    holdback_path.write_text(
        '{"item_id": "pc100-human-native-abc", "label": 0, "regime": "raw"}\n',
        encoding="utf-8",
    )
    assert pc.load_holdback(holdback_path)["pc100-human-native-abc"]["label"] == 0


def test_build_excludes_cached_unicode_text(tmp_path: Path, monkeypatch):
    from scripts import build_probe_corpus as builder

    cached = tmp_path / "example" / "default" / "test.jsonl"
    cached.parent.mkdir(parents=True)
    text = "Source first\u0085source second."
    cached.write_bytes((json.dumps({"text": text}, ensure_ascii=False) + "\n").encode("utf-8"))
    monkeypatch.setattr(builder, "default_cache_dir", lambda: tmp_path)
    assert builder._u1_exclusion_hashes() == {pc.content_sha256(text)}


@pytest.fixture
def synthetic_probe_builder(tmp_path: Path, monkeypatch):
    from types import SimpleNamespace

    from scripts import build_probe_corpus as builder
    from textforensics.datasets import NormalizedRow

    def row(dataset, index, label, *, parent=None, **meta):
        _, config, split, _, _ = builder.FETCH_PLAN[dataset]
        return NormalizedRow(
            text=f"{dataset} example {index}. " + "A sample passage for local evaluation.  " * 14,
            label=label,
            dataset=dataset,
            config=config,
            split=split,
            source_id=str(index),
            regime="test",
            meta=meta,
            source_document_id=parent,
        )

    rows = {
        "mage": [row("mage", i, 0, parent="known original" if i == 2 else None) for i in range(27)]
        + [row("mage", i + 100, 1) for i in range(27)],
        "raid": [
            row(
                "raid",
                i,
                1,
                attack=attack,
                source_id="linked original" if i % 2 == 0 else f"original-{i}",
            )
            for i, attack in enumerate(("paraphrase", "paraphrase", "synonym", "synonym"))
        ],
        "beemo": [row("beemo", i, 0, kind="human") for i in range(2)],
        "opai_bench": [
            row("opai_bench", i, None, version="v4", document_hash_id="mixed source")
            for i in range(2)
        ],
    }
    detectrl = [row("detectrl_x", i, 1, parent=f"document-{i}", lang="english") for i in range(2)]
    v1 = tmp_path / pc.PROBE_CORPUS_VERSION
    v2 = tmp_path / pc.GROUPED_PROBE_CORPUS_VERSION
    monkeypatch.setattr(builder, "CACHE_VERSION_DIR", v1)
    monkeypatch.setattr(builder, "SLICE_N", 2)
    monkeypatch.setattr(pc, "MIN_SLICE_N", 2)
    monkeypatch.setattr(builder, "DatasetsServerClient", SimpleNamespace)
    monkeypatch.setattr(builder, "_check_totals", lambda client, *, pinned: None)
    monkeypatch.setattr(builder, "_u1_exclusion_hashes", set)
    monkeypatch.setattr(
        builder,
        "_fetch_strided_cached",
        lambda key, *args, **kwargs: (rows[key], pc.content_sha256(key)),
    )
    monkeypatch.setattr(builder, "map_row", lambda dataset, raw, *args, **kwargs: [raw])
    monkeypatch.setattr(builder, "detectrl_x_raw_path", lambda: tmp_path / "unused.jsonl")
    monkeypatch.setattr(builder, "verify_detectrl_x_file", lambda path: path)
    monkeypatch.setattr(
        builder,
        "sample_detectrl_x_rows",
        lambda path, fit, evaluation: ([], list(enumerate(detectrl)), {"test": 48_000}),
    )
    return builder, v1, v2


def test_builder_preserves_v1_and_publishes_verified_groups(
    tmp_path: Path, synthetic_probe_builder, monkeypatch
):
    builder, v1, v2 = synthetic_probe_builder
    assert builder.main([]) == 0
    original = {path.name: path.read_bytes() for path in v1.iterdir()}
    with monkeypatch.context() as fail:
        fail.setattr(pc, "verify_corpus_files", lambda *args: ["injected verification failure"])
        assert builder.main(["--version", pc.GROUPED_PROBE_CORPUS_VERSION]) == 1
    assert sorted(tmp_path.iterdir()) == [v1]
    assert builder.main(["--version", pc.GROUPED_PROBE_CORPUS_VERSION]) == 0
    assert builder.main(["--version", pc.GROUPED_PROBE_CORPUS_VERSION, "--verify-only"]) == 0
    assert builder.main(["--version", pc.GROUPED_PROBE_CORPUS_VERSION]) == 1

    grouped = pc.load_manifest(v2 / pc.MANIFEST_FILE_NAME)
    assert {path.name: path.read_bytes() for path in v1.iterdir()} == original
    for name in (pc.CORPUS_FILE_NAME, pc.HOLDBACK_FILE_NAME):
        assert (v2 / name).read_bytes() == original[name]
    assert grouped.source_document_groups is not None
    assert grouped.sources["human-native"]["source_input"] == {
        "format": "viewer-jsonl",
        "sha256": pc.content_sha256("mage"),
        "upstream_revision": None,
    }
    assert (
        "source_input" not in pc.load_manifest(v1 / pc.MANIFEST_FILE_NAME).sources["human-native"]
    )
    assert grouped.sources["ai-current-generator"]["source_input"]["sha256"] == (
        builder.DETECTRL_X_SHA256
    )
    by_row = {
        item.source_id: grouped.source_document_groups[item.item_id]
        for item in grouped.items
        if item.source_dataset == "raid"
    }
    assert by_row["0"] == by_row["2"] and by_row["0"] is not None
    transformed = next(
        item
        for item in grouped.items
        if item.slice == "benign-transformed" and item.source_id == "2"
    )
    assert grouped.source_document_groups[transformed.item_id] == pc.content_sha256(
        pc.canonical_json(["mage", "known original"])
    )
    assert all(
        grouped.source_document_groups[item.item_id] is None
        for item in grouped.items
        if item.slice == "human-native"
    )


def test_grouped_corpus_drift_run_binds_both_manifest_digests(
    tmp_path: Path, synthetic_probe_builder
):
    from textforensics.cli import _run, build_parser
    from textforensics.config import Settings
    from textforensics.constants import EXIT_ERROR

    builder, _, v2 = synthetic_probe_builder
    revision = "a" * 40
    assert builder.main(["--expect-revision", f"mage={revision}"]) == 1
    assert not v2.exists()
    assert (
        builder.main(
            ["--version", pc.GROUPED_PROBE_CORPUS_VERSION, "--expect-revision", f"mage={revision}"]
        )
        == 0
    )
    manifest = v2 / pc.MANIFEST_FILE_NAME
    grouped = pc.load_manifest(manifest)
    assert grouped.sources["human-native"]["source_input"]["upstream_revision"] == revision
    assert grouped.sources["ai-humanized"]["source_input"]["upstream_revision"] is None
    result_path = tmp_path / "run.json"
    runs = tmp_path / "runs"
    args = build_parser().parse_args(
        [
            "drift",
            "run",
            "--dry-run",
            "--scope",
            "monthly-current-generator",
            "--manifest",
            str(manifest),
            "--texts",
            str(v2 / pc.CORPUS_FILE_NAME),
            "--holdback",
            str(v2 / pc.HOLDBACK_FILE_NAME),
            "--runs-dir",
            str(runs),
            "--output",
            str(result_path),
        ]
    )
    assert _run(args, Settings()) == 0
    result = json.loads(result_path.read_bytes())
    assert result["corpus_version"] == pc.GROUPED_PROBE_CORPUS_VERSION
    assert result["corpus_fingerprint"] == grouped.items_sha256
    assert result["corpus_manifest_sha256"] == hashlib.sha256(manifest.read_bytes()).hexdigest()
    assert not runs.exists()

    published = result_path.read_bytes()
    changed = grouped.to_dict()
    changed["sources"]["human-native"]["source_input"]["sha256"] = "invalid"
    manifest.write_text(json.dumps(changed), encoding="utf-8")
    assert _run(args, Settings()) == EXIT_ERROR
    assert result_path.read_bytes() == published
    assert not runs.exists()


def test_grouped_fetch_reuses_legacy_samples_and_writes_new_samples_separately(
    tmp_path: Path, monkeypatch
):
    from scripts import build_probe_corpus as builder

    legacy = tmp_path / "legacy"
    legacy.mkdir()
    data = '{"text":"cached sample"}\n'
    original = legacy / "fetch-mage-default-validation-n1.jsonl"
    original.write_text(data, encoding="utf-8")
    fresh_cache = tmp_path / "fetch"
    monkeypatch.setattr(builder, "CACHE_VERSION_DIR", legacy)
    monkeypatch.setattr(
        builder,
        "fetch_strided_sample",
        lambda *args, **kwargs: [{"text": "new sample"}, {"text": "second sample"}],
    )
    client = builder.DatasetsServerClient()

    assert builder._fetch_strided_cached(
        "mage", "default", "validation", 1, 10, client, cache_dir=fresh_cache
    ) == ([{"text": "cached sample"}], pc.content_sha256(data))
    assert not fresh_cache.exists()
    rows, digest = builder._fetch_strided_cached(
        "mage", "default", "validation", 2, 10, client, cache_dir=fresh_cache
    )
    assert rows == [{"text": "new sample"}, {"text": "second sample"}]
    assert original.read_text(encoding="utf-8") == data
    assert list(legacy.iterdir()) == [original]
    assert (
        digest
        == hashlib.sha256(
            (fresh_cache / "fetch-mage-default-validation-n2.jsonl").read_bytes()
        ).hexdigest()
    )


def test_pinned_sample_confirms_each_response_and_reuses_only_its_verified_cache(
    tmp_path: Path, monkeypatch
):
    from io import BytesIO
    from urllib.parse import parse_qs, urlsplit

    from scripts import build_probe_corpus as builder
    from textforensics import datasets

    legacy = tmp_path / "legacy"
    legacy.mkdir()
    data = '{"text":"legacy row"}\n' * 2
    original = legacy / "fetch-mage-default-validation-n2.jsonl"
    original.write_text(data, encoding="utf-8")
    monkeypatch.setattr(builder, "CACHE_VERSION_DIR", legacy)
    revision = "a" * 40
    changed_revision = "b" * 40
    returned_revision = revision
    calls = []

    def respond(request, **kwargs):
        url = urlsplit(request.full_url)
        calls.append(url.path)
        if url.path == "/size":
            payload = {
                "size": {"splits": [{"config": "default", "split": "validation", "num_rows": 10}]}
            }
            reported = revision
        else:
            index = int(parse_qs(url.query)["offset"][0])
            payload = {"rows": [{"row_idx": index, "row": {"text": f"sample {index}"}}]}
            reported = returned_revision if index else revision
        result = BytesIO(json.dumps(payload).encode())
        result.headers = {"x-revision": reported}
        return result

    monkeypatch.setattr(datasets, "_guarded_urlopen", respond)
    client = builder.DatasetsServerClient(expected_revision=revision, retries=0)
    cache = tmp_path / "fetch"
    args = ("mage", "default", "validation", 2, 10, client)
    returned_revision = changed_revision
    with pytest.raises(datasets.DatasetFetchError, match="revision"):
        builder._fetch_strided_cached(*args, cache_dir=cache)
    assert not cache.exists()

    returned_revision = revision
    calls.clear()
    rows, digest = builder._fetch_strided_cached(*args, cache_dir=cache)
    assert calls == ["/size", "/rows", "/rows"]
    assert rows == [{"text": "sample 0"}, {"text": "sample 5"}]
    assert original.read_text(encoding="utf-8") == data

    calls.clear()
    assert builder._fetch_strided_cached(*args, cache_dir=cache) == (rows, digest)
    assert calls == []
    (stored,) = cache.rglob("*.json")
    record = json.loads(stored.read_bytes())
    record["rows"][0]["text"] = "changed sample"
    stored.write_text(json.dumps(record), encoding="utf-8")
    with pytest.raises(RuntimeError, match="digest differs"):
        builder._fetch_strided_cached(*args, cache_dir=cache)
    assert calls == []


def test_build_resumes_cached_unicode_text(tmp_path: Path, monkeypatch):
    from scripts import build_probe_corpus as builder

    rows = [{"text": "Source first\u2029source second."}]
    cached = tmp_path / "fetch-mage-default-validation-n1.jsonl"
    cached.write_bytes((json.dumps(rows[0], ensure_ascii=False) + "\n").encode("utf-8"))
    monkeypatch.setattr(builder, "CACHE_VERSION_DIR", tmp_path)
    assert builder._fetch_strided_cached(
        "mage", "default", "validation", 1, 1, builder.DatasetsServerClient()
    ) == (
        rows,
        hashlib.sha256(cached.read_bytes()).hexdigest(),
    )


def test_rebuild_from_manifest_reproduces_hashes(tmp_path: Path):
    # Frozen means: the same item list always yields the same
    # fingerprint, and a changed item always changes it.
    manifest = _full_manifest()
    again = pc.build_manifest(
        items=list(manifest.items),
        created_at_utc=manifest.created_at_utc,
        holdback_sha256=manifest.holdback_sha256,
        corpus_file_sha256=manifest.corpus_file_sha256,
        sources=manifest.sources,
        current_generators=manifest.current_generators,
        notes=list(manifest.notes),
    )
    assert again.items_sha256 == manifest.items_sha256
    changed = list(manifest.items)
    changed[0] = _item(text="A different text entirely.")
    rebuilt = pc.build_manifest(
        items=changed,
        created_at_utc=manifest.created_at_utc,
        holdback_sha256=manifest.holdback_sha256,
        corpus_file_sha256=manifest.corpus_file_sha256,
        sources=manifest.sources,
        current_generators=manifest.current_generators,
        notes=list(manifest.notes),
    )
    assert rebuilt.items_sha256 != manifest.items_sha256


def test_committed_manifest_is_self_consistent():
    """The committed manifest (written by the build) must verify.

    Skipped until the build has run — the module tests above cover
    the mechanics with synthetic fixtures.
    """
    path = Path("docs/probe-corpus/v1.0.0/manifest.json")
    if not path.exists():
        pytest.skip("committed manifest not built yet")
    manifest = pc.load_manifest(path)
    assert manifest.version == pc.PROBE_CORPUS_VERSION
    assert pc.verify_manifest(manifest) == []
    counts = manifest.slice_counts()
    assert set(counts) == set(pc.SLICES)
    assert sum(counts.values()) == len(manifest.items)
    assert all(count >= pc.MIN_SLICE_N for count in counts.values())


@pytest.mark.parametrize(
    ("changes", "message"),
    [
        ({"slice": "unregistered"}, "unknown slice"),
        ({"content_sha256": "bad"}, "malformed content_sha256"),
        ({"word_count": 0}, "non-positive count"),
        ({"base_content_sha256": "a" * 64}, "base hash but no transform"),
        ({"transform_name": "unregistered", "base_content_sha256": "a" * 64}, "unknown transform"),
        ({"item_id": "foreign"}, "does not match its content-addressed id"),
    ],
)
def test_manifest_review_reports_invalid_item_semantics(changes, message):
    manifest = _full_manifest()
    items = list(manifest.items)
    items[0] = replace(items[0], **changes)
    invalid = _manifest(items)
    assert any(message in problem for problem in pc.verify_manifest(invalid))


@pytest.mark.parametrize("field", ["word_count", "char_count"])
@pytest.mark.parametrize("value", [True, 2.5, "20"])
def test_manifest_review_requires_integer_counts_from_python_callers(field, value):
    manifest = _full_manifest()
    items = list(manifest.items)
    items[0] = replace(items[0], **{field: value})
    invalid = _manifest(items)
    assert any("counts must be integers" in problem for problem in pc.verify_manifest(invalid))


def test_manifest_requires_group_assignments_as_an_object():
    with pytest.raises(ValueError, match="source_document_groups must be an object"):
        replace(_full_manifest(), source_document_groups=[])


@pytest.mark.parametrize("field", ["holdback_sha256", "corpus_file_sha256"])
def test_manifest_review_identifies_malformed_file_digest(field):
    invalid = replace(_full_manifest(), **{field: "unknown"})
    assert f"{field} is not a 64-char lowercase hex SHA-256" in pc.verify_manifest(invalid)


@pytest.mark.parametrize(
    ("loader", "row", "message"),
    [
        (
            pc.load_corpus_texts,
            {"item_id": "sample", "text": "first"},
            "corpus file has duplicate item_id",
        ),
        (
            pc.load_holdback,
            {"item_id": "sample", "label": 0},
            "holdback file has duplicate item_id",
        ),
    ],
)
def test_probe_files_refuse_duplicate_observation_ids(tmp_path, loader, row, message):
    path = tmp_path / "records.jsonl"
    path.write_text((json.dumps(row) + "\n") * 2, encoding="utf-8")
    with pytest.raises(ValueError, match=message):
        loader(path)


def test_frozen_corpus_review_reports_all_missing_items_and_labels(tmp_path):
    manifest = _write_frozen_probe_inputs(tmp_path, "\n")
    corpus_path = tmp_path / pc.CORPUS_FILE_NAME
    holdback_path = tmp_path / pc.HOLDBACK_FILE_NAME
    corpus_path.write_bytes(b"".join(corpus_path.read_bytes().splitlines(keepends=True)[1:]))
    holdback_path.write_bytes(b"".join(holdback_path.read_bytes().splitlines(keepends=True)[1:]))

    problems = pc.verify_corpus_files(corpus_path, holdback_path, manifest)
    assert any("corpus file item ids do not match the manifest" in problem for problem in problems)
    assert "holdback entries do not cover the manifest items exactly" in problems


def test_frozen_corpus_review_checks_text_counts_independently(tmp_path):
    manifest = _write_frozen_probe_inputs(tmp_path, "\n")
    items = list(manifest.items)
    item = items[0]
    items[0] = replace(item, word_count=item.word_count + 1)
    invalid = replace(manifest, items=tuple(items))
    invalid = replace(invalid, items_sha256=invalid.compute_items_sha256())
    assert pc.verify_manifest(invalid) == []

    assert pc.verify_corpus_files(
        tmp_path / pc.CORPUS_FILE_NAME, tmp_path / pc.HOLDBACK_FILE_NAME, invalid
    ) == [f"item {item.item_id} counts do not match its text"]
