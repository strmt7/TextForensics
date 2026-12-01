# CPU release status and implementation handoff

The CPU continuation improved the detector evidence pipeline, reports, browser
workspace, command interfaces, and release engineering. Treat this document as
the current implementation handoff. The staged roadmap and the earlier audit
retain the rationale and evidence for decisions made before this continuation.
[Implementation plan](IMPLEMENTATION_PLAN.md) · [Earlier work plan](REMAINING_WORK_PLAN.md)

Development proceeds in one thread directly on `main`. The repository owner
will run GPU qualification and make the release decision. The evidence report
card currently records **unknown** as the worst-slice human false-positive rate.
The working package and its regression tests establish software behavior.
Detector performance claims require qualified, held-out scientific evidence.
[Evidence report card](evidence/report-card.md)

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
  is cached for the rest of the run. Permanent errors and exhausted retries
  still fail the closure check.
  [Lockfile tests](../tests/test_generate_hashed_lock.py)

## Remaining decisions and recommended order

Work through the following items in order when there is a verified baseline.
Conditions, detector identity, and file fingerprints underpin evidence
eligibility. Update the writers, readers, and independent checks together
whenever a public result gains a version.

### 1. Version the benchmark metric and operating-point contracts

**Current gap.** A one-class evaluation can encode a zero for a rate with no
denominator. For instance, an AI-only test has no human false-positive
observations. The threshold solvers can also choose different cutoffs when
multiple candidates tie on recall. The historical report shape and both
solvers have consumers.

1. Collect small fixtures for both classes, human-only, AI-only, all
   abstentions, ties, exact boundary scores and both native directions.
   Derive expected confusion counts by hand before changing the solver.
2. Define a versioned result that carries confusion counts, class and decision
   denominators, and an explicit unavailable value for undefined rates.
   Keep historical readers able to verify the arithmetic of their own format.
3. Document the tie policy, then implement one threshold-selection routine for
   both commands if the policy matches. Retain the named policy and native
   direction with each new artifact. Each stored artifact should identify
   the scorer and the exact fit and evaluation inputs used.
4. Use the main result contract in benchmark exports and the independent
   verifier. Preserve their separate calculation implementations so one
   arithmetic mistake cannot make both sides agree.
5. Test a disjoint AI-only evaluation. Its human FPR must read as unavailable,
   and evidence eligibility must remain incomplete where human measurements
   or sample-count requirements are missing.

Start with [benchmark metrics](../src/textforensics/benchmark.py),
[threshold evaluation](../src/textforensics/calibration.py), and the
[independent verifier](../src/textforensics/verify.py).

### 2. Version the analyzed text representation and replay outcome

**Current gap.** A report hash uses canonical LF. Some detectors still receive
the original Python text. A string containing two bare carriage returns can
share a digest with its LF counterpart and produce a different paragraph count
or score. Older report and case artifacts may depend on the historical
processing sequence. Some replay summaries also treat the absence of a
detector check as a successful set of supplied checks.

1. Build a reference matrix for original strings, CLI files and stdin, HTTP
   submissions, streamed browser results and MCP. Use LF, CRLF, bare CR,
   combining characters and multilingual paragraph boundaries. Record
   the logical digest and each observed detector input and output.
2. Define an explicit analysis-input profile for new runs. Apply normalization
   once before any detector, condition extraction or robustness computation.
   Ensure browser streaming passes observations from that same profile to
   the report builder.
3. Store the profile with new results. Preserve the current digest contract
   and use legacy processing for replay of an older record. Compare
   version-matched detector observations using their own native semantics.
4. Report separate outcomes for artifact readability, input hash equality,
   detector checks performed, and Trust Map checks performed. Use inconclusive
   when a requested replay cannot run. Validate the compatibility of any
   public result-status change before updating CLI or MCP consumers.
5. Add parity fixtures and old-artifact replay fixtures. Include identical
   logical inputs from different transports and adverse controls with
   multiple source records or missing replay inputs.

Check [input hashing](../src/textforensics/ledger.py),
[report construction](../src/textforensics/report.py), and
[case replay](../src/textforensics/casefile.py).

### 3. Share a verified evidence context across report interfaces

**Current gap.** The Python report builder accepts evidence inputs. Standard
CLI, HTTP, browser and MCP reports typically operate without supplied evidence.
Replaying a Trust Map also needs the original applicable records, policy,
and reference time. An archived source record may qualify under a different
operating point or editing regime.

1. Define a shared typed report input that carries declared conditions,
   per-record evaluation proofs, verified artifact references, applicability
   policy and an assessment time.
2. Require both dataset roles, hashes, row counts and a full group check for
   current evidence. Make incomplete legacy records readable and retain their
   recorded historical status for inspection.
3. Match the joint input regime, detector version, native direction and exact
   operating point before a record can support a Trust Map dimension. Include
   source-document grouping and explicit scope for document and segment
   evidence. Keep conflicting evidence references visible.
4. Treat assessment time as a reproducible input. Test expiration, future
   evidence and repeated evaluation on the same archived context. Record
   the evidence actually used so replay can rederive the result.
5. Wire CLI, HTTP and MCP options through the common builder. Run a case
   containing matching evidence, a mismatched threshold, an inapplicable
   editing regime, and a missing proof through every supported transport.

See [evidence eligibility](../src/textforensics/evidence.py) and
[validation context](../src/textforensics/validation.py).

### 4. Qualify detector behavior and applicability

1. Record the current built-in adapter baseline and declared language and
   length bounds. Use CPU fixtures at either side of the minimum length and
   for declared and undeclared languages. Record the native verdict, score,
   and Trust Map state for each.
2. Version any change to native verdict eligibility. Record the new
   applicability contract and preserve old native observations on replay.
   Requalify evidence for the new adapter version before promotion.
3. Improve condition fixtures for Unicode sentence starts and short
   domain markers. Require real token boundaries for inferred markers such
   as salutations. For localized anomalies, record the chunk count and
   reference distribution. The current population z-score cannot reach
   the default cutoff of 2.0 with four chunks.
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

The [implementation roadmap](IMPLEMENTATION_PLAN.md#p2-detector-families)
describes the family order. The [evidence report card](evidence/report-card.md)
records the current gaps in qualified sample counts and confidence intervals.

### 5. Use one verified installed artifact in the release inputs

1. Build the wheel and source archive from the exact intended Git revision
   using pinned tools and a documented POSIX umask, source epoch and hash
   seed. Use a fresh output directory per verification run.
2. Compare repeated outputs and inspect archive metadata when bytes differ.
   Record artifact SHA-256, member modes, ownership and build-tool versions.
   Retain the successful inputs and outcomes together.
3. Design the image build to consume the matching verified wheel or to
   embed independently verified source identity at build time. Check
   `build-info --verify` inside the installed candidate image. Test a
   mismatched package deliberately using an isolated local fixture.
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
| P9 process provenance | Inventory the provenance already stored with ledgers and bundles. Add an importer only for a format with verifiable revision data and document the time and identity claims it can support. |
| P10 writing review | Continue clarity, specificity, voice, and semantic fidelity diagnostics. Keep their outputs separate from authorship inference and detector outcomes. |
| Corpus evidence | The owner decides which licensed data and registrations apply. Save the dataset provenance, role, split policy and sample counts before publishing a performance claim. |
| Release scope | The owner approves the version, claim scope, and publication. The staged plan assigns multivariate detector validation and broader provenance to later milestones. |

## Verification steps for subsequent changes

1. Confirm that the working tree and remote head are the intended base.
   Keep development on `main` in one thread. Record the exact command,
   interpreter, version and commit with results.
2. Reproduce each bug with synthetic or permitted input. Update the focused
   tests, then run the affected files and compare historical fixtures.
   Revalidate mutation proofs by operator and occurrence after source edits.
3. Run the full suite with temporary outputs outside the repository.
   Check all fourteen schemas and build the docs with warnings treated as
   errors. Retain test counts and explain skips. If the CI workflow changes,
   revalidate the compatibility claim and update its recorded digest.
4. Build local distributions with pinned tools. Test clean installs and the
   normal entry points. Verify reproducibility at both the default epoch
   and epoch zero when packaging inputs change.
5. Push only the verified commit to `main`, confirm its exact SHA on GitHub,
   and read the verdicts of the workflows it triggered. For performance,
   check matched workload count and remeasure both revisions on the same
   runner when a timing exceeds the limit. To repeat a mutation diff
   against a known earlier revision, run the Mutation Testing workflow
   on `main` with `mode=diff` and its full `base-sha`.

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
