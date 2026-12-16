# 实验四 2.1 软件分析

- 分析对象：活动票务与报名系统 `ticketing/`（Python 3.12.6，约 9,229 行 Python 代码；含 `planted_defects.py`）
- 原则：按实验要求只记录检查出的问题，**不修复**任何业务代码。
- 目录：

```
analyze/
├── Pylint/    pylint_report.json（原始报告）、true_positive.json、false_positive.json
├── Bandit/    bandit_report.json（原始报告）、bandit_stderr.txt、true_positive.json、false_positive.json
├── LLM/       prompt.md、raw_findings.json（45 条原始结果）、true_positive.json、false_positive.json
├── ESBMC/     attempt.md（形式化工具尝试记录）
└── README.md  本报告
```

每个工具按文档“最多检查 5 个缺陷报告、尽量选择不同类型”的要求抽检 5 条，并逐条对照源码核实为真实缺陷（TP）或误报（FP）。

---

## 1. 静态分析工具：Pylint

### 1.1 配置与运行方式

工具：Pylint 4.2.0（Python 3.12 标准环境，`pip install --user pylint`）。
为聚焦缺陷类信息，关闭纯风格/重构类提示（`C`、`R` 类），保留错误 `E` 与警告 `W` 类：

```bash
python -m pylint ticketing --recursive=y --disable=C,R --output-format=json > analyze/Pylint/pylint_report.json
```

### 1.2 扫描结果

共 58 条：`W0201 attribute-defined-outside-init` 29、`W0613 unused-argument` 16、`W0718 broad-exception-caught` 8、`W0622 redefined-builtin` 2、`W1514 unspecified-encoding` 1、`W0123 eval-used` 1、`W0221 arguments-differ` 1；无 `E` 级错误，无 `F` 级错误。

### 1.3 抽检 5 条评估

| # | 报告 | 位置 | 判定 | 说明 |
|---|---|---|---|---|
| 1 | W0123 `eval-used`（CWE-95） | `ticketing/planted_defects.py:37` | **TP** | 主动植入的 `eval(expression)`，真实可执行任意代码 |
| 2 | W1514 `unspecified-encoding`（CWE-838） | `ticketing/planted_defects.py:31` | **TP** | 主动植入的 `open(path)` 未指定编码，依赖平台默认编码（该函数同时存在未关闭句柄） |
| 3 | W0718 `broad-exception-caught`（CWE-396） | `ticketing/ops/scheduler.py:55` | **FP** | 后台调度器任务边界的兜底捕获，用于隔离任务失败并记录堆栈，属有意设计 |
| 4 | W0622 `redefined-builtin` | `ticketing/registration/domain.py:61` | **FP** | 参数名 `id` 与设计类图/领域字段一致，函数内未使用被遮蔽的内置 `id()` |
| 5 | W0221 `arguments-differ` | `ticketing/web/server.py:68` | **FP** | 仅重命名父类位置参数 `format -> fmt` 以避免遮蔽内置名，行为不变 |

抽检误报率：**3 / 5 = 60%**。Pylint 报告最多的是 `Scope._build` 动态挂载属性（W0201，29 条，因装配根在 `_build` 初始化，属实现方式而非缺陷）以及协议方法中按设计保留但未使用的 `now/by/reason` 参数（W0613）。

---

## 2. 大语言模型分析

### 2.1 模型与 Prompt

- 模型：Claude Code 会话模型，采用 3 个并行分析子代理分别覆盖核心模块（shared/identity/catalog/registration/attendance）、支撑模块（social/notification/reporting/audit/ops/composition/seed/cli/planted_defects）以及适配器与 Web（adapters/sqlite/web + 前端 JS）。
- Prompt：`analyze/LLM/prompt.md`。内容包括项目架构与 6 条硬规则、已知有意取舍（避免把设计取舍当缺陷）、分析关注点（逻辑/边界/权限/事务/注入/空指针/资源泄漏/与设计一致性）、排除纯风格问题、要求给出文件/行号/触发路径并按固定 JSON 格式输出（最多 15 条）。
- 原始结果：`analyze/LLM/raw_findings.json`，3 个子代理共 45 条（每份 15 条）。

### 2.2 抽检 5 条评估

| # | 报告 | 位置 | 判定 | 说明 |
|---|---|---|---|---|
| 1 | CWE-307 登录失败计数随事务回滚丢失 | `ticketing/identity/services.py:109` | **TP** | 密码错误分支 `save_user` 后抛出 `AuthenticationError`；Web 的 `with open_scope()` 遇异常 `ROLLBACK`（`SqliteUnitOfWork.__exit__`），5 次失败锁 15 分钟在 HTTP 路径失效 |
| 2 | CWE-20 审核通过未重新校验可发布性 | `ticketing/catalog/services.py:288` | **TP** | `ensure_publishable` 只在 `submit_for_review` 调用，待审活动仍可被 `update_event`/场次票种方法修改，`approve` 直接发布 |
| 3 | CWE-682 重审快照漏检非边界场次时间变更 | `ticketing/catalog/policies.py:89` | **TP** | `EventSnapshot` 只记录活动级派生 `start_at/end_at`，中间场次改时间不改变边界，不会退回 `PENDING_REVIEW` |
| 4 | CWE-359 7 位手机号脱敏后完整暴露 | `ticketing/registration/policies.py:97` | **TP** | `phone[:3] + "****" + phone[-4:]` 对 7 位号码覆盖全部字符（如 `1234567 -> 123****4567`） |
| 5 | CWE-284 分配检票员未校验 `is_active` | `ticketing/catalog/services.py:714` | **FP** | 项目没有任何路径把 `User.is_active` 置为 `False`，模型假设的“停用账号”触发场景不存在，报告所称缺陷不可达 |

抽检误报率：**1 / 5 = 20%**。模型还检出了全部 8 个主动植入缺陷，以及若干已核实的高价值业务缺陷（如登录节流失效、待审活动被改后直接发布、递补后保留候补号、未解码路径参数、CSV 公式注入、非有限 Decimal、TEXT 票价排序等）。原始 45 条中仍有少量需人工排除的报告（如把设计允许的默认配置、不可达路径当缺陷），说明 LLM 结果必须逐条核实。

---

## 3. 形式化工具：ESBMC

详见 `analyze/ESBMC/attempt.md`。要点：

- `pip index versions esbmc` 无 PyPI 包；从 GitHub 官方 Release v8.8 下载 `esbmc-windows.zip`（46,401,781 字节）到临时目录并解压。
- 尝试执行 `esbmc.exe --version/--help` 时被环境的自动权限分类器以 `[Code from External]` 拒绝（不允许执行本会话从外部下载的未签名二进制）；未绕过该限制。
- 包内 `release/README` 说明 ESBMC 是面向 embedded ANSI-C software 的有界模型检查器，示例/选项均针对 C 程序；对本项目 Python 3.12 + 标准库 `sqlite3`/`http.server`/`threading` + 动态属性与项目规模无法有效建模。
- 按实验文档要求“无法使用形式化工具的，另选一个静态分析工具”，改用 Python 安全静态分析工具 **Bandit**。ESBMC 的 `true_positive.json` / `false_positive.json` 为空对象 `{}`。

---

## 4. 替代静态分析工具：Bandit

### 4.1 配置与运行方式

工具：Bandit 1.9.4（`pip install --user bandit`），使用默认规则集扫描 `ticketing/`：

```bash
python -m bandit -r ticketing -f json -o analyze/Bandit/bandit_report.json
```

### 4.2 扫描结果

共 13 条：`B608 hardcoded_sql_expressions` 5、`B105 hardcoded_password_string` 3、`B101 assert_used` 2、`B107 hardcoded_password_default` 1、`B307 blacklist` 1、`B605 start_process_with_a_shell` 1；严重度 HIGH 1、MEDIUM 6、LOW 6。

### 4.3 抽检 5 条评估

| # | 报告 | 位置 | 判定 | 说明 |
|---|---|---|---|---|
| 1 | B307 `blacklist`（CWE-95） | `ticketing/planted_defects.py:37` | **TP** | 主动植入的 `eval(expression)` |
| 2 | B605 `start_process_with_a_shell`（CWE-78） | `ticketing/planted_defects.py:42` | **TP** | 主动植入的 `os.system("ping -n 1 " + host)` 命令注入 |
| 3 | B608 `hardcoded_sql_expressions`（CWE-89） | `ticketing/planted_defects.py:50` | **TP** | 主动植入的 SQL 字符串拼接 |
| 4 | B107 `hardcoded_password_default`（CWE-321） | `ticketing/composition/app.py:67`（默认参数在第 71 行） | **TP** | HMAC 二维码密钥默认值 `dev-secret-change-me` 硬编码在源码，可伪造票证 |
| 5 | B608 `hardcoded_sql_expressions`（CWE-89） | `ticketing/adapters/sqlite/audit_repo.py:63` | **FP** | `where` 仅由固定字面量片段拼接，值全部参数绑定；同类误报还出现在 `event_search.py:81`（排序经 `SortPlan` 白名单）与 `registration_repo.py:188`（常量生成占位符） |

抽检误报率：**1 / 5 = 20%**。其余未抽检项中：`seed.py` 的 B105 是演示账号固定密码（真实硬编码，但属演示数据取舍）；`B101 assert_used` 位于 `web/request.py:35`、`web/handlers.py:36`，是受鉴权分派保证后的类型收窄断言，不构成实际安全控制缺陷。

---

## 5. 主动植入的代码缺陷与工具检出情况

按文档要求新增 `ticketing/planted_defects.py`（不被任何业务或测试导入，不影响现有测试），共植入 8 个缺陷（含 Memory Leak、Double Free、NULL Pointer Dereference 的 Python 类比）：

| # | 植入缺陷 | CWE | 位置 | Pylint | Bandit | LLM |
|---|---|---|---|---|---|---|
| 1 | 硬编码凭据 `PLANTED_API_SECRET` | CWE-798 | `planted_defects.py:13` | 未检出 | **检出**（B105） | **检出** |
| 2 | 无界缓存持续增长（内存泄漏类比） | CWE-400 | `planted_defects.py:20` | 未检出 | 未检出 | **检出** |
| 3 | `None.name` 空引用（空指针类比） | CWE-476 | `planted_defects.py:26` | 未检出 | 未检出 | **检出** |
| 4 | 打开文件未关闭（资源泄漏） | CWE-772 | `planted_defects.py:31` | 部分检出（W1514 编码） | 未检出 | **检出** |
| 5 | `eval` 动态代码执行 | CWE-95 | `planted_defects.py:37` | **检出**（W0123） | **检出**（B307） | **检出** |
| 6 | `os.system` 命令注入 | CWE-78 | `planted_defects.py:42` | 未检出 | **检出**（B605） | **检出** |
| 7 | SQL 字符串拼接注入 | CWE-89 | `planted_defects.py:50` | 未检出 | **检出**（B608） | **检出** |
| 8 | 重复 `os.close`（Double Free 类比） | CWE-675 | `planted_defects.py:57` | 未检出 | 未检出 | **检出** |

结论：Bandit 对安全注入与硬编码凭据命中率高；Pylint 只识别到 `eval` 与编码问题；两类规则工具都无法识别资源泄漏、空引用、无界内存、重复释放等语义缺陷，LLM 全部检出。

---

## 6. 误报率与原因分析

（按每工具抽检 5 条计算）

| 工具 | 抽检 TP | 抽检 FP | 抽检误报率 | 误报主要原因 |
|---|---|---|---|---|
| Pylint | 2 | 3 | 60% | 不理解设计契约：协议方法按接口保留未用参数；装配根 `Scope._build` 动态初始化属性；为规避内置名而重命名父类位置参数；后台任务边界有意宽捕获异常 |
| Bandit | 4 | 1 | 20% | 基于模式匹配 SQL 表达式：只检查 `execute(f"...")` 形式，无法确认拼接片段来自常量/白名单而值已参数化 |
| LLM | 4 | 1 | 20% | 基于通用安全经验推断不存在的功能（如“停用账号”），产生不可达的假设性缺陷；需要人工核对触发路径与仓库事实 |

---

## 7. 工具能力对比与推荐

| 维度 | Pylint | Bandit | LLM |
|---|---|---|---|
| 检测重点 | 语法/API 误用、命名与结构、部分危险调用 | 安全规则（注入、硬编码凭据、shell、断言等） | 跨模块语义、业务规则、状态机、事务与并发逻辑 |
| 优势 | 运行快、确定性高、易接入 CI；能发现 `eval` 与编码问题 | 安全缺陷针对性强、置信度/严重度分级，注入类植入缺陷全部命中 | 能发现真实业务逻辑缺陷（如登录锁定回滚、审核绕过、脱敏错误）与语义类植入缺陷 |
| 局限 | 对安全缺陷覆盖有限；对有意设计/框架模式误报多；语义类缺陷（空引用、资源泄漏）几乎不报 | 不理解参数化白名单，SQL 动态拼接误报；不查业务逻辑与资源生命周期 | 可能假设不存在的功能导致误报；表述需逐条核验；成本高于规则工具 |
| 形式化 ESBMC | — | — | 不适用于本项目全栈 Python + SQLite/HTTP 规模，无法有效建模 |

**推荐组合**：
1. 日常/CI 门禁使用 **Bandit**（安全）+ **Pylint**（错误检查，建议在配置中关闭或基线化 W0201/W0613/W0718 等设计性提示）；
2. 关键业务模块（状态机、事务边界、权限、财务/座位账本）使用 **LLM 代码审查**并配合人工核实触发路径；
3. 对纯算法/核心规则的小型无 I/O 模块，未来可在拆出独立 Python/C 子集后尝试 ESBMC 等形式化验证。

---

## 8. 说明

- 本次分析只记录检查出的问题，未修复任何现有代码缺陷。
- 唯一新增的源码文件 `ticketing/planted_defects.py` 是按实验要求主动植入缺陷用于工具评估，不被业务代码或测试导入。
- 原始工具输出与逐条记录见各子目录 JSON 文件。
