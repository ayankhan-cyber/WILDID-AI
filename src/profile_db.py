import sqlite3
from contextlib import closing
from datetime import datetime
from pathlib import Path

import config

SIGHTING_FIELDS = {
    "tiger_id", "camera_id", "timestamp", "image_path", "behaviour_label", "distance_km",
    "nearest_village", "alert_level", "alert_reason", "confidence", "similarity", "source", "is_demo",
    "latitude", "longitude", "species", "verification_status",
    "detection_uid", "camera_name", "model_name", "model_version", "gps_status", "gps_source", "gps_accuracy_m", "gps_time",
    "report_json",
}

DEFAULT_SPECIES = [
    ("Tiger", "Panthera tigris", "Big cat", "a tiger", 1), ("Leopard", "Panthera pardus", "Big cat", "a leopard", 0),
    ("Lion", "Panthera leo", "Big cat", "a lion", 0), ("Elephant", "Elephas maximus", "Large herbivore", "an elephant", 0),
    ("Deer", "Cervidae", "Herbivore", "a deer", 0), ("Bear", "Ursidae", "Carnivore", "a bear", 0),
    ("Wild boar", "Sus scrofa", "Omnivore", "a wild boar", 0), ("Dog", "Canis lupus familiaris", "Domestic", "a dog", 0),
    ("Cat", "Felis catus", "Domestic", "a cat", 0), ("Monkey", "Cercopithecidae", "Primate", "a monkey", 0),
    ("Bird", "Aves", "Bird", "a bird", 0), ("Reptile", "Reptilia", "Reptile", "a reptile", 0),
]

# Editable starting values. IUCN status is the global listing (check your region); danger/alert are operational defaults you can change.
SPECIES_DEFAULTS = {   # common_name: (iucn_status, danger_level, alert_enabled)
    "Tiger": ("Endangered", "high", 1), "Leopard": ("Vulnerable", "high", 1), "Lion": ("Vulnerable", "high", 1),
    "Elephant": ("Endangered", "high", 1), "Bear": (None, "high", 0), "Wild boar": ("Least Concern", "medium", 0),
    "Deer": (None, "low", 0), "Dog": ("Domestic", "low", 0), "Cat": ("Domestic", "low", 0), "Monkey": (None, "low", 0),
    "Bird": (None, "low", 0), "Reptile": (None, "low", 0),
}

SCHEMA = """
CREATE TABLE IF NOT EXISTS sightings (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    tiger_id TEXT, camera_id TEXT, timestamp TEXT NOT NULL, image_path TEXT,
    behaviour_label TEXT, distance_km REAL, nearest_village TEXT,
    alert_level TEXT DEFAULT 'UNKNOWN', alert_reason TEXT,
    confidence REAL, similarity REAL, source TEXT, is_demo INTEGER DEFAULT 1,
    latitude REAL, longitude REAL, species TEXT, verification_status TEXT DEFAULT 'unverified'
);
CREATE TABLE IF NOT EXISTS tigers (
    tiger_id TEXT PRIMARY KEY, name TEXT, description TEXT, image_path TEXT, is_demo INTEGER DEFAULT 1,
    status TEXT DEFAULT 'unverified', first_seen TEXT, species TEXT DEFAULT 'Tiger'
);
CREATE TABLE IF NOT EXISTS cameras (
    camera_id TEXT PRIMARY KEY, name TEXT, latitude REAL, longitude REAL, is_demo INTEGER DEFAULT 1,
    source TEXT, camera_type TEXT, installed_on TEXT, status TEXT, last_checked TEXT,
    last_capture TEXT, battery_pct REAL
);
CREATE TABLE IF NOT EXISTS villages (
    village_id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT NOT NULL, latitude REAL, longitude REAL,
    is_demo INTEGER DEFAULT 1, contact TEXT
);
CREATE TABLE IF NOT EXISTS species (
    species_id INTEGER PRIMARY KEY AUTOINCREMENT, common_name TEXT UNIQUE NOT NULL, scientific_name TEXT, category TEXT,
    query_text TEXT, reid_supported INTEGER DEFAULT 0, enabled INTEGER DEFAULT 1,
    iucn_status TEXT, danger_level TEXT, alert_enabled INTEGER DEFAULT 0, notes TEXT
);
CREATE TABLE IF NOT EXISTS species_reviews (
    id INTEGER PRIMARY KEY AUTOINCREMENT, sighting_id INTEGER NOT NULL, species_before TEXT, species_after TEXT,
    decision TEXT NOT NULL, reviewer TEXT, notes TEXT, timestamp TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS camera_health (
    id INTEGER PRIMARY KEY AUTOINCREMENT, camera_id TEXT NOT NULL, timestamp TEXT NOT NULL, status TEXT NOT NULL, message TEXT
);
CREATE TABLE IF NOT EXISTS identity_reviews (
    id INTEGER PRIMARY KEY AUTOINCREMENT, sighting_id INTEGER NOT NULL, tiger_before TEXT, tiger_after TEXT,
    decision TEXT NOT NULL, reviewer TEXT, notes TEXT, timestamp TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS audit_log (
    id INTEGER PRIMARY KEY AUTOINCREMENT, timestamp TEXT NOT NULL, user TEXT, action TEXT NOT NULL, detail TEXT
);
CREATE TABLE IF NOT EXISTS users (
    username TEXT PRIMARY KEY, password_hash TEXT NOT NULL, role TEXT NOT NULL DEFAULT 'viewer',
    active INTEGER DEFAULT 1, created TEXT
);
CREATE TABLE IF NOT EXISTS species_aliases (
    alias TEXT PRIMARY KEY, species_id INTEGER NOT NULL, source TEXT
);
CREATE TABLE IF NOT EXISTS gps_fixes (
    id INTEGER PRIMARY KEY AUTOINCREMENT, camera_id TEXT NOT NULL, latitude REAL NOT NULL, longitude REAL NOT NULL,
    accuracy_m REAL, source TEXT NOT NULL, timestamp TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_gps_camera_time ON gps_fixes (camera_id, timestamp);
CREATE TABLE IF NOT EXISTS movements (
    id INTEGER PRIMARY KEY AUTOINCREMENT, camera_id TEXT NOT NULL, camera_name TEXT, species TEXT, started TEXT NOT NULL,
    ended TEXT NOT NULL, animals INTEGER, direction TEXT, path_json TEXT, clip_path TEXT, latitude REAL, longitude REAL,
    gps_status TEXT, gps_accuracy_m REAL, end_latitude REAL, end_longitude REAL, is_demo INTEGER DEFAULT 1
);
CREATE INDEX IF NOT EXISTS idx_movements_started ON movements (started);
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
        for table, cols in {"sightings": (("similarity", "REAL"), ("source", "TEXT"), ("latitude", "REAL"), ("longitude", "REAL"),
                                          ("species", "TEXT"), ("verification_status", "TEXT DEFAULT 'unverified'"),
                                          ("detection_uid", "TEXT"), ("camera_name", "TEXT"), ("model_name", "TEXT"),
                                          ("model_version", "TEXT"), ("gps_status", "TEXT"), ("gps_source", "TEXT"),
                                          ("gps_accuracy_m", "REAL"), ("gps_time", "TEXT"), ("report_json", "TEXT")),
                            "villages": (("contact", "TEXT"),),
                            "cameras": (("source", "TEXT"), ("camera_type", "TEXT"), ("installed_on", "TEXT"),
                                        ("status", "TEXT"), ("last_checked", "TEXT"), ("last_capture", "TEXT"), ("battery_pct", "REAL")),
                            "tigers": (("status", "TEXT DEFAULT 'unverified'"), ("first_seen", "TEXT"), ("species", "TEXT DEFAULT 'Tiger'")),
                            "species": (("iucn_status", "TEXT"), ("danger_level", "TEXT"), ("alert_enabled", "INTEGER DEFAULT 0"), ("notes", "TEXT"),
                                        ("class_name", "TEXT"), ("order_name", "TEXT"), ("family", "TEXT"), ("genus", "TEXT"),
                                        ("habitat", "TEXT"), ("description", "TEXT"), ("reference_photo", "TEXT"),
                                        ("taxon_key", "INTEGER"), ("info_source", "TEXT"), ("enriched_at", "TEXT"),
                                        ("origin", "TEXT DEFAULT 'built-in'")),
                            "alerts": (("status", "TEXT DEFAULT 'sent'"), ("short_message", "TEXT"))}.items():
            existing = {r["name"] for r in con.execute(f"PRAGMA table_info({table})")}
            for col, typ in cols:
                if col not in existing:
                    con.execute(f"ALTER TABLE {table} ADD COLUMN {col} {typ}")
        _backfill_detection_fields(con)
        con.execute("CREATE UNIQUE INDEX IF NOT EXISTS idx_sightings_uid ON sightings (detection_uid)")
        # every sighting recorded so far came from the tiger-only detector
        con.execute("UPDATE sightings SET species='Tiger' WHERE species IS NULL")
        con.executemany("INSERT OR IGNORE INTO species (common_name, scientific_name, category, query_text, reid_supported) VALUES (?,?,?,?,?)",
                        DEFAULT_SPECIES)
        for name, (iucn, danger, alert) in SPECIES_DEFAULTS.items():      # only fill blanks: never overwrite an operator's edit
            con.execute("UPDATE species SET iucn_status=COALESCE(iucn_status, ?), danger_level=?, alert_enabled=? "
                        "WHERE common_name=? AND danger_level IS NULL", (iucn, danger, alert, name))
        _seed_aliases(con)                                   # after the default species exist


# Other names people and models use for a species already in the library -> the canonical common name (so one folder per species)
DEFAULT_ALIASES = {
    "Tiger": ["bengal tiger", "royal bengal tiger", "indian tiger", "siberian tiger", "amur tiger", "panthera tigris", "panthera tigris tigris"],
    "Leopard": ["panther", "indian leopard", "african leopard", "panthera pardus", "black panther"],
    "Lion": ["african lion", "asiatic lion", "panthera leo"],
    "Elephant": ["asian elephant", "indian elephant", "elephas maximus"],
    "Wild boar": ["wild pig", "boar", "eurasian wild pig", "wild hog", "sus scrofa", "indian boar"],
    "Bear": ["sloth bear", "brown bear", "black bear", "asiatic black bear", "ursidae"],
    "Deer": ["cervidae"],
    "Dog": ["domestic dog", "canis lupus familiaris", "canis familiaris", "stray dog"],
    "Cat": ["domestic cat", "house cat", "felis catus", "felis silvestris catus"],
    "Monkey": ["macaque", "rhesus macaque", "langur", "cercopithecidae"],
    "Bird": ["aves"], "Reptile": ["reptilia"],
}


def _norm_alias(text):
    import re
    return re.sub(r"[^a-z0-9]+", " ", (text or "").casefold()).strip()


def _seed_aliases(con):
    """Make sure every built-in species and its alternative names resolve to one canonical entry (never overwrites)."""
    for r in con.execute("SELECT species_id, common_name, scientific_name FROM species").fetchall():
        for a in (r["common_name"], r["scientific_name"], *DEFAULT_ALIASES.get(r["common_name"], ())):
            if a:
                con.execute("INSERT OR IGNORE INTO species_aliases (alias, species_id, source) VALUES (?,?, 'built-in')",
                            (_norm_alias(a), r["species_id"]))


def _backfill_detection_fields(con):
    """Give records made before these fields existed an ID and an honest GPS status. Never overwrites existing values."""
    import uuid
    for r in con.execute("SELECT id FROM sightings WHERE detection_uid IS NULL").fetchall():
        con.execute("UPDATE sightings SET detection_uid=? WHERE id=?", (uuid.uuid4().hex, r["id"]))
    # old rows carry coordinates from the camera record or a photo, but nobody recorded which: say so instead of guessing
    con.execute("UPDATE sightings SET gps_status='recorded', gps_source='legacy (source not recorded)' "
                "WHERE gps_status IS NULL AND latitude IS NOT NULL AND longitude IS NOT NULL")
    con.execute("UPDATE sightings SET gps_status='unavailable' WHERE gps_status IS NULL")
    con.execute("UPDATE sightings SET camera_name=(SELECT name FROM cameras c WHERE c.camera_id=sightings.camera_id) "
                "WHERE camera_name IS NULL AND camera_id IS NOT NULL")


def record_gps_fix(camera_id, latitude, longitude, accuracy_m=None, source="phone-browser", timestamp=None, path=None):
    """Store a real position reading reported by a phone / GPS module. Rejects impossible coordinates."""
    if not (-90 <= float(latitude) <= 90 and -180 <= float(longitude) <= 180):
        raise ValueError("Latitude/longitude out of range")
    if float(latitude) == 0 and float(longitude) == 0:
        raise ValueError("0,0 is not a real position (usually a GPS error)")
    ts = timestamp or datetime.now().astimezone().isoformat()
    with closing(get_connection(path)) as con, con:
        con.execute("INSERT INTO gps_fixes (camera_id, latitude, longitude, accuracy_m, source, timestamp) VALUES (?,?,?,?,?,?)",
                    (camera_id, float(latitude), float(longitude), accuracy_m, source, ts))


def place_waiting_records(camera_id, fix, source, max_age_s, path=None):
    """A phone's GPS often needs a minute to find itself. Records made while it had no position get this first reading, if they are
    at most max_age_s older than it. Only empty positions are filled, never changed. Returns how many sightings were placed."""
    at, n = datetime.fromisoformat(fix["timestamp"]), 0
    with closing(get_connection(path)) as con, con:
        for table, col in (("sightings", "timestamp"), ("movements", "started")):
            for r in con.execute(f"SELECT id, {col} AS t FROM {table} WHERE camera_id=? AND latitude IS NULL AND "
                                 "gps_status IN ('unavailable', 'stale') ORDER BY id DESC LIMIT 200", (camera_id,)).fetchall():
                try:
                    wait = (at - datetime.fromisoformat(r["t"])).total_seconds()
                except (TypeError, ValueError):
                    continue
                if not 0 <= wait <= max_age_s:
                    continue
                vals = {"latitude": fix["latitude"], "longitude": fix["longitude"], "gps_status": "live", "gps_accuracy_m": fix["accuracy_m"]}
                if table == "sightings":
                    vals.update(gps_source=f"{source} (received {wait:.0f} s later)", gps_time=fix["timestamp"])
                    n += 1
                con.execute(f"UPDATE {table} SET {', '.join(k + '=?' for k in vals)} WHERE id=?", (*vals.values(), r["id"]))
    return n


def latest_gps_fix(camera_id, path=None):
    rows = _rows("SELECT * FROM gps_fixes WHERE camera_id=? ORDER BY timestamp DESC, id DESC LIMIT 1", (camera_id,), path)
    return rows[0] if rows else None


def gps_track(since=None, until=None, camera_id=None, limit=20000, path=None):
    """Stored phone positions, oldest first (the newest `limit` of them)."""
    where, args = ["1=1"], []
    for cond, val in (("camera_id = ?", camera_id), ("timestamp >= ?", since), ("timestamp <= ?", until)):
        if val:
            where.append(cond); args.append(val)
    return _rows(f"SELECT * FROM gps_fixes WHERE {' AND '.join(where)} ORDER BY timestamp DESC, id DESC LIMIT ?", (*args, int(limit)), path)[::-1]


MOVEMENT_FIELDS = ("camera_id", "camera_name", "species", "started", "ended", "animals", "direction", "path_json", "clip_path",
                   "latitude", "longitude", "gps_status", "gps_accuracy_m", "end_latitude", "end_longitude", "is_demo")


def save_movement(record, path=None):
    with closing(get_connection(path)) as con, con:
        return con.execute(f"INSERT INTO movements ({', '.join(MOVEMENT_FIELDS)}) VALUES ({', '.join('?' for _ in MOVEMENT_FIELDS)})",
                           [record.get(k) for k in MOVEMENT_FIELDS]).lastrowid


def list_movements(limit=200, path=None):
    return _rows("SELECT * FROM movements ORDER BY started DESC, id DESC LIMIT ?", (int(limit),), path)


def save_sighting(record: dict, path=None) -> int:
    if not record.get("timestamp"):
        raise ValueError("Missing required field: timestamp")
    clean = {k: v for k, v in record.items() if k in SIGHTING_FIELDS}
    clean.setdefault("species", "Tiger")
    clean.setdefault("detection_uid", __import__("uuid").uuid4().hex)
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


def sighting_counts(path=None) -> list[dict]:
    return _rows("SELECT tiger_id, COUNT(*) AS n, MAX(timestamp) AS last_seen FROM sightings "
                 "GROUP BY tiger_id ORDER BY n DESC", path=path)


def upsert_camera(camera_id, name, latitude, longitude, is_demo=1, source=None, path=None,
                  camera_type=None, installed_on=None, battery_pct=None):
    with closing(get_connection(path)) as con, con:
        con.execute("INSERT INTO cameras (camera_id, name, latitude, longitude, is_demo, source, camera_type, installed_on, battery_pct) "
                    "VALUES (?,?,?,?,?,?,?,?,?) ON CONFLICT(camera_id) DO UPDATE SET name=excluded.name, latitude=excluded.latitude, "
                    "longitude=excluded.longitude, is_demo=excluded.is_demo, source=excluded.source, "
                    "camera_type=COALESCE(excluded.camera_type, cameras.camera_type), "
                    "installed_on=COALESCE(excluded.installed_on, cameras.installed_on), battery_pct=COALESCE(excluded.battery_pct, cameras.battery_pct)",
                    (camera_id, name, latitude, longitude, is_demo, source, camera_type, installed_on, battery_pct))


def set_camera_source(camera_id, source, path=None):
    """New address for an existing camera (a phone gets another one on every Wi-Fi). Its status is unknown until checked."""
    with closing(get_connection(path)) as con, con:
        con.execute("UPDATE cameras SET source=?, status='unknown' WHERE camera_id=?", (source, camera_id))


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


# ---------------------------------------------------------------- species, areas, reviews, audit, cameras
def list_species(enabled_only=False, path=None):
    return _rows("SELECT * FROM species" + (" WHERE enabled=1" if enabled_only else "") + " ORDER BY common_name", path=path)


def upsert_species(common_name, scientific_name=None, category=None, query_text=None, reid_supported=0, enabled=1, path=None,
                   iucn_status=None, danger_level=None, alert_enabled=0, notes=None):
    if danger_level not in (None, "low", "medium", "high"):
        raise ValueError("danger_level must be low, medium or high")
    with closing(get_connection(path)) as con, con:
        con.execute("INSERT INTO species (common_name, scientific_name, category, query_text, reid_supported, enabled, iucn_status, danger_level, alert_enabled, notes) "
                    "VALUES (?,?,?,?,?,?,?,?,?,?) "
                    "ON CONFLICT(common_name) DO UPDATE SET scientific_name=excluded.scientific_name, category=excluded.category, "
                    "query_text=excluded.query_text, reid_supported=excluded.reid_supported, enabled=excluded.enabled, "
                    "iucn_status=excluded.iucn_status, danger_level=excluded.danger_level, alert_enabled=excluded.alert_enabled, notes=excluded.notes",
                    (common_name, scientific_name, category, query_text or f"a {common_name.lower()}", reid_supported, enabled,
                     iucn_status, danger_level, int(alert_enabled), notes))


def set_species_rule(common_name, danger_level, alert_enabled, path=None):
    """Operator's alert rule for one species. Alerts still need human approval unless the operator turned that off."""
    if danger_level not in ("low", "medium", "high"):
        raise ValueError("danger_level must be low, medium or high")
    with closing(get_connection(path)) as con, con:
        if not con.execute("UPDATE species SET danger_level=?, alert_enabled=? WHERE common_name=?", (danger_level, int(alert_enabled), common_name)).rowcount:
            raise ValueError(f"Unknown species: {common_name}")


def get_species(common_name, path=None):
    rows = _rows("SELECT * FROM species WHERE common_name=?", (common_name,), path)
    return rows[0] if rows else None


def repath_images(old_prefix, new_prefix, path=None, tiger_id=None, file_prefix=""):
    """A folder moved (tiger renamed/merged): keep sightings.image_path pointing at the files."""
    old, new = str(old_prefix), str(new_prefix)
    with closing(get_connection(path)) as con, con:
        for r in con.execute("SELECT id, image_path, tiger_id FROM sightings WHERE image_path IS NOT NULL").fetchall():
            ip = r["image_path"]
            if tiger_id is not None and r["tiger_id"] != tiger_id:
                continue
            if ip.startswith(old):
                rest = ip[len(old):].lstrip("\\/")
                con.execute("UPDATE sightings SET image_path=? WHERE id=?",
                            (str(Path(new) / f"{file_prefix}{rest}"), r["id"]))


def species_alert_enabled(common_name, path=None):
    sp = get_species(common_name, path)
    return bool(sp and sp.get("alert_enabled"))


# ---------------------------------------------------------------- individuals (any species) and species review
def create_individual(species, individual_id, name=None, notes=None, is_demo=1, path=None):
    individual_id = (individual_id or "").strip()
    if not individual_id or not get_species(species, path):
        raise ValueError("A known species and an ID are required")
    with closing(get_connection(path)) as con, con:
        if con.execute("SELECT 1 FROM tigers WHERE tiger_id=?", (individual_id,)).fetchone():
            raise ValueError(f"ID already exists: {individual_id}")
        con.execute("INSERT INTO tigers (tiger_id, name, description, is_demo, status, first_seen, species) VALUES (?,?,?,?,?,?,?)",
                    (individual_id, name, notes, is_demo, "unverified", datetime.now().astimezone().isoformat(), species))


def list_individuals(species=None, path=None):
    if species:
        return _rows("SELECT * FROM tigers WHERE COALESCE(species,'Tiger')=? ORDER BY tiger_id", (species,), path)
    return _rows("SELECT *, COALESCE(species,'Tiger') AS species FROM tigers ORDER BY tiger_id", path=path)


def assign_individual(sighting_id, individual_id, reviewer, path=None):
    """A person links a sighting to a named individual of the SAME species (the tiger Re-ID tool is separate)."""
    row = get_sighting(sighting_id, path)
    ind = _rows("SELECT * FROM tigers WHERE tiger_id=?", (individual_id,), path)
    if not row or not ind:
        raise ValueError("Sighting or individual not found")
    if (row["species"] or "Tiger") != (ind[0].get("species") or "Tiger"):
        raise ValueError(f"{individual_id} is a {ind[0].get('species')}, this sighting is a {row['species']}")
    when = datetime.now().astimezone().isoformat()
    with closing(get_connection(path)) as con, con:
        con.execute("UPDATE sightings SET tiger_id=?, verification_status='verified' WHERE id=?", (individual_id, sighting_id))
        con.execute("INSERT INTO identity_reviews (sighting_id, tiger_before, tiger_after, decision, reviewer, notes, timestamp) VALUES (?,?,?,?,?,?,?)",
                    (sighting_id, row["tiger_id"], individual_id, "assign", reviewer, "", when))
    audit(reviewer, "individual_assign", f"sighting {sighting_id} -> {individual_id}", path)


def review_species(sighting_id, decision, reviewer, notes="", new_species=None, path=None):
    """Human check of the SPECIES of a detection: 'confirm' | 'reject' (not that animal) | 'change' (it is another species)."""
    if decision not in ("confirm", "reject", "change"):
        raise ValueError("decision must be confirm, reject or change")
    row = get_sighting(sighting_id, path)
    if not row:
        raise ValueError("Sighting not found")
    before = row["species"] or "Tiger"
    if decision == "change":
        if not new_species or not get_species(new_species, path):
            raise ValueError("Choose a known species")
        after, status = new_species, "verified"
    elif decision == "reject":
        after, status = "Unknown", "rejected"
    else:
        after, status = before, "verified"
    keep_id = row["tiger_id"] if after == before else None          # an individual ID only makes sense for the same species
    when = datetime.now().astimezone().isoformat()
    with closing(get_connection(path)) as con, con:
        con.execute("UPDATE sightings SET species=?, verification_status=?, tiger_id=? WHERE id=?", (after, status, keep_id, sighting_id))
        con.execute("INSERT INTO species_reviews (sighting_id, species_before, species_after, decision, reviewer, notes, timestamp) VALUES (?,?,?,?,?,?,?)",
                    (sighting_id, before, after, decision, reviewer, notes, when))
    audit(reviewer, f"species_{decision}", f"sighting {sighting_id}: {before} -> {after}", path)


def list_species_reviews(limit=200, path=None):
    return _rows("SELECT * FROM species_reviews ORDER BY id DESC LIMIT ?", (limit,), path)



def record_camera_check(camera_id, status, message="", last_capture=None, when=None, path=None):
    when = when or datetime.now().astimezone().isoformat()
    with closing(get_connection(path)) as con, con:
        con.execute("UPDATE cameras SET status=?, last_checked=?, last_capture=COALESCE(?, last_capture) WHERE camera_id=?",
                    (status, when, last_capture, camera_id))
        con.execute("INSERT INTO camera_health (camera_id, timestamp, status, message) VALUES (?,?,?,?)", (camera_id, when, status, message))


def camera_health(camera_id, limit=30, path=None):
    return _rows("SELECT * FROM camera_health WHERE camera_id=? ORDER BY id DESC LIMIT ?", (camera_id, limit), path)


def delete_camera(camera_id, path=None):
    with closing(get_connection(path)) as con, con:
        con.execute("DELETE FROM cameras WHERE camera_id=?", (camera_id,))


def get_sighting(sighting_id, path=None):
    rows = _rows("SELECT * FROM sightings WHERE id=?", (sighting_id,), path)
    return rows[0] if rows else None


def search_sightings(species=None, tiger_id=None, camera_id=None, since=None, until=None, verification=None, limit=1000, path=None):
    where, args = [], []
    for col, val in (("species", species), ("tiger_id", tiger_id), ("camera_id", camera_id), ("verification_status", verification)):
        if val:
            where.append(f"{col} = ?"); args.append(val)
    if since:
        where.append("timestamp >= ?"); args.append(since)
    if until:
        where.append("timestamp <= ?"); args.append(until)
    sql = "SELECT * FROM sightings" + (" WHERE " + " AND ".join(where) if where else "") + " ORDER BY timestamp DESC, id DESC LIMIT ?"
    return _rows(sql, (*args, int(limit)), path)


def review_identity(sighting_id, decision, reviewer, notes="", new_tiger_id=None, path=None):
    """Human decision on an automatic identity: 'approve' | 'reject' | 'reassign'. Stored with the evidence it was based on."""
    if decision not in ("approve", "reject", "reassign"):
        raise ValueError("decision must be approve, reject or reassign")
    row = get_sighting(sighting_id, path)
    if not row:
        raise ValueError("Sighting not found")
    after = {"approve": row["tiger_id"], "reject": "UNKNOWN", "reassign": new_tiger_id}[decision]
    if decision == "reassign" and not new_tiger_id:
        raise ValueError("Choose the tiger to reassign to")
    status = "rejected" if decision == "reject" else "verified"
    when = datetime.now().astimezone().isoformat()
    with closing(get_connection(path)) as con, con:
        con.execute("UPDATE sightings SET tiger_id=?, verification_status=? WHERE id=?", (after, status, sighting_id))
        con.execute("INSERT INTO identity_reviews (sighting_id, tiger_before, tiger_after, decision, reviewer, notes, timestamp) VALUES (?,?,?,?,?,?,?)",
                    (sighting_id, row["tiger_id"], after, decision, reviewer, notes, when))
    audit(reviewer, f"identity_{decision}", f"sighting {sighting_id}: {row['tiger_id']} -> {after}", path)


def list_reviews(limit=200, path=None):
    return _rows("SELECT * FROM identity_reviews ORDER BY id DESC LIMIT ?", (limit,), path)


def audit(user, action, detail="", path=None):
    with closing(get_connection(path)) as con, con:
        con.execute("INSERT INTO audit_log (timestamp, user, action, detail) VALUES (?,?,?,?)",
                    (datetime.now().astimezone().isoformat(), user or "system", action, detail))


def recent_audit(limit=200, path=None):
    return _rows("SELECT * FROM audit_log ORDER BY id DESC LIMIT ?", (limit,), path)


if __name__ == "__main__":
    init_db()
    print(f"Database initialized: {config.DATABASE_PATH}")
