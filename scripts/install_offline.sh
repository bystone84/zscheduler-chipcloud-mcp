#!/usr/bin/env bash
# Install chipcloud-mcp completely offline from a pre-built wheelhouse directory.
# Zero internet access required.
#
# Usage:
#   ./scripts/install_offline.sh [WHEELS_DIR] [TARGET_VENV]
# Example:
#   ./scripts/install_offline.sh ./offline-wheels /opt/chipcloud-mcp/.venv

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PROJECT_DIR="$(cd "${SCRIPT_DIR}/.." && pwd)"
WHEELS_DIR="${1:-${PROJECT_DIR}/offline-wheels}"
TARGET_VENV="${2:-${HOME}/.local/share/chipcloud-mcp/.venv}"

if [[ ! -d "${WHEELS_DIR}" ]]; then
  echo "Error: wheels directory not found: ${WHEELS_DIR}" >&2
  echo "Run ./scripts/build_offline_wheelhouse.sh on a networked build host first." >&2
  exit 1
fi

echo "[1/3] Creating Python 3.12 virtual environment at ${TARGET_VENV}..."
python3 -m venv "${TARGET_VENV}"

echo "[2/3] Installing chipcloud-mcp and all dependencies offline (--no-index)..."
"${TARGET_VENV}/bin/pip" install \
  --no-index \
  --find-links "${WHEELS_DIR}" \
  --no-deps \
  "${WHEELS_DIR}"/*.whl

echo "[3/3] Verifying binary..."
"${TARGET_VENV}/bin/chipcloud-mcp" --version

echo ""
echo "Offline installation succeeded!"
echo "Direct executable (use this in Claude Code / OpenCode / dsh configs — never calls PyPI):"
echo "  ${TARGET_VENV}/bin/chipcloud-mcp"
