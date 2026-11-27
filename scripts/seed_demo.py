"""兼容入口：在仓库根目录执行 python scripts/seed_demo.py。"""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from ticketing.cli import main  # noqa: E402


if __name__ == "__main__":
    raise SystemExit(main(["seed"]))
