# ADR 0002：单行席位账本与条件更新

- 状态：Accepted
- 日期：2026-11-27

## 背景

多名用户并发抢最后一个名额时，不能超卖；场次容量、已报名数、候补序号、票种已售数必须只有一个权威来源。SQLite 是单写者数据库。

## 决策

- `event_session.booked_count`、`next_waitlist_no`、`ticket_type.sold_count` 的唯一写入者是 `SqliteSeatInventory`。
- `claim` 用 `UPDATE ... WHERE booked_count < capacity RETURNING booked_count`；票种再用 `UPDATE ... WHERE sold_count < quota`，失败补偿场次计数并进入候补。
- 事务使用 `BEGIN IMMEDIATE`，配合 WAL 与 `busy_timeout`；报名表用部分唯一索引 `(session_id, participant_id) WHERE status IN (...)` 兜底。
- 容量修改只走 `resize` 条件更新；`save_metadata` 禁写上述计数。
- 新建场次/票种也不写这些计数列，依赖数据库默认 0；计数从第一条 `claim/reserve` 开始由席位适配器维护。

## 后果

- 抢票串行化到单个场次行，正确性容易验证；10×10 并发测试每轮恰好 1 条成功、9 条候补，可用性 100%。
- 热点场次吞吐受单行写锁限制；课程规模可接受。
- 任何绕过端口直接写计数的代码都会破坏不变式，需在评审中拦截。

## 备选方案

- 应用层锁/内存计数器：多进程或重启后失效。
- 每个票种独立计数：场次总容量仍需跨行一致，反而更复杂。
- 先查后写：存在竞态，不能防超卖。
