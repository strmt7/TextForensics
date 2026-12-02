# Installation

TextForensics is designed to avoid coupling to one package manager, operating system, container runtime, cloud provider, or orchestration platform.

## Requirements

Core:
- Python 3.11–3.15
- no mandatory runtime dependencies
- curl (recommended system tool, not a Python dependency): large
  benchmark downloads (DetectRL-X, ~879 MB) fall back to curl when
  the stdlib downloader cannot ride out an egress stall. curl ships
  with macOS, Windows 10+, and most Linux distributions; without it
  the download fails with a clear error naming curl instead of
  silently succeeding.

Optional surfaces:
- API server and browser UI: `textforensics[api]`
- MCP server: `textforensics[mcp]`
- both: `textforensics[all]`

## pip / virtualenv

Create a virtual environment from the root of the TextForensics checkout.

```bash
python -m venv .venv
```

Activate it with `source .venv/bin/activate` on macOS or Linux. On Windows,
use `.venv\Scripts\activate.bat` in Command Prompt or
`.\.venv\Scripts\Activate.ps1` in PowerShell. Then install TextForensics.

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

`textforensics serve` is API-only: it serves no HTML at `/` (that
route returns 404). The browser UI is a separate command,
`textforensics web` (equivalently `textforensics web-fastapi` or the
`textforensics-web` console script), which serves the FastAPI UI
(including its `/api/*` endpoints) as its own process:

```bash
textforensics web --host 127.0.0.1
```

It binds `127.0.0.1:8765` by default and opens the browser
automatically; pass `--no-browser` to skip that. The same
non-loopback guard applies: `--host 0.0.0.0` without
`--allow-remote` is refused (exit 3).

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
4. Open an earlier result under **Analysis history**. **This tab** keeps
   the latest 20 results until the page closes or reloads. Opening a tab
   result restores its submitted text and declarations. **Server** opens
   results retained in the running process and keeps the current editor
   draft. Use **Load older analyses** when more
   server results are available. Choose **Compare** and pick a second
   result from the selected history source. The comparison shows changes
   in detector observations, evidence coverage, and consensus. Detector
   deltas require compatible calibrated observations for both runs.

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

Invalid configuration fails fast.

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
