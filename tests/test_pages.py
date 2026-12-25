"""Headless smoke test: every page renders against a seeded temp database without raising."""
from pathlib import Path

import pytest
from streamlit.testing.v1 import AppTest

import config
from src import profile_db as db

PAGES = ["overview", "detection", "tiger", "directory", "sightings", "records", "cameras", "alerts", "settings", "movements", "wildlife_map",
         "live_stream"]
ROOT = Path(__file__).resolve().parent.parent


@pytest.fixture()
def seeded(tmp_path, monkeypatch):
    path = tmp_path / "t.db"
    monkeypatch.setattr(config, "DATABASE_PATH", path)
    db.init_db()
    db.upsert_camera("C1", "Cam 1", 20.0, 79.0, 1, None, camera_type="camera trap")
    db.add_village("Vill", 20.01, 79.0, None, 1)
    db.upsert_tiger("TGR-001", is_demo=1)
    db.save_sighting({"tiger_id": "TGR-001", "camera_id": "C1", "timestamp": "2026-12-20T10:00:00+05:30", "image_path": "x.jpg",
                      "confidence": 0.9, "similarity": 0.8, "source": "image", "is_demo": 1})
    return path


@pytest.mark.parametrize("page", PAGES)
def test_page_renders(page, seeded):
    at = AppTest.from_file(str(ROOT / "views" / f"{page}.py"), default_timeout=60).run()
    assert not at.exception, [e.value for e in at.exception]


def _role_run(page, role, seeded):
    at = AppTest.from_file(str(ROOT / "views" / f"{page}.py"), default_timeout=60)
    at.session_state["role"] = role
    at.session_state["user"] = "tester"
    return at.run()


LAST_TAB_MARKER = {"tiger": "sighting(s)", "settings": "Credentials are read from environment variables",
                   "cameras": "Status is shown only after a real connectivity check"}


@pytest.mark.parametrize("page", ["tiger", "settings", "cameras"])
def test_viewer_still_sees_last_tab(page, seeded):
    """A permission check inside one tab must not st.stop() the whole page (the later tabs would vanish)."""
    at = _role_run(page, "viewer", seeded)
    assert not at.exception
    text = " ".join(m.value for m in at.markdown) + " ".join(m.value for m in at.text)
    assert LAST_TAB_MARKER[page] in text
    assert at.warning, "viewer should see a permission warning"


def test_camera_form_does_not_invent_coordinates(seeded):
    at = AppTest.from_file(str(ROOT / "views" / "cameras.py"), default_timeout=60).run()
    lat = next(n for n in at.number_input if n.label == "Latitude")
    assert lat.value is None
    cid = next(t for t in at.text_input if t.label == "Camera ID")
    cid.set_value("NEWCAM")
    next(b for b in at.button if b.label == "Save camera").click()
    at.run()
    assert any("real latitude" in e.value for e in at.error)
    assert all(c["camera_id"] != "NEWCAM" for c in db.list_cameras())


def test_since_handles_mixed_utc_offsets():
    from datetime import datetime, timezone
    from src.intel import since
    now = datetime(2026, 12, 22, 12, 0, tzinfo=timezone.utc)
    rows = [{"timestamp": "2026-12-22T17:00:00+05:30"},   # 11:30 UTC -> inside 24 h
            {"timestamp": "2026-12-21T05:00:00-08:00"},   # 13:00 UTC on the 21st -> inside
            {"timestamp": "2026-12-21T04:00:00-08:00"},   # 12:00 UTC on the 21st -> boundary, kept
            {"timestamp": "2026-12-21T03:00:00-08:00"}]   # 11:00 UTC on the 21st -> outside
    assert len(since(rows, 24, now)) == 3


def test_previous_data_page_lists_species_and_each_tiger(seeded, tmp_path, monkeypatch):
    import numpy as np
    from src import animal_store as store
    monkeypatch.setattr(config, "ANIMALS_DIR", tmp_path / "animals")
    cam = {"camera_id": "C1", "name": "Cam 1", "latitude": 20.0, "longitude": 79.0}
    img = np.full((120, 120, 3), 90, np.uint8)
    for sp, ind in (("Tiger", "TGR-001"), ("Tiger", "Raja"), ("Deer", None)):
        store.save_capture(sp, ind, img, [10, 10, 100, 100], cam, "2026-12-20T10:00:00+05:30", 0.9)
    at = AppTest.from_file(str(ROOT / "views" / "records.py"), default_timeout=60).run()
    assert not at.exception
    assert [o for o in at.radio[0].options] == ["Deer  (1)", "Tiger  (2)"]
    at.radio[0].set_value("Tiger  (2)").run()
    assert not at.exception and "Raja  (1)" in at.selectbox[0].options and "TGR-001  (1)" in at.selectbox[0].options


def test_live_stream_page_can_start_monitoring(seeded, monkeypatch):
    from src import procs, streaming
    started = []
    monkeypatch.setattr(procs, "service_pid", lambda n: 1 if n in started else None)
    monkeypatch.setattr(procs, "monitor_pid", lambda: None)
    monkeypatch.setattr(procs, "start_service", lambda n, args=(): started.append(n))
    monkeypatch.setattr(streaming, "server_up", lambda: True)
    monkeypatch.setattr(streaming, "stream_status", lambda c: {"server_up": True, "live": False, "uptime_s": 0, "viewers": 0, "tracks": []})
    from views.parts import connection
    monkeypatch.setattr(connection, "detector_status", lambda: {})
    monkeypatch.setattr("time.sleep", lambda s: None)
    db.upsert_camera("P", "Phone", None, None, 1, "http://127.0.0.1:9/video", camera_type="PHONE")
    at = AppTest.from_file(str(ROOT / "views" / "live_stream.py"), default_timeout=90).run()
    next(b for b in at.button if b.label == "Start live monitoring").click().run()
    assert not at.exception, [e.value for e in at.exception]
    assert started == ["stream", "detect"] and not [b for b in at.button if b.label == "Start live monitoring"]
