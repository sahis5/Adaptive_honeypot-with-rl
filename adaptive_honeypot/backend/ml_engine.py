# adaptive_honeypot/backend/ml_engine.py
import os
import threading
import logging
import numpy as np
import joblib
from pathlib import Path

# text pipeline
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.preprocessing import LabelEncoder
# ensemble online learning
try:
    from online_learning.ensemble import ensemble_predict
except Exception:
    ensemble_predict = None
# Global model registry (for debug/status, dashboards, etc.)


_logger = logging.getLogger("backend.ml_engine")
MODELS = {}
MODELS_DIR = os.environ.get("AH_MODELS_DIR", os.path.join(os.getcwd(), "models"))

# model holders (thread-safe swap)
_lock = threading.RLock()
_rf_model = None
_xgb_model = None
_text_vect = None
_text_clf = None
_label_enc = None

def _model_path(name):
    return os.path.join(MODELS_DIR, name)

def load_models():
    """Load models from disk into memory (safe to call multiple times)."""
    global _rf_model, _xgb_model, _text_vect, _text_clf, _label_enc
    with _lock:
        try:
            # label encoder
            le_path = _model_path("label_encoder.pkl")
            if os.path.exists(le_path):
                _label_enc = joblib.load(le_path)
                _logger.info("Loaded label encoder: %s", le_path)
            else:
                _label_enc = None
                _logger.warning("Label encoder not found at %s", le_path)

            # numeric multiclass RF
            rf_path = _model_path("rf_multiclass.pkl")
            if os.path.exists(rf_path):
                _rf_model = joblib.load(rf_path)
                MODELS["classifier"] = _rf_model
                _logger.info("Loaded RF multiclass model: %s", rf_path)

            else:
                _rf_model = None

            # xgboost multiclass (optional)
            xgb_path = _model_path("xgb_multiclass.pkl")
            if os.path.exists(xgb_path):
                _xgb_model = joblib.load(xgb_path)
                MODELS["xgb_classifier"] = _xgb_model
                _logger.info("Loaded XGB multiclass model: %s", xgb_path)

            else:
                _xgb_model = None

            # text vectorizer + classifier (text model)
            vect_path = _model_path("text_tfidf.pkl")
            clf_path = _model_path("text_clf.pkl")
            if os.path.exists(vect_path) and os.path.exists(clf_path):
                _text_vect = joblib.load(vect_path)
                _text_clf = joblib.load(clf_path)

                MODELS["vectorizer"] = _text_vect
                MODELS["text_classifier"] = _text_clf

                _logger.info("Loaded text TF-IDF and classifier.")

            else:
                _text_vect = None
                _text_clf = None
        except Exception as e:
            _logger.exception("Failed to load models: %s", e)

# call on import
load_models()

def reload_models():
    """Public API to reload models on demand (hot-swap)."""
    load_models()
    return True

# Utility: convert features dict to numpy array expected by RF
_NUMERIC_FEATURE_ORDER = [
    "len_payload",
    "num_digits",
    "has_sql_keywords",
    "has_xss",
    # add more numeric features here if your features dict includes them
]

def _features_to_array(features):
    # defensive: ensure all keys present
    arr = []
    for k in _NUMERIC_FEATURE_ORDER:
        v = features.get(k, 0) if isinstance(features, dict) else 0
        try:
            arr.append(float(v))
        except Exception:
            arr.append(0.0)
    return np.array(arr).reshape(1, -1)

def predict_multiclass(features: dict, payload: str = "", prefer="rf"):
    """
    Predict from numerical features, then refine using ensemble online learning.
    Returns: (label, conf, probs)
    """
    with _lock:
        try:
            if features is None:
                return ("BENIGN", 0.0, None)

            X = _features_to_array(features)

            model = None
            if prefer == "xgb" and _xgb_model is not None:
                model = _xgb_model
            elif _rf_model is not None:
                model = _rf_model
            elif _xgb_model is not None:
                model = _xgb_model

            if model is None:
                _logger.warning("No numeric multiclass model loaded.")
                return ("BENIGN", 0.0, None)

            # ---- BASE MODEL PREDICTION ----
            if hasattr(model, "predict_proba"):
                probs = model.predict_proba(X)[0]
                classes = getattr(model, "classes_", None)

                if classes is None and _label_enc is not None:
                    classes = list(_label_enc.classes_)
                if classes is None:
                    classes = [str(i) for i in range(len(probs))]

                probs_dict = {str(classes[i]): float(probs[i]) for i in range(len(probs))}
                top_idx = int(np.argmax(probs))
                base_label = str(classes[top_idx])
                base_conf = float(probs_dict.get(base_label, 0.0))
            else:
                pred = model.predict(X)[0]
                if _label_enc is not None:
                    try:
                        pred = _label_enc.inverse_transform([pred])[0]
                    except Exception:
                        pass
                base_label = str(pred)
                base_conf = 1.0
                probs_dict = {base_label: 1.0}

            # ---- ENSEMBLE REFINEMENT ----
            if ensemble_predict:
                try:
                    final_label, final_conf = ensemble_predict(
                        base_label,
                        base_conf,
                        payload or ""
                    )
                    return (final_label, float(final_conf), probs_dict)
                except Exception:
                    _logger.exception("ensemble_predict failed, falling back")

            return (base_label, base_conf, probs_dict)

        except Exception as e:
            _logger.exception("predict_multiclass error: %s", e)
            return ("BENIGN", 0.0, None)


def predict_text_label(text: str):
    """
    Predict label from raw text (payload).
    Returns (label, conf, probs).
    """
    with _lock:
        try:
            if not text or not _text_clf or not _text_vect:
                # fallback: no model loaded
                return ("BENIGN", 0.0, None)
            X = _text_vect.transform([text])
            if hasattr(_text_clf, "predict_proba"):
                probs = _text_clf.predict_proba(X)[0]
                classes = getattr(_text_clf, "classes_", None)
                if classes is None and _label_enc is not None:
                    classes = list(_label_enc.classes_)
                if classes is None:
                    classes = [str(i) for i in range(len(probs))]
                probs_dict = {str(classes[i]): float(probs[i]) for i in range(len(probs))}
                top_idx = int(np.argmax(probs))
                top_label = str(classes[top_idx])
                # decode using label encoder if needed
                if _label_enc is not None:
                    try:
                        if isinstance(top_label, (int, np.integer)) or top_label.isdigit():
                            top_label = _label_enc.inverse_transform([int(top_label)])[0]
                    except Exception:
                        pass
                return (top_label, float(probs_dict.get(top_label, 0.0)), probs_dict)
            else:
                pred = _text_clf.predict(X)[0]
                if _label_enc is not None:
                    try:
                        pred_decoded = _label_enc.inverse_transform([pred])[0]
                        return (pred_decoded, 1.0, {str(pred_decoded): 1.0})
                    except Exception:
                        pass
                return (str(pred), 1.0, {str(pred): 1.0})
        except Exception as e:
            _logger.exception("predict_text_label error: %s", e)
            return ("BENIGN", 0.0, None)

# training helpers can be imported from train_models.py; left minimal here
def models_exist():
    return os.path.exists(_model_path("label_encoder.pkl"))

if __name__ == "__main__":
    print("ml_engine - models dir:", MODELS_DIR)
    print("Label encoder exists:", models_exist())
