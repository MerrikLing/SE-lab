"""幂等演示数据：账号、多状态活动、报名/候补/签到、消息与治理样例。"""

from __future__ import annotations

from datetime import datetime, timedelta
from decimal import Decimal

from ticketing.catalog.dto import CreateEventCommand, SessionDraft, TicketTypeDraft
from ticketing.composition import AppContext
from ticketing.identity.dto import LoginCommand, RegisterUserCommand
from ticketing.registration.dto import RegisterCommand
from ticketing.shared.dto import PageRequest
from ticketing.shared.errors import DomainError
from ticketing.shared.types import Role

DEMO_PASSWORD = "Passw0rd!"
ADMIN_PASSWORD = "Admin1234"


def seed_demo(app: AppContext) -> dict:
    now = app.now()
    app.seed_admin("admin", ADMIN_PASSWORD, now)

    with app.open_scope() as scope:
        admin = _login(scope, "admin", ADMIN_PASSWORD, now)
        accounts = _ensure_accounts(scope, admin, now)

        organizer = accounts["org"]
        organizer2 = accounts["org2"]
        featured = _create_event(
            scope,
            organizer["actor"],
            admin,
            now,
            title="午夜电台 · 现场演出",
            category="音乐",
            location="滨江艺术中心",
            description="独立乐队联合专场，现场票根入场。",
            sale_start=now - timedelta(hours=1),
            deadline=now + timedelta(hours=2),
            sessions=[
                (
                    now + timedelta(hours=3),
                    now + timedelta(hours=6),
                    "滨江艺术中心 · 主厅",
                    3,
                    [("普通票", "10.00", 3), ("学生票", "8.00", 2)],
                ),
                (
                    now + timedelta(hours=27),
                    now + timedelta(hours=30),
                    "滨江艺术中心 · 主厅",
                    5,
                    [("普通票", "10.00", 5)],
                ),
            ],
            state="published",
        )
        _create_event(
            scope,
            organizer2["actor"],
            admin,
            now,
            title="城市漫步 · 建筑讲座",
            category="讲座",
            location="东门书店",
            description="从街区立面读到城市记忆。",
            sale_start=now - timedelta(hours=2),
            deadline=now + timedelta(hours=5),
            sessions=[
                (
                    now + timedelta(hours=8),
                    now + timedelta(hours=10),
                    "东门书店 · 二层",
                    20,
                    [("免费票", "0", 20)],
                )
            ],
            state="published",
        )
        reminder = _create_event(
            scope,
            organizer["actor"],
            admin,
            now,
            title="开票提醒示例 · 夜游",
            category="市集",
            location="老码头",
            description="开售前 1 小时，收藏者会收到站内提醒。",
            sale_start=now + timedelta(minutes=30),
            deadline=now + timedelta(hours=3),
            sessions=[
                (
                    now + timedelta(hours=4),
                    now + timedelta(hours=7),
                    "老码头",
                    12,
                    [("夜游票", "12.00", 12)],
                )
            ],
            state="published",
        )
        _create_event(
            scope,
            organizer2["actor"],
            admin,
            now,
            title="周末市集（草稿）",
            category="市集",
            location="东门广场",
            description="还在排摊位。",
            sale_start=now - timedelta(hours=1),
            deadline=now + timedelta(days=2),
            sessions=[
                (
                    now + timedelta(days=1),
                    now + timedelta(days=1, hours=4),
                    "东门广场",
                    30,
                    [("摊主票", "0", 30)],
                )
            ],
            state="draft",
        )
        _create_event(
            scope,
            organizer["actor"],
            admin,
            now,
            title="待审核的展览",
            category="展览",
            location="旧厂房",
            description="等待平台审核。",
            sale_start=now - timedelta(hours=1),
            deadline=now + timedelta(days=1),
            sessions=[
                (
                    now + timedelta(days=2),
                    now + timedelta(days=2, hours=6),
                    "旧厂房",
                    40,
                    [("展览票", "15.00", 40)],
                )
            ],
            state="pending",
        )
        _create_event(
            scope,
            organizer["actor"],
            admin,
            now,
            title="被退回的工作坊",
            category="工作坊",
            location="社区中心",
            description="审核意见：补充安全说明。",
            sale_start=now - timedelta(hours=1),
            deadline=now + timedelta(days=1),
            sessions=[
                (
                    now + timedelta(days=3),
                    now + timedelta(days=3, hours=3),
                    "社区中心",
                    15,
                    [("工作坊票", "20.00", 15)],
                )
            ],
            state="rejected",
        )
        _create_event(
            scope,
            organizer["actor"],
            admin,
            now,
            title="已取消的演出",
            category="音乐",
            location="西岸仓库",
            description="因场地调整取消。",
            sale_start=now - timedelta(hours=3),
            deadline=now + timedelta(hours=8),
            sessions=[
                (
                    now + timedelta(hours=10),
                    now + timedelta(hours=12),
                    "西岸仓库",
                    25,
                    [("普通票", "18.00", 25)],
                )
            ],
            state="cancelled",
        )
        ended = _create_event(
            scope,
            organizer["actor"],
            admin,
            now,
            title="已结束的放映",
            category="放映",
            location="小剧场",
            description="上一场已经结束。",
            sale_start=now - timedelta(days=2),
            deadline=now - timedelta(hours=4),
            sessions=[
                (
                    now - timedelta(hours=3),
                    now - timedelta(hours=1),
                    "小剧场",
                    18,
                    [("放映票", "12.00", 18)],
                )
            ],
            state="published",
        )

        sessions = scope.sessions.list_by_event(featured.id)
        first_session = sessions[0]
        ticket = first_session.ticket_types[0]
        for account in ("alice", "bob", "carol", "dave"):
            _register(
                scope,
                accounts[account],
                featured,
                first_session,
                ticket,
                f"seed:{featured.id}:{account}",
                now,
            )
        scope.session_admin.assign_inspector(
            first_session.id,
            accounts["inspector"]["user"].id,
            organizer["actor"],
            now,
        )
        alice_registration = scope.registrations.find_active(
            first_session.id, accounts["alice"]["user"].id
        )
        if alice_registration is not None and alice_registration.status.value == "registered":
            raw = scope.registration.show_ticket(
                alice_registration.id, accounts["alice"]["actor"], now
            )
            try:
                scope.checkin.scan(
                    raw,
                    first_session.id,
                    accounts["inspector"]["actor"],
                    now,
                )
            except DomainError:
                pass

        scope.social.favorite(reminder.id, accounts["alice"]["actor"], now)
        scope.social.favorite(featured.id, accounts["bob"]["actor"], now)
        _report_once(scope, accounts["bob"], featured, now)
        _application_once(scope, accounts["erin"], now)
        _export_request_once(
            scope, organizer["actor"], featured, now
        )

    app.relay_outbox(now)
    app.settle_and_close(now)
    app.send_sale_reminders(now)

    return {
        "accounts": [
            "admin / Admin1234",
            "org, org2 / Passw0rd!（组织者）",
            "inspector, inspector2 / Passw0rd!（检票员）",
            "alice, bob, carol, dave, erin / Passw0rd!（参与者）",
        ],
        "featured_event_id": str(featured.id),
        "ended_event_id": str(ended.id),
    }


def _login(scope, account: str, password: str, now: datetime):
    return scope.auth.login(
        LoginCommand(account, password, "127.0.0.1", now)
    ).actor


def _ensure_accounts(scope, admin, now: datetime) -> dict:
    specs = [
        ("org", "回声文化", Role.ORGANIZER),
        ("org2", "东门市集", Role.ORGANIZER),
        ("inspector", "闸口一号", Role.INSPECTOR),
        ("inspector2", "闸口二号", Role.INSPECTOR),
        ("alice", "林然", None),
        ("bob", "周野", None),
        ("carol", "陈默", None),
        ("dave", "许晴", None),
        ("erin", "叶青", None),
    ]
    accounts: dict[str, dict] = {}
    for account, display_name, role in specs:
        user = scope.users.find_user_by_account(account)
        if user is None:
            user = scope.auth.register(
                RegisterUserCommand(
                    account=account,
                    password=DEMO_PASSWORD,
                    display_name=display_name,
                    phone="13800000000",
                    now=now,
                )
            )
        if role is not None and role not in user.roles:
            scope.account_admin.change_role(user.id, role, True, admin, now)
            user = scope.users.get_user(user.id)
        accounts[account] = {
            "user": user,
            "actor": _login(scope, account, DEMO_PASSWORD, now),
        }
    return accounts


def _create_event(
    scope,
    organizer_actor,
    admin_actor,
    now: datetime,
    *,
    title: str,
    category: str,
    location: str,
    description: str,
    sale_start: datetime,
    deadline: datetime,
    sessions: list[tuple],
    state: str,
):
    existing = next(
        (
            event
            for event in scope.events.list_by_organizer(organizer_actor.user_id)
            if event.title == title
        ),
        None,
    )
    if existing is not None:
        return existing

    drafts = tuple(
        SessionDraft(
            start_at=start,
            end_at=end,
            location=session_location,
            capacity=capacity,
            ticket_types=tuple(
                TicketTypeDraft(
                    name=name, price=Decimal(price), quota=quota
                )
                for name, price, quota in tickets
            ),
        )
        for start, end, session_location, capacity, tickets in sessions
    )
    event = scope.authoring.create_draft(
        CreateEventCommand(
            title=title,
            category=category,
            location=location,
            description=description,
            cover_url=None,
            sale_start_at=sale_start,
            registration_deadline=deadline,
            sessions=drafts,
            now=now,
        ),
        organizer_actor,
    )
    if state != "draft":
        scope.authoring.submit_for_review(event.id, organizer_actor, now)
    if state in ("published", "cancelled"):
        scope.review.approve(event.id, "通过", admin_actor, now)
    elif state == "rejected":
        scope.review.reject(event.id, "信息不完整，请补充说明", admin_actor, now)
    if state == "cancelled":
        scope.lifecycle.cancel_event(
            event.id, "场地调整", organizer_actor, now
        )
    return scope.events.get(event.id)


def _register(
    scope,
    account: dict,
    event,
    session,
    ticket,
    key: str,
    now: datetime,
):
    existing = scope.registrations.find_active(
        session.id, account["user"].id
    )
    if existing is not None:
        return existing
    result = scope.registration.register(
        RegisterCommand(
            event_id=event.id,
            session_id=session.id,
            ticket_type_id=ticket.id,
            beneficiaries=(account["user"].id,),
            request_id=key,
            now=now,
        ),
        account["actor"],
    )
    return scope.registrations.get(result.outcomes[0].registration_id)


def _report_once(scope, account: dict, event, now: datetime) -> None:
    for item in scope.engagement.list_reports_by_reporter(account["user"].id):
        if item.event_id == event.id:
            return
    scope.social.report(
        event.id, "现场信息与描述不符，请核实。", account["actor"], now
    )


def _application_once(scope, account: dict, now: datetime) -> None:
    page = scope.access.list_pending_applications(PageRequest(size=100))
    if any(item.applicant_id == account["user"].id for item in page.items):
        return
    existing = scope.users.get_user(account["user"].id)
    if existing is not None and Role.ORGANIZER in existing.roles:
        return
    scope.auth.apply_organizer(
        account["actor"], "希望举办社区读书会。", now
    )


def _export_request_once(scope, actor, event, now: datetime) -> None:
    page = scope.export_requests.list_pending(PageRequest(size=100))
    if any(
        item.event_id == event.id and item.requester_id == actor.user_id
        for item in page.items
    ):
        return
    if scope.export_requests.find_approved(event.id, actor.user_id) is not None:
        return
    scope.reporting.request_full_export(
        event.id, "活动复盘与到场核对", actor, now
    )
