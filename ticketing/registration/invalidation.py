"""活动取消时批量失效报名并模拟退款。

必须在调用方已开启的 UoW 内执行；不得自行提交。
"""

from __future__ import annotations

from datetime import datetime

from ticketing.shared.dto import InvalidationReport
from ticketing.shared.ports import PaymentGateway
from ticketing.shared.types import (
    EventId,
    InvalidateOutcome,
    PaymentStatus,
    RefundOutcome,
)

from .ports import RegistrationRepository


class RegistrationInvalidationService:
    def __init__(
        self,
        registrations: RegistrationRepository,
        payments: PaymentGateway,
    ) -> None:
        self._registrations = registrations
        self._payments = payments

    def invalidate_for_event(
        self, event_id: EventId, reason: str, now: datetime
    ) -> InvalidationReport:
        invalidated = 0
        refunded = 0
        skipped = 0

        for registration in self._registrations.list_by_event(event_id):
            outcome = registration.invalidate(reason, now)
            if outcome is InvalidateOutcome.ALREADY_INVALID:
                skipped += 1
                continue
            invalidated += 1
            if registration.payment_status is PaymentStatus.PAID:
                self._payments.refund(registration.payment_ref)
                if registration.refund(now) is RefundOutcome.REFUNDED:
                    refunded += 1
            self._registrations.save(registration)

        return InvalidationReport(
            invalidated=invalidated,
            refunded=refunded,
            skipped_terminal=skipped,
        )
