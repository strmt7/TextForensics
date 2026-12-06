# Implementation plan

Use this page as the execution plan for the next development session.
The phase table locates the implementation. The execution order below
specifies prerequisites, code entry points and acceptance checks. The
original P0–P10 design and milestone targets follow for historical context.
[Fresh checkout instructions](https://github.com/strmt7/TextForensics/blob/main/CONTINUATION_PLAN.md) · [Development contract](https://github.com/strmt7/TextForensics/blob/main/AGENTS.md)

## Current implementation status

Reconciled December 6, 2026 against `cd9a5b8`. Runtime and research
verification was performed on `26f7c44`; the intervening commit
records those results. Greg runs GPU qualification and decides whether to release. Use the linked evidence for its measured revision and obtain
fresh results for the next candidate.
[CPU verification record](CPU_RELEASE_HANDOFF.md#current-cpu-result-and-next-implementation-steps) · [Evidence report card](evidence/report-card.md)

| Phase | Current software scope | Qualification or decision still required |
| --- | --- | --- |
| P0 | Native score semantics, detector and numeric-input contracts, applicability, split-aware selection and evaluation. [Detector architecture](ARCHITECTURE.md#1-component-map) | Preserve archived interfaces and verify the exact release candidate. |
| P1 | JSONL ingestion, integer sampling, grouped split checks, dataset fingerprinting, fixed and native-verdict measurement, exact interval geometry, explicit denominators and paired comparisons. [Benchmarking](BENCHMARKING.md) | Run permitted frozen and held-out corpora; register slice definitions, counts and uncertainty. |
| P2 | Built-in detector and optional adapters have health and applicability reporting. CPU research has exercised learned fusion, a Unicode structural model, sentence probes, quantization and a pretrained comparator. [Research results](DETECTION_POWER_RESEARCH.md) | External transfer and localization miss the research targets. Independent development data and owner GPU measurements are next. |
| P3 | Detector-local calibration artifacts, inference-identity matching, registry validation and replay. [Calibration](CALIBRATION.md) | Fit and independently evaluate each supported detector and regime; do not infer calibration from a diagnostic run. |
| P4 | Qualitative Trust Map with scoped evidence and explicit unknown states. [Trust model](TRUST_MODEL.md) | Supply applicable human false-positive evidence and review coverage; the current report card remains unknown for worst-slice human FPR. |
| P5 | Frozen corpus builders, manifest preflight, recorded observations, history comparison and paired diagnostics. [Observatory](OBSERVATORY.md) | Obtain approved corpus files, verify their identities, score a full cohort and assess the alert rule on retained measurements. |
| P6 | Versioned reports, reloadable model cards, complete case limitations and replay with recorded text representation and evidence context. [Case workflow](PYTHON_API.md#build-a-report-and-package-a-case) | Recheck archived cases and reporting across the selected installed candidate. |
| P7 | Python, CLI, MCP, HTTP and browser integration over the forensic core, including strict localization inputs and combined installed regression. [Operations](OPERATIONS.md) | Confirm the current hosted matrix and installed optional interfaces; CPU checks do not replace hosted OS qualification. |
| P8 | Optional external observation boundary and local provider inventory. | Owner approval, credentials, licensed data and provider-specific validation precede live qualification. |
| P9 | Git and DOCX process records with a portable combined report. [Process provenance](PYTHON_API.md#assemble-a-portable-process-provenance-report) | Reproduce saved process records on the candidate; optional trusted timestamp integration is later work. |
| P10 | Local reviewer diagnostics and independent semantic consistency records, kept distinct from detector judgments. [Reviewer diagnostics](PYTHON_API.md#read-built-in-analysis-diagnostics) | Extend writing-quality features only where they preserve authorship and meaning; keep them separate from detector scoring. |

## Execution order

Choose the first stage whose inputs are available. Engineering verification
and corpus preparation can proceed independently, each in the owner's
single development thread. Keep this table current when a stage changes.

| Order and owner | Implementation steps | Completion evidence |
|---|---|---|
| 1. CPU engineer, fresh checkout | Run the bootstrap checks. Inspect GitHub Actions for the exact SHA and first failing step. Reproduce in-scope software failures locally with the same interpreter, install mode and inputs. Trace a failed interface back to its shared implementation. | A revision-linked job result, focused regression and successful replay, or the named external blocker. See the hosted checkpoint below. |
| 2. CPU engineer on the corpus host | Locate the licensed `manifest.json`, `corpus.jsonl` and `holdback.jsonl` as a matched set. Run installed `drift corpus-check`, then a full-scope dry run in a fresh external history directory. Check item counts, detector identity and hashes before the full run. | A verified fingerprint and saved run whose attempted, scored, missing, failed and abstained counts reconcile with the cohort. Preserve history and raw inputs on that host. [Observatory commands](OBSERVATORY.md#cli-reference) |
| 3. Research engineer with independent, permitted data | Register intended use, source revision, label meaning, language, generator and editing regime. Group all variants of an original together. Exclude prior evaluation sources and their texts. Allocate development, fusion fit, calibration and final evaluation groups before model comparison. Plan power for human errors, recall and coverage. | Versioned protocol, fingerprints, overlap checks and feasible per-slice denominators. Missing source lineage limits independence claims. [Planning arithmetic](DETECTION_POWER_RESEARCH.md#prospective-qualification-denominators) |
| 4. Research engineer, then Greg on GPU | On development groups compare the CPU baselines with frozen LM representations, likelihood features and a matched-data fine-tuned classifier. Ablate each family. Record weights, tokenizer, pooling, precision, windows and device. Greg measures repeatability, peak device memory, latency and throughput on those same inputs. | Development comparison and one locked candidate/configuration. A precision or model change receives its own calibration identity. [Experimental sequence](DETECTION_POWER_RESEARCH.md#next-scientific-stages) |
| 5. Research engineer with untouched calibration and holdout | Fit cutoffs on calibration groups. Lock the rule and missing-score policy before opening the final holdout. Measure human false flags, AI recall, abstentions, failures and decision coverage by prespecified slice. For mixed writing train and evaluate a separate contextual sentence/span model. Record original offsets, alignment failures, interval and character recall, and document-level false flags. | Per-slice class counts, uncertainty and applicability status, plus a replayable aggregate. Report inconclusive or failing results. Each additional language and editing regime needs its own observations. [Benchmark contracts](BENCHMARKING.md) |
| 6. CPU engineer with qualified evidence | Bind the detector revision, calibration and applicable population to a versioned validation record. Replay supported and unsupported cases through the Trust Map, case export and each public transport. Check omitted input text, uncertainty, warnings and score direction. | A traceable claim and matching CLI, Python, HTTP, MCP and browser behavior on a fresh install. The current report card lists worst-slice human FPR as **unknown**. [Trust model](TRUST_MODEL.md) |
| 7. CPU engineer prepares candidate, Greg decides publication | Build the selected revision twice, compare hashes, install wheel and sdist outside the repository and replay the installed workflows. Check the hosted Python 3.11–3.15 Core jobs, OS smoke matrix, optional interfaces and OCI smoke for the selected artifact. Assemble limitations and remaining decisions. | Candidate SHA, archive hashes, install/build identity, exact workflow links, scientific claim scope and owner's decision. Tags, upload and deployment belong to the owner's release workflow. [Release checklist](RELEASE.md) |

### Hosted checkpoint

For the December 5 handoff commit `cd9a5b8`, GitHub reports that all five
Core Python jobs stopped at the `detect-secrets` pre-commit hook before the
unit tests. Six OS smoke cells, both optional API jobs, both optional MCP
jobs, wheel install and the claims gate passed. The separate reproducibility
workflow passed. Repository Integrity reported failure. The owner's current
scope defers cybersecurity work. On a later commit inspect that SHA's jobs
before updating this record. [CI jobs](https://github.com/strmt7/TextForensics/actions/runs/47550885717) · [Reproducibility](https://github.com/strmt7/TextForensics/actions/runs/47550885726) · [Repository Integrity](https://github.com/strmt7/TextForensics/actions/runs/47550885701)

### Where to implement and test a change

Paths below are relative to the repository root. Start a bug fix with the
smallest failing public operation and its saved or synthetic input.

| Surface | Owning implementation | First verification |
|---|---|---|
| Detector observations, execution and reporting | `src/textforensics/detectors.py`, `engine.py`, `conditions.py`, `report.py` in the same package | `tests/test_detector_health.py`, `tests/test_product_contract_edges.py`, then the affected transport |
| Dataset mapping, grouping, thresholds, calibration | `datasets.py`, `benchmark.py`, `calibration.py`, `native_study.py` in the package | `tests/test_dataset_mapping_contracts.py`, `tests/test_threshold_selection.py`, `tests/test_native_study.py` |
| Research models and measurements | `scripts/*detection_power*.py`, `scripts/research_detection_*.py` and `benchmarks/detection-power/` | `python -m pytest -q tests/test_detection_power*.py` in the optional ML environment. For a CPU checkout alone run the aggregate evidence tests. |
| Trust Map, evidence and portable cases | `evidence_context.py`, `trust.py`, `casefile.py`, `process_provenance.py`, `src/textforensics/schemas/` | `tests/test_service_evidence.py`, `tests/test_casefile_v4.py`, `tests/test_process_provenance.py`, schema validation and golden replay |
| Drift, probe histories and comparisons | `probe_corpus.py`, `probe_runs.py`, `paired_probe.py`, `drift.py` | `tests/test_probe_runs_e2e.py`, `tests/test_paired_probe.py`, installed dry run on the intended corpus |
| CLI, Python, HTTP, MCP and browser | `cli.py`, public package functions, `api.py`, `mcp_tools.py`, `web_ui/` | `tests/test_documented_python_examples.py`, affected interface tests, and `tests/web_ui_interactions.test.cjs` for browser changes |
| Build, install and CI | `pyproject.toml`, `setup.py`, `MANIFEST.in`, locks, `Dockerfile`, `.github/workflows/` | `scripts/check_reproducibility.py`, install the generated wheel and sdist, then run `scripts/check_installed_thresholds.py` with the full candidate SHA as its argument and the selected environment on PATH |

### Independent verification and handoff

For a focused CPU change, run the relevant row above, Ruff, schema checks
and golden replay. For candidate verification, use the full locked Core
suite with subprocess coverage, the Node browser interaction suite and
strict Sphinx build. The contributor guide includes the commands and
platform prerequisites. Reproduce both build epochs used in the previous
qualification and run the installed checks from outside the source tree.
Record the Python executable, source SHA, versions, exact commands, exit
codes, skips and artifact digests with the results.
[Contributor commands](https://github.com/strmt7/TextForensics/blob/main/CONTRIBUTING.md) · [Candidate verification](CPU_RELEASE_HANDOFF.md#verification-steps-for-subsequent-changes)

The checked-in research aggregates can be inspected on a fresh clone.
Exact scoring additionally needs the pinned model files and licensed
corpus bytes in the research guide. The MAGE transfer study uses fixed
OpAI weights. Its 726/7,680 AI flags and 32/7,680 human flags are the
reason broad detector promotion remains open. On the first OpAI study
the domain rule flagged 989/1,200 AI and 11/1,200 human endpoints.
Preserve both cohorts for evaluation. The maintained procedure for a
new study uses fresh groups, including a new external final holdout.
[Research results and reproduction](DETECTION_POWER_RESEARCH.md)

For planning history, R1–R3 and R5–R6 have later implementation records.
R4 is post-release manifest design. R7–R8 and R12 have dated maintenance
records and fall under the current security-work deferral where applicable.
R9 and R11 referred to files outside the checkout. R10 concerns version
maintenance. R13 has completed the first CPU studies and continues at
stages 3–5 above. Paid providers, additional corpus permissions and release
authorization remain owner decisions. [Work-item history and decisions](REMAINING_WORK_PLAN.md)

## Original phase design

The following P0–P10 sections and version sequence preserve the original
proposed milestones. The phase table and execution order above describe
their current disposition.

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
