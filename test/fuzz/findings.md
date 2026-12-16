# 模糊测试发现的问题记录（只记录，未修复）

## 问题 1：非有限价格字符串（`sNaN`/`NaN`）触发未捕获的 `decimal.InvalidOperation`

- 发现方式：Atheris 3.1.0（libFuzzer）模糊测试 `test/fuzz/fuzz_price.py`
- 输入面：`ticketing/web/handlers.py::_decimal(raw)` → `ticketing/catalog/services.py::_validate_ticket(...)`
- 崩溃输入：`test/fuzz/artifacts/crash-d35c5c0fed09cb642a790d3fdc381ef6bbdbf924`
  - 文件内容（4 字节）：`sNaN`（Base64：`c05hTg==`）
  - 发现执行次数：第 601 次（`stat::number_of_executed_units: 601`）
- 预期行为：金额格式非法时应抛出 `ValidationError`（Web 层返回 400 validation_error）。
- 实际行为：`_decimal("sNaN")` 返回 `Decimal('sNaN')`（`finite=False`），随后 `_validate_ticket` 执行 `if price < 0:` 时抛出未捕获的 `decimal.InvalidOperation`，经 Web `_dispatch` 的兜底变成 500 internal_error。
- 相关行为（同源输入面）：
  - `_decimal("NaN")` / `_decimal("sNaN")` → `finite=False`，比较会抛 `InvalidOperation`；
  - `_decimal("Infinity")` / `_decimal("-Infinity")` → `finite=False`，其中正无穷与负数比较不抛异常，会被当作合法金额继续通过校验。
- 根因位置：`ticketing/web/handlers.py:64` 的 `_decimal` 只捕获 `InvalidOperation`，未校验 `Decimal.is_finite()`；`ticketing/catalog/services.py:824` 的 `price < 0` 比较未处理 NaN。

### 复现步骤

```bash
# 仓库根目录（Windows 或 WSL 均可）
PYTHONPATH=. python test/fuzz/reproduce_crash.py test/fuzz/artifacts/crash-d35c5c0fed09cb642a790d3fdc381ef6bbdbf924
```

复现日志（`test/fuzz/reproduce_crash.log`）：

```
input bytes: b'sNaN'
input text : 'sNaN'
_decimal -> Decimal('sNaN') (finite=False)
Traceback (most recent call last):
  File ".../test/fuzz/reproduce_crash.py", line 30, in main
    _validate_ticket("普通票", price, 5)
  File ".../ticketing/catalog/services.py", line 824, in _validate_ticket
    if price < 0:
       ^^^^^^^^^
decimal.InvalidOperation: [<class 'decimal.InvalidOperation'>]
```

### 处理状态

- 2.1/2.2 阶段：按要求**只记录、不修复**。
- 2.3 阶段：**已修复**。`_decimal` 与非有限金额校验统一拒绝 `NaN`/`sNaN`/`Infinity`/`-Infinity` 并抛出 `ValidationError`。
  - 修复验证：`test/fuzz/verify_fix.log` 显示 `FIXED: input='sNaN' rejected with ValidationError: 金额格式无效：sNaN`；
  - 重跑 `fuzz_price.py` 6 秒共 1,820,673 次执行无崩溃，见 `test/fuzz/fuzz_price_after_fix.log`；
  - 详见 `test/fix_report.md`。

## 未发现崩溃的输入面

- `test/fuzz/fuzz_qr.py`：对 `HmacQrCodec.verify(raw, now)` 进行 31 秒模糊测试，共执行 **7,913,101** 次，无崩溃；非法输入均由 `InvalidTicket` 受控拒绝。日志见 `test/fuzz/fuzz_qr.log`。
