# 实验四 2.3 软件修复报告

依据：2.1 软件分析（`analyze/`）与 2.2 软件测试（`test/`）记录。
本次共修复 **10 个真实缺陷**（不含 2.1 主动植入样本 `ticketing/planted_defects.py`，该文件按原计划保留待定）。

| # | 缺陷（来源） | 位置 | 修复前行为 | 修复内容 | 回归测试 |
|---|---|---|---|---|---|
| 1 | 非有限金额触发未捕获 `decimal.InvalidOperation`（2.2 模糊测试 `sNaN`） | `ticketing/web/handlers.py::_decimal`、`ticketing/catalog/services.py`、`ticketing/catalog/policies.py` | `"sNaN"`/`"NaN"` 比较抛 `InvalidOperation`（HTTP 500）；`"Infinity"` 可通过校验 | `_decimal` 增加 `is_finite()` 校验；创建/更新票种、发布校验统一拒绝非有限价格并抛 `ValidationError`（HTTP 400） | `test_create_rejects_non_finite_price`、`test_update_ticket_type_rejects_non_finite_price`、`test_non_finite_price_is_rejected_with_400`；`test/fuzz/verify_fix.log`、`test/fuzz/fuzz_price_after_fix.log`（1,820,673 次无崩溃） |
| 2 | HTTP 登录失败计数随事务回滚丢失，5 次失败锁定失效（2.1 LLM，CWE-307） | `ticketing/web/handlers.py::login` | `AuthService.login` 写入失败计数/锁定后抛错，`Scope` 回滚导致计数丢失 | 捕获 `AuthenticationError`/`AccountLocked` 后先 `req.scope.uow.commit()` 持久化节流状态与失败审计，再抛出 | `test_failed_login_throttle_persists_over_http`（5 次错误密码后正确密码返回 `account_locked`） |
| 3 | 管理员初始化绕过密码策略（2.1 LLM，CWE-521） | `ticketing/composition/app.py::seed_admin` | `init-admin` 可创建空/弱密码管理员 | 创建前调用 `PasswordPolicy().validate(password)` | `test_seed_admin_rejects_weak_password` |
| 4 | 7 位及不足 11 位手机号脱敏完整暴露（2.1 LLM，CWE-359） | `ticketing/registration/policies.py::ContactMasker.mask` | 7 位号码输出 `123****4567`，未隐藏任何数字 | 长度不足 11 位统一返回 `****` | `test_contact_masker_hides_short_numbers_completely` |
| 5 | 审核通过未重新校验可发布性（2.1 LLM，CWE-20） | `ticketing/catalog/services.py::EventReviewService.approve` | 待审期间活动被改坏（如清空标题、删除场次）仍可发布 | 发布前加载场次并调用 `ensure_publishable`；`EventReviewService` 将 `sessions` 设为必需依赖并更新测试装配 | `test_approve_revalidates_publishability` |
| 6 | 结构性修改回待审不递增 `revision`，二次审核通知被去重（2.1 LLM，CWE-840） | `ticketing/catalog/domain.py::Event.withdraw_for_review` | `revision` 不变，审核通知 `dedupe_key` 冲突 | 递增 `revision` 并清理 `review_note/reviewed_by/reviewed_at` | `test_structural_edit_withdraws_published_event_for_review`、`test_structural_edit_returns_published_event_to_review` |
| 7 | 非边界场次时间变更不触发重审（2.1 LLM，CWE-682） | `ticketing/catalog/domain.py::EventSnapshot`、`ticketing/catalog/policies.py::EditReviewPolicy` | 快照只含活动级派生起止时间，中间场次改时间漏检 | 快照新增逐场次 `session_times` 并纳入 `_COMPARED` 比较 | `test_non_boundary_session_time_change_returns_published_to_review` |
| 8 | 已结束/已取消活动仍可做场次票种结构性修改（2.1 LLM，CWE-841） | `ticketing/catalog/services.py::_apply_structural_change` | `ENDED`/`CANCELLED` 活动仍可增删改场次票种 | 在权限校验后检查终态并抛 `IllegalTransition` | `test_structural_edit_rejected_on_terminal_events` |
| 9 | 审核/审批接口把字符串 `"false"` 当真值（2.1 LLM，CWE-20） | `ticketing/web/handlers.py::_bool` 及 `review_event`/`decide_application`/`decide_export_request`/`change_role` | `{"approve": "false"}` 走通过分支 | 新增 `_bool` 严格校验 JSON 布尔类型，否则抛 `ValidationError` | `test_review_rejects_non_boolean_approve` |
| 10 | CSV 导出公式注入（2.1 LLM，CWE-1236） | `ticketing/adapters/export.py::_escape_formula` | 以 `= + - @` 开头的姓名/手机/票种在 Excel 中可被当作公式 | 导出前对危险前缀单元格加单引号前缀 | `test_csv_export_escapes_formula_cells` |

## 验证结果

- 全量测试：`python -m unittest discover -s tests -v` → **Ran 236 tests, OK**（见 `test/unit/full_suite_output.txt`）。
- 选定子功能（报名领域状态机与规则对象）：17 条用例，语句与分支覆盖率 **100%**（见 `test/unit/unit_test_output.txt`、`test/unit/unit_coverage.txt`）。
- 全量语句覆盖率：4406 条语句、未覆盖 485 条，**89%**（见 `test/unit/coverage_full_report.txt`）。
- 模糊测试回归：原崩溃输入 `sNaN` 现被 `ValidationError` 拒绝（`test/fuzz/verify_fix.log`）；`fuzz_price.py` 重跑 1,820,673 次无崩溃（`test/fuzz/fuzz_price_after_fix.log`）。
- 集成测试与 HTTP 端到端测试均通过（日志见 `test/integration/`）。
