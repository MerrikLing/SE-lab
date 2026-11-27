"""跨模块共享的 ID 类型与枚举。

只放被两个以上模块依赖、且不含业务规则的定义。
"""

from __future__ import annotations

from enum import StrEnum
from typing import NewType

UserId = NewType("UserId", str)
EventId = NewType("EventId", str)
EventSessionId = NewType("EventSessionId", str)
TicketTypeId = NewType("TicketTypeId", str)
RegistrationId = NewType("RegistrationId", str)


class Role(StrEnum):
    PARTICIPANT = "participant"
    ORGANIZER = "organizer"
    INSPECTOR = "inspector"
    ADMIN = "admin"


class EventStatus(StrEnum):
    DRAFT = "draft"
    PENDING_REVIEW = "pending_review"
    REVIEW_REJECTED = "review_rejected"
    PUBLISHED = "published"
    ENDED = "ended"
    CANCELLED = "cancelled"


class Visibility(StrEnum):
    LISTED = "listed"
    DELISTED = "delisted"


class RegistrationStatus(StrEnum):
    WAITLISTED = "waitlisted"
    REGISTERED = "registered"
    CHECKED_IN = "checked_in"
    ABSENT = "absent"
    CANCELLED = "cancelled"
    INVALIDATED = "invalidated"


class PaymentStatus(StrEnum):
    PAID = "paid"
    REFUNDED = "refunded"


class CheckInMethod(StrEnum):
    SCAN = "scan"
    MAKEUP = "makeup"


class ApplicationStatus(StrEnum):
    SUBMITTED = "submitted"
    APPROVED = "approved"
    REJECTED = "rejected"


class ReportStatus(StrEnum):
    PENDING = "pending"
    DISMISSED = "dismissed"
    WARNED = "warned"
    UNLISTED = "unlisted"


class ReportDecision(StrEnum):
    DISMISS = "dismiss"
    WARN = "warn"
    UNLIST = "unlist"


class ExportStatus(StrEnum):
    PENDING = "pending"
    APPROVED = "approved"
    REJECTED = "rejected"


class ExportScope(StrEnum):
    MASKED = "masked"
    FULL = "full"


class NotificationType(StrEnum):
    REGISTRATION_SUCCESS = "registration_success"
    WAITLIST_PROMOTED = "waitlist_promoted"
    EVENT_CANCELLED = "event_cancelled"
    REVIEW_RESULT = "review_result"
    SALE_REMINDER = "sale_reminder"
    REPORT_RESOLVED = "report_resolved"


class SeatClaimReason(StrEnum):
    GRANTED = "granted"
    SESSION_FULL = "session_full"
    TICKET_TYPE_FULL = "ticket_type_full"
    SESSION_CLOSED = "session_closed"
    CANDIDATE_CHANGED = "candidate_changed"


class CancelReason(StrEnum):
    USER_CANCELLED = "user_cancelled"
    SESSION_ENDED = "session_ended"
    EVENT_CANCELLED = "event_cancelled"


class TransitionOverride(StrEnum):
    MANUAL_CHECK_IN = "manual_check_in"


class CancelOutcome(StrEnum):
    CANCELLED = "cancelled"
    ALREADY_TERMINAL = "already_terminal"


class InvalidateOutcome(StrEnum):
    INVALIDATED = "invalidated"
    ALREADY_INVALID = "already_invalid"


class RefundOutcome(StrEnum):
    REFUNDED = "refunded"
    ALREADY_REFUNDED = "already_refunded"


class IdempotencyStatus(StrEnum):
    IN_PROGRESS = "in_progress"
    COMPLETED = "completed"
    FAILED = "failed"


class AuditResult(StrEnum):
    SUCCESS = "success"
    FAILURE = "failure"


class Action(StrEnum):
    EVENT_CREATE = "event:create"
    EVENT_EDIT = "event:edit"
    EVENT_SUBMIT = "event:submit"
    EVENT_REVIEW = "event:review"
    EVENT_UNLIST = "event:unlist"
    EVENT_CANCEL = "event:cancel"
    REGISTER = "registration:create"
    REGISTRATION_CANCEL = "registration:cancel"
    CHECKIN_SCAN = "checkin:scan"
    CHECKIN_MAKEUP = "checkin:makeup"
    ROSTER_VIEW = "roster:view"
    ROSTER_EXPORT = "roster:export"
    FULL_EXPORT_REQUEST = "export:request_full"
    FULL_EXPORT_APPROVE = "export:approve_full"
    EVALUATE = "evaluation:create"
    REPORT = "report:create"
    REPORT_HANDLE = "report:handle"
    BLACKLIST = "blacklist:manage"
    ASSIGN_INSPECTOR = "inspector:assign"
    ORG_APPLY = "organizer:apply"
    ORG_APPROVE = "organizer:approve"
    AUDIT_QUERY = "audit:query"
    STATS_VIEW = "stats:view"
    ROLE_MANAGE = "role:manage"
    MESSAGE_VIEW = "message:view"
