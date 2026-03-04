# core/stone_mina_due.py
from __future__ import annotations

from datetime import datetime
from sqlalchemy import text


# -----------------------------
# Table: stone_mina_due
# -----------------------------
def ensure_stone_mina_due_table(engine):
    with engine.begin() as conn:
        conn.exec_driver_sql("""
        CREATE TABLE IF NOT EXISTS stone_mina_due (
            id INTEGER PRIMARY KEY AUTOINCREMENT,

            lot_number TEXT NOT NULL,
            sub_lot_number TEXT NOT NULL,

            mala_type TEXT,
            thread_type TEXT,
            ladi INTEGER,

            submit_date TEXT,                -- YYYY-MM-DD
            received_qty_json TEXT,          -- json

            stone_status TEXT NOT NULL DEFAULT 'NT',  -- DUE / IN_PROGRESS / DONE / NT
            mina_status  TEXT NOT NULL DEFAULT 'NT',  -- DUE / IN_PROGRESS / DONE / NT

            worker_mobile TEXT,
            worker_name TEXT,

            created_at TEXT NOT NULL,

            UNIQUE(lot_number, sub_lot_number)
        );
        """)

        cols = conn.execute(text("PRAGMA table_info(stone_mina_due)")).mappings().all()
        existing = {c["name"] for c in cols}

        def add_col(name: str, decl: str):
            if name not in existing:
                conn.exec_driver_sql(f"ALTER TABLE stone_mina_due ADD COLUMN {name} {decl};")

        # safe adds (for old DB)
        add_col("thread_type", "TEXT")
        add_col("ladi", "INTEGER")
        add_col("submit_date", "TEXT")
        add_col("received_qty_json", "TEXT")
        add_col("stone_status", "TEXT NOT NULL DEFAULT 'NT'")
        add_col("mina_status", "TEXT NOT NULL DEFAULT 'NT'")
        add_col("worker_mobile", "TEXT")
        add_col("worker_name", "TEXT")


# -----------------------------
# lots_master submit + snapshot columns
# -----------------------------
def ensure_lots_master_submit_columns(engine):
    """
    lots_master me submit-related columns add karega (safe for old DB).
    Naming STANDARD so UI/logic mismatch na ho.
    """
    with engine.begin() as conn:
        cols = conn.execute(text("PRAGMA table_info(lots_master)")).mappings().all()
        existing = {c["name"] for c in cols}

        def add(name: str, decl: str):
            if name not in existing:
                conn.exec_driver_sql(f"ALTER TABLE lots_master ADD COLUMN {name} {decl};")

        # ✅ MALA submit snapshot
        add("mala_submit_date", "TEXT")
        add("mala_submit_weight", "REAL")
        add("mala_submit_qty_json", "TEXT")
        add("mala_submit_period_days", "INTEGER")

        # ✅ Overall S/M due status snapshot on lots_master (these are what Lots Master UI should show)
        add("sm_due_stone", "TEXT")
        add("sm_due_mina", "TEXT")

        # ✅ STONE submit snapshot
        add("stone_submit_date", "TEXT")
        add("stone_submit_weight", "REAL")
        add("stone_submit_qty_json", "TEXT")
        add("stone_submit_period_days", "INTEGER")

        # ✅ MINA submit snapshot
        add("mina_submit_date", "TEXT")
        add("mina_submit_weight", "REAL")
        add("mina_submit_qty_json", "TEXT")
        add("mina_submit_period_days", "INTEGER")

        # NOTE:
        # Assign-time columns are ensured in core/stone_mina_assign.py / core/stone_mina_progress.py
        # We do NOT create wrong REAL columns anymore.


# -----------------------------
# Upsert into stone_mina_due
# -----------------------------
def insert_or_replace_sm_due(engine, payload: dict):
    ensure_stone_mina_due_table(engine)

    with engine.begin() as conn:
        conn.execute(text("""
            INSERT INTO stone_mina_due (
                lot_number, sub_lot_number,
                mala_type, thread_type, ladi,
                submit_date, received_qty_json,
                stone_status, mina_status,
                worker_mobile, worker_name,
                created_at
            ) VALUES (
                :lot_number, :sub_lot_number,
                :mala_type, :thread_type, :ladi,
                :submit_date, :received_qty_json,
                :stone_status, :mina_status,
                :worker_mobile, :worker_name,
                :created_at
            )
            ON CONFLICT(lot_number, sub_lot_number)
            DO UPDATE SET
                mala_type=excluded.mala_type,
                thread_type=excluded.thread_type,
                ladi=excluded.ladi,
                submit_date=excluded.submit_date,
                received_qty_json=excluded.received_qty_json,
                stone_status=excluded.stone_status,
                mina_status=excluded.mina_status,
                worker_mobile=excluded.worker_mobile,
                worker_name=excluded.worker_name,
                created_at=excluded.created_at
        """), payload)


def fetch_stone_mina_due(engine, limit: int = 200000):
    ensure_stone_mina_due_table(engine)

    with engine.connect() as conn:
        rows = conn.execute(text("""
            SELECT
                lot_number, sub_lot_number,
                mala_type, thread_type, ladi,
                submit_date, received_qty_json,
                stone_status, mina_status,
                worker_mobile, worker_name,
                created_at
            FROM stone_mina_due
            ORDER BY created_at DESC
            LIMIT :lim
        """), {"lim": int(limit)}).mappings().all()

    return [dict(r) for r in rows]


# -----------------------------
# helpers (used by UI submit)
# -----------------------------
def update_sm_due_status(engine, lot: str, sub: str, *, stone_status: str | None = None, mina_status: str | None = None):
    ensure_stone_mina_due_table(engine)
    sets = []
    params = {"lot": str(lot), "sub": str(sub)}
    if stone_status is not None:
        sets.append("stone_status=:ss")
        params["ss"] = str(stone_status).strip().upper()
    if mina_status is not None:
        sets.append("mina_status=:ms")
        params["ms"] = str(mina_status).strip().upper()
    if not sets:
        return

    with engine.begin() as conn:
        conn.execute(text(f"""
            UPDATE stone_mina_due
            SET {", ".join(sets)}
            WHERE lot_number=:lot AND sub_lot_number=:sub
        """), params)


def get_sm_due_status(engine, lot: str, sub: str) -> dict | None:
    ensure_stone_mina_due_table(engine)
    with engine.connect() as conn:
        r = conn.execute(text("""
            SELECT stone_status, mina_status
            FROM stone_mina_due
            WHERE lot_number=:lot AND sub_lot_number=:sub
            LIMIT 1
        """), {"lot": str(lot), "sub": str(sub)}).mappings().first()
    return dict(r) if r else None


def delete_sm_due_row(engine, lot: str, sub: str):
    ensure_stone_mina_due_table(engine)
    with engine.begin() as conn:
        conn.execute(text("""
            DELETE FROM stone_mina_due
            WHERE lot_number=:lot AND sub_lot_number=:sub
        """), {"lot": str(lot), "sub": str(sub)})
