"""报表应用服务：脱敏/FULL 导出与统计。"""

from __future__ import annotations

import uuid
from dataclasses import replace
from datetime import datetime

from ticketing.catalog.ports import EventRepository, EventSessionRepository
from ticketing.identity.policies import AccessPolicy, default_access_rules
from ticketing.identity.ports import AccessRepository
from ticketing.registration.policies import ContactMasker
from ticketing.shared.audit import new_audit_entry
from ticketing.shared.context import AccessContext, ActorContext
from ticketing.shared.dto import (
    EventStats,
    ExportedFile,
    Page,
    PageRequest,
    PlatformStats,
    RosterRow,
    SessionStats,
)
from ticketing.shared.errors import NotFoundError, PermissionDenied, ValidationError
from ticketing.shared.ports import AuditPort, ReportingReadPort, RosterExporter
from ticketing.shared.types import (
    Action,
    EventId,
    EventSessionId,
    ExportScope,
    ExportStatus,
)

from .domain import ExportRequest
from .ports import ExportRequestRepository


class ReportingService:
    def __init__(
        self,
        *,
        events: EventRepository,
        sessions: EventSessionRepository,
        read: ReportingReadPort,
        export_requests: ExportRequestRepository,
        exporter: RosterExporter,
        audit: AuditPort,
        access: AccessRepository | None = None,
        access_policy: AccessPolicy | None = None,
    ) -> None:
        self._events = events
        self._sessions = sessions
        self._read = read
        self._exports = export_requests
        self._exporter = exporter
        self._audit = audit
        self._access_repo = access
        self._access = access_policy or AccessPolicy(default_access_rules())
        self._masker = ContactMasker()

    def export_roster(
        self,
        event_id: EventId,
        fmt: str,
        scope: ExportScope,
        actor: ActorContext,
        now: datetime,
    ) -> ExportedFile:
        event = self._event(event_id)
        self._access.require(
            AccessContext(actor=actor, owner_id=event.organizer_id),
            Action.ROSTER_EXPORT,
        )
        if scope is ExportScope.FULL and self._exports.find_approved(
            event_id, actor.user_id
        ) is None:
            raise PermissionDenied("完整名单导出需要管理员审批")

        rows = list(self._read.roster_rows(event_id))
        if scope is ExportScope.MASKED:
            rows = [
                replace(row, phone=self._masker.mask(row.phone)) for row in rows
            ]
        file = self._exporter.render(rows, fmt, scope)
        self._audit.record_success(
            new_audit_entry(
                action="roster:export",
                actor=actor,
                target_type="event",
                target_id=str(event_id),
                after={"scope": scope.value, "rows": len(rows)},
                now=now,
            )
        )
        return file

    def roster(
        self,
        event_id: EventId,
        session_id: EventSessionId | None,
        actor: ActorContext,
    ) -> list[RosterRow]:
        event = self._event(event_id)
        session = self._sessions.get(session_id) if session_id else None
        if session_id is not None and (
            session is None or session.event_id != event_id
        ):
            raise NotFoundError("场次不存在")
        assigned = bool(
            self._access_repo is not None
            and session_id is not None
            and self._access_repo.is_assigned(session_id, actor.user_id)
        )
        self._access.require(
            AccessContext(
                actor=actor,
                owner_id=event.organizer_id,
                session_id=session_id,
                inspector_assigned=assigned,
            ),
            Action.ROSTER_VIEW,
        )
        rows = list(self._read.roster_rows(event_id))
        if session_id is not None:
            rows = [row for row in rows if row.session_id == session_id]
        return [
            replace(row, phone=self._masker.mask(row.phone)) for row in rows
        ]

    def roster_for_session(
        self, session_id: EventSessionId, actor: ActorContext
    ) -> list[RosterRow]:
        session = self._sessions.get(session_id)
        if session is None:
            raise NotFoundError("场次不存在")
        return self.roster(session.event_id, session.id, actor)

    def request_full_export(
        self, event_id: EventId, purpose: str, actor: ActorContext, now: datetime
    ) -> ExportRequest:
        event = self._event(event_id)
        self._access.require(
            AccessContext(actor=actor, owner_id=event.organizer_id),
            Action.FULL_EXPORT_REQUEST,
        )
        if not purpose.strip():
            raise ValidationError("申请完整导出必须填写用途")
        request = ExportRequest(
            id=uuid.uuid4().hex,
            event_id=event_id,
            requester_id=actor.user_id,
            purpose=purpose.strip(),
            scope=ExportScope.FULL,
            status=ExportStatus.PENDING,
            approved_by=None,
            created_at=now,
            decided_at=None,
        )
        self._exports.add(request)
        self._audit.record_success(
            new_audit_entry(
                action="export:request_full",
                actor=actor,
                target_type="event",
                target_id=str(event_id),
                after={"purpose": request.purpose},
                now=now,
            )
        )
        return request

    def approve_full_export(
        self,
        request_id: str,
        approve: bool,
        note: str,
        actor: ActorContext,
        now: datetime,
    ) -> ExportRequest:
        self._access.require(
            AccessContext(actor=actor), Action.FULL_EXPORT_APPROVE
        )
        request = self._exports.get(request_id)
        if request is None:
            raise NotFoundError("导出申请不存在")
        if approve:
            request.approve(actor.user_id, now)
        else:
            request.reject(actor.user_id, now)
        self._exports.save(request)
        self._audit.record_success(
            new_audit_entry(
                action="export:decide_full",
                actor=actor,
                target_type="export_request",
                target_id=request.id,
                after={"status": request.status.value, "note": note},
                now=now,
            )
        )
        return request

    def list_pending_requests(
        self, actor: ActorContext, page: PageRequest
    ) -> Page[ExportRequest]:
        self._access.require(
            AccessContext(actor=actor), Action.FULL_EXPORT_APPROVE
        )
        return self._exports.list_pending(page)

    def statistics(
        self,
        event_id: EventId | None,
        session_id: EventSessionId | None,
        actor: ActorContext,
    ) -> EventStats | SessionStats:
        if event_id is not None:
            event = self._event(event_id)
            self._access.require(
                AccessContext(actor=actor, owner_id=event.organizer_id),
                Action.STATS_VIEW,
            )
            return self._read.event_stats(event_id)

        if session_id is not None:
            session = self._sessions.get(session_id)
            if session is None:
                raise NotFoundError("场次不存在")
            event = self._event(session.event_id)
            self._access.require(
                AccessContext(actor=actor, owner_id=event.organizer_id),
                Action.STATS_VIEW,
            )
            stats = self._read.session_stats(session_id)
            if stats is None:
                raise NotFoundError("场次不存在")
            return stats

        raise ValidationError("必须指定活动或场次")

    def platform_stats(
        self, from_at: datetime, to_at: datetime, actor: ActorContext
    ) -> PlatformStats:
        self._access.require(AccessContext(actor=actor), Action.STATS_VIEW)
        return self._read.platform_stats(from_at, to_at)

    def _event(self, event_id: EventId):
        event = self._events.get(event_id)
        if event is None:
            raise NotFoundError("活动不存在")
        return event
