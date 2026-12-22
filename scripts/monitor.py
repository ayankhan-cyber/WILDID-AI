"""Live monitoring. Cameras are defined in the dashboard (or via --camera-id/--source/--lat/--lon).

  python scripts/monitor.py                       # all cameras that have a source
  python scripts/monitor.py --camera-id CAM1 --source 0 --lat 20.2 --lon 79.4 --name "Waghdoh gate"
Alerts are DRY-RUN unless ALERTS_LIVE=1 (see config.py for Telegram/webhook variables).
"""
import argparse, atexit, os, sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import config
from src import profile_db as db
from src.alerts import AlertManager
from src.detect import TigerDetector
from src.monitor import run_monitor
from src.reid import TigerReidentifier


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--camera-id"); ap.add_argument("--source"); ap.add_argument("--name")
    ap.add_argument("--lat", type=float); ap.add_argument("--lon", type=float)
    ap.add_argument("--frame-skip", type=int, default=config.MONITOR_FRAME_SKIP)
    ap.add_argument("--real-data", action="store_true", help="mark saved data as real (not demo)")
    a = ap.parse_args()
    db.init_db()
    if a.camera_id and a.source:
        db.upsert_camera(a.camera_id, a.name or a.camera_id, a.lat, a.lon, 0 if a.real_data else 1, a.source)
    cams = [c for c in db.list_cameras() if c.get("source") and (not a.camera_id or c["camera_id"] == a.camera_id)]
    if not cams:
        sys.exit("No camera with a source. Add one in the dashboard or pass --camera-id and --source.")
    config.LOGS_DIR.mkdir(parents=True, exist_ok=True)
    pidfile = config.LOGS_DIR / "monitor.pid"
    pidfile.write_text(str(os.getpid()))
    atexit.register(lambda: pidfile.unlink(missing_ok=True))
    am = AlertManager()
    print(f"{len(cams)} camera(s); alerts {'LIVE via ' + ','.join(c.name for c in am.channels) if am.live else 'DRY-RUN'}")
    if am.live and not am.channels:
        print("WARNING: ALERTS_LIVE=1 but no channel configured (TELEGRAM_BOT_TOKEN / ALERT_WEBHOOK_URL)")
    def show(ev):
        print(f"[{ev['timestamp'][:19]}] {ev['tiger_id']} @ {ev['camera']['camera_id']} "
              f"alerts: {[(r['village'], r['level']) for r in ev['alerts']]}")
    try:
        species = [(sp["common_name"], sp["query_text"] or f"a {sp['common_name'].lower()}") for sp in db.list_species(enabled_only=True)]
        print(f"Looking for: {', '.join(n for n, _ in species)} (+ unknown animals). Captures go to data/animals/<species>/")
        run_monitor(cams, TigerDetector(), TigerReidentifier(), am, a.frame_skip, on_event=show,
                    is_demo=0 if a.real_data else 1, species=species)
    except KeyboardInterrupt:
        print("stopped")


if __name__ == "__main__":
    main()
