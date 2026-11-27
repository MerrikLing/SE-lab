# 活动票务与报名系统（lab3 实现）

按 `design/顶层设计.md` 与 `design/UML/` 实现的活动票务与报名系统。
运行时零第三方依赖：Python 3.12+ 标准库 + SQLite；前端为原生 HTML/CSS/JS，无构建步骤。

- 设计依据：[`design/顶层设计.md`](design/顶层设计.md)
- UML 源文件：[`design/UML/`](design/UML/)
- 实现与 UML 对照：[`docs/UML-实现对照.md`](docs/UML-实现对照.md)
- 领域词汇：[`GLOSSARY.md`](GLOSSARY.md)
- 关键取舍：[`docs/adr/`](docs/adr/)
- 性能验收：[`docs/performance.md`](docs/performance.md)
- 代码审查记录：[`docs/code-review-2026-11-27.md`](docs/code-review-2026-11-27.md)

## 快速开始

```bash
# 1. 写入演示账号与活动（幂等；会创建 data/app.db）
python -m ticketing seed

# 2. 启动 Web（首次启动会确保 admin 账号存在）
python -m ticketing serve
```

打开 <http://127.0.0.1:8000>。默认管理员 `admin / Admin1234`。
Windows 若终端中文显示乱码，可先执行 `set PYTHONUTF8=1`（PowerShell：`$env:PYTHONUTF8=1`）。

也可以直接运行 `python scripts/seed_demo.py`。

## 演示账号

所有演示参与者密码为 `Passw0rd!`。

| 账号                                 | 角色    | 用途                                  |
| ---------------------------------- | ----- | ----------------------------------- |
| `admin`                            | 平台管理员 | 审核、下架、举报、角色、导出审批、审计（密码 `Admin1234`） |
| `org` / `org2`                     | 组织者   | 活动创建、场次票种、检票员分配、名单、统计、取消            |
| `inspector` / `inspector2`         | 检票员   | 扫码验票、场次名单、补签                        |
| `alice` / `bob` / `carol` / `dave` | 参与者   | 发现、报名、候补、票证、消息、评价、举报                |
| `erin`                             | 参与者   | 演示待审批的组织者申请                         |

种子数据覆盖：已发布多场次活动、草稿、待审核、被退回、已取消、已结束、候补、已签到、开票提醒、举报与完整导出申请。

## 页面

| 路径 | 角色 | 功能 |
|---|---|---|
| `/login.html` | 全部 | 登录 / 注册 |
| `/discover.html` | 登录用户 | 活动搜索、筛选、排序、分页 |
| `/event.html?id=…` | 登录用户 | 场次票种、报名、收藏、举报、评价 |
| `/my.html` | 登录用户 | 我的报名/票证/取消、消息、举报、组织者申请 |
| `/organizer.html` | 组织者 | 活动草稿、场次票种、提交审核、检票员、名单、统计、导出、取消、黑名单 |
| `/inspector.html` | 检票员 | 扫码、补签、场次名单（深色闸口主题） |
| `/admin.html` | 管理员 | 待审、组织者申请、举报、导出审批、角色、下架、审计、平台统计 |

视觉沿用 lab2 的 Riso 票根系统（纸色、信号蓝、荧光橙、票根齿孔/条码）。`design/` 保持只读，实现样式在 `ticketing/web/static/`。

## 架构

```
ticketing/
├── shared/          # ID、枚举、错误、ActorContext、DTO、端口协议、审计契约
├── identity/        # M1 用户、会话、组织者申请、黑名单、检票授权
├── catalog/         # M2 活动、场次、票种、审核、名额账本端口
├── registration/    # M3 报名、候补、取消、递补、票证、活动取消失效
├── attendance/      # M4 验签、签到、补签、缺席结算、活动自动结束
├── social/          # M5 评价、收藏、举报与处理
├── notification/    # M6 站内消息、事件映射、开票提醒
├── reporting/       # M7 名单导出、容量与参与率
├── audit/           # M8 只追加审计
├── adapters/        # SQLite、PBKDF2、SHA-256 令牌、HMAC 二维码、CSV、备份、模拟支付
├── composition/     # 装配根；一个 Scope = 一个 SQLite 事务
├── web/             # ThreadingHTTPServer、JSON API、静态页面
├── ops/             # 发件箱投递、备份、daemon 调度
├── seed.py          # 幂等演示数据
└── cli.py           # serve / seed / job / init-admin
```

硬规则：领域层零 I/O、`now` 显式传入；应用层只依赖端口；`booked_count` / `next_waitlist_no` / `sold_count` 的唯一写入者是 `SeatInventoryPort`；一个用例一个事务边界。

## 测试

```bash
python -m unittest discover -s tests
```

重点套件：

```bash
python -m unittest tests.registration.test_registration_concurrency -v  # 10 并发抢最后 1 个名额
python -m unittest tests.web.test_api -v                                 # 真实 HTTP 端到端
python -m unittest tests.composition.test_app_context -v                 # 装配根全链路
python -m unittest tests.test_seed -v                                    # 种子幂等
```

当前测试覆盖领域规则、SQLite 适配器、应用服务、HTTP API、并发与种子数据。
性能与备份验收记录见 [`docs/performance.md`](docs/performance.md)。

## 手动任务

```bash
python -m ticketing job outbox     # 投递发件箱（10s）
python -m ticketing job settle     # 缺席结算 + 活动结束（60s）
python -m ticketing job reminders  # 开票提醒（5min）
python -m ticketing job backup     # 每日备份
```

`serve` 默认启动进程内 daemon 调度器，按设计频率自动执行上述任务；`--no-scheduler` 可关闭。

## 配置

| 参数 / 环境变量 | 默认值 | 说明 |
|---|---|---|
| `--db` / `TICKETING_DB` | `data/app.db` | SQLite 文件 |
| `--backup-dir` / `TICKETING_BACKUP_DIR` | `backups` | 备份目录 |
| `--secret` / `TICKETING_SECRET` | `dev-secret-change-me` | 二维码 HMAC 密钥，生产必须替换 |
| `--host` | `127.0.0.1` | 监听地址 |
| `--port` | `8000` | 监听端口 |
| `TICKETING_ADMIN_PASSWORD` | `Admin1234` | `serve` 首次启动时创建的管理员密码 |

`data/` 与 `backups/` 已在 `.gitignore` 中，不提交运行时数据。

## 范围说明

实现 CORE 与必要 SEAM（CSV 导出、站内通知、HMAC 二维码、模拟支付、SQLite 备份）。
按设计 §10 跳过 OPTIONAL：审计归档任务、XLSX、>5000 条的异步分批取消、读模型投影、对账任务。

已知取舍：

- 单机单进程 SQLite（WAL）；适合课程原型规模，不面向多实例部署。
- 支付为模拟：报名即 `PAID`，取消候补/活动取消置 `REFUNDED`，无真实资金流。
- 活动取消在单个事务内同步处理全部报名；超过 5000 条只记录性能告警（设计已声明）。
- 管理员只能审核/下架/治理，不能代组织者编辑活动内容。
- 失败审计在 Web 边界、事务回滚后独立写入；成功审计与业务同事务（fail-closed）。
- 二维码签到：后端 HMAC 签名/验签完整；Web 当前展示文本票证码并接受粘贴/扫码枪输入。QR 图形与摄像头扫码按约定不实现，前端预留 `TicketPresentation.render` / `attachScanner` 接口，后端 `QrCodec` 端口不变。
