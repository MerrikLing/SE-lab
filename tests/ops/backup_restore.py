"""REQ-022：备份恢复后数据不丢、唯一约束仍能阻止重复有效报名。

运行：python -m tests.ops.backup_restore
"""

from __future__ import annotations

import shutil
import sqlite3
import sys
import tempfile
from pathlib import Path

from ticketing.composition import AppContext
from ticketing.seed import seed_demo

TABLES = ("app_user", "event", "registration", "notification_message")


def counts(conn: sqlite3.Connection) -> dict[str, int]:
    return {
        table: conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
        for table in TABLES
    }


def main() -> int:
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        app = AppContext(
            db_path=root / "app.db",
            backup_dir=root / "backups",
            secret="backup-test",
        )
        app.initialize()
        seed_demo(app)

        source = sqlite3.connect(root / "app.db")
        try:
            before = counts(source)
        finally:
            source.close()

        report = app.backup(app.now())
        if report.success != 1:
            print("FAIL: backup did not succeed", report.details)
            return 1
        backup_path = Path(report.details[0])
        if not backup_path.is_file() or backup_path.stat().st_size == 0:
            print("FAIL: backup file missing or empty")
            return 1

        restored_path = root / "restored.db"
        shutil.copyfile(backup_path, restored_path)
        restored = sqlite3.connect(restored_path)
        try:
            after = counts(restored)
            index = restored.execute(
                """
                SELECT COUNT(*) FROM sqlite_master
                 WHERE type = 'index' AND name = 'uq_registration_active'
                """
            ).fetchone()[0]
            duplicate_blocked = False
            try:
                restored.execute(
                    """
                    INSERT INTO registration
                      (id, event_id, session_id, ticket_type_id, participant_id,
                       purchaser_id, status, waitlist_no, seat_no, payment_status,
                       payment_ref, qr_nonce, created_at, updated_at, version)
                    SELECT 'duplicate', event_id, session_id, ticket_type_id,
                           participant_id, purchaser_id, 'registered', NULL, 99,
                           payment_status, payment_ref, qr_nonce, created_at,
                           updated_at, 0
                      FROM registration
                     WHERE status IN ('waitlisted','registered','checked_in','absent')
                     LIMIT 1
                    """
                )
            except sqlite3.IntegrityError:
                duplicate_blocked = True
            restored.rollback()
        finally:
            restored.close()

    print("before:", before)
    print("after: ", after)
    print("unique index:", index, "duplicate blocked:", duplicate_blocked)
    ok = before == after and index == 1 and duplicate_blocked
    print("PASS" if ok else "FAIL")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
