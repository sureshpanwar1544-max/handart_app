# core/db.py
from __future__ import annotations

import os
import uuid
import json
from datetime import datetime
from sqlalchemy import create_engine, text

# =========================================================
# Paths + engine
# =========================================================
def get_paths(app_dir: str):
    data_dir = os.path.join(app_dir, "data")
    photo_dir = os.path.join(data_dir, "photos")
    backup_dir = os.path.join(data_dir, "backups")
    db_path = os.path.join(data_dir, "app.db")

    os.makedirs(data_dir, exist_ok=True)
    os.makedirs(photo_dir, exist_ok=True)
    os.makedirs(backup_dir, exist_ok=True)

    return data_dir, photo_dir, backup_dir, db_path


def make_engine(db_path: str):
    return create_engine(f"sqlite:///{db_path}", future=True)


# =========================================================
# Schema helpers
# =========================================================
def _col_exists(conn, table: str, col: str) -> bool:
    cols = conn.execute(text(f"PRAGMA table_info({table})")).mappings().all()
    return any(c["name"] == col for c in cols)


def _add_col_if_missing(conn, table: str, coldef: str):
    col = coldef.split()[0].strip()
    if not _col_exists(conn, table, col):
        conn.execute(text(f"ALTER TABLE {table} ADD COLUMN {coldef}"))


def ensure_lots_master_extended_columns(engine):
    """
    Ensures Lots Master has:
    - stone/mina assign snapshot columns
    - stone/mina submit snapshot columns
    - sm_due_stone/sm_due_mina status columns
    - ✅ expected + actual labour columns
    """
    with engine.begin() as conn:

        # status columns
        _add_col_if_missing(conn, "lots_master", "sm_due_stone TEXT")
        _add_col_if_missing(conn, "lots_master", "sm_due_mina TEXT")

        # ---- stone submit snapshot
        _add_col_if_missing(conn, "lots_master", "stone_submit_date TEXT")
        _add_col_if_missing(conn, "lots_master", "stone_submit_weight TEXT")
        _add_col_if_missing(conn, "lots_master", "stone_submit_qty_json TEXT")
        _add_col_if_missing(conn, "lots_master", "stone_submit_period_days INTEGER")

        # ---- mina submit snapshot
        _add_col_if_missing(conn, "lots_master", "mina_submit_date TEXT")
        _add_col_if_missing(conn, "lots_master", "mina_submit_weight TEXT")
        _add_col_if_missing(conn, "lots_master", "mina_submit_qty_json TEXT")
        _add_col_if_missing(conn, "lots_master", "mina_submit_period_days INTEGER")

        # ---- READY STOCK
        _add_col_if_missing(conn, "lots_master", "ready_stock_date TEXT")
        _add_col_if_missing(conn, "lots_master", "ready_stock_number TEXT")
        _add_col_if_missing(conn, "lots_master", "ready_stock_final_qty_json TEXT")
        _add_col_if_missing(conn, "lots_master", "ready_stock_rate_json TEXT")

        # ✅ NEW: EXPECTED LABOUR
        _add_col_if_missing(conn, "lots_master", "mala_expected_labour REAL DEFAULT 0")
        _add_col_if_missing(conn, "lots_master", "stone_expected_labour REAL DEFAULT 0")
        _add_col_if_missing(conn, "lots_master", "mina_expected_labour REAL DEFAULT 0")

        # ✅ NEW: ACTUAL LABOUR
        _add_col_if_missing(conn, "lots_master", "mala_labour REAL DEFAULT 0")
        _add_col_if_missing(conn, "lots_master", "stone_labour REAL DEFAULT 0")
        _add_col_if_missing(conn, "lots_master", "mina_labour REAL DEFAULT 0")

        # ✅ NEW: TOTAL LABOUR
        _add_col_if_missing(conn, "lots_master", "total_labour REAL DEFAULT 0")

        # safety: null → 0
        conn.execute(text("""
            UPDATE lots_master
            SET
                mala_expected_labour = COALESCE(mala_expected_labour,0),
                stone_expected_labour = COALESCE(stone_expected_labour,0),
                mina_expected_labour = COALESCE(mina_expected_labour,0),
                mala_labour = COALESCE(mala_labour,0),
                stone_labour = COALESCE(stone_labour,0),
                mina_labour = COALESCE(mina_labour,0),
                total_labour = COALESCE(total_labour,0)
        """))

def ensure_ready_photo_column(engine):
    with engine.begin() as conn:
        cols = conn.execute(text("PRAGMA table_info(raw_stock)")).mappings().all()
        names = {c["name"] for c in cols}
        if "ready_photo_path" not in names:
            conn.exec_driver_sql("ALTER TABLE raw_stock ADD COLUMN ready_photo_path TEXT;")

            
# =========================================================
# DB init
# =========================================================
def init_db(engine):
    with engine.begin() as conn:
        # ---------------- lots_master ----------------
        conn.exec_driver_sql(
            """
        CREATE TABLE IF NOT EXISTS lots_master (
            id INTEGER PRIMARY KEY AUTOINCREMENT,

            lot_number TEXT NOT NULL,
            sub_lot_number TEXT NOT NULL,

            total_lots INTEGER,
            stock_date TEXT NOT NULL,

            sample_photo_path TEXT,

            mala_type TEXT NOT NULL,
            thread_type TEXT NOT NULL,
            ladi INTEGER,

            size_label TEXT,
            size_quantities_json TEXT,
            description TEXT,

            stage TEXT NOT NULL DEFAULT 'RAW',
            created_at TEXT NOT NULL,

            UNIQUE(lot_number, sub_lot_number)
        );
        """
        )

        # ---------------- raw_stock ----------------
        conn.exec_driver_sql(
            """
        CREATE TABLE IF NOT EXISTS raw_stock (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            lot_number TEXT NOT NULL,
            sub_lot_number TEXT NOT NULL,
            added_at TEXT NOT NULL,
            UNIQUE(lot_number, sub_lot_number)
        );
        """
        )

    # ---- ensure other schemas (SAFE)
    from core.workers import create_workers_table
    from core.mala_assign import ensure_mala_making_table, ensure_lots_master_mala_columns
    from core.worker_history import ensure_worker_history_table
    from core.stone_mina_due import (
        ensure_stone_mina_due_table,
        ensure_lots_master_submit_columns,
    )

    # ✅ stone/mina progress + lots_master columns (ONLY THIS MODULE)
    from core.stone_mina_progress import (
        ensure_stone_in_progress_table,
        ensure_mina_in_progress_table,
        ensure_lots_master_stone_mina_assign_columns,
    )

    from core.ready_stock import ensure_ready_stock_table
    from core.voucher import ensure_vouchers_table

    
    create_workers_table(engine)
    ensure_mala_making_table(engine)
    ensure_lots_master_mala_columns(engine)
    ensure_worker_history_table(engine)

    ensure_stone_mina_due_table(engine)
    ensure_lots_master_submit_columns(engine)

    ensure_stone_in_progress_table(engine)
    ensure_mina_in_progress_table(engine)
    ensure_lots_master_stone_mina_assign_columns(engine)

    # ✅ EXTRA: ensure submit snapshots + status columns exist
    ensure_lots_master_extended_columns(engine)
    ensure_ready_stock_table(engine)
    ensure_vouchers_table(engine)

# =========================================================
# Photos
# =========================================================
def save_photo(uploaded_file, photo_dir: str, lot_number: str, sub_lot_number: str) -> str | None:
    if uploaded_file is None:
        return None

    ext = os.path.splitext(uploaded_file.name)[1].lower()
    if ext not in [".jpg", ".jpeg", ".png", ".webp"]:
        ext = ".jpg"

    fname = (
        f"{lot_number}_{sub_lot_number}_"
        f"{datetime.now().strftime('%Y%m%d_%H%M%S')}_"
        f"{uuid.uuid4().hex[:6]}{ext}"
    )
    fpath = os.path.join(photo_dir, fname)

    with open(fpath, "wb") as f:
        f.write(uploaded_file.getbuffer())

    return fpath


# =========================================================
# INSERT / UPDATE
# =========================================================
def insert_raw_lot(engine, payload: dict):
    with engine.begin() as conn:
        conn.execute(
            text(
                """
            INSERT INTO lots_master (
                lot_number, sub_lot_number, total_lots, stock_date,
                sample_photo_path, mala_type, thread_type, ladi,
                size_label, size_quantities_json, description,
                stage, created_at
            ) VALUES (
                :lot_number, :sub_lot_number, :total_lots, :stock_date,
                :sample_photo_path, :mala_type, :thread_type, :ladi,
                :size_label, :size_quantities_json, :description,
                'RAW', :created_at
            );
        """
            ),
            payload,
        )

        conn.execute(
            text(
                """
            INSERT INTO raw_stock (lot_number, sub_lot_number, added_at)
            VALUES (:lot_number, :sub_lot_number, :created_at);
        """
            ),
            payload,
        )


def update_existing_lot(engine, payload: dict):
    with engine.begin() as conn:
        conn.execute(
            text(
                """
            UPDATE lots_master
            SET
                total_lots=:total_lots,
                stock_date=:stock_date,
                sample_photo_path=COALESCE(:sample_photo_path, sample_photo_path),
                mala_type=:mala_type,
                thread_type=:thread_type,
                ladi=:ladi,
                size_label=:size_label,
                size_quantities_json=:size_quantities_json,
                description=:description,
                stage='RAW',
                created_at=:created_at
            WHERE lot_number=:lot_number
            AND sub_lot_number=:sub_lot_number;
        """
            ),
            payload,
        )

        conn.execute(
            text(
                """
            INSERT INTO raw_stock (lot_number, sub_lot_number, added_at)
            VALUES (:lot_number, :sub_lot_number, :created_at)
            ON CONFLICT(lot_number, sub_lot_number)
            DO UPDATE SET added_at=excluded.added_at;
        """
            ),
            payload,
        )


# =========================================================
# FETCH helpers
# =========================================================
def fetch_lot_detail(engine, lot_number: str, sub_lot_number: str):
    with engine.connect() as conn:
        row = conn.execute(
            text(
                """
            SELECT *
            FROM lots_master
            WHERE lot_number=:lot
              AND sub_lot_number=:sub
        """
            ),
            {"lot": lot_number, "sub": sub_lot_number},
        ).mappings().first()
    return dict(row) if row else None


def fetch_raw_stock(engine, limit=10000):
    with engine.connect() as conn:
        rows = conn.execute(
            text(
                """
            SELECT
                r.lot_number,
                r.sub_lot_number,
                lm.total_lots,
                lm.stock_date,
                lm.mala_type,
                lm.thread_type,
                lm.ladi,
                lm.sample_photo_path,
                r.added_at
            FROM raw_stock r
            JOIN lots_master lm
              ON lm.lot_number=r.lot_number
             AND lm.sub_lot_number=r.sub_lot_number
            ORDER BY r.added_at DESC
            LIMIT :lim
        """
            ),
            {"lim": limit},
        ).mappings().all()
    return [dict(r) for r in rows]


# =========================================================
# ✅ REQUIRED BY UI
# =========================================================
def fetch_mala_making(engine, limit: int = 500000):
    with engine.connect() as conn:
        rows = conn.execute(
            text(
                """
            SELECT
                lot_number,
                sub_lot_number,
                total_lots,
                mala_type,
                thread_type,
                ladi,
                given_on,
                worker_number,
                worker_name,
                lot_weight,
                time_period_days,
                size_wise_rate_json,
                created_at
            FROM mala_making
            ORDER BY created_at DESC
            LIMIT :lim
        """
            ),
            {"lim": limit},
        ).mappings().all()
    return [dict(r) for r in rows]


def fetch_lots_master(engine, limit=20000):
    with engine.connect() as conn:
        cols = conn.execute(text("PRAGMA table_info(lots_master)")).mappings().all()
        names = {c["name"] for c in cols}

        base_cols = [
            "lot_number",
            "sub_lot_number",
            "total_lots",
            "stock_date",
            "sample_photo_path",
            "mala_type",
            "thread_type",
            "ladi",
            "size_label",
            "size_quantities_json",
            "description",
            "stage",
            "created_at",
        ]

        extra_cols = [
            # ---- mala assign
            "mala_given_date",
            "mala_worker_name",
            "mala_worker_mobile",
            "mala_rate_json",
            "mala_lot_weight",
            "mala_time_period",
            "mala_expected_labour",
            "mala_labour",

            # ---- mala submit + sm due
            "mala_submit_date",
            "mala_submit_weight",
            "mala_submit_qty_json",
            "mala_submit_period_days",
            "sm_due_stone",
            "sm_due_mina",

            # ---- stone assign snapshot
            "stone_given_date",
            "stone_worker_name",
            "stone_worker_mobile",
            "stone_lot_weight",
            "stone_time_period",
            "stone_size_qty_json",
            "stone_per_piece_json",
            "stone_rate",
            "stone_expected_labour",
            "stone_labour",

            # ---- mina assign snapshot
            "mina_given_date",
            "mina_worker_name",
            "mina_worker_mobile",
            "mina_lot_weight",
            "mina_time_period",
            "mina_size_qty_json",
            "mina_holes_per_piece_json",
            "mina_rate",
            "mina_expected_labour",
            "mina_labour",

            # ✅ NEW: stone submit snapshot
            "stone_submit_date",
            "stone_submit_weight",
            "stone_submit_qty_json",
            "stone_submit_period_days",

            # ✅ NEW: mina submit snapshot
            "mina_submit_date",
            "mina_submit_weight",
            "mina_submit_qty_json",
            "mina_submit_period_days",
            
                        # ✅ READY STOCK snapshot
            "ready_stock_date",
            "ready_stock_number",
            "ready_stock_final_qty_json",
            "ready_stock_rate_json",
            
            
            "total_labour"  ,


        ]

        for c in extra_cols:
            if c in names:
                base_cols.append(c)

        q = f"""
            SELECT {", ".join(base_cols)}
            FROM lots_master
            ORDER BY created_at DESC
            LIMIT :lim
        """
        rows = conn.execute(text(q), {"lim": limit}).mappings().all()

    data = [dict(r) for r in rows]
    for r in data:
        for c in extra_cols:
            r.setdefault(c, "")

    return data


# =========================================================
# ✅ Assign time snapshot push (LOTS MASTER)
# =========================================================
def update_lots_master_stone_mina_snapshot(
    engine,
    lot: str,
    sub: str,
    *,
    stone_size_qty: dict | None = None,
    stone_per_piece: dict | None = None,
    mina_size_qty: dict | None = None,
    mina_holes_per_piece: dict | None = None,
):
    sets = []
    params = {"lot": str(lot), "sub": str(sub)}

    if stone_size_qty is not None:
        sets.append("stone_size_qty_json=:ssq")
        params["ssq"] = json.dumps(stone_size_qty)

    if stone_per_piece is not None:
        sets.append("stone_per_piece_json=:spp")
        params["spp"] = json.dumps(stone_per_piece)

    if mina_size_qty is not None:
        sets.append("mina_size_qty_json=:msq")
        params["msq"] = json.dumps(mina_size_qty)

    if mina_holes_per_piece is not None:
        sets.append("mina_holes_per_piece_json=:mhp")
        params["mhp"] = json.dumps(mina_holes_per_piece)

    if not sets:
        return

    with engine.begin() as conn:
        conn.execute(
            text(
                f"""
            UPDATE lots_master
            SET {", ".join(sets)}
            WHERE lot_number=:lot AND sub_lot_number=:sub
        """
            ),
            params,
        )
