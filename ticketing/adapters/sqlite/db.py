"""SQLite 连接、建库与事务边界。"""

from __future__ import annotations

import sqlite3
from pathlib import Path


class Database:
    def __init__(self, path: str | Path) -> None:
        self.path = str(path)

    def connect(self) -> sqlite3.Connection:
        if self.path != ":memory:":
            Path(self.path).parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(self.path, timeout=5.0, isolation_level=None)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON")
        conn.execute("PRAGMA busy_timeout = 5000")
        conn.execute("PRAGMA journal_mode = WAL")
        return conn

    def initialize(self) -> None:
        schema = Path(__file__).with_name("schema.sql").read_text(encoding="utf-8")
        conn = self.connect()
        try:
            conn.executescript(schema)
        finally:
            conn.close()


class SqliteUnitOfWork:
    """一个用例一个事务；进入时立即取写锁，避免并发写升级死锁。"""

    def __init__(self, database: Database) -> None:
        self._database = database
        self.conn: sqlite3.Connection | None = None
        self._finished = False

    def __enter__(self) -> "SqliteUnitOfWork":
        self.conn = self._database.connect()
        self.conn.execute("BEGIN IMMEDIATE")
        self._finished = False
        return self

    def __exit__(self, exc_type, exc, tb) -> bool | None:
        try:
            if exc_type is None:
                self.commit()
            else:
                self.rollback()
        finally:
            if self.conn is not None:
                self.conn.close()
                self.conn = None
        return False

    def commit(self) -> None:
        if self.conn is not None and not self._finished:
            self.conn.execute("COMMIT")
            self._finished = True

    def rollback(self) -> None:
        if self.conn is not None and not self._finished:
            self.conn.execute("ROLLBACK")
            self._finished = True
