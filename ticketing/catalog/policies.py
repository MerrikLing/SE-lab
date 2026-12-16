"""活动域规则对象：状态机、编辑重审、发布检查。"""

from __future__ import annotations

from typing import TYPE_CHECKING, ClassVar, Mapping, Sequence

from ticketing.shared.dto import SortSpec
from ticketing.shared.errors import IllegalTransition, ValidationError
from ticketing.shared.types import EventStatus

if TYPE_CHECKING:
    from .domain import Event, EventSession, EventSnapshot


class EventStateMachine:
    ALLOWED: ClassVar[Mapping[EventStatus, frozenset[EventStatus]]] = {
        EventStatus.DRAFT: frozenset(
            {EventStatus.PENDING_REVIEW, EventStatus.CANCELLED}
        ),
        EventStatus.PENDING_REVIEW: frozenset(
            {
                EventStatus.PUBLISHED,
                EventStatus.REVIEW_REJECTED,
                EventStatus.CANCELLED,
            }
        ),
        EventStatus.REVIEW_REJECTED: frozenset(
            {EventStatus.PENDING_REVIEW, EventStatus.CANCELLED}
        ),
        EventStatus.PUBLISHED: frozenset(
            {
                EventStatus.PENDING_REVIEW,
                EventStatus.ENDED,
                EventStatus.CANCELLED,
            }
        ),
        EventStatus.ENDED: frozenset(),
        EventStatus.CANCELLED: frozenset(),
    }
    CANCELLABLE: ClassVar[frozenset[EventStatus]] = frozenset(
        {
            EventStatus.DRAFT,
            EventStatus.PENDING_REVIEW,
            EventStatus.REVIEW_REJECTED,
            EventStatus.PUBLISHED,
        }
    )

    @classmethod
    def ensure(cls, current: EventStatus, target: EventStatus) -> None:
        if target not in cls.ALLOWED.get(current, frozenset()):
            raise IllegalTransition(
                f"活动状态不能从 {current.value} 变为 {target.value}"
            )


class EditReviewPolicy:
    STRUCTURAL: ClassVar[frozenset[str]] = frozenset(
        {
            "sessions",
            "ticket_types",
            "price",
            "capacity",
            "session_count",
            "location",
            "start_at",
            "end_at",
            "sale_start_at",
            "registration_deadline",
        }
    )
    COSMETIC: ClassVar[frozenset[str]] = frozenset(
        {"title", "description", "cover_url"}
    )
    _COMPARED = (
        "location",
        "start_at",
        "end_at",
        "sale_start_at",
        "registration_deadline",
        "session_count",
        "capacities",
        "session_locations",
        "session_times",
        "ticket_prices",
    )

    def classify(self, before: "EventSnapshot", after: "EventSnapshot") -> bool:
        return any(
            getattr(before, field) != getattr(after, field)
            for field in self._COMPARED
        )


class SortPlan:
    ALLOWED: ClassVar[Mapping[str, str]] = {
        "start_at": "start_at",
        "price": "min_price",
        "published_at": "published_at",
    }
    MAX_KEYS: ClassVar[int] = 3

    def normalize(
        self, raw: Sequence[tuple[str, bool]]
    ) -> tuple[SortSpec, ...]:
        allowed = [SortSpec(field, desc) for field, desc in raw if field in self.ALLOWED]
        return tuple(allowed[: self.MAX_KEYS])


def ensure_publishable(event: "Event", sessions: list["EventSession"]) -> None:
    for field in ("title", "category", "location"):
        if not getattr(event, field).strip():
            raise ValidationError(f"活动{field}不能为空")
    if event.sale_start_at >= event.registration_deadline:
        raise ValidationError("开售时间必须早于报名截止时间")
    if not sessions:
        raise ValidationError("活动至少需要一个场次")

    earliest_start = min(session.start_at for session in sessions)
    if event.registration_deadline > earliest_start:
        raise ValidationError("报名截止时间不能晚于场次开始时间")

    for session in sessions:
        if not session.ticket_types:
            raise ValidationError("每个场次至少需要一个票种")
        if session.start_at >= session.end_at:
            raise ValidationError("场次开始时间必须早于结束时间")
        if session.capacity < session.booked_count:
            raise ValidationError("场次容量不得小于已报名数")
        for ticket in session.ticket_types:
            if not ticket.price.is_finite():
                raise ValidationError("票价必须是有限数值")
            if ticket.price < 0:
                raise ValidationError("票价不能为负")
            if ticket.quota < ticket.sold_count:
                raise ValidationError("票种名额不得小于已售数")
