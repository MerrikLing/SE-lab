"""活动编辑命令。放在独立模块，Web 适配器无需 import catalog 领域实体。"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime


@dataclass(frozen=True, slots=True)
class EventPatch:
    title: str | None = None
    description: str | None = None
    cover_url: str | None = None
    location: str | None = None
    start_at: datetime | None = None
    end_at: datetime | None = None
    sale_start_at: datetime | None = None
    registration_deadline: datetime | None = None
