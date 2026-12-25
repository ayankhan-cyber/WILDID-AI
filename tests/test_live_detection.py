from datetime import datetime, timedelta

import numpy as np

import config
from src import profile_db as db
from src.gate import GatedDetector
from src.live import LiveAnalyzer


class FakeYolo:
    def __init__(self, boxes):
        self.boxes = boxes

    def predict(self, frame, **kw):
        import torch

        class R:
            pass
        r = R()
        r.boxes = R()
        r.boxes.xyxy = torch.tensor([b for b, _ in self.boxes], dtype=torch.float32).reshape(-1, 4)
        r.boxes.conf = torch.tensor([c for _, c in self.boxes], dtype=torch.float32)
        return [r]


class FakeOwl:
    """Pretends to be the species model: scores come from a script keyed by crop brightness."""
    def __init__(self, answers):
        self.answers, self.calls = answers, 0

    def detect_species(self, crop, species, generic=True):
        self.calls += 1
        key = int(crop.mean())
        return self.answers.get(key, [])


FRAME = np.zeros((300, 400, 3), np.uint8)
SPECIES = [("Deer", "a deer"), ("Tiger", "a tiger")]


def det(yolo_boxes, owl_answers, clock=lambda: 0.0):
    return GatedDetector(FakeOwl(owl_answers), FakeYolo(yolo_boxes), clock=clock)


def test_species_confident():
    f = FRAME.copy()
    f[:] = 50
    d = det([([10, 10, 200, 200], 0.7)], {50: [{"box": [0, 0, 5, 5], "score": 0.8, "label": "Deer"}]})
    out = d.detect_species(f, SPECIES)
    assert [(o["label"], round(o["score"], 2)) for o in out] == [("Deer", 0.8)]


def test_low_species_score_is_unknown_not_a_guess():
    f = FRAME.copy()
    f[:] = 50
    d = det([([10, 10, 200, 200], 0.7)], {50: [{"box": [0, 0, 5, 5], "score": 0.2, "label": "Deer"},
                                              {"box": [0, 0, 5, 5], "score": 0.15, "label": "Unknown"}]})
    out = d.detect_species(f, SPECIES)
    assert [o["label"] for o in out] == [config.UNKNOWN_LABEL]


def test_gate_false_alarm_is_dropped():
    f = FRAME.copy()
    f[:] = 50
    d = det([([10, 10, 200, 200], 0.9)], {50: [{"box": [0, 0, 5, 5], "score": 0.04, "label": "Bear"}]})
    assert d.detect_species(f, SPECIES) == []


def test_weak_boxes_not_reported():
    f = FRAME.copy()
    f[:] = 50
    d = det([([10, 10, 200, 200], 0.3)], {50: [{"box": [0, 0, 5, 5], "score": 0.12, "label": "Unknown"}]})
    assert d.detect_species(f, SPECIES) == []          # unknown at gate confidence 0.3 < ALERT_MIN_DET_SCORE


def test_label_reuse_avoids_recomputing_species():
    f = FRAME.copy()
    f[:] = 50
    t = [0.0]
    d = det([([10, 10, 200, 200], 0.7)], {50: [{"box": [0, 0, 5, 5], "score": 0.8, "label": "Deer"}]}, clock=lambda: t[0])
    for i in range(5):
        t[0] = i * 0.25
        d.detect_species(f, SPECIES)
    assert d.owl.calls == 1                             # one species call for five frames of the same animal
    t[0] = 3.0
    d.detect_species(f, SPECIES)
    assert d.owl.calls == 2                             # refreshed after LABEL_REUSE_S


def test_idle_full_scan_finds_species_yolo_missed():
    f = FRAME.copy()
    f[:] = 50
    d = det([], {50: [{"box": [30, 30, 100, 100], "score": 0.6, "label": "Tiger"}]}, clock=lambda: 100.0)
    out = d.detect_species(f, SPECIES)
    assert [o["label"] for o in out] == ["Tiger"]
    assert d.detect_species(f, SPECIES) == []           # not again until FULL_SCAN_EVERY_S has passed


class StaticDetector:
    def __init__(self):
        self.script = []
        self.last = []

    def detect_species(self, frame, species):
        return self.script.pop(0) if self.script else []


class NoReid:
    embedder = type("E", (), {"head": None})()


class NoAlerts:
    def dispatch(self, *a, **k):
        return []


def analyzer(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "ANIMALS_DIR", tmp_path / "animals")
    dbp = tmp_path / "t.db"
    db.init_db(dbp)
    cam = {"camera_id": "C1", "name": "Gate", "latitude": None, "longitude": None}
    an = LiveAnalyzer(cam, StaticDetector(), NoReid(), [], NoAlerts(), db_path=dbp, min_hits=2, cooldown_s=30, species=SPECIES)
    return an, dbp


def run(an, script, start=None):
    t0 = start or datetime.now().astimezone()
    events = []
    for i, dets in enumerate(script):
        an.detector.script = [dets]
        events += an.process(np.full((300, 400, 3), 120, np.uint8), i, now=t0 + timedelta(seconds=i * 0.25))
    return events


DEER = {"box": [10, 10, 100, 100], "score": 0.8, "label": "Deer"}


def test_one_record_per_animal_event(tmp_path, monkeypatch):
    an, dbp = analyzer(tmp_path, monkeypatch)
    evs = run(an, [[DEER]] * 12)
    assert len(evs) == 1
    rows = db.search_sightings(path=dbp)
    assert len(rows) == 1 and rows[0]["species"] == "Deer" and rows[0]["verification_status"] == "unverified"


def test_animal_leaving_and_returning_is_same_event(tmp_path, monkeypatch):
    an, dbp = analyzer(tmp_path, monkeypatch)
    gone = [[]] * 12                                    # long enough for the track to be dropped
    evs = run(an, [[DEER]] * 4 + gone + [[DEER]] * 4)
    assert len(evs) == 1 and an.suppressed == 1


def test_two_animals_at_once_are_two_events(tmp_path, monkeypatch):
    an, dbp = analyzer(tmp_path, monkeypatch)
    other = {"box": [250, 150, 350, 280], "score": 0.8, "label": "Deer"}
    evs = run(an, [[DEER, other]] * 6)
    assert len(evs) == 2


def test_different_species_not_merged(tmp_path, monkeypatch):
    an, dbp = analyzer(tmp_path, monkeypatch)
    boar = {"box": [250, 150, 350, 280], "score": 0.8, "label": "Wild boar"}
    evs = run(an, [[DEER, boar]] * 6)
    assert sorted(e["species"] for e in evs) == ["Deer", "Wild boar"]


# ---------------------------------------------------------------- detection records (stage 3)

def test_record_has_uid_model_gps_and_report(tmp_path, monkeypatch):
    import json
    an, dbp = analyzer(tmp_path, monkeypatch)
    an.camera.update(latitude=19.8, longitude=79.3)
    run(an, [[DEER]] * 5)
    r = db.search_sightings(path=dbp)[0]
    assert len(r["detection_uid"]) == 32 and r["model_name"] and "owlv2" in r["model_version"].lower()
    assert (r["gps_status"], r["latitude"], r["longitude"]) == ("fixed", 19.8, 79.3)
    rep = json.loads(r["report_json"])
    assert rep["species"] == "Deer" and rep["record_history"]["status"] == "new" and rep["animals_in_view"] == 1
    assert "unverified" in rep["verification"] and rep["individual_identity"] == "Individual identity unknown."
    meta = json.loads(next((tmp_path / "animals").rglob("*.json")).read_text())
    assert meta["detection_uid"] == r["detection_uid"] and meta["report"]["species"] == "Deer"


def test_no_gps_is_unavailable_not_invented(tmp_path, monkeypatch):
    an, dbp = analyzer(tmp_path, monkeypatch)
    run(an, [[DEER]] * 5)
    r = db.search_sightings(path=dbp)[0]
    assert r["gps_status"] == "unavailable" and r["latitude"] is None and r["longitude"] is None


def test_live_fix_fresh_vs_stale(tmp_path):
    from src import detections
    dbp = tmp_path / "g.db"
    db.init_db(dbp)
    now = datetime.now().astimezone()
    cam = {"camera_id": "P1", "latitude": None, "longitude": None}
    db.record_gps_fix("P1", 19.84, 79.34, 12.0, "phone-browser", (now - timedelta(seconds=10)).isoformat(), dbp)
    g = detections.resolve_gps(cam, now, dbp)
    assert g["status"] == "live" and g["accuracy_m"] == 12.0 and g["latitude"] == 19.84
    later = now + timedelta(seconds=config.GPS_MAX_AGE_S + 60)
    g = detections.resolve_gps(cam, later, dbp)
    assert g["status"] == "stale" and g["latitude"] is None                       # never used as the animal's location
    g = detections.resolve_gps({**cam, "latitude": 20.0, "longitude": 79.0}, later, dbp)
    assert g["status"] == "fixed" and g["latitude"] == 20.0                       # falls back to the configured position


def test_gps_fix_rejects_impossible_values(tmp_path):
    import pytest
    dbp = tmp_path / "g.db"
    db.init_db(dbp)
    for bad in ((91, 10), (10, 181), (0, 0)):
        with pytest.raises(ValueError):
            db.record_gps_fix("P1", *bad, path=dbp)


def test_second_record_says_seen_before(tmp_path, monkeypatch):
    import json
    an, dbp = analyzer(tmp_path, monkeypatch)
    an.cooldown_s = 0
    run(an, [[DEER]] * 5)
    an2, _ = analyzer(tmp_path, monkeypatch)
    an2.db_path = dbp
    run(an2, [[DEER]] * 5, start=datetime.now().astimezone() + timedelta(minutes=5))
    newest = db.search_sightings(path=dbp)[0]
    assert json.loads(newest["report_json"])["record_history"]["status"] == "seen_before"


def test_migration_is_safe_and_idempotent(tmp_path):
    """An old-format database keeps every row; new fields are filled honestly; running twice changes nothing."""
    import sqlite3
    dbp = tmp_path / "old.db"
    con = sqlite3.connect(dbp)
    con.executescript("""CREATE TABLE sightings (id INTEGER PRIMARY KEY AUTOINCREMENT, tiger_id TEXT, camera_id TEXT,
        timestamp TEXT NOT NULL, image_path TEXT, confidence REAL, latitude REAL, longitude REAL, species TEXT);
        CREATE TABLE cameras (camera_id TEXT PRIMARY KEY, name TEXT, latitude REAL, longitude REAL);
        INSERT INTO cameras VALUES ('C1','Gate',20.0,79.0);
        INSERT INTO sightings (tiger_id,camera_id,timestamp,confidence,latitude,longitude,species) VALUES ('TGR-001','C1','2026-12-01T10:00:00',0.9,20.0,79.0,'Tiger');
        INSERT INTO sightings (tiger_id,camera_id,timestamp,confidence,species) VALUES ('UNKNOWN','C1','2026-12-02T10:00:00',0.5,'Tiger');""")
    con.commit(); con.close()
    db.init_db(dbp)
    first = db.search_sightings(path=dbp)
    db.init_db(dbp)
    assert db.search_sightings(path=dbp) == first and len(first) == 2
    with_gps = next(r for r in first if r["latitude"])
    no_gps = next(r for r in first if not r["latitude"])
    assert with_gps["gps_status"] == "recorded" and "legacy" in with_gps["gps_source"] and with_gps["camera_name"] == "Gate"
    assert no_gps["gps_status"] == "unavailable"
    assert len({r["detection_uid"] for r in first}) == 2 and all(r["detection_uid"] for r in first)
