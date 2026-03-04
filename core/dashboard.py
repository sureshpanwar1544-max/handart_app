# core/dashboard.py
from __future__ import annotations

import json
from datetime import date, datetime
import pandas as pd
from sqlalchemy import text


# -----------------------------
# helpers
# -----------------------------
def _parse_iso_date(d: str) -> date | None:
    try:
        if not d:
            return None
        s = str(d).strip()
        if not s:
            return None
        # allow "YYYY-MM-DD" or "YYYY-MM-DDTHH:MM:SS"
        if "T" in s:
            return datetime.fromisoformat(s).date()
        return date.fromisoformat(s)
    except Exception:
        return None


# -----------------------------
# 1) Lots Count vs Stage  (SOLD excluded)
# -----------------------------
# ✅ Fixed order as per your flow
STAGE_ORDER = [
    "RAW",
    "MALA MAKING",
    "S-M DUE",
    "STONE IN PROGRESS",
    "MINA IN PROGRESS",
    "UNDER PACKING",
    "READY STOCK",
]

# stages to skip in graphs
SKIP_STAGES = {"SOLD", "SALE", "SOLD OUT"}


def fetch_stage_lot_counts(engine) -> pd.DataFrame:
    """
    Returns DataFrame with columns:
      stage, lots
    where lots = count of lot/sub rows in lots_master
    SOLD stages skipped
    """
    with engine.connect() as conn:
        rows = conn.execute(
            text(
                """
                SELECT
                    COALESCE(TRIM(stage), '') AS stage,
                    COUNT(1) AS lots
                FROM lots_master
                WHERE stage IS NOT NULL
                  AND TRIM(stage) <> ''
                GROUP BY COALESCE(TRIM(stage), '')
                """
            )
        ).mappings().all()

    df = pd.DataFrame(rows) if rows else pd.DataFrame(columns=["stage", "lots"])

    # normalize + skip sold
    if not df.empty:
        df["stage"] = df["stage"].astype(str).str.strip()
        df = df[~df["stage"].str.upper().isin({s.upper() for s in SKIP_STAGES})]

    # ✅ enforce fixed order + fill missing stages with 0
    order = STAGE_ORDER[:]
    stage_to_lots = {r["stage"]: int(r["lots"]) for r in df.to_dict("records")} if not df.empty else {}

    final = pd.DataFrame({"stage": order})
    final["lots"] = final["stage"].map(lambda s: int(stage_to_lots.get(s, 0)))

    # if DB has some extra stages (not in your list) -> add them at end (optional)
    extra = []
    if not df.empty:
        for s in df["stage"].tolist():
            if s not in order:
                extra.append(s)
    if extra:
        extra_df = pd.DataFrame({"stage": extra})
        extra_df["lots"] = extra_df["stage"].map(lambda s: int(stage_to_lots.get(s, 0)))
        final = pd.concat([final, extra_df], ignore_index=True)

    return final


# -----------------------------
# 2) Raw Stock Aging buckets
# -----------------------------
def fetch_raw_stock_aging(engine) -> pd.DataFrame:
    """
    Count lots older than 2 months that are NOT in READY STOCK / SOLD.
    Buckets:
      - 2–6 months
      - 6–12 months
      - 12–24 months
      - 24+ months
    """
    with engine.connect() as conn:
        rows = conn.execute(
            text("""
                SELECT
                    lot_number,
                    sub_lot_number,
                    stock_date,
                    stage
                FROM lots_master
            """)
        ).mappings().all()

    today = date.today()

    buckets = {
        "2–3 months": 0,
        "3–4 months": 0,
        "4–5 months": 0,
        "5–6 months": 0,
        "6–12 months": 0,
        "12–24 months": 0,
        "24+ months": 0,
    }

    for r in rows:
        stage = (r.get("stage") or "").strip().upper()
        if stage in ("SOLD", "READY STOCK"):
            continue

        sd = _parse_iso_date(r.get("stock_date") or "")
        if not sd:
            continue

        days = (today - sd).days
        if days < 0:
            continue

        months = days / 30.4375

        # skip <3 months
        if months < 2:
            continue
        if 2 <= months < 3:
            buckets["2–3 months"] += 1
        if 3 <= months < 4:
            buckets["3-4 months"] += 1
        if 4 <= months < 5:
            buckets["4-5 months"] += 1
        if 5 <= months < 6:
            buckets["5-6 months"] += 1
        elif 6 <= months < 12:
            buckets["6–12 months"] += 1
        elif 12 <= months < 24:
            buckets["12–24 months"] += 1
        else:
            buckets["24+ months"] += 1

    return pd.DataFrame([{"bucket": k, "lots": v} for k, v in buckets.items()])
