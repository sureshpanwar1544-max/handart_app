# app.py
import os
import streamlit as st
from datetime import date

from core.db import get_paths, make_engine, init_db
from core.backup import backup_database_daily

from ui.components import load_css, get_qp, clear_qp, show_lot_dialog, show_photo_dialog

from ui.pages_under_packing import pages_under_packings
from ui.pages import (
    page_home,
    page_raw_entry,
    page_raw_table,
    page_lots_master,
    page_utilities,
)
from ui.pages_assign_work import page_assign_work
from ui.pages_mala_making import page_mala_making
from ui.pages_submit_work import page_submit_work
from ui.pages_stone_mina_due import page_stone_mina_due
from ui.pages_stone_in_progress import page_stone_in_progress  # ✅ FIX: missing import
from ui.pages_mina_in_progress import page_mina_in_progress
from ui.pages_worker_history import page_worker_history

from core.workers import ensure_workers_schema
from ui.pages_ready_stock import page_ready_stock
from ui.pages_dashboard import page_dashboard
from ui.pages_voucher import page_voucher

APP_DIR = os.path.dirname(os.path.abspath(__file__))
DATA_DIR, PHOTO_DIR, BACKUP_DIR, DB_PATH = get_paths(APP_DIR)
engine = make_engine(DB_PATH)

st.set_page_config(page_title="Gajanand Manufacturers Software", layout="wide")
load_css(os.path.join(APP_DIR, "ui", "styles.css"))

init_db(engine)
ensure_workers_schema(engine)
backup_database_daily(DB_PATH, BACKUP_DIR)

PAGES = [
    "Home",
    "Raw Stock Entry",
    "Assign Work",
    "Submit Work",
    "Raw Stock Table",
    "Mala Making",
    "Stone / Mina Due",
    "Stone In Progress",
    "Mina In Progress",
    "Under Packing",
    "Ready Stock",
    "Lots Master (All Lots)",
    "Worker History",
    "Voucher",
    "Dashboard",
    "Utilities (Backup / Export / Import)",
]

if "page" not in st.session_state:
    st.session_state.page = "Home"

with st.sidebar:
    st.markdown("## Menu")

    # ✅ Safe nav_page (avoid ValueError if old value not in PAGES)
    nav_default = st.session_state.get("nav_page") or st.session_state.get("page") or "Home"
    if nav_default not in PAGES:
        nav_default = "Home"

    nav_choice = st.radio(
        "Navigate",
        PAGES,
        index=PAGES.index(nav_default),
        key="nav_page",
    )
    st.session_state.page = nav_choice

    st.divider()
    st.caption("Database: data/app.db")
    st.caption(f"Daily backup: data/backups/app_{date.today().isoformat()}.db")

# ----- Query param dialogs (View / Photo) -----
qp = get_qp()
action = (qp.get("action") or "").strip().lower()
q_lot = (qp.get("lot") or "").strip()
q_sub = (qp.get("sub") or "").strip()

if action in ("view", "photo") and q_lot and q_sub:
    clear_qp()
    if action == "view":
        show_lot_dialog(engine, q_lot, q_sub)
    else:
        show_photo_dialog(engine, q_lot, q_sub)

# ----- Routing -----
if st.session_state.page == "Home":
    page_home()

elif st.session_state.page == "Raw Stock Entry":
    page_raw_entry(engine, PHOTO_DIR)

elif st.session_state.page == "Assign Work":
    page_assign_work(engine)

elif st.session_state.page == "Submit Work":
    page_submit_work(engine)

elif st.session_state.page == "Raw Stock Table":
    page_raw_table(engine)

elif st.session_state.page == "Mala Making":
    page_mala_making(engine)

elif st.session_state.page == "Stone / Mina Due":
    page_stone_mina_due(engine)

elif st.session_state.page == "Stone In Progress":
    page_stone_in_progress(engine)

elif st.session_state.page == "Mina In Progress":
    page_mina_in_progress(engine)

elif st.session_state.page == "Under Packing":
    pages_under_packings(engine)

elif st.session_state.page == "Ready Stock":
    page_ready_stock(engine)

elif st.session_state.page == "Lots Master (All Lots)":
    page_lots_master(engine)

elif st.session_state.page == "Worker History":
    page_worker_history(engine)

elif st.session_state.page == "Dashboard":
    page_dashboard(engine)

elif st.session_state.page == "Voucher":
    page_voucher(engine)

elif st.session_state.page == "Utilities (Backup / Export / Import)":
    page_utilities(engine, DB_PATH, BACKUP_DIR)



# cd "C:\Users\sures\OneDrive\Desktop\handart_app"
# .\.venv\Scripts\Activate.ps1
# python -m streamlit run app.py
