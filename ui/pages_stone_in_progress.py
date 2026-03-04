# ui/pages_stone_in_progress.py
import json
import pandas as pd
import streamlit as st

from core.stone_mina_progress import fetch_stone_in_progress
from ui.components import show_lot_dialog


def _kv_singleline(v):
    try:
        if not v:
            return ""
        d = json.loads(v) if isinstance(v, str) else v
        if not isinstance(d, dict):
            return ""
        parts = []
        for k in sorted(d.keys(), key=lambda x: int(x) if str(x).isdigit() else str(x)):
            parts.append(f"{k}:{d[k]}")
        return " | ".join(parts)
    except Exception:
        return ""


def page_stone_in_progress(engine):
    st.markdown("# Stone In Progress")

    rows = fetch_stone_in_progress(engine, limit=200000)
    if not rows:
        st.info("Stone In Progress table empty hai.")
        return

    df = pd.DataFrame(rows)

    df["Lot / Sub"] = df["lot_number"].astype(str) + " / " + df["sub_lot_number"].astype(str)
    df["Size Qty"] = df["stone_size_qty_json"].apply(_kv_singleline)
    df["Stones/pc"] = df["stone_per_piece_json"].apply(_kv_singleline)

    show_cols = [
        "Lot / Sub",
        "worker_name",
        "worker_mobile",
        "given_date",
        "time_period_days",
        "lot_weight",
        "Size Qty",
        "Stones/pc",
        "stone_rate",
        "created_at",
    ]
    for c in show_cols:
        if c not in df.columns:
            df[c] = ""

    grid = df[show_cols].rename(columns={
        "worker_name": "Worker",
        "worker_mobile": "Mobile",
        "given_date": "Given Date",
        "time_period_days": "Time (days)",
        "lot_weight": "Lot Weight",
        "stone_rate": "Rate/Stone",
        "created_at": "Created At",
    })

    st.caption(f"Showing: {len(grid)} rows")
    st.divider()

    ev = st.dataframe(
        grid,
        use_container_width=True,
        hide_index=True,
        height=650,
        selection_mode="single-row",
        on_select="rerun",
    )

    sel = []
    try:
        sel = ev.selection.rows
    except Exception:
        sel = []

    if sel:
        picked = grid.iloc[sel[0]]
        lot_sub = str(picked["Lot / Sub"])
        lot, sub = [x.strip() for x in lot_sub.split("/", 1)]

        last = st.session_state.get("sip_last_open")
        cur = f"{lot}__{sub}"
        if last != cur:
            st.session_state.sip_last_open = cur
            show_lot_dialog(engine, lot, sub)
    else:
        st.session_state.pop("sip_last_open", None)
