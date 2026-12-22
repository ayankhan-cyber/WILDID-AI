"""Live camera monitoring: detect -> track -> name -> locate -> alert."""
import time
from datetime import datetime
from pathlib import Path

import cv2
import numpy as np
from PIL import Image

import config
from src import profile_db as db
from src.geo import alert_level, villages_in_range
from src.registry import add_pending_photo, enroll_new_tiger, log_sighting_to_folder
from src.reid import IMAGE_EXTS, l2norm
from src.tracker import IoUTracker


class FrameSource:
    """Webcam index, RTSP/HTTP URL, video file, or a folder that camera traps drop images into."""

    def __init__(self, source):
        self.source, self.finished, self.cap, self.seen = str(source), False, None, set()
        p = Path(self.source)
        self.kind = ("folder" if p.is_dir() else "capture")
        if self.kind == "capture":
            self._open()
        else:
            self.seen = {f.name for f in p.iterdir()}   # only react to NEW images

    def _open(self):
        s = int(self.source) if self.source.isdigit() else self.source
        self.cap = cv2.VideoCapture(s)
        self.is_file = Path(self.source).is_file()

    def read(self):
        """Returns a BGR frame, or None if nothing is available right now."""
        if self.kind == "folder":
            p = Path(self.source)
            for f in sorted(p.iterdir()):
                if f.suffix.lower() in IMAGE_EXTS and f.name not in self.seen:
                    self.seen.add(f.name)
                    img = cv2.imread(str(f))
                    if img is not None:
                        return img
            return None
        if self.cap is None or not self.cap.isOpened():
            if self.is_file:
                self.finished = True
            else:
                time.sleep(2); self._open()          # stream dropped: reconnect
            return None
        ok, frame = self.cap.read()
        if not ok:
            if self.is_file:
                self.finished = True
            else:
                self.cap.release(); self.cap = None
            return None
        return frame

    def close(self):
        if self.cap is not None:
            self.cap.release()


class StreamAnalyzer:
    def __init__(self, camera, detector, reid, villages, alert_manager, db_path=None,
                 identity_reliable=None, is_demo=1, min_hits=None, enroll_min_embeds=None, wait_extra=3):
        # Stills from a camera trap are single events: one good photo must be enough (min_hits=1, no waiting).
        self.min_hits = config.ALERT_MIN_HITS if min_hits is None else min_hits
        self.enroll_min = config.AUTO_ENROLL_MIN_EMBEDS if enroll_min_embeds is None else enroll_min_embeds
        self.wait_extra = wait_extra
        self.camera, self.detector, self.reid = camera, detector, reid
        self.villages, self.alerts, self.db_path, self.is_demo = villages, alert_manager, db_path, is_demo
        self.reliable = (getattr(reid.embedder, "head", None) is not None) if identity_reliable is None else identity_reliable
        self.tracker = IoUTracker(config.TRACK_IOU_THRESHOLD, config.TRACK_MAX_AGE)
        self.data = {}

    def _best(self, d, n):
        return sorted(d["embs"], key=lambda t: t[0], reverse=True)[:n]

    def process(self, frame, frame_idx, now=None):
        """Process one BGR frame; returns a list of confirmed-sighting events."""
        now = now or datetime.now().astimezone()
        dets = self.detector.detect(frame)
        events, pil = [], None
        for track, det in self.tracker.update(dets, frame_idx):
            d = self.data.setdefault(track.track_id, {"embs": [], "scores": [], "hits": 0, "done": False})
            if d["done"]:
                continue
            d["hits"] += 1
            d["scores"].append(det["score"])
            x1, y1, x2, y2 = det["box"]
            if min(x2 - x1, y2 - y1) >= config.MIN_CROP_SIDE:
                pil = pil or Image.fromarray(cv2.cvtColor(frame, cv2.COLOR_BGR2RGB))
                crop = pil.crop((x1, y1, x2, y2))
                d["embs"].append((det["score"], self.reid.embedder.embed(crop), crop))
                if det["score"] >= d.get("best", (0,))[0]:
                    d["best"] = (det["score"], frame.copy(), list(det["box"]))
                d["embs"] = self._best(d, config.TRACK_MAX_EMBEDDINGS)
            ev = self._maybe_confirm(track.track_id, d, now)
            if ev:
                events.append(ev)
        live = {t.track_id for t in self.tracker.tracks}
        self.data = {k: v for k, v in self.data.items() if k in live or not v["done"]}
        return events

    def _maybe_confirm(self, tid, d, now):
        if d["hits"] < self.min_hits or float(np.mean(d["scores"])) < config.ALERT_MIN_DET_SCORE:
            return None
        if not d["embs"] and d["hits"] < self.min_hits + self.wait_extra:
            return None
        tiger_id, match = "UNIDENTIFIED", None
        if d["embs"]:
            mean = l2norm(np.mean([e for _, e, _ in d["embs"]], axis=0))
            match = self.reid.identify_embedding(mean)
            tiger_id = match["tiger_id"]
            d["known"] = tiger_id != "UNKNOWN"
            if tiger_id == "UNKNOWN":
                ready = len(d["embs"]) >= self.enroll_min
                if config.AUTO_ENROLL and ready:
                    crops = [c for _, _, c in self._best(d, 6)]
                    tiger_id = enroll_new_tiger(self.reid, crops, self.is_demo, self.db_path)
                elif d["hits"] < self.min_hits + self.wait_extra:
                    return None                       # wait a little for more crops before naming
                else:
                    tiger_id = "UNIDENTIFIED"
        d["done"] = True
        return self._emit(tiger_id, match, d, now)

    def _emit(self, tiger_id, match, d, now):
        ts = now.isoformat()
        image_path = None
        if d.get("best"):
            _, snap, box = d["best"]
            cv2.rectangle(snap, (box[0], box[1]), (box[2], box[3]), (0, 0, 255), 3)
            cv2.putText(snap, tiger_id, (box[0], max(24, box[1] - 8)), cv2.FONT_HERSHEY_SIMPLEX, 0.9, (0, 0, 255), 2)
            out = config.OUTPUT_DIR / "alerts"
            out.mkdir(parents=True, exist_ok=True)
            image_path = str(out / f"{now:%Y%m%d_%H%M%S}_{self.camera['camera_id']}_{tiger_id}.jpg")
            cv2.imwrite(image_path, snap)
        near = villages_in_range(self.camera, self.villages, max_km=1e6)[:1]
        dist = near[0][1] if near else None
        ev = {"tiger_id": tiger_id, "camera": self.camera, "timestamp": ts, "image_path": image_path,
              "identity_reliable": self.reliable, "similarity": match["similarity"] if match else None,
              "confidence": float(np.mean(d["scores"]))}
        db.save_sighting({"tiger_id": tiger_id, "camera_id": self.camera["camera_id"], "timestamp": ts,
                          "image_path": image_path, "confidence": ev["confidence"], "similarity": ev["similarity"],
                          "distance_km": dist, "nearest_village": near[0][0]["name"] if near else None,
                          "alert_level": alert_level(dist), "source": "live", "is_demo": self.is_demo}, self.db_path)
        if tiger_id not in ("UNIDENTIFIED", "UNKNOWN"):
            gdir = self.reid.gallery.gallery_dir
            log_sighting_to_folder(gdir, tiger_id, ev)                  # where/when, in the tiger's own folder
            if d.get("known") and d["embs"]:                            # matched an existing tiger: keep photo for review
                add_pending_photo(gdir, tiger_id, self._best(d, 1)[0][2], ev)
        ev["alerts"] = self.alerts.dispatch(ev, villages_in_range(self.camera, self.villages))
        return ev


def run_monitor(cameras, detector, reid, alert_manager, frame_skip=config.MONITOR_FRAME_SKIP, stop=lambda: False,
                on_event=print, db_path=None, is_demo=1, idle_sleep=0.2):
    """Round-robin over cameras that have a `source`. Runs until stop() or all file sources finish."""
    villages = db.list_villages(db_path)
    workers = []
    for c in cameras:
        if not c.get("source"):
            continue
        src = FrameSource(c["source"])
        still = src.kind == "folder"
        workers.append((StreamAnalyzer(c, detector, reid, villages, alert_manager, db_path, is_demo=is_demo,
                                       min_hits=1 if still else None, enroll_min_embeds=1 if still else None,
                                       wait_extra=0 if still else 3), src, [0]))
    last_housekeeping = 0.0
    try:
        while workers and not stop():
            if time.time() - last_housekeeping > 30:        # expire stale unapproved SOS, auto-send unanswered RED if enabled
                last_housekeeping = time.time()
                try:
                    alert_manager.expire_pending()
                except Exception as exc:
                    print(f"[monitor] housekeeping failed: {exc}")
            busy = False
            for w in list(workers):
                an, src, n = w
                frame = src.read()
                if src.finished:
                    workers.remove(w); continue
                if frame is None:
                    continue
                busy = True
                n[0] += 1
                if n[0] % frame_skip == 0 or src.kind == "folder":
                    for ev in an.process(frame, n[0]):
                        on_event(ev)
            if not busy:
                time.sleep(idle_sleep)
    finally:
        for _, src, _ in workers:
            src.close()
