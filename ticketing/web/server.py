"""标准库 HTTP 服务：JSON API + 静态页面。"""

from __future__ import annotations

import json
import logging
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from ticketing.composition import AppContext
from ticketing.shared.audit import new_audit_entry
from ticketing.shared.dto import ExportedFile
from ticketing.shared.errors import DomainError, ValidationError

from .handlers import build_router
from .request import Request
from .serialization import jsonable, status_for

logger = logging.getLogger(__name__)

STATIC_DIR = Path(__file__).with_name("static")
PUBLIC_ROUTES = {
    ("POST", "/api/login"),
    ("POST", "/api/register"),
}
PAGES = {
    "/": "login.html",
    "/discover": "discover.html",
    "/event": "event.html",
    "/my": "my.html",
    "/organizer": "organizer.html",
    "/inspector": "inspector.html",
    "/admin": "admin.html",
}
MIME = {
    ".html": "text/html; charset=utf-8",
    ".js": "application/javascript; charset=utf-8",
    ".css": "text/css; charset=utf-8",
    ".svg": "image/svg+xml",
    ".png": "image/png",
}


class AppServer(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True
    app: AppContext
    router: object


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    server_version = "Ticketing/0.1"

    def do_GET(self) -> None:
        self._dispatch("GET")

    def do_POST(self) -> None:
        self._dispatch("POST")

    def do_PUT(self) -> None:
        self._dispatch("PUT")

    def do_DELETE(self) -> None:
        self._dispatch("DELETE")

    def log_message(self, fmt: str, *args) -> None:
        logger.info("%s - %s", self.address_string(), fmt % args)

    def _dispatch(self, method: str) -> None:
        parsed = urlparse(self.path)
        path = parsed.path

        if not path.startswith("/api"):
            if method != "GET":
                self._send_json(405, {"error": {"code": "method_not_allowed", "message": "不支持的方法"}})
                return
            self._serve_static(path)
            return

        if path == "/api/health":
            self._send_json(200, {"data": {"status": "ok"}})
            return

        route = self.server.router.match(method, path)  # type: ignore[attr-defined]
        if route is None:
            self._send_json(
                404,
                {"error": {"code": "not_found", "message": "接口不存在"}},
            )
            return
        handler, params = route

        body = self._read_json()
        if body is None:
            return

        token = self._bearer()
        actor = None
        if (method, path) not in PUBLIC_ROUTES:
            if not token:
                self._send_json(
                    401,
                    {"error": {"code": "authentication_failed", "message": "请先登录"}},
                )
                return
            with self.server.app.open_scope() as auth_scope:  # type: ignore[attr-defined]
                actor = auth_scope.auth.authenticate(
                    token,
                    self.server.app.now(),  # type: ignore[attr-defined]
                    self.client_address[0],
                )
            if actor is None:
                self._send_json(
                    401,
                    {"error": {"code": "authentication_failed", "message": "会话已失效，请重新登录"}},
                )
                return

        query = parse_qs(parsed.query, keep_blank_values=True)
        try:
            with self.server.app.open_scope() as scope:  # type: ignore[attr-defined]
                request = Request(
                    app=self.server.app,  # type: ignore[attr-defined]
                    scope=scope,
                    actor=actor,
                    token=token,
                    body=body,
                    query=query,
                    method=method,
                    path=path,
                    ip=self.client_address[0],
                    headers={key.lower(): value for key, value in self.headers.items()},
                )
                status, payload = handler(request, **params)
        except DomainError as exc:
            self._record_failure(method, path, actor, body, exc)
            self._send_json(status_for(exc), {"error": exc.to_payload()})
            return
        except Exception:
            logger.exception("未处理异常: %s %s", method, path)
            self._send_json(
                500,
                {"error": {"code": "internal_error", "message": "服务器内部错误"}},
            )
            return

        if isinstance(payload, ExportedFile):
            self._send_file(status, payload)
        else:
            self._send_json(status, {"data": jsonable(payload)})

    def _record_failure(
        self, method: str, path: str, actor, body: dict, error: Exception
    ) -> None:
        account = str(body.get("account", "")).strip() if body else ""
        if actor is None and not account:
            return
        try:
            entry = new_audit_entry(
                action=f"http:{method} {path}",
                actor=actor,
                actor_account=account or None,
                target_type="http",
                target_id=path,
                now=self.server.app.now(),  # type: ignore[attr-defined]
                ip=self.client_address[0],
            )
        except ValidationError:
            return
        self.server.app.record_failure(entry)  # type: ignore[attr-defined]

    def _read_json(self) -> dict | None:
        length = int(self.headers.get("Content-Length", "0") or 0)
        if length == 0:
            return {}
        raw = self.rfile.read(length)
        try:
            body = json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError):
            self._send_json(
                400,
                {"error": {"code": "invalid_json", "message": "请求体不是合法 JSON"}},
            )
            return None
        if not isinstance(body, dict):
            self._send_json(
                400,
                {"error": {"code": "invalid_json", "message": "请求体必须是 JSON 对象"}},
            )
            return None
        return body

    def _bearer(self) -> str | None:
        raw = self.headers.get("Authorization", "")
        if raw.startswith("Bearer "):
            return raw[7:].strip()
        return None

    def _send_json(self, status: int, payload: dict) -> None:
        data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(data)

    def _send_file(self, status: int, file: ExportedFile) -> None:
        self.send_response(status)
        self.send_header("Content-Type", file.content_type)
        self.send_header("Content-Length", str(len(file.content)))
        self.send_header(
            "Content-Disposition", f'attachment; filename="{file.filename}"'
        )
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(file.content)

    def _serve_static(self, path: str) -> None:
        name = PAGES.get(path) or path.lstrip("/")
        if not name or "/" in name or "\\" in name:
            self._send_json(
                404, {"error": {"code": "not_found", "message": "页面不存在"}}
            )
            return
        file = STATIC_DIR / name
        if not file.is_file() or file.suffix.lower() not in MIME:
            self._send_json(
                404, {"error": {"code": "not_found", "message": "页面不存在"}}
            )
            return
        data = file.read_bytes()
        self.send_response(200)
        self.send_header("Content-Type", MIME[file.suffix.lower()])
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(data)


def make_server(
    app: AppContext, host: str = "127.0.0.1", port: int = 8000
) -> AppServer:
    server = AppServer((host, port), Handler)
    server.app = app
    server.router = build_router()
    return server
