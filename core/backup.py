# core/backup.py
import os
import glob
import shutil
from datetime import date, datetime

def backup_database_daily(db_path: str, backup_dir: str):
    """Create one backup per day: backups/app_YYYY-MM-DD.db"""
    if not os.path.exists(db_path):
        return

    today = date.today().isoformat()
    backup_path = os.path.join(backup_dir, f"app_{today}.db")

    if not os.path.exists(backup_path):
        shutil.copy2(db_path, backup_path)

def list_backup_files(backup_dir: str):
    return sorted(glob.glob(os.path.join(backup_dir, "app_*.db")), reverse=True)

def restore_db_from_backup(engine, db_path: str, backup_dir: str, backup_path: str):
    if not os.path.exists(backup_path):
        raise FileNotFoundError("Backup file not found.")

    # safety copy of current db
    if os.path.exists(db_path):
        ts = datetime.now().strftime("%Y-%m-%d_%H%M%S")
        safety = os.path.join(backup_dir, f"before_restore_{ts}.db")
        shutil.copy2(db_path, safety)

    # close sqlite connections
    try:
        engine.dispose()
    except Exception:
        pass

    shutil.copy2(backup_path, db_path)
