# ADR 0001：标准库 Web 与零第三方依赖

- 状态：Accepted
- 日期：2026-11-27

## 背景

课程要求可运行的 GUI，设计把 Web/UI 列为驱动适配器；本机没有 Flask/pytest，且实现要求零依赖、可在离线环境复现。lab2 的视觉稿是静态 HTML/CSS。

## 决策

运行时与测试均使用 Python 3.12 标准库：`sqlite3`、`http.server.ThreadingHTTPServer`、`hmac`、`hashlib`、`csv`、`unittest`、`threading`。
前端为原生 HTML/CSS/JS，复用 `design/UI界面/ui.css` 的票根视觉，无构建步骤、无 npm。

## 后果

- 无需安装依赖，仓库克隆即可运行。
- 路由、JSON 序列化、静态文件服务需要手写，但代码量可控且可读。
- `ThreadingHTTPServer` 适合课程原型；不面向多实例或高并发生产部署。
- UI 测试以 HTTP 端点与浏览器截图为主，不做脆弱 DOM 断言。

## 备选方案

- Flask + pytest：开发更快，但引入安装步骤，违背零依赖目标。
- tkinter 桌面端：无法复用 lab2 的 HTML 视觉稿。
- Node/前端框架：需要构建链，超出课程原型规模。
