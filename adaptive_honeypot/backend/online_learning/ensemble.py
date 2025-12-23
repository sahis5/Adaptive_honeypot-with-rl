import joblib
import numpy as np

BASE_WEIGHT = 0.7
ONLINE_WEIGHT = 0.3

def ensemble_predict(base_pred, base_conf, payload):
    try:
        clf = joblib.load("models/online_model.pkl")
        vec = joblib.load("models/online_vectorizer.pkl")
        enc = joblib.load("models/online_encoder.pkl")

        X = vec.transform([payload])
        probs = clf.predict_proba(X)[0]
        idx = np.argmax(probs)
        online_label = enc.inverse_transform([idx])[0]
        online_conf = probs[idx]

        if online_conf > base_conf:
            return online_label, online_conf

        return base_pred, base_conf

    except Exception:
        return base_pred, base_conf
