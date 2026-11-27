"""活动应用服务：创作、提交审核、审核、生命周期与查询。"""

from __future__ import annotations

import uuid
from datetime import datetime
from decimal import Decimal

from ticketing.identity.policies import AccessPolicy, default_access_rules
from ticketing.shared.audit import new_audit_entry
from ticketing.shared.context import AccessContext, ActorContext
from ticketing.shared.errors import NotFoundError, ValidationError
from ticketing.shared.ports import AuditPort
from ticketing.shared.types import (
    Action,
    EventId,
    EventSessionId,
    EventStatus,
    TicketTypeId,
    Visibility,
)

from .domain import Event, EventPatch, EventSession, EventSnapshot, TicketType
from .dto import CreateEventCommand
from .policies import EditReviewPolicy, ensure_publishable
from .ports import EventRepository, EventSessionRepository


class EventAuthoringService:
    def __init__(
        self,
        *,
        events: EventRepository,
        sessions: EventSessionRepository,
        audit: AuditPort,
        access_policy: AccessPolicy | None = None,
        review_policy: EditReviewPolicy | None = None,
    ) -> None:
        self._events = events
        self._sessions = sessions
        self._audit = audit
        self._access = access_policy or AccessPolicy(default_access_rules())
        self._review = review_policy or EditReviewPolicy()

    def create_draft(
        self, cmd: CreateEventCommand, actor: ActorContext
    ) -> Event:
        self._access.require(AccessContext(actor=actor), Action.EVENT_CREATE)
        _validate_command(cmd)

        event_id = EventId(uuid.uuid4().hex)
        event = Event(
            id=event_id,
            organizer_id=actor.user_id,
            title=cmd.title.strip(),
            category=cmd.category.strip(),
            location=cmd.location.strip(),
            description=cmd.description.strip(),
            cover_url=cmd.cover_url,
            start_at=None,
            end_at=None,
            sale_start_at=cmd.sale_start_at,
            registration_deadline=cmd.registration_deadline,
            status=EventStatus.DRAFT,
            visibility=Visibility.LISTED,
            delisting_reason=None,
            review_note=None,
            reviewed_by=None,
            reviewed_at=None,
            min_price=None,
            published_at=None,
            created_at=cmd.now,
            updated_at=cmd.now,
            revision=0,
            version=0,
        )
        sessions = _build_sessions(event_id, cmd)
        event.sync_derived(sessions)

        self._events.add(event)
        for session in sessions:
            self._sessions.add(session)
        self._events.save_derived(
            event.id, event.start_at, event.end_at, event.min_price, cmd.now
        )
        self._audit.record_success(
            new_audit_entry(
                action="event:create",
                actor=actor,
                target_type="event",
                target_id=str(event.id),
                after={"title": event.title, "status": event.status.value},
                now=cmd.now,
            )
        )
        return event

    def update_event(
        self, event_id: EventId, patch: EventPatch, actor: ActorContext, now: datetime
    ) -> Event:
        event = self._load_owned(event_id, actor, Action.EVENT_EDIT)
        sessions = list(self._sessions.list_by_event(event_id))
        before = EventSnapshot.from_event(event, sessions)
        before_status = event.status.value

        event.apply_edit(patch, now)
        after = EventSnapshot.from_event(event, sessions)
        if self._review.classify(before, after) and event.status is EventStatus.PUBLISHED:
            event.withdraw_for_review(now)

        event.sync_derived(sessions)
        self._events.save(event)
        self._events.save_derived(
            event.id, event.start_at, event.end_at, event.min_price, now
        )
        self._audit.record_success(
            new_audit_entry(
                action="event:edit",
                actor=actor,
                target_type="event",
                target_id=str(event.id),
                before={"status": before_status},
                after={"status": event.status.value},
                now=now,
            )
        )
        return event

    def submit_for_review(
        self, event_id: EventId, actor: ActorContext, now: datetime
    ) -> Event:
        event = self._load_owned(event_id, actor, Action.EVENT_SUBMIT)
        sessions = list(self._sessions.list_by_event(event_id))
        ensure_publishable(event, sessions)

        before = event.status.value
        event.submit_for_review(now)
        self._events.save(event)
        self._audit.record_success(
            new_audit_entry(
                action="event:submit",
                actor=actor,
                target_type="event",
                target_id=str(event.id),
                before={"status": before},
                after={"status": event.status.value},
                now=now,
            )
        )
        return event

    def _load_owned(
        self, event_id: EventId, actor: ActorContext, action: Action
    ) -> Event:
        event = self._events.get(event_id)
        if event is None:
            raise NotFoundError("活动不存在")
        self._access.require(
            AccessContext(actor=actor, owner_id=event.organizer_id), action
        )
        return event


def _validate_command(cmd: CreateEventCommand) -> None:
    for field, value in (
        ("标题", cmd.title),
        ("类型", cmd.category),
        ("地点", cmd.location),
    ):
        if not value.strip():
            raise ValidationError(f"活动{field}不能为空")
    if cmd.sale_start_at >= cmd.registration_deadline:
        raise ValidationError("开售时间必须早于报名截止时间")
    for session in cmd.sessions:
        if session.start_at >= session.end_at:
            raise ValidationError("场次开始时间必须早于结束时间")
        if session.capacity < 0:
            raise ValidationError("场次容量不能为负")
        for ticket in session.ticket_types:
            if not ticket.name.strip():
                raise ValidationError("票种名称不能为空")
            if ticket.price < 0:
                raise ValidationError("票价不能为负")
            if ticket.quota < 0:
                raise ValidationError("票种名额不能为负")


def _build_sessions(event_id: EventId, cmd: CreateEventCommand) -> list[EventSession]:
    sessions: list[EventSession] = []
    for draft in cmd.sessions:
        session_id = EventSessionId(uuid.uuid4().hex)
        tickets = [
            TicketType(
                id=TicketTypeId(uuid.uuid4().hex),
                session_id=session_id,
                name=ticket.name.strip(),
                price=Decimal(ticket.price),
                quota=ticket.quota,
                sold_count=0,
            )
            for ticket in draft.ticket_types
        ]
        sessions.append(
            EventSession(
                id=session_id,
                event_id=event_id,
                start_at=draft.start_at,
                end_at=draft.end_at,
                location=draft.location.strip() or cmd.location.strip(),
                capacity=draft.capacity,
                booked_count=0,
                next_waitlist_no=0,
                settled_at=None,
                ticket_types=tickets,
                version=0,
            )
        )
    return sessions
