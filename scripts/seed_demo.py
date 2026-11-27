"""兼容入口：在仓库根目录执行 python scripts/seed_demo.py。"""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from ticketing.composition import AppContext  # noqa: E402
from ticketing.seed import seed_demo  # noqa: E402


def main() -> int:
    app = AppContext()
    app.initialize()
    summary = seed_demo(app)
    print("演示数据已写入：")
    for account in summary["accounts"]:
        print(" -", account)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
