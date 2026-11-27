"""命令行入口：启动 Web、种子数据、手动任务与管理员初始化。"""

from __future__ import annotations

import argparse
import os
import sys

from ticketing.composition import AppContext
from ticketing.seed import ADMIN_PASSWORD, seed_demo
from ticketing.web.server import make_server


def _configure_stdio() -> None:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8")


def _add_common(parser: argparse.ArgumentParser) -> None:
    parser.add_argument(
        "--db",
        default=os.environ.get("TICKETING_DB", "data/app.db"),
    )
    parser.add_argument(
        "--backup-dir",
        default=os.environ.get("TICKETING_BACKUP_DIR", "backups"),
    )
    parser.add_argument(
        "--secret",
        default=os.environ.get("TICKETING_SECRET", "dev-secret-change-me"),
    )


def _app(args) -> AppContext:
    app = AppContext(args.db, args.backup_dir, args.secret)
    app.initialize()
    return app


def main(argv: list[str] | None = None) -> int:
    _configure_stdio()
    parser = argparse.ArgumentParser(prog="ticketing")
    sub = parser.add_subparsers(dest="command", required=True)

    serve = sub.add_parser("serve", help="启动 Web 服务")
    _add_common(serve)
    serve.add_argument("--host", default="127.0.0.1")
    serve.add_argument("--port", type=int, default=8000)
    serve.add_argument("--no-scheduler", action="store_true")
    serve.add_argument(
        "--admin-password",
        default=os.environ.get("TICKETING_ADMIN_PASSWORD", ADMIN_PASSWORD),
    )

    seed = sub.add_parser("seed", help="写入演示数据（幂等）")
    _add_common(seed)

    job = sub.add_parser("job", help="手动执行一次定时任务")
    _add_common(job)
    job.add_argument(
        "name",
        choices=["outbox", "settle", "reminders", "backup"],
    )

    init_admin = sub.add_parser("init-admin", help="创建管理员账号")
    _add_common(init_admin)
    init_admin.add_argument("--account", default="admin")
    init_admin.add_argument("--password", required=True)
    init_admin.add_argument("--display-name", default="管理员")

    args = parser.parse_args(argv)
    app = _app(args)

    if args.command == "serve":
        app.seed_admin("admin", args.admin_password, app.now())
        scheduler = None if args.no_scheduler else app.start_scheduler()
        server = make_server(app, args.host, args.port)
        print(f"场次已启动：http://{args.host}:{args.port}")
        print("管理员账号：admin /", args.admin_password)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            print("\n正在停止…")
        finally:
            server.server_close()
            if scheduler is not None:
                scheduler.stop()
        return 0

    if args.command == "seed":
        summary = seed_demo(app)
        print("演示数据已写入：")
        for account in summary["accounts"]:
            print(" -", account)
        print(" - 重点活动", summary["featured_event_id"])
        print(" - 已结束活动", summary["ended_event_id"])
        return 0

    if args.command == "job":
        now = app.now()
        if args.name == "outbox":
            report = app.relay_outbox(now)
        elif args.name == "settle":
            report = app.settle_and_close(now)
        elif args.name == "reminders":
            count = app.send_sale_reminders(now)
            print(f"开票提醒：{count} 条")
            return 0
        else:
            report = app.backup(now)
        print(
            f"任务完成：成功 {report.success}，失败 {report.failed}"
        )
        for detail in report.details:
            print(" -", detail)
        return 0

    if args.command == "init-admin":
        app.seed_admin(
            args.account, args.password, app.now(), args.display_name
        )
        print("管理员已创建或已存在：", args.account)
        return 0

    return 1
