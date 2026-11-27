import unittest
from datetime import datetime, timedelta, timezone

from ticketing.identity.domain import (
    AuthSession,
    OrganizerApplication,
    User,
)
from ticketing.identity.policies import (
    AccessPolicy,
    LoginThrottlePolicy,
    PasswordPolicy,
    default_access_rules,
)
from ticketing.shared.context import AccessContext, ActorContext
from ticketing.shared.errors import IllegalTransition, PermissionDenied, ValidationError
from ticketing.shared.types import (
    Action,
    ApplicationStatus,
    EventSessionId,
    Role,
    UserId,
)

NOW = datetime(2026, 1, 1, 12, 0, tzinfo=timezone.utc)


def actor(role: Role, user_id: str = "u1") -> ActorContext:
    return ActorContext(user_id=UserId(user_id), roles=frozenset({role}))


class PasswordPolicyTest(unittest.TestCase):
    def setUp(self) -> None:
        self.policy = PasswordPolicy()

    def test_accepts_eight_chars_with_letter_and_digit(self) -> None:
        self.policy.validate("passw0rd")

    def test_rejects_short_password(self) -> None:
        with self.assertRaises(ValidationError):
            self.policy.validate("a1b2c3")

    def test_rejects_password_without_digit(self) -> None:
        with self.assertRaises(ValidationError):
            self.policy.validate("password")

    def test_rejects_password_without_letter(self) -> None:
        with self.assertRaises(ValidationError):
            self.policy.validate("12345678")


class LoginThrottlePolicyTest(unittest.TestCase):
    def setUp(self) -> None:
        self.policy = LoginThrottlePolicy()

    def test_fifth_failure_locks_for_fifteen_minutes(self) -> None:
        failures = 0
        locked_until = None
        for _ in range(4):
            failures, locked_until = self.policy.next_state(
                failures, locked_until, success=False, now=NOW
            )
        self.assertIsNone(locked_until)
        failures, locked_until = self.policy.next_state(
            failures, locked_until, success=False, now=NOW
        )
        self.assertEqual(failures, 0)
        self.assertEqual(locked_until, NOW + timedelta(minutes=15))

    def test_lock_expires(self) -> None:
        locked_until = NOW + timedelta(minutes=15)
        self.assertTrue(self.policy.is_locked(locked_until, NOW))
        self.assertFalse(
            self.policy.is_locked(locked_until, NOW + timedelta(minutes=15))
        )

    def test_success_resets_failures_and_lock(self) -> None:
        failures, locked_until = self.policy.next_state(
            3, None, success=True, now=NOW
        )
        self.assertEqual((failures, locked_until), (0, None))


class UserTest(unittest.TestCase):
    def test_grant_and_revoke_role(self) -> None:
        user = User(
            id=UserId("u1"),
            account="alice",
            display_name="Alice",
            password_hash="hash",
            phone="",
            roles={Role.PARTICIPANT},
            is_active=True,
            failed_login_count=0,
            locked_until=None,
            created_at=NOW,
            version=0,
        )
        user.grant_role(Role.ORGANIZER, NOW)
        self.assertTrue(user.has_role(Role.ORGANIZER))
        self.assertEqual(user.version, 1)

        user.revoke_role(Role.ORGANIZER, NOW)
        self.assertFalse(user.has_role(Role.ORGANIZER))
        self.assertEqual(user.version, 2)


class AuthSessionTest(unittest.TestCase):
    def test_idle_session_expires_after_thirty_minutes(self) -> None:
        session = AuthSession(
            token_hash="t",
            user_id=UserId("u1"),
            issued_at=NOW,
            last_active_at=NOW,
        )
        self.assertFalse(session.is_expired(NOW + timedelta(minutes=29)))
        self.assertTrue(session.is_expired(NOW + timedelta(minutes=31)))


class OrganizerApplicationTest(unittest.TestCase):
    def _application(self) -> OrganizerApplication:
        return OrganizerApplication(
            id="a1",
            applicant_id=UserId("u1"),
            reason="想办活动",
            status=ApplicationStatus.SUBMITTED,
            submitted_at=NOW,
        )

    def test_approve_sets_reviewer_and_status(self) -> None:
        app = self._application()
        app.approve(UserId("admin"), NOW)
        self.assertEqual(app.status, ApplicationStatus.APPROVED)
        self.assertEqual(app.reviewed_by, UserId("admin"))
        self.assertEqual(app.reviewed_at, NOW)

    def test_cannot_decide_twice(self) -> None:
        app = self._application()
        app.approve(UserId("admin"), NOW)
        with self.assertRaises(IllegalTransition):
            app.reject(UserId("admin"), "不行", NOW)

    def test_reject_requires_reason(self) -> None:
        app = self._application()
        with self.assertRaises(ValidationError):
            app.reject(UserId("admin"), "  ", NOW)


class AccessPolicyTest(unittest.TestCase):
    def setUp(self) -> None:
        self.policy = AccessPolicy(default_access_rules())

    def test_organizer_can_edit_own_event(self) -> None:
        ctx = AccessContext(actor=actor(Role.ORGANIZER), owner_id=UserId("u1"))
        self.assertTrue(self.policy.can(ctx, Action.EVENT_EDIT))

    def test_organizer_cannot_edit_another_organizers_event(self) -> None:
        ctx = AccessContext(actor=actor(Role.ORGANIZER), owner_id=UserId("u2"))
        self.assertFalse(self.policy.can(ctx, Action.EVENT_EDIT))

    def test_admin_cannot_edit_event_content(self) -> None:
        ctx = AccessContext(actor=actor(Role.ADMIN), owner_id=UserId("u1"))
        self.assertFalse(self.policy.can(ctx, Action.EVENT_EDIT))

    def test_blacklisted_participant_cannot_register(self) -> None:
        ctx = AccessContext(actor=actor(Role.PARTICIPANT), is_blacklisted=True)
        self.assertFalse(self.policy.can(ctx, Action.REGISTER))

    def test_assigned_inspector_can_scan(self) -> None:
        ctx = AccessContext(
            actor=actor(Role.INSPECTOR), inspector_assigned=True
        )
        self.assertTrue(self.policy.can(ctx, Action.CHECKIN_SCAN))

    def test_unassigned_inspector_cannot_scan(self) -> None:
        ctx = AccessContext(actor=actor(Role.INSPECTOR))
        self.assertFalse(self.policy.can(ctx, Action.CHECKIN_SCAN))

    def test_evaluation_requires_check_in(self) -> None:
        ctx = AccessContext(
            actor=actor(Role.PARTICIPANT),
            participant_id=UserId("u1"),
            has_checked_in=False,
        )
        self.assertFalse(self.policy.can(ctx, Action.EVALUATE))
        checked = AccessContext(
            actor=actor(Role.PARTICIPANT),
            participant_id=UserId("u1"),
            has_checked_in=True,
        )
        self.assertTrue(self.policy.can(checked, Action.EVALUATE))

    def test_actions_for_exposes_role_level_actions(self) -> None:
        admin_actions = self.policy.actions_for(actor(Role.ADMIN))
        participant_actions = self.policy.actions_for(actor(Role.PARTICIPANT))
        self.assertIn(Action.EVENT_REVIEW, admin_actions)
        self.assertNotIn(Action.EVENT_REVIEW, participant_actions)
        self.assertIn(Action.REGISTER, participant_actions)

    def test_require_raises_permission_denied(self) -> None:
        ctx = AccessContext(actor=actor(Role.PARTICIPANT))
        with self.assertRaises(PermissionDenied):
            self.policy.require(ctx, Action.EVENT_REVIEW)

    def test_inspector_can_view_assigned_session_roster(self) -> None:
        ctx = AccessContext(
            actor=actor(Role.INSPECTOR),
            session_id=EventSessionId("s1"),
            inspector_assigned=True,
        )
        self.assertTrue(self.policy.can(ctx, Action.ROSTER_VIEW))


if __name__ == "__main__":
    unittest.main()
