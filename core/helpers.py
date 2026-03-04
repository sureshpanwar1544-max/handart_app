# core/helpers.py
import json
import os
import streamlit as st

# -----------------------------
# Parsing helpers
# -----------------------------
def parse_int_required(label: str, val: str):
    v = (val or "").strip()
    if v == "":
        return False, None, f"{label} required hai."
    if not v.isdigit():
        return False, None, f"{label} me sirf number allowed hai."
    return True, int(v), ""

def parse_int_optional(label: str, val: str):
    v = (val or "").strip()
    if v == "":
        return True, None, ""
    if not v.isdigit():
        return False, None, f"{label} me sirf number allowed hai."
    return True, int(v), ""

# -----------------------------
# Size quantity formatting
# -----------------------------
def size_qty_lines(size_quantities_json: str | None):
    if not size_quantities_json:
        return []
    try:
        d = json.loads(size_quantities_json)
        if not isinstance(d, dict):
            return []
        keys = sorted(
            d.keys(),
            key=lambda x: (0, int(x)) if str(x).isdigit() else (1, str(x))
        )
        return [f"Size {k}: {d.get(k)}" for k in keys]
    except Exception:
        return []

def size_qty_singleline(size_quantities_json: str | None):
    return " | ".join(size_qty_lines(size_quantities_json))

# -----------------------------
# Photo display
# -----------------------------
def passport_photo(path: str | None):
    if path and os.path.exists(path):
        st.image(path, width=280)
    else:
        st.info("No photo saved for this lot.")

# -----------------------------
# Misc
# -----------------------------
def unique_sorted(values):
    vals = [v for v in values if v not in (None, "")]
    try:
        return sorted(set(vals), key=lambda x: str(x).lower())
    except Exception:
        return sorted(set(vals), key=str)
