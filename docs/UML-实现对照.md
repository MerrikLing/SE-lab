# UML 与实现对照

设计依据：`design/顶层设计.md`、`design/UML/*.puml`。
原则：结构以 UML 为准，行为细节以设计文档 §4–§8 为准；下表给出每个 UML 元素对应的代码与测试。

## 一、14 张 UML 图

| # | UML 图 | 实现 | 测试 |
|---|---|---|---|
| 1 | `UML类图-核心领域.puml` | `identity/domain.py`、`catalog/domain.py`、`registration/domain.py` | `tests/identity/test_identity_domain.py`、`tests/catalog/test_catalog_domain.py`、`tests/registration/test_registration_domain.py` |
| 2 | `UML类图-支撑领域.puml` | `social/domain.py`、`notification/domain.py`、`reporting/domain.py`、`audit/domain.py`、`shared/audit.py` | `tests/social/`、`tests/notification/`、`tests/reporting/`、`tests/audit/` |
| 3a | `UML类图-规则对象-状态与编辑.puml` | `catalog/policies.py`（`EventStateMachine`、`EditReviewPolicy`、`EventSnapshot/Patch`）、`registration/policies.py`（`RegistrationStateMachine`、`TransitionOverride`） | `tests/catalog/test_catalog_domain.py`、`tests/registration/test_registration_domain.py` |
| 3b | `UML类图-规则对象-权限与口径.puml` | `identity/policies.py`（`AccessContext/AccessPolicy`、密码/节流）、`registration/policies.py`（参与率/补签/代报/脱敏）、`catalog/policies.py`（`SortPlan`） | `tests/identity/test_identity_domain.py`、`tests/registration/test_registration_domain.py`、`tests/catalog/test_event_query.py` |
| 4 | `UML组件图.puml` | `ticketing/` 下 8 业务模块 + `shared`，依赖 DAG 由包导入体现；`composition/` 装配根 | `tests/composition/test_app_context.py`、各模块测试 |
| 5-1/5-2/5-3 | `UML用例图*.puml` | 15 个应用服务 + `web/handlers.py` 路由 | `tests/web/test_api.py`、各服务测试 |
| 6 | `UML状态图-活动.puml` | `EventStateMachine` + `Event` 方法 | `tests/catalog/test_catalog_domain.py`、`test_event_review.py`、`test_event_lifecycle.py` |
| 7 | `UML状态图-报名.puml` | `RegistrationStateMachine` + `Registration` 方法 | `tests/registration/test_registration_domain.py`、`test_cancellation.py`、`tests/attendance/test_checkin.py` |
| 8 | `UML活动图-报名流程.puml` | `RegistrationService.register`（幂等回放 → 权限 → claim → 候补 → 发件箱 → 审计） | `tests/registration/test_registration_service.py`、`tests/web/test_api.py` |
| 9 | `UML序列图-报名与抢名额.puml` | `RegistrationService` + `SeatInventoryPort.claim`（条件更新 + `RETURNING`） | `tests/registration/test_registration_concurrency.py`、`tests/perf/concurrency_benchmark.py` |
| 10 | `UML序列图-取消活动.puml` | `EventLifecycleService.cancel_event` → `RegistrationInvalidationService` → `SqliteSeatInventory.reset` | `tests/catalog/test_event_lifecycle.py` |
| 11 | `UML序列图-扫码签到.puml` | `CheckInService.scan` + `HmacQrCodec`；重复扫码幂等 | `tests/attendance/test_checkin.py`、`test_qr_codec.py` |

## 二、类图关键成员落点

### 核心领域

| UML 类 | 代码 | 关键约束 |
|---|---|---|
| `User` | `identity/domain.py` | 密码哈希、5 次失败锁 15 分钟、角色授予/撤销 |
| `AuthSession` | `identity/domain.py` | 30 分钟闲置过期；库中只存 token 哈希 |
| `OrganizerApplication` | `identity/domain.py` | 只能审批一次；退回必须给理由 |
| `BlacklistEntry` / `SessionAssignment` | `identity/domain.py` | `(organizer, participant)` / `(session, inspector)` 唯一；撤销后失效 |
| `Event` | `catalog/domain.py` | 六状态；下架不改状态；结构性修改重审；取消需未开始 |
| `EventSession` | `catalog/domain.py` | `booked_count <= capacity`；`next_waitlist_no` 递增；容量不得小于已报名 |
| `TicketType` | `catalog/domain.py` | `sold_count <= quota`；属于场次 |
| `Registration` | `registration/domain.py` | 六状态；`(session, participant)` 有效态唯一；一报名一签到 |
| `CheckIn` | `registration/domain.py` | 报名聚合内实体，`UNIQUE(registration_id)` |

### 支撑领域

| UML 类 | 代码 | 关键约束 |
|---|---|---|
| `Evaluation` | `social/domain.py` | `(session, participant)` 唯一；评分 1–5；无 update |
| `Report` | `social/domain.py` | 处理结论一次；驳回/警告/下架 |
| `Favorite` | `social/domain.py` | `(user, event)` 唯一 |
| `NotificationMessage` | `notification/domain.py` | `(user, type, dedupe_key)` 唯一；可标记已读 |
| `OutboxMessage` | `shared/dto.py` + `adapters/sqlite/outbox_repo.py` | 未发布 + 重试退避 |
| `ExportRequest` | `reporting/domain.py` | FULL 导出需 approved |
| `AuditEntry` | `shared/audit.py`（`audit/domain.py` 重导出） | 只追加；操作人或账号至少一个非空 |

## 三、图外重要约束的落点

| 约束 | 实现 | 测试 |
|---|---|---|
| 名额唯一账本 | `adapters/sqlite/seat_inventory.py`；`EventSessionRepository.save_metadata` 显式列清单，不写计数 | `test_session_management.py`（booked 保留）、`test_registration_concurrency.py` |
| 一报名一签到 | `RegistrationRepository.save` 级联写 `check_in`；`check_in.registration_id UNIQUE` | `tests/attendance/test_checkin.py` |
| 权限上下文扁平事实 | `shared/context.py` + `identity/policies.py`；用例查 `is_blacklisted/inspector_assigned/has_checked_in` 后传入 | `tests/identity/test_identity_domain.py`、`tests/web/test_api.py` |
| 通知映射 | `notification/services.py` 五类事件 + 开票提醒；`dedupe_key` | `tests/notification/test_notification_service.py`、`tests/test_seed.py` |
| 审计双通道 | 成功与业务同事务；失败在 Web 边界回滚后独立写入 | `tests/audit/test_audit.py`、`tests/web/test_api.py` |
| 支付两值 | `SimulatedPaymentGateway` + `Registration.refund` | `tests/catalog/test_event_lifecycle.py` |
| 幂等回放先于权限 | `RegistrationService.register` 先读幂等记录 | `tests/registration/test_registration_service.py` |
| 递补不重新发号 | `SeatInventory.reserve_for_promotion` 返回被取消记录的座位号 | `tests/registration/test_cancellation.py` |

## 四、需求 → 实现 → 测试

| REQ | 实现 | 测试 |
|---|---|---|
| 001 查询筛选 | `EventQueryService`、`SqliteEventSearchReadPort`、`SortPlan` | `tests/catalog/test_event_query.py`、`tests/perf/query_benchmark.py` |
| 002 活动场次票种 | `EventAuthoringService`、`SessionManagementService`、`EditReviewPolicy` | `tests/catalog/test_event_authoring.py`、`test_session_management.py` |
| 003 审核发布下架 | `EventReviewService`、`AttendanceJobService.close_finished_events` | `tests/catalog/test_event_review.py`、`tests/attendance/test_attendance_jobs.py` |
| 004 修改取消退款 | `EventLifecycleService`、`RegistrationInvalidationService` | `tests/catalog/test_event_lifecycle.py` |
| 005 报名 | `RegistrationService`、`IdempotencyStore` | `tests/registration/test_registration_service.py`、`tests/web/test_api.py` |
| 006 最后名额 | `SeatInventoryPort.claim` | `tests/registration/test_registration_concurrency.py`、`tests/perf/concurrency_benchmark.py` |
| 007 取消报名 | `RegistrationService.cancel`、`release` | `tests/registration/test_cancellation.py` |
| 008 候补递补 | `next_waitlist_candidates`、`reserve_for_promotion`、`promote_available` | `tests/registration/test_cancellation.py` |
| 009 代报名 | `BeneficiaryPolicy`、`RegisterCommand.beneficiaries` | `tests/registration/test_registration_service.py` |
| 010 状态同步 | 两套状态机、`SeatInventoryPort` | `tests/registration/test_registration_domain.py`、`test_cancellation.py` |
| 011 二维码签到 | `CheckInService`、`HmacQrCodec` | `tests/attendance/test_checkin.py`、`test_qr_codec.py` |
| 012 缺席补签 | `AttendanceJobService`、`CheckInWindowPolicy` | `tests/attendance/test_attendance_jobs.py`、`test_checkin.py` |
| 013 名单导出 | `ReportingService`、`CsvRosterExporter`、`ContactMasker` | `tests/reporting/test_reporting.py`、`tests/web/test_api.py` |
| 014 容量参与率 | `ReportingService`、`ParticipationRatePolicy` | `tests/reporting/test_reporting.py` |
| 015 账号角色权限 | `AuthService`、`AccountAdminService`、`AccessPolicy` | `tests/identity/`、`tests/web/test_api.py` |
| 016 关键日志 | `AuditService`、`AuditPort`、审计查询 | `tests/audit/test_audit.py`、`tests/web/test_api.py` |
| 017 评价举报收藏 | `SocialService` | `tests/social/test_social_service.py` |
| 018 通知提醒 | `NotificationService`、`OperationsJobService` | `tests/notification/test_notification_service.py`、`tests/ops/test_operations_jobs.py` |
| 019 查询响应 | `event*` 索引、固定分页、单条 SQL 投影 | `tests/perf/query_benchmark.py` |
| 020 并发可用性 | 单行条件更新、`BEGIN IMMEDIATE`、WAL | `tests/perf/concurrency_benchmark.py` |
| 021 账号安全 | PBKDF2、`PasswordPolicy`、`LoginThrottlePolicy`、会话闲置 | `tests/identity/test_identity_domain.py`、`test_auth_service.py` |
| 022 可靠性备份 | `UnitOfWork`、备份适配器、唯一索引 | `tests/ops/backup_restore.py` |
| 023 易用性 | 7 个页面 + 统一错误提示 | `tests/web/test_api.py`（静态页/错误码）、浏览器截图验收 |

## 五、有意偏差与设计同步

实现中发现设计细节需要落成可运行代码，以下偏差已在此记录：

1. **`AuditEntry` 放在 `shared`**：`AuditPort` 被所有业务模块依赖，若实体放在 `audit` 模块会造成业务模块 import 审计域。`audit/domain.py` 重导出，UML 包归属不变。
2. **`ROSTER_VIEW` 增加“已分配检票员”**：UI #13 要求检票员查看场次名单；组织者仍只限本人活动，导出租借仍仅组织者。
3. **`MESSAGE_VIEW` 允许任意已登录角色**：组织者/管理员也需要接收审核与治理消息；设计规则表原文仅写参与者。
4. **`EventDetailView.start_at/end_at` 可空**：草稿没有场次时详情仍可打开。
5. **`SaleWindow` 增加 `event_title`**：开票提醒正文需要标题，避免 notification 反向依赖 catalog。
6. **幂等存储增加 `mark_completed/mark_failed`**：完整使用 `IN_PROGRESS/COMPLETED/FAILED` 生命周期，避免并发同键重复报名。
7. **`EventSessionRepository.save_metadata` 不递增 version**：版本来回由 `SeatInventoryPort` 与报名乐观锁维护，避免元数据写与抢票写互相冲突；只写显式元数据列。
8. **`save_metadata` 不删除票种**：删除走 `remove_ticket_type`，已售票种拒绝删除。
9. **`ReportingService.roster`、`UserRepository.list_by_role`、`list_by_purchaser`**：为检票员名单与“我的票夹含代报”提供只读能力。
10. **Web 用 7 个页面承载设计稿 5 屏 + 16 屏清单**：登录、发现、详情、我的、组织者、检票员、管理员；组织者/管理员以页内面板承载子功能，视觉沿用 lab2 设计稿。
11. **失败审计在 Web 边界写入**：SQLite 单写者下，业务事务内开独立连接会锁死；因此在回滚后由 `AppContext.record_failure` 独立写入。
12. **`EventSnapshot` 增加 `session_locations`**：场次地点变更也必须触发重审；同时结构性变更前先同步派生起止时间再比较，避免场次时间修改漏判。
13. **`EventPatch` 移到 `catalog/commands.py`**：Web 适配器只依赖命令/DTO，不再 import catalog 领域实体；`EventPatch` 仍由 `catalog.domain` 重导出以保持兼容。
14. **跨模块只读协议**：`RegistrationService` / `SocialService` 只依赖 `EventBooking` / `SessionBooking` / `TicketBooking` / `EventRef` 协议，不再 import catalog 领域实体；检票授权经 `AccessRepository.assign_inspector`。
15. **Web 只读视图已收敛为 application DTO**：`RegistrationView`、`OwnedEventView`、`PendingEventView`、`SessionCardView`、`UserSummary` 分别由 `RegistrationService.list_my_views`、`EventQueryService.list_owned`、`EventReviewService.list_pending`、`CheckInService.list_assigned_sessions`、`AuthService.profile/list_inspectors` 返回；handlers 不再直读 events/sessions/users/operations/reporting 仓储。剩余问题仅是 `handlers.py` 仍较大，可按角色拆分。
16. **二维码呈现按约定只保留接口**：后端生成 HMAC 签名票证并验签；Web 以文本票证码展示，检票页支持粘贴/扫码枪输入。前端预留 `TicketPresentation.render` / `TicketPresentation.attachScanner` 两个 seam，未来接入 QR 图形或摄像头扫码时无需改页面；按用户决定不实现图形渲染与摄像头扫描（见 ADR 0005）。
17. **OPTIONAL 未实现**：审计归档、XLSX、>5000 条异步分批取消、读模型投影、对账任务（设计 §10 明确可省）。
