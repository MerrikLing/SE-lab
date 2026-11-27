import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path

from ticketing.adapters.sqlite.audit_repo import SqliteAuditRepository
from ticketing.adapters.sqlite.db import Database, SqliteUnitOfWork
from ticketing.audit.service import AuditService
from ticketing.shared.audit import AuditEntry, new_audit_entry
from ticketing.shared.context import SYSTEM_ACTOR, ActorContext
from ticketing.shared.dto import AuditFilter
from ticketing.shared.errors import PermissionDenied, ValidationError
from ticketing.shared.types import AuditResult, Role, UserId

NOW = datetime(2026, 1, 1, 12, 0, tzinfo=timezone.utc)


def entry(action: str, target_id: str = "e1") -> AuditEntry:
    return new_audit_entry(
        action=action,
        actor=SYSTEM_ACTOR,
        target_type="event",
        target_id=target_id,
        now=NOW,
    )


class _UnusedRepository:
    def append(self, _entry: AuditEntry) -> None:
        raise AssertionError("failure audit must not touch the business transaction")

    def search(self, _flt: AuditFilter):
        raise AssertionError("not used")


class AuditEntryTest(unittest.TestCase):
    def test_entry_requires_actor_or_account(self) -> None:
        with self.assertRaises(ValidationError):
            AuditEntry(
                id="a1",
                at=NOW,
                actor_id=None,
                actor_account=None,
                actor_role=None,
                action="login",
                target_type="user",
                target_id="u1",
            )

    def test_new_entry_fills_actor_and_result(self) -> None:
        item = entry("event:create")
        self.assertEqual(item.result, AuditResult.SUCCESS)
        self.assertEqual(item.actor_id, UserId("system"))
        self.assertEqual(item.actor_role, Role.ADMIN)
        self.assertTrue(item.id)

    def test_multi_role_actor_uses_primary_role(self) -> None:
        actor = ActorContext(
            user_id=UserId("u1"),
            roles=frozenset({Role.PARTICIPANT, Role.ORGANIZER}),
        )
        item = new_audit_entry(
            action="event:create",
            actor=actor,
            target_type="event",
            target_id="e1",
            now=NOW,
        )
        self.assertEqual(item.actor_role, Role.ORGANIZER)


class AuditServiceTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.db = Database(Path(self.tmp.name) / "audit.db")
        self.db.initialize()

    def _service(self) -> AuditService:
        uow = SqliteUnitOfWork(self.db)
        uow.__enter__()
        self.addCleanup(uow.__exit__, None, None, None)
        return AuditService(SqliteAuditRepository(uow.conn))

    def test_record_success_and_query_by_actor(self) -> None:
        service = self._service()
        service.record_success(entry("event:create"))

        page = service.query(AuditFilter(), SYSTEM_ACTOR)
        self.assertEqual(page.total, 1)
        self.assertEqual(page.items[0].action, "event:create")
        self.assertEqual(page.items[0].result, AuditResult.SUCCESS)

    def test_query_requires_admin(self) -> None:
        service = self._service()
        participant = ActorContext(
            user_id=UserId("p1"), roles=frozenset({Role.PARTICIPANT})
        )
        with self.assertRaises(PermissionDenied):
            service.query(AuditFilter(), participant)

    def test_query_filters_by_target(self) -> None:
        service = self._service()
        service.record_success(entry("event:create", "e1"))
        service.record_success(entry("event:create", "e2"))

        page = service.query(AuditFilter(target_id="e2"), SYSTEM_ACTOR)
        self.assertEqual(page.total, 1)
        self.assertEqual(page.items[0].target_id, "e2")

    def test_failure_retries_then_succeeds_on_independent_writer(self) -> None:
        calls: list[AuditEntry] = []

        def flaky(item: AuditEntry) -> None:
            calls.append(item)
            if len(calls) == 1:
                raise RuntimeError("audit db busy")

        service = AuditService(_UnusedRepository(), failure_writer=flaky)
        service.record_failure(entry("login"))

        self.assertEqual(len(calls), 2)
        self.assertEqual(calls[0].result, AuditResult.FAILURE)

    def test_failure_writer_exhaustion_does_not_raise(self) -> None:
        def always_fail(_item: AuditEntry) -> None:
            raise RuntimeError("down")

        service = AuditService(_UnusedRepository(), failure_writer=always_fail)
        service.record_failure(entry("login"))


if __name__ == "__main__":
    unittest.main()
