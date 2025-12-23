import requests

base = "http://localhost:3001"

paths = [
    "/admin",
    "/login",
    "/api/login",
    "/.env",
    "/config",
    "/metrics",
    "/debug",
    "/wp-admin"
]

for p in paths:
    try:
        r = requests.get(base + p, timeout=1)
        print(f"Scanning {p} -> {r.status_code}")
    except:
        pass
