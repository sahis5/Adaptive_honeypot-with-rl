import joblib
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.linear_model import SGDClassifier
from sklearn.preprocessing import LabelEncoder
from buffer import fetch_new_samples
import os

MODEL_PATH = "models/online_model.pkl"
VEC_PATH = "models/online_vectorizer.pkl"
ENC_PATH = "models/online_encoder.pkl"

def train_incremental():
    samples = fetch_new_samples()
    if len(samples) < 20:
        print("Not enough samples for incremental training")
        return

    texts, labels = zip(*samples)

    if os.path.exists(MODEL_PATH):
        clf = joblib.load(MODEL_PATH)
        vec = joblib.load(VEC_PATH)
        enc = joblib.load(ENC_PATH)
    else:
        vec = TfidfVectorizer(max_features=4000)
        clf = SGDClassifier(loss="log_loss")
        enc = LabelEncoder()
        labels = enc.fit_transform(labels)
        X = vec.fit_transform(texts)
        clf.partial_fit(X, labels, classes=list(range(len(enc.classes_))))
        joblib.dump(enc, ENC_PATH)
        joblib.dump(vec, VEC_PATH)
        joblib.dump(clf, MODEL_PATH)
        return

    labels = enc.transform(labels)
    X = vec.transform(texts)
    clf.partial_fit(X, labels)

    joblib.dump(clf, MODEL_PATH)
    print("Incremental model updated")
