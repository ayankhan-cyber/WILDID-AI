"""Official Google base maps (Map Tiles API). Needs the operator's own API key; without one the free map layers are used.

The key is read from the environment variable GOOGLE_MAPS_API_KEY or from data/google_maps_key.txt (never committed). Browsers
load the tiles themselves, so the key is visible to anyone who can open the dashboard: restrict it to "Map Tiles API" in Google Cloud.
"""
import json
import os
import re
import threading
import time
from urllib.error import HTTPError
from urllib.request import Request, urlopen

import config

API = "https://tile.googleapis.com/v1"
KEY_FILE = config.DATA_DIR / "google_maps_key.txt"
LAYERS = {"Google Map": {"mapType": "roadmap"}, "Google Satellite": {"mapType": "satellite", "layerTypes": ["layerRoadmap"]}}
ATTR = "Google Maps | Map data &copy; Google"
_sessions, _failed, _lock = {}, {}, threading.Lock()


def key():
    env = os.getenv("GOOGLE_MAPS_API_KEY", "").strip()
    if env:
        return env
    try:
        return KEY_FILE.read_text(encoding="utf-8").strip()
    except OSError:
        return ""


def _create(k, layer):
    body = json.dumps({**LAYERS[layer], "language": "en-IN", "region": "IN"}).encode()
    try:
        with urlopen(Request(f"{API}/createSession?key={k}", data=body, headers={"Content-Type": "application/json"}), timeout=8) as r:
            d = json.loads(r.read())
        return d["session"], float(d["expiry"])
    except HTTPError as exc:
        try:
            why = json.loads(exc.read())["error"]["message"]
        except (ValueError, KeyError, TypeError):
            why = f"HTTP {exc.code}"
        raise ValueError(f"Google did not accept the key: {why}") from None
    except (OSError, ValueError, KeyError) as exc:
        raise ValueError(f"Could not reach Google Maps ({type(exc).__name__}). Check the internet connection.") from None


def tile_url(layer, k=None):
    """Leaflet tile address for a Google layer. Raises ValueError with a readable reason."""
    k = k or key()
    if not re.fullmatch(r"[A-Za-z0-9_-]{20,100}", k or ""):
        raise ValueError("This does not look like a Google Maps API key.")
    with _lock:
        ses, exp = _sessions.get((k, layer), ("", 0))
        if exp - time.time() < 3600:                            # sessions last about two weeks
            if time.time() - _failed.get((k, layer), (0, ""))[0] < 60:         # do not ask Google again on every page refresh
                raise ValueError(_failed[(k, layer)][1])
            try:
                ses, exp = _sessions[(k, layer)] = _create(k, layer)
            except ValueError as exc:
                _failed[(k, layer)] = (time.time(), str(exc))
                raise
    return f"{API}/2dtiles/{{z}}/{{x}}/{{y}}?session={ses}&key={k}"


def available():
    """({layer: tile url}, problem text). Empty without a key."""
    if not key():
        return {}, ""
    try:
        return {n: tile_url(n) for n in LAYERS}, ""
    except ValueError as exc:
        return {}, str(exc)


def save_key(text):
    """Store the key after Google has accepted it."""
    k = text.strip()
    _failed.clear()
    for n in LAYERS:
        tile_url(n, k)
    KEY_FILE.parent.mkdir(parents=True, exist_ok=True)
    KEY_FILE.write_text(k, encoding="utf-8")


def remove_key():
    KEY_FILE.unlink(missing_ok=True)
