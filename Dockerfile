# syntax=docker/dockerfile:1

FROM python:3.15-slim@sha256:08a4c22c92b79ec821a7ad49768480039ee5b7accac3955228e75366e30abc8e AS builder

# Build-time trust knob for TLS-intercepting egress proxies (empty by
# default: pip verifies TLS normally). Behind such a proxy, pass e.g.
#   --build-arg PIP_TRUSTED_HOST=pypi.org,files.pythonhosted.org
# so pip accepts the proxy's re-signed certificate for PyPI hosts.
ARG PIP_TRUSTED_HOST

ENV PIP_DISABLE_PIP_VERSION_CHECK=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DEFAULT_TIMEOUT=120

WORKDIR /build

# Build wheels for the package and its API extras
# (PIP_TRUSTED_HOST is expanded by the Dockerfile parser from the ARG above;
# the sed turns a comma list into --trusted-host flags. pip's build-isolation
# subprocess does not honour PIP_TRUSTED_HOST from the environment, so the
# flags must be on the command line. Empty by default: no flags, TLS verified.)
#
# Dependency wheels are hash-pinned (Scorecard alert #294): the builder
# used to resolve the `textforensics[api]` closure from PyPI with only the
# pyproject version ranges, so a rebuild could silently pick up newer
# releases. `requirements-container-hashed.txt` pins the exact 17-package
# closure at the versions in `requirements-pinned.txt`, with a sha256 for
# every downloadable file of each version; one file serves linux/amd64 and
# linux/arm64 (and the container's Python 3.15). The local package wheel
# is built separately with --no-deps, so no index access happens for
# dependencies on that line (its build-isolation backend download is
# pip-internal, not a Dockerfile pip command).
COPY requirements-container-hashed.txt ./
RUN python -m pip wheel \
    $(echo "$PIP_TRUSTED_HOST" | sed -e '/^$/d' -e 's/,/ --trusted-host /g' -e 's/^/--trusted-host /') \
    --require-hashes -r requirements-container-hashed.txt \
    --wheel-dir /wheels

# Local builds compile src. Candidate builds supply the wheel from the
# two-build comparison and check both its bytes and installed revision.
COPY pyproject.toml setup.py MANIFEST.in README.md LICENSE ./
COPY AGENTS.md ARCHITECTURE.md SPEC.md engineering.toml ./
ARG PACKAGE_INPUT=src
ARG WHEEL_SHA256
ARG SOURCE_COMMIT
COPY ${PACKAGE_INPUT} ./src
RUN <<'SH'
set -eu
case "$PACKAGE_INPUT" in
    src)
        test -z "${WHEEL_SHA256:-}${SOURCE_COMMIT:-}" || { echo "Use package-wheel with a digest and revision" >&2; exit 1; }
        python -m pip wheel \
            $(echo "${PIP_TRUSTED_HOST:-}" | sed -e '/^$/d' -e 's/,/ --trusted-host /g' -e 's/^/--trusted-host /') \
            --wheel-dir /wheels --no-deps ".[api]"
        ;;
    package-wheel)
        : "${WHEEL_SHA256:?Set WHEEL_SHA256}" "${SOURCE_COMMIT:?Set SOURCE_COMMIT}"
        set -- src/textforensics-*.whl
        if [ "$#" -ne 1 ] || [ ! -f "$1" ]; then
            echo "Expected exactly one TextForensics wheel" >&2
            exit 1
        fi
        digest=$(sha256sum "$1")
        test "${digest%% *}" = "$WHEEL_SHA256" || { echo "Wheel SHA-256 mismatch" >&2; exit 1; }
        cp "$1" /wheels/
        ;;
    *) echo "Unknown package input: $PACKAGE_INPUT" >&2; exit 1 ;;
esac
SH

# ── Runtime stage ────────────────────────────────────────────────────────────

FROM python:3.15-slim@sha256:08a4c22c92b79ec821a7ad49768480039ee5b7accac3955228e75366e30abc8e AS runtime

LABEL org.opencontainers.image.source="https://github.com/strmt7/TextForensics" \
      org.opencontainers.image.title="TextForensics" \
      org.opencontainers.image.description="Local-first AI-text detector reliability auditing, provenance, CLI, API and MCP." \
      org.opencontainers.image.licenses="AGPL-3.0-or-later"

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    PIP_NO_CACHE_DIR=1 \
    TEXTFORENSICS_HOST=0.0.0.0 \
    TEXTFORENSICS_PORT=8765 \
    TEXTFORENSICS_ALLOW_REMOTE=1 \
    TEXTFORENSICS_ACCESS_LOG=0 \
    HOME=/tmp

# NOTE on the bind above: 0.0.0.0 + ALLOW_REMOTE=1 is the
# container-internal bind only. Docker port publishing forwards to the
# container's own IP, so a loopback bind inside the container would
# make the documented `docker run -p 127.0.0.1:8765:8765` command
# refuse connections. Remote exposure is controlled on the HOST side:
# always publish loopback-only (127.0.0.1:8765:8765, as in compose.yaml
# and docs/INSTALLATION.md) and never `-p 8765:8765`. The API has no
# authentication and must never be published on a network interface.

# Install runtime deps from pre-built wheels (built in this Dockerfile from
# the repo source; --no-index means no remote download, so the only
# supply-chain input is the local wheels directory). Installed by file glob
# with --no-deps — NOT as a named `textforensics[api]==0.2.0` specifier:
# a named specifier with only a version pin is flagged by Scorecard
# Pinned-Dependencies ("pipCommand not pinned by hash", alert #294), and a
# locally built wheel has no remote hash to pin. The glob installs exactly
# the wheels the builder stage produced (package + API extras closure);
# --no-deps is safe because every dependency wheel is in /wheels already.
COPY --from=builder /wheels /wheels
ARG SOURCE_COMMIT
RUN python -m pip install --no-index --no-deps /wheels/*.whl \
    && if [ -n "$SOURCE_COMMIT" ]; then textforensics build-info --verify --expected-commit "$SOURCE_COMMIT"; fi \
    && rm -rf /wheels /tmp/pip*

WORKDIR /app

# Non-root user for container hardening
RUN groupadd -r textforensics && useradd -r -g textforensics -d /app -s /sbin/nologin textforensics

USER textforensics:textforensics

EXPOSE 8765

HEALTHCHECK --interval=30s --timeout=3s --start-period=5s --retries=3 \
  CMD python -c "import os,urllib.request; urllib.request.urlopen('http://127.0.0.1:'+os.getenv('TEXTFORENSICS_PORT','8765')+'/healthz',timeout=2).read()" || exit 1

ENTRYPOINT ["textforensics"]
CMD ["serve"]
