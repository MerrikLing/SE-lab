import json
import tempfile
import threading
import unittest
from datetime import timedelta
from decimal import Decimal
from pathlib import Path
from urllib.error import HTTPError
from urllib.parse import quote
from urllib.request import Request, urlopen

from ticketing.catalog.dto import CreateEventCommand, SessionDraft, TicketTypeDraft
from ticketing.composition import AppContext
from ticketing.identity.dto import LoginCommand, RegisterUserCommand
from ticketing.shared.types import Role
from ticketing.web.server import make_server

from tests.support import NOW

PASSWORD = "Passw0rd!"


class FixedClock:
    def __init__(self, now) -> None:
        self._now = now

    def now(self):
        return self._now


class ApiTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.app = AppContext(
            db_path=Path(self.tmp.name) / "api.db",
            backup_dir=Path(self.tmp.name) / "backups",
            secret="test-secret",
            clock=FixedClock(NOW),
        )
        self.app.initialize()
        self.app.seed_admin("admin", "Admin1234", NOW)
        self._seed()
        self.server = make_server(self.app, "127.0.0.1", 0)
        self.thread = threading.Thread(
            target=self.server.serve_forever, daemon=True
        )
        self.thread.start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)
        self.base = f"http://127.0.0.1:{self.server.server_address[1]}"

    def _seed(self) -> None:
        with self.app.open_scope() as scope:
            admin = scope.auth.login(
                LoginCommand("admin", "Admin1234", "127.0.0.1", NOW)
            ).actor
            organizer = scope.auth.register(
                RegisterUserCommand(
                    "org", PASSWORD, "Org", "13800000000", NOW
                )
            )
            scope.account_admin.change_role(
                organizer.id, Role.ORGANIZER, True, admin, NOW
            )
            alice = scope.auth.register(
                RegisterUserCommand(
                    "alice", PASSWORD, "Alice", "13800000000", NOW
                )
            )
            inspector = scope.auth.register(
                RegisterUserCommand(
                    "inspector", PASSWORD, "Inspector", "13800000000", NOW
                )
            )
            scope.account_admin.change_role(
                inspector.id, Role.INSPECTOR, True, admin, NOW
            )
            organizer_actor = scope.auth.login(
                LoginCommand("org", PASSWORD, "127.0.0.1", NOW)
            ).actor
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
                                    "普通票", Decimal("10.00"), 5
                                ),
                            ),
                        ),
                    ),
                    now=NOW,
                ),
                organizer_actor,
            )
            scope.authoring.submit_for_review(event.id, organizer_actor, NOW)
            scope.review.approve(event.id, "通过", admin, NOW)
            session = scope.sessions.list_by_event(event.id)[0]
            scope.session_admin.assign_inspector(
                session.id, inspector.id, organizer_actor, NOW
            )
        self.event_id = str(event.id)
        self.session_id = str(session.id)
        self.ticket_id = str(session.ticket_types[0].id)
        self.alice_id = str(alice.id)

    def call(self, method, path, body=None, token=None, headers=None):
        data = json.dumps(body).encode("utf-8") if body is not None else None
        request = Request(
            self.base + path,
            data=data,
            method=method,
            headers={
                "Content-Type": "application/json",
                **(headers or {}),
                **({"Authorization": f"Bearer {token}"} if token else {}),
            },
        )
        try:
            with urlopen(request, timeout=10) as response:
                return response.status, json.loads(response.read())
        except HTTPError as error:
            return error.code, json.loads(error.read())

    def login(self, account: str, password: str = PASSWORD) -> str:
        status, payload = self.call(
            "POST", "/api/login", {"account": account, "password": password}
        )
        self.assertEqual(status, 200)
        return payload["data"]["token"]

    def test_unauthenticated_search_is_rejected(self) -> None:
        status, _ = self.call("GET", "/api/events")
        self.assertEqual(status, 401)

    def test_register_login_and_me(self) -> None:
        status, payload = self.call(
            "POST",
            "/api/register",
            {
                "account": "dave",
                "password": PASSWORD,
                "display_name": "Dave",
                "phone": "13900000000",
            },
        )
        self.assertEqual(status, 201)

        token = self.login("dave")
        status, payload = self.call("GET", "/api/me", token=token)
        self.assertEqual(status, 200)
        self.assertEqual(payload["data"]["user"]["account"], "dave")
        self.assertIn("registration:create", payload["data"]["actions"])

    def test_search_and_detail(self) -> None:
        token = self.login("alice")

        status, payload = self.call(
            "GET",
            f"/api/events?keyword={quote('音乐会')}&sort=start_at,-price",
            token=token,
        )
        self.assertEqual(status, 200)
        self.assertEqual(payload["data"]["total"], 1)
        self.assertEqual(payload["data"]["items"][0]["title"], "城市音乐会")

        status, detail = self.call(
            "GET", f"/api/events/{self.event_id}", token=token
        )
        self.assertEqual(status, 200)
        self.assertEqual(len(detail["data"]["sessions"]), 1)
        self.assertFalse(detail["data"]["is_favorite"])

    def test_register_replay_ticket_and_cancel(self) -> None:
        token = self.login("alice")

        status, first = self.call(
            "POST",
            "/api/registrations",
            {
                "event_id": self.event_id,
                "session_id": self.session_id,
                "ticket_type_id": self.ticket_id,
                "beneficiaries": ["alice"],
            },
            token=token,
            headers={"Idempotency-Key": "api-key-1"},
        )
        self.assertEqual(status, 201, first)
        self.assertEqual(first["data"]["outcomes"][0]["status"], "registered")
        registration_id = first["data"]["outcomes"][0]["registration_id"]

        status, replay = self.call(
            "POST",
            "/api/registrations",
            {
                "event_id": self.event_id,
                "session_id": self.session_id,
                "ticket_type_id": self.ticket_id,
                "beneficiaries": ["alice"],
            },
            token=token,
            headers={"Idempotency-Key": "api-key-1"},
        )
        self.assertEqual(status, 201)
        self.assertTrue(replay["data"]["replayed"])

        status, mine = self.call("GET", "/api/registrations/mine", token=token)
        self.assertEqual(status, 200)
        self.assertEqual(len(mine["data"]), 1)
        self.assertEqual(mine["data"][0]["event_title"], "城市音乐会")

        status, ticket = self.call(
            "GET",
            f"/api/registrations/{registration_id}/ticket",
            token=token,
        )
        self.assertEqual(status, 200)
        self.assertTrue(ticket["data"]["code"])

        self.app.relay_outbox(NOW)
        status, messages = self.call("GET", "/api/messages", token=token)
        self.assertEqual(status, 200)
        self.assertTrue(messages["data"])

        status, cancelled = self.call(
            "POST",
            f"/api/registrations/{registration_id}/cancel",
            token=token,
        )
        self.assertEqual(status, 200)
        self.assertEqual(cancelled["data"]["outcome"], "cancelled")

    def test_unknown_api_route_is_404(self) -> None:
        token = self.login("alice")
        status, _ = self.call(
            "POST",
            "/api/events",
            {"title": "x"},
            token=token,
        )
        self.assertEqual(status, 404)

    def test_static_pages_are_served(self) -> None:
        for path in [
            "/",
            "/discover.html",
            "/event.html",
            "/my.html",
            "/app.css",
            "/app.js",
            "/login.js",
        ]:
            with urlopen(self.base + path, timeout=10) as response:
                body = response.read().decode("utf-8")
            self.assertEqual(response.status, 200)
            self.assertTrue(body)
        with urlopen(self.base + "/", timeout=10) as response:
            self.assertIn("进入系统", response.read().decode("utf-8"))

    def test_health(self) -> None:
        status, payload = self.call("GET", "/api/health")
        self.assertEqual(status, 200)
        self.assertEqual(payload["data"]["status"], "ok")


if __name__ == "__main__":
    unittest.main()
