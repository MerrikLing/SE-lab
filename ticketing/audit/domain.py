"""审计实体（契约位于 shared，供 AuditPort 跨模块使用）。"""

from ticketing.shared.audit import AuditEntry, new_audit_entry

__all__ = ["AuditEntry", "new_audit_entry"]
