"""HTTP 路由与处理函数（参与者流程）。"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation

from ticketing.catalog.commands import EventPatch
from ticketing.catalog.dto import (
    CreateEventCommand,
    SessionDraft,
    TicketTypeDraft,
    UpdateSessionCommand,
    UpdateTicketTypeCommand,
)
from ticketing.identity.dto import LoginCommand, RegisterUserCommand, UserSummary
from ticketing.registration.dto import RegisterCommand
from ticketing.shared.dto import AuditFilter, EventSearchCriteria, PageRequest, SortSpec
from ticketing.shared.errors import (
    AccountLocked,
    AuthenticationError,
    ValidationError,
)
from ticketing.shared.types import (
    EventId,
    EventSessionId,
    ExportScope,
    RegistrationId,
    ReportDecision,
    Role,
    TicketTypeId,
    UserId,
)
from ticketing.web.request import Request
from ticketing.web.serialization import jsonable
from ticketing.web.router import Router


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
        parsed = Decimal(str(value))
    except InvalidOperation as exc:
        raise ValidationError(f"金额格式无效：{value}") from exc
    if not parsed.is_finite():
        raise ValidationError(f"金额格式无效：{value}")
    return parsed


def _int(value: str | None, default: int) -> int:
    if value in (None, ""):
        return default
    try:
        return int(value)
    except ValueError as exc:
        raise ValidationError(f"数字格式无效：{value}") from exc


def _bool(req: Request, name: str, default: bool | None = None) -> bool:
    if name not in req.body:
        if default is not None:
            return default
        raise ValidationError(f"必须指定 {name}")
    value = req.body[name]
    if type(value) is not bool:
        raise ValidationError(f"{name} 必须是布尔值")
    return value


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


def login(req: Request):
    try:
        result = req.scope.auth.login(
            LoginCommand(
                account=_text(req, "account"),
                password=str(req.data("password", "")),
                ip=req.ip,
                now=req.now(),
            )
        )
    except (AuthenticationError, AccountLocked):
        # 登录失败计数/锁定与失败审计写在当前事务中；
        # 异常离开 with scope 会触发回滚，因此先提交再向上抛出。
        req.scope.uow.commit()
        raise
    return 200, {
        "token": result.token,
        "user": UserSummary.from_user(result.user),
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
    return 201, {"user": UserSummary.from_user(user)}


def me(req: Request):
    actor = req.require_actor()
    return 200, {
        "user": req.scope.auth.profile(actor),
        "actions": _actions(req),
    }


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
    user_id = scope.auth.find_user_id(text)
    if user_id is None:
        raise ValidationError(f"用户不存在：{text}")
    return user_id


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
    return 200, req.scope.registration.list_my_views(req.require_actor())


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


def _page(req: Request) -> PageRequest:
    return PageRequest(
        page=_int(req.q("page"), 1), size=_int(req.q("size"), 20)
    )


def _required_dt(value, label: str) -> datetime:
    parsed = _dt(str(value) if value is not None else None)
    if parsed is None:
        raise ValidationError(f"{label}不能为空")
    return parsed


def _int_or_none(value) -> int | None:
    if value in (None, ""):
        return None
    try:
        return int(value)
    except (TypeError, ValueError) as exc:
        raise ValidationError(f"数字格式无效：{value}") from exc


def _event_view(event, organizer_name: str = "", session_count=None) -> dict:
    payload = {
        "event_id": str(event.id),
        "title": event.title,
        "category": event.category,
        "location": event.location,
        "description": event.description,
        "cover_url": event.cover_url,
        "status": event.status,
        "visibility": event.visibility,
        "start_at": event.start_at,
        "end_at": event.end_at,
        "sale_start_at": event.sale_start_at,
        "registration_deadline": event.registration_deadline,
        "min_price": event.min_price,
        "revision": event.revision,
        "published_at": event.published_at,
        "organizer_id": str(event.organizer_id),
        "organizer_name": organizer_name,
    }
    if session_count is not None:
        payload["session_count"] = session_count
    return payload


def _ticket_view(ticket) -> dict:
    return {
        "ticket_type_id": str(ticket.id),
        "name": ticket.name,
        "price": ticket.price,
        "quota": ticket.quota,
        "sold": ticket.sold_count,
        "remaining": ticket.quota - ticket.sold_count,
    }


def _session_view(session) -> dict:
    return {
        "session_id": str(session.id),
        "event_id": str(session.event_id),
        "start_at": session.start_at,
        "end_at": session.end_at,
        "location": session.location,
        "capacity": session.capacity,
        "booked": session.booked_count,
        "remaining": session.capacity - session.booked_count,
        "settled_at": session.settled_at,
        "ticket_types": [_ticket_view(ticket) for ticket in session.ticket_types],
    }


def _ticket_draft(raw) -> TicketTypeDraft:
    if not isinstance(raw, dict):
        raise ValidationError("票种格式无效")
    name = str(raw.get("name", "")).strip()
    price = _decimal(str(raw.get("price", ""))) or Decimal("0")
    quota = _int_or_none(raw.get("quota")) or 0
    if not name:
        raise ValidationError("票种名称不能为空")
    if price < 0:
        raise ValidationError("票价不能为负")
    if quota < 0:
        raise ValidationError("票种名额不能为负")
    return TicketTypeDraft(name=name, price=price, quota=quota)


def _session_draft(raw) -> SessionDraft:
    if not isinstance(raw, dict):
        raise ValidationError("场次格式无效")
    tickets = raw.get("ticket_types") or []
    if not isinstance(tickets, list):
        raise ValidationError("ticket_types 必须是数组")
    capacity = _int_or_none(raw.get("capacity")) or 0
    if capacity < 0:
        raise ValidationError("场次容量不能为负")
    start_at = _required_dt(raw.get("start_at"), "场次开始时间")
    end_at = _required_dt(raw.get("end_at"), "场次结束时间")
    if start_at >= end_at:
        raise ValidationError("场次开始时间必须早于结束时间")
    return SessionDraft(
        start_at=start_at,
        end_at=end_at,
        location=str(raw.get("location", "")).strip(),
        capacity=capacity,
        ticket_types=tuple(_ticket_draft(ticket) for ticket in tickets),
    )


def _event_patch(raw: dict) -> EventPatch:
    fields = {}
    for key in (
        "title",
        "description",
        "cover_url",
        "location",
    ):
        if key in raw and raw[key] is not None:
            fields[key] = str(raw[key])
    for key in (
        "start_at",
        "end_at",
        "sale_start_at",
        "registration_deadline",
    ):
        if key in raw and raw[key] is not None:
            fields[key] = _dt(str(raw[key]))
    return EventPatch(**fields)


def _page_payload(page, mapper) -> dict:
    return {
        "items": [mapper(item) for item in page.items],
        "total": page.total,
        "page": page.page,
        "size": page.size,
    }


def _application_view(scope, application) -> dict:
    applicant = scope.auth.user_summary(application.applicant_id)
    return {
        "application_id": application.id,
        "applicant_id": str(application.applicant_id),
        "applicant": applicant.account if applicant else "",
        "display_name": applicant.display_name if applicant else "",
        "reason": application.reason,
        "status": application.status,
        "submitted_at": application.submitted_at,
        "review_note": application.review_note,
        "reviewed_at": application.reviewed_at,
    }


def _report_view(scope, item) -> dict:
    reporter = scope.auth.user_summary(item.reporter_id)
    return {
        "report_id": item.id,
        "event_id": str(item.event_id),
        "event_title": scope.query.event_title(item.event_id) or "",
        "reporter": reporter.account if reporter else "",
        "reason": item.reason,
        "status": item.status,
        "result_note": item.result_note,
        "created_at": item.created_at,
        "handled_at": item.handled_at,
    }


def _export_request_view(scope, item) -> dict:
    return {
        "request_id": item.id,
        "event_id": str(item.event_id),
        "event_title": scope.query.event_title(item.event_id) or "",
        "purpose": item.purpose,
        "scope": item.scope,
        "status": item.status,
        "created_at": item.created_at,
        "decided_at": item.decided_at,
    }


def organizer_events(req: Request):
    return 200, req.scope.query.list_owned(req.require_actor())


def create_event(req: Request):
    actor = req.require_actor()
    sessions = req.data("sessions") or []
    if not isinstance(sessions, list):
        raise ValidationError("sessions 必须是数组")
    event = req.scope.authoring.create_draft(
        CreateEventCommand(
            title=_text(req, "title"),
            category=_text(req, "category"),
            location=_text(req, "location"),
            description=_text(req, "description"),
            cover_url=req.data("cover_url"),
            sale_start_at=_required_dt(req.data("sale_start_at"), "开售时间"),
            registration_deadline=_required_dt(
                req.data("registration_deadline"), "报名截止时间"
            ),
            sessions=tuple(_session_draft(item) for item in sessions),
            now=req.now(),
        ),
        actor,
    )
    return 201, _event_view(event)


def update_event(req: Request, event_id: str):
    event = req.scope.authoring.update_event(
        EventId(event_id), _event_patch(req.body), req.require_actor(), req.now()
    )
    return 200, _event_view(event)


def submit_event(req: Request, event_id: str):
    event = req.scope.authoring.submit_for_review(
        EventId(event_id), req.require_actor(), req.now()
    )
    return 200, _event_view(event)


def cancel_event(req: Request, event_id: str):
    result = req.scope.lifecycle.cancel_event(
        EventId(event_id), _text(req, "reason"), req.require_actor(), req.now()
    )
    return 200, {
        "event": _event_view(result.event),
        "invalidated": result.invalidated,
        "refunded": result.refunded,
        "skipped_terminal": result.skipped_terminal,
    }


def add_session(req: Request, event_id: str):
    session = req.scope.session_admin.add_session(
        EventId(event_id), _session_draft(req.body), req.require_actor(), req.now()
    )
    return 201, _session_view(session)


def update_session(req: Request, session_id: str):
    session = req.scope.session_admin.update_session(
        EventSessionId(session_id),
        UpdateSessionCommand(
            start_at=_dt(str(req.data("start_at"))) if req.data("start_at") else None,
            end_at=_dt(str(req.data("end_at"))) if req.data("end_at") else None,
            location=req.data("location"),
            capacity=_int_or_none(req.data("capacity")),
        ),
        req.require_actor(),
        req.now(),
    )
    return 200, _session_view(session)


def remove_session(req: Request, session_id: str):
    req.scope.session_admin.remove_session(
        EventSessionId(session_id), req.require_actor(), req.now()
    )
    return 200, {"removed": True}


def add_ticket_type(req: Request, session_id: str):
    ticket = req.scope.session_admin.add_ticket_type(
        EventSessionId(session_id),
        _ticket_draft(req.body),
        req.require_actor(),
        req.now(),
    )
    return 201, _ticket_view(ticket)


def update_ticket_type(req: Request, ticket_type_id: str):
    ticket = req.scope.session_admin.update_ticket_type(
        EventSessionId(str(req.data("session_id"))),
        TicketTypeId(ticket_type_id),
        UpdateTicketTypeCommand(
            name=req.data("name"),
            price=_decimal(str(req.data("price")))
            if req.data("price") is not None
            else None,
            quota=_int_or_none(req.data("quota")),
        ),
        req.require_actor(),
        req.now(),
    )
    return 200, _ticket_view(ticket)


def delete_ticket_type(req: Request, ticket_type_id: str):
    req.scope.session_admin.remove_ticket_type(
        EventSessionId(str(req.data("session_id"))),
        TicketTypeId(ticket_type_id),
        req.require_actor(),
        req.now(),
    )
    return 200, {"removed": True}


def assign_inspector(req: Request, session_id: str):
    inspector = _resolve_user(req.scope, req.data("inspector"))
    req.scope.session_admin.assign_inspector(
        EventSessionId(session_id), inspector, req.require_actor(), req.now()
    )
    return 200, {"assigned": True}


def revoke_inspector(req: Request, session_id: str):
    inspector = _resolve_user(req.scope, req.data("inspector"))
    req.scope.session_admin.revoke_inspector(
        EventSessionId(session_id), inspector, req.require_actor(), req.now()
    )
    return 200, {"assigned": False}


def list_inspectors(req: Request):
    return 200, req.scope.auth.list_inspectors(req.require_actor())


def blacklist_participant(req: Request, account: str):
    participant = _resolve_user(req.scope, account)
    req.scope.account_admin.blacklist(
        participant, _text(req, "reason"), req.require_actor(), req.now()
    )
    return 200, {"blacklisted": True}


def unblacklist_participant(req: Request, account: str):
    participant = _resolve_user(req.scope, account)
    req.scope.account_admin.unblacklist(
        participant, req.require_actor(), req.now()
    )
    return 200, {"blacklisted": False}


def event_roster(req: Request, event_id: str):
    session_id = req.q("session_id")
    rows = req.scope.reporting.roster(
        EventId(event_id),
        EventSessionId(session_id) if session_id else None,
        req.require_actor(),
    )
    return 200, rows


def session_roster(req: Request, session_id: str):
    return 200, req.scope.reporting.roster_for_session(
        EventSessionId(session_id), req.require_actor()
    )


def event_stats(req: Request, event_id: str):
    return 200, req.scope.reporting.statistics(
        EventId(event_id), None, req.require_actor()
    )


def session_stats(req: Request, session_id: str):
    return 200, req.scope.reporting.statistics(
        None, EventSessionId(session_id), req.require_actor()
    )


def export_roster(req: Request, event_id: str):
    try:
        scope_value = ExportScope(req.q("scope") or "masked")
    except ValueError as exc:
        raise ValidationError("导出范围必须是 masked 或 full") from exc
    file = req.scope.reporting.export_roster(
        EventId(event_id),
        req.q("fmt") or "csv",
        scope_value,
        req.require_actor(),
        req.now(),
    )
    return 200, file


def request_full_export(req: Request, event_id: str):
    request = req.scope.reporting.request_full_export(
        EventId(event_id),
        _text(req, "purpose"),
        req.require_actor(),
        req.now(),
    )
    return 201, _export_request_view(req.scope, request)


def pending_events(req: Request):
    return 200, req.scope.review.list_pending(
        req.require_actor(), _page(req)
    )


def review_event(req: Request, event_id: str):
    if _bool(req, "approve"):
        event = req.scope.review.approve(
            EventId(event_id),
            req.data("comment"),
            req.require_actor(),
            req.now(),
        )
    else:
        event = req.scope.review.reject(
            EventId(event_id),
            _text(req, "comment"),
            req.require_actor(),
            req.now(),
        )
    return 200, _event_view(event)


def unlist_event(req: Request, event_id: str):
    event = req.scope.review.unlist(
        EventId(event_id),
        _text(req, "reason"),
        req.require_actor(),
        req.now(),
    )
    return 200, _event_view(event)


def relist_event(req: Request, event_id: str):
    event = req.scope.review.relist(
        EventId(event_id), req.require_actor(), req.now()
    )
    return 200, _event_view(event)


def pending_applications(req: Request):
    page = req.scope.account_admin.list_pending_applications(
        req.require_actor(), _page(req)
    )
    return 200, _page_payload(
        page, lambda application: _application_view(req.scope, application)
    )


def decide_application(req: Request, application_id: str):
    application = req.scope.account_admin.approve_organizer(
        application_id,
        _bool(req, "approve"),
        _text(req, "note"),
        req.require_actor(),
        req.now(),
    )
    return 200, _application_view(req.scope, application)


def admin_reports(req: Request):
    page = req.scope.social.list_pending_reports(
        req.require_actor(), _page(req)
    )
    return 200, _page_payload(
        page, lambda item: _report_view(req.scope, item)
    )


def handle_report(req: Request, report_id: str):
    try:
        decision = ReportDecision(str(req.data("decision")))
    except ValueError as exc:
        raise ValidationError("处理结论必须是 dismiss、warn 或 unlist") from exc
    item = req.scope.social.handle_report(
        report_id,
        decision,
        _text(req, "note"),
        req.require_actor(),
        req.now(),
    )
    return 200, _report_view(req.scope, item)


def pending_export_requests(req: Request):
    page = req.scope.reporting.list_pending_requests(
        req.require_actor(), _page(req)
    )
    return 200, _page_payload(
        page, lambda item: _export_request_view(req.scope, item)
    )


def decide_export_request(req: Request, request_id: str):
    item = req.scope.reporting.approve_full_export(
        request_id,
        _bool(req, "approve"),
        _text(req, "note"),
        req.require_actor(),
        req.now(),
    )
    return 200, _export_request_view(req.scope, item)


def change_role(req: Request, account: str):
    user = _resolve_user(req.scope, account)
    try:
        role = Role(str(req.data("role")))
    except ValueError as exc:
        raise ValidationError("角色无效") from exc
    target = req.scope.account_admin.change_role(
        user,
        role,
        _bool(req, "grant", default=True),
        req.require_actor(),
        req.now(),
    )
    return 200, UserSummary.from_user(target)


def audit_query(req: Request):
    actor_account = req.q("actor")
    actor_id = None
    if actor_account:
        actor_id = req.scope.auth.find_user_id(actor_account) or UserId(
            actor_account
        )
    page = req.scope.audit.query(
        AuditFilter(
            from_at=_dt(req.q("from_at")),
            to_at=_dt(req.q("to_at")),
            actor_id=actor_id,
            target_type=req.q("target_type") or None,
            target_id=req.q("target_id") or None,
            page=_page(req),
        ),
        req.require_actor(),
    )
    return 200, page


def platform_stats(req: Request):
    now = req.now()
    from_at = _dt(req.q("from_at")) or (now - timedelta(days=30))
    to_at = _dt(req.q("to_at")) or now
    if from_at > to_at:
        raise ValidationError("开始时间不能晚于结束时间")
    return 200, req.scope.reporting.platform_stats(
        from_at, to_at, req.require_actor()
    )


def inspector_sessions(req: Request):
    return 200, req.scope.checkin.list_assigned_sessions(
        req.require_actor()
    )


def scan(req: Request):
    result = req.scope.checkin.scan(
        _text(req, "code"),
        EventSessionId(str(req.data("session_id"))),
        req.require_actor(),
        req.now(),
    )
    return 200, result


def makeup(req: Request, registration_id: str):
    result = req.scope.checkin.make_up(
        RegistrationId(registration_id),
        _text(req, "reason"),
        req.require_actor(),
        req.now(),
    )
    return 200, result


def build_router() -> Router:
    router = Router()
    router.add("POST", r"^/api/register$", register)
    router.add("POST", r"^/api/login$", login)
    router.add("POST", r"^/api/logout$", logout)
    router.add("GET", r"^/api/me$", me)
    router.add("POST", r"^/api/organizer-applications$", apply_organizer)
    router.add("GET", r"^/api/events$", search_events)
    router.add("POST", r"^/api/events$", create_event)
    router.add("PUT", r"^/api/events/(?P<event_id>[^/]+)$", update_event)
    router.add("GET", r"^/api/events/(?P<event_id>[^/]+)$", event_detail)
    router.add(
        "GET", r"^/api/events/(?P<event_id>[^/]+)/rating$", event_rating
    )
    router.add(
        "POST", r"^/api/events/(?P<event_id>[^/]+)/submit$", submit_event
    )
    router.add(
        "POST", r"^/api/events/(?P<event_id>[^/]+)/cancel$", cancel_event
    )
    router.add(
        "POST", r"^/api/events/(?P<event_id>[^/]+)/sessions$", add_session
    )
    router.add(
        "GET", r"^/api/events/(?P<event_id>[^/]+)/roster$", event_roster
    )
    router.add(
        "GET", r"^/api/events/(?P<event_id>[^/]+)/stats$", event_stats
    )
    router.add(
        "GET", r"^/api/events/(?P<event_id>[^/]+)/export$", export_roster
    )
    router.add(
        "POST",
        r"^/api/events/(?P<event_id>[^/]+)/export-requests$",
        request_full_export,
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

    router.add("GET", r"^/api/organizer/events$", organizer_events)
    router.add("GET", r"^/api/organizer/inspectors$", list_inspectors)
    router.add("PUT", r"^/api/sessions/(?P<session_id>[^/]+)$", update_session)
    router.add(
        "DELETE", r"^/api/sessions/(?P<session_id>[^/]+)$", remove_session
    )
    router.add(
        "POST",
        r"^/api/sessions/(?P<session_id>[^/]+)/ticket-types$",
        add_ticket_type,
    )
    router.add(
        "PUT",
        r"^/api/ticket-types/(?P<ticket_type_id>[^/]+)$",
        update_ticket_type,
    )
    router.add(
        "DELETE",
        r"^/api/ticket-types/(?P<ticket_type_id>[^/]+)$",
        delete_ticket_type,
    )
    router.add(
        "POST",
        r"^/api/sessions/(?P<session_id>[^/]+)/inspectors$",
        assign_inspector,
    )
    router.add(
        "DELETE",
        r"^/api/sessions/(?P<session_id>[^/]+)/inspectors$",
        revoke_inspector,
    )
    router.add(
        "GET", r"^/api/sessions/(?P<session_id>[^/]+)/roster$", session_roster
    )
    router.add(
        "GET", r"^/api/sessions/(?P<session_id>[^/]+)/stats$", session_stats
    )
    router.add(
        "POST", r"^/api/blacklist/(?P<account>[^/]+)$", blacklist_participant
    )
    router.add(
        "DELETE",
        r"^/api/blacklist/(?P<account>[^/]+)$",
        unblacklist_participant,
    )

    router.add("GET", r"^/api/admin/events/pending$", pending_events)
    router.add(
        "POST",
        r"^/api/admin/events/(?P<event_id>[^/]+)/review$",
        review_event,
    )
    router.add(
        "POST",
        r"^/api/admin/events/(?P<event_id>[^/]+)/unlist$",
        unlist_event,
    )
    router.add(
        "POST",
        r"^/api/admin/events/(?P<event_id>[^/]+)/relist$",
        relist_event,
    )
    router.add("GET", r"^/api/admin/applications$", pending_applications)
    router.add(
        "POST",
        r"^/api/admin/applications/(?P<application_id>[^/]+)/decide$",
        decide_application,
    )
    router.add("GET", r"^/api/admin/reports$", admin_reports)
    router.add(
        "POST",
        r"^/api/admin/reports/(?P<report_id>[^/]+)/handle$",
        handle_report,
    )
    router.add(
        "GET", r"^/api/admin/export-requests$", pending_export_requests
    )
    router.add(
        "POST",
        r"^/api/admin/export-requests/(?P<request_id>[^/]+)/decide$",
        decide_export_request,
    )
    router.add(
        "POST", r"^/api/admin/users/(?P<account>[^/]+)/roles$", change_role
    )
    router.add("GET", r"^/api/admin/audit$", audit_query)
    router.add("GET", r"^/api/admin/platform-stats$", platform_stats)

    router.add("GET", r"^/api/inspector/sessions$", inspector_sessions)
    router.add("POST", r"^/api/checkin/scan$", scan)
    router.add(
        "POST",
        r"^/api/checkin/(?P<registration_id>[^/]+)/makeup$",
        makeup,
    )
    return router
