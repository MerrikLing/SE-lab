"""应用装配与请求作用域。

每个请求/任务打开一个 Scope：一个 SQLite 事务 + 一组绑定该连接的仓储与服务。
"""

from __future__ import annotations

import logging
import sys
import uuid
from dataclasses import replace
from datetime import datetime, timedelta
from pathlib import Path

from ticketing.adapters.auth import HashedTokenService, Pbkdf2PasswordHasher
from ticketing.adapters.backup import SqliteBackupService
from ticketing.adapters.clock import SystemClock
from ticketing.adapters.export import CsvRosterExporter
from ticketing.adapters.payment import SimulatedPaymentGateway
from ticketing.adapters.qr import HmacQrCodec
from ticketing.adapters.sqlite.access_repo import SqliteAccessRepository
from ticketing.adapters.sqlite.audit_repo import SqliteAuditRepository
from ticketing.adapters.sqlite.db import Database, SqliteUnitOfWork
from ticketing.adapters.sqlite.engagement_repo import SqliteEngagementRepository
from ticketing.adapters.sqlite.event_repo import (
    SqliteEventRepository,
    SqliteEventSessionRepository,
)
from ticketing.adapters.sqlite.event_search import SqliteEventSearchReadPort
from ticketing.adapters.sqlite.export_repo import SqliteExportRequestRepository
from ticketing.adapters.sqlite.idempotency_store import SqliteIdempotencyStore
from ticketing.adapters.sqlite.notification_repo import SqliteNotificationRepository
from ticketing.adapters.sqlite.operations_read import SqliteOperationsReadPort
from ticketing.adapters.sqlite.outbox_repo import SqliteOutboxRepository
from ticketing.adapters.sqlite.registration_repo import SqliteRegistrationRepository
from ticketing.adapters.sqlite.reporting_read import SqliteReportingReadPort
from ticketing.adapters.sqlite.seat_inventory import SqliteSeatInventory
from ticketing.adapters.sqlite.user_repo import SqliteUserRepository
from ticketing.attendance.services import AttendanceJobService, CheckInService
from ticketing.audit.service import AuditService
from ticketing.catalog.services import (
    EventAuthoringService,
    EventLifecycleService,
    EventQueryService,
    EventReviewService,
    SessionManagementService,
)
from ticketing.identity.domain import User
from ticketing.identity.policies import (
    AccessPolicy,
    PasswordPolicy,
    default_access_rules,
)
from ticketing.identity.services import AccountAdminService, AuthService
from ticketing.notification.services import NotificationService
from ticketing.ops.scheduler import ScheduledTask, Scheduler
from ticketing.ops.services import OperationsJobService
from ticketing.registration.invalidation import RegistrationInvalidationService
from ticketing.registration.services import RegistrationService
from ticketing.reporting.services import ReportingService
from ticketing.shared.audit import AuditEntry, new_audit_entry
from ticketing.shared.context import SYSTEM_ACTOR
from ticketing.shared.dto import JobReport
from ticketing.shared.types import AuditResult, Role
from ticketing.social.services import SocialService

logger = logging.getLogger(__name__)


class AppContext:
    def __init__(
        self,
        db_path: str | Path = "data/app.db",
        backup_dir: str | Path = "backups",
        secret: str = "dev-secret-change-me",
        clock=None,
    ) -> None:
        self.db = Database(db_path)
        self.clock = clock or SystemClock()
        self.hasher = Pbkdf2PasswordHasher()
        self.qr = HmacQrCodec(secret)
        self.payments = SimulatedPaymentGateway()
        self.exporter = CsvRosterExporter()
        self.backup_service = SqliteBackupService(db_path, backup_dir)
        self.access_policy = AccessPolicy(default_access_rules())

    def initialize(self) -> None:
        self.db.initialize()

    def now(self) -> datetime:
        return self.clock.now()

    def open_scope(self) -> "Scope":
        return Scope(self)

    def record_failure(self, entry: AuditEntry) -> None:
        failed = replace(entry, result=AuditResult.FAILURE)
        for _ in range(2):
            try:
                with SqliteUnitOfWork(self.db) as uow:
                    SqliteAuditRepository(uow.conn).append(failed)
                return
            except Exception:
                logger.exception("失败审计写入失败: %s", failed.id)

    def seed_admin(
        self, account: str, password: str, now: datetime, display_name: str = "管理员"
    ) -> None:
        with self.open_scope() as scope:
            if scope.users.find_user_by_account(account) is not None:
                return
            PasswordPolicy().validate(password)
            user = User(
                id=uuid.uuid4().hex,
                account=account,
                display_name=display_name,
                password_hash=self.hasher.hash(password),
                phone="",
                roles={Role.ADMIN},
                is_active=True,
                failed_login_count=0,
                locked_until=None,
                created_at=now,
                version=0,
            )
            scope.users.add_user(user)
            scope.audit.record_success(
                new_audit_entry(
                    action="bootstrap:admin",
                    actor=SYSTEM_ACTOR,
                    target_type="user",
                    target_id=str(user.id),
                    now=now,
                )
            )

    def settle_and_close(self, now: datetime) -> JobReport:
        conn = self.db.connect()
        try:
            job = AttendanceJobService(
                read=SqliteOperationsReadPort(conn),
                scope_factory=self.open_scope,
            )
            settle = job.settle_finished_sessions(now)
            close = job.close_finished_events(now)
        finally:
            conn.close()
        return JobReport(
            success=settle.success + close.success,
            failed=settle.failed + close.failed,
            details=tuple(settle.details) + tuple(close.details),
        )

    def relay_outbox(self, now: datetime, limit: int = 100) -> JobReport:
        return OperationsJobService(
            scope_factory=self.open_scope,
            backup_service=self.backup_service,
        ).relay_outbox(now, limit)

    def backup(self, now: datetime) -> JobReport:
        return OperationsJobService(
            scope_factory=self.open_scope,
            backup_service=self.backup_service,
        ).backup(now)

    def send_sale_reminders(self, now: datetime) -> int:
        with self.open_scope() as scope:
            return scope.notification.send_sale_reminders(now)

    def scheduler_tasks(self) -> list[ScheduledTask]:
        return [
            ScheduledTask(
                "relay_outbox",
                timedelta(seconds=10),
                lambda: self.relay_outbox(self.now()),
            ),
            ScheduledTask(
                "settle_and_close",
                timedelta(seconds=60),
                lambda: self.settle_and_close(self.now()),
            ),
            ScheduledTask(
                "sale_reminders",
                timedelta(seconds=300),
                lambda: self.send_sale_reminders(self.now()),
            ),
            ScheduledTask(
                "backup",
                timedelta(days=1),
                lambda: self.backup(self.now()),
            ),
        ]

    def start_scheduler(self) -> Scheduler:
        scheduler = Scheduler(self.scheduler_tasks())
        scheduler.start()
        return scheduler


class Scope:
    def __init__(self, app: AppContext) -> None:
        self._app = app
        self.uow = SqliteUnitOfWork(app.db)

    def __enter__(self) -> "Scope":
        self.uow.__enter__()
        try:
            self._build()
        except Exception:
            self.uow.__exit__(*sys.exc_info())
            raise
        return self

    def __exit__(self, exc_type, exc, tb):
        return self.uow.__exit__(exc_type, exc, tb)

    def _build(self) -> None:
        conn = self.uow.conn
        app = self._app

        self.users = SqliteUserRepository(conn)
        self.access = SqliteAccessRepository(conn)
        self.events = SqliteEventRepository(conn)
        self.sessions = SqliteEventSessionRepository(conn)
        self.seats = SqliteSeatInventory(conn)
        self.registrations = SqliteRegistrationRepository(conn)
        self.idempotency = SqliteIdempotencyStore(conn)
        self.engagement = SqliteEngagementRepository(conn)
        self.notifications = SqliteNotificationRepository(conn)
        self.export_requests = SqliteExportRequestRepository(conn)
        self.outbox_repo = SqliteOutboxRepository(conn)
        self.outbox = self.outbox_repo
        self.operations_read = SqliteOperationsReadPort(conn)
        self.event_search = SqliteEventSearchReadPort(conn)
        self.reporting_read = SqliteReportingReadPort(conn)

        self.audit = AuditService(SqliteAuditRepository(conn))
        self.auth = AuthService(
            users=self.users,
            access=self.access,
            hasher=app.hasher,
            tokens=HashedTokenService(self.users),
            audit=self.audit,
            access_policy=app.access_policy,
        )
        self.account_admin = AccountAdminService(
            users=self.users,
            access=self.access,
            audit=self.audit,
            access_policy=app.access_policy,
        )
        self.authoring = EventAuthoringService(
            events=self.events,
            sessions=self.sessions,
            audit=self.audit,
            access_policy=app.access_policy,
        )
        self.registration = RegistrationService(
            events=self.events,
            sessions=self.sessions,
            registrations=self.registrations,
            seats=self.seats,
            idempotency=self.idempotency,
            access=self.access,
            users=self.users,
            outbox=self.outbox_repo,
            audit=self.audit,
            qr_codec=app.qr,
            access_policy=app.access_policy,
        )
        self.invalidation = RegistrationInvalidationService(
            self.registrations, app.payments
        )
        self.session_admin = SessionManagementService(
            events=self.events,
            sessions=self.sessions,
            seats=self.seats,
            users=self.users,
            access=self.access,
            audit=self.audit,
            promotion=self.registration,
            access_policy=app.access_policy,
        )
        self.review = EventReviewService(
            events=self.events,
            audit=self.audit,
            outbox=self.outbox_repo,
            users=self.users,
            sessions=self.sessions,
            access_policy=app.access_policy,
        )
        self.lifecycle = EventLifecycleService(
            events=self.events,
            sessions=self.sessions,
            seats=self.seats,
            invalidation=self.invalidation,
            outbox=self.outbox_repo,
            audit=self.audit,
            access_policy=app.access_policy,
        )
        self.query = EventQueryService(
            events=self.events,
            search=self.event_search,
            sessions=self.sessions,
        )
        self.checkin = CheckInService(
            registrations=self.registrations,
            sessions=self.sessions,
            access=self.access,
            codec=app.qr,
            audit=self.audit,
            read=self.operations_read,
            events=self.events,
            reporting_read=self.reporting_read,
            access_policy=app.access_policy,
        )
        self.social = SocialService(
            events=self.events,
            sessions=self.sessions,
            registrations=self.registrations,
            engagement=self.engagement,
            unlist=self.review,
            outbox=self.outbox_repo,
            audit=self.audit,
            access_policy=app.access_policy,
        )
        self.notification = NotificationService(
            repo=self.notifications, read=self.operations_read
        )
        self.reporting = ReportingService(
            events=self.events,
            sessions=self.sessions,
            read=self.reporting_read,
            export_requests=self.export_requests,
            exporter=app.exporter,
            audit=self.audit,
            access=self.access,
            access_policy=app.access_policy,
        )
