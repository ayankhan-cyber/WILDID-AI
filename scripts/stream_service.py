"""Streaming service: runs MediaMTX and keeps every camera published as a continuous live stream.

    python scripts/stream_service.py                  # cameras in the database that have a streamable source
    python scripts/stream_service.py --test           # add a synthetic 'testcam' (no hardware needed)
    python scripts/stream_service.py --add cam1=0     # extra camera: id=source (webcam index, rtsp/http URL, video file)

Cameras added, changed or removed in the dashboard are picked up within SYNC_EVERY seconds. Stop with Ctrl+C or from the
dashboard. If MediaMTX or a camera dies it is restarted; child processes die with this service (no orphans).
"""
import argparse
import subprocess
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import config
from src import procs, winjob
from src import profile_db as db
from src import streaming as st

SYNC_EVERY = 10


def start_mediamtx():
    exe = st.find_binary("mediamtx")
    if not exe:
        sys.exit("mediamtx not found. Run setup_streaming.ps1 first.")
    config.LOGS_DIR.mkdir(exist_ok=True)
    with open(config.LOGS_DIR / "mediamtx.log", "ab") as log:
        p = subprocess.Popen([exe, str(config.MEDIAMTX_DIR / "mediamtx.yml")], stdout=log, stderr=log, cwd=config.MEDIAMTX_DIR)
    winjob.adopt(p)
    return p


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--test", action="store_true", help="add a synthetic test camera")
    ap.add_argument("--add", action="append", default=[], metavar="ID=SOURCE")
    ap.add_argument("--no-db", action="store_true", help="ignore cameras stored in the database")
    a = ap.parse_args()
    if procs.service_pid("stream") not in (None, __import__("os").getpid()):
        sys.exit("The streaming service is already running.")
    procs.write_pidfile("stream")
    procs.clear_stop("stream")
    db.init_db()
    extra = dict(i.partition("=")[::2] for i in a.add)
    if a.test:
        extra["testcam"] = "testsrc"

    stop = {"now": False}
    procs.install_signal_handlers(lambda: stop.update(now=True))
    server = start_mediamtx()
    started, pubs, last_sync = time.time(), {}, 0.0
    time.sleep(1.5)
    print("Streaming service started. Cameras are read from the database; Ctrl+C to stop.", flush=True)
    try:
        while not stop["now"] and not procs.stop_requested("stream"):
            if server.poll() is not None:
                print("MediaMTX stopped; restarting", flush=True)
                time.sleep(2)
                server = start_mediamtx()
            if time.time() - last_sync >= SYNC_EVERY:
                last_sync = time.time()
                try:
                    st.sync_publishers(pubs, st.desired_cameras(extra, not a.no_db), log=lambda m: print(m, flush=True))
                except Exception as exc:                              # noqa: BLE001 - a bad DB read must not stop streaming
                    print(f"camera sync failed: {exc}", flush=True)
            st.write_state({"service_started": started, "updated": time.time(), "server_pid": server.pid,
                            "cameras": {cid: p.state() for cid, p in pubs.items()}})
            time.sleep(1)
    finally:
        print("Stopping streaming service", flush=True)
        for p in pubs.values():
            p.stop()
        server.terminate()
        st.write_state({"service_started": started, "updated": time.time(), "stopped": True, "cameras": {}})


if __name__ == "__main__":
    main()
