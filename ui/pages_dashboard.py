# ui/pages_dashboard.py
import streamlit as st
import pandas as pd

from core.dashboard import fetch_stage_lot_counts, fetch_raw_stock_aging


def page_dashboard(engine):
    st.markdown("# Dashboard")

    st.markdown("## 1) Lots Count vs Stage (SOLD excluded)")

    df1 = fetch_stage_lot_counts(engine)  # columns: stage, lots

    if df1 is None or df1.empty:
        st.info("No data found.")
        return

    # ---- Table (same order)
    show_df = df1.rename(columns={"stage": "Stage", "lots": "Lots Count"})
    st.dataframe(show_df, use_container_width=True, hide_index=True)

    st.divider()

    # ---- Chart (same order)
    chart_df = df1.set_index("stage")[["lots"]]  # ✅ no "quantity" now
    st.bar_chart(chart_df)

    # -----------------------------
    # Graph 2: Raw Stock Aging
    # -----------------------------
    st.markdown("## 2) Raw Stock Aging (Not READY/SOLD)")
    st.caption("Sirf 2+ months old lots count hota hai. Buckets: 2–3, 3-4, 4-5, 5-6, 6–12, 12–24, 24+ months.")

    df2 = fetch_raw_stock_aging(engine)
    if df2.empty:
        st.info("No data for aging buckets.")
    else:
        st.dataframe(df2, use_container_width=True, hide_index=True)
        # chart_df2 = df2.set_index("bucket")[["lots"]]
        # st.bar_chart(chart_df2, height=420)
