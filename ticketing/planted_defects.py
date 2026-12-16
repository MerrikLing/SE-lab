"""实验四 2.1 主动植入的代码缺陷样本。

仅用于评估静态分析工具与形式化工具的检出能力；不被任何业务模块或测试导入。
本文件中的缺陷按实验要求只记录、不修复。
"""

from __future__ import annotations

import os
import sqlite3

# CWE-798：硬编码凭据
PLANTED_API_SECRET = "tok_lab4_planted_secret"

# CWE-400：无界缓存（Python 中的 Memory Leak 类比）
_PLANTED_CACHE: list[bytes] = []


def cache_payload(payload: bytes) -> None:
    _PLANTED_CACHE.append(payload)


def describe_handler() -> str:
    # CWE-476：未判空直接访问属性（NULL Pointer Dereference 的 Python 类比）
    handler = None
    return handler.name  # type: ignore[union-attr]


def read_without_close(path: str) -> int:
    # CWE-772：资源泄漏（打开文件后未关闭）
    stream = open(path)
    return len(stream.read())


def evaluate_expression(expression: str) -> object:
    # CWE-95：动态代码执行
    return eval(expression)


def ping_host(host: str) -> int:
    # CWE-78：命令注入
    return os.system("ping -n 1 " + host)


def lookup_event_title(
    conn: sqlite3.Connection, title: str
) -> list[sqlite3.Row]:
    # CWE-89：SQL 注入（字符串拼接用户输入）
    return conn.execute(
        "SELECT id FROM event WHERE title = '" + title + "'"
    ).fetchall()


def close_twice(fd: int) -> None:
    # CWE-675：重复释放资源（Double Free 的 Python 类比）
    os.close(fd)
    os.close(fd)
