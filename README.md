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

## Live streaming (stage 1)
Continuous video: `camera -> ffmpeg publisher -> MediaMTX -> WebRTC / HLS player in the dashboard`. No photos are taken for streaming.
```powershell
.\setup_streaming.ps1                       # downloads MediaMTX, installs ffmpeg (once)
python scripts\stream_service.py --test     # synthetic camera; or omit --test to stream the cameras in the database
.\run.ps1                                   # dashboard -> Live -> Live Stream
```
Camera `source`: webcam index (`0`), `rtsp://` or `http://` URL, or a video file (looped like a live feed). If a camera or MediaMTX dies the service restarts it (backoff 2 -> 60 s). Streams are reachable from this computer only until the secure remote-access stage. Uptime depends on your hardware, power and network.

## Real-time detection (stage 2)
`live stream -> YOLO animal gate -> OWLv2 species check on each box -> tracker -> one event per animal -> record (unverified) -> overlay`
```powershell
python scripts\stream_service.py          # terminal 1: cameras -> live streams
python scripts\detect_service.py          # terminal 2: AI analysis, overlays on http://127.0.0.1:8600
.\run.ps1                                 # Live -> Live Stream shows video with boxes + AI fps/latency
```
- Boxes below the recording threshold (`ALERT_MIN_DET_SCORE`) are not shown or recorded. A species needs `SPECIES_MIN_SCORE` (0.40); otherwise the box is **Unknown Animal** if the second model still sees an animal, or dropped as a false alarm. The system never guesses a species.
- Same species at the same camera within `EVENT_COOLDOWN_S` (30 s) is one event; an animal leaving and returning does not create a second record. Two animals in view at once are two records.
- Records go to `sightings` (status `unverified`) and `data/animals/<Species>/`. Nothing is trained on them.
- YOLO weights (`models/yolo11s.pt`, COCO) are downloaded from the Ultralytics release. COCO has no tiger/leopard/deer/boar class, so an idle full-frame scan every 3 s covers species YOLO cannot name. All species scores are zero-shot and **not validated** on your footage; check them before relying on them.
- To test without touching your data: set `WILDID_DB` and `WILDID_ANIMALS` to temporary paths.

## Running the live pipeline (current)
Dashboard -> **Live Detection -> Start live monitoring** starts both services (streaming + AI analysis); **Stop** shuts them down cleanly. Cameras you add, edit or delete in *Camera Management* are picked up within ~10 s, with no restart. Logs: `logs/stream.log`, `logs/detect.log`, `logs/mediamtx.log`, `logs/ffmpeg-<camera>.log`.
- `scripts/monitor.py` is the **legacy** single-process monitor (reads the camera directly). It still works from the command line, but it must not run together with the new pipeline: `detect_service.py` refuses to start while it runs, because both would save every animal twice.
- If the streaming service is killed, MediaMTX and ffmpeg exit with it (Windows job object), so a restart never collides with orphans.
- Camera errors are shown in plain language ("Cannot reach the camera. Is the phone app running...?"); raw ffmpeg output stays in the logs.
- Tests: `pytest` (224). They are unit and pipeline tests with fakes and a looped photograph. **No real-wildlife accuracy has been measured yet.**

## Phone location (no typing)
Camera Management -> **Connect phone** needs only the phone's address. The position is read from the camera app itself (`src/phone_gps.py`) every `GPS_POLL_S` seconds while live monitoring runs, stored in `gps_fixes`, and used for detections, village distances and alerts.
- Allow Location for the Android app (IP Webcam) and turn on the phone's Location. If the app reports `gps_active: off`, WildID switches it on (once per connection). Phones are drawn on both maps at their last reported position, with its time. The app's JSON layout is not officially documented: only values the phone itself labels latitude/longitude are accepted, otherwise the location is "unavailable".
- The position is the **phone's**, not the animal's exact spot. Wildlife Map -> **Phone path** draws where the phone went.

## When the phone does not connect
Overview, Live Stream and Live Detection show four steps (camera added, monitoring on, video arriving, location known) and the one next thing to do. `src/netcheck.py` finds out why a phone cannot be reached: a VPN or firewall on this computer, the camera app not started, an address from another Wi-Fi, or no answer. **Find my phone** looks for a running IP Webcam (port 8080) on this computer's own Wi-Fi, only when the button is pressed, and gives the camera its new address.

## Look
- Every page has a painted scene (`src/scene.py`, SVG drawn in code, no image files). It is decoration, never a real sighting. The light follows the clock; `WILDID_LIGHT=night` (or dawn, day, dusk) fixes it.
- Colours, fonts and radii: `.streamlit/config.toml`. Movement and layout of the scenes: `assets/style.css`. Neither that file nor the script in `src/ui.py` may contain a "less than" sign: Streamlit's HTML filter drops them silently (a test checks this).
- All motion stops for people whose system asks for reduced motion, and while the scene is scrolled out of sight.

## Maps
Default: real satellite photos with roads and place names (Esri), no key needed. **Google Maps**: Wildlife Map -> *Use Google Maps*, paste your own API key (Map Tiles API enabled, billing on), or set `GOOGLE_MAPS_API_KEY`. The key is stored in `data/google_maps_key.txt` (gitignored).

## Animal movements
Each visit is saved as one clip (`data/clips/<camera>/`, H.264, 10 fps) with arrival / last-seen time, direction in the picture and location; see **Live -> Animal Movements**. Recording starts after `CLIP_MIN_HITS` sightings, includes `CLIP_PREROLL_S` seconds from before, and ends `CLIP_END_S` seconds after the animal was last seen. Visits longer than `CLIP_MAX_S` are saved in parts. Clips are never deleted automatically; below `CLIP_MIN_FREE_GB` free space movements are saved without video.

## Detection records
Every live detection stores: a unique `detection_uid`, species, confidence, camera id + name, model name + version, GPS (`gps_status` = live / fixed / stale / unavailable, `gps_source`, `gps_accuracy_m`, `gps_time`), `verification_status` (always `unverified` at first) and an analysis report (`report_json`, also written next to the image as `<image>.json`).
- GPS is never invented. A live fix (phone / GPS module, table `gps_fixes`) is used if newer than `GPS_MAX_AGE_S` (120 s); otherwise the camera's configured position; a stale fix is recorded as `stale` with **no** coordinates; with nothing available the status is `unavailable`.
- The report says what was measured (species + confidence, animals in view, apparent size, light condition, new vs seen-before at this camera) and "not assessed" for what is not (physical characteristics). Individual identity stays "unknown" unless the tiger re-ID proposes an unverified candidate.
- Records made before these fields existed keep all their data; they get an id and `gps_source = legacy (source not recorded)`. The migration is additive and idempotent (tested on a copy of the real database).
- `WILDID_HOME` moves the database, detections, logs and downloaded models out of the program folder (the installer will use it).
