# core/worker_history.py
from __future__ import annotations

import json
from datetime import datetime
from sqlalchemy import text

from core.workers import normalize_mobile, normalize_choice, WORK_TYPES_1


def ensure_worker_history_table(engine):
    """
    Worker-wise lots history (OPEN/CLOSED)
    Safe to call multiple times. Includes safe ALTER for old DB.
    """
    with engine.begin() as conn:
        conn.exec_driver_sql("""
        CREATE TABLE IF NOT EXISTS worker_lot_history (
            id INTEGER PRIMARY KEY AUTOINCREMENT,

            worker_mobile TEXT NOT NULL,

            lot_number TEXT NOT NULL,
            sub_lot_number TEXT NOT NULL,

            work_type TEXT NOT NULL,              -- MALA / STONE / MINA

            given_on TEXT NOT NULL,               -- YYYY-MM-DD
            given_weight REAL,
            time_period_days INTEGER,
            rate_json TEXT,

            received_on TEXT,                     -- submit date
            received_weight REAL,                 -- optional
            received_qty_json TEXT,               -- size-wise received qty
            submit_period_days INTEGER,

            grade TEXT,                           -- ✅ NEW: A/B/C/D/E

            status TEXT NOT NULL DEFAULT 'OPEN',  -- OPEN / CLOSED
            created_at TEXT NOT NULL,

            UNIQUE(worker_mobile, lot_number, sub_lot_number, work_type, given_on)
        );
        """)

        # ---- SAFE ALTER for old DBs
        cols = conn.execute(text("PRAGMA table_info(worker_lot_history)")).mappings().all()
        existing = {c["name"] for c in cols}

        def add_col(name: str, decl: str):
            if name not in existing:
                conn.exec_driver_sql(f"ALTER TABLE worker_lot_history ADD COLUMN {name} {decl};")

        add_col("received_on", "TEXT")
        add_col("received_weight", "REAL")
        add_col("received_qty_json", "TEXT")
        add_col("submit_period_days", "INTEGER")
        add_col("grade", "TEXT")   # ✅ NEW

        conn.exec_driver_sql("""
        CREATE INDEX IF NOT EXISTS idx_worker_lot_history_mobile_created
        ON worker_lot_history(worker_mobile, created_at DESC);
        """)


def insert_worker_history(
    engine,
    *,
    worker_mobile: str,
    lot: str,
    sub: str,
    work_type: str,
    given_on: str,
    given_weight: float | None,
    time_period_days: int | None,
    rate_dict: dict | None,
    created_at: str | None = None,
):
    ensure_worker_history_table(engine)

    wm = normalize_mobile(worker_mobile)
    wt = normalize_choice(work_type, WORK_TYPES_1, "Work Type")

    payload = {
        "worker_mobile": wm,
        "lot_number": str(lot),
        "sub_lot_number": str(sub),
        "work_type": wt,
        "given_on": given_on,
        "given_weight": float(given_weight) if given_weight is not None else None,
        "time_period_days": int(time_period_days) if time_period_days is not None else None,
        "rate_json": json.dumps(rate_dict) if isinstance(rate_dict, dict) else None,
        "created_at": created_at or datetime.now().isoformat(timespec="seconds"),
    }

    with engine.begin() as conn:
        conn.execute(text("""
            INSERT OR IGNORE INTO worker_lot_history (
                worker_mobile,
                lot_number, sub_lot_number,
                work_type,
                given_on, given_weight, time_period_days, rate_json,
                status,
                created_at
            ) VALUES (
                :worker_mobile,
                :lot_number, :sub_lot_number,
                :work_type,
                :given_on, :given_weight, :time_period_days, :rate_json,
                'OPEN',
                :created_at
            )
        """), payload)


def close_worker_history_lot(
    engine,
    *,
    worker_mobile: str,
    lot: str,
    sub: str,
    work_type: str,
    received_on: str,
    received_qty: dict | None,
    received_weight: float | None = None,
    grade: str | None = None,   # ✅ NEW
):
    """
    Close latest OPEN entry for this worker+lot+sub+work_type.
    Stores received_on, received_qty_json, submit_period_days, grade, status=CLOSED.
    """
    ensure_worker_history_table(engine)

    wm = normalize_mobile(worker_mobile)
    wt = normalize_choice(work_type, WORK_TYPES_1, "Work Type")

    g = (grade or "").strip().upper() or None
    if g is not None and g not in {"A", "B", "C", "D", "E"}:
        raise ValueError("Invalid grade (allowed: A/B/C/D/E).")

    with engine.begin() as conn:
        row = conn.execute(text("""
            SELECT given_on
            FROM worker_lot_history
            WHERE worker_mobile=:m
              AND lot_number=:lot
              AND sub_lot_number=:sub
              AND work_type=:wt
              AND status='OPEN'
            ORDER BY created_at DESC
            LIMIT 1
        """), {"m": wm, "lot": str(lot), "sub": str(sub), "wt": wt}).mappings().first()

        if not row:
            raise ValueError("Open worker history entry not found.")

        given_on = (row.get("given_on") or "").strip()
        try:
            d1 = datetime.fromisoformat(given_on)
            d2 = datetime.fromisoformat(received_on)
            submit_days = (d2 - d1).days
        except Exception:
            submit_days = None

        conn.execute(text("""
            UPDATE worker_lot_history
            SET
                received_on=:received_on,
                received_weight=:received_weight,
                received_qty_json=:qty,
                submit_period_days=:days,
                grade=:grade,
                status='CLOSED'
            WHERE worker_mobile=:m
              AND lot_number=:lot
              AND sub_lot_number=:sub
              AND work_type=:wt
              AND status='OPEN'
        """), {
            "received_on": received_on,
            "received_weight": float(received_weight) if received_weight is not None else None,
            "qty": json.dumps(received_qty) if isinstance(received_qty, dict) else None,
            "days": int(submit_days) if submit_days is not None else None,
            "grade": g,
            "m": wm,
            "lot": str(lot),
            "sub": str(sub),
            "wt": wt,
        })


def count_worker_history(engine, worker_mobile: str) -> int:
    ensure_worker_history_table(engine)
    wm = normalize_mobile(worker_mobile)
    with engine.connect() as conn:
        r = conn.execute(
            text("SELECT COUNT(1) AS c FROM worker_lot_history WHERE worker_mobile=:m"),
            {"m": wm},
        ).mappings().first()
    return int(r["c"]) if r and r.get("c") is not None else 0


def count_open_worker_lots(engine, worker_mobile: str) -> int:
    ensure_worker_history_table(engine)
    wm = normalize_mobile(worker_mobile)
    with engine.connect() as conn:
        r = conn.execute(
            text("SELECT COUNT(1) AS c FROM worker_lot_history WHERE worker_mobile=:m AND status='OPEN'"),
            {"m": wm},
        ).mappings().first()
    return int(r["c"]) if r and r.get("c") is not None else 0


def fetch_open_worker_lots(engine, worker_mobile: str, *, limit: int = 500):
    """
    Used by Submit Work page dropdown.
    Returns newest OPEN lots first.
    """
    ensure_worker_history_table(engine)
    wm = normalize_mobile(worker_mobile)
    with engine.connect() as conn:
        rows = conn.execute(text("""
            SELECT
                lot_number,
                sub_lot_number,
                work_type,
                given_on,
                given_weight,
                time_period_days,
                rate_json,
                status,
                created_at
            FROM worker_lot_history
            WHERE worker_mobile=:m AND status='OPEN'
            ORDER BY created_at DESC
            LIMIT :lim
        """), {"m": wm, "lim": int(limit)}).mappings().all()
    return [dict(r) for r in rows]


def fetch_worker_history(engine, worker_mobile: str, *, limit: int = 50, offset: int = 0):
    """
    Returns list[dict] newest first. Used by Worker History page.
    """
    ensure_worker_history_table(engine)
    wm = normalize_mobile(worker_mobile)

    with engine.connect() as conn:
        rows = conn.execute(text("""
            SELECT
                lot_number,
                sub_lot_number,
                work_type,
                given_on,
                given_weight,
                time_period_days,
                received_on,
                received_weight,
                received_qty_json,
                submit_period_days,
                grade,
                status,
                created_at
            FROM worker_lot_history
            WHERE worker_mobile=:m
            ORDER BY created_at DESC
            LIMIT :lim OFFSET :off
        """), {"m": wm, "lim": int(limit), "off": int(offset)}).mappings().all()

    return [dict(r) for r in rows]
