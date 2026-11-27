"""JSON 序列化与 HTTP 状态码映射。"""

from __future__ import annotations

from dataclasses import fields, is_dataclass
from datetime import datetime
from decimal import Decimal
from enum import Enum
from typing import Any, Mapping

from ticketing.shared.errors import (
    AccountLocked,
    AuthenticationError,
    ConflictError,
    DomainError,
    IllegalTransition,
    InvalidTicket,
    NotFoundError,
    PermissionDenied,
    ValidationError,
)


def jsonable(value: Any) -> Any:
    if is_dataclass(value) and not isinstance(value, type):
        return {field.name: jsonable(getattr(value, field.name)) for field in fields(value)}
    if isinstance(value, Mapping):
        return {str(key): jsonable(item) for key, item in value.items()}
    if isinstance(value, (list, tuple, set)):
        return [jsonable(item) for item in value]
    if isinstance(value, Enum):
        return value.value
    if isinstance(value, Decimal):
        return str(value)
    if isinstance(value, datetime):
        return value.isoformat()
    return value


def status_for(error: Exception) -> int:
    if isinstance(error, (AccountLocked, AuthenticationError)):
        return 401
    if isinstance(error, PermissionDenied):
        return 403
    if isinstance(error, NotFoundError):
        return 404
    if isinstance(error, (ConflictError, IllegalTransition)):
        return 409
    if isinstance(error, InvalidTicket):
        return 400
    if isinstance(error, (ValidationError, DomainError)):
        return 400
    return 500
