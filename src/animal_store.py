"""Folders of live captures: data/animals/<Species>/  and  data/animals/Tiger/<tiger-id>/ (one folder per tiger).

Every capture = full frame (box drawn) + crop + a .json with camera, GPS, time, confidence. Nothing here is invented:
latitude/longitude are the camera's coordinates at the moment of capture (None when the camera has none).
"""
import json
import re
import shutil
from datetime import datetime
from pathlib import Path

import cv2

import config

INDIVIDUAL_SPECIES = "Tiger"            # species that get one sub-folder per individual
UNIDENTIFIED = "UNIDENTIFIED"


def safe(text, default="Unknown"):
    s = re.sub(r"[^A-Za-z0-9_-]+", "_", str(text or "").strip()).strip("_")[:48]
    return s or default


def root():
    return config.ANIMALS_DIR


def folder_for(species, individual=None):
    sp = safe(species)
    if sp.lower() == INDIVIDUAL_SPECIES.lower():
        sp = INDIVIDUAL_SPECIES
        return root() / sp / safe(individual or UNIDENTIFIED)
    return root() / sp


def save_capture(species, individual, frame_bgr, box, camera, timestamp, confidence=None, similarity=None,
                 label=None):
    """Write image + crop + json. Returns {'image','crop','meta','folder'} as strings."""
    folder = folder_for(species, individual)
    folder.mkdir(parents=True, exist_ok=True)
    try:
        stamp = datetime.fromisoformat(timestamp).strftime("%Y%m%d_%H%M%S")
    except ValueError:
        stamp = safe(timestamp)
    base = f"{stamp}_{safe(camera.get('camera_id'))}"
    n = 0
    while (folder / f"{base}{'' if not n else f'_{n}'}.json").exists():
        n += 1
    base = f"{base}{'' if not n else f'_{n}'}"
    x1, y1, x2, y2 = [int(v) for v in box]
    shown = frame_bgr.copy()
    cv2.rectangle(shown, (x1, y1), (x2, y2), (0, 0, 255), 3)
    cv2.putText(shown, label or individual or species, (x1, max(24, y1 - 8)), cv2.FONT_HERSHEY_SIMPLEX, 0.9, (0, 0, 255), 2)
    img, crop, meta = folder / f"{base}.jpg", folder / f"{base}_crop.jpg", folder / f"{base}.json"
    cv2.imwrite(str(img), shown)
    cv2.imwrite(str(crop), frame_bgr[max(0, y1):y2, max(0, x1):x2])
    rec = {"species": species, "individual": individual if safe(species).lower() == "tiger" else None,
           "timestamp": timestamp, "camera_id": camera.get("camera_id"), "camera_name": camera.get("name"),
           "latitude": camera.get("latitude"), "longitude": camera.get("longitude"),
           "confidence": confidence, "similarity": similarity, "image": img.name, "crop": crop.name}
    meta.write_text(json.dumps(rec, ensure_ascii=False, indent=1), encoding="utf-8")
    return {"image": str(img), "crop": str(crop), "meta": str(meta), "folder": str(folder)}


def annotate_meta(meta_path, rec):
    """Add detection id, GPS status, model and report summary to the capture's json file (next to its image)."""
    try:
        path = Path(meta_path)
        meta = json.loads(path.read_text(encoding="utf-8"))
        for k in ("detection_uid", "gps_status", "gps_source", "gps_accuracy_m", "model_name", "model_version", "verification_status"):
            if rec.get(k) is not None:
                meta[k] = rec[k]
        if rec.get("report_json"):
            meta["report"] = json.loads(rec["report_json"])
        path.write_text(json.dumps(meta, ensure_ascii=False, indent=1), encoding="utf-8")
    except (OSError, ValueError):
        pass                                   # the database row is the record of truth; a sidecar failure must not lose it


def list_species():
    """[(species, number of captures)] — captures of Tiger = all its individuals together."""
    r = root()
    if not r.is_dir():
        return []
    out = []
    for d in sorted(x for x in r.iterdir() if x.is_dir()):
        n = len(list(d.rglob("*.json")))
        out.append((d.name, n))
    return out


def list_individuals(species=INDIVIDUAL_SPECIES):
    d = root() / safe(species)
    if not d.is_dir():
        return []
    return [(x.name, len(list(x.glob("*.json")))) for x in sorted(d.iterdir()) if x.is_dir()]


def list_captures(species, individual=None, limit=500):
    """Newest first. Each item = the json dict + 'path' (image path) + 'crop_path'."""
    d = folder_for(species, individual) if individual is not None else root() / safe(species)
    if not d.is_dir():
        return []
    items = []
    for m in d.rglob("*.json"):
        try:
            rec = json.loads(m.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        rec["path"] = str(m.with_suffix(".jpg"))
        rec["crop_path"] = str(m.parent / rec.get("crop", ""))
        items.append(rec)
    items.sort(key=lambda r: r.get("timestamp") or "", reverse=True)
    return items[:limit]


def _retag(folder, old, new):
    """After moving a tiger folder, point the json files at the new individual name."""
    for m in folder.glob("*.json"):
        try:
            rec = json.loads(m.read_text(encoding="utf-8"))
            rec["individual"] = new
            m.write_text(json.dumps(rec, ensure_ascii=False, indent=1), encoding="utf-8")
        except (OSError, ValueError):
            pass


def rename_individual(old, new, species=INDIVIDUAL_SPECIES):
    src, dst = folder_for(species, old), folder_for(species, new)
    if not src.is_dir():
        return None
    if dst.exists():
        raise ValueError(f"{new} already has a folder")
    shutil.move(str(src), str(dst))
    _retag(dst, old, new)
    return str(dst)


def merge_individuals(src_id, dst_id, species=INDIVIDUAL_SPECIES):
    src, dst = folder_for(species, src_id), folder_for(species, dst_id)
    if not src.is_dir():
        return
    dst.mkdir(parents=True, exist_ok=True)
    for f in list(src.iterdir()):                  # prefix with the old id so nothing is overwritten
        if f.suffix == ".json":
            try:
                rec = json.loads(f.read_text(encoding="utf-8"))
                rec["image"], rec["crop"] = f"{src_id}_{rec['image']}", f"{src_id}_{rec['crop']}"
                f.write_text(json.dumps(rec, ensure_ascii=False, indent=1), encoding="utf-8")
            except (OSError, ValueError, KeyError):
                pass
        shutil.move(str(f), str(dst / f"{src_id}_{f.name}"))
    shutil.rmtree(src, ignore_errors=True)
    _retag(dst, src_id, dst_id)
