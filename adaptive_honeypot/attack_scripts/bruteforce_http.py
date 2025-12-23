import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

URL = "http://localhost:3001/api/login"

session = requests.Session()

adapter = HTTPAdapter(
    pool_connections=20,
    pool_maxsize=20,
    max_retries=Retry(total=0),
)
session.mount("http://", adapter)

creds = ["1234", "password", "admin", "letmein"]

for user in ["admin", "root"]:
    for pwd in creds:
        try:
            r = session.post(
                URL,
                json={"username": user, "password": pwd},
                timeout=2
            )
            print(f"[{user}:{pwd}] -> {r.status_code}")
        except Exception as e:
            print("error:", e)
