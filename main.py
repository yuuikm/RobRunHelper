from __future__ import annotations

import sys
from pathlib import Path

if not getattr(sys, "frozen", False):
    src_dir = Path(__file__).resolve().parent / "src"
    if str(src_dir) not in sys.path:
        sys.path.insert(0, str(src_dir))

from rob_run_bot.gui import run_app

if __name__ == "__main__":
    run_app()
