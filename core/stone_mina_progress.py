# core/stone_mina_progress.py
from __future__ import annotations

import json
from datetime import datetime
from sqlalchemy import text

from core.workers import normalize_mobile


# ---------------------------------------------------------
# Ensure tables: stone_in_progress / mina_in_progress
# ---------------------------------------------------------
def ensure_stone_in_progress_table(engine):
    with engine.begin() as conn:
        conn.exec_driver_sql("""
        CREATE TABLE IF NOT EXISTS stone_in_progress (
            id INTEGER PRIMARY KEY AUTOINCREMENT,

            lot_number TEXT NOT NULL,
            sub_lot_number TEXT NOT NULL,

            worker_mobile TEXT NOT NULL,
            worker_name TEXT NOT NULL,

            given_date TEXT NOT NULL,            -- YYYY-MM-DD
            time_period_days INTEGER,

            lot_weight REAL,

            stone_size_qty_json TEXT,            -- {size: qty}
            stone_per_piece_json TEXT,           -- {size: stones_per_piece}
            stone_rate REAL,                     -- rate per stone

            created_at TEXT NOT NULL,

            UNIQUE(lot_number, sub_lot_number)
        );
        """)

        cols = conn.execute(text("PRAGMA table_info(stone_in_progress)")).mappings().all()
        existing = {c["name"] for c in cols}

        def add(name: str, decl: str):
            if name not in existing:
                conn.exec_driver_sql(f"ALTER TABLE stone_in_progress ADD COLUMN {name} {decl};")

        add("time_period_days", "INTEGER")
        add("lot_weight", "REAL")
        add("stone_size_qty_json", "TEXT")
        add("stone_per_piece_json", "TEXT")
        add("stone_rate", "REAL")


def ensure_mina_in_progress_table(engine):
    with engine.begin() as conn:
        conn.exec_driver_sql("""
        CREATE TABLE IF NOT EXISTS mina_in_progress (
            id INTEGER PRIMARY KEY AUTOINCREMENT,

            lot_number TEXT NOT NULL,
            sub_lot_number TEXT NOT NULL,

            worker_mobile TEXT NOT NULL,
            worker_name TEXT NOT NULL,

            given_date TEXT NOT NULL,            -- YYYY-MM-DD
            time_period_days INTEGER,

            lot_weight REAL,

            mina_size_qty_json TEXT,             -- {size: qty}
            mina_holes_per_piece_json TEXT,      -- {size: holes_per_piece}
            mina_rate REAL,                      -- mina rate

            created_at TEXT NOT NULL,

            UNIQUE(lot_number, sub_lot_number)
        );
        """)

        cols = conn.execute(text("PRAGMA table_info(mina_in_progress)")).mappings().all()
        existing = {c["name"] for c in cols}

        def add(name: str, decl: str):
            if name not in existing:
                conn.exec_driver_sql(f"ALTER TABLE mina_in_progress ADD COLUMN {name} {decl};")

        add("time_period_days", "INTEGER")
        add("lot_weight", "REAL")
        add("mina_size_qty_json", "TEXT")
        add("mina_holes_per_piece_json", "TEXT")
        add("mina_rate", "REAL")


# ---------------------------------------------------------
# lots_master: columns for assign snapshots (safe)
# ---------------------------------------------------------
def ensure_lots_master_stone_mina_assign_columns(engine):
    with engine.begin() as conn:
        cols = conn.execute(text("PRAGMA table_info(lots_master)")).mappings().all()
        existing = {c["name"] for c in cols}

        def add(name: str, decl: str):
            if name not in existing:
                conn.exec_driver_sql(f"ALTER TABLE lots_master ADD COLUMN {name} {decl};")

        # STONE
        add("stone_given_date", "TEXT")
        add("stone_worker_name", "TEXT")
        add("stone_worker_mobile", "TEXT")
        add("stone_lot_weight", "REAL")
        add("stone_time_period", "INTEGER")
        add("stone_size_qty_json", "TEXT")          # prefix ✅
        add("stone_per_piece_json", "TEXT")         # prefix ✅
        add("stone_rate", "REAL")

        # MINA
        add("mina_given_date", "TEXT")
        add("mina_worker_name", "TEXT")
        add("mina_worker_mobile", "TEXT")
        add("mina_lot_weight", "REAL")
        add("mina_time_period", "INTEGER")
        add("mina_size_qty_json", "TEXT")           # prefix ✅
        add("mina_holes_per_piece_json", "TEXT")    # prefix ✅
        add("mina_rate", "REAL")


# ---------------------------------------------------------
# Fetch pages
# ---------------------------------------------------------
def fetch_stone_in_progress(engine, limit: int = 200000):
    ensure_stone_in_progress_table(engine)
    with engine.connect() as conn:
        rows = conn.execute(text("""
            SELECT
                lot_number, sub_lot_number,
                worker_name, worker_mobile,
                given_date, time_period_days,
                lot_weight,
                stone_size_qty_json,
                stone_per_piece_json,
                stone_rate,
                created_at
            FROM stone_in_progress
            ORDER BY created_at DESC
            LIMIT :lim
        """), {"lim": int(limit)}).mappings().all()
    return [dict(r) for r in rows]


def fetch_mina_in_progress(engine, limit: int = 200000):
    ensure_mina_in_progress_table(engine)
    with engine.connect() as conn:
        rows = conn.execute(text("""
            SELECT
                lot_number, sub_lot_number,
                worker_name, worker_mobile,
                given_date, time_period_days,
                lot_weight,
                mina_size_qty_json,
                mina_holes_per_piece_json,
                mina_rate,
                created_at
            FROM mina_in_progress
            ORDER BY created_at DESC
            LIMIT :lim
        """), {"lim": int(limit)}).mappings().all()
    return [dict(r) for r in rows]

# ---------------------------------------------------------
# Delete helpers (USED AT SUBMIT TIME)
# ---------------------------------------------------------
def delete_stone_in_progress(engine, lot: str, sub: str):
    with engine.begin() as conn:
        conn.execute(
            text("""
                DELETE FROM stone_in_progress
                WHERE lot_number = :lot
                  AND sub_lot_number = :sub
            """),
            {"lot": str(lot), "sub": str(sub)},
        )


def delete_mina_in_progress(engine, lot: str, sub: str):
    with engine.begin() as conn:
        conn.execute(
            text("""
                DELETE FROM mina_in_progress
                WHERE lot_number = :lot
                  AND sub_lot_number = :sub
            """),
            {"lot": str(lot), "sub": str(sub)},
        )
