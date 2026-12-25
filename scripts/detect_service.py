"""Real-time detection service: analyses the live streams from MediaMTX and serves overlays + player on 127.0.0.1:8600.

    python scripts/stream_service.py --test      # (other terminal) publishes the cameras
    python scripts/detect_service.py             # cameras in the database that have a streamable source
    python scripts/detect_service.py --add testcam=testsrc --no-db

Records go to the sightings table and data/animals/<Species>/ as 'unverified'. Nothing is ever trained on them.
Cameras added/changed/removed in the dashboard are picked up automatically. Stop with Ctrl+C or from the dashboard.
"""
import argparse
import os
import sys
import threading
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import config
from src import detections, procs
from src import profile_db as db
from src import streaming
from src.alerts import AlertManager
from src.gate import GatedDetector
from src.live import CameraWorker, LiveAnalyzer
from src.live_api import create_app
from src.movement import MovementRecorder
from src.phone_gps import PhoneGps, is_phone
from src.reid import TigerReidentifier

SYNC_EVERY = 10


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--add", action="append", default=[], metavar="ID=SOURCE")
    ap.add_argument("--no-db", action="store_true")
    ap.add_argument("--allow-legacy-monitor", action="store_true", help="skip the duplicate-pipeline check (isolated test databases only)")
    ap.add_argument("--real-data", action="store_true", help="mark saved data as real (not demo)")
    a = ap.parse_args()
    if procs.service_pid("detect") not in (None, os.getpid()):
        sys.exit("The detection service is already running.")
    if (legacy := None if a.allow_legacy_monitor else procs.monitor_pid()):
        sys.exit(f"The old monitor (scripts/monitor.py, PID {legacy}) is running. It analyses the same cameras and would save every "
                 "animal twice. Stop it first, then start this service.")
    procs.write_pidfile("detect")
    procs.clear_stop("detect")
    db.init_db()
    extra = dict(i.partition("=")[::2] for i in a.add)
    species = [(s["common_name"], s["query_text"] or f"a {s['common_name'].lower()}") for s in db.list_species(enabled_only=True)]
    shared = GatedDetector()
    _ = shared.yolo, shared.owl                         # load models once, now, so failures show at start-up
    reid, am = TigerReidentifier(), AlertManager()
    print(f"Models ready. Species: {', '.join(n for n, _ in species)} (+ {config.UNKNOWN_LABEL}). "
          f"Alerts: {'LIVE' if am.live else 'dry-run'}", flush=True)
    workers, stop = {}, threading.Event()
    procs.install_signal_handlers(stop.set)

    def show(ev):
        print(f"[{ev['timestamp'][:19]}] {ev.get('species') or ev['tiger_id']} @ {ev['camera']['camera_id']} "
              f"conf {ev.get('confidence') or 0:.2f}", flush=True)

    def sync():
        wanted = streaming.desired_cameras(extra, not a.no_db)
        for cid in list(workers):
            w = workers[cid]
            if cid not in wanted or wanted[cid]["source"] != w.camera.get("source") or is_phone(wanted[cid]) != bool(w.gps):
                workers.pop(cid).stop()
                print(f"[{cid}] removed or changed: analysis stopped", flush=True)
            else:
                w.camera.update(wanted[cid])            # name / GPS edits apply to new detections immediately
        for cid, cam in wanted.items():
            if cid not in workers:
                an = LiveAnalyzer(cam, GatedDetector(shared.owl, shared.yolo), reid, db.list_villages(), am,
                                  is_demo=0 if a.real_data else 1, species=species)
                rec = MovementRecorder(cam, locate=lambda c=cam: detections.resolve_gps(c), is_demo=an.is_demo,
                                       log=lambda m, i=cid: print(f"[{i}] {m}", flush=True))
                workers[cid] = CameraWorker(cam, an, on_event=show, gps=PhoneGps(cam) if is_phone(cam) else None, recorder=rec)
                workers[cid].start()
                print(f"[{cid}] analysis started", flush=True)

    sync()

    def housekeeping():
        last_alert = last_sync = time.time()
        while not stop.is_set():
            if procs.stop_requested("detect"):
                stop.set()
                break
            try:
                if time.time() - last_alert > 30:
                    last_alert = time.time()
                    am.expire_pending()                 # expire stale unapproved SOS, as the old monitor did
                if time.time() - last_sync > SYNC_EVERY:
                    last_sync = time.time()
                    sync()
            except Exception as exc:                    # noqa: BLE001
                print(f"housekeeping failed: {exc}", flush=True)
            stop.wait(1)

    threading.Thread(target=housekeeping, daemon=True).start()
    import uvicorn
    server = uvicorn.Server(uvicorn.Config(create_app(workers), host="127.0.0.1", port=config.LIVE_API_PORT, log_level="warning"))
    threading.Thread(target=lambda: (stop.wait(), setattr(server, "should_exit", True)), daemon=True).start()
    print(f"Analysing. Player: http://127.0.0.1:{config.LIVE_API_PORT}/player/<camera>", flush=True)
    server.run()
    running = list(workers.values())
    for w in running:
        w.stop()
    for w in running:
        w.join()                                        # finish and save clips that are still being recorded
    print("Detection service stopped", flush=True)


if __name__ == "__main__":
    main()
