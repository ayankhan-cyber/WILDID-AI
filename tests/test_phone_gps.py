import json
import threading
from datetime import datetime, timedelta
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest

import config
from src import phone_gps as pg
from src import profile_db as db
from src import wildlife_map as wm
from tests.test_live_detection import DEER, NoReid, StaticDetector, SPECIES, run

NOW = datetime.now().astimezone()
MS = NOW.timestamp() * 1000


class Phone:
    """A small web server that answers like a phone camera app. pages: {path: object to send as JSON}."""
    def __init__(self, pages):
        self.pages, self.asked, outer = pages, [], self

        class H(BaseHTTPRequestHandler):
            def do_GET(self):
                outer.asked.append((self.path, self.headers.get("Authorization")))
                body = outer.pages.get(self.path)
                self.send_response(200 if body is not None else 404)
                self.end_headers()
                self.wfile.write(json.dumps(body).encode() if body is not None else b"no")

            def log_message(self, *a):
                pass
        self.srv = HTTPServer(("127.0.0.1", 0), H)
        self.url = f"http://127.0.0.1:{self.srv.server_port}/video"
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()

    def close(self):
        self.srv.shutdown()
        self.srv.server_close()


@pytest.fixture()
def phone():
    p = Phone({})
    yield p
    p.close()


@pytest.mark.parametrize("payload", [
    {"gps": {"latitude": 20.1, "longitude": 79.2, "accuracy": 8, "time": MS}},
    {"gps": {"unit": "", "desc": ["Latitude", "Longitude", "Accuracy"], "data": [[MS - 9000, [1, 2, 3]], [MS, [20.1, 79.2, 8]]]}},
    {"location": [{"lat": "20.1", "lng": "79.2", "acc": 8}]},
])
def test_parse_labelled_positions(payload):
    f = pg.parse(payload, NOW)
    assert (f["latitude"], f["longitude"], f["accuracy_m"]) == (20.1, 79.2, 8.0)
    assert abs((datetime.fromisoformat(f["timestamp"]) - NOW).total_seconds()) < 1


@pytest.mark.parametrize("payload", [
    {}, [], None, {"gps": {"latitude": 0, "longitude": 0}}, {"gps": {"latitude": 95, "longitude": 79}},
    {"gps": {"latitude": None, "longitude": None}}, {"gps": {"latitude": "NaN", "longitude": 79}},
    {"gps": {"unit": "", "data": [[MS, [20.1, 79.2]]]}},            # numbers without names: never guessed
    {"accel": {"desc": ["Ax", "Ay"], "data": [[MS, [20.1, 79.2]]]}},
])
def test_parse_never_invents(payload):
    assert pg.parse(payload, NOW) is None


def test_parse_prefers_accurate_and_keeps_old_time():
    f = pg.parse({"network": {"latitude": 21, "longitude": 80, "accuracy": 900, "time": MS},
                  "gps": {"latitude": 20.1, "longitude": 79.2, "accuracy": 6, "time": MS - 5000}}, NOW)
    assert f["latitude"] == 20.1
    old = pg.parse({"gps": {"latitude": 20.1, "longitude": 79.2, "time": MS - 600_000}}, NOW)
    assert (NOW - datetime.fromisoformat(old["timestamp"])).total_seconds() == pytest.approx(600, abs=1)       # stays old, so it counts as stale
    ahead = pg.parse({"gps": {"latitude": 20.1, "longitude": 79.2, "time": MS + 900_000}}, NOW)
    assert datetime.fromisoformat(ahead["timestamp"]) <= NOW


def test_read_fix_outcomes(phone):
    assert pg.read_fix(phone.url)["status"] == "no_location"
    phone.pages["/sensors.json"] = {"gps": {"latitude": 20.1, "longitude": 79.2}}
    r = pg.read_fix(phone.url.replace("http://", "http://me:p%40ss@"))
    assert r["status"] == "ok" and r["path"] == "/sensors.json"
    assert phone.asked[-1][1] == "Basic bWU6cEBzcw=="
    phone.close()
    assert pg.read_fix(phone.url, timeout=1)["status"] == "unreachable"
    assert pg.read_fix("0")["status"] == "no_location"


def test_only_phones_are_asked():
    assert pg.is_phone({"camera_type": "PHONE", "source": "http://1.2.3.4:8080/video"})
    assert pg.is_phone({"camera_type": "phone camera", "source": "rtsp://1.2.3.4:8080/h264.sdp"})
    assert not pg.is_phone({"camera_type": "CCTV / IP camera", "source": "http://1.2.3.4/video"})
    assert not pg.is_phone({"camera_type": "PHONE", "source": "0"}) and not pg.is_phone({})


def test_poll_stores_moves_not_every_reading(tmp_path):
    dbp = tmp_path / "g.db"
    db.init_db(dbp)
    seq = [(20.0, 0), (20.0, 5), (20.001, 10), (20.001, 15), (20.001, 45)]
    fixes = [{"latitude": la, "longitude": 79.0, "accuracy_m": 5, "timestamp": (NOW + timedelta(seconds=s)).isoformat()} for la, s in seq]
    g = pg.PhoneGps({"camera_id": "P", "source": "x"}, dbp, read=lambda s: {"status": "ok", "message": "", "fix": fixes.pop(0)})
    for _ in seq:
        g.poll()
    assert [f["latitude"] for f in db.gps_track(path=dbp)] == [20.0, 20.001, 20.001]     # first, moved, keep-alive


def test_phone_position_drives_record_villages_and_alerts(tmp_path, monkeypatch):
    """A phone has no typed position: record, distance to the village and the alert must use its live GPS."""
    from src.live import LiveAnalyzer
    monkeypatch.setattr(config, "ANIMALS_DIR", tmp_path / "animals")
    dbp = tmp_path / "t.db"
    db.init_db(dbp)
    monkeypatch.setattr(db, "species_alert_enabled", lambda *a, **k: True)
    sent = []

    class Alerts:
        def dispatch(self, ev, near):
            sent.append((ev["camera"], near))
            return []
    cam = {"camera_id": "P1", "name": "Phone", "latitude": None, "longitude": None}
    vill = [{"village_id": 1, "name": "V", "latitude": 20.01, "longitude": 79.0}]
    db.record_gps_fix("P1", 20.0, 79.0, 7, pg.SOURCE, NOW.isoformat(), dbp)
    an = LiveAnalyzer(cam, StaticDetector(), NoReid(), vill, Alerts(), db_path=dbp, min_hits=2, cooldown_s=30, species=SPECIES)
    run(an, [[DEER]] * 5, start=NOW)
    r = db.search_sightings(path=dbp)[0]
    assert (r["gps_status"], r["latitude"], r["nearest_village"], r["alert_level"]) == ("live", 20.0, "V", "RED")
    assert sent[0][0]["latitude"] == 20.0 and sent[0][1][0][2] == "RED"
    meta = json.loads(next((tmp_path / "animals").rglob("*.json")).read_text())
    assert meta["latitude"] == 20.0
    assert cam["latitude"] is None                                   # the camera itself still has no fixed position


def test_track_is_split_at_gaps():
    f = [{"camera_id": "P", "latitude": 20 + i / 1e4, "longitude": 79.0, "timestamp": (NOW + timedelta(seconds=s)).isoformat()}
         for i, s in enumerate((0, 30, 60, 1000, 1030))]
    assert [len(p) for p in wm.split_track(f)["P"]] == [3, 2]
    assert "Path of phone P" in wm.build_map([], tracks=wm.split_track(f)).get_root().render()


def test_connect_phone_page_needs_no_coordinates(tmp_path, monkeypatch, phone):
    import numpy as np
    from streamlit.testing.v1 import AppTest
    from src import cameras
    monkeypatch.setattr(config, "DATABASE_PATH", tmp_path / "t.db")
    db.init_db()
    phone.pages["/gps.json"] = {"gps": {"latitude": 20.1, "longitude": 79.2, "accuracy": 8}}
    ok = {"status": "online", "message": "ok", "last_capture": None, "frame": np.zeros((40, 60, 3), np.uint8)}
    monkeypatch.setattr(cameras, "check_source", lambda *a, **k: dict(ok))
    at = AppTest.from_file(str(config.BASE_DIR / "views" / "cameras.py"), default_timeout=60).run()
    next(t for t in at.text_input if t.label == "Phone address").set_value(phone.url).run()
    next(b for b in at.button if b.label == "Test connection").click().run()
    assert not at.exception and any("20.10000, 79.20000" in s.value for s in at.success)
    next(b for b in at.button if b.label == "Save phone camera").click().run()
    assert not at.exception
    cam = db.list_cameras()[0]
    assert cam["camera_id"] == "PHONE1" and cam["latitude"] is None and pg.is_phone(cam)
    assert db.latest_gps_fix("PHONE1")["latitude"] == 20.1
    at = AppTest.from_file(str(config.BASE_DIR / "views" / "overview.py"), default_timeout=60).run()     # a camera without coordinates
    assert not at.exception, [e.value for e in at.exception]


class SwitchPhone(Phone):
    """Like IP Webcam: /gps.json is empty until gps_active is set to on."""
    def __init__(self):
        super().__init__({"/gps.json": {}, "/status.json": {"curvals": {"gps_active": "off"}}})
        outer = self

        class Pages(dict):
            def get(self, k, d=None):
                if k == "/settings/gps_active?set=on":
                    outer.pages.update({"/gps.json": {"gps": {"latitude": 20.1, "longitude": 79.2, "accuracy": 8}},
                                        "/status.json": {"curvals": {"gps_active": "on"}}})
                    return "Ok"
                return super().get(k, d)
        self.pages = Pages(self.pages)


def test_gps_is_switched_on_by_itself(tmp_path):
    p = SwitchPhone()
    try:
        assert pg.read_fix(p.url)["status"] == "no_location"
        assert pg.first_fix(p.url)["fix"]["latitude"] == 20.1
        assert not pg.enable_gps(p.url)                               # already on: left alone
    finally:
        p.close()
    assert not pg.enable_gps(p.url) and not pg.enable_gps("0")


def test_switching_gps_off_on_the_phone_is_respected(tmp_path):
    asked, state = [], {"s": "no_location"}
    g = pg.PhoneGps({"camera_id": "P", "source": "x"}, tmp_path / "x.db", read=lambda s: {"status": state["s"], "message": "", "fix": None},
                    enable=lambda s: asked.append(1) or True)
    for _ in range(3):
        g.poll()
    assert len(asked) == 1
    state["s"] = "unreachable"; g.poll()
    state["s"] = "no_location"; g.poll()
    assert len(asked) == 2                                            # a new connection may ask once more


def test_phone_is_drawn_where_its_gps_says(tmp_path):
    from src import mapview
    dbp = tmp_path / "m.db"
    db.init_db(dbp)
    src = "http://1.2.3.4:8080/video"
    cams = [{"camera_id": i, "name": f"Cam {i}", "camera_type": "PHONE", "source": src, "latitude": la, "longitude": la}
            for i, la in (("A", None), ("B", None), ("C", 20.0))]
    db.record_gps_fix("A", 20.12345, 79.2, 9, pg.SOURCE, (NOW - timedelta(seconds=20)).isoformat(), dbp)
    placed, missing = pg.positions(cams, dbp, NOW)
    assert [(p["camera_id"], p["live"]) for p in placed] == [("A", True)] and [c["camera_id"] for c in missing] == ["B"]
    old = pg.positions(cams, dbp, NOW + timedelta(hours=1))[0]
    assert not old[0]["live"]
    for page in (wm.build_map([], phones=placed), mapview.build_map([], [], [], phones=placed)):
        assert "Cam A: live now" in page.get_root().render() and page.location == [20.12345, 79.2]
    assert "Cam A: last seen" in wm.build_map([], phones=old).get_root().render()


def test_animal_seen_just_before_gps_was_ready_gets_its_place(tmp_path):
    dbp = tmp_path / "w.db"
    db.init_db(dbp)
    for cam, ago, lat in (("P", 40, None), ("P", 500, None), ("OTHER", 40, None), ("P", 30, 21.0)):
        db.save_sighting({"camera_id": cam, "species": "Cat", "timestamp": (NOW - timedelta(seconds=ago)).isoformat(), "latitude": lat,
                          "longitude": lat, "gps_status": "fixed" if lat else "unavailable"}, dbp)
    fix = {"latitude": 20.1, "longitude": 79.2, "accuracy_m": 8, "timestamp": NOW.isoformat()}
    pg.PhoneGps({"camera_id": "P", "source": "x"}, dbp, read=lambda s: {"status": "ok", "message": "", "fix": fix}).poll()
    rows = {r["id"]: r for r in db.search_sightings(path=dbp)}
    assert [rows[i]["latitude"] for i in (1, 2, 3, 4)] == [20.1, None, None, 21.0]
    assert rows[1]["gps_status"] == "live" and "40 s later" in rows[1]["gps_source"]
