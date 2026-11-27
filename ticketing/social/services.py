"""互动治理应用服务。"""

from __future__ import annotations

import uuid
from datetime import datetime
from decimal import Decimal

from ticketing.catalog.domain import Event
from ticketing.catalog.ports import EventRepository, EventSessionRepository
from ticketing.identity.policies import AccessPolicy, default_access_rules
from ticketing.registration.ports import RegistrationRepository
from ticketing.shared.audit import new_audit_entry
from ticketing.shared.context import AccessContext, ActorContext
from ticketing.shared.dto import DomainEvent, Page, PageRequest
from ticketing.shared.errors import (
    ConflictError,
    NotFoundError,
    PermissionDenied,
    ValidationError,
)
from ticketing.shared.ports import AuditPort, OutboxPort
from ticketing.shared.types import (
    Action,
    EventId,
    EventSessionId,
    ReportDecision,
    ReportStatus,
    Role,
)

from .domain import Evaluation, Favorite, Report
from .ports import EngagementRepository, EventUnlistPort


class SocialService:
    def __init__(
        self,
        *,
        events: EventRepository,
        sessions: EventSessionRepository,
        registrations: RegistrationRepository,
        engagement: EngagementRepository,
        unlist: EventUnlistPort,
        outbox: OutboxPort,
        audit: AuditPort,
        access_policy: AccessPolicy | None = None,
    ) -> None:
        self._events = events
        self._sessions = sessions
        self._registrations = registrations
        self._engagement = engagement
        self._unlist = unlist
        self._outbox = outbox
        self._audit = audit
        self._access = access_policy or AccessPolicy(default_access_rules())

    def evaluate(
        self,
        event_id: EventId,
        session_id: EventSessionId,
        rating: int,
        content: str,
        actor: ActorContext,
        now: datetime,
    ) -> Evaluation:
        event = self._events.get(event_id)
        if event is None:
            raise NotFoundError("活动不存在")
        session = self._sessions.get(session_id)
        if session is None or session.event_id != event_id:
            raise NotFoundError("场次不存在")

        checked_in = self._registrations.exists_checked_in(
            session_id, actor.user_id
        )
        self._access.require(
            AccessContext(
                actor=actor,
                participant_id=actor.user_id,
                session_id=session_id,
                has_checked_in=checked_in,
            ),
            Action.EVALUATE,
        )
        if (
            self._engagement.get_evaluation(session_id, actor.user_id)
            is not None
        ):
            raise ConflictError("同一场次只能评价一次")

        evaluation = Evaluation(
            id=uuid.uuid4().hex,
            event_id=event_id,
            session_id=session_id,
            participant_id=actor.user_id,
            rating=rating,
            content=content.strip(),
            created_at=now,
        )
        self._engagement.add_evaluation(evaluation)
        self._audit.record_success(
            new_audit_entry(
                action="evaluation:create",
                actor=actor,
                target_type="event",
                target_id=str(event_id),
                after={"rating": rating},
                now=now,
            )
        )
        return evaluation

    def average_rating(self, event_id: EventId) -> Decimal:
        return self._engagement.average_rating(event_id)

    def favorite(
        self, event_id: EventId, actor: ActorContext, now: datetime
    ) -> None:
        self._require_participant(actor)
        self._require_event(event_id)
        self._engagement.add_favorite(
            Favorite(user_id=actor.user_id, event_id=event_id, created_at=now)
        )
        self._audit.record_success(
            new_audit_entry(
                action="favorite:add",
                actor=actor,
                target_type="event",
                target_id=str(event_id),
                now=now,
            )
        )

    def unfavorite(self, event_id: EventId, actor: ActorContext) -> None:
        self._require_participant(actor)
        self._engagement.remove_favorite(actor.user_id, event_id)

    def is_favorite(self, event_id: EventId, actor: ActorContext) -> bool:
        return self._engagement.is_favorite(actor.user_id, event_id)

    def report(
        self, event_id: EventId, reason: str, actor: ActorContext, now: datetime
    ) -> Report:
        self._access.require(AccessContext(actor=actor), Action.REPORT)
        self._require_event(event_id)
        if not reason.strip():
            raise ValidationError("举报必须填写原因")
        report = Report(
            id=uuid.uuid4().hex,
            event_id=event_id,
            reporter_id=actor.user_id,
            reason=reason.strip(),
            status=ReportStatus.PENDING,
            handled_by=None,
            result_note=None,
            created_at=now,
            handled_at=None,
        )
        self._engagement.add_report(report)
        self._audit.record_success(
            new_audit_entry(
                action="report:create",
                actor=actor,
                target_type="event",
                target_id=str(event_id),
                now=now,
            )
        )
        return report

    def handle_report(
        self,
        report_id: str,
        decision: ReportDecision,
        note: str,
        actor: ActorContext,
        now: datetime,
    ) -> Report:
        self._access.require(AccessContext(actor=actor), Action.REPORT_HANDLE)
        report = self._engagement.get_report(report_id)
        if report is None:
            raise NotFoundError("举报不存在")
        event = self._events.get(report.event_id)
        if event is None:
            raise NotFoundError("活动不存在")

        if decision is ReportDecision.DISMISS:
            report.dismiss(actor.user_id, note, now)
        elif decision is ReportDecision.WARN:
            report.warn(actor.user_id, note, now)
        elif decision is ReportDecision.UNLIST:
            report.unlist(actor.user_id, note, now)
            self._unlist.unlist(report.event_id, note, actor, now)
        else:
            raise ValidationError("未知的举报处理结论")

        self._engagement.save_report(report)
        self._outbox.enqueue(_report_resolved_event(event, report, now))
        self._audit.record_success(
            new_audit_entry(
                action="report:handle",
                actor=actor,
                target_type="event",
                target_id=str(report.event_id),
                after={"status": report.status.value, "report_id": report.id},
                now=now,
            )
        )
        return report

    def list_my_reports(self, actor: ActorContext) -> list[Report]:
        return self._engagement.list_reports_by_reporter(actor.user_id)

    def list_pending_reports(
        self, actor: ActorContext, page: PageRequest
    ) -> Page[Report]:
        self._access.require(AccessContext(actor=actor), Action.REPORT_HANDLE)
        return self._engagement.list_pending_reports(page)

    def _require_participant(self, actor: ActorContext) -> None:
        if not actor.has_role(Role.PARTICIPANT):
            raise PermissionDenied("只有参与者可以使用收藏")

    def _require_event(self, event_id: EventId) -> Event:
        event = self._events.get(event_id)
        if event is None:
            raise NotFoundError("活动不存在")
        return event


def _report_resolved_event(
    event: Event, report: Report, now: datetime
) -> DomainEvent:
    return DomainEvent(
        event_type="ReportResolved",
        occurred_at=now,
        payload={
            "report_id": report.id,
            "event_id": str(event.id),
            "event_title": event.title,
            "reporter_id": str(report.reporter_id),
            "result": report.status.value,
        },
    )
