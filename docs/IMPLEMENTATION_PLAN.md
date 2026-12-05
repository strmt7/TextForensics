# Implementation plan

This is the staged engineering plan. Do not jump directly to a flashy UI or many detector adapters; build the evidence substrate first.

## Current implementation status

This table summarizes the staged plan as of December 5, 2026. The
software contracts have CPU regression and installed-artifact evidence;
this does not establish detector accuracy on a held-out population.
Use the [current CPU handoff](CPU_RELEASE_HANDOFF.md#current-cpu-result-and-next-implementation-steps)
for exact revisions, test results, and historical qualification.
The [remaining work plan](REMAINING_WORK_PLAN.md#current-cpu-status-and-release-gates)
contains the candidate verification sequence.

| Phase | Current software scope | Qualification or decision still required |
| --- | --- | --- |
| P0 | Native score semantics, detector and numeric-input contracts, applicability, split-aware selection and evaluation. [Detector architecture](ARCHITECTURE.md#1-component-map) | Preserve archived interfaces and verify the exact release candidate. |
| P1 | JSONL ingestion, integer sampling, grouped split checks, dataset fingerprinting, fixed and native-verdict measurement, exact interval geometry, explicit denominators and paired comparisons. [Benchmarking](BENCHMARKING.md) | Run permitted frozen and held-out corpora; register slice definitions, counts and uncertainty. |
| P2 | Built-in heuristic and optional detector interfaces with runtime health, validated rolling metrics and applicability. [Detector guide](PYTHON_API.md#run-one-local-detector) | Owner selects independently qualified families and completes hardware-dependent measurements. |
| P3 | Detector-local calibration artifacts, inference-identity matching, registry validation and replay. [Calibration](CALIBRATION.md) | Fit and independently evaluate each supported detector and regime; do not infer calibration from a diagnostic run. |
| P4 | Qualitative Trust Map with scoped evidence and explicit unknown states. [Trust model](TRUST_MODEL.md) | Supply applicable human false-positive evidence and review coverage; the current report card remains unknown for worst-slice human FPR. |
| P5 | Frozen corpus builders, manifest preflight, recorded observations, history comparison and paired diagnostics. [Observatory](OBSERVATORY.md) | Obtain approved corpus files, verify their identities, score a full cohort and assess the alert rule on retained measurements. |
| P6 | Versioned reports, reloadable model cards, complete case limitations and replay with recorded text representation and evidence context. [Case workflow](PYTHON_API.md#build-a-report-and-package-a-case) | Recheck archived cases and reporting across the selected installed candidate. |
| P7 | Python, CLI, MCP, HTTP and browser integration over the forensic core, including strict localization inputs and combined installed regression. [Operations](OPERATIONS.md) | Confirm the current hosted matrix and installed optional interfaces; CPU checks do not replace hosted OS qualification. |
| P8 | Optional external observation boundary and local provider inventory. | Owner approval, credentials, licensed data and provider-specific validation precede live qualification. |
| P9 | Git and DOCX process records with a portable combined report. [Process provenance](PYTHON_API.md#assemble-a-portable-process-provenance-report) | Reproduce saved process records on the candidate; optional trusted timestamp integration is later work. |
| P10 | Local reviewer diagnostics and independent semantic consistency records, kept distinct from detector judgments. [Reviewer diagnostics](PYTHON_API.md#read-built-in-analysis-diagnostics) | Extend writing-quality features only where they preserve authorship and meaning; keep them separate from detector scoring. |

A release is not yet authorized or qualified. The external gates are the
approved frozen corpus files, held-out human false-positive evidence, the
owner's hardware qualification, and the remaining hosted Core gate.
The owner selects the candidate and publication scope after those gates
are resolved. Synthetic artifacts used for software verification are
not evidence that those scientific gates have passed.

## P0 — semantics and contracts

### A. Stabilize detector protocol
- Finalize TFDP/1 fields and schema tests.
- Add explicit detector capabilities: language/domain/length support, network behavior, model/checkpoint identity, calibration reference.
- Validate adapter results at runtime.
- Surface broken plugin health instead of silently hiding all failures.
- Keep raw/native score semantics intact.

### B. Remove ambiguous confidence semantics
The v0.1 heuristic engine currently exposes a development `confidence` value. It must remain clearly labeled as a heuristic diagnostic and must not be interpreted as calibrated confidence in authorship.

### C. Split calibration and evaluation
Replace exploratory in-sample threshold tuning with a split-aware pipeline:
- threshold/training split,
- calibration split,
- final held-out test split.
Persist dataset fingerprints and prevent accidental reuse where possible.

## P1 — benchmark substrate

### D. Common example/run schema
Define:
- immutable sample ID,
- label/provenance metadata,
- domain/genre,
- language,
- generator/model when known,
- decoding metadata when known,
- editing/attack regime,
- text length,
- source dataset/version/fingerprint.

Prediction rows should include detector/version/config and run ID.

### E. Benchmark adapters
Implement dataset adapters rather than copying datasets into the repository:
1. RAID
2. DetectRL
3. M4

Add a tiny synthetic/smoke fixture only for CI mechanics; never use it for public accuracy claims.

### F. Metrics
At minimum:
- AUROC,
- AUPRC,
- confusion matrix at declared operating points,
- human FPR,
- TPR/recall,
- TPR at low-FPR operating points,
- Brier/ECE for calibrated probabilities,
- abstention/coverage,
- latency and memory,
- bootstrap confidence intervals.

For a fixed native verdict, verify the held-out pairs and assess the
prespecified FPR, recall and coverage criteria. Preserve abstentions
and failed calls with their denominators.
[Native operating-point procedure](CALIBRATION.md#checking-a-predeclared-operating-point)

### G. Slicing
Produce metrics by:
- generator/model,
- domain/genre,
- language,
- length bucket,
- decoding regime,
- edit/paraphrase/attack regime,
- relevant human-writing cohort/style when ethically and legally supportable.

## P2 — detector families

Add independent families one at a time and benchmark each before fusion.

Candidate order:
1. supervised open classifier,
2. likelihood/curvature or cross-model method,
3. structural/stylometric baseline,
4. provenance/watermark evidence when verifiable,
5. optional authorized commercial observations.

Do not add three classifiers merely to increase detector count.

For each adapter:
- pin model/version,
- record license,
- declare local/remote behavior,
- benchmark,
- calibrate separately,
- document failure modes.

## P3 — calibration registry

Create versioned calibration artifacts containing:
- detector/version/config,
- calibration method,
- dataset fingerprint and slice,
- sample counts,
- created-at/git SHA,
- metrics,
- thresholds,
- validity scope.

Use evidence record v2 for reviewed categorical evaluations with
unmeasured score metrics, measured native FPR and recall, and the name of
the tested operating point.
[Native evidence record fields](CALIBRATION.md#recording-native-verdict-evidence)

No top-level ensemble probability until there is:
- an exact ensemble specification,
- a missing-detector policy,
- an independently fitted ensemble calibration,
- a held-out evaluation.

## P4 — Trust Map

### Inputs
- document metadata,
- detector observations,
- benchmark slice registry,
- calibration registry,
- benign-stability results,
- detector disagreement/family structure,
- observatory drift snapshots.

### Initial dimensions
- language,
- length,
- domain,
- editing robustness,
- human false-positive evidence by applicable slice,
- detector diversity/disagreement,
- benign stability,
- temporal/version stability.

### Output
Each dimension:
- state: `supported | partial | unknown | out_of_scope`
- reason,
- evidence reference,
- detector/version scope,
- timestamp where applicable.

Overall composition is conservative and qualitative for v1.

## P5 — detector observatory

### Probe corpus
Create a manifest for a small, stable, license-compatible probe set:
- human controls,
- machine controls from multiple model families where licensing permits,
- edited controls,
- short/long texts,
- multiple domains/languages over time.

Store immutable hashes and provenance.

The v1 corpus freezes eight slices. The opt-in v2 builder retains
dataset-scoped source group identities and source input digests. Build
it on the corpus host and measure grouping coverage before preparing
an eligible baseline for operational use.
[Frozen corpus guide](probe-corpus/README.md)

### Snapshots
For local/versioned detectors and opt-in official provider APIs, record:
- timestamp,
- provider/model/version metadata,
- native score/verdict,
- config,
- latency,
- errors.

### Drift reports
Measure:
- paired score deltas,
- distribution shift,
- verdict flips,
- human-slice FPR change,
- calibration change,
- changed/unknown provider version.

Require multiple probes before declaring drift.

The current score-shift rule screens longitudinal runs. Qualify and
version a paired alert method using source groups where supported,
stationary cohorts, prespecified drift scenarios, and retained
assignment settings. Replay historical decisions with their recorded
rule.
[Paired alert qualification](CPU_RELEASE_HANDOFF.md#qualify-score-shift-alerts-for-paired-probes)

## P6 — forensic case files

Define a stable JSON schema for:
- TextForensics version/git SHA,
- input hash and non-sensitive metadata,
- detector observations,
- calibration references,
- Trust Map,
- benign-stability evidence,
- drift evidence,
- optional external detector observation,
- optional process provenance,
- limitations,
- canonical bundle hash.

Raw text: excluded by default.

Later:
- human-readable HTML/PDF renderer,
- optional signature/trusted timestamp only with sound key/timestamp design.

## P7 — interfaces

Build all interfaces over the same core:
- Python API,
- CLI,
- MCP,
- optional localhost HTTP API,
- later local desktop/web UI.

Target commands:
- `analyze`
- `audit-flag`
- `compare`
- `benchmark`
- `calibrate`
- `trust-map`
- `observatory run|diff`
- `case export|verify`
- `provenance ...`

MCP tools should return structured evidence and limitations, not only prose.

## P8 — authorized external providers

Provider adapter contract:
- explicit opt-in,
- official/authorized API only,
- user-supplied credentials,
- visible network boundary,
- timeout/retry/rate/cost controls,
- timestamp and provider version metadata where exposed,
- no treatment of provider consensus as ground truth.

## P9 — provenance importers

Two local importers produce versioned JSON process evidence.

- Git file history records selected committed path changes and stored
  file digests. [Git file history](OPERATIONS.md#collecting-local-git-file-history)
- DOCX revisions inventory retained main-part tracked change metadata
  tied to the saved package and part digests. [DOCX revisions](OPERATIONS.md#collecting-retained-docx-revisions)

The portable report embeds and validates source exports. It binds their
JSON values to reproducible digests. Optional trusted timestamp
integration remains a separate milestone. A trusted timestamp would
supply a claim about when a specific digest existed.
[Portable process provenance](OPERATIONS.md#assembling-a-portable-process-provenance-report)

## P10 — writing review

Only after the forensic core is strong.

Allowed goals:
- clarity,
- specificity,
- author voice,
- sentence/paragraph quality,
- semantic preservation,
- diagnosis of false-positive-correlated features.

Do not build an objective function whose only target is "make every detector say human".

## Release sequence

### v0.2
Contracts, split-aware benchmark harness, run manifests.

### v0.3
Three genuinely different detector families + reproducible benchmark reports.

### v0.4
Calibration registry + Trust Map alpha.

### v0.5
Observatory + drift reports + case-file v2.

### v0.6
Authorized provider adapters + richer provenance.

### v1.0
Stable schemas/interfaces, reproducible benchmark suite, documented operating envelope, conservative release claims.

## Definition of done for any public performance claim

A claim is publishable only when:
- code is committed,
- detector/model/data versions are pinned,
- final evaluation is held out,
- run manifest is archived,
- uncertainty/CI is reported,
- human FPR is visible,
- relevant slices are visible,
- known limitations are adjacent to the claim,
- another contributor can reproduce it from documentation.
