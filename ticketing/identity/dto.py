"""身份用例的输入输出。"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime

from ticketing.shared.context import ActorContext

from .domain import User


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
