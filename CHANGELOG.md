# Changelog

All notable user-visible changes are documented here.

The project is pre-1.0. Public schemas and detector/calibration semantics are treated as contracts and should still be versioned deliberately.

## [Unreleased]

### Added

- CPU research runners and aggregate results for document detection,
  external transfer, sentence localization, precision and a pretrained
  classifier comparison. The guide includes reproduction commands and
  independent qualification planning. [Detection research](docs/DETECTION_POWER_RESEARCH.md)

- Node-native frontend coverage and expanded browser interaction
  regressions exercise evidence rendering, history, reports, comparison,
  request errors, and cancellation without adding runtime dependencies.

- A CPU-only synthetic audit-denominator comparison reproduces a pinned
  AITextJury evaluation row and TextForensics native assessment outcomes
  without installing a comparator dependency into the core.

- An opt-in subprocess-inclusive branch and statement coverage configuration
  retains the ordinary coverage scope while measuring Python CLI integration runs.

- A read-only developer planner for documentation-only mutation coordinate
  and fingerprint changes, with executable-change refusal and proof review.

- `drift corpus-check` verifies a frozen probe manifest, text file, and
  holdback labels before scoring. It reports the verified corpus
  fingerprint without opening a detector or writing a run.
- `provenance report` combines saved Git and DOCX revision exports in a
  portable document. Named `process-provenance` validation checks the
  embedded exports and their deterministic JSON digests.
- `provenance docx-revisions` and the Python API inventory retained
  tracked changes in a local DOCX document's main part. The
  `docx-revisions` schema records file and part digests alongside
  declared markup metadata, without retaining editor names or text.
- `provenance git-history` and the Python API record file changes and
  stored content digests from a local Git checkout. The schema catalog
  includes the `git-file-history` report.
- The schema catalog includes `threshold-selection` and
  `evaluation-result` for v2 threshold artifacts. Validation checks
  operating-point declarations, counts, nullable rates, and held-out
  metadata.
- `evaluate-threshold EVAL --selection RESULT --fit-dataset FIT` writes
  a v2 held-out evaluation after reproducing the selected cutoff and
  verifying that the original fit and evaluation files are disjoint.
- `verify --calibration RESULT --threshold-fit FIT` reproduces v2
  threshold selection from the original fit data. Combine it with
  held-out threshold replay to check the scorer, fit fingerprint, and
  cutoff shared by both records.
- `verify --benchmark RESULT --threshold-split FIT EVAL` replays v2
  held-out threshold evaluations using the original datasets and built-in
  scorer. It checks split fingerprints, sample and source-group separation,
  the operating point, and the recorded measurements.
- `benchmark-native` measures categorical outcomes and decision coverage
  for human and AI examples. The verifier checks the rates, denominators
  and Wilson intervals from the stored counts.
- `check --source-groups` and the MCP tool `prove_disjointness` return
  the grouped split proof used in held-out evaluation.
- The Python API provides a paired KS diagnostic for matched scores
  and declared source groups. It reports exact or seeded sampled
  randomization results under the supplied exchangeability design.
- The local probe corpus builder supports an opt-in v2 manifest that
  binds known source-document groups and explicit unknowns to the
  corpus fingerprint. V2 records the source input digests and can
  require expected dataset viewer revisions. `drift run` verifies
  both manifest versions.
- `drift corpus-audit` summarizes source-group coverage, group sizes,
  and slice overlap from a frozen manifest.
- `drift paired-compare` joins saved probe scores by item ID and reports
  source-group paired diagnostics for selected slices. The
  `schema validate --type paired-probe-diagnostic` command checks
  the report structure, counts, assignment settings, and probabilities.
- `drift paired-verify` replays a saved diagnostic from its recorded
  manifest, run files, and comparison settings.
- `verify-native-assessment` checks a saved operating-point assessment
  against its original paired benchmark and split using the recorded targets,
  error allowance, and detector replay setting.
- `verify-native-assessment --study-plan` checks those settings and input
  identities against a predeclared plan before replay.
- `assess-native --study-plan` and the Python API apply the plan's policy
  directly after checking that its identities match the paired benchmark.
- `schema validate --type native-study-plan` checks a plan's fields and
  settings before the benchmark or assessment is available.
- `verify-native-study-family` reconciles replayed assessments with the
  complete registered slice list and reports every slice's outcome.
- `prepare-native-study-family` validates the planned comparison family
  and records exact file digests in a registration ready to archive.
- `benchmark-native --study-plan` applies the planned input profile and
  pairing field and checks detector and split identities before scoring.
- `benchmark-native` and `assess-native` accept `--registered-slice` to
  check the exact study plan against the family registration before use.
- `check-native-study-family` checks the complete set of registered plan
  files before any benchmark or assessment inputs are needed.
- Planned native benchmarks reject shared declared sources and identical
  normalized text across different evaluation pairs before scoring.
- `prepare-native-study-plan` writes a v1 plan from the verified split,
  local detector identity, and prespecified targets without scoring text.
- `check-native-study-feasibility` checks whether the planned pair count
  could meet all four study criteria before running a detector.
- `verify-native-assessment --evidence-record` compares a draft v2
  evidence slice with the replayed detector identity, holdout, and rates.
- Snapshot comparisons count probes observed only on one side or absent
  from both and flag coverage gaps when matched observations are stable.
- New snapshots record their human reference set. Comparisons withhold
  false-positive counts and rates when the loaded labels disagree.
- Snapshot comparisons count probability shifts only among pairs with
  matching calibration and detector context. Artifact changes remain
  visible as separate findings.
- Browser comparisons show each run's Trust Map reasons, references,
  and limitations, and flag context changes when coverage states match.
  Rich terminal reports also show dimension references and limitations.
- `schema validate --type native-operating-point-assessment` checks a saved
  report's structure, arithmetic, and decisions without opening source files.

- Local reports and cases accept an evidence registry, declared conditions,
  an assessment time and files for split and artifact checks. Replaying a
  registry-backed case uses its recorded policy and checks the holder's inputs.
- Registry-backed reports now show the cutoffs and sample counts for
  matching human false-positive measurements. A numerical registry record
  leaves the FPR of the adapter's native decision unknown.
- Reproducible package builds verify the source revision embedded in the
  wheel and source archive. Container candidates install that wheel and
  check its digest and installed revision.
- `case verify --replay-local` compares recorded observations with the
  installed built-in CPU detector. JSON and ZIP replay results report the
  input hash check, observation counts and Trust Map state check.
- `benchmark --result-version 2` includes class and decision counts.
  Undefined rates are reported as JSON `null`.
- Threshold evaluation can emit a v2 result with explicit denominators
  and the detector's operating point. The verifier accepts both versions.
- `select-threshold --result-version 2` records the fitted cutoff rule,
  tie policy and positive counts. The threshold loader accepts artifacts
  written by both `calibrate` and `select-threshold`.
- `report` and `case export` accept `--analysis-profile canonical-lf/v1`
  for consistent analysis across LF, CRLF and bare CR input. Python,
  HTTP, WebSocket and MCP report requests accept the same profile.
  Case replay applies the recorded profile.

- `scan --compact` and `report --compact` emit compact JSON for tools
  and model context. MCP tools use compact JSON text by default.
- `textforensics-mcp --text-only` sends each tool result as one compact JSON
  text block for clients that consume text content.

- Render a saved JSON report as HTML with `report --from-bundle`.
  The export keeps the original timestamp and detector evidence.
- The default drift probe corpus ships in the wheel, source archive,
  and OCI image. Drift commands run from an installed package.
- `benchmark --calibration-dataset`: the CLI can prove a calibration
  dataset disjoint from the evaluation dataset (sample + source-group
  proof) and label the run `held_out_evaluation` only when the proof
  verifies; contaminated pairs, artifact/dataset fingerprint
  mismatches, and unverifiable proofs fail closed. `schema validate
  --type` now accepts every packaged schema name.
- atomic state exports and probe-run transactions: observatory,
  model-card, codec, and probe-corpus file writes commit via
  write-temp + fsync + atomic rename, registry read-modify-write runs
  under a file lock, and a failed probe-run manifest save rolls the
  registry back, so a failed save never leaves a demotion/clearing
  whose cited run does not exist.
- `ResultCodec` applies configured migration callbacks and raises an
  error when a migration fails. `iter_encode` and `stream_encode` emit
  bounded chunks. The codec's transport formats each have a packaged
  schema and share the generic validator.
- repository-wide audit of `5ea804c3bcfeaa333ae7d346ee6400ea434e5fdb`,
  privacy-minimized evidence and review inventory, an ordered
  [unpublished release-readiness plan](docs/RELEASE_READINESS_PLAN.md), and a
  [successor handover](docs/HANDOVER.md); audit only, no fixes implemented.
- strict TFDP/1 runtime result validation;
- detector plugin-health reporting with redacted failure messages;
- qualitative `textforensics.trust-map/v2` (v3, which adds a `stale`
  state for registry-derived maps, added in U1 — see below);
- sealed, raw-text-free `textforensics.case-file/v4` artifacts
  (v3/v2/v1 still verify; v4 is the default seal since the U2
  `not_reproducible` follow-up, v3 was the default seal since U2 —
  see below);
- case export/verification CLI;
- split-aware calibration artifacts and held-out evaluation guard;
- unified environment configuration and UTF-8 input-size limits;
- API health/readiness/version/detector-health endpoints;
- current MCP v2 server support;
- host-safe ASGI/API runner;
- packaged JSON schemas;
- multi-stage non-root OCI image and Compose example;
- Linux/macOS/Windows smoke CI;
- Python 3.11–3.15 test matrix;
- wheel build/install validation;
- CodeQL, dependency-review, Dependabot and release-build workflows
  (the separate `dependency-audit.yml` workflow is removed in the
  Phase 5 pip-audit gate wave; the gate lives in `supply-chain.yml`);
- checked-in reproducible CycloneDX SBOM (`sbom/textforensics.cdx.json`,
  generated by `scripts/generate_sbom.py` from `requirements-pinned.txt`)
  with a CI staleness gate (`sbom` job in `ci.yml`);
- installation, operations, support and commercial-readiness documentation.
- pip-audit failing gate (`scripts/check_pip_audit.py` +
  `pip-audit-baseline.toml`, owned by `supply-chain.yml`): any
  pip-audit finding not matched by a per-finding baseline entry
  (package, vulnerability id, affected version, reason, review date)
  fails CI; the 12 known findings in pip 24.0 (dev-venv installer,
  not a shipped dependency) are baselined, and the pinned audit
  reports 0 findings.

### Changed

- The routine reproducibility check releases each temporary source
  checkout after its build, reducing peak scratch space use.

- Dataset split proofs use compact digests and store links only for declared
  source identifiers.
- Plain tar.gz bundles stream tar blocks into gzip to reduce peak memory
  during packaging while preserving archive bytes.
- Plain ZIP and tar.gz verification reads the archive digest in blocks
  and reuses a single archive reader for the member checks.

- HTML reports show the full input SHA-256, native score direction
  and declared range. HTML reports and the browser Trust Map show
  evidence references and limitations alongside each covered dimension.
- HTML, browser CSV and terminal reports show the stored analysis profile
  and caller-declared input conditions. CSV exports include native score
  direction and bounds.
- Drift reports show paired probe coverage and failures on both sides
  of a comparison.
- Fleiss' agreement calculation processes one text at a time, retaining
  the same statistics while reducing temporary allocations.
- Terminal reports show the consensus verdict, family counts, and warnings.
  The Trust Map renders once.
- Threshold sweeps reuse sorted scores when counting outcomes. Dataset
  overlap checks reuse fingerprints from the same content read.
- The web workspace leads with Trust Map coverage and detector observations.
  Calibrated charts appear when the analysis supplies a corresponding estimate.
- The browser uses the server comparison endpoint and offers keyboard-accessible
  history, comparison, and report downloads.
- The built-in analysis reuses scores for identical formatting variants.
  Reports count text structure directly, and feature extraction reuses
  token frequencies, avoids redundant word scans for single paragraphs,
  and streams trigrams into its frequency table.
- Wheel metadata declares an SPDX license expression and packages the
  full AGPL license text.
- audit anchors are now schema version 2 with versioned directory-hash
  framing v2 (see `docs/ANCHOR_MIGRATION.md`): the v1 framing had a
  structural preimage collision (audit C09). **Existing v1 anchors are
  invalidated** -- verification rejects them explicitly with a migration
  error instead of reporting a misleading rollback; re-export from a
  trusted state is required. Anchor verification now requires a bound
  state transition (audit C08): a copied chain or arbitrary appended
  digest no longer authorizes changed calibration/benchmark roots or
  detector versions.
- `AuditLog.append` is now a lock reload/check/advance/persist
  transaction (audit C15): stale writers serialize on the durable
  head and a failed write never advances the in-memory head.
- workspace chains validate serialized head fields against their
  entries on load (audit C16), and an explicitly requested missing
  workspace chain is reported missing/compromised instead of healthy
  (audit C17); the no-chain mode keeps its own `not_requested` status.
- Python 3.10 is no longer supported after its upstream end-of-life; CI now covers Python 3.11–3.15.
- the legacy `confidence` value is explicitly labeled an **uncalibrated diagnostic reliability heuristic**;
- the legacy Verdict Integrity grade is explicitly marked an unvalidated alpha compatibility diagnostic;
- the browser UI now leads with Trust Map evidence coverage rather than the legacy grade;
- consensus no longer averages detector-local probabilities into an ensemble probability;
- non-loopback network binding requires explicit opt-in;
- corrupted provenance ledgers cannot be appended to silently.
- the `setuptools` cap is widened from `<80` to `<85`: the `<80` cap
  forced the vulnerable 79.x line (PYSEC-2026-3447, fixed in 83.0.0;
  GHSA-xmj3-9gf7-h52w, fixed in 84.1.0), found by the pinned
  pip-audit run; the pinned audit now reports 0 findings.

### Fixed

- Dataset normalization requires real integer labels for MAGE, GhostWriter,
  and verified OpAI-Bench sentence observations. Out-of-range document ratios
  and arbitrary-size integer probe probabilities raise their documented data
  errors, without changing valid reference labels or report semantics.

- Declared input-condition names must be strings; direct Python callers
  receive the documented validation error rather than an incidental sorting
  or joining error. Language and domain conflict cues remain visible.

- Calibration, probe probability, and detector-health measurement readers
  normalize unrepresentable integer conversions to their documented
  validation errors instead of leaking incidental overflow exceptions.

- Probe run accounting rejects noninteger binary labels and alert tiers,
  and refuses to count unrecognized verdicts as completed decisions.
  Corpus manifest review checks direct Python record counts without coercion.

- Calibration curve and dataset reference readers no longer silently coerce
  Boolean, fractional or string sample counts into integers. Curve range
  endpoints and parameter mappings use the same contracts as construction.

- Semantic consistency checks preserve independently owned nested
  metadata and findings, reject malformed inputs, and validate segment
  target changes without altering valid observations or scoring rules.

- Rolling runtime metrics validate non-negative integer retention windows
  and finite, bounded percentile queries before altering retained samples.
  Zero-window retention and valid latency calculations remain unchanged.

- Consensus rejects Boolean or invalid ensemble probability inputs and
  requires a nonblank calibration identifier. Agreement statistics reject
  malformed observations and ambiguous confusion-key labels without
  changing valid agreement or abstention calculations.
- Model card JSON and Markdown exports validate against the same reader
  contract before publication, preserving the previous artifact on failure.

- Interval overlap and matching reject malformed or overlapping ranges
  before counting code points. Segment and paired-score diagnostics
  reject invalid numeric measurements and ambiguous collection types
  without changing valid scores, thresholds or randomization results.

- Localization requires positive integer group sizes across Python and MCP,
  nonnegative finite numeric anomaly cutoffs, and retains valid output bytes.
  Dataset sampling requires integer page offsets, lengths, and sample counts
  before requesting any rows.

- Rich case summaries display every recorded limitation in full, and analyzer
  tables identify diagnostic reliability separately from pattern scores.

- Legacy fit readers validate supplied rate metadata and report oversized
  cutoffs as input errors. Threshold selection and evaluation serializers
  reject nonnumeric or non-finite rates without changing valid records.

- Fixed-cutoff benchmarks and held-out evaluation reject nonnumeric and
  non-finite score inputs before scoring. The legacy fit API rejects
  Boolean target false-positive rates. Valid numeric output is unchanged.

- Dataset fingerprints preserve independent filter metadata, reject non-object
  and non-finite filter values, and finish serialization before creating
  the output directory.

- Humanization report exports retain independent nested detector output
  and review metadata when either object is edited later.
- Manifest-only corpus audits check word/character count consistency
  and the recorded base digest of each declared transformation.
- Frozen corpus metadata and JSONL readers report non-finite numeric
  values. Failed manifest serialization preserves the previous file.
- Frozen corpus manifests validate field types before fingerprinting,
  including exact integer counts, text metadata, arrays, and provenance
  objects. Corpus verification checks the creation timestamp.
- Probe runs reject unusable optional exports before scoring and report
  the saved manifest if the export fails after publication.
- Drift status reports invalid or unreadable history directories, including
  the default cache root. Probe runs check their history before scoring.
- Saved corpus statistics retain integer measurements when loaded, so
  replay preserves their precision and JSON representation.
- Corpus statistics loading names malformed document lengths and term
  frequencies instead of treating strings as collections.
- The explanation report reader identifies a wrong JSON document type
  and names malformed attribution fields and entries.
- Saving an explanation report stages the new JSON before replacing an
  existing regular file. A failed serialization or write preserves the
  saved report.
- Mixed-origin reports check all relevant segment lengths in one pass
  over the validation records. An iterator and a list of the same
  records now establish the same coverage.
- Snapshot comparisons report provider version, detector version, and
  execution mode changes for matched probes, including changes within
  otherwise identical sets of recorded values.
- Snapshot false-positive alerts use the count difference over the
  matched human sample, preserving inclusive cutoff decisions.
- Drift run manifests preserve the selected native ROC cutoff for the
  edited-AI recall diagnostic. When the no-positive point lies beyond
  the finite score scale, the manifest records a null cutoff and zero rates.
- `drift run --dry-run` prints the requested preview path when it writes
  a JSON preview. The history path appears after a saved run.
- MCP capability handlers report malformed requests as input errors
  and distinguish missing claims from ineffective registrations.
- Decision ledger loaders report malformed records by line number.
  Failed appends preserve previous decisions, and successful appends
  keep the earlier file bytes while writing the new row with LF.
- Case verification reports invalid schema identifiers and malformed
  tool metadata as structured errors for decoded and saved case records.
- Built-in feature extraction reuses sentence tokens for document-level
  word and vocabulary calculations.
- Benchmark stamping checks the recorded measurement environment before
  assigning a revision. Stamping and baseline replacement keep the previous
  file intact when publication fails.
- Historical drift status reports demotions from a supplied registry
  snapshot and identifies that snapshot by registry ID.
- Ollama model inventory refreshes replace stale entries and retain empty
  inventories for the cache interval. Model pulls yield progress as it
  arrives. A successful pull or deletion refreshes the next inventory,
  including deletion responses with no body.
- Ollama request serialization keeps caller options and context independent
  of the outgoing payload, including an explicit generation temperature.
- A detector or provider rollback starts a fresh probe baseline, including
  when a partial run records the rollback first.
  Observations retain their reported provider version and mixed versions
  stop the probe before holdback labels are loaded.
- Simultaneous clean probe runs count as one observation time for temporal
  stability. The history still includes each saved run.
- Out-of-order probe runs respect later registry decisions. A Tier-1
  alert takes precedence over a clean run at the same UTC instant.
- Probe history comparisons use strictly earlier runs from the same frozen
  corpus. Backdated runs load the history available at the assessment time.
  Detector and provider age checks use the full elapsed UTC interval.
- Probe alerts use the calculated Wilson intervals, borderline verdict flip
  rates, and paired calibration changes before display rounding. The Python
  alert evaluator validates the human false-positive ceiling.
- The API and web console explicitly disable FastAPI's native telemetry.
  Clean installations serve requests with current FastAPI versions while
  retaining TextForensics' local logging and diagnostics.
- Score-shift alerts retain precision near the statistical cutoffs. Holm
  adjustment uses unrounded KS tails, and a significant unadjusted overall
  KS result is recorded as screening evidence.
- Saved-run score shift checks that paired scores share their declared native
  direction and range. Reports retain the count of excluded pairs, and
  incompatible scores cannot produce a shift alert.
- Probe runs retain observed verdicts with unavailable native scores.
  The v2 archive represents those scores as null, and numeric-score
  runs continue to use v1. Paired diagnostics count scoreless outcomes
  as missing score pairs.
- Probe runs use one UTC clock for timestamps and calibration age. Missing
  offsets mean UTC, and invalid times produce field-specific errors.
- Saved probe run score-shift metrics compare the same scored probe IDs.
  The reported pair count and the alert floor now use the measured cohort.
- Drift reports retain finite means, medians, and pooled spread on wide
  native score scales. Unrepresentable paired changes produce an explicit
  finding while independently measured drift remains visible. The
  standardized mean difference now uses the calculated score spread
  before rounding the distribution fields.
- The drift observatory validates sample floors and numeric cutoffs before
  reading the probe corpus. Reports retain the applied cutoffs, and a zero
  cutoff requires an observed change.
- Case validation references share an assessment time and retain the recorded
  slice identifier for native false-positive measurements. Case limitations
  identify the measured slice and its record's effective status.
- Out-of-range UTC timestamps in archived v2 assessments produce a replay
  diagnostic. Validation record freshness handles unusable assessment times
  with the existing stale status.
- Direct Trust Map v2 and detector coverage calls validate evidence settings
  before using observations. Predictions in one batch share an assessment
  time. Both registries interpret naive Python datetimes as UTC even when
  their timezone provider returns no offset.
- Direct Trust Map v3 derivation validates its explicit assessment clock.
  Replay reports an unavailable assessment time for older case files
  whose Trust Map has only a generation display label.
- Report generation validates assessment dates, age limits and
  false-positive ceilings before running detectors.
- Explicit report, Trust Map and deterministic case generation
  timestamps require an ISO-8601 datetime with a UTC offset.
- Trust Map completeness and bundle version-pair checks return
  diagnostics for malformed version, state, and coverage fields.
- Trust Map stability excludes invalid numeric verdict ratios and
  represents invalid native-score ranges as unknown. Report probes
  preserve their finite scores when the computed range overflows.
- Schema validation reports how to install or repair an unavailable
  optional validator. Schema listing and export load only the packaged
  definitions.
- `ResultCodec` rejects nonfinite values introduced by migration
  callbacks in both schema-validation modes. Malformed declared
  versions raise `VersionMigrationError` during encoding and decoding.

- Editing a dictionary returned by `ForensicBundle.to_dict()` leaves the
  original report and other exports intact.
- Local diagnostics expire old latency and event samples during idle reads.
  Request rates account for configured windows shorter than one minute.
- Updating a metric series leaves one latest-value sample in Prometheus
  output, consistent with the JSON snapshot.
- Prometheus text uses newline-terminated samples, the canonical `NaN`
  spelling, and valid unquoted label names.
- A diagnostics report uses the same operational sample for its metrics
  and indicators, removing a second blocking CPU measurement.
- Drift runs verify the corpus and holdback bytes used for scoring and
  evaluation. A mismatched digest on either read stops the run before it
  updates the history or validation registry.
- Drift alerts include calibration artifact and supported-condition changes.
  Critical probability-shift and human false-positive alerts honor the
  caller's severity label.
- JSON Lines dataset readers preserve Unicode line separators within
  text. Checkpoint repair retains complete rows while recovering a partial
  final write.
- Saved health reports and corpus statistics reject nonfinite JSON
  measurements. Failed regular-file saves preserve the previous report.
  Structured exports copy mutable metadata and counts.
- Scheduled observatory jobs resolve their local cache paths and report
  only the manifests they actually produced. Probe publication removes
  its temporary file name from history.
- Archive consistency checks select the report or case when an archive
  also contains metadata such as a dataset fingerprint.
- `CounterfactualExplainer` honors `merge_short_segments=False`. Saved
  explanations without raw segment text retain their original segment
  lengths after reopening and export.
- The validation-registry helper checks nested records consistently with
  the CLI. Result codec decoding reports invalid UTF-8 through `CodecError`.

- Drift snapshot readers reject non-object input and stores with non-list
  snapshot collections through the regular input-error path.
- Plain archive reports skip unrelated JSON metadata such as dataset
  fingerprints when locating an archived case.
- Plain bundle packing stages both output files and restores the previous
  archive if the companion manifest cannot be published. Writers for the
  same destination use a persistent lock file.
- A later pack recovers an interrupted write to the same archive and
  companion before publishing new files.
- Fitted-threshold evaluations require the scored file to match the verified
  cohort count. A lenient evaluation with skipped rows can produce diagnostic
  results when explicitly requested.
- `localize diff`, `segments` and `anomalies` reject output paths that
  resolve to an input file. A diff protects both inputs.
- Reports and benchmark tools reject output paths that resolve to an
  input. This also protects configured report evidence, both datasets in
  `check`, and the optional development dataset in `benchmark-native`.
- Drift commands reject output paths that resolve to a probe corpus,
  input snapshot, frozen corpus file or validation registry. `drift run`
  reserves `run-*.json` in its history directory for the append-only publisher.
- `drift run` records the verified source revision of the running package
  in `code_sha`, regardless of the working directory.
- Installed `drift run` can publish ordinary history without a registry.
  Applying a Tier-1 demotion requires a selected registry.
- `case export` protects its analysis inputs. `bundle pack` rejects an
  archive or companion manifest destination that overlaps the source.

- Input condition extraction v2 matches domain cues on word boundaries.
  Archived conditions retain their recorded extraction version.

- Threshold selection checks the live built-in scorer identity before reading
  the dataset. Split diagnostics reuse the source proof, handle missing and
  empty files, and allow identical files only in explicit diagnostic mode.
- CSV reports include the consensus and detector warnings and the Trust Map's
  evidence references and limitations.

- Diagnostic calibrations expose their status in detector evidence and leave
  the probability field empty. Structured calibration proofs verify both
  dataset fingerprints, row counts, and sample and group disjointness.
- Held-out threshold evaluation requires the fit fingerprint. Legacy proofs
  without a group count remain usable for sample-only diagnostics, and
  fingerprinted overlap checks flag changes to either dataset.
- Mixed-origin verdicts require validation coverage for the lengths of
  contributing segments. The Trust Map preserves the largest false-positive
  bound when evidence records reuse a slice label.
- Standalone reports include the original consensus and detector warnings.
  The browser identifies the submitted run when a draft changes, distinguishes
  repeated runs in comparison controls, and counts matching history entries
  before pagination.
- Web entry points honor configured logging. Direct ASGI startup surfaces
  invalid settings before serving requests.
- Drift comparisons without a compatible corpus or comparable detectors
  retain their diagnostic reports and report an incomplete status.
- CI builds use the installed pinned backend. Performance checks use the
  archived revision and measure it with the current runner's interpreter.

- Browser history clears canceled loading states. Comparisons use the saved
  analysis ID to exclude the current run across tab and server history.
- Held-out validation detects normalized text duplicates across source IDs.
- Held-out evaluation errors identify shared source groups when the
  samples themselves differ.
- Benchmarks and calibration checks use fingerprints of the exact input
  bytes, including original line endings, and require proof of the binding
  to label calibrated evaluation as held out.
- Rich report output shows a terminal summary. When Rich is unavailable,
  the CLI writes valid JSON and sends the warning to stderr.
- Detector health uses the same Rich and JSON fallback behavior.
- Reproducible source archives honor `SOURCE_DATE_EPOCH=0`.
- Deterministic reports reject malformed fixed timestamps before running detectors.
- Readiness checks look for critical disk shortages on every configured storage path,
  even after a warning on an earlier path.
- Interrupted CLI report, calibration, and threshold artifact saves preserve the
  previous complete file.
- Browser submissions and reopened drafts preserve leading and trailing
  whitespace. Older retained analyses are reachable from server history.
- Reopening a browser analysis preserves the submitted text and original runtime.
  Reopening a saved result keeps the history count stable. Interrupted streams
  restore the Analyze button and explain how to retry.
- Server history filters by the recorded detector family and serializes
  each new entry once. Streaming sends available observations immediately
  and builds the final report off the server's event loop.
- Report comparisons show a calibrated difference only when both
  observations identify the same detector version, model, and calibration.
- Local benchmark creation stages the pytest results before saving a
  baseline. Comparisons reject duplicate workloads, invalid timings,
  and mismatched recorded platforms.
- The reproducibility check builds both copies from one commit and
  uses the tools lockfile from that commit. `--keep` preserves the
  build directory for inspection.
- The documentation workflow renders the existing Markdown pages as
  HTML and verifies relative links.

### Security

- JSON readers bound nesting depth for API and WebSocket requests,
  MCP tool parameters, policy files, calibration artifacts, and ledgers.
- detector/plugin exceptions are redacted before inclusion in reports;
- raw submitted text remains absent from portable case artifacts by default;
- default API access logging is disabled;
- browser UI sends no-store, CSP, no-sniff, no-referrer, and permissions-policy headers;
- container runtime uses a non-root numeric UID.

### Phase 2 — Consolidation (2026-11-06)

- One CLI: the Typer-only CLI was ported into `cli.py` and deleted
  (1,251 lines); one web UI: `webapp.py` was deleted and its surface
  ported into the FastAPI `web_ui/`; one verifier entry point and one
  bundle format.
- Consensus, calibration, benchmark and observatory modules merged;
  tiny modules folded. Outcome: 68 → 46 modules, 28,804 → 28,150
  source lines (the ~35-module / ~18k-line target was not reached;
  the remaining merges would have cost features — see
  `docs/VERIFICATION.md` Phase 2).
- Real bug fix in the merge: `validate_no_contamination` never
  detected partial overlap; both sides now hash samples the same way.
- Telemetry deleted outright: `telemetry.py` (375 lines) removed,
  with the `--metrics` flag and the `[telemetry]` extra; no
  OpenTelemetry import remains in `src/`, guarded by
  `tests/test_no_telemetry.py`.
- Determinism fix: `TRUST_STATES` is an ordered tuple, so Trust Map
  coverage keys serialize in declared order across processes.
- Adversarial bright-line test proving `adversarial.py` never emits
  rewrite suggestions.
- Model-card / compliance outputs renamed to transparency notes; the
  builder no longer asserts a risk class, conformity assessment, or
  CE marking, and the licence default is the project's actual
  `AGPL-3.0-or-later`.

### Phase 3 — Uniqueness (2026-11-06 – 2026-11-07)

- U7 claim-to-evidence gate: `scripts/check_claims.py` verifies every
  claim in `docs/CLAIMS.yaml` against a measured run artifact in
  `docs/evidence/runs/` (registry `docs/evidence/registry.json`,
  deterministic `docs/evidence/report-card.md`); a claims-gate CI job
  runs it on every push. 33 claims, all evidence-linked. Packaged
  schemas grew from 5 to 7 with the run-artifact and
  evidence-registry schemas.
- Datasets wave 1: preliminary builtin-heuristic measurements for
  RAID (strided n=3000, AUROC 0.5937), MAGE (n=400, AUROC 0.5567),
  Beemo (AUROC 0.3976) and OpAI-Bench (AUROC 0.3961); MixSet is
  licence-blocked. All measurements are preliminary and no new
  performance claims were made from them.
- U1 validation-evidence registry: `textforensics.evidence-record/v1`
  + `textforensics.validation-registry/v1` with a validator-enforced
  partial cap, licence/contamination hard rejections, SHA-256
  hash-seal signatures and computed staleness; Trust Map v3
  (`textforensics.trust-map/v3`) adds the `stale` state for
  registry-derived maps. Seeded with preliminary records, all
  `partial`.
- Datasets wave 2: GhostWriter measured (474,904 rows, strided n=500,
  AUROC 0.436) and DetectRL-X measured (124,800 rows, strided
  n=400→800 rows, AUROC 0.5972, exactly 100 rows per language);
  DetectRL, M4 and M4GT-Bench are licence-blocked with refusing
  loaders (no live rows, no artifacts). A shared resumable
  stdlib-only downloader was added.
- U2 sealed replayable text-free case file: case-file v3 is the
  default seal — T1 hash seal always, T2 Ed25519/DSSE detached
  signature, T3 RFC 3161 timestamp (opt-in; free-TSA tokens are
  honestly labelled non-qualified), custody hash chain, and the
  D1–D10 process checklist. A dependency-free standalone verifier
  and sealed-bundle packing (`sealed_bundle.py`) were added; v2/v1
  case files still verify. Known gap: live-TSA interop was not
  achieved from the development VM, and no seal-time
  `not_reproducible` declaration exists yet for non-deterministic
  detectors.
- U3 drift observatory: probe-run engine with three-tier
  persistence-gated alerts and a demotion hook into the validation
  registry, `tf drift run` / `tf drift status` CLI, and a frozen
  probe corpus v1.0.0 (400 items, 8 slices × 50, disjoint from U1 by
  content hash). First live probe run (baseline): 0 alerts.
- U4 mixed-origin / co-authorship report: `tf mixed-origin` and the
  `textforensics.mixed-origin-report/v1` schema, validated at
  segment level on OpAI-Bench. Honest negative result: the builtin
  heuristic cannot separate AI from human sentences (pooled segment
  AUROC 0.4772, below chance); every segment claim stays
  `partial`/`unknown` and no cell meets the `supported` bar.
- Packaged schemas grew to 12; worst-slice human false-positive rate
  remains **unknown** (see `docs/evidence/report-card.md`).

### Phase 4 — Dependabot recovery (2026-11-07)

- All 10 Dependabot PRs #25–#34 closed unmerged by the 2026-11-06
  history rewrite were recovered onto main: #34 pytest-cov `<8`,
  #25 attest-build-provenance v1→v4, #29 build-push-action v6→v7,
  #27 cryptography `<43`→`<51`, #32 rich `<16`, #33 pytest `<10`,
  #26 codeql-action v4.39.3, #28 setup-buildx v4, #31
  metadata-action v6; #30 pytest-timeout was already satisfied
  (no-op).
- Two pre-existing PR-only CI defects found by the first recovered
  PR and fixed: a typo'd action SHA in the dependency-review
  workflow and a dead SARIF-conversion step (`sarif-tool` does not
  exist on PyPI) in the dependency-audit workflow.
- Node 24 sweep (PRs #40–#46) and a twine `<8` follow-up landed;
  0 open PRs and 0 surviving Dependabot branches remain.

### Phase 5 — Release gate (2026-11-07)

- Wave 1: atheris 1.0.11 → 3.x (`atheris>=3.0,<4`), so the pinned
  requirements install is green; Mutation wiring rewritten for
  cosmic-ray 8.x and proven live (proof push: 200 work items, 77
  killed, 123 survived, job failing by design on survivors);
  CodeQL concurrency made per-PR. Fuzz follow-ups: a latent
  `instrument_func` bug fixed, `-runs=0` honoured, and the fuzz
  timeout design fixed (Regression 60 min, Extended 120 min).
- Wave 2: equivalent-mutant baseline (73 entries) and 26
  Trust-mutation kill tests; proof run 200 total, 127 killed / 73
  surviving, 0 unexplained survivors (69 annotation `BitOr`
  mutants, never evaluated at runtime, plus 4 proven-equivalent).
  The gate still fails on unexplained survivors and on stale
  baselines.
- Wave 3: downloader urllib tuning (split connect/stall timeouts,
  jittered capped back-off, Content-Length truncation check) plus a
  curl fallback for stalled downloads; stall-server tests and a
  weekly prefix-probe workflow. Live evidence: the full 879 MB
  DetectRL-X download via the shipped loader verified
  (878,631,989 bytes, SHA-256 match).
- Wave 4: all 13 latent defects from the release-gate register
  fixed, including the High-severity pair #1+#8 — the policy floor
  is now fail-closed (a corrupt policy state file or a wrong-length
  key file is an error, not a silent reset to 0) — plus the
  `disable` flag being ignored and ledger streaming fixes. 70 new
  kill tests, 82 baseline entries, and a new `unobservable-value`
  baseline kind; mutation proof runs exit 0 at budget 200.

## [0.1.0]

Initial alpha foundation:
- dependency-free heuristic baseline;
- local CLI/browser UI;
- TFDP detector protocol;
- forensic bundle;
- MCP/API scaffolding;
- provenance ledger;
- benchmark/calibration scaffolding.
