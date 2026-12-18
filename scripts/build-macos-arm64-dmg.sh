#!/usr/bin/env bash
# Apple Silicon (arm64) DMG build. The unified script owns all build logic and
# accepts PYTHON_BIN. This entry point pins arm64 and refuses Intel/Rosetta hosts.
set -euo pipefail
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
if [[ "$(uname -s)" != "Darwin" || "$(uname -m)" != "arm64" ]]; then
  echo "✗ build-macos-arm64-dmg.sh needs a native Apple Silicon Mac (found $(uname -s) $(uname -m))." >&2
  exit 1
fi
export S2RS_TARGET_ARCH=arm64
exec bash "${SCRIPT_DIR}/build-desktop.sh" "$@"
