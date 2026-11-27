"""报名与签到聚合。"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import datetime

from ticketing.shared.types import (
    CancelOutcome,
    CancelReason,
    CheckInMethod,
    EventId,
    EventSessionId,
    InvalidateOutcome,
    PaymentStatus,
    RefundOutcome,
    RegistrationId,
    RegistrationStatus,
    TicketTypeId,
    TransitionOverride,
    UserId,
)

from .policies import RegistrationStateMachine


@dataclass(frozen=True, slots=True)
class CheckIn:
    id: str
    registration_id: RegistrationId
    inspector_id: UserId
    checked_in_at: datetime
    method: CheckInMethod
    note: str | None = None


@dataclass
class Registration:
    id: RegistrationId
    event_id: EventId
    session_id: EventSessionId
    ticket_type_id: TicketTypeId
    participant_id: UserId
    purchaser_id: UserId
    status: RegistrationStatus
    waitlist_no: int | None
    seat_no: int | None
    payment_status: PaymentStatus
    payment_ref: str
    qr_nonce: str
    check_in: CheckIn | None
    created_at: datetime
    updated_at: datetime
    version: int

    @classmethod
    def create_confirmed(
        cls,
        *,
        id: RegistrationId,
        event_id: EventId,
        session_id: EventSessionId,
        ticket_type_id: TicketTypeId,
        participant_id: UserId,
        purchaser_id: UserId,
        seat_no: int,
        qr_nonce: str,
        now: datetime,
    ) -> "Registration":
        return cls(
            id=id,
            event_id=event_id,
            session_id=session_id,
            ticket_type_id=ticket_type_id,
            participant_id=participant_id,
            purchaser_id=purchaser_id,
            status=RegistrationStatus.REGISTERED,
            waitlist_no=None,
            seat_no=seat_no,
            payment_status=PaymentStatus.PAID,
            payment_ref=f"sim:{id}",
            qr_nonce=qr_nonce,
            check_in=None,
            created_at=now,
            updated_at=now,
            version=0,
        )

    @classmethod
    def create_waitlisted(
        cls,
        *,
        id: RegistrationId,
        event_id: EventId,
        session_id: EventSessionId,
        ticket_type_id: TicketTypeId,
        participant_id: UserId,
        purchaser_id: UserId,
        waitlist_no: int,
        qr_nonce: str,
        now: datetime,
    ) -> "Registration":
        return cls(
            id=id,
            event_id=event_id,
            session_id=session_id,
            ticket_type_id=ticket_type_id,
            participant_id=participant_id,
            purchaser_id=purchaser_id,
            status=RegistrationStatus.WAITLISTED,
            waitlist_no=waitlist_no,
            seat_no=None,
            payment_status=PaymentStatus.PAID,
            payment_ref=f"sim:{id}",
            qr_nonce=qr_nonce,
            check_in=None,
            created_at=now,
            updated_at=now,
            version=0,
        )

    @property
    def is_active(self) -> bool:
        return self.status in {
            RegistrationStatus.WAITLISTED,
            RegistrationStatus.REGISTERED,
            RegistrationStatus.CHECKED_IN,
            RegistrationStatus.ABSENT,
        }

    def promote(self, seat_no: int, now: datetime) -> None:
        RegistrationStateMachine.ensure(
            self.status, RegistrationStatus.REGISTERED
        )
        self.status = RegistrationStatus.REGISTERED
        self.seat_no = seat_no
        self.updated_at = now

    def cancel(
        self, by: UserId | None, reason: CancelReason, now: datetime
    ) -> CancelOutcome:
        if self.status is RegistrationStatus.CANCELLED:
            return CancelOutcome.ALREADY_TERMINAL
        RegistrationStateMachine.ensure(self.status, RegistrationStatus.CANCELLED)
        self.status = RegistrationStatus.CANCELLED
        self.updated_at = now
        return CancelOutcome.CANCELLED

    def invalidate(self, reason: str, now: datetime) -> InvalidateOutcome:
        if self.status in {
            RegistrationStatus.INVALIDATED,
            RegistrationStatus.CANCELLED,
            RegistrationStatus.CHECKED_IN,
            RegistrationStatus.ABSENT,
        }:
            return InvalidateOutcome.ALREADY_INVALID
        RegistrationStateMachine.ensure(
            self.status, RegistrationStatus.INVALIDATED
        )
        self.status = RegistrationStatus.INVALIDATED
        self.updated_at = now
        return InvalidateOutcome.INVALIDATED

    def check_in_now(
        self, inspector_id: UserId, method: CheckInMethod, now: datetime
    ) -> CheckIn:
        RegistrationStateMachine.ensure(
            self.status, RegistrationStatus.CHECKED_IN
        )
        check_in = CheckIn(
            id=uuid.uuid4().hex,
            registration_id=self.id,
            inspector_id=inspector_id,
            checked_in_at=now,
            method=method,
        )
        self.check_in = check_in
        self.status = RegistrationStatus.CHECKED_IN
        self.updated_at = now
        return check_in

    def mark_absent(self, now: datetime) -> None:
        RegistrationStateMachine.ensure(self.status, RegistrationStatus.ABSENT)
        self.status = RegistrationStatus.ABSENT
        self.updated_at = now

    def make_up_check_in(
        self, inspector_id: UserId, reason: str, now: datetime
    ) -> CheckIn:
        RegistrationStateMachine.ensure(
            self.status,
            RegistrationStatus.CHECKED_IN,
            TransitionOverride.MANUAL_CHECK_IN,
        )
        check_in = CheckIn(
            id=uuid.uuid4().hex,
            registration_id=self.id,
            inspector_id=inspector_id,
            checked_in_at=now,
            method=CheckInMethod.MAKEUP,
            note=reason,
        )
        self.check_in = check_in
        self.status = RegistrationStatus.CHECKED_IN
        self.updated_at = now
        return check_in

    def refund(self, now: datetime) -> RefundOutcome:
        if self.payment_status is PaymentStatus.REFUNDED:
            return RefundOutcome.ALREADY_REFUNDED
        self.payment_status = PaymentStatus.REFUNDED
        self.updated_at = now
        return RefundOutcome.REFUNDED
