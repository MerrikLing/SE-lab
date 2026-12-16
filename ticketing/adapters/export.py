"""CSV 名单导出（SEAM：未来可加 XLSX）。"""

from __future__ import annotations

import csv
import io
from typing import Sequence

from ticketing.shared.dto import ExportedFile, RosterRow
from ticketing.shared.errors import ValidationError
from ticketing.shared.types import ExportScope


def _escape_formula(value: object) -> object:
    if isinstance(value, str) and value.startswith(("=", "+", "-", "@", "\t", "\r")):
        return "'" + value
    return value


class CsvRosterExporter:
    def render(
        self, rows: Sequence[RosterRow], fmt: str, scope: ExportScope
    ) -> ExportedFile:
        if fmt.lower() != "csv":
            raise ValidationError("当前仅支持 CSV 导出")
        buffer = io.StringIO()
        writer = csv.writer(buffer)
        writer.writerow(
            ["报名号", "姓名", "手机号", "状态", "票种", "场次", "候补号", "签到时间"]
        )
        for row in rows:
            writer.writerow(
                [
                    _escape_formula(value)
                    for value in (
                        row.registration_id,
                        row.participant_name,
                        row.phone,
                        row.status.value,
                        row.ticket_type,
                        row.session_id,
                        row.waitlist_no if row.waitlist_no is not None else "",
                        row.checked_in_at.isoformat() if row.checked_in_at else "",
                    )
                ]
            )
        return ExportedFile(
            filename="roster.csv",
            content=buffer.getvalue().encode("utf-8-sig"),
            content_type="text/csv; charset=utf-8",
        )
