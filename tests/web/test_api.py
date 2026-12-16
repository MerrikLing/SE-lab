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

    def test_failed_login_throttle_persists_over_http(self) -> None:
        for _ in range(5):
            status, payload = self.call(
                "POST",
                "/api/login",
                {"account": "alice", "password": "wrongpass1"},
            )
            self.assertEqual(status, 401)
            self.assertEqual(
                payload["error"]["code"], "authentication_failed"
            )
        status, payload = self.call(
            "POST",
            "/api/login",
            {"account": "alice", "password": PASSWORD},
        )
        self.assertEqual(status, 401)
        self.assertEqual(payload["error"]["code"], "account_locked")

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
        status, _ = self.call("POST", "/api/unknown", {}, token=token)
        self.assertEqual(status, 404)

    def test_participant_cannot_list_inspectors(self) -> None:
        token = self.login("alice")
        status, payload = self.call(
            "GET", "/api/organizer/inspectors", token=token
        )
        self.assertEqual(status, 403)
        self.assertEqual(payload["error"]["code"], "permission_denied")

    def test_participant_cannot_create_event(self) -> None:
        token = self.login("alice")
        status, payload = self.call(
            "POST",
            "/api/events",
            {
                "title": "x",
                "category": "音乐",
                "location": "中心广场",
                "sale_start_at": (NOW - timedelta(hours=1)).isoformat(),
                "registration_deadline": (NOW + timedelta(hours=1)).isoformat(),
                "sessions": [],
            },
            token=token,
        )
        self.assertEqual(status, 403)
        self.assertEqual(payload["error"]["code"], "permission_denied")

    def test_static_pages_are_served(self) -> None:
        for path in [
            "/",
            "/discover.html",
            "/event.html",
            "/my.html",
            "/organizer.html",
            "/inspector.html",
            "/admin.html",
            "/app.css",
            "/app.js",
            "/login.js",
            "/organizer.js",
            "/inspector.js",
            "/admin.js",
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

    def session_body(self, capacity: int = 3) -> dict:
        return {
            "start_at": (NOW + timedelta(hours=5)).isoformat(),
            "end_at": (NOW + timedelta(hours=7)).isoformat(),
            "location": "二号厅",
            "capacity": capacity,
            "ticket_types": [
                {"name": "普通票", "price": "10.00", "quota": capacity}
            ],
        }

    def event_body(self) -> dict:
        return {
            "title": "新活动",
            "category": "讲座",
            "location": "图书馆",
            "description": "测试",
            "sale_start_at": (NOW - timedelta(hours=1)).isoformat(),
            "registration_deadline": (NOW + timedelta(hours=1)).isoformat(),
            "sessions": [self.session_body()],
        }

    def call_raw(self, path: str, token: str):
        request = Request(
            self.base + path,
            headers={"Authorization": f"Bearer {token}"},
        )
        with urlopen(request, timeout=10) as response:
            return (
                response.status,
                response.read(),
                response.headers.get("Content-Type"),
            )

    def test_organizer_create_submit_review_and_export(self) -> None:
        organizer = self.login("org")
        admin = self.login("admin", "Admin1234")

        status, created = self.call(
            "POST", "/api/events", self.event_body(), token=organizer
        )
        self.assertEqual(status, 201, created)
        event_id = created["data"]["event_id"]

        status, audit = self.call(
            "GET",
            f"/api/admin/audit?target_type=event&target_id={event_id}",
            token=admin,
        )
        self.assertEqual(status, 200)
        create_audit = next(
            item
            for item in audit["data"]["items"]
            if item["action"] == "event:create"
        )
        self.assertEqual(create_audit["actor_role"], "organizer")
        self.assertEqual(create_audit["ip"], "127.0.0.1")

        status, listed = self.call("GET", "/api/organizer/events", token=organizer)
        self.assertEqual(status, 200)
        self.assertIn(event_id, [item["event_id"] for item in listed["data"]])

        status, submitted = self.call(
            "POST", f"/api/events/{event_id}/submit", token=organizer
        )
        self.assertEqual(status, 200)
        self.assertEqual(submitted["data"]["status"], "pending_review")

        status, pending = self.call(
            "GET", "/api/admin/events/pending", token=admin
        )
        self.assertEqual(status, 200)
        self.assertIn(event_id, [item["event_id"] for item in pending["data"]["items"]])

        status, approved = self.call(
            "POST",
            f"/api/admin/events/{event_id}/review",
            {"approve": True, "comment": "通过"},
            token=admin,
        )
        self.assertEqual(status, 200, approved)
        self.assertEqual(approved["data"]["status"], "published")

        status, added = self.call(
            "POST",
            f"/api/events/{event_id}/sessions",
            self.session_body(),
            token=organizer,
        )
        self.assertEqual(status, 201, added)

        status, again = self.call(
            "POST",
            f"/api/admin/events/{event_id}/review",
            {"approve": True, "comment": "通过"},
            token=admin,
        )
        self.assertEqual(status, 200, again)

        status, stats = self.call(
            "GET", f"/api/events/{event_id}/stats", token=organizer
        )
        self.assertEqual(status, 200)
        self.assertEqual(stats["data"]["total_capacity"], 6)

        status, roster = self.call(
            "GET", f"/api/events/{event_id}/roster", token=organizer
        )
        self.assertEqual(status, 200)
        self.assertEqual(roster["data"], [])

        status, content, content_type = self.call_raw(
            f"/api/events/{event_id}/export?scope=masked", organizer
        )
        self.assertEqual(status, 200)
        self.assertIn("text/csv", content_type)
        self.assertTrue(content.decode("utf-8-sig").startswith("报名号"))

    def test_inspector_scan_and_roster(self) -> None:
        alice = self.login("alice")
        status, registration = self.call(
            "POST",
            "/api/registrations",
            {
                "event_id": self.event_id,
                "session_id": self.session_id,
                "ticket_type_id": self.ticket_id,
                "beneficiaries": ["alice"],
            },
            token=alice,
            headers={"Idempotency-Key": "inspector-flow"},
        )
        self.assertEqual(status, 201, registration)
        registration_id = registration["data"]["outcomes"][0]["registration_id"]
        status, ticket = self.call(
            "GET",
            f"/api/registrations/{registration_id}/ticket",
            token=alice,
        )
        self.assertEqual(status, 200)

        inspector = self.login("inspector")
        status, sessions = self.call(
            "GET", "/api/inspector/sessions", token=inspector
        )
        self.assertEqual(status, 200)
        self.assertEqual(sessions["data"][0]["session_id"], self.session_id)

        status, scanned = self.call(
            "POST",
            "/api/checkin/scan",
            {"session_id": self.session_id, "code": ticket["data"]["code"]},
            token=inspector,
        )
        self.assertEqual(status, 200, scanned)
        self.assertEqual(scanned["data"]["outcome"], "checked_in")

        status, again = self.call(
            "POST",
            "/api/checkin/scan",
            {"session_id": self.session_id, "code": ticket["data"]["code"]},
            token=inspector,
        )
        self.assertEqual(again["data"]["outcome"], "already_checked_in")

        status, roster = self.call(
            "GET", f"/api/sessions/{self.session_id}/roster", token=inspector
        )
        self.assertEqual(status, 200)
        self.assertEqual(len(roster["data"]), 1)
        self.assertIn("138****0000", roster["data"][0]["phone"])

    def test_admin_governance_flow(self) -> None:
        alice = self.login("alice")
        admin = self.login("admin", "Admin1234")

        status, application = self.call(
            "POST",
            "/api/organizer-applications",
            {"reason": "想办读书会"},
            token=alice,
        )
        self.assertEqual(status, 201)
        application_id = application["data"]["id"]

        status, applications = self.call(
            "GET", "/api/admin/applications", token=admin
        )
        self.assertEqual(status, 200)
        self.assertEqual(applications["data"]["total"], 1)

        status, decided = self.call(
            "POST",
            f"/api/admin/applications/{application_id}/decide",
            {"approve": True, "note": ""},
            token=admin,
        )
        self.assertEqual(status, 200, decided)
        self.assertEqual(decided["data"]["status"], "approved")

        status, me = self.call("GET", "/api/me", token=alice)
        self.assertIn("organizer", me["data"]["user"]["roles"])

        status, report = self.call(
            "POST",
            "/api/reports",
            {"event_id": self.event_id, "reason": "信息不实"},
            token=alice,
        )
        self.assertEqual(status, 201)
        report_id = report["data"]["id"]

        status, reports = self.call("GET", "/api/admin/reports", token=admin)
        self.assertEqual(status, 200)
        self.assertEqual(reports["data"]["total"], 1)

        status, handled = self.call(
            "POST",
            f"/api/admin/reports/{report_id}/handle",
            {"decision": "dismiss", "note": "证据不足"},
            token=admin,
        )
        self.assertEqual(status, 200)
        self.assertEqual(handled["data"]["status"], "dismissed")

        status, stats = self.call(
            "GET", "/api/admin/platform-stats", token=admin
        )
        self.assertEqual(status, 200)
        self.assertGreaterEqual(stats["data"]["activities"], 1)

        status, audit = self.call(
            "GET", "/api/admin/audit?target_type=http", token=admin
        )
        self.assertEqual(status, 200)

    def test_full_export_requires_admin_approval(self) -> None:
        organizer = self.login("org")
        admin = self.login("admin", "Admin1234")
        alice = self.login("alice")
        status, _ = self.call(
            "POST",
            "/api/registrations",
            {
                "event_id": self.event_id,
                "session_id": self.session_id,
                "ticket_type_id": self.ticket_id,
                "beneficiaries": ["alice"],
            },
            token=alice,
            headers={"Idempotency-Key": "export-flow"},
        )
        self.assertEqual(status, 201)

        status, request = self.call(
            "POST",
            f"/api/events/{self.event_id}/export-requests",
            {"purpose": "活动复盘"},
            token=organizer,
        )
        self.assertEqual(status, 201, request)
        request_id = request["data"]["request_id"]

        status, pending = self.call(
            "GET", "/api/admin/export-requests", token=admin
        )
        self.assertEqual(status, 200)
        self.assertEqual(pending["data"]["total"], 1)

        status, decided = self.call(
            "POST",
            f"/api/admin/export-requests/{request_id}/decide",
            {"approve": True, "note": "同意"},
            token=admin,
        )
        self.assertEqual(status, 200)

        status, content, _ = self.call_raw(
            f"/api/events/{self.event_id}/export?scope=full", organizer
        )
        self.assertEqual(status, 200)
        self.assertIn("13800000000", content.decode("utf-8-sig"))

    def test_non_finite_price_is_rejected_with_400(self) -> None:
        organizer = self.login("org")
        for raw in ("sNaN", "NaN", "Infinity", "-Infinity"):
            with self.subTest(raw=raw):
                body = self.event_body()
                body["sessions"][0]["ticket_types"][0]["price"] = raw
                status, payload = self.call(
                    "POST", "/api/events", body, token=organizer
                )
                self.assertEqual(status, 400)
                self.assertEqual(payload["error"]["code"], "validation_error")

    def test_review_rejects_non_boolean_approve(self) -> None:
        organizer = self.login("org")
        admin = self.login("admin", "Admin1234")
        status, created = self.call(
            "POST", "/api/events", self.event_body(), token=organizer
        )
        self.assertEqual(status, 201)
        event_id = created["data"]["event_id"]
        status, _ = self.call(
            "POST", f"/api/events/{event_id}/submit", token=organizer
        )
        self.assertEqual(status, 200)

        status, payload = self.call(
            "POST",
            f"/api/admin/events/{event_id}/review",
            {"approve": "false", "comment": "x"},
            token=admin,
        )
        self.assertEqual(status, 400)
        self.assertEqual(payload["error"]["code"], "validation_error")

        status, pending = self.call(
            "GET", "/api/admin/events/pending", token=admin
        )
        self.assertIn(
            event_id, [item["event_id"] for item in pending["data"]["items"]]
        )


if __name__ == "__main__":
    unittest.main()
