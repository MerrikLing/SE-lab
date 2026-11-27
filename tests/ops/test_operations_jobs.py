import sqlite3
import tempfile
import unittest
from datetime import timedelta
from pathlib import Path

from ticketing.adapters.backup import SqliteBackupService
from ticketing.adapters.sqlite.db import Database, SqliteUnitOfWork
from ticketing.ops.scheduler import ScheduledTask, Scheduler
from ticketing.shared.dto import BackupResult, JobReport
from ticketing.adapters.sqlite.notification_repo import SqliteNotificationRepository
from ticketing.adapters.sqlite.operations_read import SqliteOperationsReadPort
from ticketing.adapters.sqlite.outbox_repo import SqliteOutboxRepository
from ticketing.adapters.sqlite.user_repo import SqliteUserRepository
from ticketing.identity.domain import User
from ticketing.notification.services import NotificationService
from ticketing.ops.services import OperationsJobService
from ticketing.shared.dto import DomainEvent
from ticketing.shared.types import Role, UserId

from tests.support import NOW


class _Scope:
    def __init__(self, db: Database) -> None:
        self._uow = SqliteUnitOfWork(db)

    def __enter__(self):
        self._uow.__enter__()
        conn = self._uow.conn
        self.outbox = SqliteOutboxRepository(conn)
        self.notification = NotificationService(
            repo=SqliteNotificationRepository(conn),
            read=SqliteOperationsReadPort(conn),
        )
        return self

    def __exit__(self, exc_type, exc, tb):
        return self._uow.__exit__(exc_type, exc, tb)


class OperationsJobServiceTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.db_path = Path(self.tmp.name) / "ops.db"
        self.db = Database(self.db_path)
        self.db.initialize()
        with SqliteUnitOfWork(self.db) as uow:
            SqliteUserRepository(uow.conn).add_user(
                User(
                    id=UserId("alice"),
                    account="alice",
                    display_name="Alice",
                    password_hash="x",
                    phone="",
                    roles={Role.PARTICIPANT},
                    is_active=True,
                    failed_login_count=0,
                    locked_until=None,
                    created_at=NOW,
                    version=0,
                )
            )
        self.service = OperationsJobService(
            scope_factory=lambda: _Scope(self.db),
            backup_service=SqliteBackupService(
                self.db_path, Path(self.tmp.name) / "backups"
            ),
        )

    def enqueue(self, payload: dict, event_type: str = "RegistrationConfirmed"):
        with SqliteUnitOfWork(self.db) as uow:
            SqliteOutboxRepository(uow.conn).enqueue(
                DomainEvent(event_type, NOW, payload)
            )

    def confirmed_payload(self) -> dict:
        return {
            "registration_id": "r1",
            "event_id": "e1",
            "event_title": "城市音乐会",
            "session_id": "s1",
            "session_time": "2026-01-10T14:00:00+00:00",
            "ticket_type": "普通票",
            "participant_id": "alice",
            "seat_no": "1",
        }

    def test_relay_publishes_message(self) -> None:
        self.enqueue(self.confirmed_payload())

        report = self.service.relay_outbox(NOW)

        self.assertEqual((report.success, report.failed), (1, 0))
        with SqliteUnitOfWork(self.db) as uow:
            messages = SqliteNotificationRepository(uow.conn).list_messages(
                UserId("alice")
            )
            pending = SqliteOutboxRepository(uow.conn).fetch_pending(10, NOW)
        self.assertEqual(len(messages), 1)
        self.assertEqual(pending, [])

    def test_relay_is_idempotent(self) -> None:
        self.enqueue(self.confirmed_payload())
        self.service.relay_outbox(NOW)
        second = self.service.relay_outbox(NOW)

        self.assertEqual((second.success, second.failed), (0, 0))

    def test_failed_delivery_is_retried_later(self) -> None:
        self.enqueue({"event_id": "e1"})

        report = self.service.relay_outbox(NOW)

        self.assertEqual((report.success, report.failed), (0, 1))
        with SqliteUnitOfWork(self.db) as uow:
            pending = SqliteOutboxRepository(uow.conn).fetch_pending(
                10, NOW
            )
            later = SqliteOutboxRepository(uow.conn).fetch_pending(
                10, NOW + timedelta(minutes=1)
            )
        self.assertEqual(pending, [])
        self.assertEqual(len(later), 1)
        self.assertIsNotNone(later[0].last_error)
        self.assertEqual(later[0].attempts, 1)

        second = self.service.relay_outbox(NOW)
        self.assertEqual((second.success, second.failed), (0, 0))

    def test_backup_retries_once_before_failing(self) -> None:
        class FlakyBackup:
            def __init__(self) -> None:
                self.calls = 0

            def backup(self, now):
                self.calls += 1
                if self.calls == 1:
                    raise RuntimeError("disk busy")
                return BackupResult(now, "ok", 1)

        flaky = FlakyBackup()
        service = OperationsJobService(
            scope_factory=lambda: _Scope(self.db),
            backup_service=flaky,
        )

        report = service.backup(NOW)

        self.assertEqual((report.success, report.failed), (1, 0))
        self.assertEqual(flaky.calls, 2)

    def test_backup_copies_database(self) -> None:
        report = self.service.backup(NOW)

        self.assertEqual((report.success, report.failed), (1, 0))
        files = list((Path(self.tmp.name) / "backups").glob("*.db"))
        self.assertEqual(len(files), 1)
        restored = sqlite3.connect(files[0])
        try:
            count = restored.execute("SELECT COUNT(*) FROM app_user").fetchone()[0]
        finally:
            restored.close()
        self.assertEqual(count, 1)


class SchedulerTest(unittest.TestCase):
    def test_failed_job_report_is_logged(self) -> None:
        scheduler = Scheduler([])
        task = ScheduledTask(
            "backup",
            timedelta(seconds=1),
            lambda: JobReport(success=0, failed=1, details=("disk",)),
        )

        with self.assertLogs("ticketing.ops.scheduler", level="ERROR") as logs:
            scheduler._run_task(task)

        self.assertIn("backup", logs.output[0])


if __name__ == "__main__":
    unittest.main()
