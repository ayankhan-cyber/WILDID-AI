<<<<<<< HEAD
# WildID-AI

Tiger detection, tracking and **re-identification** prototype with a Streamlit dashboard.
Outputs are candidate matches for expert review, never verified identities.

## Pipeline
`image/video -> OWLv2 detection -> IoU tracking -> DINOv2 (optionally fine-tuned) embedding -> open-set gallery match -> SQLite log + map`

| Path | Purpose |
|---|---|
| `app.py` | Dashboard: Image, Video, Sightings & map, Gallery management |
| `src/detect.py` | OWLv2 zero-shot tiger detector |
| `src/reid.py` | Embedder, cached gallery, open-set matching (threshold + margin, top-k per identity) |
| `src/tracker.py`, `src/video.py` | Tracking and per-track (multi-frame) re-ID |
| `src/profile_db.py` | SQLite: sightings, tigers, cameras |
| `src/metrics.py` | Rank-k, mAP, threshold sweep |
| `scripts/train_reid.py` | Fine-tune DINOv2 + ArcFace on your labelled tigers |
| `scripts/evaluate_reid.py` | Evaluate and **calibrate the accept threshold** |
| `scripts/run_video.py` | Headless video analysis -> annotated video, CSV, DB |
| `tests/` | `pytest` (no model download needed) |

## Setup (Windows PowerShell)
```powershell
cd C:\WildID-AI
.\setup.ps1     # venv, CUDA 12.8 PyTorch (RTX 50-series), deps, folders, DB, model weights, tests
.\run.ps1       # starts the dashboard at http://localhost:8501
```
`requirements-lock.txt` holds the exact versions this was tested with. Model weights (a few GB) are cached under `~/.cache/huggingface`.

## Building a real re-ID system
1. **Data**: `data/reid_train/<tiger-id>/*.jpg`, one folder per *flank* (`T01_left`, `T01_right`). Public: ATRW. Local: Tadoba camera-trap images (with permission). 5-10+ good images per tiger.
2. **Train**: `python scripts/train_reid.py --data data/reid_train --epochs 20` -> `models/reid_finetuned.pt` (picked up automatically).
3. **Evaluate on held-out tigers/cameras**: `python scripts/evaluate_reid.py --data data/reid_eval` -> rank-1, mAP and a recommended `REID_THRESHOLD`; set it in `config.py`.
4. **Gallery**: add expert-verified references in the Gallery tab (or `data/gallery/<id>/`).
5. **Video**: `python scripts/run_video.py "data/videos/clip.mp4" --camera-id CAM1`.

## Live monitoring and village alerts
`camera (webcam / RTSP / video / image folder) -> detect -> track -> identify or auto-name (TGR-001...) -> camera location -> villages within 2 km (RED) / 5 km (YELLOW) -> alert`
1. Dashboard -> *Sightings & map*: add cameras (lat/lon + live source). *Live & alerts*: add villages (lat/lon + Telegram chat id).
2. Start monitoring in the dashboard, or `python scripts/monitor.py`.
3. **Two safety switches:** alerts are dry-run until `ALERTS_LIVE=1`, and with `ALERT_REQUIRE_APPROVAL = True` (default) every SOS waits in *Live & alerts -> SOS approvals* until a person presses **Approve & send** (or Reject for a false alarm).
4. **Channels** (set environment variables, restart): Telegram (`TELEGRAM_BOT_TOKEN`), Twilio SMS + automated Hindi voice call on RED (`TWILIO_ACCOUNT_SID`, `TWILIO_AUTH_TOKEN`, `TWILIO_FROM`), generic webhook (`ALERT_WEBHOOK_URL`). A village's *Contacts* field takes several comma-separated Telegram chat ids and `+91...` phone numbers. RED alerts are also copied to `FOREST_DEPT_CONTACTS`.
5. **Filters:** a track must be seen `ALERT_MIN_HITS` times with detector score >= `ALERT_MIN_DET_SCORE`; one alert per tiger/camera/village per `ALERT_COOLDOWN_MIN` minutes.
6. **Names and folders:** a new tiger gets `TGR-001...` and its own folder `data/gallery/<id>/` (status `auto-unverified`). A known tiger's sighting (camera, lat/lon, time) is appended to `data/gallery/<id>/sightings.jsonl` and its new photo is kept in `<id>/pending/`. The dashboard no longer has screens for approving those photos or uploading reference photos: copy verified photos into `data/gallery/<id>/` by hand (use `Name_left` / `Name_right` IDs for the two flanks).
7. *Tiger profile* shows a tiger's photos, sightings and its trail on a map; *Live map* is the home overview.
8. **Hardening:** unapproved SOS expire after `ALERT_PENDING_EXPIRE_MIN`; rejected/expired ones never block a later real alert; one alert per camera+village per `ALERT_CAMERA_COOLDOWN_MIN` even if the tiger gets a new name. Set `OPERATOR_CONTACTS` (+ `DASHBOARD_URL`) so the approver gets an SMS/call/Telegram ping when an SOS waits; optionally `ALERT_AUTO_APPROVE_RED_MIN` sends an unanswered RED automatically. Camera-trap image folders alert on a single photo. Duplicate IDs can be merged in *Tiger profile*.
9. **Access:** the dashboard listens on this computer only (`.streamlit/config.toml`). Set `WILDID_PASSWORD` to require a login, and do both before exposing it on a network.
10. Until the re-ID model is fine-tuned, alert text says "identity unverified".

## Limitations
- Without fine-tuning, DINOv2 is a generic encoder, not a tiger-stripe model; `REID_THRESHOLD=0.92` is an uncalibrated guess.
- OWLv2 is unvalidated on local night/IR footage and can false-positive.
- No behaviour or risk prediction. Alert thresholds in `config.py` are unused demo values.
- Camera coordinates and identities are sensitive; `data/`, `models/` and `database/*.db` are gitignored. Keep them private.
=======
# WILDID-AI
>>>>>>> 4a6885c1b397f3077c0fd6bc7c407f1e247bb842
