import psycopg
import json
from datetime import datetime
import os

PG_DSN = os.getenv("AH_PG_DSN")

MIN_CONF = 0.85  # only confident samples allowed

def fetch_new_samples(limit=200):
    """Fetch high-confidence attack samples for training"""
    with psycopg.connect(PG_DSN) as conn:
        with conn.cursor() as cur:
            cur.execute("""
                SELECT payload, ml_label
                FROM requests
                WHERE ml_conf >= %s
                  AND ml_label NOT IN ('BENIGN', 'Normal')
                ORDER BY ts DESC
                LIMIT %s
            """, (MIN_CONF, limit))
            rows = cur.fetchall()
    return rows
