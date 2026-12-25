import os
import subprocess
import sys
import time

import psutil

import config
from src import procs, streaming, winjob
from src import profile_db as db


def test_stale_pidfile_is_not_running(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "LOGS_DIR", tmp_path)
    (tmp_path / "stream.pid").write_text(str(os.getpid()))      # a live process, but not stream_service.py
    assert procs.service_pid("stream") is None
    assert not procs.live_running()


def test_stop_file_roundtrip(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "LOGS_DIR", tmp_path)
    assert not procs.stop_requested("detect")
    (tmp_path / "detect.stop").write_text("stop")
    assert procs.stop_requested("detect")
    procs.clear_stop("detect")
    assert not procs.stop_requested("detect")


def test_children_die_with_parent(tmp_path):
    """A parent that adopts a child into the job object and is then killed must not leave the child behind."""
    if sys.platform != "win32":
        return
    code = ("import subprocess,sys,time;from src import winjob;"
            "p=subprocess.Popen([sys.executable,'-c','import time;time.sleep(120)']);winjob.adopt(p);"
            "print(p.pid,flush=True);time.sleep(120)")
    parent = subprocess.Popen([sys.executable, "-c", code], stdout=subprocess.PIPE, text=True, cwd=str(config.BASE_DIR))
    child_pid = int(parent.stdout.readline())
    assert psutil.pid_exists(child_pid)
    parent.kill()
    parent.wait()
    for _ in range(30):
        if not psutil.pid_exists(child_pid):
            break
        time.sleep(0.2)
    assert not psutil.pid_exists(child_pid)


def test_desired_cameras_reads_db_and_skips_folders(tmp_path, monkeypatch):
    dbp = tmp_path / "t.db"
    monkeypatch.setattr(config, "DATABASE_PATH", dbp)
    db.init_db(dbp)
    db.upsert_camera("A", "A", 1.0, 2.0, 0, "rtsp://x/y", path=dbp)
    db.upsert_camera("B", "B", None, None, 0, str(tmp_path), path=dbp)     # image folder: not video
    db.upsert_camera("C", "C", None, None, 0, None, path=dbp)
    got = streaming.desired_cameras({"T": "testsrc"})
    assert sorted(got) == ["A", "T"] and got["A"]["latitude"] == 1.0


def test_sync_publishers_adds_changes_removes(monkeypatch):
    started, stopped = [], []

    class FakePub:
        def __init__(self, cid, src, log=print):
            self.camera_id, self.source = cid, src

        def start(self):
            started.append((self.camera_id, self.source))

        def stop(self):
            stopped.append(self.camera_id)

    monkeypatch.setattr(streaming, "Publisher", FakePub)
    pubs = {}
    streaming.sync_publishers(pubs, {"a": {"source": "0"}, "b": {"source": "1"}}, log=lambda m: None)
    streaming.sync_publishers(pubs, {"a": {"source": "rtsp://z"}}, log=lambda m: None)
    assert started == [("a", "0"), ("b", "1"), ("a", "rtsp://z")] and sorted(stopped) == ["a", "b"] and list(pubs) == ["a"]


def test_friendly_errors():
    assert "same Wi-Fi" in streaming.friendly_error("Error opening input files: Error number -138 occurred", "http")
    assert "login" in streaming.friendly_error("Server returned 401 Unauthorized")
    assert streaming.friendly_error("") == ""
    assert "retry" in streaming.friendly_error("something weird")


def test_state_write_never_crashes_when_file_is_locked(tmp_path, monkeypatch):
    """Regression: PermissionError on the state file (another program had it open) killed the whole streaming service."""
    from pathlib import Path
    monkeypatch.setattr(config, "STREAM_STATE_FILE", tmp_path / "s.json")
    monkeypatch.setattr(streaming.time, "sleep", lambda s: None)

    def locked(self, target):
        raise PermissionError(5, "Access is denied")
    monkeypatch.setattr(Path, "replace", locked)
    assert streaming.write_state({"a": 1}) is False                  # skipped, not raised


def test_camera_in_use_by_live_service_is_reported_online(monkeypatch):
    """Regression: a webcam being streamed cannot be opened a second time, which was shown as 'offline'."""
    from src import cameras
    monkeypatch.setattr(streaming, "stream_status", lambda cid: {"server_up": True, "live": True, "uptime_s": 5, "viewers": 0, "tracks": []})
    opened = []
    monkeypatch.setattr(cameras, "check_source", lambda src, timeout=8.0: opened.append(src) or
                        {"status": "online", "message": "x", "last_capture": "t", "frame": "FRAME"})
    r = cameras._check_live_service({"camera_id": "WEBCAM1", "source": "0"})
    assert r["status"] == "online" and "in use by live monitoring" in r["message"] and r["frame"] == "FRAME"
    assert opened == [streaming.rtsp_url("WEBCAM1")]               # the stream was read, never the webcam itself


def test_not_streaming_falls_back_to_direct_check(monkeypatch):
    from src import cameras
    monkeypatch.setattr(streaming, "stream_status", lambda cid: {"server_up": False, "live": False, "uptime_s": 0, "viewers": 0, "tracks": []})
    assert cameras._check_live_service({"camera_id": "W", "source": "0"}) is None
    assert cameras._check_live_service({"camera_id": "F", "source": ""}) is None
