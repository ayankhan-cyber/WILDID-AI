"""Records each animal visit from the live stream: a video clip from arrival to departure, times, and how it moved in the picture.

Directions are relative to the picture. If the camera itself is carried or turned, they include the camera's own movement.
"""
import json
import queue
import shutil
import subprocess
import threading
from collections import Counter, deque
from datetime import datetime

import cv2

import config
from src import profile_db as db
from src import streaming, winjob
from src.animal_store import safe


def _iso(t):
    return datetime.fromtimestamp(t).astimezone().isoformat()


def describe(path):
    """Plain words for a path [(t, x, y, area)] with x, y, area as fractions of the picture."""
    if len(path) < 2:
        return "seen briefly"
    k = max(1, min(3, len(path) // 2))
    (x0, y0, a0), (x1, y1, a1) = ([sum(p[i] for p in part) / k for i in (1, 2, 3)] for part in (path[:k], path[-k:]))
    words = []
    if abs(x1 - x0) >= 0.1:
        words.append("left to right" if x1 > x0 else "right to left")
    if a0 > 0 and a1 / a0 >= 1.6:
        words.append("coming closer")
    elif a0 > 0 and a1 / a0 <= 1 / 1.6:
        words.append("going away")
    elif abs(y1 - y0) >= 0.1:
        words.append("moving down the picture" if y1 > y0 else "moving up the picture")
    if words:
        return ", ".join(words)
    xs, ys = [p[1] for p in path], [p[2] for p in path]
    return "moved around, ended near where it started" if max(max(xs) - min(xs), max(ys) - min(ys)) >= 0.2 else "stayed in place"


class ClipWriter:
    """Turns JPEG frames into a browser-playable H.264 file in its own thread, so live video never waits for the disk."""

    def __init__(self, path, ffmpeg, fps):
        self.path, self.fps, self.dropped = path, fps, 0
        path.parent.mkdir(parents=True, exist_ok=True)
        self.proc = subprocess.Popen(
            [ffmpeg, "-hide_banner", "-loglevel", "error", "-y", "-f", "mjpeg", "-framerate", str(fps), "-i", "-", "-an",
             "-c:v", "libx264", "-preset", "veryfast", "-crf", "28", "-vf", "scale=out_range=tv,format=yuv420p", "-movflags", "+faststart", str(path)],
            stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        winjob.adopt(self.proc)
        self.q = queue.Queue(maxsize=fps * 30)
        self.thread = threading.Thread(target=self._run, daemon=True, name=f"clip-{path.stem}")
        self.thread.start()

    def put(self, t, jpg):
        try:
            self.q.put_nowait((t, jpg))
        except queue.Full:
            self.dropped += 1

    def _run(self):
        t0, n, last = None, 0, None
        try:
            while (item := self.q.get()) is not None:
                t, jpg = item
                t0 = t if t0 is None else t0
                due = int((t - t0) * self.fps + 0.5)
                while last is not None and n < due:             # repeat the last picture over gaps: the clip keeps real time
                    self.proc.stdin.write(last)
                    n += 1
                self.proc.stdin.write(jpg)
                n, last = n + 1, jpg
        except OSError:                                         # ffmpeg died; keep emptying the queue until told to stop
            while self.q.get() is not None:
                pass

    def finish(self):
        """-> path of the finished clip, or None when it could not be written."""
        self.q.put(None)
        self.thread.join(60)
        try:
            self.proc.stdin.close()
        except OSError:
            pass
        try:
            ok = self.proc.wait(60) == 0
        except subprocess.TimeoutExpired:
            self.proc.kill()
            ok = False
        return str(self.path) if ok and self.path.is_file() and self.path.stat().st_size else None


class MovementRecorder:
    """add_frame() gets every live frame, update() every analysis result. One saved movement per visit (long visits: several parts)."""

    def __init__(self, camera, locate=None, db_path=None, is_demo=1, ffmpeg=None, log=print):
        self.camera, self.locate, self.db_path, self.is_demo, self.log = camera, locate, db_path, is_demo, log
        self.ffmpeg = ffmpeg or streaming.find_binary("ffmpeg")
        self.pre = deque()                       # [(t, jpg)] the seconds before an animal is confirmed
        self.hits = deque()                      # [(t, dets, size)] sightings not yet confirmed as a visit
        self.cur, self.shape, self._next = None, None, 0.0
        self.lock, self._ending = threading.Lock(), []

    # ---- live frames
    def add_frame(self, frame, t):
        if t < self._next:
            return
        self._next = max(self._next + 1 / config.CLIP_FPS, t - 1 / config.CLIP_FPS)
        h, w = frame.shape[:2]
        s = min(1.0, config.CLIP_MAX_WIDTH / w)
        size = (int(w * s) // 2 * 2, int(h * s) // 2 * 2)
        ok, buf = cv2.imencode(".jpg", frame if size == (w, h) else cv2.resize(frame, size, interpolation=cv2.INTER_AREA),
                               [cv2.IMWRITE_JPEG_QUALITY, 85])
        if not ok:
            return
        jpg = buf.tobytes()
        with self.lock:
            if size != self.shape:               # phone turned: one video file cannot change its size
                self._end()
                self.pre.clear()
                self.shape = size
            self.pre.append((t, jpg))
            while t - self.pre[0][0] > config.CLIP_PREROLL_S:
                self.pre.popleft()
            if self.cur and self.cur["writer"]:
                self.cur["writer"].put(t, jpg)

    # ---- analysis results
    def update(self, dets, size, t):
        """dets: [{'box','label'}] of the frame taken at time t; size: (width, height) of that frame."""
        with self.lock:
            if dets:
                if self.cur is None:
                    self.hits.append((t, dets, size))
                    while t - self.hits[0][0] > config.CLIP_PREROLL_S:
                        self.hits.popleft()
                    if len(self.hits) >= config.CLIP_MIN_HITS:
                        self._begin()
                else:
                    self._note(t, dets, size)
                    if t - self.cur["part_start"] >= config.CLIP_MAX_S:      # long visit: save this part, go straight on
                        self._end()
                        self.hits.append((t, dets, size))
                        self._begin(preroll=False)
            self._expire(t)

    def tick(self, t):
        """Call when there is nothing to analyse (stream down), so an open visit is still closed and saved."""
        with self.lock:
            self._expire(t)

    def _expire(self, t):
        if self.cur and t - self.cur["last"] > config.CLIP_END_S:
            self._end()

    def _begin(self, preroll=True):
        first = self.hits[0][0]
        self.cur = {"first": first, "last": first, "part_start": self.hits[-1][0], "labels": Counter(), "max": 0, "path": [],
                    "gps0": self._gps(), "writer": self._writer(first)}
        for t, dets, size in self.hits:
            self._note(t, dets, size)
        self.hits.clear()
        if self.cur["writer"] and preroll:
            for t, jpg in self.pre:
                self.cur["writer"].put(t, jpg)

    def _writer(self, t):
        if not self.ffmpeg:
            self.log("movement saved without video: ffmpeg not found")
            return None
        folder = config.CLIPS_DIR / safe(self.camera["camera_id"])
        try:
            folder.mkdir(parents=True, exist_ok=True)
            if shutil.disk_usage(folder).free < config.CLIP_MIN_FREE_GB * 1e9:
                self.log(f"movement saved without video: less than {config.CLIP_MIN_FREE_GB} GB free on the disk")
                return None
            return ClipWriter(folder / f"{datetime.fromtimestamp(t):%Y%m%d_%H%M%S_%f}.mp4", self.ffmpeg, config.CLIP_FPS)
        except OSError as exc:
            self.log(f"movement saved without video: {exc}")
            return None

    def _gps(self):
        return self.locate() if self.locate else {"status": "unavailable", "latitude": None, "longitude": None, "accuracy_m": None}

    def _note(self, t, dets, size):
        c, (w, h) = self.cur, size
        pts = [((d["box"][0] + d["box"][2]) / 2 / w, (d["box"][1] + d["box"][3]) / 2 / h,
                (d["box"][2] - d["box"][0]) * (d["box"][3] - d["box"][1]) / (w * h)) for d in dets]
        if c["path"]:                            # stay with the same animal: the one closest to where it was last seen
            _, px, py, _ = c["path"][-1]
            x, y, a = min(pts, key=lambda p: (p[0] - px) ** 2 + (p[1] - py) ** 2)
        else:
            x, y, a = max(pts, key=lambda p: p[2])
        c["path"].append((t, round(x, 4), round(y, 4), round(a, 5)))
        c["last"], c["max"] = t, max(c["max"], len(dets))
        c["labels"].update(d["label"] for d in dets)

    def _end(self):
        self.hits.clear()
        cur, self.cur = self.cur, None
        if cur:
            cur["gps1"] = self._gps()
            th = threading.Thread(target=self._save, args=(cur,), daemon=True)      # finishing the file must not pause analysis
            self._ending = [x for x in self._ending if x.is_alive()] + [th]
            th.start()

    def _save(self, c):
        try:
            clip = c["writer"].finish() if c["writer"] else None
            known = Counter({k: n for k, n in c["labels"].items() if k != config.UNKNOWN_LABEL}) or c["labels"]
            g0, g1 = c["gps0"], c["gps1"]
            db.save_movement({
                "camera_id": self.camera["camera_id"], "camera_name": self.camera.get("name"), "species": known.most_common(1)[0][0],
                "started": _iso(c["first"]), "ended": _iso(c["last"]), "animals": c["max"], "direction": describe(c["path"]),
                "path_json": json.dumps([[round(t - c["first"], 2), x, y, a] for t, x, y, a in c["path"]]),
                "clip_path": clip, "latitude": g0["latitude"], "longitude": g0["longitude"], "gps_status": g0["status"],
                "gps_accuracy_m": g0["accuracy_m"], "end_latitude": g1["latitude"], "end_longitude": g1["longitude"],
                "is_demo": self.is_demo}, self.db_path)
        except Exception as exc:                 # noqa: BLE001 - runs in a thread: say what went wrong instead of vanishing
            self.log(f"movement could not be saved: {type(exc).__name__}: {exc}")

    def close(self, timeout=60):
        with self.lock:
            self._end()
        for th in self._ending:
            th.join(timeout)
