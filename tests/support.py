"""服务层测试基座：临时 SQLite + 真实适配器 + 内存时钟。

放在 tests 根目录，供各模块测试复用；不依赖任何业务测试数据。
"""

from __future__ import annotations

import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path

from ticketing.adapters.auth import HashedTokenService, Pbkdf2PasswordHasher
from ticketing.adapters.sqlite.access_repo import SqliteAccessRepository
from ticketing.adapters.sqlite.audit_repo import SqliteAuditRepository
from ticketing.adapters.sqlite.db import Database, SqliteUnitOfWork
from ticketing.adapters.sqlite.user_repo import SqliteUserRepository
from ticketing.audit.service import AuditService
from ticketing.identity.domain import User
from ticketing.identity.dto import LoginCommand, LoginResult, RegisterUserCommand
from ticketing.identity.services import AuthService
from ticketing.shared.context import ActorContext
from ticketing.shared.types import Role

NOW = datetime(2026, 1, 1, 12, 0, tzinfo=timezone.utc)
PASSWORD = "passw0rd"


class RecordingOutbox:
    def __init__(self) -> None:
        self.events: list = []

    def enqueue(self, event) -> None:
        self.events.append(event)

    def fetch_pending(self, limit, now):
        return []

    def mark_published(self, outbox_id, now) -> None:
        pass

    def mark_failed(self, outbox_id, error, next_at) -> None:
        pass


class ServiceTestCase(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.db = Database(Path(self.tmp.name) / "test.db")
        self.db.initialize()
        self.uow = SqliteUnitOfWork(self.db)
        self.uow.__enter__()
        self.addCleanup(self.uow.__exit__, None, None, None)

        self.failures: list = []
        self.audit = AuditService(
            SqliteAuditRepository(self.uow.conn),
            failure_writer=self.failures.append,
        )
        self.users = SqliteUserRepository(self.uow.conn)
        self.access = SqliteAccessRepository(self.uow.conn)
        self.hasher = Pbkdf2PasswordHasher(iterations=1000)
        self.tokens = HashedTokenService(self.users)
        self.auth = AuthService(
            users=self.users,
            access=self.access,
            hasher=self.hasher,
            tokens=self.tokens,
            audit=self.audit,
        )

    def register(self, account: str = "alice", password: str = PASSWORD) -> User:
        return self.auth.register(
            RegisterUserCommand(
                account=account,
                password=password,
                display_name=account.title(),
                phone="13800000000",
                now=NOW,
            )
        )

    def make_user(self, account: str, role: Role = Role.PARTICIPANT) -> User:
        user = self.register(account)
        user.roles = {role}
        self.users.save_user(user)
        return user

    def actor_for(self, user: User) -> ActorContext:
        return ActorContext(user_id=user.id, roles=frozenset(user.roles))

    def login(
        self, account: str = "alice", password: str = PASSWORD, now: datetime = NOW
    ) -> LoginResult:
        return self.auth.login(
            LoginCommand(account=account, password=password, ip="127.0.0.1", now=now)
        )
