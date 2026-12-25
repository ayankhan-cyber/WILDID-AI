"""Per-camera live analysis workers: read the live RTSP stream, detect, de-duplicate, record events, publish overlays."""
import os
import threading
import time
from collections import deque
from datetime import datetime

import config
from src import detections
from src import profile_db as db
from src import streaming
from src.monitor import StreamAnalyzer
from src.tracker import iou

# TCP, and no waiting for more pictures before one is handed over: the boxes must match the live video
os.environ.setdefault("OPENCV_FFMPEG_CAPTURE_OPTIONS", "rtsp_transport;tcp|fflags;nobuffer|flags;low_delay|max_delay;0")
import cv2  # noqa: E402  (after the environment variable so RTSP uses TCP)


class LiveAnalyzer(StreamAnalyzer):
    """StreamAnalyzer plus: one record per animal event (same species at this camera within the cooldown = same event)."""

    def __init__(self, *a, cooldown_s=None, **kw):
        super().__init__(*a, **kw)
        self.cooldown_s = config.EVENT_COOLDOWN_S if cooldown_s is None else cooldown_s
        self.recent = []                  # [{'species','t','tid'}]
        self.suppressed = 0
        self._tid = None
        self._now = None

    def process(self, frame, frame_idx, now=None):
        self._now = now or datetime.now().astimezone()
        return super().process(frame, frame_idx, self._now)

    @property
    def here(self):
        """Where the camera is now: a phone's live GPS if fresh, else its configured position. Village distances and alerts use this."""
        gps = detections.resolve_gps(self.camera, self._now, self.db_path)
        return {**self.camera, "latitude": gps["latitude"], "longitude": gps["longitude"]}

    def _maybe_confirm(self, tid, d, now):
        self._tid = tid
        return super()._maybe_confirm(tid, d, now)

    def _is_duplicate(self, species, now):
        live = {t.track_id: t for t in self.tracker.tracks if t.missed == 0}
        self.recent = [r for r in self.recent if (now - r["t"]).total_seconds() < self.cooldown_s]
        for r in self.recent:
            if r["species"] != species or r["tid"] == self._tid:
                continue
            prev = live.get(r["tid"])
            cur = live.get(self._tid)
            # the earlier animal left view (re-acquired = same event), or this box sits on top of it
            if prev is None or (cur is not None and iou(prev.box, cur.box) > 0.1):
                return True
        return False

    def _count_in_view(self, species):
        live = {t.track_id for t in self.tracker.tracks if t.missed == 0}
        return max(1, sum(1 for k, v in self.data.items() if k in live and v["labels"] and v["labels"].most_common(1)[0][0] == species))

    def enrich(self, rec, d, species, individual, similarity):
        """Attach GPS (honestly labelled), model name/version and the analysis report to the record."""
        import uuid
        now = datetime.fromisoformat(rec["timestamp"])
        gps = detections.resolve_gps(self.camera, now, self.db_path)
        uid = uuid.uuid4().hex
        _, frame, box = d["best"]
        name, version = detections.model_info()
        report = detections.build_report(species, rec["confidence"], rec["timestamp"], gps, self.camera,
                                         self._count_in_view(species), frame, box, uid, individual, similarity, self.db_path)
        rec.update({"detection_uid": uid, "camera_name": self.camera.get("name"), "model_name": name, "model_version": version,
                    "latitude": gps["latitude"], "longitude": gps["longitude"], "gps_status": gps["status"],
                    "gps_source": gps["source"], "gps_accuracy_m": gps["accuracy_m"], "gps_time": gps["time"],
                    "report_json": detections.dumps(report), "verification_status": "unverified"})
        return rec

    def _emit_species(self, species, d, now):
        if self._is_duplicate(species, now):
            self.suppressed += 1
            return None
        ev = super()._emit_species(species, d, now)
        if ev:
            self.recent.append({"species": species, "t": now, "tid": self._tid})
        return ev


class CameraWorker:
    """Grabs the freshest frame of one camera and analyses it at LIVE_ANALYSIS_FPS. Reconnects by itself."""

    def __init__(self, camera, analyzer, on_event=print, url=None, gps=None, recorder=None):
        self.camera, self.analyzer, self.on_event = camera, analyzer, on_event
        self.gps, self.recorder = gps, recorder          # PhoneGps / MovementRecorder, both optional
        self._threads = []
        self.url = url or streaming.rtsp_url(camera["camera_id"])
        self.frame, self.frame_t = None, 0.0
        self.size = (0, 0)
        self.overlay = {"dets": [], "t": 0.0}
        self.events = deque(maxlen=50)
        self.latency_ms, self.connected = 0.0, False
        self._done = deque(maxlen=20)             # completion times of recent analyses -> real processing FPS
        self.frames_analysed, self.errors, self.last_error = 0, 0, ""
        self.started = time.time()
        self._stop = threading.Event()
        self._lock = threading.Lock()

    def start(self):
        for fn in (self._grab, self._analyse):
            self._threads.append(threading.Thread(target=fn, daemon=True, name=f"{fn.__name__}-{self.camera['camera_id']}"))
        if self.gps:
            self._threads.append(threading.Thread(target=self.gps.run, args=(self._stop,), daemon=True))
        for th in self._threads:
            th.start()

    def stop(self):
        self._stop.set()

    def join(self, timeout=30):
        """After stop(): wait until the open movement clip is finished and saved."""
        end = time.time() + timeout
        for th in self._threads:
            th.join(max(0.1, end - time.time()))

    def _grab(self):
        """Keep draining the stream so analysis always sees the newest frame, never a growing backlog."""
        cap, delay = None, 1
        while not self._stop.is_set():
            if cap is None or not cap.isOpened():
                # one decoder thread: with one per processor core every picture arrives as many pictures late (measured: 0.95 s on 16 cores)
                cap = cv2.VideoCapture(self.url, cv2.CAP_FFMPEG, [cv2.CAP_PROP_N_THREADS, 1])
                if not cap.isOpened():
                    self.connected = False
                    self._stop.wait(delay)
                    delay = min(delay * 2, 30)
                    continue
                delay = 1
            ok, fr = cap.read()
            if not ok:
                self.connected = False
                cap.release()
                cap = None
                continue
            self.connected = True
            with self._lock:
                self.frame, self.frame_t, self.size = fr, time.time(), (fr.shape[1], fr.shape[0])
            if self.recorder:
                try:
                    self.recorder.add_frame(fr, self.frame_t)
                except Exception as exc:                    # noqa: BLE001 - a recording problem must not stop the live view
                    self._log(f"recording error: {type(exc).__name__}: {exc}")
        if cap is not None:
            cap.release()

    def _analyse(self):
        period, idx, last_seen = 1.0 / config.LIVE_ANALYSIS_FPS, 0, 0.0
        while not self._stop.is_set():
            t0 = time.time()
            with self._lock:
                fr, ft = self.frame, self.frame_t
            if fr is None or ft == last_seen or t0 - ft > 5:
                if self.recorder:
                    self.recorder.tick(t0)
                self._stop.wait(0.05)
                continue
            last_seen = ft
            idx += 1
            try:
                events = self.analyzer.process(fr, idx)
                det = self.analyzer.detector
                self.overlay = {"t": time.time(), "ft": ft, "w": fr.shape[1], "h": fr.shape[0],
                                "dets": [{"box": d["box"], "label": d["label"], "score": round(d["score"], 3)}
                                         for d in getattr(det, "last", [])]}
                if self.recorder:
                    self.recorder.update(self.overlay["dets"], (fr.shape[1], fr.shape[0]), ft)
                for ev in events:
                    self.events.appendleft({"timestamp": ev["timestamp"], "species": ev.get("species") or ev["tiger_id"],
                                            "confidence": ev.get("confidence"), "image_path": ev.get("image_path")})
                    self.on_event(ev)
            except Exception as exc:                        # noqa: BLE001 - one bad frame must not stop 24/7 analysis
                self.errors += 1
                self.last_error = f"{type(exc).__name__}: {exc}"
                self._log(f"analysis error: {self.last_error}")
            self.latency_ms = (time.time() - t0) * 1000
            self.frames_analysed += 1
            self._done.append(time.time())
            self._stop.wait(max(0.0, period - (time.time() - t0)))
        if self.recorder:
            self.recorder.close()

    def _log(self, msg):
        config.LOGS_DIR.mkdir(exist_ok=True)
        with open(config.LOGS_DIR / "live.log", "a", encoding="utf-8") as f:
            f.write(f"{datetime.now().isoformat(timespec='seconds')} [{self.camera['camera_id']}] {msg}\n")

    @property
    def proc_fps(self):
        d = list(self._done)
        if len(d) < 2 or time.time() - d[-1] > 5:
            return 0.0
        return (len(d) - 1) / max(1e-3, d[-1] - d[0])

    def status(self):
        return {"camera_id": self.camera["camera_id"], "connected": self.connected, "processing_fps": round(self.proc_fps, 1),
                "latency_ms": int(self.latency_ms), "frames_analysed": self.frames_analysed, "errors": self.errors,
                "last_error": self.last_error, "suppressed_duplicates": getattr(self.analyzer, "suppressed", 0),
                "gps_state": self.gps.state if self.gps else None, "gps_message": self.gps.message if self.gps else "",
                "uptime_s": int(time.time() - self.started)}
