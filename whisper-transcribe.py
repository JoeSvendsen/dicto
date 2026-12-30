"""Тонкая совместимая обёртка запуска CLI расшифровки файлов Dicto."""

import sys
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from dicto.transcribe.cli import main

if __name__ == "__main__":
    raise SystemExit(main())
