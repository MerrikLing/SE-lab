"""通知应用服务：事件 → 消息映射与开票提醒。"""

from __future__ import annotations

import uuid
from datetime import datetime, timedelta

from ticketing.shared.context import ActorContext
from ticketing.shared.dto import DomainEvent
from ticketing.shared.errors import PermissionDenied
from ticketing.shared.ports import NotificationSender, OperationsReadPort
from ticketing.shared.types import EventId, NotificationType, UserId

from .domain import NotificationMessage
from .ports import NotificationRepository


class NotificationService:
    def __init__(
        self,
        *,
        repo: NotificationRepository,
        read: OperationsReadPort,
        sender: NotificationSender | None = None,
    ) -> None:
        self._repo = repo
        self._read = read
        self._sender = sender
        self._handlers = {
            "RegistrationConfirmed": self._registration_confirmed,
            "RegistrationPromoted": self._registration_promoted,
            "EventCancelled": self._event_cancelled,
            "ReviewDecided": self._review_decided,
            "ReportResolved": self._report_resolved,
        }

    def handle_event(self, event: DomainEvent, now: datetime) -> int:
        handler = self._handlers.get(event.event_type)
        if handler is None:
            return 0
        return handler(event.payload, now)

    def list_messages(self, actor: ActorContext) -> list[NotificationMessage]:
        return self._repo.list_messages(actor.user_id)

    def mark_read(
        self, message_id: str, actor: ActorContext, now: datetime
    ) -> bool:
        if not self._repo.mark_read(message_id, actor.user_id, now):
            raise PermissionDenied("消息不存在或不属于当前用户")
        return True

    def send_sale_reminders(self, now: datetime) -> int:
        created = 0
        for window in self._read.events_entering_sale(
            now, now + timedelta(hours=1)
        ):
            for user_id in self._read.favorited_user_ids(window.event_id):
                created += self._create(
                    user_id=user_id,
                    type_=NotificationType.SALE_REMINDER,
                    event_id=window.event_id,
                    title="开票提醒",
                    body=(
                        f"你收藏的《{window.event_title}》将于 "
                        f"{window.sale_start_at.strftime('%Y-%m-%d %H:%M UTC')} 开售。"
                    ),
                    dedupe_key=f"event:{window.event_id}:sale:{user_id}",
                    now=now,
                )
        return created

    def _registration_confirmed(
        self, payload, now: datetime
    ) -> int:
        return self._create(
            user_id=UserId(payload["participant_id"]),
            type_=NotificationType.REGISTRATION_SUCCESS,
            event_id=EventId(payload["event_id"]),
            title="报名成功",
            body=(
                f"你已成功报名《{payload['event_title']}》，"
                f"场次 {payload['session_time']}，票种 {payload['ticket_type']}。"
            ),
            dedupe_key=f"registration:{payload['registration_id']}:success",
            now=now,
        )

    def _registration_promoted(self, payload, now: datetime) -> int:
        return self._create(
            user_id=UserId(payload["participant_id"]),
            type_=NotificationType.WAITLIST_PROMOTED,
            event_id=EventId(payload["event_id"]),
            title="候补成功",
            body=(
                f"你已从候补转为正式报名《{payload['event_title']}》，"
                f"座位号 {payload['seat_no']}。"
            ),
            dedupe_key=f"registration:{payload['registration_id']}:promoted",
            now=now,
        )

    def _event_cancelled(self, payload, now: datetime) -> int:
        event_id = EventId(payload["event_id"])
        created = 0
        for user_id in self._read.event_affected_user_ids(event_id):
            created += self._create(
                user_id=user_id,
                type_=NotificationType.EVENT_CANCELLED,
                event_id=event_id,
                title="活动已取消",
                body=(
                    f"你报名的《{payload['event_title']}》已取消，"
                    "费用已按模拟支付规则退款。"
                ),
                dedupe_key=f"event:{event_id}:cancelled:{user_id}",
                now=now,
            )
        return created

    def _review_decided(self, payload, now: datetime) -> int:
        approved = payload.get("approved") == "true"
        comment = payload.get("comment", "")
        result = f"通过：{comment or '无'}" if approved else f"不通过：{comment}"
        return self._create(
            user_id=UserId(payload["organizer_id"]),
            type_=NotificationType.REVIEW_RESULT,
            event_id=EventId(payload["event_id"]),
            title="审核结果",
            body=f"《{payload['event_title']}》审核{result}。",
            dedupe_key=(
                f"event:{payload['event_id']}:review:{payload['revision']}"
            ),
            now=now,
        )

    def _report_resolved(self, payload, now: datetime) -> int:
        return self._create(
            user_id=UserId(payload["reporter_id"]),
            type_=NotificationType.REPORT_RESOLVED,
            event_id=EventId(payload["event_id"]),
            title="举报处理结果",
            body=(
                f"你对《{payload['event_title']}》的举报已处理："
                f"{payload['result']}。"
            ),
            dedupe_key=f"report:{payload['report_id']}:resolved",
            now=now,
        )

    def _create(
        self,
        *,
        user_id: UserId,
        type_: NotificationType,
        event_id: EventId,
        title: str,
        body: str,
        dedupe_key: str,
        now: datetime,
    ) -> int:
        if self._repo.exists_dedupe(user_id, type_, dedupe_key):
            return 0
        message = NotificationMessage(
            id=uuid.uuid4().hex,
            user_id=user_id,
            type=type_,
            event_id=event_id,
            payload={"title": title, "body": body},
            created_at=now,
            read_at=None,
            dedupe_key=dedupe_key,
        )
        self._repo.add_message(message)
        if self._sender is not None:
            self._sender.send(message)
        return 1
