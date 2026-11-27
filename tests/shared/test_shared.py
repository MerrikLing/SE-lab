import unittest

from ticketing.shared.context import SYSTEM_ACTOR, AccessContext, ActorContext
from ticketing.shared.dto import Page, PageRequest
from ticketing.shared.errors import DomainError, PermissionDenied, ValidationError
from ticketing.shared.types import EventStatus, Role, SeatClaimReason, UserId


class ErrorPayloadTest(unittest.TestCase):
    def test_permission_denied_has_stable_code_and_message(self) -> None:
        error = PermissionDenied("无权审核活动")
        self.assertEqual(
            error.to_payload(),
            {"code": "permission_denied", "message": "无权审核活动"},
        )

    def test_validation_error_is_a_domain_error(self) -> None:
        self.assertIsInstance(ValidationError("标题不能为空"), DomainError)
        self.assertEqual(ValidationError("x").code, "validation_error")


class ActorContextTest(unittest.TestCase):
    def test_system_actor_is_admin(self) -> None:
        self.assertTrue(SYSTEM_ACTOR.has_role(Role.ADMIN))
        self.assertEqual(SYSTEM_ACTOR.user_id, UserId("system"))

    def test_has_role_is_false_for_unheld_role(self) -> None:
        actor = ActorContext(user_id=UserId("u1"), roles=frozenset({Role.PARTICIPANT}))
        self.assertTrue(actor.has_role(Role.PARTICIPANT))
        self.assertFalse(actor.has_role(Role.ADMIN))


class AccessContextTest(unittest.TestCase):
    def test_defaults_carry_only_the_actor(self) -> None:
        ctx = AccessContext(actor=SYSTEM_ACTOR)
        self.assertIsNone(ctx.owner_id)
        self.assertFalse(ctx.is_blacklisted)
        self.assertTrue(ctx.is_event_visible)


class PageTest(unittest.TestCase):
    def test_page_carries_items_and_paging_metadata(self) -> None:
        page = Page(items=["a", "b"], total=12, page=2, size=10)
        self.assertEqual(tuple(page.items), ("a", "b"))
        self.assertEqual((page.total, page.page, page.size), (12, 2, 10))

    def test_default_page_request_is_first_page_of_twenty(self) -> None:
        request = PageRequest()
        self.assertEqual((request.page, request.size), (1, 20))


class SpecEnumTest(unittest.TestCase):
    def test_role_and_status_values_match_design(self) -> None:
        self.assertEqual(
            [role.value for role in Role],
            ["participant", "organizer", "inspector", "admin"],
        )
        self.assertEqual(EventStatus.PENDING_REVIEW.value, "pending_review")
        self.assertEqual(SeatClaimReason.SESSION_FULL.value, "session_full")


if __name__ == "__main__":
    unittest.main()
