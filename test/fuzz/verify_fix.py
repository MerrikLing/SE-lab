"""验证 2.3 修复：2.2 模糊测试崩溃输入 sNaN 现在应被 ValidationError 拒绝。"""
from __future__ import annotations

import sys
from pathlib import Path

from ticketing.catalog.services import _validate_ticket
from ticketing.shared.errors import ValidationError
from ticketing.web.handlers import _decimal


def main() -> int:
    path = Path(sys.argv[1])
    raw = path.read_bytes().decode("utf-8", errors="replace")
    try:
        price = _decimal(raw)
        _validate_ticket("普通票", price, 5)  # type: ignore[arg-type]
    except ValidationError as exc:
        print(f"FIXED: input={raw!r} rejected with ValidationError: {exc}")
        return 0
    print(f"UNEXPECTED: input={raw!r} was accepted")
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
