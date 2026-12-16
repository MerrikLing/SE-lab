# 大语言模型代码缺陷分析 Prompt（实验四 2.1）

你是资深 Python 代码审查员，正在对「活动票务与报名系统」进行缺陷分析。请只根据仓库中的真实代码作答，不要修改任何文件。

## 项目背景

- 架构：分层六边形架构。`ticketing/shared/` 为共享契约，`identity/catalog/registration/attendance/social/notification/reporting/audit` 为业务模块，`adapters/` 为 SQLite/认证/HMAC/CSV/备份/模拟支付适配器，`composition/app.py` 为装配根（一个 Scope = 一个 SQLite 事务），`web/` 为 ThreadingHTTPServer + JSON API，`ops/` 为发件箱/定时任务，`seed.py`/`cli.py` 为运行入口。
- 设计硬规则：
  1. 领域层零 I/O，`now: datetime` 显式传入，全链路 UTC aware。
  2. 应用层只依赖端口；跨模块禁止 import 对方领域实体。
  3. `booked_count` / `next_waitlist_no` / `sold_count` 的唯一写入者是 `SqliteSeatInventory`。
  4. 一个用例一个事务边界；成功审计同事务（fail-closed），失败审计在 Web 边界回滚后独立写入。
  5. 字段单写者；`save_metadata` 不写计数列。
  6. 支付为模拟实现（仅 PAID / REFUNDED）。
- 已知有意取舍（不算缺陷）：单进程 SQLite；QR 仅后端 HMAC 签名/验签、前端文本票证码；OPTIONAL 功能（审计归档、XLSX、异步分批取消、读模型投影、对账任务）未实现；`handlers.py` 偏大但只读视图已收敛为应用 DTO。

## 分析范围

请通读分配给你的 Python 文件（`ticketing/` 下全部源码，包括 `planted_defects.py`，不含 `tests/` 与生成的 `__pycache__`）。重点关注真实可触发的缺陷：

- 逻辑错误、边界条件、状态机/权限绕过、事务/并发/竞态、幂等与状态不一致；
- SQL 注入/拼接、命令/代码注入、路径穿越、认证与会话、敏感信息泄露；
- 空指针/None 解引用、资源泄漏、异常处理吞错、输入校验缺失；
- 与设计规则/不变式不一致的实现；
- 有意植入的缺陷（如文件中有标注，也请按代码证据列出）。

不要报告纯风格问题（命名、行宽、注释、类型标注偏好）。每个发现必须有具体文件、行号和可说明的触发路径；不确定的请降低置信度并说明原因。

## 输出格式

仅返回一个 JSON 数组（不要额外文字），每项字段：

```json
{
  "CWE": "CWE-xxx（无法归类写 null）",
  "name": "简短缺陷名（英文 PascalCase 或 snake_case）",
  "File": "ticketing/...py",
  "Line": "123",
  "At": "对应代码行（截取）",
  "severity": "high|medium|low",
  "confidence": "high|medium|low",
  "reason": "为什么是缺陷、如何触发",
  "suggestion": "修复方向（仅说明，不要改代码）"
}
```

最多报告 15 条最有把握的缺陷，按严重度排序。
