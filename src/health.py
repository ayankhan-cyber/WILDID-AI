"""Is watching really working? Four checks in the order a person sets things up. Only measured facts, no guesses."""
from datetime import datetime

import config
from src import procs, streaming
from src import profile_db as db


def video_cameras(cams):
    return [c for c in cams if streaming.is_streamable(c.get("source"))]


def live_ids(cams):
    """Ids of the cameras whose video is arriving right now."""
    if not procs.service_pid("stream"):                         # asking a stopped media server costs 2 s per camera
        return set()
    return {c["camera_id"] for c in video_cameras(cams) if streaming.stream_status(c["camera_id"])["live"]}


def _located(c, now):
    if c.get("latitude") is not None:
        return True
    fix = db.latest_gps_fix(c["camera_id"])
    return bool(fix) and (now - datetime.fromisoformat(fix["timestamp"])).total_seconds() <= config.GPS_MAX_AGE_S


def _names(cams):
    return ", ".join(c.get("name") or c["camera_id"] for c in cams[:3]) + (f" and {len(cams) - 3} more" if len(cams) > 3 else "")


def check(cams, live=None, now=None):
    """[{'key', 'label', 'state', 'text', 'cameras'}]; state: done | todo (the next thing to do) | later (waits for an earlier step)."""
    now = now or datetime.now().astimezone()
    video = video_cameras(cams)
    live = live_ids(cams) if live is None else live
    on = [n for n in ("stream", "detect") if procs.service_pid(n)]
    silent = [c for c in video if c["camera_id"] not in live]
    lost = [c for c in video if not _located(c, now)]
    steps = [
        ("camera", "Camera added", bool(video), _names(video) if video else "No camera with live video yet", []),
        ("monitoring", "Monitoring on", len(on) == 2, "Video and animal detection are running" if len(on) == 2 else
         "Off" if not on else "Only video is running" if on == ["stream"] else "Only detection is running", []),
        ("video", "Video arriving", bool(video) and not silent, "Receiving from " + _names(video) if not silent else "Nothing from " + _names(silent), silent),
        ("location", "Location known", bool(video) and not lost, "Ready for the map" if not lost else "Not yet for " + _names(lost), lost),
    ]
    out, blocked = [], False
    for key, label, ok, text, which in steps:
        state = "done" if ok else "later" if blocked else "todo"
        # a missing location does not stop anything else, so only the first three steps hold up the ones after them
        blocked = blocked or (not ok and key != "location")
        out.append({"key": key, "label": label, "state": state, "text": text, "cameras": which})
    return out
