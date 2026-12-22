import sqlite3
from contextlib import closing
from pathlib import Path
from typing import Optional

import config

SIGHTING_FIELDS = {
    "tiger_id", "camera_id", "timestamp", "image_path", "behaviour_label", "distance_km",
    "nearest_village", "alert_level", "alert_reason", "confidence", "similarity", "source", "is_demo",
    "latitude", "longitude",
}

SCHEMA = """
CREATE TABLE IF NOT EXISTS sightings (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    tiger_id TEXT, camera_id TEXT, timestamp TEXT NOT NULL, image_path TEXT,
    behaviour_label TEXT, distance_km REAL, nearest_village TEXT,
    alert_level TEXT DEFAULT 'UNKNOWN', alert_reason TEXT,
    confidence REAL, similarity REAL, source TEXT, is_demo INTEGER DEFAULT 1,
    latitude REAL, longitude REAL
);
CREATE TABLE IF NOT EXISTS tigers (
    tiger_id TEXT PRIMARY KEY, name TEXT, description TEXT, image_path TEXT, is_demo INTEGER DEFAULT 1,
    status TEXT DEFAULT 'unverified', first_seen TEXT
);
CREATE TABLE IF NOT EXISTS cameras (
    camera_id TEXT PRIMARY KEY, name TEXT, latitude REAL, longitude REAL, is_demo INTEGER DEFAULT 1,
    source TEXT
);
CREATE TABLE IF NOT EXISTS villages (
    village_id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT NOT NULL, latitude REAL, longitude REAL,
    is_demo INTEGER DEFAULT 1, contact TEXT
);
CREATE TABLE IF NOT EXISTS alerts (
    id INTEGER PRIMARY KEY AUTOINCREMENT, timestamp TEXT NOT NULL, tiger_id TEXT, camera_id TEXT,
    village TEXT, distance_km REAL, level TEXT, message TEXT, channels TEXT, delivered INTEGER DEFAULT 0,
    dry_run INTEGER DEFAULT 1, image_path TEXT, status TEXT DEFAULT 'sent', short_message TEXT
);
"""


def get_connection(path=None):
    path = Path(path or config.DATABASE_PATH)
    path.parent.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(str(path), timeout=10)
    connection.row_factory = sqlite3.Row
    return connection


def init_db(path=None):
    """Create tables and add columns introduced after the first schema version."""
    with closing(get_connection(path)) as con, con:
        con.executescript(SCHEMA)
        for table, cols in {"sightings": (("similarity", "REAL"), ("source", "TEXT"), ("latitude", "REAL"), ("longitude", "REAL")),
                            "villages": (("contact", "TEXT"),), "cameras": (("source", "TEXT"),),
                            "tigers": (("status", "TEXT DEFAULT 'unverified'"), ("first_seen", "TEXT")),
                            "alerts": (("status", "TEXT DEFAULT 'sent'"), ("short_message", "TEXT"))}.items():
            existing = {r["name"] for r in con.execute(f"PRAGMA table_info({table})")}
            for col, typ in cols:
                if col not in existing:
                    con.execute(f"ALTER TABLE {table} ADD COLUMN {col} {typ}")


def save_sighting(record: dict, path=None) -> int:
    if not record.get("timestamp"):
        raise ValueError("Missing required field: timestamp")
    clean = {k: v for k, v in record.items() if k in SIGHTING_FIELDS}
    cols = list(clean)
    with closing(get_connection(path)) as con, con:
        cur = con.execute(
            f"INSERT INTO sightings ({', '.join(cols)}) VALUES ({', '.join('?' for _ in cols)})",
            list(clean.values()))
        return cur.lastrowid


def _rows(sql, params=(), path=None):
    with closing(get_connection(path)) as con:
        return [dict(r) for r in con.execute(sql, params).fetchall()]


def get_recent_sightings(limit: int = 20, path=None) -> list[dict]:
    limit = max(1, min(int(limit), 5000))
    return _rows("SELECT * FROM sightings ORDER BY timestamp DESC, id DESC LIMIT ?", (limit,), path)


def get_tiger_profile(tiger_id: str, path=None) -> Optional[dict]:
    rows = _rows("SELECT * FROM tigers WHERE tiger_id = ?", (tiger_id,), path)
    return rows[0] if rows else None


def sighting_counts(path=None) -> list[dict]:
    return _rows("SELECT tiger_id, COUNT(*) AS n, MAX(timestamp) AS last_seen FROM sightings "
                 "GROUP BY tiger_id ORDER BY n DESC", path=path)


def upsert_camera(camera_id, name, latitude, longitude, is_demo=1, source=None, path=None):
    with closing(get_connection(path)) as con, con:
        con.execute("INSERT INTO cameras (camera_id, name, latitude, longitude, is_demo, source) VALUES (?,?,?,?,?,?) "
                    "ON CONFLICT(camera_id) DO UPDATE SET name=excluded.name, latitude=excluded.latitude, "
                    "longitude=excluded.longitude, is_demo=excluded.is_demo, source=excluded.source",
                    (camera_id, name, latitude, longitude, is_demo, source))


def list_cameras(path=None) -> list[dict]:
    return _rows("SELECT * FROM cameras ORDER BY camera_id", path=path)


def upsert_tiger(tiger_id, name=None, description=None, is_demo=1, status="unverified", first_seen=None, path=None):
    with closing(get_connection(path)) as con, con:
        con.execute("INSERT INTO tigers (tiger_id, name, description, is_demo, status, first_seen) VALUES (?,?,?,?,?,?) "
                    "ON CONFLICT(tiger_id) DO UPDATE SET name=COALESCE(excluded.name, tigers.name), "
                    "description=COALESCE(excluded.description, tigers.description), status=excluded.status",
                    (tiger_id, name, description, is_demo, status, first_seen))


def list_tigers(path=None) -> list[dict]:
    return _rows("SELECT * FROM tigers ORDER BY tiger_id", path=path)


def rename_tiger_record(old_id, new_id, path=None):
    """Rename a tiger everywhere in the database (gallery folder is renamed by src.registry)."""
    with closing(get_connection(path)) as con, con:
        if con.execute("SELECT 1 FROM tigers WHERE tiger_id=?", (new_id,)).fetchone():
            raise ValueError(f"Tiger ID already exists: {new_id}")
        con.execute("UPDATE tigers SET tiger_id=? WHERE tiger_id=?", (new_id, old_id))
        con.execute("UPDATE sightings SET tiger_id=? WHERE tiger_id=?", (new_id, old_id))
        con.execute("UPDATE alerts SET tiger_id=? WHERE tiger_id=?", (new_id, old_id))


def add_village(name, latitude, longitude, contact=None, is_demo=1, path=None) -> int:
    with closing(get_connection(path)) as con, con:
        return con.execute("INSERT INTO villages (name, latitude, longitude, contact, is_demo) VALUES (?,?,?,?,?)",
                           (name, latitude, longitude, contact, is_demo)).lastrowid


def list_villages(path=None) -> list[dict]:
    return _rows("SELECT * FROM villages ORDER BY name", path=path)


def delete_village(village_id, path=None):
    with closing(get_connection(path)) as con, con:
        con.execute("DELETE FROM villages WHERE village_id=?", (village_id,))


def save_alert(rec: dict, path=None) -> int:
    cols = [k for k in ("timestamp", "tiger_id", "camera_id", "village", "distance_km", "level", "message",
                        "channels", "delivered", "dry_run", "image_path", "status", "short_message") if k in rec]
    with closing(get_connection(path)) as con, con:
        return con.execute(f"INSERT INTO alerts ({', '.join(cols)}) VALUES ({', '.join('?' for _ in cols)})",
                           [rec[k] for k in cols]).lastrowid


def get_alert(alert_id, path=None):
    rows = _rows("SELECT * FROM alerts WHERE id = ?", (alert_id,), path)
    return rows[0] if rows else None


def pending_alerts(path=None) -> list[dict]:
    return _rows("SELECT * FROM alerts WHERE status = 'pending' ORDER BY id DESC", path=path)


def set_alert_result(alert_id, status, channels="", delivered=0, dry_run=1, path=None):
    with closing(get_connection(path)) as con, con:
        con.execute("UPDATE alerts SET status=?, channels=?, delivered=?, dry_run=? WHERE id=?",
                    (status, channels, delivered, dry_run, alert_id))


def recent_alerts(limit=100, path=None) -> list[dict]:
    return _rows("SELECT * FROM alerts ORDER BY id DESC LIMIT ?", (int(limit),), path)


def last_alert_time(tiger_id, camera_id, village, path=None):
    """Time of the latest alert that still counts for cooldown (rejected / expired ones do not)."""
    rows = _rows("SELECT timestamp FROM alerts WHERE tiger_id IS ? AND camera_id IS ? AND village IS ? "
                 "AND status NOT IN ('rejected', 'expired') ORDER BY id DESC LIMIT 1", (tiger_id, camera_id, village), path)
    return rows[0]["timestamp"] if rows else None


def last_camera_alert_time(camera_id, village, path=None):
    rows = _rows("SELECT timestamp FROM alerts WHERE camera_id IS ? AND village IS ? "
                 "AND status NOT IN ('rejected', 'expired') ORDER BY id DESC LIMIT 1", (camera_id, village), path)
    return rows[0]["timestamp"] if rows else None


def merge_tiger_records(src_id, dst_id, path=None):
    with closing(get_connection(path)) as con, con:
        for table in ("sightings", "alerts"):
            con.execute(f"UPDATE {table} SET tiger_id=? WHERE tiger_id=?", (dst_id, src_id))
        con.execute("DELETE FROM tigers WHERE tiger_id=?", (src_id,))


if __name__ == "__main__":
    init_db()
    print(f"Database initialized: {config.DATABASE_PATH}")
