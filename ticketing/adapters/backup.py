"""SQLite 每日备份适配器。"""

from __future__ import annotations

import sqlite3
from datetime import datetime
from pathlib import Path

from ticketing.shared.dto import BackupResult


class SqliteBackupService:
    def __init__(self, db_path: str | Path, backup_dir: str | Path) -> None:
        self._db_path = str(db_path)
        self._backup_dir = Path(backup_dir)

    def backup(self, now: datetime) -> BackupResult:
        self._backup_dir.mkdir(parents=True, exist_ok=True)
        target = self._backup_dir / f"app-{now.strftime('%Y%m%dT%H%M%S%f')}.db"
        source = sqlite3.connect(self._db_path)
        destination = sqlite3.connect(str(target))
        try:
            source.backup(destination)
        finally:
            destination.close()
            source.close()
        return BackupResult(
            created_at=now,
            path=str(target),
            size_bytes=target.stat().st_size,
        )
