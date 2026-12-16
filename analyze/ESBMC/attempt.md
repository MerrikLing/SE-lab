# ESBMC 形式化工具尝试记录

## 尝试过程

1. 查询 PyPI：`python -m pip index versions esbmc`、`esbmc-python` 均返回 `No matching distribution found`，无可用 pip 包。
2. 查询 GitHub 官方 Release（`https://api.github.com/repos/esbmc/esbmc/releases/latest`）：最新版本 `v8.8`，提供 Windows 资产 `esbmc-windows.zip`（46,401,781 字节）。
3. 将 `esbmc-windows.zip` 下载到系统临时目录的新建空目录并解压，压缩包内容为：
   - `release/bin/esbmc.exe`
   - `release/bin/libz3.dll`
   - `release/include/esbmc.h`
   - 许可证与 README
4. 尝试执行 `esbmc.exe --version` / `--help` 时，被本环境的自动权限分类器拒绝：
   - 原因：`[Code from External]`——不允许执行本会话从外部下载到临时目录的未签名可执行文件（用户未显式指定该外部来源）。
   - 未绕过该限制。
5. 阅读包内 `release/README`：ESBMC 定位为“bounded model checker for embedded ANSI-C software”，说明与示例均以 ANSI-C 程序为输入（`esbmc file.c` 等），该发布包未提供 Python 前端说明。

## 结论

- 本项目为 Python 3.12 全栈应用，依赖标准库 `sqlite3`、`http.server`、`threading`、动态属性装配、JSON/SQL 文本协议等，即使可执行 ESBMC，也难以将整个项目有效转换为有界模型检查可接受的输入；同时外部二进制执行被环境权限策略拦截。
- 按实验文档“因为项目规模、语言、特性等原因无法使用形式化工具的，则需要另选一个静态分析工具”的要求，改用 Python 安全静态分析工具 **Bandit** 作为第三款分析工具，结果见 `analyze/Bandit/`。
- 本次未获得可归因于 ESBMC 的缺陷报告，故 `true_positive.json` 与 `false_positive.json` 均为空对象 `{}`。
