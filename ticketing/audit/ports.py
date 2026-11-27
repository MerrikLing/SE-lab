from __future__ import annotations

from typing import Protocol

from ticketing.shared.audit import AuditEntry
from ticketing.shared.dto import AuditFilter, Page


class AuditRepository(Protocol):
    def append(self, entry: AuditEntry) -> None: ...
    def search(self, flt: AuditFilter) -> Page[AuditEntry]: ...
