# 代码审查记录（2026-11-27）

- 固定点：`lab2-design`（c3f1658）
- 审查对象：`lab3-impl` 至 `1ad4a81` 后的实现
- 方式：Standards / Spec 两个并行子代理 + 修复后回归
- 结果：225 项 `unittest` 通过；REQ-019/020/022 脚本复跑通过

## Standards

### 硬违规（已修复）

| # | 问题 | 处理 |
|---|---|---|
| 1 | `registration/services.py`、`social/services.py` import catalog 领域实体；`catalog/services.py` 构造 identity 实体 `SessionAssignment` | `registration`/`social` 改用自身只读协议 `EventBooking/SessionBooking/TicketBooking/EventRef`；检票授权改走 `AccessRepository.assign_inspector` |
| 2 | Web 适配器 import `catalog.domain.EventPatch`、`identity.domain.User` 并直接读仓储 | `EventPatch` 移到 `catalog/commands.py`；仅类型 import 移除。**已收敛只读视图**：`RegistrationView/OwnedEventView/PendingEventView/SessionCardView/UserSummary` 由应用服务返回，handlers 不再直读 events/sessions/users/operations/reporting 仓储 |
| 3 | `shared/ports.py` TYPE_CHECKING 反向 import `audit.domain` / `notification.domain` | `AuditEntry` 直接从 `shared.audit` 引用；`NotificationSender` 以 `object` 接收消息，移除反向依赖 |
| 4 | `EventSessionRepository.save_metadata` 的票种 INSERT 写 `sold_count`；`add` 写 `booked_count/next_waitlist_no/sold_count` | 两条路径都省略计数列，依赖默认 0；席位适配器是唯一递增写者（ADR 0002/0004） |

### 判断项（未全部处理）

- `AccessContext.now`、`ActorContext.auth_session_id` 写入后未读；`utc_now` 未使用；`UnitOfWork/Clock/AuditQueryPort` 协议仅作契约。部分属于设计契约，保留。
- `DomainEvent` 使用字符串 payload；`notification` 以 `"true"` 判审核结果。属于设计事件契约，保留。
- `AccessContext` 装配在 4 个服务重复；测试 fixture 在 3 个 catalog 测试文件重复；`_dt` 在 Web 与 SQLite 适配器含义不同。低风险，暂不重构。
- `web/handlers.py` 约 1100 行、混合 7 类角色流程；只读视图已收敛为应用 DTO，剩余建议仅是按角色拆分 handler。
- `EventSessionRepository.add` 不再写计数，已按 ADR 收紧；`EventRepository.add` 仍写派生字段，属于创建时的初始快照，已由 `save_derived` 与后续 `save` 分工。

## Spec

| # | 需求/设计 | 问题 | 处理 |
|---|---|---|---|
| 1 | REQ-022 备份失败告警并重试 | 备份失败只返回 `JobReport`，调度器不检查；无重试 | 备份立即重试一次；调度器检查 `JobReport.failed` 并记录错误日志 |
| 2 | REQ-016 报名/候补/递补审计 | 自动递补无审计；报名成功只记条数 | 递补写 `registration:promote`；报名成功审计记录逐人 outcome |
| 3 | REQ-008 释放名额后自动递补 | 仅票种配额上调触发递补；容量上调不触发 | `update_session` 容量增加时调用 `promote_available` |
| 4 | REQ-011 二维码签到 | 后端签名/验签完整；Web 只显示文本票证码，无 QR 图形/摄像头扫码 | **按用户决定不实现图形/摄像头**：保留 `TicketPresentation.render` / `attachScanner` seam；当前文本票证码 + 粘贴/扫码枪（见 ADR 0005） |
| 5 | REQ-016 日志含操作人角色/IP | 认证未带 IP；多角色用户 `actor_role` 为空 | `authenticate` 接收 IP 写入 ActorContext；审计按 admin > organizer > inspector > participant 选主角色；HTTP 测试覆盖 |
| 6 | REQ-003 已发布活动修改场次/容量/时间/地点回待审 | 场次时间/地点修改漏判；容量已判 | `EventSnapshot` 增加场次地点；结构性变更前同步派生起止时间再比较；测试覆盖 |
| 7 | REQ-014 参与率分母排除取消/失效 | 平台统计把全部报名计入分母 | 平台参与率分母改为 `registered/checked_in/absent`；测试覆盖 |
| 8 | REQ-010 已报名数与有效报名一致 | 唯一冲突返回已有报名时未释放已占席位 | 冲突分支先 `release` 再返回已有报名 |

### 范围蔓延（可接受）

- `/api/admin/platform-stats` 超出 REQ-014 的两级统计，但设计 §6/§11 允许平台治理视图。
- 演示种子、`/api/health`、CLI 属于运行工具，不影响业务正确性。

## 回归结果

| 检查 | 结果 |
|---|---|
| `python -m unittest discover -s tests` | 225 tests OK |
| REQ-019 查询基准 | 100/100 < 0.2s，平均 1.1ms，最大 3.1ms |
| REQ-020 并发可用性 | 10 轮 × 10 并发，100%，每轮 1 成功/9 候补 |
| REQ-022 备份恢复 | 行数一致，唯一索引仍阻止重复有效报名 |

## 后续建议（按优先级）

1. 按角色拆分 `handlers.py`（只读视图 DTO 已收敛，见 Standards #2）。
2. 去重 catalog 测试 fixture，统一 `_dt` 命名，按需清理未读审计上下文字段。
3. QR 图形/摄像头扫码不实现：已按用户决定保留前端 seam（ADR 0005），当前使用文本票证码 + 粘贴/扫码枪。
