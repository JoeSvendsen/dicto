"""Тонкая совместимая обёртка запуска Dicto (без import side-effects)."""

import sys
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from dicto.app import main

if __name__ == "__main__":
    raise SystemExit(main())
