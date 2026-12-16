# 实验四 2.2 软件测试报告

- 测试对象：活动票务与报名系统（`ticketing/`，Python 3.12，SQLite + 标准库 HTTP 服务）
- 测试环境：Windows 11、Python 3.12.6；WSL2 Ubuntu 24.04、Python 3.12.3；Git
- 测试工具：Python 标准库 `unittest`、`coverage.py 7.18.0`、`pytest 9.2.0`（可运行 unittest 用例）、Atheris 3.1.0（libFuzzer）
- 测试原则：发现的缺陷**只记录、不修改**。
- 测试资产：

```
test/
├── README.md                       本报告
├── unit/
│   ├── unit_test_output.txt        选定子功能 16 条单元测试详细输出
│   ├── unit_coverage.txt           选定子功能语句+分支覆盖率（100%）
│   ├── coverage_full_report.txt    全量 225 条测试的覆盖率报告
│   └── full_suite_output.txt       全量测试输出
├── integration/
│   ├── integration_test_output.txt 集成测试组输出（AppContext 全链路）
│   └── web_api_test_output.txt     HTTP 端到端测试组输出（补充）
├── fuzz/
│   ├── fuzz_price.py / fuzz_qr.py  Atheris 模糊测试目标
│   ├── price.dict / corpus_price/  模糊测试字典与种子语料
│   ├── fuzz_price.log / fuzz_qr.log
│   ├── artifacts/crash-d35c5c0fed09cb642a790d3fdc381ef6bbdbf924  崩溃用例（内容：sNaN）
│   ├── reproduce_crash.py / reproduce_crash.log  崩溃复现脚本与日志
│   └── findings.md                 模糊测试问题记录（未修复）
└── ci/
    └── ci_report.md                CI 配置与运行报告
```

---

## 1. 单元测试与覆盖率分析

### 1.1 测试目的与对象

验证核心领域子功能在正常输入与边界输入下的正确性。项目原有 `tests/` 下 25 个测试文件、共 225 条 `unittest` 用例；2.3 修复后补充回归测试，当前共 **236 条**。按文档要求选取其中一个子功能深入评估：

**选定子功能**：报名领域状态机与规则对象
- 被测代码：`ticketing/registration/domain.py`、`ticketing/registration/policies.py`
- 测试文件：`tests/registration/test_registration_domain.py`
- 用例数：**17 条**（满足“≥10 条”要求）

### 1.2 测试方法

- 等价类/边界值 + 状态迁移测试：覆盖报名六状态机、受控例外、幂等分支、规则对象边界。
- 覆盖率方法：语句覆盖 + 分支覆盖（`coverage run --branch`）。

### 1.3 用例设计与预期/实际结果

| 用例组 | 代表用例 | 预期输出 | 实际输出 |
|---|---|---|---|
| 工厂方法 | `confirmed`/`waitlisted` 创建 | 状态、支付状态 PAID、模拟支付引用 `sim:{id}`、候补号/座位号正确 | 符合，OK |
| 状态机 | WAITLISTED→REGISTERED 允许；WAITLISTED→CHECKED_IN 拒绝；ABSENT→CHECKED_IN 必须带 `MANUAL_CHECK_IN` 覆盖；终态不可迁移 | 非法迁移抛 `IllegalTransition` | 符合，OK |
| 生命周期 | 递补、取消幂等、已签到不可取消、活动取消失效幂等、扫码签到仅一次、补签记录原因/方式、退款幂等 | 状态与结果枚举符合设计 | 符合，OK |
| 规则对象 | 代报 1~3 人限制（0 人、4 人拒绝）、补签窗口 2 小时、参与率分母为 0 记 0、手机号脱敏 | 边界值返回/抛出符合规则 | 符合，OK |

执行结果：

```
Ran 17 tests in 0.005s
OK
```

覆盖率结果（语句 + 分支）：

| 文件 | 语句 | 未覆盖 | 分支 | 部分分支 | 覆盖率 |
|---|---|---|---|---|---|
| `ticketing/registration/domain.py` | 84 | 0 | 6 | 0 | 100% |
| `ticketing/registration/policies.py` | 36 | 0 | 12 | 0 | 100% |
| 合计 | 120 | 0 | 18 | 0 | **100%** |

结论：17 条用例、语句与分支覆盖率均为 100%，满足“覆盖率 ≥80% 或 用例 ≥10 条”的要求。详见 `test/unit/unit_test_output.txt`、`test/unit/unit_coverage.txt`。

### 1.4 全量单元测试与整体覆盖率

- 全量套件：`python -m unittest discover -s tests -v` → **Ran 236 tests, OK**（见 `test/unit/full_suite_output.txt`）。
- 全量语句覆盖率：总语句 4406，未覆盖 485，**总体 89%**（见 `test/unit/coverage_full_report.txt`）。主要模块覆盖率较高：`registration/domain.py` 100%、`registration/policies.py` 100%、`catalog/domain.py` 98%、`identity/domain.py` 99%、`audit/service.py` 100%、`web/handlers.py` 74%（未覆盖多为 CLI/异常分支）。
- 说明：选定子功能测试当前未发现失败；部分语义边界（如 7 位手机号脱敏）未被原有断言覆盖，相关缺陷已在 2.1 记录。

---

## 2. 集成测试

### 2.1 测试目的与对象

验证多个模块通过装配根 `AppContext/Scope`、SQLite 事务与领域事件协同时的端到端正确性。采用**自底向上 + 垂直切片端到端**方式，使用真实 SQLite 适配器、真实 `Scope` 事务和真实服务（不使用 mock 业务服务）。

集成测试组：`tests/composition/test_app_context.py`（3 条用例，1 组集成测试）

覆盖模块（≥5 个）：
1. `composition`（`AppContext` / `Scope` / 事务）
2. `identity`（注册、登录、角色变更）
3. `catalog`（创建草稿、提交审核、审核发布、分配检票员）
4. `registration`（报名、票证展示）
5. `attendance`（扫码签到）
6. `reporting`（统计、脱敏导出）
7. `notification`（发件箱投递、站内消息查询）
8. `audit` + `adapters/sqlite`（成功审计、SQLite 仓储与事务回滚）

### 2.2 测试场景与预期/实际结果

场景 1：`test_end_to_end_event_registration_checkin_and_notification`
1. 引导管理员/组织者/检票员/参与者账号；
2. 组织者创建草稿 → 提交审核 → 管理员通过 → 分配检票员；
3. 参与者报名 → 生成票证 → 检票员扫码签到；
4. 组织者查看统计与导出脱敏名单；
5. 投递发件箱 → 参与者与组织者分别收到站内消息。

预期：每一步无异常，状态/统计正确，导出名单手机号脱敏为 `138****0000`，发件箱投递 ≥2 条且双方消息非空。
实际：断言全部通过，用例 OK。

场景 2：`test_scope_rolls_back_on_error`
- 在一个 `Scope` 中添加用户后抛出异常，事务应回滚。
- 预期：提交前抛错后重新查询用户为 `None`。
- 实际：回滚生效，用例 OK。

执行结果：

```
Ran 3 tests in 1.407s
OK
```

### 2.3 补充：HTTP 端到端集成测试

`tests/web/test_api.py` 启动真实 `ThreadingHTTPServer`，通过 HTTP 验证登录/注册、事件查询、报名、取消、消息、举报、导出、审核、角色、审计、检票等接口，同样跨 Web + composition + identity + catalog + registration + attendance + social + reporting + report 等模块。

```
Ran 16 tests in 22.458s
OK
```

输出见 `test/integration/integration_test_output.txt`、`test/integration/web_api_test_output.txt`。

---

## 3. 模糊测试

### 3.1 测试工具

- 工具：**Atheris 3.1.0**（Google 的 Python 模糊测试框架，内置 libFuzzer 引擎）
- 运行环境：WSL2 Ubuntu 24.04 / Python 3.12.3，隔离虚拟环境 `~/.venv-atheris`（未修改系统 Python 与项目代码）
- 原因说明：本机 Windows 无 afl++/gcc/clang 模糊测试环境；WSL 中无免密 sudo，无法安装 `afl++`。因此对 Python 项目使用 Atheris 直接插桩/模糊测试真实代码路径。
- 运行命令示例：

```bash
# 价格解析与校验目标
PYTHONPATH=. ~/.venv-atheris/bin/python test/fuzz/fuzz_price.py \
  test/fuzz/corpus_price -dict=test/fuzz/price.dict \
  -max_total_time=60 -artifact_prefix=test/fuzz/artifacts/

# 二维码验签目标
PYTHONPATH=. ~/.venv-atheris/bin/python test/fuzz/fuzz_qr.py \
  -max_total_time=30
```

### 3.2 目标与结果

| 目标 | 调用链 | 运行情况 | 结果 |
|---|---|---|---|
| `fuzz_price.py` | `handlers._decimal(raw)` → `catalog.services._validate_ticket("普通票", price, 5)` | 60s 预算内第 601 次执行触发崩溃 | **发现崩溃**：`sNaN` 导致未捕获 `decimal.InvalidOperation` |
| `fuzz_qr.py` | `HmacQrCodec.verify(raw, now)` | 31s，共 7,913,101 次执行，cov 15/15 | 无崩溃；非法输入均被 `InvalidTicket` 拒绝 |

### 3.3 崩溃用例与复现

- 崩溃样本：`test/fuzz/artifacts/crash-d35c5c0fed09cb642a790d3fdc381ef6bbdbf924`
- 内容：`sNaN`（4 字节，Base64 `c05hTg==`）
- 复现命令：

```bash
PYTHONPATH=. python test/fuzz/reproduce_crash.py \
  test/fuzz/artifacts/crash-d35c5c0fed09cb642a790d3fdc381ef6bbdbf924
```

- 复现结果（exit=1）：

```
input bytes: b'sNaN'
input text : 'sNaN'
_decimal -> Decimal('sNaN') (finite=False)
Traceback (most recent call last):
  ...
  File ".../ticketing/catalog/services.py", line 824, in _validate_ticket
    if price < 0:
       ^^^^^^^^^
decimal.InvalidOperation: [<class 'decimal.InvalidOperation'>]
```

- 问题说明与状态：见 `test/fuzz/findings.md`。**已记录，未修复**（按要求）。

---

## 4. 持续集成（CI）

工作流文件：`.github/workflows/ci.yml`（已创建并校验 YAML）。

- 触发器：`push` 到 `main` / `lab3-impl`，或向 `main` 提 `pull_request`。
- 环境：`ubuntu-latest` + Python 3.12。
- 步骤：checkout → setup-python → 显示版本 → `python -m unittest discover -s tests -v`（运行全部 225 条测试，项目无第三方依赖）。
- 本地验证：相同命令通过（236 tests OK）。
- GitHub Actions 截图：**待补充**。当前尚未将该提交推送到 GitHub 仓库，需推送后在仓库 Actions 页面运行 `Python Project CI` 并截图保存到 `test/ci/actions-success.png`。完整 `ci.yml` 内容与配置注释见 `test/ci/ci_report.md`。

---

## 5. 测试发现的缺陷记录

| 来源 | 缺陷 | 位置 | 状态 |
|---|---|---|---|
| 模糊测试 `fuzz_price.py` | 价格字符串 `sNaN`/`NaN` 通过 `_decimal` 后被当作 `Decimal` 参与 `< 0` 比较，抛出未捕获 `decimal.InvalidOperation`（HTTP 路径会返回 500）；`Infinity` 等非有限值也未被拒绝 | `ticketing/web/handlers.py:64`、`ticketing/catalog/services.py:824` | 2.3 已修复（见 `test/fix_report.md`、`test/fuzz/verify_fix.log`） |

详细复现见 `test/fuzz/findings.md`。
