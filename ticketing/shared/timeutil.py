"""UTC 时间工具：存储与比较统一用带时区 UTC。"""

from __future__ import annotations

from datetime import datetime, timezone


def ensure_utc(value: datetime) -> datetime:
    if value.tzinfo is None:
        raise ValueError("datetime 必须带时区")
    return value.astimezone(timezone.utc)


def to_iso(value: datetime) -> str:
    return ensure_utc(value).isoformat()


def from_iso(text: str) -> datetime:
    return ensure_utc(datetime.fromisoformat(text))


def utc_now() -> datetime:
    return datetime.now(timezone.utc)
