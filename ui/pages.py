# ui/pages.py  (ONLY changes inside page_lots_master section; full file replace recommended)
import json
import uuid
import pandas as pd
import streamlit as st
from datetime import date, datetime
from ui.components import enable_enter_to_next

from core.db import (
    save_photo,
    insert_raw_lot,
    update_existing_lot,
    fetch_raw_stock,
    fetch_lots_master,
)
from core.helpers import (
    parse_int_required,
    parse_int_optional,
    size_qty_singleline,
    unique_sorted,
)
from core.io_utils import (
    safe_filename,
    export_df_to_excel_bytes,
    upsert_lots_master,
    upsert_raw_stock,
)
from core.backup import list_backup_files, restore_db_from_backup
from ui.components import show_lot_dialog, show_photo_dialog


# -----------------------------
# Home
# -----------------------------
def page_home():
    st.markdown("# Gajanand Manufacturers Software")
    st.write("Left menu se module select karo.")
    st.info("Start: Raw Stock Entry → Save → Raw Stock Table / Lots Master me View/Photo click karo.")


# -----------------------------
# Raw Stock Entry
# -----------------------------
def page_raw_entry(engine, photo_dir: str):
    st.markdown("# Raw Stock Entry")
    st.caption("Tip: Next field me move karne ke liye **Tab** use karo (Streamlit me Enter-to-next native nahi hota).")

    enable_enter_to_next()   # ✅ ONE LINE, CLEAN

    if "raw_nonce" not in st.session_state:
        st.session_state.raw_nonce = "raw0"
    if "raw_uploader_key" not in st.session_state:
        st.session_state.raw_uploader_key = "raw_photo_1"

    def k(name: str) -> str:
        return f"{st.session_state.raw_nonce}__{name}"

    def request_raw_reset():
        st.session_state.raw_nonce = f"raw_{uuid.uuid4().hex}"
        st.session_state.raw_uploader_key = f"raw_photo_{uuid.uuid4().hex}"

    col1, col2, col3 = st.columns(3)

    with col1:
        lot_number = st.text_input(
            "Lot Number * (numbers only)",
            placeholder="e.g. 101",
            key=k("lot_number"),
        )

        total_lots_txt = st.text_input(
            "Total Lots * (numbers only)",
            placeholder="e.g. 10",
            key=k("total_lots_txt"),
        )

        stock_date = st.date_input(
            "Date in Stock",
            value=date.today(),
            key=k("stock_date"),
        )

    with col2:
        sub_lot_container = st.empty()

        ladi_txt = st.text_input(
            "Ladi (number, optional)",
            placeholder="number",
            key=k("ladi_txt"),
        )

        size_label = st.selectbox(
            "Size (optional)",
            options=["", "choti", "medium", "badi"],
            index=0,
            key=k("size_label"),
        )

    total_now = (st.session_state.get(k("total_lots_txt"), "") or "").strip()

    if total_now.isdigit() and int(total_now) > 0:
        total_val = int(total_now)
        sub_options = [str(i) for i in range(1, total_val + 1)]

        sub_lot_number = sub_lot_container.selectbox(
            "Sub Lot Number * (1 to Total Lots)",
            options=sub_options,
            index=0,
            key=k("sub_lot_number"),
        )
    else:
        sub_lot_number = sub_lot_container.text_input(
            "Sub Lot Number *",
            placeholder="Sub lot number",
            key=k("sub_lot_number"),
            disabled=True,
        )

    with col3:
        sample_photo = st.file_uploader(
            "Mala Sample Photo (jpg/png/webp)",
            type=["jpg", "jpeg", "png", "webp"],
            key=st.session_state.raw_uploader_key,
        )

        mala_options = ["mala", "hasli", "kandora", "payal", "kada", "mukut", "other"]
        mala_type_sel = st.selectbox(
            "Mala Type *",
            options=mala_options,
            index=0,
            key=k("mala_type_sel"),
        )

        mala_type_other = ""
        if mala_type_sel == "other":
            mala_type_other = st.text_input(
                "Other Mala Type *",
                placeholder="type here",
                key=k("mala_type_other"),
            )

        thread_options = ["nylon", "white dhaga", "tar", "other"]
        thread_type_sel = st.selectbox(
            "Thread Type *",
            options=thread_options,
            index=0,
            key=k("thread_type_sel"),
        )

        thread_type_other = ""
        if thread_type_sel == "other":
            thread_type_other = st.text_input(
                "Other Thread Type *",
                placeholder="type here",
                key=k("thread_type_other"),
            )

    st.markdown("### Size-wise Quantity (Required)")
    sizes_count_txt = st.text_input(
        "Kitne sizes hain? *",
        placeholder="e.g. 3",
        key=k("sizes_count_txt"),
    )

    size_qty = {}
    sizes_ok, sizes_count, sizes_err = parse_int_required("Sizes count", sizes_count_txt)

    if sizes_ok and sizes_count is not None and sizes_count > 0:
        cols = st.columns(3)
        for i in range(1, sizes_count + 1):
            with cols[(i - 1) % 3]:
                qtxt = st.text_input(
                    f"Size {i} quantity *",
                    placeholder="number",
                    key=k(f"qty_{i}"),
                )
                okq, qval, _ = parse_int_required(f"Size {i} quantity", qtxt)
                if okq and qval is not None:
                    size_qty[str(i)] = qval
    elif sizes_ok and sizes_count == 0:
        st.warning("Sizes count 0 nahi ho sakta. Kam se kam 1 size chahiye.")
    elif not sizes_ok and sizes_count_txt.strip() != "":
        st.warning(sizes_err)

    description = st.text_area(
        "Description (optional)",
        key=k("description"),
    )

    st.divider()
    submit = st.button(
        "Submit Raw Stock Entry ✅",
        type="primary",
        key=k("submit_btn"),
    )

    flash = st.session_state.pop("raw_flash", None)
    if flash:
        if flash.get("type") == "saved":
            st.success(
                f"✅ Saved Successfully!\n\n"
                f"Lot: **{flash['lot']}** | Sub Lot: **{flash['sub']}**\n\n"
                f"Entry added successfully."
            )
        elif flash.get("type") == "updated":
            st.success(
                f"✅ Updated Successfully!\n\n"
                f"Lot: **{flash['lot']}** | Sub Lot: **{flash['sub']}**\n\n"
                f"Existing entry updated successfully."
            )

    if "pending_update_payload" in st.session_state:
        st.warning("⚠️ Ye Lot Number + Sub Lot Number already exists. Update karna hai?")

        cA, cB = st.columns(2)

        if cA.button("✅ Update Existing Lot", type="primary", key="raw_update_existing"):
            try:
                p = st.session_state.pending_update_payload
                update_existing_lot(engine, p)

                st.session_state.raw_flash = {
                    "type": "updated",
                    "lot": p["lot_number"],
                    "sub": p["sub_lot_number"],
                }
                st.session_state.pop("pending_update_payload", None)

                request_raw_reset()
                st.rerun()
            except Exception as ex:
                st.error(f"❌ Update failed: {ex}")

        if cB.button("❌ Cancel", key="raw_update_cancel"):
            st.session_state.pop("pending_update_payload", None)
            st.info("Cancelled. Data save/update nahi hua.")
            request_raw_reset()
            st.rerun()

    if not submit:
        return

    errors = []
    lot_number_clean = (lot_number or "").strip()
    sub_lot_clean = (sub_lot_number or "").strip()

    if not lot_number_clean:
        errors.append("Lot Number required hai.")
    elif not lot_number_clean.isdigit():
        errors.append("Lot Number me sirf number allowed hai.")

    ok_total, total_lots, err_total = parse_int_required("Total Lots", total_lots_txt)
    if not ok_total:
        errors.append(err_total)

    if not sub_lot_clean:
        errors.append("Sub Lot Number required hai.")
    else:
        if not sub_lot_clean.isdigit():
            errors.append("Sub Lot Number me sirf number allowed hai.")
        elif ok_total and total_lots is not None:
            if int(sub_lot_clean) > int(total_lots):
                errors.append("Sub Lot Number, Total Lots se bada nahi ho sakta.")

    ok_ladi, ladi, err_ladi = parse_int_optional("Ladi", ladi_txt)
    if not ok_ladi:
        errors.append(err_ladi)

    mala_type = (mala_type_other or "").strip() if mala_type_sel == "other" else mala_type_sel
    if mala_type_sel == "other" and not mala_type:
        errors.append("Other Mala Type required hai.")

    thread_type = (thread_type_other or "").strip() if thread_type_sel == "other" else thread_type_sel
    if thread_type_sel == "other" and not thread_type:
        errors.append("Other Thread Type required hai.")

    if not sizes_ok or sizes_count is None or sizes_count <= 0:
        errors.append("Sizes count valid number hona chahiye (>=1).")
    else:
        for i in range(1, sizes_count + 1):
            if str(i) not in size_qty:
                errors.append(f"Size {i} quantity required hai.")

    if errors:
        st.error("❌ Please fix these:\n\n- " + "\n- ".join(errors))
        return

    photo_path = save_photo(sample_photo, photo_dir, lot_number_clean, sub_lot_clean)

    payload = {
        "lot_number": lot_number_clean,
        "sub_lot_number": sub_lot_clean,
        "total_lots": int(total_lots),
        "stock_date": stock_date.isoformat(),
        "sample_photo_path": photo_path,
        "mala_type": mala_type,
        "thread_type": thread_type,
        "ladi": int(ladi) if ladi is not None else None,
        "size_label": size_label.strip() if size_label else None,
        "size_quantities_json": json.dumps(size_qty),
        "description": (description or "").strip() or None,
        "created_at": datetime.now().isoformat(timespec="seconds"),
    }

    try:
        insert_raw_lot(engine, payload)
        st.session_state.raw_flash = {"type": "saved", "lot": lot_number_clean, "sub": sub_lot_clean}
        request_raw_reset()
        st.rerun()

    except Exception as e:
        msg = str(e)
        if "UNIQUE constraint failed" in msg:
            st.session_state.pending_update_payload = payload
            st.rerun()
        else:
            st.error(f"❌ Error: {e}")


# -----------------------------
# Raw Stock Table
# -----------------------------
def page_raw_table(engine):
    st.markdown("# Raw Stock Table")

    rows = fetch_raw_stock(engine)
    if not rows:
        st.info("Raw stock empty hai.")
        return

    df = pd.DataFrame(rows)

    st.markdown("### Filters")
    f1, f2, f3, f4 = st.columns(4)

    mala_vals = unique_sorted(df["mala_type"].tolist())
    thread_vals = unique_sorted(df["thread_type"].tolist())
    ladi_vals = unique_sorted(df["ladi"].dropna().tolist())
    total_vals = unique_sorted(df["total_lots"].dropna().tolist())

    with f1:
        mala_sel = st.multiselect("Mala Type", mala_vals, default=[])
    with f2:
        thread_sel = st.multiselect("Thread Type", thread_vals, default=[])
    with f3:
        ladi_sel = st.multiselect("Ladi", ladi_vals, default=[])
    with f4:
        total_sel = st.multiselect("Total Lots", total_vals, default=[])

    dates = [d for d in df["stock_date"].tolist() if d]
    min_d = date.fromisoformat(min(dates)) if dates else date.today()
    max_d = date.fromisoformat(max(dates)) if dates else date.today()

    d1, d2 = st.columns(2)
    with d1:
        d_from = st.date_input("Stock Date From", value=min_d, key="raw_from")
    with d2:
        d_to = st.date_input("Stock Date To", value=max_d, key="raw_to")

    fdf = df.copy()
    if mala_sel:
        fdf = fdf[fdf["mala_type"].isin(mala_sel)]
    if thread_sel:
        fdf = fdf[fdf["thread_type"].isin(thread_sel)]
    if ladi_sel:
        fdf = fdf[fdf["ladi"].isin(ladi_sel)]
    if total_sel:
        fdf = fdf[fdf["total_lots"].isin(total_sel)]

    def in_range_stock(x):
        try:
            dx = date.fromisoformat(x)
            return d_from <= dx <= d_to
        except Exception:
            return True

    fdf = fdf[fdf["stock_date"].apply(in_range_stock)]

    q = st.text_input("Search Lot/Sub (e.g. 11 or 11/2 or 11 2)", key="raw_search").strip().lower()
    if q:
        q2 = q.replace("/", " ").replace("-", " ").strip()
        parts = [p for p in q2.split() if p]

        if len(parts) >= 2:
            lot_q, sub_q = parts[0], parts[1]
            fdf = fdf[
                fdf["lot_number"].astype(str).str.lower().str.contains(lot_q, na=False) &
                fdf["sub_lot_number"].astype(str).str.lower().str.contains(sub_q, na=False)
            ]
        else:
            fdf = fdf[
                fdf["lot_number"].astype(str).str.lower().str.contains(q, na=False) |
                fdf["sub_lot_number"].astype(str).str.lower().str.contains(q, na=False)
            ]

    st.caption(f"Showing: {len(fdf)} / {len(df)}")
    st.divider()

    show_cols = [
        "lot_number", "sub_lot_number",
        "total_lots", "stock_date",
        "mala_type", "thread_type",
        "ladi", "added_at"
    ]

    grid_df = fdf.copy()
    for c in show_cols:
        if c not in grid_df.columns:
            grid_df[c] = ""

    grid_df = grid_df[show_cols].rename(columns={
        "lot_number": "Lot",
        "sub_lot_number": "Sub",
        "total_lots": "Total Lots",
        "stock_date": "Stock Date",
        "mala_type": "Mala Type",
        "thread_type": "Thread Type",
        "ladi": "Ladi",
        "added_at": "Added At",
    })

    grid_df.insert(0, "Lot / Sub", grid_df["Lot"].astype(str) + " / " + grid_df["Sub"].astype(str))
    grid_df = grid_df.drop(columns=["Lot", "Sub"])

    grid_show = grid_df.head(500)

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
        lot, sub = [x.strip() for x in lot_sub.split("/")]

        last_key = st.session_state.get("raw_last_open", None)
        cur_key = f"{lot}__{sub}"

        if last_key != cur_key:
            st.session_state.raw_last_open = cur_key
            show_photo_dialog(engine, lot, sub)
    else:
        st.session_state.pop("raw_last_open", None)


# -----------------------------
# Lots Master
# -----------------------------
def page_lots_master(engine):
    st.markdown("# Lots Master (All Lots)")

    rows = fetch_lots_master(engine)
    if not rows:
        st.info("Lots master empty hai.")
        return

    df = pd.DataFrame(rows)

    st.markdown("### Filters")
    f1, f2, f3, f4 = st.columns(4)

    stage_vals = unique_sorted(df.get("stage", []).tolist()) if "stage" in df.columns else []
    mala_vals = unique_sorted(df.get("mala_type", []).tolist()) if "mala_type" in df.columns else []
    thread_vals = unique_sorted(df.get("thread_type", []).tolist()) if "thread_type" in df.columns else []
    size_label_vals = unique_sorted(df.get("size_label", []).tolist()) if "size_label" in df.columns else []

    with f1:
        stage_sel = st.multiselect("Stage", stage_vals, default=[])
    with f2:
        mala_sel = st.multiselect("Mala Type", mala_vals, default=[])
    with f3:
        thread_sel = st.multiselect("Thread Type", thread_vals, default=[])
    with f4:
        size_label_sel = st.multiselect("Size Label", size_label_vals, default=[])

    g1, g2, g3, g4 = st.columns(4)
    ladi_vals = unique_sorted(df["ladi"].dropna().tolist()) if "ladi" in df.columns else []
    total_vals = unique_sorted(df["total_lots"].dropna().tolist()) if "total_lots" in df.columns else []

    with g1:
        ladi_sel = st.multiselect("Ladi", ladi_vals, default=[])
    with g2:
        total_sel = st.multiselect("Total Lots", total_vals, default=[])
    with g3:
        desc_has = st.selectbox("Description", ["All", "Only with description", "Only blank"], index=0)
    with g4:
        photo_has = st.selectbox("Photo", ["All", "Only with photo", "Only no photo"], index=0)

    dates = [d for d in df["stock_date"].tolist() if d] if "stock_date" in df.columns else []
    min_d = date.fromisoformat(min(dates)) if dates else date.today()
    max_d = date.fromisoformat(max(dates)) if dates else date.today()

    d1, d2 = st.columns(2)
    with d1:
        d_from = st.date_input("Stock Date From", value=min_d, key="lm_from")
    with d2:
        d_to = st.date_input("Stock Date To", value=max_d, key="lm_to")

    fdf = df.copy()

    if stage_sel and "stage" in fdf.columns:
        fdf = fdf[fdf["stage"].isin(stage_sel)]
    if mala_sel and "mala_type" in fdf.columns:
        fdf = fdf[fdf["mala_type"].isin(mala_sel)]
    if thread_sel and "thread_type" in fdf.columns:
        fdf = fdf[fdf["thread_type"].isin(thread_sel)]
    if size_label_sel and "size_label" in fdf.columns:
        fdf = fdf[fdf["size_label"].isin(size_label_sel)]
    if ladi_sel and "ladi" in fdf.columns:
        fdf = fdf[fdf["ladi"].isin(ladi_sel)]
    if total_sel and "total_lots" in fdf.columns:
        fdf = fdf[fdf["total_lots"].isin(total_sel)]

    if "description" not in fdf.columns:
        fdf["description"] = ""
    if desc_has == "Only with description":
        fdf = fdf[(fdf["description"].fillna("").str.strip() != "")]
    elif desc_has == "Only blank":
        fdf = fdf[(fdf["description"].fillna("").str.strip() == "")]

    if "sample_photo_path" not in fdf.columns:
        fdf["sample_photo_path"] = ""
    if photo_has == "Only with photo":
        fdf = fdf[(fdf["sample_photo_path"].fillna("").str.strip() != "")]
    elif photo_has == "Only no photo":
        fdf = fdf[(fdf["sample_photo_path"].fillna("").str.strip() == "")]

    def in_range(x):
        try:
            dx = date.fromisoformat(x)
            return d_from <= dx <= d_to
        except Exception:
            return True

    if "stock_date" in fdf.columns:
        fdf = fdf[fdf["stock_date"].apply(in_range)]

    if "size_quantities_json" not in fdf.columns:
        fdf["size_quantities_json"] = ""
    fdf["Size-wise Quantity"] = fdf["size_quantities_json"].apply(size_qty_singleline)

    for c in [
        "stone_size_qty_json", "stone_per_piece_json",
        "mina_size_qty_json", "mina_holes_per_piece_json",
    ]:
        if c not in fdf.columns:
            fdf[c] = ""

    fdf["Stone Size-wise Qty"] = fdf["stone_size_qty_json"].apply(size_qty_singleline)
    fdf["Stone Per Piece"] = fdf["stone_per_piece_json"].apply(size_qty_singleline)
    fdf["Mina Size-wise Qty"] = fdf["mina_size_qty_json"].apply(size_qty_singleline)
    fdf["Mina Holes/PC"] = fdf["mina_holes_per_piece_json"].apply(size_qty_singleline)

    q = st.text_input("Search Lot/Sub (e.g. 11 or 11/2 or 11 2)", key="lm_search").strip().lower()
    if q:
        q2 = q.replace("/", " ").replace("-", " ").strip()
        parts = [p for p in q2.split() if p]
        if len(parts) >= 2 and "lot_number" in fdf.columns and "sub_lot_number" in fdf.columns:
            lot_q, sub_q = parts[0], parts[1]
            fdf = fdf[
                fdf["lot_number"].astype(str).str.lower().str.contains(lot_q, na=False) &
                fdf["sub_lot_number"].astype(str).str.lower().str.contains(sub_q, na=False)
            ]
        else:
            if "lot_number" in fdf.columns and "sub_lot_number" in fdf.columns:
                fdf = fdf[
                    fdf["lot_number"].astype(str).str.lower().str.contains(q, na=False) |
                    fdf["sub_lot_number"].astype(str).str.lower().str.contains(q, na=False)
                ]

    st.caption(f"Showing: {len(fdf)} / {len(df)}")
    st.divider()

    # ✅ Added: stone/mina submit columns in grid
    show_cols = [
        "lot_number",
        "sub_lot_number",
        "stage",
        "total_lots",
        "stock_date",
        "mala_type",
        "thread_type",
        "ladi",
        "size_label",
        "Size-wise Quantity",
        "description",

        # Mala assign
        "mala_given_date",
        "mala_worker_name",
        "mala_worker_mobile",
        "mala_lot_weight",
        "mala_time_period",
        "mala_rate_json",

        # Mala submit + due status
        "mala_submit_date",
        "mala_submit_weight",
        "mala_submit_qty_json",
        "mala_submit_period_days",
        "mala_expected_labour",
        "mala_labour",
        "sm_due_stone",
        "sm_due_mina",

        # Stone assign
        "stone_given_date",
        "stone_worker_name",
        "stone_worker_mobile",
        "stone_lot_weight",
        "stone_time_period",
        "Stone Size-wise Qty",
        "Stone Per Piece",
        "stone_rate",

        # ✅ Stone submit
        "stone_submit_date",
        "stone_submit_weight",
        "stone_submit_qty_json",
        "stone_submit_period_days",
        "stone_expected_labour",
        "stone_labour",

        # Mina assign
        "mina_given_date",
        "mina_worker_name",
        "mina_worker_mobile",
        "mina_lot_weight",
        "mina_time_period",
        "mina_rate",
        "Mina Size-wise Qty",
        "Mina Holes/PC",

        # ✅ Mina submit
        "mina_submit_date",
        "mina_submit_weight",
        "mina_submit_qty_json",
        "mina_submit_period_days",
        "mina_expected_labour",
        "mina_labour",

        # Size snapshots display
       
     
                # ✅ READY STOCK (NEW)
        "ready_stock_date",
        "ready_stock_number",
        "ready_stock_final_qty_json",
        "ready_stock_rate_json",

        "total_labour",

        "created_at",
    ]

    grid_df = fdf.copy()
    for c in show_cols:
        if c not in grid_df.columns:
            grid_df[c] = ""

    grid_df = grid_df[show_cols].rename(columns={
        "lot_number": "Lot",
        "sub_lot_number": "Sub",
        "stage": "Stage",
        "total_lots": "Total Lots",
        "stock_date": "Stock Date",
        "mala_type": "Mala Type",
        "thread_type": "Thread Type",
        "ladi": "Ladi",
        "size_label": "Size Label",
        "description": "Description",

        "mala_given_date": "Mala Given Date",
        "mala_worker_name": "Mala Worker",
        "mala_worker_mobile": "Mala Worker Mobile",
        "mala_lot_weight": "Mala Lot Weight",
        "mala_time_period": "Time Period Given",
        "mala_rate_json": "Size-wise Rate",

        "mala_submit_date": "Mala Submit Date",
        "mala_submit_weight": "Mala Submit Weight",
        "mala_submit_qty_json": "Mala Received Qty",
        "mala_submit_period_days": "Mala Submit Days",
        "sm_due_stone": "STONE Status",
        "sm_due_mina": "MINA Status",

        "stone_given_date": "Stone Given",
        "stone_worker_name": "Stone Worker",
        "stone_worker_mobile": "Stone Mobile",
        "stone_lot_weight": "Stone Wt",
        "stone_time_period": "Stone Days",
        "stone_rate": "Stone Rate",

        "stone_submit_date": "Stone Submit Date",
        "stone_submit_weight": "Stone Submit Wt",
        "stone_submit_qty_json": "Stone Received Qty",
        "stone_submit_period_days": "Stone Submit Days",

        "mina_given_date": "Mina Given",
        "mina_worker_name": "Mina Worker",
        "mina_worker_mobile": "Mina Mobile",
        "mina_lot_weight": "Mina Wt",
        "mina_time_period": "Mina Days",
        "mina_rate": "Mina Rate",

        "mina_submit_date": "Mina Submit Date",
        "mina_submit_weight": "Mina Submit Wt",
        "mina_submit_qty_json": "Mina Received Qty",
        "mina_submit_period_days": "Mina Submit Days",

        "Stone Size-wise Qty": "STONE Size Qty",
        "Stone Per Piece": "STONE Per Piece",
        "Mina Size-wise Qty": "MINA Size Qty",
        "Mina Holes/PC": "MINA Holes/PC",

        "ready_stock_date": "READY Date",
        "ready_stock_number": "Stock No.",
        "ready_stock_final_qty_json": "READY Stock Qty",
        "ready_stock_rate_json": "Final Rate",

        "created_at": "Created At",
    })

    grid_df.insert(0, "Lot / Sub", grid_df["Lot"].astype(str) + " / " + grid_df["Sub"].astype(str))
    grid_df = grid_df.drop(columns=["Lot", "Sub"])

    max_rows = 500
    grid_show = grid_df.head(max_rows)

    st.caption(f"Showing in grid: {len(grid_show)} rows (max {max_rows})")

    event = st.dataframe(
        grid_show,
        use_container_width=True,
        hide_index=True,
        height=620,
        on_select="rerun",
        selection_mode="single-row",
    )

    sel = []
    try:
        sel = event.selection.rows
    except Exception:
        sel = []

    if sel:
        picked = grid_show.iloc[sel[0]]
        lot_sub = str(picked["Lot / Sub"])
        lot, sub = [x.strip() for x in lot_sub.split("/")]

        last_key = st.session_state.get("lm_last_open", None)
        cur_key = f"{lot}__{sub}"

        if last_key != cur_key:
            st.session_state.lm_last_open = cur_key
            show_lot_dialog(engine, lot, sub)
    else:
        st.session_state.pop("lm_last_open", None)
        st.caption("Tip: Row select/tick karo — popup auto open ho jayega.")


# -----------------------------
# Utilities
# -----------------------------
def page_utilities(engine, db_path: str, backup_dir: str):
    st.markdown("# Utilities: Backup / Export / Import")

    st.markdown("## A) Database Restore (backup se)")
    backups = list_backup_files(backup_dir)
    if not backups:
        st.info("No backups found in data/backups/")
    else:
        import os
        options = {os.path.basename(p): p for p in backups}
        sel_name = st.selectbox("Select backup file", list(options.keys()))
        sel_path = options[sel_name]

        st.warning("⚠️ Restore karne par current database replace ho jayega. (Safety backup auto banega: before_restore_*.db)")
        confirm = st.checkbox("Haan, main restore karna chahta hu (confirm)")

        if st.button("Restore Selected Backup ✅", type="primary", disabled=not confirm):
            try:
                restore_db_from_backup(engine, db_path, backup_dir, sel_path)
                st.success(f"✅ Restored from: {sel_name}")
                st.rerun()
            except Exception as e:
                st.error(f"❌ Restore failed: {e}")

    st.divider()

    st.markdown("## B) Export (CSV / Excel)")
    lm_rows = fetch_lots_master(engine, limit=500000)
    raw_rows = fetch_raw_stock(engine, limit=500000)

    lm_df = pd.DataFrame(lm_rows) if lm_rows else pd.DataFrame()
    raw_df = pd.DataFrame(raw_rows) if raw_rows else pd.DataFrame()

    c1, c2 = st.columns(2)
    with c1:
        if not raw_df.empty:
            st.download_button(
                "⬇️ Download Raw Stock CSV",
                data=raw_df.to_csv(index=False).encode("utf-8"),
                file_name=safe_filename(f"raw_stock_{date.today().isoformat()}.csv"),
                mime="text/csv",
            )
        else:
            st.info("Raw Stock empty, CSV export not available.")

    with c2:
        if not lm_df.empty:
            st.download_button(
                "⬇️ Download Lots Master CSV",
                data=lm_df.to_csv(index=False).encode("utf-8"),
                file_name=safe_filename(f"lots_master_{date.today().isoformat()}.csv"),
                mime="text/csv",
            )
        else:
            st.info("Lots Master empty, CSV export not available.")

    st.markdown("### Excel export (Both tables in 1 file)")
    if raw_df.empty and lm_df.empty:
        st.info("No data to export.")
    else:
        xlsx_bytes = export_df_to_excel_bytes({"raw_stock": raw_df, "lots_master": lm_df})
        st.download_button(
            "⬇️ Download Excel (raw_stock + lots_master)",
            data=xlsx_bytes,
            file_name=safe_filename(f"export_{date.today().isoformat()}.xlsx"),
            mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        )

    st.divider()

    st.markdown("## C) Import (CSV / Excel)")
    st.caption("Import me data **insert/update (upsert)** hoga. Same lot+sub hoga to update ho jayega.")

    st.markdown("### Option 1: Import Excel (recommended)")
    st.caption("Excel me sheet names: **lots_master** and/or **raw_stock**")
    up = st.file_uploader("Upload Excel (.xlsx)", type=["xlsx"], key="import_xlsx")

    if up is not None:
        try:
            xls = pd.ExcelFile(up)
            sheets = {name: xls.parse(name) for name in xls.sheet_names}

            did_any = False
            if "lots_master" in sheets and not sheets["lots_master"].empty:
                upsert_lots_master(engine, sheets["lots_master"])
                did_any = True
            if "raw_stock" in sheets and not sheets["raw_stock"].empty:
                upsert_raw_stock(engine, sheets["raw_stock"])
                did_any = True

            if not did_any:
                st.warning("Excel me 'lots_master' / 'raw_stock' sheets nahi mile ya empty hain.")
            else:
                st.success("✅ Import done (upsert).")
                st.rerun()

        except Exception as e:
            st.error(f"❌ Import failed: {e}")

    st.markdown("### Option 2: Import CSV (single table)")
    tab = st.radio("Which table to import?", ["lots_master", "raw_stock"], horizontal=True)
    up_csv = st.file_uploader("Upload CSV", type=["csv"], key="import_csv")

    if up_csv is not None:
        try:
            df_in = pd.read_csv(up_csv)
            if df_in.empty:
                st.warning("CSV empty hai.")
            else:
                if tab == "lots_master":
                    upsert_lots_master(engine, df_in)
                else:
                    upsert_raw_stock(engine, df_in)
                st.success("✅ CSV import done (upsert).")
                st.rerun()
        except Exception as e:
            st.error(f"❌ CSV import failed: {e}")
