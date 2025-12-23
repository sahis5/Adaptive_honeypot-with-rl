def decide_action(decision):
    attack = decision.get("attack_type", "").lower()

    if "sql" in attack:
        return {"action": "redirect", "route": "/fake_admin.html"}

    if "xss" in attack:
        return {"action": "redirect", "route": "/fake_xss.html"}

    if "brute" in attack:
        return {"action": "redirect", "route": "/fake_login.html"}

    if "dos" in attack or "ddos" in attack:
        return {"action": "delay", "delay": 5000}

    return {"action": "allow"}
