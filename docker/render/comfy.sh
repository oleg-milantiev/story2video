#!/usr/bin/env bash
# comfy.sh — run the comfy CLI from the project root.
#
# Resolves the project root relative to this script's location,
# then invokes comfy/main.py so the package imports work correctly.
set -euo pipefail

# Resolve project root relative to this script
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
export COMFY_ROOT="$SCRIPT_DIR"

exec python3 "$COMFY_ROOT/comfy/main.py" "$@"
