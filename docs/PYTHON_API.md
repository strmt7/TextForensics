# Python API guide

A forensic report contains detector observations, evidence coverage, and
provenance for the analyzed input. A case file records the report for later
verification. A plain bundle packages one file or a directory and pairs the
archive with a companion digest manifest.

## Build a report and package a case

```python
from pathlib import Path

from textforensics import (
    build_forensic_bundle,
    replay_case_file_path,
    verify_case_file_path,
    write_case_file,
)
from textforensics.bundle import pack_bundle, read_bundle, verify_bundle

work = Path("artifacts")
case_path = work / "review.json"
archive_path = work / "review.tar.gz"

text = "The committee reviewed the updated maintenance schedule and recorded its decision."
report = build_forensic_bundle(text, deterministic=True)
write_case_file(case_path, report.to_dict(), deterministic=True)
assert verify_case_file_path(case_path)["valid"]
replay = replay_case_file_path(case_path, text=text, replay_local=True)
assert replay["scope"]["input_hash"] == "matched"
assert replay["scope"]["compared_observations"] == 1
assert replay["replay_outcome"] == "reproduced"

manifest = pack_bundle(case_path, archive_path)
result = verify_bundle(archive_path, expected_digest=manifest.bundle_digest)
assert result.valid, result.errors
assert read_bundle(archive_path) == read_bundle(case_path)
```

`report.to_dict()` returns an independent snapshot. You can edit its
nested fields without changing the report or another export.
`write_case_file` creates the case and any missing parent directories.
`pack_bundle` writes the archive, its `.manifest.json` companion, and a
writer lock. Use a separate output location when packaging a directory.
Keep the archive and companion together when moving or verifying it.
[Saving cases and archives](OPERATIONS.md#saving-cases-and-archives)

## Choose a verification entry point

| Operation | Input | Result |
| --- | --- | --- |
| `verify_case_file_path` | Path to a case JSON file | Case validity and diagnostics |
| `replay_case_file_path` | Path to a case and the inputs required by its recorded analysis | Comparison of recorded and replayed evidence |
| `verify_bundle` | Plain ZIP or tar.gz archive and its adjacent manifest | Archive digest comparison, per-file statuses, and errors |
| `list_bundle` | Plain ZIP or tar.gz archive | Member names and sizes in archive order |
| `read_bundle` | Report JSON, case JSON, or an archive containing one | The report mapping used by the consistency checker |

When a directory archive contains multiple JSON members, `read_bundle`
walks the archive in order and selects the first report or case. It
skips auxiliary metadata such as dataset fingerprints.

Archive verification and case verification answer different questions.
Use case verification to check the case itself. Use archive verification
to check the package against the companion manifest or a separately
supplied digest. Use replay to compare an earlier analysis with a new run
under the recorded conditions.
[Current CPU verification](CPU_RELEASE_HANDOFF.md#current-cpu-result-and-next-implementation-steps) · [Historical verification records](VERIFICATION.md) · [Replay with evidence](OPERATIONS.md#replay-with-a-local-evidence-registry)

## Seal and verify a case in Python

`seal_case_file(bundle, deterministic=True)` returns a new versioned
case dictionary. The default v4 format records per-detector determinism.
A fixed timestamp can be supplied for deterministic generation.
`write_case_file(path, bundle, deterministic=True)` writes the case to
a local JSON file.

`verify_case_file(case)` checks a decoded case and returns a dictionary
with `valid`, `errors`, `warnings` and the case digest metadata.
`verify_case_file_path(path)` loads the same format from disk. Incorrect
schema identifiers and malformed tool metadata appear in the errors.
For replay with the input text and its evidence, use
`replay_case_file` with the original conditions and registry.
[Case commands and replay](OPERATIONS.md#saving-cases-and-archives)

## Record and reload detector decisions

Create `DecisionLedger(path)` to load a local decision JSONL file and
append subsequent observations. Call `ledger.record(text, prediction)`
with a detector prediction. The returned record includes the detector
identity, score, verdict, and digest of the normalized input text. The
file stores one decision per line with UTF-8 encoding and LF line endings
for new records. A successful write adds the decision to the ledger
instance. A failed append leaves that instance's previous records intact.

`load_ledger(path)` reads decisions in file order. It returns an empty list
for an absent file and reports invalid rows by line number. Use
`save_ledger(records, path)` for a complete export. Ledger writers
coordinate on a persistent `.lock` file beside the decision data.
[Case replay](OPERATIONS.md#case-replay) · [Decision records](../src/textforensics/ledger.py)

## Read local Git file history

`textforensics.git_history.read_git_file_history` reads committed changes
at one path from a local Git checkout. Supply the repository directory,
file path, and optional revision and entry limit. The result records the
resolved commit, its first-parent file history, and whether the
repository is shallow or the entry limit truncated the result.
`history.to_dict()` gives the portable `git-file-history/v1` object.

Each regular file entry records its Git blob ID, byte count and SHA-256
content digest. The history also reports when the path is absent or
holds a different Git entry type. The history follows the selected path
across commits, so a rename can appear as an absence at the old path
and a new entry at the new path. Git supplies the declared dates.
[Git history traversal](https://git-scm.com/docs/git-log) · [Git tree entries](https://git-scm.com/docs/git-ls-tree)

## Read retained DOCX revisions

Pass a local file path to
`textforensics.docx_history.read_docx_revisions(path)`. It returns an
immutable `DocxRevisionReport` with the package digest, the physical main
part name, the SHA-256 digest of that part's raw bytes, and a tuple of
revision metadata in XML order. Call `to_dict()` for the
`textforensics.docx-revisions/v1` document.

A DOCX without retained main-part revisions gives an empty tuple. An
unreadable package or invalid main part raises `DocxRevisionError`.
Revision dates and IDs come from attributes in the saved file. The
author flag only records whether the attribute has a value.
[DOCX command and scope](OPERATIONS.md#collecting-retained-docx-revisions) · [WordprocessingML structure](https://learn.microsoft.com/en-us/office/open-xml/general/structure-of-a-wordprocessingml-document)

## Assemble a portable process provenance report

`textforensics.process_provenance.build_process_provenance(paths)` reads
one or more saved importer exports and returns a plain dictionary.
Each row contains a validated source object and its deterministic JSON
digest. Rows are ordered by digest, with duplicate source values included
once. The function uses the optional `jsonschema` validator.

To validate a stored portable report, pass its decoded dictionary to
`textforensics.schema.validate(report, "process-provenance")`. Validation
checks the embedded export schemas, digest order and values. The return
value is a list of validation errors. The portable report can be read
with only its JSON file. Repeating the original import uses the original
Git objects or saved DOCX package.
[Process evidence commands](OPERATIONS.md#assembling-a-portable-process-provenance-report)

## Check a dataset before measuring an operating point

Call `prove_disjointness` with the paths to the fit and evaluation JSONL
files. A verified proof records sample separation and related-source
separation. Use the corpus's source identifiers to keep excerpts and
revisions in one split. Store each manifest using `save_fingerprint` and
the `DatasetFingerprint` returned by `fingerprint_dataset`.
Record selection criteria as a JSON-compatible `filters` mapping with
finite numeric values. The fingerprint owns a copy of that mapping, and
`to_dict()` returns independent filter metadata. These filters describe
selection already applied to the dataset; fingerprinting does not select rows.
The CLI and MCP use the same Python function for source-group checks.
[Grouped split commands](OPERATIONS.md#verify-a-dataset-split)

Select a threshold on the fit split and pass its recorded fingerprint
and the split proof to the evaluation.

```python
from pathlib import Path

from textforensics import evaluate_threshold, prove_disjointness, select_threshold, verify_all

fit_path = Path("data/fit.jsonl")
evaluation_path = Path("data/evaluation.jsonl")

proof = prove_disjointness(fit_path, evaluation_path)
if proof.status != "verified":
    raise ValueError(f"Dataset separation is {proof.status}")

selection = select_threshold(fit_path, target_fpr=0.01)
evaluation = evaluate_threshold(
    evaluation_path,
    selection.threshold,
    calibration_dataset_hash=selection.calibration_dataset_hash,
    disjointness_proof=proof,
)
assert evaluation.evaluation_mode == "held_out"
verification = verify_all(
    calibration_artifact=selection.to_dict(result_version=2),
    benchmark_result=evaluation.to_dict(result_version=2),
    threshold_fit=fit_path,
    threshold_split=(fit_path, evaluation_path),
)
assert verification.overall_valid, verification.to_dict()
assert verification.calibration["fit_observations"] == "reproduced"
assert verification.benchmark["threshold_selection"] == "matched"
assert verification.benchmark["threshold_observations"] == "reproduced"
```

Preserve the exact inputs and proof with the v2 selection and evaluation
records. To replay just the threshold search, call `verify_calibration`
with `threshold_fit`. To replay just the held-out measurements, call
`verify_benchmark` with `threshold_split`. Performance claims also need
sufficient observations for the cases and regimes being reported.
[CLI threshold evaluation and replay](OPERATIONS.md#32-calibration-replay) · [Threshold artifact schemas](CALIBRATION.md#44-schema-catalog) · [Dataset fingerprints](BENCHMARKING.md#dataset-fingerprints)

## Measure a fixed score threshold

Use `benchmark_jsonl()` to measure a score cutoff on labeled text.
Score cutoffs are finite numbers, not Booleans or numeric strings.
The legacy fit API requires a finite target FPR between zero and one.
Invalid decision inputs fail before the dataset is read or scored.
`benchmark_result_v2()` adds explicit denominators so downstream code
can distinguish measured zero from an undefined rate. This diagnostic
example runs the local built-in heuristic on two synthetic rows.

```python
import json
from pathlib import Path

from textforensics.benchmark import benchmark_jsonl, benchmark_result_v2

rows = [
    {"label": "human", "text": "I took notes during the meeting on Tuesday."},
    {"label": "ai", "text": "This example illustrates a general evaluation procedure."},
]
path = Path("threshold-example.jsonl")
path.write_text("".join(json.dumps(row) + "\n" for row in rows), encoding="utf-8")
result = benchmark_result_v2(benchmark_jsonl(path, threshold=2.0))
assert result["evaluated"] == 2
assert result["false_positive_rate"] == 0.0
assert result["fp"] == 0
assert result["denominators"]["human"] == 1
assert result["denominators"]["predicted_ai"] == 0
assert result["precision"] is None
```

Use the paired operating-point workflow below when you need saved native
verdicts, a separate development file, and replayable acceptance criteria.
[Threshold fit and evaluation formats](CALIBRATION.md#43-artifact-loading-and-validation)

## Replay a paired operating-point assessment

For a fixed native decision rule, prepare the paired study plan before
measuring the detector. This synthetic example exercises the CPU path
with two source pairs. The sample is deliberately too small to qualify.

```python
import json
from pathlib import Path
from tempfile import TemporaryDirectory

from textforensics.benchmark import benchmark_native_jsonl
from textforensics.native_assessment import (
    assess_native_operating_point_from_plan,
    verify_native_operating_point,
)
from textforensics.native_study import (
    check_native_study_feasibility,
    prepare_native_study_plan,
)

with TemporaryDirectory() as work:
    development = Path(work) / "development.jsonl"
    evaluation = Path(work) / "evaluation.jsonl"
    development.write_text(
        '{"text":"The reserve team catalogued the old maps."}\n', encoding="utf-8"
    )
    pairs = [
        ("river", "We measured the river every morning.", "The river level was monitored daily."),
        (
            "bells",
            "I heard two bells from the workshop.",
            "The workshop's two bells could be heard.",
        ),
    ]
    with evaluation.open("w", encoding="utf-8") as handle:
        for source, human, edited in pairs:
            for label, text in (("human", human), ("ai", edited)):
                row = {"source_document_id": source, "label": label, "text": text}
                handle.write(json.dumps(row) + "\n")

    plan = prepare_native_study_plan(
        evaluation,
        development_path=development,
        pair_by="source_document_id",
        human_fpr_ceiling=0.01,
        minimum_ai_recall=0.5,
        minimum_decision_coverage=0.5,
        family_slices=4,
        native_observations="reproduced",
    )
    plan_path = Path(work) / "study-plan.json"
    plan_path.write_text(json.dumps(plan) + "\n", encoding="utf-8")
    split = (development, evaluation)
    feasibility = check_native_study_feasibility(plan_path, split)
    assert feasibility["pair_count"] == 2
    assert feasibility["feasible"] is False

    measured = benchmark_native_jsonl(evaluation, development_path=development, study_plan=plan)
    assessment = assess_native_operating_point_from_plan(measured, split, plan)
    assert assessment["native_observations"] == "reproduced"
    assert assessment["checks"]["human_false_positive_rate"]["denominator"] == 2
    assert assessment["outcome"] == "criteria_not_met"
    assert verify_native_operating_point(assessment, measured, split, study_plan=plan) == []
```

Choose the family size and decision requirements before reviewing the
held-out outcomes. Build the v1 plan with `prepare_native_study_plan` from
`textforensics.native_study`. Supply the evaluation path, development
path, pair field, and operating-point settings. The function checks the
split and pair layout and reads detector metadata without scoring text.
Use `check_native_study_feasibility(plan_path, (development, evaluation))`
to check the sample against the planned targets before measurement.
The result gives a best-case p-value for each criterion.
Use `benchmark_native_jsonl(evaluation, development_path=development, study_plan=plan)`
to apply the decoded plan before measurement. Supply `detector` for a
local adapter other than the built-in adapter. The supplied adapter and
verified split must match the plan. The pair layout checks known source
links within that split before scoring. Then pass the same decoded plan to
`assess_native_operating_point_from_plan(measured, (development, evaluation), plan)`
from `textforensics.native_assessment` to apply the assessment settings. The function checks the
plan's identities against the benchmark before reading either split file.
Keep the plan, assessment, referenced benchmark, and original split files
for each prespecified slice. With `jsonschema` installed,
`textforensics.schema.validate(assessment, "native-operating-point-assessment")`
checks internal consistency from the assessment alone. The verification
function also uses the original benchmark and split files, and returns a
sorted list of differing fields. Pass `study_plan=plan` to compare detector
and split identities and predeclared settings before replay. Differences
against the plan use `study_plan.*` field paths. An empty list means the
assessment reproduced and matched any supplied plan.
[Operating-point guide](CALIBRATION.md#checking-a-predeclared-operating-point)

To compare a draft v2 record with those measurements, use
`verify_native_evidence_record(record, assessment, measured, split, slice_id="articles", study_plan=plan)`
from `textforensics.native_assessment`. It replays the assessment and
returns a list of differences in the detector, holdout digest, counts,
or native rates. Review the record's declared scope and confidence
intervals with the comparison.
[Draft record comparison](CALIBRATION.md#recording-native-verdict-evidence)

Use `prepare_native_study_family` from `textforensics.native_study` with
an iterable of `(slice_id, plan_path)` pairs to build a registration.
Save the returned object as JSON alongside the exact plans and the dated
study record. Call `load_registered_native_study_plan(registration, slice_id, plan_path)`
from the same module to check the plan file against that registration
before measurement or assessment. Pass the decoded result to
`benchmark_native_jsonl` or `assess_native_operating_point_from_plan`.
Use `check_native_study_family_plans(registration, study_plans)` to check
the whole family at once. It accepts the same `(slice_id, plan_path)` pairs
as preparation and reports each registered slice's status.
For replay, create a `NativeStudySliceInputs` from the same
module with `slice_id`, `study_plan`, `assessment`, `benchmark`, and the
original `(development, evaluation)` paths as `native_split`. Pass the
registration file and an iterable of these inputs to
`verify_native_study_family(registration, inputs)`. The report retains
each registered slice and its replay status. Use `verified` to inspect
reproduction and `outcome` for the recorded study result.
[Family registration and replay](CALIBRATION.md#verifying-a-registered-study-family)

## Compare two drift snapshots

The observatory compares repeated measurements on the same probe corpus.
The snapshot records use probe identifiers and text digests so an exported
snapshot can be linked back to a corpus held separately.

```python
from pathlib import Path

from textforensics import BuiltinHeuristicDetector, DriftObservatory

corpus = [
    {"id": "meeting", "text": "The committee reviewed the updated maintenance schedule."},
    {"id": "delivery", "text": "The delivery team confirmed the new loading instructions."},
]
observatory = DriftObservatory(corpus=corpus)
detectors = [BuiltinHeuristicDetector()]
baseline = observatory.take_snapshot(detectors=detectors, snapshot_id="baseline")
current = observatory.take_snapshot(detectors=detectors, snapshot_id="current")

report = observatory.compare_snapshots(baseline, current)
comparison = report["detectors"][0]
coverage = comparison["probe_coverage"]
assert comparison["comparable_samples"] == len(corpus)
assert coverage["unobserved_samples"] == 0
assert report["human_reference"]["status"] == "matched"
observatory.save_snapshots(Path("artifacts") / "drift-snapshots.json")
```

Each call to `take_snapshot` records its result in memory. Use
`save_snapshots` to persist the store and `load_snapshots` to import it
against the original corpus. Compare snapshots from the same probe set and
inspect the report's coverage and claim eligibility before interpreting a
change as drift. The coverage counts identify observations present on
only one side and samples absent from both snapshots.
Check the human reference status when interpreting false-positive rates.

The observatory accepts positive integer sample floors and finite,
nonnegative cutoffs. The native score cutoff uses the detector's score
units. A zero cutoff still requires an observed change. Each drift report
records the applied cutoffs in `settings` at their original precision.
If a paired native score change exceeds the float range,
`score_distribution.status` is `unrepresentable_score_change`. The
comparison retains the paired count and both score summaries. Paired
change statistics are `None`, and independent metrics can still show drift.
`standardized_mean_difference` divides the paired mean change by the
pooled spread, even when `stdev` rounds to zero for display. A pair of constant distributions has
no standardized comparison.
[Drift observatory](OBSERVATORY.md)

## Prepare a dataset row for a local benchmark

Dataset adapters normalize upstream rows, preserve source identifiers,
and retain mixed-origin metadata when a binary label is unavailable.
Convert known human and AI examples with `to_benchmark_row` before
writing labeled benchmark JSONL. The local cache keeps the normalized
observations and a companion manifest.

```python
from pathlib import Path

from textforensics import get_spec, map_row
from textforensics.datasets import read_sample_cache, write_sample_cache

spec = get_spec("raid")
# A synthetic example of the upstream row shape.
raw = {
    "id": "example-human-01",
    "generation": "The committee reviewed the updated maintenance schedule.",
    "model": "human",
}
rows = map_row(spec.key, raw, config="raid", split="train")
cache = Path("artifacts") / "sample-cache"
write_sample_cache(spec, "raid", "train", rows, cache_dir=cache)
normalized = read_sample_cache(spec, "raid", "train", cache_dir=cache)
benchmark_row = normalized[0].to_benchmark_row()
assert benchmark_row["label"] == "human"
assert benchmark_row["source_id"] == "example-human-01"
```

Record the source dataset licence and revision when building a real
benchmark. Keep shared source identifiers when splitting samples for fit
and final evaluation.
[Benchmark datasets and split discipline](BENCHMARKING.md)

## Sample a local DetectRL-X file

Use `sample_detectrl_x_rows()` when you already have a local JSON array
and selected positions within its train and test splits. The function
streams through the whole file and returns both samples and the observed
split counts. To use the pinned DetectRL-X release, call
`verify_detectrl_x_file()` on the downloaded file before sampling it.

```python
import json
from pathlib import Path

from textforensics.datasets import sample_detectrl_x_rows

example = Path("example-split-rows.json")
rows = [
    {"split": "train", "text": "Training row one."},
    {"split": "test", "text": "Test row one."},
    {"split": "train", "text": "Training row two."},
]
example.write_text(json.dumps(rows), encoding="utf-8")
train, test, counts = sample_detectrl_x_rows(example, [1], [0])
assert counts == {"train": 2, "test": 1, "total": 3}
assert train == [(2, rows[2])]
assert test == [(1, rows[1])]
```

The requested offsets are relative to each split. The returned indexes
are positions in the entire file. The sampler rejects an incomplete
sample and the observed counts are available for comparison with the
dataset plan.

## Read built-in analysis diagnostics

The built-in engine measures text-pattern features and reports its
native score, verdict, and diagnostic reliability. The engineering
analysis dictionary exposes `diagnostic_reliability` alongside the
legacy `confidence` field. Both contain the same uncalibrated value.
For validation coverage and provenance, use the forensic bundle.

```python
from textforensics import analyze_text, compare_texts
from textforensics.features import text_counts

before = "The crew inspected the bridge. Work resumed Friday."
after = "The crew inspected the bridge. Repair work resumed Friday."
result = analyze_text(before).to_dict()
assert result["word_count"] == text_counts(before)["word_count"]
assert result["diagnostic_reliability"] == result["confidence"]

change = compare_texts(before, after)
assert change.score_delta == round(change.after_score - change.before_score, 4)
```

The comparison uses case-sensitive word tokens. Replacing a token can
count once towards additions and once towards removals. A skipped
robustness check uses the engine's stability default. Use the default
`analyze_text` options when you need measured formatting stability.
[Current evidence and interpretation](TRUST_MODEL.md)

## Export a heuristic humanization report

The text-diagnostics library reports heuristic findings and pattern
coverage. Its report confidence is null. Unsupported inputs or incomplete
pattern coverage produce an unknown risk assessment. Use the exported
mapping when adding reviewer metadata to a saved report.

```python
from textforensics.adversarial import AdversarialDetector

report = AdversarialDetector().analyze(
    "The group agreed to circulate the minutes on Friday.",
    metadata={"review": {"notes": []}},
)
exported = report.to_dict()
exported["metadata"]["review"]["notes"].append("Reviewed example")
assert report.metadata["review"]["notes"] == []
assert exported["confidence"] is None
```

The export contains independent nested detector output and report
metadata. Editing the exported values leaves the analysis report intact.

## Run one local detector

Use the execution helper when you need one adapter observation. It
returns the validated prediction or the recorded failure. The built-in
adapter uses a native heuristic score and supplies its score direction
and range with the observation.

```python
from textforensics import BuiltinHeuristicDetector, execute_detector

prediction, failure = execute_detector(
    BuiltinHeuristicDetector(),
    "The committee reviewed the updated maintenance schedule and recorded its decision.",
)
if failure is not None:
    raise RuntimeError(failure.message)
assert prediction is not None

observation = prediction.to_dict()
print(observation["detector_id"], observation["verdict"], observation["native_score_direction"])
```

Use `build_forensic_bundle` when you also need the applicable validation
evidence, Trust Map, and report provenance.
[Adapter result metadata](PROVIDERS.md#adapter-result-metadata)

## Inspect a local Ollama inventory

With `textforensics[ollama]` installed and an Ollama service available,
use `OllamaClient` as an async context manager. `list_models()` returns
installed models in the order reported by the service. It caches the
inventory for five minutes, including an empty result. Pass
`force_refresh=True` to check immediately. A successful model pull or
deletion invalidates the inventory for the next lookup.

`pull_model(name)` is an async iterator over progress objects. Close the
iterator if you stop reading before completion. Pass `stream=False` to
receive a single final response. `delete_model(name)` returns `True`
after the service accepts the deletion, including an empty success
response.

Generation and embedding requests serialize copies of their mutable
options and inputs. A generation request's explicit temperature takes
precedence in its outgoing options.
[Ollama list models](https://docs.ollama.com/api/tags) · [Ollama pull](https://docs.ollama.com/api/pull) · [Ollama delete](https://docs.ollama.com/api/delete)

## Cache local detector observations

Cache entries use the input text, detector ID, and exact version as their
key. The cache copies results on write and read. Set the current detector
version or configuration before reuse when an integration tracks either
one separately from the cache key.

```python
import asyncio

from textforensics.detection_cache import CacheEntryStatus, create_detection_cache


async def cache_example():
    cache = create_detection_cache(ttl_seconds=60)
    key = ("Example input", "example/local-review", "1")
    assert await cache.put(*key, {"score": 0.4})
    value, status = cache.get(*key)
    assert value == {"score": 0.4}
    assert status is CacheEntryStatus.FRESH

    cache.set_model_version("example/local-review", "2")
    assert cache.get_entry_status(*key) is CacheEntryStatus.INVALIDATED
    assert cache.get(*key) == (None, CacheEntryStatus.INVALIDATED)


asyncio.run(cache_example())
```

`get_entry_status()` checks version, configuration, and expiry without
changing the counters. `get()` also applies an optional custom invalidator
and updates hit or miss statistics.

## Review a detector explanation

Use `CounterfactualExplainer` with the exact detector scorer and version you
want to inspect. Each successful perturbation records how the score changed
when one segment was removed. Use `completeness` to check how many selected
perturbations scored, abstained, or failed. The deltas describe detector
sensitivity on this input. They do not establish authorship or carry
sentence-level probabilities.

This offline example uses a word-count scorer to illustrate the output
shape and a round trip without source sentences.

```python
from pathlib import Path
from tempfile import TemporaryDirectory

from textforensics import (
    CounterfactualExplainer,
    load_explanation_report,
    save_explanation_report,
)


def demo_score(value: str) -> float:
    return float(len(value.split()))


explainer = CounterfactualExplainer(
    demo_score,
    detector_id="documentation-demo",
    detector_version="1",
    merge_short_segments=False,
)
report = explainer.explain("The crew measured the river. Wait. They wrote the result.")
assert report.n_scored == report.n_segments == 3

with TemporaryDirectory() as work:
    path = str(Path(work) / "explanation.json")
    save_explanation_report(report, path)
    reopened = load_explanation_report(path).to_dict()
    assert reopened == report.to_dict()
    assert all("segment_text" not in item for item in reopened["segment_attribution"])
```

`save_explanation_report` uses UTF-8 JSON and the platform's line
endings. For a regular file, it stages the full report in the destination
directory before replacing the previous file. The directory must allow
staging and replacement. Existing access bits are preserved and symlinks
to regular files are followed. On POSIX, new regular files have
owner-only access, and readers with the earlier file open can finish
reading it after replacement. Streams receive direct writes.

`load_explanation_report` expects a JSON object. If a segment or
ranked attribution array has the wrong shape, the `ValueError` names
the field and, for an invalid entry, its zero-based index. Older reports
may omit attribution arrays or completeness accounting.

The `analyze_semantic_consistency` API inspects variation in English text.
Review its findings alongside `support_status`, `checks_failed`, and
`limitations`. It returns unknown risk when the input has fewer than three
segments, the language is unsupported, or a check fails. Its aggregate
score, when available, expresses heuristic consistency.
The segment target remains a positive integer when constructing or
reconfiguring a checker. Text and any declared language must be strings
(the language can also be omitted), and optional metadata has string
keys. Nested caller metadata and exported report findings are copied
independently, so modifying an exported dictionary does not change the
recorded assessment.

The current aggregate averages five clamped terms derived from segment
standard deviations: type-token ratio (scale 0.05), entropy (0.3),
hapax ratio (0.05, counted twice), and word count (10). Each term is
`clamp(1 - stdev / scale, 0, 1)`. This documents existing heuristic
behavior, not a calibrated probability or a proposed change in weights.

## Inspect and validate installed artifact schemas

`textforensics.schema` exposes the same installed catalog as
`textforensics schema list`. Pass a catalog name such as `trust-map` to
`load_schema`. Pass the artifact's full `schema` string as `version`
when you need to check support for a particular version. Each catalog
entry uses one packaged definition for its supported versions. An
unknown name or an unsupported requested version raises `ValueError`.
Copy the returned dictionary before editing it because the loader
caches the document. These operations work in a core install.

```python
from copy import deepcopy

from textforensics.schema import list_schemas, load_schema, supported_versions

name = "trust-map"
version = "textforensics.trust-map/v3"
assert name in list_schemas()
assert version in supported_versions(name)
local_schema = deepcopy(load_schema(name, version=version))
assert local_schema["properties"]["schema"] == load_schema(name)["properties"]["schema"]
```

Install the optional `jsonschema` dependency to check serialized
artifacts with `validate`. It returns an empty list on success or a
list of error messages with field paths where available. Unknown
catalog names raise `ValueError`. An unavailable validator raises
`RuntimeError` with installation guidance.

```python
from textforensics import build_forensic_bundle
from textforensics.schema import validate

bundle = build_forensic_bundle(
    "The crew recorded the daily measurements.", deterministic=True
).to_dict()
assert validate(bundle, "forensic-bundle") == []

unsupported = {**bundle, "schema": "textforensics.forensic-bundle/v99"}
errors = validate(unsupported, "forensic-bundle")
assert any("unsupported schema version" in error for error in errors)
```

Named validation checks the structure and version and performs extra
consistency checks for specific artifacts. For example, a validation
registry checks each nested evidence record and a sentence-boundary
map checks the order and bounds of source ranges. JSON Schema
`format` annotations require a separate check when an application
needs to enforce them. Use the artifact's replay command to reproduce
results from the source inputs.
[JSON Schema format annotations](https://json-schema.org/draft/2020-12/json-schema-validation.html#section-7.2.1) · [Python validator configuration](https://python-jsonschema.readthedocs.io/en/stable/validate/#jsonschema.protocols.Validator)

For Trust Maps, `validate_trust_map` checks the packaged schema.
`validate_trust_map_dimensions` checks the declared names and states in
v2 and v3. `validate_trust_map_completeness` adds dimension reasons,
metadata and coverage counts. These checks report malformed version
and state types in their error lists. Run structural validation first
when reading a map from storage to check the full artifact contract.
Use `validate_bundle_trust_map_pair` when checking two version fields
separately. Bundles v1 accept maps v1 and v2. Bundles v2 accept maps
v2 and v3.
[CLI schema catalog](CALIBRATION.md#44-schema-catalog) · [Calibration and replay](OPERATIONS.md#32-calibration-replay)

## Encode and inspect an interchange artifact

Use `ResultCodec` when you need UTF-8 JSON bytes, an iterator of chunks,
or a readable stream for a supported artifact type. The codec can validate
against installed schemas when `jsonschema` is available. The example uses
the zero-dependency install and skips the structural check. Version checks
still apply.

```python
from textforensics import build_forensic_bundle
from textforensics.result_codec import ResultCodec
from textforensics.schema import supported_versions

payload = build_forensic_bundle("The crew recorded the daily measurements.", deterministic=True)
report = payload.to_dict()
codec = ResultCodec()
assert report["schema"] in supported_versions("forensic-bundle")
chunks = codec.iter_encode(report, "forensic-bundle", validate=False, chunk_size=128)
encoded = b"".join(chunks)
assert encoded == codec.encode(report, "forensic-bundle", validate=False)
assert codec.decode(encoded, "forensic-bundle", validate=False) == report
```

Malformed JSON and invalid UTF-8 raise `CodecError` at decode time.
Nonfinite values in decoded JSON or migration callback results raise
the same error in either schema-validation mode. A supplied version
must be a nonblank string or null. Other values raise
`VersionMigrationError` during encoding and decoding, even when
structural validation is disabled. For a validation
registry, the named Python validator and CLI both check nested records
against their declared evidence-record versions.

## Record local diagnostics and export metrics

Applications can use `MetricsCollector` to record their own request,
error, and latency measurements. The collector expires old samples on
reads and writes. Latency summaries use the active retention window.
Request and error rates use at most the last minute of that window.
The window must be a non-negative integer number of seconds; zero
disables retention. Changing `window_seconds` validates the duration
before updating the collector. Percentile queries require a finite,
non-Boolean number in [0, 100], and reject invalid inputs before
expiring retained observations.

```python
from textforensics.diagnostics import MetricsCollector, MetricsSnapshot

collector = MetricsCollector(window_seconds=10)
collector.record_request()
collector.record_latency(12.5)
stats = collector.get_stats()
assert stats["total_requests"] == 1
assert stats["p95_latency_ms"] == 12.5

snapshot = MetricsSnapshot()
labels = {"operation": "local_review"}
snapshot.add_metric("review_latency_ms", 10.0, labels)
snapshot.add_metric("review_latency_ms", stats["p95_latency_ms"], labels)
assert snapshot.to_dict()["metrics"] == {'review_latency_ms{operation="local_review"}': 12.5}
assert snapshot.to_prometheus_format().splitlines() == [
    "# TYPE review_latency_ms gauge",
    'review_latency_ms{operation="local_review"} 12.5',
]
```

Each sample series is identified by its metric name and labels. Updating
an existing series preserves its latest value in both output formats.
In Prometheus text, each line ends with a newline. Label names start
with an ASCII letter or underscore and can also contain digits.
The optional `diagnostics` extra supports host readiness and resource
checks through `DiagnosticsEngine`. `run_diagnostics()` uses one
operational sample for the report's `operational` and `metrics` sections.
Calling `get_metrics_snapshot()` separately takes a fresh sample.
The rolling collector rejects invalid latency readings before updating
its window. Async callers can await `quick_health_check()` from
`textforensics.diagnostics` to run the default filesystem and resource
checks off the event loop.

## Compare paired scores with known source groups

Use the paired KS diagnostic when two runs have matched scores on a common
scale and the study design justifies exchanging run labels independently
across known source groups. An exchange swaps every item in that group.
The result reports the tail probability under that design.
Supply ordered sequences of numeric score pairs and group identifiers.
Byte strings, mappings, sets and non-finite or unrepresentable scores
are invalid inputs; they do not describe a measured pair.
[Observatory alert rule](OBSERVATORY.md#interpret-score-shift-and-verdict-intervals)

```python
from textforensics.paired_shift import paired_ks_test

pairs = [(0.1, 0.7), (0.2, 0.6), (0.3, 0.8)]
result = paired_ks_test(pairs, ["source-a", "source-a", "source-b"])
assert result.distance == 1.0
assert (result.groups, result.active_groups) == (2, 2)
assert result.exact and result.assignments == 4
assert result.p_value == 0.5
```

The budget determines whether to enumerate all exchanges or sample them.
Sampled results report the seed and include the observed assignment in the
tail calculation. The frozen v1 manifest records row identities. Group-level
inference requires a study with defensible source-group identifiers.
[Paired score-shift research](RESEARCH.md#score-shift-in-paired-and-grouped-probe-runs)

For archived observations, import `compare_saved_probe_runs` from
`textforensics.paired_probe`. Pass a `ProbeCorpusManifest`, the two
decoded run records in reference-to-current order, the SHA-256 of the
exact manifest file as `manifest_sha256`, and the complete comparison
family as `slices`. The returned dictionary counts eligible and
excluded pairs and gives the raw and Holm-adjusted tails for usable slices.
Check each slice's `status` before reading its result. Invalid run or
corpus linkage raises `ValueError`. The command-line entry point reads
and hashes all three files. Use
`textforensics.schema.validate(result, "paired-probe-diagnostic")` to
check a stored result's structure and consistency. The validator checks
the recorded pair counts, assignment settings, raw tails, and family
adjustment. It returns an empty error list when the result passes.

Use `verify_saved_probe_diagnostic` in `textforensics.paired_probe` to
replay a diagnostic that includes the two run-file digests. Supply the
original parsed runs and manifest and the SHA-256 values of their file
bytes. The function uses the recorded comparison settings and returns
the differing top-level fields. An empty list confirms reproduction.
[Replay a paired diagnostic](OBSERVATORY.md#replay-a-paired-diagnostic)
[Compare saved runs](OBSERVATORY.md#compare-paired-scores-from-saved-runs)

## Profile a local text corpus

Use descriptive corpus statistics to check text lengths and recurring
terms before comparing detectors. JSON Lines imports require a text field
and accept an optional document ID. The analyzer figures out the counts
for every row before it updates the corpus.

```python
import json
from pathlib import Path

from textforensics.corpus_analyzer import (
    CorpusAnalyzer,
    load_corpus_from_jsonl,
    load_stats_from_json,
    save_stats_to_json,
)

path = Path("documents.jsonl")
rows = [{"id": "a", "text": "Maple shade."}, {"id": "b", "text": "Maple leaves fell."}]
path.write_text("".join(json.dumps(row) + "\n" for row in rows), encoding="utf-8")

corpus = CorpusAnalyzer(top_n_terms=3)
load_corpus_from_jsonl(str(path), corpus)
stats = corpus.compute_stats()
assert stats.document_lengths == [2, 3]
assert corpus.term_frequency("Maple") == 2

save_stats_to_json(stats, "statistics.json")
assert load_stats_from_json("statistics.json") == stats
```

`load_stats_from_json` expects `document_lengths` to contain integers and
`top_terms` to contain term and integer frequency pairs. An omitted
collection defaults to an empty list. A malformed entry raises
`ValueError` with its field and zero-based index.

Saved measurements retain their integer or floating-point representation.
Legacy numeric strings convert to floats. A non-finite measurement
raises `ValueError`.

The length and vocabulary rules belong to the corpus profiler. Apply
the same rules to all cohorts whose statistics you compare. Saved
statistics require finite measurements, and a failed regular-file
replacement leaves the previous file intact.

## Inspect detector agreement on shared texts

Align each detector's verdicts to the same text order. A pair contributes
only when both detectors gave a verdict for that text. Pairwise kappa
uses the two detectors' observed category frequencies to estimate chance
agreement. The multi-detector calculation uses pooled verdict frequencies
and weights each usable text equally. With abstentions it can use a
different number of ratings per text. Fleiss' original formulation
uses an equal number of ratings per text.
Supply ordered verdict sequences, with one string label or `None` per
text. Blank labels, `abstain` and `insufficient_evidence` remain
unavailable observations. Labels cannot contain a literal pipe: that
character separates the two categories in a serialized confusion key.
Detector IDs must be nonblank strings. Invalid observations raise
`ValueError` rather than contributing to agreement.
[Cohen's kappa](https://scikit-learn.org/stable/modules/generated/sklearn.metrics.cohen_kappa_score.html) · [Fleiss, 1971](https://doi.org/10.1037/h0031619)

```python
from textforensics.consensus import build_agreement_matrix

agreement = build_agreement_matrix(
    {
        "adapter-a": ["human_like", "ai_like", None, "human_like"],
        "adapter-b": ["human_like", "ai_like", "ai_like", "ai_like"],
        "adapter-c": ["human_like", None, "ai_like", "human_like"],
    }
)
first_pair = agreement.pairwise[0]
assert first_pair.paired_n == 3
assert first_pair.percent_agreement == 2 / 3
assert agreement.fleiss_n_texts == 4
```

Interpret these values alongside the usable counts and the detector
families' documented methods. A separate labeled evaluation is needed
to measure accuracy or shared errors on human texts.

The optional top-level probability in `family_balanced_consensus`
requires a finite non-Boolean number in [0, 1] and a nonblank
`ensemble_calibration_id`. These input checks do not establish that the
supplied ensemble calibration is scientifically qualified, and no
component probabilities are fused.

## Compare sentence ranges in one representation

Keep the same preparation profile for the source, reference and
predicted ranges. Sentence maps count Unicode code points, so Python
string slices use the saved offsets directly.

```python
from fractions import Fraction

from textforensics.analysis_input import CANONICAL_LF, prepare_analysis_text
from textforensics.sentence_boundaries import build_sentence_boundary_map
from textforensics.span_evaluation import (
    intersect_length,
    measure_span_offsets,
    span_overlap_lengths,
)

source = "📄 Checked.\r\nÉlodie signed!"
prepared = prepare_analysis_text(source, CANONICAL_LF)
boundary_map = build_sentence_boundary_map(source, analysis_profile=CANONICAL_LF)
reference = [tuple(span) for span in boundary_map["spans"]]
assert [prepared[start:end] for start, end in reference] == ["📄 Checked.", "Élodie signed!"]

start, end = reference[1]
predicted = [(start, end - 1)]
assert span_overlap_lengths(reference, predicted) == [end - start - 1]
assert intersect_length(reference, predicted) == end - start - 1
assessment = measure_span_offsets(
    reference,
    predicted,
    char_count=boundary_map["input"]["char_count"],
    iou_thresholds=(Fraction(3, 4),),
)
match = assessment["matches"]["3/4"]
assert match["matched"] == 1
assert match["false_negative_intervals"] == 1
assert match["end_error_sum"] == 1
```

The example compares deterministic boundaries with a prediction that
omits the final punctuation. To measure segmentation quality, supply
reference ranges from a labeled evaluation set.
Each range collection must be ordered and disjoint, with non-negative
integer endpoints and a positive length. The overlap helpers reject
malformed ranges rather than double-counting overlapping code points.
`measure_span_offsets` also checks the declared source length and
uses exact, rational IoU thresholds.
[Inspecting sentence boundaries](OPERATIONS.md#inspecting-sentence-boundaries)

## Locate mixed-origin evidence in the source

```python
from hashlib import sha256

from textforensics.mixed_origin import build_mixed_origin_report

text = (
    "We hauled nets past the rusty gate at dawn before Livia dragged a chair onto the dock "
    "and dropped her thermos into the river. The boat came back at noon."
)
report = build_mixed_origin_report(text, language="en", domain="news")
assert report["verdict"] == "withheld"
for segment in report["segments"]:
    start, end = segment["span"]
    digest = sha256(text[start:end].encode("utf-8")).hexdigest()
    assert segment["text_hash"] == f"sha256:{digest}"
```

The example withholds its verdict because it has no validation coverage.
For an assessed regime, pass a local `ValidationRegistry` as
`validation_registry`. Its records are read once, with a single
assessment time. Use the original Python string to recover each
half-open character span. The report carries segment scores and hashes.
The segment verdict helper accepts finite, non-Boolean numeric scores
on the built-in [0, 1] scale and non-negative integer word counts.
An invalid measurement raises `ValueError`; it is not an abstention.
The existing minimum of 20 words and inclusive score cutoffs remain
unchanged. These labels indicate patterns, not established authorship.
[Mixed-origin CLI and source spans](OPERATIONS.md#locating-a-mixed-origin-reports-source-spans)

## Save a live detector health report

Use a result monitor when the latency, score and error flag describe one
detector call. Its state-only query returns an operational health score.
Request a full report to retain observations, alerts and their timestamps.

```python
from pathlib import Path

from textforensics.observatory import DetectorHealthReport, create_detector_health_monitor

monitor = create_detector_health_monitor(max_history=10)
detector_id = "example/local-adapter"
monitor.record_detector_result(detector_id, latency_ms=45.0, score=0.18)
state, health_score = monitor.check_detector_health(detector_id)

report = monitor.get_detector_health(detector_id)
assert (report.overall_state, report.health_score) == (state, health_score)
path = Path("health.json")
assert report.save(path)
restored = DetectorHealthReport.load(path)
assert restored is not None
assert restored.to_dict() == report.to_dict()
```

The report can list checks waiting for more observations. See the live
monitor guide for its time windows, sample requirements and alert thresholds.
[Live detector health](OBSERVATORY.md#monitor-live-detector-health)

## Read a retry gate's next available time

Retry gates use monotonic time to schedule attempts. The status snapshot
estimates the next available UTC time from the remaining wait. It accounts
for the provider's retry hint and an active half-open probe.

```python
from datetime import datetime, timedelta
from time import monotonic

from textforensics.retry import CircuitTransition, create_retry_gate

gate = create_retry_gate(circuit_open_after=1, circuit_reset_timeout=2)
now = monotonic()
delay, change = gate.failure(now=now, retry_after=30)
assert delay == 30
assert change is CircuitTransition.OPENED
assert gate.ready(now=now) == (False, 30)

status = gate.get_status()
assert status["state"] == "open"
deadline = datetime.fromisoformat(status["next_allowed_at"])
assert deadline.utcoffset() == timedelta(0)
```

Use `ready()` before each scheduled attempt. When the gate is ready to
probe an open circuit, the caller receives the single half-open probe.
Use `get_status()` for display and inspection.

## Inspect registered capability claims

Use a `CapabilityLedger` when an integration already records claims about
a detector. `claims()` returns its registration history. `get()` checks
the latest claim against the supplied date and evidence rules. The
example registers a synthetic claim and checks it on its last valid day
and on the following day.

```python
from datetime import date, timedelta

from textforensics import (
    CapabilityClaim,
    CapabilityLedger,
    EvidenceLabel,
    EvidenceRef,
    EvidenceTier,
    ledger_to_trust_dimension,
)

ledger = CapabilityLedger()
last_valid_day = date.today() + timedelta(days=30)
after_expiry = last_valid_day + timedelta(days=1)
claim = CapabilityClaim(
    detector_id="example/local-review",
    capability="language_coverage.en",
    tier=EvidenceTier.READABLE,
    evidence=[EvidenceRef(EvidenceLabel.REPORTED, EvidenceTier.READABLE, "example/model-card")],
    valid_until=last_valid_day.isoformat(),
)
assert ledger.register(claim) == []
assert ledger.get(claim.detector_id, claim.capability, today=last_valid_day) == claim
assert (
    ledger_to_trust_dimension(
        ledger, claim.detector_id, "language_coverage", today=last_valid_day
    ).state
    == "partial"
)
assert (
    ledger_to_trust_dimension(
        ledger, claim.detector_id, "language_coverage", today=after_expiry
    ).state
    == "unknown"
)
assert ledger.claims()[claim.detector_id] == [claim]
```

`register()` records the claim and reports diagnostic issues against the
current date. Use `today` at lookup time for an as-of review. A document
reference at the `READABLE` tier can support a `partial` dimension. A
`supported` dimension requires an effective `VALIDATED` claim backed by
executed evidence.

## Load and inspect evidence registries

Choose the loader that matches the saved record format.

| Registry | Loader | Report option |
| --- | --- | --- |
| Runtime evidence records with detector measurements and validation slices | `load_registry` | `registry` for Trust Map v2 |
| Validation records with a declared regime and slice metrics | `load_validation_registry` | `validation_registry` for Trust Map v3 |

Both loaders check any supplied registry ID against the loaded content.
Exact record lookup returns `None` for an absent ID. Use `records_for()`
to inspect one detector and optionally one exact version. Record lookups
include historical and inactive entries. The report builder evaluates
what evidence applies to the submitted text. For Trust Map v3, supply
`validation_detector_id` when the analysis runs several detectors.

```python
from pathlib import Path

from textforensics import (
    empty_registry,
    empty_validation_registry,
    load_registry,
    load_validation_registry,
)

root = Path("artifacts/registries")
for filename, original, load in (
    ("runtime-evidence.json", empty_registry(), load_registry),
    ("validation.json", empty_validation_registry(), load_validation_registry),
):
    path = root / filename
    original.save(path)
    loaded = load(path)
    assert loaded.registry_id == original.registry_id
    assert loaded.records_for("example/local-review") == ()
```

Both `save()` methods stage UTF-8 JSON with LF line endings in the
destination directory before replacing the target. A failed replacement
leaves the previous file available. The loaders also accept existing
registry files with CRLF line endings.

The empty registries are suitable for testing the file workflow and
supply no held-out evidence. See the operator guide for replaying a
case with its original populated registry and evidence files.
[Replay with a local evidence registry](OPERATIONS.md#replay-with-a-local-evidence-registry)

For v2, `textforensics.evidence.coverage_for_predictions` returns the coverage
rows in prediction order. `textforensics.trust.assess_trust_map` aggregates those
rows into a `TrustMap`. Both check `now`, `max_age_days`, and `fpr_ceiling`
before reading the input iterables. `max_age_days` is a positive integer and
`fpr_ceiling` is in (0, 1]. Each batch uses one assessment instant. A separate
`generated_at_utc` controls the Trust Map's generation timestamp.

Call `derive_trust_map(conditions, registry, detector_id=..., detector_version=...)`
to assess one detector version against a validation registry and receive a
`TrustMap`. Pass `now` to reproduce a known assessment time. It accepts a
datetime or an ISO-8601 datetime or date string. Date-only strings and
datetimes without an offset use UTC. An omitted `now` uses the current UTC
time for the calculation and for `generated_at_utc`. A malformed explicit
time fails before the function reads the prediction or robustness iterables.
[Assessment time and replay](OPERATIONS.md#assessment-time-and-replay)

## Load an evidence configuration from TOML

Use `service_evidence_options()` to prepare the same report options as
the browser, HTTP, or MCP service. For replay, call `load_evidence_context()`
and pass its `replay_options()` to the case replay function. The saved case
provides its original assessment policy.

```python
from pathlib import Path
from tempfile import TemporaryDirectory

from textforensics import build_forensic_bundle, empty_registry, empty_validation_registry
from textforensics.evidence_context import service_evidence_options

text = "The workshop opens early on weekdays."
with TemporaryDirectory() as directory:
    root = Path(directory)
    empty_registry().save(root / "runtime.json")
    empty_validation_registry().save(root / "validation.json")
    for version, fields in (
        (1, 'registry = "runtime.json"\nartifact_root = "."\n'),
        (2, 'validation_registry = "validation.json"\n'),
    ):
        config = root / f"evidence-v{version}.toml"
        config.write_text(f"version = {version}\n{fields}", encoding="utf-8")
        report = build_forensic_bundle(text, **service_evidence_options(config)).to_dict()
        assert report["trust_map"]["schema"] == f"textforensics.trust-map/v{version + 1}"
```

The example uses empty registries to check file loading and the Trust Map
version. Use populated, applicable records to assess empirical support.
[Service configuration formats](OPERATIONS.md#configuring-evidence-for-a-service)

## Read native verdict metrics

Validation records store the human false-positive rate (FPR) for each required
slice. In a v2 record, `fpr_native` carries the operating-point name and
`tpr_native` records the paired true-positive rate. The score-based
metrics `auroc`, `tpr_at_fpr_0_01`, and `tpr_at_fpr_0_05` can be null when the
run did not measure them.

```python
from textforensics.evidence import MetricEstimate
from textforensics.validation import SliceMetrics

example = SliceMetrics(
    slice_id="synthetic-review",
    n_human=20,
    n_ai=20,
    auroc=None,
    tpr_at_fpr_0_01=None,
    tpr_at_fpr_0_05=None,
    fpr_native=MetricEstimate(value=0.0, n=20),
    tpr_native=MetricEstimate(value=0.5, n=20),
    coverage=0.75,
    abstention_rate=0.25,
    worst_slice=True,
    fpr_operating_point="example native verdict",
)
payload = example.to_dict()
assert payload["fpr_native"]["operating_point"] == "example native verdict"
assert payload["auroc"] is None
restored = SliceMetrics.from_dict(payload)
assert restored == example
assert not restored.fpr_native.has_ci
```

The synthetic slice illustrates the record format. An observed zero rate
without a confidence interval leaves the upper bound unknown. To inspect an
entire `ValidationRecord`, use `worst_fpr_upper(record)` from
`textforensics.validation`. It returns the largest recorded upper bound,
the slice that supplied it, and every required slice with no interval.
The first two values are `None` if all required slices lack intervals.
[Native false-positive qualification](CALIBRATION.md#36-qualifying-native-false-positive-evidence)

## Apply a calibration artifact

Use the identity from the detector invocation to select a calibration.
The identity carries the exact detector, version, provider, model,
configuration, score semantics, calibration ID, and regime. Use
`get_calibrated_result_for_identity()` when the caller needs to keep
the artifact's eligibility with the mapped score.

```python
from hashlib import sha256

from textforensics import CalibrationCurve, CalibrationManager, InferenceIdentity

identity = InferenceIdentity(
    detector_id="example/local-review",
    detector_version="1",
    provider="local",
    model="example-review",
    config_hash=sha256(b"example configuration").hexdigest(),
    native_score_semantics="score",
    calibration_id="example-diagnostic",
    regime="human_only",
)
manager = CalibrationManager("artifacts/calibration")
manager.store(
    identity.detector_id,
    identity.detector_version,
    CalibrationCurve(method="identity", parameters={}),
    identity=identity,
    created_at="2026-11-06T00:00:00Z",
)

reloaded = CalibrationManager("artifacts/calibration")
result = reloaded.get_calibrated_result_for_identity(identity, 0.4, allow_unvalidated=True)
assert result is not None
assert result.value == 0.4
assert result.status == "unvalidated"
assert not result.probability_eligible
```

The identity curve illustrates the diagnostic path. Production probability
output requires a probability-eligible artifact and an exact identity match.
The application methods raise for an ineligible artifact by default and return
`None` when the registry has no matching artifact.
[Calibration requirements](CALIBRATION.md)

## Save a detector model card

A model card records intended use, supplied measurements, and limitations
for an identified detector version. Record the benchmark, split, unit and
interval with each measured result. Store the JSON to reload every section
and use Markdown for a review copy. The generator uses the measurements
you submit and leaves unspecified metrics without a value.
JSON export validates the exact encoded card against its reader.
Markdown review copies use the same validation contract. Invalid
numeric fields, including Boolean measurements or inconsistent
intervals and split ratios, raise `ValueError` during rendering.
The save methods return `False` without replacing an existing valid
card or writing a new invalid file.
[Model card guidance](https://huggingface.co/docs/hub/en/model-cards)

```python
from pathlib import Path
from tempfile import TemporaryDirectory

from textforensics.model_card import (
    IntendedUse,
    PerformanceMetric,
    QuantitativeAnalysis,
    create_model_card,
    load_model_card,
)

example = PerformanceMetric(
    name="Example human false-positive rate",
    value=0.0,
    unit="ratio",
    benchmark_dataset="synthetic-example",
    split="test",
)
card = create_model_card(
    detector_id="example/local-review",
    detector_version="1",
    detector_family="heuristic",
    architecture="rules",
    framework="Python",
    intended_use=IntendedUse(["Review synthetic output"], ["Authorship decisions"], ["Reviewers"]),
    quantitative_analysis=QuantitativeAnalysis(metrics=[example]),
)
with TemporaryDirectory() as directory:
    path = Path(directory) / "card.json"
    assert card.save_json(path)
    restored = load_model_card(path)
    assert restored.to_dict() == card.to_dict()
    assert "Example human false-positive rate" in restored.to_markdown()
```

The value is a synthetic example. A release claim requires an applicable,
qualified measurement with its original evidence. The Markdown metrics
section uses explicit card metrics when present and the quantitative
analysis metrics otherwise.
[Evidence reporting requirements](BENCHMARKING.md#readme-publication-rule)
