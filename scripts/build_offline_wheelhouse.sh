#!/usr/bin/env bash
# Build an offline Python wheelhouse on a networked machine (or internal PyPI mirror)
# so chipcloud-mcp can be installed in an air-gapped intranet with zero internet access.
#
# Usage:
#   ./scripts/build_offline_wheelhouse.sh [OUTPUT_DIR]
#   PIP_INDEX_URL=https://pypi.internal.corp/simple ./scripts/build_offline_wheelhouse.sh

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PROJECT_DIR="$(cd "${SCRIPT_DIR}/.." && pwd)"
OUT_DIR="${1:-${PROJECT_DIR}/offline-wheels}"

mkdir -p "${OUT_DIR}"

echo "[1/3] Exporting locked runtime requirements from uv.lock..."
REQ_FILE="${OUT_DIR}/requirements.lock.txt"
uv export --frozen --no-dev --no-hashes --no-emit-project -o "${REQ_FILE}"

echo "[2/3] Downloading binary/source wheels into ${OUT_DIR}..."
python3 -m pip download \
  --dest "${OUT_DIR}" \
  --only-binary=:all: \
  -r "${REQ_FILE}" || python3 -m pip download --dest "${OUT_DIR}" -r "${REQ_FILE}"

echo "[3/3] Building chipcloud-mcp wheel..."
uv build --wheel --out-dir "${OUT_DIR}" "${PROJECT_DIR}"

echo ""
echo "Offline wheelhouse ready at: ${OUT_DIR}"
echo "Transfer both this repository and ${OUT_DIR} into the intranet, then run:"
echo "  ./scripts/install_offline.sh ${OUT_DIR} /opt/chipcloud-mcp/.venv"
