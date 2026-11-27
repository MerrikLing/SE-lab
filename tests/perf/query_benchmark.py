"""REQ-019：1000 活动 / 5000 报名下，100 次查询至少 95 次 < 0.2s。

运行：python -m tests.perf.query_benchmark
"""

from __future__ import annotations

import random
import sqlite3
import sys
import tempfile
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

from ticketing.adapters.sqlite.db import Database
from ticketing.adapters.sqlite.event_search import SqliteEventSearchReadPort
from ticketing.shared.dto import EventSearchCriteria, PageRequest, SortSpec
from ticketing.shared.timeutil import to_iso

EVENTS = 1000
REGISTRATIONS = 5000
QUERIES = 100
BUDGET_SECONDS = 0.2
REQUIRED = 95
LOCATIONS = [f"地点{i}" for i in range(10)]
BASE = datetime(2026, 1, 1, 12, 0, tzinfo=timezone.utc)


def seed(conn: sqlite3.Connection) -> None:
    now = to_iso(BASE)
    users = [
        ("org", "org", '["organizer"]'),
        ("admin", "admin", '["admin"]'),
    ] + [
        (f"p{i}", f"参与者{i}", '["participant"]') for i in range(100)
    ]
    conn.executemany(
        """
        INSERT INTO app_user
          (id, account, display_name, password_hash, phone, roles_json,
           is_active, failed_login_count, locked_until, created_at, version)
        VALUES (?, ?, ?, 'x', '', ?, 1, 0, NULL, ?, 0)
        """,
        [(user_id, user_id, name, roles, now) for user_id, name, roles in users],
    )

    event_rows = []
    session_rows = []
    ticket_rows = []
    registration_rows = []
    for index in range(EVENTS):
        event_id = f"e{index}"
        session_id = f"s{index}"
        ticket_id = f"t{index}"
        location = LOCATIONS[index % len(LOCATIONS)]
        start = BASE + timedelta(minutes=index)
        end = start + timedelta(hours=2)
        event_rows.append(
            (
                event_id, "org", f"活动 {index}", "音乐", location, "",
                None, to_iso(start), to_iso(end),
                to_iso(BASE - timedelta(days=1)), to_iso(BASE - timedelta(hours=1)),
                "published", "listed", None, None, None, None,
                "10.00", to_iso(BASE), now, now, 1, 0,
            )
        )
        session_rows.append(
            (
                session_id, event_id, to_iso(start), to_iso(end),
                location, 10, 5, 0, None, 0,
            )
        )
        ticket_rows.append(
            (ticket_id, session_id, "普通票", "10.00", 10, 5)
        )
        for slot in range(5):
            participant = f"p{slot}"
            registration_rows.append(
                (
                    f"r{index}-{slot}", event_id, session_id, ticket_id,
                    participant, participant, "registered", None, slot + 1,
                    "paid", f"sim:r{index}-{slot}", f"n{index}-{slot}",
                    now, now, 0,
                )
            )

    conn.executemany(
        """
        INSERT INTO event
          (id, organizer_id, title, category, location, description, cover_url,
           start_at, end_at, sale_start_at, registration_deadline, status,
           visibility, delisting_reason, review_note, reviewed_by, reviewed_at,
           min_price, published_at, created_at, updated_at, revision, version)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        event_rows,
    )
    conn.executemany(
        """
        INSERT INTO event_session
          (id, event_id, start_at, end_at, location, capacity, booked_count,
           next_waitlist_no, settled_at, version)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        session_rows,
    )
    conn.executemany(
        """
        INSERT INTO ticket_type (id, session_id, name, price, quota, sold_count)
        VALUES (?, ?, ?, ?, ?, ?)
        """,
        ticket_rows,
    )
    conn.executemany(
        """
        INSERT INTO registration
          (id, event_id, session_id, ticket_type_id, participant_id,
           purchaser_id, status, waitlist_no, seat_no, payment_status,
           payment_ref, qr_nonce, created_at, updated_at, version)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        registration_rows,
    )


def main() -> int:
    with tempfile.TemporaryDirectory() as tmp:
        db = Database(Path(tmp) / "perf.db")
        db.initialize()
        conn = db.connect()
        try:
            started = time.perf_counter()
            seed(conn)
            conn.commit()
            seed_seconds = time.perf_counter() - started
        finally:
            conn.close()

        conn = db.connect()
        try:
            reader = SqliteEventSearchReadPort(conn)
            rng = random.Random(42)
            durations: list[float] = []
            for _ in range(QUERIES):
                criteria = EventSearchCriteria(
                    location=rng.choice(LOCATIONS),
                    min_price=None,
                    max_price=None,
                    sorts=(SortSpec("start_at"), SortSpec("price", True)),
                    page=PageRequest(page=1, size=20),
                )
                started = time.perf_counter()
                reader.search(criteria)
                durations.append(time.perf_counter() - started)
        finally:
            conn.close()

    under = sum(1 for value in durations if value < BUDGET_SECONDS)
    print(f"dataset: {EVENTS} events / {REGISTRATIONS} registrations")
    print(f"seed: {seed_seconds:.2f}s")
    print(
        f"queries: {QUERIES}; under {BUDGET_SECONDS:.2f}s: {under}; "
        f"avg {sum(durations)/len(durations)*1000:.1f}ms; "
        f"max {max(durations)*1000:.1f}ms"
    )
    ok = under >= REQUIRED
    print("PASS" if ok else "FAIL")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
