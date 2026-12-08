"""Starter Excel-to-SQLite sync for a weekly RICS export.

Uses the reviewed ExportInventoryQuantities worksheet and a Store + Sku + ROW + COLUMN key.
"""
from datetime import datetime, timezone
import hashlib
import json
import sqlite3
from pathlib import Path

from openpyxl import load_workbook

BASE_DIR = Path(__file__).resolve().parent
DB_PATH = BASE_DIR / "rics_data.db"
SHEET_NAME = "ExportInventoryQuantities"
# SKU can repeat across shoe sizes and width rows, so the stable key combines
# the SKU with its store, row (ROW), and size (COLUMN).
REQUIRED_KEY_COLUMNS = ("Store", "Sku")
OPTIONAL_KEY_COLUMNS = ("ROW", "COLUMN")


def utc_now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def connect():
    con = sqlite3.connect(DB_PATH)
    con.execute("PRAGMA foreign_keys = ON")
    con.executescript("""
        CREATE TABLE IF NOT EXISTS sync_runs (
            run_id INTEGER PRIMARY KEY,
            source_file TEXT NOT NULL,
            started_at TEXT NOT NULL,
            finished_at TEXT,
            status TEXT NOT NULL,
            rows_read INTEGER DEFAULT 0,
            rows_added INTEGER DEFAULT 0,
            rows_changed INTEGER DEFAULT 0,
            rows_unchanged INTEGER DEFAULT 0,
            rows_missing INTEGER DEFAULT 0,
            message TEXT
        );
        CREATE TABLE IF NOT EXISTS records (
            record_key TEXT PRIMARY KEY,
            payload_json TEXT NOT NULL,
            content_hash TEXT NOT NULL,
            first_seen_at TEXT NOT NULL,
            last_seen_at TEXT NOT NULL,
            is_present INTEGER NOT NULL DEFAULT 1,
            missing_since TEXT
        );
        CREATE TABLE IF NOT EXISTS record_history (
            history_id INTEGER PRIMARY KEY,
            record_key TEXT NOT NULL,
            run_id INTEGER NOT NULL REFERENCES sync_runs(run_id),
            observed_at TEXT NOT NULL,
            event TEXT NOT NULL,
            payload_json TEXT NOT NULL,
            content_hash TEXT NOT NULL,
            FOREIGN KEY(record_key) REFERENCES records(record_key)
        );
    """)
    return con


def read_rows(workbook_path):
    book = load_workbook(workbook_path, read_only=True, data_only=True)
    if SHEET_NAME not in book.sheetnames:
        raise ValueError("Configured sheet was not found. Workbook sheets: " + ", ".join(book.sheetnames))
    sheet = book[SHEET_NAME]
    iterator = sheet.iter_rows(values_only=True)
    headers = next(iterator, None)
    if not headers:
        raise ValueError("The selected worksheet is empty.")
    headers = [str(value).strip() if value is not None else "" for value in headers]
    missing_key_columns = [name for name in REQUIRED_KEY_COLUMNS if name not in headers]
    if missing_key_columns:
        raise ValueError("Configured key columns were not found: " + ", ".join(missing_key_columns) + ". Headers: " + ", ".join(headers))
    rows = {}
    for excel_row, values in enumerate(iterator, start=2):
        data = {header: value for header, value in zip(headers, values) if header}
        if not any(value is not None for value in values):
            continue
        key_names = REQUIRED_KEY_COLUMNS + tuple(name for name in OPTIONAL_KEY_COLUMNS if name in headers)
        key_parts = [data.get(name) for name in key_names]
        required_parts = key_parts[:len(REQUIRED_KEY_COLUMNS)]
        if any(value is None or str(value).strip() == "" for value in required_parts):
            raise ValueError("Blank part of the Store + Sku key at Excel row " + str(excel_row) + ". No database changes were made.")
        # Empty ROW/COLUMN values are ignored, but kept as empty slots so a populated
        # ROW remains distinct from the same value in COLUMN.
        key = json.dumps([str(value).strip() if value is not None else "" for value in key_parts], ensure_ascii=False, separators=(",", ":"))
        if key in rows:
            raise ValueError("Duplicate stable key " + repr(key) + " in worksheet. No database changes were made.")
        normalized = json.dumps(data, ensure_ascii=False, sort_keys=True, default=str, separators=(",", ":"))
        rows[key] = (normalized, hashlib.sha256(normalized.encode("utf-8")).hexdigest())
    return rows


def sync(workbook_path):
    workbook_path = Path(workbook_path).expanduser().resolve()
    if not workbook_path.is_file():
        raise FileNotFoundError("Workbook not found: " + str(workbook_path))
    incoming = read_rows(workbook_path)  # Validate fully before opening a write transaction.
    stamp = utc_now()
    con = connect()
    added = changed = unchanged = missing = 0
    try:
        with con:
            cur = con.execute("INSERT INTO sync_runs(source_file,started_at,status) VALUES(?,?,?)",
                              (str(workbook_path), stamp, "running"))
            run_id = cur.lastrowid
            old = {key: (payload, digest, present) for key, payload, digest, present in
                   con.execute("SELECT record_key,payload_json,content_hash,is_present FROM records")}
            for key, (payload, digest) in incoming.items():
                prior = old.get(key)
                if prior is None:
                    con.execute("INSERT INTO records VALUES(?,?,?,?,?,1,NULL)", (key,payload,digest,stamp,stamp))
                    event = "added"
                    added += 1
                elif prior[1] != digest or not prior[2]:
                    con.execute("UPDATE records SET payload_json=?,content_hash=?,last_seen_at=?,is_present=1,missing_since=NULL WHERE record_key=?",
                                (payload,digest,stamp,key))
                    event = "restored" if not prior[2] else "changed"
                    changed += 1
                else:
                    con.execute("UPDATE records SET last_seen_at=? WHERE record_key=?", (stamp,key))
                    unchanged += 1
                    continue
                con.execute("INSERT INTO record_history(record_key,run_id,observed_at,event,payload_json,content_hash) VALUES(?,?,?,?,?,?)",
                            (key,run_id,stamp,event,payload,digest))
            # Missing rows are marked for review/history; nothing is physically deleted.
            for key in old.keys() - incoming.keys():
                if old[key][2]:
                    con.execute("UPDATE records SET is_present=0,missing_since=? WHERE record_key=?", (stamp,key))
                    con.execute("INSERT INTO record_history(record_key,run_id,observed_at,event,payload_json,content_hash) VALUES(?,?,?,?,?,?)",
                                (key,run_id,stamp,"missing_from_export",old[key][0],old[key][1]))
                    missing += 1
            con.execute("UPDATE sync_runs SET finished_at=?,status='completed',rows_read=?,rows_added=?,rows_changed=?,rows_unchanged=?,rows_missing=? WHERE run_id=?",
                        (utc_now(),len(incoming),added,changed,unchanged,missing,run_id))
    except Exception as exc:
        with con:
            # A failure is recorded separately; the data transaction rolls back.
            con.execute("INSERT INTO sync_runs(source_file,started_at,finished_at,status,message) VALUES(?,?,?,?,?)",
                        (str(workbook_path),stamp,utc_now(),"failed",str(exc)))
        raise
    finally:
        con.close()
    print("Sync complete. Added:",added,"Changed:",changed,"Unchanged:",unchanged,"Missing from export:",missing)
    if missing:
        print("Missing rows were retained and flagged; confirm the export is complete before treating these as deletions.")


if __name__ == "__main__":
    path = input("Enter the full path to this week's RICS Excel export: ").strip().strip('"')
    sync(path)

