import unittest
from datetime import timedelta

from ticketing.adapters.sqlite.notification_repo import SqliteNotificationRepository
from ticketing.notification.services import NotificationService
from ticketing.shared.dto import DomainEvent, SaleWindow
from ticketing.shared.errors import PermissionDenied
from ticketing.shared.types import EventId, NotificationType, Role

from tests.support import NOW, ServiceTestCase


class FakeOperationsRead:
    def __init__(self) -> None:
        self.affected: list = []
        self.favorites: dict = {}
        self.sales: list = []

    def sessions_to_settle(self, now):
        return []

    def events_to_close(self, now):
        return []

    def events_entering_sale(self, now, until):
        return self.sales

    def favorited_user_ids(self, event_id):
        return self.favorites.get(str(event_id), [])

    def event_affected_user_ids(self, event_id):
        return self.affected

    def assigned_sessions(self, inspector_id):
        return []


class NotificationServiceTest(ServiceTestCase):
    def setUp(self) -> None:
        super().setUp()
        self.alice = self.make_user("alice")
        self.bob = self.make_user("bob")
        self.organizer = self.make_user("org", Role.ORGANIZER)
        self.repo = SqliteNotificationRepository(self.uow.conn)
        self.read = FakeOperationsRead()
        self.service = NotificationService(repo=self.repo, read=self.read)

    def confirmed_event(self) -> DomainEvent:
        return DomainEvent(
            event_type="RegistrationConfirmed",
            occurred_at=NOW,
            payload={
                "registration_id": "r1",
                "event_id": "e1",
                "event_title": "城市音乐会",
                "session_id": "s1",
                "session_time": "2026-01-10T14:00:00+00:00",
                "ticket_type": "普通票",
                "participant_id": str(self.alice.id),
                "seat_no": "1",
            },
        )

    def test_registration_confirmed_creates_message(self) -> None:
        created = self.service.handle_event(self.confirmed_event(), NOW)

        self.assertEqual(created, 1)
        messages = self.repo.list_messages(self.alice.id)
        self.assertEqual(len(messages), 1)
        self.assertEqual(messages[0].type, NotificationType.REGISTRATION_SUCCESS)
        self.assertIn("城市音乐会", messages[0].payload["body"])
        self.assertEqual(messages[0].dedupe_key, "registration:r1:success")

    def test_duplicate_event_is_deduped(self) -> None:
        self.service.handle_event(self.confirmed_event(), NOW)
        created = self.service.handle_event(self.confirmed_event(), NOW)

        self.assertEqual(created, 0)
        self.assertEqual(len(self.repo.list_messages(self.alice.id)), 1)

    def test_event_cancelled_notifies_all_affected_users(self) -> None:
        self.read.affected = [self.alice.id, self.bob.id]
        event = DomainEvent(
            event_type="EventCancelled",
            occurred_at=NOW,
            payload={"event_id": "e1", "event_title": "城市音乐会"},
        )

        self.assertEqual(self.service.handle_event(event, NOW), 2)
        self.assertEqual(len(self.repo.list_messages(self.alice.id)), 1)
        self.assertEqual(len(self.repo.list_messages(self.bob.id)), 1)
        self.assertEqual(self.service.handle_event(event, NOW), 0)

    def test_review_result_targets_organizer(self) -> None:
        event = DomainEvent(
            event_type="ReviewDecided",
            occurred_at=NOW,
            payload={
                "event_id": "e1",
                "event_title": "城市音乐会",
                "organizer_id": str(self.organizer.id),
                "approved": "false",
                "comment": "信息不完整",
                "revision": "2",
            },
        )

        self.assertEqual(self.service.handle_event(event, NOW), 1)
        message = self.repo.list_messages(self.organizer.id)[0]
        self.assertEqual(message.type, NotificationType.REVIEW_RESULT)
        self.assertIn("信息不完整", message.payload["body"])
        self.assertEqual(message.dedupe_key, "event:e1:review:2")

    def test_report_resolved_targets_reporter(self) -> None:
        event = DomainEvent(
            event_type="ReportResolved",
            occurred_at=NOW,
            payload={
                "report_id": "rep1",
                "event_id": "e1",
                "event_title": "城市音乐会",
                "reporter_id": str(self.alice.id),
                "result": "unlisted",
            },
        )

        self.assertEqual(self.service.handle_event(event, NOW), 1)
        message = self.repo.list_messages(self.alice.id)[0]
        self.assertEqual(message.type, NotificationType.REPORT_RESOLVED)

    def test_unknown_event_is_ignored(self) -> None:
        event = DomainEvent("SomethingElse", NOW, {})
        self.assertEqual(self.service.handle_event(event, NOW), 0)

    def test_mark_read_requires_owner(self) -> None:
        self.service.handle_event(self.confirmed_event(), NOW)
        message = self.repo.list_messages(self.alice.id)[0]

        self.assertTrue(
            self.service.mark_read(
                message.id, self.actor_for(self.alice), NOW
            )
        )
        self.assertIsNotNone(
            self.repo.list_messages(self.alice.id)[0].read_at
        )
        with self.assertRaises(PermissionDenied):
            self.service.mark_read(
                message.id, self.actor_for(self.bob), NOW
            )

    def test_sale_reminder_is_deduped(self) -> None:
        self.read.sales = [
            SaleWindow(
                event_id=EventId("e1"),
                sale_start_at=NOW + timedelta(minutes=30),
                event_title="城市音乐会",
            )
        ]
        self.read.favorites = {"e1": [self.alice.id]}

        self.assertEqual(self.service.send_sale_reminders(NOW), 1)
        self.assertEqual(self.service.send_sale_reminders(NOW), 0)
        message = self.repo.list_messages(self.alice.id)[0]
        self.assertEqual(message.type, NotificationType.SALE_REMINDER)
        self.assertIn("城市音乐会", message.payload["body"])
        self.assertEqual(message.dedupe_key, f"event:e1:sale:{self.alice.id}")


if __name__ == "__main__":
    unittest.main()
