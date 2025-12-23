#!/usr/bin/env python3
# adaptive_honeypot/backend/prepare_cicids.py
"""
Prepare a CICIDS-style CSV to the minimal schema expected by train_models.py.

Input: a large CSV (example combined CICIDS 2017) which usually has a Label column
Output: ./data/processed_cicids.csv with columns:
  ts, src_ip, method, path, original_url, payload,
  len_payload, num_digits, has_sql_keywords, has_xss, ml_label, ml_conf

This script tries to be robust: it looks for common label column names and a payload-like column.
"""
import os
import sys
import argparse
import pandas as pd
import re
from datetime import datetime

SQL_RX = re.compile(r"\b(select|union|insert|update|delete|drop|information_schema|--|\bOR\s+\d+=\d+)\b", re.I)
XSS_RX = re.compile(r"<script|onerror=|onload=|javascript:|<img\s+[^>]*src=", re.I)
DIGIT_RX = re.compile(r"\d")

CANDIDATE_LABEL_COLS = ["ml_label", "label", "Label", "Classification", "attack", "Attack", "class", "Class"]
CANDIDATE_PAYLOAD_COLS = ["payload", "Payload", "Flow", "FlowPayload", "RawPayload", "http", "original_url", "uri", "URI", "Url", "url"]

def find_column(df, candidates):
    for c in candidates:
        if c in df.columns:
            return c
    # try case-insensitive
    cols_lower = {col.lower(): col for col in df.columns}
    for c in candidates:
        if c.lower() in cols_lower:
            return cols_lower[c.lower()]
    return None

def normalize_label(raw):
    if pd.isna(raw):
        return "BENIGN"
    s = str(raw).strip()
    if not s:
        return "BENIGN"
    sl = s.lower()
    if "sql" in sl or "sqli" in sl or "injection" in sl:
        return "Web Attack - Sql Injection"
    if "xss" in sl or "cross site" in sl or "cross-site" in sl:
        return "Web Attack - XSS"
    if "port" in sl or "scan" in sl:
        return "PortScan"
    if "brute" in sl or "password" in sl or "auth" in sl:
        return "Brute Force"
    if sl in ("benign", "normal", "background", "none"):
        return "BENIGN"
    # fallback: return original (trim)
    return s

def synthesize_payload(row, pl_col):
    # prefer explicit payload-like column
    if pl_col and pd.notna(row.get(pl_col, None)):
        return str(row.get(pl_col, "")).strip()
    # try construct from url / http fields
    for key in ["original_url", "url", "uri", "http"]:
        if key in row and pd.notna(row.get(key)):
            return str(row.get(key))
    # fall back to concatenating some common features if present
    parts = []
    for k in ["Source", "Destination", "Info", "info", "Service", "service"]:
        if k in row and pd.notna(row.get(k)):
            parts.append(str(row.get(k)))
    return " ".join(parts)[:2000]

def compute_features(payload):
    p = payload or ""
    lp = len(p)
    nd = len(DIGIT_RX.findall(p))
    has_sql = 1 if SQL_RX.search(p) else 0
    has_xss = 1 if XSS_RX.search(p) else 0
    return lp, nd, has_sql, has_xss

def main():
    p = argparse.ArgumentParser()
    p.add_argument("--in", dest="infile", required=True, help="Input CSV (combined CICIDS or other dataset)")
    p.add_argument("--out", dest="outfile", default="./data/processed_cicids.csv", help="Output processed CSV")
    p.add_argument("--sample", type=int, default=0, help="Optional: limit to N rows (useful for quick tests)")
    args = p.parse_args()

    infile = args.infile
    outfile = args.outfile
    sample = args.sample

    if not os.path.exists(infile):
        print("ERROR: infile not found:", infile)
        sys.exit(2)

    print("Reading", infile)
    df = pd.read_csv(infile, low_memory=False)

    label_col = find_column(df, CANDIDATE_LABEL_COLS)
    payload_col = find_column(df, CANDIDATE_PAYLOAD_COLS)

    print("Found label column:", label_col)
    print("Found payload-like column:", payload_col)

    # create output columns
    rows = []
    it = df.itertuples(index=False, name=None)
    # But easier to use DataFrame iteration with index
    it_df = df if sample <= 0 else df.head(sample)

    for idx, row in it_df.iterrows():
        raw_label = None
        if label_col and pd.notna(row.get(label_col)):
            raw_label = row.get(label_col)
        else:
            # try some fallback columns
            for c in ["Label", "label", "Classification", "attack", "Attack"]:
                if c in df.columns and pd.notna(row.get(c)):
                    raw_label = row.get(c)
                    break
        ml_label = normalize_label(raw_label)

        payload = synthesize_payload(row, payload_col)
        lp, nd, has_sql, has_xss = compute_features(payload)

        ts = None
        for tcol in ["ts","timestamp","Time","date","Date"]:
            if tcol in df.columns and pd.notna(row.get(tcol)):
                ts = row.get(tcol)
                break
        if ts is None:
            ts = datetime.utcnow().isoformat()

        # src ip fallback
        src = None
        for sc in ["src_ip","SourceIP","SrcIP","Src"]:
            if sc in df.columns and pd.notna(row.get(sc)):
                src = row.get(sc)
                break
        if src is None:
            src = "0.0.0.0"

        method = row.get("method", "GET") if "method" in df.columns else "GET"
        path = row.get("path", "/") if "path" in df.columns else "/"
        original_url = row.get("original_url", "") if "original_url" in df.columns else ""

        rows.append({
            "ts": ts,
            "src_ip": src,
            "method": method,
            "path": path,
            "original_url": original_url,
            "payload": payload,
            "len_payload": lp,
            "num_digits": nd,
            "has_sql_keywords": has_sql,
            "has_xss": has_xss,
            "ml_label": ml_label,
            "ml_conf": 0.0
        })

    outdf = pd.DataFrame(rows)
    os.makedirs(os.path.dirname(outfile) or ".", exist_ok=True)
    outdf.to_csv(outfile, index=False)
    print("Wrote processed CSV:", outfile)
    print("Samples by label:\n", outdf["ml_label"].value_counts().to_string())

if __name__ == "__main__":
    main()
