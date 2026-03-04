# core/voucher.py
from __future__ import annotations

from datetime import datetime, date
from sqlalchemy import text


def ensure_workers_balance_column(engine):
    with engine.begin() as conn:
        cols = conn.execute(text("PRAGMA table_info(workers)")).mappings().all()
        names = {c["name"] for c in cols}
        if "balance" not in names:
            conn.exec_driver_sql("ALTER TABLE workers ADD COLUMN balance REAL DEFAULT 0;")
        conn.execute(text("UPDATE workers SET balance=0 WHERE balance IS NULL;"))


def ensure_vouchers_table(engine):
    with engine.begin() as conn:
        conn.exec_driver_sql(
            """
            CREATE TABLE IF NOT EXISTS vouchers (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                voucher_no TEXT NOT NULL UNIQUE,
                voucher_date TEXT NOT NULL,

                worker_mobile TEXT NOT NULL,
                worker_name TEXT,

                payment_type TEXT,
                vivran TEXT,

                amount REAL NOT NULL,
                balance_before REAL,
                balance_after REAL,

                created_at TEXT NOT NULL
            );
            """
        )


def _next_voucher_no(engine, vdate: str) -> str:
    """
    format: YYYYMMDD-<seq>
    example: 20260227-30
    """
    ymd = vdate.replace("-", "")
    like = f"{ymd}-%"
    with engine.connect() as conn:
        r = conn.execute(
            text(
                """
                SELECT voucher_no
                FROM vouchers
                WHERE voucher_no LIKE :like
                ORDER BY id DESC
                LIMIT 1
                """
            ),
            {"like": like},
        ).mappings().first()

    if not r or not r.get("voucher_no"):
        return f"{ymd}-1"

    last = str(r["voucher_no"])
    try:
        seq = int(last.split("-", 1)[1])
    except Exception:
        seq = 0
    return f"{ymd}-{seq + 1}"


def _payment_type_hi(code: str) -> str:
    code = (code or "").upper().strip()
    return {
        "MALA": "माला लेबर",
        "STONE": "स्टोन लेबर",
        "MINA": "मीना लेबर",
        "PACKING": "पैकिंग",
    }.get(code, code or "—")


def _vivran_from_type(code: str) -> str:
    code = (code or "").upper().strip()
    return {
        "MALA": "माला लेबर भुगतान",
        "STONE": "स्टोन लेबर भुगतान",
        "MINA": "मीना लेबर भुगतान",
        "PACKING": "पैकिंग लेबर भुगतान",
    }.get(code, "लेबर भुगतान")


def pay_worker_and_create_voucher(
    engine,
    *,
    worker_mobile: str,
    worker_name: str,
    paid_amount: float,
    payment_type: str,
    vivran: str ,
):
    """
    Worker balance MINUS (because we paid cash)
    Creates voucher entry.
    Returns dict with voucher_no, voucher_date, balance_after...
    """
    ensure_workers_balance_column(engine)
    ensure_vouchers_table(engine)

    try:
        amt = float(paid_amount)
    except Exception:
        amt = 0.0
    if amt <= 0:
        raise ValueError("paid_amount must be > 0")

    vdate = date.today().isoformat()
    created_at = datetime.now().isoformat(timespec="seconds")

    with engine.begin() as conn:
        # get current balance
        r = conn.execute(
            text("SELECT COALESCE(balance,0) AS b FROM workers WHERE mobile=:m"),
            {"m": worker_mobile},
        ).mappings().first()
        before = float((r or {}).get("b") or 0.0)

        after = before - amt

        # update balance
        conn.execute(
            text("UPDATE workers SET balance=:b WHERE mobile=:m"),
            {"b": after, "m": worker_mobile},
        )

        voucher_no = _next_voucher_no(engine, vdate)
        vivran = _vivran_from_type(payment_type)

        # insert voucher
        conn.execute(
            text(
                """
                INSERT INTO vouchers (
                    voucher_no, voucher_date,
                    worker_mobile, worker_name,
                    payment_type, vivran,
                    amount, balance_before, balance_after,
                    created_at
                ) VALUES (
                    :vn, :vd,
                    :wm, :wn,
                    :pt, :vv,
                    :amt, :bb, :ba,
                    :ca
                )
                """
            ),
            {
                "vn": voucher_no,
                "vd": vdate,
                "wm": worker_mobile,
                "wn": worker_name or "",
                "pt": (payment_type or "").upper().strip(),
                "vv": vivran,
                "amt": amt,
                "bb": before,
                "ba": after,
                "ca": created_at,
            },
        )

    return {
        "voucher_no": voucher_no,
        "voucher_date": vdate,
        "worker_mobile": worker_mobile,
        "worker_name": worker_name or "",
        "payment_type": (payment_type or "").upper().strip(),
        "payment_type_hi": _payment_type_hi(payment_type),
        "vivran": vivran,
        "amount": amt,
        "balance_before": before,
        "balance_after": after,
        "created_at": created_at,
    }


def fetch_voucher_history(engine, *, worker_mobile: str, limit: int = 200):
    ensure_vouchers_table(engine)
    with engine.connect() as conn:
        rows = conn.execute(
            text(
                """
                SELECT
                    voucher_no, voucher_date,
                    worker_mobile, worker_name,
                    payment_type, vivran,
                    amount, balance_before, balance_after,
                    created_at
                FROM vouchers
                WHERE worker_mobile=:m
                ORDER BY id DESC
                LIMIT :lim
                """
            ),
            {"m": worker_mobile, "lim": int(limit)},
        ).mappings().all()
    return [dict(r) for r in rows]

def fetch_all_vouchers(engine, *, limit: int = 5000):
    ensure_vouchers_table(engine)
    with engine.connect() as conn:
        rows = conn.execute(
            text(
                """
                SELECT
                    voucher_no, voucher_date,
                    worker_mobile, worker_name,
                    payment_type, vivran,
                    amount, balance_before, balance_after,
                    created_at
                FROM vouchers
                ORDER BY id DESC
                LIMIT :lim
                """
            ),
            {"lim": int(limit)},
        ).mappings().all()
    return [dict(r) for r in rows]