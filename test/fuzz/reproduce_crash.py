"""复现模糊测试崩溃用例。

用法：
    python test/fuzz/reproduce_crash.py test/fuzz/artifacts/crash-<hash>

读取 libFuzzer 产生的输入文件，重放 fuzz_price.py 中的调用链：
handlers._decimal(raw) -> catalog.services._validate_ticket(...)。
"""
from __future__ import annotations

import sys
import traceback
from pathlib import Path

from ticketing.catalog.services import _validate_ticket
from ticketing.web.handlers import _decimal


def main() -> int:
    if len(sys.argv) != 2:
        print("usage: python test/fuzz/reproduce_crash.py <crash-file>")
        return 2
    raw_bytes = Path(sys.argv[1]).read_bytes()
    raw = raw_bytes.decode("utf-8", errors="replace")
    print(f"input bytes: {raw_bytes!r}")
    print(f"input text : {raw!r}")
    try:
        price = _decimal(raw)
        print(f"_decimal -> {price!r} (finite={price.is_finite() if price is not None else None})")
        _validate_ticket("普通票", price, 5)  # type: ignore[arg-type]
        print("no exception")
        return 0
    except Exception:
        traceback.print_exc()
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
