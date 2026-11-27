"""密码哈希与会话令牌适配器（本地实现，无第三方依赖）。"""

from __future__ import annotations

import hashlib
import hmac
import secrets
from datetime import datetime

from ticketing.identity.domain import AuthSession
from ticketing.identity.ports import UserRepository
from ticketing.shared.types import UserId

_ALGORITHM = "pbkdf2_sha256"


class Pbkdf2PasswordHasher:
    def __init__(self, iterations: int = 100_000) -> None:
        self._iterations = iterations

    def hash(self, raw: str) -> str:
        salt = secrets.token_bytes(16)
        digest = hashlib.pbkdf2_hmac(
            "sha256", raw.encode("utf-8"), salt, self._iterations
        )
        return f"{_ALGORITHM}${self._iterations}${salt.hex()}${digest.hex()}"

    def verify(self, raw: str, hashed: str) -> bool:
        try:
            algorithm, iterations, salt_hex, digest_hex = hashed.split("$")
            if algorithm != _ALGORITHM:
                return False
            digest = hashlib.pbkdf2_hmac(
                "sha256",
                raw.encode("utf-8"),
                bytes.fromhex(salt_hex),
                int(iterations),
            )
        except (ValueError, TypeError):
            return False
        return hmac.compare_digest(digest.hex(), digest_hex)


class HashedTokenService:
    """令牌明文只返回给客户端一次，数据库只存 SHA-256。"""

    def __init__(self, users: UserRepository) -> None:
        self._users = users

    @staticmethod
    def _hash(token: str) -> str:
        return hashlib.sha256(token.encode("utf-8")).hexdigest()

    def issue(self, user_id: UserId, now: datetime) -> tuple[str, AuthSession]:
        token = secrets.token_urlsafe(32)
        session = AuthSession(
            token_hash=self._hash(token),
            user_id=user_id,
            issued_at=now,
            last_active_at=now,
        )
        return token, session

    def resolve(self, token: str, now: datetime) -> AuthSession | None:
        return self._users.get_auth_session(self._hash(token))

    def touch(self, token: str, now: datetime) -> None:
        session = self.resolve(token, now)
        if session is not None:
            session.last_active_at = now
            self._users.save_auth_session(session)

    def revoke(self, token: str) -> None:
        self._users.delete_auth_session(self._hash(token))
