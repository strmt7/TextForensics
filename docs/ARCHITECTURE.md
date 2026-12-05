# Architecture — TextForensics

> Living document. Last major update: 2026-12-04.
> See [AGENTS.md](https://github.com/strmt7/TextForensics/blob/main/AGENTS.md) for the non-negotiable development contract.

---

## December 2026 architecture review

The strongest product boundary is the assessment that links detector
observations to applicable, reproducible evidence. A caller submits text
and optionally declares an analysis-input profile. Detector execution
produces native observations and failures. The evidence layer matches
the instrument, operating point and input conditions to qualified
records. The report presents the resulting Trust Map, disagreement and
limitations. Case export carries the evidence and replay metadata across
installations. [Research findings](RESEARCH.md#findings-from-the-december-2026-review) · [Current handoff](CPU_RELEASE_HANDOFF.md)

Service deployments share a local evidence configuration with case replay.
The operator supplies the registry, artifact directory, policy and any
fit/evaluation pairs. HTTP, browser and MCP clients supply the text and
its known conditions. The service computes split proofs when it loads
the configuration and rechecks the measurement bytes for each report.
The case records the policy, assessment instant and proof digest. A holder
with the same inputs can reproduce its Trust Map on another installation.
[Configuration and replay](OPERATIONS.md#configuring-evidence-for-a-service)

At `ac02479` the source census parsed, tokenized and compiled all 389
tracked Python files (271,325 lines). These include 64 package files
(59,959 lines), 53 engineering scripts (37,417), 270 test files (173,549),
the build entry point (392) and the documentation configuration (8).
All 110 JSON files, the JSONL fixture, seven TOML files, 25 YAML files,
six JavaScript files and the browser template passed their syntax checks.
The installed browser tests exercised the template and stylesheet at
desktop and mobile widths. The census covers file structure. Runtime
and compatibility checks exercise particular paths through those files.
[Source checkpoint](https://github.com/strmt7/TextForensics/commit/ac024792c8333ac26b2c37f90fd61d5f491c562e)

The census at `35e27f6` tokenized and compiled 394 tracked Python files
with 272,530 lines. It also checked 114 JSON files, one JSONL file, seven
TOML files, 25 YAML files, six JavaScript files and the browser template.
Compilation emitted two existing warnings from test fixtures that
deliberately compare string literal identity.
[Native validation checkpoint](https://github.com/strmt7/TextForensics/commit/35e27f673b89df5e4c8919cf0b428e66f7e0313a)

At `9ca94b8`, the source census covered 398 Python files and 273,059
lines. The sentence boundary module supplies ranges to the mixed-origin
report and the standalone inspection command.
[Boundary map code revision](https://github.com/strmt7/TextForensics/commit/9ca94b8b5e58a25175b52a60a58fa518b44fb870)

The package import inventory resolves Python imports in tracked source.
Module and class scope include conditional imports. The full graph also
includes function-local imports. Module and class scope are acyclic in
each recorded revision.

| Source checkpoint | Modules | Module and class scope edges | All static edges | Modules in largest mutually reachable group |
|---|---:|---:|---:|---:|
| `35e27f6` | 65 | 180 | 227 | 11 |
| `9ca94b8` | 66 | 184 | 231 | 11 |
| `dda6788` | 74 | 215 | 274 | 20 |
| Portable provenance validation update | 74 | 213 | 272 | 19 |
| `23f92e6` | 75 | 217 | 277 | 19 |
| `ca86246` | 75 | 218 | 278 | 19 |
| `e83d9cb` | 75 | 219 | 279 | 19 |
| `b17edfe` | 75 | 219 | 279 | 19 |
| `e722b7e` | 75 | 219 | 279 | 19 |

The schema catalog owns nested validation for portable provenance.
Composition uses the catalog and the shared evidence digest encoding.
Report validation resolves registered Git and DOCX schema versions from
the catalog. The two importers continue to own their artifact formats
and documented observation limits.
[Portable process report](OPERATIONS.md#assembling-a-portable-process-provenance-report)

The CLI parser spans 1,145 lines, the web app factory spans 884,
and CLI dispatch spans 598. These functions own substantial
user-facing contracts. Keep command inputs,
outputs and exit codes covered when extracting behavior from them.

The clean CPython 3.12.3 coverage run at `ac02479` passed 7,533 tests
and 8,692 subtests with five skips. Parent-process coverage exercised
21,440 of 24,170 package statements (88.71%) and 8,193 of 9,866 branches
(83.04%). The CLI covered 1,130 of 1,308 statements, the report builder
312 of 320, and the in-process verifier 593 of 608. The standalone
verifier executes in subprocesses outside this measurement.
[CPU verification and limitations](CPU_RELEASE_HANDOFF.md#current-cpu-result-and-next-implementation-steps)

| Area | Finding and next implementation check |
|---|---|
| Scoring and metrics | Threshold evaluation and benchmarking share the writer for explicit rates. Native verdicts count decisions, abstentions and failures by reference class. The verifier recomputes their rates and can repeat a held-out split check from the two original files. The OpAI-Bench pilot exercises the path on 128 paired evaluation sources. [Calibration](CALIBRATION.md#opai-bench-endpoint-pilot) |
| Process provenance | Local revision importers observe saved artifacts and emit standalone JSON. The portable report embeds those exports and binds their values to digests. Reviewers interpret declared dates and other source metadata separately from detector observations. [Process evidence roadmap](IMPLEMENTATION_PLAN.md#p9--provenance-importers) · [W3C PROV data model](https://www.w3.org/TR/prov-dm/) |
| Reports and evidence | `build_forensic_bundle` already receives detectors, conditions and a registry. Treat the assessment date, exact evidence provenance, and operating point as explicit report inputs that can be replayed. Keep the primary and independent applicability computations testable. [Handoff on evidence context](CPU_RELEASE_HANDOFF.md#3-share-a-verified-evidence-context-across-report-interfaces) |
| Input conditions | Extraction version 2 guards lexical cues with Unicode word boundaries. Replay loads the archived condition fields and extraction version. The next fixtures cover Unicode sentence segmentation and jointly applicable language, length, genre and editing conditions. [Condition extraction](../src/textforensics/conditions.py) |
| Cases and replay | `canonical-lf/v1` aligns analysis input across transports. JSON and ZIP share detector resolution and evidence replay. V3 Trust Maps bind their registry, assessed detector, false-positive ceiling and optional normalized probe summary. The replay result identifies which observations and states were compared. [Case replay](OPERATIONS.md#case-replay) |
| Browser and transports | The browser app owns local session and history memory. A multi-instance deployment needs explicit state ownership. Keep report assembly and observation reuse in the core. Exercise the same fixture through CLI, HTTP, MCP and streaming, then measure compatibility and latency. [Browser workspace](INSTALLATION.md#using-the-browser-workspace) |
| Drift and availability | Verify the three frozen inputs before scoring. The preflight, preview, and saved run identify the cohort by its fingerprint. Keep paired coverage visible, use scheduled subsets for routine checks, and retain full longitudinal data for qualification. [Observatory preflight](OBSERVATORY.md#prepare-a-frozen-probe-corpus) |
| Release engineering | Keep installed artifact checks, proof revalidation and independent builds together. Evaluate the current handoff on the exact candidate before the owner makes a publication decision. [Quality gates](QUALITY_GATES.md) · [Release procedure](RELEASE.md) |

During further refactoring, extract pieces of the large CLI dispatch and
browser app factory by operation. Preserve their current entry points and
error contracts. Start with command- and transport-level parity tests,
follow with an installed smoke run, and compare the affected workloads on
the same runner. The standalone verifier has an independent implementation
and a dedicated compatibility test surface.

The saved-run comparator assembles and checks matched cohorts in
`paired_probe`. It delegates grouped permutation calculations to
`paired_shift`. The CLI computes the run-file digests and writes the
aggregate diagnostic, which can be reproduced from two stored runs and
the frozen manifest. The named validator checks the packaged shape and
checks arithmetic using the recorded counts and settings.
`drift paired-verify` checks the three recorded input digests and then
repeats the comparison with the saved slice family and assignment
settings. The run lifecycle applies the existing alert rule. The source graph at
`9854993` has no module- or class-scope import cycles across 69 modules
and 198 internal edges.
[Saved-run diagnostic](OBSERVATORY.md#compare-paired-scores-from-saved-runs) · [Graph checkpoint](https://github.com/strmt7/TextForensics/commit/98549939e1f03c72f534d208b649341a7dbddaa4)

Capability operations now have a separate dispatcher, which reduces
`_run` from 705 to 569 lines. Reads and registrations share one ledger
loader. A registration takes the local file lock before reading and
holds it through atomic replacement. This gives another local writer
the latest claim set when it acquires the lock. An installed package
can also adopt its earlier ledger into the working directory.
[Capability ledger operation](OPERATIONS.md#working-with-a-detector-capability-ledger)

Start the next detailed review with the CLI's mixed-origin and Trust Map
outcome paths, followed by declared-condition validation, applicability
record construction, and source-group proof replay. Capture the CLI
output and exit codes for the success, withheld, and unavailable cases
before extracting dispatch functions. Measure standalone verifier
paths in a separate process test so the measurement includes that
execution model. Use recorded v1 and v2 artifacts as compatibility
controls.

## 1. Component Map

| Layer | Responsibility | Main modules |
| --- | --- | --- |
| Input | Prepare the text representation, extract features and record known operating conditions. | `analysis_input`, `features`, `conditions` |
| Observation | Run versioned adapters, validate observations and collect categorical family votes and benign-variant measurements. | `detectors`, `engine`, `consensus`, `report` |
| Evaluation | Bind a dataset or split to reproducible measurements and match eligible records to the current input. | `datasets`, `benchmark`, `calibration`, `evidence`, `validation`, `trust` |
| Artifact validation | Read the installed schema catalog, validate payload versions and structure, and check supported artifact invariants. | `schema`, `result_codec`, artifact-specific modules |
| Review | Join observations, applicability and limitations in a forensic bundle. On request, analyze score sensitivity or inspect boundaries. | `report`, `explain`, `semantic`, `mixed_origin`, `sentence_boundaries` |
| Longitudinal monitoring | Compare paired snapshots and track versioned probe runs. | `observatory`, `probe_runs`, `probe_metrics` |
| Runtime diagnostics | Sample host readiness and application measurements for local monitoring. | `diagnostics` |
| Detector operations | Track adapter discovery status and observations from individual detector calls. | `detectors`, `observatory` |
| Case portability | Export the report and its replay context, and check JSON or archives on another installation. | `casefile`, `bundle`, `verify` |
| Interfaces | Connect Python, command-line, HTTP, MCP and browser workflows to the same analysis and evidence layers. | `cli`, `api`, `mcp_tools`, `mcp_server`, `web_ui` |

### 1.1 Detectors (`src/textforensics/detectors.py`)

The **TFDP/2 (TextForensics Detector Protocol v2)** defines a strict contract between the core and any detector adapter. TFDP/1 predictions remain accepted and are normalized to TFDP/2 (see `SPEC.md`).

**Key types:**
- `DetectorPrediction` — the canonical output. Contains raw/native score, verdict (`ai_like`, `human_like`, `abstain`), optional `calibrated_ai_probability` (only with `calibration_id`), detector identity, supported languages, minimum words, evidence, and warnings.
- `DetectorFailure` — structured failure record. Raw exception text is stripped to prevent source-text leakage.
- `DetectorContractError` — raised when an adapter violates the protocol.
- `Detector` (Protocol) — requires `detector_id`, `detector_version`, `detector_family`, and `detect(text) -> DetectorPrediction`.
- `DetectorRegistry` — discovered builtins + plugins via `textforensics.detectors` entry point group.

`BuiltinHeuristicDetector` is a local stylometric baseline. The adapter,
drift command, and calibration binding share the engine's detector
identity. The adapter declares English and an 80-word minimum for
applicability. The engine can still produce native diagnostics for
shorter inputs and the report assesses evidence coverage in the Trust
Map. Diagnostic reliability is uncalibrated.

**Validation chain on every prediction:**
1. Schema version check
2. Required identity fields
3. Score finiteness
4. Verdict in allowed set
5. Calibrated probability ↔ calibration_id co-dependency
6. Source-text echo prevention (forbidden evidence key names, content-length checks)

### 1.2 Analyzers & Feature Extraction (`src/textforensics/analyzers.py`, `features.py`)

**Feature extraction** (`features.py`):
- `extract_features(text) -> dict` measures counts, punctuation, lexical
  diversity, and other structural metrics. Tokens collected per sentence
  also supply the document-level word and vocabulary features. Paragraph
  lengths and lowercase sentence prefixes follow their own feature rules.

**Built-in analyzers** (`analyzers.py`):
- Run against the feature vector from `extract_features`.
- Each analyzer returns `AnalyzerResult` with `name`, `score`, and `reliability`.
- The engine combines these into a weighted aggregate score and measures inter-analyzer disagreement.

### 1.3 Trust Map (`src/textforensics/trust.py`)

The Trust Map assesses evidence coverage across ten dimensions for the
current v2 and v3 workflows. It includes language, length, genre, editing,
generator and human population, held-out human false-positive evidence,
version stability, detector diversity, and benign stability.

- `assess_trust_map` builds v2 from prepared input conditions, observations,
  optional evidence registry records, and any supplied verification.
- `derive_trust_map` in `validation.py` builds v3 against a validation
  registry for an exact detector version, with optional longitudinal data.
- `trust_map_from_capability_ledger` builds the legacy v1 view for earlier
  capability-ledger records.

Each supported dimension cites the applicable evidence or live measurement.
The state and reason reflect missing, stale, or out-of-scope evidence when
it affects the assessment. [Coverage states and evidence requirements](TRUST_MODEL.md)

### 1.4 Consensus (`src/textforensics/consensus.py`)

Family-balanced categorical consensus that does **not** fuse probabilities.

**Process:**
1. Group predictions by `detector_family`
2. Within each family, compute majority verdict (abstain if all abstained or tied)
3. Across families, compute majority vote → `ai_like`, `human_like`, or `abstain`
4. Family agreement = fraction of voting families in majority
5. A top-level calibrated probability requires a finite, non-Boolean
   numeric `ensemble_probability` in [0, 1] and its nonblank
   `ensemble_calibration_id`

**Key invariants:**
- Detector-local calibrated probabilities are never averaged
- Fewer than 2 voting families → `abstain`
- Equal AI/human families → `abstain`
- Agreement inputs are ordered sequences of textual verdicts or missing
  values; the pipe separator in confusion keys is reserved.
- Invalid probability or agreement observations are rejected before
  aggregation, without moving thresholds or qualifying new evidence.

### 1.5 Calibration (`src/textforensics/calibration.py`, `benchmark.py`)

`select_threshold` fits a cutoff on the fit split at a declared human
false-positive target. `prove_disjointness` checks both row identity and
transitively linked source groups. `evaluate_threshold` applies the
fixed cutoff and reports measured outcomes. Held-out results require a
verified sample-and-source proof bound to the scored cohort and a score for
every evaluation row. `run_calibration_evaluation` composes those operations
and returns their separate records.

Probability calibration has its own fit, validation and provenance. The
threshold result supplies an operating point for the detector's native score.
[Measurement and probability calibration](CALIBRATION.md) · [Executable Python workflow](PYTHON_API.md#check-a-dataset-before-measuring-an-operating-point)

Native categorical qualification starts with a paired verdict benchmark.
It checks the source-group split, human false-positive rate, AI recall,
and decision coverage for both classes against a predeclared family
budget. The packaged assessment schema checks structural constraints.
The named validator also checks the count totals, rates, and decisions.
A reviewer can replay the saved assessment with the original
benchmark, split files, and recorded observation check.
[Native assessment and replay](CALIBRATION.md#checking-a-predeclared-operating-point)

### 1.6 Provenance (`src/textforensics/ledger.py`)

Tamper-evident local draft ledger:
- JSONL format with chained `record_sha256` → `previous_record_sha256`
- File-level snapshots: hash, size, name, timestamp
- Cross-process lock serialization (Windows `msvcrt.locking`, POSIX `fcntl.flock`)
- Verification: `_verify_ledger_unlocked` checks chain integrity

### 1.7 Case File (`src/textforensics/casefile.py`)

Portable, reproducible audit artifact (schema
`textforensics.case-file/v4`; v1–v3 still verify):
- Wraps a forensic bundle with tool version and integrity seal
- `seal_case_file(bundle)` → adds schema, version, `case_sha256`,
  plus the v3/v4 sections: `input` (content hash only, no raw text),
  `detector_observations`, `validation_refs` (into the U1 validation
  registry), `limitations` (plain language, counterfactuals), `process`
  (the D1–D10 appeal checklist, "template, not legal advice"),
  `custody` (hash-chained entries), `seal`, and `gaps` (every absent
  item declared with a reason)
- v4 adds a per-observation determinism declaration
  (`determinism` / `determinism_reason` on `detector_observations`
  items, required on `kind: "observed"` items): the value the
  analysis recorded in the bundle's `detector_results`, or an
  explicit seal-time override (`seal_case_file(..., determinism={...},
  determinism_reasons={...})`, CLI `case export --determinism
  <detector_id>:<value>`), or `"unknown"` when neither exists. An
  override is recorded in the sealed bundle copy as well as the
  observations, so verification rebuilds exactly what was sealed.
  The builtin heuristic detector declares `deterministic`; the
  Ollama adapter declares `non_deterministic` (sampling).
- `verify_case_file(payload, public_key=None)` → validates structure,
  hash, raw-text policy, v3/v4 sections, custody chain and checklist
  re-derivation; a present T2 signature is verified only when a public
  key is supplied, otherwise reported as unverified, never as a pass
- `verify_case_file_combined(payload, public_key=None)` (in `verify.py`)
  → the single entry point for case-file verification: runs BOTH the
  N-version replay (Trust Map re-derivation, detector-result checks,
  independent seal recomputation — v3 Trust Maps accepted, `stale` a
  distinct state) AND the primary-path seal check (seal, manifest,
  raw-text portability, tool identity) and requires both to pass. Used
  by `case verify`, `verify`, and the MCP `verify_case_file` tool, so
  all three give one answer. The two verifiers stay separate code
  paths — that independence is the point of N-version replay.
- Deterministic mode strips `runtime_ms` and uses fixed timestamps
- Atomic write via temp file + `os.replace`

Sealed bundle (`src/textforensics/sealed_bundle.py`, Phase 3 U2):
packs a v3/v4 case into a deterministic MPL bundle (canonical JSON,
sorted stored ZIP entries, normalised ZipInfo, archive comment
`mpl-bundle-sha256:<manifest SHA-256>`) carrying `case.json`, the
standalone stdlib-only verifier (`_standalone_verify.py`, runs
without the package installed), an optional RFC 3161 token, and an
MPL manifest (`textforensics.sealed-bundle-manifest/v1`) with a
companion seal record (manifest/bundle/archive digests, signature,
timestamp record). Three seal tiers: T1 hash (always), T2 Ed25519/DSSE
(`sealing.py`, `dsse.py` — pure stdlib, RFC 8032), T3 RFC 3161
(`timestamp.py`; free TSAs labelled non-qualified). `case verify`
exits 0/1/2 (verified / seal failed / checks could not run); replay
runs only when the seal passes and aborts on a text-hash mismatch
before any detector runs. Replay returns `replay_outcome`
(`reproduced` / `inconclusive` / `failed`): a declared
`non_deterministic` detector whose replayed output differs is
`not_reproducible` (warning `not_reproducible:<detector_id>`,
valid-but-inconclusive), and a sealed-bundle verification of such a
replay exits 2; a `deterministic` or `unknown` declaration fails
closed on a mismatch.

One bundle format, three layers (not three formats): the forensic
bundle JSON is the data; the sealed case file is its integrity
wrapper; the bundle archive (`bundle.py`: `.tar.gz`/`.zip` +
manifest) is transport for case files, and the sealed bundle
(`sealed_bundle.py`) is the MPL-conformant transport. The generic result codec writes case-file v4, forensic-bundle and
detector-result v2, and Trust Map v3 by default. It accepts all three
registered Trust Map versions while preserving their labels. Use the case
verification path for legacy case files.

### 1.8 Drift observatory

`DriftObservatory` in `observatory.py` runs and compares snapshots over
the compact `textforensics.drift-corpus/v1` input. Snapshot comparisons
report changes in detector scores, verdicts, calibration identity, and
input conditions.

`drift run` uses `probe_corpus.py` and `probe_runs.py` for the versioned
frozen corpus, holdback labels, and run history. The runner binds each
result to the corpus fingerprint and exact manifest digest. V2 corpus
metadata also records source groups and the input digests used by the
builder. The runner applies the configured score-shift, calibration,
verdict, human-FPR, and provider change rules to the measured cohort.
[Observatory operator guide](OBSERVATORY.md) · [Frozen corpus formats](probe-corpus/README.md)

### 1.9 Capability Ledger (`src/textforensics/policy.py`)

`CapabilityLedger` keeps registration history by detector and capability.
`validate_claim` reports evidence and expiry issues. An effective lookup
uses the latest registration and the as-of date. A `VALIDATED` claim needs
an `EXECUTED` reference that resolves when the ledger has an evidence
resolver. `ledger_to_trust_dimension` maps these effective claims to a
coverage state for the requested capability prefix.
[Capability-ledger example](PYTHON_API.md#inspect-registered-capability-claims)

### 1.10 Report Builder (`src/textforensics/report.py`)

`build_forensic_bundle` takes text, optional detectors, declared conditions,
and one evidence workflow. It prepares the input and resolves detector
observations. The streaming route supplies its existing predictions and
failures to this same builder. Each detector ID can have one base outcome.
`ForensicBundle.to_dict()` exports a snapshot with independent nested
values for CLI, HTTP, and Python consumers.

The builder records benign-variant measurements, categorical consensus,
the Trust Map, provenance, and limitations in a `ForensicBundle`. It uses
v2 with the evidence registry or v3 when the caller provides a validation
registry and identifies the assessed detector. The `include_legacy` option
adds the older heuristic diagnostic for migration clients.
[Python report inputs and example](PYTHON_API.md#build-a-report-and-package-a-case)

### 1.11 Reviewer diagnostics

The mixed-origin report checks which measured segment lengths have
eligible validation evidence for the input language and domain. It
evaluates the registry in one pass at one assessment time. Different
records can cover different lengths. The report carries its segments
and coverage flag even when the verdict is withheld.
The segment scorer checks the built-in numeric score scale and integer
word count before the length and direction rules. Interval overlap
and matching share a validator for disjoint integer code-point ranges,
then traverse the ordered intersections in linear time. Paired-score
diagnostics require ordered numeric pairs and group labels before
constructing score events. Invalid measurements are distinct from valid
abstentions or null results.
[Mixed-origin operations](OPERATIONS.md#locating-a-mixed-origin-reports-source-spans)

Localized score ranges, declared editing direction, and externally supplied
process provenance answer different evidentiary questions. A future study
with separate content-origin and expression-origin annotations should
preserve both labels and their source groups, and report qualification
for the measured combinations. The reviewer retains the existing
applicability and uncertainty information for the actual input.
[Mixed-origin research](RESEARCH.md#within-document-localization)

`CounterfactualExplainer` repeats a caller-supplied scorer after removing
each segment. A reviewer can inspect score changes and see which
perturbations scored, abstained, or failed. The saved report carries segment
indices, hashes, and character counts when the original sentences are
excluded. `SemanticConsistencyChecker` records English-text variation and
surfaces its support status and failed checks. These are standalone review
operations with their own outputs. [Explanation API example](PYTHON_API.md#review-a-detector-explanation)

### 1.12 Runtime diagnostics (`src/textforensics/diagnostics.py`)

Integrations supply request, error, and latency events to a rolling
collector. It retains bounded samples using a monotonic clock and
validates window changes under the collector lock. A zero-second
window disables retention; percentile requests must be finite numeric
values in [0, 100]. Invalid queries do not expire observations. The
optional diagnostics engine runs readiness checks, samples host resources,
and builds a report whose metrics and operational indicators share a
sample. Standalone metrics calls take a fresh sample and can export JSON
or Prometheus text. Detector coverage and scientific operating points
come from the evidence and calibration layers.
[Runtime diagnostics example](PYTHON_API.md#record-local-diagnostics-and-export-metrics)

For application-level monitoring, `DetectorHealthMonitor` keeps bounded
histories of latency, errors, request times, and scores. Each read produces
a report with its own state and observation history. The detector catalog
collects adapter identities and plugin-loading health in one discovery for
the CLI, HTTP and browser routes, and MCP.
[Live detector health](OBSERVATORY.md#monitor-live-detector-health) · [HTTP detector catalog](OPERATIONS.md#create-the-http-app-in-python)

The high-level result monitor writes the measurements of one invocation
with a shared timestamp, then evaluates the applicable checks and records
alerts before calling the application callback.
[Recording one result](OBSERVATORY.md#record-one-detector-result)

## 2. Data Flow

### 2.1 Primary Analysis Flow

1. A client submits text and any known conditions. The selected analysis
   profile determines the representation used for scoring and replay.
2. The report builder resolves configured adapters and collects observations
   and failures. The built-in adapter uses the feature extractor and engine.
3. Successful base observations feed benign-variant measurements and
   family-balanced categorical consensus. Predictions preserve native
   score semantics and any applicable detector-local probability.
4. The Trust Map checks the observed conditions against the supplied
   registry and the live measurements. The bundle records the detector
   versions, applicable evidence, provenance, and result limitations.
5. Interfaces present the bundle or use it to create a portable case.
   Case replay uses the recorded input representation and evidence context.

### 2.2 Calibration Flow

1. Prepare labeled fit and evaluation partitions. Verify that neither
   normalized samples nor source groups connect the two partitions.
2. Fit the operating threshold on the fit partition. Record the detector
   version, fit fingerprint, target, counts and chosen cutoff.
3. Evaluate the unchanged cutoff on the held-out partition using the recorded
   proof. Publish confusion counts and the measured rates and uncertainty
   for that cohort. Partial results require explicit diagnostic mode.
4. Register the evaluation evidence for the detector and conditions it
   actually measured. A report evaluates eligibility for the current text
   and detector version when it builds the Trust Map.

See the [calibration guide](CALIBRATION.md) for separate steps to qualify
calibrated probabilities and native verdicts.

## 3. Trust Boundaries

```
┌─────────────────────────────────────────────────────────────────┐
│  LOCAL-FIRST TRUST BOUNDARY                                     │
│                                                                  │
│  ┌───────────────────────────────────────────────────────────┐  │
│  │  TRUSTED ZONE: Local execution                             │  │
│  │  • Feature extraction (zero network)                       │  │
│  │  • Builtin heuristic detector (zero network)               │  │
│  │  • Trust Map evaluation (local data only)                  │  │
│  │  • Consensus computation (local data only)                 │  │
│  │  • Provenance ledger (local filesystem)                    │  │
│  │  • Case file creation (local filesystem)                   │  │
│  │  • Drift observatory (local probe corpus)                  │  │
│  │  • Calibration artifacts (local filesystem)                │  │
│  └───────────────────────────────────────────────────────────┘  │
│                                                                  │
│  ┌───────────────────────────────────────────────────────────┐  │
│  │  OPT-IN ZONE: Remote execution                             │  │
│  │  • Remote detector adapters (requires explicit config)     │  │
│  │  • Provider API calls (official/authorized only)           │  │
│  │  • Results treated as observations, not ground truth       │  │
│  │  • No network telemetry                                    │  │
│  │  • Server binds to loopback by default                     │  │
│  │  • --allow-remote or TEXTFORENSICS_ALLOW_REMOTE=1 required │  │
│  │    for non-loopback bind                                   │  │
│  └───────────────────────────────────────────────────────────┘  │
│                                                                  │
│  ┌───────────────────────────────────────────────────────────┐  │
│  │  EXCLUDED: Never done                                      │  │
│  │  • No raw text in logs                                     │  │
│  │  • No raw text in case files (unless explicitly opted in)  │  │
│  │  • No silent telemetry                                     │  │
│  │  • No scraping or reverse-engineering providers            │  │
│  │  • No text leakage in error messages                       │  │
│  └───────────────────────────────────────────────────────────┘  │
└─────────────────────────────────────────────────────────────────┘
```

### 3.1 Network Safety

- **Default:** Zero network activity. The CLI and all local tools work offline.
- **Server:** Binds to `127.0.0.1` by default. Non-loopback requires explicit `--allow-remote` flag.
- **Remote detectors:** Only activated when explicitly configured. Must use official/authorized APIs.
- **Error handling:** Provider errors that might echo submitted text are redacted.
- **Input limits:** Default 2,000,000 UTF-8 bytes via `TEXTFORENSICS_MAX_INPUT_BYTES`.

---

## 4. State Machines

### 4.1 Detector Lifecycle

```
                    ┌───────────────────┐
                    │   Registered      │
                    │   (in manifest)   │
                    └────────┬──────────┘
                             │
                    ┌────────▼──────────┐
                    │   Discovery       │
                    │   (entry point    │
                    │    / builtin)     │
                    └────────┬──────────┘
                             │
                  ┌──────────▼──────────┐
                  │   Health Check      │
                  │   PluginHealth      │
                  └──┬───────────────┬──┘
                     │ ok            │ error
              ┌──────▼──────┐  ┌────▼────────────┐
              │   Ready     │  │   Failed        │
              │   (loaded)  │  │   (PluginHealth │
              │             │  │    status=error)│
              └──────┬──────┘  └─────────────────┘
                     │
              ┌──────▼──────┐
              │   Executed  │
              │   .detect() │
              └──────┬──────┘
                     │
           ┌─────────▼──────────┐
           │   Validated?       │
           │   validate_        │
           │   prediction()     │
           └──┬────────────┬────┘
              │ valid      │ invalid
      ┌───────▼──────┐  ┌─▼────────────────┐
      │ Prediction   │  │ DetectorFailure   │
      │ recorded     │  │ (message stripped)│
      └──────────────┘  └───────────────────┘
```

### 4.2 Calibration Flow

For each operating point, keep the fit, evaluation and evidence registration
artifacts linked by identity and fingerprint. A fixed operating point can
carry held-out status only after split verification and complete scoring.
An explicit diagnostic result remains available when data is partial. Keep
that result's provenance and scope visible on replay.
[Calibration flow](#22-calibration-flow) · [Benchmark data preparation](BENCHMARKING.md)

A context-dependent cutoff constitutes a different decision rule. A future
evaluation would preserve its detector and calibration identities, fitted
rule configuration, independently grouped holdout, and measured inference
cost. Its measured human false-positive rate applies to that exact rule
and qualified regime.
[Decision-rule research](RESEARCH.md#operating-point-evidence)

### 4.3 Case File Creation

```
  ┌──────────────────┐
  │ Forensic Bundle  │
  │ (full report)    │
  └────────┬─────────┘
           │
  ┌────────▼───────────────────────┐
  │  _validate_portable_bundle()   │
  │  • schema = forensic-bundle/v1 or v2 │
  │  • content_sha256 valid        │
  │  • raw_text_included = false   │
  │  • no forbidden raw-text keys  │
  └────────┬───────────────────────┘
           │
  ┌────────▼───────────────────────┐
  │  seal_case_file()              │
  │  • wrap with schema, tool ver  │
  │  • compute case_sha256 seal    │
  │  • deterministic mode: strip   │
  │    runtime_ms, fix timestamp   │
  └────────┬───────────────────────┘
           │
  ┌────────▼───────────────────────┐
  │  write_case_file()             │
  │  • atomic write (temp + fsync │
  │    + os.replace)               │
  └────────┬───────────────────────┘
           │
  ┌────────▼───────────────────────┐
  │  Portable Case File            │
  │  (JSON, sealed, no raw text)   │
  └────────────────────────────────┘
```

---

## 5. Integration Points

### 5.1 CLI (`src/textforensics/cli.py`)

Primary command-line interface. Key capabilities:
- `textforensics scan` — run pattern analysis on text (stdin, file, or argument)
- `textforensics report` — create a forensic report
- `textforensics detectors --health` — check all detector health
- `textforensics bundle` — pack and inspect archive artifacts
- `textforensics case` — create/export sealed case files
- `textforensics drift` — manage drift observatory snapshots
- `textforensics benchmark` — run benchmark evaluation
- `textforensics serve` — start local HTTP server

Output formats: JSON, JSONL, and rich terminal output (when `rich` is available).

### 5.2 CLI implementation

`build_parser` defines commands, options, and help with Python's
`argparse`. The CLI entry point parses the process arguments, loads the
environment settings, and runs the selected operation. Start with
`textforensics --help`, then use the subcommand's `--help` for its
arguments and output options. [Operator commands](OPERATIONS.md)

### 5.3 API / HTTP Server (`src/textforensics/api.py`)

FastAPI-based HTTP server:
- `POST /v1/analyze` — run the pattern analysis
- `POST /v1/report` — create a forensic bundle
- `POST /v1/case` — create a sealed case file
- `GET /healthz` — liveness probe
- `GET /readyz` — readiness probe
- `GET /v1/detectors` — list available detectors

**Network safety:** Binds to loopback by default. Remote binding requires `--allow-remote`.

### 5.4 MCP Server (`src/textforensics/mcp_server.py`, `mcp_tools.py`)

The MCP server adapts the analysis, drift, dataset fingerprint, and result
codec operations to the SDK. Drift, fingerprint, and codec tools accept a
JSON-encoded `params` argument. Their standalone handlers exchange Python
dictionaries, so callers can use and test them without an MCP session.
The grouped split tool accepts the two dataset paths and strictness
directly, then returns the v2 proof used in benchmark evaluation.
The private `_mcp_contracts` adapter is imported only during MCP
server construction. Its localization tool declares a strict positive
integer group size, then delegates checked text handling and result
serialization to the server. Core Python imports remain independent of
Pydantic.
A standard launch includes compact JSON text and the SDK's structured
result field, following the protocol's guidance for clients that read
text blocks. Those clients can use `--text-only` to receive one copy.
[MCP artifact operations](OPERATIONS.md#inspect-artifacts-through-mcp) · [Grouped split commands](OPERATIONS.md#verify-a-dataset-split) · [MCP result specification](https://modelcontextprotocol.io/specification/2026-07-28/server/tools#structured-content)

### 5.5 Browser UI (`src/textforensics/web_ui/`)

Local browser-based interface (FastAPI + WebSocket), started with
`textforensics web` (or `textforensics web-fastapi`, or the
`textforensics-web` console script):
- Runs as its own process, separate from the API server: `textforensics web`
  serves the UI (binds to `127.0.0.1` by default; `--allow-remote` for a
  network-visible bind), while `textforensics serve` serves the API only.
  The container image runs `serve`, so it serves no UI.
- Renders forensic bundles with Trust Map evidence coverage, detector
  observations, and calibrated estimates when the bundle supplies them.
- Lists per-tab results and bounded in-memory server history. The
  workspace calls `/api/export` for JSON, CSV, and HTML downloads and
  `/api/compare` for side-by-side bundle comparison.
- Streams detector observations over WebSocket while the report runs.
  The collaboration session protocol is available via `/api/session`
  and WebSocket messages.
- `POST /api/report` returns the raw forensic bundle (compatibility
  alias for the former stdlib UI); `POST /api/analyze` returns the
  `{success, data}` wrapper and stores the result in history
- Emergency-stop gate on every request; Content-Security-Policy and
  Permissions-Policy headers on every response
- Requires the `[api]` extra (`pip install "textforensics[api]"`);
  without it the command fails with an install hint
- No telemetry, no external fetches: Chart.js is vendored at
  `web_ui/static/chart.umd.min.js` (v4.4.1)

### 5.6 Python Library API

Use `analyze_text` for direct heuristic analysis and `build_forensic_bundle`
for the report workflow. The Python guide includes runnable examples and
identifies the case verification and archive entry points.
[Python API](PYTHON_API.md)

## 6. Schema Versions

| Schema | File | Purpose |
|---|---|---|
| `textforensics.detector-result/v1` and `/v2` | `schemas/detector-result.schema.json` | Detector prediction output |
| `textforensics.forensic-bundle/v1` and `/v2` | `schemas/forensic-bundle.schema.json` | Full analysis report with v2 as the current writer |
| `textforensics.input-conditions/v1` and `/v2` | `schemas/input-conditions.schema.json` | Observed and declared evidence-matching conditions |
| `textforensics.sentence-boundary-map/v1` | `schemas/sentence-boundary-map.schema.json` | Sentence ranges in a versioned source representation |
| `textforensics.evidence-record/v1` and `/v2` | `schemas/evidence-record.schema.json` | Scoped validation results with native-verdict support in v2 |
| `textforensics.case-file/v1` through `/v4` | `schemas/case-file.schema.json` | Portable artifact with v4 as the default seal |
| `textforensics.trust-map/v1` through `/v3` | `schemas/trust-map.schema.json` | Trust assessment with versioned derivation |
| `textforensics.drift-corpus/v1` | (inline) | Probe corpus for drift tracking |
| `textforensics.drift-snapshot/v1` | (inline) | Single drift observation |
| `textforensics.drift-snapshot-store/v1` | (inline) | Multiple drift snapshots |
| `textforensics.drift-report/v1` | (inline) | Drift comparison report |
| `textforensics.threshold-selection/v2` | `schemas/threshold-selection.schema.json` | Fit-cohort cutoff and positive counts |
| `textforensics.evaluation-result/v2` | `schemas/evaluation-result.schema.json` | Held-out or diagnostic rates with explicit denominators and operating point |
| `textforensics.benchmark-result/v1` and `/v2` | (inline) | Benchmark metrics with optional explicit rates |
| `textforensics.capability-ledger/v1` | (inline) | Capability claims registry |
| `textforensics-ledger/v1` | (inline) | Provenance ledger record |

Versioned payloads declare their schema identifier. Changes to field meaning
require a schema version review. Use `textforensics schema list` for the
installed schema inventory. The v1 threshold selection and evaluation
formats remain available through their artifact readers and replay commands.
[Python schema contracts](PYTHON_API.md#inspect-and-validate-installed-artifact-schemas) · [Threshold replay](OPERATIONS.md#32-calibration-replay)
