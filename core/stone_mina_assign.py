# core/stone_mina_assign.py
from __future__ import annotations

import json
from datetime import datetime
from sqlalchemy import text

from core.workers import normalize_mobile

# ✅ KARKHANA constant
KARKHANA_MOBILE = "7976767156"


# =========================================================
# Tables: stone_in_progress / mina_in_progress
# =========================================================
def ensure_stone_in_progress_table(engine):
    with engine.begin() as conn:
        conn.exec_driver_sql("""
        CREATE TABLE IF NOT EXISTS stone_in_progress (
            id INTEGER PRIMARY KEY AUTOINCREMENT,

            lot_number TEXT NOT NULL,
            sub_lot_number TEXT NOT NULL,

            worker_mobile TEXT NOT NULL,
            worker_name TEXT NOT NULL,

            lot_weight REAL,
            stone_size_qty_json TEXT,              -- size-wise qty (manual)

            -- legacy (old name)
            stone_stones_per_piece_json TEXT,      -- size-wise stones per piece (legacy)
            stone_rate REAL,                       -- rate per stone

            given_date TEXT NOT NULL,              -- YYYY-MM-DD
            time_period_days INTEGER,
            created_at TEXT NOT NULL,

            UNIQUE(lot_number, sub_lot_number)
        );
        """)

        # ✅ SAFE ALTER: add the STANDARD column name used everywhere in UI/progress
        cols = conn.execute(text("PRAGMA table_info(stone_in_progress)")).mappings().all()
        existing = {c["name"] for c in cols}

        def add(name: str, decl: str):
            if name not in existing:
                conn.exec_driver_sql(f"ALTER TABLE stone_in_progress ADD COLUMN {name} {decl};")

        add("stone_per_piece_json", "TEXT")  # ✅ standard name
        add("stone_size_qty_json", "TEXT")
        add("stone_rate", "REAL")
        add("time_period_days", "INTEGER")
        add("lot_weight", "REAL")


def ensure_mina_in_progress_table(engine):
    with engine.begin() as conn:
        conn.exec_driver_sql("""
        CREATE TABLE IF NOT EXISTS mina_in_progress (
            id INTEGER PRIMARY KEY AUTOINCREMENT,

            lot_number TEXT NOT NULL,
            sub_lot_number TEXT NOT NULL,

            worker_mobile TEXT NOT NULL,
            worker_name TEXT NOT NULL,

            lot_weight REAL,
            mina_size_qty_json TEXT,               -- size-wise qty (manual)
            mina_holes_per_piece_json TEXT,        -- size-wise holes per piece
            mina_rate REAL,                        -- mina rate

            given_date TEXT NOT NULL,              -- YYYY-MM-DD
            time_period_days INTEGER,
            created_at TEXT NOT NULL,

            UNIQUE(lot_number, sub_lot_number)
        );
        """)


# =========================================================
# lots_master: STONE/MINA columns (SAFE ALTER)
# =========================================================
def ensure_lots_master_stone_mina_columns(engine):
    with engine.begin() as conn:
        cols = conn.execute(text("PRAGMA table_info(lots_master)")).mappings().all()
        existing = {c["name"] for c in cols}

        def add(name: str, decl: str):
            if name not in existing:
                conn.exec_driver_sql(f"ALTER TABLE lots_master ADD COLUMN {name} {decl};")

        # ---- STONE assign snapshot
        add("stone_given_date", "TEXT")
        add("stone_worker_name", "TEXT")
        add("stone_worker_mobile", "TEXT")
        add("stone_lot_weight", "REAL")
        add("stone_time_period", "INTEGER")
        add("stone_size_qty_json", "TEXT")

        # ✅ standard + legacy both
        add("stone_per_piece_json", "TEXT")             # ✅ standard
        add("stone_stones_per_piece_json", "TEXT")      # legacy (keep)

        add("stone_rate", "REAL")

        # ---- MINA assign snapshot
        add("mina_given_date", "TEXT")
        add("mina_worker_name", "TEXT")
        add("mina_worker_mobile", "TEXT")
        add("mina_lot_weight", "REAL")
        add("mina_time_period", "INTEGER")
        add("mina_size_qty_json", "TEXT")
        add("mina_holes_per_piece_json", "TEXT")
        add("mina_rate", "REAL")


# =========================================================
# Helpers
# =========================================================
def _fetch_lot_stage(engine, lot: str, sub: str) -> str:
    with engine.connect() as conn:
        r = conn.execute(text("""
            SELECT stage
            FROM lots_master
            WHERE lot_number=:lot AND sub_lot_number=:sub
            LIMIT 1
        """), {"lot": lot, "sub": sub}).mappings().first()
    return (r.get("stage") if r else "") or ""


def _fetch_sm_due_row(engine, lot: str, sub: str) -> dict | None:
    with engine.connect() as conn:
        r = conn.execute(text("""
            SELECT
                lot_number, sub_lot_number,
                mala_type, thread_type, ladi,
                submit_date, received_qty_json,
                stone_status, mina_status
            FROM stone_mina_due
            WHERE lot_number=:lot AND sub_lot_number=:sub
            LIMIT 1
        """), {"lot": lot, "sub": sub}).mappings().first()
    return dict(r) if r else None


def _require_due_for_type(sm_row: dict, work_type: str):
    wt = (work_type or "").strip().upper()
    if wt == "STONE":
        if (sm_row.get("stone_status") or "").strip().upper() != "DUE":
            raise ValueError("❌ Stone status DUE nahi hai (stone_mina_due).")
    elif wt == "MINA":
        if (sm_row.get("mina_status") or "").strip().upper() != "DUE":
            raise ValueError("❌ Mina status DUE nahi hai (stone_mina_due).")
    else:
        raise ValueError("Invalid work type for due check.")


def _safe_json_dict(s):
    try:
        d = json.loads(s or "{}")
        return d if isinstance(d, dict) else {}
    except Exception:
        return {}


# =========================================================
# ASSIGN: STONE
# =========================================================
def assign_stone_work(
    engine,
    *,
    lot: str,
    sub: str,
    worker_mobile: str,
    worker_name: str,
    lot_weight: float | None,
    given_date: str,  # YYYY-MM-DD
    time_period_days: int | None,
    stone_size_qty: dict,              # {"1": qty, ...}
    stone_stones_per_piece: dict,      # {"1": spp, ...}
    stone_rate: float,
):
    ensure_lots_master_stone_mina_columns(engine)
    ensure_stone_in_progress_table(engine)

    lot = str(lot).strip()
    sub = str(sub).strip()
    wm = normalize_mobile(worker_mobile)

    # ---- Stage check
    stage = _fetch_lot_stage(engine, lot, sub).strip().upper()
    if stage != "S-M DUE":
        raise ValueError(f"⚠️ Lot abhi '{stage or '—'}' stage me hai. STONE/MINA assign sirf 'S-M DUE' pe hoga.")

    # ---- Due row check
    sm = _fetch_sm_due_row(engine, lot, sub)
    if not sm:
        raise ValueError("❌ stone_mina_due me ye Lot/Sub nahi mila.")
    _require_due_for_type(sm, "STONE")

    # ===========================
    # ✅ KARKHANA FLOW: DIRECT UNDER PACKING (NO PROGRESS ENTRY)
    # ===========================
    if wm == KARKHANA_MOBILE:
        from core.under_packing import upsert_under_packing

        qty_dict = _safe_json_dict(sm.get("received_qty_json") or "")

        # 1) under_packing insert (submit_date = given_date)
        upsert_under_packing(engine, lot, sub, given_date, qty_dict)

        # 2) update stone_mina_due statuses -> IN_PROGRESS (only if not DONE)
        with engine.begin() as conn:
            conn.execute(text("""
                UPDATE stone_mina_due
                SET
                    stone_status=CASE
                        WHEN UPPER(COALESCE(stone_status,''))='DONE' THEN stone_status
                        ELSE 'IN_PROGRESS'
                    END,
                    mina_status=CASE
                        WHEN UPPER(COALESCE(mina_status,''))='DONE' THEN mina_status
                        WHEN UPPER(COALESCE(mina_status,'')) IN ('DUE','NT','IN_PROGRESS') THEN 'IN_PROGRESS'
                        ELSE mina_status
                    END
                WHERE lot_number=:lot AND sub_lot_number=:sub
            """), {"lot": lot, "sub": sub})

            # 3) lots_master stage -> UNDER PACKING, and mark due snapshots IN_PROGRESS (only if not DONE)
            conn.execute(text("""
                UPDATE lots_master
                SET
                    stage='UNDER PACKING',
                    sm_due_stone=CASE
                        WHEN UPPER(COALESCE(sm_due_stone,''))='DONE' THEN sm_due_stone
                        ELSE 'IN_PROGRESS'
                    END,
                    sm_due_mina=CASE
                        WHEN UPPER(COALESCE(sm_due_mina,''))='DONE' THEN sm_due_mina
                        WHEN UPPER(COALESCE(sm_due_mina,'')) IN ('DUE','NT','IN_PROGRESS','') THEN 'IN_PROGRESS'
                        ELSE sm_due_mina
                    END
                WHERE lot_number=:lot AND sub_lot_number=:sub
            """), {"lot": lot, "sub": sub})

        return

    # ===========================
    # NORMAL FLOW (as-is)
    # ===========================
    created_at = datetime.now().isoformat(timespec="seconds")
    qty_json = json.dumps(stone_size_qty)
    spp_json = json.dumps(stone_stones_per_piece)

    with engine.begin() as conn:
        # 1) Insert stone_in_progress (write BOTH legacy + standard columns)
        conn.execute(text("""
            INSERT INTO stone_in_progress (
                lot_number, sub_lot_number,
                worker_mobile, worker_name,
                lot_weight,
                stone_size_qty_json,
                stone_per_piece_json,
                stone_stones_per_piece_json,
                stone_rate,
                given_date,
                time_period_days,
                created_at
            ) VALUES (
                :lot, :sub,
                :wm, :wn,
                :w,
                :qty,
                :pp,
                :pp_legacy,
                :rate,
                :gd,
                :tp,
                :ca
            )
            ON CONFLICT(lot_number, sub_lot_number)
            DO UPDATE SET
                worker_mobile=excluded.worker_mobile,
                worker_name=excluded.worker_name,
                lot_weight=excluded.lot_weight,
                stone_size_qty_json=excluded.stone_size_qty_json,
                stone_per_piece_json=excluded.stone_per_piece_json,
                stone_stones_per_piece_json=excluded.stone_stones_per_piece_json,
                stone_rate=excluded.stone_rate,
                given_date=excluded.given_date,
                time_period_days=excluded.time_period_days,
                created_at=excluded.created_at
        """), {
            "lot": lot, "sub": sub,
            "wm": wm, "wn": worker_name,
            "w": float(lot_weight) if lot_weight is not None else None,
            "qty": qty_json,
            "pp": spp_json,
            "pp_legacy": spp_json,
            "rate": float(stone_rate),
            "gd": given_date,
            "tp": int(time_period_days) if time_period_days is not None else None,
            "ca": created_at,
        })

        # 2) Update lots_master snapshot + stage (write BOTH)
        conn.execute(text("""
            UPDATE lots_master
            SET
                stage='STONE IN PROGRESS',
                stone_given_date=:gd,
                stone_worker_name=:wn,
                stone_worker_mobile=:wm,
                stone_lot_weight=:w,
                stone_time_period=:tp,
                stone_size_qty_json=:qty,
                stone_per_piece_json=:pp,
                stone_stones_per_piece_json=:pp_legacy,
                stone_rate=:rate
            WHERE lot_number=:lot AND sub_lot_number=:sub
        """), {
            "lot": lot, "sub": sub,
            "gd": given_date,
            "wn": worker_name,
            "wm": wm,
            "w": float(lot_weight) if lot_weight is not None else None,
            "tp": int(time_period_days) if time_period_days is not None else None,
            "qty": qty_json,
            "pp": spp_json,
            "pp_legacy": spp_json,
            "rate": float(stone_rate),
        })

        # 3) Update stone_mina_due status
        conn.execute(text("""
            UPDATE stone_mina_due
            SET stone_status='IN_PROGRESS'
            WHERE lot_number=:lot AND sub_lot_number=:sub
        """), {"lot": lot, "sub": sub})


# =========================================================
# ASSIGN: MINA
# =========================================================
def assign_mina_work(
    engine,
    *,
    lot: str,
    sub: str,
    worker_mobile: str,
    worker_name: str,
    lot_weight: float | None,
    given_date: str,  # YYYY-MM-DD
    time_period_days: int | None,
    mina_size_qty: dict,             # {"1": qty, ...}
    mina_holes_per_piece: dict,      # {"1": holes, ...}
    mina_rate: float,
):
    ensure_lots_master_stone_mina_columns(engine)
    ensure_mina_in_progress_table(engine)

    lot = str(lot).strip()
    sub = str(sub).strip()
    wm = normalize_mobile(worker_mobile)

    # ---- Stage check
    stage = _fetch_lot_stage(engine, lot, sub).strip().upper()
    if stage != "S-M DUE":
        raise ValueError(f"⚠️ Lot abhi '{stage or '—'}' stage me hai. STONE/MINA assign sirf 'S-M DUE' pe hoga.")

    # ---- Due row check
    sm = _fetch_sm_due_row(engine, lot, sub)
    if not sm:
        raise ValueError("❌ stone_mina_due me ye Lot/Sub nahi mila.")
    _require_due_for_type(sm, "MINA")

    # ===========================
    # ✅ KARKHANA FLOW: DIRECT UNDER PACKING (NO PROGRESS ENTRY)
    # ===========================
    if wm == KARKHANA_MOBILE:
        from core.under_packing import upsert_under_packing

        qty_dict = _safe_json_dict(sm.get("received_qty_json") or "")

        upsert_under_packing(engine, lot, sub, given_date, qty_dict)

        with engine.begin() as conn:
            conn.execute(text("""
                UPDATE stone_mina_due
                SET
                    mina_status=CASE
                        WHEN UPPER(COALESCE(mina_status,''))='DONE' THEN mina_status
                        ELSE 'IN_PROGRESS'
                    END,
                    stone_status=CASE
                        WHEN UPPER(COALESCE(stone_status,''))='DONE' THEN stone_status
                        WHEN UPPER(COALESCE(stone_status,'')) IN ('DUE','NT','IN_PROGRESS') THEN 'IN_PROGRESS'
                        ELSE stone_status
                    END
                WHERE lot_number=:lot AND sub_lot_number=:sub
            """), {"lot": lot, "sub": sub})

            conn.execute(text("""
                UPDATE lots_master
                SET
                    stage='UNDER PACKING',
                    sm_due_mina=CASE
                        WHEN UPPER(COALESCE(sm_due_mina,''))='DONE' THEN sm_due_mina
                        ELSE 'IN_PROGRESS'
                    END,
                    sm_due_stone=CASE
                        WHEN UPPER(COALESCE(sm_due_stone,''))='DONE' THEN sm_due_stone
                        WHEN UPPER(COALESCE(sm_due_stone,'')) IN ('DUE','NT','IN_PROGRESS','') THEN 'IN_PROGRESS'
                        ELSE sm_due_stone
                    END
                WHERE lot_number=:lot AND sub_lot_number=:sub
            """), {"lot": lot, "sub": sub})

        return

    # ===========================
    # NORMAL FLOW (as-is)
    # ===========================
    created_at = datetime.now().isoformat(timespec="seconds")

    with engine.begin() as conn:
        # 1) Insert mina_in_progress
        conn.execute(text("""
            INSERT INTO mina_in_progress (
                lot_number, sub_lot_number,
                worker_mobile, worker_name,
                lot_weight,
                mina_size_qty_json,
                mina_holes_per_piece_json,
                mina_rate,
                given_date,
                time_period_days,
                created_at
            ) VALUES (
                :lot, :sub,
                :wm, :wn,
                :w,
                :qty,
                :hpp,
                :rate,
                :gd,
                :tp,
                :ca
            )
            ON CONFLICT(lot_number, sub_lot_number)
            DO UPDATE SET
                worker_mobile=excluded.worker_mobile,
                worker_name=excluded.worker_name,
                lot_weight=excluded.lot_weight,
                mina_size_qty_json=excluded.mina_size_qty_json,
                mina_holes_per_piece_json=excluded.mina_holes_per_piece_json,
                mina_rate=excluded.mina_rate,
                given_date=excluded.given_date,
                time_period_days=excluded.time_period_days,
                created_at=excluded.created_at
        """), {
            "lot": lot, "sub": sub,
            "wm": wm, "wn": worker_name,
            "w": float(lot_weight) if lot_weight is not None else None,
            "qty": json.dumps(mina_size_qty),
            "hpp": json.dumps(mina_holes_per_piece),
            "rate": float(mina_rate),
            "gd": given_date,
            "tp": int(time_period_days) if time_period_days is not None else None,
            "ca": created_at,
        })

        # 2) Update lots_master snapshot + stage
        conn.execute(text("""
            UPDATE lots_master
            SET
                stage='MINA IN PROGRESS',
                mina_given_date=:gd,
                mina_worker_name=:wn,
                mina_worker_mobile=:wm,
                mina_lot_weight=:w,
                mina_time_period=:tp,
                mina_size_qty_json=:qty,
                mina_holes_per_piece_json=:hpp,
                mina_rate=:rate
            WHERE lot_number=:lot AND sub_lot_number=:sub
        """), {
            "lot": lot, "sub": sub,
            "gd": given_date,
            "wn": worker_name,
            "wm": wm,
            "w": float(lot_weight) if lot_weight is not None else None,
            "tp": int(time_period_days) if time_period_days is not None else None,
            "qty": json.dumps(mina_size_qty),
            "hpp": json.dumps(mina_holes_per_piece),
            "rate": float(mina_rate),
        })

        # 3) Update stone_mina_due status
        conn.execute(text("""
            UPDATE stone_mina_due
            SET mina_status='IN_PROGRESS'
            WHERE lot_number=:lot AND sub_lot_number=:sub
        """), {"lot": lot, "sub": sub})