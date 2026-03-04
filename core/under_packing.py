# core/under_packing.py
from __future__ import annotations

import json
from datetime import datetime
from sqlalchemy import text


def ensure_under_packing_table(engine):
    with engine.begin() as conn:
        conn.exec_driver_sql("""
        CREATE TABLE IF NOT EXISTS under_packing (
            id INTEGER PRIMARY KEY AUTOINCREMENT,

            lot_number TEXT NOT NULL,
            sub_lot_number TEXT NOT NULL,

            submit_date TEXT,           -- YYYY-MM-DD (final submit date)
            final_qty_json TEXT,        -- json (final qty)

            created_at TEXT NOT NULL,

            UNIQUE(lot_number, sub_lot_number)
        );
        """)


def upsert_under_packing(engine, lot: str, sub: str, submit_date: str, qty_dict: dict):
    ensure_under_packing_table(engine)

    payload = {
        "lot": str(lot),
        "sub": str(sub),
        "sd": submit_date,
        "qty": json.dumps(qty_dict) if isinstance(qty_dict, dict) else None,
        "ca": datetime.now().isoformat(timespec="seconds"),
    }

    with engine.begin() as conn:
        conn.execute(text("""
            INSERT INTO under_packing (
                lot_number, sub_lot_number,
                submit_date, final_qty_json,
                created_at
            ) VALUES (
                :lot, :sub,
                :sd, :qty,
                :ca
            )
            ON CONFLICT(lot_number, sub_lot_number)
            DO UPDATE SET
                submit_date=excluded.submit_date,
                final_qty_json=excluded.final_qty_json,
                created_at=excluded.created_at
        """), payload)


def fetch_under_packing(engine, limit: int = 200000):
    ensure_under_packing_table(engine)

    with engine.connect() as conn:
        rows = conn.execute(text("""
            SELECT
                lot_number, sub_lot_number,
                submit_date, final_qty_json,
                created_at
            FROM under_packing
            ORDER BY created_at DESC
            LIMIT :lim
        """), {"lim": int(limit)}).mappings().all()

    return [dict(r) for r in rows]
