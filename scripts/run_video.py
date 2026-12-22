"""CLI: python scripts/run_video.py [video] [--max-frames N]  -> annotated video + CSV + DB sightings."""
import argparse, csv, sys
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import config
from src.detect import TigerDetector
from src.profile_db import init_db, save_sighting
from src.reid import TigerReidentifier
from src.video import process_video


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("video", nargs="?", default=str(config.VIDEO_PATH))
    ap.add_argument("--max-frames", type=int)
    ap.add_argument("--camera-id")
    ap.add_argument("--no-save", action="store_true")
    a = ap.parse_args()
    res = process_video(a.video, TigerDetector(), TigerReidentifier(), max_frames=a.max_frames,
                        progress=lambda p: print(f"\r{p:.0%}", end=""))
    print(f"\nframes processed: {res['frames_processed']}, tracks: {len(res['tracks'])}")
    out = Path(config.OUTPUT_DIR); out.mkdir(parents=True, exist_ok=True)
    with open(out / "tracks.csv", "w", newline="") as f:
        w = csv.writer(f); w.writerow(["track_id", "tiger_id", "similarity", "margin", "detector_score", "hits", "first_s", "last_s"])
        for t in res["tracks"]:
            w.writerow([t["track_id"], t["tiger_id"], t["similarity"], t["margin"], f"{t['detector_score']:.3f}", t["hits"],
                        f"{t['first_time_s']:.1f}", f"{t['last_time_s']:.1f}"])
            print(f"  track {t['track_id']}: {t['tiger_id']} sim={t['similarity']} hits={t['hits']}")
    if not a.no_save:
        init_db()
        for t in res["tracks"]:
            save_sighting({"tiger_id": t["tiger_id"], "camera_id": a.camera_id, "timestamp": datetime.now().astimezone().isoformat(),
                           "image_path": Path(a.video).name, "confidence": t["detector_score"], "similarity": t["similarity"],
                           "source": "video", "is_demo": 0 if not config.DEMO_MODE else 1})
    print("annotated video:", res["annotated_video"])


if __name__ == "__main__":
    main()
