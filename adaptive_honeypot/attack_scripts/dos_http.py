import requests
import threading

URL = "http://localhost:3001/compare"

def flood():
    while True:
        try:
            requests.get(URL, timeout=1)
        except:
            pass

threads = []

for _ in range(30):
    t = threading.Thread(target=flood)
    t.start()
    threads.append(t)
