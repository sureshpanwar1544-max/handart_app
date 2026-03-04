# ui/components.py
import json
import streamlit as st
from core.db import fetch_lot_detail
from core.helpers import passport_photo, size_qty_lines
import streamlit.components.v1 as components

def load_css(css_path: str):
    try:
        with open(css_path, "r", encoding="utf-8") as f:
            st.markdown(f"<style>{f.read()}</style>", unsafe_allow_html=True)
    except Exception:
        pass

def get_qp() -> dict:
    try:
        return dict(st.query_params)
    except Exception:
        return {k: (v[0] if isinstance(v, list) and v else v) for k, v in st.experimental_get_query_params().items()}

def clear_qp():
    try:
        st.query_params.clear()
    except Exception:
        st.experimental_set_query_params()

def _rate_singleline(v):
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

def show_lot_dialog(engine, lot: str, sub: str):
    @st.dialog("Lot Details")
    def _dlg():
        d = fetch_lot_detail(engine, lot, sub)
        if not d:
            st.error("Lot not found.")
            return

        st.markdown("## Lot Detail")

        a, b = st.columns(2)
        a.markdown(f"**Lot Number:** {d.get('lot_number')}")
        b.markdown(f"**Sub Lot Number:** {d.get('sub_lot_number')}")

        c1, c2, c3 = st.columns(3)
        c1.markdown(f"**Stage:** {d.get('stage')}")
        c2.markdown(f"**Date in Stock:** {d.get('stock_date')}")
        c3.markdown(f"**Total Lots:** {d.get('total_lots')}")

        st.divider()

        c4, c5, c6 = st.columns(3)
        c4.markdown(f"**Mala Type:** {d.get('mala_type')}")
        c5.markdown(f"**Thread Type:** {d.get('thread_type')}")
        c6.markdown(f"**Ladi:** {d.get('ladi')}")

        c7, _ = st.columns(2)
        c7.markdown(f"**Size Label:** {d.get('size_label') or ''}")

        st.markdown("### Size-wise Quantity")
        lines = size_qty_lines(d.get("size_quantities_json"))
        if lines:
            for ln in lines:
                st.write(ln)
        else:
            st.write("")

        # ✅ EXTRA DETAILS only if stage is NOT RAW
        stage = (d.get("stage") or "").strip().upper()
        if stage and stage != "RAW":
            st.divider()
            st.markdown("### Mala Assign Details")

            st.markdown(f"**Mala Given Date:** {d.get('mala_given_date') or ''}")
            st.markdown(f"**Mala Worker:** {(d.get('mala_worker_name') or '')} ({d.get('mala_worker_mobile') or ''})")
            st.markdown(f"**Mala Lot Weight:** {d.get('mala_lot_weight') or ''}")
            st.markdown(f"**Mala Time Period:** {d.get('mala_time_period') or ''}")
            st.markdown(f"**Mala Rate:** {_rate_singleline(d.get('mala_rate_json'))}")

            # submit info (if present)
            if (d.get("mala_submit_date") or d.get("mala_submit_weight") or d.get("mala_submit_qty_json")
                or d.get("mala_submit_period_days") is not None):
                st.divider()
                st.markdown("### Mala Submit Details")
                st.markdown(f"**Mala Submit Date:** {d.get('mala_submit_date') or ''}")
                st.markdown(f"**Mala Submit Weight:** {d.get('mala_submit_weight') or ''}")
                st.markdown(f"**Mala Submit Qty:** {_rate_singleline(d.get('mala_submit_qty_json'))}")
                st.markdown(f"**Mala Submit Period (days):** {d.get('mala_submit_period_days') or ''}")

            # due status (if columns exist)
            if ("sm_due_stone" in d) or ("sm_due_mina" in d):
                st.divider()
                st.markdown("### Stone / Mina Status")
                st.markdown(f"**Stone:** {d.get('sm_due_stone') or ''}")
                st.markdown(f"**Mina:** {d.get('sm_due_mina') or ''}")

        if d.get("description"):
            st.markdown("### Description")
            st.write(d.get("description"))

                # ✅ Extra (MALA assign/submit) — only if stage != RAW
        stage = (d.get("stage") or "").strip().upper()
        if stage and stage != "RAW":
            # Assign info (if present)
            has_assign = any([
                (d.get("mala_given_date") or "").strip(),
                (d.get("mala_worker_name") or "").strip(),
                (d.get("mala_worker_mobile") or "").strip(),
                (str(d.get("mala_lot_weight") or "").strip()),
                (str(d.get("mala_time_period") or "").strip()),
                (d.get("mala_rate_json") or "").strip(),
            ])

            # Submit info (if present)
            has_submit = any([
                (d.get("mala_submit_date") or "").strip(),
                (str(d.get("mala_submit_weight") or "").strip()),
                (d.get("mala_submit_qty_json") or "").strip(),
                (str(d.get("mala_submit_period_days") or "").strip()),
                (d.get("sm_due_stone") or "").strip(),
                (d.get("sm_due_mina") or "").strip(),
            ])

            def _json_singleline(v):
                try:
                    import json
                    if not v:
                        return ""
                    obj = json.loads(v) if isinstance(v, str) else v
                    if not isinstance(obj, dict):
                        return ""
                    parts = []
                    for k in sorted(obj.keys(), key=lambda x: int(x) if str(x).isdigit() else str(x)):
                        parts.append(f"{k}:{obj[k]}")
                    return " | ".join(parts)
                except Exception:
                    return ""

            if has_assign:
                st.divider()
                st.markdown("### MALA Assign Details")
                st.markdown(f"**Mala Given Date:** {d.get('mala_given_date') or ''}")
                st.markdown(f"**Mala Worker:** {d.get('mala_worker_name') or ''} ({d.get('mala_worker_mobile') or ''})")
                st.markdown(f"**Mala Given Weight:** {d.get('mala_lot_weight') or ''}")
                st.markdown(f"**Mala Time Period:** {d.get('mala_time_period') or ''}")
                st.markdown(f"**Size-wise Rate:** {_json_singleline(d.get('mala_rate_json') or '')}")

            if has_submit:
                st.divider()
                st.markdown("### MALA Submit Details")
                st.markdown(f"**Submit Date:** {d.get('mala_submit_date') or ''}")
                st.markdown(f"**Submit Weight:** {d.get('mala_submit_weight') or ''}")
                st.markdown(f"**Size-wise Received Qty:** {_json_singleline(d.get('mala_submit_qty_json') or '')}")
                st.markdown(f"**Given → Submit Days:** {d.get('mala_submit_period_days') or ''}")
                st.markdown(f"**STONE Due:** {d.get('sm_due_stone') or ''}")
                st.markdown(f"**MINA Due:** {d.get('sm_due_mina') or ''}")

                        # ✅ STONE submit details (if present)
            if (d.get("stone_submit_date") or d.get("stone_submit_weight") or d.get("stone_submit_qty_json")
                or d.get("stone_submit_period_days") is not None):
                st.divider()
                st.markdown("### Stone Submit Details")
                st.markdown(f"**Stone Submit Date:** {d.get('stone_submit_date') or ''}")
                st.markdown(f"**Stone Submit Weight:** {d.get('stone_submit_weight') or ''}")
                st.markdown(f"**Stone Submit Qty:** {_rate_singleline(d.get('stone_submit_qty_json'))}")
                st.markdown(f"**Stone Submit Period (days):** {d.get('stone_submit_period_days') or ''}")

            # ✅ MINA submit details (if present)
            if (d.get("mina_submit_date") or d.get("mina_submit_weight") or d.get("mina_submit_qty_json")
                or d.get("mina_submit_period_days") is not None):
                st.divider()
                st.markdown("### Mina Submit Details")
                st.markdown(f"**Mina Submit Date:** {d.get('mina_submit_date') or ''}")
                st.markdown(f"**Mina Submit Weight:** {d.get('mina_submit_weight') or ''}")
                st.markdown(f"**Mina Submit Qty:** {_rate_singleline(d.get('mina_submit_qty_json'))}")
                st.markdown(f"**Mina Submit Period (days):** {d.get('mina_submit_period_days') or ''}")


        st.markdown("### Photo")
        passport_photo(d.get("sample_photo_path"))

        st.caption(f"Created At: {d.get('created_at')}")

    _dlg()

def show_photo_dialog(engine, lot: str, sub: str):
    @st.dialog("Photo")
    def _pdlg():
        d = fetch_lot_detail(engine, lot, sub)
        if not d:
            st.error("Lot not found.")
            return
        st.markdown(f"**Lot:** {lot}")
        st.markdown(f"**Sub Lot:** {sub}")
        passport_photo(d.get("sample_photo_path"))
    _pdlg()

def enable_enter_to_next():
    components.html(
        """
        <script>
        (function() {
          const root = window.parent.document;
          if (root.__enterNextInstalled) return;
          root.__enterNextInstalled = true;

          root.addEventListener('keydown', function(e) {
            if (e.key !== 'Enter') return;

            const tag = (e.target && e.target.tagName)
              ? e.target.tagName.toLowerCase()
              : '';

            if (!['input','textarea','select'].includes(tag)) return;

            e.preventDefault();

            const fields = Array.from(
              root.querySelectorAll('input, textarea, select')
            ).filter(el => !el.disabled && el.offsetParent !== null);

            const i = fields.indexOf(e.target);
            if (i >= 0 && i < fields.length - 1) {
              fields[i+1].focus();
            }
          }, true);
        })();
        </script>
        """,
        height=0,
    )

def show_worker_dialog(engine, mobile: str):
    from core.workers import fetch_worker_by_mobile

    @st.dialog("Worker Details")
    def _dlg():
        w = fetch_worker_by_mobile(engine, mobile)
        if not w:
            st.error("Worker not found.")
            return

        name = (w.get("full_name") or "").strip()
        mob = (w.get("mobile") or "").strip()
        grade = (w.get("worker_rating") or "").strip()

        wt = " - ".join([x for x in [w.get("work_type1"), w.get("work_type2"), w.get("work_type3")] if x])
        addr = " ".join([x for x in [(w.get("add1") or "").strip(), (w.get("add2") or "").strip()] if x]).strip()

        st.markdown(
            f"""
            <div style="
                border:1px solid rgba(120,120,120,0.25);
                border-radius:14px;
                padding:12px 14px;
                background:rgba(120,120,120,0.06);
                margin-bottom:10px;
            ">
                <div style="font-size:18px; font-weight:800;">👤 {name}</div>
                <div style="margin-top:6px; font-size:14px;">
                    <b>Mobile:</b> {mob}
                    &nbsp;&nbsp; | &nbsp;&nbsp;
                    <b>Grade:</b> {grade}
                </div>
                <div style="margin-top:6px; font-size:14px;">
                    <b>Work Types:</b> {wt}
                </div>
                <div style="margin-top:6px; font-size:14px;">
                    <b>Address:</b> {addr}
                </div>
            </div>
            """,
            unsafe_allow_html=True,
        )

        st.divider()

        c1, c2 = st.columns(2)
        with c1:
            st.markdown(f"**Aadhar:** {w.get('aadhar') or ''}")
            st.markdown(f"**Whatsapp:** {w.get('whatsapp_number') or ''}")
        with c2:
            st.markdown(f"**Alternate:** {w.get('alternate_number') or ''}")
            st.markdown(f"**Reference:** {w.get('reference_person') or ''}")

        st.divider()

        c3, c4 = st.columns(2)
        with c3:
            st.markdown(f"**Husband Name:** {w.get('husband_name') or ''}")
        with c4:
            st.markdown(f"**Father Name:** {w.get('father_name') or ''}")

        st.divider()

        st.markdown(f"**Current Lot:** {w.get('current_lot') or ''}")
        st.markdown(f"**Current Lot Type:** {w.get('current_lot_type') or ''}")
        st.markdown(f"**Status:** {w.get('status') or ''}")
        st.markdown(f"**Last Active Date:** {w.get('last_active_lot') or ''}")

        st.caption(f"Created At: {w.get('created_at') or ''}")

    _dlg()
