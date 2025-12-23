def build_state(event):
    """
    event contains:
    - ml_label
    - ml_conf
    - src_ip
    - path
    """

    attack_type = event.get("ml_label", "BENIGN")

    conf = float(event.get("ml_conf", 0))
    if conf >= 0.9:
        conf_bucket = "HIGH"
    elif conf >= 0.6:
        conf_bucket = "MEDIUM"
    else:
        conf_bucket = "LOW"

    path = (event.get("path") or "").lower()
    if "login" in path:
        path_cat = "LOGIN"
    elif "search" in path:
        path_cat = "SEARCH"
    else:
        path_cat = "OTHER"

    repeat_offender = bool(event.get("repeat_offender", False))

    return (attack_type, conf_bucket, path_cat, repeat_offender)
