# ui/pages_ready_stock.py
import json
import os
from datetime import date, datetime
import pandas as pd
import streamlit as st
from sqlalchemy import text

from core.ready_stock import (
    fetch_ready_stock,
    upsert_ready_stock,
    update_ready_stock_rate,
)

from core.db import save_photo, get_paths
from ui.components import show_lot_dialog

KARKHANA_MOBILE = "7976767156"


def _digits(s: str) -> str:
    return "".join(ch for ch in (s or "") if ch.isdigit())


def _size_singleline(v):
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


def _fetch_under_packing_row(engine, lot: str, sub: str) -> dict | None:
    try:
        with engine.connect() as conn:
            r = conn.execute(text("""
                SELECT lot_number, sub_lot_number, submit_date, final_qty_json
                FROM under_packing
                WHERE lot_number=:lot AND sub_lot_number=:sub
                LIMIT 1
            """), {"lot": str(lot), "sub": str(sub)}).mappings().first()
        return dict(r) if r else None
    except Exception:
        return None


def _delete_under_packing_row(engine, lot: str, sub: str):
    with engine.begin() as conn:
        conn.execute(text("""
            DELETE FROM under_packing
            WHERE lot_number=:lot AND sub_lot_number=:sub
        """), {"lot": str(lot), "sub": str(sub)})


def _fetch_ready_row(engine, lot: str, sub: str) -> dict | None:
    try:
        with engine.connect() as conn:
            r = conn.execute(text("""
                SELECT lot_number, sub_lot_number, stock_number, ready_date, final_qty_json, size_wise_rate_json
                FROM ready_stock
                WHERE lot_number=:lot AND sub_lot_number=:sub
                LIMIT 1
            """), {"lot": str(lot), "sub": str(sub)}).mappings().first()
        return dict(r) if r else None
    except Exception:
        return None


def _close_karkhana_history_and_clear_worker(engine, lot: str, sub: str, ready_date_iso: str):
    # 1) close any OPEN history for karkhana on this lot/sub
    with engine.begin() as conn:
        conn.execute(
            text("""
                UPDATE worker_lot_history
                SET
                    received_on=COALESCE(received_on, :rd),
                    status='CLOSED'
                WHERE worker_mobile=:m
                  AND lot_number=:lot
                  AND sub_lot_number=:sub
                  AND status='OPEN'
            """),
            {"rd": ready_date_iso, "m": KARKHANA_MOBILE, "lot": str(lot), "sub": str(sub)},
        )

    # 2) clear worker current lot + inactive
    with engine.begin() as conn:
        conn.execute(
            text("""
                UPDATE workers
                SET
                    status='INACTIVE',
                    current_lot=NULL,
                    current_lot_type=NULL,
                    ct_given_date=NULL,
                    last_active_lot=:rd
                WHERE mobile=:m
            """),
            {"rd": ready_date_iso, "m": KARKHANA_MOBILE},
        )


def _cleanup_sm_due(engine, lot: str, sub: str):
    # safety delete from stone_mina_due
    with engine.begin() as conn:
        conn.execute(
            text("DELETE FROM stone_mina_due WHERE lot_number=:lot AND sub_lot_number=:sub"),
            {"lot": str(lot), "sub": str(sub)},
        )
        # make status DONE if still due/in_progress in lots_master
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
            {"lot": str(lot), "sub": str(sub)},
        )


def _update_lots_master_worker_fields_for_karkhana(engine, lot: str, sub: str):
    # If due existed (stone/mina), store karkhana worker in existing columns
    with engine.begin() as conn:
        conn.execute(
            text("""
                UPDATE lots_master
                SET
                    stone_worker_name=CASE
                        WHEN UPPER(COALESCE(sm_due_stone,'')) IN ('DUE','IN_PROGRESS','DONE') AND (stone_worker_name IS NULL OR TRIM(stone_worker_name)='')
                        THEN (SELECT COALESCE(full_name,'') FROM workers WHERE mobile=:m LIMIT 1)
                        ELSE stone_worker_name
                    END,
                    stone_worker_mobile=CASE
                        WHEN UPPER(COALESCE(sm_due_stone,'')) IN ('DUE','IN_PROGRESS','DONE') AND (stone_worker_mobile IS NULL OR TRIM(stone_worker_mobile)='')
                        THEN :m
                        ELSE stone_worker_mobile
                    END,
                    mina_worker_name=CASE
                        WHEN UPPER(COALESCE(sm_due_mina,'')) IN ('DUE','IN_PROGRESS','DONE') AND (mina_worker_name IS NULL OR TRIM(mina_worker_name)='')
                        THEN (SELECT COALESCE(full_name,'') FROM workers WHERE mobile=:m LIMIT 1)
                        ELSE mina_worker_name
                    END,
                    mina_worker_mobile=CASE
                        WHEN UPPER(COALESCE(sm_due_mina,'')) IN ('DUE','IN_PROGRESS','DONE') AND (mina_worker_mobile IS NULL OR TRIM(mina_worker_mobile)='')
                        THEN :m
                        ELSE mina_worker_mobile
                    END
                WHERE lot_number=:lot AND sub_lot_number=:sub
            """),
            {"m": KARKHANA_MOBILE, "lot": str(lot), "sub": str(sub)},
        )


def page_ready_stock(engine):
    st.markdown("# Ready Stock")

    tab1, tab2 = st.tabs(["Ready Stock", "Add Price"])

    # =========================================================
    # TAB 1
    # =========================================================
    with tab1:
        flash = st.session_state.pop("rs_flash", None)
        if flash:
            st.success(flash)
            st.divider()

        st.markdown("### Add to Ready Stock")
        c1, c2, c3 = st.columns([1.0, 1.0, 1.2])
        with c1:
            lot_txt = st.text_input("Lot * (numbers)", key="rs_lot")
        with c2:
            sub_txt = st.text_input("Sub Lot * (numbers)", key="rs_sub")
        with c3:
            ready_date = st.date_input("Ready Date *", value=date.today(), key="rs_ready_date")

        lot = _digits(lot_txt).strip()
        sub = _digits(sub_txt).strip()

        under = None
        sizes = {}
        if lot and sub:
            under = _fetch_under_packing_row(engine, lot, sub)
            if not under:
                st.warning("⚠️ Ye lot/sub abhi UNDER PACKING me nahi hai. Ready Stock me add nahi hoga.")
            else:
                st.info("✅ Found in UNDER PACKING. Final qty auto-load ho gayi (aap edit bhi kar sakte ho).")
                try:
                    sizes = json.loads(under.get("final_qty_json") or "{}")
                    if not isinstance(sizes, dict):
                        sizes = {}
                except Exception:
                    sizes = {}

        st.markdown("<div style='height:6px'></div>", unsafe_allow_html=True)

        c4, c5 = st.columns([1.2, 2.0])
        with c4:
            stock_number = st.text_input("Stock Number *", key="rs_stock_number", placeholder="e.g. RS-0001")
        with c5:
            st.caption("Stock Number lot/sub ke baad table me show hoga.")

        st.markdown("#### Final Packed Photo *")
        ready_photo = st.file_uploader(
            "Upload Final Packed Mala Photo",
            type=["jpg", "jpeg", "png", "webp"],
            key="rs_ready_photo"
        )

        st.markdown("#### Final Size-wise Quantity *")
        final_qty = {}

        if lot and sub and under and sizes:
            cols = st.columns(3)
            for i, k in enumerate(sorted(sizes.keys(), key=lambda x: int(x) if str(x).isdigit() else str(x))):
                with cols[i % 3]:
                    default_val = str(sizes.get(k, ""))
                    q = st.text_input(f"Size {k} Qty *", key=f"rs_qty_{k}", value=default_val, placeholder="number")
                    if (q or "").strip().isdigit():
                        final_qty[str(k)] = int(q.strip())
        elif lot and sub and under and not sizes:
            st.warning("⚠️ Under Packing me final_qty_json blank hai. (Isko pehle fix karo)")
        else:
            st.caption("Lot/Sub enter karo — under packing se sizes auto aa jayenge.")

        st.markdown("<div style='height:10px'></div>", unsafe_allow_html=True)
        add_btn = st.button("Add to Ready Stock ✅", type="primary", use_container_width=True)

        if add_btn:
            errors = []
            if not lot or lot != (lot_txt or "").strip():
                errors.append("Lot me sirf numbers allowed hain.")
            if not sub:
                errors.append("Sub Lot required hai.")
            if not stock_number.strip():
                errors.append("Stock Number required hai.")
            if not ready_photo:
                errors.append("Final packed photo required hai.")
            if not under:
                errors.append("Ye Lot/Sub UNDER PACKING me nahi mila (add not allowed).")
            if under and sizes:
                if len(final_qty) != len(sizes):
                    errors.append("Sab sizes ki final qty fill karo.")
            else:
                errors.append("Final qty sizes load nahi hue.")

            if errors:
                st.error("❌ Please fix:\n\n- " + "\n- ".join(errors))
            else:
                app_dir = os.path.dirname(os.path.dirname(__file__))
                _, photo_dir, _, _ = get_paths(app_dir)
                photo_path = save_photo(ready_photo, photo_dir, lot, sub)

                payload = {
                    "lot_number": lot,
                    "sub_lot_number": sub,
                    "stock_number": stock_number.strip(),
                    "ready_date": ready_date.isoformat(),
                    "final_qty_json": json.dumps(final_qty),
                }
                upsert_ready_stock(engine, payload)

                # ✅ SAFETY CLEANUPS
                _cleanup_sm_due(engine, lot, sub)

                # ✅ if karkhana worker involved, store worker fields + close history + clear current lot
                _update_lots_master_worker_fields_for_karkhana(engine, lot, sub)
                _close_karkhana_history_and_clear_worker(engine, lot, sub, ready_date.isoformat())

                # remove from under_packing
                _delete_under_packing_row(engine, lot, sub)

                # lots_master update (same as yours)
                with engine.begin() as conn:
                    conn.execute(text("""
                        UPDATE lots_master
                        SET
                            stage='READY STOCK',
                            ready_stock_date=:rd,
                            ready_stock_number=:sn,
                            ready_stock_final_qty_json=:fq,
                            sample_photo_path=:pp
                        WHERE lot_number=:lot AND sub_lot_number=:sub
                    """), {
                        "rd": ready_date.isoformat(),
                        "sn": stock_number.strip(),
                        "fq": json.dumps(final_qty),
                        "pp": photo_path,
                        "lot": lot,
                        "sub": sub,
                    })

                st.session_state.rs_flash = f"✅ Added to Ready Stock: **{lot}/{sub}** (Stock: **{stock_number.strip()}**)"
                st.rerun()

        st.divider()
        st.markdown("### Ready Stock Table")

        rows = fetch_ready_stock(engine, limit=200000)
        if not rows:
            st.info("Ready Stock empty hai.")
            return

        df = pd.DataFrame(rows)
        df["Lot / Sub"] = df["lot_number"].astype(str) + " / " + df["sub_lot_number"].astype(str)
        df["Final Qty"] = df["final_qty_json"].apply(_size_singleline)
        df["Rate"] = df["size_wise_rate_json"].apply(_size_singleline)

        show_cols = ["Lot / Sub", "stock_number", "ready_date", "Final Qty", "Rate"]
        for c in show_cols:
            if c not in df.columns:
                df[c] = ""

        grid = df[show_cols].rename(columns={
            "stock_number": "Stock Number",
            "ready_date": "Ready Date",
        }).head(800)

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
            lot2, sub2 = [x.strip() for x in lot_sub.split("/", 1)]
            last_key = st.session_state.get("rs_last_open", None)
            cur_key = f"{lot2}__{sub2}"
            if last_key != cur_key:
                st.session_state.rs_last_open = cur_key
                show_lot_dialog(engine, lot2, sub2)
        else:
            st.session_state.pop("rs_last_open", None)

    # =========================================================
    # TAB 2
    # =========================================================
    with tab2:
        st.markdown("### Add Price (Size-wise Rate)")

        if "rp_nonce" not in st.session_state:
            st.session_state.rp_nonce = 1
        if "rp_flash" not in st.session_state:
            st.session_state.rp_flash = None

        if st.session_state.rp_flash:
            st.success(st.session_state.rp_flash)
            st.session_state.rp_flash = None
            st.divider()

        c1, c2 = st.columns([1.0, 1.0])
        with c1:
            lot_txt2 = st.text_input("Lot * (numbers)", key=f"rp_lot__{st.session_state.rp_nonce}")
        with c2:
            sub_txt2 = st.text_input("Sub Lot * (numbers)", key=f"rp_sub__{st.session_state.rp_nonce}")

        lot2 = _digits(lot_txt2).strip()
        sub2 = _digits(sub_txt2).strip()

        rr = None
        sizes2 = {}
        if lot2 and sub2:
            rr = _fetch_ready_row(engine, lot2, sub2)
            if not rr:
                st.warning("⚠️ Ye Lot/Sub READY STOCK me nahi mila.")
            else:
                try:
                    sizes2 = json.loads(rr.get("final_qty_json") or "{}")
                    if not isinstance(sizes2, dict):
                        sizes2 = {}
                except Exception:
                    sizes2 = {}

                if not sizes2:
                    st.warning("⚠️ Ready stock me final_qty_json blank hai. (sizes auto nahi aa sakte)")
                else:
                    st.info("✅ Sizes auto loaded from Ready Stock. Ab sirf rate fill karo.")

        rate_dict = {}
        if rr and sizes2:
            st.markdown("#### Size-wise Rate *")
            cols = st.columns(3)
            for i, k in enumerate(sorted(sizes2.keys(), key=lambda x: int(x) if str(x).isdigit() else str(x))):
                with cols[i % 3]:
                    default_rate = ""
                    try:
                        old_rates = json.loads(rr.get("size_wise_rate_json") or "{}")
                        if isinstance(old_rates, dict) and str(k) in old_rates:
                            default_rate = str(old_rates.get(str(k), ""))
                    except Exception:
                        default_rate = ""

                    rtxt = st.text_input(
                        f"Size {k} Rate *",
                        key=f"rp_rate_{k}__{st.session_state.rp_nonce}",
                        value=default_rate,
                        placeholder="e.g. 2.5"
                    )
                    try:
                        if (rtxt or "").strip() != "":
                            rate_dict[str(k)] = float(rtxt.strip())
                    except Exception:
                        pass

        save_rate = st.button("Save Price ✅", type="primary", use_container_width=True)

        if save_rate:
            errors = []
            if not lot2 or lot2 != (lot_txt2 or "").strip():
                errors.append("Lot me sirf numbers allowed hain.")
            if not sub2:
                errors.append("Sub Lot required hai.")
            if not rr:
                errors.append("Ye Lot/Sub READY STOCK me nahi mila.")
            if rr and sizes2:
                if len(rate_dict) != len(sizes2):
                    errors.append("Sab sizes ki rate fill karo (valid numbers).")
            else:
                errors.append("Sizes auto load nahi hue.")

            if errors:
                st.error("❌ Please fix:\n\n- " + "\n- ".join(errors))
            else:
                update_ready_stock_rate(engine, lot2, sub2, rate_dict)

                with engine.begin() as conn:
                    conn.execute(text("""
                        UPDATE lots_master
                        SET ready_stock_rate_json=:rj
                        WHERE lot_number=:lot AND sub_lot_number=:sub
                    """), {
                        "rj": json.dumps(rate_dict),
                        "lot": lot2,
                        "sub": sub2
                    })

                st.session_state.rp_flash = "✅ Rate updated successfully."
                st.session_state.rp_nonce += 1
                st.rerun()