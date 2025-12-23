# backend/train_models.py
import os
import argparse
import joblib
from pathlib import Path
import pandas as pd
import numpy as np
from sklearn.ensemble import RandomForestClassifier
from sklearn.model_selection import train_test_split
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.linear_model import LogisticRegression
from sklearn.preprocessing import LabelEncoder
from sklearn.metrics import classification_report, accuracy_score
import xgboost as xgb

DEFAULT_MODELS_DIR = os.environ.get("AH_MODELS_DIR", os.path.join(os.getcwd(), "models"))

NUMERIC_FEATURE_ORDER = [
    "len_payload",
    "num_digits",
    "has_sql_keywords",
    "has_xss",
]

# Normalization mapping: map verbose labels to canonical tokens
LABEL_NORMALIZATION = {
    "web attack - sql injection": "SQLI",
    "sqli": "SQLI",
    "sql injection": "SQLI",
    "web attack - xss": "XSS",
    "xss": "XSS",
    "portscan": "PORTSCAN",
    "port scan": "PORTSCAN",
    "portscan (some)": "PORTSCAN",
    "brute force": "BRUTEFORCE",
    "bruteforce": "BRUTEFORCE",
    "benign": "BENIGN",
    "normal": "BENIGN",
}

def ensure_models_dir(path):
    Path(path).mkdir(parents=True, exist_ok=True)

def normalize_label(raw):
    if not isinstance(raw, str):
        return "OTHER"
    s = raw.strip().lower()
    # direct mapping
    for k, v in LABEL_NORMALIZATION.items():
        if k in s:
            return v
    # fallback heuristics
    if "sql" in s:
        return "SQLI"
    if "xss" in s:
        return "XSS"
    if "scan" in s or "port" in s:
        return "PORTSCAN"
    if "brut" in s or "auth" in s:
        return "BRUTEFORCE"
    if s in ("benign", "normal", "none", ""):
        return "BENIGN"
    return "OTHER"

def load_df(csv_path):
    df = pd.read_csv(csv_path, low_memory=False)
    # Accept 'ml_label' or 'label' columns; if none found, assign default 'BENIGN'
    if "ml_label" in df.columns:
        df["label_raw"] = df["ml_label"].astype(str)
    elif "label" in df.columns:
        df["label_raw"] = df["label"].astype(str)
    elif "Label" in df.columns:
        df["label_raw"] = df["Label"].astype(str)
    else:
        # fallback: create a default benign label column (useful when building dataset incrementally)
        df["label_raw"] = "BENIGN"

    # normalize to canonical tokens
    df["label"] = df["label_raw"].apply(normalize_label)

    # fill NaNs for payload and numeric fields
    if "payload" not in df.columns:
        df["payload"] = ""
    df["payload"] = df["payload"].fillna("").astype(str)

    for f in NUMERIC_FEATURE_ORDER:
        if f not in df.columns:
            df[f] = 0
        else:
            # coerce to numeric, fill NaN with 0
            df[f] = pd.to_numeric(df[f], errors="coerce").fillna(0)

    return df

def safe_train_test_split(X, y, test_size=0.2, random_state=42):
    # if any class has fewer than 2 samples, don't stratify
    vc = pd.Series(y).value_counts()
    if (vc < 2).any() or len(vc) == 1 or len(y) < 3:
        # fallback no stratify
        return train_test_split(X, y, test_size=test_size, random_state=random_state, shuffle=True)
    else:
        try:
            return train_test_split(X, y, test_size=test_size, random_state=random_state, stratify=y)
        except ValueError:
            # fallback if stratify still errors
            print("Warning: stratified split failed (too few samples per class). Using non-stratified split.")
            return train_test_split(X, y, test_size=test_size, random_state=random_state, shuffle=True)

def train_numeric(df, models_dir, n_estimators=200):
    X = df[NUMERIC_FEATURE_ORDER].fillna(0).astype(float).values
    y = df["label"].astype(str).values
    le = LabelEncoder()
    y_enc = le.fit_transform(y)
    print("Label classes (numeric training):", list(le.classes_))

    # Use safe split (no stratify if too few samples)
    X_train, X_test, y_train, y_test = safe_train_test_split(X, y_enc, test_size=0.2, random_state=42)

    if len(np.unique(y_train)) < 2 or len(y_train) < 2:
        print("Not enough samples for numeric training; skipping RF/XGB training.")
        return

    rf = RandomForestClassifier(n_estimators=n_estimators, n_jobs=-1, random_state=42)
    rf.fit(X_train, y_train)
    pred = rf.predict(X_test)
    acc = accuracy_score(y_test, pred)
    print("RF numeric test accuracy:", acc)
    print(classification_report(y_test, pred, target_names=le.classes_))
    # Save RF and label encoder
    joblib.dump(rf, os.path.join(models_dir, "rf_multiclass.pkl"))
    joblib.dump(le, os.path.join(models_dir, "label_encoder.pkl"))
    print("Saved rf_multiclass.pkl and label_encoder.pkl")

    # Also try XGBoost (optional)
    try:
        xgb_clf = xgb.XGBClassifier(use_label_encoder=False, eval_metric="mlogloss", random_state=42)
        xgb_clf.fit(X_train, y_train)
        xp = xgb_clf.predict(X_test)
        print("XGB numeric test accuracy:", accuracy_score(y_test, xp))
        joblib.dump(xgb_clf, os.path.join(models_dir, "xgb_multiclass.pkl"))
        print("Saved xgb_multiclass.pkl")
    except Exception as e:
        print("XGB training failed:", e)

def train_text(df, models_dir, max_features=20000):
    texts = df["payload"].fillna("").astype(str).values
    labels = df["label"].astype(str).values
    if len(texts) < 10 or len(set(labels)) < 2:
        print("Not enough text samples or labels to train text model; skipping text training.")
        return
    le = LabelEncoder()
    y_enc = le.fit_transform(labels)

    # Use safe split wrapper to avoid stratify errors when classes are scarce
    try:
        X_train, X_test, y_train, y_test = safe_train_test_split(texts, y_enc, test_size=0.2, random_state=42)
    except Exception:
        # fallback to classic train_test_split without stratify
        X_train, X_test, y_train, y_test = train_test_split(texts, y_enc, test_size=0.2, random_state=42)

    vect = TfidfVectorizer(ngram_range=(1,2), max_features=max_features, strip_accents='unicode', lowercase=True)
    Xv_train = vect.fit_transform(X_train)
    Xv_test = vect.transform(X_test)
    clf = LogisticRegression(max_iter=1000, n_jobs=-1, class_weight='balanced')
    clf.fit(Xv_train, y_train)
    preds = clf.predict(Xv_test)
    print("Text classifier accuracy:", accuracy_score(y_test, preds))
    print(classification_report(y_test, preds, target_names=le.classes_))
    joblib.dump(vect, os.path.join(models_dir, "text_tfidf.pkl"))
    joblib.dump(clf, os.path.join(models_dir, "text_clf.pkl"))
    print("Saved text_tfidf.pkl and text_clf.pkl")
    # Save label encoder as well (overwrite if needed)
    joblib.dump(le, os.path.join(models_dir, "label_encoder.pkl"))
    print("Saved/updated label_encoder.pkl")

def main(args):
    csv_path = args.csv
    outdir = args.outdir or DEFAULT_MODELS_DIR
    ensure_models_dir(outdir)
    print("Loading CSV:", csv_path)
    df = load_df(csv_path)
    # drop rows with empty or unknown labels?
    df = df[df["label"].notna()]
    if df.empty:
        raise RuntimeError("No labeled rows found in CSV")
    print("Samples by label:\n", df["label"].value_counts())

    train_numeric(df, outdir, n_estimators=args.n_estimators)
    train_text(df, outdir, max_features=args.max_features)
    print("Training finished. Models written to:", outdir)

if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--csv", required=True, help="Input CSV with features and ml_label/label column")
    p.add_argument("--outdir", required=False, help="Output models directory")
    p.add_argument("--n_estimators", type=int, default=200)
    p.add_argument("--max_features", type=int, default=20000)
    args = p.parse_args()
    main(args)
