"""Two-stage real-time animal detector.

1. YOLO (COCO) runs on every analysed frame and finds animal-shaped things quickly (a candidate, not a verdict).
2. The open-vocabulary species model (OWLv2) looks only at those crops, and only when a box is new or its label is stale.
   If no species scores >= SPECIES_MIN_SCORE the box is labelled "Unknown Animal" (if the model still agrees it is an
   animal) or dropped as a false alarm; the system never guesses a species.
3. When nothing is in view, the whole frame is scanned every FULL_SCAN_EVERY_S seconds, so species that COCO has no class
   for (tiger, leopard, deer, wild boar...) are not missed if YOLO fails to flag them.

Scores are detector confidences, not validated accuracy: the species step is zero-shot and unverified on local footage.
"""
import time

import config
from src.tracker import iou

# COCO class ids that are animals
ANIMAL_CLASSES = {14: "bird", 15: "cat", 16: "dog", 17: "horse", 18: "sheep", 19: "cow", 20: "elephant", 21: "bear",
                  22: "zebra", 23: "giraffe"}


def ensure_yolo_weights(path=None):
    """Return the YOLO weights file, downloading it once from the official Ultralytics release if it is missing."""
    import urllib.request
    path = path or config.YOLO_MODEL
    if not path.is_file():
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".part")
        urllib.request.urlretrieve(f"https://github.com/ultralytics/assets/releases/download/v8.4.0/{path.name}", tmp)
        tmp.replace(path)
    return path


class GatedDetector:
    """Drop-in for TigerDetector.detect_species(frame, species) -> [{'box','score','label'}]."""

    def __init__(self, species_detector=None, yolo=None, gate_conf=None, min_score=None, clock=time.monotonic):
        self._owl, self._yolo = species_detector, yolo
        self.gate_conf = config.GATE_CONF if gate_conf is None else gate_conf
        self.min_score = config.SPECIES_MIN_SCORE if min_score is None else min_score
        self.clock = clock
        self.memo = []                    # [{'box','label','score','t'}] labels recently decided
        self.last_scan = -1e9
        self.last = []                    # detections of the last frame, for the overlay
        self.last_size = (0, 0)
        self.gate_ms = self.species_ms = 0.0

    # lazy loading keeps unit tests and the dashboard light
    @property
    def owl(self):
        if self._owl is None:
            from src.detect import TigerDetector
            self._owl = TigerDetector()
        return self._owl

    @property
    def yolo(self):
        if self._yolo is None:
            from ultralytics import YOLO
            self._yolo = YOLO(str(ensure_yolo_weights()))
        return self._yolo

    def _gate(self, frame):
        res = self.yolo.predict(frame, conf=self.gate_conf, imgsz=config.GATE_IMGSZ, classes=list(ANIMAL_CLASSES), agnostic_nms=True, verbose=False)[0]
        out = []
        for b, c in zip(res.boxes.xyxy.cpu().tolist(), res.boxes.conf.cpu().tolist()):
            out.append(([int(v) for v in b], float(c)))
        return sorted(out, key=lambda t: t[1], reverse=True)[:8]

    def _classify(self, crop, species):
        """-> (label, score) | (UNKNOWN_LABEL, 0) | (None, 0).

        A species wins only with score >= min_score. Otherwise the box is "Unknown Animal" only if the second model agrees
        that it is an animal at all (generic score >= UNKNOWN_CONFIRM_SCORE); if not, the YOLO box was a false alarm (None).
        """
        dets = self.owl.detect_species(crop, species, generic=True)
        spec = [d for d in dets if d["label"] != "Unknown" and d["score"] >= self.min_score]
        if spec:
            return spec[0]["label"], spec[0]["score"]
        if any(d["score"] >= config.UNKNOWN_CONFIRM_SCORE for d in dets):
            return config.UNKNOWN_LABEL, 0.0
        return None, 0.0

    def detect_species(self, frame, species, generic=True):
        h, w = frame.shape[:2]
        self.last_size = (w, h)
        now = self.clock()
        t0 = time.perf_counter()
        boxes = self._gate(frame)
        self.gate_ms = (time.perf_counter() - t0) * 1000
        self.memo = [m for m in self.memo if now - m["t"] < config.LABEL_REUSE_S * 5]
        out, t1 = [], time.perf_counter()
        for box, conf in boxes:
            m = max(self.memo, key=lambda m: iou(m["box"], box), default=None)
            if m and iou(m["box"], box) > 0.4 and now - m["t"] < config.LABEL_REUSE_S:
                label, score = m["label"], m["score"]
                m["box"] = box
            else:
                x1, y1, x2, y2 = box
                pw, ph = int((x2 - x1) * 0.15), int((y2 - y1) * 0.15)
                crop = frame[max(0, y1 - ph):min(h, y2 + ph), max(0, x1 - pw):min(w, x2 + pw)]
                label, score = (None, 0.0) if min(crop.shape[:2]) < 32 else self._classify(crop, species)
                self.memo = [k for k in self.memo if iou(k["box"], box) <= 0.4]
                self.memo.append({"box": box, "label": label, "score": score, "t": now})
            if label is None:
                continue                                          # rejected by the species model: not an animal
            shown = float(conf if label == config.UNKNOWN_LABEL else score)
            if shown >= config.ALERT_MIN_DET_SCORE:                # weaker boxes are not detections: not drawn, not recorded
                out.append({"box": box, "score": shown, "label": label})
        if not boxes and now - self.last_scan >= config.FULL_SCAN_EVERY_S:      # idle safety net
            self.last_scan = now
            for d in self.owl.detect_species(frame, species, generic=False):
                if d["label"] != "Unknown" and d["score"] >= self.min_score:
                    out.append({"box": d["box"], "score": d["score"], "label": d["label"]})
        self.species_ms = (time.perf_counter() - t1) * 1000
        self.last = out
        return out
