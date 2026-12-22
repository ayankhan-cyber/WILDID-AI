"""Video pipeline: detect -> track -> per-track re-identification -> annotated video + report."""
from datetime import datetime
from pathlib import Path

import cv2
import numpy as np
from PIL import Image

import config
from src.reid import l2norm
from src.tracker import IoUTracker


def process_video(video_path, detector, reidentifier, out_dir=config.OUTPUT_DIR,
                  frame_skip=config.FRAME_SKIP, max_frames=None, progress=None, write_video=True):
    """Returns dict with per-track results and (optionally) path of annotated video."""
    video_path, out_dir = Path(video_path), Path(out_dir)
    cap = cv2.VideoCapture(str(video_path))
    if not cap.isOpened():
        raise ValueError(f"Could not open video: {video_path}")
    fps = cap.get(cv2.CAP_PROP_FPS) or 25.0
    total = int(cap.get(cv2.CAP_PROP_FRAME_COUNT)) or 0
    w, h = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH)), int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT))
    writer, out_path = None, None
    if write_video:
        out_dir.mkdir(parents=True, exist_ok=True)
        out_path = out_dir / f"{video_path.stem.strip().replace(' ', '_')}_annotated.mp4"
        writer = cv2.VideoWriter(str(out_path), cv2.VideoWriter_fourcc(*"mp4v"), max(fps / frame_skip, 1.0), (w, h))

    tracker = IoUTracker(config.TRACK_IOU_THRESHOLD, config.TRACK_MAX_AGE)
    data = {}  # track_id -> {"embs": [(score, emb)], "first": frame, "last": frame, "hits": n, "best_crop": (score, PIL)}
    labels = {}
    idx = processed = 0
    try:
        while True:
            ok, frame = cap.read()
            if not ok or (max_frames and processed >= max_frames):
                break
            if idx % frame_skip == 0:
                processed += 1
                dets = detector.detect(frame)
                pil = None
                for track, det in tracker.update(dets, idx):
                    x1, y1, x2, y2 = det["box"]
                    d = data.setdefault(track.track_id, {"embs": [], "first": idx, "last": idx, "hits": 0, "best_crop": None})
                    d["last"], d["hits"] = idx, d["hits"] + 1
                    if min(x2 - x1, y2 - y1) >= config.MIN_CROP_SIDE:
                        pil = pil or Image.fromarray(cv2.cvtColor(frame, cv2.COLOR_BGR2RGB))
                        crop = pil.crop((x1, y1, x2, y2))
                        d["embs"].append((det["score"], reidentifier.embedder.embed(crop)))
                        d["embs"] = sorted(d["embs"], key=lambda t: t[0], reverse=True)[:config.TRACK_MAX_EMBEDDINGS]
                        if d["best_crop"] is None or det["score"] > d["best_crop"][0]:
                            d["best_crop"] = (det["score"], crop)
                    # live label: identify from embeddings gathered so far
                    if d["embs"]:
                        mean = l2norm(np.mean([e for _, e in d["embs"]], axis=0))
                        labels[track.track_id] = reidentifier.identify_embedding(mean)["tiger_id"]
                    if writer is not None:
                        label = f"#{track.track_id} {labels.get(track.track_id, '...')} {det['score']:.2f}"
                        color = (30, 180, 70) if labels.get(track.track_id, "UNKNOWN") != "UNKNOWN" else (0, 170, 255)
                        cv2.rectangle(frame, (x1, y1), (x2, y2), color, 3)
                        cv2.putText(frame, label, (x1, max(24, y1 - 8)), cv2.FONT_HERSHEY_SIMPLEX, 0.7, color, 2)
                if writer is not None:
                    writer.write(frame)
                if progress and total:
                    progress(min(idx / total, 1.0))
            idx += 1
    finally:
        cap.release()
        if writer is not None:
            writer.release()

    tracks = []
    for tid, d in sorted(data.items()):
        if d["hits"] < config.TRACK_MIN_HITS or not d["embs"]:
            continue
        mean = l2norm(np.mean([e for _, e in d["embs"]], axis=0))
        m = reidentifier.identify_embedding(mean)
        tracks.append({"track_id": tid, "tiger_id": m["tiger_id"], "similarity": m["similarity"],
                       "margin": m["margin"], "reason": m["reason"], "ranking": m["ranking"],
                       "detector_score": float(np.mean([s for s, _ in d["embs"]])), "hits": d["hits"],
                       "first_time_s": d["first"] / fps, "last_time_s": d["last"] / fps,
                       "best_crop": d["best_crop"][1] if d["best_crop"] else None})
    return {"video": str(video_path), "annotated_video": str(out_path) if out_path else None,
            "frames_processed": processed, "fps": fps, "tracks": tracks,
            "processed_at": datetime.now().astimezone().isoformat()}
