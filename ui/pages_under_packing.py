# ui/pages_under_packing.py
import json
import pandas as pd
import streamlit as st

from core.under_packing import fetch_under_packing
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


def pages_under_packings(engine):
    st.markdown("# Under Packing")

    rows = fetch_under_packing(engine, limit=200000)
    if not rows:
        st.info("Under Packing table empty hai.")
        return

    df = pd.DataFrame(rows)
    df["Lot / Sub"] = df["lot_number"].astype(str) + " / " + df["sub_lot_number"].astype(str)
    df["Final Qty"] = df["final_qty_json"].apply(_qty_singleline)

    show_cols = ["Lot / Sub", "submit_date", "Final Qty", "created_at"]
    for c in show_cols:
        if c not in df.columns:
            df[c] = ""

    grid = df[show_cols].rename(columns={
        "submit_date": "Final Submit Date",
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

        last = st.session_state.get("up_last_open")
        cur = f"{lot}__{sub}"
        if last != cur:
            st.session_state.up_last_open = cur
            show_lot_dialog(engine, lot, sub)
    else:
        st.session_state.pop("up_last_open", None)
