# Operations Guide — TextForensics

> Living document. Last major update: 2026-11-02.
> See [AGENTS.md](https://github.com/strmt7/TextForensics/blob/main/AGENTS.md) for the non-negotiable development contract.

---

## Portable analysis input

The `canonical-lf/v1` profile converts CRLF and bare CR into LF before
detectors, input conditions, and robustness probes read the text. It
preserves other Unicode characters and spacing. JSON reports record the
profile in `input.analysis_profile`. The content SHA-256 continues to
identify the canonical LF text.

```bash
textforensics report --file essay.txt --analysis-profile canonical-lf/v1
textforensics case export --file essay.txt --analysis-profile canonical-lf/v1 -o case.json
```

In Python, pass `analysis_profile="canonical-lf/v1"` to
`build_forensic_bundle`. Supply the same field in JSON requests to
`/v1/report`, `/v1/case`, `/api/analyze`, or `/api/report`, in
`analyze` messages to `/ws/analyze`, and in the MCP
`build_forensic_report` and `build_case_file` tool arguments.

Omitting the option selects the historical input behavior. During detector
replay, a case with the profile selects canonical LF. A case without the
profile uses the supplied text as received by replay. For such a case,
reproducing the detector output may require the original line endings even
when the canonical hash matches. Inspect the text and detector checks
individually when evaluating replay.

The terminal summary from `report --rich` displays the stored profile
and any caller-declared conditions alongside the content hash. HTML and
browser CSV reports carry the same fields when present. The Rich case
export summary displays every recorded limitation without abbreviation.
For `scan --rich`, the analyzer table distinguishes pattern scores from
uncalibrated diagnostic reliability, just like the plain terminal output.

## Case replay

`case verify` accepts a JSON case or its sealed ZIP. Adding `--text` or
`--text-file` checks the canonical input hash. Add `--replay-local` to
compare the recorded successful observations with the installed built-in
CPU adapter using the recorded input profile.

```bash
textforensics case verify case.json --replay-local --text-file essay.txt
textforensics case verify case.sealed.zip --replay-local --text-file essay.txt
```

In Python, pass `replay_local=True` to `replay_case_file`,
`replay_case_file_path` or `verify_sealed_bundle`. A caller with its own
adapters can pass `detectors` for the original score, verdict, version and
calibration-ID comparison. Local replay also checks the recorded native
scale, direction, threshold and runtime identity where present. It uses
the package's built-in adapter directly. Cases with other adapters,
unavailable versions or custom configurations report the reason by ID.
Legacy cases made with bare CR text can require the literal analyzed
line endings. Local replay reads the holder's file with those endings intact.

| Field under `replay.scope` | What it establishes |
|---|---|
| `artifact` | Result of the case structure and integrity check |
| `input_hash` | Whether the supplied text matched the stored content digest |
| `compared_observations`, `recorded_observations` | How many recorded successful observations actually reached comparison, including differing results |
| `recorded_failures` | How many original detector failures the bundle contains |
| `trust_map_states` | Whether the dimension states and overall state could be re-derived from the recorded observations and available evidence |

With just a matching text hash, the legacy `replay_outcome` can read
`reproduced` with zero detector comparisons. With `--replay-local`, a
missing input, missing adapter, empty observation set or unavailable
Trust Map registry yields `inconclusive` and exit code 2. A mismatched
input stops detector execution and exits 1. Partial runs report the
compared count and each unavailable observation. Reproducing a detector
reading establishes how that instrument behaved on the supplied input.

### Replay with a local evidence registry

The report, case export and case verification commands accept a local
evidence registry. Pass the original files to recheck the assessment.

```bash
textforensics case export --file essay.txt -o case.json --seal \
  --declared-conditions conditions.json --evidence-registry registry.json \
  --evidence-root artifacts --evidence-split fit.jsonl evaluation.jsonl \
  --evidence-as-of 2026-11-06T00:00:00Z --evidence-max-age-days 90 --evidence-fpr-ceiling 0.05
textforensics case verify case.sealed.zip --replay-local --text-file essay.txt \
  --evidence-registry registry.json --evidence-root artifacts --evidence-split fit.jsonl evaluation.jsonl
```

To check the registry structure before an export, install the optional
`jsonschema` dependency and run the matching command. The first two
formats use the same historical outer `schema` value. Their populated
records describe different things.

| Input file | Command | What the records describe |
|---|---|---|
| Operator registry for `--evidence-registry` | `textforensics schema validate --type runtime-evidence-registry registry.json` | Detector evaluations, slices, measurements and run provenance |
| Publication index | `textforensics schema validate --type evidence-registry docs/evidence/registry.json` | Claim artifact paths and digests |
| Validation registry from the validation API | `textforensics schema validate --type validation-registry validation.json` | Records produced by `ValidationRegistry` |

A successful schema check establishes the JSON structure. The
`validation-registry` check validates each nested evidence record and
reports its position in `records`. Loading the operator registry also
checks its supplied content ID, timestamp values,
unique record and slice IDs, and measurement relationships. Case replay
can then check the original evidence files and split.

`conditions.json` contains caller declarations such as
`{"language":"en","domain_genre":"general","editing_regime":"human_only"}`.
The registry identifies the detector evaluation. The artifact root contains
the benchmark and run files referenced by that registry. The fit and
evaluation arguments identify the JSONL documents used to compute sample
and group disjointness. Each file stays on the machine running the command.

#### Declaring human writing edited by AI

Set `editing_regime` to `human_then_machine_edited` when you know a human
wrote the original and a language model revised it. The CLI accepts this
in `--declared-conditions`. HTTP and MCP accept it in `declared_conditions`,
and the browser lists it under **Editing regime**. Reports record the
declaration as `textforensics.input-conditions/v2`. The reader also
accepts archived v1 conditions, which use their recorded vocabulary.
To check an extracted report field, save its `input_conditions` object
as JSON and run `textforensics schema validate --type input-conditions`
with that file. `--declared-conditions` takes the caller's declarations
before analysis and has its own CLI input format.

A v3 Trust Map looks for the exact validation record regime
`human-then-LLM-edited`. That record needs the same held-out measurements,
detector identity, operating point and sample checks as other v3 evidence.
An operator registry supplied through `--evidence-registry` must name
`human_then_machine_edited` explicitly in `editing_regimes` for an
applicable slice. Use a separate record to evaluate machine-written text
edited by a human. The analysis treats the declaration as caller input.

#### Assessment time and replay

The portable `evidence_registry.assessment` records the UTC assessment
instant, age limit, FPR ceiling, verification requirement and a digest of
the split proof. By default the assessment uses the report timestamp.
A deterministic report with modern evidence needs a matching explicit
`--fixed-timestamp` or `--evidence-as-of`. Resealing a report with a
different display timestamp preserves the original assessment.

For deterministic reports and case exports, supply
`--fixed-timestamp` as an ISO-8601 date and time with a UTC offset,
such as `2026-01-03T12:15:00Z` or `2026-01-03T12:15:00+02:00`.
The generated artifact retains the supplied spelling.

With either registry, `--evidence-as-of` accepts an ISO-8601 date or
datetime. A date or a datetime without an offset uses UTC. Reports
check assessment inputs before running a detector. When supplied for
the original registry, `--evidence-max-age-days` must be positive and
`--evidence-fpr-ceiling` must be greater than zero and at most one.
A validation registry also accepts a zero ceiling.

For Trust Map v2, replay reports `invalid_evidence_assessment` if a
recorded assessment time falls outside the representable UTC range.
Artifact verification can still report a valid case.

For Trust Map v3, replay uses the recorded assessment time when present.
Older cases may use the Trust Map generation time. If the case contains
only a display label without a usable time, artifact verification and
detector comparison can still complete. Replay reports
`validation_assessment_time_unavailable:trust_map_not_rederived` and an
`inconclusive` result when the other checks pass. An invalid recorded
assessment time yields `invalid_validation_assessment_time` and `failed`.

The case limitations identify the source record of a reported native
human false-positive rate, with its recorded slice ID and effective
status when available. The Trust Map evaluates the required evidence
slices under its own coverage policy.

Python callers may supply a single `DisjointnessProof` or a mapping from
evidence record ID to its proof. Replay checks the same proof digest and
re-reads the referenced files when the assessment used verification.
Missing inputs yield `inconclusive`. A different proof or a referenced
file whose bytes have changed yields `failed`. Earlier cases remain
readable. Their recorded states may lack enough information to reproduce
the original assessment policy.

Assessment v2 asks whether human false positives were measured for the
detector's native verdict. A numerical threshold in a v1 evidence record
does not identify the adapter's decision rule, boundary ties or abstentions.
The native rate therefore reads `unknown`. Each jointly matching measurement
is available under the dimension's `observed.detector_observed`, keyed by
detector ID. Its `registered_thresholds` lists the evidence and slice IDs,
cutoff, reported rate, denominator, interval and record eligibility. The
input must match the language, length, domain, editing regime and any declared
generator and population. Compare the entries individually. Archived v1
assessments replay the threshold-coverage policy under which they were made.

In a runtime evidence record, write scope and provenance lists as JSON
arrays. For example, `"languages": ["en"]` declares English and
`"languages": ["*"]` explicitly declares all languages. Put each verified
contamination control in its own array entry. Give the run command, dataset
license, detector ID and version as strings. A malformed record stops
configuration loading before analysis. Python callers can edit a
`registry.to_dict()` copy and construct a new registry to derive its new ID.

### Creating a v3 Trust Map

Pass `--validation-registry` to `report` or `case export` for a Trust Map
based on the U1 validation records. When multiple configured detectors can
run, select the one to assess with `--validation-detector ID`. The report
still records all detector outcomes. Include a matching probe summary
with `--longitudinal-evidence` when it is available for the assessment
instant. Generate a historical summary with `textforensics drift status
--as-of` at the same UTC instant. Pass the corresponding archived `--registry`
when the summary should include registry demotions. A deterministic export
can set `--evidence-as-of` to preserve the assessment instant independently
of the case's fixed display timestamp.

```bash
textforensics report --file essay.txt --declared-conditions conditions.json \
  --validation-registry validation.json --evidence-as-of 2026-11-07T00:00:00Z \
  --evidence-fpr-ceiling 0.05 -o report.json
textforensics case export --file essay.txt --declared-conditions conditions.json \
  --validation-registry validation.json --evidence-as-of 2026-11-07T00:00:00Z \
  --longitudinal-evidence probe-summary.json --deterministic --seal -o case.json
```

The `validation_refs` in a case use the same assessment instant as its
Trust Map. They record each matching record's effective status. The
Trust Map's dimension states additionally account for policy checks
such as the false-positive ceiling. Use the record's own revalidation
date for this registry type. The `--evidence-max-age-days` and split
artifact switches belong to the runtime evidence registry.

When a probe summary carries `last_run_at_utc`, the report records
`textforensics.validation-derivation/v3`. The digest includes the
normalized timestamp. The report rejects a run after the assessment
instant, and replay checks that the original probe timestamp agrees.
Summaries produced by `drift status` carry this field. Historical summaries
without it use the v2 derivation and preserve their original replay.

### Replaying a v3 Trust Map

For a case whose Trust Map uses `textforensics.trust-map/v3`, supply its
original U1 registry (`textforensics.validation-registry/v1`). The
`evidence_registry.derivation` in a newly produced v3 map identifies
the assessed detector, version, false-positive ceiling and optional
longitudinal evidence digest. A map with a bound digest also needs the
original probe summary from `summarize_longitudinal`.

Validation derivation v2 introduced the finite-sample policy, which also
applies to v3. To support
native human false-positive evidence, each required slice must include
at least 100 measured human outcomes and meet the specified ceiling.
When there are zero flags, the qualification also requires a positive
reported interval upper bound and checks the one-sided 95% exact binomial
upper limit. It records that limit separately from the reported interval.
The calculation assumes independent outcomes. Where records reuse a
slice name with different reported bounds, the larger bound stays visible
alongside each record's measurement. Cases that recorded v1, and earlier
cases without the derivation field, replay with their original rule.
[Confidence limits for zero events](CALIBRATION.md#36-qualifying-native-false-positive-evidence)

```bash
textforensics case verify case.json --validation-registry validation.json
textforensics case verify case.zip --validation-registry validation.json --longitudinal-evidence probe-summary.json
```

Replay compares the registry identifier even if another snapshot would
give all the same dimension states. For an older v3 map it infers the
detector from the cited records when they identify one detector and
version. For a newer map it can also rederive states for a detector
with no registered records. A missing required probe summary leaves
`scope.trust_map_states` at `not_rederived`. Both file formats return
`inconclusive` and exit code 2 for that check. A changed bound summary
fails replay even when its clean-run count would give the same states.
The digest covers the fields consumed by the assessment, including any
watch. Rechecking upstream probe measurements requires their manifests.

### Declaring input conditions through a service

Send known conditions alongside the submitted text to `/v1/report` or
`/v1/case`. The browser's `/api/report`, `/api/analyze` and WebSocket
`analyze` message accept the same object. MCP exposes it as the optional
`declared_conditions` argument to `build_forensic_report` and `build_case_file`.

In the browser editor, open **Known input conditions**. Blank fields are
omitted. The completed report displays the supplied values under
**Analysis details**. Changing the editor after submission marks the draft
as different and leaves the saved report and its downloads intact.

```json
{
  "text": "Nous avons relevé la hauteur de la rivière.",
  "declared_conditions": {"language": "fr", "editing_regime": "human_only"}
}
```

The other supported fields are `domain_genre`, `generator` and
`human_population`. Supply them when that information is known. The report's
`input_conditions.declared` retains the normalized declarations, together
with observed cues under `input_conditions.cues`. A declaration describes
the input and can select an evidence slice. It cannot establish authorship.

### Configuring evidence for a service

Set `TEXTFORENSICS_EVIDENCE_CONFIG` to a local TOML file before starting
the API, browser service or MCP server. Relative paths resolve from the
TOML file's directory. Choose the configuration version for the registry
you have. [Registry loaders](PYTHON_API.md#load-and-inspect-evidence-registries)

| Configuration | Registry field | Trust Map | Optional inputs |
| --- | --- | --- | --- |
| `version = 1` | `registry` accepted by `--evidence-registry` | v2 | Fit and evaluation paths for each record, evaluation age limit, FPR ceiling |
| `version = 2` | `validation_registry` accepted by `--validation-registry` | v3 | Detector ID, probe summary, FPR ceiling |

Version 1 also requires an existing `artifact_root` for referenced files.
Its default age limit is 365 days. Both versions default to an FPR
ceiling of 0.05. The ceiling is a policy input reported alongside the
evidence assessment.

```toml
version = 1
registry = "validation-evidence.json"
artifact_root = "artifacts"
max_age_days = 90
fpr_ceiling = 0.05

[splits."example-record-id"]
fit = "datasets/fit.jsonl"
evaluation = "datasets/evaluation.jsonl"
```

Replace `example-record-id` with the record's actual `evidence_id`. Each
split table binds a fit and evaluation pair to that record. Records without
a supplied proof remain ineligible for held-out support. An overlapping
pair yields a contaminated proof. The service refuses an unreadable split,
an unknown record ID or an invalid policy.

At startup the service loads the registry, computes each distinct split
proof once and verifies the referenced artifact bytes. Restart after
changing the configuration, registry or split inputs. Each report checks
the referenced artifacts again and hashes shared files once per check.
An unavailable or changed measurement prevents a report from using it.
This verification reads the local files, so budget for their size when
serving concurrent reports. Case files carry the policy and split-proof
digest. Holders retain the input files locally for independent replay.

```bash
textforensics report --file input.txt --evidence-config evidence.toml
textforensics case verify case.json --evidence-config evidence.toml
```

The CLI also accepts this file for `case export` and ZIP verification.
Individual evidence paths and a configuration file are mutually exclusive.
On creation, explicit CLI assessment time or policy options take precedence.
Replay uses the policy recorded by the case.

Use `version = 2` for a U1 validation registry and v3 Trust Maps. HTTP
reports and cases, both browser report routes, streaming and the MCP tools
use this operator configuration. The CLI accepts the same file through
`--evidence-config`.

```toml
version = 2
validation_registry = "validation.json"
detector_id = "textforensics/builtin-heuristic"
fpr_ceiling = 0.05
longitudinal = "probe-summary.json"
```

Omit `longitudinal` when no probe summary is available. `detector_id`
can be omitted when exactly one configured detector can run. The service
reads the registry and optional probe summary at startup. Restart when
those files change. HTTP and MCP case exports include matching evidence
references. Case verification loads the configuration's registry and
summary and uses the assessment time and policy recorded by the case.
[Run a configuration in Python](PYTHON_API.md#load-an-evidence-configuration-from-toml)

### Create the HTTP app in Python

From the source checkout, install the API extra and the in-process test client.

```bash
python -m pip install ".[api]" httpx
```

Pass a `Settings` instance to set application options explicitly.
`create_app()` without settings reads the environment.

```python
from hashlib import sha256

from fastapi.testclient import TestClient

from textforensics.api import create_app
from textforensics.config import Settings

text = "The crew inspected the bridge.\r\nThe river rose overnight."
with TestClient(create_app(Settings())) as client:
    response = client.post(
        "/v1/report",
        json={
            "text": text,
            "analysis_profile": "canonical-lf/v1",
            "declared_conditions": {"domain_genre": "general"},
        },
    )
    response.raise_for_status()
    result = response.json()
    assert result["schema"] == "textforensics.forensic-bundle/v2"
    assert result["input"]["raw_text_included"] is False
    assert result["input"]["analysis_profile"] == "canonical-lf/v1"
    assert result["input_conditions"]["declared"]["values"]["domain_genre"] == "general"
    assert result["content_sha256"] == sha256(text.replace("\r\n", "\n").encode()).hexdigest()
```

`/healthz` and `/readyz` confirm the app responds. `/v1/detectors` returns
the detector catalog and plugin health from one discovery. Use `/v1/report`
to inspect detector observations and coverage, or `/v1/case` to obtain
the portable JSON case file. Detector support is assessed for each
report's input. The generated `/docs` and `/openapi.json` endpoints
describe the request bodies.

## Inspect artifacts through MCP

For these tools, pass the listed payload as a JSON string in the MCP
`params` argument. The standalone Python handlers take the payload as a
dictionary. The result includes `success` and `exit_code`. Check both
fields because a completed comparison can be downgraded or incomplete.

| Tool | Required payload keys | Result fields on completion |
| --- | --- | --- |
| `capability_register` | `detector_id`, `capability`, `tier` | `claim`, `issues` |
| `capability_check` | `ledger`, `detector_id`, `capability` | `tier`, `is_validated`, downgrade reason when applicable |
| `capability_list` | `ledger` | `claims` grouped by detector |
| `capability_policy_evaluate` | `ledger`, `detector_id` | `results`, `all_passed` |
| `verify_case_file` | `case_file` | `overall_valid`, `casefile_verify`, `nversion_replay`, `errors` |
| `drift_snapshot` | `corpus`, `observations` | `snapshot` |
| `drift_compare` | `corpus`, `baseline`, `current` | `report` |
| `drift_report` | `corpus`, `snapshots` with two or more entries in comparison order | `report`, `snapshot_count`, `baseline_snapshot_id`, `current_snapshot_id` |
| `fingerprint_dataset` | `path`, `name` | `fingerprint` |
| `check_contamination` | `dataset1_path`, `fingerprint1`, `dataset2_path`, `fingerprint2` | `contamination_check` |
| `result_encode` | `data`, `schema` | `encoded`, `size_bytes` |
| `result_decode` | `encoded`, `schema` | `decoded`, `schema` |

`capability_register` prepares a claim and reports evidence issues.
`capability_list` shows declared claims and their expiry dates.
`capability_check` reports the effective tier and distinguishes missing
claims from ineffective registrations. For `verify_case_file`, the
`overall_valid` field combines the two verification results.

Use the same corpus for both snapshots. `drift_report` validates the
history and compares its first and last entries. `fingerprint_dataset`
reads a JSONL file accessible to the server. Its optional `filters`
field is a JSON object describing the already-applied selection; finite
numbers are required. `check_contamination` verifies the supplied
fingerprints and compares sample hashes. Check the nested
`verified` field for a completed fingerprint check. For a held-out split,
use the dedicated source-group operation below.

`result_encode` and `result_decode` validate schemas by default. Use
the same named schema at both ends, such as `detector-result`. The size in
the encoded response counts UTF-8 bytes. The decoded response's `schema`
is the schema marker found in the object, which can be null if absent.
[Python result-codec guide](PYTHON_API.md#encode-and-inspect-an-interchange-artifact)

## Verify a dataset split

Run a grouped comparison before scoring the held-out file.

```bash
textforensics check development.jsonl evaluation.jsonl --source-groups -o split-proof.json
```

The command writes a v2 split proof with the original file digests,
row counts, and exact-sample and source-group overlap counts. It joins
rows through identifiers in the same source field or through identical
normalized text. A connected group crossing the split counts once,
including when several rows link two different identifiers. Exit code 0
means verified separation, 1 means overlap, and 2 means the proof is
unknown. Plain `check` returns the sample-overlap summary and records
`group_overlap_count: -1` in its proof.

The MCP tool `prove_disjointness` takes `training_path`,
`evaluation_path`, and a `strict` flag that defaults to true. Supply these as
individual tool arguments. It returns the same proof as the Python
function and CLI. With `strict=false`, overlap among readable rows
can establish contamination. A skipped row prevents verified separation.
Use the proof with the study's collection and grouping record to judge
independence.
[Python split guide](PYTHON_API.md#check-a-dataset-before-measuring-an-operating-point)

## Saving reports and benchmark results

Use a distinct destination when saving the output of `report`,
`mixed-origin`, `calibrate`, `benchmark-native`, `fingerprint`, `check`
or `select-threshold`. Relative paths and symbolic links are resolved
before comparing the destination with inputs. For `report`, the check
also covers the draft, ledger, declared conditions and files used from
the evidence configuration. `check` protects both datasets, and
`benchmark-native` protects its optional development dataset.

```bash
textforensics report --file draft.txt --output report.json
textforensics benchmark-native evaluation.jsonl --development-dataset development.jsonl -o results.json
```

### Collecting local Git file history

Use a local Git checkout to record the selected draft path and its
committed revisions. The command writes JSON to standard output.
With `jsonschema` installed, validate it using the named schema.

```bash
textforensics provenance git-history drafts/review.txt \
  --repository project --revision HEAD --limit 50 > git-file-history.json
textforensics schema validate --type git-file-history git-file-history.json
```

Keep the report with the saved review. It contains commit and blob IDs,
file byte counts, SHA-256 digests and Git's declared dates. To repeat the
query, use the resolved `revision`, recorded path and recorded limit with
the same Git objects.
Use `shallow` and `truncated` to describe the history range available in
the report. The history is newest first on the first-parent branch.
[Python Git file history](PYTHON_API.md#read-local-git-file-history) · [Git object metadata](https://git-scm.com/docs/git-cat-file)

### Collecting retained DOCX revisions

Run the importer on a saved Word document to record tracked change
metadata still present in its main document part. The command writes
JSON to standard output. With `jsonschema` installed, validate it using
the named schema.

```bash
textforensics provenance docx-revisions draft.docx > docx-revisions.json
textforensics schema validate --type docx-revisions docx-revisions.json
```

The report records SHA-256 digests for the saved package and the main
part. Package-relative targets are resolved from the package root.
Its array follows XML order. It includes retained insertions,
deletions, moves and selected formatting or table changes. Each entry
contains its markup name, revision ID and declared date when available,
and whether an author value was recorded. The export excludes author
names and source wording. Headers, footers, comments and other parts are
outside the inventory. Accepting or rejecting changes can remove their
markup, so an empty array describes the saved file's retained main-part
markup. Dates are declarations from the file.
[Python DOCX revisions](PYTHON_API.md#read-retained-docx-revisions) · [Office Open XML](https://ecma-international.org/publications-and-standards/standards/ecma-376/)

### Assembling a portable process provenance report

With `jsonschema` installed, pass saved Git and DOCX exports to
`provenance report`. A report can contain either format or both.

```bash
textforensics provenance report git-file-history.json docx-revisions.json \
  > process-provenance.json
textforensics schema validate --type process-provenance process-provenance.json
```

The report embeds the source JSON objects and a SHA-256 digest of each
object's compact UTF-8 JSON with sorted object keys. File names, input
order and whitespace outside JSON string values have no effect on the
report. Identical exports appear once. Validation reproduces each
digest and checks its embedded object's schema. Keep this report
alongside the case and use the originals to reproduce their imports.
Each embedded export preserves the original byte digests available
from its importer. The portable digest covers the normalized export.
Interpret the declared dates, edit histories and detector observations
within their respective scopes.
[Python process provenance](PYTHON_API.md#assemble-a-portable-process-provenance-report) · [Process evidence roadmap](IMPLEMENTATION_PLAN.md#p9--provenance-importers)

### Saving cases and archives

Save `case export` to a separate file. It protects the draft, ledger,
declared conditions and the evidence files used for analysis, including
paths selected through an evidence configuration.

For `bundle pack`, choose an archive path and companion manifest location
outside the source directory. When packing a single file, keep both
outputs separate from the input file. A file linked into the source is
also an input, even if its other path is outside the directory.

A bundle writer keeps a `.lock` file next to the resolved archive path so
other pack commands for that archive wait for publication. Carry the
archive and its `.manifest.json` together when moving or verifying an
export. If a reader sees different versions while a writer is publishing
the pair, run verification again after the writer finishes.

If companion publication fails, the pack command restores the previous
archive or removes its newly created archive. A restoration error reports
the location of the saved archive. After an abrupt process exit, the
next pack to the same resolved archive and companion recovers the
interrupted publication before writing new outputs. Use the original
companion path when retrying a pack through an archive symlink. Verify
the resulting pair before using it.

```bash
textforensics case export --file draft.txt --output case.json
textforensics bundle pack case.json exports/case.zip
```

## Locating a mixed-origin report's source spans

`mixed-origin` hashes the exact UTF-8 input from a file, an argument
or a pipe. Each `segments[].span` holds a zero-based start and an
exclusive end in Unicode code points. For a decoded Python string,
`text[start:end]` is the passage whose UTF-8 SHA-256 appears in that
segment. A CRLF occupies two positions. A supplementary character such
as 🪶 occupies one, and a combining mark occupies its own position.
Look up repeated sentences using their offsets.

```bash
textforensics mixed-origin --file draft.txt --out spans.json
textforensics mixed-origin --file draft.txt --analysis-profile canonical-lf/v1 --out lf-spans.json
```

The second command expresses the hash and offsets in the LF-normalized
representation. Use it to compare an earlier file-based report made
on text containing CR or CRLF. Check `input.content_hash` against the
chosen representation before using its offsets. A withheld verdict
returns exit code 1 and includes the segment evidence.

Mixed-origin validation uses one assessment time and reads the registry
once. Eligible records can cover different segment lengths within one
report. Each segment with directional evidence needs a matching
language, domain, and length bucket. If every segment has insufficient
evidence, the coverage flag describes all measured lengths and the
verdict remains withheld.

### Inspecting sentence boundaries

`localize boundaries` writes a compact `textforensics.sentence-boundary-map/v1`
object with the source digest, character count, and ordered ranges. The
default `unicode-uppercase/v1` profile recognizes Unicode uppercase
letters and decimal digits following sentence punctuation and whitespace.
Choose `legacy/v1` to align the ranges with a mixed-origin report. Both
profiles record the interpreter's Unicode database version.

```bash
textforensics localize boundaries draft.txt --output boundaries.json
textforensics localize boundaries draft.txt --sentence-profile legacy/v1 --output legacy.json
textforensics schema validate --type sentence-boundary-map boundaries.json
```

Pass the input immediately after `boundaries`, use `--file` to place
the input among the options, or pipe UTF-8 text through standard input.
The map uses `[start, end)` ranges in Unicode code points. Use the same
text representation when looking up a range. Add `--analysis-profile
canonical-lf/v1` to reproduce LF-normalized input. The map contains
the hash and offsets so a recipient with the source can inspect it locally.
In JavaScript, build `Array.from(text)` once and slice that array with
each range to select the original code points.
The named validator checks range order and bounds against the character count.
The Python API is `textforensics.sentence_boundaries.build_sentence_boundary_map`.
[Python offset and matching example](PYTHON_API.md#compare-sentence-ranges-in-one-representation)

Choose a destination distinct from the input when using `--output` with
`localize`. For `localize diff`, the destination must differ from both
inputs. TextForensics resolves relative paths and symbolic links before
checking the destination.
[Python path resolution](https://docs.python.org/3/library/pathlib.html#pathlib.Path.resolve)

## Interpreting localized anomalies

`localize anomalies` compares word entropy, sentence-length variation
and type-token ratio across chunks of the submitted document. The
default JSON list contains only flagged chunks, including their text.
Use `--include-reference` to see why the list is empty or to inspect the
means, population standard deviations and number of chunks. In Python,
`textforensics.localize.assess_segment_anomalies` returns the same object.

```bash
textforensics localize anomalies draft.txt --include-reference -o deviations.json
textforensics schema validate deviations.json --type segment-anomaly-assessment
```

| Reference status | Interpretation |
|---|---|
| `insufficient_segments` | All sentences fall in one chunk. There is no second chunk for comparison. |
| `constant_features` | All three measured features have zero variation across chunks. |
| `threshold_unreachable` | There is variation, but the segment count places the cutoff above the largest possible absolute z-score. |
| `assessed` | The reference varies and the cutoff is attainable. An empty list means no chunk met it. |

With four chunks the upper bound is about 1.732. Five chunks can reach
the default cutoff of 2.0. Use `--sentences N` to specify the chunk size.
The Python localization functions require a positive integer group size;
only anomaly assessment accepts `None` for automatic grouping. The cutoff
must be a finite, non-Boolean number at least zero. The MCP
`localize_text_patterns` tool also requires an integer group size of at
least one, without Boolean, string, or floating-point coercion.
At one sentence per chunk the within-chunk sentence-length variation is
always zero. The comparison uses unrounded values and includes equality.
A threshold of zero returns every chunk, even in a constant reference.
These measurements describe stylistic variation within this document.
Authorship localization requires evaluation against independently labeled
spans. [Statistical basis](RESEARCH.md#within-document-localization)

## Working with a detector capability ledger

The five `capability` commands use `capability_ledger.json` in the
current directory. Pass `--ledger PATH` on any of them to select a
specific file. A registration writes one JSON receipt to standard
output. Confirmation, migration notices and warnings go to standard
error. Read the receipt's `effective` and `issues` fields to see whether
the recorded claim satisfies the evidence rules.

```bash
textforensics capability register local/example language_coverage.en readable notes.md
textforensics capability list --detector local/example
textforensics capability export -o copy.json
```

Earlier installations looked next to the Python installation or at the
source root. If the project has no default ledger yet, the CLI can read
that earlier location and prints its path. The first registration copies
those claims into the project's ledger with the new entry. To start an
independent ledger, pass an explicit new path. Readers support the v1
format and earlier unversioned claim maps. A registration checks the
document type, locks the file through the read and update, and publishes
the result by atomic replacement. Other local CLI registrations take the
same lock, including when a symlink points at the selected ledger.

## 1. Monitoring

### 1.1 Detector Health

**What to monitor:**
- All detectors load without errors
- Plugin health status for each registered detector
- Execution time trends (baseline for alerting)

**How to check:**
```bash
textforensics detectors --health
```

```python
from textforensics import list_detector_health

for status in list_detector_health():
    print(f"{status['entry_point']}: {status['status']} ({status.get('detector_id', '?')})")
```

**Alerting thresholds:**
- **Critical**: Any built-in detector fails to load
- **Warning**: Plugin detector fails to load (non-blocking; the core continues)
- **Info**: New plugin available via entry point

### 1.2 Calibration Drift

**What to monitor:**
- Calibration artifact validity dates
- Score distribution shifts across drift snapshots
- Human false-positive rate trends
- Verdict flip rates between snapshots

The installed CLI includes a probe corpus for taking and comparing snapshots.

```bash
textforensics drift snapshot -o baseline.json
textforensics drift snapshot -o current.json
textforensics drift compare baseline.json current.json
```

Use `textforensics drift report baseline.json current.json --rich` for a terminal
summary of detector status, paired probes, findings, and limitations. Install
`textforensics[cli-rich]` to enable it. Add `-o report.json` to save the complete
report as JSON.

Read paired sample counts against the full probe corpus. The per-detector
`probe_coverage` field records observations and failure events for each
snapshot. A stable comparison describes the paired observations, and a
failure count includes every event recorded for that detector.

For a custom corpus, pass the same `--corpus` file when taking and comparing
both snapshots. A corpus mismatch or a comparison with no shared detector
exits with code 2 and still emits the diagnostic report.

```bash
textforensics drift compare baseline.json current.json --corpus data/probe_corpus.json
```

The Python API can compare the baseline and current snapshots created with
the bundled corpus.

```python
from importlib.resources import as_file, files

from textforensics import DriftObservatory

corpus = files("textforensics").joinpath("data", "drift_corpus.json")
with as_file(corpus) as corpus_path:
    obs = DriftObservatory(corpus_path=corpus_path)
obs.load_snapshots("baseline.json")
obs.load_snapshots("current.json", replace=False)
report = obs.compare_snapshots(obs.snapshots[-2], obs.snapshots[-1])

# Check for drift
if report["overall"]["status"] == "drift_detected":
    print(f"DRIFT: {report['overall']['detectors_with_drift']} detector(s) drifted")
```

Use `obs.save_snapshots("snapshots.json")` to save both snapshots in one store.

Paired score statistics require a common native score definition, direction,
and range. If those declarations differ, the score distribution has status
`incompatible_score_contract`. Verdict flips are still evaluated on the
paired observations, and a changed score definition can trigger a configuration
alert.

**Alerting thresholds:**
- **Critical**: Human FPR increased by ≥ 5 percentage points
- **Critical**: A detector reports `behavioral_drift_detected` with `drift_claim_allowed`
- **Warning**: Score distribution shift above threshold
- **Warning**: Calibration artifact changed without version explanation
- **Warning**: Provider version metadata missing or changed

### 1.3 Benchmark Status

**What to monitor:**
- Benchmark evaluation results vs. quality gates
- Dataset fingerprint stability (no silent contamination)
- Calibration-evaluation disjointness

Supply separate calibration and evaluation JSONL files with `text` and `label`
fields. Use `human` or `ai` labels and share a `source_document_id` across
samples derived from the same document. The benchmark checks sample and
source-group overlap and records `held_out_evaluation` when disjointness is
verified. Save each run to a fresh output path and use `verify` to recompute its
metrics from the recorded counts.

```bash
textforensics benchmark artifacts/benchmark/raid_en_evaluation.jsonl \
  --calibration-dataset artifacts/benchmark/raid_en_calibration.jsonl \
  > artifacts/benchmark/raid_en_evaluation_result.json
textforensics verify --benchmark artifacts/benchmark/raid_en_evaluation_result.json
```

Save the evaluation dataset fingerprint when recording the run inputs.

```bash
textforensics fingerprint artifacts/benchmark/raid_en_evaluation.jsonl \
  --name raid_en --split evaluation -o artifacts/benchmark/raid_en_fingerprint.json
```

Later, check the dataset against the saved fingerprint.

```python
from textforensics import load_fingerprint, verify_fingerprint

fingerprint = load_fingerprint("artifacts/benchmark/raid_en_fingerprint.json")
report = verify_fingerprint("artifacts/benchmark/raid_en_evaluation.jsonl", fingerprint)
if not report["valid"]:
    raise SystemExit(report["errors"])
```

**Alerting thresholds:**
- **Critical**: Contamination detected between calibration and evaluation sets
- **Critical**: Benchmark metrics fall below quality gate thresholds
- **Warning**: Dataset fingerprint mismatch (data was modified)

### 1.4 Health Check Endpoints

For server deployments:

| Endpoint | Purpose | What it checks |
|---|---|---|
| `GET /healthz` | Liveness | Process is responding |
| `GET /readyz` | Readiness | Application initialization is complete |

These endpoints **do not** analyze text or exercise remote detectors.

---

## 2. Backup

TextForensics is stateless for analysis. No database is required. Backup user-chosen artifact locations:

### 2.1 Critical Artifacts

| Artifact | Location | Backup Frequency | Retention |
|---|---|---|---|
| Calibration artifacts | `artifacts/calibration/` | Every change | Keep all versions |
| Benchmark results | `artifacts/benchmark/` | Every run | Keep all versions |
| Drift snapshots | `artifacts/drift/` | Every snapshot | Keep all versions |
| Capability ledger | Configured path | Every change | Keep current + previous |
| Provenance ledgers | User-specified | Continuous | Keep all versions |
| Case files | User-specified | On creation | Per organizational policy |

### 2.2 Backup Strategy

**Files to preserve:**
```
artifacts/
├── calibration/
│   ├── en_builtin_heuristic_v0_1_0.json       # Threshold artifacts
│   └── en_builtin_heuristic_v0_2_0.json       # New version replaces, old stays
├── benchmark/
│   ├── raid_en_calibration.jsonl               # Calibration data
│   ├── raid_en_evaluation.jsonl               # Evaluation data
│   ├── raid_en_fingerprint.json               # Dataset fingerprints
│   └── raid_en_evaluation_result.json         # Evaluation results
├── drift/
│   ├── probe_corpus.json                       # Immutable probe corpus
│   ├── snapshots.json                          # Snapshot store
│   └── reports/                                # Comparison reports
└── case-files/
    └── case_*.json                              # Sealed case files
```

**Integrity:**
- Threshold-selection artifacts contain a `calibration_record_hash`
- Case files contain `case_sha256` for integrity verification
- Dataset fingerprints hash sample-level content
- Provenance ledgers use chained hashes

**Verify backup integrity:**
```bash
# Verify a case file
python -c "
from textforensics import verify_case_file_path
result = verify_case_file_path('artifacts/case-files/case_20261102.json')
print('Valid:', result['valid'], 'Errors:', result['errors'])
"

# Verify the hash of a threshold-selection artifact
python - <<'PY'
import hashlib
import json

from textforensics.calibration import load_threshold_artifact

artifact = load_threshold_artifact("artifacts/calibration/en_builtin_heuristic_v0_1_0.json")
expected_hash = artifact.pop("calibration_record_hash")
canonical = json.dumps(
    artifact, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False
)
actual_hash = hashlib.sha256(canonical.encode("utf-8")).hexdigest()
if actual_hash != expected_hash:
    raise SystemExit("Calibration record hash mismatch.")
print("Dataset hash:", artifact["calibration_dataset_hash"])
print("Verified record hash:", actual_hash)
PY
```

---

## 3. Recovery

### 3.1 Restore from Backup

**Calibration artifacts:**
```bash
# Restore calibration artifact from backup
cp backup/artifacts/calibration/en_builtin_heuristic_v0_1_0.json \
   artifacts/calibration/

# Read the restored threshold and calibration FPR
python -c "
from textforensics.calibration import load_threshold_artifact
artifact = load_threshold_artifact('artifacts/calibration/en_builtin_heuristic_v0_1_0.json')
print('Threshold:', artifact['threshold'])
print('FPR:', artifact['observed_false_positive_rate'])
"
```

After restoring, verify the record hash using the backup integrity check above.

**Provenance ledger:**
```bash
# Verify ledger chain integrity after restore
python -c "
from textforensics.ledger import verify_ledger
result = verify_ledger('data/provenance/ledger.jsonl')
print('Valid:', result['valid'], 'Records:', result['records'])
if result['errors']:
    for err in result['errors']:
        print(f'  Error: {err}')
"
```

**Drift snapshots:**

Load the saved store with the same corpus used to take the snapshots. This
example uses a backed-up custom corpus. For snapshots from the bundled corpus,
load the resource as shown in the monitoring example.

```bash
# Restore and verify drift snapshots
python -c "
from textforensics import DriftObservatory

obs = DriftObservatory(corpus_path='artifacts/drift/probe_corpus.json')
obs.load_snapshots('artifacts/drift/snapshots.json')
print(f'Loaded {len(obs.snapshots)} snapshots')
print(f'Corpus hash: {obs.corpus_sha256}')
"
```

### 3.2 Calibration Replay

Use separate, source-disjoint JSONL datasets for threshold selection and
held-out evaluation. Select a cutoff at the declared target FPR, write
the measurement, and reproduce both records from the original files.

```bash
mkdir -p artifacts/calibration
textforensics select-threshold data/calibration/en.jsonl --target-fpr 0.01 --result-version 2 \
  -o artifacts/calibration/en_builtin_heuristic_v0_1_0.json

textforensics evaluate-threshold data/evaluation/en.jsonl \
  --selection artifacts/calibration/en_builtin_heuristic_v0_1_0.json \
  --fit-dataset data/calibration/en.jsonl \
  -o artifacts/calibration/held-out-evaluation.json

textforensics verify \
  --calibration artifacts/calibration/en_builtin_heuristic_v0_1_0.json \
  --threshold-fit data/calibration/en.jsonl \
  --benchmark artifacts/calibration/held-out-evaluation.json \
  --threshold-split data/calibration/en.jsonl data/evaluation/en.jsonl
```

Check `overall_valid`, `calibration.fit_observations`, and
`benchmark.threshold_observations`. The latter two fields read
`reproduced` after a successful replay. The report also records
`benchmark.threshold_selection=matched` when the scorer, fit fingerprint,
and cutoff agree. An evaluation with zero human rows reports a `null`
false-positive rate.

In Python, `run_calibration_evaluation` returns the selection, evaluation,
and split validation. Use the same target and choose v2 serialization
for both artifacts.

```python
from textforensics.calibration import run_calibration_evaluation

result = run_calibration_evaluation(
    calibration_path="data/calibration/en.jsonl",
    evaluation_path="data/evaluation/en.jsonl",
    target_fpr=0.01,
    selection_version=2,
    result_version=2,
)

print("Threshold:", result["calibration_result"]["threshold"])
print("Held-out FPR:", result["evaluation_result"]["false_positive_rate"])
```

[Calibration artifact and evaluation formats](CALIBRATION.md#4-artifact-format) · [Threshold artifact schema validation](CALIBRATION.md#44-schema-catalog)

### 3.3 Audit Anchor Recovery

When a case file's provenance chain is broken:
1. Locate the last valid ledger entry before the break
2. Create a new ledger starting from that point
3. Re-snapshotted any files affected by the break
4. Document the recovery in the case file limitations

---

## 4. Incident Response

### 4.1 Detector Failure

**Symptoms:**
- `DetectorFailure` in forensic bundle `detector_failures` list
- Plugin health status shows `error`
- Consensus degrades due to missing family

**Response:**
1. Check detector health: `textforensics detectors --health`
2. Review failure details — note that raw exception text is stripped
3. If built-in detector fails: **immediate investigation required**
4. If plugin detector fails: note in bundle limitations; continue with remaining detectors
5. File bug report with detector ID, version, and family

**Prevention:**
- Pin detector dependency versions
- Monitor for upstream provider changes
- Keep drift snapshots for version comparison

### 4.2 Calibration Drift

**Symptoms:**
- Drift report shows `calibration_drift` with `significant: true`
- Human FPR increased between snapshots
- Score distribution shifted above threshold

**Response:**
1. Identify which detector(s) drifted:
   ```python
   report = obs.compare_snapshots(baseline, current)
   for detector in report["detectors"]:
       if detector["drift_detected"]:
           print(f"{detector['detector_id']}: {detector['findings']}")
   ```
2. Determine trigger:
   - Detector version change? → Revalidate calibration
   - Provider version change? → Check for upstream model update
   - No version change? → Investigate data distribution change
3. Revalidate calibration:
   ```python
   from textforensics.calibration import run_calibration_evaluation

   result = run_calibration_evaluation(cal_path, eval_path, target_fpr=0.01)
   ```
4. If calibration revalidation passes: update artifact, archive old
5. If calibration revalidation fails: **stop using this detector** until root cause is found
6. Update capability ledger with new evidence

### 4.3 Benchmark Failure

**Symptoms:**
- Benchmark metrics below quality gate thresholds
- Contamination detected between calibration and evaluation sets
- Dataset fingerprint mismatch

**Response:**
1. **Do not publish or use results from a contaminated benchmark**
2. Identify the contamination source:
   ```python
   from textforensics import prove_disjointness

   proof = prove_disjointness(cal_path, eval_path)
   if proof.status == "contaminated":
       print("Shared samples", proof.overlap_count)
       print("Shared source groups", proof.group_overlap_count)
   elif proof.status == "unknown":
       print("Separation could not be established", proof.errors)
   ```
3. Recreate disjoint datasets from authoritative source
4. Re-run calibration and evaluation with fresh data
5. Update dataset fingerprints
6. Investigate how contamination occurred

### 4.4 Case File Integrity Violation

**Symptoms:**
- `verify_case_file` returns `valid: false`
- `case_hash_mismatch` error
- `raw_text_policy_violation` error

**Response:**
1. **Do not distribute compromised case files**
2. If hash mismatch: case file was modified after sealing; re-create from source forensic bundle
3. If raw text violation: raw text was inadvertently included; re-create with `raw_text_included=false`
4. If schema mismatch: case file was created by incompatible version; re-create with current version
5. Document the violation in incident log

---

## 5. Escalation Guidelines

### 5.1 Severity Levels

| Severity | Criteria | Response Time |
|---|---|---|
| **P0: Critical** | Built-in detector not loading; contamination detected; human FPR spike >5% | Immediate |
| **P1: High** | Plugin detector failure affecting consensus; calibration drift detected; benchmark below gates | Within 4 hours |
| **P2: Medium** | Single plugin failure (non-blocking); drift warning without claim; FPR increase <5% | Within 24 hours |
| **P3: Low** | Documentation inconsistency; non-functional test failure; cosmetic issue | Next sprint |

### 5.2 Escalation Path

```
P0: Alert maintainers immediately
     ├── If calibration contamination: halt all production use of affected detector
     ├── If built-in detector failure: fall back to raw feature analysis with clear warnings
     └── If human FPR spike: disable affected detector until revalidated

P1: Create issue with reproduction steps
     ├── Investigate root cause within 4 hours
     ├── Update Trust Map to reflect reduced confidence
     └── If no fix within 24 hours, escalate to P0

P2: Create issue with standard triage
     ├── Assess impact on current analysis output
     ├── Add appropriate warnings to affected bundles
     └── Schedule fix in next release cycle

P3: Add to backlog
     └── No user impact; fix in regular development cadence
```

### 5.3 Emergency Stop

TextForensics has an emergency stop mechanism (`emergency_stop.py`). When activated:
- All analysis calls return immediately with an error
- No text is processed
- The stop must be cleared before analysis resumes

**When to use:**
- Active contamination of calibration data
- Known unsafe detector behavior detected
- Regulatory requirement to halt analysis

**How to clear:**
```python
from textforensics.emergency_stop import clear_emergency_stop

clear_emergency_stop()
```

---

## 6. Deployment Model

TextForensics is **stateless** for analysis calls. No database, message broker, or shared state is required.

### 6.1 Scaling

- **Horizontal**: Standard process/container replicas behind a load balancer
- **GPU**: Isolate GPU-backed detector adapters; limit concurrency to accelerator memory
- **Concurrency**: Do not share mutable detector objects across threads unless thread-safety is documented

### 6.2 Network Safety

- Default: binds to `127.0.0.1` (loopback)
- Remote: requires `--allow-remote` flag or `TEXTFORENSICS_ALLOW_REMOTE=1`
- No telemetry
- No raw text in access logs (access logs disabled by default)
- Input size limit: 2,000,000 UTF-8 bytes (configurable via `TEXTFORENSICS_MAX_INPUT_BYTES`)

### 6.3 Filesystem

- Container supports read-only root filesystem
- Writable paths only needed for: provenance ledgers, calibration artifacts, case files, drift snapshots
- API-only deployments need no persistent application data directory

### 6.4 Upgrade Policy

Before upgrading:
1. Read `CHANGELOG.md` for breaking changes
2. Check schema version changes
3. Rebuild/reinstall the package
4. Run `textforensics --version`
5. Check `/healthz`
6. **Revalidate calibration when detector/model/provider versions changed**
