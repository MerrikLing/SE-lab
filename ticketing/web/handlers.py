"""HTTP 路由与处理函数（参与者流程）。"""

from __future__ import annotations

from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation

from ticketing.identity.domain import User
from ticketing.identity.dto import LoginCommand, RegisterUserCommand
from ticketing.registration.dto import RegisterCommand
from ticketing.shared.dto import EventSearchCriteria, PageRequest, SortSpec
from ticketing.shared.errors import NotFoundError, ValidationError
from ticketing.shared.types import (
    EventId,
    EventSessionId,
    RegistrationId,
    TicketTypeId,
    UserId,
)
from ticketing.web.request import Request
from ticketing.web.serialization import jsonable
from ticketing.web.router import Router


def _user_payload(user: User) -> dict:
    return {
        "user_id": str(user.id),
        "account": user.account,
        "display_name": user.display_name,
        "phone": user.phone,
        "roles": sorted(role.value for role in user.roles),
    }


def _actions(req: Request) -> list[str]:
    assert req.actor is not None
    return sorted(
        action.value
        for action in req.app.access_policy.actions_for(req.actor)
    )


def _text(req: Request, name: str, default: str = "") -> str:
    value = req.data(name, default)
    return str(value).strip() if value is not None else default


def _dt(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError as exc:
        raise ValidationError(f"时间格式无效：{value}") from exc
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def _decimal(value: str | None) -> Decimal | None:
    if value in (None, ""):
        return None
    try:
        return Decimal(str(value))
    except InvalidOperation as exc:
        raise ValidationError(f"金额格式无效：{value}") from exc


def _int(value: str | None, default: int) -> int:
    if value in (None, ""):
        return default
    try:
        return int(value)
    except ValueError as exc:
        raise ValidationError(f"数字格式无效：{value}") from exc


def _sorts(raw: str | None) -> tuple[SortSpec, ...]:
    specs: list[SortSpec] = []
    for part in (raw or "").split(","):
        part = part.strip()
        if not part:
            continue
        descending = part.startswith("-")
        field = part[1:] if descending else part
        specs.append(SortSpec(field=field, descending=descending))
    return tuple(specs)


def _criteria(req: Request) -> EventSearchCriteria:
    return EventSearchCriteria(
        location=req.q("location") or None,
        start_from=_dt(req.q("start_from")),
        start_to=_dt(req.q("start_to")),
        organizer=req.q("organizer") or None,
        min_price=_decimal(req.q("min_price")),
        max_price=_decimal(req.q("max_price")),
        keyword=req.q("keyword") or None,
        sorts=_sorts(req.q("sort")),
        page=PageRequest(
            page=_int(req.q("page"), 1), size=_int(req.q("size"), 20)
        ),
    )


def _registration_view(scope, registration) -> dict:
    event = scope.events.get(registration.event_id)
    session = scope.sessions.get(registration.session_id)
    ticket = (
        session.find_ticket_type(registration.ticket_type_id)
        if session is not None
        else None
    )
    return {
        "registration_id": str(registration.id),
        "event_id": str(registration.event_id),
        "event_title": event.title if event else "",
        "session_id": str(registration.session_id),
        "session_start_at": session.start_at if session else None,
        "session_location": session.location if session else "",
        "ticket_type": ticket.name if ticket else "",
        "status": registration.status,
        "waitlist_no": registration.waitlist_no,
        "seat_no": registration.seat_no,
        "payment_status": registration.payment_status,
        "created_at": registration.created_at,
        "checked_in_at": (
            registration.check_in.checked_in_at
            if registration.check_in
            else None
        ),
    }


def login(req: Request):
    result = req.scope.auth.login(
        LoginCommand(
            account=_text(req, "account"),
            password=str(req.data("password", "")),
            ip=req.ip,
            now=req.now(),
        )
    )
    return 200, {
        "token": result.token,
        "user": _user_payload(result.user),
        "roles": sorted(role.value for role in result.user.roles),
        "actions": sorted(
            action.value
            for action in req.app.access_policy.actions_for(result.actor)
        ),
    }


def register(req: Request):
    user = req.scope.auth.register(
        RegisterUserCommand(
            account=_text(req, "account"),
            password=str(req.data("password", "")),
            display_name=_text(req, "display_name"),
            phone=_text(req, "phone"),
            now=req.now(),
        )
    )
    return 201, {"user": _user_payload(user)}


def me(req: Request):
    actor = req.require_actor()
    user = req.scope.users.get_user(actor.user_id)
    if user is None:
        raise NotFoundError("用户不存在")
    return 200, {"user": _user_payload(user), "actions": _actions(req)}


def logout(req: Request):
    req.scope.auth.logout(req.token or "")
    return 200, {"logged_out": True}


def apply_organizer(req: Request):
    actor = req.require_actor()
    application = req.scope.auth.apply_organizer(
        actor, _text(req, "reason"), req.now()
    )
    return 201, application


def search_events(req: Request):
    return 200, req.scope.query.search(_criteria(req))


def event_detail(req: Request, event_id: str):
    actor = req.require_actor()
    detail = req.scope.query.get_detail(EventId(event_id), actor)
    payload = jsonable(detail)
    payload["is_favorite"] = req.scope.social.is_favorite(
        EventId(event_id), actor
    )
    return 200, payload


def event_rating(req: Request, event_id: str):
    return 200, {
        "average_rating": req.scope.social.average_rating(EventId(event_id))
    }


def favorite(req: Request, event_id: str):
    actor = req.require_actor()
    req.scope.social.favorite(EventId(event_id), actor, req.now())
    return 200, {"is_favorite": True}


def unfavorite(req: Request, event_id: str):
    actor = req.require_actor()
    req.scope.social.unfavorite(EventId(event_id), actor)
    return 200, {"is_favorite": False}


def evaluate(req: Request):
    actor = req.require_actor()
    try:
        rating = int(req.data("rating"))
    except (TypeError, ValueError) as exc:
        raise ValidationError("评分必须是 1 到 5 的整数") from exc
    evaluation = req.scope.social.evaluate(
        EventId(str(req.data("event_id"))),
        EventSessionId(str(req.data("session_id"))),
        rating,
        _text(req, "content"),
        actor,
        req.now(),
    )
    return 201, evaluation


def report(req: Request):
    actor = req.require_actor()
    created = req.scope.social.report(
        EventId(str(req.data("event_id"))),
        _text(req, "reason"),
        actor,
        req.now(),
    )
    return 201, created


def my_reports(req: Request):
    actor = req.require_actor()
    return 200, req.scope.social.list_my_reports(actor)


def _resolve_user(scope, value) -> UserId:
    text = str(value).strip()
    user = scope.users.find_user_by_account(text) or scope.users.get_user(
        UserId(text)
    )
    if user is None:
        raise ValidationError(f"被代报人不存在：{text}")
    return user.id


def register_for_event(req: Request):
    actor = req.require_actor()
    raw = req.data("beneficiaries") or [str(actor.user_id)]
    if not isinstance(raw, list):
        raise ValidationError("beneficiaries 必须是数组")
    beneficiaries = tuple(
        _resolve_user(req.scope, item) for item in raw
    )
    key = req.headers.get("idempotency-key") or str(
        req.data("idempotency_key") or ""
    )
    result = req.scope.registration.register(
        RegisterCommand(
            event_id=EventId(str(req.data("event_id"))),
            session_id=EventSessionId(str(req.data("session_id"))),
            ticket_type_id=TicketTypeId(str(req.data("ticket_type_id"))),
            beneficiaries=beneficiaries,
            request_id=key,
            now=req.now(),
        ),
        actor,
    )
    return 201, result


def my_registrations(req: Request):
    actor = req.require_actor()
    records = req.scope.registration.list_my(actor)
    return 200, [_registration_view(req.scope, record) for record in records]


def cancel_registration(req: Request, registration_id: str):
    actor = req.require_actor()
    result = req.scope.registration.cancel(
        RegistrationId(registration_id), actor, req.now()
    )
    return 200, result


def show_ticket(req: Request, registration_id: str):
    actor = req.require_actor()
    code = req.scope.registration.show_ticket(
        RegistrationId(registration_id), actor, req.now()
    )
    return 200, {"code": code}


def list_messages(req: Request):
    actor = req.require_actor()
    return 200, req.scope.notification.list_messages(actor)


def mark_read(req: Request, message_id: str):
    actor = req.require_actor()
    req.scope.notification.mark_read(message_id, actor, req.now())
    return 200, {"read": True}


def build_router() -> Router:
    router = Router()
    router.add("POST", r"^/api/register$", register)
    router.add("POST", r"^/api/login$", login)
    router.add("POST", r"^/api/logout$", logout)
    router.add("GET", r"^/api/me$", me)
    router.add("POST", r"^/api/organizer-applications$", apply_organizer)
    router.add("GET", r"^/api/events$", search_events)
    router.add("GET", r"^/api/events/(?P<event_id>[^/]+)$", event_detail)
    router.add(
        "GET", r"^/api/events/(?P<event_id>[^/]+)/rating$", event_rating
    )
    router.add(
        "POST", r"^/api/favorites/(?P<event_id>[^/]+)$", favorite
    )
    router.add(
        "DELETE", r"^/api/favorites/(?P<event_id>[^/]+)$", unfavorite
    )
    router.add("POST", r"^/api/evaluations$", evaluate)
    router.add("POST", r"^/api/reports$", report)
    router.add("GET", r"^/api/reports/mine$", my_reports)
    router.add("POST", r"^/api/registrations$", register_for_event)
    router.add("GET", r"^/api/registrations/mine$", my_registrations)
    router.add(
        "POST",
        r"^/api/registrations/(?P<registration_id>[^/]+)/cancel$",
        cancel_registration,
    )
    router.add(
        "GET",
        r"^/api/registrations/(?P<registration_id>[^/]+)/ticket$",
        show_ticket,
    )
    router.add("GET", r"^/api/messages$", list_messages)
    router.add(
        "POST", r"^/api/messages/(?P<message_id>[^/]+)/read$", mark_read
    )
    return router
