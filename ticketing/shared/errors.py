"""统一错误体系。web 层只暴露 code 与可读 message，不暴露堆栈。"""

from __future__ import annotations


class DomainError(Exception):
    code = "domain_error"

    def to_payload(self) -> dict[str, str]:
        return {"code": self.code, "message": str(self)}


class ValidationError(DomainError):
    code = "validation_error"


class NotFoundError(DomainError):
    code = "not_found"


class PermissionDenied(DomainError):
    code = "permission_denied"


class ConflictError(DomainError):
    code = "conflict"


class ConcurrencyConflict(ConflictError):
    code = "concurrency_conflict"

    def __init__(self, message: str = "数据已被其他操作修改，请重试") -> None:
        super().__init__(message)


class IllegalTransition(DomainError):
    code = "illegal_transition"


class AuthenticationError(DomainError):
    code = "authentication_failed"


class AccountLocked(AuthenticationError):
    code = "account_locked"


class InvalidTicket(DomainError):
    code = "invalid_ticket"


class SessionClosed(DomainError):
    code = "session_closed"


class IdempotencyConflict(ConflictError):
    code = "idempotency_conflict"


class RequestInProgress(ConflictError):
    code = "request_in_progress"
