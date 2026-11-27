import hashlib
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

from ticketing.adapters.auth import HashedTokenService, Pbkdf2PasswordHasher
from ticketing.adapters.sqlite.access_repo import SqliteAccessRepository
from ticketing.adapters.sqlite.audit_repo import SqliteAuditRepository
from ticketing.adapters.sqlite.db import Database, SqliteUnitOfWork
from ticketing.adapters.sqlite.user_repo import SqliteUserRepository
from ticketing.audit.service import AuditService
from ticketing.identity.dto import LoginCommand, RegisterUserCommand
from ticketing.identity.policies import PasswordPolicy
from ticketing.identity.services import AuthService
from ticketing.shared.context import ActorContext
from ticketing.shared.dto import PageRequest
from ticketing.shared.errors import (
    AccountLocked,
    AuthenticationError,
    ConflictError,
    PermissionDenied,
    ValidationError,
)
from ticketing.shared.types import (
    ApplicationStatus,
    AuditResult,
    Role,
    UserId,
)

NOW = datetime(2026, 1, 1, 12, 0, tzinfo=timezone.utc)
PASSWORD = "passw0rd"


class AuthServiceTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.db = Database(Path(self.tmp.name) / "auth.db")
        self.db.initialize()
        self.uow = SqliteUnitOfWork(self.db)
        self.uow.__enter__()
        self.addCleanup(self.uow.__exit__, None, None, None)
        self.failures: list = []
        self.users = SqliteUserRepository(self.uow.conn)
        self.access = SqliteAccessRepository(self.uow.conn)
        self.audit = AuditService(
            SqliteAuditRepository(self.uow.conn),
            failure_writer=self.failures.append,
        )
        self.hasher = Pbkdf2PasswordHasher(iterations=1000)
        self.tokens = HashedTokenService(self.users)
        self.service = AuthService(
            users=self.users,
            access=self.access,
            hasher=self.hasher,
            tokens=self.tokens,
            audit=self.audit,
            password_policy=PasswordPolicy(),
        )

    def register(self, account: str = "alice", password: str = PASSWORD):
        return self.service.register(
            RegisterUserCommand(
                account=account,
                password=password,
                display_name=account.title(),
                phone="13800000000",
                now=NOW,
            )
        )

    def login(self, password: str = PASSWORD, now: datetime = NOW):
        return self.service.login(
            LoginCommand(account="alice", password=password, ip="127.0.0.1", now=now)
        )

    def test_register_creates_participant_with_hashed_password(self) -> None:
        user = self.register()

        self.assertEqual(user.roles, {Role.PARTICIPANT})
        self.assertNotEqual(user.password_hash, PASSWORD)
        self.assertTrue(self.hasher.verify(PASSWORD, user.password_hash))
        self.assertEqual(self.users.find_user_by_account("alice").id, user.id)

    def test_register_rejects_duplicate_account(self) -> None:
        self.register()
        with self.assertRaises(ConflictError):
            self.register()

    def test_register_rejects_weak_password(self) -> None:
        with self.assertRaises(ValidationError):
            self.register(password="short")

    def test_login_returns_token_and_participant_actor(self) -> None:
        user = self.register()
        result = self.login()

        self.assertEqual(result.user.id, user.id)
        self.assertTrue(result.actor.has_role(Role.PARTICIPANT))
        token_hash = hashlib.sha256(result.token.encode("utf-8")).hexdigest()
        self.assertIsNotNone(self.users.get_auth_session(token_hash))

    def test_wrong_password_increments_failure_count(self) -> None:
        self.register()
        with self.assertRaises(AuthenticationError):
            self.login(password="wrongpass1")

        user = self.users.find_user_by_account("alice")
        self.assertEqual(user.failed_login_count, 1)
        self.assertEqual(self.failures[-1].result, AuditResult.FAILURE)

    def test_fifth_failure_locks_and_rejects_correct_password(self) -> None:
        self.register()
        for _ in range(5):
            with self.assertRaises(AuthenticationError):
                self.login(password="wrongpass1")

        with self.assertRaises(AccountLocked):
            self.login()

    def test_lock_expires_and_login_succeeds(self) -> None:
        self.register()
        for _ in range(5):
            with self.assertRaises(AuthenticationError):
                self.login(password="wrongpass1")

        result = self.login(now=NOW + timedelta(minutes=16))
        self.assertEqual(result.user.account, "alice")

    def test_idle_session_expires_after_thirty_minutes(self) -> None:
        self.register()
        result = self.login()

        self.assertIsNone(
            self.service.authenticate(result.token, NOW + timedelta(minutes=31))
        )

    def test_active_session_is_refreshed_by_use(self) -> None:
        self.register()
        result = self.login()

        self.assertIsNotNone(
            self.service.authenticate(result.token, NOW + timedelta(minutes=29))
        )
        self.assertIsNotNone(
            self.service.authenticate(result.token, NOW + timedelta(minutes=55))
        )

    def test_authenticate_carries_request_ip(self) -> None:
        self.register()
        result = self.login()

        actor = self.service.authenticate(
            result.token, NOW + timedelta(minutes=1), "10.0.0.7"
        )

        self.assertIsNotNone(actor)
        self.assertEqual(actor.ip, "10.0.0.7")

    def test_logout_revokes_session(self) -> None:
        self.register()
        result = self.login()

        self.service.logout(result.token)
        self.assertIsNone(self.service.authenticate(result.token, NOW + timedelta(minutes=1)))

    def test_apply_organizer_creates_pending_application(self) -> None:
        self.register()
        result = self.login()

        application = self.service.apply_organizer(result.actor, "想办活动", NOW)

        self.assertEqual(application.status, ApplicationStatus.SUBMITTED)
        page = self.access.list_pending_applications(PageRequest())
        self.assertEqual(page.total, 1)

    def test_apply_organizer_requires_participant(self) -> None:
        self.register()
        result = self.login()
        organizer = ActorContext(
            user_id=UserId("u2"), roles=frozenset({Role.ORGANIZER})
        )

        with self.assertRaises(PermissionDenied):
            self.service.apply_organizer(organizer, "想办活动", NOW)


if __name__ == "__main__":
    unittest.main()
