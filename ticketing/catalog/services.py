"""活动应用服务：创作、提交审核、审核、生命周期与查询。"""

from __future__ import annotations

import uuid
from datetime import datetime
from decimal import Decimal
from typing import Any, Callable

from ticketing.identity.policies import AccessPolicy, default_access_rules
from ticketing.identity.ports import AccessRepository, UserRepository
from ticketing.shared.audit import new_audit_entry
from ticketing.shared.context import AccessContext, ActorContext
from ticketing.shared.dto import (
    DomainEvent,
    EventCardView,
    EventDetailView,
    EventSearchCriteria,
    Page,
    PageRequest,
    PendingEventView,
)
from ticketing.shared.errors import (
    ConcurrencyConflict,
    IllegalTransition,
    NotFoundError,
    ValidationError,
)
from ticketing.shared.ports import (
    AuditPort,
    EventSearchReadPort,
    OutboxPort,
    RegistrationInvalidationPort,
)
from ticketing.shared.types import (
    Action,
    EventId,
    EventSessionId,
    EventStatus,
    Role,
    TicketTypeId,
    UserId,
    Visibility,
)

from .commands import EventPatch
from .domain import Event, EventSession, EventSnapshot, TicketType
from .dto import (
    CancelEventResult,
    CreateEventCommand,
    OwnedEventView,
    SessionDraft,
    TicketTypeDraft,
    UpdateSessionCommand,
    UpdateTicketTypeCommand,
)
from .policies import EditReviewPolicy, ensure_publishable
from .ports import (
    EventRepository,
    EventSessionRepository,
    SeatInventoryPort,
    WaitlistPromotionPort,
)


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
        sessions = [
            _build_session(event_id, draft, cmd.location) for draft in cmd.sessions
        ]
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
            if not ticket.price.is_finite():
                raise ValidationError("票价必须是有限数值")
            if ticket.price < 0:
                raise ValidationError("票价不能为负")
            if ticket.quota < 0:
                raise ValidationError("票种名额不能为负")


class EventReviewService:
    def __init__(
        self,
        *,
        events: EventRepository,
        audit: AuditPort,
        outbox: OutboxPort,
        sessions: EventSessionRepository,
        users: UserRepository | None = None,
        access_policy: AccessPolicy | None = None,
    ) -> None:
        self._events = events
        self._audit = audit
        self._outbox = outbox
        self._users = users
        self._sessions = sessions
        self._access = access_policy or AccessPolicy(default_access_rules())

    def list_pending(
        self, actor: ActorContext, page: PageRequest
    ) -> Page[PendingEventView]:
        self._access.require(AccessContext(actor=actor), Action.EVENT_REVIEW)
        events = self._events.list_by_status(EventStatus.PENDING_REVIEW, page)
        views: list[PendingEventView] = []
        for event in events.items:
            organizer = (
                self._users.get_user(event.organizer_id)
                if self._users is not None
                else None
            )
            session_count = (
                self._sessions.count_by_event(event.id)
                if self._sessions is not None
                else 0
            )
            views.append(
                PendingEventView(
                    event_id=event.id,
                    title=event.title,
                    organizer_name=organizer.display_name if organizer else "",
                    submitted_at=event.updated_at,
                    revision=event.revision,
                    location=event.location,
                    start_at=event.start_at,
                    end_at=event.end_at,
                    min_price=event.min_price,
                    status=event.status,
                    session_count=session_count,
                )
            )
        return Page(
            items=views,
            total=events.total,
            page=events.page,
            size=events.size,
        )

    def approve(
        self, event_id: EventId, comment: str | None, actor: ActorContext, now: datetime
    ) -> Event:
        self._access.require(AccessContext(actor=actor), Action.EVENT_REVIEW)
        event = self._load(event_id)
        sessions = list(self._sessions.list_by_event(event.id))
        ensure_publishable(event, sessions)
        event.approve(actor.user_id, comment, now)
        self._events.save(event)
        self._outbox.enqueue(
            _review_event(event, approved=True, comment=comment or "", now=now)
        )
        self._audit.record_success(
            new_audit_entry(
                action="event:review",
                actor=actor,
                target_type="event",
                target_id=str(event.id),
                before={"status": EventStatus.PENDING_REVIEW.value},
                after={"status": event.status.value, "comment": comment or ""},
                now=now,
            )
        )
        return event

    def reject(
        self, event_id: EventId, comment: str, actor: ActorContext, now: datetime
    ) -> Event:
        self._access.require(AccessContext(actor=actor), Action.EVENT_REVIEW)
        event = self._load(event_id)
        event.reject(actor.user_id, comment, now)
        self._events.save(event)
        self._outbox.enqueue(
            _review_event(event, approved=False, comment=comment, now=now)
        )
        self._audit.record_success(
            new_audit_entry(
                action="event:review",
                actor=actor,
                target_type="event",
                target_id=str(event.id),
                before={"status": EventStatus.PENDING_REVIEW.value},
                after={"status": event.status.value, "comment": comment},
                now=now,
            )
        )
        return event

    def unlist(
        self, event_id: EventId, reason: str, actor: ActorContext, now: datetime
    ) -> Event:
        self._access.require(AccessContext(actor=actor), Action.EVENT_UNLIST)
        if not reason.strip():
            raise ValidationError("下架必须填写理由")
        event = self._load(event_id)
        before = event.visibility.value
        event.unlist(reason.strip(), actor.user_id, now)
        self._events.save(event)
        self._audit.record_success(
            new_audit_entry(
                action="event:unlist",
                actor=actor,
                target_type="event",
                target_id=str(event.id),
                before={"visibility": before},
                after={"visibility": event.visibility.value, "reason": reason.strip()},
                now=now,
            )
        )
        return event

    def relist(self, event_id: EventId, actor: ActorContext, now: datetime) -> Event:
        self._access.require(AccessContext(actor=actor), Action.EVENT_UNLIST)
        event = self._load(event_id)
        before = event.visibility.value
        event.relist(actor.user_id, now)
        self._events.save(event)
        self._audit.record_success(
            new_audit_entry(
                action="event:relist",
                actor=actor,
                target_type="event",
                target_id=str(event.id),
                before={"visibility": before},
                after={"visibility": event.visibility.value},
                now=now,
            )
        )
        return event

    def _load(self, event_id: EventId) -> Event:
        event = self._events.get(event_id)
        if event is None:
            raise NotFoundError("活动不存在")
        return event


def _review_event(
    event: Event, *, approved: bool, comment: str, now: datetime
) -> DomainEvent:
    return DomainEvent(
        event_type="ReviewDecided",
        occurred_at=now,
        payload={
            "event_id": str(event.id),
            "event_title": event.title,
            "organizer_id": str(event.organizer_id),
            "approved": "true" if approved else "false",
            "comment": comment,
            "revision": str(event.revision),
        },
    )


class EventLifecycleService:
    def __init__(
        self,
        *,
        events: EventRepository,
        sessions: EventSessionRepository,
        seats: SeatInventoryPort,
        invalidation: RegistrationInvalidationPort,
        outbox: OutboxPort,
        audit: AuditPort,
        access_policy: AccessPolicy | None = None,
    ) -> None:
        self._events = events
        self._sessions = sessions
        self._seats = seats
        self._invalidation = invalidation
        self._outbox = outbox
        self._audit = audit
        self._access = access_policy or AccessPolicy(default_access_rules())

    def cancel_event(
        self, event_id: EventId, reason: str, actor: ActorContext, now: datetime
    ) -> CancelEventResult:
        event = self._events.get(event_id)
        if event is None:
            raise NotFoundError("活动不存在")
        self._access.require(
            AccessContext(actor=actor, owner_id=event.organizer_id),
            Action.EVENT_CANCEL,
        )
        if not reason.strip():
            raise ValidationError("取消活动必须填写理由")

        sessions = list(self._sessions.list_by_event(event_id))
        earliest = min(
            (session.start_at for session in sessions), default=None
        )
        event.assert_cancellable(now, earliest)
        before_status = event.status.value

        event.cancel(now)
        report = self._invalidation.invalidate_for_event(
            event_id, reason.strip(), now
        )
        for session in sessions:
            self._seats.reset(session.id)

        self._events.save(event)
        self._outbox.enqueue(_event_cancelled_event(event, now))
        self._audit.record_success(
            new_audit_entry(
                action="event:cancel",
                actor=actor,
                target_type="event",
                target_id=str(event.id),
                before={"status": before_status},
                after={
                    "status": event.status.value,
                    "invalidated": report.invalidated,
                    "refunded": report.refunded,
                    "skipped_terminal": report.skipped_terminal,
                },
                now=now,
            )
        )
        return CancelEventResult(
            event=event,
            invalidated=report.invalidated,
            refunded=report.refunded,
            skipped_terminal=report.skipped_terminal,
        )


class EventQueryService:
    def __init__(
        self,
        *,
        events: EventRepository,
        search: EventSearchReadPort,
        sessions: EventSessionRepository | None = None,
    ) -> None:
        self._events = events
        self._search = search
        self._sessions = sessions

    def list_owned(self, actor: ActorContext) -> list[OwnedEventView]:
        views: list[OwnedEventView] = []
        for event in self._events.list_by_organizer(actor.user_id):
            session_count = (
                self._sessions.count_by_event(event.id)
                if self._sessions is not None
                else 0
            )
            views.append(
                OwnedEventView(
                    event_id=event.id,
                    title=event.title,
                    category=event.category,
                    location=event.location,
                    status=event.status,
                    visibility=event.visibility,
                    start_at=event.start_at,
                    end_at=event.end_at,
                    sale_start_at=event.sale_start_at,
                    registration_deadline=event.registration_deadline,
                    min_price=event.min_price,
                    revision=event.revision,
                    session_count=session_count,
                )
            )
        return views

    def search(self, criteria: EventSearchCriteria) -> Page[EventCardView]:
        return self._search.search(criteria)

    def event_title(self, event_id: EventId) -> str | None:
        event = self._events.get(event_id)
        return event.title if event else None

    def get_detail(
        self, event_id: EventId, viewer: ActorContext | None
    ) -> EventDetailView:
        event = self._events.get(event_id)
        if event is None:
            raise NotFoundError("活动不存在")
        if not event.is_visible_in_search():
            visible_to_viewer = viewer is not None and (
                viewer.has_role(Role.ADMIN)
                or viewer.user_id == event.organizer_id
            )
            if not visible_to_viewer:
                raise NotFoundError("活动不存在")
        detail = self._search.get_detail(event_id, viewer)
        if detail is None:
            raise NotFoundError("活动不存在")
        return detail


def _event_cancelled_event(event: Event, now: datetime) -> DomainEvent:
    return DomainEvent(
        event_type="EventCancelled",
        occurred_at=now,
        payload={"event_id": str(event.id), "event_title": event.title},
    )


class SessionManagementService:
    def __init__(
        self,
        *,
        events: EventRepository,
        sessions: EventSessionRepository,
        seats: SeatInventoryPort,
        users: UserRepository,
        access: AccessRepository,
        audit: AuditPort,
        promotion: WaitlistPromotionPort | None = None,
        access_policy: AccessPolicy | None = None,
        review_policy: EditReviewPolicy | None = None,
    ) -> None:
        self._events = events
        self._sessions = sessions
        self._seats = seats
        self._users = users
        self._access_repo = access
        self._audit = audit
        self._promotion = promotion
        self._access = access_policy or AccessPolicy(default_access_rules())
        self._review = review_policy or EditReviewPolicy()

    def add_session(
        self, event_id: EventId, draft: SessionDraft, actor: ActorContext, now: datetime
    ) -> EventSession:
        def mutate(event: Event, sessions: list[EventSession]) -> EventSession:
            session = _build_session(event.id, draft, event.location)
            self._sessions.add(session)
            sessions.append(session)
            return session

        return self._apply_structural_change(event_id, actor, now, mutate)

    def update_session(
        self,
        session_id: EventSessionId,
        cmd: UpdateSessionCommand,
        actor: ActorContext,
        now: datetime,
    ) -> EventSession:
        loaded = self._require_session(session_id)

        def mutate(_event: Event, sessions: list[EventSession]) -> EventSession:
            session = _find_session(sessions, session_id)
            old_capacity = session.capacity
            if cmd.capacity is not None and cmd.capacity != session.capacity:
                session.assert_capacity_allows(cmd.capacity, session.booked_count)
                if not self._seats.resize(session.id, cmd.capacity):
                    raise ConcurrencyConflict("容量更新冲突，请重试")
                session.capacity = cmd.capacity
            if cmd.start_at is not None:
                session.start_at = cmd.start_at
            if cmd.end_at is not None:
                session.end_at = cmd.end_at
            if cmd.location is not None:
                session.location = cmd.location.strip() or session.location
            if session.start_at >= session.end_at:
                raise ValidationError("场次开始时间必须早于结束时间")
            self._sessions.save_metadata(session)
            if (
                session.capacity > old_capacity
                and self._promotion is not None
            ):
                self._promotion.promote_available(session.id, now)
            return session

        return self._apply_structural_change(loaded.event_id, actor, now, mutate)

    def remove_session(
        self, session_id: EventSessionId, actor: ActorContext, now: datetime
    ) -> None:
        loaded = self._require_session(session_id)
        snapshot = self._seats.snapshot(session_id)
        if snapshot.booked > 0 or snapshot.waitlist_count > 0:
            raise ValidationError("场次已有报名或候补，不能删除")

        def mutate(_event: Event, sessions: list[EventSession]) -> None:
            self._sessions.remove(session_id)
            sessions.remove(_find_session(sessions, session_id))

        self._apply_structural_change(loaded.event_id, actor, now, mutate)

    def add_ticket_type(
        self,
        session_id: EventSessionId,
        draft: TicketTypeDraft,
        actor: ActorContext,
        now: datetime,
    ) -> TicketType:
        loaded = self._require_session(session_id)
        _validate_ticket(draft.name, draft.price, draft.quota)

        def mutate(_event: Event, sessions: list[EventSession]) -> TicketType:
            session = _find_session(sessions, session_id)
            ticket = TicketType(
                id=TicketTypeId(uuid.uuid4().hex),
                session_id=session_id,
                name=draft.name.strip(),
                price=Decimal(draft.price),
                quota=draft.quota,
                sold_count=0,
            )
            session.ticket_types.append(ticket)
            self._sessions.save_metadata(session)
            return ticket

        return self._apply_structural_change(loaded.event_id, actor, now, mutate)

    def update_ticket_type(
        self,
        session_id: EventSessionId,
        ticket_type_id: TicketTypeId,
        cmd: UpdateTicketTypeCommand,
        actor: ActorContext,
        now: datetime,
    ) -> TicketType:
        loaded = self._require_session(session_id)

        def mutate(_event: Event, sessions: list[EventSession]) -> TicketType:
            session = _find_session(sessions, session_id)
            ticket = session.find_ticket_type(ticket_type_id)
            if ticket is None:
                raise NotFoundError("票种不存在")
            old_quota = ticket.quota
            if cmd.name is not None:
                ticket.name = cmd.name.strip() or ticket.name
            if cmd.price is not None:
                if not cmd.price.is_finite():
                    raise ValidationError("票价必须是有限数值")
                if cmd.price < 0:
                    raise ValidationError("票价不能为负")
                ticket.price = cmd.price
            if cmd.quota is not None:
                if cmd.quota < ticket.sold_count:
                    raise ValidationError("票种名额不得小于已售数")
                ticket.quota = cmd.quota
            self._sessions.save_metadata(session)
            if ticket.quota > old_quota and self._promotion is not None:
                self._promotion.promote_available(session_id, now)
            return ticket

        return self._apply_structural_change(loaded.event_id, actor, now, mutate)

    def remove_ticket_type(
        self,
        session_id: EventSessionId,
        ticket_type_id: TicketTypeId,
        actor: ActorContext,
        now: datetime,
    ) -> None:
        loaded = self._require_session(session_id)

        def mutate(_event: Event, sessions: list[EventSession]) -> None:
            session = _find_session(sessions, session_id)
            ticket = session.find_ticket_type(ticket_type_id)
            if ticket is None:
                raise NotFoundError("票种不存在")
            if ticket.sold_count > 0:
                raise ValidationError("已售出票种不能删除")
            session.ticket_types.remove(ticket)
            self._sessions.remove_ticket_type(ticket_type_id)

        self._apply_structural_change(loaded.event_id, actor, now, mutate)

    def assign_inspector(
        self,
        session_id: EventSessionId,
        inspector_id: UserId,
        actor: ActorContext,
        now: datetime,
    ) -> None:
        self._require_session_for(actor, session_id, Action.ASSIGN_INSPECTOR)
        inspector = self._users.get_user(inspector_id)
        if inspector is None or not inspector.has_role(Role.INSPECTOR):
            raise ValidationError("只能分配检票员角色")
        self._access_repo.assign_inspector(
            session_id, inspector_id, actor.user_id, now
        )
        self._audit.record_success(
            new_audit_entry(
                action="inspector:assign",
                actor=actor,
                target_type="event_session",
                target_id=str(session_id),
                after={"inspector_id": str(inspector_id)},
                now=now,
            )
        )

    def revoke_inspector(
        self,
        session_id: EventSessionId,
        inspector_id: UserId,
        actor: ActorContext,
        now: datetime,
    ) -> None:
        self._require_session_for(actor, session_id, Action.ASSIGN_INSPECTOR)
        self._access_repo.remove_assignment(session_id, inspector_id, now)
        self._audit.record_success(
            new_audit_entry(
                action="inspector:revoke",
                actor=actor,
                target_type="event_session",
                target_id=str(session_id),
                before={"inspector_id": str(inspector_id)},
                now=now,
            )
        )

    def _require_session(self, session_id: EventSessionId) -> EventSession:
        session = self._sessions.get(session_id)
        if session is None:
            raise NotFoundError("场次不存在")
        return session

    def _require_session_for(
        self, actor: ActorContext, session_id: EventSessionId, action: Action
    ) -> EventSession:
        session = self._require_session(session_id)
        event = self._events.get(session.event_id)
        if event is None:
            raise NotFoundError("活动不存在")
        self._access.require(
            AccessContext(
                actor=actor, owner_id=event.organizer_id, session_id=session_id
            ),
            action,
        )
        return session

    def _apply_structural_change(
        self,
        event_id: EventId,
        actor: ActorContext,
        now: datetime,
        mutate: Callable[[Event, list[EventSession]], Any],
    ) -> Any:
        event = self._events.get(event_id)
        if event is None:
            raise NotFoundError("活动不存在")
        self._access.require(
            AccessContext(actor=actor, owner_id=event.organizer_id), Action.EVENT_EDIT
        )
        if event.status in (EventStatus.ENDED, EventStatus.CANCELLED):
            raise IllegalTransition("已结束或已取消的活动不能编辑")
        sessions = list(self._sessions.list_by_event(event_id))
        event.sync_derived(sessions)
        before = EventSnapshot.from_event(event, sessions)
        result = mutate(event, sessions)
        event.sync_derived(sessions)
        after = EventSnapshot.from_event(event, sessions)
        if (
            event.status is EventStatus.PUBLISHED
            and self._review.classify(before, after)
        ):
            event.withdraw_for_review(now)
        self._events.save(event)
        self._events.save_derived(
            event.id, event.start_at, event.end_at, event.min_price, now
        )
        self._audit.record_success(
            new_audit_entry(
                action="event:structure",
                actor=actor,
                target_type="event",
                target_id=str(event.id),
                after={"status": event.status.value},
                now=now,
            )
        )
        return result


def _find_session(
    sessions: list[EventSession], session_id: EventSessionId
) -> EventSession:
    for session in sessions:
        if session.id == session_id:
            return session
    raise NotFoundError("场次不存在")


def _validate_ticket(name: str, price: Decimal, quota: int) -> None:
    if not name.strip():
        raise ValidationError("票种名称不能为空")
    if not price.is_finite():
        raise ValidationError("票价必须是有限数值")
    if price < 0:
        raise ValidationError("票价不能为负")
    if quota < 0:
        raise ValidationError("票种名额不能为负")


def _build_session(
    event_id: EventId, draft: SessionDraft, fallback_location: str
) -> EventSession:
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
    return EventSession(
        id=session_id,
        event_id=event_id,
        start_at=draft.start_at,
        end_at=draft.end_at,
        location=draft.location.strip() or fallback_location.strip(),
        capacity=draft.capacity,
        booked_count=0,
        next_waitlist_no=0,
        settled_at=None,
        ticket_types=tickets,
        version=0,
    )
