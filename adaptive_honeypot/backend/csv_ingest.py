# backend/csv_ingest.py
import os
import csv
import json
import time
import logging
from pathlib import Path
from datetime import datetime
try:
    import psycopg
except Exception:
    psycopg = None

LOG = logging.getLogger("csv_ingest")

# env-driven config
CSV_PATH = os.environ.get("AH_APPEND_CSV", "/app/backend/data/cicids_append.csv")
PG_DSN = os.environ.get("AH_PG_DSN", "")
STATE_FILE = os.environ.get("AH_INGEST_STATE", "/app/backend/data/ingest_state.json")
SLEEP_SECONDS = int(os.environ.get("AH_INGEST_POLL_S", "5"))

# fields that are expected in CSV (must match writer)
CSV_FIELDS = [
  "ts","src_ip","method","path","original_url","payload",
  "len_payload","num_digits","has_sql_keywords","has_xss",
  "ml_label","ml_conf"
]

def read_state():
    p = Path(STATE_FILE)
    if not p.exists():
        return {"last_row": 0}
    try:
        return json.loads(p.read_text())
    except Exception:
        return {"last_row": 0}

def write_state(state):
    try:
        Path(STATE_FILE).parent.mkdir(parents=True, exist_ok=True)
        Path(STATE_FILE).write_text(json.dumps(state))
    except Exception as e:
        LOG.exception("write_state failed: %s", e)

def connect_pg():
    if not psycopg:
        LOG.warning("psycopg not installed; DB insert disabled")
        return None
    if not PG_DSN:
        LOG.warning("AH_PG_DSN not set; DB insert disabled")
        return None
    try:
        conn = psycopg.connect(PG_DSN, autocommit=True)
        LOG.info("Connected to Postgres")
        return conn
    except Exception as e:
        LOG.exception("connect_pg failed: %s", e)
        return None

def ingest_once(pg_conn):
    csv_path = Path(CSV_PATH)
    if not csv_path.exists():
        return 0
    state = read_state()
    last_row = int(state.get("last_row", 0) or 0)
    inserted = 0
    try:
        with csv_path.open("r", newline="", encoding="utf-8") as fh:
            reader = csv.DictReader(fh)
            # iterate with index to know where we are
            for idx, row in enumerate(reader, start=1):
                if idx <= last_row:
                    continue
                # normalize values
                record = {}
                for f in CSV_FIELDS:
                    record[f] = row.get(f, "") if f in row else ""
                # map to DB fields
                ts = record.get("ts") or datetime.utcnow().isoformat()
                payload = record.get("payload") or ""
                src_ip = record.get("src_ip") or ""
                method = record.get("method") or ""
                path = record.get("path") or ""
                original_url = record.get("original_url") or ""
                features = {
                    "len_payload": int(record.get("len_payload") or 0),
                    "num_digits": int(record.get("num_digits") or 0),
                    "has_sql_keywords": int(record.get("has_sql_keywords") or 0),
                    "has_xss": int(record.get("has_xss") or 0)
                }
                ml_label = record.get("ml_label") or None
                ml_conf = float(record.get("ml_conf") or 0.0)
                # Insert into Postgres if available
                if pg_conn:
                    try:
                        with pg_conn.cursor() as cur:
                            cur.execute(
                                """
                                INSERT INTO requests
                                  (ts, src_ip, method, path, original_url, payload, features, ml_label, ml_conf, raw_event)
                                VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
                                ON CONFLICT DO NOTHING
                                """,
                                (ts, src_ip, method, path, original_url, payload, json.dumps(features), ml_label, ml_conf, json.dumps(record))
                            )
                            LOG.debug("Inserted row idx=%s", idx)
                    except Exception:
                        LOG.exception("DB insert failed for idx=%s", idx)
                inserted += 1
                last_row = idx
    except Exception:
        LOG.exception("Ingest read failed")
    # persist state even if DB failed, to avoid reprocessing identical rows repeatedly
    write_state({"last_row": last_row})
    return inserted

def run_loop(stop_event=None):
    pg_conn = connect_pg()
    LOG.info("CSV ingest loop starting (csv=%s)", CSV_PATH)
    while True:
        try:
            inserted = ingest_once(pg_conn)
            if inserted:
                LOG.info("CSV ingest processed rows=%d", inserted)
            if stop_event and stop_event.is_set():
                LOG.info("Stop event set; exiting ingest loop")
                break
            time.sleep(SLEEP_SECONDS)
        except KeyboardInterrupt:
            break
        except Exception:
            LOG.exception("Error in ingest loop, continuing")
            time.sleep(SLEEP_SECONDS)

if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    run_loop()
