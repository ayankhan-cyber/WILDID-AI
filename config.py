from pathlib import Path

# Project directories
BASE_DIR = Path(__file__).resolve().parent
DATA_DIR = BASE_DIR / "data"
DATABASE_DIR = BASE_DIR / "database"
LOGS_DIR = BASE_DIR / "logs"

# SQLite database
DATABASE_PATH = DATABASE_DIR / "wildid.db"

# Alert thresholds in kilometers (prototype/demo values only)
RED_ALERT_DISTANCE_KM = 2.0
YELLOW_ALERT_DISTANCE_KM = 5.0

# Pipeline settings
VIDEO_PATH = DATA_DIR / "videos" / "Waghdoh  video.mp4"
FRAME_SKIP = 10

# Prototype settings
DEMO_MODE = True