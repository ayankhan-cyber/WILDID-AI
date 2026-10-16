import sqlite3
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from pathlib import Path
from typing import Optional

from config import DATABASE_PATH


def get_connection():
    """Open a connection to the WildID SQLite database."""
    Path(DATABASE_PATH).parent.mkdir(parents=True, exist_ok=True)

    connection = sqlite3.connect(str(DATABASE_PATH), timeout=10)
    connection.row_factory = sqlite3.Row
    return connection


def init_db():
    """Create the database tables if they do not already exist."""
    with get_connection() as connection:
        connection.executescript("""
            CREATE TABLE IF NOT EXISTS sightings (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                tiger_id TEXT,
                camera_id TEXT,
                timestamp TEXT NOT NULL,
                image_path TEXT,
                behaviour_label TEXT,
                distance_km REAL,
                nearest_village TEXT,
                alert_level TEXT DEFAULT 'UNKNOWN',
                alert_reason TEXT,
                confidence REAL,
                is_demo INTEGER DEFAULT 1
            );

            CREATE TABLE IF NOT EXISTS tigers (
                tiger_id TEXT PRIMARY KEY,
                name TEXT,
                description TEXT,
                image_path TEXT,
                is_demo INTEGER DEFAULT 1
            );

            CREATE TABLE IF NOT EXISTS cameras (
                camera_id TEXT PRIMARY KEY,
                name TEXT,
                latitude REAL,
                longitude REAL,
                is_demo INTEGER DEFAULT 1
            );

            CREATE TABLE IF NOT EXISTS villages (
                village_id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT NOT NULL,
                latitude REAL,
                longitude REAL,
                is_demo INTEGER DEFAULT 1
            );
        """)


def save_sighting(record: dict) -> int:
    """Save one sighting and return its database ID."""
    required_fields = ["timestamp"]
    for field in required_fields:
        if not record.get(field):
            raise ValueError(f"Missing required field: {field}")

    allowed_fields = {
        "tiger_id", "camera_id", "timestamp", "image_path",
        "behaviour_label", "distance_km", "nearest_village",
        "alert_level", "alert_reason", "confidence", "is_demo"
    }

    clean_record = {
        key: value
        for key, value in record.items()
        if key in allowed_fields
    }

    columns = list(clean_record)
    values = list(clean_record.values())

    with get_connection() as connection:
        cursor = connection.execute(
            f"INSERT INTO sightings ({', '.join(columns)}) "
            f"VALUES ({', '.join('?' for _ in columns)})",
            values,
        )
        return cursor.lastrowid


def get_recent_sightings(limit: int = 20) -> list[dict]:
    """Return the newest sightings first."""
    limit = max(1, min(int(limit), 500))

    with get_connection() as connection:
        rows = connection.execute(
            "SELECT * FROM sightings ORDER BY id DESC LIMIT ?",
            (limit,),
        ).fetchall()

    return [dict(row) for row in rows]


def get_tiger_profile(tiger_id: str) -> Optional[dict]:
    """Return a tiger profile, or None if it does not exist."""
    with get_connection() as connection:
        row = connection.execute(
            "SELECT * FROM tigers WHERE tiger_id = ?",
            (tiger_id,),
        ).fetchone()

    return dict(row) if row else None


if __name__ == "__main__":
    init_db()
    print(f"Database initialized: {DATABASE_PATH}")