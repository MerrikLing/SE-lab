"""Atheris 模糊测试目标：HMAC 二维码验签。

真实调用链：HmacQrCodec.verify(raw, now)。InvalidTicket 是预期内的受控拒绝，
捕获后视为正常；其他异常视为崩溃。
"""
from __future__ import annotations

import sys
from datetime import datetime, timezone

import atheris

with atheris.instrument_imports():
    from ticketing.adapters.qr import HmacQrCodec
    from ticketing.shared.errors import InvalidTicket

NOW = datetime(2026, 1, 1, 12, 0, tzinfo=timezone.utc)
CODEC = HmacQrCodec(b"fuzz-secret")


def TestOneInput(data: bytes) -> None:
    fdp = atheris.FuzzedDataProvider(data)
    raw = fdp.ConsumeUnicodeNoSurrogates(256)
    try:
        CODEC.verify(raw, NOW)
    except InvalidTicket:
        return


if __name__ == "__main__":
    atheris.Setup(sys.argv, TestOneInput)
    atheris.Fuzz()
