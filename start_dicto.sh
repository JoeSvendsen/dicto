#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$SCRIPT_DIR"

if [ ! -x "$SCRIPT_DIR/venv/bin/python" ]; then
    echo "[ERROR] Virtual environment not found. Run ./install.sh first."
    exit 1
fi

exec "$SCRIPT_DIR/venv/bin/python" -m dicto "$@"
