import unittest

from ticketing.identity.services import AccountAdminService
from ticketing.shared.dto import PageRequest
from ticketing.shared.errors import NotFoundError, PermissionDenied
from ticketing.shared.types import ApplicationStatus, Role

from tests.support import NOW, ServiceTestCase


class AccountAdminServiceTest(ServiceTestCase):
    def setUp(self) -> None:
        super().setUp()
        self.admin = self.make_user("admin", Role.ADMIN)
        self.admin_actor = self.actor_for(self.admin)
        self.service = AccountAdminService(
            users=self.users,
            access=self.access,
            audit=self.audit,
        )

    def apply_organizer(self, applicant, reason: str = "想办活动"):
        return self.auth.apply_organizer(
            self.actor_for(applicant), reason, NOW
        )

    def test_approve_organizer_grants_role(self) -> None:
        applicant = self.make_user("alice")
        application = self.apply_organizer(applicant)

        approved = self.service.approve_organizer(
            application.id, approve=True, note="", actor=self.admin_actor, now=NOW
        )

        self.assertEqual(approved.status, ApplicationStatus.APPROVED)
        self.assertTrue(self.users.get_user(applicant.id).has_role(Role.ORGANIZER))

    def test_reject_organizer_keeps_participant(self) -> None:
        applicant = self.make_user("alice")
        application = self.apply_organizer(applicant)

        rejected = self.service.approve_organizer(
            application.id,
            approve=False,
            note="理由不足",
            actor=self.admin_actor,
            now=NOW,
        )

        self.assertEqual(rejected.status, ApplicationStatus.REJECTED)
        self.assertFalse(self.users.get_user(applicant.id).has_role(Role.ORGANIZER))

    def test_non_admin_cannot_approve(self) -> None:
        applicant = self.make_user("alice")
        application = self.apply_organizer(applicant)
        other = self.make_user("bob")

        with self.assertRaises(PermissionDenied):
            self.service.approve_organizer(
                application.id,
                approve=True,
                note="",
                actor=self.actor_for(other),
                now=NOW,
            )

    def test_missing_application_is_not_found(self) -> None:
        with self.assertRaises(NotFoundError):
            self.service.approve_organizer(
                "missing", approve=True, note="", actor=self.admin_actor, now=NOW
            )

    def test_change_role_grants_and_revokes(self) -> None:
        user = self.make_user("alice")

        self.service.change_role(
            user.id, Role.ORGANIZER, grant=True, actor=self.admin_actor, now=NOW
        )
        self.assertTrue(self.users.get_user(user.id).has_role(Role.ORGANIZER))

        self.service.change_role(
            user.id, Role.ORGANIZER, grant=False, actor=self.admin_actor, now=NOW
        )
        self.assertFalse(self.users.get_user(user.id).has_role(Role.ORGANIZER))

    def test_blacklist_and_unblacklist(self) -> None:
        organizer = self.make_user("org", Role.ORGANIZER)
        participant = self.make_user("alice")
        organizer_actor = self.actor_for(organizer)

        self.service.blacklist(
            participant.id, "多次爽约", organizer_actor, NOW
        )
        self.assertTrue(self.access.is_blacklisted(organizer.id, participant.id))

        self.service.unblacklist(participant.id, organizer_actor, NOW)
        self.assertFalse(self.access.is_blacklisted(organizer.id, participant.id))

    def test_blacklist_requires_organizer(self) -> None:
        participant = self.make_user("alice")
        other = self.make_user("bob")

        with self.assertRaises(PermissionDenied):
            self.service.blacklist(
                participant.id, "理由", self.actor_for(other), NOW
            )

    def test_list_pending_requires_admin(self) -> None:
        applicant = self.make_user("alice")
        self.apply_organizer(applicant)

        page = self.service.list_pending_applications(self.admin_actor, PageRequest())
        self.assertEqual(page.total, 1)

        with self.assertRaises(PermissionDenied):
            self.service.list_pending_applications(
                self.actor_for(applicant), PageRequest()
            )


if __name__ == "__main__":
    unittest.main()
