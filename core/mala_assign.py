#core/mala_assign.py
from __future__ import annotations

import json
from sqlalchemy import text
from core.workers import normalize_mobile

# ✅ KARKHANA constant
KARKHANA_MOBILE = "7976767156"


def ensure_mala_making_table(engine):
    with engine.begin() as conn:
        conn.exec_driver_sql("""
        CREATE TABLE IF NOT EXISTS mala_making (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            lot_number TEXT NOT NULL,
            sub_lot_number TEXT NOT NULL,
            total_lots INTEGER,
            mala_type TEXT,
            thread_type TEXT,
            ladi INTEGER,
            given_on TEXT NOT NULL,
            worker_number TEXT NOT NULL,
            worker_name TEXT NOT NULL,
            lot_weight REAL,
            time_period_days INTEGER,
            size_wise_rate_json TEXT,
            created_at TEXT NOT NULL,
            UNIQUE(lot_number, sub_lot_number)
        );
        """)


def ensure_lots_master_mala_columns(engine):
    # SQLite safe add columns if missing
    with engine.begin() as conn:
        cols = conn.execute(text("PRAGMA table_info(lots_master)")).mappings().all()
        existing = {c["name"] for c in cols}

        def add_col(name: str, decl: str):
            if name not in existing:
                conn.exec_driver_sql(f"ALTER TABLE lots_master ADD COLUMN {name} {decl};")

        add_col("mala_given_date", "TEXT")
        add_col("mala_worker_name", "TEXT")
        add_col("mala_worker_mobile", "TEXT")
        add_col("mala_rate_json", "TEXT")
        add_col("mala_lot_weight", "REAL")
        add_col("mala_time_period", "INTEGER")


def lot_exists(engine, table: str, lot: str, sub: str) -> bool:
    with engine.connect() as conn:
        row = conn.execute(text(f"""
            SELECT 1 FROM {table}
            WHERE lot_number=:lot AND sub_lot_number=:sub
            LIMIT 1
        """), {"lot": lot, "sub": sub}).first()
    return bool(row)


def fetch_lots_master_row(engine, lot: str, sub: str) -> dict | None:
    with engine.connect() as conn:
        row = conn.execute(text("""
            SELECT lot_number, sub_lot_number, total_lots, mala_type, thread_type, ladi
            FROM lots_master
            WHERE lot_number=:lot AND sub_lot_number=:sub
        """), {"lot": lot, "sub": sub}).mappings().first()
    return dict(row) if row else None


def delete_from_raw_stock(engine, lot: str, sub: str):
    with engine.begin() as conn:
        conn.execute(text("""
            DELETE FROM raw_stock
            WHERE lot_number=:lot AND sub_lot_number=:sub
        """), {"lot": lot, "sub": sub})


def insert_into_mala_making(engine, payload: dict):
    with engine.begin() as conn:
        conn.execute(text("""
            INSERT INTO mala_making (
                lot_number, sub_lot_number, total_lots, mala_type, thread_type, ladi,
                given_on, worker_number, worker_name, lot_weight, time_period_days,
                size_wise_rate_json, created_at
            ) VALUES (
                :lot_number, :sub_lot_number, :total_lots, :mala_type, :thread_type, :ladi,
                :given_on, :worker_number, :worker_name, :lot_weight, :time_period_days,
                :size_wise_rate_json, :created_at
            );
        """), payload)


def update_lots_master_for_mala(engine, payload: dict):
    # stage + new columns
    with engine.begin() as conn:
        conn.execute(text("""
            UPDATE lots_master
            SET
                stage='MALA MAKING',
                mala_given_date=:mala_given_date,
                mala_worker_name=:mala_worker_name,
                mala_worker_mobile=:mala_worker_mobile,
                mala_rate_json=:mala_rate_json,
                mala_lot_weight=:mala_lot_weight,
                mala_time_period=:mala_time_period
            WHERE lot_number=:lot_number AND sub_lot_number=:sub_lot_number
        """), payload)


def assign_mala_work(
    engine,
    *,
    lot: str,
    sub: str,
    given_on: str,
    worker_mobile: str,
    worker_name: str,
    lot_weight: float | None,
    time_period_days: int,
    size_rate_dict: dict,
    created_at: str,
):
    # ensure schema
    ensure_lots_master_mala_columns(engine)
    ensure_mala_making_table(engine)

    worker_mobile = normalize_mobile(worker_mobile)

    missing = []
    if not lot_exists(engine, "lots_master", lot, sub):
        missing.append("lots_master")
    if not lot_exists(engine, "raw_stock", lot, sub):
        missing.append("raw_stock")
    if missing:
        raise ValueError(f"Lot/Sub not found in: {', '.join(missing)}")

    base = fetch_lots_master_row(engine, lot, sub)
    if not base:
        raise ValueError("Lot not found in lots_master.")

    # ===========================
    # ✅ KARKHANA FLOW (DIRECT UNDER PACKING)
    # ===========================
    if str(worker_mobile).strip() == KARKHANA_MOBILE:
        from core.under_packing import upsert_under_packing

        # qty source: lots_master.size_quantities_json (raw entry)
        qty_dict = {}
        try:
            with engine.connect() as conn:
                r = conn.execute(text("""
                    SELECT size_quantities_json
                    FROM lots_master
                    WHERE lot_number=:lot AND sub_lot_number=:sub
                    LIMIT 1
                """), {"lot": lot, "sub": sub}).mappings().first()
            if r and r.get("size_quantities_json"):
                q = json.loads(r["size_quantities_json"] or "{}")
                if isinstance(q, dict):
                    qty_dict = q
        except Exception:
            qty_dict = {}

        # 1) delete from raw_stock (same as normal assign)
        delete_from_raw_stock(engine, lot, sub)

        # 2) lots_master: keep assign snapshot, but stage -> UNDER PACKING
        with engine.begin() as conn:
            conn.execute(text("""
                UPDATE lots_master
                SET
                    stage='UNDER PACKING',
                    mala_given_date=:gd,
                    mala_worker_name=:wn,
                    mala_worker_mobile=:wm,
                    mala_rate_json=:rj,
                    mala_lot_weight=:w,
                    mala_time_period=:tp
                WHERE lot_number=:lot AND sub_lot_number=:sub
            """), {
                "gd": given_on,
                "wn": worker_name,
                "wm": worker_mobile,
                "rj": json.dumps(size_rate_dict) if isinstance(size_rate_dict, dict) else None,
                "w": float(lot_weight) if lot_weight is not None else None,
                "tp": int(time_period_days) if time_period_days is not None else None,
                "lot": lot,
                "sub": sub,
            })

        # 3) under_packing insert (submit_date = given_on)
        upsert_under_packing(engine, lot, sub, given_on, qty_dict)

        # NOTE: mala_making table me entry nahi dal rahe (direct under packing)
        return

    # ===========================
    # NORMAL FLOW (as-is)
    # ===========================
    lm_payload = {
        "lot_number": lot,
        "sub_lot_number": sub,
        "mala_given_date": given_on,
        "mala_worker_name": worker_name,
        "mala_worker_mobile": worker_mobile,
        "mala_rate_json": json.dumps(size_rate_dict),
        "mala_lot_weight": float(lot_weight) if lot_weight is not None else None,
        "mala_time_period": int(time_period_days),
    }

    mm_payload = {
        "lot_number": lot,
        "sub_lot_number": sub,
        "total_lots": base.get("total_lots"),
        "mala_type": base.get("mala_type"),
        "thread_type": base.get("thread_type"),
        "ladi": base.get("ladi"),
        "given_on": given_on,
        "worker_number": worker_mobile,
        "worker_name": worker_name,
        "lot_weight": float(lot_weight) if lot_weight is not None else None,
        "time_period_days": int(time_period_days),
        "size_wise_rate_json": json.dumps(size_rate_dict),
        "created_at": created_at,
    }

    update_lots_master_for_mala(engine, lm_payload)
    delete_from_raw_stock(engine, lot, sub)
    insert_into_mala_making(engine, mm_payload)