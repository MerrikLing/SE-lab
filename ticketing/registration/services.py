"""报名应用服务：幂等、代报、占座/候补。"""

from __future__ import annotations

import hashlib
import json
import secrets
import uuid
from datetime import datetime

from ticketing.catalog.domain import Event, EventSession, TicketType
from ticketing.catalog.ports import EventRepository, EventSessionRepository, SeatInventoryPort
from ticketing.identity.policies import AccessPolicy, default_access_rules
from ticketing.identity.ports import AccessRepository, UserRepository
from ticketing.shared.audit import new_audit_entry
from ticketing.shared.context import AccessContext, ActorContext
from ticketing.shared.dto import DomainEvent, IdempotencyRecord
from ticketing.shared.errors import (
    IdempotencyConflict,
    NotFoundError,
    RequestInProgress,
    ValidationError,
)
from ticketing.shared.ports import AuditPort, IdempotencyStore, OutboxPort
from ticketing.shared.types import (
    Action,
    EventStatus,
    IdempotencyStatus,
    RegistrationId,
    SeatClaimReason,
    UserId,
    Visibility,
)

from .domain import Registration
from .dto import (
    RegisterCommand,
    RegisterResult,
    RegistrationOutcome,
    RegistrationOutcomeStatus,
)
from .policies import BeneficiaryPolicy
from .ports import RegistrationRepository

_SCOPE = "register"


class RegistrationService:
    def __init__(
        self,
        *,
        events: EventRepository,
        sessions: EventSessionRepository,
        registrations: RegistrationRepository,
        seats: SeatInventoryPort,
        idempotency: IdempotencyStore,
        access: AccessRepository,
        users: UserRepository,
        outbox: OutboxPort,
        audit: AuditPort,
        access_policy: AccessPolicy | None = None,
        beneficiary_policy: BeneficiaryPolicy | None = None,
    ) -> None:
        self._events = events
        self._sessions = sessions
        self._registrations = registrations
        self._seats = seats
        self._idempotency = idempotency
        self._access = access
        self._users = users
        self._outbox = outbox
        self._audit = audit
        self._access_policy = access_policy or AccessPolicy(default_access_rules())
        self._beneficiaries = beneficiary_policy or BeneficiaryPolicy()

    def register(self, cmd: RegisterCommand, actor: ActorContext) -> RegisterResult:
        key = cmd.request_id.strip()
        if not key:
            raise ValidationError("缺少幂等键")
        request_hash = _request_hash(cmd)

        existing = self._idempotency.get(actor.user_id, _SCOPE, key)
        if existing is not None:
            if existing.status is IdempotencyStatus.COMPLETED:
                if existing.request_hash != request_hash:
                    raise IdempotencyConflict("同一请求键对应不同请求")
                return RegisterResult.from_json(existing.result_json or "[]")
            if existing.status is IdempotencyStatus.IN_PROGRESS:
                raise RequestInProgress("相同请求正在处理中")

        self._beneficiaries.validate(actor.user_id, cmd.beneficiaries)
        event = self._events.get(cmd.event_id)
        if event is None:
            raise NotFoundError("活动不存在")
        session = self._sessions.get(cmd.session_id)
        if session is None or session.event_id != event.id:
            raise NotFoundError("场次不存在")
        ticket = session.find_ticket_type(cmd.ticket_type_id)
        if ticket is None:
            raise NotFoundError("票种不存在")

        event.assert_registrable(cmd.now)
        session.assert_accepting(cmd.now)
        self._authorize(event, session, actor, cmd.beneficiaries)

        self._idempotency.put(
            IdempotencyRecord(
                actor_id=actor.user_id,
                scope=_SCOPE,
                key=key,
                request_hash=request_hash,
                status=IdempotencyStatus.IN_PROGRESS,
                result_json=None,
                created_at=cmd.now,
            )
        )

        outcomes = tuple(
            self._register_one(event, session, ticket, beneficiary, actor, cmd.now)
            for beneficiary in cmd.beneficiaries
        )
        result = RegisterResult(replayed=False, outcomes=outcomes)
        self._idempotency.mark_completed(
            actor.user_id, _SCOPE, key, result.to_json(), cmd.now
        )
        self._audit.record_success(
            new_audit_entry(
                action="registration:create",
                actor=actor,
                target_type="event_session",
                target_id=str(session.id),
                after={"outcomes": len(outcomes)},
                now=cmd.now,
            )
        )
        return result

    def _authorize(
        self,
        event: Event,
        session: EventSession,
        actor: ActorContext,
        beneficiaries: tuple[UserId, ...],
    ) -> None:
        visible = (
            event.status is EventStatus.PUBLISHED
            and event.visibility is Visibility.LISTED
        )
        for beneficiary in beneficiaries:
            user = self._users.get_user(beneficiary)
            if user is None or not user.is_active:
                raise ValidationError("被代报人不存在或不可用")
            self._access_policy.require(
                AccessContext(
                    actor=actor,
                    participant_id=beneficiary,
                    is_blacklisted=self._access.is_blacklisted(
                        event.organizer_id, beneficiary
                    ),
                    is_event_visible=visible,
                ),
                Action.REGISTER,
            )

    def _register_one(
        self,
        event: Event,
        session: EventSession,
        ticket: TicketType,
        beneficiary: UserId,
        actor: ActorContext,
        now: datetime,
    ) -> RegistrationOutcome:
        existing = self._registrations.find_active(session.id, beneficiary)
        if existing is not None:
            return RegistrationOutcome(
                participant_id=beneficiary,
                status=RegistrationOutcomeStatus.ALREADY_REGISTERED,
                registration_id=existing.id,
                seat_no=existing.seat_no,
                waitlist_no=existing.waitlist_no,
            )

        claim = self._seats.claim(session.id, ticket.id, now)
        if claim.reason is SeatClaimReason.SESSION_CLOSED:
            return RegistrationOutcome(
                participant_id=beneficiary,
                status=RegistrationOutcomeStatus.SESSION_CLOSED,
                reason="场次已结束",
            )

        registration_id = RegistrationId(uuid.uuid4().hex)
        nonce = secrets.token_urlsafe(18)
        if claim.granted:
            registration = Registration.create_confirmed(
                id=registration_id,
                event_id=event.id,
                session_id=session.id,
                ticket_type_id=ticket.id,
                participant_id=beneficiary,
                purchaser_id=actor.user_id,
                seat_no=claim.seat_no or 0,
                qr_nonce=nonce,
                now=now,
            )
        else:
            registration = Registration.create_waitlisted(
                id=registration_id,
                event_id=event.id,
                session_id=session.id,
                ticket_type_id=ticket.id,
                participant_id=beneficiary,
                purchaser_id=actor.user_id,
                waitlist_no=claim.waitlist_no or 0,
                qr_nonce=nonce,
                now=now,
            )
        self._registrations.add(registration)

        if claim.granted:
            self._outbox.enqueue(
                _confirmed_event(event, session, ticket, registration, now)
            )
            return RegistrationOutcome(
                participant_id=beneficiary,
                status=RegistrationOutcomeStatus.REGISTERED,
                registration_id=registration.id,
                seat_no=registration.seat_no,
            )
        return RegistrationOutcome(
            participant_id=beneficiary,
            status=RegistrationOutcomeStatus.WAITLISTED,
            registration_id=registration.id,
            waitlist_no=registration.waitlist_no,
        )


def _request_hash(cmd: RegisterCommand) -> str:
    payload = json.dumps(
        {
            "event_id": str(cmd.event_id),
            "session_id": str(cmd.session_id),
            "ticket_type_id": str(cmd.ticket_type_id),
            "beneficiaries": [str(item) for item in cmd.beneficiaries],
        },
        ensure_ascii=False,
        sort_keys=True,
    )
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def _confirmed_event(
    event: Event,
    session: EventSession,
    ticket: TicketType,
    registration: Registration,
    now: datetime,
) -> DomainEvent:
    return DomainEvent(
        event_type="RegistrationConfirmed",
        occurred_at=now,
        payload={
            "registration_id": str(registration.id),
            "event_id": str(event.id),
            "event_title": event.title,
            "session_id": str(session.id),
            "session_time": session.start_at.isoformat(),
            "ticket_type": ticket.name,
            "participant_id": str(registration.participant_id),
            "seat_no": str(registration.seat_no) if registration.seat_no else "",
        },
    )
