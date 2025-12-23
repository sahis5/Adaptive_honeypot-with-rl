# backend/filter.py
import re

SQLI_RX = re.compile(r"(select|union|drop|insert|update|delete|--|\bor\b\s+\d+=\d+)", re.I)
XSS_RX  = re.compile(r"(<script|javascript:|onerror=|onload=)", re.I)
def precheck_bruteforce(payload):
    keywords = ["admin", "root", "login", "password"]
    hits = sum(1 for k in keywords if k in payload.lower())
    return hits >= 2

def decide_route(data):
    """
    MUST ALWAYS RETURN A DICT
    MUST NEVER THROW
    """

    payload = (data.get("payload") or "").lower()

    if SQLI_RX.search(payload):
        return {
            "route": "honeypot",
            "attack_type": "SQL Injection",
            "confidence": 0.99
        }

    if XSS_RX.search(payload):
        return {
            "route": "honeypot",
            "attack_type": "XSS",
            "confidence": 0.95
        }

    if "nmap" in payload or "masscan" in payload:
        return {
            "route": "honeypot",
            "attack_type": "Port Scan",
            "confidence": 0.9
        }
    
    if precheck_bruteforce(payload):
        return {
            "attack_type": "Brute Force",
            "confidence": 0.95
        }

    return {
        "route": "normal",
        "attack_type": "BENIGN",
        "confidence": 0.0
    }
