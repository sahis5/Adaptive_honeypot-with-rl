# backend/logger.py
import json
import os
import psycopg
from datetime import datetime
import time

PG_DSN = os.getenv(
    "PG_DSN",
    "dbname=ah_db user=ah_user password=ah_password host=ah_postgres_dev port=5432"
)


def get_pg_conn():
    return psycopg.connect(PG_DSN, autocommit=True)


LOG_DIR = "/app/data"
LOGFILE = os.path.join(LOG_DIR, "events.log")


def ensure_logfile():
    os.makedirs(LOG_DIR, exist_ok=True)
    if not os.path.exists(LOGFILE):
        open(LOGFILE, "a").close()


def log_event(event):
    ensure_logfile()

    # ---------------- FILE LOGGING (🔥 DASHBOARD USES THIS)
    try:
        with open(LOGFILE, "a") as f:
            f.write(json.dumps(event) + "\n")
    except Exception as e:
        print("⚠️ FILE LOGGING FAILED:", e)

    # ---------------- DB LOGGING
    try:
        conn = get_pg_conn()
        cur = conn.cursor()

        decision = event.get("decision", {}) or {}

        cur.execute("""
            INSERT INTO traffic_logs
            (ts, src_ip, payload, attack_type, confidence, route)
            VALUES (%s, %s, %s, %s, %s, %s)
        """, (
            datetime.fromtimestamp(event.get("ts", time.time())),
            event.get("src_ip"),
            event.get("payload"),
            decision.get("attack_type"),
            float(decision.get("confidence", 0)),
            decision.get("route")
        ))

        cur.close()
        conn.close()
    except Exception as e:
        print("⚠️ DB LOGGING FAILED:", e)





def read_last(n=200):
    ensure_logfile()
    with open(LOGFILE, "r") as f:
        lines = f.read().splitlines()[-n:]
    rows = []
    for l in lines:
        try:
            rows.append(json.loads(l))
        except Exception:
            pass
    return rows
