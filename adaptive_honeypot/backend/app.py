# backend/app.py
import os
import time
import threading
import signal
import logging
import shlex
from .filter import decide_route
import subprocess
from collections import deque
from .ml_engine import MODELS
from pathlib import Path
MODEL_BASE_DIR = Path.home() / ".config" / "AdaptiveHoneypot" / "models"
Q_TABLE_PATH = Path("/app/backend/data/q_table.json")
from . import ml_engine
from flask import render_template
from collections import defaultdict

ip_hits = defaultdict(int)


RECENT_EVENTS = deque(maxlen=200)
def honeypot_allowed():
    return _app_config.get("honeypot_enabled", True)

def log_http_request_to_honeypot(req):
    try:
        payload = req.query_string.decode("utf-8", errors="ignore")

        data = {
            "src_ip": req.remote_addr,
            "method": req.method,
            "path": req.path,
            "original_url": req.url,
            "query": dict(req.args),
            "payload": payload,
        }

        decision = decide_route({
            "src_ip": data["src_ip"],
            "payload": payload,
        })

        payload_l = payload.lower()

        if "password" in payload_l or "login" in payload_l:
            decision["attack_type"] = "Brute Force"
            decision["confidence"] = 0.99
            decision["route"] = "redirect"
            try:
                decision["confidence"] = float(decision.get("confidence", 0.0))
            except Exception:
                decision["confidence"] = 0.0


        # 🔴 ADD THIS BLOCK
        RECENT_EVENTS.append({
            "ts": time.time(),
            "src_ip": data.get("src_ip", request.remote_addr),
            "payload": data.get("payload"),
            "decision": decision,
            "action": decision.get("route", "normal"),
        })

        event = {
            "ts": time.time(),
            "src_ip": data["src_ip"],
            "payload": payload,
            "decision": decision,
            "action_result": {"action": decision.get("route", "normal")},
        }

        RECENT_EVENTS.append(event)

        # also log to file
        log_event({
            "event": "travel_ui",
            "src_ip": data["src_ip"],
            "payload": payload,
            "decision": decision,
            "ts": time.time(),
        })

    except Exception:
        app.logger.exception("Travel UI honeypot logging failed")


# import the csv ingest runner (adjust for package vs script layouts)
try:
    from .csv_ingest import run_loop as csv_run_loop
except Exception:
    from csv_ingest import run_loop as csv_run_loop

# local ml logging helper (new file: backend/ml_logging.py)
# If backend is a package and this file is executed as module, use relative if required.
log_request_payload = None


from flask import Flask, request, jsonify, redirect
from flask_cors import CORS

# optional ml reload
try:
    from .ml_engine import reload_models
except Exception:
    reload_models = None

# internal modules
from .logger import log_event, read_last

from .decision_engine import choose_action, perform_action, update_q
from .honeypot_handlers import serve_fake_page, fake_db_response
from .rl_agent import update as rl_update

# config, logging, auth
from .logging_config import setup_logging
from .config import (
    ADMIN_TOKEN,
    LOG_PATH,
    HONEYPOT_ENABLED,
    ML_CONF_THRESHOLD,
    HONEYPOT_BIND_HOST,
    HONEYPOT_BIND_PORT,
)
from .auth import require_admin
from .metrics import metrics_response

app = Flask(__name__)
setup_logging()
CORS(app)

_app_config = {
    "ml_conf_threshold": ML_CONF_THRESHOLD if ML_CONF_THRESHOLD is not None else 0.65,
    "honeypot_enabled": bool(HONEYPOT_ENABLED),
}
app.logger.info("Adaptive Honeypot starting", extra={"config": _app_config})
@app.before_request
def skip_internal_routes():
    # Prevent duplicate honeypot logging for internal/system routes
    if request.path.startswith((
        "/static",
        "/metrics",
        "/debug",
        "/logs",
        "/honeypot",
        "/simulate_traffic",
        "/compare",
        "/search"
    )):
        return


@app.route("/config", methods=["GET", "POST"])
def config_handler():
    global _app_config
    if request.method == "GET":
        return jsonify(_app_config)
    try:
        data = request.get_json(force=True)
        for k, v in data.items():
            if k in _app_config:
                _app_config[k] = v
        app.logger.info("Config updated via API", extra={"new_config": _app_config})
        return jsonify({"status": "ok", "config": _app_config})
    except Exception as e:
        app.logger.exception("config_handler error")
        return jsonify({"status": "error", "error": str(e)}), 400


@app.route("/toggle_honeypot", methods=["POST"])
@require_admin
def toggle_honeypot():
    global _app_config
    data = request.get_json(force=True) or {}

    if "enabled" not in data:
        return jsonify({"error": "Missing 'enabled' field"}), 400

    _app_config["honeypot_enabled"] = bool(data["enabled"])

    app.logger.info(
        "Honeypot toggled",
        extra={"honeypot_enabled": _app_config["honeypot_enabled"]}
    )

    return jsonify({
        "status": "ok",
        "honeypot_enabled": _app_config["honeypot_enabled"]
    })



@app.route("/reload_models", methods=["POST"])
@require_admin
def http_reload_models():
    if reload_models is None:
        return jsonify({"status": "error", "error": "reload_models not available"}), 501
    try:
        reload_models()
        app.logger.info("Models reloaded via API")
        return jsonify({"status": "ok", "message": "models reloaded"}), 200
    except Exception as e:
        app.logger.exception("reload_models failed")
        return jsonify({"status": "error", "error": str(e)}), 500


@app.route("/retrain_now", methods=["POST"])
@require_admin
def retrain_now():
    """
    Protected endpoint to retrain models using the appended CSV.
    WARNING: This runs a blocking subprocess inside the container. For demo/local use only.
    """
    try:
        csv_path = os.environ.get("AH_APPEND_CSV", "/app/backend/data/cicids_append.csv")
        model_dir = os.path.expanduser("~/.config/AdaptiveHoneypot/models")
        # ensure path exists
        os.makedirs(model_dir, exist_ok=True)
        cmd = f"python /app/backend/train_models.py --csv {shlex.quote(csv_path)} --outdir {shlex.quote(model_dir)} --n_estimators 200"
        app.logger.info("Starting retrain subprocess", extra={"cmd": cmd})
        proc = subprocess.run(shlex.split(cmd), capture_output=True, text=True, timeout=3600)
        if proc.returncode != 0:
            app.logger.error("retrain failed", extra={"stdout": proc.stdout, "stderr": proc.stderr})
            return jsonify({"status": "error", "stdout": proc.stdout, "stderr": proc.stderr}), 500
        # try reload
        try:
            if reload_models:
                reload_models()
        except Exception:
            app.logger.exception("reload_models failed after retrain")
        return jsonify({"status": "ok", "stdout": proc.stdout}), 200
    except Exception as e:
        app.logger.exception("retrain_now failed")
        return jsonify({"status": "error", "error": str(e)}), 500


@app.route("/")
def index():
    return "Adaptive Honeypot Backend Running"

@app.route("/simulate_traffic", methods=["POST"])
def simulate_traffic():
    data = request.get_json(force=True) or {}

    src_ip = data.get("src_ip", request.remote_addr)
    payload = (data.get("payload") or "").lower()

    # -------------------------
    # 1️⃣ Count requests per IP
    # -------------------------
    ip_hits[src_ip] += 1

    # -------------------------
    # 2️⃣ Base ML decision
    # -------------------------
    decision = decide_route({
        "src_ip": src_ip,
        "payload": payload,
    })

    # Normalize decision (IMPORTANT)
    decision.setdefault("attack_type", "BENIGN")
    decision.setdefault("confidence", 0.0)
    decision.setdefault("route", "normal")

    # -------------------------
    # 3️⃣ Behavioral overrides
    # -------------------------

    # 🔴 DoS / DDoS (VOLUME FIRST)
    if ip_hits[src_ip] > 20:
        decision.update({
            "attack_type": "DoS",
            "confidence": 0.92,
            "route": "delay"
        })

        # -------------------------
    # Port Scan Detection
    # -------------------------
    if any(k in payload for k in ["nmap", "masscan", "portscan"]):
        decision.update({
            "attack_type": "Port Scan",
            "confidence": 0.90,
            "route": "delay"
        })

    # -------------------------
    # DoS Detection
    # -------------------------
    if ip_hits[src_ip] > 20:
        decision.update({
            "attack_type": "DoS",
            "confidence": 0.92,
            "route": "delay"
        })


    # 🔴 PORT SCAN
    elif "nmap" in payload or "portscan" in payload or "scan" in payload:
        decision.update({
            "attack_type": "Port Scan",
            "confidence": 0.90,
            "route": "delay"
        })

    # 🔴 BRUTE FORCE (AUTH ONLY)
    elif "password" in payload or "login" in payload:
        decision.update({
            "attack_type": "Brute Force",
            "confidence": 0.95,
            "route": "redirect"
        })

    # 🔴 SQL Injection
    elif "select" in payload or "union" in payload or "--" in payload:
        decision.update({
            "attack_type": "SQL Injection",
            "confidence": 0.99,
            "route": "redirect"
        })

    # 🔴 XSS
    elif "<script" in payload or "onerror=" in payload:
        decision.update({
            "attack_type": "XSS",
            "confidence": 0.97,
            "route": "redirect"
        })


    # -------------------------
    # 4️⃣ Unified event log (🔥 DASHBOARD DEPENDS ON THIS)
    # -------------------------
    event = {
        "event": "incoming",
        "ts": time.time(),
        "src_ip": src_ip,
        "payload": payload,
        "decision": {
            "attack_type": decision["attack_type"],
            "confidence": float(decision["confidence"]),
            "route": decision["route"]
        },
        "action_result": {
            "action": decision["route"]
        }
    }

    RECENT_EVENTS.append(event)
    log_event(event)
    
    # -------------------------
    # 🔐 Honeypot Toggle Check
    # -------------------------
    if not _app_config.get("honeypot_enabled", True):
        return jsonify({
            "action": "normal",
            "decision": decision
        })

    # -------------------------
    # 5️⃣ Response to client
    # -------------------------
    if decision["route"] == "redirect":
        return jsonify({
            "action": "redirect",
            "target": "/honeypot",
            "decision": decision
        })

    if decision["route"] == "delay":
        return jsonify({
            "action": "delay",
            "delay": 3000,
            "decision": decision
        })

    return jsonify({
        "action": "normal",
        "decision": decision
    })


@app.route("/compare")
def compare():
    payload = request.query_string.decode("utf-8", errors="ignore").lower()

    if "select " in payload or "union" in payload or "--" in payload:
        if honeypot_allowed():
            return jsonify({ "action": "redirect", "target": "/honeypot/fakedb" })
        else:
            return jsonify({ "action": "normal", "results": [] })

    if "<script" in payload or "onerror=" in payload:
        if honeypot_allowed():
            return jsonify({ "action": "redirect", "target": "/honeypot" })
        else:
            return jsonify({ "action": "normal", "results": [] })

    return jsonify({
        "action": "normal",
        "results": []
    })








# Honeypot endpoints
@app.route("/honeypot", methods=["GET", "POST"])
def honeypot_page():
    try:
        return serve_fake_page()
    except Exception:
        app.logger.exception("serve_fake_page failed")
        return ("", 500)


@app.route("/metrics")
def metrics():
    return metrics_response()


@app.route("/honeypot/fakedb", methods=["GET", "POST"])
def honeypot_fakedb():
    try:
        return fake_db_response()
    except Exception:
        app.logger.exception("fake_db_response failed")
        return jsonify({"error": "internal"}), 500


@app.route("/honeypot/interaction", methods=["POST"])
def honeypot_interaction():
    data = request.get_json(force=True) or {}
    src = data.get("src_ip", request.remote_addr)
    payload = data.get("payload", "")
    detected_state = data.get("detected_state", "UNKNOWN")
    action_taken = data.get("action_taken", None)

    reward = 0
    try:
        if (
            detected_state
            and "SQL" in str(detected_state).upper()
            and action_taken in ("redirect_honeypot", "fake_data")
        ):
            reward = 1

        try:
            update_q(detected_state, action_taken, reward, detected_state)
        except Exception:
            app.logger.exception("update_q failed")

        log_event({
            "event": "honeypot_interaction",
            "src_ip": src,
            "payload": payload,
            "action": action_taken,
            "reward": reward,
            "ts": time.time(),
        })
    except Exception:
        app.logger.exception("honeypot_interaction handling failed")

    try:
        rl_update(detected_state, action_taken, reward, detected_state)
    except Exception:
        app.logger.exception("rl_update failed")

    return jsonify({"status": "ok", "reward": reward}), 200


@app.route("/logs", methods=["GET"])
def logs():
    rows = read_last(500)
    normalized = []

    for e in rows:
        decision = e.get("decision", {}) or {}
        ts = e.get("ts") or e.get("time") or time.time()

        normalized.append({
            "ts": ts,
            "src_ip": e.get("src_ip", "unknown"),
            "decision": {
                "attack_type": decision.get("attack_type", "Benign"),
                "confidence": float(decision.get("confidence", 0.0)),
                "route": decision.get("route", "normal")
            },
            "action_result": {
                "action": e.get("action_result", {}).get("action", "normal")
            }
        })

    return jsonify(normalized)



@app.route("/debug/status", methods=["GET"])
@require_admin
def debug_status():
    rows = read_last(300)
    events = []

    for e in rows:
        decision = e.get("decision", {}) or {}
        ts = e.get("ts") or e.get("time")

        if not ts:
            continue  # skip malformed entries

        events.append({
            "ts": ts,
            "src_ip": e.get("src_ip", "unknown"),
            "payload": e.get("payload", ""),
            "decision": {
                "attack_type": decision.get("attack_type", "Benign"),
                "confidence": float(decision.get("confidence", 0.0)),
                "route": decision.get("route", "normal"),
            },
            "action_result": {
                "action": e.get("action_result", {}).get("action", "normal")
            }
        })

    return jsonify({
        "status": "ok",
        "honeypot_enabled": _app_config["honeypot_enabled"],  # ✅ ADD THIS
        "models_list": ["RandomForest", "XGBoost", "LightGBM"],
        "q_table_exists": True,
        "recent_events": events
    })







@app.route("/admin", methods=["GET", "POST"])
def admin_panel():
    payload = ""
    if request.method == "POST":
        payload = f"user={request.form.get('username')}&pass={request.form.get('password')}"

    decision = decide_route({
        "src_ip": request.remote_addr,
        "payload": payload
    })
    attack = (decision.get("attack_type") or "").lower()
    if "brute" in attack and honeypot_allowed():
        decision["route"] = "redirect"
    else:
        decision["route"] = "normal"


    RECENT_EVENTS.append({
        "ts": time.time(),
        "src_ip": request.remote_addr,
        "payload": payload,
        "decision": decision,
        "action_result": {"action": decision["route"]},
    })

    # Bruteforce slowdown
    # demo-only fake delay (NON-BLOCKING)


    return render_template("admin_login.html")




# -----------------------
# CSV ingest worker (background, guarded)
# -----------------------
def _start_csv_ingest_if_allowed():
    """
    Start the csv ingest loop in a background thread only when:
      - AH_INGEST_SINGLETON=1 (explicit opt-in), AND
      - not running in Werkzeug reloader child, AND
      - not inside Gunicorn worker process (we want a single master)
    This avoids duplicate ingestion threads across multiple gunicorn workers.
    """
    enabled = os.environ.get("AH_INGEST_SINGLETON", "0") == "1"
    reloader_child = os.environ.get("WERKZEUG_RUN_MAIN", "") == "true"
    # some images set GUNICORN_WORKER or systemd variables; being conservative:
    gunicorn_worker = os.environ.get("GUNICORN_WORKER") is not None or os.environ.get("GUNICORN_PID") is not None

    if not enabled:
        app.logger.info("CSV ingest disabled (AH_INGEST_SINGLETON != 1).")
        return None

    if reloader_child:
        app.logger.info("CSV ingest skipped: Werkzeug reloader child process.")
        return None

    if gunicorn_worker:
        app.logger.info("CSV ingest skipped: running inside a Gunicorn worker.")
        return None

    # start worker
    _ingest_stop = threading.Event()

    def _run_wrapper():
        try:
            app.logger.info("CSV ingest worker starting")
            csv_run_loop(stop_event=_ingest_stop)
        except Exception:
            app.logger.exception("CSV ingest worker crashed")

    _ingest_thread = threading.Thread(target=_run_wrapper, daemon=True, name="csv_ingest")
    _ingest_thread.start()

    # graceful stop handler
    def _stop_workers(signum, frame):
        app.logger.info("CSV ingest stop signal received")
        _ingest_stop.set()

    try:
        signal.signal(signal.SIGTERM, _stop_workers)
        signal.signal(signal.SIGINT, _stop_workers)
    except Exception:
        app.logger.debug("Unable to register signal handlers for ingest (ignored)")

    return _ingest_thread


# call starter (will do checks above)
#_ingest_thread = _start_csv_ingest_if_allowed()
@app.route("/api/timeline", methods=["GET"])
def attack_timeline():
    rows = read_last(200)
    timeline = []

    for e in rows:
        decision = e.get("decision", {}) or {}
        timeline.append({
            "ts": e.get("ts"),
            "src_ip": e.get("src_ip"),
            "attack_type": decision.get("attack_type", "BENIGN"),
            "confidence": decision.get("confidence", 0.0),
            "route": decision.get("route", "normal")
        })

    return jsonify(timeline)

@app.route("/api/hacker_journey/<ip>", methods=["GET"])
def hacker_journey(ip):
    rows = read_last(500)
    journey = []

    for e in rows:
        if e.get("src_ip") == ip:
            decision = e.get("decision", {}) or {}
            journey.append({
                "ts": e.get("ts"),
                "attack_type": decision.get("attack_type", "BENIGN"),
                "route": decision.get("route", "normal"),
                "confidence": decision.get("confidence", 0.0),
                "payload": e.get("payload")
            })

    return jsonify(journey)


if __name__ == "__main__":
    app.logger.info(
        "Starting Adaptive Honeypot HTTP server",
        extra={"host": HONEYPOT_BIND_HOST, "port": HONEYPOT_BIND_PORT},
    )
    app.run(
        host=HONEYPOT_BIND_HOST or "0.0.0.0",
        port=HONEYPOT_BIND_PORT or 5000,
        debug=False,
    )
