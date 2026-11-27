import tempfile
import unittest
from pathlib import Path

from ticketing.composition import AppContext
from ticketing.identity.dto import LoginCommand
from ticketing.seed import seed_demo
from ticketing.shared.dto import PageRequest
from ticketing.shared.types import EventId, EventStatus, RegistrationStatus

from tests.support import NOW


class FixedClock:
    def __init__(self, now) -> None:
        self._now = now

    def now(self):
        return self._now


class SeedTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.app = AppContext(
            db_path=Path(self.tmp.name) / "seed.db",
            backup_dir=Path(self.tmp.name) / "backups",
            secret="seed-secret",
            clock=FixedClock(NOW),
        )
        self.app.initialize()

    def test_seed_is_idempotent_and_creates_demo_world(self) -> None:
        first = seed_demo(self.app)
        second = seed_demo(self.app)

        self.assertEqual(first["featured_event_id"], second["featured_event_id"])
        self.assertEqual(first["ended_event_id"], second["ended_event_id"])

        with self.app.open_scope() as scope:
            for account in (
                "admin",
                "org",
                "org2",
                "inspector",
                "alice",
                "bob",
                "carol",
                "dave",
                "erin",
            ):
                self.assertIsNotNone(scope.users.find_user_by_account(account))

            featured = scope.events.get(
                EventId(first["featured_event_id"])
            )
            self.assertEqual(featured.status, EventStatus.PUBLISHED)
            sessions = scope.sessions.list_by_event(featured.id)
            records = scope.registrations.list_by_session(sessions[0].id)
            self.assertEqual(len(records), 4)
            self.assertEqual(
                sorted(record.status for record in records),
                sorted(
                    [
                        RegistrationStatus.CHECKED_IN,
                        RegistrationStatus.REGISTERED,
                        RegistrationStatus.REGISTERED,
                        RegistrationStatus.WAITLISTED,
                    ]
                ),
            )

            ended = scope.events.get(EventId(first["ended_event_id"]))
            self.assertEqual(ended.status, EventStatus.ENDED)

            alice = scope.users.find_user_by_account("alice")
            self.assertTrue(scope.notifications.list_messages(alice.id))
            self.assertEqual(
                scope.access.list_pending_applications(PageRequest()).total, 1
            )
            admin = scope.auth.login(
                LoginCommand("admin", "Admin1234", "127.0.0.1", NOW)
            ).actor
            self.assertEqual(
                scope.social.list_pending_reports(admin, PageRequest()).total,
                1,
            )
            self.assertEqual(
                scope.export_requests.list_pending(PageRequest()).total, 1
            )


if __name__ == "__main__":
    unittest.main()
