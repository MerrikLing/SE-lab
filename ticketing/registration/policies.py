"""报名域规则对象：状态机、补签窗口、代报上限、参与率、脱敏。"""

from __future__ import annotations

from datetime import datetime, timedelta
from decimal import Decimal
from typing import ClassVar, Mapping, Sequence

from ticketing.shared.errors import IllegalTransition, ValidationError
from ticketing.shared.types import (
    RegistrationStatus,
    TransitionOverride,
    UserId,
)


class RegistrationStateMachine:
    ALLOWED: ClassVar[Mapping[RegistrationStatus, frozenset[RegistrationStatus]]] = {
        RegistrationStatus.WAITLISTED: frozenset(
            {
                RegistrationStatus.REGISTERED,
                RegistrationStatus.CANCELLED,
                RegistrationStatus.INVALIDATED,
            }
        ),
        RegistrationStatus.REGISTERED: frozenset(
            {
                RegistrationStatus.CHECKED_IN,
                RegistrationStatus.ABSENT,
                RegistrationStatus.CANCELLED,
                RegistrationStatus.INVALIDATED,
            }
        ),
        RegistrationStatus.CHECKED_IN: frozenset(),
        RegistrationStatus.ABSENT: frozenset({RegistrationStatus.CHECKED_IN}),
        RegistrationStatus.CANCELLED: frozenset(),
        RegistrationStatus.INVALIDATED: frozenset(),
    }

    @classmethod
    def ensure(
        cls,
        current: RegistrationStatus,
        target: RegistrationStatus,
        override: TransitionOverride | None = None,
    ) -> None:
        if target not in cls.ALLOWED.get(current, frozenset()):
            raise IllegalTransition(
                f"报名状态不能从 {current.value} 变为 {target.value}"
            )
        if (
            current is RegistrationStatus.ABSENT
            and target is RegistrationStatus.CHECKED_IN
            and override is not TransitionOverride.MANUAL_CHECK_IN
        ):
            raise IllegalTransition("已缺席报名只能人工补签")


class CheckInWindowPolicy:
    WINDOW: ClassVar[timedelta] = timedelta(hours=2)

    def is_open(self, session_end: datetime, now: datetime) -> bool:
        return session_end <= now <= session_end + self.WINDOW


class BeneficiaryPolicy:
    MAX_BENEFICIARIES: ClassVar[int] = 3

    def validate(self, purchaser_id: UserId, beneficiaries: Sequence[UserId]) -> None:
        if not beneficiaries:
            raise ValidationError("至少需要一位报名人")
        if len(beneficiaries) > self.MAX_BENEFICIARIES:
            raise ValidationError(f"一次最多帮 {self.MAX_BENEFICIARIES} 人报名")


class ParticipationRatePolicy:
    DENOMINATOR: ClassVar[frozenset[RegistrationStatus]] = frozenset(
        {
            RegistrationStatus.REGISTERED,
            RegistrationStatus.CHECKED_IN,
            RegistrationStatus.ABSENT,
        }
    )

    def compute(self, checked_in: int, denominator: int) -> Decimal:
        if denominator <= 0:
            return Decimal("0")
        return (Decimal(checked_in) / Decimal(denominator)).quantize(
            Decimal("0.01")
        )


class ContactMasker:
    def mask(self, phone: str) -> str:
        if len(phone) < 11:
            return "****"
        return f"{phone[:3]}****{phone[-4:]}"
