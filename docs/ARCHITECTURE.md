# Architecture — TextForensics

> Living document. Last major update: 2026-12-02.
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

At `35e27f6`, the package's module- and class-scope import graph is acyclic
and has 180 distinct internal edges, counting conditional imports. Adding
imports inside functions gives 227 edges and one mutually reachable group of 11
modules spanning analysis input, benchmarking, calibration, cases,
detectors, the ledger, policy, schemas, trust, validation and verification.

At `9ca94b8`, the source census covered 398 Python files and 273,059
lines. The module- and class-scope import graph has 184 internal edges
and is acyclic. The sentence boundary module supplies ranges to the
mixed-origin report and the standalone inspection command.
[Boundary map code revision](https://github.com/strmt7/TextForensics/commit/9ca94b8b5e58a25175b52a60a58fa518b44fb870)
The CLI parser (896 lines), web app factory (804) and CLI dispatcher
(577) are substantial user-facing entry points. Keep command inputs,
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
| Reports and evidence | `build_forensic_bundle` already receives detectors, conditions and a registry. Treat the assessment date, exact evidence provenance, and operating point as explicit report inputs that can be replayed. Keep the primary and independent applicability computations testable. [Handoff on evidence context](CPU_RELEASE_HANDOFF.md#3-share-a-verified-evidence-context-across-report-interfaces) |
| Input conditions | Extraction version 2 guards lexical cues with Unicode word boundaries. Replay loads the archived condition fields and extraction version. The next fixtures cover Unicode sentence segmentation and jointly applicable language, length, genre and editing conditions. [Condition extraction](../src/textforensics/conditions.py) |
| Cases and replay | `canonical-lf/v1` aligns analysis input across transports. JSON and ZIP share detector resolution and evidence replay. V3 Trust Maps bind their registry, assessed detector, false-positive ceiling and optional normalized probe summary. The replay result identifies which observations and states were compared. [Case replay](OPERATIONS.md#case-replay) |
| Browser and transports | The browser app owns local session and history memory. A multi-instance deployment needs explicit state ownership. Keep report assembly and observation reuse in the core. Exercise the same fixture through CLI, HTTP, MCP and streaming, then measure compatibility and latency. [Browser workspace](INSTALLATION.md#using-the-browser-workspace) |
| Drift and availability | Keep per-detector paired coverage visible. Use a short scheduled probe path for routine checks and retain full longitudinal data for qualification. Measure runtime and comparability under the installed wheel and container. [Observatory](OBSERVATORY.md) |
| Release engineering | Keep installed artifact checks, proof revalidation and independent builds together. Evaluate the current handoff on the exact candidate before the owner makes a publication decision. [Quality gates](QUALITY_GATES.md) · [Release procedure](RELEASE.md) |

During further refactoring, extract pieces of the large CLI dispatch and
browser app factory by operation. Preserve their current entry points and
error contracts. Start with command- and transport-level parity tests,
follow with an installed smoke run, and compare the affected workloads on
the same runner. The standalone verifier has an independent implementation
and a dedicated compatibility test surface.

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

```
┌─────────────────────────────────────────────────────────────────────────┐
│  TextForensics                                                         │
│                                                                         │
│  ┌──────────┐  ┌───────────┐  ┌───────────┐  ┌──────────┐             │
│  │ Detectors │  │ Analyzers │  │  Trust    │  │Consensus │             │
│  │ (TFDP/2)  │  │ (Feature  │  │  Map      │  │(Family-  │             │
│  │           │  │  extract) │  │           │  │ balanced)│             │
│  └─────┬─────┘  └─────┬─────┘  └─────┬─────┘  └─────┬─────┘             │
│        │              │              │              │                   │
│  ┌─────▼──────────────▼──┐  ┌───────▼──────────────▼───────┐          │
│  │    Forensic Engine    │  │     Report Builder           │          │
│  │  (analyze_text,       │  │  (build_forensic_bundle)     │          │
│  │   execute_detector)   │  │                              │          │
│  └─────┬─────────────────┘  └───────┬──────────────────────┘          │
│        │                            │                                  │
│  ┌─────▼────────────────────────────▼───────────────────────────┐     │
│  │                   Forensic Bundle / Case File               │     │
│  │  (portable, raw-text-free, hash-sealed)                     │     │
│  └────────────────────────┬────────────────────────────────────┘     │
│                           │                                          │
│  ┌──────────┐  ┌──────────▼──────┐  ┌─────────────┐                 │
│  │Provenance│  │ Drift           │  │  Calibration│                 │
│  │ Ledger   │  │ Observatory     │  │  Registry   │                 │
│  └──────────┘  └─────────────────┘  └─────────────┘                 │
│                                                                         │
│  ┌─────────────────────────────────────────────────────────────────┐  │
│  │  Integration Layer: CLI │ API (FastAPI) │ MCP │ Browser UI     │  │
│  └─────────────────────────────────────────────────────────────────┘  │
└─────────────────────────────────────────────────────────────────────────┘
```

### 1.1 Detectors (`src/textforensics/detectors.py`)

The **TFDP/2 (TextForensics Detector Protocol v2)** defines a strict contract between the core and any detector adapter. TFDP/1 predictions remain accepted and are normalized to TFDP/2 (see `SPEC.md`).

**Key types:**
- `DetectorPrediction` — the canonical output. Contains raw/native score, verdict (`ai_like`, `human_like`, `abstain`), optional `calibrated_ai_probability` (only with `calibration_id`), detector identity, supported languages, minimum words, evidence, and warnings.
- `DetectorFailure` — structured failure record. Raw exception text is stripped to prevent source-text leakage.
- `DetectorContractError` — raised when an adapter violates the protocol.
- `Detector` (Protocol) — requires `detector_id`, `detector_version`, `detector_family`, and `detect(text) -> DetectorPrediction`.
- `DetectorRegistry` — discovered builtins + plugins via `textforensics.detectors` entry point group.

**Built-in detector:**
- `BuiltinHeuristicDetector` (`textforensics/builtin-heuristic`, family: `stylometric-heuristic`) — zero-dependency stylometric/structural baseline. Uses the internal `analyze_text` engine. Minimum 80 words, English only. Reliability is an uncalibrated diagnostic.

**Validation chain on every prediction:**
1. Schema version check
2. Required identity fields
3. Score finiteness
4. Verdict in allowed set
5. Calibrated probability ↔ calibration_id co-dependency
6. Source-text echo prevention (forbidden evidence key names, content-length checks)

### 1.2 Analyzers & Feature Extraction (`src/textforensics/analyzers.py`, `features.py`)

**Feature extraction** (`features.py`):
- `extract_features(text) -> dict` — word count, sentence count, paragraph count, punctuation ratio, lexical diversity, and other structural metrics.

**Built-in analyzers** (`analyzers.py`):
- Run against the feature vector from `extract_features`.
- Each analyzer returns `AnalyzerResult` with `name`, `score`, and `reliability`.
- The engine combines these into a weighted aggregate score and measures inter-analyzer disagreement.

### 1.3 Trust Map (`src/textforensics/trust.py`)

Evaluates whether a given input falls within validated operating conditions.

**Dimensions (8 total):**
| Dimension | What it measures |
|---|---|
| `language` | Language coverage of detectors vs. input |
| `text_length` | Word count vs. each detector's `min_words` |
| `domain_genre` | Domain/genre match against benchmark evidence |
| `editing_revision` | Robustness to paraphrase/editing regimes |
| `human_false_positive_evidence` | Nearest-slice held-out human FPR |
| `detector_diversity` | Methodological family diversity of observations |
| `benign_stability` | Verdict consistency under harmless normalization |
| `temporal_version_stability` | Longitudinal provider/detector version stability |

**States:** `supported`, `partial`, `unknown`, `out_of_scope`

**Overall assessment:**
- `strong` — all dimensions at least `supported` or `partial`, no `unknown`
- `mixed` — some `unknown` or `partial` dimensions present
- `insufficient` — any `out_of_scope` or ≥ 3 `unknown` dimensions

**Two construction paths:**
- `build_trust_map(predictions, word_count, robustness, failure_count)` — from live detector observations
- `trust_map_from_capability_ledger(ledger)` — from registered capability claims

### 1.4 Consensus (`src/textforensics/consensus.py`)

Family-balanced categorical consensus that does **not** fuse probabilities.

**Process:**
1. Group predictions by `detector_family`
2. Within each family, compute majority verdict (abstain if all abstained or tied)
3. Across families, compute majority vote → `ai_like`, `human_like`, or `abstain`
4. Family agreement = fraction of voting families in majority
5. A top-level calibrated probability is only emitted when `ensemble_probability` and `ensemble_calibration_id` are provided together

**Key invariants:**
- Detector-local calibrated probabilities are never averaged
- Fewer than 2 voting families → `abstain`
- Equal AI/human families → `abstain`

### 1.5 Calibration (`src/textforensics/calibration.py`, `benchmark.py`)

**Separation of concerns:**
- `select_threshold(calibration_path, target_fpr)` — selects threshold on calibration data only
- `evaluate_threshold` applies a fixed cutoff. A held-out result requires a matching fit
  fingerprint, a verified sample-and-group proof, and a score for every evaluation row.
- `prove_disjointness(cal_path, test_path)` measures sample and source-group overlap
- `run_calibration_evaluation(cal_path, eval_path, target_fpr)` — full pipeline with contamination check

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
(`sealed_bundle.py`) is the MPL-conformant transport. The result codec
speaks the current version for each format (case-file v3,
forensic-bundle and detector-result v2, trust-map v2 with v3
accepted); legacy v1 artifacts still decode, keeping their v1 label.

### 1.8 Drift Observatory (`src/textforensics/observatory.py`)

Longitudinal detector reliability tracking:
- `DriftObservatory` loads a probe corpus (`textforensics.drift-corpus/v1`)
- `take_snapshot()` runs all detectors against the probe corpus
- `compare_snapshots(baseline, current)` produces a per-detector drift report
- Metrics: score distribution shift, verdict flips, threshold changes, calibration drift, human-slice FPR, provider metadata changes, supported regime changes

### 1.9 Capability Ledger (`src/textforensics/policy.py`)

Mechanical claim gating for detector capabilities:
- Three evidence tiers: `READABLE`, `TOOL_BACKED`, `VALIDATED`
- Four evidence labels: `REPORTED`, `CALCULATED`, `PROPOSED`, `EXECUTED`
- `CapabilityLedger` stores claims per detector, with expiration dates
- `validate_claim(claim)` enforces: every claim needs evidence; VALIDATED needs EXECUTED label
- `ledger_to_trust_dimension(ledger, detector_id, prefix)` maps claims to Trust Map dimensions

### 1.10 Report Builder (`src/textforensics/report.py`)

`build_forensic_bundle(text)` orchestrates the full pipeline:
1. Discover detectors (or use provided list)
2. Execute each detector → collect `DetectorPrediction` or `DetectorFailure`
3. Run benign-variant robustness probes for each successful detector
4. Build consensus via `family_balanced_consensus`
5. Build Trust Map via `build_trust_map`
6. Compute legacy `VerdictIntegrity` (deprecated heuristic)
7. Assemble `ForensicBundle` with hash, metadata, limitations

Detector IDs identify one base observation per report. The builder checks
uniqueness before calling explicit adapters. The streaming route supplies
its existing successes and failures to the same builder, which rejects a
second outcome for the same detector ID before running robustness probes.
Robustness probes remain separate measurements.

---

## 2. Data Flow

### 2.1 Primary Analysis Flow

```
User Input (text)
       │
       ▼
┌──────────────────┐
│  Emergency Stop  │── stopped? ──▶ abort
└──────┬───────────┘
       │
       ▼
┌──────────────────┐
│  extract_features│ → word_count, sentence_count, punctuation_ratio, ...
└──────┬───────────┘
       │
       ▼
┌──────────────────┐     ┌───────────────────┐
│ run_builtin_     │     │  BuiltinHeuristic │
│ analyzers()      │────▶│  Detector         │
│ (feature vector) │     │  .detect(text)    │
└──────┬───────────┘     └────────┬──────────┘
       │                          │
       ▼                          ▼
┌─────────────────────────────────────────────┐
│         Detector Registry                   │
│  (builtins + plugins via entry points)      │
│                                             │
│  For each detector: execute_detector()      │
│    ├── validate_prediction()                │
│    ├── _validate_no_source_echo()          │
│    └── wrap failures as DetectorFailure     │
└──────┬──────────────────────────────────────┘
       │
       ▼
┌──────────────────┐  ┌──────────────────┐
│ Benign Stability │  │  Robustness       │
│ Probes           │  │  (per detector)   │
│ (whitespace,     │  │  verdict_stability│
│  punctuation,    │  │  native_score_    │
│  markup)         │  │  range            │
└──────┬───────────┘  └────────┬─────────┘
       │                       │
       ▼                       ▼
┌─────────────────────────────────────────────┐
│          Report Assembly                    │
│                                             │
│  1. family_balanced_consensus(predictions)  │
│  2. build_trust_map(predictions,            │
│       word_count, robustness, failures)     │
│  3. _integrity(predictions, word_count,     │
│       robustness) ← legacy heuristic        │
│  4. ForensicBundle assembled                │
└────────────────────────┬────────────────────┘
                         │
                         ▼
┌─────────────────────────────────────────────┐
│              Output Layer                   │
│                                             │
│  • CLI (JSON/JSONL/rich text)               │
│  • API (FastAPI JSON response)              │
│  • MCP (structured tool response)           │
│  • Browser UI (HTML report)                 │
│  • Case file (sealed, portable JSON)        │
└─────────────────────────────────────────────┘
```

### 2.2 Calibration Flow

```
┌──────────────┐     ┌────────────────┐     ┌──────────────┐
│ Calibration  │     │   Held-out     │     │  Production  │
│   Dataset    │     │   Test Set     │     │   Text       │
│ (labeled,    │     │  (disjoint,    │     │              │
│  not used    │     │   labeled)     │     │              │
│  for eval)   │     │                │     │              │
└──────┬───────┘     └───────┬────────┘     └──────┬───────┘
       │                     │                      │
       ▼                     │                      │
  select_threshold()         │                      │
  → returns threshold        │                      │
  → writes artifact          │                      │
       │                     │                      │
       │              evaluate_threshold()          │
       │              → contamination check         │
       │              → metrics (FPR, TPR,         │
       │                AUPRC, Brier, etc.)        │
       │                     │                      │
       │                     ▼                      │
       │              Threshold applied             │
       │              to prediction                 │
       │                     │                      │
       │                     ▼                      │
       │              calibrated_ai_probability     │
       │              + calibration_id              │
       │                     │                      │
       │                     ▼                      │
       │              DetectorPrediction            │
       │                     │                      │
       └─────────────────────┼──────────────────────┘
                             │
                             ▼
                    Trust Map + Consensus
```

---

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

```
  ┌──────────────────┐
  │ Calibration Data │
  │ (labeled set)    │
  └────────┬─────────┘
           │
  ┌────────▼───────────────────────┐
  │  select_threshold()            │
  │  → finds threshold at target   │
  │    FPR on calibration data     │
  │  → returns ThresholdSelection  │
  │    Result with hash provenance │
  └────────┬───────────────────────┘
           │
  ┌────────▼───────────────────────┐
  │  write artifact                │
  │  create_threshold_selection_artifact() │
  │  → JSON with schema, hash,     │
  │    dataset hash, method        │
  └────────┬───────────────────────┘
           │
  ┌────────▼───────────────────────┐
  │  prove_disjointness()          │
  │  → fit and evaluation digests  │
  │  → sample and source overlap   │
  └────────┬───────────────────────┘
           │
  ┌────────▼───────────────────────┐
  │  evaluate_threshold()          │
  │  → evaluation metrics          │
  │  → held-out or diagnostic mode  │
  └────────┬───────────────────────┘
           │
  ┌────────▼───────────────────────┐
  │  Applied to predictions        │
  │  → calibrated_ai_probability   │
  │  → calibration_id              │
  └────────────────────────────────┘
```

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

Single CLI implementation (argparse, zero extra dependencies). It owns the
`scan`, `report`, `case`, `bundle` (including `check`), `capability`
(including `policy`), `drift`, `verify`, `detectors`, `schema`, `serve`,
`web`, `web-fastapi`, `emergency`, `build-info`, and audit-anchor commands.
The former second CLI (`typer_cli.py`, Typer-based) was deleted in Phase 2;
its only unique commands (`capability policy`, `bundle check`) and its
`--text` input flag were ported into `cli.py`, and the `--typer` delegation
flag and `TEXTFORENSICS_CLI` environment switch were removed.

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

Model Context Protocol integration for AI tooling:
- Exposes analysis as MCP tools for LLM agents
- Tools return compact JSON text with the schema for each operation
- A standard launch includes the SDK's structured result field. Launch with
  `--text-only` when the client consumes tool text blocks.
- Same privacy guarantees as other interfaces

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

```python
from textforensics import analyze_text, build_forensic_bundle, verify_case_file

# Direct analysis
result = analyze_text("The text to analyze...")

# Full forensic bundle
bundle = build_forensic_bundle("The text to analyze...")

# Case file verification
report = verify_case_file(case_payload)
```

---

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
| `textforensics.threshold-selection/v1` | (inline) | Calibration threshold artifact |
| `textforensics.evaluation-result/v1` and `/v2` | (inline) | Threshold evaluation with optional explicit rates and operating point |
| `textforensics.benchmark-result/v1` and `/v2` | (inline) | Benchmark metrics with optional explicit rates |
| `textforensics.capability-ledger/v1` | (inline) | Capability claims registry |
| `textforensics-ledger/v1` | (inline) | Provenance ledger record |

All schemas are versioned with `/vN` suffixes. Changes to field meaning require version bump.
