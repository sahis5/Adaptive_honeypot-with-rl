# backend/ml_logging.py
"""
Reliable logging + CSV append helpers.

- Insert incoming requests into Postgres (if configured via env AH_PG_DSN)
- Append selected features / rows into CSV (AH_APPEND_CSV) in an append-only, locked manner.
- Safe fallback when Postgres is unavailable: CSV-only.
"""

import os
import json
import csv
import sys
import tempfile
from datetime import datetime
from pathlib import Path

# file lock
from filelock import FileLock, Timeout

# optional postgres client (psycopg v3)
_HAS_PG = False
try:
    import psycopg  # psycopg v3 expected
    _HAS_PG = True
except Exception:
    _HAS_PG = False

# configuration via env (override in your environment)
PG_DSN = os.environ.get("AH_PG_DSN", "").strip()   # example: postgresql://user:pass@host:5432/db
CSV_APPEND_PATH = os.environ.get("AH_APPEND_CSV", "")  # e.g. /data/cicids_combined.csv
CSV_LOCK_PATH = os.environ.get("AH_CSV_LOCK", "")      # optional override
CSV_FIELDS_ENV = os.environ.get("AH_CSV_FIELDS", "")   # CSV columns override (comma separated)

# default fields (adapt to CICIDS combined dataset)
DEFAULT_CSV_FIELDS = [
    "ts", "src_ip", "method", "path", "original_url", "payload",
    "len_payload", "num_digits", "has_sql_keywords", "has_xss",
    "ml_label", "ml_conf"
]

if CSV_FIELDS_ENV:
    CSV_FIELDS = [f.strip() for f in CSV_FIELDS_ENV.split(",") if f.strip()]
else:
    CSV_FIELDS = DEFAULT_CSV_FIELDS

# default lock file (platform-safe)
if CSV_LOCK_PATH:
    LOCK_PATH = CSV_LOCK_PATH
else:
    LOCK_PATH = os.path.join(tempfile.gettempdir(), "ah_csv_append.lock")

# small helpers for feature extraction
SQL_KEYWORDS = ["select", "union", "insert", "update", "delete", "drop", "--", "information_schema", " or 1=1"]
XSS_TOKENS = ["<script", "onerror", "onload", "javascript:"]


def extract_features_from_payload(payload_text: str):
    if not payload_text:
        payload_text = ""
    s = str(payload_text)
    features = {}
    features["len_payload"] = len(s)
    features["num_digits"] = sum(c.isdigit() for c in s)
    low = s.lower()
    features["has_sql_keywords"] = int(any(k in low for k in SQL_KEYWORDS))
    features["has_xss"] = int(any(t in low for t in XSS_TOKENS))
    return features


# Postgres insert (psycopg v3 API)
def _pg_insert_request(event: dict):
    if not _HAS_PG:
        raise RuntimeError("psycopg not installed (v3).")
    if not PG_DSN:
        raise RuntimeError("AH_PG_DSN not configured.")
    try:
        # Convert ts into naive UTC datetime if needed
        ts = event.get("ts")
        if isinstance(ts, (int, float)):
            ts_val = datetime.utcfromtimestamp(ts)
        else:
            try:
                ts_val = datetime.fromisoformat(str(ts))
            except Exception:
                ts_val = datetime.utcnow()

        with psycopg.connect(PG_DSN, autocommit=True) as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    INSERT INTO requests
                    (ts, src_ip, method, path, original_url, query_params, headers, body, payload, decision, action_result, features, ml_label, ml_conf, raw_event)
                    VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                    """,
                    (
                        ts_val,
                        event.get("src_ip"),
                        event.get("method"),
                        event.get("path"),
                        event.get("original_url"),
                        json.dumps(event.get("query_params") or {}),
                        json.dumps(event.get("headers") or {}),
                        json.dumps(event.get("body") or {}),
                        event.get("payload"),
                        json.dumps(event.get("decision") or {}),
                        json.dumps(event.get("action_result") or {}),
                        json.dumps(event.get("features") or {}),
                        event.get("ml_label"),
                        float(event.get("ml_conf") or 0.0),
                        json.dumps(event.get("raw_event") or {})
                    )
                )
        return True
    except Exception as e:
        print("ml_logging._pg_insert_request error:", e, file=sys.stderr)
        return False


# CSV append (locked)
def _append_to_csv_row(values: dict):
    if not CSV_APPEND_PATH:
        # no CSV configured
        return False
    try:
        csv_path = Path(CSV_APPEND_PATH)
        lock = FileLock(LOCK_PATH, timeout=5)
        with lock:
            csv_path.parent.mkdir(parents=True, exist_ok=True)
            write_header = not csv_path.exists() or csv_path.stat().st_size == 0
            with csv_path.open("a", newline="", encoding="utf-8") as fh:
                writer = csv.DictWriter(fh, fieldnames=CSV_FIELDS)
                if write_header:
                    writer.writeheader()
                # Normalize values according to CSV_FIELDS order
                row = {}
                for f in CSV_FIELDS:
                    v = values.get(f, "")
                    if isinstance(v, (dict, list)):
                        v = json.dumps(v, ensure_ascii=False)
                    row[f] = v
                writer.writerow(row)
        return True
    except Timeout:
        print("CSV lock Timeout", file=sys.stderr)
        return False
    except Exception as e:
        print("ml_logging._append_to_csv_row error:", e, file=sys.stderr)
        return False


def log_request_payload(event: dict):
    """
    event expected to contain:
      ts (epoch or ISO), src_ip, method, path, original_url, query_params, headers, body, payload, decision, action_result, raw_event
    """
    try:
        # Ensure features available
        payload = event.get("payload", "") or ""
        features = event.get("features") or extract_features_from_payload(payload)
        event["features"] = features

        # set ml_label & ml_conf from decision dictionary (best-effort)
        dec = event.get("decision") or {}
        if dec.get("attack_type"):
            event["ml_label"] = dec.get("attack_type")
        elif dec.get("ml_pred"):
            event["ml_label"] = dec.get("ml_pred")
        else:
            event["ml_label"] = dec.get("attack_type") or dec.get("reason") or "BENIGN"

        try:
            event["ml_conf"] = float(dec.get("confidence") or dec.get("conf") or 0.0)
        except Exception:
            event["ml_conf"] = 0.0

        # 1) Try inserting into Postgres (if configured)
        pg_ok = False
        try:
            if _HAS_PG and PG_DSN:
                pg_ok = _pg_insert_request(event)
        except Exception as e:
            print("ml_logging.postgres error (continuing):", e, file=sys.stderr)
            pg_ok = False

        # 2) Build CSV reduced row and append
        csv_values = {}
        # ts as ISO
        raw_ts = event.get("ts") or datetime.utcnow().timestamp()
        if isinstance(raw_ts, (int, float)):
            csv_values["ts"] = datetime.utcfromtimestamp(raw_ts).isoformat()
        else:
            # try to parse string ISO -> keep as-is if fails
            try:
                csv_values["ts"] = datetime.fromisoformat(str(raw_ts)).isoformat()
            except Exception:
                csv_values["ts"] = datetime.utcnow().isoformat()

        csv_values["src_ip"] = event.get("src_ip")
        csv_values["method"] = event.get("method")
        csv_values["path"] = event.get("path")
        csv_values["original_url"] = event.get("original_url")
        csv_values["payload"] = payload
        # features fields
        csv_values["len_payload"] = features.get("len_payload")
        csv_values["num_digits"] = features.get("num_digits")
        csv_values["has_sql_keywords"] = features.get("has_sql_keywords")
        csv_values["has_xss"] = features.get("has_xss")
        csv_values["ml_label"] = event.get("ml_label")
        csv_values["ml_conf"] = event.get("ml_conf")

        csv_ok = _append_to_csv_row(csv_values)
        return {"pg_ok": pg_ok, "csv_ok": csv_ok}
    except Exception as e:
        print("ml_logging.log_request_payload error:", e, file=sys.stderr)
        return {"pg_ok": False, "csv_ok": False}
