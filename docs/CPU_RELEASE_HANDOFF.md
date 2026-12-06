# CPU release status and implementation handoff

The CPU continuation improved the detector evidence pipeline, reports, browser
workspace, command interfaces, and release engineering. Treat this document as
the measurement history. The [execution order](IMPLEMENTATION_PLAN.md#execution-order)
locates the active work, its prerequisites and the hosted status for the
December 5 handoff commit.
[Implementation plan](IMPLEMENTATION_PLAN.md) · [Earlier work plan](REMAINING_WORK_PLAN.md)

The December 2026 research review records the evidence for the current
architecture. The source census and interface review identify where it
needs further parity, applicability, and replay checks.
[Research](RESEARCH.md#findings-from-the-december-2026-review) · [Architecture](ARCHITECTURE.md#december-2026-architecture-review) · [Product landscape](NOVELTY.md)

Development proceeds in one thread directly on `main`. The repository owner
will run GPU qualification and make the release decision. The evidence report
card currently records **unknown** as the worst-slice human false-positive rate.
The working package and its regression tests establish software behavior.
Detector performance claims require qualified, held-out scientific evidence.
[Evidence report card](evidence/report-card.md)

The December 3 hosted Core jobs stopped at pre-commit when the scanner
flagged the public LLMTrace revision and split digests in the reproduction
script and aggregate. Coverage upload then failed because the jobs had
stopped before the tests generated `coverage.xml`. The local test counts
in this handoff remain separate from that hosted check. A current green
hosted run is still required for release verification.
[Hosted Core run](https://github.com/strmt7/TextForensics/actions/runs/47094469887)

On the subsequent handoff revision, hosted Build Provenance passed.
The separate Sigstore release-signature check failed. It remains part
of deferred release verification.
[Hosted Repository Integrity run](https://github.com/strmt7/TextForensics/actions/runs/47178418015)

The Python-support claim references the workflow revision that adds
explanation publication and recovery to OS smoke. Its evidence records
the Core Python 3.11–3.15 matrix, six OS smoke cells, and the registry
and explanation publication test steps.
[Current matrix evidence](evidence/runs/EV-20261204-doc-ci-explanation-matrix.json)

## Current CPU result and next implementation steps

### R13 detection-power research — CPU experiments executed (December 5)

The owner authorized the CPU research program while GPU hardware is
temporarily unavailable. The [research and reproduction guide](DETECTION_POWER_RESEARCH.md)
contains the pre-score protocols, exact aggregate results, pinned model
and corpus identities, limitations, recent primary-literature review, and
prospective implementation steps. Only research scripts, test contracts,
aggregate JSON and documentation were added. No production detector,
registry, score semantics, public schema, mandatory dependencies, or
report-card claim changed. Raw texts, model files, vocabulary, trained
weights and representation caches remain outside the repository.

| Study | Executed CPU evidence | Conclusion |
|---|---|---|
| Source-disjoint OpAI document probes | 2,400 held-out endpoints; full fusion domain rule AUROC 0.968; 989/1,200 AI and 11/1,200 human flags | Strong in-corpus power; thin worst-slice evidence and severe held-out-domain failures |
| Frozen external MAGE transfer | 15,360 distinct endpoints; fusion AUROC 0.544; 726/7,680 AI and 32/7,680 human flags | Recall collapses to 9.45%; **do not promote** |
| Separate sentence-model fit and span evaluation | 2,076 paired sentences; 256 full documents; fusion span character recall 1.07%, precision 91.62% | Low utility, insufficient localization |
| Matched encoder precision check | 128 development documents; int8 model 74.5% smaller, about 22% lower measured encoding wall time | Numeric margin differences require separate calibration identities |
| Fresh OpAI source groups | 640 endpoints; frozen fusion AUROC 0.964, structural 0.928, ModernBERT 0.719; AI flags 216, 150 and 4 of 320 | Structural model promising in-corpus, neither recall nor worst-slice gates qualified |
| Semantic diagnostic comparison | Defined scores on 298 human and 315 AI endpoints; conditional AUROC 0.560 legacy, 0.551 distinct components | No supported semantic-score change |

The 600/400/800/1,200 original source-group fit, fusion, calibration,
evaluation partition sizes and the separate 280/320 fresh calibration/
evaluation allocations were frozen before scoring. Exact-text checks
exclude recorded prior research and all original R13 groups from the
fresh allocation. MAGE original source independence remains unknown.
Neither MAGE nor the final OpAI allocations may be used for future
training, architecture selection, calibration, or early stopping.
The experimental local scorer always emits a production abstention.
The evidence report card's lead remains **unknown**.

**Next implementation sequence:** (1) owner-approved independent
source-grouped multilingual, native generation and editorial data;
(2) development-only matched frozen-likelihood / frozen representation /
fine-tuned GPU model comparison, with feature ablations; (3) separate
calibration and applicability development; (4) separately trained
mixed-origin contextual sequence model with aligned reference spans;
(5) lock the selected candidate, precision, thresholds and final holdout;
(6) evaluate FPR, recall, coverage, failures and all prespecified
conditions, with memory, latency and throughput on owner hardware;
(7) only if qualified, integrate a new versioned adapter and evidence
registry without automatic release. For the proposed 1% human-FPR
ceiling with four simultaneous criteria per domain, even **zero** false
flags requires 574 independent human observations per domain for four
domains (684 for twelve conditions); one false flag requires 793 or
915. The new prospective sample-size utility never reads evaluation
scores. Existing W8 qualification rules are not silently amended.

All 66 focused research tests pass in the separate optional ML
environment. The core remains dependency-light; optional numerical
research tests skip when the corresponding stack is absent.

**Exact local software verification.** Research implementation
`26f7c44e564e524406d40ce051bc9961e69f7ec5` was verified from a clean
locked source checkout in the official subprocess-coverage context:

- 8,977 tests passed, 22 skipped, 8,986 subtests passed (720.49 seconds).
  Fifteen skips are optional numerical research tests, all of which
  pass in the separate ML environment; the seven other skips are
  pre-existing platform/tool/optional-dependency conditions.
- Measured package coverage: 24,324/26,758 statements (90.90%),
  9,383/10,856 branches (86.43%), combined 89.61% across the package.
  This is runtime regression coverage, not coverage of the research
  runners or detection accuracy. The golden case replay passes.
- Independent wheel/sdist double-builds match byte-for-byte at
  `SOURCE_DATE_EPOCH=1704067200` and `0`; both archives pass
  strict Twine metadata checks. All 108 non-provenance runtime package
  members, including 27 public schemas, are byte-identical to the
  previous qualified local artifact.
- Installed wheel smoke and cumulative archive replays pass on
  Python 3.11–3.15; the sdist installs and replays on Python 3.15.
  Installed Python 3.12 regression: 2,613 passed, 18 skipped,
  239 subtests passed; every imported TextForensics module was
  loaded from the wheel. Installed frontend coverage remains 100%
  lines/functions and 94.95% branches.
- Strict Sphinx HTML build, 728 local links/anchors (zero flagged),
  27 schema checks, 33 evidence claims, and byte-identical report-card
  regeneration pass. Every experimental result's source revision
  and implementation-file digests were checked against historical
  Git objects. Ruff passes across source, tests and scripts.
- The saved, unpublished local artifacts at epoch 1704067200 have
  SHA-256 identities:
  wheel `8ddb12bda2fcfdf50c1b825f60b144d78fb52fac109248fc7e64e3a0c74b2095`;
  sdist `3c95c601b2c20566e8286aaf20573e737264a073d661599382f00dc92a0ff0f3`.

No GPU claim, release, tag or public artifact publication occurred.
This follow-up handoff is documentation only; exact code and artifact
identities refer to the verified implementation revision above. Hosted
release verification and the owner's final scientific gates remain open.


### Strict reference labels and reproducible data-adapter contracts

Implementation `e250cdb` closes a scientific input-integrity mismatch
between upstream dataset mapping and the already-strict normalized
benchmark and probe label readers. The MAGE adapter previously accepted
Booleans and integral floats in its inverted native label field;
GhostWriter accepted integral floats, including its third fusion class;
the verified OpAI-Bench default mapper accepted floating-point sentence
labels. These were not distinct integer ground-truth observations.

The mapping contracts now require actual integer labels, preserving
MAGE's native polarity inversion, GhostWriter's separate unlabeled fusion
regime, and OpAI-Bench's separate integer sentence labels and document
ratio. The latter ratio classification no longer converts arbitrary-size
integers to floats before testing its [0, 1] interval. Nonfinite and
out-of-range ratios remain data errors. Probe probability validation also
avoids rendering an arbitrary-size integer into its overflow diagnostic;
the documented error class is preserved without changing the native
score or probability semantics. Valid endpoint and fractional
mixed-origin metadata retain their original representation.

The December 5 upstream documentation review confirmed MAGE's integer
label column and the OpAI-Bench viewer's independent float ratio and
JSON-encoded sentence label fields. GhostWriter's three class labels
are explicit in the dataset viewer/card; its 2026 paper describes the
mixed-origin corpus. These are source-format checks, not newly acquired
holdout data or model-performance evidence.
[Mapping contract and sources](BENCHMARKING.md#benchmark-families)

The regression-first 45-case synthetic fixture produced 15 failures and
30 passing cases on `5253395`. All 45 passed with the isolated fixes.
The committed 44 dataset mapping cases and four additional probe cases
exercise malformed reference labels, ranges and field shapes, including
an arbitrary-size integer whose decimal representation exceeds Python's
default limit. Existing mapper, probe, and inventory tests passed
together: 256 tests and 1,046 subtests. The proof inventory retained all
6,977 IDs, reasons, kinds, operator text and occurrences; 90 dataset
and 642 probe sites were revalidated. Four previously proven MAGE
equivalent variants were separately replayed over 110 valid and
malformed cases each, with identical outcomes. The actual holdout
readers and archived report schemas were not changed.

The preceding exact published wheel at `5253395` passed 2,495
installed regression tests (three skips and 234 subtests), five
CPython wheel contexts and a source-distribution install. Each
context replayed the existing cumulative archives. The installed
`app.js` passed the same independent Node coverage gate. Both
reproducibility epochs produced byte-identical artifact pairs, all
27 schemas validated, all 33 claim checks passed, the report card
matched, and the strict Sphinx build and 720 local links passed.

The exact locked subprocess-inclusive suite at `e250cdb` passed
**8,926 tests**, seven skips and 8,986 subtests in 713.90 seconds.
The golden file matched. The measured scope remains 75 Python files.

| Python package measure | First integration | Predecessor | Current |
|---|---:|---:|---:|
| Statements | 24,189/26,743 (90.45%) | 24,313/26,759 (90.86%) | 24,324/26,758 (90.90%) |
| Branches | 9,278/10,854 (85.48%) | 9,371/10,856 (86.32%) | 9,383/10,856 (86.43%) |
| Combined | 89.02% | 89.55% | 89.61% |
| Missed statements | 2,554 | 2,446 | 2,434 |
| Missed branches | 1,576 | 1,485 | 1,473 |

The mapping wave exercises 11 additional statements and 12 additional
branch paths while removing one unnecessary numeric conversion.
The dataset module reaches 821/841 statements and 324/342 branches.
Across the full comparable integration sequence, 135 more statements
and 105 more branch paths were exercised, with the same 86 excluded
lines and 24 files fully measured. The standalone verifier still
accounts for 1,411 of the 2,434 missed statements and has not been
removed from the denominator. No cybersecurity-targeted coverage
work or artificial exclusion was introduced. The 100% authored
browser line/function result is a separate measurement, not a claim
that the Python package or the entire repository is fully covered.

The refreshed source census parsed, tokenized and compiled 428 tracked
Python files (298,264 lines), parsed 134 JSON, one JSONL, seven TOML and
25 YAML files, and checked all seven JavaScript files. All 70 parameterized
root-exported functions retain their argument sections; all 540 existing
runtime argument sections match their signatures. The pinned comparative
fixture ran twice with byte-identical results, matching every recorded
measurement from the committed artifact. The frontend independently
retains 100% measured lines and functions and 94.95% measured branches.

**Remaining qualification and research**

- The current source quality and executable coverage measurements are
  explicitly separate from a scientific detector qualification. Continue
  prioritizing genuine product failure modes and independently
  reproducible test cases rather than artificially reaching 100%.
  Optional model/provider execution, platform-specific behavior and
  deferred standalone verification remain visibly unmeasured under the
  current restrictions.
- The source research and bounded open-source comparison establish an
  audit-interface distinction. The protocol now also names unaided human
  review, conventional detector presentation, and the audit workspace
  using the same underlying observations as separate reviewer conditions.
  Independent held-out detection, reviewer, cost and latency studies
  remain unexecuted. [Competitive evidence](COMPETITIVE_EVIDENCE.md)
- The owner should materialize and verify the two missing frozen corpus
  resources and holdback, run the predeclared paired study and GPU
  qualification with unchanged release criteria, review all failures
  and evidence coverage, and complete the remaining hosted and OS
  checks. The report card's worst-slice human FPR remains unknown.
  No package, model, release or tag is published by this continuation.
  Follow the [exact corpus preflight](OBSERVATORY.md#prepare-a-frozen-probe-corpus)
  and the [remaining work plan](REMAINING_WORK_PLAN.md) for the owner-side
  sequence, retaining the selected candidate and source identities.

### Numeric observations, condition contracts, and authored browser coverage

The CPU implementation sequence `e30105b`, `7103341` and `70616cf`
closes real input-contract and interaction-test gaps without changing
valid scientific observations, detector scoring, schema versions, or the
browser runtime.

- Calibration construction and scoring, calibrated probe probability
  aggregation, and detector-health recording now normalize integers
  outside floating-point representability to their documented
  validation errors. Health measurement rejection leaves previously
  recorded observations intact. Six regression-first cases reproduced
  an overflow exception on the previous implementation. Thirty new
  numerical, manifest and runner contract cases were added, and the
  four focused modules passed 663 tests. The 588 calibration, 642
  probe-run and 299 observatory proof sites were reanchored. One
  occurrence moved; all 6,977 proof IDs, kinds, reasons and operator
  source text remain unchanged.
- The first exact subprocess-inclusive run at `7103341` completed
  8,830 passing tests, seven skips and one failure: the mutation
  inventory test still expected the previous line for an unchanged
  calibration subexpression. The expected location was corrected from
  1784:20 to 1787:20; no proof was added, removed, or reclassified.
  This was a failed qualification run and is not counted as a green
  release gate.
- Declared condition normalization previously raised incidental
  sorting or joining errors when direct Python callers supplied
  non-string field names. Two regression-first cases reproduced that
  behavior; the reader now raises its documented `ValueError`.
  Language tags, length boundaries, unsupported scripts, normalized
  null declarations, versioned reader errors, and preserved
  language/domain conflict cues are among 47 additional cases.
  The focused conditions, evidence, Trust Map and inventory tests
  passed 132 tests and 1,069 subtests. A valid declaration continues
  to take precedence while the inferred conflict remains inspectable.

The authored browser JavaScript has an explicit Node.js 24 coverage
gate in the [contributor guide](https://github.com/strmt7/TextForensics/blob/main/CONTRIBUTING.md#browser-interaction-coverage).
The real shipped script was given a named VM context so V8 could measure
it. The prior four cases and the expanded nine cases were measured with
the same Node 24.22.3 runner and the same source bytes.

| Authored `app.js` measure | Prior four cases | New nine cases |
|---|---:|---:|
| Lines | 727/1,000 (72.70%) | 1,000/1,000 (100%) |
| Functions | 74/110 (67.27%) | 122/122 (100%) |
| Branches | 166/236 (70.34%) | 414/436 (94.95%) |

The branch and function denominators may grow as V8 first visits
additional nested functions; compare raw counts as well as percentages.
All nine Node cases pass the 100% line, 100% function and 90% branch
gates. The Python browser module also passed 90 tests. The fixtures
assert actual rendered report evidence, chart eligibility, lossless
identity and declaration handling, failure states, history and comparison,
downloads, cancellation, stale results, and subsequent application state.
Neither the vendored chart distribution nor CSS/layout is measured.

A separate real Chromium 156.0.8078.79 headless CPU smoke against an
isolated local Uvicorn instance exercised HTTP and WebSocket analysis
with synthetic text, declared conditions, the distinct editor draft and
submitted result, two-run comparison, a parsed JSON download, opening
the first saved result from the same tab and a fresh tab, and clearing
the editor. The saved result remained identical and the new draft was
not overwritten. There were no JavaScript page exceptions. To repeat
the browser smoke, start the local browser service using its configured
port, analyze two independent synthetic texts (first via HTTP, second
via streaming), edit without running, compare the runs, export JSON,
open the first report from server history in both tabs, and clear the
editor. This complements the deterministic interaction suite; it does
not qualify all operating systems, browser engines, or accessibility.

The corrected exact locked subprocess-inclusive suite at `70616cf`
passed **8,878 tests**, seven skips and 8,986 subtests in 727.18
seconds. The golden file matched. Against the preceding integration
measurement at `60776ac`:

| Python package measure | Previous | Current |
|---|---:|---:|
| Statements | 24,263/26,746 (90.72%) | 24,313/26,759 (90.86%) |
| Branches | 9,334/10,854 (86.00%) | 9,371/10,856 (86.32%) |
| Combined | 89.35% | 89.55% |
| Missed statements | 2,483 | 2,446 |
| Missed branches | 1,520 | 1,485 |

These are same-method measurements across 75 package files:
50 additional statements and 37 additional branches exercised, with
13 additional executable statements and two new branch paths in the
source. The exclusion count remains 86. There are 24 files with complete
statement and branch execution. Input conditions now has 239/240
statements and 111/112 branches covered; the remaining fallback follows
an exhaustive set of nonnegative length bands, and was not forced
through an artificial modified band table. Probe-run coverage is
1,206/1,214 statements and 580/594 branches. Detector-health and
observatory coverage is 1,154/1,161 statements and 477/484 branches.
The separately executed standalone verifier accounts for 1,411 of the
2,446 missed statements in the package measurement, but remains in
the official denominator; no targeted cybersecurity work or coverage
exclusion has been added. The report card and scientific verification
claims remain unchanged.

The exact-source structural census at `70616cf` tokenized, parsed
and compiled 427 tracked Python files (298,139 lines), parsed 134 JSON
files, one JSONL file, seven TOML files and 25 YAML files, and performed
syntax checks on all seven tracked JavaScript files. The 75 runtime
modules expose 76 root-exported functions, all 70 parameterized
exports contain `Args` sections, and all 540 existing runtime
argument sections match signature names and order. This is structural
verification, not a substitute for executed tests. The pinned
comparative audit experiment was also independently rerun twice;
the outputs were byte-identical to each other and all measured
fields matched the committed artifact, with only the TextForensics
source revision updated.

**Next implementation and owner qualification steps**

1. Retain the subprocess-inclusive Python configuration as a measurement
   instrument while keeping the ordinary Core scope and gate unchanged.
   Record statement, branch, and combined denominators separately. Keep
   the Node gate as an independent authored-script measurement and
   repeat an actual browser smoke on packaged builds.
2. Prioritize remaining reachable product behavior by consequence:
   optional detector/provider unavailable states, offline data loading,
   scientific applicability and calibration diagnostics, report transport
   and browser accessibility. Avoid creating impossible states merely
   to cover a fallback or modifying excluded code to inflate the measure.
   Standalone verification and other deferred cybersecurity-related
   work have not been targeted in this continuation.
3. Reproduce the committed synthetic comparator experiment and continue
   the [comparative protocol](COMPETITIVE_EVIDENCE.md#preregistered-head-to-head-protocol-proposal)
   only with the owner-approved licensed, independent source groups and
   fixed detector/provider revisions. The current quantitative result
   establishes a denominator-accounting distinction, not general
   detector superiority. Obtain qualified independent worst-slice human
   FPR, decision coverage, recall, calibration, and uncertainty before
   claiming scientific advantages.
4. When the owner's GPU returns, materialize the missing frozen corpus
   resources and holdback, check them before scoring, run the locked
   model qualification and paired held-out benchmark, review the
   reported limits and failures, and record only the measured outcomes.
   Complete hosted and supported OS qualification; the owner alone
   decides whether to release. No release or tag has been created.

### Typed probe accounting and an executed comparative audit experiment

Implementation `dd885b9` aligns Python probe record validation with the
persisted holdback contract. Before the fix, Booleans and integral floats
could be interpreted as labels, unrecognized verdicts could be counted
as successful observations, and Boolean/float alert tiers could pass
manifest review. Directly constructed corpus records could also contain
noninteger word/character counts or produce an incidental `TypeError`.
The shared label check and recognized-verdict accounting reject these
records, while valid integer labels and existing observations retain
their meanings. The corpus review returns explicit diagnostics. The
runner tests confirm invalid callback labels do not publish run history.

The regression-first checks reproduced 13 label/completeness failures,
three alert-tier failures, and six corpus count failures before the
changes. The focused probe, native-study, model-card, and coverage
configuration modules passed 373 tests, and the corpus suite passed 132.
The 642 existing probe-run proof sites were reanchored from the prior
source (112 occurrences moved). All 6,977 proof IDs, reasons, kinds,
and operator source text remain unchanged. The affected abstention
comparison was rechecked against 147 valid and malformed two-endpoint
cases, with identical outcomes for its documented equivalent variant.
[Probe accounting contract](OBSERVATORY.md#read-the-measurements-and-alerts)

The exact locked parent-only suite at `dd885b9` passed 8,774 tests,
seven skipped tests and 8,986 subtests in 672.20 seconds. Golden output
matched. Against the original parent-only measurement at `e722b7e`:

| Measure | Original parent-only | New parent-only |
|---|---:|---:|
| Statements | 23,952/26,743 (89.56%) | 24,043/26,746 (89.89%) |
| Branches | 9,148/10,854 (84.28%) | 9,229/10,854 (85.03%) |
| Combined | 88.04% | 88.49% |
| Missed statements | 2,791 | 2,703 |
| Missed branches | 1,706 | 1,625 |

This is a same-method measurement: 91 more statements and 81 more
branches exercised, with three additional executable statements in the
source and unchanged branch/exclusion denominators. The seven newly
complete product modules across these waves are corpus analysis, probe
metrics, sentence boundaries, span evaluation, model cards, paired
probe comparison and frozen-corpus metadata/replay. The new coverage
configuration test checks equivalence of canonical and integration
reporting scope.

Implementation `d9a39df` adds a small independently repeatable synthetic
assessment experiment; `94fe5cf` adds CLI, optional-rendering and resource
diagnostic behavioral tests. The [competitive evidence](COMPETITIVE_EVIDENCE.md#executed-cpu-comparison-attempted-versus-scored-denominators)
includes a pinned execution of the actual AITextJury score evaluator on
a roster of 1,000 synthetic endpoints. That evaluator's candidate row
contains only 50 scores and has AUROC 1.0, with FPR resolution 0.04.
The same observations yield 5% class-specific decision coverage in
TextForensics; its preregistered native assessment distinguishes 950
observed abstentions (criteria not met) from 950 failures (incomplete).
This demonstrates full attempted-denominator accounting, not a relative
detector accuracy, latency or scientific superiority claim. Both
comparison runs returned identical JSON bytes; the recorded fixture
result, script and native-side test are committed. No competitor
dependency or data was added to the core.

At `60776ac`, the complete locked subprocess-inclusive suite, using
the committed opt-in configuration, passed **8,796 tests**, seven
skips and 8,986 subtests in 709.56 seconds. Golden output matched.
The measured Python package has 75 source files:

| Measure | First integration run | New integration run |
|---|---:|---:|
| Statements | 24,189/26,743 (90.45%) | 24,263/26,746 (90.72%) |
| Branches | 9,278/10,854 (85.48%) | 9,334/10,854 (86.00%) |
| Combined | 89.02% | 89.35% |
| Missed statements | 2,554 | 2,483 |
| Missed branches | 1,576 | 1,520 |

The measurements include the same source scope and exclusions. The
new integration run covers 74 additional statements and 56 additional
branches compared with the previous integration run, and reaches
complete statement and branch coverage in 24 package files. In
addition to the seven product modules enumerated above, diagnostics
now has every measured statement and branch covered. Rich rendering
has just one remaining measured statement and 11 branch paths.
The predecessor parent-only and new integration results are
reported separately because the configurations and test selections
differ. These percentages describe Python package execution, not
JavaScript coverage, whole-system behavior, or scientific
qualification. The pinned comparison was replayed at this source
tip; all measured fields matched the committed artifact.

Remaining work is ordered by impact, rather than adding artificial tests:

1. Review the exact remaining non-cyber product statements and branch
   paths. Prioritize real contract failures, optional-dependency
   behavior, scientific accounting, and UI output with meaningful
   observable assertions. Never trace fabricated impossible branches
   or alter exclusions to make a coverage percentage appear higher.
2. Revisit remaining numeric type boundaries, particularly oversized
   integer conversions in calibration and runtime metrics. Confirm
   independent source and outcome accounting across public readers
   and preserve archive compatibility. Add tests for actual I/O
   failures and unsupported regimes. Keep raw score and probability
   semantics distinct.
3. Keep coverage results, full test logs and locked environments
   reproducible; report statement, branch and combined values
   independently. Optional models and out-of-scope capabilities
   remain visibly uncovered until genuinely exercised. A single
   measurement is not an argument to change the canonical gate.
4. Expand the comparative evaluation only on equivalent questions
   and the same licensed held-out source groups. The current direct
   experiment is an audit-interface comparison, not an empirical
   detection leaderboard. Use the preregistered protocol before
   making claims about false-positive resistance, recall, detector
   speed, calibration, or reviewer utility.

GPU/model qualification, the external frozen corpus and independent
held-out human FPR and hosted Core remain unfulfilled. The owner retains
the release decision; nothing was published as a package or release.

### Executable coverage, calibration reader contracts, and competitive evidence

Implementation `8136f77` corrects a mismatch between scientific record
construction and deserialization. Before the fix, a stored Boolean,
numeric string, or fractional sample count could be coerced to an
integer; Boolean or string range endpoints and pair-list parameters
could also bypass the constructor's input type validation. Sixteen
new regression cases reproduced failures on the earlier implementation.
The reader now delegates these values to the validated constructors;
valid current and legacy curves retain their mapping, and the historical
zero count default for a missing curve count is preserved. A dataset
reference still requires a positive integer count.
[Calibration contract](CALIBRATION.md#12-probability-calibration)

Additional CPU tests cover empty cohorts and their denominators,
sentence and span inputs, corpus statistics, diffs, legacy explanation
reconstruction, native-study registration and plan constraints, model
card export and nested record validation, and paired-probe slice
selection. The five focused modules passed 580 cases. All 6,977
mutation proof IDs, categories, reasons and occurrence indices remain
unchanged. The modified calibration reader's three affected proof
sites were rechecked against 10 dataset-reference and two 600-case
curve grids; every outcome matched its corresponding equivalent
variant. The normal full regression also passed with the reanchored proof set.

The ordinary clean, locked Python 3.12.3 run at the previous
implementation `e722b7e` measured 23,952/26,743 statements (89.56%) and
9,148/10,854 branches (84.28%). CLI tests that spawn Python interpreters
do not contribute their child execution to that parent-only result.
A three-test CLI pilot on `4f46a3b` measured 87 CLI statements and zero
branches in the parent; tracing and combining the same child execution
measured 532 CLI statements and 41 branches. This is a measurement
improvement, not new behavioral coverage. The opt-in configuration
maintains the exact same package scope, reporting exclusions, branch
setting and existing 75% gate. The ordinary Core configuration remains
unchanged for historical comparability.
[Reproduce executable coverage](https://github.com/strmt7/TextForensics/blob/main/CONTRIBUTING.md#measure-executable-coverage)

The clean locked full suite at `8136f77` passed **8,703 tests**,
seven skipped tests, and 8,986 subtests in 726.14 seconds, an increase
of 73 passing tests over the preceding CPU checkpoint. Golden output
reproduced. Combining the successful subprocess run produced coverage
over the same 75 source files, 26,743 statements and 10,854 branches:

| Coverage measure | Previous parent-only | New subprocess-inclusive |
|---|---:|---:|
| Statements | 23,952/26,743 (89.56%) | 24,189/26,743 (90.45%) |
| Branches | 9,148/10,854 (84.28%) | 9,278/10,854 (85.48%) |
| Combined | 88.04% | 89.02% |
| Uncovered statements | 2,791 | 2,554 |
| Uncovered branches | 1,706 | 1,576 |

Corpus analysis, probe metrics, sentence-boundary maps and span
measurements now have no measured missing statements or branches.
CLI coverage increased by 185 statements and 79 branches; model-card
coverage increased by 12 statements and 11 branches. Both actual new
tests and more complete tracing contribute to the aggregate change.
The aggregate must not be described as 100% or as an independent
scientific validation. It includes optional and out-of-scope code;
no new exclusions or lower gate were introduced.

Both coverage configurations passed a settings parity check through
Coverage.py's configuration reader. Strict Sphinx, all 27 schemas,
33 claims and 33 documented Python examples passed. The evidence
report card remains byte-identical.

The [competitive evidence and comparison protocol](COMPETITIVE_EVIDENCE.md)
reviews six documented comparators, including local calibrated detector
workbenches, commercial mixed-origin interfaces, writing replay and
peer-reviewed explanation research. The compact replay returned 46
passed cases at `8136f77`, exercising six audit axes. It establishes
software behavior, not detection performance relative to those
competitors. The proposed head-to-head design records denominators,
independent source groups, version identities, statistical decision
criteria, reviewer utility and runtime cost. Preflight sample size for
a six-slice 1% human FPR study is at least 615 independent paired source
endpoints per slice even with zero false positives; other policy
criteria or nonzero error may require larger cohorts. No competitive
accuracy, FPR, latency or reviewer-utility advantage has yet been
established by an independent, same-cohort comparison.

Next implementation steps, in order:

1. Review the new coverage JSON by user-visible operation. Add real
   product behavior regressions for malformed data and scientific
   accounting, especially longitudinal probe metrics and manifest
   shape, model-card serialization, mixed-origin withholding and
   report diagnostics. Compare exact statement and branch denominators
   to distinguish new test execution from child-process measurement.
2. Correct genuine contract discrepancies discovered in that review.
   In particular, verify that probe labels and outcome accounting do
   not normalize Boolean/float labels or count an unknown verdict as
   a completed decision. Keep baseline proof records and archived
   valid artifacts unless a measured behavior change requires an
   explicitly reviewed correction. Do not manufacture paths or alter
   exclusions to attain a nominal 100%.
3. Keep the full core and optional installation matrix, golden artifact
   replay, strict documentation, package reproducibility, and
   claim/schema gates. Distinguish optional hardware/dependency paths,
   intentionally unreachable defensive conditions, and work outside
   the current non-cyber scope from genuine missed product branches.
4. Once independent owner-approved evaluation cohorts and exact model
   revisions are available, register the comparison study before
   evaluation. Run CPU-compatible comparators where permitted; defer
   GPU-dependent candidates to the owner. Acquire frozen probe files
   through the documented procedure. Do not change the independent
   evidence report card until qualified evaluation supports it.

The owner retains release authority. GPU qualification, complete frozen
corpus cache, independent held-out human FPR, and a green hosted Core
run remain open. The source commit before this change's work
(`4f46a3b`) has successful hosted mutation, reproducibility, semver and
container workflows; hosted CI as a whole is not green.

### Independent semantic consistency records and checker inputs

A further CPU contract review reproduced aliasing in the semantic
consistency report: editing nested caller metadata or an exported
finding could alter the retained result. Implementation `e722b7e`
copies the caller metadata and the exported findings, details and
metadata independently. Valid report values are unchanged. The
segment target remains a positive integer even after assignment, and
invalid assignments leave its previous value intact. The checker
rejects nontext input or a nontext language declaration and requires a
metadata mapping with string keys; blank text still yields insufficient
support and an unknown risk. No score, threshold, support floor or
scientific claim was changed.

The existing consistency aggregate currently averages five clamped
variation terms, including the hapax-ratio term twice. It remains a
heuristic rather than a calibrated authorship measure. Any future
reweighting needs an explicitly versioned comparison with held-out
evidence rather than a silent deduplication during refactoring.

The 21 new regressions failed against the preceding source and passed
with the correction. Focused source and installed-wheel checks each
passed 121 tests. All 152 semantic mutation sites revalidated at their
unchanged source spans; one operator occurrence moved from 10 to 11
because a language type check precedes the original condition. The four
proof checks passed with 8,064 subtests. All 6,977 proof identities,
categories and reasons remain unchanged.

The distributions reproduced at epochs 1704067200 and zero. All 27
packaged schemas and 107 unchanged runtime members matched the
previously published wheel. Each Python 3.11–3.15 wheel installation
and the Python 3.15 source installation replayed seven complete
semantic report and summary fixtures byte-for-byte on the same
interpreter, verified invalid input handling and checked independent
nested exports. The cumulative archived localization, sampling,
interval, paired-score, agreement, model-card, metrics and Rich
case replays also passed again on all six installation contexts.
A combined installed CPython 3.12 regression passed
2,177 tests and 234 subtests, with two optional Prometheus parser
skips; the loaded product modules came from the installed wheel.
[Python consistency guide](PYTHON_API.md#read-built-in-analysis-diagnostics) · [Implementation](https://github.com/strmt7/TextForensics/commit/e722b7e3815d1d5f5b0d22cd0e43786009a6d1cd)

The refreshed census tokenized and compiled
423 tracked Python files
(296,613 lines), parsed the structured
documents and checked six JavaScript files. All 70 parameterized root
exports retain documented arguments, and the 75-module package graph
remains acyclic at module and class scope. The implementation passed
8,630 tests and 8,986 subtests on hash-pinned CPython 3.12.14
with seven expected skips. Combined coverage reached 88.04%
against the 75% gate, and the golden case matched.

The preceding published documentation checkpoint `b91c5b4` passed
14 of 19 hosted CI jobs, including all six OS smoke cells.
Reproducibility, mutation and semver passed; the five hosted Core jobs
stopped at pre-commit and skipped coverage. Container was not triggered
for the documentation-only revision. The hosted gate remains separate
from local passing qualification.
[CI](https://github.com/strmt7/TextForensics/actions/runs/47511413924) · [Reproducibility](https://github.com/strmt7/TextForensics/actions/runs/47511413957) · [Mutation](https://github.com/strmt7/TextForensics/actions/runs/47511413910) · [Semver](https://github.com/strmt7/TextForensics/actions/runs/47511413918)

### Published checkpoint replay and local core performance

The published checkpoint `78f9e1a` was rebuilt reproducibly and
its source identity verified from a fresh installation. The 108
non-provenance package members matched implementation `b17edfe`
byte-for-byte. The exact published wheel repeated the combined
2,101-test installed regression (234 subtests, two optional Prometheus
parser skips) and the real MCP stdio localization session before push.

A local synthetic CPU comparison used the installed wheels at
`bd915cc` and `78f9e1a` on the same CPython 3.12 host,
with pinned test dependencies and identical workload source. It ran
`tests/test_performance.py` with `--benchmark-only`,
`--benchmark-min-rounds=10` and `--benchmark-max-time=0.25`, in
three alternating trials per wheel. The table compares the median
of the three per-trial medians.

| Workload | Baseline median (ms) | Candidate median (ms) | Ratio |
| --- | ---: | ---: | ---: |
| Scan, 100 words | 0.445 | 0.432 | 0.972 |
| Scan, 1,000 words | 2.967 | 2.909 | 0.980 |
| Scan, 10,000 words | 27.828 | 27.243 | 0.979 |
| Detector execution, 100 words | 0.517 | 0.509 | 0.984 |
| Detector execution, 1,000 words | 3.000 | 3.014 | 1.004 |
| Detector execution, 10,000 words | 27.688 | 28.274 | 1.021 |
| Report, 100 words | 7.996 | 8.250 | 1.032 |
| Report, 1,000 words | 18.591 | 18.756 | 1.009 |
| Report, 10,000 words | 120.034 | 120.949 | 1.008 |
| Case export, 100 words | 11.140 | 10.754 | 0.965 |
| Case export, 1,000 words | 21.231 | 21.841 | 1.029 |
| Case export, 10,000 words | 121.752 | 125.159 | 1.028 |

All 12 measured workloads stayed within the existing 1.20 slowdown
threshold; ratios ranged from 0.965 to 1.032. This describes
the local synthetic CPU workloads, not a detector-performance claim
or qualification of the owner's hardware.
[Starting checkpoint](https://github.com/strmt7/TextForensics/commit/bd915ccbe42fd2d21804006fb416728ff71a2c70) · [Published tested checkpoint](https://github.com/strmt7/TextForensics/commit/78f9e1ac78915d0b0534ae006977b03e2ba9f95e)

The exact published checkpoint passed all six Linux, macOS and Windows
smoke cells, with 14 of 19 CI jobs successful. Container,
reproducibility, mutation and semver completed successfully. The five
hosted Core jobs stopped at the pre-commit step and did not run or
upload coverage. The existing hosted Core gate remains unresolved;
the passing local full suite is separate evidence.
[CI](https://github.com/strmt7/TextForensics/actions/runs/47510912238) · [Container](https://github.com/strmt7/TextForensics/actions/runs/47510912196) · [Reproducibility](https://github.com/strmt7/TextForensics/actions/runs/47510912320) · [Mutation](https://github.com/strmt7/TextForensics/actions/runs/47510912374) · [Semver](https://github.com/strmt7/TextForensics/actions/runs/47510912241)

### Rolling metrics and cumulative CPU product qualification

Implementation `b17edfe` requires a non-negative integer
rolling retention duration that is usable with the monotonic clock's
floating-point timestamps. The mutable window property validates a
new duration before assignment and coordinates it with the collector
lock. A zero-second window retains no observations, as before.
Percentile queries require a finite, non-Boolean number in [0, 100].
Previously, a negative percentile could select a latency from the end
of the sorted samples and a percentile over 100 silently selected the
maximum. Invalid queries now fail before expiring observations.
The percentile index rule, valid window changes, and request/error
rate calculations remain unchanged.

The focused source and installed checks each passed 135 tests with
two expected optional Prometheus parser skips. All 57 diagnostics
proof sites revalidated, of which 36 needed coordinate or fingerprint
refresh. The four proof and annotation-invariant checks passed with
8,064 subtests. The distributions reproduced at epochs 1704067200
and zero. All 27 schemas and 107 unchanged runtime package members
matched the preceding wheel. Each Python 3.11–3.15 wheel installation
and the Python 3.15 source installation matched 25 archived rolling
metrics observations and rejected invalid query and window inputs.
[Runtime diagnostics guide](PYTHON_API.md#record-local-diagnostics-and-export-metrics) · [Implementation](https://github.com/strmt7/TextForensics/commit/b17edfee96b9a17bb40646d702324c99ec6b75ea)

**Cumulative installed-product check.** The CPython 3.12 installed
wheel passed 2,101 tests and 234 subtests across benchmark and
calibration, evidence and drift, saved paired diagnostics, native
studies, report assembly, model cards, agreement, localization, Rich,
CLI, HTTP, MCP and browser workflows. The two skips were optional
Prometheus parser checks. A copy of the exact tracked v1 manifest
enabled its consistency test from the isolated test directory; no
approved corpus text or holdback data was supplied. Both parent and
subprocess import checks verified the installed package. A real MCP
stdio session verified its localization schema, a complete valid
response and all eight invalid group sizes.

The final implementation wheel and source archive were then installed
again on the same six runtime contexts. Each ran the archived
localization, dataset sampling, mixed-origin, interval, paired-score,
agreement, model-card and rolling-metrics checks from this
continuation, with same-interpreter comparison files from the preceding
revisions. After installing the pinned Rich dependencies, each also
displayed every archived case limitation and replayed deterministic
plain/Rich case export parity. All six cumulative runs passed.

Compared directly with the published starting checkpoint `bd915cc`,
97 of its 109 runtime package members remain byte-identical. Ten
runtime modules and the two source-identity records changed; one
private optional MCP adapter was added. No member or schema was
removed. All 6,977 mutation proof identities, categories and reasons
remain intact across the continuation, with three verified number
occurrence refreshes (two dataset sites and one Rich site).
The recorded scientific verification document and report card remain
unchanged; synthetic regression fixtures are not new scientific evidence.

The exact-source census tokenized and compiled
423 tracked Python files
(296,518 lines), parsed all tracked structured
documents and checked all six JavaScript files. All 70 parameterized
root exports document their arguments, and the maintained product
documentation test covers 47 modules. The 75-module import graph
remains acyclic at module and class scope. This is structural and
regression evidence, not a claim that every possible behavior is
correct.

The implementation passed 8,609 tests and 8,986 subtests on
hash-pinned CPython 3.12.14 with seven expected skips. Combined coverage
reached 88.03% against the 75% gate, and the golden case
matched its fixture.

All reproduced non-cybersecurity product regressions identified in
this continuation have been addressed and qualified locally. The
approved frozen corpus inputs are still absent for both 1.0.0 and
2.0.0 in the default cloud cache. Held-out human false-positive
qualification, the owner's hardware qualification, and the hosted
Core gate remain separate requirements. No model was trained or
released, and the existing evidence claims were not promoted.

### Valid agreement observations and reloadable model cards

Implementation `e83d9cb` validates a supplied ensemble probability
as a finite non-Boolean numeric value in [0, 1] with a nonblank string
calibration ID. Previously, True became a probability of one and an
empty calibration identifier was accepted. The checks establish input
validity, not whether the claimed calibration is scientifically usable.

Pairwise, multi-detector and matrix agreement functions now require
ordered sequences of textual category labels or missing observations.
Previously, a string could count as separate characters, integer labels
could be converted into categories, and unordered collections could
be treated as aligned observations. The pipe character is reserved for
serialized confusion keys: two distinct label pairs must not merge into
one count. Detector identifiers are nonblank strings. Blank labels,
the two abstention spellings, normalized case and whitespace, and the
existing Cohen/Fleiss calculations remain unchanged for valid inputs.

Model card JSON export validates the exact encoded representation
against its reader before returning or publishing it. A card with a
Boolean metric previously saved successfully and failed on reload.
Markdown review rendering uses the same validation. Oversized numeric
measurements in the reader now report ValueError, rather than leaking
OverflowError. The save methods retain the previous JSON or Markdown
file and do not create a new invalid artifact. Tests also cover reversed
confidence intervals and inconsistent evaluation split ratios.

The focused source and installed checks each passed 253 tests and
56 subtests, including report assembly and executable documentation.
All 175 consensus and model-card proof sites revalidated: coordinates
or fingerprints changed for 137 consensus and 27 model-card entries;
the remaining 11 already matched. All 6,977 identities, occurrence
indexes, categories and proof reasons were preserved. The four
proof and annotation-invariant checks passed with 8,064 subtests.
[Agreement guide](PYTHON_API.md#inspect-detector-agreement-on-shared-texts) · [Model card guide](PYTHON_API.md#save-a-detector-model-card) · [Implementation](https://github.com/strmt7/TextForensics/commit/e83d9cb18ebb90279123e016169cce93fc1dce4a)

The distributions reproduced at epochs 1704067200 and zero,
preserving all 27 packaged schemas and 106 unchanged runtime package
members. The installed wheel matrix on Python 3.11–3.15 and source
installation on Python 3.15 checked source identity and dependency
consistency. Each interpreter matched the preceding package's 20
family consensus records, six agreement matrices with statistics,
and two synthetic model cards in both JSON (two indentation settings)
and Markdown. The saved-card failure checks confirmed that no invalid
artifact appeared. These are regression fixtures, not detector claims.

The source census tokenized and compiled 423
tracked Python files (296,432 lines) and parsed the
tracked structured documents and JavaScript. All 70 parameterized root
exports retain documented arguments, and the 75-module graph remains
acyclic at module and class scope.

The implementation passed 8,590 tests and 8,986 subtests on
hash-pinned CPython 3.12.14 with seven expected skips. Combined coverage
reached 88.02% against the 75% gate, and the golden case
matched its fixture.

Published agreement/model-card checkpoint `8b70480` passed 14 of 19 CI
jobs, including all six Linux, macOS and Windows smoke cells.
Container, reproducibility, mutation and semver passed. All five
hosted Core jobs again stopped at pre-commit and skipped coverage.
The host-side gate remains separate from the passing local suite.
[CI](https://github.com/strmt7/TextForensics/actions/runs/47509717915) · [Container](https://github.com/strmt7/TextForensics/actions/runs/47509717919) · [Reproducibility](https://github.com/strmt7/TextForensics/actions/runs/47509717946) · [Mutation](https://github.com/strmt7/TextForensics/actions/runs/47509718015) · [Semver](https://github.com/strmt7/TextForensics/actions/runs/47509717918)

### Consistent interval, segment and paired measurement inputs

Implementation `ca86246` validates the three public interval
helpers before computing overlaps and matching. For example, overlapping
reference ranges [0, 4) and [2, 6) formerly gave eight common code
points for a six-code-point target. All range collections now require
ordered, disjoint half-open integer ranges. The interval measurement
also checks the shared source length and requires an ordered sequence
of distinct rational thresholds in (0, 1]. Positive-length adjacent
ranges and the declared threshold order remain valid.

Mixed-origin segment evidence rejects Boolean, nonnumeric, non-finite
and out-of-scale scores, and negative or noninteger word counts.
Previously, infinity could become a directional label and NaN could
look like an ordinary abstention. The same validation applies to the
report builder, including segments that would otherwise be too short.
The existing score cutoffs and 20-word boundary are unchanged.
The paired KS diagnostic rejects ambiguous collection types (including
byte-valued pairs and mappings) and unrepresentable score values before
randomization; valid paired and group assignments remain unchanged.

Synthetic interval tests enumerated all 34 disjoint range collections
over four code points, including adjacent ranges, and compared all
1,156 pairs against independent code-point sets and an exhaustive
matching cardinality oracle at the three default thresholds. The
focused source and installed checks each passed 133 tests and 48
subtests, including CLI mixed-origin range replay over file, text and
standard-input transports, sentence boundaries and saved paired-run
diagnostics. All 72 mixed-origin proof spans mapped exactly after the
source refresh, with no occurrence, identity, reason or category
changes; the four proof and annotation-invariant checks passed with
8,064 subtests.
[Range guide](PYTHON_API.md#compare-sentence-ranges-in-one-representation) · [Paired score guide](PYTHON_API.md#compare-paired-scores-with-known-source-groups) · [Implementation](https://github.com/strmt7/TextForensics/commit/ca86246dc7fd280f9c1378fa2f9e64f567d35b8f)

The distributions reproduced at epochs 1704067200 and zero. All 27
packaged schemas and 105 unchanged runtime package members matched
the preceding wheel. Python 3.11–3.15 wheel installations and Python
3.15 source installation verified the source identity and dependency
consistency, then matched each of 44 archived records against the
preceding package on the same interpreter: six complete mixed-origin
reports, 28 boundary verdict examples, four interval measurements and
six exact/sampled paired diagnostics. The checks reject invalid
measurements without revising the archived scientific evidence.

The source census tokenized and compiled 423
tracked Python files (296,213 lines), parsed the
JSON, JSONL, TOML and YAML documents and checked all six JavaScript
files. All 70 parameterized root exports document their arguments.
The 75-module graph remains acyclic at module and class scope.

The implementation passed 8,549 tests and 8,969 subtests on
hash-pinned CPython 3.12.14 with seven expected skips. Combined coverage
reached 88.00% against the 75% gate, and the golden case
matched its fixture.

Published interval checkpoint `4d9fec1` passed 14 of 19 CI jobs,
including all six Linux, macOS, and Windows smoke cells. Container,
reproducibility, mutation, and semver completed successfully. The five
hosted Core jobs again stopped at pre-commit and skipped coverage.
[CI](https://github.com/strmt7/TextForensics/actions/runs/47508451267) · [Container](https://github.com/strmt7/TextForensics/actions/runs/47508451181) · [Reproducibility](https://github.com/strmt7/TextForensics/actions/runs/47508451211) · [Mutation](https://github.com/strmt7/TextForensics/actions/runs/47508451310) · [Semver](https://github.com/strmt7/TextForensics/actions/runs/47508451191)

### Consistent localization and dataset sampling numeric contracts

Implementation `23f92e6` validates integer group sizes for the
Python localization and anomaly functions and strict positive integer
group sizes at the MCP tool boundary. Previously, Boolean group sizes
were accepted by direct localization, fractional groups failed with
TypeError, and MCP coerced Boolean or string values to integers. An
anomaly cutoff of True produced a record rejected by its own JSON
schema; an oversized integer raised OverflowError. The shared numeric
validators now reject these values before analysis and preserve the
declared numeric type for valid cutoffs. The real MCP tool advertises
the integer minimum of one and retains its default of four. The typed
adapter imports with the optional MCP dependencies rather than
assigning annotations dynamically; the full-suite mutation invariant
remains enforced.

Dataset sampling now validates non-negative integer offsets and page
lengths, positive integer sample counts and split totals, and the
existing page and split size limits before requesting rows. Previously,
Boolean counts could be accepted and a fractional split total could
produce floating-point indexes. The deterministic index formula and
licence checks remain unchanged. The [official Dataset Viewer rows
API](https://huggingface.co/docs/dataset-viewer/en/rows) documents the
100-row maximum. All sampling regressions used local mocks; no source
dataset was fetched, updated or rescored.

The focused source and installed-wheel checks each passed 75 tests and
61 subtests. The installed MCP stdio session negotiated protocol
2025-11-25, verified the group-size schema and a valid tool response
against the Python API, and rejected all eight invalid input examples.
All 90 existing dataset mutation sites retained the same source spans
and proof reasons after coordinate refresh. Two number occurrences
moved from 210/211 to 214/215; all 6,977 proof identities and categories
were retained. The four proof and annotation-invariant checks passed with 8,064 subtests.
[Localization guide](OPERATIONS.md#interpreting-localized-anomalies) · [Sampling guide](probe-corpus/README.md#verify--rebuild) · [Implementation](https://github.com/strmt7/TextForensics/commit/23f92e659fde6d5fc59cc468ee9f9fed69a1d4f1)

The distributions reproduced at epochs 1704067200 and zero, preserving
all 27 schemas and 104 unchanged previous runtime package members,
with one new private optional adapter. All Python
3.11–3.15 wheel installations and the Python 3.15 source installation
checked package identity and dependency consistency and matched 15
archived localization records against the preceding wheel on the
same interpreter. The installed checks also confirmed deterministic
strided indexes and rejection before any row request. Replaying across
different interpreter versions revealed pre-existing low-order
floating-point differences in entropy; Python 3.12 changed the
floating-point [summation algorithm](https://docs.python.org/3.12/library/functions.html#sum).
The within-interpreter comparisons are exact; the archived scoring
algorithm and measurements have not been changed.

The exact-source census tokenized and compiled 423 tracked Python files (295,984 lines), parsed the JSON, JSONL, TOML and YAML documents, and checked all 6 JavaScript files. All 70 parameterized root exports document their arguments, with no mismatches among existing argument sections. The 75-module graph remains acyclic at module and class scope. This is a structural audit, not a claim of exhaustive behavioral proof.

The implementation passed 8,508 tests and 8,937 subtests on
hash-pinned CPython 3.12.14 with seven expected skips. Combined coverage
reached 87.99% against the 75% gate, and the golden case
matched its fixture.

Published numeric-input checkpoint `831b9c5` passed 14 of 19 CI
jobs, including all six Linux, macOS and Windows smoke cells.
Container, reproducibility, mutation and semver workflows passed.
The five hosted Core jobs stopped at pre-commit and skipped coverage.
This remains a separate host-side release gate.
[CI](https://github.com/strmt7/TextForensics/actions/runs/47507141521) · [Container](https://github.com/strmt7/TextForensics/actions/runs/47507141287) · [Reproducibility](https://github.com/strmt7/TextForensics/actions/runs/47507141420) · [Mutation](https://github.com/strmt7/TextForensics/actions/runs/47507141307) · [Semver](https://github.com/strmt7/TextForensics/actions/runs/47507141527)

### Complete limitations and explicit reliability in Rich terminal output

Implementation `0cf2889` displays every nonempty case limitation
in full. The previous Rich tree truncated limitations at 60 characters
and omitted entries after the third, including part of the false-positive
and false-negative warning in an archived case. The analyzer table now
uses explicit pattern-score and diagnostic-reliability headings, and the
current diagnostic-reliability field takes precedence over the legacy
confidence alias when both are supplied. The report schema and recorded
measurement semantics are unchanged.

The archived case and an actual deterministic CLI case export exercised
the full limitations. Rich and plain CLI exports produced identical
case bytes. The earlier truncation assertion was replaced with a check
of every complete limitation; the analyzer row checks retain exact
cell contents without relying on the old column widths. All 13 affected
Rich mutation sites revalidated, with the one moved number-operator
occurrence changing from 29 to 25 after removing the two slice bounds.
All 6,977 proof identities, reasons, and categories were preserved.
[Terminal output guide](OPERATIONS.md#case-replay) · [Implementation](https://github.com/strmt7/TextForensics/commit/0cf288978929ae1881ffce79a66c0083630b9569)

The focused product and documentation checks passed 96 tests, including
the three new regressions. The same 96 tests passed on the installed
Python 3.12 wheel with pinned dependency libraries. Every loaded
TextForensics module resolved within the wheel. Each Python 3.11–3.15
wheel installation and the Python 3.15 source installation first checked
the core import without Rich, then installed the pinned Rich 15.0.0
and its three dependencies, replayed the archived case, and compared
deterministic Rich and plain CLI output artifacts. The distributions
reproduced at epochs 1704067200 and zero. All 27 schemas and 106
unchanged runtime package members matched the preceding wheel.

The implementation passed 8,488 tests and 8,885 subtests on
hash-pinned CPython 3.12.14 with seven expected skips. Combined coverage
reached 87.99% against the 75% gate, and the golden case
matched its fixture.

Published Rich checkpoint `d97522b` passed 14 of 19 CI jobs,
including all six Linux, macOS and Windows smoke cells. Container,
reproducibility, mutation and semver workflows passed. The five hosted
Core jobs stopped at pre-commit and did not run or upload coverage.
This remains a separate host-side release gate.
[CI](https://github.com/strmt7/TextForensics/actions/runs/47504663105) · [Container](https://github.com/strmt7/TextForensics/actions/runs/47504663091) · [Reproducibility](https://github.com/strmt7/TextForensics/actions/runs/47504663142) · [Mutation](https://github.com/strmt7/TextForensics/actions/runs/47504663087) · [Semver](https://github.com/strmt7/TextForensics/actions/runs/47504663168)

### Read-only documentation reanchor planner and installed product qualification

Implementation `b92f749` adds a developer tool that proposes
source-coordinate and function-fingerprint changes for documentation
or formatting-only edits. It compares executable syntax trees, checks
the prior proof against its original source, matches the same operator
occurrence and source text in the current source, and checks the
proposed entry with the ordinary validation code. The baseline
structure and source-context checks are shared with the mutation
runner. It writes no repository files, refuses executable changes and
invalid prior entries, and does not authorize new equivalences.

The historical collaboration docstring revision matched all 116 live
proof records, including 115 proposed updates. An unchanged benchmark
module returned 236 checked entries and no updates, and the observatory
indentation-only correction returned 299 checked entries and no updates.
All 6,977 recorded proof entries validated against the refactored
runner. Four synthetic planner tests and the full mutation and
documented-example group passed 108 tests and 8,116 subtests. Neither
the baseline nor the runtime source was changed.
[Contributor command and review steps](https://github.com/strmt7/TextForensics/blob/main/CONTRIBUTING.md#verify-the-exact-revision) · [Implementation](https://github.com/strmt7/TextForensics/commit/b92f749430ba8fe4db56f0e979341ccbf35c980f)

The exact Python 3.12 wheel passed a combined product suite of 1,663
tests and 79 subtests. This included benchmark and fingerprint readers,
calibration and thresholds, API, MCP and browser collaboration,
documented examples, probe corpus and history, paired and native
assessments, mixed-origin and span evaluation, and Git/DOCX process
provenance. Three service-context tests exercised interface parity.
Pinned dependency libraries were supplied to the installed test
process and its CLI subprocesses; two schema-validation subprocess
checks initially lacked that optional dependency, and passed on
the complete rerun. Every loaded TextForensics module and the
subprocess import resolved within the installed wheel.

The real MCP stdio interface listed 20 tools and completed analysis,
report, case and valid/invalid fingerprint calls. The installed CLI
reproduced the archived case verification bytes. All 107 unchanged
runtime package members and all 27 packaged schemas matched the
preceding wheel; the two build provenance records identified the new
source. Wheels on Python 3.11–3.15 and a source install on 3.15 repeated
the archived fit/evaluation replay. Both distributions reproduced at
epochs 1704067200 and zero.

The implementation passed 8,485 tests and 8,885 subtests on
hash-pinned CPython 3.12.14 with seven expected skips. Combined coverage
reached 87.99% against the 75% gate, and the golden case
matched its fixture.

The phase-level status map and remaining work plan distinguish the
software checkpoint from the scientific and owner qualification gates.
A December 5 recheck found no frozen manifest, corpus text or holdback
label file in the default cache for either version 1.0.0 or 2.0.0.
The installed software checks use synthetic or archived product
fixtures, not a new held-out detector-performance measurement.
[Implementation status map](IMPLEMENTATION_PLAN.md#current-implementation-status) · [Current release gates](REMAINING_WORK_PLAN.md#current-cpu-status-and-release-gates)

Published checkpoint `bd915cc` passed 14 CI jobs, including all six
Linux, macOS, and Windows smoke cells. Reproducibility, mutation,
and semver passed. The Container workflow was not triggered for the
developer-tool and documentation-only revision. The preceding
`22b7efa` Container and mutation workflows completed successfully.
The five hosted Core jobs on `bd915cc` stopped at pre-commit and
skipped coverage upload.
[CI](https://github.com/strmt7/TextForensics/actions/runs/47501880980) · [Reproducibility](https://github.com/strmt7/TextForensics/actions/runs/47501881097) · [Mutation](https://github.com/strmt7/TextForensics/actions/runs/47501881315) · [Semver](https://github.com/strmt7/TextForensics/actions/runs/47501881000)

### Archived fit and evaluation numerical contracts

Implementation `a14c641` checks the finite numeric fields at
the fit-artifact boundary. Both legacy readers preserve omitted and
null optional rate metadata, while rejecting supplied nonnumeric or
out-of-range rates and non-finite ancillary values. Oversized integer
cutoffs now produce a field diagnostic instead of escaping as an
overflow exception. The independent calibration verifier rejects an
unrepresentable cutoff or an invalid supplied legacy target FPR without
changing the report fields for a valid archived fit.

The threshold-selection and evaluation serializers check numeric
cutoffs and measured rates before producing v1 or v2 records. These
checks do not fit new thresholds or certify a manually constructed
record's scientific validity. The original tie rules and independent
verification remain in place.
[Artifact loading and validation](CALIBRATION.md#43-artifact-loading-and-validation) · [Implementation](https://github.com/strmt7/TextForensics/commit/a14c641aa70b5ca11bd579d1bde42af079169a49)

All 236 benchmark, 588 calibration and 130 independent verifier mutation
sites revalidated. Of these, 36 benchmark, 588 calibration and 21
verifier entries had changed coordinates or function fingerprints.
All 6,977 proof identities, reasons, categories and operator occurrences
were preserved. The focused product suite passed 740 tests, including
78 new rate and reader checks, and the three proof-validation tests
passed 8,018 subtests.

The Python 3.12 wheel passed the same 740 product tests with five
subtests using the exact locked environment's dependency libraries.
Every loaded TextForensics module resolved within that wheel. Wheel
installs on Python 3.11–3.15 and a source install on 3.15 replayed
five earlier synthetic fit, selection and evaluation artifacts. The
legacy fit record and its verification output matched the archive, and
the v1/v2 selection and evaluation fields matched after excluding
their regenerated timestamps and selection record hashes. Invalid
rates, malformed metadata and unrepresentable cutoffs were rejected.
The distributions reproduced at epochs 1704067200 and zero and all
27 packaged schemas were unchanged.

The implementation passed 8,481 tests and 8,885 subtests on
hash-pinned CPython 3.12.14 with seven expected skips. Combined coverage
reached 87.95% against the 75% gate, and the golden case
matched its fixture. Two interrupted attempts are retained separately;
the recorded result is the completed run from the same clean source
revision. These synthetic checks are not detector-performance evidence.

Published checkpoint `22b7efa` passed 14 CI jobs, including all six
Linux, macOS, and Windows smoke cells. Container, reproducibility, and semver passed;
mutation was still running when recorded.
The five hosted Core jobs stopped at pre-commit and skipped coverage
upload.
[CI](https://github.com/strmt7/TextForensics/actions/runs/47500725468) · [Container](https://github.com/strmt7/TextForensics/actions/runs/47500725462) · [Reproducibility](https://github.com/strmt7/TextForensics/actions/runs/47500725479) · [Mutation](https://github.com/strmt7/TextForensics/actions/runs/47500725459) · [Semver](https://github.com/strmt7/TextForensics/actions/runs/47500725383)

### Numeric benchmark inputs and persistent API documentation checks

Implementation `f536290` validates score cutoffs and legacy
target-FPR inputs before reading or scoring a dataset. The fixed
benchmark and threshold-evaluation APIs now share the finite-number
contract: Booleans, numeric strings, nulls, non-finite numbers, and
integers too large for the scoring scale are rejected with a field
diagnostic. Valid integer and fractional values retain their existing
serialized types, and the threshold selection tie policies are unchanged.
The 21 new focused checks cover rejection and successful verification.
[Python threshold guide](PYTHON_API.md#measure-a-fixed-score-threshold) · [Python Boolean type](https://docs.python.org/3.15/library/stdtypes.html#boolean-type-bool) · [Implementation](https://github.com/strmt7/TextForensics/commit/f5362907fbed57aff8470808034462d00f0034c9)

Implementation `e303709` makes the 47-module public product API
audit part of the ordinary runnable-documentation suite. The check
requires argument descriptions for parameterized functions and explicit
constructors, and nonempty result or yield descriptions for annotated
non-`None` returns. Property getters retain their attribute-description
convention. The name and order check shares the same signature extraction.
The audit found one misindented return description in
`DriftObservatory.compare_snapshots`; its indentation correction preserves
the executable syntax tree and every mutation position.
[Contributor conventions](https://github.com/strmt7/TextForensics/blob/main/CONTRIBUTING.md#document-function-contracts) · [Implementation](https://github.com/strmt7/TextForensics/commit/e303709707bfa211787bd3edcc3f511bd9a7a9db)

The proof review validated 236 benchmark and 588 calibration sites,
including 194 benchmark and all 588 calibration entries with updated
coordinates or function fingerprints. Every operator occurrence and all
6,977 proof identities, reasons, and categories remained unchanged.
The three selected proof checks passed 8,018 subtests.

The Python 3.12 installed wheel passed 853 benchmark, calibration,
fingerprint, observatory and documentation tests with 55 subtests,
using the locked environment's dependency libraries. Every loaded
TextForensics module resolved within that wheel. The installed CLI
rejected non-finite decision inputs before the missing dataset read and
reproduced the archived measured fit and fixed-threshold fields.

Wheel installations on Python 3.11–3.15 and a source install on 3.15
replayed seven synthetic cases with integer and fractional inputs.
Their serialized fields matched the earlier installed wheel byte for byte
after excluding the newly generated creation time. Each install also
rejected 21 invalid decision inputs. The distributions reproduced at
epochs 1704067200 and zero, and all 27 packaged schemas were unchanged.

The implementation passed 8,403 tests and 8,885 subtests on
hash-pinned CPython 3.12.14 with seven expected skips. Combined coverage
reached 87.97% against the 75% gate. The golden case matched its
fixture. The staged plan now includes a phase-level status map of the
software scope and remaining qualification or owner decisions.
[Implementation status map](IMPLEMENTATION_PLAN.md#current-implementation-status)

Published checkpoint `1c513aa` passed 14 CI jobs, including all six
Linux, macOS, and Windows smoke cells. Container, reproducibility,
mutation, and semver passed.
The five hosted Core jobs stopped at pre-commit and skipped coverage
upload.
[CI](https://github.com/strmt7/TextForensics/actions/runs/47498581124) · [Container](https://github.com/strmt7/TextForensics/actions/runs/47498581264) · [Reproducibility](https://github.com/strmt7/TextForensics/actions/runs/47498581266) · [Mutation](https://github.com/strmt7/TextForensics/actions/runs/47498581261) · [Semver](https://github.com/strmt7/TextForensics/actions/runs/47498581234)

### Benchmark fingerprint filter metadata

Implementation `45fd2ba` requires the recorded filter metadata
to be an object with finite values, copies nested metadata at
construction, and returns an independent snapshot from `to_dict()`.
Only omitted or explicitly null Python API filter arguments default
to an empty mapping; a serialized filter field must be an object.
Fingerprint publication serializes before creating its output
directory and preserves the previous file after a failed serialization.
The JSON format and valid file and sample hashes are unchanged.
[Python dataset guide](PYTHON_API.md#check-a-dataset-before-measuring-an-operating-point) · [Benchmarking](BENCHMARKING.md#dataset-fingerprints) · [Implementation](https://github.com/strmt7/TextForensics/commit/45fd2ba1806f991f55df39444894d537fe5d5ba0)

All 236 moved benchmark mutation sites retain their operator occurrences,
and all 6,977 proof identities, reasons, and categories remain intact.
The focused suite passed 287 tests and 12 subtests. The same suite
passed on the Python 3.12 wheel using the locked environment's dependency
libraries, with all loaded TextForensics modules resolving inside the
installed wheel. The actual MCP stdio entry point listed 20 tools and
accepted valid filter metadata and rejected an array. The installed CLI
produced file and sample hashes identical to the archived fingerprint
while recording its default empty filter object.

Wheel installs on Python 3.11–3.15 and a source install on 3.15 replayed
the previous wheel's synthetic fingerprint byte for byte, confirmed
independent snapshots, rejected malformed or non-finite filter metadata,
and preserved existing files and absent output parents on a failed save.
Reproducibility passed at epochs 1704067200 and zero and all 27 packaged
schemas remained byte-identical. These are synthetic qualification
inputs, not detector-performance evidence.

The implementation passed 8,380 tests and 8,885 subtests on
hash-pinned CPython 3.12.14 with seven expected skips. Combined coverage
reached 87.97% against the 75% gate. The golden case matched its
fixture.

Published checkpoint `69ed89c` passed 14 CI jobs, including all six
Linux, macOS, and Windows smoke cells. Container, reproducibility,
semver, and mutation passed. The latter completed after the initial
record. The five hosted Core jobs stopped at pre-commit and skipped
coverage upload.
[CI](https://github.com/strmt7/TextForensics/actions/runs/47497384022) · [Container](https://github.com/strmt7/TextForensics/actions/runs/47497384024) · [Reproducibility](https://github.com/strmt7/TextForensics/actions/runs/47497384005) · [Mutation](https://github.com/strmt7/TextForensics/actions/runs/47497383929) · [Semver](https://github.com/strmt7/TextForensics/actions/runs/47497383907)

### Collaboration and diagnostic report API contracts

Implementation `f9add71` documents the 14 collaboration-session
constructor and public methods and the text-diagnostics serialization,
registry, and evaluation interfaces. The descriptions cover arguments,
returned state, capacity errors, coverage, and live stored mappings.
The executable AST of the session manager is unchanged. The diagnostic
report export now makes independent copies of nested detector output
and report metadata, with matching serialized bytes for unedited data.
The Python guide includes an executable snapshot example.
[Python diagnostic example](PYTHON_API.md#export-a-heuristic-humanization-report) · [Python copy semantics](https://docs.python.org/3.15/library/copy.html#copy.deepcopy) · [Implementation](https://github.com/strmt7/TextForensics/commit/f9add716ffcaad6424345f2a129b80a844dbced5)

The structural audit extends the preceding 17-module review to 47 data,
analysis, and application modules. It checked 581 public functions and
named methods. All 422 parameterized entries had `Args`; all 496 annotated
non-`None` results excluding properties had `Returns` or `Yields`.
The audit also checked 21 explicit constructors and found no missing
argument descriptions. The source census compiled 420 tracked Python
files, and all 70 parameterized root exports had `Args` sections.
The argument-name and order check found no mismatches. All 245 moved
mutation sites retained their operator occurrences and all 6,977 proof
identities, reasons, and categories remained intact.
[Earlier module inventory](#frozen-corpus-manifest-field-and-timestamp-contracts)

Wheels on Python 3.11–3.15 and the source install on 3.15 replayed the
archived synthetic diagnostic report byte for byte, verified independent
nested snapshots, and exercised in-memory collaboration creation and
cleanup without optional dependencies. The Python 3.12 wheel also
passed 177 documentation, web application, diagnostic, and service-evidence
tests using the exact locked environment's dependency libraries. Every
loaded TextForensics module resolved within the installed wheel. The real
MCP stdio entry point listed 20 tools and completed three calls; the CLI
reproduced the archived case verification JSON. Both distributions
reproduced at epochs 1704067200 and zero. All 27 packaged schemas were
preserved.

The implementation passed 8,370 tests and 8,883 subtests on
hash-pinned CPython 3.12.14 with seven expected skips. Combined coverage
reached 87.97% against the 75% gate. The golden case matched its
fixture.

Published checkpoint `2aa4cf0` passed 14 CI jobs, including all six
Linux, macOS, and Windows smoke cells. Container, reproducibility,
mutation, and semver passed. The five hosted Core jobs stopped at
pre-commit and skipped coverage upload.
[CI](https://github.com/strmt7/TextForensics/actions/runs/47496019632) · [Container](https://github.com/strmt7/TextForensics/actions/runs/47496019622) · [Reproducibility](https://github.com/strmt7/TextForensics/actions/runs/47496019657) · [Mutation](https://github.com/strmt7/TextForensics/actions/runs/47496019651) · [Semver](https://github.com/strmt7/TextForensics/actions/runs/47496019630)

### Manifest-only transformation and count consistency

Implementation `0d26cba` checks that positive item word counts do
not exceed character counts. When an item records a transformation, its
base digest uses the canonical lowercase representation and differs from
the transformed text digest. The same helper checks the recorded digest
formats across item, group, and source-input metadata.
[Corpus format](probe-corpus/README.md) · [Corpus builder](../scripts/build_probe_corpus.py) · [Implementation](https://github.com/strmt7/TextForensics/commit/0d26cba4152004aca6901919c622160a5ecdfb21)

Each wheel install on Python 3.11–3.15 and the source install on 3.15
reproduced the committed v1 and grouped synthetic v2 manifests and their
manifest-only audit JSON byte for byte. The installed audit rejected
three synthetic inconsistent manifests, left the requested audit output
absent, and preserved their input files. Both package formats reproduced
at epochs 1704067200 and zero. All 27 packaged schema files and all 6,977 mutation
proof records remained identical.

The implementation passed 8,368 tests and 8,883 subtests on
hash-pinned CPython 3.12.14 with seven expected skips. Combined coverage
reached 87.97% against the 75% gate. The golden case matched its
fixture.

The December 5 literature continuation reviewed additional October 2026
research on mixed-origin attribution and context-dependent decision rules.
It records implications for independent source-group evaluation, distinct
content and expression annotations, versioned decision criteria, and the
runtime cost of future evaluation candidates.
[Mixed-origin research](RESEARCH.md#within-document-localization) · [Operating-point research](RESEARCH.md#operating-point-evidence)

Published checkpoint `2e0644e` passed 14 CI jobs, including all six
Linux, macOS, and Windows smoke cells. Container, reproducibility,
mutation, and semver passed. The five hosted Core jobs stopped at
pre-commit and skipped coverage upload.
[CI](https://github.com/strmt7/TextForensics/actions/runs/47494747296) · [Container](https://github.com/strmt7/TextForensics/actions/runs/47494747355) · [Reproducibility](https://github.com/strmt7/TextForensics/actions/runs/47494747280) · [Mutation](https://github.com/strmt7/TextForensics/actions/runs/47494747365) · [Semver](https://github.com/strmt7/TextForensics/actions/runs/47494747334)

### Finite corpus metadata and JSONL contracts

Implementation `3479f69` applies the shared integer and finite-value
checks to frozen corpus metadata. The parser uses one field inventory for
required strings and for optional transformation metadata. Non-finite
numbers in nested source metadata or JSONL records identify their fields
in the diagnostic. Manifest-only verification also reports a non-finite
fingerprint value. Canonical JSON serialization excludes non-finite
numbers, and a failed manifest serialization leaves the existing file intact.
[Corpus format](probe-corpus/README.md) · [Python JSON encoder](https://docs.python.org/3.15/library/json.html#json.JSONEncoder) · [JSON number grammar](https://www.rfc-editor.org/rfc/rfc8259#section-6) · [Implementation](https://github.com/strmt7/TextForensics/commit/3479f694dcd327236aaeef7367bb8575d7f7594c)

Wheel installs on Python 3.11–3.15 and a source install on 3.15 reproduced
both archived manifest formats byte for byte. Each rejected non-finite
provenance and corpus or holdback metadata through the installed API and
CLI. Valid fractional metadata survived replay, and an unsuccessful write
preserved its previous valid manifest. The published v1 text and holdback
files remain unavailable in the cloud cache. Both distributions reproduced
at epochs 1704067200 and zero. All 27 packaged schemas and all 6,977 existing
mutation proof records remained unchanged.

The Python 3.12 wheel also passed 34 documented-example, argument-contract,
and service-evidence tests with the exact locked environment's dependency
libraries supplied to the installed interpreter. All imported
TextForensics modules resolved within the installed wheel environment.
The service checks covered CLI, HTTP, browser/WebSocket, and MCP. The
installed MCP entry point listed 20 tools and completed three real stdio
calls for analysis, report, and case generation. The installed CLI
reproduced the archived golden case verification JSON byte for byte.
[Executable Python examples](PYTHON_API.md) · [Installed operation checks](INSTALLATION.md)

The implementation passed 8,363 tests and 8,883 subtests on
hash-pinned CPython 3.12.14 with seven expected skips. Combined coverage
reached 87.96% against the 75% gate. The golden case matched its
fixture.

Published checkpoint `392bbe6` passed 14 CI jobs, including all six
Linux, macOS, and Windows smoke cells. Container, reproducibility,
mutation, and semver passed. The five hosted Core jobs stopped at
pre-commit and skipped coverage upload.
[CI](https://github.com/strmt7/TextForensics/actions/runs/47493523593) · [Container](https://github.com/strmt7/TextForensics/actions/runs/47493523548) · [Reproducibility](https://github.com/strmt7/TextForensics/actions/runs/47493523513) · [Mutation](https://github.com/strmt7/TextForensics/actions/runs/47493523564) · [Semver](https://github.com/strmt7/TextForensics/actions/runs/47493523527)

### Frozen corpus manifest field and timestamp contracts

Implementation `0ccf15f` checks serialized field types before
reconstructing and fingerprinting a corpus manifest. Item counts require
integer tokens, text metadata requires strings, and optional transformation
metadata accepts strings or null. The manifest requires arrays for items
and notes and objects for provenance details. Omitted notes still use an
empty array. Corpus verification checks that the creation timestamp is a
valid calendar instant with a zero UTC offset.
[Corpus format](probe-corpus/README.md) · [Python integer conversion](https://docs.python.org/3.15/library/functions.html#int) · [Python ISO timestamp parsing](https://docs.python.org/3.15/library/datetime.html#datetime.datetime.fromisoformat) · [Implementation](https://github.com/strmt7/TextForensics/commit/0ccf15ff883980b4aea3644c65b62ef026f3ae88)

Each wheel install on Python 3.11–3.15 and the source install on 3.15
reproduced the committed v1 metadata and a grouped synthetic v2 manifest
byte for byte. The synthetic v2 text and holdback files also passed corpus
verification. Each install rejected fractional and out-of-range counts,
a string in the notes field, arrays used as provenance objects, and an
impossible creation date. The input files remained intact. Both packages
reproduced at epochs 1704067200 and zero. All 27 packaged schemas and all
6,977 mutation proof records stayed identical. The committed v1 corpus
text and holdback files were absent from the cloud cache.

The implementation passed 8,346 tests and 8,883 subtests on
hash-pinned CPython 3.12.14 with seven expected skips. Combined coverage
reached 87.95% against the 75% gate. The golden case matched its
fixture.

The structural API review covered 349 public functions and named public
methods in 17 data and analysis modules (`benchmark`, `calibration`,
`corpus_analyzer`, `datasets`, `detectors`, `engine`, `evidence`, `explain`,
`features`, `model_card`, `observatory`, `paired_shift`, `probe_corpus`,
`probe_metrics`, `probe_runs`, `report`, and `validation`). All 260
parameterized entries had `Args` sections. All 306 annotated non-`None`
results, excluding property getters, had `Returns` or `Yields` sections.
The source census tokenized, parsed, and compiled 420 tracked Python files.
All 70 parameterized root
exports had `Args` sections and the argument-name and order check found
no mismatches in existing sections.
[Contributor docstring conventions](https://github.com/strmt7/TextForensics/blob/main/CONTRIBUTING.md#document-function-contracts)

Published checkpoint `45d8daf` passed 14 CI jobs, including all six
Linux, macOS, and Windows smoke cells. Container, reproducibility,
mutation, and semver passed. The five hosted Core jobs stopped at
pre-commit and skipped coverage upload.
[CI](https://github.com/strmt7/TextForensics/actions/runs/47492195536) · [Container](https://github.com/strmt7/TextForensics/actions/runs/47492195639) · [Reproducibility](https://github.com/strmt7/TextForensics/actions/runs/47492195540) · [Mutation](https://github.com/strmt7/TextForensics/actions/runs/47492195529) · [Semver](https://github.com/strmt7/TextForensics/actions/runs/47492195532)

### Default probe history cache discovery

Implementation `83168eb` opens the default cache root with the same
filesystem checks as an explicit history directory. An absent root still
produces an empty history. A root that is a file or cannot be read produces
exit `3` and a diagnostic. A readable cache includes its corpus directories
and skips ordinary files. UTC history cutoffs work across those directories.
[Observatory CLI](OBSERVATORY.md#cli-reference) · [Python directory scanning](https://docs.python.org/3.15/library/os.html#os.scandir) · [Python path type checks](https://docs.python.org/3.15/library/pathlib.html#pathlib.Path.is_dir) · [Implementation](https://github.com/strmt7/TextForensics/commit/83168eb8fa88742ae6e2daf107d03f3454d4c706)

Wheel installs on Python 3.11–3.15 and a source install on 3.15 reproduced
archived JSON and standard-error summaries byte for byte at three cutoffs
covering two corpus directories. Each install compared the default and
explicit error for a cache root occupied by a file, simulated a permission
error, and verified that an absent root stays absent. Both distributions
reproduced at epochs 1704067200 and zero. All 27 packaged schemas matched
the preceding wheel. Ten CLI mutation proofs were re-anchored, with all
6,977 existing proof IDs and reasons retained.

On hash-pinned CPython 3.12.14, the implementation passed 8,298 tests and
8,883 subtests with seven expected skips. Combined coverage reached
87.93% against the 75% gate. The golden case matched its fixture.

Published checkpoint `074e2e5` passed 14 CI jobs, including all six
Linux, macOS, and Windows smoke cells. Container, reproducibility,
mutation, and semver passed. The five hosted Core jobs stopped at
pre-commit and skipped coverage upload.
[CI](https://github.com/strmt7/TextForensics/actions/runs/47461926691) · [Container](https://github.com/strmt7/TextForensics/actions/runs/47461926717) · [Reproducibility](https://github.com/strmt7/TextForensics/actions/runs/47461926678) · [Mutation](https://github.com/strmt7/TextForensics/actions/runs/47461926683) · [Semver](https://github.com/strmt7/TextForensics/actions/runs/47461926722)

### Probe export preflight and saved-run recovery

Implementation `b4ccd24` checks the optional `drift run --output`
destination before detector discovery and scoring. The history directory
and its ancestors are reserved, including paths that are still absent.
An existing directory and a missing unshared parent also produce input
errors. A live run can create a parent shared
by the report and history. If an export fails after publication, standard
error identifies the saved manifest and the CLI returns the input error.
[Observatory CLI](OBSERVATORY.md#cli-reference) · [Python path status](https://docs.python.org/3.15/library/pathlib.html#pathlib.Path.stat) · [Python parent creation](https://docs.python.org/3.15/library/pathlib.html#pathlib.Path.mkdir) · [Implementation](https://github.com/strmt7/TextForensics/commit/b4ccd248c1daa301d69b0ebb6cfb6a8419ddc4f6)

Installed wheels on Python 3.11–3.15 and the source package on Python
3.15 exercised these cases on a synthetic frozen corpus. Each rejected
history path and ancestor stayed absent. The successful live export
matched the saved manifest, and a simulated late write failure reported
the manifest's actual location. Both distributions reproduced at epochs
1704067200 and zero. All 27 packaged schemas matched the preceding wheel.
Ten CLI mutation proofs were re-anchored, with all 6,977 existing proof IDs
and reasons retained.

The exact implementation passed 8,295 tests and 8,883 subtests on
hash-pinned CPython 3.12.14 with seven expected skips. Combined coverage
reached 87.93% against the 75% gate. The golden case matched its
fixture.

Published checkpoint `4cc1497` passed 14 CI jobs, including all six
Linux, macOS, and Windows smoke cells. Container, reproducibility,
mutation, and semver passed. The five hosted Core jobs stopped at
pre-commit and skipped coverage upload.
[CI](https://github.com/strmt7/TextForensics/actions/runs/47460062175) · [Container](https://github.com/strmt7/TextForensics/actions/runs/47460062165) · [Reproducibility](https://github.com/strmt7/TextForensics/actions/runs/47460062282) · [Mutation](https://github.com/strmt7/TextForensics/actions/runs/47460062273) · [Semver](https://github.com/strmt7/TextForensics/actions/runs/47460062346)

### Probe history directory validation

Implementation `68e1fbf` opens the history directory before scoring.
A missing directory still represents empty history. A file or an
inaccessible path surfaces the filesystem error. History is read
again after scoring. The concurrency fixture confirms that a prior
run published during scoring can supply the baseline.
[Observatory CLI](OBSERVATORY.md#cli-reference) · [Python directory scanning](https://docs.python.org/3.15/library/os.html#os.scandir) · [Python glob error handling](https://docs.python.org/3.15/library/pathlib.html#pathlib.Path.glob) · [Implementation](https://github.com/strmt7/TextForensics/commit/68e1fbf2ba64a36924717164d76b1e1e7bf08c32)

Wheel installs on Python 3.11–3.15 and a source install on 3.15
reproduced the CLI status output from two archived manifests byte for
byte. The inputs remained intact. Each install reported file and
access errors and rejected an invalid history path before either
detector calls or holdback access. A missing path stayed absent.
Both packages reproduced at epochs 1704067200 and zero, and all 27
packaged schemas matched the preceding wheel. The 642 probe-run
mutation anchors were revalidated, with all 6,977 proof IDs and
reasons retained.

The exact implementation passed 8,283 tests and 8,883 subtests on
hash-pinned CPython 3.12.14 with seven expected skips. Combined
coverage reached 87.93% against the 75% gate. The golden case matched
its fixture.

Published checkpoint `ef7b4a3` passed 14 CI jobs, including all six
Linux, macOS, and Windows smoke cells. Container, reproducibility,
mutation, and semver passed. The five hosted Core jobs stopped at
pre-commit and skipped coverage upload.
[CI](https://github.com/strmt7/TextForensics/actions/runs/47456912043) · [Container](https://github.com/strmt7/TextForensics/actions/runs/47456912127) · [Reproducibility](https://github.com/strmt7/TextForensics/actions/runs/47456912071) · [Mutation](https://github.com/strmt7/TextForensics/actions/runs/47456912024) · [Semver](https://github.com/strmt7/TextForensics/actions/runs/47456912055)

### Corpus report number preservation

Implementation `5ecbb37` retains integer measurements in saved corpus
statistics. Python's mean and median can produce integers for integer
lengths. The old reader converted those values to floats. Replay
changed numbers such as `3` to `3.0`, and large integers could lose
precision. The reader still checks finiteness and converts legacy
numeric strings to floats.
[Corpus profile example](PYTHON_API.md#profile-a-local-text-corpus) · [Python statistics](https://docs.python.org/3.15/library/statistics.html#statistics.median) · [Implementation](https://github.com/strmt7/TextForensics/commit/5ecbb37631283cea5c366738dfee463c72d50f53)

Wheel installs on Python 3.11–3.15 and a source install on 3.15
reproduced all four archived reports byte for byte. The cases cover
one document, equal lengths, unequal lengths with a whole-number mean,
and a fractional mean. Each install also preserved the integer
`9007199254740993` exactly and rejected non-finite values. Both
packages reproduced at epochs 1704067200 and zero, and all 27 packaged
schemas matched the preceding wheel.

The exact implementation passed 8,277 tests and 8,883 subtests on
hash-pinned CPython 3.12.14 with seven expected skips. Combined
coverage reached 87.92% against the 75% gate. The golden case matched
its fixture.

Published checkpoint `4246e75` passed 14 CI jobs, including all six
Linux, macOS, and Windows smoke cells. Container, reproducibility,
mutation, and semver passed. The five hosted Core jobs stopped at
pre-commit and skipped coverage upload.
[Hosted results](https://github.com/strmt7/TextForensics/actions/runs/47451832097)

### Corpus statistics collection types

Implementation `0399d66` checks document length and term frequency
collections before reconstructing saved statistics. The reader reports
the field and index when an entry has the wrong type. It accepts JSON
arrays and Python tuples, with integers for lengths and frequencies.
Omitted fields still use their defaults, and older scalar fields retain
their existing conversions.
[Corpus profile example](PYTHON_API.md#profile-a-local-text-corpus) · [Python JSON conversion table](https://docs.python.org/3.15/library/json.html#json.JSONDecoder) · [Implementation](https://github.com/strmt7/TextForensics/commit/0399d662ccb07c4ffdb0421ca2b601b08b10436b)

The wheel passed on Python 3.11–3.15 and the source archive passed
on 3.15. The installed API reproduced an empty report and a populated
UTF-8 report byte for byte. Each install checked legacy defaults and
rejected all 12 malformed collections with field diagnostics. Both
packages reproduced at epochs 1704067200 and zero, and all 27 packaged
schemas matched the preceding wheel.

The exact implementation passed 8,272 tests and 8,883 subtests on
hash-pinned CPython 3.12.14 with seven expected skips. Combined
coverage reached 87.92% against the 75% gate. The golden case matched
its fixture.

Published checkpoint `47cdacc` passed 14 CI jobs, including the
explanation tests in all six Linux, macOS, and Windows smoke cells.
Container, reproducibility, mutation, and semver passed. The five
hosted Core jobs stopped at pre-commit and skipped coverage upload.
[Hosted results](https://github.com/strmt7/TextForensics/actions/runs/47449128068)

### Explanation report input diagnostics

Implementation `4e52542` checks the JSON document and its three
attribution arrays before decoding their fields. A document with a
valid JSON scalar or array now raises a report-type `ValueError`.
If an attribution entry has the wrong shape, the error identifies its
field and zero-based index. JSON permits top-level values of any kind,
so the report-specific check belongs in the reader.
[Python guide](PYTHON_API.md#review-a-detector-explanation) · [JSON grammar](https://www.rfc-editor.org/rfc/rfc8259#section-2) · [Implementation](https://github.com/strmt7/TextForensics/commit/4e52542eb9954ecc3d7b532d78281d43c22693ec)

On wheel installs for Python 3.11–3.15 and a source install on 3.15,
two archived reports reproduced byte for byte. The installed API
replayed a legacy report with omitted arrays and completeness
accounting, reported 35 invalid shapes, and distinguished invalid JSON
syntax and missing required keys. Both packages reproduced at epochs
1704067200 and zero. All 27 packaged schemas matched the preceding
wheel, and all 33 explanation mutation sites validated.

The exact implementation passed 8,259 tests and 8,883 subtests on
hash-pinned CPython 3.12.14 with seven expected skips. Combined
coverage reached 87.91% against the 75% gate. The golden case matched
its fixture.

Published checkpoint `c64e31a` passed 14 CI jobs, including explanation
publication and recovery in all six Linux, macOS, and Windows smoke
cells. Container, reproducibility, mutation, and semver passed. The
five hosted Core jobs stopped at pre-commit and skipped coverage upload.
[Hosted results](https://github.com/strmt7/TextForensics/actions/runs/47446080036)

### Atomic publication of explanation reports

Implementation `5e5d6ad` serializes the explanation before opening the
destination. The shared writer stages regular files in the destination
directory and replaces the previous file after a successful flush. An
injected serialization failure used to leave a 15-byte prefix of a
505-byte report. The regression checks that serialization and staged
write failures preserve the previous bytes and leave no staging file.
[Python guide](PYTHON_API.md#review-a-detector-explanation) · [Python replacement contract](https://docs.python.org/3.15/library/os.html#os.replace) · [POSIX rename semantics](https://pubs.opengroup.org/onlinepubs/9799919799/functions/rename.html) · [Implementation](https://github.com/strmt7/TextForensics/commit/5e5d6ad8fdf8ceb8d54e18cc732a3b62f93d488a)

The wheel passed on Python 3.11–3.15 and the source archive passed on
3.15. Each installed API reproduced the previous redacted and
raw-text reports byte for byte. It also exercised publication through
a symlink, retention of existing access bits, a failed staged write,
simulated CRLF, a missing parent directory, and a pipe. An open reader
saw the complete previous report while new reads saw the replacement.
Both distributions reproduced at epochs 1704067200 and zero. All 27
packaged schemas matched the preceding wheel. All 6,977 mutation
proof IDs were retained and 69 source sites were rechecked.

The exact implementation passed 8,249 tests and 8,883 subtests on
hash-pinned CPython 3.12.14 with seven expected skips. Combined
coverage was 87.91% against the 75% gate. The golden case matched its
fixture.

Workflow revision `551dfe0` runs the publication and recovery tests
in each existing Linux, macOS, and Windows OS smoke cell. The pinned
matrix evidence checks the workflow declarations.
[Workflow revision](https://github.com/strmt7/TextForensics/commit/551dfe056afffb70c8e907c201c80856db868985)

Published checkpoint `8237cda` passed 14 CI jobs plus the container,
reproducibility, mutation, and semver workflows. The five hosted Core
jobs stopped at pre-commit and skipped coverage upload.
[Hosted results](https://github.com/strmt7/TextForensics/actions/runs/47443352438)

### Mixed-origin coverage across segment lengths

Implementation `a7552b7` evaluates each eligible registry record once
at a shared UTC assessment time. A short and a long segment can draw
coverage from different records when the language, domain, and
inclusive length bounds match each segment. Registry-like Python
callers can supply an iterator. Python requires an exhausted iterator
to stay exhausted, so rescanning it for the next length previously
withheld an otherwise covered verdict.
[Operations](OPERATIONS.md#locating-a-mixed-origin-reports-source-spans) · [Python iterator contract](https://docs.python.org/3.15/library/stdtypes.html#iterator-types) · [Implementation](https://github.com/strmt7/TextForensics/commit/a7552b7bde4691e617b989d762c9793535ac8c45)

The installed CLI reproduced all six reports from the preceding wheel
byte for byte on Python 3.11–3.15 and from the source archive on 3.15.
The Python entry point agreed for both lists and iterators of the
archived records. The 64-record fixture reduced eligibility checks from
128 to 64 across two relevant lengths. Another 1,920 generated cases
matched an independent integer-range reference for directional and
insufficient segment evidence. The input and registry bytes were
preserved. Both distributions reproduced at epochs 1704067200 and
zero, and all 27 packaged schemas matched the preceding wheel. The
Python guide example passed on all six installations. All 74 runtime
modules compiled on Python 3.11–3.15. The source census compiled all
420 tracked Python files and matched the documented arguments of all
70 parameterized package exports to their signatures.
[Runnable Python example](PYTHON_API.md#locate-mixed-origin-evidence-in-the-source)

The exact hash-pinned Core run on CPython 3.12.14 passed 8,245 tests and
8,883 subtests with seven expected skips. Combined coverage reached
87.90% against the 75% gate. The golden case matched its fixture. All
6,977 mutation proof IDs were retained, and 72 affected records were
checked at their live sites. The first full run caught missing operator
text in five proof descriptions. The corrected descriptions passed the
focused proof checks and the full rerun.

Published checkpoint `185040b` passed 14 CI jobs, plus the container,
reproducibility, and mutation workflows. The five hosted Core jobs
stopped at pre-commit and skipped coverage upload.
[Hosted results](https://github.com/strmt7/TextForensics/actions/runs/47438250438)

### Configuration changes on matched probes

Implementation `9a1ccb0` records matched-probe changes in provider
version, detector version, and execution mode. Swapping versions between
two probes now yields a configuration finding even when the value sets
agree. An unchanged mix of local observations and versioned remote
observations stays stable. The lost-version finding describes a version
that was present on the baseline side of a matched probe.
[Snapshot comparison guide](OBSERVATORY.md#compare-two-snapshots) · [Implementation](https://github.com/strmt7/TextForensics/commit/9a1ccb0a815ee5cdf947d0152d12bfaa4478d221)

The wheel passed on Python 3.11–3.15 and the source archive passed on
3.15. The installed CLI replayed six pairs written by the preceding
wheel. An independent sample-ID join reproduced the metadata counts and
the fixtures covered swaps, a genuine missing version, a stable mixed
snapshot, and a probe missing from comparison coverage. All input bytes
matched their archived copies after replay. Both archives reproduced at
epochs 1704067200 and zero. All 6,977 mutation proof IDs were retained,
with 288 updated observatory records revalidated at their source sites.

The exact hash-pinned Core run on CPython 3.12.14 passed 8,244 tests and
8,873 subtests with seven expected skips. Combined coverage reached
87.89% against the 75% gate. The golden case matched its fixture.

Published checkpoint `5c1f5f4` passed 14 CI jobs, plus the container,
reproducibility, and mutation workflows. The five hosted Core jobs
stopped at pre-commit and skipped coverage upload.
[Hosted results](https://github.com/strmt7/TextForensics/actions/runs/47434587950)

### Snapshot false-positive alert cutoff

Implementation `7c05c73` uses the change in false-positive counts over
the shared matched human sample count. On 20 probes, an increase from
two to three false positives meets the default five-percentage-point
cutoff. The earlier subtraction of separately rounded rates missed that
alert. The regression also checks a cutoff one float above five
percentage points, which the same count increase falls below.
[Snapshot comparison rule](OBSERVATORY.md#interpret-human-false-positive-rates) · [Implementation](https://github.com/strmt7/TextForensics/commit/7c05c739635e22d2b56367cba50d11d9bd813b4a)

The wheel passed installed checks on Python 3.11–3.15, and the source
archive passed on 3.15. Each install matched 171 synthetic cutoff
decisions against an independent count-ratio calculation. The normal
`drift compare` CLI reproduced the corrected alert from snapshots
written by the preceding wheel and left their bytes intact. Both
distributions reproduced at epochs 1704067200 and zero. All 27 packaged
schemas matched the preceding wheel, and all 6,977 mutation proof
records were retained.

The exact hash-pinned Core run on CPython 3.12.14 passed 8,242 tests and
8,870 subtests with seven expected skips. Combined coverage reached
87.89% against the 75% gate. The golden case matched its fixture.

On published checkpoint `8fb4c57`, the 14 other CI jobs, container,
reproducibility, and mutation workflows passed. The five hosted Core
jobs stopped at pre-commit and skipped coverage upload.
[Hosted CI](https://github.com/strmt7/TextForensics/actions/runs/47431464961)

### Exact drift ROC cutoffs

Implementation `16df876` preserves the native cutoff for the edited-AI
recall diagnostic. In the reproduced case, rounding the next float above
`0.6` to `0.6` made the serialized inclusive cutoff flag a tied score
even though the selected ROC point flagged zero observations. With the
largest finite float, the corresponding endpoint previously prevented
JSON serialization. The manifest now records a null cutoff, a reason,
and zero rates for that endpoint.
[Diagnostic contract](OBSERVATORY.md#read-the-measurements-and-alerts) · [Implementation](https://github.com/strmt7/TextForensics/commit/16df8761206ca521296852eb27235bb130276db2)

Clean wheel installs on Python 3.11–3.15 and a source install on 3.15
checked both directions across 100 synthetic comparison cohorts each.
An independent count at each candidate cutoff reproduced the selected
point. The rates and other measured fields matched the preceding wheel.
Both finite-limit endpoints and precise finite cutoffs saved and loaded
through the history API. Previously saved rounded cutoffs still loaded
with their original recorded values. Both distributions reproduced at
epochs 1704067200 and zero, and all 27 packaged schemas matched the prior
wheel. The source census compiled 420 tracked Python files and checked
argument descriptions for 70 public function definitions and their
export aliases. All 6,977 mutation proofs were retained, and the 12
affected proof records were revalidated at their live source sites.
The two affected audit snapshots now expect the adjacent floating-point
cutoffs for both score directions. Every other field in the audit output
matched its existing expectation.

The exact hash-pinned Core run on CPython 3.12.14 passed 8,241 tests and
8,868 subtests with seven expected skips. Combined coverage reached
87.89% against the 75% gate. The golden case matched its fixture.

Published checkpoint `378ea58` passed the wheel, claims, optional API
and MCP checks, and all six OS smoke jobs. All five hosted Core jobs
stopped at pre-commit and skipped their coverage uploads.
[Hosted results](https://github.com/strmt7/TextForensics/actions/runs/47425525271)

### Frozen corpus preflight and built-in detector identity

Implementation `e5fc7b6` adds `drift corpus-check` to the installed CLI.
It uses the same three-file verifier as `drift run`, prints the corpus
fingerprint, and opens no detector or history. The detector adapter and
the default drift command use the same built-in identity as engine
calibration. The comparison preserves native verdicts, score semantics,
and the detector version.
[Corpus verification](OBSERVATORY.md#prepare-a-frozen-probe-corpus) · [Implementation](https://github.com/strmt7/TextForensics/commit/e5fc7b6d7830074076c95ef81b9ca2b8dd3d76dd)

Clean wheel installs passed on Python 3.11–3.15 and the source archive
passed on 3.15. Each install verified a 400-record synthetic corpus,
rejected text and label changes, and left the three checked files intact.
The Python 3.15 wheel also verified a grouped v2 manifest and rejected
a changed source assignment under the original fingerprint.
On each interpreter, 30 built-in observations matched the preceding
wheel after excluding elapsed runtime. The wheel and source archive
reproduced at epochs 1704067200 and zero. All 27 packaged schemas
matched the preceding wheel. The 213 moved detector and CLI mutation
proofs were checked at their corresponding source sites.
The source census compiled 420 tracked Python files with syntax warnings
treated as errors. Argument descriptions match the signatures of the 70
parameterized public functions and their export aliases.

The exact hash-pinned Core run on CPython 3.12.14 passed 8,236 tests
and 8,868 subtests with seven expected skips. Combined coverage reached
87.89%, above the 75% gate. The golden case matched its fixture.

A scored dry preview and a saved full run on the installed 3.12 wheel
matched the synthetic preflight fingerprint. They produced the same 400
score records and coverage metrics. All 400 short synthetic inputs
abstained, so the full run remained ineligible as a baseline.
The drift CLI now reports the actual output location in each case.
A dry run prints the requested preview path when it writes a preview.
A run saved to history prints its manifest path. The regression checks
both writes and a terminal-only preview against frozen inputs.

The software preflight needs the three frozen files on the approved
corpus host for operational qualification. Record its fingerprint,
compare the dry preview with the planned cohort, and retain the same
fingerprint in the saved full run. Human false-positive targets still
need a separately registered holdout with evidence for the intended
human populations and operating point.
[Remaining release gates](REMAINING_WORK_PLAN.md#current-cpu-status-and-release-gates) · [Population evidence](RESEARCH.md#fairness--false-positive-references)

### Portable provenance architecture and Core workflow checkpoint

At implementation commit `b7478f01270e3e071998944fe25bc7d9513219a2`, portable report
composition uses the schema catalog for importer validation and shares
the evidence digest encoder with the verifier. On a real Git file
history and a public Open XML SDK document, the preceding and revised
commands produced byte-identical portable JSON. A fresh installed
process validated the embedded schema and digest through the catalog.

The package's module and class scope import graph is acyclic across
74 modules. The static audit at `dda6788` counted 215 module and class
edges and 274 total edges. The revised path has 213 and 272 edges
respectively. The largest mutually reachable group has 19 modules
compared with 20 at the preceding checkpoint.
[Architecture inventory](ARCHITECTURE.md#december-2026-architecture-review) · [Portable provenance commands](OPERATIONS.md#assembling-a-portable-process-provenance-report)

Core coverage upload now follows successful XML generation. GitHub
Actions applies its default success condition to the upload. The
workflow test checks ordering, the expected XML path and failure
reporting for an unsuccessful upload.
[GitHub Actions status checks](https://docs.github.com/en/actions/reference/workflows-and-actions/expressions#status-check-functions)

The matrix and upload declarations were recorded against the
workflow commit. The resulting evidence record and regenerated report
card ship at qualified source revision `4bf8e96c333fa986e06ef6b5f87a66120545de29`.
[CI matrix evidence](evidence/runs/EV-20261204-doc-ci-coverage-matrix.json)

The wheel passed the installed checks on Python 3.11–3.15 and the source
distribution passed on 3.15. Both archives reproduced at epochs
1704067200 and zero. All 27 packaged schemas matched the preceding
wheel. Strict Sphinx and all 33 claims passed.

The exact implementation passed 8,238 tests and 8,868 subtests in 24 CPU
batches from a fresh checkout. It collected 8,243 tests across 258 files,
with 5 expected skips. The source census compiled 420 tracked
Python files and 293,220 lines and found no signature mismatches
in existing `Args` sections.

The hash-pinned Core suite at runtime revision `b7478f0`
passed 8,236 tests and 8,868 subtests on CPython 3.12.14 with
7 expected skips. Combined coverage reached 87.88%, above the
75% gate. Statement coverage reached 89.41% and branch coverage
reached 84.11%. The golden case matched its fixture.

The evidence revision `4bf8e96` passed 170 evidence and workflow
tests in the same pinned environment. The regenerated report card
matched the checked-in bytes. Ruff, packaged schema validation, and
the source import audit passed.

At published revision `477b0f4`, the wheel, claims, pinned install,
API, MCP, six OS smoke checks, Mutation Testing, Container, and
Reproducibility passed. Hosted Core Python 3.11–3.15 stopped at the
configured pre-commit gate. All five coverage uploads were skipped.
[Hosted Core workflow](https://github.com/strmt7/TextForensics/actions/runs/47417196330) · [Hosted mutation workflow](https://github.com/strmt7/TextForensics/actions/runs/47417196361) · [Hosted reproducibility workflow](https://github.com/strmt7/TextForensics/actions/runs/47417196430)

The local Core recipe uses an activated clean virtual environment.
Keep the package index available for tests that create their own
installed-package environments.

```bash
python -m pip install --require-hashes -r requirements-hashed.txt
python -m pip install --no-build-isolation --no-deps -e '.[dev]'
python -m pip check
python -m coverage run --source=textforensics -m pytest tests -q --tb=short
python -m coverage report --fail-under=75
python scripts/verify_golden.py
python scripts/validate_schemas.py
```

[Core workflow](../.github/workflows/ci.yml)

#### Qualify the selected candidate on the approved inputs

1. Select the candidate revision and compare its hosted results with
   the local package, Core, and case replay evidence recorded here.
   Use the matrix in the release checklist to track remaining results.
2. On the approved corpus host, verify the frozen observatory inputs and
   reproduce a saved held-out run. Retain the operating-point definition,
   source-group split proof, class and slice counts, and confidence
   intervals. The report card currently leaves the qualified worst-slice
   human false-positive value unknown.
3. Record the owner's hardware qualification and distribution decisions
   with the selected release scope. Use the existing release procedure
   for the candidate version and publication metadata.
The 2026 AACL study compared 284 English linguistic features
across 30 language models and 10 domains. Lexical richness transferred
more consistently in its tests, and several other features varied
across contexts. Use matched evaluation sources for each intended
domain and generator when making claims about the deployed detector.
[El Attar et al., AACL Findings 2026](https://aclanthology.org/2026.findings-aacl.10/)

[Current remaining work](REMAINING_WORK_PLAN.md#current-cpu-status-and-release-gates) · [Release checklist](RELEASE.md) · [Report card](evidence/report-card.md)

### Decision ledger and MCP contract checkpoint

The decision ledger class and standalone loader now share a JSONL
decoder. Both report invalid JSON, non-object records and invalid text
digests with the input line number. An append preserves the earlier file
bytes, adds a separator when the last record lacks one, and writes the
new row in UTF-8 with LF. Writers coordinate on the existing local
file-lock mechanism. The file write and in-memory update share the lock.
The focused tests exercised a failed flush, restoration of the earlier
bytes, and a successful retry.
[Decision ledger Python guide](PYTHON_API.md#record-and-reload-detector-decisions) · [Ledger implementation](https://github.com/strmt7/TextForensics/commit/c109109deb7fb575a1170aa284be5af9d26397e0)

At implementation commit `dda6788ec93f588feb786b25c54a79c01ab22919`,
MCP capability handlers return structured errors for malformed ledger
and request fields. A capability check distinguishes registrations that
are ineffective from a missing registration. The affected handlers
now document their input and result objects.
[MCP operations](OPERATIONS.md#inspect-artifacts-through-mcp) · [MCP implementation](https://github.com/strmt7/TextForensics/commit/dda6788ec93f588feb786b25c54a79c01ab22919)

The installed checks covered the ledger append and rollback and the
MCP handlers' validation and downgrade results. The wheel passed
on Python 3.11–3.15 and the source distribution passed on 3.15.
Both archives reproduced at epochs 1704067200 and zero. All 27 packaged
schemas matched the preceding wheel. Strict Sphinx and all 33 claims
passed.

The exact implementation passed 8,237 tests and 8,868 subtests in 24 CPU
batches from a fresh checkout. It collected 8,242 tests across 258 files,
with 5 expected skips. The source census compiled 420 tracked
Python files and 293,224 lines and found no signature mismatches
in existing `Args` sections.

The hash-pinned Core suite passed 8,235 tests and 8,868 subtests on
CPython 3.12.14 with 7 expected skips. Combined coverage reached
87.88%, above the 75% gate. Statement coverage reached
89.41% and branch coverage reached 84.10%.
The golden case and regenerated report card matched their checked-in
bytes. Ruff and validation of all packaged schema files passed.

At the preceding hosted revision `d8bc229`, Container, Reproducibility,
Semver, the wheel install, the claims gate, the optional API and MCP
jobs, and all six OS smoke cells passed. Core CI reported pre-commit
and coverage-upload failures on Python 3.11–3.15. Build Provenance
passed and the separate release-signature check failed. Mutation
Testing and Fuzz Testing were in progress when these results were
recorded.
[Hosted Core workflow](https://github.com/strmt7/TextForensics/actions/runs/47411097496) · [Hosted Repository Integrity workflow](https://github.com/strmt7/TextForensics/actions/runs/47411097486) · [Hosted mutation workflow](https://github.com/strmt7/TextForensics/actions/runs/47411097431)

#### Keep portable provenance composition separate from schema validation

The [Portable provenance architecture and Core workflow checkpoint](#portable-provenance-architecture-and-core-workflow-checkpoint)
records the implementation and qualification.

### Case verification and Python contract checkpoint

At implementation commit `3c1f92a142cb8ac1711a47bffd838be0dcefdf5a`,
both case verification paths report malformed version, tool, detector,
and Trust Map metadata as structured errors. The CLI retains the
individual verifier results when it refuses a saved case. The Python
case assembly and verification docstrings now use the repository's
argument and return conventions. The source census confirms agreement
for all 70 parameterized package exports. It compiles the tracked
Python files with syntax warnings treated as errors.
[Python case contracts](PYTHON_API.md#seal-and-verify-a-case-in-python) · [Case replay](OPERATIONS.md#case-replay) · [Implementation](https://github.com/strmt7/TextForensics/commit/3c1f92a142cb8ac1711a47bffd838be0dcefdf5a)

The focused checks covered decoded cases, saved JSON, and the installed
CLI, including the independent Trust Map results. The mutation inventory
re-anchored 876 casefile and verifier proof entries and retained their
IDs. The wheel passed the installed checks on Python 3.11–3.15 and the
source distribution passed on 3.15. Both archives reproduced at epochs
1704067200 and zero. All 27 packaged schemas matched the preceding
wheel. Strict Sphinx and all 33 claims passed.

The exact implementation passed 8,228 tests and 8,858 subtests in 24 CPU
batches from a fresh checkout. It collected 8,233 tests across 258 files,
with 5 expected skips. The source census compiled 420 tracked
Python files and 292,985 lines and found no signature mismatches
in existing `Args` sections.

At the preceding hosted revision `8172fb5`, Mutation Testing, Container,
Reproducibility, Semver and Drift Observatory passed. Build Provenance
passed and the separate release-signature check failed. Core CI and
Fuzz Testing were queued at the time of this check.

The first local hash-pinned Core run inherited an offline pip setting.
Its failed install-dependent tests passed when the setting was removed
and 34 tests on the same portable report revision were repeated.
The exact case implementation is running in that corrected Core
environment for a full coverage measurement.
[Hosted Core workflow](https://github.com/strmt7/TextForensics/actions/runs/47408833288) · [Hosted mutation workflow](https://github.com/strmt7/TextForensics/actions/runs/47408833113) · [Hosted Repository Integrity workflow](https://github.com/strmt7/TextForensics/actions/runs/47408833159)

#### Unify decision ledger reads and preserve complete appends

The [Decision ledger and MCP contract checkpoint](#decision-ledger-and-mcp-contract-checkpoint)
records the implementation and qualification.

### Portable process provenance checkpoint

At implementation commit `78df33c949761143848cbd36b58beb9cb8b496b3`,
`textforensics provenance report` and
`textforensics.process_provenance.build_process_provenance` combine saved
Git and DOCX exports into one JSON document. The report embeds the
validated objects with SHA-256 digests of their deterministic JSON.
It orders sources by digest and includes equal source values once.
Validation reproduces each digest and checks the nested schemas.
DOCX import also resolves relative relationship paths from the package
root, including paths that refer to a sibling part through dot segments.
[Process evidence commands](OPERATIONS.md#assembling-a-portable-process-provenance-report) · [Python contract](PYTHON_API.md#assemble-a-portable-process-provenance-report) · [Implementation](https://github.com/strmt7/TextForensics/commit/78df33c949761143848cbd36b58beb9cb8b496b3) · [Open Packaging Conventions target resolution](https://learn.microsoft.com/en-us/dotnet/api/system.io.packaging.packagerelationship.targeturi)

The installed smoke test reproduced both source imports and their
portable report, detected a modified digest, and verified the command's
diagnostic when the optional validator is absent. The wheel passed
on Python 3.11–3.15 and the source distribution passed on 3.15.
Both archives reproduced at epochs 1704067200 and zero. The earlier
26 schemas matched the preceding wheel. Strict Sphinx and all 33
claims passed.

The exact implementation passed 8,225 tests and 8,846 subtests in 24 CPU
batches from a fresh checkout. It collected 8,230 tests across 258 files,
with 5 expected skips. The source census compiled 420 tracked
Python files and 292,919 lines and found no signature mismatches
in existing `Args` sections.

At the preceding hosted revision `9932024`, Mutation Testing, Container,
Reproducibility, Semver, and Drift Observatory passed. Build Provenance
passed and the separate release-signature check failed. Core CI was
queued and Fuzz Testing was still running when this checkpoint was
recorded. A separate local Core coverage run uses the repository's
hash-pinned development dependencies at the exact portable report
commit.
[Hosted Core workflow](https://github.com/strmt7/TextForensics/actions/runs/47406729042) · [Hosted mutation workflow](https://github.com/strmt7/TextForensics/actions/runs/47406729011) · [Hosted Repository Integrity workflow](https://github.com/strmt7/TextForensics/actions/runs/47406729009)

#### Report malformed case metadata through both verification paths

The [Case verification and Python contract checkpoint](#case-verification-and-python-contract-checkpoint)
records the implementation and qualification.

### DOCX tracked revision checkpoint

At implementation commit `a20889c99338af9fd07d5a92c973b27c49c60c23`,
`textforensics provenance docx-revisions` and
`textforensics.docx_history.read_docx_revisions` inventory tracked change
markup retained in a local DOCX main part. The importer resolves the
main part through the package relationship and declared content type.
It records the physical part name and both raw byte digests. The report
keeps selected revision element names, document-declared dates and
IDs in XML order. It retains a flag for recorded author values while
leaving editor names and document wording in the source.
[DOCX command and scope](OPERATIONS.md#collecting-retained-docx-revisions) · [Python contract](PYTHON_API.md#read-retained-docx-revisions) · [Implementation](https://github.com/strmt7/TextForensics/commit/a20889c99338af9fd07d5a92c973b27c49c60c23)

Synthetic tests cover Strict and Transitional WordprocessingML, encoded
and case-equivalent part names, default and override content types,
malformed or ambiguous parts, and an empty inventory. Two public Open
XML SDK documents were checked using an independent DOM comparison.
One retained a formatting revision and the other had no matching
main-part markup. Both package and main-part byte digests matched.
[Package part rules](https://www.iso.org/standard/77818.html) · [Part name comparison in .NET](https://learn.microsoft.com/en-us/dotnet/core/compatibility/core-libraries/8.0/system-io-packaging-case-insensitive-uri) · [Open XML SDK fixtures](https://github.com/dotnet/Open-XML-SDK/tree/431ab05cf160248cc3885a4a766026d4f8243792/test/DocumentFormat.OpenXml.Tests.Assets/assets/TestDataStorage/v2FxTestFiles/wordprocessing)

The wheel passed exact installed tests on Python 3.11–3.15 and the
source distribution passed on 3.15. Both archives reproduced at
epochs 1704067200 and zero. The earlier 25 schemas matched the
preceding wheel. Strict Sphinx and all 33 claims passed.

The exact implementation passed 8,213 tests and 8,842 subtests in 24 CPU
batches from a fresh checkout. It collected 8,218 tests across 257 files,
with 5 expected skips. The source census compiled 418 tracked
Python files and 292,601 lines and found no signature mismatches
in existing `Args` sections.

At the preceding hosted revision `2695315`, Mutation Testing, Container,
Reproducibility, Semver, Drift Observatory, the wheel install, the
claims gate, the optional API and MCP jobs, and all six OS smoke cells
passed. Core CI reported pre-commit and coverage-upload failures on
Python 3.11–3.15. Build Provenance passed and the separate
release-signature check failed. Fuzz Testing was still running when
this checkpoint was recorded.
[Hosted Core workflow](https://github.com/strmt7/TextForensics/actions/runs/47404526270) · [Hosted mutation workflow](https://github.com/strmt7/TextForensics/actions/runs/47404526168) · [Hosted Repository Integrity workflow](https://github.com/strmt7/TextForensics/actions/runs/47404526059)

#### Assemble a portable process provenance report

The [Portable process provenance checkpoint](#portable-process-provenance-checkpoint)
records the implementation and qualification.

### Git file history checkpoint

At implementation commit `598cab46fbc0eaeace0be7036ef3f01c2a2523de`,
`textforensics provenance git-history` and
`textforensics.git_history.read_git_file_history` record committed changes
to a single file path on the first-parent branch. The report retains the
resolved commit, requested limit, path and object format. Each regular
file entry records its blob ID, byte count and SHA-256 digest. The
report also records absent and non-regular paths, shallow history,
truncation, and Git's declared dates.
[Operational guide](OPERATIONS.md#collecting-local-git-file-history) · [Python contract](PYTHON_API.md#read-local-git-file-history) · [Git implementation](https://github.com/strmt7/TextForensics/commit/598cab46fbc0eaeace0be7036ef3f01c2a2523de)

The installed smoke test reproduced the raw blob digests and deletion
history from a synthetic checkout and validated the packaged schema.
An additional local check compared 20 visible file revisions across
three project files to the bytes from `git show`. All 20 digests
matched. The source tests also cover bounded histories, shallow
repositories, literal paths, binary content and both Git object formats.
The wheel passed on Python 3.11–3.15 and the source distribution passed
on 3.15. Both archives reproduced at epochs 1704067200 and zero. The
earlier 24 schemas matched the preceding wheel. Strict Sphinx and all
33 claims passed.

The exact implementation passed 8,197 tests and 8,838 subtests in 24 CPU
batches from a fresh checkout. It collected 8,202 tests across 256 files,
with 5 expected skips. The source census compiled 416 tracked
Python files and 292,100 lines and found no signature mismatches
in existing `Args` sections.

At the preceding hosted revision `d63dd6d`, Container, Reproducibility,
Semver, Drift Observatory, the wheel install, the claims gate, the
optional API and MCP jobs, and all six OS smoke cells passed. Core CI
reported pre-commit and coverage-upload failures on Python 3.11–3.15.
Build Provenance passed and the separate release-signature check
failed. Mutation Testing and Fuzz Testing were still pending when this
checkpoint was recorded.
[Hosted Core workflow](https://github.com/strmt7/TextForensics/actions/runs/47402402766) · [Hosted mutation workflow](https://github.com/strmt7/TextForensics/actions/runs/47402402832) · [Hosted Repository Integrity workflow](https://github.com/strmt7/TextForensics/actions/runs/47402402922)

#### Inventory retained tracked revisions from a local DOCX package

The [DOCX tracked revision checkpoint](#docx-tracked-revision-checkpoint)
records the implementation and qualification.

### Shared tokenization and diagnostic Python contracts

The built-in feature extractor now reuses sentence tokens for document
word counts, vocabulary statistics, entropy, and trigrams. Paragraph
lengths and sentence-prefix features retain their own tokenization rules.
The focused feature, engine, report, and property suite passed 186 tests
and 25 subtests. A fixed-seed comparison found byte-for-byte agreement in
10,004 complete feature objects and 29 deterministic reports. The inputs
included contractions, Unicode case mapping, multiple scripts, whitespace,
punctuation, and empty feature inputs.
[Feature pipeline](ARCHITECTURE.md#12-analyzers--feature-extraction-srctextforensicsanalyzerspy-featurespy) · [Feature implementation](https://github.com/strmt7/TextForensics/commit/2d79e37d428ea38b38931f285301d54c428f5c4d)

Median feature extraction times came from 40 paired observations on the
same CPython 3.12.14 environment in alternating order.

| Fixture | Preceding median | Current median | Change |
| --- | ---: | ---: | ---: |
| Short text | 0.1536 ms | 0.1370 ms | −10.8% |
| Many sentences | 11.8521 ms | 10.2995 ms | −13.1% |
| One long sentence | 17.5608 ms | 17.6479 ms | +0.5% |
| Mixed Unicode | 4.1033 ms | 3.6432 ms | −11.2% |

The paired run checked feature outputs before recording latencies.
A separate 20-pair run of deterministic built-in reports on the repository
benchmark text measured 2.3173 ms at 100 words, 10.7195 ms at 1,000 words,
and 93.9550 ms at 10,000 words. Median report latency fell 2.3%, 7.4%,
and 10.1% on those synthetic workloads.
[Repository benchmark workloads](../tests/test_performance.py)

The documentation pass adds argument, return, and exception descriptions
for 14 callables in input conditions, diagnostics, comparisons, drift
alerts, and benchmark tools. It describes the units of storage capacity,
conditions used in coverage matching, and benchmark publication statuses.
The executable Python syntax trees matched across the docstring edits.
All 394 mutation entries in the three affected modules with stored
proofs retained their IDs. The focused documentation and proof run passed
336 tests and 8,155 subtests.
[Combined qualification revision](https://github.com/strmt7/TextForensics/commit/fed545dd0322d14489923d009d7fd24aa9078cf0)

The installed wheel on CPython 3.11–3.15 and source archive on 3.15
reproduced feature and report bytes against the original implementation
on each interpreter. The earlier cases, probes, and local-service checks
also passed. Both archives reproduced at epochs 1704067200 and zero.
All 24 packaged schemas matched the preceding wheel. Strict Sphinx and
all 33 claims passed.

The exact implementation passed 8,191 tests and 8,834 subtests in 24 CPU
batches from a fresh checkout. It collected 8,196 tests across 255 files,
with 5 expected skips. The source census compiled 414 tracked
Python files and 291,597 lines and found no signature mismatches
in existing `Args` sections.

At the preceding hosted revision `e202f82`, Mutation Testing, Container,
Reproducibility, Semver, Drift Observatory, wheel installation, the
claims gate, the optional API and MCP jobs, and all six OS smoke cells
passed. Core CI reported failures at pre-commit and the coverage upload
across Python 3.11–3.15. Build Provenance passed and the separate
release-signature check failed.
[Hosted Core workflow](https://github.com/strmt7/TextForensics/actions/runs/47400034472) · [Hosted mutation workflow](https://github.com/strmt7/TextForensics/actions/runs/47400034074) · [Hosted Repository Integrity workflow](https://github.com/strmt7/TextForensics/actions/runs/47400034140)

#### Record committed Git file revisions as process evidence

The [Git file history checkpoint](#git-file-history-checkpoint)
records the implementation and qualification.

### Local model client, historical summaries, and benchmark publication

The Ollama client now replaces the installed inventory on refresh,
including empty results. Cache age uses elapsed time. Successful pulls
and deletions invalidate current and in-flight cache snapshots. Pull
progress streams through the shared line reader and closes on early
exit. An accepted deletion can have an empty body. Model-management
requests use the provider's documented `model` field. Serialization
copies mutable generation and embedding values, including the options
that receive an explicit temperature.
[Python client guide](PYTHON_API.md#inspect-a-local-ollama-inventory) · [Ollama inventory](https://docs.ollama.com/api/tags) · [Ollama pull](https://docs.ollama.com/api/pull) · [Ollama delete](https://docs.ollama.com/api/delete) · [Client implementation](https://github.com/strmt7/TextForensics/commit/a4261d5252c769fff0dc8f8080e8bcc8138f2ed6)

Historical `drift status --as-of` reads demotions from a caller-supplied
registry snapshot and records its registry ID. Without a readable
snapshot the JSON reports that the demotion registry is unavailable.
The preceding implementation attached a later demotion from the
checkout registry to an earlier observation. Live status uses the
checkout registry when available.
[Historical status](OBSERVATORY.md#cli-reference) · [Status implementation](https://github.com/strmt7/TextForensics/commit/602e8bbb8905d3cfe2ba40331e36148cf0a294d5)

Benchmark stamping compares available measurements' recorded revision,
interpreter and lockfile identity to the stamping environment. A
conflicting file returns an error and retains the original contents.
Stamping and update publish the new JSON with a single replacement.
A real CPython 3.12.14 pytest-benchmark run measured `test_scan_100_words`,
recorded the exact revision and dependency lock, and passed the stamp,
update and comparison commands. The comparison used the same measurement
in both files to verify identity and publication behavior.
[pytest-benchmark](https://pypi.org/project/pytest-benchmark/) · [Combined qualification revision](https://github.com/strmt7/TextForensics/commit/6e47c5b937f73c6dfe4549e0e9936bd4df61a29a)

The local service and historical replay focus passed 286 tests and 8,116
subtests. The benchmark publication suite passed 55 tests. An exact
3.12 wheel with the optional Ollama dependencies streamed the first
progress item before a loopback test service released the final item,
then read the refreshed inventory and handled a bodyless deletion.
The test service used synthetic model names and protocol responses.

Clean wheels on CPython 3.11–3.15 and a source install on 3.15 passed
inventory, historical status and preceding evidence checks. Both
archives reproduced at epochs 1704067200 and zero. All 24 packaged
schemas matched the previous wheel. Strict Sphinx and all 33 claims
passed.

The exact implementation passed 8,191 tests and 8,833 subtests in 24 CPU
batches from a fresh checkout. It collected 8,196 tests across 255 files,
with 5 expected skips. The source census compiled 414 tracked
Python files and 291,525 lines and found no signature mismatches
in existing `Args` sections.

At the preceding hosted revision `b9898a4`, Container, Reproducibility,
Semver, Drift Observatory, wheel installation, the claims gate, the
optional API and MCP jobs, and all six OS smoke cells passed. Mutation
Testing was still running when checked. Core CI reported failures at
pre-commit and the coverage upload across Python 3.11–3.15. Build
Provenance passed and the separate release-signature check failed.
[Hosted Core workflow](https://github.com/strmt7/TextForensics/actions/runs/47397680710) · [Hosted mutation workflow](https://github.com/strmt7/TextForensics/actions/runs/47397680758) · [Hosted Repository Integrity workflow](https://github.com/strmt7/TextForensics/actions/runs/47397680660)

#### Reuse tokenization across built-in feature calculations

The [shared tokenization and contracts checkpoint](#shared-tokenization-and-diagnostic-python-contracts)
records the implementation and qualification.

### Baseline epochs, provider observations, and Python contracts

A probe baseline now belongs to the uninterrupted detector and provider
history on the same frozen corpus. A partial observation can record a
rollback. The next complete full or event-driven run establishes its own
baseline even when the version returns to an earlier value. A conflicting
provider or detector observation at the same UTC instant breaks the
sequence at that instant. The immediately preceding observation remains
available for categorical comparison and version-age evidence.
[Baseline and registry behavior](OBSERVATORY.md#trust-map-threading) · [Baseline implementation](https://github.com/strmt7/TextForensics/commit/e7271e7b168472f6129faff8e542ea7f29605246)

Snapshots keep the provider version reported in each validated response,
using the adapter's configured declaration when the response omits a
version. The runner stops before opening holdback labels if observations
disagree about that version. This prevents a mixed deployment from being
recorded as one measuring instrument. The rollback, shared-instant, and
provider regressions failed on the preceding implementation. Controls
cover a provider version that has no response-side declaration and
original archived baseline reads.

The Python reference adds structured argument, return, and exception
information to 36 public callables across 11 modules. It covers detector
calibration, segment assessments, consensus, corpus statistics, cache
persistence, reporting, retry state, and evidence and validation records.
The executable Python syntax trees matched before and after the
reference update. The 1,858 mutation entries in the nine affected
modules with equivalent-mutation records retained their IDs. The
combined focused run passed 880 tests and 8,185 subtests.
[Python API guide](PYTHON_API.md) · [Combined qualification revision](https://github.com/strmt7/TextForensics/commit/648d9ced0d0d4d3d29f633955f714f2618950797)

Installed wheels on CPython 3.11–3.15 and the source archive on 3.15
verified baseline rollback, provider provenance, and earlier case and
probe evidence. All 24 packaged schemas matched the preceding wheel.
Both archives reproduced at epochs 1704067200 and zero. Strict Sphinx
and all 33 claims passed.

The exact implementation passed 8,181 tests and 8,833 subtests in 24 CPU
batches from a fresh checkout. It collected 8,186 tests across 255 files,
with 5 expected skips. The source census compiled 414 tracked
Python files and 291,041 lines and found no signature mismatches
in existing `Args` sections.

At the preceding hosted revision `6d7dab3`, Mutation Testing, Container,
Reproducibility, Semver, Drift Observatory, wheel installation, the
claims gate, the optional API and MCP jobs, and all six OS smoke cells
passed. Core CI reported failures at pre-commit and the coverage upload
across Python 3.11–3.15. Build Provenance passed and the separate
release-signature check failed.
[Hosted Core workflow](https://github.com/strmt7/TextForensics/actions/runs/47395344382) · [Hosted mutation workflow](https://github.com/strmt7/TextForensics/actions/runs/47395344677) · [Hosted Repository Integrity workflow](https://github.com/strmt7/TextForensics/actions/runs/47395344009)

#### Verify local model inventory and streaming contracts

The [local services and benchmark checkpoint](#local-model-client-historical-summaries-and-benchmark-publication)
records the implementation and qualification.

### Distinct probe observation times and registry order

Temporal support counts one clean full run per parsed UTC instant. The
full archive still counts each saved run. When simultaneous runs are
clean, the existing run-ID order chooses the representative. A Tier-1
or Tier-2 alert or an incomplete full run still takes precedence at
that instant. A watch remains active until two distinct clean observation
times follow it. A Trust Map check on a matching synthetic validation
record stays partial after simultaneous clean runs and becomes supported
after the second distinct observation time.
[Temporal support and interpretation](OBSERVATORY.md#trust-map-threading) · [NIST measurement process guidance](https://www.itl.nist.gov/div898/handbook/mpc/section2/mpc222.htm) · [Implementation revision](https://github.com/strmt7/TextForensics/commit/5c4bf2eb271dc14c4c482b157cb50951db7a2578)

Registry writes assess chronology under the registry writer lock. A
clean complete full run can clear earlier demotions. A Tier-1 alert
recorded at the same or a later instant prevents that clearing. An
older Tier-1 alert remains in its run archive when a later complete
full run had no Tier-1 alert. Its demotion result then identifies the
later assessment. These checks use the same detector's records in the
selected history directory. Registry clearing requires `full` scope.
A simulated intervening publication verifies
that a new alert saved during scoring is included in the decision.
[Probe and registry behavior](OBSERVATORY.md#trust-map-threading)

The preceding code counted duplicate observation times as temporal
support and reproduced three unintended registry mutations. The focused
probe, CLI, and mutation run passed 208 tests and 8,116 subtests. A
separate cross-revision check created JSON and ZIP cases with the original
simultaneous-run summary and rederived their Trust Maps using that saved
summary and validation registry. Using the newly calculated summary
produced the expected derivation mismatch. Keep original summary and
registry files alongside cases that bind their identities.
[Case replay procedure](OPERATIONS.md#replay-with-a-local-evidence-registry)

The clean wheel on CPython 3.11–3.15 and source archive on 3.15 passed
installed history, registry, and preceding evidence checks. Both archives
reproduced at epochs 1704067200 and zero. All 24 packaged schemas matched
the preceding wheel. Strict Sphinx and all 33 claims passed.

The exact implementation passed 8,175 tests and 8,833 subtests in 24 CPU
batches from a fresh checkout. It collected 8,180 tests across 255 files,
with 5 expected skips. The source census compiled 414 tracked
Python files and 290,708 lines and found no signature mismatches
in existing `Args` sections.

At the preceding hosted revision `81d6d60`, Mutation Testing, Container,
Reproducibility, Semver, Drift Observatory, wheel installation, the
claims gate, the optional API and MCP jobs, and all six OS smoke cells
passed. Core CI reported failures at pre-commit and the coverage upload
across Python 3.11–3.15. Build Provenance passed and the separate
release-signature check failed.
[Hosted Core workflow](https://github.com/strmt7/TextForensics/actions/runs/47393016968) · [Hosted mutation workflow](https://github.com/strmt7/TextForensics/actions/runs/47393016583) · [Hosted Repository Integrity workflow](https://github.com/strmt7/TextForensics/actions/runs/47393016571)

#### Reestablish baselines after detector and provider changes

The [baseline and Python contracts checkpoint](#baseline-epochs-provider-observations-and-python-contracts)
records the implementation and qualification.

### Confidence limits and earlier probe history

Probe alerts now preserve the calculated Wilson confidence interval for
human false positives and the paired ECE increase for matched calibrated
observations. The decision uses the reported increase, and earlier reports
without it still use the stored ECE values. Borderline verdict flip rates
and their lower limits retain enough precision to apply the declared
thresholds. A supplied human false-positive ceiling must be finite and
between zero and one.
[Measurement and alert rules](OBSERVATORY.md#read-the-measurements-and-alerts) · [Wilson interval method](https://www.itl.nist.gov/div898/handbook/prc/section2/prc241.htm) · [Confidence implementation](https://github.com/strmt7/TextForensics/commit/75c9292b2282e0e50459abd7163473d0c2e94aca)

A paired ECE rise from `0.25` to `0.3000004` crossed the `0.05` alert
cutoff. Nineteen false positives among 246 human observations produced a
Wilson lower bound of `0.05000021799327898`, which exceeded the `0.05`
ceiling. A verdict flip fraction of `201 / 20,099` crossed the 1% alert
cutoff. Each fixture failed to trigger the expected decision on the
preceding implementation. Cases at the exact cutoff and an FPR ceiling
of `0.0500001` retain the declared comparison rules. The committed audit
fixture changes only FPR confidence bounds and adds the measured ECE
increase where prior calibrated observations exist.

A probe selects its baseline and preceding record from strictly earlier
observations of the same detector on the same frozen corpus. A dry run
at an existing run's instant or at an earlier date uses only eligible
observations. Reusing an item ID in another corpus cannot introduce a
verdict change. Version and provider checks use the same elapsed UTC age.
Exactly seven days stays inside the window. Seven days plus one second
triggers the existing age rule, including for offset-aware timestamps
paired with a naive UTC timestamp. Saved historical manifests remain
readable and the installed history test compares them with the original
results.
[Probe run commands](OBSERVATORY.md#cli-reference) · [Combined qualification revision](https://github.com/strmt7/TextForensics/commit/e8210c22532bfcfdab44209d7f8885abc289c3c1)

The focused confidence check passed 432 tests and 8,116 subtests. The
combined focused probe and mutation check passed 197 tests and 8,116
subtests. All 642 existing probe-run mutation entries retained their IDs
and were checked at their active sites. The fresh wheel on CPython
3.11–3.15 and source archive on 3.15 exercised both changes and the
preceding replay checks. All 24 packaged schemas matched the preceding
wheel. Both archives reproduced at epochs 1704067200 and zero. Strict
Sphinx and all 33 claims passed.

The exact implementation passed 8,167 tests and 8,833 subtests in 24 CPU
batches from a fresh checkout. It collected 8,172 tests across 255 files,
with 5 expected skips. The source census compiled 414 tracked
Python files and 290,422 lines and found no signature mismatches
in existing `Args` sections.

At the preceding hosted revision `6cd7913`, Mutation Testing, Container,
Reproducibility, Semver, Drift Observatory, wheel installation, the
claims gate, the optional API and MCP jobs, and all six OS smoke cells
passed. Core CI reported failures at pre-commit and the coverage upload
across Python 3.11–3.15. Build Provenance passed and the separate
release-signature check failed.
[Hosted Core workflow](https://github.com/strmt7/TextForensics/actions/runs/47390672363) · [Hosted mutation workflow](https://github.com/strmt7/TextForensics/actions/runs/47390672153) · [Hosted Repository Integrity workflow](https://github.com/strmt7/TextForensics/actions/runs/47390672289)

#### Count clean probe observations at distinct times

The [probe observation order checkpoint](#distinct-probe-observation-times-and-registry-order)
records the implementation and qualification.

### Score-shift precision and local HTTP startup

Score-shift reports and alerts use the same statistical rule. A statistic
retains its calculated precision when rounding would land on the alert
cutoff. Holm adjustment uses the unrounded KS tails. The KS calculation
uses an integer common denominator for the cumulative rank gap and
converts to a float only at the end. An overall KS screening signal
with an unadjusted tail is recorded as `screening_only`. A KS alert
still uses the adjusted tail for a measured slice.
[Measurement guide](OBSERVATORY.md#interpret-score-shift-and-verdict-intervals) · [Implementation revision](https://github.com/strmt7/TextForensics/commit/45fdf1c45b7bb6022b59487d9be965bcf4a94be6)

The synthetic PSI of `0.20000047773547416` now triggers its expected
alert while the KS distance remains below `0.1`. Two raw KS tails of
`0.02499984` produce Holm-adjusted tails of `0.04999968`, which keep the
applicable slice alerts. A raw KS distance of `0.09999975` remains below
the effect floor. An exact empirical tenth retains its value without
subtraction of rounded proportions. Five regressions failed on the
preceding revision. The focused run passed 433 tests and 8,116 subtests.
All 820 affected probe metrics and probe-run mutation records retained
their IDs and were checked at their active sites.

The first CPU qualification reached the installed web tests with FastAPI
0.165.1 and OpenTelemetry API 1.46.0. FastAPI's native request
instrumentation raised a logger signature error before routing. The API
and web app now share explicit FastAPI configuration that disables native
instrumentation and automatic exporter setup. Both apps served requests
with FastAPI 0.165.1 and 0.115.0. The installed wheel at the checked
revision also served both health endpoints and the browser home route
with FastAPI 0.165.1 and OpenTelemetry API 1.46.0. The focused service
and installed tests passed 160 tests and 1,043 subtests. The 116 affected
web mutation records retained their IDs and were checked at their active
sites.
[Installation guide](INSTALLATION.md#browser-ui-bare-server--vm) · [FastAPI instrumentation configuration](https://fastapi.tiangolo.com/advanced/opentelemetry/) · [Combined qualification revision](https://github.com/strmt7/TextForensics/commit/7ddc89ac261fa59875ebc464f485d8fc933aa1bf)

Clean wheels on CPython 3.11–3.15 and a source install on 3.15 passed
exact alert-boundary checks, screening status, and the preceding
archive and report replay checks. All 24 packaged schemas matched the
preceding wheel. Both archives reproduced at epochs 1704067200 and
zero. Strict Sphinx and all 33 claims passed.

The exact implementation passed 8,151 tests and 8,833 subtests in 24 CPU
batches from a fresh checkout. It collected 8,156 tests across 255 files,
with 5 expected skips. The source census compiled 414 tracked
Python files and 290,172 lines and found no signature mismatches
in existing `Args` sections.

On the preceding hosted revision, Mutation Testing, Container,
Reproducibility, Semver, wheel installation, the claims gate, the optional
API and MCP jobs, and all six OS smoke cells passed. Core CI reported
failures at pre-commit and the coverage upload across Python 3.11–3.15.
Build Provenance passed and the separate release-signature check failed.
[Hosted Core workflow](https://github.com/strmt7/TextForensics/actions/runs/47385558623) · [Hosted mutation workflow](https://github.com/strmt7/TextForensics/actions/runs/47385558524) · [Hosted Repository Integrity workflow](https://github.com/strmt7/TextForensics/actions/runs/47385558563)

#### Preserve precision in calibration and false-positive decisions

The [confidence and earlier-history checkpoint](#confidence-limits-and-earlier-probe-history)
records the implementation and qualification.

### Compatible native scales in probe comparisons

The operational and source-group comparisons now share a check for
whether paired scores use the same recorded direction and bounds. Each
score must also fit within its declared bounds. Operational metrics
report `n_incompatible_score_pairs` when scored pairs are excluded.
If the remaining pairs use several scales, the comparison withholds the
pooled shift. Coverage and categorical observations remain available.
The paired diagnostic retains its separate eligibility requirements.
Oversized integer scores and bounds produce field-specific errors in
the Python metrics and archive readers.
[Measurement guide](OBSERVATORY.md#read-the-measurements-and-alerts) · [Paired diagnostic](OBSERVATORY.md#compare-paired-scores-from-saved-runs) · [Implementation revision](https://github.com/strmt7/TextForensics/commit/044d7d3c0658149ce8cda090bcff79d1ace77fa9)

The 0–1 to 0–100 comparison now reports 50 excluded pairs, no compatible
pairs, and no alert. A separate case keeps a true shift on 50 compatible
pairs even when two scores are excluded. Eight regression cases failed
on the preceding revision. The focused run passed 401 tests and 8,116
subtests. The 642 surviving probe-run mutation records retained their
IDs, and one equivalent site was retired when the separate manifest
range check was removed. A saved compatible paired diagnostic matched
byte for byte, including the recorded numeric types of the bounds.

Clean wheels on CPython 3.11–3.15 and a source install on 3.15 passed
scale exclusion, alert eligibility, and overflow checks. The installed
history and report replay checks also passed. All 24 packaged schemas
matched the preceding wheel. Both archives reproduced at epochs
1704067200 and zero. Strict Sphinx and all 33 claims passed.

The exact implementation passed 8,146 tests and 8,831 subtests in 24 CPU
batches from a fresh checkout. It collected 8,151 tests across 255 files,
with 5 expected skips. The source census compiled 414 tracked
Python files and 290,040 lines and found no signature mismatches
in existing `Args` sections.

On the preceding hosted revision, Mutation Testing, Container,
Reproducibility, Semver, wheel installation, the claims gate, the optional
API and MCP jobs, and all six OS smoke cells passed. Core CI reported
failures at pre-commit and the coverage upload across Python 3.11–3.15.
Build Provenance passed and the separate release-signature check failed.
[Hosted Core workflow](https://github.com/strmt7/TextForensics/actions/runs/47383110908) · [Hosted mutation workflow](https://github.com/strmt7/TextForensics/actions/runs/47383110667) · [Hosted Repository Integrity workflow](https://github.com/strmt7/TextForensics/actions/runs/47383110668)

#### Preserve numerical decisions at the score-shift cutoffs

The [score-shift and HTTP checkpoint](#score-shift-precision-and-local-http-startup)
records the implementation and qualification.

### UTC probe clocks and scoreless run history

The probe runner normalizes its assessment instant to UTC before detector
calls. The metrics API uses the same convention for its assessment
instant and referenced calibration timestamps. A naive datetime or
calibration timestamp means UTC. An offset-aware input retains its
represented instant. Invalid timestamps report the argument or
calibration record that failed, and an out-of-range run time consumes no
observations and writes no history.
[Measurement guide](OBSERVATORY.md#read-the-measurements-and-alerts) · [Python UTC conversion](https://docs.python.org/3/library/datetime.html#datetime.datetime.astimezone)

The run writer retains scoreless observations and their verdict and
calibration context. A run with a null native score uses
`textforensics.probe-run/v2`. Runs with numeric native scores still use
v1, whose validator continues to require numeric scores. Both versions
can share a history. A later run can compare the saved verdict of a
scoreless abstention. Scoreless outcomes contribute to coverage and
verdict statistics, and their native score pairs are unavailable.
The paired diagnostic counts these as missing score pairs. A scoreless
observation's direction declaration does not enter the native score
orientation calculation.
[Run record format](OBSERVATORY.md#prepare-a-frozen-probe-corpus) · [Probe-run schema](../src/textforensics/schemas/probe-run.schema.json) · [Conditional JSON Schema validation](https://json-schema.org/understanding-json-schema/reference/conditionals#if-then-else) · [Implementation revision](https://github.com/strmt7/TextForensics/commit/ce36daff454628d34c660d2647db2db844847aab)

Seven earlier clock cases and two scoreless archive tests failed before
implementation. The combined focused run passed 404 tests and 1,101
subtests, including CLI, JSON Schema and replay checks. Seven isolated
code reversals failed the corresponding regressions. All 643 affected
probe-run mutation records retained their IDs and revalidated. A run in
Pacific time now records the same supplied UTC instant as the equivalent
UTC-aware run. Both validators reject an archive that labels a null
native score as v1. Installed CLI validation accepted numeric v1 and
scoreless v2 fixtures and rejected the same null score under v1. A fixed
numeric archive reproduced byte for byte.

Clean wheels on CPython 3.11–3.15 and a source install on 3.15 passed
UTC, mixed-version history, and prior paired-score and replay checks.
Both archives reproduced at epochs 1704067200 and zero. The revised
probe-run schema matched its checked source, and the other 23 packaged
schemas matched the preceding wheel. Strict Sphinx and all 33 claims
passed.

The exact implementation passed 8,138 tests and 8,833 subtests in 24 CPU
batches from a fresh checkout. It collected 8,143 tests across 255 files,
with 5 expected skips. The source census compiled 414 tracked
Python files and 289,879 lines and found no signature mismatches
in existing `Args` sections.

On the preceding hosted revision, Mutation Testing, Container,
Reproducibility, Semver, wheel installation, the claims gate, the optional
API and MCP jobs, and all six OS smoke cells passed. Core CI reported
failures at pre-commit and the coverage upload across Python 3.11–3.15.
Build Provenance passed and the separate release-signature check failed.
[Hosted Core workflow](https://github.com/strmt7/TextForensics/actions/runs/47380913250) · [Hosted mutation workflow](https://github.com/strmt7/TextForensics/actions/runs/47380913419) · [Hosted Repository Integrity workflow](https://github.com/strmt7/TextForensics/actions/runs/47380913345)

#### Compare probe scores on the same recorded scale

The [native score scale checkpoint](#compatible-native-scales-in-probe-comparisons)
records the implementation and qualification.

### Matched probe cohorts and native score precision

Saved-run score shift now uses the same item IDs for both distributions.
A score must be present in both runs to count toward KS, PSI, and the
50-pair alert threshold. Observation and abstention counts still cover
all recorded outcomes. An available baseline with zero scored pairs
leaves score-shift statistics unavailable. The operational KS tail remains
an independent-sample screening diagnostic. Source-group randomization
is available for separately designed paired inference.
[Measurement guide](OBSERVATORY.md#read-the-measurements-and-alerts) · [Paired diagnostic](OBSERVATORY.md#compare-paired-scores-from-saved-runs) · [Matched-cohort revision](https://github.com/strmt7/TextForensics/commit/d71dd2395d6399915bb734c30e17001676750581)

The synthetic case with 49 unchanged pairs and one-sided scores now
reports 49 pairs, zero KS distance, zero PSI, and no alert. A real shift
at 49 pairs appears in the metrics and reaches the alert floor at 50.
The paired-run suite passed 313 tests and 1,042 subtests. Five new cases
failed before the fix, and four isolated code reversals failed the
corresponding regressions. Three audit expectations change only their
paired counts. A complete-cohort comparison matched byte for byte.

The snapshot comparison also keeps native distribution statistics at
their calculated precision until it builds the report. At a spread
of `4e-7`, an average change of `1e-7` now has a standardized magnitude
of `0.25` even though the displayed spread rounds to `0.0`. The same
ratio holds at spreads below `1e-12`. A constant comparison still has
no standardized value. The focused drift and mutation run passed
454 tests and 8,163 subtests, including three regressions that failed
before the fix. All 299 observatory and 643 probe-run mutation records
retained their IDs and revalidated. The default snapshot fixture matched
byte for byte.
[Snapshot comparison](PYTHON_API.md#compare-two-drift-snapshots) · [Precision revision](https://github.com/strmt7/TextForensics/commit/4828975d62a96b1fc00533badd266d0bfcd1ed8a)

Clean wheels on CPython 3.11–3.15 and a source install on 3.15 passed
matched-score, exact alert-floor, portable history, and native-precision
checks. The preceding installed report and replay checks passed. The
24 packaged schemas matched the preceding revision. Both archives
reproduced at epochs 1704067200 and zero. Strict Sphinx and all 33 claims
passed.

The exact implementation passed 8,128 tests and 8,833 subtests in 24 CPU
batches from a fresh checkout. It collected 8,133 tests across 255 files,
with 5 expected skips. The source census compiled 414 tracked
Python files and 289,589 lines and found no signature mismatches
in existing `Args` sections.

On the preceding hosted revision, Mutation Testing, Container,
Reproducibility, Semver, wheel installation, the claims gate, the optional
API and MCP jobs, and all six OS smoke cells passed. Core CI reported
failures at pre-commit and the coverage upload across Python 3.11–3.15.
Build Provenance passed and the separate release-signature check failed.
[Hosted Core workflow](https://github.com/strmt7/TextForensics/actions/runs/47378182961) · [Hosted mutation workflow](https://github.com/strmt7/TextForensics/actions/runs/47378183260) · [Hosted Repository Integrity workflow](https://github.com/strmt7/TextForensics/actions/runs/47378183003)

#### Use a stable UTC clock for probe runs and calibration age

The [UTC probe clock and archive checkpoint](#utc-probe-clocks-and-scoreless-run-history)
records the implementation and qualification.

### Wide native score comparison

Drift comparisons now preserve finite means and medians when the sum of
large native scores would overflow. Finite paired changes retain their
mean, mean absolute change, and maximum absolute change. Pooled spread
uses a scaled Euclidean norm. When a paired change exceeds the float
range, the comparison retains both distributions and the paired count.
It records `unrepresentable_score_change` and leaves the paired change
statistics unavailable. Independent findings can still establish drift.
An observation score outside the supported numeric range raises a
field-specific error.
[Observatory guide](OBSERVATORY.md#compare-two-snapshots) · [Python API](PYTHON_API.md#compare-two-drift-snapshots) · [Implementation revision](https://github.com/strmt7/TextForensics/commit/84e0e9b20f7cfee0d9cdb5a65d6d51bb271deaac)

The regression selection recorded five failures on the preceding
revision. The focused run passed 405 tests and 41 subtests. Eight
isolated code reversals failed their target regressions. All 299 affected
observatory mutation records retained their IDs and revalidated. A
frozen comparison on the ordinary score scale matched byte for byte.

Clean wheels on CPython 3.11–3.15 and a source install on 3.15 passed
finite wide-score comparisons, the explicit unavailable finding, and
installed CLI serialization. The previous drift settings and archive
replay checks also passed. All 24 packaged schema files matched the
preceding wheel. Both archives reproduced at epochs 1704067200 and zero.
The strict documentation build and all 33 claims passed.

The exact implementation passed 8,122 tests and 8,829 subtests in 24 CPU
batches from a fresh checkout. It collected 8,127 tests across 255 files,
with 5 expected skips. The source census compiled 414 tracked
Python files and 289,490 lines and found no signature mismatches
in existing `Args` sections.

On the preceding hosted revision, Mutation Testing, Container,
Reproducibility, Semver, the wheel install, the claims gate, the optional
API and MCP jobs, and all six OS smoke cells passed. Core CI reported
failures at pre-commit and the coverage upload across Python 3.11–3.15.
Build Provenance passed and the separate release-signature check failed.
[Hosted Core workflow](https://github.com/strmt7/TextForensics/actions/runs/47375324989) · [Hosted mutation workflow](https://github.com/strmt7/TextForensics/actions/runs/47375325032) · [Hosted Repository Integrity workflow](https://github.com/strmt7/TextForensics/actions/runs/47375325114)

#### Measure the same scored probes in both saved runs

The [matched probe cohort checkpoint](#matched-probe-cohorts-and-native-score-precision)
records the implementation and qualification.

### Drift policy validation and exact report cutoffs

The drift observatory checks positive integer sample floors and finite,
nonnegative cutoffs before reading the probe corpus. Reports record the
actual comparison cutoffs, including small values below the display
precision of summary statistics. A zero cutoff requires a change to
flag score, verdict, or calibration drift.
[Python API](PYTHON_API.md#compare-two-drift-snapshots) · [Implementation revision](https://github.com/strmt7/TextForensics/commit/1bb40603748289ba8dd41dcfd685929325f04a1d)

Thirteen new regression subtests failed on the preceding revision. The
focused run passed 401 tests and 39 subtests. Six deliberately introduced
faults failed their regressions. All 299 affected observatory mutation
records revalidated with their original IDs. A frozen comparison with
default settings matched the preceding revision byte for byte.

Clean wheels on CPython 3.11–3.15 and a source install on 3.15 passed
the settings checks, exact-cutoff comparisons, and installed CLI defaults.
The other installed report and archive replay checks passed. The 24
packaged schema files match the preceding wheel. Both archives reproduced
at epochs 1704067200 and zero. The strict documentation build and all
33 claims passed.

The exact implementation passed 8,118 tests and 8,827 subtests in 24 CPU
batches from a fresh checkout. It collected 8,123 tests across 255 files,
with 5 expected skips. The source census compiled 414 tracked
Python files and 289,388 lines and found no signature mismatches
in existing `Args` sections.

On the preceding hosted revision, Container, Reproducibility, Semver,
the wheel install, the optional API and MCP jobs, and all six OS smoke
cells passed. Core CI reported failures at pre-commit and the coverage
upload across Python 3.11–3.15. Mutation Testing was in progress when
checked.
[Hosted Core workflow](https://github.com/strmt7/TextForensics/actions/runs/47372404194) · [Hosted mutation workflow](https://github.com/strmt7/TextForensics/actions/runs/47372403983)

#### Preserve valid drift summaries at large native score magnitudes

The [wide native score checkpoint](#wide-native-score-comparison)
records the implementation and qualification.

### Case reference timing and measured slice provenance

Case validation references now share one UTC assessment time. The
reference builder derives its detector list from the observation lookup,
with sorted detector IDs and the latest observation for each detector.
The native false-positive measurement carries its recorded slice ID
when the registry supplies it. Case limitations describe a recorded
measurement with the record's effective status and any stored confidence
bounds and sample count.
[Operator reference](OPERATIONS.md#assessment-time-and-replay) · [Implementation revision](https://github.com/strmt7/TextForensics/commit/d44759d1a5ad08ef1eda4d5dcc7da0eced6dfd98)

The focused run passed 447 tests and 14 subtests. The two regression
cases failed on the preceding revision. A separate control preserved the
reference order and the latest version for duplicate observations. Five
deliberately introduced faults failed their regressions. All 746 affected
case-module mutation records revalidated with their original IDs.

Valid deterministic reports, case exports, and replay results in the
common registry samples matched the preceding revision byte for byte.
A synthetic case with a measured slice includes the new slice metadata
and stale status. The preceding revision's sealed case still verifies
and replays with its saved disclosure.

Clean wheels on CPython 3.11–3.15 and a source install on 3.15 passed
the new and archived case checks and the earlier assessment and replay
controls. The 24 packaged schema files match the preceding wheel. Both
archives reproduced at epochs 1704067200 and zero. The strict
documentation build and all 33 claims passed.

The exact implementation passed 8,115 tests and 8,810 subtests in 24 CPU
batches from a fresh checkout. It collected 8,120 tests across 255 files,
with 5 expected skips. The source census compiled 414 tracked
Python files and 289,295 lines and found no signature mismatches
in existing `Args` sections.

On the preceding hosted revision, Container, Reproducibility, Semver,
the wheel install, the optional API and MCP jobs, and all six OS smoke
cells passed. Core CI reported failures at pre-commit and the coverage
upload across Python 3.11–3.15. Mutation Testing was in progress when
checked.
[Hosted Core workflow](https://github.com/strmt7/TextForensics/actions/runs/47369336107) · [Hosted mutation workflow](https://github.com/strmt7/TextForensics/actions/runs/47369336083)

#### Validate drift settings and preserve the applied cutoffs

The [drift settings checkpoint](#drift-policy-validation-and-exact-report-cutoffs)
records the implementation and qualification.

### UTC range errors in saved case assessments and record freshness

The evidence and validation parsers now report conversion overflow
using their existing field-specific errors. A v2 case with an unusable
recorded assessment time can pass artifact verification and return
`invalid_evidence_assessment` during replay. The CLI reports a failed
replay with the detector comparison and verification scope available.
Direct validation freshness reports stale for an unusable clock.
The validation registry constructor rejects non-string creation times.
Its documented default applies to an empty creation-time string.
[Operator reference](OPERATIONS.md#assessment-time-and-replay) · [Implementation revision](https://github.com/strmt7/TextForensics/commit/c1ed5c890d55bfabd2b45e9bb86a1d8f71a11f84)

The focused run passed 534 tests and 51 subtests. The new checks cover
both ends of the UTC range, valid boundary instants, invalid registry
creation times, and record freshness. Ten regression outcomes failed
on the preceding revision. Five deliberately introduced faults failed
their regressions. All 1,399 affected mutation records revalidated
with their original IDs. The case observation, evidence-reference,
and limitations helpers now describe their arguments and return values.

Valid deterministic reports, cases, and replay results matched the
preceding revision byte for byte. Clean wheels on CPython 3.11–3.15
and a source install on 3.15 passed the registry-loader, freshness,
and CLI replay checks, including both UTC range errors. The 24
packaged schema files match the preceding wheel. Both archives
reproduced at epochs 1704067200 and zero. The strict documentation
build and all 33 claims passed.

The exact implementation passed 8,112 tests and 8,810 subtests in 24 CPU
batches from a fresh checkout. It collected 8,117 tests across 255 files,
with 5 expected skips. The source census compiled 414 tracked
Python files and 289,228 lines and found no signature mismatches
in existing `Args` sections.

On the preceding hosted revision, Container, Reproducibility, Semver,
the wheel install, the optional API and MCP jobs, and all six OS smoke
cells passed. The hosted diff mutation job passed. Core CI reported
failures at pre-commit and the coverage upload across Python 3.11–3.15.
[Hosted Core workflow](https://github.com/strmt7/TextForensics/actions/runs/47365996576) · [Hosted mutation workflow](https://github.com/strmt7/TextForensics/actions/runs/47365996488)

#### Capture one case-reference clock and identify measured slices accurately

The [case reference checkpoint](#case-reference-timing-and-measured-slice-provenance)
records the implementation and qualification.

### Direct v2 assessment policy and shared UTC normalization

The direct Trust Map and per-detector coverage calls now use the same
positive-day and (0, 1] false-positive limits as a recorded v2
assessment. They validate the assessment settings before reading
observations, including when a batch is empty. The compatibility
wrapper inherits these checks. All predictions in a batch use one
UTC instant. A record becoming available during a batch can change
the next batch's coverage, with consistent decisions within each batch.
[Python API](PYTHON_API.md#load-and-inspect-evidence-registries) · [Implementation revision](https://github.com/strmt7/TextForensics/commit/3eb7efbad347b8a43b297b2f1fc100e1b8fcd0f3)

Both evidence registries use the datetime's UTC-offset result to identify
naive values, including objects whose timezone provider returns `None`.
Tests ran under UTC and a timezone five hours behind UTC. Generation
timestamps remain independent of the v2 assessment instant.
[Python timezone semantics](https://docs.python.org/3/library/datetime.html#determining-if-an-object-is-aware-or-naive)

The 24 new regressions failed on the preceding revision. The focused run
passed 572 tests and 86 subtests with the refactor. Seven deliberately
introduced faults failed their regressions. All 887 affected mutation
records revalidated with their original IDs. Four historical probe rows
now expect the shared `EvidenceError` contract for invalid options.
Valid deterministic v2 and v3 reports, case files, and replay results
matched the preceding revision byte for byte.

Clean wheels on CPython 3.11–3.15 and a source install on 3.15 passed
checks for direct coverage, malformed options, UTC handling, CLI report
and case export, and archived replay. The 24 packaged schema files match
the preceding wheel. Both archives reproduced at epochs 1704067200
and zero. The strict documentation build and all 33 claims passed.

The exact implementation passed 8,102 tests and 8,804 subtests in 24 CPU
batches from a fresh checkout. It collected 8,107 tests across 255 files,
with 5 expected skips. The source census compiled 414 tracked
Python files and 289,143 lines and found no signature mismatches
in existing `Args` sections.

On the preceding hosted revision, Container, Reproducibility, Semver,
the wheel install, the optional API and MCP jobs, and all six OS smoke
cells passed. Core CI reported failures at pre-commit and the coverage
upload across Python 3.11–3.15. The hosted diff mutation job passed.
[Hosted Core workflow](https://github.com/strmt7/TextForensics/actions/runs/47362486013) · [Hosted mutation workflow](https://github.com/strmt7/TextForensics/actions/runs/47362485798)

#### Handle UTC range failures in saved assessments and record freshness

The [UTC range checkpoint](#utc-range-errors-in-saved-case-assessments-and-record-freshness)
records the implementation and qualification.

### Trust Map v3 assessment clock and archive replay

Direct `derive_trust_map` calls validate an explicit `now` before
reading the prediction or robustness iterables. The accepted instant
controls future-record filtering, freshness, probe timing, and the
returned generation timestamp. A call with no explicit time captures
one UTC instant.
[Python API](PYTHON_API.md#load-and-inspect-evidence-registries) · [Implementation revision](https://github.com/strmt7/TextForensics/commit/e4b95a88fa92368c5d48eeb1672b728591e78e85)

Replay uses the bound assessment time when present and the recorded
generation time for earlier maps. An older archive with an unusable
generation label remains eligible for integrity verification and detector
comparison. Its Trust Map replay yields an explicit unavailable-time
warning and an inconclusive outcome when the other checks pass. An invalid
bound time yields a failed replay with a specific assessment-time error.
[Operator reference](OPERATIONS.md#assessment-time-and-replay)

Valid deterministic v2 and v3 reports, case files, and replay results
matched the preceding revision byte for byte. Six deliberately introduced
faults failed their regressions. All 898 affected mutation records
revalidated with their original IDs. The historical malformed-time probe
now expects the explicit error. Its omitted-time scenario runs against a
fixed clock. The source census compiled 414 tracked Python files and
289,023 lines and found no signature mismatches in existing `Args` sections.

Clean wheels on CPython 3.11–3.15 and a source install on 3.15 passed
direct derivation, normal report and replay, and the older case with a
display-only generation label. That case also returned the inconclusive
exit status through the installed CLI. The 24 packaged schema files
match the preceding wheel. Both archives reproduced at epochs 1704067200
and zero. The strict documentation build and all 33 claims passed.

The exact implementation passed 8,078 tests and 8,804 subtests in 24 CPU
batches from a fresh checkout. It collected 8,083 tests across 255 files,
with 5 expected skips.
The optional metrics parser checks used `prometheus-client` 0.26.0
in a temporary test environment.

On the preceding hosted revision, Container, Reproducibility, and
Semver passed. All six Linux, macOS, and Windows smoke cells passed,
as did the wheel install and optional HTTP API and MCP jobs. Mutation
Testing passed with its trial step skipped. Hosted Core reported
failures at pre-commit and the coverage upload across Python 3.11–3.15.
[Hosted Core workflow](https://github.com/strmt7/TextForensics/actions/runs/47358036898) · [Hosted mutation workflow](https://github.com/strmt7/TextForensics/actions/runs/47358037047)

#### Apply one assessment time to a direct v2 batch

The [direct v2 assessment checkpoint](#direct-v2-assessment-policy-and-shared-utc-normalization)
records the implementation and qualification.

### Evidence assessment preflight

The report builder normalizes an explicit assessment time to UTC and
checks the configured limits before detector discovery or execution.
The original registry accepts a positive integer freshness window and
a false-positive ceiling in (0, 1]. The validation registry accepts
a ceiling in [0, 1]. Date-only and naive datetime inputs retain their
UTC interpretation. The assessment time remains separate from the
report generation timestamp.
[Operator reference](OPERATIONS.md#assessment-time-and-replay) · [Python timezone semantics](https://docs.python.org/3/library/datetime.html#aware-and-naive-objects) · [Implementation revision](https://github.com/strmt7/TextForensics/commit/f2fe9f3f8e646a75875b8d2de488e1ff122ee98d)

The focused run passed 471 tests and 1,084 subtests. Six deliberately
introduced faults failed their regressions. Valid deterministic v2 and
v3 reports, cases, and replay results matched the preceding revision
byte for byte. All 300 report and validation mutation records
revalidated. The default diff mutation run had no changed targets in
its configured module set. The source census compiled 414 tracked
Python files and 288,965 lines.

Clean wheels on CPython 3.11–3.15 and a source install on 3.15 passed
CLI checks for both registry profiles. Invalid CLI settings left the
requested case path absent. Valid settings and an archived case
passed the installed checks. The 24 packaged schema files match the
preceding wheel. Both archives reproduced at epochs 1704067200 and
zero. All 33 claims and the strict documentation build passed.

The exact implementation passed 8,074 tests and 8,789 subtests in 24 CPU
batches from a fresh checkout. It collected 8,079 tests across 255 files,
with 5 expected skips.

On the preceding hosted revision, Container, Reproducibility, and
Semver passed. Core CI reported failures at pre-commit and the
coverage upload across Python 3.11–3.15. Mutation Testing was
still running when checked.
[Hosted Core workflow](https://github.com/strmt7/TextForensics/actions/runs/47355058876) · [Hosted mutation workflow](https://github.com/strmt7/TextForensics/actions/runs/47355058681)

#### Validate the direct v3 derivation clock

The [v3 assessment clock checkpoint](#trust-map-v3-assessment-clock-and-archive-replay)
records the implementation and qualification.

### Report and Trust Map generation timestamps

New deterministic reports and case exports validate their supplied
`fixed_timestamp` before using it. The v2 Trust Map producer applies
the same check to `generated_at_utc`. The time must include a UTC
offset, and each component of the offset must be in range. The
artifact keeps the original spelling, including valid compact and
extended forms. Archived v2 cases keep their display generation
label while replay compares the re-derived evidence states.
[Operator reference](OPERATIONS.md#assessment-time-and-replay) · [Implementation revision](https://github.com/strmt7/TextForensics/commit/5f7560e43159486bd80f89db3bca792c496173c4)

The focused run passed 471 tests and 1,095 subtests. Six deliberately
introduced faults failed their regressions. A further 30 date-form and
offset boundary checks passed. Valid deterministic v2 and
v3 reports, cases, and replay results matched the preceding source
revision byte for byte. All 1,128 affected mutation records
revalidated. The source census compiled 414 tracked Python files
and 288,865 lines.

Clean wheels on CPython 3.11–3.15 and a source install on 3.15 passed
CLI report and case export checks for invalid and valid timestamps.
Each also replayed synthetic v2 and v3 cases and the archived case
fixture. The 24 packaged schema files match the preceding wheel.
The wheel and source archive reproduced at epochs 1704067200 and
zero. All 33 claims and the strict documentation build passed.

The exact implementation passed 8,060 tests and 8,789 subtests in 24 CPU
batches from a fresh checkout. It collected 8,065 tests across 255 files,
with 5 expected skips.

The bounded diff mutation run selected the changed case and Trust Map
modules and scheduled 200 case-module trials. The tests caught
all 200 mutations. The focused introduced faults also exercised
the report and Trust Map timestamp paths.

The preceding hosted Container, Reproducibility, and Semver
workflows passed. The hosted mutation workflow completed with its
trial step skipped. Core CI reported failures at pre-commit and the
coverage upload.
[Hosted core workflow](https://github.com/strmt7/TextForensics/actions/runs/47351128876)

#### Validate report assessment inputs before detector execution

The [evidence assessment preflight checkpoint](#evidence-assessment-preflight)
records the implementation and qualification.

### Trust Map field validation

The Python dimension, completeness, and bundle version-pair helpers
report malformed inputs in their error lists. Version and state
checks validate the supplied types before set and dictionary
lookups. Coverage requires string keys and reports invalid counts
in field order. The four allowed bundle and Trust Map pairs and the
scope of legacy v1 completeness checks are preserved.
[Python schema guide](PYTHON_API.md#inspect-and-validate-installed-artifact-schemas) · [Implementation revision](https://github.com/strmt7/TextForensics/commit/89e2e594d014d35cef6c0f856bcec8ac4f4d1303)

The focused suites passed 199 tests and 86 subtests. Forty-seven
existing fixture decisions and diagnostics matched the previous
implementation byte for byte. The regression tests caught seven
deliberately introduced faults. Another 98 typed checks returned
readable diagnostics across v2 and v3. All 26 schema mutation records
revalidated against the source. The tracked-code census compiled
414 Python files and 288,768 lines.

The exact wheel passed the core and optional-dependency checks on
CPython 3.11–3.15. A source install on 3.15 passed the same checks.
Each install exercised malformed fields, v1 compatibility, and
synthetic and archived case replay. The 24 packaged schema files
match the preceding wheel. Both archives reproduced at epochs
1704067200 and zero. The strict documentation build and all 33 claims
passed.

The exact implementation passed 8,057 tests and 8,764 subtests in 24 CPU
batches from a fresh checkout. It collected 8,062 tests across 255 files,
with 5 expected skips. The build batch and the epoch-zero reproduction
passed after moving their temporary outputs off the full workspace filesystem.

The preceding hosted Container, Reproducibility, Semver, and
Mutation Testing workflows passed. Core CI still reported failures
at pre-commit and the coverage upload.
[Hosted core workflow](https://github.com/strmt7/TextForensics/actions/runs/47348153962) · [Hosted mutation workflow](https://github.com/strmt7/TextForensics/actions/runs/47348153689)

#### Validate generation timestamps on new reports and Trust Maps

The [generation timestamp checkpoint](#report-and-trust-map-generation-timestamps)
records the implementation, compatibility fixtures, and installed CLI checks.

### Trust Map stability and finite score ranges

Trust Maps v2 and v3 now exclude numeric verdict stability ratios
outside [0, 1]. An invalid ratio is counted. It leaves the dimension
unknown when no usable measurement remains and limits mixed usable
and invalid measurements to partial. An invalid native-score range
is represented as null in the observed row. The v2 API validates
the supplied drift bound as finite and nonnegative. Report probes
preserve their finite individual scores when their difference
cannot be represented.
[Stability contract](TRUST_MODEL.md#benign-stability) · [Implementation revision](https://github.com/strmt7/TextForensics/commit/8dac9b40c66c343435a1999c19ee04e8bd37eb23)

The regression suite reproduced invalid ratios, nonfinite drift
bounds, and overflowing ranges. The updated tests detect six
deliberately introduced faults. A local grid checked 189 combinations
of ratio boundaries, score range boundaries, and drift bounds for
the expected state and strict JSON output. With fixed timestamps,
a valid built-in report, sealed case, and replay result matched the
preceding implementation byte for byte.
[JSON number syntax](https://www.rfc-editor.org/rfc/rfc8259#section-6) · [Python JSON encoding](https://docs.python.org/3/library/json.html#infinite-and-nan-number-values)

Both Trust Map versions and replay of the synthetic overflow case
passed from wheels on CPython 3.11–3.15 and a source install on 3.15.
The 24 packaged schema files match the preceding build. The wheel
and source archive each reproduced at epochs 1704067200 and zero.
All 33 claims and the strict documentation build passed.

The exact implementation passed 8,037 tests and 8,764 subtests in 24 CPU
batches from a fresh checkout. It collected 8,042 tests across 255 files,
with 5 expected skips.

The configured diff mutation run selected the Trust Map module and
executed 200 trials. Tests caught 162 and 38 matched the recorded
equivalence proofs. All 382 moved report and Trust Map mutation
records revalidated. The source census compiled 414 tracked Python
files and 288,702 lines.

The preceding hosted Container, Reproducibility, and Semver
workflows passed. The hosted mutation workflow completed with its
trial step skipped. Hosted Core CI still reports failure at
pre-commit and the coverage upload.
[Hosted core workflow](https://github.com/strmt7/TextForensics/actions/runs/47345293794)

#### Return validation errors for malformed Trust Maps

The [field validation checkpoint](#trust-map-field-validation)
records the implementation, compatibility fixtures, and installed replay.

### Python schema validation contracts

The schema module now uses consistent input, result, and expected
exception descriptions across 22 public functions. The Python guide
shows how to inspect a cached schema in a core install and how to check
a serialized bundle with the optional validator. It describes schema
validation, Trust Map completeness, and replay from source inputs. The executable syntax tree and the 24
packaged schema files match the preceding revision. All 26 affected
mutation records revalidated at their live sites.
[Python schema guide](PYTHON_API.md#inspect-and-validate-installed-artifact-schemas) · [Contract revision](https://github.com/strmt7/TextForensics/commit/cd9ccd4e658114cde3ed7c373e20b15c00ad864a)

The focused run passed 249 tests and 8,204 subtests. The strict Sphinx
build passed and over 500 local Markdown links and anchors resolved. Both
examples ran from clean wheels on CPython 3.11–3.15 and a source install
on 3.15. The core example ran before installation of the optional
validator. The wheel and source archive were byte-identical across two
builds at each tested epoch, 1704067200 and zero. All 33 claims passed.
The tracked source census compiled 414 Python files and 288,604 lines.
The root architecture overview now directs readers to the current
TFDP/2, forensic report, and Trust Map contracts. The detailed
architecture table identifies the packaged v2 calibration schemas
and the replay entry points for their archived v1 artifacts.
[Architecture overview](https://github.com/strmt7/TextForensics/blob/main/ARCHITECTURE.md) · [Schema versions](ARCHITECTURE.md#6-schema-versions)

[Python cache behavior](https://docs.python.org/3/library/functools.html#functools.lru_cache) · [JSON Schema format annotations](https://json-schema.org/draft/2020-12/json-schema-validation.html#section-7.2.1)

The exact contract revision passed 8,033 tests and 8,744 subtests in 24 CPU
batches from a fresh checkout. It collected 8,038 tests across 255 files,
with 5 expected skips.

On the preceding hosted revision, Container, Reproducibility, and
Semver completed successfully. The hosted core jobs stopped at
pre-commit, skipped the tests, and reported a coverage upload failure.
Local runs supply the CPU test evidence for this checkpoint.
The earlier diff mutation job ran 200 policy-module trials. It killed
183, matched 12 survivors to the equivalence baseline, and reported
five unexplained survivors. A focused reproduction traced one
survivor to an already cached validator exceptions module. The
updated test clears that cache and catches the exact introduced
fault. The schema and policy suites passed 231 tests and 59 subtests
with the correction. Four other policy-module survivors remain open.
[Hosted core workflow](https://github.com/strmt7/TextForensics/actions/runs/47342058166) · [Hosted mutation workflow](https://github.com/strmt7/TextForensics/actions/runs/47342058258) · [Test correction](https://github.com/strmt7/TextForensics/commit/4772b534bdd1d38015604a60620bcb75b9381f5b)

#### Qualify Trust Map stability measurements

The [stability checkpoint](#trust-map-stability-and-finite-score-ranges)
records the implementation, tests, and installed replay results.

### Optional schema validator diagnostics

Schema listing and export load the packaged definitions independently of
the optional validation dependency. General artifact validation and
enterprise-policy validation now report an installation diagnostic if
Python cannot load a callable Draft 2020-12 validator from
`jsonschema`. The two validation paths share the diagnostic. Policy
validation retains its existing error list when the backend raises
`SchemaError`.
[Installation guidance](INSTALLATION.md#docker) · [Schema validation commands](CALIBRATION.md#44-schema-catalog) · [Validator implementation](https://github.com/strmt7/TextForensics/commit/2b70bf7eade516476e03f3a5de6d11091e6f9407)

The baseline raised `AttributeError` on an incomplete namespace import.
The regression tests cover an absent module, an incomplete module, and
a noncallable validator. They also exercise catalog discovery without
loading the optional module. Four introduced faults each failed a
corresponding test.
[Python import behavior](https://docs.python.org/3/reference/import.html#namespace-packages) · [Draft 2020-12 validator API](https://python-jsonschema.readthedocs.io/en/stable/validate/)

The exact implementation passed 8,031 tests and 8,744 subtests in 24 CPU
batches. It collected 8,036 tests across 255 files, with five expected skips.

Clean Linux wheels on CPython 3.11–3.15 and a source install on 3.15
passed CLI discovery and diagnostics in core environments with absent
and incomplete optional packages. The same installs passed artifact
validation with the complete dependency and replay of archived v1
records. The wheel and source archives reproduced at the default epoch
and at epoch zero. All 24 packaged schema files matched the preceding
build byte for byte. All 33 claims passed.

The source census compiled 414 Python files and 288,541 lines. The
argument documentation test matched 601 sections to their signatures.
The hosted Container workflow passed at the preceding checkpoint with
the automated threshold smoke check.
[Container workflow](https://github.com/strmt7/TextForensics/actions/runs/47338754335)

The [Python schema contract review](#python-schema-validation-contracts)
records the follow-up documentation and installed examples.

### Automated threshold workflow check for candidate images

The candidate workflow runs `scripts/check_installed_thresholds.py`
inside the installed image. It checks the source revision, discovers both
v2 schemas, writes a synthetic threshold selection and held-out result,
and replays both files. The check confirms that an AI-only evaluation
records a zero human denominator and an undefined human false-positive
rate. The job summary records the installation's schema count and
successful replay.
[Local reproduction command](INSTALLATION.md#docker) · [Candidate smoke implementation](https://github.com/strmt7/TextForensics/commit/b937dbcbecf1b4b9fdc26edcffedc181fc64371d)

The hosted step's shell command passed locally against the previously
qualified image of `929bd14`, using that image's tag and source revision.
An incorrect expected revision stopped the check before replay. Three
additional controls rejected a missing schema, a numeric rate for the
zero denominator, and an incomplete replay. Actionlint checked the
workflow syntax. The exact new wheel passed the check from a temporary
installation in the same container runtime.
[Container fixture execution](https://docs.docker.com/reference/cli/docker/container/run/)

The exact implementation passed 8,023 tests and 8,744 subtests in 24 CPU
batches. It collected 8,028 tests across 255 files, with five expected skips.

Clean Linux wheels on CPython 3.11–3.15 and a source install on 3.15
ran the same installed threshold check on the exact implementation
revision. The wheel and source archives reproduced at the default
epoch and at epoch zero. All 24 packaged schema files matched the
preceding build byte for byte. All 33 existing claims passed.

The source census compiled 414 Python files and 288,459 lines. The
argument documentation test matched 599 sections to their signatures.

### Installed threshold workflow in the candidate container

The Linux amd64 candidate used the reproduced wheel from source
`929bd147768c70803816ed121c931d319b18f85d`. The installed
`build-info --verify --expected-commit` check passed.

| Artifact | Verified identity |
| --- | --- |
| Wheel SHA-256 | `f1bf1a463640b0bc3ce23add457234e1f0a0abbfa2b702375d5b4288a597ec54` |
| Local image ID | `sha256:d38fecab1ee3dfd28c263ea3412e8e52f5d6e77dedca5936cd2365843ab9af6a` |

The installed CLI listed all 24 schemas and returned both v2 threshold
schemas with matching source digests. It selected a cutoff, wrote the
held-out evaluation, and reproduced both artifacts on separate
synthetic datasets. The evaluation matched the Python pipeline after
excluding its creation timestamp. The zero human denominator yielded a
`null` false-positive rate. The API returned an OK health response and
a `textforensics.forensic-bundle/v2` report from the same image.

The base image used the pinned API dependency set. A qualification run
mounted the optional validation dependencies read-only, accepted both v2
artifacts, and rejected a held-out result with a skipped row.
[Docker installation](INSTALLATION.md#docker) · [Threshold workflow](OPERATIONS.md#32-calibration-replay)

The online build stopped when the environment proxy certificate blocked
the dependency fetch. The scratch build recipe then supplied the
committed hash-pinned dependencies from local wheels. A VFS storage
guard stopped the first offline build before the disk filled. After
reclaiming disposable test checkouts and caches, the cached build
completed. Both attempt logs and the runtime results were retained.
[Docker VFS storage](https://docs.docker.com/engine/storage/drivers/vfs-driver/)

### V2 threshold artifact schemas

The schema catalog exposes `threshold-selection` and `evaluation-result`
for written v2 artifacts. Use `schema show` to export either schema and
install the optional `jsonschema` dependency to validate a record.

```bash
textforensics schema validate selection.json --type threshold-selection
textforensics schema validate evaluation.json --type evaluation-result
```

The catalog checks field types, operating-point rules, and complete
held-out metadata. Diagnostic results may record an empty fit
fingerprint. A rate with no denominator is represented by `null`.
The verifier checks digests, count arithmetic, and replay. It also reads
archived v1 results.
[Calibration schema guide](CALIBRATION.md#44-schema-catalog) · [Schema implementation](https://github.com/strmt7/TextForensics/commit/6d411a2e75fbee011a9e9b57b583667f193aa6ba)

The exact implementation passed 8,022 tests and 8,744 subtests in 24 CPU
batches. It collected 8,027 tests across 255 files, with five expected skips.

Clean Linux wheels on CPython 3.11–3.15 and a source install on 3.15
listed all 24 schemas, validated the two v2 formats, and verified legacy
threshold records. The wheel and source archives were reproducible
at the default epoch and at epoch zero. The two new packaged schemas
matched source byte for byte. All 22 existing schema files matched
the preceding build and all 33 claims passed.

Ajv 8.20.0 in strict mode, with format checking disabled, agreed with
the Python validator on 20 v2 records. Each of seven deliberately
introduced faults failed a corresponding test. The source census compiled
413 Python files and 288,287 lines. The argument documentation test
matched 597 sections to their signatures.

A local reference-container check exhausted scratch space during the
first CPU run. After reclaiming the disposable download cache and
byte-identical scratch build copies, the interrupted batch was rerun on
the same revision. The successful first batch and both attempt logs were
retained.

### CLI threshold evaluation from a saved selection

Use `select-threshold --result-version 2` to save the fitted cutoff.
Create the held-out v2 evaluation with the original fit and evaluation
JSONL files.

```bash
textforensics evaluate-threshold held-out.jsonl --selection selection.json \
  --fit-dataset fit.jsonl -o evaluation.json
```

The command reproduces the cutoff on the fit bytes, checks sample and
source-group separation, and binds the scored evaluation bytes to the
split proof. The result uses the existing v2 evaluation format and can be
replayed by the linked verifier. With `-o`, use a destination distinct
from the saved selection and either dataset.
[Selection, measurement, and replay commands](OPERATIONS.md#32-calibration-replay) · [Evaluation writer implementation](https://github.com/strmt7/TextForensics/commit/d37a253505805197290ed9d281812fbbb8014327)

The exact implementation passed 8,005 tests and 8,736 subtests in 24 CPU
batches. It collected 8,010 tests across 255 files, with five expected skips.

Clean Linux wheels on CPython 3.11–3.15 and a source install on 3.15
passed selection, evaluation, and linked replay. The wheel and source
archives were reproducible at the default epoch and at epoch zero.
All 22 packaged schemas matched the preceding build byte for byte.
All 33 existing claims passed.

The operational example generated both artifacts and reproduced the
measurement. Twelve CLI evaluations matched the Python pipeline for four
target FPRs on mixed and single-class inputs. Each of seven deliberately
introduced faults failed a corresponding test.
The source census compiled 413 Python files and 288,175 lines. The
argument documentation test matched 597 sections to their signatures.

### Fit selection and held-out replay

Reproduce the v2 selection and evaluation records with the installed
built-in scorer and original datasets.

```bash
textforensics verify --calibration selection.json --threshold-fit fit.jsonl \
  --benchmark evaluation.json --threshold-split fit.jsonl held-out.jsonl
```

Record `overall_valid`, `calibration.fit_file`,
`calibration.fit_observations`, `benchmark.threshold_selection`, and the
benchmark split and observation statuses. The fit replay checks the
scored file fingerprint again after selection. The linked replay checks
the fit fingerprint, scorer, and cutoff before the evaluation file is
scored. Pass `threshold_fit` to `verify_calibration` for fit-only replay.
Pass both threshold options to `verify_all` for linked Python replay.
[Calibration guide](CALIBRATION.md#42-evaluation-result) · [Linked replay implementation](https://github.com/strmt7/TextForensics/commit/4124da85d5ad27e8421f196a35300f624a445fdd)

The exact implementation passed 7,992 tests and 8,736 subtests in 24 CPU
batches. It collected 7,997 tests across 255 files, with five expected skips.

Clean Linux wheels on CPython 3.11–3.15 and a source install on 3.15
passed linked replay, fit mismatch and cutoff mismatch checks. The wheel
and source archives were reproducible at the default epoch and at epoch
zero. All 22 packaged schemas matched the preceding build byte for byte.
All 33 existing claims passed. The Python and operations examples ran
against local synthetic records.

Independent enumeration agreed on the cutoff and positive counts for 70
fits across five false-positive targets, including tied scores. Nine introduced
faults covering fit and linked replay each failed a corresponding test.
The source census compiled 413 Python files and 287,927 lines. The
argument documentation test matched 596 sections to their signatures.

### Held-out threshold evaluation replay

Run the following command against the saved v2 result and the exact fit
and evaluation files. In Python, pass those paths as `threshold_split` to
`verify_benchmark`.

```bash
textforensics verify --benchmark evaluation.json --threshold-split fit.jsonl held-out.jsonl
```

Record `split_files=verified` and `threshold_observations=reproduced` with
the result. The command checks both file fingerprints, both kinds of
overlap, the evaluation row count, the scorer and the confusion counts
and rates at the saved inclusive cutoff. A reproduction can report an
unknown false-positive rate when the evaluation contains zero human
rows. Verification from the saved v2 JSON also requires a nonempty
held-out scored set and rejects skipped rows.
[Replay guide](CALIBRATION.md#42-evaluation-result) · [Threshold replay implementation](https://github.com/strmt7/TextForensics/commit/1ab700f7985896e87d6bf0f68df8a0ae45067916)

The exact implementation passed 7,979 tests and 8,736 subtests in 24 CPU
batches. It collected 7,984 tests across 255 files, with five expected
skips. Clean wheel installs on CPython 3.11–3.15 and a source install on
3.15 passed replay, count mismatch, and file mismatch checks. The wheel
and source archives reproduced at the default epoch and epoch zero.
All 22 packaged schemas matched the preceding build byte for byte.
All 33 existing claims passed.

An independent check agreed on confusion counts and false-positive rates
in 176 evaluations at exact score ties and adjacent cutoffs.
Each of seven deliberately introduced replay faults failed a focused
regression test. The source census compiled 413 Python files and 287,608
lines. The argument documentation test matched 594 sections to their
signatures.

### Calibration context in snapshot comparisons

The observatory compares calibrated probabilities on paired observations
with matching recorded calibration ID, detector version and family,
execution mode, and native score contract. Remote pairs also require
matching provider versions. Excluded numeric pairs have their own count.
An artifact change retains its configuration finding. The probability
shift alert uses the compatible pairs and the existing sample minimum.
[Snapshot comparison guide](OBSERVATORY.md#compare-two-snapshots) · [Probability calibration](https://scikit-learn.org/stable/modules/calibration)

Clean Linux wheel installs on CPython 3.11–3.15 and a source install on
3.15 exercised configuration changes, compatible shifts, and mixed
coverage in the API, CLI, and Rich summary. On 3.15, compatible comparison
fields matched the preceding wheel after omitting the generation timestamp
and new exclusion count. An independent check agreed on 4,096 context
comparisons. Six individually introduced faults each failed a corresponding
regression test. All 22 packaged schemas matched byte for byte. All 33
claims passed. The source census compiled 413 Python files and 287,339
lines. The argument documentation check matched 593 sections to signatures.
[Calibration context implementation](https://github.com/strmt7/TextForensics/commit/c7023fdcb2d5830e8a32cb4dfff14a70ede5c020)

The first package build exhausted scratch space. After removing verified
duplicate build copies, the same revision produced reproducible wheel
and source archives at both the default epoch and epoch zero. Both
attempt logs were retained.

The exact implementation passed 7,969 CPU tests and 8,736 subtests
across 24 batches. It collected 7,974 items from 255 test files, with
five expected Windows or optional-tool skips.

### Human reference scope in drift snapshots

New snapshots record a digest of the human-labeled probe IDs. A comparison
checks the recorded sets against the labels in the loaded corpus. When
they disagree, the report leaves the human false-positive counts and rates
unavailable and preserves the paired score and verdict results. Legacy
snapshots retain the calculation from the loaded labels with an explicit
unverified reference status. Keep the original corpus with the snapshots.
[Snapshot reference scope](OBSERVATORY.md#compare-two-snapshots) · [Croissant annotation and provenance specification](https://docs.mlcommons.org/croissant/docs/croissant-spec-1.1.html)

Clean Linux wheel installs on CPython 3.11–3.15 and a source install on
3.15 verified matched, changed, and legacy label scope through the
Python API, CLI, and Rich summary. Legacy detector metrics matched the
preceding wheel on 3.15. An independent membership check agreed on
all 4,096 comparisons of the six-probe reference sets. Six individually
introduced faults each failed a corresponding regression test. All 22
packaged schemas matched byte for byte. The wheel and source archive
reproduced at the default epoch and at epoch zero. All 33 claims passed.
The source census compiled 413 Python files and 287,184 lines. The
argument documentation check matched 591 sections to signatures.
[Human reference implementation](https://github.com/strmt7/TextForensics/commit/4bbb61bfa1c0b8f3489bbfc26533bbff4ce3016a)

The exact implementation passed 7,967 CPU tests and 8,728 subtests
across 24 batches. It collected 7,972 items from 255 test files, with
five expected Windows or optional-tool skips.
The hosted container, reproducibility, and semver checks passed on its
handoff revision.
[Container](https://github.com/strmt7/TextForensics/actions/runs/47320523694) · [Reproducibility](https://github.com/strmt7/TextForensics/actions/runs/47320523669) · [Semver](https://github.com/strmt7/TextForensics/actions/runs/47320523735)

### Snapshot comparison coverage

Snapshot reports count probes observed in both snapshots, only in the
baseline, only in the current snapshot, and in neither. The counts
partition the verified corpus. Failure totals count events. The overall
report identifies coverage gaps even when the matched observations are
stable. A reported shift on the matched samples retains its drift status.
[Snapshot comparison guide](OBSERVATORY.md#compare-two-snapshots) · [Reporting available data at each measurement time](https://www.bmj.com/content/bmj/389/bmj-2024-081124.full.pdf#page=43)

Clean Linux wheel installs on CPython 3.11–3.15 and a source install on
3.15 verified full, sparse, disjoint, and failure-only comparisons and
the Rich terminal summary. The existing fields in a full-coverage
comparison matched the preceding wheel on 3.15 after omitting the
generation timestamp. An independent count agreed on all 3,969 ordered
comparisons of nonempty subsets of a six-probe corpus. Six individually
introduced faults each failed a corresponding regression test. All 22
packaged schemas matched byte for byte. The wheel and source archive
reproduced at the default epoch and at epoch zero. All 33 claims passed.
The source census compiled 413 Python files and 287,006 lines. The
argument documentation check matched 587 sections to their signatures.
[Snapshot comparison implementation](https://github.com/strmt7/TextForensics/commit/b3224e36eeb2cd1fcdbfa32bd4ea0cf7bc60a51c)

The exact implementation passed 7,964 CPU tests and 8,721 subtests
across 24 batches. It collected 7,969 items from 255 test files, with
five expected Windows or optional-tool skips.
The hosted container and semver checks passed on its handoff revision.
[Container](https://github.com/strmt7/TextForensics/actions/runs/47317706473) · [Semver](https://github.com/strmt7/TextForensics/actions/runs/47317706453)

### Draft native evidence record comparison

`verify-native-assessment --evidence-record RECORD SLICE` and
`verify_native_evidence_record` replay the native assessment and compare
the draft slice's detector identity, holdout digest, cohort counts,
native false-positive rate, and AI recall. The check compares measured
denominators with the independent pair count. Detector failures in the
assessment leave the measurement incomplete. Review confidence intervals,
the operating-point description, and scope before registering the record.
Retain the complete study results and the dated plan for review.
[Draft record comparison](CALIBRATION.md#recording-native-verdict-evidence) · [TOP 2025 update](https://doi.org/10.1186/s41073-026-00223-0)

Clean Linux wheel installs on CPython 3.11–3.15 and a source install on
3.15 matched two synthetic draft slices and rejected a changed native
rate. On 3.15, the preceding and current wheels returned identical
assessment replay reports when the flag was omitted. All 22 packaged
schemas matched byte for byte. The wheel and source archive reproduced
at the default epoch and at epoch zero. All 33 claims passed. Six
individually introduced faults each failed a corresponding regression
test. The source census compiled 413 Python files and 286,946 lines.
The argument documentation check matched 584 sections to signatures.
[Record comparison implementation](https://github.com/strmt7/TextForensics/commit/efcd6c488dfa220466338d8a36b9200fa6867881)

The exact implementation passed 7,962 CPU tests and 8,721 subtests
across 24 batches. It collected 7,967 items from 255 test files, with
five expected Windows or optional-tool skips.
The hosted container and semver checks passed on its handoff revision.
[Container](https://github.com/strmt7/TextForensics/actions/runs/47314937516) · [Semver](https://github.com/strmt7/TextForensics/actions/runs/47314937682)

### Trust Map context in reports and comparisons

Browser comparison rows preserve both reports' states, reasons, evidence
references, and limitations. The context flag identifies a change in
those details independently of a state change. The comparison labels
missing dimensions and exposes each side's notes through a disclosure.
Rich terminal reports show the same notes alongside the dimension reason.
[Browser comparison](INSTALLATION.md#using-the-browser-workspace) · [W3C guidance on using text alongside color](https://www.w3.org/WAI/WCAG22/Understanding/use-of-color)

Clean Linux wheel installs on CPython 3.11–3.15 and a source install on
3.15 exercised the live local HTTP API, the shipped JavaScript with the
browser test harness, Rich output, and HTML, CSV, and JSON exports. On
3.15, every pre-existing comparison field matched the preceding wheel.
All 22 packaged schemas matched byte for byte. The wheel and source
archive reproduced at the default epoch and at epoch zero. All 33 claims
passed. Six individually introduced faults each failed a corresponding
regression test. The source census compiled 413 Python files and
286,655 lines.
[Report context implementation](https://github.com/strmt7/TextForensics/commit/c48e0f01c0a48f4f207f48f832bbfeca49810d67)

The exact implementation passed 7,945 CPU tests and 8,721 subtests
across 24 batches. It collected 7,950 items from 255 test files, with
five expected Windows or optional-tool skips.

On the report context handoff revision, the hosted container check and
the Windows 3.11, Windows 3.15, and macOS 3.15 smoke jobs passed. The
mutation workflow selected no changed modules for execution.
[Container](https://github.com/strmt7/TextForensics/actions/runs/47311923486) · [CI](https://github.com/strmt7/TextForensics/actions/runs/47311923409) · [Mutation testing](https://github.com/strmt7/TextForensics/actions/runs/47311923418)

### Native study feasibility

`check-native-study-feasibility` and `check_native_study_feasibility` verify
the original split and pair layout against a saved plan. They apply the
assessment's four exact tests to the best possible outcomes before any
detector calls. The diagnostic binds the plan and split digests to the
pair count, adjusted cutoff, and each criterion's best-case p-value.
Use it before measurement to identify targets the planned sample cannot
meet even with perfect outcomes. Size the actual holdout using plausible
rates and review its sampling assumptions.
[Feasibility and power](CALIBRATION.md#checking-sample-feasibility-before-measurement)

Clean Linux wheel installs on CPython 3.11–3.15 and a source install on
3.15 reported both feasibility outcomes and preserved a prior report
when the evaluation file changed. On 3.15, assessments and family replay
reports matched the previous wheel byte for byte. All 22 packaged schema
files matched. The wheel and source archive reproduced at the default
epoch and at epoch zero. All 33 claims passed. Six deliberately introduced
faults each failed a corresponding regression test. An independent
high-precision calculation checked 1,080 best-case p-values. The source
census compiled 413 Python files and 286,490 lines, and the argument
documentation check matched 583 structured sections to their signatures.
[Feasibility implementation](https://github.com/strmt7/TextForensics/commit/17c09d587509f3acf49bd988faf5e2c366f57198)

The exact implementation passed 7,940 CPU tests and 8,721 subtests
across 24 batches. It collected 7,945 items from 255 test files, with
five expected Windows or optional-tool skips.
The hosted container and semver checks passed on its handoff revision.
[Container](https://github.com/strmt7/TextForensics/actions/runs/47308950801) · [Semver](https://github.com/strmt7/TextForensics/actions/runs/47308950778)

### Study preparation, measurement, and replay checkpoints

`assess-native --study-plan` and `assess_native_operating_point_from_plan`
use the plan as the assessment's source of targets, family settings, and
observation mode. They compare the six planned detector, profile, pairing,
and split identity fields before reading the split, then run the ordinary
benchmark and split verification. The plan stays with the archived
inputs. The assessment remains v1 and can be verified without a plan
when reproducing an older workflow.
[Operating-point workflow](CALIBRATION.md#replaying-against-a-predeclared-study-plan) · [Python API](PYTHON_API.md#replay-a-paired-operating-point-assessment)

Run `schema validate --type native-study-plan PLAN` before benchmark
execution to check the plan's schema and the same numeric constraints
used by the assessment. It requires only the plan file. The benchmark
and split checks take place when assessing and replaying the results.
The focused CLI, schema, and mutation-baseline checks passed 238 tests
and 8,216 subtests. The packaged schema registry contains 21 definitions.

The exact assessment implementation passed 7,886 CPU tests and 8,713
subtests. The schema checkpoint passed 7,889 CPU tests and 8,717 subtests
across 24 batches, with five Windows or optional-tool skips. It collected
7,894 items from 254 test files.

The schema checkpoint produced identical wheels and source archives
across repeated builds at both the default epoch and epoch zero.
Clean Linux wheels on CPython 3.11–3.15 and a source
install on CPython 3.15 validated a standalone plan, generated a
byte-identical assessment with the planned and manual settings, and
rejected a changed evaluation file. The claims gate passed all 33 claims.
The source census compiled 410 Python files and 284,609 lines. The
argument documentation test checked 563 structured sections.
[Schema checkpoint](https://github.com/strmt7/TextForensics/commit/df92301defb0d5f21f3ef149afbc99bae422ce5f)

The installed wheel also ran the documented plan template and replay
commands. The previous and current wheels returned the same manual
assessment bytes and exit codes for the defaults, boundary values, and
invalid numeric settings. Seven individually introduced faults in a
disposable package copy each failed a corresponding regression test.
Those checks covered plan identity, alpha, family size, detector replay,
conflicting arguments, plan-file preservation, and offline validation.

`prepare-native-study-family` and `prepare_native_study_family` build
the registration directly from the saved plans before measurement. They
check each plan's contents, compare the shared alpha and family size,
reject equivalent plans, and save the exact plan digests ordered by slice ID.

Clean Linux wheel installs on CPython 3.11–3.15 and a source install on
3.15 prepared and replayed the same two-slice registration. The packaged
versions retained all 22 schema files byte for byte and reproduced their
wheel and source archives at the default epoch and at epoch zero. All 33
claims passed. Five individually introduced faults in a disposable package
copy each failed a corresponding regression test. The source census
compiled 412 Python files and 285,295 lines. The argument documentation
test checked 570 structured sections.
[Preparation implementation](https://github.com/strmt7/TextForensics/commit/cd6fbff072c3fd4af8f9815397c629f18f30b9b2)

The exact preparation implementation passed 7,907 CPU tests and 8,721
subtests across 24 batches, with five expected Windows or optional-tool
skips. It collected 7,912 items from 255 test files.

`benchmark-native --study-plan` and the `study_plan` argument of
`benchmark_native_jsonl` apply the plan's profile and pairing field.
They compare detector identity and both original split digests before
scoring and reuse the split proof for the measurement. Equivalent manual
and planned commands produce the same paired benchmark artifact.
[Planned measurement](CALIBRATION.md#replaying-against-a-predeclared-study-plan)

`--registered-slice FAMILY ID` checks the exact study plan file against
the archived registration before measurement and assessment. The same
check is available through `load_registered_native_study_plan`. Both CLI
commands retain their existing artifact formats when the registered plan
matches.
[Registered measurement and assessment](CALIBRATION.md#verifying-a-registered-study-family)

`check-native-study-family` and `check_native_study_family_plans` check
the registration and the complete list of supplied plans before opening
holdout files. The check and the full replay share the plan identity,
family policy, and duplicate handling. Archive the plan check alongside
the dated study registration and retain the scientific outcomes from the
later assessment replay.

Clean Linux wheel installs on CPython 3.11–3.15 and a source install on
3.15 exercised the plan check before measurement. The previous and
current wheels produced byte-identical full replay reports for complete,
missing, and changed inputs. All 22 packaged schema files matched. The
wheel and source archive reproduced at the default epoch and at epoch
zero. All 33 claims passed. Five individually introduced faults in a
disposable package copy each failed a corresponding regression test. The
source census compiled 413 Python files and 285,858 lines. The argument
documentation test checked 576 structured sections.
[Family preflight implementation](https://github.com/strmt7/TextForensics/commit/46d5e3383938bbbff7dba50ce78d240d2fedc7d5)

The exact family preflight implementation passed 7,921 CPU tests and
8,721 subtests across 24 batches, with five expected Windows or
optional-tool skips. It collected 7,926 items from 255 test files.

The preceding registered-slice checkpoint passed hosted container and
semver checks. Core, mutation, and reproducibility were queued at the
latest check.
[Container](https://github.com/strmt7/TextForensics/actions/runs/47298649796) · [Core CI](https://github.com/strmt7/TextForensics/actions/runs/47298649692) · [Reproducibility](https://github.com/strmt7/TextForensics/actions/runs/47298649767)

Planned benchmark preflight checks links between pair IDs during the
existing layout scan, before scoring. It uses the assessment's rule for
declared sources and normalized text. Equivalent planned and manual
measurements on independent pairs produce the same benchmark. Tests
exercise alternate field names, shared links, and exact normalized text.
[Planned dataset checks](CALIBRATION.md#replaying-against-a-predeclared-study-plan)

Clean Linux wheel installs on CPython 3.11–3.15 and a source install on
3.15 rejected planned pairs linked by declared identifiers or normalized
text and preserved the archived diagnostic benchmarks. Full family replay
reports matched the preceding wheel for complete, missing, and changed
inputs. All 22 packaged schema files matched byte for byte. The wheel and
source archive reproduced at the default epoch and at epoch zero. All 33
claims passed. Six individually introduced faults in a disposable package
copy each failed a corresponding regression test. The source census
compiled 413 Python files and 285,949 lines. The argument documentation
test checked 578 structured sections.
[Dataset preflight implementation](https://github.com/strmt7/TextForensics/commit/b5efb03142d3729421c9a834dfa1b152175c49ce)

The exact dataset preflight implementation passed 7,922 CPU tests and
8,721 subtests across 24 batches, with five expected Windows or
optional-tool skips. It collected 7,927 items from 255 test files.
The hosted container and semver checks passed on its handoff revision.
[Container](https://github.com/strmt7/TextForensics/actions/runs/47303502551) · [Semver](https://github.com/strmt7/TextForensics/actions/runs/47303502512)

`prepare-native-study-plan` and `prepare_native_study_plan` derive the
detector identity and split digests from the selected local adapter and
original files. They use the measurement path's split and pair-layout
checks before writing a v1 plan. Targets and family settings come from
the study design. Preparation makes zero detector calls.
[Plan preparation and measurement](CALIBRATION.md#replaying-against-a-predeclared-study-plan)

Clean Linux wheel installs on CPython 3.11–3.15 and a source install on
3.15 prepared two plans from their original split files, registered and
checked the plans, measured and assessed both slices, and verified the
family. Linked evaluation pairs caused preparation and planned measurement
to fail without replacing earlier artifacts. The preceding and current
wheels produced identical replay reports for complete, missing, and
changed inputs. All 22 packaged schema files matched byte for byte. The
wheel and source archive reproduced at the default epoch and at epoch
zero. The claims gate passed all 33 claims. Six individually introduced
faults each failed a corresponding regression test. The source census
compiled 413 Python files and 286,253 lines. The argument documentation
test checked 581 structured sections.
[Plan preparation implementation](https://github.com/strmt7/TextForensics/commit/3b41f83f8391802edec5b7840a125c2a6c4817c3)

That revision passed 7,929 CPU tests and 8,721 subtests across 24 batches.
It collected 7,934 items from 255 test files, with five expected Windows
or optional-tool skips.

Clean Linux wheel installs on CPython 3.11–3.15 and a source install on
3.15 exercised both commands with the registration. A reformatted plan
was rejected and both archived outputs were preserved. All 22 packaged
schemas matched the previous wheel byte for byte. The wheel and source
archive reproduced at the default epoch and at epoch zero. All 33 claims
passed. Six individually introduced faults in a disposable package copy
each failed a corresponding regression test. The source census compiled
413 Python files and 285,675 lines. The argument documentation test
checked 574 structured sections.
[Registered slice implementation](https://github.com/strmt7/TextForensics/commit/c85e489df52dd4b68f53fa0863dce91a4bf1e3db)

The exact registered-slice implementation passed 7,918 CPU tests and
8,721 subtests across 24 batches, with five expected Windows or
optional-tool skips. It collected 7,923 items from 255 test files.

The preceding planned measurement checkpoint passed hosted container,
reproducibility, and semver checks. The hosted benchmark mutation job
caught 196 changes and validated four existing equivalents, with zero
unexplained survivors. Hosted Core passed Ruff lint and formatting and
stopped at the deferred secret-scanning check.
[Container](https://github.com/strmt7/TextForensics/actions/runs/47296213305) · [Reproducibility](https://github.com/strmt7/TextForensics/actions/runs/47296213313) · [Core CI](https://github.com/strmt7/TextForensics/actions/runs/47296213496) · [Mutation testing](https://github.com/strmt7/TextForensics/actions/runs/47296213469)

Clean Linux wheel installs on CPython 3.11–3.15 and a source install on
3.15 prepared, measured, assessed, and replayed the same two-slice family.
Measurements made with manual settings matched planned measurements byte
for byte. A changed evaluation file left the archived measurement intact.
All 22 packaged schema files matched the preceding wheel. The wheel and
source archive reproduced at the default epoch and at epoch zero. All 33
claims passed. Seven individually introduced faults in a disposable package
copy each failed a corresponding regression test. The source census
compiled 413 Python files and 285,496 lines. The argument documentation
test checked 571 structured sections.
[Planned measurement implementation](https://github.com/strmt7/TextForensics/commit/4b66bd22f08e3b70c47acab8380c08f0ca4d7552)

The exact measurement implementation passed 7,914 CPU tests and 8,721
subtests across 24 batches, with five expected Windows or optional-tool
skips. It collected 7,919 items from 255 test files.

The preceding preparation checkpoint passed hosted container,
reproducibility, and semver checks. Hosted Core passed Ruff lint and
formatting and stopped at the deferred secret-scanning check.
[Container](https://github.com/strmt7/TextForensics/actions/runs/47293518922) · [Reproducibility](https://github.com/strmt7/TextForensics/actions/runs/47293518878) · [Core CI](https://github.com/strmt7/TextForensics/actions/runs/47293518914)

`verify-native-study-family` and `verify_native_study_family` compare
every supplied slice with a frozen registration. They check the raw
plan digest, registered family policy, and assessment replay. The report
retains every registered slice, separates replay from meeting the targets,
and records extra inputs and missing or repeated slices. Synthetic coverage
includes a complete passing family, missed criteria, incomplete observations,
changed inputs, and a duplicate plan with different file bytes.
[Family registration and replay](CALIBRATION.md#verifying-a-registered-study-family)

Fresh Linux wheels on CPython 3.11–3.15 and a source install on 3.15
verified the two-slice workflow and rejected a missing slice and a later
plan edit. All 21 earlier packaged schemas matched the previous wheel
byte for byte. The new registration brings the registry to 22 schemas.
The wheel and source archive reproduced at the default epoch and at
epoch zero. All 33 claims passed. The source census compiled 412 Python
files and 285,124 lines. The argument documentation test checked 568
structured sections. Seven individually introduced faults in a disposable
package each failed a corresponding family regression test.
[Family implementation](https://github.com/strmt7/TextForensics/commit/f81e049d1cb49fc4f228f7c835a96c8f68023c85)

The exact family implementation passed 7,900 CPU tests and 8,721
subtests across 24 batches, with five expected Windows or optional-tool
skips. It collected 7,905 items from 255 test files. One unchanged
standalone timestamp test failed on the first attempt and passed with the
rest of its batch on retry. Both attempt logs were retained.

The family verification checkpoint passed hosted container,
reproducibility, and semver checks. Hosted Core passed Ruff lint and
formatting and stopped at the deferred secret-scanning check.
[Container](https://github.com/strmt7/TextForensics/actions/runs/47291427108) · [Reproducibility](https://github.com/strmt7/TextForensics/actions/runs/47291427036) · [Core CI](https://github.com/strmt7/TextForensics/actions/runs/47291427018)

`verify-native-assessment --study-plan` checks the saved detector and split
identities, pairing field, and qualification settings against an earlier
policy document. Differences produce field paths before detector replay.
The verification result records the exact plan file digest. Preserve the
study's dated record with the plan to establish when those choices were
fixed.
[Plan format and verification](CALIBRATION.md#replaying-against-a-predeclared-study-plan) · [Implementation](https://github.com/strmt7/TextForensics/commit/25e0ee8b5bf49baf6a5f8da9b5fa146aecbba434)

The wheel and source archive reproduced byte for byte and verified a
predeclared plan on CPython 3.15. Fresh Linux wheels on CPython 3.11–3.15
replayed a matching assessment and detected a recalculated result with a
changed human false-positive target. All 12 plan fields detected a changed
value before opening split files. The calibration guide template worked
with its original split and replay rejected a later edit to that split.
With the optional plan omitted, the previous and current wheels emitted
identical assessment and replay JSON for an archived fixture.

The exact implementation revision passed 7,877 CPU tests and 8,713
subtests across 24 batches, with five Windows or optional-tool skips.
The first build-identity batch ran out of scratch space while installing
its pinned tools. It passed on retry after duplicate build copies were
removed.

The source census parsed and compiled 410 Python files with 284,329
lines on the implementation revision. The documentation test checked 560
structured argument sections.

### Hosted follow-up

The study-plan replay revision passed hosted container, reproducibility,
and semver checks. Its mutation workflow skipped execution because its
diff included no modules selected by the hosted trigger. Hosted Core
passed the formatter and stopped at the deferred secret-scanning check.
[Mutation](https://github.com/strmt7/TextForensics/actions/runs/47284983572) · [Container](https://github.com/strmt7/TextForensics/actions/runs/47284983680) · [Reproducibility](https://github.com/strmt7/TextForensics/actions/runs/47284983545) · [Core CI](https://github.com/strmt7/TextForensics/actions/runs/47284983643)

The grouped split checkpoint passed hosted container and reproducibility
checks. Hosted Core CI stopped at pre-commit, where the formatter and the
secret-scanning hook failed. The pinned formatter reproduced edits in
`CONTRIBUTING.md` and `PYTHON_API.md`. Both examples now pass that hook
and the executable documentation tests.
[Container](https://github.com/strmt7/TextForensics/actions/runs/47252405712) · [Reproducibility](https://github.com/strmt7/TextForensics/actions/runs/47252405785) · [Core CI](https://github.com/strmt7/TextForensics/actions/runs/47252405845)

The grouped split checkpoint's diff mutation run reported ten unexplained
benchmark survivors. The benchmark route now includes the legacy fingerprint
tests, and the CLI route includes native assessment tests. Regression cases
cover the fallback read errors in both fingerprint verifiers. Applying each
of the ten reported mutations to a disposable package copy caused its
selected test suite to fail.
[Hosted mutation run](https://github.com/strmt7/TextForensics/actions/runs/47252405734)

### Grouped split checks

`check --source-groups` and the MCP tool `prove_disjointness` expose the
same v2 split proof used in Python benchmark evaluation. The CLI returns
distinct exit codes for verified separation, overlap, and an unknown
proof. Plain `check` and MCP `check_contamination` retain their
sample-only results.
[Grouped split commands](OPERATIONS.md#verify-a-dataset-split) · [Implementation](https://github.com/strmt7/TextForensics/commit/9014f052ee652c2cd983f6ad17e8b24e64b118ba)

An independent graph traversal matched the proof's counts, digests, and
status on 240 synthetic cohorts. Python, the CLI, and both MCP stdio
modes returned the same proof for a group linked across identifier fields.
An installed-wheel comparison checked that all 19 existing MCP tool
definitions stayed compatible. The README workflow evaluated the
separated fixture and stopped before fitting when the source IDs
overlapped. Keep the proof with the original inputs and review source
provenance when designing an independent held-out evaluation.
[Split discipline](BENCHMARKING.md#split-discipline)

The wheel and source archive reproduced byte for byte. Fresh Linux wheels
on CPython 3.11–3.15 exercised all three proof statuses and the legacy
sample check. The source archive passed the same smoke on CPython 3.15.
The source census parsed and compiled 410 Python files with 284,133
lines. The documentation test checked 558 structured argument sections,
including the benchmark helpers and MCP tool inputs.

The exact implementation revision passed 7,867 CPU tests and 8,713
subtests across 24 batches. It collected 7,872 items from 254 files,
with five Windows or optional-tool skips. All 20 packaged schema
checks and all 33 claims checks passed.
[Verified implementation](https://github.com/strmt7/TextForensics/commit/9014f052ee652c2cd983f6ad17e8b24e64b118ba)

### Offline assessment validation

`schema validate --type native-operating-point-assessment` now inspects a
saved assessment without its benchmark or split files. It checks totals,
rates, significance allowances, and whether each decision follows from
its recorded p-value. Full replay recalculates the probabilities and
checks the original inputs. Generation and validation share the event
counts, allowance calculation, and outcome rules. Across 180 synthetic
assessments covering all three outcomes, the v1 JSON matched the previous
implementation and passed the new validator. The schema inventory and
the unknown-schema diagnostic test now derive their names from the registry
or packaged files. Both checks cover the complete installed schema set.
[Assessment procedure](CALIBRATION.md#checking-a-predeclared-operating-point) · [Implementation](https://github.com/strmt7/TextForensics/commit/e41e4b8fedffd619016af9bb06c08a1ae671abe4)

The exact combined revision passed 7,865 CPU tests and 8,708 subtests
across 24 batches. It collected 7,870 items from 254 files and recorded
five Windows or optional-tool skips. All 20 packaged schemas passed their
meta-schema checks. Fresh Linux wheels on CPython 3.11–3.15 reproduced
and validated an earlier v1 assessment. The wheel and source archive
also passed fresh-install replay on CPython 3.15.
[Verified revision](https://github.com/strmt7/TextForensics/commit/2a0b148687efbe614faa2d9c98fb0014d86ac1e6)

The CLI parser, HTTP and MCP launchers, and browser workspace entry point
now describe their inputs, return values, and startup behavior. The
installation guide distinguishes the browser-opening `web` command from
the two launchers that leave navigation to the operator. A launch check
exercised all three browser entry points without starting a server.
[Browser workspace installation](INSTALLATION.md#using-the-browser-workspace)

The source census parsed and compiled 410 Python files with 283,981 lines.
The documentation test checked 551 structured argument descriptions. The
module- and class-scope import graph had 69 modules and 199 internal
edges, with no cycles.

With `canonical-lf/v1`, a synthetic run on 32 paired sources produced
matching verdict transitions and assessment results across LF, CRLF, and
CR text. Each evaluation file retained a distinct digest. This verifies
representation handling for the fixture. The qualification procedure
records how to test format sensitivity on independently sampled sources.
[Prospective qualification](#prospective-cpu-qualification-procedure)

### Native assessment replay

`verify-native-assessment` replays an archived operating-point assessment
using its original paired benchmark and development and evaluation files.
It checks the canonical benchmark identity, then uses the recorded
targets, family size, alpha, and detector replay mode. A reproduced
assessment keeps its original statistical outcome. The tool's result
reports replay success and lists any differing fields.
[Assessment procedure](CALIBRATION.md#checking-a-predeclared-operating-point) · [Python example](PYTHON_API.md#replay-a-paired-operating-point-assessment)

Both distribution formats reproduced byte for byte and passed strict
metadata checks and fresh-install replay on CPython 3.15. Fresh wheels
on Linux with CPython 3.11–3.15 reproduced the same synthetic archive.
The candidate also replayed an assessment saved by the preceding wheel.
Keep the original runtime with study artifacts because cross-platform
floating-point libraries can differ in the final bits of a p-value.
[Replay implementation](https://github.com/strmt7/TextForensics/commit/05573d6472dbf1da07e880c5c7ca59fe3a06ec80)

The exact implementation revision passed 7,851 CPU tests and 8,704
subtests across 24 batches. It collected 7,856 items from 254 files
and recorded five Windows or optional-tool skips. All 19 packaged
schemas passed their checks. A concurrent claims build temporarily
exhausted scratch space. The affected batch passed when rerun alone.

The next qualification run needs the approved source release, original
document groups, independent holdout, and a study plan that fixes the
targets before scoring. Replay each prespecified slice, retain failed
and incomplete results, and record the evidence decision for that slice.
Until the held-out human results qualify, the worst-slice human
false-positive rate remains unknown.
[Qualification steps](#prospective-cpu-qualification-procedure) · [Remaining decisions](#remaining-decisions-and-recommended-order)

The MCP documentation now lists the payload and result fields for seven
drift, dataset, and codec operations. Their Python handlers describe
inputs and returns using the contributor format. Both MCP stdio modes
exercised those operations. The sample-level contamination result now
points readers to the separate source-group check required for qualification.
The documentation check matched 546 structured argument descriptions to
their source signatures.
[MCP operator reference](OPERATIONS.md#inspect-artifacts-through-mcp) · [Documentation review](#python-api-and-documentation-review)

### Earlier replay and arithmetic checkpoints

`drift paired-verify` reproduces a saved comparison using its original
manifest and run files. It checks their three digests and compares all
saved report fields with a new calculation using the recorded slice
family, budget, and seed. The verification result lists differing fields.
The exact, sampled, and unavailable cases have CLI regressions.
The wheel and source archive reproduced byte for byte and their
base installations on CPython 3.15 replayed a report, detected changes
to its measurements, and detected changes to an input file. Fresh
wheels on CPython 3.11–3.15 reproduced the same exact and sampled
archives. The previous and current wheels also produced identical
exact and sampled reports from the same inputs, and the earlier
reports replayed successfully. The source census parsed and compiled
410 Python files with 283,542 lines and checked 532 structured argument
sections.
[Saved diagnostic replay](OBSERVATORY.md#replay-a-paired-diagnostic)

The exact replay revision passed 7,848 CPU tests and 8,704 subtests
across 24 batches. It collected 7,853 items from 254 files and recorded
five Windows or optional-tool skips. Strict Sphinx, 430 local Markdown
links, and all 19 packaged schema checks passed.
[Verified replay revision](https://github.com/strmt7/TextForensics/commit/cdaa03b59230fca36c889c096397a42d1790f3eb)

Hosted Core CI, reproducibility, and mutation testing for the prior
paired-arithmetic handoff were queued at the December 4 check.
[Core CI](https://github.com/strmt7/TextForensics/actions/runs/47242104150) · [Reproducibility](https://github.com/strmt7/TextForensics/actions/runs/47242104421) · [Mutation testing](https://github.com/strmt7/TextForensics/actions/runs/47242104160)

The exact paired-arithmetic revision passed 7,844 CPU tests and 8,704
subtests across 24 batches. It collected 7,849 items from 254 files
and recorded five Windows or optional-tool skips. Both package formats
reproduced byte for byte and passed fresh-install validation on CPython
3.12. The codec version checks passed on wheels across CPython
3.11–3.15. Strict Sphinx, 428 local Markdown links, and 529 documented
argument sections passed their checks.
[Verified arithmetic revision](https://github.com/strmt7/TextForensics/commit/98549939e1f03c72f534d208b649341a7dbddaa4)

The routine reproducibility build now holds one clean source checkout
at a time. On the same December 4 revision, peak additional filesystem
use fell from 299.3 MiB to 240.0 MiB. Both checkout strategies produced
the same wheel and source archive. Two clean builds also agreed at epoch
zero, and the staged container context included the verified wheel.
`--keep` and container-context staging retain the source trees needed
for inspection and archiving.
[Reproducibility checkpoint](https://github.com/strmt7/TextForensics/commit/5c3c4f85977ca8c46b8186bd431c7931370d950b)

That revision passed 7,815 CPU tests and 8,706 subtests across 24 batches.
It collected 7,820 items from 254 files and recorded five Windows or
optional-tool skips. Both installed package formats validated stored
paired results and rejected incomplete digests and nonfinite values.
All 19 packaged schemas passed their meta-schema checks.
[Verified CPU revision](https://github.com/strmt7/TextForensics/commit/5c3c4f85977ca8c46b8186bd431c7931370d950b)

Hosted mutation testing and reproducibility completed successfully
for the prior documentation checkpoint. Its Core CI was still
queued at the December 4 check.
[Mutation testing](https://github.com/strmt7/TextForensics/actions/runs/47233717919) · [Reproducibility](https://github.com/strmt7/TextForensics/actions/runs/47233717965) · [Core CI](https://github.com/strmt7/TextForensics/actions/runs/47233717920)

The packaged `paired-probe-diagnostic` v1 schema accepts exact, sampled,
and unavailable results from the Python and CLI paths. It checks that
both run-file digests appear together when present and that unavailable
slices carry a reason and null measurements. The schema validation
interface also rejects nonfinite measurements, including score bounds
that overflow during JSON parsing.
[Paired diagnostic format](OBSERVATORY.md#compare-paired-scores-from-saved-runs) · [Packaged schema](../src/textforensics/schemas/paired-probe-diagnostic.schema.json)

The named validator checks the pair-count partition, group counts,
assignment budget and seed, raw tails, and the Holm adjustment.
The exact and sampled reproductions validated 800 generated reports
and reproduced both earlier aggregate outputs byte for byte. An
independent calculation matched the Holm results for 960 families
with and without ties.

The schema checkpoint passed 7,809 CPU tests and 8,706 subtests.
Its 24 batches covered 7,814 collected items from 254 files, with
five Windows or optional-tool skips. The generated unknown-schema
fixture now includes the newly registered format.
[Verified schema revision](https://github.com/strmt7/TextForensics/commit/c0d87f88cbc7bffb896dc76bff9f485e3674ec07)

The source-count sensitivity study holds the item count at 50 per
slice. With eight, sixteen, and thirty-two source groups, the shifted
slice cleared the Holm threshold in 3, 75, and 143 of 200 trials.
Stationary family rejections were 0, 4, and 10 of 200. The three group
designs reproduced byte for byte on CPython 3.12 and 3.15. Use the
licensed cohort audit to choose source-group sizes and sensitivity
targets for qualification.
[Source-count sensitivity study](RESEARCH.md#varying-the-number-of-independent-sources)

The December 4 default cache check found no local v2 manifest,
corpus, or holdback. The synthetic runs exercise the saved-record
pipeline. Real grouped probes and held-out false-positive evidence
remain release qualification inputs.

### Artifact codec

`ResultCodec.decode` now checks version migration callback output for
nonfinite values in both schema-validation modes. The ordinary encode
and decode paths reuse the earlier numeric checks, including eager
checks for chunked writes. A deterministic comparison preserved bytes,
decoded values, and chunked reads across 120 synthetic UTF-8 artifacts.
The removed duplicate decode check retired one mutation proof. The
CPython 3.12.14 comparison used seven alternating rounds of 100 bundle encode and
decode pairs. Median CPU time with schema validation fell from 0.19401
to 0.12690 seconds. Without schema validation, it fell from 0.11129 to
0.07711 seconds with the same bundle.
[Codec source](../src/textforensics/result_codec.py) · [Python JSON encoder options](https://docs.python.org/3.15/library/json.html#json.dumps)

Wheel installs on CPython 3.11–3.15 and source installs on 3.12 and
3.15 exercised round-trip bytes, bounded streaming, and migration
output. Both archives reproduced byte for byte. The source census
tokenized, parsed, and compiled 410 Python files with 283,158 lines.
The documentation regression checked 527 structured argument sections
in the runtime and developer scripts.
[Codec verification revision](https://github.com/strmt7/TextForensics/commit/bf416cd8d4747e671fd87ca0b77327ad69140d6a)

The exact codec revision passed 7,817 CPU tests and 8,704 subtests
across 24 batches. It collected 7,822 items from 254 files and recorded
five Windows or optional-tool skips. Strict Sphinx and the check of
428 local Markdown links and anchors also passed.

The codec now checks the type of a declared version before lookup.
Lists, objects, numbers, booleans, and blank strings raise
`VersionMigrationError` in both schema-validation modes. With
structural validation disabled, decode still accepts absent and null
versions. Valid legacy identifiers still select their configured
migration callbacks.
[Version-field revision](https://github.com/strmt7/TextForensics/commit/fcc964a)

### Earlier paired probe checks

The saved-run paired comparison checks the frozen corpus and run
identities, joins native scores by item ID, and reports eligibility
and exclusions by requested slice. It emits paired KS tails, adjustment
over the requested slice family, and digests of the input files,
paired scores, and groups. An unavailable slice retains its place in
the adjustment family. Wheels on CPython 3.11–3.15 and a CPython 3.12
source install compared saved runs in a directory containing only the
two run records and the manifest. Each also ran all 26 documented Python
examples. Both archives reproduced byte for byte, and all 18 packaged
schemas passed. Hosted checks were queued at the December 3 check.
[Paired comparison revision](https://github.com/strmt7/TextForensics/commit/3f5276fe61eff9b5e341f0e9d0dcc0fb3b470e69) · [CI](https://github.com/strmt7/TextForensics/actions/runs/47231205651) · [Mutation testing](https://github.com/strmt7/TextForensics/actions/runs/47231205699) · [Reproducibility](https://github.com/strmt7/TextForensics/actions/runs/47231205675)

The first CPU run caught a missing operator in the relocated scope
selector's mutation-proof explanation. The corrected revision passed
7,803 CPU tests and 8,702 subtests. Its 24 batches collected 7,808 items
from 254 files, with five Windows or optional-tool skips.
[Verified CPU revision](https://github.com/strmt7/TextForensics/commit/efcdc0089e4ab974446228cab66c8aa9f58686f9)

The saved-run simulation examined a three-slice family sharing eight
source groups. The exact Holm-adjusted comparison recorded zero family
rejections in 200 stationary trials and three in 200 trials with a fixed
shift in one slice. Both simulation modes reproduced byte for byte on
CPython 3.12 and 3.15.
Use the active independent group count to plan a sensitivity evaluation
alongside real-corpus lineage and held-out measurements.
[Synthetic comparison design and command](RESEARCH.md#shared-groups-across-a-comparison-family)

The manifest-only source-group audit reports known and unknown items,
group-size histograms, and shared groups across slices. The committed v1
manifest has 400 unassigned items across eight slices. Independent counts
agreed with the audit on 60 seeded synthetic cohorts. Re-encoding a
manifest preserved the counts and corpus fingerprint and changed its
file digest.

The exact audit revision passed 7,790 CPU tests and 8,699 subtests.
Its 24 batches covered 7,795 collected items from 253 files and recorded
five Windows or optional-tool skips.

Wheels on CPython 3.11–3.15 and a CPython 3.12 source install exercised
the audit with only a manifest present, tested the drift input checks,
and ran all 26 documented Python examples. Both package formats
reproduced across two clean builds. All 18 packaged schemas passed.
The hosted jobs were queued at the December 3 check.
[Source-group audit revision](https://github.com/strmt7/TextForensics/commit/def7e7c74921e1416f55f7d470aab7310771d6cf) · [CI](https://github.com/strmt7/TextForensics/actions/runs/47227944740) · [Mutation testing](https://github.com/strmt7/TextForensics/actions/runs/47227944590) · [Reproducibility](https://github.com/strmt7/TextForensics/actions/runs/47227944629)

The mutation runner now uses a single set of encoded source lines when
extracting annotations. The annotation records matched the previous
runner across all 46 modules. Three alternating cold-cache runs on
CPython 3.12 classified all 6,979 baseline entries identically. Median
CPU time fell from 11.475 to 6.867 seconds. The mutation suite passed
71 tests and 8,120 subtests. CPython 3.11–3.15 each reproduced the
Unicode fixture's exact annotation text across LF, CRLF, and bare CR.
[Python AST source positions](https://docs.python.org/3.15/library/ast.html#ast.AST) · [Mutation runner](../scripts/run_mutation.py)

The frozen probe verifier checks declared v2 source digest and revision
fields and compares source assignments with the items in each slice.
Earlier grouped manifests can omit source input records. The reader
also checks JSONL row, text, ID, and label types. The drift CLI reports
malformed manifests as input errors before publishing outputs.

The exact probe verification revision passed 7,787 CPU tests and 8,699
subtests. Its 24 batches covered all 7,792 items collected across 253
files, with five Windows or optional-tool skips.

The committed 400-item v1 manifest verified and reserialized byte for
byte. Wheels on CPython 3.11–3.15 and a CPython 3.12 source install
ran all 26 Python examples and exercised valid and invalid 400-item
synthetic corpora through the installed drift command. The strict
documentation build and all 18 packaged schemas passed. Both package
formats reproduced across two clean builds. The hosted jobs were queued
at the December 3 check.
[Probe verification revision](https://github.com/strmt7/TextForensics/commit/a5789b7a75c41d65d59d327ff1abca6bba2531c5) · [CI](https://github.com/strmt7/TextForensics/actions/runs/47225417734) · [Mutation testing](https://github.com/strmt7/TextForensics/actions/runs/47225417667) · [Reproducibility](https://github.com/strmt7/TextForensics/actions/runs/47225417684)

Report export now copies nested values before returning the serialized
dictionary. A caller can edit that snapshot without changing the
ForensicBundle or another export. The Trust Map docstrings describe
the snapshot return values and the attached dimension returned by a
lookup. Twenty deterministic comparisons with the previous report
builder preserved the JSON bytes, including short inputs, multilingual
text, alternate line endings, and optional legacy fields.

The exact report revision passed 7,769 CPU tests and 8,699 subtests.
Across 24 batches it covered all 7,774 collected items from 253 files,
with five Windows or optional-tool skips.
Wheels on CPython 3.11–3.15 and a CPython 3.12 source install each
ran the 26 documented examples and verified that nested edits leave
the report and other exports intact. Both package formats reproduced
across two clean builds. Report and Trust Map changes re-anchored
382 existing mutation proofs. The hosted jobs were queued at the
December 3 check.
[Report snapshot revision](https://github.com/strmt7/TextForensics/commit/e309812cdf8b6034c8db10fa8ee2fcf0ab0bba61) · [CI](https://github.com/strmt7/TextForensics/actions/runs/47222929355) · [Mutation testing](https://github.com/strmt7/TextForensics/actions/runs/47222929343) · [Reproducibility](https://github.com/strmt7/TextForensics/actions/runs/47222929424)

The source provenance revision records the input digest for every v2
slice and accepts expected commits for the four viewer sources. Live
viewer metadata on December 3 reported the planned split totals for
MAGE, RAID, Beemo, and OpAI-Bench and a revision header for each.
A synthetic viewer exercised a revision change between row responses,
offline reuse from the revision-specific cache, and rejection of a
cached sample whose digest changed. The previous and current builders
produced identical v1 corpus, holdback, and manifest bytes from the
same synthetic inputs and timestamp.

The exact source passed 7,768 CPU tests and 8,699 subtests across 24
batches. It collected 7,773 items from 253 files and recorded five
Windows or optional-tool skips.
Both packages reproduced byte for byte in two builds. The package
comparison confirmed identical runtime code across the two source
revisions. Installed smoke checks verified grouped manifests on
CPython 3.15, and all 18 packaged schemas and the strict docs build
passed. The hosted jobs were queued at the December 3 check.
[Source provenance revision](https://github.com/strmt7/TextForensics/commit/57e2db7f91d62fabedfc263a73abc55e93050227) · [CI](https://github.com/strmt7/TextForensics/actions/runs/47221483970) · [Mutation testing](https://github.com/strmt7/TextForensics/actions/runs/47221484142) · [Reproducibility](https://github.com/strmt7/TextForensics/actions/runs/47221484065)

The grouped probe-corpus revision adds a local v2 builder and verification
through the regular CLI. The exact CPU suite passed 7,767 tests and 8,699
subtests. Its 24 consecutive batches covered all 7,772 collected items
from 253 files, with two Windows and three optional-tool skips.
The committed 400-item v1 manifest still serializes
to its original bytes. A wheel on CPython 3.11–3.15 and source installs on
3.12 and 3.15 each verified a 400-item synthetic v2 corpus, recorded both
digests through `drift run --dry-run`, and rejected an edited group map.
All five wheel installs and the Python 3.12 source install ran the 26
documented Python examples.
History selection used the corpus fingerprint to isolate the versions
even when their item metadata agreed. The local cache lacked the licensed
corpus data files. Group coverage on the real cohort remains unmeasured.
Both distributions built byte for byte in two clean builds. Strict Twine
checks, all 18 packaged schemas, and the strict Sphinx build passed.
The dataset refactor preserved and re-anchored 90 existing mutation proofs.
The 33 claim checks passed locally. The hosted jobs were queued at the
December 3 check.
[Grouped corpus revision](https://github.com/strmt7/TextForensics/commit/72b4b4f999b19b2e8121beec0d8fca051e2e80b8) · [CI](https://github.com/strmt7/TextForensics/actions/runs/47218571300) · [Mutation testing](https://github.com/strmt7/TextForensics/actions/runs/47218571278) · [Reproducibility](https://github.com/strmt7/TextForensics/actions/runs/47218571184)

The paired-inference and native-tail revision passed 7,761 CPU tests and
8,699 subtests with five Windows or optional-tool skips. Its 24 consecutive
batches covered all 7,766 items collected from 253 test files. All six
installed variants ran the 26 Python examples and reproduced the four
archived operating-point assessments.
[Verified paired-inference and native-tail revision](https://github.com/strmt7/TextForensics/commit/c4f348df85b8b01a9840592373fe3058cc9c55ea)

Hosted CI, mutation testing, and reproducibility were queued for the
paired-inference and native-tail source revision when checked.
[CI](https://github.com/strmt7/TextForensics/actions/runs/47214405077) · [Mutation testing](https://github.com/strmt7/TextForensics/actions/runs/47214405082) · [Reproducibility](https://github.com/strmt7/TextForensics/actions/runs/47214405023)

The paired score-shift API revision passed 7,758 CPU tests and 8,699
subtests with five Windows or optional-tool skips. Its 24 consecutive
batches covered 7,763 collected items across 253 files.
[Verified paired score-shift revision](https://github.com/strmt7/TextForensics/commit/9a74cb5e15228db6cc206435b503d2b6fed2fb46)

The December 3 terminal-report and provenance revision passed 7,741 CPU
tests and 8,699 subtests with five Windows or optional-tool skips.
Its 24 consecutive batches covered all 7,746 collected items across 252
files. The subsequent evidence and handoff updates are documentation
changes. The installed-package matrix exercised the wheel on CPython
3.11–3.15 and the source archive on CPython 3.12.
[Verified terminal and provenance revision](https://github.com/strmt7/TextForensics/commit/9d4048684179dbb565a87461e5394c00448002f5)

The December 3 agreement, corpus statistics, and drift-alert revision
passed 7,737 CPU tests and 8,699 subtests with five Windows or optional-tool
skips. Its 24 consecutive batches covered all 7,742 collected items across
252 files. This revision retired two proofs for the removed agreement
branch.
[Verified agreement and drift revision](https://github.com/strmt7/TextForensics/commit/4e4e82c787878da068e26e227da89e2f073ac5fa)

The December 3 health-report and span-reference revision passed 7,725
CPU tests and 8,703 subtests with five Windows or optional-tool skips.
Its 24 consecutive batches covered 7,730 collected items across 252
files.
[Verified health and span revision](https://github.com/strmt7/TextForensics/commit/19050d0b582c090d909e9d4920114056ef33408f)

The December 3 runnable-docs revision passed 7,715 CPU tests and 8,703
subtests with five Windows or optional-tool skips. Its 24 consecutive
batches covered 7,720 collected items across 252 files, including all
21 Python guide examples in that revision.
[Verified runnable-docs revision](https://github.com/strmt7/TextForensics/commit/818fb79b5e3defa85e9db9f804e44d3d0d2dc5fc)

The December 3 CSV score-metadata revision passed 7,692 CPU tests and
8,703 subtests with five Windows or optional-tool skips. Its 24
consecutive batches covered 7,697 collected items across 251 files.
[Verified CSV score-metadata revision](https://github.com/strmt7/TextForensics/commit/f98453eb43064da0fcfd239a92cdba51a09b5e28)

The December 3 dataset cache revision passed 7,689 CPU tests and 8,703
subtests with five Windows or optional-tool skips. The 24 consecutive
batches covered all 7,694 collected items across 251 files.
[Verified cache reader revision](https://github.com/strmt7/TextForensics/commit/a69c9a613675f66a2263655250e6dd6937d8474c)

The December 3 model card revision passed 7,688 CPU tests and 8,703
subtests with five Windows or optional-tool skips. Its 24 consecutive
batches covered all 7,693 collected items across 251 files. One earlier
attempt exposed the exact Markdown fixture for a card with quantitative
metrics. The fixture now expects the supplied measurement in that case.
[Verified model card revision](https://github.com/strmt7/TextForensics/commit/36b6272d1c33262c372552885aefed33f15cfe64)

The December 3 checkpoint recovery revision passed 7,676 CPU tests and
8,703 subtests with five Windows or optional-tool skips. Its 24 consecutive
batches covered all 7,681 collected items across 251 files.
[Verified checkpoint recovery revision](https://github.com/strmt7/TextForensics/commit/a4ab44b9bff8fdcfce755a1d00e9667530c63048)

The December 3 workspace revision passed 7,669 CPU tests and 8,703
subtests with five Windows or optional-tool skips. The 24 consecutive
batches covered all 7,674 collected items across 251 files. One batch
exhausted temporary disk space. After cleanup and limiting temporary
fixture retention, the complete batch passed on retry.
[Verified workspace revision](https://github.com/strmt7/TextForensics/commit/877677e8c5ade484a5be8e402fc45ba8f11dbd67)

The December 3 retry checkpoint passed 7,667 CPU tests and 8,703
subtests with five Windows or optional-tool skips. Two continuous
attempts at earlier revisions ended before pytest reported a result.
Verification then ran every collected test file at one committed
revision in 24 consecutive batches. The batch totals cover all 7,672
collected items across 251 files.

All six installations passed the retry clock cases and 19 runnable
guide examples. The matrix used wheels on Python 3.11–3.15 and a source
install on Python 3.12. Strict Sphinx, all 18 schema checks, strict
package metadata, two byte-identical builds, and the selected lint,
golden, scan, and bundle gates also passed. The earlier cache checkpoint
passed 7,664 CPU tests and 8,703 subtests. Its six installations ran
the cache, probe, diagnostics, and live health scenarios.
[Verified retry revision](https://github.com/strmt7/TextForensics/commit/1c773b70f97050fa030b47a885e899b7b587430b) · [Verified cache revision](https://github.com/strmt7/TextForensics/commit/989ad9f7a25179acdcf0e2681e0128440c3645a1)

The installed retry checkpoint reproduced all four OpAI-Bench assessments
byte for byte. Each retained `criteria_not_met`. The hosted CI and mutation
workflows for the later live health revision were queued at the
latest check.
[Hosted CI](https://github.com/strmt7/TextForensics/actions/runs/47201725807) · [Hosted mutation workflow](https://github.com/strmt7/TextForensics/actions/runs/47201725760)

The formatting follow-up passed all 33 claims and regenerated the report
card byte for byte. Every installed package from the later CPU checkpoint
reproduced the four OpAI-Bench assessment files byte for byte. All four
retained `criteria_not_met`.
[Verified claims revision](https://github.com/strmt7/TextForensics/commit/9de46a2b8ff35a820b1359485e6ba2a9c7f8004a) · [Evidence report card](evidence/report-card.md)

### Archive publication qualification

The OS smoke matrix for Linux, macOS, and Windows now runs the same
archive publication tests as the local release verifier. The tests cover
both ZIP and tar.gz, replacement failures, rollback after interruption,
and recovery of a previously empty or populated destination. The restart
check verifies the restored state and the digest from the subsequent
successful write. A separate process attempts to publish a second archive
while the first writer has swapped the archive and still holds the lock.
The test checks that the old companion stays in place during the wait and
that the second writer leaves a valid archive and its own member digest.

All five publication tests passed locally on Linux against installed wheels
on CPython 3.11–3.15 and the CPython 3.12 source installation. The relevant
local suite passed 97 tests and 29 subtests. The full archive checkpoint
passed 7,640 tests and 8,753 subtests with five skips. With the first
writer's lock bypassed in a local test control, the new test detected
concurrent publication in both archive formats.
[Archive qualification revision](https://github.com/strmt7/TextForensics/commit/bb35e6d)

Use the common command when comparing filesystems or installed builds.

```bash
python -m unittest -v tests.test_bundle.BundlePublicationTests
```

Local runs exercise process interruption and ordinary file operations.
Actual power-loss recovery and results from the hosted macOS and Windows
cells require their own evidence.

The first hosted macOS run exposed a path alias in the test fixtures.
Both Python cells missed the injected replacement failures because the
fixtures compared the temporary-directory spelling against the resolved
destination. A Linux run through a symlinked temporary directory reproduced
all 24 assertion failures. Resolving each fixture root made all five tests
pass under the same alias on each of the six local installations. The
corrected hosted run passed all six cells on Linux, macOS, and Windows
with Python 3.11 and 3.15.
[First macOS job](https://github.com/strmt7/TextForensics/actions/runs/47162297810/job/144452829590) · [Hosted run for the fixture correction](https://github.com/strmt7/TextForensics/actions/runs/47165022263)

Adding the archive job step changed the workflow bytes cited by the
Python-version claim. The refreshed evidence binds that claim to the
current workflow and retains the November records. It verifies the
declared Core and OS smoke matrices. Regenerating the report card passed
all 33 claims. [CI matrix evidence](evidence/runs/EV-20261203-doc-ci-matrix.json)

### Rolling diagnostics

The local metrics collector expires latency, request, and error samples
when they are read as well as when events arrive. It uses a monotonic
clock, retains at most 10,000 samples of each kind, and derives latency
percentiles from one sorted snapshot. The recent request rate averages
over the shorter of one minute and the configured retention window.

A local differential check matched 3,000 active-window snapshots and
checked the sample cap and a concurrent 4,000-request run. On CPython
3.12.3, the median time to record 11,000 events in a synthetic workload
fell from 3.32 seconds to 0.00745 seconds across three interleaved runs
per revision. The benchmark times event recording with a fixed clock.
The exact rolling-window revision passed 7,641 tests and 8,753 subtests
with five skips.
[Metrics contract and regressions](../tests/test_diagnostics.py)

The Prometheus exporter now shares the JSON snapshot's update behavior.
Adding a sample with the same metric name and labels updates its value
without emitting a second series. Distinct label sets retain separate
samples. The focused diagnostics and mutation checks passed 150 tests
and 8,171 subtests with the Prometheus parser installed.
All six local installations retained the latest sample for each series
after 10,000 updates. The installed Python guide demonstrates both output
formats. Replaying all four recorded OpAI-Bench native assessments on the
exact CPython 3.12 package reproduced each artifact byte for byte. All
four retained `criteria_not_met`.
[Prometheus text exposition specification](https://prometheus.io/docs/instrumenting/exposition_formats/) · [Runnable Python example](PYTHON_API.md#record-local-diagnostics-and-export-metrics)

A diagnostics report now derives its `operational` and `metrics` sections
from the same operational sample. A regression test supplied two distinct
CPU readings and showed that the previous report used both. The fixed
report uses the first sample in both sections. A standalone metrics call
still takes a fresh sample. Five interleaved local report calls per
revision had median durations of 0.20264 seconds before the change and
0.10173 seconds after it. Both groups used the same temporary storage
path and the standard readiness checks. The focused diagnostics and
mutation suites passed 151 tests and 8,171 subtests. Six installed builds
verified that the report sections share a sample and standalone exports
take fresh measurements.
[Blocking CPU sampling behavior](https://psutil.io/api/#psutil.cpu_percent) · [Diagnostics regression](../tests/test_diagnostics.py)

Prometheus export now writes newline-terminated lines and uses the
canonical `NaN` spelling. Unquoted label names follow the label-name grammar,
which excludes the colon allowed in metric family names. The exporter
reuses the escaped series key already built when recording a sample.
A comparison recorded 10,000 updates with 5,359 distinct series and
matched the previous finite samples byte for byte after accounting for
the required terminal newline. The Prometheus parser read all 5,359
series. The median for ten exports across nine interleaved batches fell
from 0.08409 seconds to 0.02431 seconds on CPython 3.12.3.
The focused checks passed 153 tests and 8,171 subtests.
[Prometheus text format](https://prometheus.io/docs/instrumenting/exposition_formats/) · [Prometheus names and labels](https://prometheus.io/docs/concepts/data_model/)

All six installations of the later diagnostics revision reproduced each
of the four OpAI-Bench assessment files byte for byte. The held-out
benchmark had 128 source pairs per slice and retained `criteria_not_met`
in all four.
[Installed diagnostics revision](https://github.com/strmt7/TextForensics/commit/9c69f8d1ebaa0b45a9500b042652f17d9ebf6263)

The latency collector now rejects nonfinite, negative, and Boolean
readings before changing the rolling window. The async health check
runs both setup and sampling off the event loop. Regressions verified
that invalid readings preserve the existing metrics and that the health
check returns its report from outside the event loop thread.
The targeted run passed 154 tests and 8,121 subtests, with two parser
checks skipped. All 86 diagnostics and readiness tests passed when
rerun with the Prometheus parser installed.
[Diagnostics Python guide](PYTHON_API.md#record-local-diagnostics-and-export-metrics) · [Asyncio thread offload](https://docs.python.org/3.14/library/asyncio-task.html#asyncio.to_thread)

### Live detector health timestamps

Throughput uses the observation instant for backfilled requests and counts
only requests in the preceding minute. Previously, 28 current requests
and two observations outside that window appeared as 30 current requests
and cleared the warning threshold. The regression exercises both older
and future observations. Alert queries interpret time zones at the cutoff
and include events recorded at that instant. The focused observatory and
mutation suites passed 450 tests and 8,178 subtests. The live health example
and offset cutoff checks also passed on all six local installations.
[Live health example](OBSERVATORY.md#monitor-live-detector-health) · [Python datetime comparisons](https://docs.python.org/3/library/datetime.html#datetime-objects)

The score entropy check now uses one histogram on fresh unit-scale
scores. The previous fallback could raise on a negative native score or
fold larger scores into the highest bin. Finite native scores outside
zero to one remain visible in reports and stay outside the entropy
sample. The new implementation uses half-open bins with a closed final
bin, including the floating-point neighbor immediately below 0.9 in the
lower bin. An independent interval count matched all 1,000 generated
cohorts and 75,009 observations. The refactor removed 23 obsolete mutation
sites from the old histogram code and revalidated the 301 remaining
observatory entries. The focused suites passed 453 tests and 8,132
subtests.
[Histogram interval convention](https://numpy.org/doc/stable/reference/generated/numpy.histogram.html#notes)

The live monitor reference now describes custom check inputs and measured
outputs, the callback timing, report snapshot ownership and saved report
loading. An executable example records a full result, reads the state,
and round-trips the health report. The documentation and focused suites
passed, with 289 tests and 8,121 subtests. The executable syntax and all
299 observatory mutation proofs were checked against the previous source.
[Python health report example](PYTHON_API.md#save-a-live-detector-health-report)

Health-report persistence uses the shared artifact JSON codec. Seven
regression cases reproduced successful writes of nonfinite metadata or
acceptance of nonfinite values in older files, including exponent
overflow. Invalid saves now preserve the previous file, and invalid
loads return no report. The valid UTF-8 fixture keeps identical bytes.
The focused tests passed 297 cases and 8,121 subtests.
Two clean builds reproduced the wheel and source archive. Fresh CPython
3.15.2 installs on both archives verified valid round-trips, retained the
saved bytes on an invalid write, and rejected nonfinite exponent overflow.
[Health-report format](OBSERVATORY.md#monitor-live-detector-health) · [Verified health-report revision](https://github.com/strmt7/TextForensics/commit/5823f6642498b7da2d41596751be924ad3121edd)

Snapshot alert generation now covers calibration artifact and declared
coverage changes. A paired test keeps native and calibrated scores and
verdicts fixed while changing those configuration fields. Both changes
produce alerts, and a separate test checks the custom critical label on
probability shifts and human false-positive increases. Summary JSON
matched 1,000 generated alert lists byte for byte. The focused suites
passed 190 tests and 8,124 subtests, with 299 observatory proofs checked.
The wheel and source archive reproduced on clean builds. Fresh CPython
3.15.2 installs each executed 25 guide examples and emitted the two
configuration alerts from a synthetic snapshot comparison.
[Drift alert guidance](OBSERVATORY.md#compare-two-snapshots) · [Verified drift revision](https://github.com/strmt7/TextForensics/commit/4e4e82c787878da068e26e227da89e2f073ac5fa)

Each health report now retains its state, measurements, and alerts when
later reports are read. A regression held a healthy report while adding
high-latency observations and reproduced its previous mutation into a
critical report. The current report calculates its state and insufficient
data markers from the same observation cutoff. The focused suites passed
454 tests and 8,128 subtests. A fixed-clock check covers an observation
at the freshness boundary. The earlier full run revealed a test asserting
membership in the removed private report cache. The test now checks the
public snapshot for an unobserved detector, and all 48 detector-health
tests passed after the update.

The result recorder validates the entire result first, stores its
latency, available score, error flag, and request at one observation
time, and then checks health once. Single-measurement APIs remain
available. New alerts enter the bounded history before callbacks run.
Regressions exercise a callback that reads the full result, rejection
of a nonfinite score before ingestion, and a raising callback followed
by another result at the same alert severity. The focused health, drift,
and mutation suites passed 506 tests and 8,128 subtests.

On CPython 3.12.3, seven paired runs of 256 synthetic results with a
128-point history took a median 0.21306 seconds before the change and
0.05409 seconds after. Both implementations ended with the same health
state, score, and retained series lengths in that workload. The change
reduced health evaluations for each scored result from four to one.
[Recording one result](OBSERVATORY.md#record-one-detector-result)

The monitor now copies mutable metadata at ingestion and when returning
reports, alert lookups, callback arguments, or serialized dictionaries.
The three regressions reproduced mutations through the submitted metadata,
a returned report, and a callback. The state-and-score entry point reads
the same calculations directly. In seven paired batches with 384 synthetic
detector results, its median was 1.900 ms before and 0.761 ms after. Full
reports took 1.928 ms before and 4.828 ms after with the copies. Paired
results had the same state, score and report data. The focused suites
passed 324 tests and 8,121 subtests. All 299 observatory mutation entries
retained their live operators. Wheel and source installs on CPython
3.15.2 reproduced the callback isolation and saved-report replay.
[Live health interface](OBSERVATORY.md#monitor-live-detector-health) · [Installed health revision](https://github.com/strmt7/TextForensics/commit/9455a631701930333de24abe74de5df0cc8577c6)

### Registry publication

The runtime evidence and validation registry writers now share the
atomic file writer. Both stage UTF-8 JSON with LF line endings, flush
the staged file, replace the destination, and attempt to flush the
parent directory. The loaders continue to accept older CRLF files.
Both writers passed regressions that observe the published bytes at
directory sync, inject a replacement failure, verify the previous file
and temporary-file cleanup, and retry successfully. The earlier writers
failed the directory-sync assertion.

On Linux, the previous and current writers produced identical bytes
for a synthetic runtime record and the checked-in 15-record validation
registry. Both results loaded with their original registry IDs. The
focused suites passed 210 tests and 8,124 subtests. All six Linux
installations reproduced both registry files and passed the CRLF and
replacement-retry scenarios. The OS smoke workflow runs the publication
regressions on Linux, macOS, and Windows with Python 3.11 and 3.15. The
four hosted macOS and Windows jobs passed, including the new step. The
two hosted Ubuntu jobs were queued at the latest check.
[OS smoke workflow](../.github/workflows/ci.yml) · [Hosted verification](https://github.com/strmt7/TextForensics/actions/runs/47183371158)
[Registry Python example](PYTHON_API.md#load-and-inspect-evidence-registries) · [Python text streams](https://docs.python.org/3.14/library/io.html#io.TextIOWrapper) · [Python file replacement](https://docs.python.org/3.14/library/os.html#os.replace)

### Probe outcome accounting

The runner checks that every recorded outcome belongs to the selected
probe IDs. A snapshot with one unselected outcome and one missing
selected outcome previously passed the aggregate count check and could
qualify as a baseline. Both observations and failures outside the scope
now stop the run before it reads labels or publishes history.

The manifest reader checks that supplied failed, abstained, and missing
ID lists contain the recorded number of distinct items. Older records
can omit those lists. A comparison of 301 distinct saved fixture
manifests preserved all 289 previous acceptances and all 12 previous
rejections. The new regressions cover unselected successes and failures
at equal counts, and a complete run that lists a missing item. The
focused probe, benchmark, and mutation suites passed 495 tests and
8,121 subtests. All six installed variants passed the scope and
completeness regression scenarios.
[Frozen probe workflow](OBSERVATORY.md#prepare-a-frozen-probe-corpus)

### Cache lookup and access accounting

Lookup and status inspection now use the same version, configuration,
expiry, and maximum-age checks in the same order. The lookup's existing
invalidation precedence also applies to inspection. If a custom
invalidator clears or replaces the entry during lookup, the original
entry cannot be restored by the subsequent access update.

Both regressions failed before the change and passed after it. The
focused cache and mutation suites passed 183 tests and 8,121 subtests.
On CPython 3.12.3, nine paired batches of 24,000 synthetic cache hits
took median 0.15601 seconds before the change and 0.13873 seconds
after. Both versions ended with the same hit and size accounting in
that workload.
[Cache example](PYTHON_API.md#cache-local-detector-observations)

### Retry status timestamps

The retry status now estimates the next available UTC time by adding the
remaining monotonic wait to the current wall clock. The estimate accounts
for the provider's backoff and the deadline of a live half-open probe.
Reproductions exposed a 1970 timestamp during ordinary backoff and absent
timestamps for the provider and probe waits. The regression tests now
check the UTC estimate and the corresponding readiness delay for all
three cases. The focused retry and mutation suites passed 158 tests and
8,121 subtests, with all 75 retry mutation entries re-anchored.
[Retry gate example](PYTHON_API.md#read-a-retry-gates-next-available-time) · [Python monotonic clock](https://docs.python.org/3.14/library/time.html#time.monotonic)

### Workspace history ordering

The server history walks the in-memory entries in reverse save order.
Pagination used to sort on wall-clock timestamps, so a clock correction
or two matching timestamps could bring an older result to the first page.
The regression cases reproduced both conditions through `/api/analyze`
and `/api/history`, then passed with the corrected order. The same save
order determines which records are evicted at capacity. The focused
workspace and mutation suites passed 290 tests and 8,121 subtests.
Two clean builds produced identical archives, and strict metadata and all
18 schemas passed. Fresh CPython 3.15.2 wheel and source installations
served the documented routes over loopback. Both passed history with
retention enabled and disabled, comparison, and JSON, CSV and HTML export.
[Workspace HTTP routes](INSTALLATION.md#browser-workspace-http-routes) · [Workspace code revision](https://github.com/strmt7/TextForensics/commit/877677e8c5ade484a5be8e402fc45ba8f11dbd67)

### Native score metadata in CSV downloads

CSV downloads now retain a detector's declared native score direction
and lower and upper bounds. The CSV regression reproduced the missing
fields on a detector with a negative lower bound and a scale whose lower
values appear more AI-like. The HTML view already showed those fields.
Both views now read the bounds in the same way. The observations retain
their separate calibration values and identities. The focused workspace,
report and mutation suites passed 217 tests and 8,127 subtests. The 116
workspace mutation entries retain the same operators and source text.
Both CPython 3.15.2 installations served the report routes and returned
CSV rows for the native scale of the installed detector.
[Workspace download behavior](INSTALLATION.md#using-the-browser-workspace) · [Installed export revision](https://github.com/strmt7/TextForensics/commit/f98453eb43064da0fcfd239a92cdba51a09b5e28)

The HTML and CSV views now also carry the analysis profile and submitted
conditions from the forensic bundle. The regressions send text with CRLF
endings, the canonical-LF profile, a language declaration and an editing
regime through the analysis and download routes. Both formats preserve
the stored values. A legacy bundle without representation fields produced
identical HTML and CSV bytes across the change. The focused report,
workspace and mutation suites passed 189 tests and 8,127 subtests.
Two clean builds produced matching wheel and source archives. Strict
package metadata and 18 schemas passed. Fresh CPython 3.15.2 installs
served the profile and declared domain over the documented HTML and CSV
routes and passed build provenance verification.
[Verified input-context revision](https://github.com/strmt7/TextForensics/commit/55b0ccd2c5738311a8e54cb76a6a631ec1eb2a5b)

The Rich terminal summary now uses the same input-description fields.
A CLI regression sends CRLF text, the canonical-LF profile, and an
academic-domain declaration through `report --rich`. Existing console
reports without input context kept their exact output. The Rich,
workspace, and mutation suites passed 186 tests and 8,117 subtests,
including all 13 Rich mutation proof positions.
Fresh wheel installs on CPython 3.11–3.15 and a CPython 3.12 source
install each ran all 25 Python examples, printed the declared input
conditions, wrote the same context to JSON, and replayed the frozen
manifest byte for byte. Both distributions reproduced across clean builds.
[Terminal report context](OPERATIONS.md#portable-analysis-input) · [Verified terminal revision](https://github.com/strmt7/TextForensics/commit/9d4048684179dbb565a87461e5394c00448002f5)

### Runnable Python documentation

The source test suite executes every fenced Python example in the API
and contributor guides in an isolated working directory. The current
21 examples pass. The fixture provides two synthetic JSONL cohorts with
distinct source identities for the dataset examples.
[Contributor guidance](https://github.com/strmt7/TextForensics/blob/main/CONTRIBUTING.md#document-function-contracts) · [Python API guide](PYTHON_API.md)

### Unicode text in cached JSON Lines

The dataset cache, frozen probe corpus, holdback reader, and corpus
builder preserve Unicode separators inside JSON strings. The former
line splitter cut valid records at U+0085, U+2028, and U+2029. The
regressions cover a round trip through the dataset writer, corpus
verification with LF and CRLF, restored holdback metadata, and both
builder inputs for exclusions and fetch resumption. The focused
suites passed 184 tests and 23 subtests. Identical clean builds, strict
Twine and Sphinx, and fresh CPython 3.15.2 wheel and source installations
verified preservation of the text and file digests.

The corpus builder reads these files one record at a time. In five
paired trials on a 16,818,890-byte synthetic cache, both versions
computed the same 10,000 exclusion hashes. Median peak Python-traced
allocation fell from 32.542 MiB to 1.526 MiB in that workload.
[Frozen corpus formats](OBSERVATORY.md#prepare-a-frozen-probe-corpus) · [JSON Lines format](https://jsonlines.org/)

The follow-up applies line-oriented reads in the reproduction tools. The
nine cache readers returned the same rows as before on the tracked
example. Each also passed a fixture with literal Unicode separators,
CRLF records, a blank line and an unterminated final record. Beemo now
uses the first parsed snapshot for prompt counts. The OpAI-Bench
extension reads reserved source identities from its saved input file in
the same way. The focused measurement and reproduction suites passed
65 tests. These checks exercise cache reads and preserve the saved data.

The runtime sample reader checks the saved byte snapshot against its
manifest, then decodes one JSONL record at a time. In seven paired trials
using a 17,457,780-byte synthetic cache, both versions returned the same
10,000 normalized rows. Median read time was 0.10238 seconds before the
change and 0.08517 seconds with line-oriented decoding. Median peak
Python-traced allocation fell from 50.415 MiB to 34.984 MiB. The regression
also covers an earlier cache with CRLF, a Unicode blank line and no final
newline. The focused dataset, probe, and mutation suites passed 225 tests
and 8,144 subtests, and all 90 dataset mutation entries were checked again.
Clean wheel and source installations retained exact Unicode bytes and digests.

### Recover interrupted sample fetches

The RAID, OpAI-Bench and GhostWriter measurement scripts and the joint
RAID/MAGE qualification script share the raw checkpoint reader. It streams
complete UTF-8 JSONL records, adds a missing final newline before append,
and removes an unreadable final record while retaining the exact bytes of
earlier rows. The next fetch retries the missing offset. Corruption followed
by another saved row stops the run and leaves the checkpoint available for
inspection. The regressions cover a complete record without a newline,
a partially written UTF-8 character, a Unicode separator inside a saved
row, and corruption before another record. The dataset and measurement
suites passed 161 tests and 23 subtests. Clean builds were reproducible,
strict package metadata and all 18 schemas passed, and both clean
CPython 3.15.2 installations verified the repair and Unicode cases.
[Benchmarking procedure](BENCHMARKING.md#benchmark-families) · [Checkpoint code revision](https://github.com/strmt7/TextForensics/commit/a4ab44b9bff8fdcfce755a1d00e9667530c63048)

### Qualify score-shift alerts for paired probes

The current score-shift rule combines a KS distance with an approximate
two-sample p-value. That calculation assumes independent samples, while
the probe runner compares repeat scores for the same items. Holm
adjustment addresses multiple comparisons across slices. The underlying
paired design still needs its own null distribution.

A synthetic example with 20 pairs moved eight scores above the reference
range and repeated the remaining twelve. The observed distance was 0.4.
The current approximation gave 0.0591423. Swapping the two run labels
within each of the eight changed pairs yielded two distances at least
as large as observed in 256 assignments, for an exact paired tail of
0.0078125 under pairwise exchangeability. The example is below the
observatory's 50-pair alert floor and illustrates the difference between
the two calculations.

A second synthetic experiment applied the current KS screen and two
permutation schemes to 200 runs with no mean shift. The independent
approximation recorded 21 breaches, item-level permutations 83, and
source-group permutations seven. The simulated items share source
effects. The reproduction command also records sensitivity to a fixed
score shift and the randomization seeds.
All six installed Python variants reproduced the simulation output byte
for byte. An independent check matched 3,200 exact assignments across
200 small cohorts with tied scores.
[Grouped score-shift experiment](RESEARCH.md#score-shift-in-paired-and-grouped-probe-runs)

The paired KS diagnostic now has a Python entry point with explicit group
identifiers, a bound on evaluated assignments, and a seed for sampling.
It reports the distance, pair and group counts, evaluated assignments,
exceedances, and the exact or sampled tail. It collapses tied scores by
group before evaluating assignments. The original simulation reproduced
its output byte for byte, and independent ECDF calculations matched the
exact tail on 100 generated cohorts with ties and repeated source IDs.
The runnable guide exercises joint exchanges within a source. Fresh
CPython 3.15.2 installs from both reproducible archives checked the exact
and sampled paths. The row-order regression uses groups of different
sizes and unequal score changes.
[Paired KS Python example](PYTHON_API.md#compare-paired-scores-with-known-source-groups) · [Paired KS implementation](https://github.com/strmt7/TextForensics/commit/9a74cb5e15228db6cc206435b503d2b6fed2fb46)

On 400 pairs and 199 assignments, the two event implementations produced
identical integer distances. The median of seven alternating runs was
4.071 ms before and 1.814 ms after aggregation on a tied-score fixture.
On a continuous-score fixture, the respective medians were 20.386 ms
and 20.547 ms.

1. Define the paired null and show when exchanging run labels within an
   item is valid. When related items share a source group, plan assignment
   at that level and record how unknown grouping limits the analysis.
   The opt-in v2 builder records dataset-scoped document keys and
   explicit unknowns, carries the base row's identity across supported
   transformations, and includes grouping in the corpus fingerprint.
   Build v2 on the licensed corpus host and save the JSON from
   `drift corpus-audit --manifest MANIFEST` with the qualification
   records. Review the known and unknown counts by slice, group sizes,
   and shared groups across slices. Record the relevant upstream versions
   and validate the documented origins before choosing which paired
   comparisons can support inference. Use
   the builder's offline verification and a dry run to record both
   corpus digests. Establish the new baseline through an eligible full
   or event-driven run in the version-specific history.
   Use `--expect-revision` to identify the viewer commits required for
   a fresh build. The builder checks the reported revision for each
   response and records source input digests. For legacy raw caches,
   keep any independently recovered revision records with the
   qualification evidence. Split totals check the sampling plan, while
   the source input, corpus, and holdback digests identify the files used.
   If the viewer stops serving a required revision, use its previously
   verified cache. To support a future offline snapshot importer,
   preserve the Hub commit and file digests, define row ordering for
   each split, and compare sample offsets, raw row digests, and mapped
   outputs with the viewer route on a permitted reference sample.
   [Metadata audit](RESEARCH.md#source-grouping-in-the-frozen-v100-manifest) · [Grouped corpus build and verification](probe-corpus/README.md#build-a-grouped-corpus)
   [Hub snapshot documentation](https://huggingface.co/docs/huggingface_hub/guides/download#download-an-entire-repository)
2. Save the JSON from `drift paired-compare REFERENCE CURRENT --manifest
   MANIFEST --slice SLICE`, repeating `--slice` for the planned family.
   Check the run identities, exclusions, and per-slice score scales.
   Retain the recorded run, corpus, paired-score, and group digests with
   the analysis. Compare exact assignments on small cohorts and seeded
   assignments on larger ones. Record how the computation budget and
   active-group counts affect the resolution of the tail probabilities.
   [Saved-run paired diagnostic](OBSERVATORY.md#compare-paired-scores-from-saved-runs)
3. Check false-alert frequencies on stationary synthetic and frozen
   cohorts, and compare sensitivity on prespecified drift scenarios.
   Predeclare the minimum shift, acceptable false-alert frequency,
   observation period, slice family, and handling of unavailable slices.
   Measure diagnostic rejections and operational alerts over the
   observation period. Include ties, repeated sources across slices,
   missing pairs, and zero movement. Use the synthetic family study as
   a reproducible input for varying independent group counts and
   assignment budgets.
   [Shared-group simulation](RESEARCH.md#shared-groups-across-a-comparison-family)
4. Validate each saved diagnostic with the packaged v1 schema. Tests
   exercise Python and CLI outputs, including both run-file digests,
   unavailable slices, and exact and sampled seeds. Preserve those
   structural checks when extending the stored result. Version the
   inferential method and its stored settings before
   changing alert decisions. Verify historical runs against their
   original rule and qualify the revised rule on held-out evidence.
   [Paired diagnostic schema](../src/textforensics/schemas/paired-probe-diagnostic.schema.json) · [JSON Schema conditional constraints](https://json-schema.org/understanding-json-schema/reference/conditionals)
[Operator interpretation](OBSERVATORY.md#interpret-score-shift-and-verdict-intervals) · [Current runner](../src/textforensics/probe_runs.py) · [Two-sample KS assumptions](https://docs.scipy.org/doc/scipy/reference/generated/scipy.stats.ks_2samp.html) · [Paired permutation methods](https://docs.scipy.org/doc/scipy/reference/generated/scipy.stats.permutation_test.html)

### Detector catalog and HTTP API

The CLI, HTTP and browser routes, and MCP tool now build each detector
catalog and its plugin health from one discovery. The HTTP regression
records one adapter discovery for a request. Plain CLI output retains
its empty plugin health list unless health or rich output is selected.
A comparison of seven interleaved batches of 50 catalog calls returned
identical data for the stable installed adapters. On CPython 3.12.3, the
median fell from 0.38922 seconds to 0.19406 seconds in that local workload.
The HTTP route contracts now appear in the generated OpenAPI schema.
The installed CPython 3.12 wheel verified one discovery per catalog
through the CLI, HTTP and browser routes, and MCP. That revision passed
7,648 CPU tests and 8,753 subtests with five skips.
[HTTP application example](OPERATIONS.md#create-the-http-app-in-python)

The operator guide now shows how to install the HTTP extra and request
an explicit text representation and declared condition. The example
ran through the ASGI app. The CLI produced the same content digest,
input block, and input conditions for those exact inputs. The route
list matched the generated OpenAPI schema, and both health endpoints
returned their documented statuses.

December 3 checkpoints cover [drift output paths](#drift-input-files-and-run-history),
[probe-run provenance](#probe-run-source-revision),
[case and archive exports](#plain-case-and-archive-output-paths),
[MCP response size](#mcp-response-size),
[installed drift registry selection](#installed-drift-runs-without-a-registry),
[held-out threshold cohort counts](#held-out-threshold-cohort-counts),
[dataset split proof allocations](#dataset-split-proof-allocations),
[streaming tar.gz archives](#streaming-tar-archives),
[archive verification throughput](#archive-verification-throughput),
[bundle publication recovery](#bundle-publication-recovery), and
[Python contracts and operator guides](#python-api-and-documentation-review).

The published case-replay code at `854276c` passed 7,496 tests and 8,670
subtests with five skips. It reproduced its wheel and source archive and
passed 20 JSON/ZIP replay scenarios on each of six clean installations.
The observatory's earlier three-module mutation rerun completed all 200
samples, with zero unexplained survivors or timeouts.
[Case checkpoint](https://github.com/strmt7/TextForensics/commit/854276c9a7b5c8d0dea2d9172b2a88850910da09) · [Hosted mutation result](https://github.com/strmt7/TextForensics/actions/runs/46935398869)

The native benchmark at `e246cf5` measured 128 human seeds and 128 fully
AI-edited endpoints from OpAI-Bench. The built-in detector flagged zero
in **both** groups. It abstained on 59 human and 57 edited documents.
The six installs reproduced the complete aggregate artifact byte for
byte. Each also preserved 120 historical diagnostic results and agreed
with an independent graph traversal on 1,000 split comparisons. A clean
CPython 3.12 run passed 7,500 tests and 8,672 subtests with five skips.
[Reproduction, source selection and counts](CALIBRATION.md#opai-bench-endpoint-pilot)

The pilot reproduction checkpoint `77cd3c4` passed 7,502 CPU tests and
8,679 subtests with five skips. All six installs of the dataset verifier
accepted 180 manifests from each of the two historical fingerprint writers
and detected changed sample entries. The clean run at `a91ffc5` passed
7,507 tests and 8,679 subtests with five skips. Operator registries now have a
published structural schema. The runtime reader independently checks their
content ID and measurement semantics. Registry summaries order active
evaluations by UTC instant and preserve the original timestamp spelling.
[Architecture review and coverage](ARCHITECTURE.md#december-2026-architecture-review) · [Registry commands](OPERATIONS.md#replay-with-a-local-evidence-registry)

Pairing by source identified 34 verdict changes among 128 evaluation
sources. The per-domain results include 23 of 32 news pairs classified
human-like at both endpoints and 20 of 32 report pairs abstained at both.
The full paired benchmark records the class outcomes, transitions,
source assignment digest and evaluated bytes. Each domain has only 32
pairs. Use these observations to design a new independent evaluation.
[Matched-source command and measured tables](CALIBRATION.md#comparing-matched-source-documents)

The clean run at `6973a7e` passed 7,514 tests and 8,683 subtests with five
skips. The 16 packaged schemas passed structural checks in all six
installations. The installed registry summaries agreed with reference
UTC instants on 500 generated histories, including 385 on which lexical
sorting gave a different earliest or latest timestamp.

The native FPR gate previously accepted a synthetic reviewed record
with one measured human outcome, zero flags and an interval of `[0, 0]`
at a 1% ceiling. Trust Map derivation v2 checks the actual metric
sample count, the reported interval, and the one-sided exact limit
when zero flags occur. Results preserve the largest measured upper
bound across records that happen to name their slices identically.
Both derivations are covered by JSON and ZIP historical replay checks.
[Native FPR qualification](CALIBRATION.md#36-qualifying-native-false-positive-evidence)

The report builder also rejects repeated detector IDs before execution and
repeated success or failure rows when it reuses streamed observations.
Previously the same detector could contribute two report observations and
two robustness records. A single failure still appears once in the report.
[Report assembly](ARCHITECTURE.md#110-report-builder-srctextforensicsreportpy)

The paired benchmark checkpoint `187852b` passed 7,523 tests and 8,683
subtests with five skips. Each of six installed packages verified 200
independently tabulated paired cohorts and reproduced the full pilot
plus four domain tables.

The CLI can now derive a v3 Trust Map directly while building a report
or exporting a case. Its output preserves the registry, assessed detector,
measurement policy, original assessment time and optional probe digest.
The report and archived replay use the same detector, clock and registry.
The CLI tests exercise both JSON and ZIP case formats, with the original
probe summary and with that summary missing.
[Creating and replaying v3 cases](OPERATIONS.md#creating-a-v3-trust-map)

The false-positive checkpoint `a4f8607` passed 7,526 tests and 8,686
subtests with five skips. All six tested installations replayed both
qualification versions from original JSON and ZIP cases. Each compared
10,000 zero-event upper limits with an independent Decimal calculation.

Version 2 of the local evidence configuration exposes the same U1 registry
and optional probe summary to HTTP, browser and MCP reports. The HTTP
and MCP case writers include the original record references. Integration
tests replay those cases from the CLI with the same configuration. The
service loads the caller's registry and probe summary during startup.
[Service configuration](OPERATIONS.md#configuring-evidence-for-a-service)

`drift status` now compares the UTC timestamps when selecting an active
corpus across cache directories. The previous lexical sort could choose an
older whole-second timestamp over a later fractional timestamp. The new
`--as-of` switch produces a snapshot at a historical UTC instant for an
archived case. The regression test crosses a corpus and version change
separated by one microsecond.
[Probe summary commands](OBSERVATORY.md#cli-reference)

The CLI v3 checkpoint `bb3e80e` passed 7,530 tests and 8,692 subtests with
five skips. All six installations created v3 reports and replayed JSON
and ZIP cases with the original registry and probe summary. The installed
service suite on CPython 3.12 passed all seven tests across the configured
HTTP, browser, streaming and MCP paths.

The follow-up measured 512 previously unused OpAI-Bench source pairs.
The adapter again produced zero AI-like verdicts in both classes, and
124 pairs changed between human-like and abstained. The exact zero-event
upper limit per 128 human seeds is about 2.31% under independence, above
a 1% ceiling. Paired replay now reruns the CPU adapter to check the full
outcome matrix. The study is a baseline for planning the next detector
experiment. Reproduce it from the pinned Parquet shards.
[Follow-up sampling, measurements and reproduction](CALIBRATION.md#follow-up-on-512-previously-unused-sources)

The clean service checkpoint `7032b3b` passed 7,531 tests and 8,692
subtests with five skips. Reports that use dated probe summaries now
bind the latest run's UTC instant. A future run cannot establish
stability for an earlier case. Replay tests verify exact-time inclusion,
a changed timestamp with the same run IDs and a future run one
microsecond beyond the assessment. The reader retains v1 and v2
historical derivation rules.
[Dated probe evidence](OPERATIONS.md#creating-a-v3-trust-map)

Two exploratory CPU classifiers establish a measurable alternative to the
shipped heuristic on these edited documents. The character model flagged
289 of 512 edited endpoints and 15 human originals. The word model flagged
228 edited endpoints and two human originals. All false flags came from
reports. The development cutoff used only 28 human sources, and the same
benchmark supplied both fit and evaluation domains. Keep these models in
the research path until a prospectively specified rule passes a stronger
independent evaluation.
[Lexical classifier design and results](CALIBRATION.md#exploratory-lexical-classifiers)

The clean coverage run at `ac02479` passed 7,533 tests and 8,692
subtests with five skips. Two package builds produced byte-identical
wheels and source archives. Clean installs on Python 3.11–3.15 and a
3.12 source install verified all 16 packaged schemas, held-out native
reruns and dated probe replay. The skips cover two Windows-only checks
and three tests whose optional tool was unavailable. The local container
used the exact wheel and the pinned dependency files from a cache.
Its health endpoint, v3 HTTP report, case export and replay passed.
[Source inventory and coverage](ARCHITECTURE.md#december-2026-architecture-review)

The frozen lexical models did not transfer to the pinned MAGE test
cohort. It includes 768 human and 768 generated observations per domain
across ten domains. The strongest observed recall was 97 / 768 for the
character model and 26 / 768 for the word model. Neither met the study's
simultaneous 1% FPR and 50% recall criteria in any domain. The next
claim-bearing comparison needs independent sources within the intended
editing regime and a candidate using evidence beyond corpus vocabulary.
[Sampling, bounds and reproduction](CALIBRATION.md#transfer-to-a-separate-corpus)

Both pinned cohorts have a representation-stability diagnostic. Wrapping
to 72 columns changed 23 of 15,360 MAGE verdicts and three of 1,024
OpAI-Bench verdicts. All changes were between human-like and abstention.
The script reproduces the source cohort digests before tallying stratum
counts. Use the same paired design to check extraction formats before
qualifying a new candidate on scientific or other converted documents.
[Measured changes and reproduction](CALIBRATION.md#native-stability-under-fixed-width-wrapping)

Native split verification now also checks the evaluation labels and
reference-class totals against the recorded attempts. The original bytes
and source split can agree even when a result puts observations in the
wrong class. The verifier reports a mismatch for inconsistent labels or
counts. A separate detector rerun checks the actual verdicts.
On a synthetic 20,000-row evaluation, the median local split check took
0.279 seconds versus 0.240 seconds before the change, over six trials
per revision. The check rereads the held-out file to validate its labels
and confirm its digest after the split comparison.
[Native benchmark verification](CALIBRATION.md#35-measuring-detector-native-decisions)

The clean `6392e12` checkout passed 7,537 tests and 8,692 subtests with five
skips. Its reproduced wheel passed on Python 3.11–3.15 and its source
archive passed on 3.12. All six installations verified the original split,
rejected wrong reference-class totals and reproduced the earlier case and
native benchmark checks. The installed 3.12 wheel reproduced the lexical
and native transfer results.
[Transfer and verifier checkpoint](https://github.com/strmt7/TextForensics/commit/6392e12365d11bac3a8b0238a21c8b28e58f3774)

The corpus analyzer now imports a JSONL file only once every row has
loaded. Failed imports can be corrected and retried without counting
the readable prefix twice. Returned per-document statistics are independent
of the internal aggregates. A differential check of 500 generated corpora
preserved aggregate counts, vocabulary and both outlier methods. In a separate
20,000-document CPython 3.12 fixture, peak Python allocations fell from
13.74 MB to 4.09 MB. The analyzer retains compact document counts and derives
the vocabulary from its term counter.
[Corpus regression tests](../tests/test_corpus_analyzer.py)

Corpus statistics exports now copy their length and top-term lists.
Regular-file saves validate the JSON before replacing the destination.
The regressions check an interrupted replacement, nonfinite inputs and
saved data, wrong JSON shape, and unchanged valid UTF-8 bytes. The
Python guide runs a local JSON Lines import and saves and reloads the
descriptive results. The corpus and example suites passed 60 tests.
Two clean builds reproduced both distributions. Fresh CPython 3.15.2
wheel and source installs each ran all 25 examples and checked that
invalid saves leave the previous corpus report intact.
[Python corpus example](PYTHON_API.md#profile-a-local-text-corpus) · [Verified corpus statistics revision](https://github.com/strmt7/TextForensics/commit/a74c0ed321cb12e0d8bf36fe53d1b78b891acc67)

The clean `7d6dc80` checkout passed 7,543 CPU tests and 8,692 subtests with
six skips. Two skips were Windows-only, three required an optional tool,
and the live dependency-closure test could not reach PyPI. The source
census parsed, tokenized and compiled 392 Python files (271,900 lines).
Sphinx built with warnings treated as errors.

Two builds of `7d6dc80` produced identical wheels and source archives.
Clean wheel installs on Python 3.11–3.15 and a source install on 3.12
reproduced the case, benchmark and corpus checks. The installed 3.12 wheel
reproduced both transfer and wrapping studies and passed all seven HTTP,
browser, MCP and CLI evidence integration tests. A local container built
from the exact wheel and cached pinned dependencies passed its health,
v3 HTTP report, case export and replay checks.
[CPU code checkpoint](https://github.com/strmt7/TextForensics/commit/7d6dc8066bbb6c17161f6ff05c2d83b3f89bd30e)

1. Keep each source's revisions together when preparing new evidence.
   Export binary examples with `NormalizedRow.to_benchmark_row()`. RAID
   and OpAI-Bench caches carry the upstream parent in their metadata.
   Keep ambiguous or partially edited examples for a separate regime.
2. Before evaluating another decision rule, record the immutable detector
   configuration, input profile, development data, target human false-positive
   ceiling, minimum useful recall and treatment of abstentions. Reserve
   new sources for the final estimate. Using these pilot outcomes to tune
   a rule makes the pilot part of development for that rule.
3. Measure held-out recall, human false flags and decision coverage per
   declared domain and editing regime. Count unique human sources and
   account for repeated variants in uncertainty estimates. Each pilot domain
   has 32 human sources. The qualifying policy requires at least 100 human
   and 100 AI samples per relevant slice plus its interval and evidence
   checks. Publish a scoped conclusion only when those checks succeed.
4. Repeat the command, package and replay checks below after changing a
   reader, scorer or public result. Separate an unavailable measurement
   from one that failed, and preserve the original artifact for replay.
   The owner retains GPU qualification and the release decision.

## Verified checkpoint

Use `b37b3f14a5b53ec3aeffa47f0643788a4ecdff59` as the reference when reproducing
the figures below. The serial changes documented in the next section were
developed on top of that checkpoint with separate regression coverage.
[Code checkpoint](https://github.com/strmt7/TextForensics/commit/b37b3f14a5b53ec3aeffa47f0643788a4ecdff59)

| Verification | Result on the reference checkpoint | Evidence |
|---|---|---|
| Local full suite | 7,294 passed, 7 skipped, 8,597 subtests passed on CPython 3.12.3 | `pytest tests/ -q` in a clean checkout |
| Mutation proofs | All 7,023 recorded entries revalidated. The changed-module run on identical runtime source classified 196 killed and four equivalent out of 200. | [Hosted mutation run](https://github.com/strmt7/TextForensics/actions/runs/46749100758) |
| Installed package | Clean wheels passed on CPython 3.11–3.15. The source archive passed on 3.12.3. | [CI](https://github.com/strmt7/TextForensics/actions/runs/46749100544) |
| Build repeatability | Two builds agreed at the default epoch and at epoch zero. A shallow GitHub checkout reproduced both distributions byte for byte. | [Reproducibility](https://github.com/strmt7/TextForensics/actions/runs/46749100422) |
| Hosted performance | Nine end-to-end limits and 12 matched comparisons on CPython 3.11.18. The archived baseline came from 3.12 and was remeasured on the current runner. | [Benchmark](https://github.com/strmt7/TextForensics/actions/runs/46749202419) |
| Schemas and documentation | Fourteen packaged schemas validated. Sphinx built with warnings treated as errors. | [CI](https://github.com/strmt7/TextForensics/actions/runs/46749100544) |
| Browser and container | Installed browser checks at 320, 390 and 1250 CSS pixels. The container ran its health and packaged-corpus checks. | [Container](https://github.com/strmt7/TextForensics/actions/runs/46749100496) |

Eighteen of the reference checkpoint's 19 hosted CI jobs passed. The claims
job found a stale digest for the CI workflow after the pinned-build change.
The serial update records the exact workflow digest from `b37b3f1` and
retains the historical matrix evidence artifact.
[Claims job](https://github.com/strmt7/TextForensics/actions/runs/46749100544/job/143006942883)

The serial source checkpoint `ea7bc62` passed all 19 hosted CI jobs,
including all 33 claims. A clean local run passed 7,299 tests and 8,602
subtests with seven skips. Its wheel and source archive agreed byte for
byte with a fresh shallow checkout of the published revision.
[Serial CI](https://github.com/strmt7/TextForensics/actions/runs/46757113011)

The earlier hosted case-export timing crossed the performance limit on one
run. A repeat cleared the same limit. Eight local paired trials gave a median
ratio of 0.976 for wall-time means. Report performance depends in part on the
filesystem used for case storage.
[Initial comparison](https://github.com/strmt7/TextForensics/actions/runs/46737634988) · [Repeat](https://github.com/strmt7/TextForensics/actions/runs/46739858933)

The serial checkpoint's first hosted benchmark recorded a 22.6% increase
in mean time for the 100-word case export. Its median was 12.694 ms against
12.837 ms. The slowest samples were 82.335 ms and 20.156 ms respectively.
Eight local pairs gave a median ratio of 1.023 for wall-time means.
The benchmark workflow now applies the same warmup and sampling profile
to both revisions. It collects at least 100 rounds and uses a three-second
sampling target. The comparison still checks each workload's mean
against a 1.20 ratio.
[Hosted timing](https://github.com/strmt7/TextForensics/actions/runs/46757113836)

The later threshold checkpoint `240df5f` passed all 19 hosted CI jobs and
33 claims. The source-identical threshold change passed 7,317 tests and
8,611 subtests with seven skips locally. Its hosted benchmark passed 12
matched comparisons and nine end-to-end checks. The separate hosted
regression reported a Python 3.12 drift-target crash. Python 3.11 and
3.13 passed. A normal Python 3.12 installed run compared all 34 packaged
probes. The earlier crash remains unexplained.
[CI](https://github.com/strmt7/TextForensics/actions/runs/46833779309) · [Benchmark](https://github.com/strmt7/TextForensics/actions/runs/46832618586) · [Hosted regression](https://github.com/strmt7/TextForensics/actions/runs/46832617087)

### Portable analysis checkpoint

The clean CPU checkout at `e7db193` passed 7,329 tests and 8,657 subtests
with seven skips on CPython 3.12.3. All 14 packaged schemas validated,
Sphinx built with warnings treated as errors, and Twine checked both
distributions. Fresh wheels on Python 3.11–3.15 and the source archive on
3.12 passed the profile and detector replay checks. On an installed 3.12
wheel, 81 mixed newline inputs matched an independent normalization
oracle and reproduced their built-in detector observations.

The runtime source at `a641f7a` passed all 12 same-runner performance
comparisons and nine end-to-end checks. Its default deterministic report
and case export matched `240df5f` byte for byte on the legacy fixture.
A shallow checkout reproduced both package artifacts.
[Source checkpoint](https://github.com/strmt7/TextForensics/commit/a641f7a) · [Benchmark](https://github.com/strmt7/TextForensics/actions/runs/46842688368) · [Reproducibility](https://github.com/strmt7/TextForensics/actions/runs/46842626224)

The targeted case-file mutation run on `e7db193` against `240df5f`
caught all 200 sampled changes with zero timeouts and zero unexplained
survivors. All 19 hosted CI jobs and 33 claims passed on `e7db193`.
The separate hosted regression on the same runtime source at `a641f7a`
passed Python 3.11, 3.12 and 3.13.
[CI](https://github.com/strmt7/TextForensics/actions/runs/46845993484) · [Mutation run](https://github.com/strmt7/TextForensics/actions/runs/46845992728) · [Hosted regression](https://github.com/strmt7/TextForensics/actions/runs/46842626511)

### Research and inference checkpoint

The clean CPU checkout at `e0522c9` passed 7,338 tests and 8,657 subtests
with seven skips on CPython 3.12.3. Threshold evaluation v1 and v2
verified on fresh wheels from Python 3.11 through 3.15 and on the 3.12
source install. Both distributions reproduced at the default epoch and
at epoch zero. A shallow GitHub checkout reproduced the tested package
bytes. The hosted benchmark passed 12 same-runner comparisons and nine
end-to-end assertions. All 19 hosted CI jobs and 33 claims passed, and the
mutation run caught 196 changes and validated four existing equivalents
with zero unexplained survivors.
[Code checkpoint](https://github.com/strmt7/TextForensics/commit/e0522c9) · [CI](https://github.com/strmt7/TextForensics/actions/runs/46861074798) · [Benchmark](https://github.com/strmt7/TextForensics/actions/runs/46861073725) · [Mutation run](https://github.com/strmt7/TextForensics/actions/runs/46861074474)

The container checkpoint at `057f364` passed the same CPU test suite.
The local coverage run measured 87.93% of Python statements and 81.90%
of branches. The hosted container and reproducibility workflows passed.
[Coverage and review priorities](ARCHITECTURE.md#december-2026-architecture-review) · [Container](https://github.com/strmt7/TextForensics/actions/runs/46864148017) · [Reproducibility](https://github.com/strmt7/TextForensics/actions/runs/46864148065)

### Replay and operating point checkpoints

The clean CPU checkout at `056dc8c` passed 7,357 tests. The threshold
checkpoint at `154e637` passed 7,360. Each had seven skips and 8,657
passing subtests on CPython 3.12.3. Fresh wheel installs on 3.11–3.15
and a source install on 3.12 exercised case replay. The second checkpoint
also verified artifacts written by both threshold commands. The research
review records the implications of recent evaluations of human editing,
creative writing and Hausa text for the remaining held-out corpus work.
[Replay](https://github.com/strmt7/TextForensics/commit/056dc8c) · [Thresholds](https://github.com/strmt7/TextForensics/commit/154e637) · [Research](RESEARCH.md#operating-point-evidence)

All 19 hosted CI jobs passed on both commits. The separate threshold
mutation run reported four surviving condition inversions. Its calibration
test command omitted the file that exercises threshold selection and
evaluation. The scoped command now includes that file. Reapplying each
of the four reported mutations individually made an existing threshold
test fail. The unmodified code passed the same command.
[Replay CI](https://github.com/strmt7/TextForensics/actions/runs/46876072943) · [Threshold CI](https://github.com/strmt7/TextForensics/actions/runs/46878810438) · [Mutation run](https://github.com/strmt7/TextForensics/actions/runs/46878810492)

### Installed candidate checkpoint

The package and claims checkpoint `440629e` passed 7,373 CPU tests with
seven skips and 8,657 subtests. A full checkout under caller umask 0077
and a shallow checkout under 0022 produced the same wheel and source
archive. Two further builds matched at epoch zero. Fresh installs passed
on CPython 3.11–3.15 and from source on 3.12. The read-only amd64 image
verified the expected revision, served health and report requests, listed
all 14 schemas and ran its packaged drift corpus. Supplying the wrong
wheel digest or expected commit failed image construction. The cloud
image checks used a local copy of the pinned dependency wheels.
[Code checkpoint](https://github.com/strmt7/TextForensics/commit/440629e) · [Repeat the installed check](INSTALLATION.md#docker)

The registry replay implementation at `7f65df6` passed installed JSON
and ZIP replay with split and artifact checks on CPython 3.11–3.15 and
from the source archive on 3.12. Two clean builds produced identical
distributions. The report regression grid now uses a fixed assessment
instant for its seven registry cases. The new expectations cover the
clock, policy and proof digest. Every earlier observed value in those
seven cases was compared before updating the grid.
[Registry replay](OPERATIONS.md#replay-with-a-local-evidence-registry) · [Regression grid](../tests/test_audit_w2_worker_f_report.py)

### Native verdicts and measurement provenance

At `5b5d2f8` the clean CPU suite passed 7,381 tests and 8,657 subtests
with seven skips. Both distribution formats reproduced from that commit.
On Python 3.11–3.15, installed reports retained each matching threshold
measurement, left native-verdict FPR unknown, and replayed the same
assessment from JSON and ZIP. A source install on 3.12 passed the same
checks. JSON and ZIP created by the earlier installed v1 assessment also
replayed successfully. The archived December build links the measured
wheel and source digests to that revision and the tested workflow.
[Measurement](evidence/runs/EV-20261202-reproducibility.json) · [Assessment contract](OPERATIONS.md#replay-with-a-local-evidence-registry)

At `9b6f22e` the native-verdict benchmark and independent verifier passed
the installed wheel matrix and the 3.12 source install. The all-abstention
fixture had zero decision coverage and an undefined rate among decisions.
A second fixture included an execution failure, both score directions,
and observations from each reference class. Independent calculations
agreed on 51,476 binomial records, including a zero denominator. These
are software checks. The qualified worst-slice human FPR remains unknown.
[Native benchmark](CALIBRATION.md#35-measuring-detector-native-decisions) · [Evidence report card](evidence/report-card.md)

### DetectRL-X ingestion

The streaming reader now stops its structural scan at the end of each
row, including when a quoted escape crosses the read boundary. The object
limit uses the original UTF-8 bytes, including CRLF within a row. On one
Linux CPython 3.12.3 host the same 3,000 synthetic rows (1,621,891 bytes)
took 47.531 seconds before the change and 0.090 seconds after it. Both
reads returned all input rows in order. Across CPython 3.11–3.15, each
interpreter also passed 2,100 multilingual row serializations at the
exact byte limit and rejected the same rows one byte below it. The
original 879 MB corpus was outside this timing measurement.
[Reader regressions](../tests/test_datasets.py) · [Benchmark design](RESEARCH.md#detectrl-x)

The mapper now carries the human source digest through every strategy
variant and the normalized cache round trip. A generated passage in the
fit file and a different refined passage in the evaluation file produced
zero exact text overlaps and one shared source. Use the actual upstream
member name and rebuild older caches before cross-strategy evaluation.
[Group-aware split checks](CALIBRATION.md#22-disjointness-verification)

### Input conditions across report interfaces

HTTP report and case creation, browser batch and streaming, and both MCP
tools accept the same declared conditions as the CLI. Reports preserve
the normalized values and their origin. An invalid stream request returns
an error before detector execution and accepts a subsequent valid request
on the same connection. Four archived mutation exclusions called this
error branch unreachable. Each applied mutation now fails the stream
regression, leaving 7,019 entries in the baseline.
[Interface contract](OPERATIONS.md#declaring-input-conditions-through-a-service) · [Stream regression](../tests/test_report_conditions.py)

The service evidence checkpoint `2b4bdc9` passed 7,402 tests and 8,653
subtests with seven skips on CPython 3.12. All 19 GitHub CI jobs passed.
Two isolated builds reproduced both distributions. Installed wheels
on CPython 3.11 through 3.15 and a 3.12 source install replayed sealed
JSON and ZIP cases with the configured dataset pair. Each also
independently verified a native benchmark. The service rechecks the
measurement bytes on every report.
[CI](https://github.com/strmt7/TextForensics/actions/runs/46915277797) · [Configuration](OPERATIONS.md#configuring-evidence-for-a-service)

The mutation run on that commit missed two changes to the HTTP status
for an unreadable or changed measurement. The scoped test at `8efa78e`
rejects both substitutions (499 and 501) and accepts the intended 500.
[Mutation run](https://github.com/strmt7/TextForensics/actions/runs/46915277777) · [Regression](../tests/test_execution_policy.py)

The browser editor now accepts all five declarations. At 1,440 × 980 the
batch request and at 390 × 844 the streaming request carried the same
normalized values. Chromium displayed the saved declarations and the
downloaded JSON preserved them after an editor change. Tab history
restored the submitted fields. Both runs checked keyboard focus for an
invalid language tag, correction of the error message and horizontal
fit. The form takes its options from the service's accepted vocabularies.
[Browser workspace](INSTALLATION.md#using-the-browser-workspace) · [Interaction regressions](../tests/web_ui_interactions_harness.js)

On the committed browser revision `2a70262` the clean CPU suite passed
7,409 tests and 8,664 subtests with seven skips. Both distributions
reproduced byte for byte, and Chromium repeated the desktop and mobile
scenarios using the installed wheel. Installing the optional Prometheus
parser separately exercised two of the skips and passed all 23 tests in
that metrics module.
[Browser checkpoint](https://github.com/strmt7/TextForensics/commit/2a70262) · [Source census](ARCHITECTURE.md#december-2026-architecture-review)

The linked-source and semantic checkpoint `c27b35e` passed 7,437 tests
and 8,660 subtests with five platform or external-tool skips. This clean
CPU run included the optional Prometheus parser. The preceding split
change replayed archived JSON and ZIP cases on Python 3.11–3.15 and a
3.12 source install. The semantic checkpoint also reproduced both
distributions byte for byte. All six installations verified 480 saved
compatibility cases apiece.
[Code checkpoint](https://github.com/strmt7/TextForensics/commit/c27b35e) · [Grouped evaluation](CALIBRATION.md#22-disjointness-verification)

Eight local processes registered different detector claims against a
ledger and a symlink to it. A short delay after each read made the race
repeatable. All eight earlier commands reported success, but only two
claims survived that run. With a lock around the read and replacement,
all eight survived. An interrupted replacement also preserved the
previous bytes and an existing file's mode on Linux. Installation
upgrades can read their old ledger before making the first project-local
registration. [Capability ledger](OPERATIONS.md#working-with-a-detector-capability-ledger)

The ledger checkpoint `4bc9438` passed 7,443 tests and 8,660 subtests
with five skips on CPython 3.12. Two clean builds produced identical
wheel and source archives. Each supported wheel and the 3.12 source
install read the earlier ledger, preserved its bytes and retained all
eight concurrently registered claims. The earlier browser revision also
completed hosted CI, mutation, container and reproducibility workflows.
[Ledger checkpoint](https://github.com/strmt7/TextForensics/commit/4bc9438) · [Browser CI](https://github.com/strmt7/TextForensics/actions/runs/46925751362) · [Browser mutation run](https://github.com/strmt7/TextForensics/actions/runs/46925751387)

The source-span checkpoint `f5b8cdf` passed 7,445 tests and 8,666
subtests with five skips. Wheels on CPython 3.11–3.15 and a 3.12
source install each reproduced the original and canonical-LF reports
byte for byte across file, argument and standard input. Each install
also preserved 8,322 source spans across 1,600 saved inputs.
[Source-span checkpoint](https://github.com/strmt7/TextForensics/commit/f5b8cdf6caa9835a070aba46f03eb24217d79816) · [Sentence boundary comparison](RESEARCH.md#findings-from-the-december-2026-review)

The updated Python reference describes the inputs and outputs of the
sentence map, span matching, segment diagnostics, and visual comparison
helpers. The runnable example uses emoji, an accented name, and CRLF
to show how the offsets follow the LF-normalized code point sequence.
It checks one matched interval and one missed interval. The executable
syntax of the three modules matches the previous revision. The focused
suites passed 86 tests and seven subtests.
[Python sentence range example](PYTHON_API.md#compare-sentence-ranges-in-one-representation)

The agreement calculation processes one text's verdict counts at a
time. It matched the previous statistics and warnings exactly for
2,000 generated matrices and a separate 30,000-text matrix that included
abstentions. On the large matrix, median runtime over seven alternating
runs was 0.09709 seconds before and 0.09388 seconds after the change.
Peak additional Python allocations fell from 9.330 MiB to 0.001 MiB
for the Fleiss calculation itself. Pairwise exports now copy their
confusion counts. The two mutation proofs for the removed redundant
branch were retired, and the remaining 137 consensus proofs were
re-anchored. The agreement, example, and mutation suites passed 216
tests and 8,141 subtests.
Two clean builds reproduced both distributions. Fresh CPython 3.15.2
wheel and source installs each passed all 24 Python guide examples and
the agreement and snapshot checks.
[Python detector agreement example](PYTHON_API.md#inspect-detector-agreement-on-shared-texts) · [Verified agreement revision](https://github.com/strmt7/TextForensics/commit/b459d18b3e5bf315f9e49e0982c310182ee8fe7d)

The typed-registry checkpoint `3b215f9` passed 7,486 CPU tests and
8,666 subtests with five skips. On each supported Python version, 600
saved registries retained their original identifiers, serialized contents
and slice matches. Five wheel installations and a 3.12 source
installation replayed pre-change JSON and ZIP cases with the original
evidence. The independent clean builds reproduced both distributions.
[Typed registry](https://github.com/strmt7/TextForensics/commit/3b215f999473ecfce771798ccc4f059ab99054d5)

The hosted mutation run for `c27b35e` stopped before running any
mutants. The unchanged benchmark, calibration and case-file tests took
34.1 seconds locally against the previous 30-second limit. Repeating the
same comparison with the measured limit completed the unmodified tests in
34.9 seconds, saved a 70-second limit and killed the one sampled mutant.
That one-item run verifies the harness. A full-budget diff is a separate
check. An unavailable Git reference now produces a failed summary.
[Hosted failure](https://github.com/strmt7/TextForensics/actions/runs/46930222830) · [Running mutation tests](https://github.com/strmt7/TextForensics/blob/2e701585ea87b9aea149dfb2e027e6ee42826612/CONTRIBUTING.md#23-mutation-testing)

The observatory checkpoint `7056805` passed 7,492 tests and 8,674
subtests with five skips. A wheel and source archive from two independent
builds matched byte for byte. All six installations repeated the probe
chronology comparisons and replayed the older case exports. The full-budget
hosted mutation comparison against the earlier failing base killed 196 of
200 changes and matched four recorded equivalents. It had zero timeouts
and zero unexplained survivors. [Observatory checkpoint](https://github.com/strmt7/TextForensics/commit/7056805770e9244f90cbf65f75fa2b503c3c52c6) · [Hosted comparison](https://github.com/strmt7/TextForensics/actions/runs/46935398869)

The registry-bound replay at `92667a1` passed 7,496 tests and 8,670
subtests with five skips. Installed checks then found inconsistent exit
codes when a required longitudinal summary was absent. The follow-up
at `854276c` returns exit code 2 for both JSON and ZIP in that case.
The replay cases cover archived registries, custom ceilings and changed probe summaries.
[Case replay](https://github.com/strmt7/TextForensics/commit/854276c9a7b5c8d0dea2d9172b2a88850910da09)

## Completed implementation

| Phase | Delivered behavior | Evidence or code to inspect |
|---|---|---|
| P0 and P1 | Benchmarks bind observed scores and split proofs to the file bytes read. Training and evaluation compare exact content and normalized source groups, including normalized duplicates assigned different source IDs. The sample-only check validates both supplied fingerprints. | [Benchmark implementation](../src/textforensics/benchmark.py) |
| P3 | Diagnostic calibration remains available as detector evidence. Probability attachment checks eligibility. A structured proof must agree with both dataset hashes, row counts and zero sample and group overlap. Held-out threshold evaluation requires the recorded fit fingerprint. | [Calibration guide](CALIBRATION.md) |
| P4 | Mixed-origin categorical results require coverage for the lengths of the segments that contribute to the verdict. Duplicate Trust Map slice labels retain the adverse false-positive bound. | [Trust model](TRUST_MODEL.md) |
| P5 | The default 34-probe corpus ships in wheel, source archive and image. Drift reports describe paired probe coverage and failures on both snapshots. Incompatible or unobservable comparisons emit diagnostics and exit with code 2. | [Operations guide](OPERATIONS.md) |
| P6 and P7 | CLI can render saved forensic bundles as HTML. Portable reports keep native score and calibration context. Browser results stay tied to the submitted text while the editor changes. History compares distinct runs, and the server returns a filtered count before pagination. | [Installation guide](INSTALLATION.md) |
| P7 tool efficiency | `scan --compact`, `report --compact`, and default MCP results emit compact JSON. Parsed payloads were identical. Three synthetic inputs used 28.1–28.6% fewer scan tokens and 32.0–32.4% fewer report tokens with the `o200k_base` encoding. The MCP report and case responses used 32.0% and 28.7% fewer tokens in the tested sample. | [CLI and MCP examples](https://github.com/strmt7/TextForensics#cli-report) |
| Installed runtime | ASGI app aliases surface malformed settings before startup. Browser commands honor environment logging defaults and explicit overrides. CI builds use the pinned backend, and performance timings compare both revisions on one interpreter and runner. | [CI](https://github.com/strmt7/TextForensics/actions/runs/46749100544) |

The normalized split check added about 0.16 seconds of median CPU time on a
60,000-row synthetic fixture with explicit source IDs. It checks for duplicates
that the earlier source-group rule missed. Threshold sweeping reuses sorted
scores and avoids scanning all already-scored rows for each cutoff.

### Serial changes following the reference checkpoint

- The mutation tests keep a position count and digest for each of the 46
  modules. The 1,337 module-position pairs matched the earlier fixture
  during conversion. All 7,023 proofs at that checkpoint matched their
  source operator, span and occurrence. The test file went from 52,691 to
  43,779 tokens with the `o200k_base` encoding.
  [Mutation tests](../tests/test_mutation.py)
- The case-file mutation scope includes the portable-profile regressions.
  Dataset grammar cases in the shared test file run in the dataset and
  full suites. The case-file baseline took 24.20 seconds on local Python
  3.11 after the change. The earlier scope took 66.84 seconds, including
  43.50 seconds for the dataset multi-buffer fixture, and hit the hosted
  30-second limit.
  [Mutation runner](../scripts/run_mutation.py)
- The golden case, archive and archive manifest now share one deterministic
  source fixture. The archive comparison uses the same member name and LF
  bytes as the generator. The original extraction-v1 archive and manifest
  are checked in as replay coverage.
  [Fixture generator](../scripts/generate_golden.py) · [Compatibility tests](../tests/test_trust_integration.py)
- Threshold fitting records the live built-in scorer. A requested detector ID
  or version that differs from that scorer is rejected before the dataset is
  read or a threshold artifact is written. The two CLI flags still let
  callers require a specific built-in identity.
  [Threshold selection tests](../tests/test_threshold_selection.py)
- Split diagnostics use the same proof as held-out checks. A missing, unreadable
  or empty input yields unknown disjointness. An identical readable pair can
  run in explicit diagnostic mode. If a file changes after proof construction,
  shared-sample hashes are withheld.
  [Calibration guide](CALIBRATION.md)
- CSV keeps the consensus and detector warnings, and Trust Map evidence
  references and limitations, carried by the same forensic bundle. Its
  three-column layout also carries the existing detector and failure rows.
  [Cross-format tests](../tests/test_web_ui.py)
- Database readiness tests isolate the database outcome from the host's
  disk, storage, and memory state. Resource checks have their own fixtures.
  [Readiness tests](../tests/test_w5_worker_c_if17.py)
- Calibration coverage now checks a standalone or nested structured proof
  without a legacy strategy. A legacy declaration still requires a strategy.
  The prior hosted run found one surviving mutation in this rule. Repeating
  the 200-item run locally identified the exact change that survived, and
  the new regression test caught it.
  [Hosted mutation run](https://github.com/strmt7/TextForensics/actions/runs/46757113160) · [Calibration tests](../tests/test_calibration.py)
- Mutation logs print measured counts and the locations of unexplained
  survivors. The JSON artifact retains the full proof inventory. The
  workflow downloads each result by name to a dedicated directory, reads
  the supported archive layouts, and records skipped work explicitly.
  Manual diff runs use a base commit to select affected modules.
  [Mutation workflow](../.github/workflows/mutation.yml)
- Both lockfile generators retry temporary PyPI service and connection
  failures. Each request has up to three attempts, and a successful response
  is cached for the rest of the run. A live closure check received 16,384
  bytes of a longer response for SQLAlchemy. The shared reader retries a
  truncated HTTP body and caches the metadata only after a complete read.
  Permanent errors and exhausted retries
  still fail the closure check.
  [Lockfile tests](../tests/test_generate_hashed_lock.py)

## Remaining decisions and recommended order

Work through the following items in order when there is a verified baseline.
Conditions, detector identity, and file fingerprints underpin evidence
eligibility. Update the writers, readers, and independent checks together
whenever a public result gains a version.

### 1. Version the benchmark metric and operating-point contracts

The v2 file split proof follows every declared source identifier and
normalized text. Previously, a distinct row locator could hide a shared
`group_id` and mark excerpts from the same source as held out. The
stronger check counts a connected source once, even when several links
match. A separate row-by-row graph traversal agreed on 1,000 split
comparisons on each of CPython 3.11 through 3.15. Two-sided case replay
fixtures cover legacy and current proof digests. A lenient parse with
unreadable rows can document observed overlap and cannot certify a
disjoint file. [Split proof](CALIBRATION.md#22-disjointness-verification)

Benchmark v2 is available through `--result-version 2`. It records the
class and decision denominators and reports undefined rates as `null`.
The independent verifier handles both releases of the contract, and the
benchmark defaults to v1 for existing consumers. An AI-only held-out
test exercises the new result through the CLI and verifier.
[Calibration guide](CALIBRATION.md)

The v1 dataset fingerprint reader checks per-sample hash multiplicities
as well as the file hash and row count. The old verifier accepted a
replacement hash vector on an unchanged file. Replaying a historical
manifest now matches one complete sample encoding, including label-aware
and pre-canonical-LF archives. The overlap diagnostic compares canonical
text even when the two manifests used different writers. Exercise
duplicates, relabelled documents, unlabeled development rows and a file
change between reads when maintaining this contract.
[Manifest verification](CALIBRATION.md#24-benchmark-fingerprint-schema)

The threshold solvers share cutoff enumeration and score counting. They
retain their documented tie policies and saved artifact formats. A scored
fixture checks the different cutoffs at equal recall.
[Threshold policy](CALIBRATION.md#34-full-pipeline)

Threshold evaluation v2 records the detector identity, direction, cutoff
rule and rate denominators. The artifact verifier accepts both evaluation
versions and checks v2 held-out split metadata. The held-out AI-only test
passes artifact verification with an unknown human false-positive rate.
[Evaluation artifacts](CALIBRATION.md#42-evaluation-result)

1. The native-verdict diagnostic now counts AI-like, human-like, abstained
   and failed outcomes by reference class. Its public CLI and verifier
   have all-abstention, absent-class, failed-observation, mixed-direction
   and changed-denominator fixtures. Supply `--development-dataset` to
   produce the v2 held-out result. Retain the development and evaluation
   files. Recheck their hashes, row counts, sample overlap and connected
   source groups with `verify --benchmark RESULT --native-split DEV EVAL`.
   The v1 diagnostic remains available for a single file. A qualifying
   registry record also needs the corpus release and license, detector
   configuration, population, sampling unit and uncertainty method.
   [Native decision measurement](CALIBRATION.md#35-measuring-detector-native-decisions)
2. Threshold-selection v2 records the scorer, inclusive direction, candidate
   cutoffs, tie policy, fit counts, skipped rows and fit dataset identity.
   The loader reads files from both threshold CLI commands. The independent
   verifier checks the fit arithmetic and record digest. To repeat the
   measured selection, retain the original file and rerun the documented
   search. Retain the distinct held-out input for the evaluation.
   [Selection artifact](CALIBRATION.md#41-calibration-artifact)
3. Use held-out observations and a declared interval method before a run
   can supply human false-positive evidence. The diagnostic reports
   Wilson intervals among observed and decided documents. Qualifying use
   also needs the sampling unit and any dependence within source groups.

Start with [benchmark metrics](../src/textforensics/benchmark.py),
[threshold evaluation](../src/textforensics/calibration.py), and the
[independent verifier](../src/textforensics/verify.py).

### 2. Version the analyzed text representation and replay outcome

The optional `canonical-lf/v1` profile gives the same scores, input
counts, conditions and digest to logically identical LF, CRLF and bare CR
input. The report records it alongside the input counts. The WebSocket
normalizes before streaming detector rows and reuses those observations
in the final bundle. Case replay selects the recorded profile. A legacy
fixture still needs the original line endings to reproduce its score,
even when the LF input matches its content hash. Tests exercise Python,
CLI files and stdin, HTTP, browser batch and streaming, and MCP.
[Analysis profiles](OPERATIONS.md#portable-analysis-input)

1. Define which new workflows should select the portable profile
   automatically. Keep the compatibility tests for consumers and stored
   artifacts. Qualify any changed detector observations before applying a
   matching validation record to that workflow.
2. The CLI and Python APIs accept opt-in local replay. A matching built-in
   version compares its native observation. Missing adapters, versions,
   configurations or holder text make the request inconclusive. Tests
   exercise mixed detector sets, unavailable versions, absent observations,
   native-contract differences and a matching digest with zero comparisons.
   [Replay contract](OPERATIONS.md#case-replay)
3. JSON and ZIP replay share the result scope. Read the recorded and
   compared counts, original failure count, input hash result and Trust Map
   state check. The legacy outcome remains readable. A mismatched digest
   stops execution, and the CLI uses one snapshot of a JSON case for all
   checks. Missing v3 evidence can leave Trust Map states unavailable even
   after every native observation was compared. Check a registry-only
   replay and then the original text with the same registry.
4. Extend the evidence-context checks below to multiple source records,
   changed applicability policies and historical assessment times.

Check [input hashing](../src/textforensics/ledger.py),
[report construction](../src/textforensics/report.py), and
[case replay](../src/textforensics/casefile.py).

### 3. Share a verified evidence context across report interfaces

The Python report builder and the local CLI share the registry assessment.
New registry-backed cases record the clock, age limit, FPR ceiling, split
proof digest and requirement to recheck the original artifact bytes. JSON
and ZIP replay accept the holder's inputs. The CLI recomputes split checks
from two local files. Python callers can provide distinct proofs by record
ID. Historic cases retain their existing reader. HTTP, browser and MCP
services can load the same owner-configured registry and per-record
split proofs. A case holder can use that configuration in the CLI.
[Service configuration](OPERATIONS.md#configuring-evidence-for-a-service)

The runtime registry validates JSON container and scalar types before
matching a slice. A language string containing an asterisk previously
matched an unrelated declared language, and null fields could become
apparently populated run or license strings. Snapshot construction now
copies the declared sequences and exposes read-only slice metrics. A
caller's later edits to its input objects cannot change the measured
values under a previously computed registry ID. Repeat this check through
both the report command and the service configuration when changing the
evidence reader. [Operator examples](OPERATIONS.md#replay-with-a-local-evidence-registry)

A CPU timing check used the installed `8f4a7f9` wheel on CPython 3.12.3
and FastAPI's in-process test client. The fixture used the local evidence
test's synthetic text and a shared 8 MiB JSON run artifact. The one-record
and eight-record configurations pointed to the same run artifact and
evaluation files. Each test used eight warmup requests and 48 measured
requests per load level. The table gives the median of each percentile
across three runs. All configured responses verified every record.

| Registry records | p50 / p95, one request at a time | p50 / p95, four concurrent requests |
|---:|---:|---:|
| 0 | 9.75 / 11.89 ms | 58.22 / 79.19 ms |
| 1 | 16.23 / 18.54 ms | 66.23 / 80.74 ms |
| 8 | 17.61 / 21.98 ms | 73.73 / 98.25 ms |

Repeat against the target runtime, storage, text lengths, registry and
concurrency when sizing a deployment. The in-process fixture used warm
filesystem reads and exercised report building and JSON serialization.
[Evidence service fixtures](../tests/test_service_evidence.py) · [Artifact checks](../src/textforensics/evidence.py)

1. The services verify the original artifacts at startup and for each
   report. Each unique file is hashed once per check. Measure request
   latency with the intended production registry and expected concurrency
   before sizing an instance. Repeat with multiple records sharing a large
   benchmark file. Record registry size, unique bytes, concurrency and
   p50/p95 latency with the tested build and storage configuration.
2. Require both dataset roles, hashes, row counts and a full group check for
   current evidence. Make incomplete legacy records readable and retain their
   recorded historical status for inspection.
3. New registry-backed assessments preserve each numerical cutoff and its
   measured FPR separately when the joint input conditions match. The
   native-verdict FPR stays unknown with v1 numerical records, including
   when two cutoff values happen to agree. Archived v1 assessments retain
   their historical result. To qualify a native rule, record decision
   counts and abstentions by reference class for the exact adapter and input
   profile, bind the observations to held-out source groups, and verify the
   interval against the stated ceiling. Specify whether the unit is a
   document or segment.
4. Timestamped and calendar-date registries now withhold future runs from
   an earlier assessment. Boundary tests exercise microseconds, UTC date
   changes, expiry and a later evaluation that would veto an earlier FPR
   result. A deterministic case export also preserves the assessment
   instant of a registry-backed v3 Trust Map. New v3 maps record the detector,
   version, FPR ceiling and digest of any normalized longitudinal summary. The JSON and ZIP CLI can
   rederive the states from the original U1 registry and probe summary.
   An empty registry retains enough context to identify the assessed
   detector. Older cases use their original record references. In a local
   reproduction, a nine-record subset used to pass replay for a case
   derived from the 15-record registry because the states agreed. The
   reader now checks the registry identifier, and sealing rejects the
   same mismatch. [V3 replay instructions](OPERATIONS.md#replaying-a-v3-trust-map)
5. HTTP, both browser report routes, streaming and MCP now exercise a
   matching record and a missing split proof. HTTP case creation and CLI
   replay rederive the same states. Complete end-to-end qualification
   against licensed records for multiple thresholds and editing regimes.

See [evidence eligibility](../src/textforensics/evidence.py) and
[validation context](../src/textforensics/validation.py).

The longitudinal evidence producer and the Trust Map consumer now both
require distinct run IDs. Before this change, two copies of one clean
observation satisfied the two-run stability floor. Fractional UTC
timestamps could also put an alert on the wrong side of a clean run.
Using the known integer event times as a reference, 88 of 1,600 synthetic
histories produced different streaks, watches or latest timestamps with
the old sorter. The corrected sorter matched all 1,600 on each of Python
3.11–3.15 and preserved all 800 historical full summaries with one run
per date. For a registered detector, retain its original probe manifests,
corpus fingerprint, version and provider identity for replay.
[Observatory evidence](OBSERVATORY.md#trust-map-threading)

### 4. Qualify detector behavior and applicability

The public semantic consistency checker records the effective segment
word target and declared language, including on an abstention. An input
consisting of whitespace keeps its original digest and character count.
The checker recognizes regional English tags, requires a positive integer
target, and describes its word, sentence and vocabulary measurements in
the findings. The five checks retain their original numerical rules.
Across five supported Python versions, 480 historical comparisons per
interpreter preserved the numerical findings, risk and support decisions
on the original language inputs. Regional English declarations have
separate regression cases. Two independently applied changes to the
public Python signatures now fail when the caller passes `text` by
keyword, leaving 7,017 mutation exclusions.
[Semantic checker](../src/textforensics/semantic.py) · [Regressions](../tests/test_semantic.py) · [Research](RESEARCH.md#within-document-localization)

Mixed-origin file reports now refer to the original UTF-8 text. A CRLF
fixture had its first segment at `[3, 23)`; the earlier file command
reported `[2, 22)` and hashed LF-normalized text. File, argument and
pipe now agree on the document hash and every span. The explicit
`canonical-lf/v1` profile reproduces the earlier representation.
Against the prior sentence splitter, all 8,322 spans in 1,600 seeded
inputs matched on each of Python 3.11–3.15. This includes repeated
sentences, combining marks, supplementary characters and mixed line
endings. Span-level accuracy against annotated authorship boundaries
still requires an independent evaluation.
[Reading offsets](OPERATIONS.md#locating-a-mixed-origin-reports-source-spans) · [CLI regression](../tests/test_cli.py)

1. Record the current built-in adapter baseline and declared language and
   length bounds. Use CPU fixtures at either side of the minimum length and
   for declared and undeclared languages. Record the native verdict, score,
   and Trust Map state for each.
2. Version any change to native verdict eligibility. Record the new
   applicability contract and preserve old native observations on replay.
   Requalify evidence for the new adapter version before promotion.
3. Condition extraction v2 uses Unicode word boundaries for lexical cues.
   At `b7010d6`, “She admires the art and wears her heart on her sleeve.”
   was labeled social media from an embedded `rt ` cue. “The capital was
   quiet before a functional ceremony began.” was labeled technical
   from embedded `api` and `function`. Both now leave the effective domain
   unknown. Tests cover genuine cues, caller declarations and archived
   version 1 conditions. Extend the fixtures to Unicode sentence
   boundaries. Localized anomaly assessment now reports the chunk count,
   feature distributions and attainable z-score bound. A five-chunk
   fixture reaches the inclusive cutoff of two despite rounding in the
   entropy mean. The historical flagged-list results matched on 186 saved
   combinations of text and cutoff. For a future span-level evaluation,
   retain exact offsets and compare them against independently annotated
   intervals by language and span length. [Localization research](RESEARCH.md#within-document-localization)
4. For any later remote calibration, record the observed provider revision
   in the inference identity alongside detector, model, configuration and
   native score direction. Test a provider revision change against a pinned
   artifact using synthetic observations.
5. The owner can qualify GPU-dependent families once hardware is available.
   Pin checkpoints and settings. Check model and corpus permissions, then
   run exact training, calibration and holdout checks with the permitted
   inputs. Report coverage, false positives, recall and uncertainty by
   language, length, domain, generator, and editing regime before considering
   fusion. Independent families and an independently validated fusion are
   separate milestones.

The [implementation roadmap](IMPLEMENTATION_PLAN.md#p2--detector-families)
describes the family order. The [evidence report card](evidence/report-card.md)
records the current gaps in qualified sample counts and confidence intervals.

#### Prospective CPU qualification procedure

1. Define the supported use case and its population before choosing the
   evaluation corpus. Treat human originals, human-edited originals,
   AI-edited originals and direct generation as separate regimes. Choose
   the candidate detector identity, version, configuration, input profile
   and categorical rule. Record the human FPR ceiling, minimum useful edited
   recall and minimum decision coverage before opening the final holdout.
2. Record the source release, license, collection date, each independent
   original document ID and the provenance of any edits. Protect the
   development, threshold, calibration and final split boundaries with
   the file and source-group checks. Reserve genuinely unused sources
   from another corpus for transfer. The two OpAI-Bench samples are
   available for development decisions about the next rule.
   Run `textforensics check DEV EVAL --source-groups` before measurement
   to inspect the split. The MCP tool `prove_disjointness` and its Python
   counterpart produce the same proof from the same files.
   [Split verification](OPERATIONS.md#verify-a-dataset-split)
   Record the input representation and any formatting differences between
   reference classes. For a format sensitivity check, keep the detector rule
   fixed and reuse the original source IDs for each representation. Count
   each source once per class in the qualification sample. Report verdict
   changes, abstentions, and failures for the paired representations.
   [Evaluation research](RESEARCH.md#findings-from-the-december-2026-review)
3. Set the confidence policy for the scope of the intended claim. With
   zero flags, a single one-sided 95% false-positive limit of 1% needs 299
   independent human sources. The full `assess-native` procedure uses four
   checks per slice, so four prespecified slices need at least 574 human
   sources each even at zero flags. Plan additional sources for nonzero
   events, failures, exclusions, and power for recall and coverage. Record
   the analysis when repeated variants need a different uncertainty method.
   Run `prepare-native-study-plan` with the original split and planned
   targets for every slice. Archive the resulting JSON plans with the
   dated study record before inspecting holdout outcomes.
   Run `check-native-study-feasibility PLAN --native-split DEV EVAL`
   to check the eligible pair count against each target. Archive the
   diagnostic with the planning record. A feasible count can meet the
   targets with perfect outcomes. Use the planned power analysis to
   size the actual study.
   Then run `prepare-native-study-family` with one `--plan ID PLAN` per
   slice and preserve the resulting registration in the dated study record.
   Reconcile the files with that copy using `check-native-study-family FAMILY`
   and one `--plan ID PLAN` per slice before measuring the holdout.
   [Feasibility and sample-size calculation](CALIBRATION.md#checking-sample-feasibility-before-measurement) · [TOP 2025 update](https://doi.org/10.1186/s41073-026-00223-0)
4. Run `benchmark-native EVAL --development-dataset DEV --study-plan PLAN --registered-slice FAMILY ID -o RESULT`
   to check the plan's detector and split identities before measuring.
   Save the original split proof and paired outcomes. Verify the full
   result with `verify --benchmark RESULT --native-split DEV EVAL
   --rerun-native` for the installed built-in adapter. Run
   `assess-native RESULT --native-split DEV EVAL --study-plan PLAN --registered-slice FAMILY ID -o ASSESSMENT`
   to apply the registered settings and verify the split. Archive the
   assessment, benchmark, and split files together with the package
   revision and runtime environment. Check each report with
   `schema validate --type native-operating-point-assessment ASSESSMENT`.
   From the archived inputs run
   `verify-native-assessment ASSESSMENT RESULT --native-split DEV EVAL --study-plan PLAN`.
   Save the verification result with the original dated study record.
   When a draft v2 evidence record cites that exact evaluation split, add
   `--evidence-record RECORD SLICE` to check its detector identity, split
   digest, measured rates, and denominators before registry review.
   Run `verify-native-study-family FAMILY` with one `--slice` argument
   per registered slice and archive the complete family report. Compare its
   registration digest to the dated study record. Account for any missing
   or unreproduced inputs and preserve each outcome, including incomplete
   observations or unmet criteria. A reviewed record can claim support only after
   the result clears the decision, confidence, scope and provenance
   requirements.
   [Assessment and replay](CALIBRATION.md#checking-a-predeclared-operating-point) · [Study plan format](CALIBRATION.md#replaying-against-a-predeclared-study-plan) · [Draft record comparison](CALIBRATION.md#recording-native-verdict-evidence)
5. Run the resulting registry through `schema validate`, `report`, JSON
   case export, ZIP case export and replay. Use the same input conditions
   and evidence time across interfaces. The release claim should link the
   measured artifact, reproducible command, supported slices and limits.

[Exact binomial limits](https://www.itl.nist.gov/div898/software/dataplot/refman2/auxillar/exacbino.htm) · [Named schema and replay commands](OPERATIONS.md#replay-with-a-local-evidence-registry)

##### Planning a powered evaluation

For example, consider four domains and two simultaneous claims per domain.
Allocate a one-sided error probability of `0.05 / 8` to each bound. In each
domain test a human FPR ceiling of 1% and edited recall floor of 50%.
For sample size `n` and `k` human flags, invert the exact test using
`binom.cdf(k, n, 0.01) <= 0.05 / 8`. For `r` flagged edited samples, use
`binom.sf(r - 1, n, 0.50) <= 0.05 / 8`. Count one independent observation
per source in each class. Include abstentions in the denominator, and record
failed attempts and a coverage requirement in the prospective analysis plan.

| Outcome | Sources in one domain | Passing event count | Probability of passing under the stated alternative |
|---|---:|---|---:|
| Human FPR | 505 | Zero flags | 36.4% if true FPR is 0.2% |
| Human FPR | 1,500 | At most 5 flags | 91.6% if true FPR is 0.2% |
| Human FPR | 2,000 | At most 9 flags | 99.2% if true FPR is 0.2% |
| Edited recall | 300 | At least 173 flags | 81.2% if true recall is 60% |
| Edited recall | 500 | At least 279 flags | 97.5% if true recall is 60% |

The probabilities describe the design under illustrative true rates. Report
them separately from measured detector performance and from the joint
probability of passing all domains. Choose planning alternatives justified by
development results, and include any additional formal coverage bound in the
error allocation before recalculating sample sizes. The counts apply under
the binomial sampling model. A matched analysis that targets changes on the
same sources needs its own decision rule and uncertainty estimate.
[NIST exact binomial limits](https://www.itl.nist.gov/div898/software/dataplot/refman2/auxillar/exacbino.htm) · [SciPy binomial distribution](https://docs.scipy.org/doc/scipy/reference/generated/scipy.stats.binom.html)

`assess-native` applies the prespecified checks to a verified paired
holdout. It checks human and AI decision coverage separately, so a
family of four domains allocates `0.05 / 16` to each test. The tool
rejects pairs that share a declared source or normalized text with a
different pair ID. The checks keep abstentions in the denominator and
leave the statistical outcome incomplete after any detector failure.
With this allocation, a 1% human FPR ceiling needs at least 574 independent
human sources per domain even with zero flags. That number is the first
sample size for which `0.99 ** n` is at most `0.05 / 16`. Choose the actual
sample size by powering all four checks under plausible alternatives.
For a prospective feasibility check, take `n` from the eligible pair count
and compare `(1 - p) ** n`, `r ** n`, and `c ** n` with
`alpha / (4 * K)`. Here `p` is the false-positive ceiling, `r` is the
recall floor, and `c` is the per-class coverage floor. These are the
best-case p-values for zero false flags, full AI recall, and full coverage
in each class. If any exceeds its cutoff, the sample cannot clear all
criteria even with perfect outcomes. Use the actual planned alternatives
for power calculations.

For example, at a true FPR of 0.2%, 574 sources provide a 31.7% chance
of clearing the false-positive criterion. At 1,500 sources, at most five
flags pass and the chance rises to 91.6%. These probabilities model the
false-positive criterion in isolation.

Evidence record v2 accepts explicitly unmeasured score metrics and
requires observed false-positive and recall estimates at a named native
operating point. Use it when a reviewed cohort supports a fixed native
rule but supplies no ranked scores. Archived v1 records still require
score metrics and keep their original representation.
[Native evidence record fields](CALIBRATION.md#recording-native-verdict-evidence)

A retrospective check reproduced the four OpAI-Bench follow-up slices
with the built-in adapter at a 1% human false-positive ceiling, 50% AI
recall floor and 50% coverage floor in each class. Each slice had 128
paired sources. The false-positive p-value was 0.2763 in every slice
after zero human flags. The detector flagged no edited endpoints, so
the recall p-value was 1 in every slice. Every observed decision was
human-like, and there were zero detector failures.

| Domain | Human decisions / 128 | Edited decisions / 128 | Coverage criteria met at `0.05 / 16` |
|---|---:|---:|---|
| Abstracts | 64 | 62 | Neither |
| Essays | 62 | 96 | Edited only |
| News | 103 | 107 | Both |
| Reports | 27 | 39 | Neither |

No slice met all four criteria. The previous cohort results remain
available to plan later evaluations.
[Operating-point command and interpretation](CALIBRATION.md#checking-a-predeclared-operating-point) · [Follow-up inputs and reproduction](CALIBRATION.md#follow-up-on-512-previously-unused-sources)

##### Independent sources for an editing evaluation

| Source | Available evidence | Use in the next study |
|---|---|---|
| GEN | The pinned card links human, directly generated and edited records by `prompt_id`. The editing cohort groups its variants through `seed_id` and supplies the original seed text. The card defines at most 980 seed IDs across the editing cohort. The released dataset is CC BY-NC 4.0, with underlying human texts retaining their source terms. | Consider a permitted noncommercial transfer study. Group all variants together and use the edited seed count when checking whether each domain can support a claim. Use direct generation as its own comparison. [Pinned dataset card](https://huggingface.co/datasets/szyszy/GEN/blob/a0f143c1ae9c35b684898a5f9c0ab6efb49be486/README.md) |
| APT-Eval | The pinned card lists originals and polished texts and declares MIT. The paper traces the originals to MixSet and reports only 50 human documents per domain across six domains. | Verify the upstream human-text terms before processing the source data. The paper's 50 originals per domain support a diagnostic comparison. Even zero flags in all 50 leave a one-sided 95% upper limit of 5.82%. [Pinned dataset card](https://huggingface.co/datasets/smksaha/apt-eval/blob/1a183126ec24791c14c3a3254e8cdb5c58935d27/README.md) · [Paper, section 2.1](https://aclanthology.org/2025.findings-acl.1303/) |
| WATTLE | The pinned project supplies a dataset card and a manifest with per-file hashes. Its repository omits the CSV files. The split is by source page URL and the study separately checks host-disjoint sensitivity. | Obtain a permitted copy matching its manifest. Keep continuation, editing and rewriting in separate slices. Use host grouping when estimating transfer to unseen sites. [Pinned dataset documentation](https://github.com/OlegHSE/PAWN-in-the-Wild/tree/7978484b58340a9b476620152d13578bddc0e73a/data/wattle) |
| EditLens | The ICLR 2026 paper reports 3,809 distinct source texts in its test split. Its authors measure edit magnitude relative to human originals. The Hugging Face test data require authenticated access, and the project declares CC BY-NC-SA 4.0. | The published test size makes a noncommercial transfer study possible if access and source terms permit. Count eligible original sources per intended slice and keep editing magnitude separate from the detector's categorical decision. [ICLR paper](https://proceedings.iclr.cc/paper_files/paper/2026/hash/c7d936e696f57468b6b80a7b1463178c-Abstract-Conference.html) · [Pinned dataset](https://huggingface.co/datasets/pangram/editlens_iclr/tree/718b6da7ded8a5ce98a3a69928a55af7c336daf4) · [Project terms](https://github.com/pangramlabs/EditLens/tree/05a588f15d792330ccaf91be8ee4fdb54ce26835#license) |
| AIGT-SignalBench | The pinned card records 1,260 distinct original references. Each generated-side variant has 10 pairs per domain and generator. Both edited variants start from a machine draft. The authors identify the source corpora and assert no blanket dataset license. | Consider the machine-draft editing directions and controlled formatting as a separate transfer diagnostic after verifying source permissions. Group each reference with its paired text and report the small cell counts. [Pinned data card](https://github.com/heeyoung37-37/shortcut-controlled-aigt-detection-eval/blob/a8ca012407493fb76581cfa47c42991c54c987c6/data/README.md) · [EMNLP paper](https://aclanthology.org/2026.emnlp-main.2177/) |

Start with a source manifest containing the immutable release, permission
terms, input file hashes, editing operation, language, genre, original
document group and upstream source locator. Count distinct groups per
proposed slice before fitting or running a candidate. Check shared sources
across corpora as well as within each split. A publisher's row ID can
refer to a single rewrite, while the parent ID identifies the writing
that gives rise to a whole family. Grouped splits and intervals should
use the parent or another prespecified independence unit. When a coverage
gate depends on human judgment, preserve the original annotation scope
and count adjudicated outcomes separately.

Use the frozen built-in detector first for a baseline and report every
observed decision, abstention and failure. Any threshold training belongs
in the development split. Store aggregate outcomes and digests, then run
the existing verifier against the two original split files. Qualify only
the domains that meet the prospective false-positive, recall, coverage
and provenance requirements.

Human writing revised by AI now has a direction-specific declaration in
input conditions v2 and a corresponding validation record regime. The
same declaration reaches the Trust Map through CLI, HTTP, browser and MCP
reports. The runtime evidence reader requires the direction to be present
in the slice. Earlier broad records retain their historical matching and
case replay behavior. The remaining work is to populate the scoped records
using the prospective editing evaluation and its native operating point.
[Declaring editing direction](OPERATIONS.md#declaring-human-writing-edited-by-ai)

The directional checkpoint `ddbda43` passed 7,548 tests and 8,699
subtests with five skips. The wheel on Python 3.11–3.15 and the source
install on 3.12 agreed with an independent table on 240 combinations of
language, length, genre, editing direction and record scope. Each install
also checked 960 runtime-slice comparisons and reproduced both sealed
case formats. A separate comparison preserved 144 deterministic reports
with the older condition vocabulary byte for byte.
[Directional evidence checkpoint](https://github.com/strmt7/TextForensics/commit/ddbda43f3f5e5a7641bd2fa10a754627ba4c372b)

The `8f4a7f9` checkpoint shipped 17 named schemas. Use `schema validate --type
input-conditions` to check the extracted conditions in a saved report.
The new editing direction requires version 2. Validation and replay
also accept earlier version 1 objects with their original vocabulary.
[Published schema](../src/textforensics/schemas/input-conditions.schema.json) · [Schema checkpoint](https://github.com/strmt7/TextForensics/commit/8f4a7f9f341ed92aa0c5c76475ed7232504eee63)

The clean `8f4a7f9` checkout passed 7,549 tests and 8,703 subtests with
five skips. Two package builds agreed byte for byte. All six installs
checked the 17 schemas, directional conditions and earlier case formats.
The exact wheel passed all eight installed HTTP, browser, MCP and CLI
evidence tests. It reproduced the MAGE transfer and line-wrap studies.
The local container confirmed the packaged schema list, HTTP report and
case replay.

At `22cfe3e`, the clean CPU suite passed 7,557 tests and 8,703 subtests
with five skips. The wheel on Python 3.11–3.15 and the source archive on
3.12 reproduced all four native operating-point assessments. SciPy
independently reproduced the 16 p-values from their event counts.
[Native operating-point checkpoint](https://github.com/strmt7/TextForensics/commit/22cfe3ed0bada94401efb04b63886d0030df0da8)

Each of the six clean installs accepted both evidence-record versions,
identified invalid nested records by position, and replayed the archived
and current JSON and ZIP cases. The installed wheel passed eight evidence
tests across HTTP, browser, MCP and CLI. The local container reproduced
all four assessments, served the scoped report and replayed its case.
The claim checker passed all 33 claims and regenerated the existing
report card byte for byte. The published validation registry loaded all
15 records and passed the nested schema check.
[Named registry checkpoint](https://github.com/strmt7/TextForensics/commit/0e63eb4c42a986eb0bed0ec8a5c916516472ee95)

The clean Linux CPU suite at `35e27f6` passed 7,560 tests and 8,706
subtests. Five checks were skipped, two for Windows ACLs and three
requiring the local `cosign` executable. Independent builds produced
byte-identical wheels and source archives, and both passed `twine check`.
The rebuilt wheel verified its revision and loaded a mixed-version
registry that selected the expected evidence for each editing direction.
[Verified CPU code revision](https://github.com/strmt7/TextForensics/commit/35e27f673b89df5e4c8919cf0b428e66f7e0313a)

##### Planning a span evaluation

The pinned LLMTrace diagnostic checks the original code point ranges
and groups related variants by `topic_id`. Its validation and test files
passed the overlap checks. It excluded 18 test rows with invalid ranges.
The mixed-origin report emitted zero AI-consistent ranges on 2,662 English
mixed test documents. The Unicode boundary candidate aligned 5,681 of
6,246 Russian test starts and 5,425 ends. Existing report rules aligned
913 starts and 816 ends on those documents. The measured candidate
changes how a sentence boundary is found. The report continues to use
its original geometry and scoring method.
[Diagnostic and reproduction command](RESEARCH.md#mixed-origin-report-diagnostic)

The clean CPU suite at `a40259e` passed 7,568 tests and 8,706 subtests
with the same five platform and tool skips. Wheels installed on Python
3.11–3.15 and a source install on 3.12 reproduced the diagnostic byte
for byte. The installed wheel also replayed an archived sealed ZIP case.
[Verified span diagnostic revision](https://github.com/strmt7/TextForensics/commit/a40259e3acdc5bcb7debc73263939a1d2a25cde7)

`localize boundaries` exposes the measured Unicode partition and the
legacy mixed-origin partition through a single geometry API. Its
schema records the rule, text representation, Unicode database version,
source digest and code point ranges. The report builder and the LLMTrace
reproduction share the same implementation.
[Boundary map commands](OPERATIONS.md#inspecting-sentence-boundaries)

Clean wheel installs on Python 3.11–3.15 and a source install on 3.12
validated the boundary map and reproduced the LLMTrace aggregate. Each
install preserved the earlier mixed-origin JSON byte for byte for both
original and LF-normalized input. Their maps recorded Unicode database
versions from 14.0.0 to 17.0.0 and agreed on the bilingual fixture's ranges.
A seeded comparison exercised 12,000 legacy offset cases. The Linux
container checked its installed revision,
served an evidence report, replayed a case, and generated a boundary map.
On a dense synthetic input of 1,999,998 bytes, the command wrote
666,666 ranges using about 11.3 MB of compact JSON.
The clean Linux CPU suite passed 7,573 tests and 8,713 subtests with five
platform or tool skips. Independent builds produced byte-identical wheels
and source archives.
[Boundary map code revision](https://github.com/strmt7/TextForensics/commit/9ca94b8b5e58a25175b52a60a58fa518b44fb870)

The interval evaluator now implements one-to-one matching at 0.50,
0.75 and 0.90 intersection over union. It also reports source-topic
false flags, abstentions, and failures with unresolved reference ranges.
Across the English LLMTrace evaluation, the existing rule matched none
of 6,037 mixed-origin intervals. It matched one of 1,746 fully AI
intervals with exact boundaries. The 2,604 human topics had zero flags
and 572 abstentions. Qualification still requires adequate recall on
independent sources.
[Interval protocol and reproduction](RESEARCH.md#fixed-threshold-interval-matching)

An independent exhaustive matcher agreed with 72,000 seeded comparisons.
All 30 class and genre slices and 10 human-topic summaries reconciled
with the archived diagnostic. Clean wheels on Python 3.11–3.15 and a
source install on 3.12 reproduced the interval, span and boundary
artifacts byte for byte. Repeated builds produced identical wheels and
source archives. The clean Linux CPU suite passed 7,582 tests and 8,713
subtests. Two tests required Windows and three required an unavailable
optional tool. All 18 named schemas passed validation.
[Interval evaluation code revision](https://github.com/strmt7/TextForensics/commit/1f88d2754ff82bdd8fc114e6f504552f08ee711d)

The validation-only window diagnostic separates geometry, length eligibility
and observed flags. At 0.50 IoU, the one-, two- and four-sentence partitions
could match at most 791, 1,749 and 1,110 of the 4,725 annotated mixed intervals
after the length rule. The current score cutoffs yielded zero, one and two
matches. At 0.75 IoU, the length-eligible counts dropped to 442, 523 and 280,
with zero observed matches. Both larger windows also reduced the geometric
limit at 0.90 IoU. These measurements justify evaluating target offsets
independently of score context before widening the ranges shown in reports.
[Window protocol and reproduction](RESEARCH.md#window-geometry-and-score-limitations)

An independent dynamic program reconciled 57,402 comparisons across mixed
documents, widths, candidate sets and overlap thresholds. At a width of one,
it used the mixed-origin report's sentence ranges, word counts and flags.
All 90 width, class and genre slices reconciled with their aggregates.
Clean wheels on Python 3.11–3.15 and a source install on 3.12 reproduced
the output byte for byte. Independent package builds produced identical
wheels and source archives. The clean Linux CPU suite passed 7,583 tests
and 8,713 subtests with five Windows or optional-tool skips.

The fixed-target diagnostic now compares no context with one or two
neighboring sentences on each available side. All settings scored the same
20,878 eligible targets and used the target sentence's own offsets and
length. Each nonzero radius matched one of 4,725 mixed intervals and
flagged one of 2,056 human topics. Both increased human-topic abstentions.
The paired counts give little support for widening the scoring context
of this heuristic at its current cutoffs.
[Fixed-target protocol and reproduction](RESEARCH.md#scoring-context-with-fixed-targets)

All 90 context, class and genre slices reconciled their paired transitions
with the outcome totals and the archived baseline. An independent run
agreed on mixed interval matches and human-topic outcomes. Wheels on
Python 3.11–3.15 and a source install on 3.12 reproduced both window
diagnostics byte for byte. The clean Linux CPU suite passed 7,584 tests
and 8,713 subtests with five Windows or optional-tool skips.

The ranking diagnostic separates score discrimination from the fixed
verdict thresholds. On 671 comparable source topics, target-only scoring
had mean within-document AUROC 0.6821. With one or two neighbors on each
side it fell to 0.5840 and 0.5578. Paired topic bootstrap intervals for
both changes were below zero. Keep target-only scoring as the baseline
for the next CPU comparison. A new localization candidate needs its own
development split, fixed operating point and independent qualification.
[Ranking protocol, uncertainty and reproduction](RESEARCH.md#score-ranking-within-mixed-documents)

An independent implementation reproduced the projection, both AUROC
measures across all ten slices, and both paired intervals. The installed
wheels on Python 3.11–3.15 and a source install on 3.12 reproduced the
ranking and fixed-target artifacts byte for byte. The source census
tokenized and compiled 404 Python files covering 273,925 lines, with
two existing test-fixture warnings. JSON, JSONL, YAML, TOML and JavaScript
syntax checks also passed. The clean Linux CPU suite passed 7,586 tests
and 8,713 subtests with five Windows or optional-tool skips.

1. Compare the ICU and pure-Python prototypes in size and latency on
   independent annotated text that includes abbreviations, quotes and
   line breaks. Keep the source code point offsets and check their
   rendering through installed CLI and browser reports.
2. Select a versioned sentence partition only after boundary checks.
   Expose its identity and offset unit in the mixed-origin report
   schema. Route the CLI and Python entry points through the same
   partition method. Preserve the old partition for archived reports
   and include CRLF, supplementary characters and repeated text in replay
   fixtures. Qualify segment scores independently for each partition,
   target language, genre and segment length.
3. Before any performance claim, confirm the applicable source terms,
   choose the operating point on a separate development split and record
   uncertainty by source topic on an unseen cohort. Report abstentions,
   human false flags, interval overlap and boundary errors separately.
   Predeclare one-to-one matching of predicted and annotated intervals
   at each intersection-over-union threshold. Keep those counts distinct
   from the document or sentence decisions. For the human false-positive
   criterion, count one outcome per original source and record whether
   any range was flagged. Retain abstentions in the denominator.
4. On development sources, measure where references and predictions
   diverge. Summarize misses by original character length, genre and
   whether the annotation starts or ends inside a candidate sentence.
   Record the geometry, detector version and thresholds for each run.
   For another scoring method, compare each target with and without adjacent
   context. Keep the target offsets fixed so the comparison isolates the
   effect of context. Use the fixed-target rank protocol to check each
   candidate before choosing a cutoff, with explicit counts for partially
   covered targets. Keep all variants from one original in the same split.
   Use these results to choose a candidate rule and freeze it for the
   unseen evaluation. Keep related variants together when computing
   uncertainty. Report the resulting recall, false flags and decision
   coverage with their denominators before enabling the candidate in
   reports.

##### Localize command and output paths

`localize` now has a dedicated dispatcher and a shared destination check
for `diff`, `segments`, `anomalies` and `boundaries`. The extraction
reduced the main dispatcher from 611 to 535 lines. The command rejects
an output that resolves to an input before writing. A diff checks both
sources. Regression cases cover explicit and default segment commands,
an anomaly report with its reference included, and a symlink to a source.
The 23-case baseline preserved exact outputs and statuses, including
14 successes and 9 parser or validation errors. The documented CLI form
for a diff remains `localize diff BEFORE AFTER`.
[CLI revision](https://github.com/strmt7/TextForensics/commit/3acb1cb7643ca69dda46eae1aa21e7344035a2b6) · [Output guidance](OPERATIONS.md#inspecting-sentence-boundaries)

All ten CLI mutation coordinates were revalidated. Running the focused
CLI tests against each of the six affected equivalent mutants confirmed
their behavior. Build-identity checks ran separately on the clean source.
Each wheel on Python 3.11–3.15 and a source install on 3.12 reproduced
all 23 existing cases and rejected seven same-source destinations. Those
cases covered both diff inputs, a relative alias and a symbolic link.
Another 48 seeded multilingual CLI operations preserved their original
outputs, including inputs with mixed line endings. On Linux, all four
operations also preserved output to an explicit standard-output device.
The clean CPU suite passed 7,588 tests and 8,718 subtests with five Windows
or optional-tool skips.

##### Analysis report and benchmark outputs

The seven analysis and benchmark commands now share the output path
check introduced for `localize`. The report command has a dedicated
dispatcher. It reads resolved evidence input paths from both versions of
the existing configuration loader and checks artifact paths whenever
artifact verification is enabled.
[CLI revision](https://github.com/strmt7/TextForensics/commit/c58ddbc6a0063a5c1ee00dd4d639a87319074469) · [Output guidance](OPERATIONS.md#saving-reports-and-benchmark-results)

| CLI path | Protected inputs |
|---|---|
| `mixed-origin` | The source file and the selected validation registry. |
| `report` | The text file, declared conditions, ledger, configured registry, splits and probe summary, and verified benchmark and run artifacts. |
| `calibrate`, `fingerprint`, `select-threshold` | The supplied JSONL dataset. |
| `check` | Both the calibration and evaluation datasets. |
| `benchmark-native` | The evaluation dataset and the optional development dataset. |

Regression coverage checks source preservation through direct, relative
and symbolic paths. Saved-bundle HTML and native assessment retain their
existing collision checks.

Clean wheels on Python 3.11–3.15 and a source install on 3.12 matched
14 valid stdout and file-output cases and rejected 15 source collisions
per install. The comparison accounted for timestamps and independently
verified threshold-record digests. All six installs also reproduced both
version-one evidence report outputs byte for byte and protected seven
draft and evidence inputs. All ten CLI mutation coordinates validated,
and six affected equivalent mutants passed the targeted suite. The clean
CPU suite passed 7,591 tests and 8,727 subtests with five Windows or
optional-tool skips.

##### Drift input files and run history

The drift dispatcher checks explicit output paths before writing snapshots
or reports. `snapshot` protects the packaged or custom corpus. `compare`
and `report` protect the corpus and both snapshots. `drift run` checks the
manifest, probe text file, holdback file and selected registry before
reading corpus data. It reserves the history loader's `run-*.json`
namespace before detector discovery or scoring, including symbolic links
to the directory or a history entry. A normal run can still write its
append-only entry and export the same bytes to a separate file. A dry run
can export using an ordinary name without adding history.
[CLI revision](https://github.com/strmt7/TextForensics/commit/31f6de894d65b40a1dab3bd0fcc303ba01dfeabb) · [Output guidance](OBSERVATORY.md#saving-drift-output) · [Python path matching](https://docs.python.org/3/library/pathlib.html#pathlib.Path.glob)

Clean wheels on Python 3.11–3.15 and a source install on 3.12 matched the
previous release candidate across ten valid output cases per install.
Each used the same 400 synthetic probe items and verified that a published
run created exactly one history entry, that the exported copy was byte
identical, and that dry-run export left history empty. Each rejected 16
collisions and preserved the original bytes. The comparison accounted for
timestamps and generated run IDs. All ten CLI mutation coordinates
validated, and six affected equivalent mutants passed the targeted suite.
The clean CPU suite passed 7,595 tests and 8,734 subtests with five Windows
or optional-tool skips. Two clean builds produced identical wheels and
source archives, and both artifacts passed strict package metadata checks.

##### Probe-run source revision

An installed wheel running from a disposable unrelated Git checkout
recorded that checkout's `HEAD` in the probe manifest's `code_sha` field.
The same wheel outside Git recorded `unknown` despite carrying verified
build metadata. New manifests use the package's verified build identity,
with `unknown` as the fallback for an unverified source revision. The
Python Packaging specification provides an exact VCS commit for VCS-direct
installs. TextForensics' embedded identity also covers ordinary wheel and
source-archive installs. [Probe revision](https://github.com/strmt7/TextForensics/commit/2134ee4a2e27f8072379ddc18c33d2845eb8b168) · [Git revision lookup](https://git-scm.com/docs/git-rev-parse) · [Python Packaging direct URL origin](https://packaging.python.org/en/latest/specifications/direct-url/) · [Direct URL fields](https://packaging.python.org/en/latest/specifications/direct-url-data-structure/)

Wheels on Python 3.11–3.15 and a source install on 3.12 used their verified
revision both inside and outside an unrelated checkout. Each installation
also reported the installed revision with Git absent from `PATH`. Valid
drift outputs matched the previous revision after accounting for the
intended `code_sha` change, timestamps and generated run IDs. Each
installation still rejected 16 output collisions. A clean source
checkout reported its own revision, and a source checkout with unverified
local changes reported `unknown`. Existing run manifests retain their
recorded `code_sha` values when read.

The focused probe and build suite passed 96 tests. All 643 probe-run
mutation sites retained their source expressions and validated at the
updated coordinates. The clean CPU suite passed 7,602 tests and 8,734
subtests with five Windows or optional-tool skips. Two clean builds
produced identical wheels and source archives, and both artifacts passed
strict package metadata checks.

##### Plain case and archive output paths

Disposable fixtures reproduced file replacement in plain `case export`
when `--output` was the draft path. A second `bundle pack` into the source
directory included the previous archive and its companion manifest. A
separate single-file pack replaced the source when it was named as the
companion manifest. The report and case paths now share checks for drafts,
ledgers, conditions, configuration paths, validation data, split files and
the benchmark and run artifacts selected for verification. The archive
packer protects both destinations and checks file identity when an existing
destination could also be selected as input through another path.
[Case and archive revision](https://github.com/strmt7/TextForensics/commit/f96a93c29cd0902373f36eadf61fcb2906caf58e) · [Output guidance](OPERATIONS.md#saving-cases-and-archives) · [Python file identity](https://docs.python.org/3/library/pathlib.html#pathlib.Path.samefile)

Wheels on Python 3.11–3.15 and a source install on 3.12 matched eleven valid
outputs per install. Deterministic case and report JSON matched byte for
byte, including both evidence configurations. ZIP and tar.gz archive bytes
matched on single files and directories and on repeated packing to a
separate destination. Each install rejected 23 source collisions and
preserved the original files. All 99 CLI and bundle mutation sites
validated at the new coordinates, and six affected CLI mutants passed the
targeted suite. The clean CPU suite passed 7,607 tests and 8,737 subtests
with five Windows or optional-tool skips. Two clean builds produced
identical wheels and source archives, and both passed strict package
metadata checks.

##### MCP response size

The installed MCP 2.3.0 stdio server sends compact JSON as a text block and
again as a string in `structuredContent.result`. The latter representation
is advertised in `tools/list` under `outputSchema`. Launch
`textforensics-mcp --text-only` for one complete compact JSON text block per
result. The default launch provides both representations. Both modes expose
the same 19 tools and input schemas. [MCP revision](https://github.com/strmt7/TextForensics/commit/c389889e0da8e4aee90c1be05ea0cfbee80f7ec5) · [MCP tool results](https://modelcontextprotocol.io/specification/2025-11-25/server/tools#tool-result) · [Python SDK structured output](https://github.com/modelcontextprotocol/python-sdk/blob/main/docs/servers/structured-output.md)

Stdio checks used the installed Python 3.12 wheel and source archive and
the negotiated 2025-11-25 protocol. Each install ran three synthetic inputs
through four tools. Decoded contents matched after accounting for timestamps,
runtime measurements and the case digests that include those timestamps.
The table measures serialized result bodies using `o200k_base`. Clients
that already forward only the text block to a model send the same model
text in either mode.

| Tool | Serialized result tokens saved | Serialized result bytes saved |
|---|---:|---:|
| `analyze_ai_text` | 49.5% | 49.6% |
| `build_forensic_report` | 49.9% | 49.9% |
| `build_case_file` | 49.8–50.1% | 49.9% |
| `localize_text_patterns` | 45.3–46.2% | 46.3–47.1% |

The installed default launch matched the preceding wheel's tool
descriptions, schemas and decoded results. Installed CLI smoke checks
passed on Python 3.11–3.15 and a 3.12 source install. The clean CPU suite
passed 7,609 tests and 8,737 subtests with five Windows or optional-tool
skips. All 404 tracked Python files compiled, covering 274,423 lines.
Two clean builds produced identical wheels and source archives, and both
passed strict package metadata checks.

##### Installed drift runs without a registry

The installed `drift run` default looks for the repository validation
registry under the environment's Python library directory. A complete
400-item synthetic run failed there after scoring, and an incomplete run
created a lock file beside the missing registry. `run` and `status` now
share registry selection. They use the actual checkout's registry when
it exists and honor explicit `--registry` paths. Ordinary runs can publish
history in an installed environment without a registry. Tier-1 dry runs
show the alert, and publication requires a registry when a Tier-1 alert
calls for a demotion.
[Registry selection revision](https://github.com/strmt7/TextForensics/commit/500fcd63303612a1d3d3cfd1f6f0db2d5292bb1e) · [Drift operator guide](OBSERVATORY.md#cli-reference)

Wheels on Python 3.11–3.15 and a source install on 3.12 each completed
a 470-item synthetic run, wrote an identical explicit export, reported
the saved run through `status`, and completed a run with an explicit
registry. Each showed the Tier-1 alert on a dry run and refused Tier-1
publication without a registry. With an explicit registry, each published
the Tier-1 run and showed its demotion through `status`. The checks found
no automatic registry state files under the Python environment.

The Python 3.12 wheel and source install also repeated the previous drift,
case, archive and MCP compatibility checks. All ten CLI mutation sites
validated at the new coordinates. Six affected equivalent CLI mutants
passed the targeted suite. Two clean builds produced identical wheels and
source archives, and both passed strict package metadata checks.

##### Held-out threshold cohort counts

The two fitted-threshold evaluators now check the number of scored and
skipped rows against the verified evaluation count. A skipped row requires
an explicitly diagnostic evaluation. Previously both evaluators could
describe a lenient run as held out after scoring two rows of a three-row
split. The same label was possible with a two-row file and a proof that
claimed 30 rows, even when both file fingerprints matched. The count check
aligns fitted-threshold evaluations with the cohort accounting used by
native benchmarks. Documenting entries omitted for unavailable outcomes
is also part of TRIPOD+AI's evaluation reporting checklist.
[Threshold revision](https://github.com/strmt7/TextForensics/commit/23900024294824adbd336444442bd9a6d044bcbd) · [Evaluation guide](CALIBRATION.md#33-evaluation) · [TRIPOD+AI checklist](https://pmc.ncbi.nlm.nih.gov/articles/PMC11019967/)

Each wheel on Python 3.11–3.15 and a source install on Python 3.12
matched 96 version 1 and version 2 results from valid labelled cohorts.
The comparison verified the evaluation timestamps separately. Each
installation also rejected an inconsistent proof count and required
explicit diagnostic mode for skipped rows. The focused benchmark and
calibration suite passed 506 tests. All 825 benchmark and calibration
mutation sites validated against the new source coordinates. Repeated
clean builds reproduced the wheel and source archive byte for byte.

##### Dataset split proof allocations

The split reader stores unique sample and normalized-text digests as
bytes. Declared source IDs link to the normalized-text hashes. A row
without an explicit source ID enters the graph through its normalized
text. The reader counts rows separately from unique hashes and releases
the exact sample sets before resolving source-group overlap. It checks
that the parsed bytes match the original file digests.
[Split revision](https://github.com/strmt7/TextForensics/commit/a5c191172a81dc402be9a9a9777c7078ddc0ac36)

On the installed Python 3.12 wheels, a 60,000-row synthetic split proof
took a median of 0.631 seconds versus 0.800 seconds on the preceding
revision, measured over six interleaved trials per revision. Peak Python
allocations measured by `tracemalloc` fell from 30.96 MB to 27.29 MB.
The two files each had 30,000 rows. Three quarters of the rows carried a
document ID and every fifth row carried a cross-split group ID.
[Python allocation measurement](https://docs.python.org/3/library/tracemalloc.html#tracemalloc.get_traced_memory)

Each of six installed environments matched 1,200 source graphs against
an independent traversal across three newline styles. It also reproduced
96 valid fitted-threshold results. Separate installed wheel and source
runs reproduced the recorded OpAI-Bench pilot and all four follow-up
native benchmark results from their original split files. The split
reader retires one mutation entry tied to the former group-key JSON
serialization. The historical sample-reader probes still check sample
digests, row counts, errors, and complete input digests. Both distribution
formats reproduced across two clean builds and passed strict metadata
checks.

##### Streaming tar archives

The plain bundle writer sends PAX tar blocks directly to gzip, using
the same ordering, member metadata, and fixed gzip timestamp. In a
synthetic 36.19 MB fixture, the two installed Python 3.12 wheels
produced identical 4.26 MB archives. The peak allocations tracked
during compression dropped from 46.36 MB to 4.96 MB. The measurement
started after the member bytes were loaded. It measures compression
allocations within the Python process.
[Archive revision](https://github.com/strmt7/TextForensics/commit/db319b1f9f905bfbf05423b11ee3033ab06890d6) · [Python tar stream modes](https://docs.python.org/3/library/tarfile.html#tarfile.open)

Each of six installations produced 120 identical deterministic
archives with long Unicode paths, empty members, and lengths around
tar record boundaries. The normal CLI paths matched 11 valid exports
and 23 output path collisions per installation. The clean CPU run
passed 7,616 tests and 8,735 subtests with five skips. Two clean builds
produced matching wheel and source archives, and both formats passed
strict package metadata checks.

This checkpoint reproduced a two-file publication failure in both
formats. The follow-up below records the recovery behavior.

##### Archive verification throughput

Plain bundle verification now hashes the archive in blocks and rewinds its
open file handle before checking the member list and member contents.
The same ZIP or tar.gz reader serves every member. A regression test
checks that multi-member verification opens each kind of reader once.

Three interleaved timing trials per revision used installed Python 3.12
wheels and two archives with 192 members of 64 KiB each. Both versions
returned identical results. The archives contained seeded synthetic
bytes and were about 12.61 MB each.

| Format | Previous median | Current median | Previous peak Python allocations | Current peak Python allocations |
| --- | ---: | ---: | ---: | ---: |
| tar.gz | 11.62 s | 0.10 s | 14.35 MB | 2.14 MB |
| ZIP | 0.183 s | 0.040 s | 13.18 MB | 2.14 MB |

Each of six installs matched 360 verification results, covering valid
packs, supplied digest mismatches, and per-member digest mismatches.
They also replayed the installed case and archive export scenarios.
The verifier retires six mutation entries tied to format checks and
the repeated ZIP reader. The remaining 83 bundle entries validate
against the source. The clean CPU run passed 7,617 tests and 8,723
subtests with five skips. Both distribution formats reproduced across
two clean builds and passed strict metadata checks.
[Verifier revision](https://github.com/strmt7/TextForensics/commit/4fc35d5d75700e48d260763c9074273239830207) · [Python ZIP reader](https://docs.python.org/3/library/zipfile.html#zipfile.ZipFile.open)

##### Bundle publication recovery

Plain bundle packs render both outputs and stage them before
publication. The archive keeps its access mode when an existing file
is replaced. The writer locks the resolved archive destination while
it publishes the archive and companion manifest. A failed companion
replacement restores the previous archive or removes the newly
created archive. If restoration fails, the error includes the path to
the saved archive.
[Writer revision](https://github.com/strmt7/TextForensics/commit/ca7e16b423c801b3242fa0d78dad2d96a3bd6a3b) · [Saving cases and archives](OPERATIONS.md#saving-cases-and-archives)

The regression suite covers both replacement calls across ZIP and
tar.gz, using complete, empty, archive-only and manifest-only
destinations. It also checks interruption immediately after archive
replacement and a restoration failure with a retained recovery copy.
All six installs matched 360 prior verification results and passed the
replacement-failure matrix and competing-writer checks. Separate
processes targeting the same destination completed in order and the
latest pair verified. The installed Python 3.12 wheel also preserved
cross-directory symbolic links, archive access mode, and both files
when the writer had to copy the archive for recovery. The clean CPU
run passed 7,620 tests and 8,739 subtests with five skips. Both
distribution formats reproduced across two clean builds and passed
strict metadata checks.
[Python file replacement](https://docs.python.org/3/library/os.html#os.replace) · [Directory synchronization on Linux](https://www.man7.org/linux/man-pages/man2/fsync.2.html)

A local image built from the exact wheel and pinned offline dependencies
verified the package revision in a read-only container, reported 18
schemas, and recovered from staged-write errors in both archive formats.
[Candidate image procedure](INSTALLATION.md#docker)

The original writer retained the previous archive after an abrupt exit.
A later pack now uses stable staging paths and the archive lock to
resolve the preceding publication first. When neither output was
replaced, it clears the unused stage. When the archive alone was replaced,
it restores the previous archive or removes the newly created file.
When both outputs were replaced, it preserves the completed pair.
[Retry revision](https://github.com/strmt7/TextForensics/commit/b0605d770fc6a8c5317313adf74a845018dc30bb)

The installed matrix covered twelve abrupt exits per installation across
ZIP and tar.gz, first and replacement packs, and three interruption
points. The retry check injected an error before staging fresh outputs
to establish the previous pair's state independently of the new pack.
A separate installed Python 3.12 probe confirmed that a different
companion path preserves the pending publication for a retry at the
original destination. The read-only verification path reports the file
state it observes. The clean CPU run passed 7,621 tests and 8,743
subtests with five skips. Two clean builds reproduced both package
formats and strict metadata checks passed.

For further platform qualification, reproduce process exits and
concurrent packs on Windows and macOS with real filesystem links. Record
the behavior on filesystems without hard-link or directory
synchronization support. A simulated process exit exercises recovery
from termination, while power-loss testing requires a filesystem
durability fixture.

##### Measuring the reviewer workflow

Treat the report and its decision support as a separate evaluation from
detector qualification. Keep the same detector, outcomes and documents
when comparing how two interfaces present evidence. Include human-only
and professionally human-edited cases, true and false detector flags,
and cases where the Trust Map withholds scope. The 2026 EMNLP interface
study compared complete packages on unedited English texts. Its design
motivates a review study, while its effect sizes apply to its own packages
and population. A paired manuscript study also found that human editing
shifted detector estimates in different directions across detectors.
[Li et al., EMNLP Findings](https://aclanthology.org/2026.findings-emnlp.1539/) · [Park et al., EMNLP Industry](https://aclanthology.org/2026.emnlp-industry.109/)

1. Freeze a set of cases with known provenance and specify the reviewer
   task, allowed outcomes and scoring before collecting responses.
2. Record whether reviewers find the applicable slice, identify the
   population and uncertainty, and defer decisions without enough evidence.
   Include reports with absent, stale and out-of-scope validation.
3. Measure incorrect flags on human references, agreement with an incorrect
   detector verdict, appropriate deferral, and time to locate the evidence.
   Record denominators and analyze repeated judgements by reviewer and
   source document.
4. Replay the frozen cases and verify that the interface and exported case
   show the same measurement, scope and assessment date. Compare changes
   in reviewer responses independently of software replay results.

### 5. Use one verified installed artifact in the release inputs

The local image build includes the package build hook and its contract
inputs. Its installed `build-info` records the build-time fingerprints and
reports unknown Git provenance from a plain Docker source context.
The read-only image built with pinned offline wheels exposed the contract
and dependency fingerprints, listed all 14 schemas, and served the
health and versioned report endpoints.
[Container installation](INSTALLATION.md#docker)

1. Build the wheel and source archive from the exact intended Git revision
   using pinned tools and a documented POSIX umask, source epoch and hash
   seed. Use a fresh output directory per verification run.
2. Compare repeated outputs and inspect archive metadata when bytes differ.
   Record artifact SHA-256, member modes, ownership and build-tool versions.
   Retain the successful inputs and outcomes together.
3. Use `check_reproducibility.py --container-context` to stage the exact
   wheel and committed root build files. Two clean checkouts build the
   distributions independently. Matching bytes must include the verified
   revision in both formats. The candidate image checks the wheel digest
   before installation and runs `build-info --verify --expected-commit`
   inside the image. Repeat with a different digest and with a correct
   wheel from another commit. Both builds must fail.
4. Repeat the wheel install on all supported interpreters and check the
   source archive outside a Git checkout. Exercise core install, optional
   CLI formatting, API/browser/MCP, default drift corpus, all schemas,
   and a recovered earlier report. Keep packaging verification separate
   from package publication.

See [installation profiles](INSTALLATION.md) and
[release procedure](RELEASE.md).

### Later phases and owner decisions

| Scope | Continuation |
|---|---|
| P8 external observations | Keep provider consent and credentials with the owner. Verify the provider version and output semantics with permitted local fixtures before qualifying any authorized live service. |
| P9 process provenance | The local Git and DOCX importers and portable report are implemented. The owner can decide whether to qualify optional timestamp integration with a trusted source. [Current P9 scope](IMPLEMENTATION_PLAN.md#p9--provenance-importers) |
| P10 writing review | Continue clarity, specificity, voice, and semantic fidelity diagnostics. Keep their outputs separate from authorship inference and detector outcomes. |
| Corpus evidence | The owner decides which licensed data and registrations apply. Save the dataset provenance, role, split policy and sample counts before publishing a performance claim. |
| Release scope | The owner approves the version, claim scope, and publication. The staged plan assigns multivariate detector validation and broader provenance to later milestones. |

## Python API and documentation review

The frozen corpus and probe metrics pass checked the argument and
return sections of 43 public functions and methods. It revised the
JSON helper contracts, item export, and slice counts. The follow-up
preserves both modules' executable syntax trees and re-anchors 178
existing metric mutation proofs. The mutation, probe metrics, and
runnable Python example checks passed 115 tests and 8,117 subtests
after the docstring update.

The December 3 signature inventory checked 77 top-level Python export
functions and 138 public methods declared on exported classes for
structured argument and return descriptions. The follow-up documents
the package version fallback, calibration digests and eligibility checks,
and evidence and validation registry lookups. The report and Trust Map
interfaces describe their serialized snapshots and the Trust Map
lookup's attached result. Continue checking missing-value behavior,
mutable references, and errors alongside each caller's published contract.
[Contributor docstring format](https://github.com/strmt7/TextForensics/blob/main/CONTRIBUTING.md) · [Python API guide](PYTHON_API.md)

The package version, calibration, evidence, and validation docstring
changes preserve their executable syntax trees. The proof review
re-anchored 764 entries and retained every existing proof ID and
justification. The focused checks covered the artifact and registry
contracts, mutation records, and runnable Python examples.

The first documentation pass reviews the active contributor guide, plain
bundle workflow, atomic outputs, and benchmark fingerprint APIs. The
contributor example uses `prove_disjointness`, `fingerprint_dataset`, and
`save_fingerprint` with their actual Python signatures. The Python guide
follows one report through case export, archive publication, and verification.
The first pass checked 27 docstring argument lists against the Python
signatures. The revised examples ran on all six installed packages.
The clean CPU suite passed 7,621 tests and 8,743 subtests with five skips.
[First documentation revision](https://github.com/strmt7/TextForensics/commit/2d4e3d94292984a05757d19806fab41c1eff7d22) · [Python API guide](PYTHON_API.md) · [Contributor guide](https://github.com/strmt7/TextForensics/blob/main/CONTRIBUTING.md)

The calibration and trust pass documents 22 function contracts in
calibration, input conditions, evidence, and Trust Map assembly. The
Python API guide adds a fitted-threshold example with its fit fingerprint
and sample-and-group proof. The Trust Model guide explains v2 and v3
states, evidence eligibility, native false-positive measurements, and
the separate legacy capability view.
The clean CPU suite passed 7,621 tests and 8,743 subtests with five skips.
All six installs ran the bundle, split fingerprint, threshold evaluation,
and Trust Map examples.
[Second documentation revision](https://github.com/strmt7/TextForensics/commit/4698adc2943b7453b49468377393e2d2225962d9) · [Calibration](CALIBRATION.md) · [Trust Model](TRUST_MODEL.md)

The observatory and validation pass documents 16 function and method
contracts, including snapshot storage, comparison, and record freshness.
The Python guide runs a two-snapshot comparison on a synthetic corpus.
A valid JSON array supplied as a snapshot now produces the regular CLI
input-error exit code and leaves the selected output unwritten. Stores
with a non-list snapshot collection fail the same shape check.
[Python snapshot example](PYTHON_API.md#compare-two-drift-snapshots)

The archive reader now selects the case from archives that also contain
a dataset fingerprint. In both formats, the CLI consistency result for
a mixed archive matches directly checking the archived case.
[Python archive operations](PYTHON_API.md#choose-a-verification-entry-point)

All six installed packages ran the five documentation examples. Each
also checked the malformed drift input and the two mixed archive
formats through the CLI. The exact CPU run passed 7,623 tests and
8,751 subtests with five skips. Two builds reproduced both package
formats, strict metadata checks passed, and Sphinx built the guide
with warnings treated as errors.

The dataset pass documents 17 catalogue, viewer, normalization, and
sample-cache contracts. The Python guide uses a synthetic upstream row
to demonstrate normalization, cache replay, and binary benchmark export
without requiring a network service. It records source identifiers and
the distinction between raw sample rows and evaluation labels. The exact
CPU suite passed 7,623 tests and 8,751 subtests with five skips. All six
installed packages ran the six guide examples and the three reader checks.
[Dataset example](PYTHON_API.md#prepare-a-dataset-row-for-a-local-benchmark)

The detector pass documents 19 protocol, discovery, execution, and
serialization contracts. The Python guide executes the built-in adapter
and shows how to handle the returned prediction or failure. It keeps
this operation separate from attaching the Trust Map and validation
evidence in a forensic report. The exact CPU suite passed 7,623 tests and
8,751 subtests with five skips. All six installations ran the seven examples.
[Detector revision](https://github.com/strmt7/TextForensics/commit/b67cd17aaa445fb70a2c015775d9a7fdaf730992)
[Local detector example](PYTHON_API.md#run-one-local-detector)

The explanation and consistency pass documents 16 public contracts. It
fixes two explanation issues through `CounterfactualExplainer` and the JSON
save and load functions. Setting `merge_short_segments=False` now retains
one-word fragments as separate perturbations. Reopening and re-saving an
explanation without raw text preserves character counts for the attribution
and both ranked lists. In-memory raw reports and older files still load.
Two focused assertions first reproduced the issues on the preceding
revision. The regression and proof checks passed 151 tests and 8,171
subtests, preserving the existing proof identifiers. The architecture guide
now describes the ten current Trust Map dimensions, report entry points,
and independent threshold and probability workflows.
[Reviewer API example](PYTHON_API.md#review-a-detector-explanation) · [Architecture](ARCHITECTURE.md)

The schema and codec pass documents the serialized inputs, outputs, and
errors for 19 functions. The validation-registry helper now applies the
same nested evidence-record checks as the CLI. The codec normalizes
invalid UTF-8 to `CodecError` regardless of schema validation settings.
The Python example compares the streamed and one-shot encodings. An audit
of relative links and anchors covered the active top-level Markdown guides
and corrected two GitHub heading links in this handoff.
[Artifact codec example](PYTHON_API.md#encode-and-inspect-an-interchange-artifact)

The observatory pass documents seven probe-run API contracts and revises
its operator and corpus guides. Publication keeps the immutable history
entry, removes its temporary hard-link name, and attempts a directory
flush. The scheduler resolves home-relative paths and counts only the
current job's exports. Tests distinguish a skipped scheduled run from a
failed dispatch and check monthly completeness. An installed replay uses
both bundled snapshots and a 400-item synthetic frozen corpus to cover a
full run, dry run, both monthly scopes, and historical status. The focused
suite passed 373 tests and 8,171 subtests. The workflow passed actionlint
1.7.12. All 643 probe-run mutation entries re-validated at their live sites.
The workflow's shell steps passed a local replay with the exact installed
wheel. A pre-existing history earned zero outputs for a new job, one
monthly manifest failed the two-manifest requirement, and the complete
monthly job exported two manifests. Its history contained all three runs.
The exact checkpoint passed 7,637 tests and 8,751 subtests with five skips.
[Observatory revision](https://github.com/strmt7/TextForensics/commit/43ca0c9c96d860eb7dbb97b62575fea7ee23caf5)
[Observatory](OBSERVATORY.md) · [Frozen corpus maintenance](probe-corpus/README.md) · [Workflow reference](https://docs.github.com/en/actions/reference/workflows-and-actions/workflow-commands)

The replay and verifier guide documents 12 additional contracts for
case replay, artifact verification, and exit status lookup. The archive
example verifies the saved case, replays its built-in observation, and
checks the comparison count. The threshold example independently
recomputes the measured rates from the exported evaluation. The executable
syntax trees match the preceding revision. The guide and signatures were checked
against the checked-out implementations. The focused suite passed 564
cases and 8,241 subtests. All 18 packaged schemas passed validation.
All six clean installations ran the nine guide examples and checked the
installed source identity.
[Verified replay revision](https://github.com/strmt7/TextForensics/commit/060516f4f6b2899b12a9ebb919db385bf16387e1)
[Executable report and case examples](PYTHON_API.md#build-a-report-and-package-a-case) · [Remaining work](REMAINING_WORK_PLAN.md#current-cpu-status-and-release-gates)

The frozen-input pass documents nine corpus contracts and binds both
consumed files to their manifest. Verification parses the same byte
buffers it hashes. The CLI repeats the digest check on corpus bytes
read for scoring and holdback bytes read after scoring. Synthetic
regressions replace corpus bytes after initial verification or change a
label during scoring. Both now return the input-error exit status and
leave run history, the export path, and the registry untouched. All six
installed packages passed both failure cases and reproduced the prior
revision's records for all four scopes after omitting timestamps, unique
run IDs, and source revision fields. The 400-item synthetic corpus also
passed full, monthly, dry-run, and historical status checks. The focused
suite passed 118 tests and 8,171 subtests before the exact full run.
[Frozen corpus workflow](OBSERVATORY.md#prepare-a-frozen-probe-corpus)

The frozen manifest now owns nested source and generator metadata from
construction through reload. Its exported dictionary has independent
metadata, and the builder computes the fingerprint without creating a
second manifest. The saved 400-item v1.0.0 manifest reproduced its exact
file bytes, item-list digest, and validation result. The corpus, replay,
and runnable-example checks passed 110 tests.
CPython 3.15.2 installs from each reproducible archive reloaded the
tracked manifest, kept its bytes and fingerprint, and returned an
independent provenance dictionary.
[Manifest contract](OBSERVATORY.md#prepare-a-frozen-probe-corpus) · [Verified manifest revision](https://github.com/strmt7/TextForensics/commit/2103b1286b9b6c33200fd100f1e5373b3f869795)

The read-only claims gate passed all 33 claims and regenerated the evidence
report card byte for byte. The checked-in registry passed validation.
The active Markdown audit checked 363 local links and headings. The
command parser accepted 88 shell examples across 22 active pages.
The case guide uses a quoted variable for the expected ZIP digest.
The emergency-stop operator example references an obsolete import and
is a follow-up for the deferred operations-control review.
[Evidence report card](evidence/report-card.md)

The December 3 source census tokenized, parsed, and compiled 405 tracked
Python files with 279,734 lines. It also checked 121 JSON files, one JSONL
file, seven TOML files, 25 YAML files, and six JavaScript files. The two
compile warnings came from test fixtures that deliberately compare string
identity. This pass records syntax and inventory coverage.
[Census revision](https://github.com/strmt7/TextForensics/commit/a69c9a613675f66a2263655250e6dd6937d8474c)

At the later terminal-report revision, the census covered 406 Python
files and 280,691 lines. It parsed 25 YAML, seven TOML, 121 JSON, one
JSON Lines, and six JavaScript files. The argument check compared all
438 documented `Args` sections in 67 runtime modules with their source
signatures and found no mismatches. That inventory includes constructors
and nested helpers. Of the 70 parameterized package-root functions, 68
have an explicit `Args` section. The two remaining root contracts cover
case sealing and verification.
[Terminal-report census revision](https://github.com/strmt7/TextForensics/commit/9d4048684179dbb565a87461e5394c00448002f5)

The paired-inference census parsed and compiled 408 tracked Python files
with 280,999 lines. It also parsed 122 JSON, one JSON Lines, seven TOML,
25 YAML, and six JavaScript files. The signature pass found matching
argument names and order in all 439 documented `Args` sections across
68 runtime modules.
[Paired-inference census revision](https://github.com/strmt7/TextForensics/commit/c4f348df85b8b01a9840592373fe3058cc9c55ea)

The saved-run census parsed and compiled 410 tracked Python files with
282,684 lines. The same two intentional string-identity fixtures emitted
compile warnings. The check also parsed 122 JSON, one JSON Lines, seven
TOML, 25 YAML, and six JavaScript files. The documentation suite now
compares existing `Args` blocks in runtime and developer code with
their signatures, including variadic and keyword-only inputs. The first
run checked 518 blocks. This checks argument names and order. The review
of semantics, return ownership, and missing docstrings remains incremental.
[Saved-run census revision](https://github.com/strmt7/TextForensics/commit/efcdc0089e4ab974446228cab66c8aa9f58686f9)

The documentation work covers 524 function contracts across the recorded
passes. The package root exports 76 distinct functions. All 70 that
accept parameters now have an explicit `Args` section. The four without
a `Returns` or `Yields` section return `None` and document their
effects or validation errors. The broader inventory counted 1,007 public-named
definitions across 69 modules, including constructors and nested helpers,
with 144 missing docstrings. The diagnostics pass documents another 15
function and method contracts, including readiness results and storage units.
The cache pass covers 18 contracts for entry snapshots, lookup,
invalidation, counters, and capacity. Its 130 mutation entries were
re-anchored. The browser workspace pass documents 17 contracts for app
creation, analysis, history, export, and comparison. It verified all 116
mutation entries in the module against the live operators. Continue with
the remaining dataset and service interfaces. Compare their examples with
the Python, CLI and browser entry points.

The evidence configuration pass documents eight function contracts and
the attributes of both context objects. It describes when the service
checks artifact bytes and how report and replay options use the
configuration. The executable syntax tree is unchanged. The focused
suites passed 143 tests and 17 subtests, and the new TOML example passed
on all six prior CPU installations.
[TOML example](PYTHON_API.md#load-an-evidence-configuration-from-toml)

The model card pass documents 13 function contracts for construction,
reload, serialization, and export. Structured exports are independent
snapshots, and reloading a mapping copies nested metadata. The Markdown
review includes supplied quantitative metrics when the card has no
explicit top-level metrics. A populated existing card produced identical
JSON and Markdown bytes before and after the change. The focused suites
passed 262 tests and 8,121 subtests and checked all 38 model card mutation
entries at their live operators. Strict package metadata, reproducible
archives and all 18 schemas passed. CPython 3.15.2 wheel and source
installations ran the 21 current Python examples.
[Model card example](PYTHON_API.md#save-a-detector-model-card) · [Verified package revision](https://github.com/strmt7/TextForensics/commit/36b6272d1c33262c372552885aefed33f15cfe64)

The built-in diagnostics pass documents 18 function contracts and the
fields of the shared result types. It describes the comparison's token
counts, the skipped-robustness default, and the legacy reliability field.
Executable syntax trees for the engine, features, and result types are
unchanged. The focused suites passed 152 tests and 8,130 subtests, and
all 38 engine proof entries retained their live operators and source text.
At that revision, clean builds produced identical archives. All 21 guide
examples passed on wheels for Python 3.11–3.15 and a Python 3.12 source
installation.
[Built-in diagnostics example](PYTHON_API.md#read-built-in-analysis-diagnostics) · [Verified diagnostics revision](https://github.com/strmt7/TextForensics/commit/562e756085c2ecb62faea4fae3556092463db2f7)

The analyzer pass documents eight function contracts for feature validation,
weight bounds, interpolation, and the three native observations. The
executable syntax tree matches the preceding revision. All four analyzer
mutation entries retain their operators and occurrences. The focused suites
passed 168 tests and 8,112 subtests.

The service settings pass documents three contracts for environment
loading, UTF-8 input limits, and line-ending handling. The executable
syntax tree is unchanged. The configuration and HTTP suites passed
52 tests. The clean checkout passed 68 configuration, CLI, and HTTP tests
and 30 subtests. Use a fresh checkout or freshly built wheel to verify the
build identity for a new revision. Generated provenance in an existing
source directory can still refer to an earlier build.

The evidence and validation pass covers 67 functions and methods in the
two record modules. It adds docstrings to 56 previously undocumented
definitions and expands the input and result contracts on 11 others.
The executable syntax trees match the preceding revision. All 505 mutation
entries for the two modules retain their operators and source text. The
Python guide demonstrates a native verdict slice with unmeasured score
metrics and an unknown FPR confidence bound. The focused suites passed
313 tests and 8,141 subtests. At the documentation revision, strict
Sphinx and package metadata passed. Clean builds produced identical
archives, and all six local installations ran the 14 guide examples.
[Native verdict metrics example](PYTHON_API.md#read-native-verdict-metrics)

The calibration pass covers 27 function contracts for curves, artifact
serialization, registry lookup, evaluation, and application. It documents
the native score scale and which API preserves the eligibility flag.
The executable syntax tree is unchanged, and 588 mutation entries
retain their original operators and source text. The focused suites
passed 399 tests and 8,121 subtests. Strict documentation and package
metadata passed and the archives were reproducible. All six installed
variants ran the 15 guide examples, including artifact reload and
exact-identity selection for a diagnostic curve.
[Calibration artifact example](PYTHON_API.md#apply-a-calibration-artifact)

The probe metrics pass covers 20 contracts for score orientation, drift
statistics, verdict transitions, calibration error, and observed rates.
The executable syntax tree is unchanged, and 178 mutation entries retain
their original operators and source text. The focused suites passed 111
tests and 8,121 subtests. All six local installations ran the three
observatory examples.

The probe-run and benchmark pass covers 19 contracts for run linkage,
completeness, alert results, threshold fitting and evaluation, paired
verdicts, and explicit rate denominators. The benchmark executable syntax
tree matches its earlier version. All 879 mutation entries were checked
at their live operator sites. The Python guide shows how to read a
measured zero rate alongside an undefined rate from the same cohort.
[Fixed-threshold example](PYTHON_API.md#measure-a-fixed-score-threshold)

The dataset and input-conditions pass covers 12 contracts for analysis
representation, inferred conditions, local dataset paths, transfer and
verification, streaming rows, and split sampling. The executable syntax
trees of all three modules match the earlier revision. All 90 affected
mutation entries were re-anchored at their live operator sites. The
focused suites passed 229 tests and 8,144 subtests. All six local
installations ran the 18 guide examples.
[Local split sampling example](PYTHON_API.md#sample-a-local-detectrl-x-file)

The capability-ledger and text-editing review documents 13 contracts,
including date handling, effective-claim lookup, registration history,
and the options returned for heuristic coverage. The Python guide uses a
synthetic claim to check coverage on the last valid day and after expiry.
All 12 runnable guide examples passed on six local installations. The
focused suites passed 177 tests and 8,171 subtests. The 544 re-anchored
mutation entries retain their original operators and source text, and
both source modules have identical executable syntax trees.
[Capability-ledger example](PYTHON_API.md#inspect-registered-capability-claims)

The registry review documents 26 contracts for record lookup, freshness,
serialization, and loading. The Python guide round-trips both registry
formats. The executable syntax trees match the previous revision. The
focused suites passed 261 tests and 8,191 subtests, and all 505 affected
mutation entries re-validated at their live sites. All six installed
variants ran the 13 guide examples.
[Registry Python example](PYTHON_API.md#load-and-inspect-evidence-registries)

The paired operating-point guide now runs the same benchmark verification
and native CPU replay through Python as through the CLI. The calibration
guide distinguishes the zero-flag lower bound for each family size from a
powered sample design. All six table values were checked at the boundary
using both the implementation and a high-precision decimal calculation.
[Operating-point example](PYTHON_API.md#replay-a-paired-operating-point-assessment) · [Sample-size calculation](CALIBRATION.md#minimum-sample-sizes-for-the-false-positive-check)

Operating-point assessments now own their nested verdict counts.
A regression edits the assessment and the source benchmark independently.
The native benchmark, assessment, and Python guide suites passed 53
tests. Replaying the four OpAI-Bench assessments reproduced their exact
files and the same `criteria_not_met` outcomes.
[Operating-point replay](PYTHON_API.md#replay-a-paired-operating-point-assessment)

The native assessment computes the upper tail from the supplied rate
when reflecting it would lose precision. A tiny positive recall and
coverage floor previously produced zero p-values and a passing outcome
at a smaller significance level. The regression now measures the
positive tail and rejects the criterion. A 100-digit Decimal reference
checks the implementation across central, extreme, and subnormal
probabilities. The focused suites passed 55 tests, and all four archived
assessments again reproduced byte for byte.
Fresh wheel installs on CPython 3.11–3.15 and a CPython 3.12 source
install each ran 26 Python guide examples, exercised both paired KS
calculation paths, checked the small positive binomial tail, and
reproduced the four assessments. The wheel and source archive each
reproduced across clean builds.
[Verified native-tail revision](https://github.com/strmt7/TextForensics/commit/c4f348df85b8b01a9840592373fe3058cc9c55ea)

The calibration guide also gives six fixed-size planning examples for
nonzero human false-positive rates. Each uses the production test's
per-criterion significance level and an 80% lower bound for every
prespecified slice to clear the FPR check. A high-precision binomial
calculation independently verified the accepted count and minimal sample
size in each row. Recall and decision coverage require their own power
analysis. [Planning examples](CALIBRATION.md#planning-for-nonzero-false-positives)

1. For each package export, read the implementation and its accepted
   inputs, errors, and effects. Start with report building, analysis,
   calibration, case replay, and evidence registry access. Follow the
   contributor guide's `Args`, `Returns`, `Yields`, and `Raises` format.
2. Compare the public docs with installed help, request models, and
   the actual Python signatures. Run snippets against a clean wheel
   with small input fixtures. Update example paths, output formats, and
   evidence scope whenever the current commands or contracts differ.
3. Review private helpers and stateful methods for input assumptions,
   mutation of caller data, bytes written, and failure recovery. Record
   information their callers need at the relevant function.
4. Keep dated research, benchmark observations, and audit records tied
   to the revisions that produced them. Use the operator guide for the
   current procedure and retain archived evidence for replay.
5. Check every moved docstring against the implementation and re-anchor
   affected mutation records. Build Sphinx with warnings enabled, run
   the documented examples, and distinguish reviewed APIs from the
   remaining inventory in the handoff.

## Verification steps for subsequent changes

1. Confirm that the working tree and remote head are the intended base.
   Keep development on `main` in one thread. Record the exact command,
   interpreter, version and commit with results.
2. Reproduce each bug with synthetic or permitted input. Update the focused
   tests, then run the affected files and compare historical fixtures.
   Revalidate mutation proofs by operator and occurrence after source edits.
   The baseline inventory test reports each changed module's position count
   and digest. Refresh the tuple after reviewing the coordinates against
   source and passing the live proof checks. The digest covers the sorted
   unique `[line, column]` pairs as compact ASCII JSON.
   Run `EquivalentBaselineTests::test_runtime_entries` before the full
   suite after moving a dispatcher. It checks the occurrence and function
   inventories separately from the coordinates.
3. Run the full suite with temporary outputs outside the repository.
   Check every packaged schema and build the docs with warnings treated as
   errors. Retain test counts and explain skips. If the CI workflow changes,
   revalidate the compatibility claim and update its recorded digest.
4. Build local distributions with pinned tools. Test clean installs and the
   normal entry points. Verify reproducibility at both the default epoch
   and epoch zero when packaging inputs change.
   The routine reproduction command discards each source checkout after
   its build. Use `--keep` to retain the inputs for inspection.
5. Push only the verified commit to `main`, confirm its exact SHA on GitHub,
   and read the verdicts of the workflows it triggered. For performance,
   check matched workload count and remeasure both revisions on the same
   runner when a timing exceeds the limit. To repeat a mutation diff
   against a known earlier revision, run the Mutation Testing workflow
   on `main` with `mode=diff` and its full `base-sha`.

Activate the project environment before running the verification commands.
The CLI subprocess tests resolve `textforensics` from that environment's
`PATH`.

```bash
git status --short
git rev-parse HEAD
git ls-remote --exit-code origin refs/heads/main
mkdir -p ../.textforensics-verification
verification_dir="$(mktemp -d "$(cd ../.textforensics-verification && pwd)/run.XXXXXX")"
export TMPDIR="$verification_dir/tmp"
mkdir "$TMPDIR"
PYTHONDONTWRITEBYTECODE=1 PYTHONPATH="$PWD/src" \
  python -m pytest tests/ -q -p no:cacheprovider --basetemp="$verification_dir/pytest"
python scripts/validate_schemas.py
sphinx-build -W -b html docs "$verification_dir/docs"
python scripts/check_reproducibility.py --outdir "$verification_dir/repro"
gh run list --repo strmt7/TextForensics --commit "$(git rev-parse HEAD)"
```

The pinned environments, commands and evidence conventions are in the
[quality gates](QUALITY_GATES.md) and [operations guide](OPERATIONS.md).
The owner decides when the release scope, qualified scientific evidence and
publication prerequisites are sufficient. The first signed release is the
prerequisite for a green Sigstore verification job.
