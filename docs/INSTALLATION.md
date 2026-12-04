# Installation

Install the local CLI from a source checkout, a wheel, or a container.
The API extra includes the browser workspace. The MCP server has its own
extra.

## Requirements

The core package requires Python 3.11–3.15 and has no mandatory
third-party runtime dependencies. Install `curl` as a system tool if you
plan to fetch large benchmark corpora such as DetectRL-X (about 879 MB).
The dataset downloader can fall back to `curl` when its Python downloader
stalls.

Optional surfaces:
- API server and browser UI: `textforensics[api]`
- MCP server: `textforensics[mcp]`
- both: `textforensics[all]`

## pip / virtualenv

Create a virtual environment from the root of the TextForensics checkout.

```bash
python -m venv .venv
```

Activate the environment with the script for your shell, then install
TextForensics. [Python activation commands](https://docs.python.org/3/library/venv.html#how-venvs-work)

| Shell | Command |
| --- | --- |
| Bash, Zsh | `source .venv/bin/activate` |
| PowerShell | `.\.venv\Scripts\Activate.ps1` |
| Command Prompt | `.venv\Scripts\activate.bat` |

```bash
python -m pip install -U pip
python -m pip install .
textforensics --version
```

For API support:

```bash
python -m pip install ".[api]"
textforensics serve
```

## pipx

After a published package is available:

```bash
pipx install textforensics
```

For optional extras, use the package-manager syntax supported by your pipx version.

## uv

Run these commands from the root of the checkout.

```bash
uv venv
uv pip install .
uv run --no-sync textforensics --version
```

The `--no-sync` flag runs the CLI using the virtual environment prepared by
`uv pip install`.

## Docker

```bash
docker build -t textforensics:local .
docker run --rm -p 127.0.0.1:8765:8765 textforensics:local
```

Then check:

```text
http://127.0.0.1:8765/healthz
```

The image defaults to `textforensics serve`, which provides the JSON API
and returns 404 for `GET /`. See the browser UI setup below for the
separate `textforensics web` command.

Inspect the image's packaged contract and dependency fingerprints locally.

```bash
docker run --rm textforensics:local build-info
```

Docker builds from the source context record build-time fingerprints.
The source commit is reported as unknown when that context carries no Git or
source-archive identity.

To build a local candidate with a verifiable source revision, start in a
Git checkout with Python 3.12 and `jq`. The comparison builds the wheel and
source archive twice, checks the revision embedded in each format, and
stages one matching wheel in a fresh Docker context.

```bash
umask 022
work=$(mktemp -d)
python scripts/check_reproducibility.py --outdir "$work/repro" --container-context "$work/image"
commit=$(git rev-parse HEAD)
digest=$(jq -er .wheel_a_sha256 "$work/repro/report.json")
docker build --build-arg PACKAGE_INPUT=package-wheel --build-arg WHEEL_SHA256="$digest" \
  --build-arg SOURCE_COMMIT="$commit" -t textforensics:candidate "$work/image"
docker run --rm --read-only textforensics:candidate build-info --verify --expected-commit "$commit"
```

The candidate workflow records the wheel SHA-256 in its summary. The
image build checks the wheel bytes before installation and its source
revision after installation. CPU architecture can change the runtime
dependency wheels and the resulting image digest.

The candidate image includes the threshold selection, held-out
evaluation, and replay commands. It also exposes the packaged schema
catalog through `schema list` and `schema show`.

```bash
docker run --rm --read-only --network none textforensics:candidate schema show evaluation-result
```

The candidate check verifies the installed revision and replays a
synthetic fit and held-out evaluation. Run the same check locally after
building the candidate above.

```bash
docker run --rm -i --read-only --network none \
  --tmpfs /tmp:rw,nosuid,nodev,size=16m --entrypoint python \
  textforensics:candidate - "$commit" < scripts/check_installed_thresholds.py
```

The base image installs the pinned API dependencies. Run `schema validate`
in an installation with a working Draft 2020-12 validator, such as a local
validation environment. If the CLI reports that `jsonschema` is required,
install or repair `jsonschema>=4.23,<5` in the same Python environment.
Schema listing and export use the packaged catalog directly.
[Threshold workflow](OPERATIONS.md#32-calibration-replay) · [Threshold artifact schemas](CALIBRATION.md#44-schema-catalog)

The image:
- runs as an unprivileged numeric UID/GID;
- contains only the API runtime, not build tools;
- has a health check;
- disables access logging by default;
- uses environment variables rather than cloud-specific configuration.

> **Warning — do not publish the container port on a network interface.**
> The API has no authentication. The image binds `0.0.0.0` *inside* its
> own network namespace (required: Docker forwards published ports to
> the container IP, so a loopback bind inside the container would refuse
> connections). Exposure is controlled on the host side: always publish
> loopback-only (`-p 127.0.0.1:8765:8765` as above) and never `-p
> 8765:8765`. The bare-server defaults (loopback, port 8765) are unchanged.

## Podman

The same OCI image is intentionally compatible with rootless Podman:

```bash
podman build -t textforensics:local .
podman run --rm -p 127.0.0.1:8765:8765 textforensics:local
```

No Docker-specific daemon API is used by the application.

## Compose

```bash
docker compose up --build
```

or a compatible Compose implementation.

The supplied `compose.yaml` binds to loopback by default and uses a read-only container filesystem.

## Bare server / VM

Install the API extra into a dedicated virtual environment, then use your operating system's service manager to run:

```bash
textforensics serve --host 127.0.0.1
```

Place TLS/authentication/reverse-proxy policy in front of the process if exposing it beyond the local machine.

To bind a non-loopback address, TextForensics requires explicit consent:

```bash
textforensics serve --host 0.0.0.0 --allow-remote
```

This guard reduces accidental exposure; it is not authentication.

## Browser UI (bare server / VM)

The browser UI requires the `api` extra. From the checkout, install it with
`python -m pip install ".[api]"` in your virtual environment.

`textforensics serve` runs the JSON API. Use `textforensics web` to run
the browser workspace and its `/api/*` endpoints.
Both applications disable FastAPI's native instrumentation and exporter
setup. Set `TEXTFORENSICS_ACCESS_LOG=1` to write local Uvicorn access logs.
[FastAPI instrumentation configuration](https://fastapi.tiangolo.com/advanced/opentelemetry/)

```bash
textforensics web --host 127.0.0.1
```

The workspace uses `127.0.0.1:8765` by default. The `web` subcommand opens
the browser automatically, with `--no-browser` available for manual
navigation. Both `textforensics web-fastapi` and the `textforensics-web`
console script leave navigation to the operator. The console script reads
host and port from the environment. For a non-loopback host, enable remote
binding through the launcher options or environment settings.

### Using the browser workspace

1. Paste a document into **Text to analyze** and choose **Analyze text**.
   You can also press Ctrl+Enter or Command+Enter. Leave **Stream detector
   updates** selected to see observations arrive during the analysis. The
   browser submits the editor text with its surrounding whitespace intact.
   Open **Known input conditions** to declare the language tag, domain,
   editing regime, generator or human population. Leave unknown fields
   empty. Both batch and streaming use the values present at submission.
2. Read the **Trust Map** for evidence coverage. Expand **Evidence and
   limitations** where available to see what the dimension cites and
   how far its findings apply. Open **Detector observations** for
   individual detector results and **Warnings and limitations** for
   report-wide caveats. **Analysis details** shows the submitted declarations.
   **Forensic bundle (JSON)** contains the underlying data. Calibrated
   charts appear when the result contains calibrated estimates.
3. Use **Download JSON**, **CSV**, or **HTML** to save the current result.
   Downloads come from the same server report shown in the workspace.
   The HTML and CSV views include the detector's declared native score
   direction and bounds when available. CSV includes those as field rows.
   Both views include the analysis profile and any declared input conditions.
4. Open an earlier result under **Analysis history**. **This tab** keeps
   the latest 20 results until the page closes or reloads. Opening a tab
   result restores its submitted text and declarations. **Server** opens
   results retained in the running process and keeps the current editor
   draft. The server lists results in reverse save order. Use **Load
   older analyses** when more results are available.
5. Choose **Compare** and pick a second result from the selected history
   source. The comparison shows changes in detector observations,
   evidence coverage, and consensus. Each Trust Map dimension shows
   the reasons for both runs. Expand **Evidence and limitations** on
   either side to inspect its references and caveats. **Context changed**
   identifies differences in these details even when the states match.
   Detector deltas require compatible calibrated observations for both runs.

### Browser workspace HTTP routes

The workspace server documents its HTTP routes at `/docs`. The separate
`textforensics serve` command has its own report interface.
[Report HTTP API](OPERATIONS.md#create-the-http-app-in-python)

| Route | Request | Result |
| --- | --- | --- |
| `POST /api/analyze` | `text`, optional `analysis_profile` and `declared_conditions` | Forensic bundle in `data` and `analysis_id` if saved |
| `GET /api/history` | Optional pagination and filters | Metadata in `entries`, number of matches in `total`, page size in `returned` |
| `GET /api/history/{analysis_id}` | Saved analysis ID | Entry ID, UTC save time, and full bundle in `data` |
| `POST /api/compare` | Two bundles as `a` and `b` | Consensus summary, detector comparisons, and Trust Map comparisons |
| `POST /api/export` | One bundle as `data` and optional `format` (`json`, `csv`, or `html`) | UTF-8 attachment, defaulting to JSON |

Trust Map comparison rows report `context_changed` separately from
`state_changed`. The context flag compares reasons, evidence references,
and limitations. Reordering the notes preserves the context match.
A missing side has a null state and reason and empty note lists.

History keeps up to 100 entries in memory by default and resets when the
workspace process restarts. Each saved entry is limited to 65,536 bytes of
UTF-8 JSON, including its ID and timestamp. The analysis route still
returns the full bundle with a null `analysis_id` if history is disabled
or its entry is too large to save. Set `TEXTFORENSICS_HISTORY_MAX=0` before
launching the workspace to disable server history.

History pagination uses a default `limit` of 50 and `offset` of zero.
`verdict` matches the consensus verdict and `family` matches a consensus
family vote. The optional `min_score` and `max_score` filters apply to
the calibrated ensemble probability, including the bounds themselves.
Either probability filter omits entries that have no calibrated estimate.

## Kubernetes / Nomad / ECS / other schedulers

Use the OCI image and override environment variables. The application has no dependency on Kubernetes APIs, service meshes, cloud metadata endpoints, or vendor SDKs.

Health endpoints:
- `GET /healthz`
- `GET /readyz`

Container port: `8765` by default.

## Configuration

Environment variables:

| Variable | Default | Meaning |
|---|---:|---|
| `TEXTFORENSICS_HOST` | `127.0.0.1` | Bind host |
| `TEXTFORENSICS_PORT` | `8765` | Bind port |
| `TEXTFORENSICS_MAX_INPUT_BYTES` | `2000000` | Maximum submitted text size |
| `TEXTFORENSICS_ALLOW_REMOTE` | `0` | Permit non-loopback bind |
| `TEXTFORENSICS_ACCESS_LOG` | `0` | Uvicorn access log |
| `TEXTFORENSICS_LOG_LEVEL` | `INFO` | Process log level |
| `TEXTFORENSICS_HISTORY_MAX` | `100` | Maximum saved analyses per browser workspace process, with zero disabling history |
| `TEXTFORENSICS_EVIDENCE_CONFIG` | Unset | Path to the service's local evidence configuration |

Environment values allow ports from 1 to 65,535 and input limits from
1,024 to 100,000,000 UTF-8 bytes. Choose `CRITICAL`, `ERROR`, `WARNING`,
`INFO`, or `DEBUG` for the log level. Invalid values fail during startup.
[Evidence configuration](OPERATIONS.md#configuring-evidence-for-a-service)

## Offline environments

Build the TextForensics wheelhouse in a connected environment from the checkout.

```bash
python -m pip wheel --wheel-dir wheels .
```

Transfer the `wheels` directory to the offline environment and install from it.

```bash
python -m pip install --no-index --find-links=/path/to/wheels textforensics
```

For API and browser UI support, build with `".[api]"` in place of `.` and
install `"textforensics[api]"` from the transferred wheelhouse.

Detector model adapters may have their own model-weight and dependency requirements. Each adapter must document those separately.
