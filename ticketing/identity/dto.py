"""身份用例的输入输出。"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime

from ticketing.shared.context import ActorContext
from ticketing.shared.types import UserId

from .domain import User


@dataclass(frozen=True, slots=True)
class UserSummary:
    user_id: UserId
    account: str
    display_name: str
    phone: str
    roles: tuple[str, ...]

    @classmethod
    def from_user(cls, user: User) -> "UserSummary":
        return cls(
            user_id=user.id,
            account=user.account,
            display_name=user.display_name,
            phone=user.phone,
            roles=tuple(sorted(role.value for role in user.roles)),
        )


@dataclass(frozen=True, slots=True)
class RegisterUserCommand:
    account: str
    password: str
    display_name: str
    phone: str
    now: datetime


@dataclass(frozen=True, slots=True)
class LoginCommand:
    account: str
    password: str
    ip: str
    now: datetime


@dataclass(frozen=True, slots=True)
class LoginResult:
    user: User
    actor: ActorContext
    token: str
