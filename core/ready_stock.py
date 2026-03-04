# core/ready_stock.py
from __future__ import annotations

import json
from sqlalchemy import text


def ensure_ready_stock_table(engine):
    with engine.begin() as conn:
        conn.exec_driver_sql("""
        CREATE TABLE IF NOT EXISTS ready_stock (
            id INTEGER PRIMARY KEY AUTOINCREMENT,

            lot_number TEXT NOT NULL,
            sub_lot_number TEXT NOT NULL,

            stock_number TEXT,
            ready_date TEXT,                 -- YYYY-MM-DD

            final_qty_json TEXT,             -- json dict
            size_wise_rate_json TEXT,        -- json dict

            UNIQUE(lot_number, sub_lot_number)
        );
        """)

        # SAFE ALTER (old DB safety)
        cols = conn.execute(text("PRAGMA table_info(ready_stock)")).mappings().all()
        existing = {c["name"] for c in cols}

        def add(name: str, decl: str):
            if name not in existing:
                conn.exec_driver_sql(f"ALTER TABLE ready_stock ADD COLUMN {name} {decl};")

        add("stock_number", "TEXT")
        add("ready_date", "TEXT")
        add("final_qty_json", "TEXT")
        add("size_wise_rate_json", "TEXT")


def fetch_ready_stock(engine, limit: int = 200000):
    ensure_ready_stock_table(engine)
    with engine.connect() as conn:
        rows = conn.execute(text("""
            SELECT
                lot_number, sub_lot_number,
                stock_number, ready_date,
                final_qty_json, size_wise_rate_json
            FROM ready_stock
            ORDER BY id DESC
            LIMIT :lim
        """), {"lim": int(limit)}).mappings().all()
    return [dict(r) for r in rows]


def upsert_ready_stock(engine, payload: dict):
    """
    payload keys:
      lot_number, sub_lot_number, stock_number, ready_date, final_qty_json
    """
    ensure_ready_stock_table(engine)
    with engine.begin() as conn:
        conn.execute(text("""
            INSERT INTO ready_stock (
                lot_number, sub_lot_number,
                stock_number, ready_date,
                final_qty_json
            ) VALUES (
                :lot_number, :sub_lot_number,
                :stock_number, :ready_date,
                :final_qty_json
            )
            ON CONFLICT(lot_number, sub_lot_number)
            DO UPDATE SET
                stock_number=excluded.stock_number,
                ready_date=excluded.ready_date,
                final_qty_json=excluded.final_qty_json
        """), payload)


def update_ready_stock_rate(engine, lot: str, sub: str, rate_dict: dict):
    ensure_ready_stock_table(engine)
    with engine.begin() as conn:
        conn.execute(text("""
            UPDATE ready_stock
            SET size_wise_rate_json=:rj
            WHERE lot_number=:lot AND sub_lot_number=:sub
        """), {
            "rj": json.dumps(rate_dict) if isinstance(rate_dict, dict) else None,
            "lot": str(lot),
            "sub": str(sub),
        })
