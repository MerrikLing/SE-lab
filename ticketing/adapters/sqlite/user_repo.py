"""用户与会话仓储。"""

from __future__ import annotations

import json
import sqlite3

from ticketing.identity.domain import AuthSession, User
from ticketing.shared.errors import ConcurrencyConflict, ConflictError
from ticketing.shared.timeutil import from_iso, to_iso
from ticketing.shared.types import Role, UserId


class SqliteUserRepository:
    def __init__(self, conn: sqlite3.Connection) -> None:
        self._conn = conn

    def get_user(self, user_id: UserId) -> User | None:
        row = self._conn.execute(
            "SELECT * FROM app_user WHERE id = ?", (str(user_id),)
        ).fetchone()
        return _to_user(row) if row else None

    def find_user_by_account(self, account: str) -> User | None:
        row = self._conn.execute(
            "SELECT * FROM app_user WHERE account = ?", (account,)
        ).fetchone()
        return _to_user(row) if row else None

    def add_user(self, user: User) -> None:
        try:
            self._conn.execute(
                """
                INSERT INTO app_user
                  (id, account, display_name, password_hash, phone, roles_json,
                   is_active, failed_login_count, locked_until, created_at, version)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    str(user.id),
                    user.account,
                    user.display_name,
                    user.password_hash,
                    user.phone,
                    _roles_json(user.roles),
                    int(user.is_active),
                    user.failed_login_count,
                    to_iso(user.locked_until) if user.locked_until else None,
                    to_iso(user.created_at),
                    user.version,
                ),
            )
        except sqlite3.IntegrityError as exc:
            raise ConflictError("账号已存在") from exc

    def save_user(self, user: User) -> None:
        cursor = self._conn.execute(
            """
            UPDATE app_user
               SET display_name = ?, password_hash = ?, phone = ?, roles_json = ?,
                   is_active = ?, failed_login_count = ?, locked_until = ?,
                   version = version + 1
             WHERE id = ? AND version = ?
            """,
            (
                user.display_name,
                user.password_hash,
                user.phone,
                _roles_json(user.roles),
                int(user.is_active),
                user.failed_login_count,
                to_iso(user.locked_until) if user.locked_until else None,
                str(user.id),
                user.version,
            ),
        )
        if cursor.rowcount != 1:
            raise ConcurrencyConflict("用户数据已被其他操作修改")
        user.version += 1

    def list_by_role(self, role: Role) -> list[User]:
        rows = self._conn.execute(
            "SELECT * FROM app_user ORDER BY display_name, account"
        ).fetchall()
        return [
            user for user in (_to_user(row) for row in rows) if role in user.roles
        ]

    def get_auth_session(self, token_hash: str) -> AuthSession | None:
        row = self._conn.execute(
            "SELECT * FROM auth_session WHERE token_hash = ?", (token_hash,)
        ).fetchone()
        if row is None:
            return None
        return AuthSession(
            token_hash=row["token_hash"],
            user_id=UserId(row["user_id"]),
            issued_at=from_iso(row["issued_at"]),
            last_active_at=from_iso(row["last_active_at"]),
        )

    def save_auth_session(self, session: AuthSession) -> None:
        self._conn.execute(
            """
            INSERT INTO auth_session (token_hash, user_id, issued_at, last_active_at)
            VALUES (?, ?, ?, ?)
            ON CONFLICT(token_hash) DO UPDATE SET last_active_at = excluded.last_active_at
            """,
            (
                session.token_hash,
                str(session.user_id),
                to_iso(session.issued_at),
                to_iso(session.last_active_at),
            ),
        )

    def delete_auth_session(self, token_hash: str) -> None:
        self._conn.execute(
            "DELETE FROM auth_session WHERE token_hash = ?", (token_hash,)
        )


def _roles_json(roles: set[Role]) -> str:
    return json.dumps(sorted(role.value for role in roles))


def _to_user(row: sqlite3.Row) -> User:
    return User(
        id=UserId(row["id"]),
        account=row["account"],
        display_name=row["display_name"],
        password_hash=row["password_hash"],
        phone=row["phone"],
        roles={Role(value) for value in json.loads(row["roles_json"])},
        is_active=bool(row["is_active"]),
        failed_login_count=row["failed_login_count"],
        locked_until=from_iso(row["locked_until"]) if row["locked_until"] else None,
        created_at=from_iso(row["created_at"]),
        version=row["version"],
    )
