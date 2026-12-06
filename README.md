# TextForensics

## AI-text detection, audited

TextForensics is a **local-first reliability and forensic layer for AI-text detectors**. It preserves what each detector actually reports, keeps score semantics explicit, exposes disagreement and failures, checks basic stability, and asks the more important question:

> **How well does the available validation evidence cover this exact text and detector configuration?**

The project is deliberately different from a single "AI percentage" and from a rewrite-until-a-detector-passes loop.

> **Status: pre-1.0 alpha.** The platform/runtime has a tested CLI, browser UI, API, MCP surface, detector protocol, Trust Map, case artifacts, packaging, and OCI deployment. The built-in detector is a transparent development baseline. **TextForensics does not yet claim parity with leading commercial AI-text detectors.** See [Commercial readiness](docs/COMMERCIAL_READINESS.md).

## Why TextForensics

AI-text detector results can vary with:
- detector/model version;
- language and genre;
- document length;
- generator/model family;
- human revision or mixed-origin writing;
- score calibration and decision threshold;
- provider/model drift over time.

TextForensics therefore keeps these evidence classes separate:

1. **Detector observations** — native scores, verdicts, versions, method families, failures.
2. **Validation evidence** — where a detector/version has actually been benchmarked.
3. **Applicability and stability** — whether that evidence covers the current input.
4. **Process provenance** — draft/history evidence, kept separate from linguistic inference.

A detector score is not automatically a probability. Agreement is not independence. Text-only evidence is not proof of authorship.

## Current capabilities

### TFDP/2 detector protocol

Detector adapters expose explicit fields for:
- detector/model identity and version;
- methodological family;
- local vs remote execution;
- native score and **score semantics**;
- verdict: `ai_like`, `human_like`, or `abstain`;
- threshold when defined;
- calibrated probability only with calibration provenance;
- declared language/length limits;
- warnings, evidence, and runtime metadata.

Malformed plugin outputs are rejected. Plugin-loading failures are visible through health metadata instead of being silently swallowed.

See [SPEC.md](SPEC.md).

### Trust Map

Reports include a conservative qualitative `textforensics.trust-map/v2` (v3, which adds a `stale` state, is used for maps derived from the U1 validation registry).

Current dimensions include:
- language coverage;
- text-length coverage;
- domain/genre coverage;
- editing/revision evidence;
- generator scope;
- human population;
- nearest-slice human false-positive evidence;
- detector-family diversity;
- benign representation stability;
- detector/provider temporal stability.

States are:
- `supported`
- `partial`
- `unknown`
- `out_of_scope`
- `stale` (v3 only: a matching validation record exists but is stale)

The overall state is `strong`, `mixed`, or `insufficient`.

**The Trust Map is not an authorship probability.** Benchmark-backed dimensions are `partial` where preliminary U1 evidence exists and `unknown` where no evidence covers the input regime, so overall evidence coverage is commonly `mixed` or `insufficient`.

### Validation evidence and the claims gate

Two registries keep claims tied to measured evidence:

- **Claim-to-evidence gate (U7).** Every documented claim in `docs/CLAIMS.yaml` (33 claims) is linked to a run artifact in the evidence registry (`docs/evidence/`), and `scripts/check_claims.py` re-verifies the linkage in CI — re-hashing artifacts, comparing recorded values, and checking staleness. See the [evidence report card](docs/evidence/report-card.md).
- **Validation-evidence registry (U1).** The registry records measured conditions and operating points for specific detector versions. Trust Map v3 checks each record's current eligibility for the input being assessed. [Validation registry](docs/validation/registry.json) · [Trust Model](docs/TRUST_MODEL.md)
- **Datasets measured (preliminary).** The built-in heuristic has been measured on RAID, MAGE, Beemo, OpAI-Bench, GhostWriter, and DetectRL-X. The report card records **unknown** for the qualified worst-slice human false-positive rate. MixSet, DetectRL, M4, and M4GT-Bench await licence resolution. PAN 2025 awaits registration. [Evidence report card](docs/evidence/report-card.md)

### Safe consensus semantics

TextForensics can form family-balanced categorical consensus, but it does **not** average detector-local calibrated probabilities and pretend the result is a calibrated ensemble probability.

A top-level probability requires a separately validated ensemble calibration for the exact detector set and missing-detector policy.

### Forensic reports

`textforensics report` records:
- canonical input SHA-256;
- detector observations and failures;
- plugin health;
- method-family-aware consensus;
- Trust Map;
- benign-normalization probes;
- optional provenance-ledger verification;
- explicit limitations.

Raw submitted text is not included in the report.

New reports compute the content SHA-256 from UTF-8 text after converting
CRLF and CR line endings to LF. Select `--analysis-profile canonical-lf/v1`
when you also want the detector to score that canonical representation.
An HTML export from a saved bundle preserves the bundle's recorded digest.
[Analysis profiles](docs/OPERATIONS.md#portable-analysis-input)

### Sealed case files

Case files (schema `textforensics.case-file/v4`; v1–v3 still
verify) add deterministic integrity sealing around a forensic bundle,
plus a D1–D10 appeal checklist, a custody hash chain, validation
references into the evidence registry, and a per-observation
determinism declaration (`deterministic` / `non_deterministic` /
`unknown`): a detector declared `non_deterministic` at seal time
whose replayed output differs is reported `not_reproducible` and the
replay outcome is `inconclusive` (valid but inconclusive) instead of
failing — or silently passing:

```bash
textforensics case export --file essay.txt --output case.json
textforensics case verify case.json
```

`case export --seal` packs the case into a deterministic sealed
bundle (`case.sealed.zip` + `case.sealed.zip.seal.json`) following the
model-protocol-lab pattern: canonical JSON, sorted stored ZIP entries,
and an `mpl-bundle-sha256:` archive comment. The bundle ships a
standalone stdlib-only verifier (`verify.py`) that runs without the
package installed. Three seal tiers: T1 hash (always), T2 Ed25519/DSSE
signature (`--signing-key`, keys made by `case keygen` — see
[Sealing keys](docs/SEALING_KEYS.md)), T3 RFC 3161 timestamp
(`--timestamp-url`, free TSAs labelled non-qualified).

For the digest check, set `EXPECTED_CASE_SHA256` to the published SHA-256
of the ZIP.

```bash
textforensics case keygen --output sealing-key.json --public-out sealing-key.pub.json
textforensics case export --file essay.txt --output case.json --seal --signing-key sealing-key.json
textforensics case verify case.sealed.zip --public-key sealing-key.pub.json --expect-digest "$EXPECTED_CASE_SHA256"
textforensics case verify case.json --text-file essay.txt   # compare the input hash
textforensics case verify case.sealed.zip --replay-local --text-file essay.txt
```

`case verify` exits 0 (verified), 1 (seal failed), or 2 (checks
could not run — for example a signature present but no public key
supplied). Replay aborts before any detector runs when the supplied
text does not hash to the sealed input. Case files omit raw text by
default. Verification checks artifact structure and integrity; it does
**not** prove the underlying authorship conclusion, and a seal proves
integrity since sealing only — never that the analysis was run. Every
verification output carries a one-line scope statement saying exactly
that.

The optional `--replay-local` flag compares the recorded observations with
the installed built-in CPU detector. Read `replay.scope` for the number
compared, the input hash check and the Trust Map state check. An unavailable
adapter or version gives an inconclusive result and exit code 2.
[Case replay](docs/OPERATIONS.md#case-replay)

### Local provenance

```bash
textforensics snapshot draft.txt
# edit draft.txt
textforensics snapshot draft.txt
textforensics verify-ledger
```

The ledger is tamper-evident and refuses to append to an already-invalid chain.

A local hash ledger is **not** an independent trusted timestamp.

For saved drafts, the provenance commands can export committed Git file
history and tracked revisions retained inside a DOCX. Combine the two
exports into one portable process report. [Provenance commands](docs/OPERATIONS.md#assembling-a-portable-process-provenance-report)

### Split-aware calibration diagnostics

Check samples and source groups before fitting a threshold and evaluating
the fixed rule on a held-out split.

```bash
textforensics check calibration.jsonl held-out.jsonl --source-groups &&
  textforensics calibrate calibration.jsonl --target-fpr 0.01 --output calibration.json &&
  textforensics benchmark held-out.jsonl --calibration calibration.json \
    --calibration-dataset calibration.jsonl
```

With `--calibration-dataset`, the benchmark rechecks the split and records
the proof and fit fingerprint. A verified proof and a matching calibration
artifact permit the `held_out_evaluation` label. Supplying only the
calibration artifact produces a diagnostic run, with reuse of the fit
file rejected by its digest. Supplying only `--calibration-dataset` fits a
threshold on that file before evaluation.
[Split verification](docs/OPERATIONS.md#verify-a-dataset-split) · [Calibration guide](docs/CALIBRATION.md)

## Install

### Core

The core supports Python 3.11–3.15 and has no mandatory third-party
runtime dependency. Start from the source checkout.

```bash
git clone https://github.com/strmt7/TextForensics.git
cd TextForensics
python -m venv .venv
```

Activate the environment for your shell.

| Shell | Command |
| --- | --- |
| Bash, Zsh | `source .venv/bin/activate` |
| PowerShell | `.\.venv\Scripts\Activate.ps1` |
| Command Prompt | `.venv\Scripts\activate.bat` |

```bash
python -m pip install .
textforensics --version
```

### API

```bash
python -m pip install ".[api]"
textforensics serve
```

### MCP

```bash
python -m pip install ".[mcp]"
textforensics-mcp
```

Clients that read MCP text blocks can launch `textforensics-mcp --text-only`
for one compact JSON copy per result. The default command also provides the
SDK's structured result field.

### API + MCP surfaces

```bash
python -m pip install ".[all]"
```

`[all]` installs only the API and MCP surfaces (fastapi, jinja2, mcp, uvicorn, websockets). The other extras (`cli-rich`, `enterprise`, `diagnostics`, `fuzzing`, `ollama`, `security`, `dev`) are installed separately.

See [Installation](docs/INSTALLATION.md) for pip, uv, pipx, offline wheelhouses, Docker, Podman, Compose, VM, Kubernetes/Nomad/ECS-style deployments, and configuration.

## Use

### Local browser UI

```bash
textforensics web
```

The browser workspace shows Trust Map evidence coverage and detector observations
alongside the text editor. It requires the `[api]` extra
(`pip install "textforensics[api]"`) and opens `http://127.0.0.1:8765` by
default. Pass `--no-browser` to start the server without opening a tab.
See [Using the browser workspace](docs/INSTALLATION.md#using-the-browser-workspace)
for analysis history, comparisons, and report downloads.

### CLI report

```bash
textforensics report --file essay.txt --output report.json
```

Use `report --compact` or `scan --compact` for compact JSON with all
result fields, suitable for sending to a model or another tool.

Use `report --analysis-profile canonical-lf/v1` to make scoring consistent
across LF, CRLF and bare CR line endings.
[Analysis profiles](docs/OPERATIONS.md#portable-analysis-input)

Save a standalone HTML report suitable for opening in a browser.

```bash
textforensics report --file essay.txt --html --output report.html
```

Render a saved JSON bundle with its original timestamp and detector evidence.

```bash
textforensics report --from-bundle report.json --output report.html
```

### Inspect detector/plugin health

```bash
textforensics detectors --health
```

### Pattern baseline

```bash
textforensics scan --file essay.txt
```

The built-in pattern score and diagnostic reliability are **uncalibrated alpha diagnostics**.

### Locate heterogeneous regions

```bash
textforensics localize --file paper.txt --sentences 4
```

Chunk values are diagnostic baseline outputs, not sentence-level authorship probabilities.

### Audit formulaic writing

```bash
textforensics audit --file draft.txt
```

This identifies writing patterns and quality suggestions. It does not guarantee or optimize for a particular third-party detector outcome.

### Compare versions

```bash
textforensics compare draft-v1.txt draft-v2.txt --json
```

### Replay a held-out assessment

Use `assess-native` to check a predeclared operating point on paired
held-out observations. Use `verify-native-assessment` with the saved
assessment, benchmark, and original split files to reproduce the result.
[Paired assessment and replay](docs/CALIBRATION.md#checking-a-predeclared-operating-point)

## HTTP API

From a source checkout, install the API extra and start the local server.

```bash
python -m pip install ".[api]"
textforensics serve
```

The server listens on `127.0.0.1:8765` by default. Read `/docs` or
`/openapi.json` for the API contract.

| Route | Result |
| --- | --- |
| `GET /healthz`, `GET /readyz` | Process and application readiness |
| `GET /version` | Installed version |
| `GET /v1/detectors` | Detector catalog and plugin health |
| `POST /v1/analyze` | Local baseline observations |
| `POST /v1/report` | Detector observations and Trust Map |
| `POST /v1/case` | Portable JSON case and evidence references |
| `POST /v1/audit`, `POST /v1/compare` | Writing diagnostics and revision comparison |

[Run the API in Python](docs/OPERATIONS.md#create-the-http-app-in-python)

Non-loopback binding requires explicit acknowledgement:

```bash
textforensics serve --host 0.0.0.0 --allow-remote
```

That flag is **not authentication**. Shared/public deployments need an appropriate external TLS/authentication/rate-limiting layer.

## MCP

The MCP surface uses the same core semantics as the CLI/API and includes tools for:
- alpha pattern analysis;
- forensic reports;
- sealed case files;
- detector/plugin health;
- diagnostic localization;
- version comparison;
- naturalness auditing.

Tool results use compact JSON text with structured evidence and limitations.
[MCP artifact operations](docs/OPERATIONS.md#inspect-artifacts-through-mcp)

## OCI containers

Build and run with Docker:

```bash
docker build -t textforensics:local .
docker run --rm -p 127.0.0.1:8765:8765 textforensics:local
```

The same image is intended for OCI-compatible runtimes such as rootless Podman.

The supplied image:
- is multi-stage;
- runs as an unprivileged numeric UID/GID;
- exposes a health check;
- contains the API runtime but not build tools;
- disables API access logging by default;
- requires no cloud-provider SDK.

A hardened `compose.yaml` example uses loopback publishing, a read-only root filesystem, dropped Linux capabilities, `no-new-privileges`, and tmpfs for `/tmp`.

See [Operations](docs/OPERATIONS.md).

## Configuration

Environment variables:

| Variable | Default | Purpose |
| --- | --- | --- |
| `TEXTFORENSICS_HOST` | `127.0.0.1` | Bind host |
| `TEXTFORENSICS_PORT` | `8765` | Bind port |
| `TEXTFORENSICS_MAX_INPUT_BYTES` | `2000000` | Maximum input size |
| `TEXTFORENSICS_ALLOW_REMOTE` | `0` | Permit non-loopback bind |
| `TEXTFORENSICS_ACCESS_LOG` | `0` | Enable Uvicorn access log |
| `TEXTFORENSICS_LOG_LEVEL` | `INFO` | Process log level |

Invalid configuration fails fast.

## Detector plugins

Packages can register adapters through Python entry points:

```toml
[project.entry-points."textforensics.detectors"]
my_detector = "my_package:MyDetector"
```

Third-party detector plugins are trusted Python code. TextForensics validates their result contract but does not sandbox arbitrary plugin packages.

A serious detector adapter must document:
- immutable model/provider version where possible;
- method family;
- license;
- language/domain/length constraints;
- local/remote data flow;
- hardware/dependency requirements;
- benchmark and calibration status.

The Python guide includes runnable examples for detector adapters, reports,
case replay, threshold evaluation, drift, diagnostics, and capability
claims. [Python guide](docs/PYTHON_API.md) · [Contributing](CONTRIBUTING.md) · [Development contract](AGENTS.md)

## Quality and release engineering

CI validates:
- Python 3.11–3.15;
- Linux, Windows, and macOS CLI/install smoke paths;
- unit/integration tests;
- critical Ruff checks;
- wheel build + clean wheel installation;
- packaged schemas;
- optional API surface;
- optional MCP surface;
- OCI build/start/health/non-root runtime.

The repository also includes:
- CodeQL;
- dependency review;
- scheduled dependency audit;
- Dependabot;
- release build/checksum workflow;
- CODEOWNERS;
- structured issue templates;
- security/support/release policies.

See:
- [Security](SECURITY.md)
- [Support](SUPPORT.md)
- [Release checklist](docs/RELEASE.md)
- [Commercial readiness](docs/COMMERCIAL_READINESS.md)
- [Threat model](docs/THREAT_MODEL.md)
- [Quality gates](docs/QUALITY_GATES.md)
- [Current CPU verification and implementation handoff](docs/CPU_RELEASE_HANDOFF.md)

## Scientific roadmap

The validation registry, Trust Map, and drift observatory record what was
measured and where it applies. The evidence report card currently lists the
worst-slice human false-positive rate as **unknown**. Published figures are
tied to the detector, corpus, and operating point that produced them.
[Evidence report card](docs/evidence/report-card.md) · [Drift observatory](docs/OBSERVATORY.md)

Remaining scientific work includes qualifying independent detector families,
separating source groups for fitting and held-out evaluation, and measuring
false-positive and detection rates with confidence intervals across languages,
genres, text lengths, and revision conditions. Detector correlation and
ablation need their own measurements before a combined result can be qualified.
[CPU research results](docs/DETECTION_POWER_RESEARCH.md) · [Implementation plan](docs/IMPLEMENTATION_PLAN.md#execution-order) · [Milestone history](ROADMAP.md)

## What TextForensics will not claim

- A detector score proves authorship.
- A clean score proves human authorship.
- Raw scores from different instruments are directly comparable.
- Component probabilities automatically create a calibrated ensemble.
- The built-in heuristic baseline is state of the art.
- The legacy alpha integrity grade is a validated trust score.
- Text-only evidence should be the sole basis for high-stakes sanctions.
- Rewriting can guarantee a specific detector outcome.

## Development

```bash
python -m pip install -e ".[dev]"
python -m pytest tests/
python -m ruff check src tests
```

Start with the development contract and fresh-checkout instructions. [AGENTS.md](AGENTS.md) · [Continue development](CONTINUATION_PLAN.md)

## License

AGPL-3.0-or-later. See [LICENSE](LICENSE).
