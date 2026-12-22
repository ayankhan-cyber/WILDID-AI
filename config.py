import os
from pathlib import Path

# ---- Project directories ----
BASE_DIR = Path(__file__).resolve().parent
DATA_DIR = BASE_DIR / "data"
DATABASE_DIR = BASE_DIR / "database"
LOGS_DIR = BASE_DIR / "logs"
MODELS_DIR = BASE_DIR / "models"
ANIMALS_DIR = DATA_DIR / "animals"          # data/animals/<Species>/ and data/animals/Tiger/<tiger-id>/ (live captures)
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
