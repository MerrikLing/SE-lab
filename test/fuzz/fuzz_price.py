"""Atheris 模糊测试目标：Web 价格字符串解析 -> 票种价格校验。

真实调用链：handlers._decimal(raw) -> catalog.services._validate_ticket(...)。
DomainError/ValidationError 是预期内的受控拒绝，捕获后视为正常；其他异常视为崩溃。
"""
from __future__ import annotations

import sys

import atheris

with atheris.instrument_imports():
    from ticketing.catalog.services import _validate_ticket
    from ticketing.shared.errors import DomainError
    from ticketing.web.handlers import _decimal


def TestOneInput(data: bytes) -> None:
    fdp = atheris.FuzzedDataProvider(data)
    raw = fdp.ConsumeUnicodeNoSurrogates(24)
    try:
        price = _decimal(raw)
        if price is None:
            return
        _validate_ticket("普通票", price, 5)
    except DomainError:
        return


if __name__ == "__main__":
    atheris.Setup(sys.argv, TestOneInput)
    atheris.Fuzz()
