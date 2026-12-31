#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$SCRIPT_DIR"

echo ""
echo "============================================"
echo "  Dicto - macOS Setup"
echo "============================================"
echo ""

if ! command -v python3 >/dev/null 2>&1; then
    echo "[ERROR] python3 is not installed. Install Python 3.10+ (e.g. brew install python@3.12 python-tk@3.12)."
    exit 1
fi

if [ ! -x "$SCRIPT_DIR/venv/bin/python" ]; then
    echo "Creating virtual environment in venv/ ..."
    python3 -m venv "$SCRIPT_DIR/venv"
fi

"$SCRIPT_DIR/venv/bin/python" "$SCRIPT_DIR/setup_dicto.py" "$@"

echo ""
echo "Setup complete! Remember to grant macOS permissions in System Settings -> Privacy & Security:"
echo "  - Microphone (for dictation)"
echo "  - Accessibility (for global hotkeys & Cmd+V paste)"
echo "  - Screen Recording (optional, for Liquid Glass backdrop)"
echo ""
echo "Run ./start_dicto.sh to start Dicto."
