"""Minimal IoU tracker: links detections across processed frames into tracks."""
from dataclasses import dataclass, field


def iou(a, b):
    ix1, iy1 = max(a[0], b[0]), max(a[1], b[1])
    ix2, iy2 = min(a[2], b[2]), min(a[3], b[3])
    inter = max(0, ix2 - ix1) * max(0, iy2 - iy1)
    union = (a[2] - a[0]) * (a[3] - a[1]) + (b[2] - b[0]) * (b[3] - b[1]) - inter
    return inter / union if union > 0 else 0.0


@dataclass
class Track:
    track_id: int
    box: list
    hits: int = 1
    missed: int = 0
    history: list = field(default_factory=list)   # [(frame_idx, box, score)]


class IoUTracker:
    def __init__(self, iou_threshold=0.3, max_age=5):
        self.iou_threshold, self.max_age = iou_threshold, max_age
        self.tracks, self._next_id = [], 1

    def update(self, detections, frame_idx):
        """detections: list of dicts with 'box' and 'score'. Returns [(track, detection)]."""
        pairs = sorted(((iou(t.box, d["box"]), ti, di)
                        for ti, t in enumerate(self.tracks) for di, d in enumerate(detections)),
                       reverse=True)
        used_t, used_d, matched = set(), set(), []
        for score, ti, di in pairs:
            if score < self.iou_threshold:
                break
            if ti in used_t or di in used_d:
                continue
            used_t.add(ti); used_d.add(di)
            matched.append((self.tracks[ti], detections[di]))
        for ti, t in enumerate(self.tracks):
            if ti not in used_t:
                t.missed += 1
        for di, d in enumerate(detections):
            if di not in used_d:
                t = Track(self._next_id, list(d["box"]), hits=0)
                self._next_id += 1
                self.tracks.append(t)
                matched.append((t, d))
        for t, d in matched:
            t.box, t.hits, t.missed = list(d["box"]), t.hits + 1, 0
            t.history.append((frame_idx, list(d["box"]), d["score"]))
        self.tracks = [t for t in self.tracks if t.missed <= self.max_age]
        return matched
