"""Unit tests for the platform modules: auth/roles, review, search, cameras, settings, intel, reports."""
from datetime import datetime, timedelta

import cv2
import numpy as np
import pytest

import config
from src import auth, cameras, reports, settings
from src import profile_db as db


@pytest.fixture()
def P(tmp_path):
    p = tmp_path / "t.db"
    db.init_db(p)
    return p


def sighting(P, tid="TGR-001", cam="C1", ts=None, species="Tiger", **kw):
    ts = ts or datetime.now().astimezone().isoformat()
    return db.save_sighting({"tiger_id": tid, "camera_id": cam, "timestamp": ts, "image_path": "x.jpg", "confidence": 0.9,
                             "similarity": 0.8, "source": "image", "is_demo": 1, "species": species, **kw}, P)


# ------------------------------------------------------------------ auth
def test_password_hash_roundtrip_and_salt():
    h1, h2 = auth.hash_password("correct horse"), auth.hash_password("correct horse")
    assert h1 != h2 and auth.verify_password("correct horse", h1) and not auth.verify_password("wrong", h1)


def test_users_and_login(P):
    assert not auth.users_exist(P)
    auth.create_user("boss", "longpassword", "admin", P)
    assert auth.users_exist(P)
    assert auth.authenticate("boss", "longpassword", P) == "admin"
    assert auth.authenticate("boss", "nope", P) is None and auth.authenticate("ghost", "x", P) is None
    with pytest.raises(ValueError):
        auth.create_user("boss", "longpassword", "viewer", P)
    with pytest.raises(ValueError):
        auth.create_user("short", "123", "viewer", P)
    with pytest.raises(ValueError):
        auth.create_user("x", "longpassword", "root", P)


def test_cannot_remove_last_admin_and_nothing_is_saved(P):
    auth.create_user("boss", "longpassword", "admin", P)
    for kwargs in ({"role": "viewer"}, {"active": False}):
        with pytest.raises(ValueError):
            auth.set_user("boss", path=P, **kwargs)
    assert auth.authenticate("boss", "longpassword", P) == "admin"      # the refused change must not have been applied


def test_permissions():
    assert auth.can("admin", "manage_users") and not auth.can("officer", "manage_users")
    assert auth.can("officer", "approve_alert") and not auth.can("viewer", "approve_alert")
    assert not auth.can("viewer", "view_coordinates") and not auth.can("nobody", "export_data")


# ------------------------------------------------------------------ review / search
def test_review_identity_flow_is_logged(P):
    db.upsert_tiger("TGR-001", path=P); db.upsert_tiger("TGR-002", path=P)
    a, b, c = sighting(P), sighting(P), sighting(P)
    db.review_identity(a, "approve", "ann", "looks right", path=P)
    db.review_identity(b, "reject", "ann", path=P)
    db.review_identity(c, "reassign", "ann", new_tiger_id="TGR-002", path=P)
    assert db.get_sighting(a, P)["verification_status"] == "verified" and db.get_sighting(a, P)["tiger_id"] == "TGR-001"
    assert db.get_sighting(b, P)["tiger_id"] == "UNKNOWN" and db.get_sighting(b, P)["verification_status"] == "rejected"
    assert db.get_sighting(c, P)["tiger_id"] == "TGR-002"
    revs = db.list_reviews(path=P)
    assert len(revs) == 3 and {r["decision"] for r in revs} == {"approve", "reject", "reassign"}
    assert any(r["action"] == "identity_approve" for r in db.recent_audit(path=P))
    with pytest.raises(ValueError):
        db.review_identity(a, "maybe", "ann", path=P)
    with pytest.raises(ValueError):
        db.review_identity(a, "reassign", "ann", path=P)
    with pytest.raises(ValueError):
        db.review_identity(9999, "approve", "ann", path=P)


def test_new_sightings_are_never_auto_verified(P):
    sid = sighting(P)
    assert db.get_sighting(sid, P)["verification_status"] == "unverified"


def test_search_filters(P):
    sighting(P, species="Tiger"); sighting(P, tid=None, species="Deer", cam="C2")
    assert len(db.search_sightings(path=P)) == 2
    assert [s["species"] for s in db.search_sightings(species="Deer", path=P)] == ["Deer"]
    assert len(db.search_sightings(camera_id="C1", path=P)) == 1
    assert db.search_sightings(since="2999-01-01", path=P) == []
    assert db.search_sightings(verification="verified", path=P) == []




def test_species_crud(P):
    assert any(s["common_name"] == "Tiger" and s["reid_supported"] for s in db.list_species(path=P))
    db.upsert_species("Pangolin", category="mammal", path=P)
    assert next(s for s in db.list_species(path=P) if s["common_name"] == "Pangolin")["query_text"] == "a pangolin"


# ------------------------------------------------------------------ cameras
def test_camera_status_is_never_faked(tmp_path):
    assert cameras.check_source("")["status"] == "unknown"
    assert cameras.check_source(None)["status"] == "unknown"
    assert cameras.check_source(str(tmp_path / "missing.mp4"), timeout=3)["status"] == "offline"
    assert cameras.check_source(str(tmp_path))["status"] == "online"        # a reachable folder, even if empty
    (tmp_path / "a.jpg").write_bytes(b"not an image")
    assert cameras.check_source(str(tmp_path))["last_capture"] is not None


def test_video_file_check_needs_a_real_frame(tmp_path):
    bad = tmp_path / "broken.mp4"; bad.write_bytes(b"garbage")
    assert cameras.check_source(str(bad), timeout=5)["status"] == "offline"
    good = tmp_path / "ok.avi"
    w = cv2.VideoWriter(str(good), cv2.VideoWriter_fourcc(*"MJPG"), 5, (64, 48))
    for _ in range(5):
        w.write(np.zeros((48, 64, 3), np.uint8))
    w.release()
    res = cameras.check_source(str(good), timeout=10)
    assert res["status"] == "online" and "simulation" in res["message"]


def test_check_camera_records_health(P, tmp_path):
    db.upsert_camera("C1", "c", 20, 79, 1, str(tmp_path / "nothing.mp4"), path=P)
    cam = db.list_cameras(P)[0]
    assert cam["status"] in (None, "unknown")                          # never checked -> not "online"
    res = cameras.check_camera(cam, path=P, timeout=3)
    cam = db.list_cameras(P)[0]
    assert cam["status"] == res["status"] == "offline" and cam["last_checked"]
    assert len(db.camera_health("C1", path=P)) == 1


# ------------------------------------------------------------------ settings
def test_settings_validation_and_apply(tmp_path, monkeypatch):
    for k in ("RED_ALERT_DISTANCE_KM", "YELLOW_ALERT_DISTANCE_KM"):
        monkeypatch.setattr(config, k, getattr(config, k))
    f = tmp_path / "s.json"
    with pytest.raises(ValueError):
        settings.validate({"REID_THRESHOLD": 5})
    saved = settings.save({"RED_ALERT_DISTANCE_KM": 1.5, "UNKNOWN_KEY": 1}, f)
    assert saved == {"RED_ALERT_DISTANCE_KM": 1.5} and config.RED_ALERT_DISTANCE_KM == 1.5
    assert settings.load(f) == saved


def test_yellow_must_not_be_below_red():
    with pytest.raises(ValueError):
        settings.validate({"RED_ALERT_DISTANCE_KM": 10.0, "YELLOW_ALERT_DISTANCE_KM": 3.0})


# ------------------------------------------------------------------ intel & reports




def test_report_summary_csv_and_pdf(P):
    now = datetime.now().astimezone()
    db.upsert_camera("C1", "c", 20, 79, 1, None, path=P)
    sighting(P); sighting(P, tid=None, species="Deer")
    summ = reports.build_summary((now - timedelta(days=1)).isoformat(), (now + timedelta(days=1)).isoformat(), P)
    assert summ["n_sightings"] == 2 and set(summ["species"]["species"]) == {"Tiger", "Deer"}
    assert "detections" in summ["species"].to_csv()
    pdf = reports.to_pdf(summ)
    assert pdf[:4] == b"%PDF" and len(pdf) > 800


def test_empty_report_still_renders():
    now = datetime.now().astimezone().isoformat()
    summ = reports.build_summary(now, now, None) if False else {"period": (now, now), "n_sightings": 0,
                                                                 **{k: __import__("pandas").DataFrame() for k in ("daily", "species", "by_area", "camera_perf", "tiger_history", "verification")}}
    assert reports.to_pdf(summ)[:4] == b"%PDF"


def test_species_merge_prefers_specific_over_generic():
    from src.detect import TigerDetector as D
    dets = [{"box": [0, 0, 100, 100], "score": 0.6, "label": "Deer"},
            {"box": [2, 2, 100, 100], "score": 0.9, "label": "Unknown"},      # generic box over the same animal
            {"box": [300, 300, 400, 400], "score": 0.5, "label": "Unknown"},  # animal that matches no known species
            {"box": [1, 1, 99, 99], "score": 0.4, "label": "Bear"}]           # weaker duplicate of the deer
    out = D.merge_labels(dets)
    assert [(d["label"], d["score"]) for d in out] == [("Deer", 0.6), ("Unknown", 0.5)]


def test_geojson_only_contains_real_positions():
    from src.mapview import to_geojson
    cams = [{"camera_id": "C1", "latitude": 20.5, "longitude": 79.5}, {"camera_id": "C2", "latitude": None, "longitude": None}]
    rows = [{"id": 1, "camera_id": "C1", "species": "Tiger"},                                  # position from camera
            {"id": 2, "camera_id": "C2", "species": "Deer"},                                  # camera has no position -> skipped
            {"id": 3, "camera_id": None, "latitude": 1.0, "longitude": 2.0, "species": "Bear"},   # own GPS
            {"id": 4, "camera_id": None, "species": "Bird"}]                                   # nothing -> skipped
    gj = to_geojson(rows, cams)
    assert [f["properties"]["id"] for f in gj["features"]] == [1, 3]
    assert gj["features"][0]["geometry"]["coordinates"] == [79.5, 20.5]


def test_map_with_activity_circles_builds(P):
    from src.mapview import build_map
    html = build_map([{"camera_id": "C1", "name": "c", "latitude": 20, "longitude": 79, "status": "online"}], [],
                     [{"id": 1, "camera_id": "C1", "species": "Deer", "timestamp": datetime.now().astimezone().isoformat()}],
                     activity=True, default_layer="Satellite").get_root().render()
    assert "1 record(s)" in html


def test_map_camera_labels_and_sighting_popups():
    from src.mapview import build_map
    now = datetime.now().astimezone().isoformat()
    cams = [{"camera_id": "C1", "name": "Bibersee", "latitude": 20, "longitude": 79, "status": "online"},
            {"camera_id": "C2", "name": "Quiet", "latitude": 20.1, "longitude": 79, "status": None}]
    sights = [{"id": 1, "camera_id": "C1", "species": "Deer", "timestamp": now, "verification_status": "verified", "latitude": None}]
    html_ = build_map(cams, [], sights, camera_labels=True, sighting_markers=True).get_root().render()
    assert "status=ONLINE" in html_ and "status=UNKNOWN" in html_          # an unchecked camera is never shown as online
    assert "verified" in html_ and "Coordinates" not in html_                # coordinates hidden by default
    assert "Coordinates" in build_map(cams, [], sights, sighting_markers=True, show_coords=True).get_root().render()


def test_live_map_custom_dates_and_location_panel(P, monkeypatch):
    from pathlib import Path
    from streamlit.testing.v1 import AppTest
    monkeypatch.setattr(config, "DATABASE_PATH", P)
    db.upsert_camera("C1", "Bibersee", 20, 79, 1, None, path=P)
    sighting(P, ts="2026-01-05T10:00:00+05:30", species="Deer", tid=None)
    sighting(P, ts="2026-06-05T10:00:00+05:30", species="Tiger")
    at = AppTest.from_file(str(Path(__file__).resolve().parent.parent / "views" / "overview.py"), default_timeout=60).run()
    assert not at.exception
    assert any("Most recorded species" in m.value for m in at.markdown)           # location panel for the camera


def _live_map(P, monkeypatch, role="admin"):
    from pathlib import Path
    from streamlit.testing.v1 import AppTest
    monkeypatch.setattr(config, "DATABASE_PATH", P)
    db.upsert_camera("C1", "Bibersee", 20, 79, 1, None, path=P)
    at = AppTest.from_file(str(Path(__file__).resolve().parent.parent / "views" / "overview.py"), default_timeout=60)
    at.session_state["role"] = role
    return at.run()


def test_editor_disable_and_enable_camera(P, monkeypatch):
    at = _live_map(P, monkeypatch)
    assert not at.exception
    at.button(key="toggle_cam").click(); at.run()
    assert db.list_cameras(P)[0]["status"] == "disabled"
    assert any(a["action"] == "camera_disable" for a in db.recent_audit(path=P))
    at.button(key="toggle_cam").click(); at.run()
    assert db.list_cameras(P)[0]["status"] == "unknown"                    # re-enabled cameras are "not checked", never "online"


def test_editor_buttons_disabled_for_viewer(P, monkeypatch):
    at = _live_map(P, monkeypatch, role="viewer")
    assert not at.exception
    for key in ("toggle_cam", "test_cam", "edit_loc", "del_loc", "add_cam", "save_cam"):
        assert at.button(key=key).disabled, key


def test_group_stats_and_richness_ignore_unknown_animals():
    from src.intel import cumulative_richness, group_stats, site_richness
    rows = [{"camera_id": "C1", "species": "Tiger", "timestamp": "2026-01-10T10:00:00+05:30"},
            {"camera_id": "C1", "species": "Unknown", "timestamp": "2026-01-11T10:00:00+05:30"},
            {"camera_id": "C2", "species": "Deer", "timestamp": "2026-02-02T10:00:00+05:30"},
            {"camera_id": "C2", "species": "Tiger", "timestamp": "2026-02-03T10:00:00+05:30"},
            {"camera_id": "C3", "species": "Bear", "timestamp": "2026-02-04T10:00:00+05:30"}]
    g = group_stats(["C1", "C2"], rows, total_sites=4)
    assert g == {"species": 2, "detections": 4, "sites": 2, "pct_sites": 50}      # Unknown is not a species
    assert group_stats([], rows, 4)["species"] == 0 and group_stats([], rows, 0)["pct_sites"] == 0
    cum = cumulative_richness(rows, "M")
    assert list(cum.index) == ["2026-01", "2026-02"] and list(cum.values) == [1, 3]   # cumulative: never goes down
    assert site_richness("C2", rows) == 2 and site_richness("nope", rows) == 0


def test_data_explorer_compares_groups(P, monkeypatch):
    from pathlib import Path
    from streamlit.testing.v1 import AppTest
    monkeypatch.setattr(config, "DATABASE_PATH", P)
    db.upsert_camera("C1", "North", 20, 79, 1, None, path=P)
    db.upsert_camera("C2", "South", 20.1, 79, 1, None, path=P)
    sighting(P, species="Tiger", cam="C1"); sighting(P, species="Deer", tid=None, cam="C2"); sighting(P, species="Bear", tid=None, cam="C2")
    at = AppTest.from_file(str(Path(__file__).resolve().parent.parent / "views" / "overview.py"), default_timeout=60).run()
    assert not at.exception
    at.multiselect(key="grp_a").set_value(["C1"]); at.multiselect(key="grp_b").set_value(["C2"]); at.run()
    assert not at.exception
    text = " ".join(m.value for m in at.markdown)
    assert "Group A" in text and "Group B" in text
    kinds = {getattr(e, "type", None) for e in at.main if type(e).__name__ == "UnknownElement"}
    assert "vega_lite_chart" in kinds, kinds                                  # the comparison chart rendered
    assert not any("Choose sites for Group A" in i.value for i in at.info)


@pytest.mark.parametrize("typed,expected", [
    ("192.168.1.5", "http://192.168.1.5:8080/video"),
    ("192.168.1.5:8081", "http://192.168.1.5:8081/video"),
    ("http://192.168.1.5:8080", "http://192.168.1.5:8080/video"),
    ("http://192.168.1.5:8080/", "http://192.168.1.5:8080/video"),
    ("http://192.168.1.5:8080/videofeed", "http://192.168.1.5:8080/videofeed"),
    ("rtsp://u:p@10.0.0.2:554/stream", "rtsp://u:p@10.0.0.2:554/stream"),
    ("  ", None), ("", None), ("0", "0")])
def test_phone_url_normalising(typed, expected):
    assert cameras.phone_url(typed) == expected


def test_http_mjpeg_phone_stream_is_checked_for_real():
    """Serve frames over HTTP like a phone app does, then check the stream. A dead port must be reported offline."""
    import socket, threading
    from http.server import BaseHTTPRequestHandler, HTTPServer
    ok, jpg = cv2.imencode(".jpg", np.full((120, 160, 3), 90, np.uint8))

    class H(BaseHTTPRequestHandler):
        def do_GET(self):
            self.send_response(200); self.send_header("Content-Type", "multipart/x-mixed-replace; boundary=frame"); self.end_headers()
            try:
                for _ in range(40):
                    self.wfile.write(b"--frame\r\nContent-Type: image/jpeg\r\nContent-Length: " + str(len(jpg)).encode() + b"\r\n\r\n" + jpg.tobytes() + b"\r\n")
                    import time; time.sleep(0.05)
            except OSError:
                pass
        def log_message(self, *a): pass

    srv = HTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        res = cameras.check_source(cameras.phone_url(f"127.0.0.1:{srv.server_port}"), timeout=10)
        assert res["status"] == "online" and res["frame"] is not None and res["frame"].shape[:2] == (120, 160), res
    finally:
        srv.shutdown()
    s = socket.socket(); s.bind(("127.0.0.1", 0)); dead = s.getsockname()[1]; s.close()      # a port nobody listens on
    assert cameras.check_source(cameras.phone_url(f"127.0.0.1:{dead}"), timeout=6)["status"] == "offline"


def test_species_alert_rules_decide_who_gets_an_event(P):
    from src.alerts import events_for_sightings
    cam = {"camera_id": "C1", "name": "Gate", "latitude": 20, "longitude": 79}
    rows = [{"species": "Deer", "alert_level": "RED", "confidence": .9, "tiger_id": None},
            {"species": "Elephant", "alert_level": "RED", "confidence": .6, "tiger_id": None},
            {"species": "Elephant", "alert_level": "RED", "confidence": .8, "tiger_id": None},
            {"species": "Tiger", "alert_level": "YELLOW", "confidence": .7, "tiger_id": "TGR-001"},
            {"species": "Leopard", "alert_level": None, "confidence": .9, "tiger_id": None}]          # outside every radius
    ev = events_for_sightings(rows, cam, "2026-12-22T10:00:00+05:30", db_path=P)
    assert {e["species"] for e in ev} == {"Elephant", "Tiger"}                     # deer rule is off; leopard is out of range
    assert next(e for e in ev if e["species"] == "Elephant")["tiger_id"] == "Elephant"
    assert next(e for e in ev if e["species"] == "Tiger")["tiger_id"] == "TGR-001"
    db.set_species_rule("Deer", "medium", True, P)
    assert "Deer" in {e["species"] for e in events_for_sightings(rows, cam, "2026-12-22T10:00:00+05:30", db_path=P)}
    db.set_species_rule("Elephant", "high", False, P)
    assert "Elephant" not in {e["species"] for e in events_for_sightings(rows, cam, "2026-12-22T10:00:00+05:30", db_path=P)}
    with pytest.raises(ValueError):
        db.set_species_rule("Deer", "extreme", True, P)
    with pytest.raises(ValueError):
        db.set_species_rule("Dragon", "low", True, P)


def test_alert_messages_use_the_species_name():
    from src.alerts import build_message, build_sms, build_voice
    ev = {"tiger_id": "Elephant", "species": "Elephant", "camera": {"camera_id": "C1", "name": "Gate"}, "timestamp": "2026-12-22T10:00:00+05:30"}
    msg = build_message(ev, {"name": "Vill"}, 1.0, "RED")
    assert "Elephant alert" in msg and "Tiger" not in msg and "हाथी" in msg and "बाघ" not in msg
    assert "हाथी" in build_sms(ev, "Vill", 1.0, "RED") and "हाथी" in build_voice("Vill", 1.0, "Elephant")
    tiger = build_message({**ev, "tiger_id": "TGR-001", "species": "Tiger"}, {"name": "Vill"}, 1.0, "RED")
    assert "Tiger alert" in tiger and "TGR-001" in tiger and "बाघ" in tiger         # tiger wording is unchanged


def test_individuals_for_any_species_and_species_review(P):
    db.create_individual("Elephant", "ELE-001", "Gaja", "tusker", path=P)
    with pytest.raises(ValueError):
        db.create_individual("Elephant", "ELE-001", path=P)              # duplicate ID
    with pytest.raises(ValueError):
        db.create_individual("Dragon", "DRG-1", path=P)                  # unknown species
    assert [i["tiger_id"] for i in db.list_individuals("Elephant", P)] == ["ELE-001"] and db.list_individuals("Tiger", P) == []
    sid = sighting(P, tid=None, species="Elephant")
    db.assign_individual(sid, "ELE-001", "ann", P)
    assert db.get_sighting(sid, P)["tiger_id"] == "ELE-001" and db.get_sighting(sid, P)["verification_status"] == "verified"
    deer = sighting(P, tid=None, species="Deer")
    with pytest.raises(ValueError):
        db.assign_individual(deer, "ELE-001", "ann", P)                  # a deer cannot be an elephant
    # species review: confirm / change / reject, always logged, never automatic
    a, b, c = (sighting(P, tid=None, species="Deer") for _ in range(3))
    db.review_species(a, "confirm", "ann", path=P)
    db.review_species(b, "change", "ann", "it is a bear", new_species="Bear", path=P)
    db.review_species(c, "reject", "ann", path=P)
    assert (db.get_sighting(a, P)["species"], db.get_sighting(a, P)["verification_status"]) == ("Deer", "verified")
    assert (db.get_sighting(b, P)["species"], db.get_sighting(b, P)["verification_status"]) == ("Bear", "verified")
    assert (db.get_sighting(c, P)["species"], db.get_sighting(c, P)["verification_status"]) == ("Unknown", "rejected")
    assert {r["decision"] for r in db.list_species_reviews(path=P)} == {"confirm", "change", "reject"}
    with pytest.raises(ValueError):
        db.review_species(a, "change", "ann", new_species="Dragon", path=P)
    # changing the species drops an individual ID that belonged to the old species
    e = sighting(P, tid=None, species="Elephant"); db.assign_individual(e, "ELE-001", "ann", P)
    db.review_species(e, "change", "ann", new_species="Deer", path=P)
    assert db.get_sighting(e, P)["tiger_id"] is None


def test_species_profile_uses_only_recorded_data():
    from src.intel import species_profile
    rows = [{"species": "Deer", "camera_id": "C1", "timestamp": "2026-12-20T06:10:00+05:30", "verification_status": "verified", "tiger_id": None},
            {"species": "Deer", "camera_id": "C1", "timestamp": "2026-12-21T06:50:00+05:30", "verification_status": "unverified", "tiger_id": "DEER-1"},
            {"species": "Bear", "camera_id": "C2", "timestamp": "2026-12-21T23:00:00+05:30", "verification_status": "unverified", "tiger_id": None}]
    p = species_profile("Deer", rows, [{"camera_id": "C1", "name": "Gate"}])
    assert p["records"] == 2 and p["verified"] == 1 and p["by_camera"] == {"Gate": 2} and p["individuals"] == ["DEER-1"]
    assert sum(p["by_hour"]) == 2 and len(p["by_hour"]) == 24
    empty = species_profile("Elephant", rows, [])
    assert empty["records"] == 0 and empty["first"] is None and empty["by_camera"] == {}


def test_map_labels_use_species_for_non_tigers():
    from src.mapview import label_of
    assert label_of({"species": "Tiger", "tiger_id": None}) == "UNIDENTIFIED"
    assert label_of({"species": "Tiger", "tiger_id": "TGR-001"}) == "TGR-001"
    assert label_of({"species": "Deer", "tiger_id": None}) == "Deer"
    assert label_of({"species": "Elephant", "tiger_id": "ELE-001"}) == "ELE-001"


def test_review_queue_ui_changes_species_and_alert_rules_page(P, monkeypatch):
    from pathlib import Path
    from streamlit.testing.v1 import AppTest
    monkeypatch.setattr(config, "DATABASE_PATH", P)
    root = Path(__file__).resolve().parent.parent
    sid = sighting(P, tid=None, species="Deer")
    at = AppTest.from_file(str(root / "views" / "tiger.py"), default_timeout=60).run()
    assert not at.exception
    at.selectbox(key=f"ns{sid}").set_value("Bear"); at.button(key=f"cs{sid}").click(); at.run()
    assert db.get_sighting(sid, P)["species"] == "Bear" and db.get_sighting(sid, P)["verification_status"] == "verified"
    # alert rules tab: viewer cannot edit, admin sees the editor
    for role, editor in (("admin", True), ("viewer", False)):
        a = AppTest.from_file(str(root / "views" / "alerts.py"), default_timeout=60)
        a.session_state["role"] = role
        a.run()
        assert not a.exception
        has_save = any(b.label == "Save rules" for b in a.button)
        assert has_save is editor, (role, has_save)
        if not editor:
            assert any("Only administrators can change these rules" in c.value for c in a.caption)
    d = AppTest.from_file(str(root / "views" / "directory.py"), default_timeout=60).run()
    assert not d.exception and any("Open a species profile" in s.label for s in d.selectbox)
