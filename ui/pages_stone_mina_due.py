# ui/pages_stone_mina_due.py
import json
import pandas as pd
import streamlit as st

from core.stone_mina_due import fetch_stone_mina_due
from ui.components import show_lot_dialog


def _qty_singleline(v):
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


def page_stone_mina_due(engine):
    st.markdown("# Stone / Mina Due")

    rows = fetch_stone_mina_due(engine, limit=200000)
    if not rows:
        st.info("Stone / Mina Due table empty hai.")
        return

    df = pd.DataFrame(rows)

    # ---------- format ----------
    df["Lot / Sub"] = df["lot_number"].astype(str) + " / " + df["sub_lot_number"].astype(str)
    df["Received Qty"] = df["received_qty_json"].apply(_qty_singleline)

    show_cols = [
        "Lot / Sub",
        "mala_type",
        "thread_type",
        "ladi",
        "submit_date",
        "Received Qty",
        "stone_status",
        "mina_status",
        "worker_name",
        "worker_mobile",
        "created_at",
    ]

    for c in show_cols:
        if c not in df.columns:
            df[c] = ""

    grid_df = df[show_cols].rename(columns={
        "mala_type": "Mala Type",
        "thread_type": "Thread Type",
        "ladi": "Ladi",
        "submit_date": "Submit Date",
        "stone_status": "Stone",
        "mina_status": "Mina",
        "worker_name": "Worker",
        "worker_mobile": "Mobile",
        "created_at": "Created At",
    })

    st.caption(f"Showing: {len(grid_df)} rows")
    st.divider()

    event = st.dataframe(
        grid_df,
        use_container_width=True,
        hide_index=True,
        height=650,
        selection_mode="single-row",
        on_select="rerun",
    )

    # ---------- row click → lot popup ----------
    sel = []
    try:
        sel = event.selection.rows
    except Exception:
        sel = []

    if sel:
        picked = grid_df.iloc[sel[0]]
        lot_sub = picked["Lot / Sub"]
        lot, sub = [x.strip() for x in lot_sub.split("/", 1)]

        last = st.session_state.get("smd_last_open")
        cur = f"{lot}__{sub}"
        if last != cur:
            st.session_state.smd_last_open = cur
            show_lot_dialog(engine, lot, sub)
    else:
        st.session_state.pop("smd_last_open", None)
