"""签到应用服务：验签先于查库，重复扫码幂等，补签受 2 小时窗口约束。"""

from __future__ import annotations

from datetime import datetime
from typing import Callable

from ticketing.catalog.ports import EventRepository, EventSessionRepository
from ticketing.identity.policies import AccessPolicy, default_access_rules
from ticketing.identity.ports import AccessRepository
from ticketing.registration.policies import CheckInWindowPolicy
from ticketing.registration.ports import RegistrationRepository
from ticketing.shared.audit import new_audit_entry
from ticketing.shared.context import SYSTEM_ACTOR, AccessContext, ActorContext
from ticketing.shared.dto import JobReport
from ticketing.shared.errors import (
    ConcurrencyConflict,
    InvalidTicket,
    NotFoundError,
    ValidationError,
)
from ticketing.shared.ports import (
    AuditPort,
    OperationsReadPort,
    QrCodec,
    ReportingReadPort,
)
from ticketing.shared.types import (
    Action,
    CancelReason,
    CheckInMethod,
    EventSessionId,
    EventStatus,
    RegistrationId,
    RegistrationStatus,
)

from .dto import CheckInOutcome, CheckInResult, SessionCardView
from .ports import AttendanceScope


class CheckInService:
    def __init__(
        self,
        *,
        registrations: RegistrationRepository,
        sessions: EventSessionRepository,
        access: AccessRepository,
        codec: QrCodec,
        audit: AuditPort,
        read: OperationsReadPort | None = None,
        events: EventRepository | None = None,
        reporting_read: ReportingReadPort | None = None,
        access_policy: AccessPolicy | None = None,
        window: CheckInWindowPolicy | None = None,
    ) -> None:
        self._registrations = registrations
        self._sessions = sessions
        self._access = access
        self._codec = codec
        self._audit = audit
        self._read = read
        self._events = events
        self._reporting_read = reporting_read
        self._access_policy = access_policy or AccessPolicy(default_access_rules())
        self._window = window or CheckInWindowPolicy()

    def list_assigned_sessions(
        self, actor: ActorContext
    ) -> list[SessionCardView]:
        if self._read is None or self._events is None:
            return []
        views: list[SessionCardView] = []
        for session_id in self._read.assigned_sessions(actor.user_id):
            session = self._sessions.get(session_id)
            if session is None:
                continue
            event = self._events.get(session.event_id)
            stats = (
                self._reporting_read.session_stats(session_id)
                if self._reporting_read is not None
                else None
            )
            views.append(
                SessionCardView(
                    session_id=session.id,
                    event_id=session.event_id,
                    event_title=event.title if event else "",
                    start_at=session.start_at,
                    end_at=session.end_at,
                    location=session.location,
                    capacity=session.capacity,
                    booked=session.booked_count,
                    remaining=session.capacity - session.booked_count,
                    settled_at=session.settled_at,
                    stats=stats,
                )
            )
        return views

    def scan(
        self,
        raw_code: str,
        session_id: EventSessionId,
        actor: ActorContext,
        now: datetime,
    ) -> CheckInResult:
        token = self._codec.verify(raw_code, now)
        if token.session_id != session_id:
            raise InvalidTicket("二维码不属于本场次")

        assigned = self._access.is_assigned(session_id, actor.user_id)
        self._access_policy.require(
            AccessContext(
                actor=actor, session_id=session_id, inspector_assigned=assigned
            ),
            Action.CHECKIN_SCAN,
        )

        registration = self._registrations.get(token.registration_id)
        if registration is None:
            raise NotFoundError("报名不存在")
        if registration.session_id != session_id:
            raise InvalidTicket("二维码不属于本场次")
        if registration.status is RegistrationStatus.CHECKED_IN:
            return _already(registration)

        if registration.status is not RegistrationStatus.REGISTERED:
            raise ValidationError(_status_message(registration.status))

        check_in = registration.check_in_now(
            actor.user_id, CheckInMethod.SCAN, now
        )
        try:
            self._registrations.save(registration)
        except ConcurrencyConflict:
            fresh = self._registrations.get(registration.id)
            if fresh is not None and fresh.status is RegistrationStatus.CHECKED_IN:
                return _already(fresh)
            raise

        self._audit.record_success(
            new_audit_entry(
                action="checkin:scan",
                actor=actor,
                target_type="registration",
                target_id=str(registration.id),
                after={"method": check_in.method.value},
                now=now,
            )
        )
        return CheckInResult(
            outcome=CheckInOutcome.CHECKED_IN,
            registration_id=registration.id,
            checked_in_at=check_in.checked_in_at,
            method=check_in.method,
        )

    def make_up(
        self,
        registration_id: RegistrationId,
        reason: str,
        actor: ActorContext,
        now: datetime,
    ) -> CheckInResult:
        registration = self._registrations.get(registration_id)
        if registration is None:
            raise NotFoundError("报名不存在")
        session = self._sessions.get(registration.session_id)
        if session is None:
            raise NotFoundError("场次不存在")

        assigned = self._access.is_assigned(registration.session_id, actor.user_id)
        self._access_policy.require(
            AccessContext(
                actor=actor,
                session_id=registration.session_id,
                inspector_assigned=assigned,
            ),
            Action.CHECKIN_MAKEUP,
        )

        if not reason.strip():
            raise ValidationError("补签必须填写原因")
        if registration.status is RegistrationStatus.CHECKED_IN:
            raise ValidationError("该报名已签到")
        if registration.status is not RegistrationStatus.ABSENT:
            raise ValidationError("只有已缺席报名可以补签")
        if not self._window.is_open(session.end_at, now):
            raise ValidationError("补签窗口已关闭（场次结束后 2 小时内）")

        check_in = registration.make_up_check_in(
            actor.user_id, reason.strip(), now
        )
        self._registrations.save(registration)
        self._audit.record_success(
            new_audit_entry(
                action="checkin:makeup",
                actor=actor,
                target_type="registration",
                target_id=str(registration.id),
                after={"method": check_in.method.value, "reason": reason.strip()},
                now=now,
            )
        )
        return CheckInResult(
            outcome=CheckInOutcome.CHECKED_IN,
            registration_id=registration.id,
            checked_in_at=check_in.checked_in_at,
            method=check_in.method,
        )


class AttendanceJobService:
    def __init__(
        self,
        *,
        read: OperationsReadPort,
        scope_factory: Callable[[], AttendanceScope],
    ) -> None:
        self._read = read
        self._scope_factory = scope_factory

    def settle_finished_sessions(self, now: datetime) -> JobReport:
        success = 0
        failed = 0
        details: list[str] = []

        for session_id in self._read.sessions_to_settle(now):
            try:
                with self._scope_factory() as scope:
                    session = scope.sessions.get(session_id)
                    if session is None or session.settled_at is not None:
                        continue
                    absent = 0
                    cancelled = 0
                    for registration in scope.registrations.list_by_session(
                        session_id,
                        (
                            RegistrationStatus.REGISTERED,
                            RegistrationStatus.WAITLISTED,
                        ),
                    ):
                        if registration.status is RegistrationStatus.REGISTERED:
                            registration.mark_absent(now)
                            try:
                                scope.registrations.save(registration)
                                absent += 1
                            except ConcurrencyConflict:
                                fresh = scope.registrations.get(registration.id)
                                if (
                                    fresh is None
                                    or fresh.status
                                    is not RegistrationStatus.CHECKED_IN
                                ):
                                    raise
                        elif registration.status is RegistrationStatus.WAITLISTED:
                            registration.cancel(
                                None, CancelReason.SESSION_ENDED, now
                            )
                            registration.refund(now)
                            scope.registrations.save(registration)
                            cancelled += 1
                    scope.sessions.mark_settled(session_id, now)
                    scope.audit.record_success(
                        new_audit_entry(
                            action="attendance:settle",
                            actor=SYSTEM_ACTOR,
                            target_type="event_session",
                            target_id=str(session_id),
                            after={"absent": absent, "cancelled": cancelled},
                            now=now,
                        )
                    )
                success += 1
            except Exception as exc:  # 单场次失败不影响其他场次
                failed += 1
                details.append(f"{session_id}: {exc}")

        return JobReport(success=success, failed=failed, details=tuple(details))

    def close_finished_events(self, now: datetime) -> JobReport:
        success = 0
        failed = 0
        details: list[str] = []

        for event_id in self._read.events_to_close(now):
            try:
                with self._scope_factory() as scope:
                    event = scope.events.get(event_id)
                    if event is None or event.status is not EventStatus.PUBLISHED:
                        continue
                    event.finish(now)
                    scope.events.save(event)
                    scope.audit.record_success(
                        new_audit_entry(
                            action="attendance:close_event",
                            actor=SYSTEM_ACTOR,
                            target_type="event",
                            target_id=str(event_id),
                            after={"status": event.status.value},
                            now=now,
                        )
                    )
                success += 1
            except Exception as exc:
                failed += 1
                details.append(f"{event_id}: {exc}")

        return JobReport(success=success, failed=failed, details=tuple(details))


def _already(registration) -> CheckInResult:
    check_in = registration.check_in
    return CheckInResult(
        outcome=CheckInOutcome.ALREADY_CHECKED_IN,
        registration_id=registration.id,
        checked_in_at=check_in.checked_in_at if check_in else None,
        method=check_in.method if check_in else None,
    )


def _status_message(status: RegistrationStatus) -> str:
    if status is RegistrationStatus.WAITLISTED:
        return "候补中不能签到"
    if status is RegistrationStatus.ABSENT:
        return "已缺席，请使用补签"
    return "报名已失效，不能签到"
