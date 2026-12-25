"""What gets stored with every detection: where it was (GPS, honestly labelled), which model said so, and a short report.

Nothing here invents data. A field with no evidence is stored as unavailable / not assessed.
"""
import hashlib
import json
from datetime import datetime

import numpy as np

import config
from src import profile_db as db


def resolve_gps(camera, now=None, path=None):
    """Position to attach to a detection from `camera` at time `now`.

    Priority: a fresh live fix (phone / GPS module, newer than GPS_MAX_AGE_S) > the camera's configured fixed position >
    nothing. A stale live fix is never used as the animal's location: it is reported as 'stale' with no coordinates.
    -> {'status': live|fixed|stale|unavailable, 'source', 'latitude', 'longitude', 'accuracy_m', 'time'}
    """
    now = now or datetime.now().astimezone()
    fix = db.latest_gps_fix(camera["camera_id"], path) if camera.get("camera_id") else None
    stale = None
    if fix:
        try:
            age = (now - datetime.fromisoformat(fix["timestamp"])).total_seconds()
        except ValueError:
            age = float("inf")
        if age <= config.GPS_MAX_AGE_S:
            return {"status": "live", "source": fix["source"], "latitude": fix["latitude"], "longitude": fix["longitude"],
                    "accuracy_m": fix["accuracy_m"], "time": fix["timestamp"]}
        stale = fix
    if camera.get("latitude") is not None and camera.get("longitude") is not None:
        return {"status": "fixed", "source": "camera location (configured)", "latitude": camera["latitude"],
                "longitude": camera["longitude"], "accuracy_m": None, "time": None}
    if stale:
        return {"status": "stale", "source": stale["source"], "latitude": None, "longitude": None,
                "accuracy_m": stale["accuracy_m"], "time": stale["timestamp"]}
    return {"status": "unavailable", "source": None, "latitude": None, "longitude": None, "accuracy_m": None, "time": None}


def model_info(detector=None):
    """(name, version) of the detection models. The version pins the YOLO weights by hash and names the species model."""
    ver = []
    try:
        h = hashlib.sha256()
        with open(config.YOLO_MODEL, "rb") as f:
            h.update(f.read(1 << 20))
        ver.append(f"{config.YOLO_MODEL.name}@{h.hexdigest()[:8]}")
    except OSError:
        ver.append(f"{config.YOLO_MODEL.name}@missing")
    ver.append(config.DETECTOR_MODEL_ID)
    return config.MODEL_NAME, " + ".join(ver)


def size_class(box, frame_shape):
    """Rough distance hint from how much of the frame the animal fills. Not a measurement."""
    h, w = frame_shape[:2]
    frac = max(0.0, (box[2] - box[0]) * (box[3] - box[1]) / float(w * h))
    return "very small / distant" if frac < 0.01 else "small" if frac < 0.05 else "medium" if frac < 0.2 else "large / close"


def light_condition(frame_bgr, box):
    """'infrared-like (colourless)', 'low light' or 'daylight/normal' from the animal's crop. A heuristic, not a sensor reading."""
    x1, y1, x2, y2 = [int(v) for v in box]
    crop = frame_bgr[max(0, y1):y2, max(0, x1):x2]
    if crop.size == 0:
        return "unknown"
    chroma = float(np.mean(np.abs(crop[..., 0].astype(int) - crop[..., 2].astype(int))))
    if chroma < 6:
        return "infrared-like or grayscale image"
    return "low light" if float(crop.mean()) < 55 else "daylight / normal light"


def history_note(species, camera_id, uid_now=None, path=None):
    """'new' or 'seen before' for this species at this camera, from earlier records only."""
    rows = [r for r in db.search_sightings(species=species, camera_id=camera_id, limit=100000, path=path)
            if r.get("detection_uid") != uid_now]
    if not rows:
        return {"status": "new", "text": f"First record of {species} at this camera.", "previous_records": 0, "last_seen": None}
    return {"status": "seen_before", "previous_records": len(rows), "last_seen": rows[0]["timestamp"],
            "text": f"{len(rows)} earlier record(s) of {species} at this camera; most recent {rows[0]['timestamp'][:16].replace('T', ' ')}."}


def build_report(species, confidence, timestamp, gps, camera, count_in_view, frame, box, uid, individual=None,
                 similarity=None, path=None):
    """Analysis report stored with the detection (JSON text). Describes only what the system actually measured."""
    unknown = species == config.UNKNOWN_LABEL
    hist = history_note(species, camera.get("camera_id"), uid, path)
    name, version = model_info()
    return {
        "species": species,
        "species_status": "not identified with enough confidence" if unknown else "AI prediction (unverified)",
        "species_confidence": None if confidence is None else round(float(confidence), 3),
        "animals_in_view": int(count_in_view),
        "timestamp": timestamp,
        "camera": {"id": camera.get("camera_id"), "name": camera.get("name")},
        "gps": gps,
        "record_history": hist,
        "observations": {"apparent_size": size_class(box, frame.shape), "light": light_condition(frame, box)},
        "physical_characteristics": "not assessed (the system has no attribute model; a person adds notes in review)",
        "individual_identity": ("Individual identity unknown." if individual in (None, "UNKNOWN", "UNIDENTIFIED")
                                else f"Candidate match {individual} (identity similarity "
                                     f"{'n/a' if similarity is None else round(float(similarity), 3)}); not verified"),
        "model": {"name": name, "version": version},
        "verification": "unverified: a wildlife officer must confirm before this counts as a confirmed sighting",
    }


def dumps(report):
    return json.dumps(report, ensure_ascii=False)
