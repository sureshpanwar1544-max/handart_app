from __future__ import annotations

from datetime import datetime, date
from sqlalchemy import text

# -----------------------------
# Constants
# -----------------------------
WORK_TYPES_1 = ["MALA", "STONE", "MINA"]
WORK_TYPES_2 = ["NYLON", "WHITE DHAGA", "TAR"]
WORK_TYPES_3 = ["BADI", "CHOTI"]


# -----------------------------
# Normalizers / Validators
# -----------------------------
def _digits_only(s: str) -> str:
    return "".join(ch for ch in (s or "") if ch.isdigit())


def normalize_mobile(mobile: str) -> str:
    m = _digits_only(mobile)
    if len(m) != 10:
        raise ValueError("Mobile number must be exactly 10 digits.")
    return m


def normalize_aadhar(aadhar: str) -> str:
    a = _digits_only(aadhar)
    if a == "":
        return ""
    if len(a) != 12:
        raise ValueError("Aadhar number must be exactly 12 digits.")
    return a


def normalize_choice(val: str, allowed: list[str], field: str) -> str:
    v = (val or "").strip().upper()
    if v == "":
        return ""
    if v not in allowed:
        raise ValueError(f"{field} invalid. Allowed: {allowed}")
    return v


# -----------------------------
# Table Create
# -----------------------------
def create_workers_table(engine):
    with engine.begin() as conn:
        conn.exec_driver_sql("""
        CREATE TABLE IF NOT EXISTS workers (
            id INTEGER PRIMARY KEY AUTOINCREMENT,

            mobile TEXT NOT NULL UNIQUE,
            full_name TEXT NOT NULL,
            husband_name TEXT,
            father_name TEXT,
            aadhar TEXT UNIQUE,

            add1 TEXT,
            add2 TEXT,
            alternate_number TEXT,
            whatsapp_number TEXT,

            status TEXT NOT NULL DEFAULT 'INACTIVE',

            current_lot TEXT,
            current_lot_type TEXT,
            ct_given_date TEXT,

            last_active_lot TEXT,

            work_type1 TEXT,
            work_type2 TEXT,
            work_type3 TEXT,

            worker_rating TEXT,
            reference_person TEXT,

            created_at TEXT NOT NULL,
            updated_at TEXT
        );
        """)


# -----------------------------
# Schema ensure (for old DB)
# -----------------------------
def _col_exists(conn, table: str, col: str) -> bool:
    cols = conn.execute(text(f"PRAGMA table_info({table})")).mappings().all()
    return any(c["name"] == col for c in cols)


def _add_col_if_missing(conn, table: str, coldef: str):
    # coldef example: "ct_given_date TEXT"
    col = coldef.split()[0].strip()
    if not _col_exists(conn, table, col):
        conn.execute(text(f"ALTER TABLE {table} ADD COLUMN {coldef}"))


def ensure_workers_schema(engine):
    """Call this once at app start (init), safe for old db."""
    with engine.begin() as conn:
        _add_col_if_missing(conn, "workers", "ct_given_date TEXT")
        _add_col_if_missing(conn, "workers", "updated_at TEXT")
        _add_col_if_missing(conn, "workers", "current_lot_type TEXT")
        _add_col_if_missing(conn, "workers", "current_lot TEXT")

        # ---- ensure balance column exists ----
    with engine.begin() as conn:
        cols = conn.execute(text("PRAGMA table_info(workers)")).fetchall()
        col_names = [c[1] for c in cols]

        if "balance" not in col_names:
            conn.exec_driver_sql("ALTER TABLE workers ADD COLUMN balance REAL DEFAULT 0;")
            conn.execute(text("UPDATE workers SET balance = 0 WHERE balance IS NULL;"))

# -----------------------------
# Fetch helpers
# -----------------------------
def fetch_worker_by_mobile(engine, mobile: str) -> dict | None:
    m = _digits_only(mobile or "")
    if not m:
        return None
    with engine.connect() as conn:
        row = conn.execute(
            text("SELECT * FROM workers WHERE mobile=:m LIMIT 1"),
            {"m": m},
        ).mappings().first()
    return dict(row) if row else None


def fetch_worker_by_aadhar(engine, aadhar: str) -> dict | None:
    a = _digits_only(aadhar or "")
    if not a:
        return None
    with engine.connect() as conn:
        row = conn.execute(
            text("SELECT * FROM workers WHERE aadhar=:a LIMIT 1"),
            {"a": a},
        ).mappings().first()
    return dict(row) if row else None


def find_worker(engine, mobile: str | None, aadhar: str | None):
    m = _digits_only(mobile or "")
    a = _digits_only(aadhar or "")
    if not m and not a:
        return None

    if m:
        return fetch_worker_by_mobile(engine, m)
    return fetch_worker_by_aadhar(engine, a)


# -----------------------------
# Insert / Update
# -----------------------------
def insert_worker(engine, payload: dict):
    payload = payload.copy()
    payload["created_at"] = payload.get("created_at") or datetime.now().isoformat(timespec="seconds")

    with engine.begin() as conn:
        conn.execute(text("""
            INSERT INTO workers (
                mobile, full_name, husband_name, father_name, aadhar,
                add1, add2, alternate_number, whatsapp_number,
                status, current_lot, current_lot_type, ct_given_date,
                work_type1, work_type2, work_type3,
                last_active_lot, worker_rating, reference_person,
                created_at, updated_at
            ) VALUES (
                :mobile, :full_name, :husband_name, :father_name, :aadhar,
                :add1, :add2, :alternate_number, :whatsapp_number,
                'INACTIVE', NULL, NULL, NULL,:balance
                :work_type1, :work_type2, :work_type3,
                NULL, NULL, :reference_person,
                :created_at, NULL
            );
        """), payload)


def update_worker_active_lot(engine, mobile: str, lot: str, sub: str, lot_type: str, given_date: str):
    mobile = normalize_mobile(mobile)
    lot_type = normalize_choice(lot_type, WORK_TYPES_1, "Lot Type")
    current_lot = f"{lot}/{sub}"

    # given_date = "YYYY-MM-DD"
    with engine.begin() as conn:
        conn.execute(text("""
            UPDATE workers
            SET
                status='ACTIVE',
                current_lot=:current_lot,
                current_lot_type=:lot_type,
                ct_given_date=:ct_given_date
            WHERE mobile=:mobile
        """), {
            "current_lot": current_lot,
            "lot_type": lot_type,
            "ct_given_date": given_date,
            "mobile": mobile,
        })

# -----------------------------
# List / Table
# -----------------------------
def fetch_workers(engine, limit: int = 20000):
    with engine.connect() as conn:
        # check columns
        cols = conn.execute(text("PRAGMA table_info(workers)")).mappings().all()
        col_names = {c["name"] for c in cols}
        has_ct = "ct_given_date" in col_names

        if has_ct:
            q = """
                SELECT
                    mobile, full_name, husband_name, father_name, aadhar,
                    add1, add2, alternate_number, whatsapp_number,
                    status, current_lot, current_lot_type, ct_given_date,
                    work_type1, work_type2, work_type3, balance,
                    last_active_lot, worker_rating, reference_person,
                    created_at
                FROM workers
                ORDER BY created_at DESC
                LIMIT :lim
            """
        else:
            # fallback (old DB)
            q = """
                SELECT
                    mobile, full_name, husband_name, father_name, aadhar,
                    add1, add2, alternate_number, whatsapp_number,
                    status, current_lot, current_lot_type,
                    work_type1, work_type2, work_type3, balance,
                    last_active_lot, worker_rating, reference_person,
                    created_at
                FROM workers
                ORDER BY created_at DESC
                LIMIT :lim
            """

        rows = conn.execute(text(q), {"lim": limit}).mappings().all()

    data = [dict(r) for r in rows]

    # ensure key exists even in fallback
    if not has_ct:
        for r in data:
            r["ct_given_date"] = ""

    return data
