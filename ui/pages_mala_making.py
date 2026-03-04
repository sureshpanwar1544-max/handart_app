# ui/pages_mala_making.py
import json
import pandas as pd
import streamlit as st

from core.db import fetch_mala_making
from ui.components import show_lot_dialog


def _rate_singleline(v):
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


def page_mala_making(engine):
    st.markdown("# Mala Making (Pipeline)")

    rows = fetch_mala_making(engine, limit=200000)
    if not rows:
        st.info("Mala making table empty hai.")
        return

    df = pd.DataFrame(rows)

    st.markdown("### Filters")
    f1, f2, f3, f4 = st.columns(4)

    def _uniq(col):
        if col not in df.columns:
            return []
        vals = df[col].dropna().astype(str).tolist()
        vals = [v.strip() for v in vals if v.strip()]
        return sorted(list(set(vals)))

    with f1:
        worker_sel = st.multiselect("Worker", _uniq("worker_name"), default=[])
    with f2:
        mala_sel = st.multiselect("Mala Type", _uniq("mala_type"), default=[])
    with f3:
        thread_sel = st.multiselect("Thread Type", _uniq("thread_type"), default=[])
    with f4:
        lot_sel = st.text_input("Search Lot/Sub (e.g. 11/2 or 11 2)", key="mm_search").strip().lower()

    fdf = df.copy()

    if worker_sel and "worker_name" in fdf.columns:
        fdf = fdf[fdf["worker_name"].fillna("").isin(worker_sel)]
    if mala_sel and "mala_type" in fdf.columns:
        fdf = fdf[fdf["mala_type"].fillna("").isin(mala_sel)]
    if thread_sel and "thread_type" in fdf.columns:
        fdf = fdf[fdf["thread_type"].fillna("").isin(thread_sel)]

    if lot_sel:
        q2 = lot_sel.replace("/", " ").replace("-", " ").strip()
        parts = [p for p in q2.split() if p]
        if len(parts) >= 2:
            lot_q, sub_q = parts[0], parts[1]
            fdf = fdf[
                fdf["lot_number"].astype(str).str.lower().str.contains(lot_q, na=False) &
                fdf["sub_lot_number"].astype(str).str.lower().str.contains(sub_q, na=False)
            ]
        else:
            fdf = fdf[
                fdf["lot_number"].astype(str).str.lower().str.contains(lot_sel, na=False) |
                fdf["sub_lot_number"].astype(str).str.lower().str.contains(lot_sel, na=False)
            ]

    st.caption(f"Showing: {len(fdf)} / {len(df)}")
    st.divider()

    grid_df = fdf.copy()
    for c in ["time_period_days", "size_wise_rate_json"]:
        if c not in grid_df.columns:
            grid_df[c] = ""

    grid_df["Lot / Sub"] = grid_df["lot_number"].astype(str) + " / " + grid_df["sub_lot_number"].astype(str)
    grid_df["Size-wise Rate"] = grid_df["size_wise_rate_json"].apply(_rate_singleline)

    grid_df = grid_df[[
        "Lot / Sub",
        "given_on",
        "worker_name", "worker_number",
        "lot_weight", "time_period_days",
        "mala_type", "thread_type", "ladi",
        "Size-wise Rate",
        "created_at",
    ]].rename(columns={
        "given_on": "Given On",
        "worker_name": "Worker Name",
        "worker_number": "Worker Mobile",
        "lot_weight": "Lot Weight",
        "time_period_days": "Time Period",
        "mala_type": "Mala Type",
        "thread_type": "Thread Type",
        "ladi": "Ladi",
        "created_at": "Created At",
    })

    max_rows = 500
    grid_show = grid_df.head(max_rows)

    event = st.dataframe(
        grid_show,
        use_container_width=True,
        hide_index=True,
        height=650,
        selection_mode="single-row",
        on_select="rerun",
    )

    sel = []
    try:
        sel = event.selection.rows
    except Exception:
        sel = []

    if sel:
        picked = grid_show.iloc[sel[0]]
        lot_sub = str(picked["Lot / Sub"])
        lot, sub = [x.strip() for x in lot_sub.split("/", 1)]

        last_key = st.session_state.get("mm_last_open", None)
        cur_key = f"{lot}__{sub}"

        if last_key != cur_key:
            st.session_state.mm_last_open = cur_key
            show_lot_dialog(engine, lot, sub)
    else:
        st.session_state.pop("mm_last_open", None)
