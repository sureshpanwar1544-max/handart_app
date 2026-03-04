# core/io_utils.py
from io import BytesIO
import pandas as pd
from sqlalchemy import text

# -----------------------------
# Filename safety
# -----------------------------
def safe_filename(name: str) -> str:
    """
    Make filename OS-safe
    """
    return "".join(
        c if c.isalnum() or c in ("-", "_", ".") else "_"
        for c in name
    )

# -----------------------------
# Excel export
# -----------------------------
def export_df_to_excel_bytes(sheets: dict[str, pd.DataFrame]) -> bytes:
    """
    Export multiple DataFrames into one Excel file (bytes)
    """
    bio = BytesIO()
    with pd.ExcelWriter(bio, engine="openpyxl") as writer:
        for sheet_name, df in sheets.items():
            if df is None or df.empty:
                continue
            df.to_excel(writer, sheet_name=sheet_name[:31], index=False)
    bio.seek(0)
    return bio.getvalue()

# -----------------------------
# Import helpers
# -----------------------------
def normalize_import_df(df: pd.DataFrame) -> pd.DataFrame:
    df = df.copy()
    df.columns = [str(c).strip() for c in df.columns]
    return df

def upsert_lots_master(engine, df: pd.DataFrame):
    df = normalize_import_df(df)

    required = [
        "lot_number", "sub_lot_number",
        "total_lots", "stock_date",
        "mala_type", "thread_type",
        "created_at",
    ]
    missing = [c for c in required if c not in df.columns]
    if missing:
        raise ValueError(f"Missing columns in Lots Master import: {missing}")

    for opt in [
        "sample_photo_path", "ladi",
        "size_label", "size_quantities_json",
        "description", "stage",
    ]:
        if opt not in df.columns:
            df[opt] = None

    # clean text
    for c in [
        "lot_number", "sub_lot_number",
        "stock_date", "mala_type",
        "thread_type", "created_at", "stage",
    ]:
        df[c] = df[c].astype(str).str.strip()

    df["stage"] = df["stage"].fillna("RAW")
    df.loc[df["stage"] == "", "stage"] = "RAW"

    rows = df.to_dict(orient="records")

    with engine.begin() as conn:
        conn.execute(text("""
            INSERT INTO lots_master (
                lot_number, sub_lot_number, total_lots, stock_date,
                sample_photo_path, mala_type, thread_type, ladi,
                size_label, size_quantities_json, description,
                stage, created_at
            ) VALUES (
                :lot_number, :sub_lot_number, :total_lots, :stock_date,
                :sample_photo_path, :mala_type, :thread_type, :ladi,
                :size_label, :size_quantities_json, :description,
                :stage, :created_at
            )
            ON CONFLICT(lot_number, sub_lot_number)
            DO UPDATE SET
                total_lots=excluded.total_lots,
                stock_date=excluded.stock_date,
                sample_photo_path=excluded.sample_photo_path,
                mala_type=excluded.mala_type,
                thread_type=excluded.thread_type,
                ladi=excluded.ladi,
                size_label=excluded.size_label,
                size_quantities_json=excluded.size_quantities_json,
                description=excluded.description,
                stage=excluded.stage,
                created_at=excluded.created_at;
        """), rows)

def upsert_raw_stock(engine, df: pd.DataFrame):
    df = normalize_import_df(df)

    required = ["lot_number", "sub_lot_number", "added_at"]
    missing = [c for c in required if c not in df.columns]
    if missing:
        raise ValueError(f"Missing columns in Raw Stock import: {missing}")

    for c in ["lot_number", "sub_lot_number", "added_at"]:
        df[c] = df[c].astype(str).str.strip()

    rows = df.to_dict(orient="records")

    with engine.begin() as conn:
        conn.execute(text("""
            INSERT INTO raw_stock (lot_number, sub_lot_number, added_at)
            VALUES (:lot_number, :sub_lot_number, :added_at)
            ON CONFLICT(lot_number, sub_lot_number)
            DO UPDATE SET added_at=excluded.added_at;
        """), rows)
