# ui/pages_assign_work.py
import uuid
import json
from datetime import date, datetime
import pandas as pd
import streamlit as st
from sqlalchemy import text

from core.workers import (
    WORK_TYPES_1, WORK_TYPES_2, WORK_TYPES_3,
    normalize_mobile, normalize_aadhar, normalize_choice,
    find_worker, insert_worker, fetch_workers, update_worker_active_lot
)
from core.mala_assign import assign_mala_work
from core.db import fetch_lot_detail
from core.worker_history import insert_worker_history
from ui.components import show_lot_dialog, show_worker_dialog

# ✅ karkhana worker mobile
KARKHANA_MOBILE = "7976767156"


def _digits(s: str) -> str:
    return "".join(ch for ch in (s or "") if ch.isdigit())


def _parse_int_required(label: str, val: str):
    v = (val or "").strip()
    if v == "":
        return False, None, f"{label} required hai."
    if not v.isdigit():
        return False, None, f"{label} me sirf number allowed hai."
    return True, int(v), ""


def _parse_float_required(label: str, val: str):
    v = (val or "").strip()
    if v == "":
        return False, None, f"{label} required hai."
    try:
        return True, float(v), ""
    except Exception:
        return False, None, f"{label} me valid number dalo (e.g. 12.5)."


def _table_has_column(engine, table: str, col: str) -> bool:
    try:
        with engine.connect() as conn:
            cols = conn.execute(text(f"PRAGMA table_info({table})")).fetchall()
        names = [c[1] for c in cols]
        return col in names
    except Exception:
        return False


def _ensure_lots_master_labour_columns(engine):
    # Adds expected labour + actual labour columns safely
    needed = [
        ("mala_expected_labour", "REAL"),
        ("stone_expected_labour", "REAL"),
        ("mina_expected_labour", "REAL"),
        ("mala_labour", "REAL"),
        ("stone_labour", "REAL"),
        ("mina_labour", "REAL"),
    ]
    existing = set()
    try:
        with engine.connect() as conn:
            cols = conn.execute(text("PRAGMA table_info(lots_master)")).fetchall()
        existing = {c[1] for c in cols}
    except Exception:
        existing = set()

    with engine.begin() as conn:
        for col, typ in needed:
            if col not in existing:
                conn.exec_driver_sql(f"ALTER TABLE lots_master ADD COLUMN {col} {typ} DEFAULT 0;")


def _safe_json_dict(s: str):
    try:
        d = json.loads(s or "{}")
        return d if isinstance(d, dict) else {}
    except Exception:
        return {}


def _calc_expected_mala(engine, lot: str, sub: str, size_rate: dict) -> float:
    lot_detail = fetch_lot_detail(engine, lot, sub)
    sizes = _safe_json_dict((lot_detail or {}).get("size_quantities_json") or "")
    total = 0.0
    for k, qty in sizes.items():
        try:
            q = float(qty or 0)
            r = float(size_rate.get(str(k), 0) or 0)
            total += (q * r) / 100.0
        except Exception:
            pass
    return float(total)


def _calc_expected_stone_mina(size_qty: dict, per_piece: dict, rate: float) -> float:
    total = 0.0
    for k in size_qty.keys():
        try:
            q = float(size_qty.get(str(k), 0) or 0)
            pp = float(per_piece.get(str(k), 0) or 0)
            total += (q * pp * float(rate or 0)) / 100.0
        except Exception:
            pass
    return float(total)


def _push_expected_to_lots_master(engine, lot: str, sub: str, work_type: str, expected_amt: float):
    _ensure_lots_master_labour_columns(engine)
    col = None
    wt = (work_type or "").strip().upper()
    if wt == "MALA":
        col = "mala_expected_labour"
    elif wt == "STONE":
        col = "stone_expected_labour"
    elif wt == "MINA":
        col = "mina_expected_labour"
    if not col:
        return
    with engine.begin() as conn:
        conn.execute(
            text(f"""
                UPDATE lots_master
                SET {col}=:amt
                WHERE lot_number=:lot AND sub_lot_number=:sub
            """),
            {"amt": float(expected_amt or 0), "lot": lot, "sub": sub},
        )


def _get_total_lots_by_lot(engine, lot_number: str):
    lot = str(lot_number or "").strip()
    if not lot:
        return None
    try:
        with engine.connect() as conn:
            r = conn.execute(
                text("""
                    SELECT total_lots
                    FROM lots_master
                    WHERE lot_number = :lot
                    LIMIT 1
                """),
                {"lot": lot},
            ).mappings().first()

        if r and r.get("total_lots") is not None and str(r["total_lots"]).strip().isdigit():
            return int(str(r["total_lots"]).strip())

        if _table_has_column(engine, "raw_stock", "total_lots"):
            with engine.connect() as conn:
                r2 = conn.execute(
                    text("""
                        SELECT total_lots
                        FROM raw_stock
                        WHERE lot_number = :lot
                        LIMIT 1
                    """),
                    {"lot": lot},
                ).mappings().first()

            if r2 and r2.get("total_lots") is not None and str(r2["total_lots"]).strip().isdigit():
                return int(str(r2["total_lots"]).strip())

        return None
    except Exception:
        return None


def _exists_in_mala_making(engine, lot: str, sub: str) -> bool:
    try:
        with engine.connect() as conn:
            r = conn.execute(
                text("SELECT 1 FROM mala_making WHERE lot_number=:lot AND sub_lot_number=:sub LIMIT 1"),
                {"lot": lot, "sub": sub},
            ).first()
        return bool(r)
    except Exception:
        return False


# ✅ minimal under_packing ensure/upsert (no other file change)
def _ensure_under_packing_table(engine):
    with engine.begin() as conn:
        conn.exec_driver_sql("""
            CREATE TABLE IF NOT EXISTS under_packing (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                lot_number TEXT NOT NULL,
                sub_lot_number TEXT NOT NULL,
                submit_date TEXT,
                final_qty_json TEXT,
                created_at TEXT NOT NULL,
                UNIQUE(lot_number, sub_lot_number)
            );
        """)


def _upsert_under_packing(engine, lot: str, sub: str, submit_date_iso: str, final_qty_json: str | None):
    _ensure_under_packing_table(engine)
    with engine.begin() as conn:
        conn.execute(
            text("""
                INSERT INTO under_packing (lot_number, sub_lot_number, submit_date, final_qty_json, created_at)
                VALUES (:lot, :sub, :sd, :fq, :ca)
                ON CONFLICT(lot_number, sub_lot_number)
                DO UPDATE SET
                    submit_date=excluded.submit_date,
                    final_qty_json=excluded.final_qty_json,
                    created_at=excluded.created_at
            """),
            {
                "lot": str(lot),
                "sub": str(sub),
                "sd": submit_date_iso,
                "fq": final_qty_json,
                "ca": datetime.now().isoformat(timespec="seconds"),
            },
        )


def page_assign_work(engine):
    st.markdown("# Assign Work")

    if "aw_found_worker" not in st.session_state:
        st.session_state.aw_found_worker = None
    if "aw_need_add" not in st.session_state:
        st.session_state.aw_need_add = False

    tab1, tab2 = st.tabs(["Assign Work", "Workers Table"])

    with tab1:
        flash = st.session_state.pop("aw_flash", None)
        if flash:
            st.success(flash)
            st.divider()

        st.markdown("### Worker Lookup")
        c1, c2, c3 = st.columns([1.2, 1.2, 1.6])

        with c1:
            mobile_in = st.text_input("Mobile (10 digit)", key="aw_search_mobile")
        with c2:
            aadhar_in = st.text_input("Aadhar (12 digit)", key="aw_search_aadhar")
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
                        st.session_state.aw_found_worker = w
                        st.session_state.aw_need_add = False
                    else:
                        st.session_state.aw_found_worker = None
                        st.session_state.aw_need_add = True
            except Exception as e:
                st.error(str(e))

        w = st.session_state.get("aw_found_worker")

        if w:
            wt = " - ".join([x for x in [w.get("work_type1"), w.get("work_type2"), w.get("work_type3")] if x])
            rating = (w.get("worker_rating") or "").strip()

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
                        <b>Aadhar:</b> {w.get('aadhar','') or ''}
                    </div>
                    <div style="margin-top:6px; font-size:14px;">
                        <b>Address:</b> {(w.get('add1') or '')} {(w.get('add2') or '')}
                    </div>
                    <div style="margin-top:6px; font-size:14px;">
                        <b>Work Types:</b> {wt}
                    </div>
                    <div style="margin-top:6px; font-size:14px;">
                        <b>Grade/Rating:</b> {rating}
                    </div>
                </div>
                """,
                unsafe_allow_html=True,
            )

            b1, b2, b3, b4 = st.columns([1.05, 1.05, 1.25, 2.2])

            with b1:
                if st.button("View Worker 👁️", use_container_width=True):
                    show_worker_dialog(engine, w["mobile"])

            with b2:
                cur = (w.get("current_lot") or "").strip()
                disabled = not (cur and "/" in cur)
                if st.button("Current Lot 📦", use_container_width=True, disabled=disabled):
                    lot, sub = [x.strip() for x in cur.split("/", 1)]
                    show_lot_dialog(engine, lot, sub)

            with b3:
                if st.button("Assign Work ➕", type="primary", use_container_width=True):
                    _assign_dialog(engine, w)

            with b4:
                if st.button("Clear Worker ✖️", use_container_width=True):
                    st.session_state.aw_found_worker = None
                    st.session_state.aw_need_add = False
                    st.rerun()

        if (not w) and st.session_state.get("aw_need_add", False):
            st.warning("Worker nahi mila.")
            if st.button("➕ Add Worker Details", type="primary"):
                _add_worker_dialog(engine)

        st.divider()

    with tab2:
        st.markdown("### Workers Table")

        rows = fetch_workers(engine)
        if not rows:
            st.info("No workers yet.")
            return

        df = pd.DataFrame(rows)

        q = st.text_input("Search (mobile / name / aadhar)", key="aw_workers_search").strip().lower()
        fdf = df.copy()
        if q:
            fdf = fdf[
                fdf["mobile"].astype(str).str.contains(q, case=False, na=False) |
                fdf["full_name"].astype(str).str.contains(q, case=False, na=False) |
                fdf["aadhar"].astype(str).str.contains(q, case=False, na=False)
            ]

        show_cols = [
            "mobile", "full_name", "aadhar",
            "add1", "add2",
            "whatsapp_number",
            "status",
            "current_lot", "current_lot_type", "ct_given_date",
            "last_active_lot",
            "balance",
            "work_type1", "work_type2", "work_type3",
            "reference_person",
            "created_at",
        ]
        for c in show_cols:
            if c not in fdf.columns:
                fdf[c] = ""

        grid = fdf[show_cols].rename(columns={
            "mobile": "Mobile",
            "full_name": "Full Name",
            "aadhar": "Aadhar",
            "add1": "ADD1",
            "add2": "ADD2",
            "whatsapp_number": "Whatsapp",
            "status": "Status",
            "current_lot": "Current Lot",
            "current_lot_type": "Current Lot Type",
            "ct_given_date": "CT_GIVEN_DATE",
            "last_active_lot": "Last Active Date",
            "balance": "Balance",
            "work_type1": "Work1",
            "work_type2": "Work2",
            "work_type3": "Work3",
            "reference_person": "Reference",
            "created_at": "Created At",
        })

        grid_show = grid.head(800)

        ev = st.dataframe(
            grid_show,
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
            picked = grid_show.iloc[sel[0]]
            mob = str(picked.get("Mobile", "")).strip()

            last_m = st.session_state.get("aw_last_worker_open", None)
            if mob and last_m != mob:
                st.session_state.aw_last_worker_open = mob
                show_worker_dialog(engine, mob)
        else:
            st.session_state.pop("aw_last_worker_open", None)


# -----------------------------
# DIALOG: Add Worker
# -----------------------------
def _add_worker_dialog(engine):
    @st.dialog("Add Worker")
    def _dlg():
        from core.workers import insert_worker, find_worker  # local (no circular)

        st.caption("Mobile **unique & mandatory**. Aadhar **unique** (optional).")

        cL, cR = st.columns(2)
        with cL:
            mobile = st.text_input("Mobile * (10 digits)", key="aw_new_mobile")
            full_name = st.text_input("Full Name *", key="aw_new_full")
            husband_name = st.text_input("Husband Name", key="aw_new_hus")
            add1 = st.text_input("ADD1", key="aw_new_add1")
            alternate = st.text_input("Alternate Number (10 digits)", key="aw_new_alt")
        with cR:
            aadhar = st.text_input("Aadhar (12 digits, optional)", key="aw_new_aad")
            father_name = st.text_input("Fathers Name", key="aw_new_fat")
            add2 = st.text_input("ADD2", key="aw_new_add2")
            whatsapp = st.text_input("Whatsapp Number (10 digits)", key="aw_new_wa")
            reference = st.text_input("Reference Person", key="aw_new_ref")

        st.divider()
        cA, cB, cC = st.columns(3)
        with cA:
            wt1 = st.selectbox("Work Type 1", options=[""] + WORK_TYPES_1, key="aw_new_wt1")
        with cB:
            wt2 = st.selectbox("Work Type 2", options=[""] + WORK_TYPES_2, key="aw_new_wt2")
        with cC:
            wt3 = st.selectbox("Work Type 3", options=[""] + WORK_TYPES_3, key="aw_new_wt3")

        st.divider()
        save = st.button("Save Worker ✅", type="primary")

        if not save:
            return

        try:
            m = normalize_mobile(mobile)
            if not (full_name or "").strip():
                raise ValueError("Full Name required hai.")
            a = normalize_aadhar(aadhar)

            alt = _digits(alternate)
            if alt and len(alt) != 10:
                raise ValueError("Alternate number must be 10 digits (or blank).")

            wa = _digits(whatsapp)
            if wa and len(wa) != 10:
                raise ValueError("Whatsapp number must be 10 digits (or blank).")

            payload = {
                "mobile": m,
                "full_name": full_name.strip(),
                "husband_name": (husband_name or "").strip() or None,
                "father_name": (father_name or "").strip() or None,
                "aadhar": a or None,
                "add1": (add1 or "").strip() or None,
                "add2": (add2 or "").strip() or None,
                "alternate_number": alt or None,
                "whatsapp_number": wa or None,
                "work_type1": normalize_choice(wt1, WORK_TYPES_1, "Work Type 1") or None,
                "work_type2": normalize_choice(wt2, WORK_TYPES_2, "Work Type 2") or None,
                "work_type3": normalize_choice(wt3, WORK_TYPES_3, "Work Type 3") or None,
                "reference_person": (reference or "").strip() or None,
                "created_at": datetime.now().isoformat(timespec="seconds"),
            }

            insert_worker(engine, payload)

            w2 = find_worker(engine, payload["mobile"], payload["aadhar"])
            st.session_state.aw_found_worker = w2
            st.session_state.aw_need_add = False
            st.session_state.aw_flash = "✅ Worker saved successfully."
            st.rerun()

        except Exception as e:
            msg = str(e)
            if "UNIQUE constraint failed" in msg:
                st.error("❌ Mobile/Aadhar already exists. Duplicate allowed nahi.")
            else:
                st.error(f"❌ {e}")

    _dlg()


# -----------------------------
# DIALOG: Assign Work
# -----------------------------
def _assign_dialog(engine, worker: dict):
    @st.dialog("Assign Work")
    def _dlg():
        w_mobile = str(worker.get("mobile", "")).strip()
        w_name = str(worker.get("full_name", "")).strip()
        w_add1 = worker.get("add1", "")
        w_add2 = worker.get("add2", "")

        is_karkhana = (normalize_mobile(w_mobile) == KARKHANA_MOBILE)

        st.markdown(
            f"""
            <div style="
                border:1px solid rgba(120,120,120,0.22);
                border-radius:14px;
                padding:12px 14px;
                background:rgba(120,120,120,0.05);
                margin-bottom:16px;
            ">
              <div style="font-size:16px; font-weight:800;">👤 {w_name}</div>
              <div style="font-size:13px; margin-top:4px;"><b>Mobile:</b> {w_mobile}</div>
              <div style="font-size:13px; margin-top:4px;"><b>Address:</b> {(w_add1 or "")} {(w_add2 or "")}</div>
            </div>
            """,
            unsafe_allow_html=True,
        )

        # ✅ KARKHANA MODE
        if is_karkhana:
            st.info("🏭 KARKHANA MODE (7976767156): Sirf Lot/Sub dalo. Baaki inputs auto-skip honge. Lot direct UNDER PACKING me jayega.")

            c1, c2, c3 = st.columns([1.0, 1.0, 1.3])
            with c1:
                lot_txt = st.text_input("Lot * (numbers)", placeholder="e.g. 12", key="aw_k_lot")
            with c2:
                sub_txt = st.text_input("Sub Lot * (numbers)", placeholder="e.g. 1", key="aw_k_sub")
            with c3:
                given_on = st.date_input("Date", value=date.today(), key="aw_k_date")

            lot_clean = _digits(lot_txt).strip()
            sub_clean = _digits(sub_txt).strip()

            lot_detail = None
            stage = ""
            if lot_clean and sub_clean:
                lot_detail = fetch_lot_detail(engine, lot_clean, sub_clean)
                if lot_detail:
                    stage = (lot_detail.get("stage") or "").strip()
                    st.markdown(
                        f"""
                        <div style="
                            border:1px solid rgba(120,120,120,0.25);
                            border-radius:14px;
                            padding:10px 12px;
                            background:rgba(120,120,120,0.04);
                            margin-top:6px;
                        ">
                        <div style="font-size:13px; line-height:1.65;">
                            <b>Stage:</b> {stage or '—'}
                        </div>
                        </div>
                        """,
                        unsafe_allow_html=True,
                    )
                else:
                    st.error("❌ Lot/Sub not found (lots_master me nahi mila).")

            submit = st.button("🏭 Mark Factory Done → UNDER PACKING ✅", type="primary", use_container_width=True)
            if not submit:
                return

            errors = []
            if not lot_clean or lot_clean != (lot_txt or "").strip():
                errors.append("Lot me sirf numbers allowed hain.")
            if not sub_clean:
                errors.append("Sub Lot required hai.")
            if not lot_detail:
                errors.append("Lot/Sub not found.")
            if stage and stage.strip().upper() in {"READY STOCK"}:
                errors.append("Ye lot already READY STOCK me hai.")

            if errors:
                st.error("❌ Please fix:\n\n- " + "\n- ".join(errors))
                return

            # ✅ final_qty_json under_packing = lots_master size_quantities_json (raw)
            fq = (lot_detail.get("size_quantities_json") or "").strip()
            if not fq:
                fq = "{}"

            sd_iso = given_on.isoformat()

            # 1) under_packing upsert
            _upsert_under_packing(engine, lot_clean, sub_clean, sd_iso, fq)

            # 2) lots_master stage + store worker names/mobiles (stone/mina) if due
            #    (no new columns, only existing ones)
            with engine.begin() as conn:
                conn.execute(
                    text("""
                        UPDATE lots_master
                        SET
                            stage='UNDER PACKING',
                            -- if these columns exist already, keep safe by updating anyway
                            stone_worker_name=COALESCE(stone_worker_name, :wn),
                            stone_worker_mobile=COALESCE(stone_worker_mobile, :wm),
                            mina_worker_name=COALESCE(mina_worker_name, :wn),
                            mina_worker_mobile=COALESCE(mina_worker_mobile, :wm)
                        WHERE lot_number=:lot AND sub_lot_number=:sub
                    """),
                    {"wn": w_name, "wm": w_mobile, "lot": lot_clean, "sub": sub_clean},
                )

            # 3) if stone_mina_due row exists, delete it (factory completed)
            with engine.begin() as conn:
                conn.execute(
                    text("DELETE FROM stone_mina_due WHERE lot_number=:lot AND sub_lot_number=:sub"),
                    {"lot": lot_clean, "sub": sub_clean},
                )
                # keep lots_master due statuses consistent
                conn.execute(
                    text("""
                        UPDATE lots_master
                        SET
                            sm_due_stone=CASE
                                WHEN UPPER(COALESCE(sm_due_stone,'')) IN ('DUE','IN_PROGRESS') THEN 'DONE'
                                ELSE sm_due_stone
                            END,
                            sm_due_mina=CASE
                                WHEN UPPER(COALESCE(sm_due_mina,'')) IN ('DUE','IN_PROGRESS') THEN 'DONE'
                                ELSE sm_due_mina
                            END
                        WHERE lot_number=:lot AND sub_lot_number=:sub
                    """),
                    {"lot": lot_clean, "sub": sub_clean},
                )

            # 4) worker_history OPEN entries create (so later ready stock time close ho sake)
            #    Create only if S-M was due (based on lots_master statuses)
            sm_stone = (lot_detail.get("sm_due_stone") or "").strip().upper()
            sm_mina = (lot_detail.get("sm_due_mina") or "").strip().upper()

            try:
                if sm_stone in {"DUE", "IN_PROGRESS"}:
                    insert_worker_history(
                        engine,
                        worker_mobile=w_mobile,
                        lot=lot_clean,
                        sub=sub_clean,
                        work_type="STONE",
                        given_on=sd_iso,
                        given_weight=None,
                        time_period_days=None,
                        rate_dict=None,
                    )
                if sm_mina in {"DUE", "IN_PROGRESS"}:
                    insert_worker_history(
                        engine,
                        worker_mobile=w_mobile,
                        lot=lot_clean,
                        sub=sub_clean,
                        work_type="MINA",
                        given_on=sd_iso,
                        given_weight=None,
                        time_period_days=None,
                        rate_dict=None,
                    )
            except Exception:
                # ignore any duplicates
                pass

            st.session_state.aw_flash = f"✅ Karkhana Done: Lot **{lot_clean}/{sub_clean}** → **UNDER PACKING**"
            st.rerun()

        # ==========================
        # NORMAL MODE (existing flow untouched)
        # ==========================
        cT1, cT2, cT3 = st.columns([1.0, 1.0, 1.2])
        with cT1:
            wt1 = st.selectbox("Work Type", options=WORK_TYPES_1, index=0, key="aw_asg_type1")
        with cT2:
            time_days_txt = st.text_input("Time Period (days) *", placeholder="e.g. 7", key="aw_asg_days")
        with cT3:
            given_on = st.date_input("Date Given", value=date.today(), key="aw_asg_date")

        st.markdown("<hr style='margin:12px 0 10px 0; border:2px solid rgba(255,255,255,0.12);'>", unsafe_allow_html=True)

        r1, r3, r4 = st.columns([0.8, 1.2, 1.1])
        with r1:
            lot_txt = st.text_input("Lot *", placeholder="e.g. 12", key="aw_asg_lot")
        with r3:
            sub_sel = st.text_input("Sub Lot *", placeholder="e.g. 1", key="aw_asg_sub")
        with r4:
            lot_weight_txt = st.text_input("Lot Weight *", placeholder="e.g. 12.5", key="aw_asg_weight")

        lot_clean = _digits(lot_txt)
        sub_clean = _digits(sub_sel)

        lot_detail = None
        stage = ""
        mala_type = ""
        thread_type = ""

        if lot_clean and sub_clean:
            lot_detail = fetch_lot_detail(engine, lot_clean, sub_clean)
            if lot_detail:
                stage = (lot_detail.get("stage") or "").strip()
                mala_type = (lot_detail.get("mala_type") or "").strip()
                thread_type = (lot_detail.get("thread_type") or "").strip()

                total_lots = lot_detail.get("total_lots") or _get_total_lots_by_lot(engine, lot_clean)

                st.markdown(
                    f"""
                    <div style="
                        border:1px solid rgba(120,120,120,0.25);
                        border-radius:14px;
                        padding:10px 12px;
                        background:rgba(120,120,120,0.04);
                    ">
                    <div style="font-size:13px; line-height:1.65;">
                        <b>Total Lots:</b> {total_lots or '—'} &nbsp;&nbsp; | &nbsp;&nbsp;
                        <b>Stage:</b> {stage or '—'} &nbsp;&nbsp; | &nbsp;&nbsp;
                        <b>Mala Type:</b> {mala_type or '—'} &nbsp;&nbsp; | &nbsp;&nbsp;
                        <b>Thread:</b> {thread_type or '—'}
                    </div>
                    </div>
                    """,
                    unsafe_allow_html=True,
                )
            else:
                st.error("❌ Lot/Sub not found (lots_master/raw_stock me nahi mila).")

        # =========================================================
        # ✅ BRANCH 1: MALA (existing flow + EXPECTED LABOUR)
        # =========================================================
        if wt1 == "MALA":
            st.markdown("<hr style='margin:6px 0 8px 0; border:0.8px solid rgba(255,255,255,0.12);'>", unsafe_allow_html=True)

            st.markdown("#### Size-wise Rate (Required)")
            cS1, cS2 = st.columns([1.0, 2.0])
            with cS1:
                sizes_count_txt = st.text_input("Sizes count *", placeholder="e.g. 3", key="aw_asg_sizes_cnt")
            with cS2:
                st.caption("Rates fill karo: Size 1, Size 2 ...")

            size_rate = {}
            ok_sizes, sizes_count, err_sizes = _parse_int_required("Sizes count", sizes_count_txt)
            if ok_sizes and sizes_count and sizes_count > 0:
                cols = st.columns(3)
                for i in range(1, sizes_count + 1):
                    with cols[(i - 1) % 3]:
                        rtxt = st.text_input(f"Size {i} rate *", placeholder="e.g. 2.5", key=f"aw_asg_rate_{i}")
                        okr, rval, rerr = _parse_float_required(f"Size {i} rate", rtxt)
                        if okr and rval is not None:
                            size_rate[str(i)] = rval
                        elif rtxt.strip():
                            st.warning(rerr)
            elif sizes_count_txt.strip():
                st.warning(err_sizes)

            st.markdown("<hr style='margin:6px 0 8px 0; border:0.5px solid rgba(255,255,255,0.12);'>", unsafe_allow_html=True)

            already_mala = False
            if lot_clean and sub_clean:
                already_mala = ("MALA" in (stage or "").upper() and "MAKING" in (stage or "").upper()) or _exists_in_mala_making(engine, lot_clean, sub_clean)
                if already_mala:
                    st.warning("⚠️ Already in Mala Making (already assigned).")

            submit = st.button("Assign MALA Work ✅", type="primary", use_container_width=True, disabled=already_mala)
            if not submit:
                return

            errors = []
            if not lot_clean or lot_clean != (lot_txt or "").strip():
                errors.append("Lot me sirf numbers allowed hain.")
            if not sub_clean:
                errors.append("Sub Lot required hai.")

            okd, days_val, errd = _parse_int_required("Time Period (days)", time_days_txt)
            if not okd:
                errors.append(errd)

            okw, weight_val, errw = _parse_float_required("Lot Weight", lot_weight_txt)
            if not okw:
                errors.append(errw)

            if not lot_detail:
                errors.append("Lot/Sub not found.")

            if len(size_rate) == 0:
                errors.append("Size-wise rate required hai.")
            if ok_sizes and sizes_count and len(size_rate) != int(sizes_count):
                errors.append("Sab sizes ki rate fill karo.")

            if errors:
                st.error("❌ Please fix:\n\n- " + "\n- ".join(errors))
                return

            try:
                assign_mala_work(
                    engine,
                    lot=lot_clean,
                    sub=sub_clean,
                    given_on=given_on.isoformat(),
                    worker_mobile=w_mobile,
                    worker_name=w_name,
                    lot_weight=weight_val,
                    time_period_days=days_val,
                    size_rate_dict=size_rate,
                    created_at=datetime.now().isoformat(timespec="seconds"),
                )

                insert_worker_history(
                    engine,
                    worker_mobile=w_mobile,
                    lot=lot_clean,
                    sub=sub_clean,
                    work_type="MALA",
                    given_on=given_on.isoformat(),
                    given_weight=weight_val,
                    time_period_days=days_val,
                    rate_dict=size_rate,
                )

                update_worker_active_lot(
                    engine,
                    mobile=w_mobile,
                    lot=lot_clean,
                    sub=sub_clean,
                    lot_type="MALA",
                    given_date=given_on.isoformat(),
                )

                exp_amt = _calc_expected_mala(engine, lot_clean, sub_clean, size_rate)
                _push_expected_to_lots_master(engine, lot_clean, sub_clean, "MALA", exp_amt)

                st.session_state.aw_flash = (
                    f"✅ Assigned Successfully!\n\n"
                    f"Worker: **{w_name}** ({w_mobile})\n\n"
                    f"Lot: **{lot_clean}/{sub_clean}** → Stage: **MALA MAKING**\n\n"
                    f"Expected Labour: ₹{exp_amt:.2f}"
                )
                st.rerun()

            except Exception as e:
                st.error(f"❌ Assign failed: {e}")

            return

        # =========================================================
        # ✅ BRANCH 2: STONE / MINA (existing flow + EXPECTED LABOUR)
        # =========================================================
        if wt1 in ("STONE", "MINA"):
            if lot_detail and ((stage or "").strip().upper() != "S-M DUE"):
                st.info(f"ℹ️ Lot abhi **{stage or '—'}** stage me hai. STONE/MINA assign sirf **S-M DUE** par hoga.")

            st.markdown("<hr style='margin:6px 0 8px 0; border:0.8px solid rgba(255,255,255,0.12);'>", unsafe_allow_html=True)
            st.markdown("#### Size-wise Input (Manual)")

            sizes_cnt_txt = st.text_input(
                "Kitne sizes hain? *",
                placeholder="e.g. 3",
                key="aw_sm_sizes_cnt",
            )

            ok_sc, sc, err_sc = _parse_int_required("Sizes count", sizes_cnt_txt)

            size_qty = {}
            size_second = {}

            if ok_sc and sc and sc > 0:
                cols = st.columns(3)
                for i in range(1, sc + 1):
                    with cols[(i - 1) % 3]:
                        q1 = st.text_input(
                            f"Size {i} Qty *",
                            placeholder="number",
                            key=f"aw_sm_qty_{wt1}_{i}",
                        )
                        q2_label = "Stones per piece *" if wt1 == "STONE" else "Holes per piece *"
                        q2 = st.text_input(
                            f"Size {i} {q2_label}",
                            placeholder="number",
                            key=f"aw_sm_second_{wt1}_{i}",
                        )

                        if q1.strip().isdigit():
                            size_qty[str(i)] = int(q1.strip())
                        if q2.strip().isdigit():
                            size_second[str(i)] = int(q2.strip())

            elif sizes_cnt_txt.strip():
                st.warning(err_sc)

            st.markdown("<div style='height:6px'></div>", unsafe_allow_html=True)

            rate_label = "Rate per stone *" if wt1 == "STONE" else "Mina rate *"
            rate_txt = st.text_input(rate_label, placeholder="e.g. 0.35", key=f"aw_sm_rate_{wt1}")

            submit_label = "Assign STONE Work ✅" if wt1 == "STONE" else "Assign MINA Work ✅"
            submit = st.button(submit_label, type="primary", use_container_width=True)

            if not submit:
                return

            errors = []
            if not lot_clean or lot_clean != (lot_txt or "").strip():
                errors.append("Lot me sirf numbers allowed hain.")
            if not sub_clean:
                errors.append("Sub Lot required hai.")

            okd, days_val, errd = _parse_int_required("Time Period (days)", time_days_txt)
            if not okd:
                errors.append(errd)

            okw, weight_val, errw = _parse_float_required("Lot Weight", lot_weight_txt)
            if not okw:
                errors.append(errw)

            if not lot_detail:
                errors.append("Lot/Sub not found.")

            if lot_detail and ((stage or "").strip().upper() != "S-M DUE"):
                errors.append("STONE/MINA assign sirf stage 'S-M DUE' par hoga.")

            if not (ok_sc and sc and sc > 0):
                errors.append("Sizes count valid number hona chahiye (>=1).")

            if ok_sc and sc:
                if len(size_qty) != int(sc):
                    errors.append("Har size ki Qty fill karo.")
                if len(size_second) != int(sc):
                    if wt1 == "STONE":
                        errors.append("Har size ka Stones per piece fill karo.")
                    else:
                        errors.append("Har size ka Holes per piece fill karo.")

            try:
                rate_val = float(rate_txt.strip())
            except Exception:
                errors.append("Rate me valid number dalo (e.g. 0.35).")
                rate_val = None

            if errors:
                st.error("❌ Please fix:\n\n- " + "\n- ".join(errors))
                return

            try:
                from core.stone_mina_assign import assign_stone_work, assign_mina_work

                if wt1 == "STONE":
                    assign_stone_work(
                        engine,
                        lot=lot_clean,
                        sub=sub_clean,
                        worker_mobile=w_mobile,
                        worker_name=w_name,
                        lot_weight=weight_val,
                        given_date=given_on.isoformat(),
                        time_period_days=days_val,
                        stone_size_qty=size_qty,
                        stone_stones_per_piece=size_second,
                        stone_rate=rate_val,
                    )

                    insert_worker_history(
                        engine,
                        worker_mobile=w_mobile,
                        lot=lot_clean,
                        sub=sub_clean,
                        work_type="STONE",
                        given_on=given_on.isoformat(),
                        given_weight=weight_val,
                        time_period_days=days_val,
                        rate_dict={"rate": rate_val},
                    )

                    update_worker_active_lot(
                        engine,
                        mobile=w_mobile,
                        lot=lot_clean,
                        sub=sub_clean,
                        lot_type="STONE",
                        given_date=given_on.isoformat(),
                    )

                    exp_amt = _calc_expected_stone_mina(size_qty, size_second, rate_val)
                    _push_expected_to_lots_master(engine, lot_clean, sub_clean, "STONE", exp_amt)

                    st.session_state.aw_flash = (
                        f"✅ STONE Assigned Successfully!\n\n"
                        f"Worker: **{w_name}** ({w_mobile})\n\n"
                        f"Lot: **{lot_clean}/{sub_clean}** → Stage: **STONE IN PROGRESS**\n\n"
                        f"Expected Labour: ₹{exp_amt:.2f}"
                    )
                    st.rerun()

                else:
                    assign_mina_work(
                        engine,
                        lot=lot_clean,
                        sub=sub_clean,
                        worker_mobile=w_mobile,
                        worker_name=w_name,
                        lot_weight=weight_val,
                        given_date=given_on.isoformat(),
                        time_period_days=days_val,
                        mina_size_qty=size_qty,
                        mina_holes_per_piece=size_second,
                        mina_rate=rate_val,
                    )

                    insert_worker_history(
                        engine,
                        worker_mobile=w_mobile,
                        lot=lot_clean,
                        sub=sub_clean,
                        work_type="MINA",
                        given_on=given_on.isoformat(),
                        given_weight=weight_val,
                        time_period_days=days_val,
                        rate_dict={"rate": rate_val},
                    )

                    update_worker_active_lot(
                        engine,
                        mobile=w_mobile,
                        lot=lot_clean,
                        sub=sub_clean,
                        lot_type="MINA",
                        given_date=given_on.isoformat(),
                    )

                    exp_amt = _calc_expected_stone_mina(size_qty, size_second, rate_val)
                    _push_expected_to_lots_master(engine, lot_clean, sub_clean, "MINA", exp_amt)

                    st.session_state.aw_flash = (
                        f"✅ MINA Assigned Successfully!\n\n"
                        f"Worker: **{w_name}** ({w_mobile})\n\n"
                        f"Lot: **{lot_clean}/{sub_clean}** → Stage: **MINA IN PROGRESS**\n\n"
                        f"Expected Labour: ₹{exp_amt:.2f}"
                    )
                    st.rerun()

            except Exception as e:
                st.error(f"❌ Assign failed: {e}")

            return

        st.info("Work type select karo.")
        return

    _dlg()