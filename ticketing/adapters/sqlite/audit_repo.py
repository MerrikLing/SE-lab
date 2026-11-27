"""审计日志仓储：只追加，无 update/delete。"""

from __future__ import annotations

import json
import sqlite3

from ticketing.shared.audit import AuditEntry
from ticketing.shared.dto import AuditFilter, Page
from ticketing.shared.timeutil import from_iso, to_iso
from ticketing.shared.types import AuditResult, Role, UserId


class SqliteAuditRepository:
    def __init__(self, conn: sqlite3.Connection) -> None:
        self._conn = conn

    def append(self, entry: AuditEntry) -> None:
        self._conn.execute(
            """
            INSERT INTO audit_entry
              (id, at, actor_id, actor_account, actor_role, action,
               target_type, target_id, before_json, after_json, result, ip)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                entry.id,
                to_iso(entry.at),
                str(entry.actor_id) if entry.actor_id else None,
                entry.actor_account,
                entry.actor_role.value if entry.actor_role else None,
                entry.action,
                entry.target_type,
                entry.target_id,
                _dump(entry.before),
                _dump(entry.after),
                entry.result.value,
                entry.ip,
            ),
        )

    def search(self, flt: AuditFilter) -> Page[AuditEntry]:
        clauses: list[str] = []
        params: list[object] = []
        if flt.from_at is not None:
            clauses.append("at >= ?")
            params.append(to_iso(flt.from_at))
        if flt.to_at is not None:
            clauses.append("at <= ?")
            params.append(to_iso(flt.to_at))
        if flt.actor_id is not None:
            clauses.append("actor_id = ?")
            params.append(str(flt.actor_id))
        if flt.target_type is not None:
            clauses.append("target_type = ?")
            params.append(flt.target_type)
        if flt.target_id is not None:
            clauses.append("target_id = ?")
            params.append(flt.target_id)

        where = f" WHERE {' AND '.join(clauses)}" if clauses else ""
        total = self._conn.execute(
            f"SELECT COUNT(*) FROM audit_entry{where}", params
        ).fetchone()[0]

        page = max(flt.page.page, 1)
        size = max(flt.page.size, 1)
        rows = self._conn.execute(
            f"SELECT * FROM audit_entry{where} ORDER BY at DESC, id DESC LIMIT ? OFFSET ?",
            [*params, size, (page - 1) * size],
        ).fetchall()
        return Page(
            items=[_to_entry(row) for row in rows],
            total=total,
            page=page,
            size=size,
        )


def _dump(value: object | None) -> str | None:
    if value is None:
        return None
    return json.dumps(value, ensure_ascii=False, default=str, sort_keys=True)


def _load(text: str | None) -> dict[str, object] | None:
    if text is None:
        return None
    return json.loads(text)


def _to_entry(row: sqlite3.Row) -> AuditEntry:
    return AuditEntry(
        id=row["id"],
        at=from_iso(row["at"]),
        actor_id=UserId(row["actor_id"]) if row["actor_id"] else None,
        actor_account=row["actor_account"],
        actor_role=Role(row["actor_role"]) if row["actor_role"] else None,
        action=row["action"],
        target_type=row["target_type"],
        target_id=row["target_id"],
        before=_load(row["before_json"]),
        after=_load(row["after_json"]),
        result=AuditResult(row["result"]),
        ip=row["ip"],
    )
