# 性能与可靠性验收记录

环境：Windows 11、Python 3.12.6、SQLite 3.45.3，单机单进程，WAL，`begin immediate` 短事务。

## REQ-019 查询响应

命令：

```bash
python -m tests.perf.query_benchmark
```

数据集：1000 个已发布活动、5000 条有效报名；每个活动 1 场次、1 票种、5 条报名。
查询：地点 + 时间/价格排序 + 固定分页 20，共 100 次。

实测（2026-11-27）：

| 指标 | 结果 |
|---|---|
| 建库/写入 | 15.65 s（一次性） |
| 100 次查询中 < 0.2 s | **100 / 100** |
| 平均耗时 | 2.0 ms |
| 最大耗时 | 4.6 ms |
| 结论 | **PASS**（要求 ≥95 次） |

## REQ-020 并发正确性与可用性

命令：

```bash
python -m tests.perf.concurrency_benchmark
```

场景：10 轮 × 每轮 10 个并发请求抢 1 个名额；每轮断言恰好 1 条 `REGISTERED`、9 条 `WAITLISTED`、`booked=1`。

实测（2026-11-27）：

| 轮次 | 结果 | 单轮最大事务 |
|---|---|---|
| 00–09 | 每轮 1 条成功 / 9 条候补，0 错误 | 117–233 ms |
| 总请求 | 100 | — |
| 失败 / 超时 | 0 | — |
| 可用性 | **100.00%** | 要求 ≥99% |
| 超卖 | 无（每轮 `booked=1`） | — |
| 结论 | **PASS** | — |

并发场景只校验结果正确性与可用性，不把事务耗时计入 REQ-019 的查询响应口径。

## REQ-022 备份与恢复

命令：

```bash
python -m tests.ops.backup_restore
```

流程：seed 演示数据 → `OperationsJobService.backup` → 复制备份模拟恢复 → 对比关键表行数 → 验证唯一索引仍阻止重复有效报名。

实测：

| 表 | 备份前 | 恢复后 |
|---|---|---|
| `app_user` | 10 | 10 |
| `event` | 8 | 8 |
| `registration` | 4 | 4 |
| `notification_message` | 10 | 10 |

`uq_registration_active` 存在；重复插入有效报名触发 `IntegrityError`。结论：**PASS**。

## 说明

- 上述脚本不进入默认 `unittest discover` 套件，避免日常测试被建库耗时拖慢；脚本提交在仓库中，可随时复跑。
- 活动取消按设计在单事务内同步处理全部报名；>5000 条仅记录性能告警，不在原型中实现异步分批（设计 §10 OPTIONAL）。
