#!/bin/sh
# Quickstart: check prerequisites, ensure the local test image exists,
# then launch the watch demo.
set -eu

usage() {
  cat <<'EOF'
Usage: ./quickstart.sh [--help]

Checks prerequisites and runs demo/watch-demo.sh.

Requires:
  - FIREWORKS_NEXUS_API_KEY exported in the environment
  - a working Docker daemon (docker info)
  - python with httpx, or uv as a fallback

Options:
  -h, --help   Show this help and exit.
EOF
}

case "${1:-}" in
  -h|--help) usage; exit 0 ;;
  "") ;;
  *) echo "error: unknown argument: $1" >&2; usage >&2; exit 2 ;;
esac

# Resolve repo root from this script's location.
script_dir=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
demo_script="${script_dir}/demo/watch-demo.sh"

if [ ! -f "${demo_script}" ]; then
  echo "error: missing demo script: ${demo_script}" >&2
  exit 1
fi

# Require an exported, non-empty API key.
if [ -z "${FIREWORKS_NEXUS_API_KEY:-}" ]; then
  echo "error: FIREWORKS_NEXUS_API_KEY is not set." >&2
  echo "  Export the key you already provisioned, e.g.:" >&2
  echo "    export FIREWORKS_NEXUS_API_KEY   (already set in your shell or secret store; do not paste the key on the command line)" >&2
  exit 1
fi
export FIREWORKS_NEXUS_API_KEY

# Require a working Docker daemon.
if ! command -v docker >/dev/null 2>&1; then
  echo "error: docker not found on PATH." >&2
  echo "  Install Docker and ensure 'docker' is available." >&2
  exit 1
fi
if ! docker info >/dev/null 2>&1; then
  echo "error: cannot talk to the Docker daemon." >&2
  echo "  Start Docker (Docker Desktop on macOS, or 'sudo systemctl start docker' on Linux) and retry." >&2
  exit 1
fi

# Build the local test image only if it is missing.
image="photo-finish-pytest:local"
if ! docker image inspect "${image}" >/dev/null 2>&1; then
  echo "Building ${image} ..." >&2
  docker build -t "${image}" - <<'DOCKERFILE'
FROM python:3.12-slim
RUN pip install --no-cache-dir pytest==8.4.2
DOCKERFILE
fi

# Prefer a python that can import httpx; otherwise use uv.
if python -c 'import httpx' >/dev/null 2>&1; then
  exec bash "${demo_script}"
elif command -v uv >/dev/null 2>&1; then
  exec uv run --no-project --with httpx==0.29.0 bash "${demo_script}"
else
  echo "error: python cannot import httpx and 'uv' is not installed." >&2
  echo "  Install httpx (pip install httpx==0.29.0) or install uv." >&2
  exit 1
fi
