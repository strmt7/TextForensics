"""End-to-end tests for perform_probe_run (U3).

These tests drive the whole run path — synthetic frozen corpus,
stub detector, real DriftObservatory scoring, real run history —
with small synthetic fixtures. No datasets are fetched and no
corpus files are touched.
"""

from __future__ import annotations

import hashlib
import json
from datetime import UTC, datetime, timedelta, timezone
from pathlib import Path

import pytest

from tests.test_validation_trustmap import make_record_dict, registry_of
from textforensics import _build_info
from textforensics.detectors import DetectorPrediction
from textforensics.probe_runs import (
    ProbeRunError,
    git_code_sha,
    load_run,
    load_run_history,
    perform_probe_run,
    summarize_longitudinal,
    validate_run_manifest,
)
from textforensics.schema import validate_probe_run
from textforensics.validation import ValidationRegistry

DETECTOR_ID = "test/stub-detector"
DETECTOR_VERSION = "0.1.0"

# slice -> (n_items, kind, label); kind is the text marker the stub
# detector keys on. human-native has 120 items so its FPR is
# claimable (MIN_SLICE_N_FOR_FPR_CLAIM = 100); the rest have 50.
SLICE_PLAN: tuple[tuple[str, int, str, int | None], ...] = (
    ("human-native", 120, "HUMAN", 0),
    ("human-short", 50, "HUMAN", 0),
    ("ai-current-generator", 50, "MACHINE", 1),
    ("ai-legacy-generator", 50, "MACHINE", 1),
    ("ai-paraphrased", 50, "MACHINE", 1),
    ("ai-humanized", 50, "MACHINE", 1),
    ("mixed-origin", 50, "MACHINE", None),
    ("benign-transformed", 50, "HUMAN", 0),
)


class StubDetector:
    """Deterministic stub: HUMAN text scores low, MACHINE text high."""

    detector_id = DETECTOR_ID
    detector_version = DETECTOR_VERSION
    detector_family = "stub"

    def __init__(self, *, shift: float = 0.0, flip_human: bool = False) -> None:
        self.shift = shift
        self.flip_human = flip_human
        self.calls = 0

    def detect(self, text: str) -> DetectorPrediction:
        self.calls += 1
        is_machine = "MACHINE" in text
        score = 0.8 if is_machine else 0.2
        if self.flip_human and not is_machine:
            score = 0.9
        score = min(0.99, max(0.01, score + self.shift))
        return DetectorPrediction(
            schema="textforensics.detector-result/v1",
            detector_id=self.detector_id,
            detector_version=self.detector_version,
            detector_family=self.detector_family,
            execution="local",
            score=score,
            score_semantics="stub test score; not a probability",
            verdict="ai_like" if score >= 0.68 else "human_like",
            threshold=0.68,
        )


def _build_corpus() -> tuple[dict, dict[str, str], dict[str, dict]]:
    items: list[dict] = []
    texts: dict[str, str] = {}
    holdback: dict[str, dict] = {}
    for slice_name, n, kind, label in SLICE_PLAN:
        for i in range(n):
            item_id = f"{slice_name}-{i:03d}"
            text = f"{kind} probe text number {i}. " + "lorem ipsum dolor sit amet. " * 12
            items.append(
                {
                    "item_id": item_id,
                    "slice": slice_name,
                    "content_sha256": hashlib.sha256(text.encode("utf-8")).hexdigest(),
                    "word_count": len(text.split()),
                    "char_count": len(text),
                    "lang": "en",
                    "source_dataset": "synthetic",
                    "source_config": "test",
                    "source_split": "train",
                    "source_id": item_id,
                    "transform_name": None,
                    "base_content_sha256": None,
                }
            )
            texts[item_id] = text
            holdback[item_id] = {"label": label, "regime": slice_name}
    items_json = json.dumps(items, sort_keys=True)
    manifest = {
        "format": "textforensics.probe-corpus/v1",
        "version": "1.0.0",
        "created_at_utc": "2026-11-07T00:00:00Z",
        "items": items,
        "items_sha256": hashlib.sha256(items_json.encode("utf-8")).hexdigest(),
        "holdback_sha256": hashlib.sha256(b"holdback").hexdigest(),
        "corpus_file_sha256": hashlib.sha256(b"corpus").hexdigest(),
        "sources": {"synthetic": {"description": "synthetic fixture corpus"}},
        "current_generators": {"as_of": "2026-11-07", "generators": []},
        "notes": ["synthetic fixture corpus for perform_probe_run tests"],
    }
    return manifest, texts, holdback


def _run(
    manifest: dict,
    texts: dict,
    holdback: dict,
    detector: StubDetector,
    runs_dir: Path,
    *,
    scope: str = "full",
    registry_path: Path | None = None,
    dry_run: bool = False,
    run_at: datetime | None = None,
    primitives: object = None,
) -> dict:
    return perform_probe_run(
        manifest=manifest,
        texts=texts,
        holdback_loader=lambda: holdback,
        detector=detector,
        scope=scope,
        runs_dir=runs_dir,
        registry_path=registry_path,
        dry_run=dry_run,
        primitives=primitives,
        run_at=run_at,
    )


def _make_stub_primitives():
    """Build the same closed-form test-double primitives as
    tests/test_probe_runs.py (imported helpers, one shared stub)."""
    import types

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

    return types.SimpleNamespace(
        wilson_ci=_wilson_ci,
        ks_statistic=_ks_statistic,
        ks_pvalue=_ks_pvalue,
        psi=_psi,
        flip_summary=_flip_summary,
        ece=_ece,
        brier=_brier,
        set_coverage=_set_coverage,
        coverage_shortfall_pp=_coverage_shortfall_pp,
        fpr_at_threshold=_fpr_at_threshold,
        worst_slice_fpr=_worst_slice_fpr,
        tpr_at_fpr=_tpr_at_fpr,
        abstention_rate=_abstention_rate,
        metadata_diff=_metadata_diff,
        holm_adjusted=_holm_adjusted,
    )


@pytest.fixture
def primitives():
    return _make_stub_primitives()


@pytest.mark.parametrize(
    ("revision", "verified", "expected"),
    [
        ("a" * 40, True, "a" * 40),
        ("a" * 40, False, "unknown"),
        ("a" * 40, "true", "unknown"),
        ("g" * 40, True, "unknown"),
        ("a" * 39, True, "unknown"),
        (None, True, "unknown"),
    ],
)
def test_probe_code_sha_uses_verified_build_identity(monkeypatch, revision, verified, expected):
    monkeypatch.setitem(_build_info.BUILD_INFO, "source_commit", revision)
    monkeypatch.setitem(_build_info.BUILD_INFO, "source_commit_verified", verified)
    assert git_code_sha() == expected


def test_probe_code_sha_checks_an_explicit_source_root(tmp_path, monkeypatch):
    monkeypatch.setitem(_build_info.BUILD_INFO, "source_commit", "a" * 40)
    monkeypatch.setitem(_build_info.BUILD_INFO, "source_commit_verified", True)
    assert git_code_sha(repo_root=tmp_path) == "unknown"


def test_live_probe_clock_interprets_naive_time_as_utc(tmp_path):
    class RejectImplicitLocalTime(datetime):
        def astimezone(self, tz=None):
            assert self.utcoffset() is not None, "naive run time reached the system time zone"
            return super().astimezone(tz)

    manifest, texts, holdback = _build_corpus()
    run = _run(
        manifest,
        texts,
        holdback,
        StubDetector(),
        tmp_path,
        dry_run=True,
        run_at=RejectImplicitLocalTime(2026, 12, 4),
    )
    assert run["run_at_utc"] == "2026-12-04T00:00:00Z"


def test_live_probe_clock_rejects_utc_overflow_before_scoring(tmp_path):
    manifest, texts, holdback = _build_corpus()
    detector = StubDetector()
    with pytest.raises(ProbeRunError, match=r"run_at.*UTC"):
        _run(
            manifest,
            texts,
            holdback,
            detector,
            tmp_path,
            run_at=datetime.max.replace(tzinfo=timezone(-timedelta(hours=1))),
        )
    assert detector.calls == 0
    assert list(tmp_path.iterdir()) == []


def test_first_run_is_baseline_and_clean(tmp_path, primitives, monkeypatch):
    code_sha = "b" * 40
    monkeypatch.setitem(_build_info.BUILD_INFO, "source_commit", code_sha)
    monkeypatch.setitem(_build_info.BUILD_INFO, "source_commit_verified", True)
    manifest, texts, holdback = _build_corpus()
    detector = StubDetector()
    run = _run(manifest, texts, holdback, detector, tmp_path, primitives=primitives)
    validate_run_manifest(run)
    assert run["code_sha"] == code_sha
    assert run["is_baseline"] is True
    assert run["baseline_run_id"] == run["run_id"]
    assert run["previous_run_id"] is None
    assert run["alerts"] == []
    assert not any(a["tier"] == 1 for a in run["alerts"])
    assert len(run["score_series"]) == 470
    assert run["metrics"]["overall"]["n"] == 470
    assert run["metrics"]["slices"]["human-native"]["human_fpr"]["fpr"] == 0.0
    assert run["metrics"]["worst_slice_fpr"]["fpr"] == 0.0
    # No raw text anywhere in the manifest.
    assert "lorem ipsum" not in json.dumps(run)
    assert json.loads((tmp_path / f"run-{run['run_id']}.json").read_bytes())["code_sha"] == code_sha


def test_scoreless_abstention_round_trips_into_the_next_run(tmp_path):
    class ScorelessDetector(StubDetector):
        def detect(self, text):
            prediction = super().detect(text)
            if self.calls == 1:
                prediction.score = None
                prediction.verdict = "abstain"
                prediction.threshold = None
            else:
                prediction.native_score_direction = "higher_means_ai"
            return prediction

    manifest, texts, holdback = _build_corpus()
    manifest["items"] = manifest["items"][:2]
    manifest["items_sha256"] = hashlib.sha256(
        json.dumps(manifest["items"], sort_keys=True).encode()
    ).hexdigest()
    first_id = manifest["items"][0]["item_id"]
    first = _run(
        manifest,
        texts,
        holdback,
        ScorelessDetector(),
        tmp_path,
        run_at=datetime(2026, 12, 4, tzinfo=UTC),
    )
    assert first["schema"] == "textforensics.probe-run/v2"
    assert first["score_series"][first_id]["score"] is None
    assert first["score_series"][first_id]["verdict"] == "abstain"
    assert first["completeness"]["abstained_item_ids"] == [first_id]
    assert first["metrics"]["overall"]["n"] == 2
    assert first["metrics"]["score_direction"] == "higher_means_ai"
    assert not first["completeness"]["support_eligible"]
    assert validate_probe_run(first) == []

    mislabeled = {**first, "schema": "textforensics.probe-run/v1"}
    assert validate_probe_run(mislabeled)
    with pytest.raises(ProbeRunError, match="score"):
        validate_run_manifest(mislabeled)

    second = _run(
        manifest,
        texts,
        holdback,
        StubDetector(),
        tmp_path,
        run_at=datetime(2026, 12, 5, tzinfo=UTC),
    )
    assert second["schema"] == "textforensics.probe-run/v1"
    assert second["metrics"]["overall"]["flips"]["from_abstain"] == 1
    assert validate_probe_run(second) == []
    assert load_run_history(tmp_path) == [first, second]


def test_backdated_probe_uses_only_strictly_earlier_history(tmp_path):
    manifest, texts, holdback = _build_corpus()
    start = datetime(2026, 12, 4, tzinfo=UTC)
    early = _run(
        manifest,
        texts,
        holdback,
        StubDetector(),
        tmp_path,
        run_at=start.replace(day=2),
    )
    _run(manifest, texts, holdback, StubDetector(shift=0.01), tmp_path, run_at=start)
    _run(manifest, texts, holdback, StubDetector(shift=0.01), tmp_path, run_at=start.replace(day=5))
    replay = _run(
        manifest,
        texts,
        holdback,
        StubDetector(),
        tmp_path,
        dry_run=True,
        run_at=start.astimezone(timezone(timedelta(hours=5))),
    )
    assert replay["previous_run_id"] == early["run_id"]
    assert replay["baseline_run_id"] == early["run_id"]
    assert replay["metrics"]["overall"]["flips"]["flips"] == 0
    assert len(load_run_history(tmp_path)) == 3


def test_backdated_first_run_does_not_select_a_future_baseline(tmp_path):
    manifest, texts, holdback = _build_corpus()
    future = _run(
        manifest,
        texts,
        holdback,
        StubDetector(),
        tmp_path,
        run_at=datetime(2026, 12, 5, tzinfo=UTC),
    )
    earlier = _run(
        manifest,
        texts,
        holdback,
        StubDetector(),
        tmp_path,
        dry_run=True,
        run_at=datetime(2026, 12, 4, tzinfo=UTC),
    )
    assert earlier["previous_run_id"] is None
    assert earlier["is_baseline"]
    assert earlier["baseline_run_id"] == earlier["run_id"]
    assert load_run_history(tmp_path) == [future]


@pytest.mark.parametrize("identity_field", ["detector_version", "provider_version"])
def test_rollback_starts_a_baseline_for_the_new_measurement_epoch(
    tmp_path, primitives, identity_field
):
    corpus = _build_corpus()

    def measure(day, identity, *, scope="full", shift=0.0):
        detector = StubDetector(shift=shift)
        setattr(detector, identity_field, identity)
        return _run(
            *corpus,
            detector,
            tmp_path,
            scope=scope,
            primitives=primitives,
            run_at=datetime(2026, 12, day, tzinfo=UTC),
        )

    original = measure(1, "A", shift=-0.08)
    upgrade = measure(2, "B")
    partial = measure(3, "A", scope="monthly-attacked")
    assert original["is_baseline"] and upgrade["is_baseline"]
    assert not partial["is_baseline"] and partial["baseline_run_id"] is None
    assert partial["previous_run_id"] == upgrade["run_id"]
    shift = partial["metrics"]["overall"]["score_shift"]
    assert shift["status"] == "unavailable" and shift["n_paired"] is None
    assert not any(alert["rule"] == "drift_statistic" for alert in partial["alerts"])
    baseline = measure(4, "A")
    assert baseline["is_baseline"] and baseline["baseline_run_id"] == baseline["run_id"]
    assert baseline["rebaselined_from"] == upgrade["run_id"]
    assert baseline["previous_run_id"] == partial["run_id"]
    next_partial = measure(5, "A", scope="monthly-attacked")
    assert next_partial["baseline_run_id"] == baseline["run_id"]
    assert [run["run_id"] for run in load_run_history(tmp_path)] == [
        original["run_id"],
        upgrade["run_id"],
        partial["run_id"],
        baseline["run_id"],
        next_partial["run_id"],
    ]


def test_baseline_requires_an_observation_strictly_after_a_shared_identity_change(
    tmp_path, primitives
):
    corpus = _build_corpus()
    initial_time = datetime(2026, 12, 1, tzinfo=UTC)
    shared_time = initial_time + timedelta(days=1)
    detector = StubDetector()
    detector.detector_version = "A"
    _run(*corpus, detector, tmp_path, primitives=primitives, run_at=shared_time)
    upgrade = StubDetector()
    upgrade.detector_version = "B"
    boundary = _run(*corpus, upgrade, tmp_path, primitives=primitives, run_at=shared_time)
    later = _run(
        *corpus,
        detector,
        tmp_path,
        primitives=primitives,
        run_at=shared_time + timedelta(microseconds=1),
    )
    assert later["is_baseline"] and later["baseline_run_id"] == later["run_id"]
    assert later["rebaselined_from"] == boundary["run_id"]


class _RuntimeProviderDetector(StubDetector):
    def __init__(self, *versions, declared=None):
        super().__init__()
        self.versions = versions
        self.provider_version = declared

    def detect(self, text):
        prediction = super().detect(text)
        prediction.schema = "textforensics.detector-result/v2"
        prediction.runtime = {
            "mode": "local",
            "provider_version": self.versions[(self.calls - 1) % len(self.versions)],
        }
        return prediction


def test_probe_baseline_uses_the_provider_version_from_each_observation(tmp_path, primitives):
    corpus = _build_corpus()
    initial_time = datetime(2026, 12, 1, tzinfo=UTC)
    versions = ("observed-a", "observed-b")
    prior = None
    for day, version in enumerate(versions):
        current = _run(
            *corpus,
            _RuntimeProviderDetector(version, declared="configured"),
            tmp_path,
            primitives=primitives,
            run_at=initial_time + timedelta(days=day),
        )
        assert current["provider_metadata"] == {DETECTOR_ID: version}
        assert current["is_baseline"]
        if prior is not None:
            assert current["rebaselined_from"] == prior["run_id"]
        prior = current


@pytest.mark.parametrize("other_version", ["observed-b", None])
def test_probe_rejects_mixed_provider_observations_before_loading_labels(tmp_path, other_version):
    manifest, texts, labels = _build_corpus()
    opened = []

    def holdback():
        opened.append(True)
        return labels

    with pytest.raises(ProbeRunError, match="provider_version"):
        perform_probe_run(
            manifest=manifest,
            texts=texts,
            holdback_loader=holdback,
            detector=_RuntimeProviderDetector("observed-a", other_version),
            runs_dir=tmp_path,
            scope="full",
        )
    assert opened == []
    assert not list(tmp_path.iterdir())


def test_probe_history_does_not_compare_reused_ids_from_a_different_corpus(tmp_path):
    manifest, texts, holdback = _build_corpus()
    previous_manifest, previous_texts, previous_holdback = _build_corpus()
    item = previous_manifest["items"][0]
    sample_id = item["item_id"]
    previous_texts[sample_id] = previous_texts[sample_id].replace("HUMAN", "MACHINE")
    item["content_sha256"] = hashlib.sha256(previous_texts[sample_id].encode()).hexdigest()
    item["char_count"] = len(previous_texts[sample_id])
    previous_manifest["items_sha256"] = hashlib.sha256(
        json.dumps(previous_manifest["items"], sort_keys=True).encode()
    ).hexdigest()
    _run(
        previous_manifest,
        previous_texts,
        previous_holdback,
        StubDetector(),
        tmp_path,
        run_at=datetime(2026, 12, 3, tzinfo=UTC),
    )
    current = _run(
        manifest,
        texts,
        holdback,
        StubDetector(),
        tmp_path,
        run_at=datetime(2026, 12, 4, tzinfo=UTC),
    )
    assert current["previous_run_id"] is None
    assert current["is_baseline"]
    assert current["metrics"]["overall"]["flips"] is None
    assert len(load_run_history(tmp_path)) == 2


def test_two_clean_runs_give_two_consecutive_clean_full_runs(tmp_path, primitives):
    manifest, texts, holdback = _build_corpus()
    _run(manifest, texts, holdback, StubDetector(), tmp_path, primitives=primitives)
    second = _run(manifest, texts, holdback, StubDetector(), tmp_path, primitives=primitives)
    assert second["is_baseline"] is False
    assert second["alerts"] == []
    from textforensics.probe_runs import load_run_history

    history = load_run_history(tmp_path)
    summary = summarize_longitudinal(
        history,
        detector_id=DETECTOR_ID,
        detector_version=DETECTOR_VERSION,
        corpus_fingerprint=manifest["items_sha256"],
    )
    assert summary["consecutive_clean_full_runs"] == 2
    assert summary["temporal_support"] is True


def test_drift_tier3_then_tier2_on_consecutive_runs(tmp_path, primitives):
    manifest, texts, holdback = _build_corpus()
    _run(manifest, texts, holdback, StubDetector(), tmp_path, primitives=primitives)
    drifted = _run(
        manifest, texts, holdback, StubDetector(shift=0.25), tmp_path, primitives=primitives
    )
    tiers = {a["tier"] for a in drifted["alerts"]}
    assert tiers == {3}, drifted["alerts"]
    assert not any(a["tier"] == 1 for a in drifted["alerts"])
    assert drifted["breaches"], "drift run must record breaches for the next run"
    again = _run(
        manifest, texts, holdback, StubDetector(shift=0.25), tmp_path, primitives=primitives
    )
    tiers = {a["tier"] for a in again["alerts"]}
    assert 2 in tiers, again["alerts"]
    assert not any(a["tier"] == 1 for a in again["alerts"])
    assert any(a.get("consecutive_runs") == 2 for a in again["alerts"])


def test_tier1_fpr_demotes_and_clean_run_clears(tmp_path, primitives):
    manifest, texts, holdback = _build_corpus()
    registry_path = tmp_path / "registry.json"
    record = make_record_dict(detector_id=DETECTOR_ID, detector_version=DETECTOR_VERSION)
    registry_of(record).save(registry_path)
    _run(
        manifest,
        texts,
        holdback,
        StubDetector(),
        tmp_path,
        registry_path=registry_path,
        primitives=primitives,
    )
    bad = _run(
        manifest,
        texts,
        holdback,
        StubDetector(flip_human=True),
        tmp_path,
        registry_path=registry_path,
        primitives=primitives,
    )
    tier1 = [a for a in bad["alerts"] if a["tier"] == 1]
    assert tier1, bad["alerts"]
    assert any(a["tier"] == 1 for a in bad["alerts"])
    assert bad["demotions_applied"], "Tier 1 must write demotions"
    reloaded = ValidationRegistry.load(registry_path)
    demoted = [r for r in reloaded.records if r.limits.demoted_by]
    assert len(demoted) == 1
    assert demoted[0].limits.demoted_by.startswith("U3 probe run ")
    from textforensics.validation import effective_status

    assert (
        effective_status(demoted[0], detector_version=DETECTOR_VERSION, now=datetime.now(UTC))
        == "stale"
    )
    # A clean full run clears the U3 demotion.
    clean = _run(
        manifest,
        texts,
        holdback,
        StubDetector(),
        tmp_path,
        registry_path=registry_path,
        primitives=primitives,
    )
    assert not any(a["tier"] == 1 for a in clean["alerts"])
    assert clean["demotions_cleared"], "clean full run must clear U3 demotions"
    reloaded = ValidationRegistry.load(registry_path)
    assert all(r.limits.demoted_by is None for r in reloaded.records)


@pytest.mark.parametrize("day", [4, 5])
def test_older_or_simultaneous_clean_run_keeps_current_demotion(tmp_path, primitives, day):
    corpus = _build_corpus()
    registry_path = tmp_path / "registry.json"
    registry_of(make_record_dict(detector_id=DETECTOR_ID, detector_version=DETECTOR_VERSION)).save(
        registry_path
    )
    alerted = _run(
        *corpus,
        StubDetector(flip_human=True),
        tmp_path,
        registry_path=registry_path,
        run_at=datetime(2026, 12, 5, tzinfo=UTC),
        primitives=primitives,
    )
    marked_registry = registry_path.read_bytes()
    older = _run(
        *corpus,
        StubDetector(),
        tmp_path,
        registry_path=registry_path,
        run_at=datetime(2026, 12, day, tzinfo=UTC),
        primitives=primitives,
    )
    assert registry_path.read_bytes() == marked_registry
    assert older["demotions_cleared"]["cleared_record_ids"] == []
    assert alerted["run_id"] in older["demotions_cleared"]["gap"]
    assert load_run(tmp_path / f"run-{older['run_id']}.json") == older
    recovered = _run(
        *corpus,
        StubDetector(),
        tmp_path,
        registry_path=registry_path,
        run_at=datetime(2026, 12, 6, tzinfo=UTC),
        primitives=primitives,
    )
    assert recovered["demotions_cleared"]["cleared_record_ids"]


@pytest.mark.parametrize("later_scope", ["full", "event-driven"])
def test_older_alert_can_demote_until_a_newer_full_run_decides_it(
    tmp_path, primitives, later_scope
):
    corpus = _build_corpus()
    registry_path = tmp_path / "registry.json"
    registry_of(make_record_dict(detector_id=DETECTOR_ID, detector_version=DETECTOR_VERSION)).save(
        registry_path
    )
    later = _run(
        *corpus,
        StubDetector(),
        tmp_path,
        registry_path=registry_path,
        run_at=datetime(2026, 12, 5, tzinfo=UTC),
        primitives=primitives,
        scope=later_scope,
    )
    before = registry_path.read_bytes()
    older = _run(
        *corpus,
        StubDetector(flip_human=True),
        tmp_path,
        registry_path=registry_path,
        run_at=datetime(2026, 12, 4, tzinfo=UTC),
        primitives=primitives,
    )
    assert any(alert["tier"] == 1 for alert in older["alerts"])
    if later_scope == "full":
        assert registry_path.read_bytes() == before
        assert older["demotions_applied"]["demoted_record_ids"] == []
        assert later["run_id"] in older["demotions_applied"]["gap"]
        assert load_run(tmp_path / f"run-{older['run_id']}.json") == older
    else:
        assert older["demotions_applied"]["demoted_record_ids"]


def test_registry_update_rechecks_runs_published_during_scoring(tmp_path, primitives, monkeypatch):
    from contextlib import contextmanager

    from textforensics import probe_runs

    corpus = _build_corpus()
    registry_path = tmp_path / "registry.json"
    registry_of(make_record_dict(detector_id=DETECTOR_ID, detector_version=DETECTOR_VERSION)).save(
        registry_path
    )
    transaction = probe_runs._registry_transaction
    publication = []

    @contextmanager
    def publish_then_lock(path):
        monkeypatch.setattr(probe_runs, "_registry_transaction", transaction)
        publication.append(
            _run(
                *corpus,
                StubDetector(flip_human=True),
                tmp_path,
                registry_path=registry_path,
                run_at=datetime(2026, 12, 5, tzinfo=UTC),
                primitives=primitives,
            )
        )
        with transaction(path):
            yield

    monkeypatch.setattr(probe_runs, "_registry_transaction", publish_then_lock)
    clean = _run(
        *corpus,
        StubDetector(),
        tmp_path,
        registry_path=registry_path,
        run_at=datetime(2026, 12, 4, tzinfo=UTC),
        primitives=primitives,
    )
    [alerted] = publication
    demotion = ValidationRegistry.load(registry_path).records[0].limits.demoted_by
    assert alerted["run_id"] in demotion
    assert alerted["run_id"] in clean["demotions_cleared"]["gap"]


def test_same_instant_alert_can_demote_after_a_clean_run(tmp_path, primitives):
    corpus = _build_corpus()
    registry_path = tmp_path / "registry.json"
    registry_of(make_record_dict(detector_id=DETECTOR_ID, detector_version=DETECTOR_VERSION)).save(
        registry_path
    )
    instant = datetime(2026, 12, 5, tzinfo=UTC)
    for flip in (False, True):
        run = _run(
            *corpus,
            StubDetector(flip_human=flip),
            tmp_path,
            registry_path=registry_path,
            run_at=instant,
            primitives=primitives,
        )
    assert run["demotions_applied"]["demoted_record_ids"]


def test_holdback_loader_runs_only_after_scoring(tmp_path, primitives):
    manifest, texts, holdback = _build_corpus()
    detector = StubDetector()
    calls_at_load: list[int] = []

    def loader():
        calls_at_load.append(detector.calls)
        return holdback

    run = perform_probe_run(
        manifest=manifest,
        texts=texts,
        holdback_loader=loader,
        detector=detector,
        runs_dir=tmp_path,
        primitives=primitives,
    )
    assert run["is_baseline"] is True
    assert calls_at_load == [470], "labels must load only after all 470 items are scored"
    assert detector.calls == 470


@pytest.mark.parametrize("dry_run", [True, False])
def test_invalid_history_path_stops_before_scoring(tmp_path, dry_run):
    manifest, texts, _ = _build_corpus()
    runs_dir = tmp_path / "manifest.json"
    original = b"{}\n"
    runs_dir.write_bytes(original)
    detector = StubDetector()

    def load_holdback():
        pytest.fail("invalid history path should stop before holdback access")

    with pytest.raises(NotADirectoryError):
        perform_probe_run(
            manifest=manifest,
            texts=texts,
            holdback_loader=load_holdback,
            detector=detector,
            runs_dir=runs_dir,
            dry_run=dry_run,
        )

    assert detector.calls == 0
    assert runs_dir.read_bytes() == original
    assert list(tmp_path.iterdir()) == [runs_dir]


def test_history_published_while_scoring_can_supply_baseline(tmp_path, monkeypatch, primitives):
    manifest, texts, holdback = _build_corpus()
    early_time = datetime(2026, 11, 7, tzinfo=UTC)
    archived = tmp_path / "archived"
    baseline = _run(
        manifest,
        texts,
        holdback,
        StubDetector(),
        archived,
        run_at=early_time,
        primitives=primitives,
    )
    filename = f"run-{baseline['run_id']}.json"
    payload = (archived / filename).read_bytes()
    runs_dir = tmp_path / "history"
    runs_dir.mkdir()
    detector = StubDetector()
    detect = detector.detect

    def publish_during_scoring(text):
        if detector.calls == 0:
            (runs_dir / filename).write_bytes(payload)
        return detect(text)

    monkeypatch.setattr(detector, "detect", publish_during_scoring)
    preview = _run(
        manifest,
        texts,
        holdback,
        detector,
        runs_dir,
        dry_run=True,
        run_at=early_time + timedelta(days=1),
        primitives=primitives,
    )

    assert preview["baseline_run_id"] == baseline["run_id"]
    assert not preview["is_baseline"]
    assert list(runs_dir.iterdir()) == [runs_dir / filename]


def test_dry_run_writes_nothing(tmp_path, primitives):
    manifest, texts, holdback = _build_corpus()
    registry_path = tmp_path / "registry.json"
    record = make_record_dict(detector_id=DETECTOR_ID, detector_version=DETECTOR_VERSION)
    registry_of(record).save(registry_path)
    before = registry_path.read_bytes()
    run = _run(
        manifest,
        texts,
        holdback,
        StubDetector(flip_human=True),
        tmp_path,
        registry_path=registry_path,
        dry_run=True,
        primitives=primitives,
    )
    assert any(a["tier"] == 1 for a in run["alerts"])  # computed, not applied
    assert list(tmp_path.glob("run-*.json")) == []
    assert registry_path.read_bytes() == before


def test_monthly_scope_scores_only_attacked_slices_and_is_not_a_baseline(tmp_path, primitives):
    manifest, texts, holdback = _build_corpus()
    run = _run(
        manifest,
        texts,
        holdback,
        StubDetector(),
        tmp_path,
        scope="monthly-attacked",
        primitives=primitives,
    )
    assert run["is_baseline"] is False
    assert run["baseline_run_id"] is None
    assert set(run["metrics"]["slices"]) == {"ai-paraphrased", "ai-humanized"}
    assert run["metrics"]["overall"]["n"] == 100
    # A later full run still becomes the baseline.
    full = _run(manifest, texts, holdback, StubDetector(), tmp_path, primitives=primitives)
    assert full["is_baseline"] is True


def test_perform_probe_run_rejects_bad_scope(tmp_path, primitives):
    manifest, texts, holdback = _build_corpus()
    with pytest.raises(ValueError, match="scope must be one of"):
        _run(
            manifest,
            texts,
            holdback,
            StubDetector(),
            tmp_path,
            scope="weekly",
            primitives=primitives,
        )


@pytest.mark.parametrize("label", [True, False, 0.0, 1.0, "0", 2])
def test_probe_runner_rejects_invalid_holdback_labels_without_publishing(tmp_path, label):
    manifest, texts, holdback = _build_corpus()
    item_id = manifest["items"][0]["item_id"]
    holdback[item_id]["label"] = label
    detector = StubDetector()
    with pytest.raises(ProbeRunError, match=f"holdback label for {item_id!r} must be"):
        _run(manifest, texts, holdback, detector, tmp_path)
    assert detector.calls == len(texts)
    assert list(tmp_path.iterdir()) == []


@pytest.mark.parametrize(
    ("case", "message"),
    [
        ("nonobject", "manifest items must be objects"),
        ("duplicate", "duplicate item_id"),
        ("absent-text", "has no text for item"),
        ("empty", "selects no corpus items"),
        ("bad-loader", "holdback_loader must be a callable"),
    ],
)
def test_probe_runner_checks_selection_before_scoring(tmp_path, case, message):
    manifest, texts, holdback = _build_corpus()
    detector = StubDetector()

    def loader():
        return holdback

    scope = "full"
    if case == "nonobject":
        manifest["items"] = [42]
    elif case == "duplicate":
        manifest["items"].append(manifest["items"][0])
    elif case == "absent-text":
        del texts[manifest["items"][0]["item_id"]]
    elif case == "empty":
        scope = "monthly-current-generator"
        manifest["items"] = [
            item for item in manifest["items"] if item["slice"] != "ai-current-generator"
        ]
    else:
        loader = holdback

    with pytest.raises(ProbeRunError, match=message):
        perform_probe_run(
            manifest=manifest,
            texts=texts,
            holdback_loader=loader,
            detector=detector,
            runs_dir=tmp_path,
            scope=scope,
        )
    assert detector.calls == 0
    assert list(tmp_path.iterdir()) == []


@pytest.mark.parametrize(
    ("case", "message"),
    [
        ("nonmapping", "holdback_loader must return a mapping"),
        ("missing", "holdback has no entry"),
        ("without-label", "has no label"),
    ],
)
def test_probe_runner_rejects_incomplete_holdback_after_scoring(tmp_path, case, message):
    manifest, texts, holdback = _build_corpus()
    detector = StubDetector()
    item_id = manifest["items"][0]["item_id"]
    if case == "nonmapping":
        holdback = []
    elif case == "missing":
        del holdback[item_id]
    else:
        holdback[item_id] = {"regime": "raw"}
    with pytest.raises(ProbeRunError, match=message):
        _run(manifest, texts, holdback, detector, tmp_path)
    assert detector.calls == len(texts)
    assert list(tmp_path.iterdir()) == []
