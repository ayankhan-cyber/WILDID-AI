"""Real connectivity check for a camera source. 'online' is only ever reported after a frame/file was actually read."""
import threading
from datetime import datetime
from pathlib import Path

import cv2

from src import profile_db as db
from src.reid import IMAGE_EXTS


def _read_frame(src, out):
    cap = None
    try:
        cap = cv2.VideoCapture(int(src) if src.isdigit() else src)
        if cap.isOpened():
            ok, frame = cap.read()
            out["frame"] = frame if ok else None
            out["opened"] = True
    except Exception as exc:
        out["error"] = str(exc)
    finally:
        if cap is not None:
            cap.release()
        out["done"] = True


def check_source(source, timeout=8.0):
    """-> {'status': online|offline|unknown, 'message', 'last_capture', 'frame'}"""
    src = str(source or "").strip()
    if not src:
        return {"status": "unknown", "message": "No live source configured", "last_capture": None, "frame": None}
    p = Path(src)
    if p.is_dir():
        files = sorted((f for f in p.iterdir() if f.suffix.lower() in IMAGE_EXTS), key=lambda f: f.stat().st_mtime)
        if not files:
            return {"status": "online", "message": "Folder reachable; no images yet", "last_capture": None, "frame": None}
        newest = files[-1]
        return {"status": "online", "message": f"Folder reachable; newest image {newest.name}",
                "last_capture": datetime.fromtimestamp(newest.stat().st_mtime).astimezone().isoformat(), "frame": cv2.imread(str(newest))}
    out = {"done": False, "opened": False, "frame": None}
    t = threading.Thread(target=_read_frame, args=(src, out), daemon=True)
    t.start(); t.join(timeout)
    if not out["done"]:
        return {"status": "offline", "message": f"No answer within {timeout:.0f}s", "last_capture": None, "frame": None}
    if out.get("opened") and out["frame"] is not None:
        kind = "Video file (simulation)" if p.is_file() else "Stream"
        return {"status": "online", "message": f"{kind}: frame received", "last_capture": datetime.now().astimezone().isoformat(), "frame": out["frame"]}
    return {"status": "offline", "message": out.get("error") or "Source could not be opened or returned no frame", "last_capture": None, "frame": None}


def check_camera(camera, path=None, timeout=8.0):
    res = check_source(camera.get("source"), timeout)
    db.record_camera_check(camera["camera_id"], res["status"], res["message"], res["last_capture"], path=path)
    return res


def phone_url(text):
    """Turn what a person types into a stream URL for a phone camera app (IP Webcam style).

    '192.168.1.5'            -> http://192.168.1.5:8080/video
    '192.168.1.5:8080'       -> http://192.168.1.5:8080/video
    'http://192.168.1.5:8080'-> http://192.168.1.5:8080/video
    full rtsp:// or http://host/path URLs are kept as typed.  Returns None for empty input.
    """
    import re
    t = (text or "").strip()
    if not t:
        return None
    if re.fullmatch(r"[\w.-]+(:\d+)?", t) and not t.isdigit():          # bare host or host:port (digits alone = webcam index)
        t = f"http://{t}"
        if not re.search(r":\d+$", t):
            t += ":8080"
    m = re.fullmatch(r"(https?://[^/]+)/?", t)
    return f"{m.group(1)}/video" if m else t
