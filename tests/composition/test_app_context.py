import tempfile
import unittest
from datetime import timedelta
from decimal import Decimal
from pathlib import Path

from ticketing.attendance.dto import CheckInOutcome
from ticketing.catalog.dto import CreateEventCommand, SessionDraft, TicketTypeDraft
from ticketing.composition import AppContext
from ticketing.identity.dto import LoginCommand, RegisterUserCommand
from ticketing.identity.domain import User
from ticketing.registration.dto import RegisterCommand, RegistrationOutcomeStatus
from ticketing.shared.errors import ValidationError
from ticketing.shared.types import (
    EventStatus,
    ExportScope,
    Role,
    UserId,
)

from tests.support import NOW

PASSWORD = "Passw0rd!"


class FixedClock:
    def __init__(self, now) -> None:
        self._now = now

    def now(self):
        return self._now


class AppContextTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.app = AppContext(
            db_path=Path(self.tmp.name) / "app.db",
            backup_dir=Path(self.tmp.name) / "backups",
            secret="test-secret",
            clock=FixedClock(NOW),
        )
        self.app.initialize()
        self.app.seed_admin("admin", "Admin1234", NOW)

    def _login(self, scope, account: str, password: str = PASSWORD):
        return scope.auth.login(
            LoginCommand(account, password, "127.0.0.1", NOW)
        )

    def _register(self, scope, account: str):
        return scope.auth.register(
            RegisterUserCommand(
                account=account,
                password=PASSWORD,
                display_name=account,
                phone="13800000000",
                now=NOW,
            )
        )

    def _bootstrap_users(self):
        with self.app.open_scope() as scope:
            admin = self._login(scope, "admin", "Admin1234").actor
            organizer = self._register(scope, "org")
            scope.account_admin.change_role(
                organizer.id, Role.ORGANIZER, True, admin, NOW
            )
            alice = self._register(scope, "alice")
            inspector = self._register(scope, "inspector")
            scope.account_admin.change_role(
                inspector.id, Role.INSPECTOR, True, admin, NOW
            )
        return organizer.id, alice.id, inspector.id

    def test_end_to_end_event_registration_checkin_and_notification(self) -> None:
        organizer_id, alice_id, inspector_id = self._bootstrap_users()

        with self.app.open_scope() as scope:
            organizer = self._login(scope, "org").actor
            event = scope.authoring.create_draft(
                CreateEventCommand(
                    title="城市音乐会",
                    category="音乐",
                    location="中心广场",
                    description="简介",
                    cover_url=None,
                    sale_start_at=NOW - timedelta(hours=1),
                    registration_deadline=NOW + timedelta(hours=1),
                    sessions=(
                        SessionDraft(
                            start_at=NOW + timedelta(hours=2),
                            end_at=NOW + timedelta(hours=4),
                            location="中心广场",
                            capacity=5,
                            ticket_types=(
                                TicketTypeDraft(
                                    name="普通票",
                                    price=Decimal("10.00"),
                                    quota=5,
                                ),
                            ),
                        ),
                    ),
                    now=NOW,
                ),
                organizer,
            )
            scope.authoring.submit_for_review(event.id, organizer, NOW)
            admin = self._login(scope, "admin", "Admin1234").actor
            scope.review.approve(event.id, "通过", admin, NOW)
            session = scope.sessions.list_by_event(event.id)[0]
            scope.session_admin.assign_inspector(
                session.id, inspector_id, organizer, NOW
            )

        with self.app.open_scope() as scope:
            alice = self._login(scope, "alice").actor
            outcome = scope.registration.register(
                RegisterCommand(
                    event_id=event.id,
                    session_id=session.id,
                    ticket_type_id=session.ticket_types[0].id,
                    beneficiaries=(alice_id,),
                    request_id="flow-1",
                    now=NOW,
                ),
                alice,
            ).outcomes[0]
            self.assertEqual(
                outcome.status, RegistrationOutcomeStatus.REGISTERED
            )
            raw = scope.registration.show_ticket(
                outcome.registration_id, alice, NOW
            )
            inspector = self._login(scope, "inspector").actor
            checked = scope.checkin.scan(raw, session.id, inspector, NOW)
            self.assertIs(checked.outcome, CheckInOutcome.CHECKED_IN)

        with self.app.open_scope() as scope:
            organizer = self._login(scope, "org").actor
            stats = scope.reporting.statistics(None, session.id, organizer)
            self.assertEqual(stats.checked_in, 1)
            file = scope.reporting.export_roster(
                event.id, "csv", ExportScope.MASKED, organizer, NOW
            )
            text = file.content.decode("utf-8-sig")
        self.assertIn("138****0000", text)

        relay = self.app.relay_outbox(NOW)
        self.assertGreaterEqual(relay.success, 2)
        with self.app.open_scope() as scope:
            alice_messages = scope.notifications.list_messages(UserId(alice_id))
            organizer_messages = scope.notifications.list_messages(
                UserId(organizer_id)
            )
        self.assertTrue(alice_messages)
        self.assertTrue(organizer_messages)

    def test_seed_admin_rejects_weak_password(self) -> None:
        for password in ("123", "", "abcdefgh"):
            with self.subTest(password=password):
                with self.assertRaises(ValidationError):
                    self.app.seed_admin("weakadmin", password, NOW)
        with self.app.open_scope() as scope:
            self.assertIsNone(scope.users.find_user_by_account("weakadmin"))

    def test_scope_rolls_back_on_error(self) -> None:
        with self.assertRaises(RuntimeError):
            with self.app.open_scope() as scope:
                scope.users.add_user(
                    User(
                        id=UserId("ghost"),
                        account="ghost",
                        display_name="Ghost",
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
                raise RuntimeError("boom")

        with self.app.open_scope() as scope:
            self.assertIsNone(scope.users.find_user_by_account("ghost"))


if __name__ == "__main__":
    unittest.main()
