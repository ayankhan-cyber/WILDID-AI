import os
from pathlib import Path

# ---- Project directories ----
BASE_DIR = Path(__file__).resolve().parent                 # program files
# User data (database, detections, logs, downloaded models) lives in HOME_DIR. When developing it is the project folder; the
# installed app sets WILDID_HOME (e.g. %LOCALAPPDATA%\\Wild ID AI) so updates and uninstalls never touch wildlife records.
HOME_DIR = Path(os.getenv("WILDID_HOME") or BASE_DIR)
DATA_DIR = HOME_DIR / "data"
DATABASE_DIR = HOME_DIR / "database"
LOGS_DIR = HOME_DIR / "logs"
MODELS_DIR = HOME_DIR / "models"
ANIMALS_DIR = Path(os.getenv("WILDID_ANIMALS") or DATA_DIR / "animals")          # data/animals/<Species>/ and data/animals/Tiger/<tiger-id>/ (live captures)
GALLERY_DIR = DATA_DIR / "gallery"          # data/gallery/<tiger-id>/*.jpg
CACHE_DIR = DATA_DIR / "cache"
OUTPUT_DIR = DATA_DIR / "outputs"
DATABASE_PATH = Path(os.getenv("WILDID_DB") or DATABASE_DIR / "wildid.db")   # WILDID_DB: use another database (demos)

# ---- Detector ----
DETECTOR_MODEL_ID = "google/owlv2-base-patch16-ensemble"
DETECT_THRESHOLD = 0.25
MIN_CROP_SIDE = 64                          # ignore crops smaller than this (px)

# ---- Re-identification ----
REID_BACKBONE_ID = "facebook/dinov2-small"
REID_CHECKPOINT = MODELS_DIR / "reid_finetuned.pt"   # produced by scripts/train_reid.py
REID_THRESHOLD = 0.92       # UNCALIBRATED default; run scripts/evaluate_reid.py to tune
REID_MARGIN = 0.02
REID_TOPK = 2               # mean of best-k reference similarities per identity

# ---- Video pipeline ----
VIDEO_PATH = DATA_DIR / "videos" / "Waghdoh  video.mp4"
FRAME_SKIP = 10
TRACK_IOU_THRESHOLD = 0.3
TRACK_MAX_AGE = 5           # processed frames a track may go unseen
TRACK_MIN_HITS = 2          # tracks seen fewer times are discarded as noise
TRACK_MAX_EMBEDDINGS = 12   # best crops kept per track

# ---- Alert thresholds in km (prototype/demo values only) ----
RED_ALERT_DISTANCE_KM = 2.0
YELLOW_ALERT_DISTANCE_KM = 5.0

# ---- Live monitoring, naming and alerts ----
AUTO_ENROLL = True            # give unmatched tigers a new ID (TGR-001, ...) and add them to the gallery
AUTO_ENROLL_PREFIX = "TGR"
AUTO_ENROLL_MIN_EMBEDS = 4    # good crops needed before a new tiger is created
MONITOR_FRAME_SKIP = 5
ALERT_MIN_HITS = 3            # a track must be seen this many times before alerting (cuts false alarms)
ALERT_MIN_DET_SCORE = 0.4     # mean detector score required to alert
ALERT_COOLDOWN_MIN = 30       # minutes before the same tiger/camera/village alerts again
ALERT_REQUIRE_APPROVAL = True  # a person must press 'Approve & send' in the dashboard before an SOS goes out
ALERT_PENDING_EXPIRE_MIN = 45       # an unapproved SOS older than this expires (it would be stale)
ALERT_AUTO_APPROVE_RED_MIN = 0      # >0: a RED SOS nobody answered within N minutes is sent automatically (0 = never)
ALERT_CAMERA_COOLDOWN_MIN = 10      # one alert per camera+village in this window, whatever the tiger is called
# Operator pings (a person who approves SOS): env OPERATOR_CONTACTS (chat ids / +phone), DASHBOARD_URL
# Dashboard password: env WILDID_PASSWORD
# Forest department copy on RED alerts: env FOREST_DEPT_CONTACTS (comma separated chat ids / +phone numbers)
# Village contacts (dashboard) may list several, comma separated: Telegram chat ids and +91... phone numbers
# Twilio (SMS + Hindi voice call on RED): TWILIO_ACCOUNT_SID, TWILIO_AUTH_TOKEN, TWILIO_FROM (set TWILIO_CALL=0 to disable calls)
# Alerts are DRY-RUN (logged to DB + file only) unless the environment variable ALERTS_LIVE=1 is set.
# Telegram: TELEGRAM_BOT_TOKEN (+ TELEGRAM_CHAT_ID default, or per-village contact = chat id)
# Webhook (SMS/WhatsApp gateway etc.): ALERT_WEBHOOK_URL

DEMO_MODE = True

# ---- Live streaming (MediaMTX media server + ffmpeg publishers) ----
TOOLS_DIR = BASE_DIR / "tools"
MEDIAMTX_DIR = TOOLS_DIR / "mediamtx"
STREAM_RTSP_PORT = 8554          # publishers and the analysis worker connect here
STREAM_HLS_PORT = 8888           # HLS (a few seconds delay, plays on every phone)
STREAM_WEBRTC_PORT = 8889        # WebRTC (about 0.5 s delay)
STREAM_API_PORT = 9997           # MediaMTX control API (loopback only)
STREAM_STATE_FILE = CACHE_DIR / "stream_state.json"   # written by scripts/stream_service.py
STREAM_RESTART_BACKOFF = (2, 5, 10, 30, 60)           # seconds between restarts of a failed publisher

# ---- Real-time detection (stage 2) ----
YOLO_MODEL = MODELS_DIR / "yolo11s.pt"      # COCO detector used as a fast "is there an animal?" gate
GATE_IMGSZ = 1280                           # YOLO input size; 640 misses small/distant animals in 1080p video
GATE_CONF = 0.20                            # low on purpose: the species step decides what the animal is
SPECIES_MIN_SCORE = 0.40                    # below this the species is NOT trusted -> "Unknown Animal"
UNKNOWN_CONFIRM_SCORE = 0.10                # a box needs at least this score on the generic "an animal" query to count as Unknown Animal
LIVE_ANALYSIS_FPS = 4                       # frames analysed per second per camera (video itself stays full rate)
FULL_SCAN_EVERY_S = 3.0                     # idle safety net: scan the whole frame for species the gate cannot see
LABEL_REUSE_S = 2.0                         # re-use a box's species for this long before asking the species model again
EVENT_COOLDOWN_S = 30                       # same species at the same camera within this time = same event (no new record)
LIVE_API_PORT = 8600                        # overlay + player service (loopback only)
UNKNOWN_LABEL = "Unknown Animal"

# ---- Detection records (stage 3) ----
MODEL_NAME = "YOLO11s gate + OWLv2 species"   # stored with every detection
GPS_MAX_AGE_S = 120                           # a live GPS fix older than this is 'stale' and is not used as the animal's location

# ---- Phone GPS (the phone's own position, read from its camera app) ----
GPS_POLL_S = 5                                # seconds between location readings while live monitoring runs
GPS_MIN_MOVE_M = 5                            # store a new point when the phone moved this far...
GPS_KEEPALIVE_S = 30                          # ...or when the last stored point is this old (must stay below GPS_MAX_AGE_S)

# ---- Animal movements (one video clip per visit) ----
CLIPS_DIR = DATA_DIR / "clips"                # data/clips/<camera>/<time>.mp4
CLIP_FPS = 10
CLIP_MAX_WIDTH = 960
CLIP_PREROLL_S = 8                            # seconds kept from before the animal was confirmed
CLIP_MIN_HITS = 3                             # sightings needed (within the pre-roll) before a visit starts: cuts false alarms
CLIP_END_S = 6                                # no animal for this long = it left (above FULL_SCAN_EVERY_S)
CLIP_MAX_S = 120                              # a longer visit is saved in parts of this length
CLIP_MIN_FREE_GB = 5                          # below this much free disk space movements are saved without video

# ---- Look ----
SCENE_LIGHT = os.getenv("WILDID_LIGHT", "auto")     # light of the painted scenes: auto (follows the clock), dawn, day, dusk or night
