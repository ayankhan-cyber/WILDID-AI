"""Read a phone's own GPS position from its camera app (IP Webcam style), so nobody has to type coordinates.

The app's JSON layout is not officially documented, so nothing is guessed: a value is used only when the phone itself labels
it as latitude / longitude. Anything else is reported as "no location", never turned into a position.
"""
import base64
import json
import math
import threading
import time
from datetime import datetime
from urllib.error import HTTPError
from urllib.parse import unquote, urlsplit
from urllib.request import Request, urlopen

import config
from src import profile_db as db
from src.geo import haversine_km

PATHS = ("/gps.json", "/sensors.json?sense=gps", "/sensors.json")
LAT, LON = ("latitude", "lat"), ("longitude", "lon", "lng", "long")
ACC, TIME = ("accuracy", "accuracy_m", "acc"), ("time", "timestamp", "ts")
SOURCE = "phone GPS"
NO_GPS = ("The phone answered but sent no location. In the phone app switch on GPS / sensor data, allow Location for the app, "
          "turn on the phone's Location, and stand under open sky for a minute.")
NO_PHONE = "Cannot reach the phone for its location. Is the app running, and the phone on the same Wi-Fi?"


def is_phone(camera):
    return "phone" in (camera.get("camera_type") or "").lower() and base_url(camera.get("source")) is not None


def base_url(source):
    """('http://host:port', auth header or None) of the phone's web server, or None when the source has none."""
    try:
        u = urlsplit(str(source or "").strip())
        host, port = u.hostname, u.port
    except ValueError:
        return None
    if u.scheme.lower() not in ("http", "https", "rtsp") or not host:
        return None
    host = f"[{host}]" if ":" in host else host
    auth = None
    if u.username:
        pair = f"{unquote(u.username)}:{unquote(u.password or '')}"
        auth = "Basic " + base64.b64encode(pair.encode()).decode()
    scheme = "https" if u.scheme.lower() == "https" else "http"
    return f"{scheme}://{host}" + (f":{port}" if port else ""), auth


def _num(d, names):
    for n in names:
        try:
            v = float(d[n])
        except (KeyError, TypeError, ValueError):
            continue
        if math.isfinite(v):
            return v
    return None


def _candidates(node):
    """Every place in the JSON where latitude and longitude are named together."""
    if isinstance(node, dict):
        low = {str(k).lower(): v for k, v in node.items()}
        if _num(low, LAT) is not None and _num(low, LON) is not None:
            yield low
        desc, data = low.get("desc"), low.get("data")           # sensor layout: {"desc": [names], "data": [[time, [values]], ...]}
        if isinstance(desc, list) and isinstance(data, list) and data:
            last = data[-1]
            if isinstance(last, list) and len(last) == 2 and isinstance(last[1], list) and len(last[1]) == len(desc):
                named = {str(k).lower(): v for k, v in zip(desc, last[1])}
                named.setdefault("time", last[0])
                yield from _candidates(named)
        for v in node.values():
            yield from _candidates(v)
    elif isinstance(node, list):
        for v in node:
            yield from _candidates(v)


def parse(payload, now=None):
    """Best position in the phone's JSON -> {'latitude','longitude','accuracy_m','timestamp'} or None."""
    now = now or datetime.now().astimezone()
    found = []
    for c in _candidates(payload):
        lat, lon = _num(c, LAT), _num(c, LON)
        if not (-90 <= lat <= 90 and -180 <= lon <= 180) or (lat == 0 and lon == 0):
            continue
        t, when = _num(c, TIME), now.timestamp()
        if t is not None and t > 1e9:                           # epoch seconds or milliseconds; keep the phone's own reading time
            when = min(when, t / 1000 if t > 1e11 else t)       # a phone clock running ahead must not create future readings
        acc = _num(c, ACC)
        found.append((when, acc if acc is not None and acc > 0 else None, lat, lon))
    if not found:
        return None
    newest = max(f[0] for f in found)
    when, acc, lat, lon = min((f for f in found if newest - f[0] <= 30), key=lambda f: (f[1] is None, f[1] or 0, -f[0]))
    return {"latitude": lat, "longitude": lon, "accuracy_m": acc,
            "timestamp": datetime.fromtimestamp(when).astimezone().isoformat()}


def read_fix(source, timeout=3.0, paths=PATHS):
    """Ask the phone for its position now -> {'status': ok|no_location|unreachable, 'fix', 'message', 'path'}."""
    base = base_url(source)
    if not base:
        return {"status": "no_location", "fix": None, "path": None, "message": "This camera address has no phone web server to ask."}
    url, auth = base
    answered = False
    for p in paths:
        try:
            with urlopen(Request(url + p, headers={"Authorization": auth} if auth else {}), timeout=timeout) as r:
                body = r.read(1_000_000)
            answered = True
            fix = parse(json.loads(body))
        except HTTPError:                                       # the phone is there, it just does not have this page
            answered = True
            continue
        except ValueError:                                      # not JSON
            continue
        except OSError:
            if not answered:
                break                                           # phone not there: do not wait for the other pages too
            continue
        if fix:
            return {"status": "ok", "fix": fix, "path": p, "message": "Location received from the phone."}
    return {"status": "no_location" if answered else "unreachable", "fix": None, "path": None,
            "message": NO_GPS if answered else NO_PHONE}


def _get_json(source, page, timeout=3.0):
    url, auth = base_url(source)
    with urlopen(Request(url + page, headers={"Authorization": auth} if auth else {}), timeout=timeout) as r:
        return r.read(1_000_000)


def enable_gps(source):
    """Switch on GPS in the phone's camera app when the app itself says it is off. True if it was switched on now."""
    if not base_url(source):
        return False
    try:
        if json.loads(_get_json(source, "/status.json")).get("curvals", {}).get("gps_active") != "off":
            return False
        _get_json(source, "/settings/gps_active?set=on")
        return json.loads(_get_json(source, "/status.json")).get("curvals", {}).get("gps_active") == "on"
    except (OSError, ValueError, AttributeError):               # phone gone, or an app without this setting
        return False


def first_fix(source, wait_s=12):
    """read_fix(), but switches the app's GPS on if needed and gives it a moment to find the position."""
    res = read_fix(source)
    if res["status"] == "no_location" and enable_gps(source):
        end = time.time() + wait_s
        while res["status"] == "no_location" and time.time() < end:
            time.sleep(1.5)
            res = read_fix(source)
        if res["status"] == "no_location":
            res["message"] = ("GPS was just switched on in the phone app and is still searching for its position. Allow Location for the app, "
                              "turn on the phone's Location, and go near a window or under open sky.")
    return res


def positions(cameras, path=None, now=None):
    """Where each phone camera without a fixed position is, from its newest stored GPS reading.

    -> (placed, missing). placed: camera dicts with latitude, longitude, accuracy_m, seen (datetime) and live (reading is fresh).
    """
    now, placed, missing = now or datetime.now().astimezone(), [], []
    for c in cameras:
        if not is_phone(c) or c.get("latitude") is not None:
            continue
        fix = db.latest_gps_fix(c["camera_id"], path)
        if not fix:
            missing.append(c)
            continue
        seen = datetime.fromisoformat(fix["timestamp"])
        placed.append({**c, "latitude": fix["latitude"], "longitude": fix["longitude"], "accuracy_m": fix["accuracy_m"], "seen": seen,
                       "live": (now - seen).total_seconds() <= config.GPS_MAX_AGE_S})
    return placed, missing


def save_fix(camera_id, fix, path=None):
    db.record_gps_fix(camera_id, fix["latitude"], fix["longitude"], fix["accuracy_m"], SOURCE, fix["timestamp"], path)


def maps_link(lat, lon):
    return f"https://www.google.com/maps/search/?api=1&query={lat:.6f},{lon:.6f}"


class PhoneGps:
    """Follows one phone's position in the background while live monitoring runs."""

    def __init__(self, camera, db_path=None, read=read_fix, enable=enable_gps):
        self.camera, self.db_path, self.read, self.enable = camera, db_path, read, enable
        self._asked = False                      # GPS is switched on once per connection, so switching it off on the phone is respected
        self.state, self.message, self._saved = "waiting", "Waiting for the phone's first location.", None

    def poll(self):
        """One reading. Stores it when the phone moved or the last stored one is getting old. Returns seconds until the next."""
        res = self.read(self.camera.get("source"))
        self.state, self.message = res["status"], res["message"]
        fix = res["fix"]
        if res["status"] == "unreachable":
            self._asked = False
        elif not fix and not self._asked:
            self._asked = True
            if self.enable(self.camera.get("source")):
                return config.GPS_POLL_S
        if not fix:
            return config.GPS_POLL_S * 3
        prev = self._saved
        if prev is None or fix["timestamp"] > prev["timestamp"]:
            moved = prev is None or haversine_km(prev["latitude"], prev["longitude"], fix["latitude"], fix["longitude"]) * 1000
            age = 0 if prev is None else (datetime.fromisoformat(fix["timestamp"]) - datetime.fromisoformat(prev["timestamp"])).total_seconds()
            if prev is None or moved >= config.GPS_MIN_MOVE_M or age >= config.GPS_KEEPALIVE_S:
                save_fix(self.camera["camera_id"], fix, self.db_path)
                self._saved = fix
        db.place_waiting_records(self.camera["camera_id"], fix, SOURCE, config.GPS_MAX_AGE_S, self.db_path)
        return config.GPS_POLL_S

    def run(self, stop: threading.Event):
        while not stop.is_set():
            t0 = time.time()
            try:
                wait = self.poll()
            except Exception as exc:                            # noqa: BLE001 - a bad reading must not end GPS for the whole day
                self.state, self.message, wait = "error", f"{type(exc).__name__}: {exc}", config.GPS_POLL_S * 3
            stop.wait(max(0.5, wait - (time.time() - t0)))
