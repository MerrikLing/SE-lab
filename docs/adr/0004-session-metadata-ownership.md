# ADR 0004：场次元数据与席位计数分属不同写者

- 状态：Accepted
- 日期：2026-11-27

## 背景

`event_session` 同时承载时间/地点等元数据与 `capacity/booked_count/next_waitlist_no` 计数；`ticket_type` 同时承载名称/价格/配额与 `sold_count`。如果元数据保存整行更新，会覆盖并发抢票写入的计数；如果两者都用 version 条件更新，会互相冲突。

## 决策

- `EventSessionRepository.save_metadata` 使用显式列清单，只写 `start_at/end_at/location` 与票种 `name/price/quota`，不写 `capacity/booked_count/next_waitlist_no/sold_count`，也不递增 version。
- `EventSessionRepository.add` 同样不写 `booked_count/next_waitlist_no/sold_count`，由数据库默认 0 起始；席位适配器是唯一递增写者。
- 容量修改只走 `SeatInventoryPort.resize`；票种配额下调不得低于已售数。
- 票种删除走 `remove_ticket_type`，已售票种拒绝删除。
- `EventRepository.save` 不写派生的 `start_at/end_at/min_price`；由 `save_derived` 单独落库。

## 后果

- 抢票与编辑互不覆盖；并发测试与元数据保留测试通过。
- 同一活动的并发元数据编辑是最后写入胜出（组织者单人操作，原型接受）。
- 字段所有者规则必须在新功能中继续遵守：任何字段只能有一个写者。

## 备选方案

- 整行 UPDATE：会覆盖计数，否决。
- 元数据也带 version：与 `claim/resize` 的版本自增冲突，导致正常编辑频繁失败。
