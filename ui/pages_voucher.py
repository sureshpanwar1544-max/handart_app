# ui/pages_voucher.py
import streamlit as st
import streamlit.components.v1 as components
from sqlalchemy import text
import pandas as pd

from core.workers import normalize_mobile, normalize_aadhar, find_worker
from core.voucher import (
    pay_worker_and_create_voucher,
    ensure_workers_balance_column,
    fetch_voucher_history,
    fetch_all_vouchers,  # ✅ make sure you added this in core/voucher.py
)


def _digits(s: str) -> str:
    return "".join(ch for ch in (s or "") if ch.isdigit())


def _norm10(m: str) -> str:
    d = _digits(m)
    if len(d) > 10:
        d = d[-10:]
    return d


def _get_worker_balance(engine, mobile: str) -> float:
    ensure_workers_balance_column(engine)
    with engine.connect() as conn:
        r = conn.execute(
            text("SELECT COALESCE(balance,0) AS b FROM workers WHERE mobile=:m"),
            {"m": normalize_mobile(mobile)},
        ).mappings().first()
    return float((r or {}).get("b") or 0.0)


def _format_money(x) -> str:
    try:
        return f"{float(x):.2f}"
    except Exception:
        return "0.00"


def _payment_type_code_from_hi(ptype_hi: str) -> str:
    return {
        "माला लेबर": "MALA",
        "स्टोन लेबर": "STONE",
        "मीना लेबर": "MINA",
        "पैकिंग": "PACKING",
    }.get(ptype_hi, "OTHER")


def _payment_type_label_hi(code: str) -> str:
    code = (code or "").upper()
    return {
        "MALA": "माला लेबर",
        "STONE": "स्टोन लेबर",
        "MINA": "मीना लेबर",
        "PACKING": "पैकिंग",
    }.get(code, code or "—")


def _auto_vivran(code: str) -> str:
    code = (code or "").upper()
    return {
        "MALA": "माला लेबर भुगतान",
        "STONE": "स्टोन लेबर भुगतान",
        "MINA": "मीना लेबर भुगतान",
        "PACKING": "पैकिंग लेबर भुगतान",
    }.get(code, "लेबर भुगतान")


def _amount_to_words_en(n: float) -> str:
    try:
        n = float(n)
    except Exception:
        n = 0.0

    if n == 0:
        return "Zero only"

    ones = ["", "One", "Two", "Three", "Four", "Five", "Six", "Seven", "Eight", "Nine"]
    teens = [
        "Ten", "Eleven", "Twelve", "Thirteen", "Fourteen",
        "Fifteen", "Sixteen", "Seventeen", "Eighteen", "Nineteen"
    ]
    tens = ["", "", "Twenty", "Thirty", "Forty", "Fifty", "Sixty", "Seventy", "Eighty", "Ninety"]

    def two_digit(x: int) -> str:
        if x == 0:
            return ""
        if x < 10:
            return ones[x]
        if 10 <= x < 20:
            return teens[x - 10]
        return (tens[x // 10] + (" " + ones[x % 10] if x % 10 else "")).strip()

    def three_digit(x: int) -> str:
        h = x // 100
        r = x % 100
        out = ""
        if h:
            out += ones[h] + " Hundred"
        if r:
            out = (out + " " + two_digit(r)).strip()
        return out

    rupees = int(n)
    paise = int(round((n - rupees) * 100))

    parts = []
    crore = rupees // 10000000
    rupees %= 10000000
    lakh = rupees // 100000
    rupees %= 100000
    thousand = rupees // 1000
    rupees %= 1000
    rest = rupees

    if crore:
        parts.append(three_digit(crore) + " Crore")
    if lakh:
        parts.append(three_digit(lakh) + " Lakh")
    if thousand:
        parts.append(three_digit(thousand) + " Thousand")
    if rest:
        parts.append(three_digit(rest))

    words = (" ".join([p for p in parts if p]).strip() + " Rupees").strip()
    if paise:
        words += " and " + two_digit(paise) + " Paise"
    return words + " only"


def _brand_profile(brand_code: str) -> dict:
    brand_code = (brand_code or "").upper().strip()
    profiles = {
        "PRODUCTS": {
            "name": "Shri Gajanan Products",
            "tagline": "Manufacturer of Imitation",
            "addr": "Mahajan Mohalla, Vill. Kunthwa, Teh. Nathdwara, Distt. Rajsamand (Raj.)",
        },
        "MANUFACTURERS": {
            "name": "Shri Gajanan Manufacturers",
            "tagline": "Manufacturer of Imitation",
            "addr": "Mahajan Mohalla, Vill. Kunthwa, Teh. Nathdwara, Distt. Rajsamand (Raj.)",
        },
    }
    return profiles.get(brand_code, profiles["PRODUCTS"])


def _voucher_html(
    *,
    voucher_no: str,
    voucher_date: str,
    worker_name: str,
    worker_mobile: str,
    amount: float,
    amount_words: str,
    pay_type_hi: str,
    vivran: str,
    brand_code: str,
    auto_print: bool = False,
):
    amt = _format_money(amount)
    viv = vivran or ""

    bp = _brand_profile(brand_code)
    bname = bp["name"]
    btag = bp["tagline"]
    baddr = bp["addr"]

    auto_print_js = ""
    if auto_print:
        auto_print_js = """
<script>
  window.addEventListener("load", function(){
    setTimeout(function(){ window.print(); }, 250);
  });
</script>
"""

    return f"""
<!doctype html>
<html>
<head>
<meta charset="utf-8" />
<meta name="viewport" content="width=device-width, initial-scale=1" />
<style>
  :root {{
    --blue: #0b3d91;
    --border: #000;
  }}

  @page {{
    size: 220mm 110mm;
    margin: 0mm;
  }}

  html, body {{
    margin: 0;
    padding: 0;
    width: 220mm;
    height: 110mm;
    background: #fff;
    font-family: Arial, sans-serif;
  }}

  /* ✅ Print button slip ke just uper right */
  .topPrint {{
    width: 220mm;
    display: flex;
    justify-content: flex-end;
    padding: 4mm 5mm 0 5mm;
    box-sizing: border-box;
  }}
  .topPrint button {{
    padding: 10px 22px;
    border: 1px solid #00bFFF;
    background: #00bFFF;
    color: #fff
    cursor: pointer;
    font-size: 15px;
    border-radius: 10px;
    transition: 0.2s ease
  }}

  .toprint button:hover {{
  background: #00bFFF;
  }} 

  .page {{
    width: 220mm;
    height: 110mm;
    display: flex;
    align-items: center;
    justify-content: center;
    background: #fff;
  }}

  .slip {{
    width: 210mm;
    height: 97mm;
    box-sizing: border-box;
    border: 1px solid var(--border);
    padding: 5mm 5mm;
    overflow: hidden;
    background: #fff;
    transform: scale(0.87);
    transform-origin: right top;
  }}

  .blue {{ color: var(--blue); }}
  .val {{ font-weight: 700; }}

  .top {{
    display: flex;
    align-items: flex-start;
    justify-content: space-between;
    gap: 8mm;
  }}

  .brand {{
    font-weight: 900;
    font-size: 22px;
    line-height: 1.05;
  }}

  .brandWrap{{
    display:flex;
    flex-direction:column;
    gap: 1.2mm;
    min-width:0;
    max-width: 140mm;
  }}

  .tagline{{
    font-size: 12.5px;
    font-weight: 700;
    color:#222;
    line-height: 1.05;
  }}

  .addr{{
    font-size: 10.5px;
    color:#222;
    line-height: 1.15;
  }}

  .meta {{
    text-align: right;
    font-size: 12px;
    line-height: 1.4;
    white-space: nowrap;
  }}

  .meta .num {{
    font-size: 14px;
    font-weight: 900;
  }}

  .sentenceRow {{
    margin-top: 4mm;
    display: flex;
    justify-content: space-between;
    align-items: baseline;
    gap: 6mm;
  }}

  .sentence {{
    font-size: 13px;
    line-height: 1.25;
    flex: 1;
    min-width: 0;
  }}

  .words {{
    margin-top: 2.5mm;
    font-size: 12px;
    line-height: 1.2;
  }}

  .grid {{
    margin-top: 3mm;
    border: 1px solid var(--border);
    border-collapse: collapse;
    width: 100%;
    table-layout: fixed;
    font-size: 12px;
  }}

  .grid td {{
    border: 1px solid var(--border);
    padding: 2.2mm 2.2mm;
    vertical-align: top;
  }}

  .c1 {{ width: 70%; }}
  .c2 {{ width: 15%; text-align: center; }}
  .c3 {{ width: 15%; text-align: center; }}

  .rowHead td {{ font-weight: 700; }}

  .sumRight {{
    text-align: right;
    font-weight: 700;
  }}

  .signrow {{
    margin-top: 3mm;
    display: flex;
    justify-content: space-between;
    gap: 6mm;
  }}

  .sign {{
    flex: 1;
    text-align: center;
    font-size: 11px;
    padding-top: 7mm;
    box-sizing: border-box;
  }}

  .signMobile{{
    display:block;
    margin-top: 2mm;
    font-size: 10.5px;
    font-weight: 700;
  }}

  @media print {{
    .topPrint {{ display: none; }}
    * {{
      -webkit-print-color-adjust: exact;
      print-color-adjust: exact;
    }}
  }}
</style>
{auto_print_js}
</head>

<body>
  <div class="topPrint">
    <button onclick="window.print()">🖨 Print Voucher</button>
  </div>

  <div class="page">
    <div class="slip">
      <div class="top">
        <div class="brandWrap">
          <div class="brand blue">{bname}</div>
          <div class="tagline">{btag}</div>
          <div class="addr">{baddr}</div>
        </div>

        <div class="meta">
          <div>वा. सं.: <span class="num blue">{voucher_no}</span></div>
          <div>दिनांक: <span class="num blue">{voucher_date}</span></div>
        </div>
      </div>

      <div class="sentenceRow">
        <div class="sentence">
          <span class="val blue">श्री {worker_name}</span> को खाते नामे लिखकर
          <span class="val blue">₹ {amt}</span> दिये गये।
        </div>
      </div>

      <div class="words">
        अक्षरे: <span class="val blue">{amount_words}</span>
      </div>

      <table class="grid">
        <tr class="rowHead">
          <td class="c1">विवरण</td>
          <td class="c2">₹</td>
          <td class="c3">पै.</td>
        </tr>
        <tr>
          <td class="c1"><span class="val blue">{viv if viv else "&nbsp;"}</span></td>
          <td class="c2"><span class="val blue">{amt}</span></td>
          <td class="c3"><span class="val blue">—</span></td>
        </tr>
        <tr>
          <td class="c1">&nbsp;</td>
          <td class="c2">&nbsp;</td>
          <td class="c3">&nbsp;</td>
        </tr>
        <tr>
          <td class="c1 sumRight">योग</td>
          <td class="c2"><span class="val blue">{amt}</span></td>
          <td class="c3"><span class="val blue">—</span></td>
        </tr>
      </table>

      <div class="signrow">
        <div class="sign">
          प्राप्तकर्ता
          <span class="signMobile">मो.: {worker_mobile}</span>
        </div>
        <div class="sign">क्लर्क</div>
        <div class="sign">व्यवस्थापक</div>
      </div>

    </div>
  </div>
</body>
</html>
"""


def page_voucher(engine):
    st.markdown("# Voucher")

    # Session init
    if "vc_found_worker" not in st.session_state:
        st.session_state.vc_found_worker = None
    if "vc_amt_nonce" not in st.session_state:
        st.session_state.vc_amt_nonce = 1
    if "vc_last_html" not in st.session_state:
        st.session_state.vc_last_html = None
    if "vc_last_success" not in st.session_state:
        st.session_state.vc_last_success = None

    tab_pay, tab_hist = st.tabs(["🧾 Voucher Entry", "📜 Voucher History"])

    # ---------------- TAB 1 ----------------
    with tab_pay:
        st.markdown("### Worker Lookup")
        c1, c2, c3 = st.columns([1.2, 1.2, 1.6])
        with c1:
            mobile_in = st.text_input("Mobile (10 digit)", key="vc_search_mobile")
        with c2:
            aadhar_in = st.text_input("Aadhar (12 digit)", key="vc_search_aadhar")
        with c3:
            do_search = st.button("Search Worker 🔎", type="primary", use_container_width=True)

        if do_search:
            m = _digits(mobile_in)
            a = _digits(aadhar_in)
            if not m and not a:
                st.warning("Mobile ya Aadhar me se koi ek dalo.")
            else:
                m_norm = normalize_mobile(_norm10(m)) if m else None
                a_norm = normalize_aadhar(a) if a else None
                w = find_worker(engine, m_norm, a_norm)
                st.session_state.vc_found_worker = w
                if not w:
                    st.warning("Worker nahi mila.")

        w = st.session_state.vc_found_worker

        # ✅ IMPORTANT: yaha return nahi karna
        if not w:
            st.info("Worker search karo, tab pay section open hoga. (History tab fir bhi chalega)")
        else:
            bal = _get_worker_balance(engine, w["mobile"])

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
                        <b>Aadhar:</b> {w.get('aadhar') or ''} &nbsp;&nbsp; | &nbsp;&nbsp;
                        <b>Balance:</b> ₹ {_format_money(bal)}
                    </div>
                    <div style="margin-top:6px; font-size:14px;">
                        <b>Address:</b> {(w.get('add1') or '')} {(w.get('add2') or '')}
                    </div>
                </div>
                """,
                unsafe_allow_html=True,
            )

            st.divider()
            st.markdown("### Pay (Voucher Entry)")

            b1, b2, b3 = st.columns([1.2, 1.2, 1.6])
            with b1:
                brand_hi = st.selectbox(
                    "Brand *",
                    options=["Shri Gajanan Products", "Shri Gajanan Manufacturers"],
                    index=0,
                    key="vc_brand",
                )

            amt_key = f"vc_amt__{st.session_state.vc_amt_nonce}"
            with b2:
                amt_txt = st.text_input("Amount Paid (₹) *", placeholder="e.g. 2000", key=amt_key)

            with b3:
                ptype_hi = st.selectbox(
                    "Payment Type *",
                    options=["माला लेबर", "स्टोन लेबर", "मीना लेबर", "पैकिंग"],
                    key="vc_ptype",
                )

            brand_code = "PRODUCTS" if brand_hi == "Shri Gajanan Products" else "MANUFACTURERS"

            code = _payment_type_code_from_hi(ptype_hi)
            auto_viv = _auto_vivran(code)
            st.caption(f"विवरण (Auto): **{auto_viv}**")

            pay_btn = st.button("Pay ✅", type="primary", use_container_width=True)

            if st.session_state.vc_last_success:
                st.success(st.session_state.vc_last_success)

                # ✅ FIX: print button html ke andar hi hai (same document),
                # yaha sirf preview show karna hai
                if st.session_state.vc_last_html:
                    components.html(st.session_state.vc_last_html, height=520, scrolling=True)
                    st.caption("Print: Chrome → Paper size **Envelope DL** → Margins **None** → Scale **100%**")

            if pay_btn:
                try:
                    amt = float(amt_txt)
                except Exception:
                    st.error("Amount me valid number dalo.")
                else:
                    if amt <= 0:
                        st.error("Amount 0 se bada hona chahiye.")
                    else:
                        try:
                            info = pay_worker_and_create_voucher(
                                engine,
                                worker_mobile=w["mobile"],
                                worker_name=w.get("full_name") or "",
                                paid_amount=amt,
                                payment_type=code,
                                vivran=auto_viv,
                            )

                            new_bal = float(info.get("balance_after") or 0)
                            words = _amount_to_words_en(amt)
                            html = _voucher_html(
                                voucher_no=str(info.get("voucher_no") or ""),
                                voucher_date=str(info.get("voucher_date") or ""),
                                worker_name=w.get("full_name", ""),
                                worker_mobile=w.get("mobile", ""),
                                amount=amt,
                                amount_words=words,
                                pay_type_hi=_payment_type_label_hi(code),
                                vivran=auto_viv,
                                brand_code=brand_code,
                                auto_print=False,
                            )

                            st.session_state.vc_last_html = html
                            st.session_state.vc_last_success = (
                                f"✅ Payment Saved!\n\n"
                                f"Paid: ₹ {_format_money(amt)}\n\n"
                                f"New Balance: ₹ {_format_money(new_bal)}"
                            )

                            st.session_state.vc_amt_nonce += 1
                            st.rerun()

                        except Exception as e:
                            st.error(f"❌ Pay failed: {e}")

    # ---------------- TAB 2 ----------------
    with tab_hist:
        st.markdown("### Voucher History")

        if "vc_hist_filter_mobile" not in st.session_state:
            st.session_state.vc_hist_filter_mobile = None
        if "vc_hist_filter_worker" not in st.session_state:
            st.session_state.vc_hist_filter_worker = None

        h1, h2, h3, h4 = st.columns([1.2, 1.2, 1.2, 1.2])
        with h1:
            hist_mobile = st.text_input("Search Mobile (10 digit)", key="vc_hist_mobile")
        with h2:
            hist_aadhar = st.text_input("Search Aadhar (12 digit)", key="vc_hist_aadhar")
        with h3:
            hist_search = st.button("Search 🔎", type="primary", use_container_width=True)
        with h4:
            clear = st.button("Clear Filter", use_container_width=True)

        if clear:
            st.session_state.vc_hist_filter_mobile = None
            st.session_state.vc_hist_filter_worker = None
            st.rerun()

        if hist_search:
            m = _digits(hist_mobile)
            a = _digits(hist_aadhar)
            if not m and not a:
                st.warning("Mobile ya Aadhar me se koi ek dalo.")
            else:
                m_norm = normalize_mobile(_norm10(m)) if m else None
                a_norm = normalize_aadhar(a) if a else None
                w2 = find_worker(engine, m_norm, a_norm)
                st.session_state.vc_hist_filter_worker = w2

                wm = None
                if w2 and w2.get("mobile"):
                    wm = normalize_mobile(_norm10(w2["mobile"]))
                elif m_norm:
                    wm = m_norm

                if not wm:
                    st.warning("Worker nahi mila.")
                else:
                    st.session_state.vc_hist_filter_mobile = wm
                    st.rerun()

        # default all vouchers
        if not st.session_state.vc_hist_filter_mobile:
            rows = fetch_all_vouchers(engine, limit=5000)
            st.caption("Showing: **ALL vouchers (mix)** (latest first).")
        else:
            rows = fetch_voucher_history(engine, worker_mobile=st.session_state.vc_hist_filter_mobile, limit=5000)
            st.caption(f"Showing: **{st.session_state.vc_hist_filter_mobile}** vouchers only.")

        if not rows:
            st.warning("No vouchers found.")
        else:
            df = pd.DataFrame(rows)
            preferred = [
                "voucher_no", "voucher_date",
                "worker_mobile", "worker_name",
                "payment_type", "vivran",
                "amount", "balance_before", "balance_after",
                "created_at",
            ]
            cols = [c for c in preferred if c in df.columns] + [c for c in df.columns if c not in preferred]
            df = df[cols]

            st.dataframe(df, use_container_width=True, hide_index=True)

            csv = df.to_csv(index=False).encode("utf-8")
            st.download_button(
                "⬇️ Download CSV",
                data=csv,
                file_name="voucher_history.csv",
                mime="text/csv",
            )