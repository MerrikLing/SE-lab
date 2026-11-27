"""报名应用服务：幂等、代报、占座/候补。"""

from __future__ import annotations

import hashlib
import json
import secrets
import uuid
from datetime import datetime

from ticketing.catalog.ports import EventRepository, EventSessionRepository, SeatInventoryPort
from ticketing.identity.policies import AccessPolicy, default_access_rules
from ticketing.identity.ports import AccessRepository, UserRepository
from ticketing.shared.audit import new_audit_entry
from ticketing.shared.context import SYSTEM_ACTOR, AccessContext, ActorContext
from ticketing.shared.dto import DomainEvent, IdempotencyRecord, TicketToken
from ticketing.shared.errors import (
    ConflictError,
    IdempotencyConflict,
    NotFoundError,
    PermissionDenied,
    RequestInProgress,
    ValidationError,
)
from ticketing.shared.ports import (
    AuditPort,
    IdempotencyStore,
    OutboxPort,
    QrCodec,
)
from ticketing.shared.types import (
    Action,
    CancelOutcome,
    CancelReason,
    EventSessionId,
    EventStatus,
    IdempotencyStatus,
    RegistrationId,
    RegistrationStatus,
    SeatClaimReason,
    UserId,
    Visibility,
)

from .domain import Registration
from .dto import (
    CancelResult,
    RegisterCommand,
    RegisterResult,
    RegistrationOutcome,
    RegistrationOutcomeStatus,
    RegistrationView,
)
from .policies import BeneficiaryPolicy
from .ports import (
    EventBooking,
    RegistrationRepository,
    SessionBooking,
    TicketBooking,
)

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
        qr_codec: QrCodec | None = None,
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
        self._qr = qr_codec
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
                after={
                    "outcomes": [outcome.to_dict() for outcome in outcomes]
                },
                now=cmd.now,
            )
        )
        return result

    def cancel(
        self, registration_id: RegistrationId, actor: ActorContext, now: datetime
    ) -> CancelResult:
        registration = self._registrations.get_for_update(registration_id)
        if registration is None:
            raise NotFoundError("报名不存在")
        self._access_policy.require(
            AccessContext(
                actor=actor,
                participant_id=registration.participant_id,
                purchaser_id=registration.purchaser_id,
            ),
            Action.REGISTRATION_CANCEL,
        )

        original_status = registration.status
        outcome = registration.cancel(
            actor.user_id, CancelReason.USER_CANCELLED, now
        )
        if outcome is CancelOutcome.ALREADY_TERMINAL:
            return CancelResult(outcome)

        session = self._sessions.get(registration.session_id)
        event = self._events.get(registration.event_id)
        if session is None or event is None:
            raise NotFoundError("场次或活动不存在")

        if original_status is RegistrationStatus.WAITLISTED:
            registration.refund(now)
        self._registrations.save(registration)

        promoted: Registration | None = None
        if original_status is RegistrationStatus.REGISTERED:
            promoted = self._promote_next(
                event, session, registration, actor, now
            )
            if promoted is None:
                self._seats.release(session.id, registration.ticket_type_id)

        self._outbox.enqueue(_cancelled_event(event, session, registration, now))
        self._audit.record_success(
            new_audit_entry(
                action="registration:cancel",
                actor=actor,
                target_type="registration",
                target_id=str(registration.id),
                before={"status": original_status.value},
                after={"status": registration.status.value},
                now=now,
            )
        )
        return CancelResult(
            outcome=outcome,
            promoted_registration_id=promoted.id if promoted else None,
            promoted_seat_no=promoted.seat_no if promoted else None,
        )

    def show_ticket(
        self, registration_id: RegistrationId, actor: ActorContext, now: datetime
    ) -> str:
        registration = self._registrations.get(registration_id)
        if registration is None:
            raise NotFoundError("报名不存在")
        if actor.user_id not in (
            registration.participant_id,
            registration.purchaser_id,
        ):
            raise PermissionDenied("只能查看本人报名")
        if registration.status not in (
            RegistrationStatus.REGISTERED,
            RegistrationStatus.CHECKED_IN,
        ):
            raise ValidationError("该报名当前没有可用票证")
        if self._qr is None:
            raise ValidationError("二维码服务未配置")
        return self._qr.sign(
            TicketToken(
                registration_id=registration.id,
                session_id=registration.session_id,
                nonce=registration.qr_nonce,
                issued_at=now,
            )
        )

    def list_my(self, actor: ActorContext) -> list[Registration]:
        records = {
            record.id: record
            for record in [
                *self._registrations.list_by_participant(actor.user_id),
                *self._registrations.list_by_purchaser(actor.user_id),
            ]
        }
        return sorted(
            records.values(), key=lambda record: record.created_at, reverse=True
        )

    def list_my_views(self, actor: ActorContext) -> list[RegistrationView]:
        views: list[RegistrationView] = []
        for record in self.list_my(actor):
            event = self._events.get(record.event_id)
            session = self._sessions.get(record.session_id)
            ticket = (
                session.find_ticket_type(record.ticket_type_id)
                if session is not None
                else None
            )
            views.append(
                RegistrationView(
                    registration_id=record.id,
                    event_id=record.event_id,
                    event_title=event.title if event else "",
                    session_id=record.session_id,
                    session_start_at=session.start_at if session else None,
                    session_location=session.location if session else "",
                    ticket_type=ticket.name if ticket else "",
                    status=record.status,
                    waitlist_no=record.waitlist_no,
                    seat_no=record.seat_no,
                    payment_status=record.payment_status,
                    created_at=record.created_at,
                    checked_in_at=(
                        record.check_in.checked_in_at
                        if record.check_in
                        else None
                    ),
                )
            )
        return views

    def promote_available(self, session_id: EventSessionId, now: datetime) -> int:
        session = self._sessions.get(session_id)
        if session is None:
            raise NotFoundError("场次不存在")
        event = self._events.get(session.event_id)
        if event is None:
            raise NotFoundError("活动不存在")

        promoted = 0
        after_waitlist_no: int | None = None
        while True:
            batch = list(
                self._registrations.next_waitlist_candidates(
                    session_id, after_waitlist_no, 50
                )
            )
            if not batch:
                return promoted
            for candidate in batch:
                after_waitlist_no = candidate.waitlist_no
                fresh = self._registrations.get_for_update(candidate.id)
                if (
                    fresh is None
                    or fresh.status is not RegistrationStatus.WAITLISTED
                ):
                    continue
                ticket = session.find_ticket_type(fresh.ticket_type_id)
                if ticket is None:
                    continue
                snapshot = self._seats.snapshot(session_id)
                if snapshot.booked >= snapshot.capacity:
                    return promoted
                if (
                    snapshot.ticket_sold.get(fresh.ticket_type_id, 0)
                    >= ticket.quota
                ):
                    continue
                claim = self._seats.claim(session_id, fresh.ticket_type_id, now)
                if not claim.granted:
                    if claim.reason in (
                        SeatClaimReason.SESSION_FULL,
                        SeatClaimReason.SESSION_CLOSED,
                    ):
                        return promoted
                    continue
                fresh.promote(claim.seat_no or 0, now)
                self._registrations.save(fresh)
                self._outbox.enqueue(
                    _promoted_event(event, session, fresh, ticket.name, now)
                )
                self._audit.record_success(
                    new_audit_entry(
                        action="registration:promote",
                        actor=SYSTEM_ACTOR,
                        target_type="registration",
                        target_id=str(fresh.id),
                        before={"status": "waitlisted"},
                        after={
                            "status": "registered",
                            "seat_no": fresh.seat_no,
                        },
                        now=now,
                    )
                )
                promoted += 1

    def _promote_next(
        self,
        event: EventBooking,
        session: SessionBooking,
        canceled: Registration,
        actor: ActorContext,
        now: datetime,
    ) -> Registration | None:
        after_waitlist_no: int | None = None
        while True:
            batch = list(
                self._registrations.next_waitlist_candidates(
                    session.id, after_waitlist_no, 50
                )
            )
            if not batch:
                return None
            for candidate in batch:
                after_waitlist_no = candidate.waitlist_no
                fresh = self._registrations.get_for_update(candidate.id)
                if (
                    fresh is None
                    or fresh.status is not RegistrationStatus.WAITLISTED
                ):
                    continue
                claim = self._seats.reserve_for_promotion(
                    session.id,
                    canceled.ticket_type_id,
                    fresh.ticket_type_id,
                    canceled.seat_no or 0,
                    now,
                )
                if claim.granted:
                    fresh.promote(claim.seat_no or 0, now)
                    self._registrations.save(fresh)
                    ticket = session.find_ticket_type(fresh.ticket_type_id)
                    self._outbox.enqueue(
                        _promoted_event(
                            event,
                            session,
                            fresh,
                            ticket.name if ticket else "",
                            now,
                        )
                    )
                    self._audit.record_success(
                        new_audit_entry(
                            action="registration:promote",
                            actor=actor,
                            target_type="registration",
                            target_id=str(fresh.id),
                            before={"status": "waitlisted"},
                            after={
                                "status": "registered",
                                "seat_no": fresh.seat_no,
                            },
                            now=now,
                        )
                    )
                    return fresh
                if claim.reason is SeatClaimReason.SESSION_CLOSED:
                    return None

    def _authorize(
        self,
        event: EventBooking,
        session: SessionBooking,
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
        event: EventBooking,
        session: SessionBooking,
        ticket: TicketBooking,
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
        try:
            self._registrations.add(registration)
        except ConflictError:
            existing = self._registrations.find_active(session.id, beneficiary)
            if existing is not None:
                self._seats.release(session.id, ticket.id)
                return RegistrationOutcome(
                    participant_id=beneficiary,
                    status=RegistrationOutcomeStatus.ALREADY_REGISTERED,
                    registration_id=existing.id,
                    seat_no=existing.seat_no,
                    waitlist_no=existing.waitlist_no,
                )
            raise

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


def _cancelled_event(
    event: EventBooking,
    session: SessionBooking,
    registration: Registration,
    now: datetime,
) -> DomainEvent:
    return DomainEvent(
        event_type="RegistrationCancelled",
        occurred_at=now,
        payload={
            "registration_id": str(registration.id),
            "event_id": str(event.id),
            "event_title": event.title,
            "session_id": str(session.id),
            "participant_id": str(registration.participant_id),
        },
    )


def _promoted_event(
    event: EventBooking,
    session: SessionBooking,
    registration: Registration,
    ticket_name: str,
    now: datetime,
) -> DomainEvent:
    return DomainEvent(
        event_type="RegistrationPromoted",
        occurred_at=now,
        payload={
            "registration_id": str(registration.id),
            "event_id": str(event.id),
            "event_title": event.title,
            "session_id": str(session.id),
            "session_time": session.start_at.strftime("%Y-%m-%d %H:%M UTC"),
            "ticket_type": ticket_name,
            "participant_id": str(registration.participant_id),
            "seat_no": str(registration.seat_no) if registration.seat_no else "",
            "waitlist_no": str(registration.waitlist_no)
            if registration.waitlist_no
            else "",
        },
    )


def _confirmed_event(
    event: EventBooking,
    session: SessionBooking,
    ticket: TicketBooking,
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
            "session_time": session.start_at.strftime("%Y-%m-%d %H:%M UTC"),
            "ticket_type": ticket.name,
            "participant_id": str(registration.participant_id),
            "seat_no": str(registration.seat_no) if registration.seat_no else "",
        },
    )
