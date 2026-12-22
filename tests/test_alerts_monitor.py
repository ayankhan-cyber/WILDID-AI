from datetime import datetime, timedelta

import numpy as np
import pytest

import config
from src import profile_db as db
from src.alerts import AlertManager, build_message
from src.geo import alert_level, haversine_km, villages_in_range
from src.monitor import StreamAnalyzer
from src.registry import next_tiger_id, rename_tiger
from src.reid import TigerReidentifier, l2norm

CAM = {"camera_id": "C1", "name": "Gate", "latitude": 20.0, "longitude": 79.0}
NEAR = {"name": "Near", "latitude": 20.01, "longitude": 79.0, "contact": "123"}      # ~1.1 km
MID = {"name": "Mid", "latitude": 20.03, "longitude": 79.0}                          # ~3.3 km
FAR = {"name": "Far", "latitude": 20.2, "longitude": 79.0}                           # ~22 km


def test_geo():
    assert haversine_km(20, 79, 20, 79) == 0
    assert 1.0 < haversine_km(20, 79, 20.01, 79) < 1.2
    assert [alert_level(d) for d in (1, 3, 9)] == ["RED", "YELLOW", "GREEN"]
    r = villages_in_range(CAM, [FAR, MID, NEAR])
    assert [(v["name"], lvl) for v, _, lvl in r] == [("Near", "RED"), ("Mid", "YELLOW")]


def ev(tiger="TGR-001", ts=None, reliable=False):
    return {"tiger_id": tiger, "camera": CAM, "timestamp": ts or datetime.now().astimezone().isoformat(),
            "identity_reliable": reliable, "image_path": None}


def test_message_has_key_facts():
    m = build_message(ev(), NEAR, 1.1, "RED")
    assert "TGR-001 (identity unverified)" in m and "Near" in m and "Gate" in m and "maps.google.com" in m and "बाघ" in m
    assert "unverified" not in build_message(ev(reliable=True), NEAR, 1.1, "RED")


def test_dispatch_dry_run_and_cooldown(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "LOGS_DIR", tmp_path / "logs")
    dbp = tmp_path / "t.db"; db.init_db(dbp)
    am = AlertManager(live=False, db_path=dbp, require_approval=False, forest_contacts='')
    rng = villages_in_range(CAM, [NEAR, MID])
    t0 = datetime.now().astimezone()
    recs = am.dispatch(ev(ts=t0.isoformat()), rng)
    assert [r["level"] for r in recs] == ["RED", "YELLOW"] and all(r["dry_run"] == 1 and not r["delivered"] for r in recs)
    assert am.dispatch(ev(ts=(t0 + timedelta(minutes=5)).isoformat()), rng) == []           # cooldown
    assert len(am.dispatch(ev(ts=(t0 + timedelta(minutes=45)).isoformat()), rng)) == 2      # after cooldown
    assert len(db.recent_alerts(10, dbp)) == 4


def test_live_uses_channels(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "LOGS_DIR", tmp_path / "logs")
    dbp = tmp_path / "t.db"; db.init_db(dbp)
    sent = []
    class Ch:
        name = "fake"
        def available(self): return True
        def send(self, text, village, level=None, voice=None, short=None): sent.append(village["name"]); return True
    class Bad(Ch):
        name = "bad"
        def send(self, text, village, level=None, voice=None, short=None): raise OSError("down")
    am = AlertManager(live=True, channels=[Bad(), Ch()], db_path=dbp, require_approval=False, forest_contacts='')
    recs = am.dispatch(ev(), villages_in_range(CAM, [NEAR]))
    assert sent == ["Near"] and recs[0]["delivered"] == 1 and recs[0]["channels"] == "fake" and recs[0]["dry_run"] == 0


class ColourEmbedder:
    tag = "colour"; head = None
    def embed_many(self, images):
        return np.stack([l2norm(np.array(im.convert("RGB")).reshape(-1, 3).mean(0) + 1) for im in images])
    def embed(self, im): return self.embed_many([im])[0]


class FixedDetector:
    def detect(self, frame): return [{"box": [20, 20, 180, 180], "score": 0.9, "label": "tiger"}]


def frame(colour): return np.full((200, 200, 3), colour, np.uint8)


@pytest.fixture
def env(tmp_path, monkeypatch):
    for name in ("LOGS_DIR", "OUTPUT_DIR", "CACHE_DIR", "ANIMALS_DIR"):
        monkeypatch.setattr(config, name, tmp_path / name)
    dbp = tmp_path / "t.db"; db.init_db(dbp)
    reid = TigerReidentifier(gallery_dir=tmp_path / "gal", embedder=ColourEmbedder(), threshold=0.999, margin=0.0)
    reid.gallery.cache_path = tmp_path / "c.npz"
    an = StreamAnalyzer(CAM, FixedDetector(), reid, [NEAR, MID], AlertManager(live=False, db_path=dbp, require_approval=False, forest_contacts=''), dbp, identity_reliable=False)
    return an, reid, dbp


def run(an, colour, n=8):
    out = []
    for i in range(n):
        out += an.process(frame(colour), i)
    return out


def test_new_tiger_is_named_and_alerts(env):
    an, reid, dbp = env
    events = run(an, (30, 60, 200))
    assert len(events) == 1                                   # one event per track, not per frame
    e = events[0]
    assert e["tiger_id"] == "TGR-001" and len(e["alerts"]) == 2
    assert db.list_tigers(dbp)[0]["status"] == "auto-unverified"
    s = db.get_recent_sightings(5, dbp)[0]
    assert s["nearest_village"] == "Near" and s["alert_level"] == "RED" and s["camera_id"] == "C1"
    assert (config.OUTPUT_DIR / "alerts").glob("*.jpg")


def test_known_tiger_recognised_again_no_new_id(env):
    an, reid, dbp = env
    run(an, (30, 60, 200))
    an.tracker.tracks.clear()                                 # tiger leaves, later returns
    events = run(an, (30, 60, 200))
    assert events[0]["tiger_id"] == "TGR-001"
    assert len(db.list_tigers(dbp)) == 1


def test_different_tiger_gets_new_name(env):
    an, reid, dbp = env
    run(an, (255, 0, 0)); an.tracker.tracks.clear()
    events = run(an, (0, 255, 0))
    assert events[0]["tiger_id"] == "TGR-002"


def test_rename(env):
    an, reid, dbp = env
    run(an, (30, 60, 200))
    assert rename_tiger(reid, "TGR-001", "Raja", dbp) == "Raja"
    assert (reid.gallery.gallery_dir / "Raja").is_dir() and db.list_tigers(dbp)[0]["tiger_id"] == "Raja"
    assert db.get_recent_sightings(1, dbp)[0]["tiger_id"] == "Raja"
    assert next_tiger_id(reid.gallery.gallery_dir, db_path=dbp) == "TGR-001"


def test_low_confidence_and_short_tracks_do_not_alert(env):
    an, reid, dbp = env
    assert run(an, (10, 10, 10), n=config.ALERT_MIN_HITS - 1) == []
    class Weak(FixedDetector):
        def detect(self, f): return [{"box": [20, 20, 180, 180], "score": 0.3, "label": "tiger"}]
    an.detector = Weak(); an.tracker.tracks.clear()
    assert run(an, (10, 10, 10), n=10) == []


def test_known_tiger_gets_pending_photo_and_folder_log(env):
    an, reid, dbp = env
    run(an, (30, 60, 200)); an.tracker.tracks.clear()
    run(an, (30, 60, 200))                                    # second visit: matched to TGR-001
    folder = reid.gallery.gallery_dir / "TGR-001"
    assert len((folder / "sightings.jsonl").read_text().strip().splitlines()) == 2
    pend = list((folder / "pending").glob("*.jpg"))
    assert len(pend) == 1
    from src.registry import approve_pending, list_pending
    assert list_pending(reid.gallery.gallery_dir)[0][0] == "TGR-001"
    n = len(reid.gallery.ids)
    approve_pending(reid, "TGR-001", pend[0].name)
    assert len(reid.gallery.ids) == n + 1 and not list((folder / "pending").glob("*.jpg"))


def test_approval_flow_and_forest_escalation(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "LOGS_DIR", tmp_path / "logs")
    dbp = tmp_path / "t.db"; db.init_db(dbp)
    db.add_village("Near", 20.01, 79.0, "+911234567890,555", path=dbp)
    got = []
    class Ch:
        name = "fake"
        def available(self): return True
        def send(self, text, village, level=None, voice=None, short=None): got.append((village["name"], level, bool(voice))); return True
    am = AlertManager(live=True, channels=[Ch()], db_path=dbp, require_approval=True, forest_contacts="+919999999999")
    recs = am.dispatch(ev(), villages_in_range(CAM, [NEAR]))
    assert [r["status"] for r in recs] == ["pending", "pending"] and got == []        # nothing sent before approval
    assert {r["village"] for r in recs} == {"Near", "Forest Department"}
    assert len(db.pending_alerts(dbp)) == 2
    am.approve(recs[0]["id"]); am.reject(recs[1]["id"])
    assert got == [("Near", "RED", True)]
    assert db.get_alert(recs[0]["id"], dbp)["status"] == "sent" and db.get_alert(recs[1]["id"], dbp)["status"] == "rejected"
    with pytest.raises(ValueError):
        am.approve(recs[0]["id"])


def test_contact_splitting():
    from src.alerts import is_phone, split_contacts
    assert split_contacts(" -100123, +9198, @grp ,") == ["-100123", "+9198", "@grp"]
    assert is_phone("+9198") and not is_phone("-100123") and not is_phone("@grp")


def test_map_shows_tiger_label_and_distance():
    from src.mapview import build_map, describe
    now = datetime.now().astimezone()
    sight = [{"tiger_id": "TGR-002", "camera_id": "C1", "timestamp": now.isoformat(), "alert_level": "RED", "image_path": None},
             {"tiger_id": "TGR-001", "camera_id": "C1", "timestamp": (now - timedelta(days=3)).isoformat(), "alert_level": "YELLOW"}]
    page = build_map([CAM], [NEAR, FAR], sight).get_root().render()
    assert "TGR-002" in page and "km from Near" in page and "Satellite" in page and "How to read this map" in page
    en, hi = describe(sight, [CAM], [NEAR])
    assert "TGR-002" in en and "Near" in en and "किमी" in hi
    assert describe([], [CAM], [NEAR]) is None
    assert build_map([], [], []).get_root().render()           # empty state still renders


def test_map_view_zooms_to_the_area():
    from src.mapview import view_for
    (lat, lon), z = view_for([(20.0, 79.0), (20.05, 79.06)], pad_km=5)
    assert 19.9 < lat < 20.1 and 11 <= z <= 13               # a ~10 km area, not the whole country
    assert view_for([])[1] == 5
    assert view_for([(20.0, 79.0)], 0.5)[1] >= 14


# ------------------------------------------------------------------ hardening
def _am(tmp_path, monkeypatch, **kw):
    monkeypatch.setattr(config, "LOGS_DIR", tmp_path / "logs")
    dbp = tmp_path / "t.db"; db.init_db(dbp)
    return AlertManager(db_path=dbp, forest_contacts="", **kw), dbp


def test_rejected_alert_does_not_block_the_next_real_one(tmp_path, monkeypatch):
    am, dbp = _am(tmp_path, monkeypatch, live=False, require_approval=True)
    rng = villages_in_range(CAM, [NEAR])
    t0 = datetime.now().astimezone()
    first = am.dispatch(ev(ts=t0.isoformat()), rng)
    assert am.dispatch(ev(ts=(t0 + timedelta(minutes=2)).isoformat()), rng) == []       # pending still blocks duplicates
    am.reject(first[0]["id"])                                                           # operator: false alarm
    again = am.dispatch(ev(ts=(t0 + timedelta(minutes=3)).isoformat()), rng)
    assert len(again) == 1                                                              # the real one is not suppressed


def test_renamed_tiger_cannot_bypass_camera_cooldown(tmp_path, monkeypatch):
    am, dbp = _am(tmp_path, monkeypatch, live=False, require_approval=False)
    rng = villages_in_range(CAM, [NEAR])
    t0 = datetime.now().astimezone()
    assert len(am.dispatch(ev("TGR-001", t0.isoformat()), rng)) == 1
    assert am.dispatch(ev("TGR-002", (t0 + timedelta(minutes=3)).isoformat()), rng) == []   # same camera+village, new name
    assert len(am.dispatch(ev("TGR-002", (t0 + timedelta(minutes=12)).isoformat()), rng)) == 1


def test_pending_expires_and_cannot_be_sent_stale(tmp_path, monkeypatch):
    am, dbp = _am(tmp_path, monkeypatch, live=False, require_approval=True)
    old = (datetime.now().astimezone() - timedelta(minutes=config.ALERT_PENDING_EXPIRE_MIN + 5)).isoformat()
    rec = am.dispatch(ev(ts=old), villages_in_range(CAM, [NEAR]))[0]
    with pytest.raises(ValueError, match="expired"):
        am.approve(rec["id"])
    assert db.get_alert(rec["id"], dbp)["status"] == "expired"
    rec2 = am.dispatch(ev(ts=old), villages_in_range(CAM, [NEAR]))                      # expired ones do not block cooldown
    assert len(rec2) == 1
    assert am.expire_pending()[0] == 1 and db.pending_alerts(dbp) == []


def test_unanswered_red_can_auto_send_when_enabled(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "ALERT_AUTO_APPROVE_RED_MIN", 5)
    am, dbp = _am(tmp_path, monkeypatch, live=False, require_approval=True)
    ts = (datetime.now().astimezone() - timedelta(minutes=8)).isoformat()
    rec = am.dispatch(ev(ts=ts), villages_in_range(CAM, [NEAR]))[0]
    assert am.expire_pending() == (0, 1)
    assert db.get_alert(rec["id"], dbp)["status"] == "dry_run"


def test_operator_is_pinged_when_sos_waits(tmp_path, monkeypatch):
    got = []
    class Ch:
        name = "fake"
        def available(self): return True
        def send(self, text, village, level=None, voice=None, short=None): got.append((village["name"], village["contact"], level, text)); return True
    monkeypatch.setattr(config, "LOGS_DIR", tmp_path / "logs")
    dbp = tmp_path / "t.db"; db.init_db(dbp)
    am = AlertManager(live=False, channels=[Ch()], db_path=dbp, require_approval=True, forest_contacts="")
    am.operator_contacts = "+911111111111"
    am.dispatch(ev(), villages_in_range(CAM, [NEAR, MID]))
    assert len(got) == 1 and got[0][:3] == ("Operator", "+911111111111", "RED") and "waiting for approval" in got[0][3]
    got.clear(); am.operator_contacts = ""
    am.dispatch(ev("TGR-009"), villages_in_range(CAM, [NEAR]))
    assert got == []


def test_sms_is_short_and_has_link():
    from src.alerts import build_sms
    sms = build_sms(ev(), "Near", 1.1, "RED")
    assert len(sms) < 200 and "Near" in sms and "maps.google.com" in sms and "TGR-001?" in sms


def test_single_photo_from_camera_trap_folder_alerts(env):
    an, reid, dbp = env
    an.min_hits, an.enroll_min, an.wait_extra = 1, 1, 0
    events = an.process(frame((200, 40, 40)), 0)              # ONE image only
    assert len(events) == 1 and events[0]["tiger_id"] == "TGR-001" and len(events[0]["alerts"]) == 2


def test_merge_duplicate_tigers(env):
    an, reid, dbp = env
    run(an, (255, 0, 0)); an.tracker.tracks.clear(); run(an, (0, 255, 0))                # TGR-001 and TGR-002
    from src.registry import merge_tigers
    merge_tigers(reid, "TGR-002", "TGR-001", dbp)
    assert not (reid.gallery.gallery_dir / "TGR-002").exists()
    assert [t["tiger_id"] for t in db.list_tigers(dbp)] == ["TGR-001"]
    assert {s["tiger_id"] for s in db.get_recent_sightings(10, dbp)} == {"TGR-001"}
    assert len((reid.gallery.gallery_dir / "TGR-001" / "sightings.jsonl").read_text().strip().splitlines()) == 2
    with pytest.raises(ValueError):
        merge_tigers(reid, "TGR-001", "TGR-001", dbp)


def test_password_gate(monkeypatch):
    from src.auth import password_ok, password_required
    monkeypatch.delenv("WILDID_PASSWORD", raising=False)
    assert not password_required() and password_ok("anything")
    monkeypatch.setenv("WILDID_PASSWORD", "s3cret")
    assert password_required() and password_ok("s3cret") and not password_ok("nope") and not password_ok("")


def test_monitor_pid_detection(tmp_path, monkeypatch):
    from src import procs
    monkeypatch.setattr(procs, "PIDFILE", tmp_path / "m.pid")
    assert procs.monitor_pid() is None
    (tmp_path / "m.pid").write_text("999999")                  # no such process
    assert procs.monitor_pid() is None
    import os
    (tmp_path / "m.pid").write_text(str(os.getpid()))          # a live process that is not monitor.py
    assert procs.monitor_pid() is None


def _geotagged_jpeg(lat_dms, lat_ref, lon_dms, lon_ref, taken="2026:12:22 21:40:05"):
    import io
    from PIL import Image
    exif = Image.Exif()
    exif[0x8825] = {1: lat_ref, 2: lat_dms, 3: lon_ref, 4: lon_dms}
    exif[0x8769] = {36867: taken, 36880: "+05:30"}
    buf = io.BytesIO(); Image.new("RGB", (32, 32), (120, 90, 40)).save(buf, "JPEG", exif=exif)
    return buf.getvalue()


def test_exif_gps_and_time_are_read():
    from src.exif import read_photo_meta
    m = read_photo_meta(_geotagged_jpeg((20.0, 30.0, 36.0), "N", (79.0, 15.0, 0.0), "E"))
    assert abs(m["latitude"] - 20.51) < 1e-6 and abs(m["longitude"] - 79.25) < 1e-6
    assert m["taken_at"] == "2026-12-22T21:40:05+05:30"
    s = read_photo_meta(_geotagged_jpeg((10.0, 0.0, 0.0), "S", (60.0, 0.0, 0.0), "W"))
    assert s["latitude"] == -10.0 and s["longitude"] == -60.0               # southern / western hemisphere


def test_photo_without_gps_or_garbage_is_safe():
    import io
    from PIL import Image
    from src.exif import read_photo_meta
    buf = io.BytesIO(); Image.new("RGB", (8, 8)).save(buf, "PNG")
    assert read_photo_meta(buf.getvalue()) == {"latitude": None, "longitude": None, "taken_at": None}
    assert read_photo_meta(b"not an image")["latitude"] is None


def test_geotagged_photo_sighting_shows_on_map(tmp_path):
    from src.mapview import build_map, describe, with_photo_locations
    dbp = tmp_path / "t.db"; db.init_db(dbp)
    now = datetime.now().astimezone().isoformat()
    db.save_sighting({"tiger_id": "TGR-007", "timestamp": now, "latitude": 20.0, "longitude": 79.0, "alert_level": "RED"}, dbp)
    s = db.get_recent_sightings(5, dbp)
    cams, sights = with_photo_locations([], s)
    assert cams[0]["camera_id"].startswith("photo-") and sights[0]["camera_id"] == cams[0]["camera_id"]
    assert "TGR-007" in build_map(cams, [NEAR], sights).get_root().render()
    assert "TGR-007" in describe(sights, cams, [NEAR])[0]


# ---------------------------------------------------------------- live, all species, per-animal folders
class MultiDetector:
    """Stands in for the zero-shot detector: returns whatever labels the test wants."""
    def __init__(self, labels): self.labels = labels
    def detect_species(self, frame, species, generic=True):
        return [{"box": [10 + 5 * i, 10, 90 + 5 * i, 190], "score": 0.9, "label": l} for i, l in enumerate(self.labels)]


def test_live_all_species_saved_in_own_folders_with_coordinates(env):
    import json
    an, reid, dbp = env
    an.detector, an.species = MultiDetector(["Leopard", "Deer"]), [("Leopard", "a leopard"), ("Deer", "a deer")]
    events = run(an, (90, 120, 60))
    assert sorted(e["species"] for e in events) == ["Deer", "Leopard"]       # one per animal, not per frame
    leo = next(e for e in events if e["species"] == "Leopard")
    assert len(leo["alerts"]) == 2                                              # leopard rule = alert, villages in range
    deer = next(e for e in events if e["species"] == "Deer")
    assert deer["alerts"] == []                                                 # deer rule = no alert
    for sp in ("Leopard", "Deer"):
        folder = config.ANIMALS_DIR / sp
        meta = json.loads(next(folder.glob("*.json")).read_text())
        assert meta["latitude"] == CAM["latitude"] and meta["longitude"] == CAM["longitude"] and meta["camera_id"] == "C1"
        assert next(folder.glob("*.jpg")).is_file()
    rows = {s["species"]: s for s in db.get_recent_sightings(10, dbp)}
    assert rows["Deer"]["latitude"] == CAM["latitude"] and rows["Leopard"]["alert_level"] == "RED"
    assert rows["Deer"]["alert_level"] is None and rows["Leopard"]["image_path"].startswith(str(config.ANIMALS_DIR))


def test_each_tiger_has_its_own_folder_and_follows_rename_and_merge(env):
    an, reid, dbp = env
    run(an, (255, 0, 0)); an.tracker.tracks.clear(); run(an, (0, 255, 0))
    tig = config.ANIMALS_DIR / "Tiger"
    assert sorted(d.name for d in tig.iterdir()) == ["TGR-001", "TGR-002"]
    rename_tiger(reid, "TGR-001", "Raja", dbp)
    assert (tig / "Raja").is_dir() and not (tig / "TGR-001").exists()
    paths = [s["image_path"] for s in db.get_recent_sightings(10, dbp) if s["tiger_id"] == "Raja"]
    assert paths and all(__import__("pathlib").Path(p).is_file() and "Raja" in p for p in paths)
    from src.registry import merge_tigers
    merge_tigers(reid, "TGR-002", "Raja", dbp)
    assert not (tig / "TGR-002").exists() and len(list((tig / "Raja").glob("*.json"))) == 2
    assert all(__import__("pathlib").Path(s["image_path"]).is_file() for s in db.get_recent_sightings(10, dbp))
    from src import animal_store as store
    assert store.list_individuals() == [("Raja", 2)] and len(store.list_captures("Tiger", "Raja")) == 2


def test_species_rule_switched_off_means_no_alert_but_still_saved(env):
    an, reid, dbp = env
    db.set_species_rule("Leopard", "high", 0, path=dbp)
    an.detector, an.species = MultiDetector(["Leopard"]), [("Leopard", "a leopard")]
    events = run(an, (90, 120, 60))
    assert events[0]["alerts"] == [] and list((config.ANIMALS_DIR / "Leopard").glob("*.json"))
