"""Operator-editable settings saved to data/settings.json and applied on top of config.py."""
import json

import config

EDITABLE = {   # name -> (type, min, max)
    "DETECT_THRESHOLD": (float, 0.05, 0.95), "REID_THRESHOLD": (float, 0.3, 0.999), "REID_MARGIN": (float, 0.0, 0.3),
    "RED_ALERT_DISTANCE_KM": (float, 0.1, 50.0), "YELLOW_ALERT_DISTANCE_KM": (float, 0.1, 100.0),
    "ALERT_COOLDOWN_MIN": (int, 1, 1440), "ALERT_CAMERA_COOLDOWN_MIN": (int, 1, 1440), "ALERT_PENDING_EXPIRE_MIN": (int, 5, 1440),
    "ALERT_MIN_HITS": (int, 1, 20), "ALERT_MIN_DET_SCORE": (float, 0.05, 0.99),
}
BOOLS = {"ALERT_REQUIRE_APPROVAL", "AUTO_ENROLL"}
PATH = config.DATA_DIR / "settings.json"


def load(path=None):
    try:
        return json.loads((path or PATH).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def validate(values):
    clean = {}
    for k, v in values.items():
        if k in EDITABLE:
            typ, lo, hi = EDITABLE[k]
            v = typ(v)
            if not lo <= v <= hi:
                raise ValueError(f"{k} must be between {lo} and {hi}")
            clean[k] = v
        elif k in BOOLS:
            clean[k] = bool(v)
    if clean.get("YELLOW_ALERT_DISTANCE_KM", config.YELLOW_ALERT_DISTANCE_KM) < clean.get("RED_ALERT_DISTANCE_KM", config.RED_ALERT_DISTANCE_KM):
        raise ValueError("YELLOW distance must be at least the RED distance")
    return clean


def apply(values=None):
    for k, v in (load() if values is None else values).items():
        if k in EDITABLE or k in BOOLS:
            setattr(config, k, v)


def save(values, path=None):
    clean = validate(values)
    path = path or PATH
    path.parent.mkdir(parents=True, exist_ok=True)
    merged = {**load(path), **clean}
    path.write_text(json.dumps(merged, indent=1), encoding="utf-8")
    apply(merged)
    return merged
