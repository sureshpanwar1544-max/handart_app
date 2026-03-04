import json
from datetime import date, datetime
import streamlit as st
from sqlalchemy import text

from core.workers import normalize_mobile, normalize_aadhar, find_worker
from core.db import fetch_lot_detail
from core.worker_history import (
    fetch_open_worker_lots,
    close_worker_history_lot,
)
from core.stone_mina_due import (
    ensure_lots_master_submit_columns,
    insert_or_replace_sm_due,
)
from ui.components import show_lot_dialog


def _digits(s: str) -> str:
    return "".join(ch for ch in (s or "") if ch.isdigit())


def _json_kv_singleline(v: str):
    try:
        if not v:
            return ""
        d = json.loads(v) if isinstance(v, str) else v
        if not isinstance(d, dict) or not d:
            return ""
        parts = []
        for k in sorted(d.keys(), key=lambda x: int(x) if str(x).isdigit() else str(x)):
            parts.append(f"{k}:{d[k]}")
        return " | ".join(parts)
    except Exception:
        return ""


def _table_cols(engine, table: str) -> set[str]:
    try:
        with engine.connect() as conn:
            cols = conn.execute(text(f"PRAGMA table_info({table})")).mappings().all()
        return {c["name"] for c in cols}
    except Exception:
        return set()


def _set_worker_inactive_on_submit(engine, worker_mobile: str, submit_date_iso: str):
    cols = _table_cols(engine, "workers")
    if not cols:
        return

    sets = []
    params = {"m": normalize_mobile(worker_mobile), "sd": submit_date_iso}

    if "status" in cols:
        sets.append("status='INACTIVE'")
    if "current_lot" in cols:
        sets.append("current_lot=NULL")
    if "current_lot_type" in cols:
        sets.append("current_lot_type=NULL")
    if "ct_given_date" in cols:
        sets.append("ct_given_date=NULL")
    if "last_active_lot" in cols:
        sets.append("last_active_lot=:sd")

    if not sets:
        return

    with engine.begin() as conn:
        conn.execute(
            text(f"UPDATE workers SET {', '.join(sets)} WHERE mobile=:m"),
            params,
        )


def _ensure_workers_balance_column(engine):
    cols = _table_cols(engine, "workers")
    if "balance" in cols:
        return
    with engine.begin() as conn:
        conn.exec_driver_sql("ALTER TABLE workers ADD COLUMN balance REAL DEFAULT 0;")
        conn.execute(text("UPDATE workers SET balance=0 WHERE balance IS NULL;"))


def _add_worker_balance(engine, mobile: str, amt: float):
    _ensure_workers_balance_column(engine)
    with engine.begin() as conn:
        conn.execute(
            text("UPDATE workers SET balance = COALESCE(balance,0) + :a WHERE mobile=:m"),
            {"a": float(amt or 0), "m": normalize_mobile(mobile)},
        )


def _get_worker_balance(engine, mobile: str) -> float:
    _ensure_workers_balance_column(engine)
    try:
        with engine.connect() as conn:
            r = conn.execute(
                text("SELECT COALESCE(balance,0) AS bal FROM workers WHERE mobile=:m LIMIT 1"),
                {"m": normalize_mobile(mobile)},
            ).mappings().first()
        return float(r["bal"]) if r else 0.0
    except Exception:
        return 0.0


def _ensure_lots_master_labour_columns(engine):
    cols = _table_cols(engine, "lots_master")
    with engine.begin() as conn:
        if "mala_labour" not in cols:
            conn.exec_driver_sql("ALTER TABLE lots_master ADD COLUMN mala_labour REAL DEFAULT 0;")
        if "stone_labour" not in cols:
            conn.exec_driver_sql("ALTER TABLE lots_master ADD COLUMN stone_labour REAL DEFAULT 0;")
        if "mina_labour" not in cols:
            conn.exec_driver_sql("ALTER TABLE lots_master ADD COLUMN mina_labour REAL DEFAULT 0;")
        if "total_labour" not in cols:
            conn.exec_driver_sql("ALTER TABLE lots_master ADD COLUMN total_labour REAL DEFAULT 0;")

        conn.execute(text("UPDATE lots_master SET mala_labour=0 WHERE mala_labour IS NULL;"))
        conn.execute(text("UPDATE lots_master SET stone_labour=0 WHERE stone_labour IS NULL;"))
        conn.execute(text("UPDATE lots_master SET mina_labour=0 WHERE mina_labour IS NULL;"))
        conn.execute(text("UPDATE lots_master SET total_labour=0 WHERE total_labour IS NULL;"))


def _safe_update_lots_master_labour(engine, lot: str, sub: str, col: str, val: float):
    cols = _table_cols(engine, "lots_master")
    if col not in cols:
        return
    with engine.begin() as conn:
        conn.execute(
            text(f"""
                UPDATE lots_master
                SET {col}=:v
                WHERE lot_number=:lot AND sub_lot_number=:sub
            """),
            {"v": float(val or 0), "lot": lot, "sub": sub},
        )


def _recalc_total_labour(engine, lot: str, sub: str):
    cols = _table_cols(engine, "lots_master")
    if "total_labour" not in cols:
        return
    with engine.begin() as conn:
        conn.execute(
            text("""
                UPDATE lots_master
                SET total_labour =
                    COALESCE(mala_labour,0) +
                    COALESCE(stone_labour,0) +
                    COALESCE(mina_labour,0)
                WHERE lot_number=:lot AND sub_lot_number=:sub
            """),
            {"lot": lot, "sub": sub},
        )


def _fetch_mala_making_row(engine, lot: str, sub: str) -> dict | None:
    try:
        with engine.connect() as conn:
            r = conn.execute(
                text("""
                    SELECT
                        given_on,
                        lot_weight,
                        time_period_days,
                        size_wise_rate_json,
                        worker_number,
                        worker_name
                    FROM mala_making
                    WHERE lot_number=:lot AND sub_lot_number=:sub
                    LIMIT 1
                """),
                {"lot": lot, "sub": sub},
            ).mappings().first()
        return dict(r) if r else None
    except Exception:
        return None


def _delete_from_mala_making(engine, lot: str, sub: str):
    with engine.begin() as conn:
        conn.execute(
            text("""
                DELETE FROM mala_making
                WHERE lot_number=:lot AND sub_lot_number=:sub
            """),
            {"lot": lot, "sub": sub},
        )


def _fetch_stone_in_progress_row(engine, lot: str, sub: str) -> dict | None:
    try:
        with engine.connect() as conn:
            r = conn.execute(
                text("""
                    SELECT
                        given_date,
                        lot_weight,
                        time_period_days,
                        stone_size_qty_json,
                        stone_per_piece_json,
                        stone_rate,
                        worker_mobile,
                        worker_name
                    FROM stone_in_progress
                    WHERE lot_number=:lot AND sub_lot_number=:sub
                    LIMIT 1
                """),
                {"lot": lot, "sub": sub},
            ).mappings().first()
            if r:
                return dict(r)

            r2 = conn.execute(
                text("""
                    SELECT
                        given_date,
                        lot_weight,
                        time_period_days,
                        stone_size_qty_json,
                        stone_stones_per_piece_json AS stone_per_piece_json,
                        stone_rate,
                        worker_mobile,
                        worker_name
                    FROM stone_in_progress
                    WHERE lot_number=:lot AND sub_lot_number=:sub
                    LIMIT 1
                """),
                {"lot": lot, "sub": sub},
            ).mappings().first()
        return dict(r2) if r2 else None
    except Exception:
        return None


def _fetch_mina_in_progress_row(engine, lot: str, sub: str) -> dict | None:
    try:
        with engine.connect() as conn:
            r = conn.execute(
                text("""
                    SELECT
                        given_date,
                        lot_weight,
                        time_period_days,
                        mina_size_qty_json,
                        mina_holes_per_piece_json,
                        mina_rate,
                        worker_mobile,
                        worker_name
                    FROM mina_in_progress
                    WHERE lot_number=:lot AND sub_lot_number=:sub
                    LIMIT 1
                """),
                {"lot": lot, "sub": sub},
            ).mappings().first()
        return dict(r) if r else None
    except Exception:
        return None


def _delete_from_stone_in_progress(engine, lot: str, sub: str):
    with engine.begin() as conn:
        conn.execute(
            text("""
                DELETE FROM stone_in_progress
                WHERE lot_number=:lot AND sub_lot_number=:sub
            """),
            {"lot": lot, "sub": sub},
        )


def _delete_from_mina_in_progress(engine, lot: str, sub: str):
    with engine.begin() as conn:
        conn.execute(
            text("""
                DELETE FROM mina_in_progress
                WHERE lot_number=:lot AND sub_lot_number=:sub
            """),
            {"lot": lot, "sub": sub},
        )


def _get_sm_due_row(engine, lot: str, sub: str) -> dict | None:
    try:
        with engine.connect() as conn:
            r = conn.execute(
                text("""
                    SELECT *
                    FROM stone_mina_due
                    WHERE lot_number=:lot AND sub_lot_number=:sub
                    LIMIT 1
                """),
                {"lot": lot, "sub": sub},
            ).mappings().first()
        return dict(r) if r else None
    except Exception:
        return None


def _update_sm_due_status(engine, lot: str, sub: str, *, stone_status=None, mina_status=None):
    sets = []
    params = {"lot": lot, "sub": sub}
    if stone_status is not None:
        sets.append("stone_status=:ss")
        params["ss"] = str(stone_status).strip().upper()
    if mina_status is not None:
        sets.append("mina_status=:ms")
        params["ms"] = str(mina_status).strip().upper()

    if not sets:
        return

    with engine.begin() as conn:
        conn.execute(
            text(f"""
                UPDATE stone_mina_due
                SET {", ".join(sets)}
                WHERE lot_number=:lot AND sub_lot_number=:sub
            """),
            params,
        )


def _delete_sm_due_row(engine, lot: str, sub: str):
    with engine.begin() as conn:
        conn.execute(
            text("""
                DELETE FROM stone_mina_due
                WHERE lot_number=:lot AND sub_lot_number=:sub
            """),
            {"lot": lot, "sub": sub},
        )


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


def _upsert_under_packing(engine, lot: str, sub: str, submit_date: str, final_qty: dict):
    _ensure_under_packing_table(engine)
    payload = {
        "lot": lot,
        "sub": sub,
        "sd": submit_date,
        "qty": json.dumps(final_qty) if isinstance(final_qty, dict) else None,
        "ca": datetime.now().isoformat(timespec="seconds"),
    }
    with engine.begin() as conn:
        conn.execute(
            text("""
                INSERT INTO under_packing (lot_number, sub_lot_number, submit_date, final_qty_json, created_at)
                VALUES (:lot, :sub, :sd, :qty, :ca)
                ON CONFLICT(lot_number, sub_lot_number)
                DO UPDATE SET
                    submit_date=excluded.submit_date,
                    final_qty_json=excluded.final_qty_json,
                    created_at=excluded.created_at
            """),
            payload,
        )


def _sync_lots_master_sm_status(engine, lot: str, sub: str, stone_status: str | None, mina_status: str | None):
    with engine.begin() as conn:
        conn.execute(
            text("""
                UPDATE lots_master
                SET
                    sm_due_stone=:ss,
                    sm_due_mina=:ms
                WHERE lot_number=:lot AND sub_lot_number=:sub
            """),
            {"ss": stone_status, "ms": mina_status, "lot": lot, "sub": sub},
        )


def _route_stage_after_sm_change(engine, lot: str, sub: str, *, stone_status: str, mina_status: str, submit_date_iso: str, final_qty: dict):
    ss = (stone_status or "").strip().upper()
    ms = (mina_status or "").strip().upper()

    remaining = (ss in {"DUE", "IN_PROGRESS"}) or (ms in {"DUE", "IN_PROGRESS"})

    if remaining:
        with engine.begin() as conn:
            conn.execute(
                text("""
                    UPDATE lots_master
                    SET stage='S-M DUE'
                    WHERE lot_number=:lot AND sub_lot_number=:sub
                """),
                {"lot": lot, "sub": sub},
            )
        return

    _upsert_under_packing(engine, lot, sub, submit_date_iso, final_qty)
    with engine.begin() as conn:
        conn.execute(
            text("""
                UPDATE lots_master
                SET stage='UNDER PACKING'
                WHERE lot_number=:lot AND sub_lot_number=:sub
            """),
            {"lot": lot, "sub": sub},
        )
    _delete_sm_due_row(engine, lot, sub)


def page_submit_work(engine):
    st.markdown("# Submit Work")

    flash = st.session_state.pop("sw_flash", None)
    if flash:
        st.success(flash)
        st.divider()

    if "sw_found_worker" not in st.session_state:
        st.session_state.sw_found_worker = None

    st.markdown("### Worker Lookup")
    c1, c2, c3 = st.columns([1.2, 1.2, 1.6])

    with c1:
        mobile_in = st.text_input("Mobile (10 digit)", key="sw_search_mobile")
    with c2:
        aadhar_in = st.text_input("Aadhar (12 digit)", key="sw_search_aadhar")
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
                    st.session_state.sw_found_worker = w
                else:
                    st.session_state.sw_found_worker = None
                    st.warning("Worker nahi mila.")
        except Exception as e:
            st.error(str(e))

    w = st.session_state.sw_found_worker
    if not w:
        st.divider()
        return

    wt = " - ".join([x for x in [w.get("work_type1"), w.get("work_type2"), w.get("work_type3")] if x])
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
                <b>Aadhar:</b> {w.get('aadhar') or ''}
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

    open_lots = fetch_open_worker_lots(engine, w["mobile"], limit=500)
    if not open_lots:
        st.info("Is worker ke paas koi OPEN lot nahi hai.")
        return

    options = [f"{r['lot_number']}/{r['sub_lot_number']}  ({r.get('work_type','')})" for r in open_lots]

    p1, p2 = st.columns([2.0, 1.0])
    with p1:
        pick = st.selectbox("Select Open Lot/Sub *", options=options, key="sw_pick_lot")
    with p2:
        st.markdown("<div style='height:28px'></div>", unsafe_allow_html=True)
        view_clicked = st.button("View Lot 👁️", use_container_width=True)

    left = pick.split("(")[0].strip()
    lot, sub = [x.strip() for x in left.split("/", 1)]
    work_type = ""
    if "(" in pick and ")" in pick:
        work_type = pick.split("(", 1)[1].split(")", 1)[0].strip().upper()

    if view_clicked:
        show_lot_dialog(engine, lot, sub)

    st.markdown("<div style='height:8px'></div>", unsafe_allow_html=True)

    lot_detail = fetch_lot_detail(engine, lot, sub)
    if not lot_detail:
        st.error("Lot detail nahi mila (lots_master).")
        return

    expected_line = _json_kv_singleline(lot_detail.get("size_quantities_json") or "")
    stage = (lot_detail.get("stage") or "—")

    given_on = "—"
    time_days = "—"
    given_weight = "—"

    mm = None
    sp = None
    mp = None

    if work_type == "MALA":
        mm = _fetch_mala_making_row(engine, lot, sub)
        if not mm:
            st.warning("⚠️ Selected lot MALA type hai but mala_making me nahi mila.")
            return
        given_on = mm.get("given_on") or "—"
        time_days = mm.get("time_period_days") or "—"
        given_weight = mm.get("lot_weight") or "—"

    elif work_type == "STONE":
        sp = _fetch_stone_in_progress_row(engine, lot, sub)
        if not sp:
            st.warning("⚠️ Selected lot STONE type hai but stone_in_progress me nahi mila.")
            return
        given_on = sp.get("given_date") or "—"
        time_days = sp.get("time_period_days") or "—"
        given_weight = sp.get("lot_weight") or "—"

    elif work_type == "MINA":
        mp = _fetch_mina_in_progress_row(engine, lot, sub)
        if not mp:
            st.warning("⚠️ Selected lot MINA type hai but mina_in_progress me nahi mila.")
            return
        given_on = mp.get("given_date") or "—"
        time_days = mp.get("time_period_days") or "—"
        given_weight = mp.get("lot_weight") or "—"

    st.markdown(
        f"""
        <div style="
            border:1px solid rgba(120,120,120,0.25);
            border-radius:14px;
            padding:12px 14px;
            background:rgba(120,120,120,0.04);
        ">
          <div style="font-size:13px; line-height:1.8;">
            <b>Stage:</b> {stage} &nbsp;&nbsp; | &nbsp;&nbsp;
            <b>Selected Work:</b> <span style="font-weight:800;">{work_type or '—'}</span>
            <br/>
            <b>Given Date:</b> {given_on} &nbsp;&nbsp; | &nbsp;&nbsp;
            <b>Time:</b> {time_days} days &nbsp;&nbsp; | &nbsp;&nbsp;
            <b>Given Weight:</b>
            <span style="
                padding:3px 8px;
                border-radius:10px;
                background:rgba(255, 200, 0, 0.18);
                border:1px solid rgba(255, 200, 0, 0.25);
                font-weight:800;
            ">{given_weight}</span>
          </div>
          <div style="margin-top:8px; font-size:13px;">
            <b>Expected Size-wise Qty:</b> {expected_line or '—'}
          </div>
        </div>
        """,
        unsafe_allow_html=True,
    )

    st.divider()
    st.markdown("### Submit Details")

    cA, cB, cC = st.columns([1.0, 1.0, 1.0])
    with cA:
        submit_date = st.date_input("Submit Date *", value=date.today(), key="sw_submit_date")
    with cB:
        submit_weight_txt = st.text_input("Submit Weight *", placeholder="e.g. 12.3", key="sw_submit_weight")
    with cC:
        grade = st.selectbox("Grade (A-E)", options=["", "A", "B", "C", "D", "E"], index=0, key="sw_grade")

    due_stone = None
    due_mina = None
    if work_type == "MALA":
        st.markdown("**Due Type (only for MALA submit)**")
        d1, d2 = st.columns(2)
        with d1:
            due_stone = st.checkbox("STONE", value=True, key="sw_due_stone")
        with d2:
            due_mina = st.checkbox("MINA", value=False, key="sw_due_mina")

    st.markdown("#### Size-wise Quantity Received (Required)")
    size_qty = {}
    try:
        sizes = json.loads(lot_detail.get("size_quantities_json") or "{}")
        if not isinstance(sizes, dict):
            sizes = {}
    except Exception:
        sizes = {}

    if not sizes:
        st.warning("⚠️ sizes list empty hai (lots_master size_quantities_json).")
        return

    cols = st.columns(3)
    for i, k in enumerate(sorted(sizes.keys(), key=lambda x: int(x) if str(x).isdigit() else str(x))):
        with cols[i % 3]:
            qtxt = st.text_input(f"Size {k} received *", key=f"sw_qty_{k}", placeholder="number")
            if qtxt.strip().isdigit():
                size_qty[str(k)] = int(qtxt)

    labour_preview = None
    if len(size_qty) == len(sizes) and work_type in ("MALA", "STONE", "MINA"):
        try:
            if work_type == "MALA" and mm:
                rate_map = json.loads(mm.get("size_wise_rate_json") or "{}")
                if not isinstance(rate_map, dict):
                    rate_map = {}
                t = 0.0
                for k, qty in size_qty.items():
                    t += float(qty or 0) * float(rate_map.get(str(k), 0) or 0)
                labour_preview = t

            if work_type == "STONE" and sp:
                per_piece = json.loads(sp.get("stone_per_piece_json") or "{}")
                if not isinstance(per_piece, dict):
                    per_piece = {}
                stone_rate = float(sp.get("stone_rate") or 0)
                t = 0.0
                for k, qty in size_qty.items():
                    t += float(qty or 0) * float(per_piece.get(str(k), 0) or 0) * stone_rate
                labour_preview = t

            if work_type == "MINA" and mp:
                holes_map = json.loads(mp.get("mina_holes_per_piece_json") or "{}")
                if not isinstance(holes_map, dict):
                    holes_map = {}
                mina_rate = float(mp.get("mina_rate") or 0)
                t = 0.0
                for k, qty in size_qty.items():
                    t += float(qty or 0) * float(holes_map.get(str(k), 0) or 0) * mina_rate
                labour_preview = t
        except Exception:
            labour_preview = None

    if labour_preview is not None:
        st.markdown(
            f"""
            <div style="
                margin-top:10px;
                border:1px dashed rgba(120,120,120,0.35);
                border-radius:12px;
                padding:10px 12px;
                background:rgba(120,120,120,0.03);
                font-size:13px;
            ">
                <b>Current Lot Labour (this submit):</b>
                <span style="font-weight:800;">₹{labour_preview/100.0:,.2f}</span>
            </div>
            """,
            unsafe_allow_html=True,
        )

    st.markdown("<div style='height:8px'></div>", unsafe_allow_html=True)

    submit_btn = st.button("Submit Work ✅", type="primary", use_container_width=True)
    if not submit_btn:
        return

    errors = []
    try:
        submit_weight = float(submit_weight_txt)
    except Exception:
        errors.append("Submit Weight me valid number dalo (e.g. 12.3).")
        submit_weight = None

    if len(size_qty) != len(sizes):
        errors.append("Sab sizes ki received quantity fill karo.")

    if work_type == "MALA":
        if (not due_stone) and (not due_mina):
            errors.append("STONE ya MINA me se kam se kam 1 select karo (Due Type).")

    if work_type not in ("MALA", "STONE", "MINA"):
        errors.append("Work Type invalid/missing (worker_history OPEN row).")

    if errors:
        st.error("❌ Please fix:\n\n- " + "\n- ".join(errors))
        return

    try:
        ensure_lots_master_submit_columns(engine)
        _ensure_lots_master_labour_columns(engine)

        sd_iso = submit_date.isoformat()

        close_worker_history_lot(
            engine,
            worker_mobile=w["mobile"],
            lot=lot,
            sub=sub,
            work_type=work_type,
            received_on=sd_iso,
            received_weight=submit_weight,
            received_qty=size_qty,
            grade=grade,
        )

        _set_worker_inactive_on_submit(engine, w["mobile"], sd_iso)

        if work_type == "MALA":
            if not mm:
                mm = _fetch_mala_making_row(engine, lot, sub)
            if not mm:
                st.warning("⚠️ Ye lot mala_making me nahi mila. (Maybe already submitted / mismatch)")
                return

            try:
                rate_map = json.loads(mm.get("size_wise_rate_json") or "{}")
                if not isinstance(rate_map, dict):
                    rate_map = {}
            except Exception:
                rate_map = {}

            mala_labour = 0.0
            for k, qty in size_qty.items():
                try:
                    r = float(rate_map.get(str(k), 0))
                except Exception:
                    r = 0.0
                mala_labour += (float(qty or 0) * r) / 100.0

            _add_worker_balance(engine, w["mobile"], mala_labour)
            _safe_update_lots_master_labour(engine, lot, sub, "mala_labour", mala_labour)
            _recalc_total_labour(engine, lot, sub)

            _delete_from_mala_making(engine, lot, sub)

            sm_payload = {
                "lot_number": lot,
                "sub_lot_number": sub,
                "mala_type": lot_detail.get("mala_type"),
                "thread_type": lot_detail.get("thread_type"),
                "ladi": lot_detail.get("ladi"),
                "submit_date": sd_iso,
                "received_qty_json": json.dumps(size_qty),
                "stone_status": "DUE" if due_stone else "NT",
                "mina_status": "DUE" if due_mina else "NT",
                "worker_mobile": w.get("mobile"),
                "worker_name": w.get("full_name"),
                "created_at": datetime.now().isoformat(timespec="seconds"),
            }
            insert_or_replace_sm_due(engine, sm_payload)

            with engine.begin() as conn:
                conn.execute(
                    text("""
                        UPDATE lots_master
                        SET
                            stage='S-M DUE',
                            mala_submit_date=:sd,
                            mala_submit_weight=:sw,
                            mala_submit_qty_json=:qty,
                            mala_submit_period_days=CAST(julianday(:sd) - julianday(:gd) AS INTEGER),
                            sm_due_stone=:stone,
                            sm_due_mina=:mina
                        WHERE lot_number=:lot AND sub_lot_number=:sub
                    """),
                    {
                        "sd": sd_iso,
                        "sw": submit_weight,
                        "qty": json.dumps(size_qty),
                        "gd": (mm.get("given_on") or ""),
                        "stone": "DUE" if due_stone else "NT",
                        "mina": "DUE" if due_mina else "NT",
                        "lot": lot,
                        "sub": sub,
                    },
                )

            bal = _get_worker_balance(engine, w["mobile"])
            st.session_state.sw_flash = (
                f"✅ Submitted Successfully!\n\n"
                f"Worker: **{w.get('full_name','')}** ({w.get('mobile','')})\n\n"
                f"Lot: **{lot}/{sub}** | Work: **MALA** | Stage: **S-M DUE**\n\n"
                f"**Labour (this lot): ₹{mala_labour:,.2f}**\n"
                f"**Worker Balance: ₹{bal:,.2f}**"
            )
            st.rerun()

        if work_type == "STONE":
            if not sp:
                sp = _fetch_stone_in_progress_row(engine, lot, sub)
            if not sp:
                st.warning("⚠️ stone_in_progress row nahi mila.")
                return

            try:
                per_piece = json.loads(sp.get("stone_per_piece_json") or "{}")
                if not isinstance(per_piece, dict):
                    per_piece = {}
            except Exception:
                per_piece = {}

            try:
                stone_rate = float(sp.get("stone_rate") or 0)
            except Exception:
                stone_rate = 0.0

            stone_labour = 0.0
            for k, qty in size_qty.items():
                try:
                    stones = float(per_piece.get(str(k), 0))
                except Exception:
                    stones = 0.0
                stone_labour += (float(qty or 0) * stones * stone_rate) / 100.0

            _add_worker_balance(engine, w["mobile"], stone_labour)
            _safe_update_lots_master_labour(engine, lot, sub, "stone_labour", stone_labour)
            _recalc_total_labour(engine, lot, sub)

            _delete_from_stone_in_progress(engine, lot, sub)
            _update_sm_due_status(engine, lot, sub, stone_status="DONE")

            sm = _get_sm_due_row(engine, lot, sub)
            if not sm:
                with engine.begin() as conn:
                    conn.execute(
                        text("""
                            UPDATE lots_master
                            SET
                                stone_submit_date=:sd,
                                stone_submit_weight=:sw,
                                stone_submit_qty_json=:qty,
                                stone_submit_period_days=CAST(julianday(:sd) - julianday(:gd) AS INTEGER),
                                stage='UNDER PACKING'
                            WHERE lot_number=:lot AND sub_lot_number=:sub
                        """),
                        {
                            "sd": sd_iso,
                            "sw": submit_weight,
                            "qty": json.dumps(size_qty),
                            "gd": sp.get("given_date") or "",
                            "lot": lot,
                            "sub": sub,
                        },
                    )
                _upsert_under_packing(engine, lot, sub, sd_iso, size_qty)
                bal = _get_worker_balance(engine, w["mobile"])
                st.session_state.sw_flash = (
                    f"✅ STONE Submitted! Lot {lot}/{sub} → UNDER PACKING\n\n"
                    f"**Labour (this lot): ₹{stone_labour:,.2f}**\n"
                    f"**Worker Balance: ₹{bal:,.2f}**"
                )
                st.rerun()

            stone_status = "DONE"
            mina_status = (sm.get("mina_status") or "").strip().upper()

            with engine.begin() as conn:
                conn.execute(
                    text("""
                        UPDATE lots_master
                        SET
                            stone_submit_date=:sd,
                            stone_submit_weight=:sw,
                            stone_submit_qty_json=:qty,
                            stone_submit_period_days=CAST(julianday(:sd) - julianday(:gd) AS INTEGER)
                        WHERE lot_number=:lot AND sub_lot_number=:sub
                    """),
                    {
                        "sd": sd_iso,
                        "sw": submit_weight,
                        "qty": json.dumps(size_qty),
                        "gd": sp.get("given_date") or "",
                        "lot": lot,
                        "sub": sub,
                    },
                )

            _sync_lots_master_sm_status(engine, lot, sub, stone_status, mina_status)
            _route_stage_after_sm_change(
                engine,
                lot,
                sub,
                stone_status=stone_status,
                mina_status=mina_status,
                submit_date_iso=sd_iso,
                final_qty=size_qty,
            )

            bal = _get_worker_balance(engine, w["mobile"])
            st.session_state.sw_flash = (
                f"✅ Submitted Successfully!\n\n"
                f"Worker: **{w.get('full_name','')}** ({w.get('mobile','')})\n\n"
                f"Lot: **{lot}/{sub}** | Work: **STONE**\n\n"
                f"**Labour (this lot): ₹{stone_labour:,.2f}**\n"
                f"**Worker Balance: ₹{bal:,.2f}**"
            )
            st.rerun()

        if work_type == "MINA":
            if not mp:
                mp = _fetch_mina_in_progress_row(engine, lot, sub)
            if not mp:
                st.warning("⚠️ mina_in_progress row nahi mila.")
                return

            try:
                holes_map = json.loads(mp.get("mina_holes_per_piece_json") or "{}")
                if not isinstance(holes_map, dict):
                    holes_map = {}
            except Exception:
                holes_map = {}

            try:
                mina_rate = float(mp.get("mina_rate") or 0)
            except Exception:
                mina_rate = 0.0

            mina_labour = 0.0
            for k, qty in size_qty.items():
                try:
                    holes = float(holes_map.get(str(k), 0))
                except Exception:
                    holes = 0.0
                mina_labour += (float(qty or 0) * holes * mina_rate) / 100.0

            _add_worker_balance(engine, w["mobile"], mina_labour)
            _safe_update_lots_master_labour(engine, lot, sub, "mina_labour", mina_labour)
            _recalc_total_labour(engine, lot, sub)

            _delete_from_mina_in_progress(engine, lot, sub)
            _update_sm_due_status(engine, lot, sub, mina_status="DONE")

            sm = _get_sm_due_row(engine, lot, sub)
            if not sm:
                with engine.begin() as conn:
                    conn.execute(
                        text("""
                            UPDATE lots_master
                            SET
                                mina_submit_date=:sd,
                                mina_submit_weight=:sw,
                                mina_submit_qty_json=:qty,
                                mina_submit_period_days=CAST(julianday(:sd) - julianday(:gd) AS INTEGER),
                                stage='UNDER PACKING'
                            WHERE lot_number=:lot AND sub_lot_number=:sub
                        """),
                        {
                            "sd": sd_iso,
                            "sw": submit_weight,
                            "qty": json.dumps(size_qty),
                            "gd": mp.get("given_date") or "",
                            "lot": lot,
                            "sub": sub,
                        },
                    )
                _upsert_under_packing(engine, lot, sub, sd_iso, size_qty)
                bal = _get_worker_balance(engine, w["mobile"])
                st.session_state.sw_flash = (
                    f"✅ MINA Submitted! Lot {lot}/{sub} → UNDER PACKING\n\n"
                    f"**Labour (this lot): ₹{mina_labour:,.2f}**\n"
                    f"**Worker Balance: ₹{bal:,.2f}**"
                )
                st.rerun()

            mina_status = "DONE"
            stone_status = (sm.get("stone_status") or "").strip().upper()

            with engine.begin() as conn:
                conn.execute(
                    text("""
                        UPDATE lots_master
                        SET
                            mina_submit_date=:sd,
                            mina_submit_weight=:sw,
                            mina_submit_qty_json=:qty,
                            mina_submit_period_days=CAST(julianday(:sd) - julianday(:gd) AS INTEGER)
                        WHERE lot_number=:lot AND sub_lot_number=:sub
                    """),
                    {
                        "sd": sd_iso,
                        "sw": submit_weight,
                        "qty": json.dumps(size_qty),
                        "gd": mp.get("given_date") or "",
                        "lot": lot,
                        "sub": sub,
                    },
                )

            _sync_lots_master_sm_status(engine, lot, sub, stone_status, mina_status)
            _route_stage_after_sm_change(
                engine,
                lot,
                sub,
                stone_status=stone_status,
                mina_status=mina_status,
                submit_date_iso=sd_iso,
                final_qty=size_qty,
            )

            bal = _get_worker_balance(engine, w["mobile"])
            st.session_state.sw_flash = (
                f"✅ Submitted Successfully!\n\n"
                f"Worker: **{w.get('full_name','')}** ({w.get('mobile','')})\n\n"
                f"Lot: **{lot}/{sub}** | Work: **MINA**\n\n"
                f"**Labour (this lot): ₹{mina_labour:,.2f}**\n"
                f"**Worker Balance: ₹{bal:,.2f}**"
            )
            st.rerun()

    except Exception as e:
        st.error(f"❌ Submit failed: {e}")