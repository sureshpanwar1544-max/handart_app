# ui/pages_worker_history.py
import pandas as pd
import streamlit as st

from core.workers import normalize_mobile, normalize_aadhar, find_worker
from core.worker_history import (
    fetch_worker_history,
    count_worker_history,
)
from ui.components import show_lot_dialog


def _digits(s: str) -> str:
    return "".join(ch for ch in (s or "") if ch.isdigit())


def page_worker_history(engine):
    st.markdown("# Worker History")

    # keep searched worker stable
    if "wh_found_worker" not in st.session_state:
        st.session_state.wh_found_worker = None

    # ---- Lookup (same style as Assign)
    st.markdown("### Worker Lookup")
    c1, c2, c3 = st.columns([1.2, 1.2, 1.6])

    with c1:
        mobile_in = st.text_input("Mobile (10 digit)", key="wh_search_mobile")
    with c2:
        aadhar_in = st.text_input("Aadhar (12 digit)", key="wh_search_aadhar")
    with c3:
        do_search = st.button("Search Worker 🔎", type="primary", use_container_width=True)

    if do_search:
        try:
            m = _digits(mobile_in)
            a = _digits(aadhar_in)

            if not m and not a:
                st.warning("Mobile ya Aadhar me se koi ek dalo.")
            else:
                if m:
                    m = normalize_mobile(m)
                if a:
                    a = normalize_aadhar(a)

                w = find_worker(engine, m or None, a or None)
                if w:
                    st.session_state.wh_found_worker = w
                else:
                    st.session_state.wh_found_worker = None
                    st.warning("Worker nahi mila.")
        except Exception as e:
            st.error(str(e))

    w = st.session_state.wh_found_worker
    if not w:
        st.divider()
        return

    # ---- Worker card (compact, same vibe)
    wt = " - ".join([x for x in [w.get("work_type1"), w.get("work_type2"), w.get("work_type3")] if x])
    status = (w.get("status") or "").strip()

    st.markdown(
        f"""
        <div style="
            border:1px solid rgba(120,120,120,0.25);
            border-radius:14px;
            padding:14px 16px;
            background:rgba(120,120,120,0.06);
            margin-top:10px;
            margin-bottom:10px;
        ">
            <div style="font-size:18px; font-weight:800;">👤 {w.get('full_name','')}</div>
            <div style="margin-top:6px; font-size:14px;">
                <b>Mobile:</b> {w.get('mobile','')} &nbsp;&nbsp; | &nbsp;&nbsp;
                <b>Aadhar:</b> {w.get('aadhar','') or ''} &nbsp;&nbsp; | &nbsp;&nbsp;
                <b>Status:</b> {status or '—'}
            </div>
            <div style="margin-top:6px; font-size:14px;">
                <b>Work Types:</b> {wt}
            </div>
            <div style="margin-top:6px; font-size:14px;">
                <b>Address:</b> {(w.get('add1') or '')} {(w.get('add2') or '')}
            </div>
        </div>
        """,
        unsafe_allow_html=True,
    )

    st.divider()

    # ---- Pagination (50 rows per page)
    total = count_worker_history(engine, w["mobile"])
    page_size = 50

    if total <= 0:
        st.info("Is worker ki history abhi empty hai.")
        return

    pages = (total + page_size - 1) // page_size
    if "wh_page" not in st.session_state:
        st.session_state.wh_page = 1

    p1, p2, p3 = st.columns([1.2, 1.0, 2.0])
    with p1:
        st.caption(f"Total: {total}")
    with p2:
        page_no = st.selectbox(
            "Page",
            options=list(range(1, pages + 1)),
            index=min(st.session_state.wh_page, pages) - 1,
            key="wh_page",
        )
    with p3:
        st.caption(f"Showing: {(page_no-1)*page_size + 1}–{min(page_no*page_size, total)}")

    offset = (page_no - 1) * page_size
    rows = fetch_worker_history(engine, w["mobile"], limit=page_size, offset=offset)

    if not rows:
        st.info("No rows.")
        return

    df = pd.DataFrame(rows)

    # ---- ensure Grade column exists (safe)
    if "grade" not in df.columns:
        df["grade"] = ""

    # ---- Grid (row click -> lot popup)
    df["Lot / Sub"] = df["lot_number"].astype(str) + " / " + df["sub_lot_number"].astype(str)

    show_cols = [
        "Lot / Sub",
        "work_type",
        "given_on",
        "given_weight",
        "time_period_days",

        # ✅ NEW
        "grade",

        "received_on",
        "submit_period_days",
        "status",
        "created_at",
    ]
    for c in show_cols:
        if c not in df.columns:
            df[c] = ""

    grid = df[show_cols].rename(columns={
        "work_type": "Work Type",
        "given_on": "Given Date",
        "given_weight": "Given Weight",
        "time_period_days": "Time Period (days)",

        # ✅ NEW
        "grade": "Grade",

        "received_on": "Submit Date",
        "submit_period_days": "Given→Submit (days)",
        "status": "Status",
        "created_at": "Created At",
    })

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

        last_key = st.session_state.get("wh_last_open", None)
        cur_key = f"{lot}__{sub}"
        if last_key != cur_key:
            st.session_state.wh_last_open = cur_key
            show_lot_dialog(engine, lot, sub)
    else:
        st.session_state.pop("wh_last_open", None)
