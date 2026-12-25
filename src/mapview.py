"""Map for the dashboard: where is the tiger, how far is each village. Built to be read at a glance."""
import base64
import html
import math
from datetime import datetime, timedelta
from pathlib import Path

import folium
from branca.element import MacroElement, Template

from src import google_tiles
from src.geo import haversine_km

LEVEL_COLOR = {"RED": "#ff3b30", "YELLOW": "#f2a93b", "GREEN": "#2f9e5f", None: "#2f9e5f"}
DARK = "https://server.arcgisonline.com/ArcGIS/rest/services/Canvas/World_Dark_Gray_Base/MapServer/tile/{z}/{y}/{x}"   # free, no API key
TERRAIN = "https://server.arcgisonline.com/ArcGIS/rest/services/World_Topo_Map/MapServer/tile/{z}/{y}/{x}"
STATUS_COLOR = {"online": "#2f9e5f", "offline": "#d64545", "unknown": "#8c96a0", "disabled": "#5b6670", None: "#8c96a0"}
SAT = "https://server.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer/tile/{z}/{y}/{x}"


def _when(ts):
    try:
        return datetime.fromisoformat(ts)
    except (TypeError, ValueError):
        return None


def _thumb(path, max_bytes=400_000):
    p = Path(path) if path else None
    if not p or not p.is_file() or p.stat().st_size > max_bytes or p.suffix.lower() not in (".jpg", ".jpeg", ".png"):
        return ""
    mime = "image/png" if p.suffix.lower() == ".png" else "image/jpeg"
    return f"<img src='data:{mime};base64,{base64.b64encode(p.read_bytes()).decode()}' style='width:220px;border-radius:6px'><br>"


def with_photo_locations(cameras, sightings):
    """A geotagged photo has no camera. Give each such sighting a pseudo camera at its own coordinates so the map can draw it."""
    cams, out = list(cameras), []
    for x in sightings:
        if not x.get("camera_id") and x.get("latitude") is not None and x.get("longitude") is not None:
            cid = f"photo-{x['id']}"
            cams.append({"camera_id": cid, "name": "Photo location", "latitude": x["latitude"], "longitude": x["longitude"]})
            x = {**x, "camera_id": cid}
        out.append(x)
    return cams, out


def recent_by_camera(sightings, cameras, now=None, hours=24):
    """Latest sighting per camera within `hours`, only for cameras with coordinates: [(camera, sighting)]."""
    now = now or datetime.now().astimezone()
    cams = {c["camera_id"]: c for c in cameras if c.get("latitude") is not None}
    out, seen = [], set()
    sightings = sorted(sightings, key=lambda x: x.get("timestamp") or "", reverse=True)
    for s in sightings:                                      # newest first
        c, t = cams.get(s.get("camera_id")), _when(s.get("timestamp"))
        if c and t and s["camera_id"] not in seen and now - t <= timedelta(hours=hours):
            seen.add(s["camera_id"]); out.append((c, s))
    return out


def nearest_village(cam, villages):
    vs = [(haversine_km(cam["latitude"], cam["longitude"], v["latitude"], v["longitude"]), v)
          for v in villages if v.get("latitude") is not None]
    return min(vs, key=lambda t: t[0]) if vs else (None, None)


def label_of(s):
    """What to call a sighting: the individual's ID when one is set, else the species (a tiger with no ID is UNIDENTIFIED)."""
    tid, sp = s.get("tiger_id"), s.get("species") or "Tiger"
    if tid not in (None, "", "UNKNOWN", "UNIDENTIFIED"):
        return tid
    return "UNIDENTIFIED" if sp == "Tiger" else sp


def describe(sightings, cameras, villages, now=None):
    """One plain sentence (English + Hindi) about the latest sighting, or None."""
    hot = recent_by_camera(sightings, cameras, now)
    if not hot:
        return None
    cam, s = hot[0]
    d, v = nearest_village(cam, villages)
    who = label_of(s)
    when = (s.get("timestamp") or "")[11:16]
    place = cam.get("name") or cam["camera_id"]
    if v is None:
        return f"{who} was last seen at {place} at {when}.", f"{who} को {place} पर {when} बजे देखा गया।"
    return (f"{who} was last seen at {place} at {when}, {d:.1f} km from {v['name']}.",
            f"{who} को {place} पर {when} बजे देखा गया, {v['name']} गाँव से {d:.1f} किमी दूर।")


def _label(m, ll, body_html, dy, bg="#ffffff", fg="#111111"):
    """Text label pinned under/over a point with plain CSS (Leaflet permanent tooltips drift in narrow maps)."""
    folium.Marker(ll, icon=folium.DivIcon(icon_size=(0, 0), icon_anchor=(0, 0), html=(
        f"<div style='position:absolute;left:0;top:0;transform:translate(-50%,{dy}px);white-space:nowrap;background:{bg};color:{fg};"
        f"padding:3px 8px;border-radius:6px;font:600 12px/1.3 sans-serif;box-shadow:0 1px 4px rgba(0,0,0,.5);text-align:center'>{body_html}</div>")),
        interactive=False).add_to(m)


PLACES = "https://server.arcgisonline.com/ArcGIS/rest/services/Reference/World_Boundaries_and_Places/MapServer/tile/{z}/{y}/{x}"
ROADS = "https://server.arcgisonline.com/ArcGIS/rest/services/Reference/World_Transportation/MapServer/tile/{z}/{y}/{x}"


def base_layer_names():
    """Base maps that can be chosen now; Google's come first when the operator has added an API key."""
    return [*google_tiles.available()[0], "Satellite", "Street", "Terrain", "Dark"]


def add_base_layers(m, default):
    google = google_tiles.available()[0]
    names = [*google, "Satellite", "Street", "Terrain", "Dark"]
    default = default if default in names else names[0]
    for n, url in google.items():
        folium.TileLayer(url, attr=google_tiles.ATTR, name=n, show=n == default, max_zoom=21).add_to(m)
    folium.TileLayer("OpenStreetMap", name="Street", show=default == "Street").add_to(m)
    folium.TileLayer(SAT, attr="Esri World Imagery", name="Satellite", show=default == "Satellite").add_to(m)
    folium.TileLayer(TERRAIN, attr="Esri World Topo Map", name="Terrain", show=default == "Terrain").add_to(m)
    folium.TileLayer(DARK, attr="Esri Dark Gray Canvas", name="Dark", show=default == "Dark").add_to(m)
    if default == "Satellite":                                  # photos alone carry no names: lay roads and places over them
        folium.TileLayer(ROADS, attr="Esri", name="Roads", overlay=True).add_to(m)
        folium.TileLayer(PLACES, attr="Esri", name="Place names", overlay=True).add_to(m)


def add_phones(m, phones):
    """Phone cameras at the last position their GPS reported. Blue = live now, grey = an older position (time shown)."""
    for p in phones:
        ll, name = [p["latitude"], p["longitude"]], html.escape(p.get("name") or p["camera_id"])
        when = "live now" if p["live"] else f"last seen {p['seen']:%d %b %H:%M}"
        color = "#2563eb" if p["live"] else "#6b7280"
        if p.get("accuracy_m"):
            folium.Circle(ll, radius=p["accuracy_m"], color=color, weight=1, fill=True, fill_opacity=0.12).add_to(m)
        link = f"https://www.google.com/maps/search/?api=1&query={ll[0]:.6f},{ll[1]:.6f}"
        dot = (f"<div style='width:18px;height:18px;border-radius:50%;background:{color};border:3px solid #fff;box-sizing:border-box;"
               "box-shadow:0 0 6px rgba(0,0,0,.6)'></div>")               # a 'you are here' dot; animal logos sit just above it
        folium.Marker(ll, icon=folium.DivIcon(html=dot, icon_size=(18, 18), icon_anchor=(9, 9)), tooltip=f"Phone {name}: {when}",
                      popup=folium.Popup(f"<b>{name}</b><br>{when}<br>{ll[0]:.5f}, {ll[1]:.5f}<br><a href='{link}' target='_blank' rel='noopener'>"
                                         "Open in Google Maps</a>", max_width=240)).add_to(m)
        _label(m, ll, f"{name}: {when}", 13, bg=color, fg="#ffffff")


class FitContainer(MacroElement):
    """Tells Leaflet when its box changes size (tabs, sidebar, slow page layout). Without it parts of the map stay grey."""
    _template = Template("""
        {% macro script(this, kwargs) %}
        (function(map, view) {
            new ResizeObserver(function() { map.invalidateSize({pan: false}); }).observe(map.getContainer());
        })({{ this._parent.get_name() }}, {{ this.view }});
        {% endmacro %}""")

    def __init__(self, view=0):
        super().__init__()
        self._name, self.view = "FitContainer", int(view)       # a new `view` number makes the browser apply the map's view again


def view_for(points, pad_km=0.0, width_px=420, height_px=560):
    """(center, zoom) that shows every point (plus pad_km around each). fit_bounds is unreliable inside Streamlit."""
    if not points:
        return (21.0, 79.0), 5
    pad = pad_km / 111.0
    lat0, lat1 = min(p[0] for p in points) - pad, max(p[0] for p in points) + pad
    lon0, lon1 = min(p[1] for p in points) - pad, max(p[1] for p in points) + pad
    span = max(lat1 - lat0, (lon1 - lon0) * math.cos(math.radians((lat0 + lat1) / 2)), 0.004) * 1.25
    zoom = math.log2(360 * width_px / (256 * span))
    tall = (lat1 - lat0) / math.cos(math.radians((lat0 + lat1) / 2))           # a degree of latitude is taller on a web map
    if tall > 0:
        zoom = min(zoom, math.log2(360 * max(100, height_px - 80) / (256 * tall)))        # 80 px: room for the markers themselves
    zoom = int(max(3, min(16, math.floor(zoom))))
    return ((lat0 + lat1) / 2, (lon0 + lon1) / 2), zoom


def build_map(cameras, villages, sightings, red_km=2.0, yellow_km=5.0, now=None, hours=24, show_coords=False,
              default_layer="Street", activity=False, show_villages=True,
              camera_labels=False, sighting_markers=False, phones=()):
    """activity: size a circle per camera by how many records it has."""
    now = now or datetime.now().astimezone()
    cams = [c for c in cameras if c.get("latitude") is not None]
    vills = [v for v in villages if v.get("latitude") is not None] if show_villages else []
    pts = [(c["latitude"], c["longitude"]) for c in cams] + [(v["latitude"], v["longitude"]) for v in vills]
    pts += [(p["latitude"], p["longitude"]) for p in phones]
    if sighting_markers:                               # records with their own GPS (phones have no fixed position)
        pts += [(s["latitude"], s["longitude"]) for s in sightings[:400] if s.get("latitude") is not None and s.get("longitude") is not None]
    pad = red_km if vills else 0.5
    center, zoom = view_for(pts, pad_km=pad)   # keep the 2 km ring in view; the 5 km ring may extend past the edge
    m = folium.Map(location=center, zoom_start=zoom, tiles=None, control_scale=True)
    add_base_layers(m, default_layer)

    if activity:   # one circle per camera, area grows with the number of records (like a heat-bubble layer)
        by_cam = {}
        for s_ in sightings:
            by_cam.setdefault(s_.get("camera_id"), []).append(s_)
        for c in cams:
            ss = by_cam.get(c["camera_id"], [])
            if not ss:
                continue
            kinds = {}
            for s_ in ss:
                k = s_.get("species") or "Unknown"
                kinds[k] = kinds.get(k, 0) + 1
            tip = f"{html.escape(c.get('name') or c['camera_id'])}: {len(ss)} record(s) - " + ", ".join(f"{html.escape(k)} {n}" for k, n in sorted(kinds.items(), key=lambda t: -t[1]))
            folium.CircleMarker([c["latitude"], c["longitude"]], radius=9 + 5 * math.sqrt(len(ss)), color="#d9ffe6", weight=2, fill=True,
                                fill_color="#7ee0a0", fill_opacity=0.55, tooltip=tip).add_to(m)

    for v in vills:
        ll = [v["latitude"], v["longitude"]]
        folium.Circle(ll, radius=yellow_km * 1000, color="#f2a93b", weight=2, dash_array="8", fill=True, fill_opacity=0.07).add_to(m)
        folium.Circle(ll, radius=red_km * 1000, color="#ff3b30", weight=2, fill=True, fill_opacity=0.14).add_to(m)
        folium.Marker(ll, icon=folium.Icon(color="blue", icon="home", prefix="fa"), tooltip=f"Village: {html.escape(v['name'])}").add_to(m)
        _label(m, ll, f"{html.escape(v['name'])}", 8, bg="#1b3a5c", fg="#ffffff")
    for c in cams:
        st_ = c.get("status") or "unknown"
        checked = f", checked {c['last_checked'][:16].replace('T', ' ')}" if c.get("last_checked") else ", never checked"
        folium.CircleMarker([c["latitude"], c["longitude"]], radius=6, color="#fff", weight=2, fill=True,
                            fill_color=STATUS_COLOR.get(st_, "#8c96a0"), fill_opacity=1,
                            tooltip=f"Camera: {html.escape(c.get('name') or c['camera_id'])} - {st_}{checked}").add_to(m)
        if camera_labels and not str(c["camera_id"]).startswith("photo-"):
            bg = {"online": "#6dff6d", "offline": "#ff8a80", "disabled": "#9aa4ac"}.get(st_, "#d5dbe0")
            _label(m, [c["latitude"], c["longitude"]], f"<b>{html.escape(c.get('name') or c['camera_id'])}</b><br>status={st_.upper()}", -46, bg=bg)

    for s in sightings[:200]:                                 # older sightings (7 days): small faded dots = tiger trail
        c = next((x for x in cams if x["camera_id"] == s.get("camera_id")), None)
        t = _when(s.get("timestamp"))
        if c and t and timedelta(hours=hours) < now - t <= timedelta(days=max(7, hours / 24)):
            folium.CircleMarker([c["latitude"], c["longitude"]], radius=5, color=LEVEL_COLOR.get(s.get("alert_level")),
                                fill=True, fill_opacity=0.35, weight=1,
                                tooltip=f"{s.get('tiger_id')} · {t:%d %b %H:%M}").add_to(m)

    for c, s in recent_by_camera(sightings, cameras, now, hours):    # recent animals: big paw markers
        color = LEVEL_COLOR.get(s.get("alert_level"))
        d, v = nearest_village(c, vills)
        species = s.get("species") or "Tiger"
        who = html.escape(label_of(s))
        icon = "🐅" if species == "Tiger" else "🐾"
        status_txt = {"verified": "verified", "rejected": "rejected"}.get(s.get("verification_status"), "automatic, not verified")
        coords = f"<br>Coordinates: {c['latitude']:.5f}, {c['longitude']:.5f}" if show_coords else ""
        t = _when(s["timestamp"])
        label = f"{icon} {who}<br>{t:%H:%M} · {d:.1f} km from {html.escape(v['name'])}" if v else f"{icon} {who}<br>{t:%H:%M}"
        popup = (f"{_thumb(s.get('image_path'))}<b>{who}</b><br>Camera: {html.escape(c.get('name') or c['camera_id'])}<br>"
                 f"Species: {html.escape(species)}<br>Seen: {t:%d %b %Y, %H:%M}<br>Verification: {status_txt}<br>Alert: {s.get('alert_level') or '-'}"
                 + (f"<br>{d:.1f} km from {html.escape(v['name'])}" if v else "") + coords)
        folium.CircleMarker([c["latitude"], c["longitude"]], radius=26, color=color, weight=2, fill=True, fill_color=color, fill_opacity=0.25).add_to(m)
        folium.Marker([c["latitude"], c["longitude"]], icon=folium.Icon(color="red" if s.get("alert_level") == "RED" else "orange", icon="paw", prefix="fa"),
                      popup=folium.Popup(popup, max_width=260)).add_to(m)
        _label(m, [c["latitude"], c["longitude"]], label, -78, bg="#ffffff" if s.get("alert_level") != "RED" else "#ffe3e0")
        if v:
            folium.PolyLine([[c["latitude"], c["longitude"]], [v["latitude"], v["longitude"]]], color=color, weight=3, dash_array="4 8",
                            tooltip=f"{d:.1f} km").add_to(m)

    if sighting_markers:   # every filtered sighting, clustered; popup = photo, time, species, verification
        from folium.plugins import MarkerCluster
        cam_by_id = {c["camera_id"]: c for c in cams}
        cluster = MarkerCluster(name="Sightings").add_to(m)
        for s_ in sightings[:400]:
            c = cam_by_id.get(s_.get("camera_id"))
            lat, lon = s_.get("latitude"), s_.get("longitude")
            if (lat is None or lon is None) and c:
                lat, lon = c["latitude"], c["longitude"]
            if lat is None or lon is None:
                continue
            t = _when(s_.get("timestamp"))
            species = s_.get("species") or "Unknown"
            who = html.escape(label_of(s_))
            ver = {"verified": "verified", "rejected": "rejected"}.get(s_.get("verification_status"), "automatic, not verified")
            pop = (f"{_thumb(s_.get('image_path'))}<b>{who}</b><br>Species: {html.escape(species)}<br>"
                   f"Seen: {t:%d %b %Y, %H:%M}<br>" if t else f"{_thumb(s_.get('image_path'))}<b>{who}</b><br>Species: {html.escape(species)}<br>")
            pop += f"Verification: {ver}<br>Camera: {html.escape((c or {}).get('name') or str(s_.get('camera_id') or '-'))}"
            if show_coords:
                pop += f"<br>Coordinates: {lat:.5f}, {lon:.5f}"
            color = "green" if s_.get("verification_status") == "verified" else "orange"
            folium.Marker([lat, lon], icon=folium.Icon(color=color, icon="paw", prefix="fa"), popup=folium.Popup(pop, max_width=260),
                          tooltip=f"{who} · {t:%d %b %H:%M}" if t else who).add_to(cluster)

    add_phones(m, phones)
    FitContainer().add_to(m)
    legend = ("<div style='position:fixed;bottom:24px;left:12px;z-index:9999;background:rgba(15,29,22,.92);color:#e8efea;"
              "padding:10px 14px;border-radius:10px;font:13px sans-serif;line-height:1.6'>"
              "<b>How to read this map</b><br>🐅 Big marker = animal recorded in the selected period<br>"
              "<span style='color:#ff3b30'>●</span> Red ring = within 2 km (danger) &nbsp;<span style='color:#f2a93b'>●</span> dashed = within 5 km<br>"
              "Camera: <span style='color:#2f9e5f'>●</span> online <span style='color:#d64545'>●</span> offline <span style='color:#8c96a0'>●</span> not checked &nbsp; 🏠 Village<br>small faded dots = earlier this week</div>")
    m.get_root().html.add_child(folium.Element(legend))
    folium.LayerControl(collapsed=False).add_to(m)
    return m


def to_geojson(sightings, cameras):
    """FeatureCollection of records that have a real position (sighting lat/lon, else its camera). Nothing is invented."""
    cam = {c["camera_id"]: c for c in cameras}
    feats = []
    for r in sightings:
        lat, lon = r.get("latitude"), r.get("longitude")
        c = cam.get(r.get("camera_id"))
        if (lat is None or lon is None) and c and c.get("latitude") is not None:
            lat, lon = c["latitude"], c["longitude"]
        if lat is None or lon is None:
            continue
        props = {k: r.get(k) for k in ("id", "timestamp", "species", "tiger_id", "camera_id", "confidence", "verification_status", "alert_level")}
        feats.append({"type": "Feature", "geometry": {"type": "Point", "coordinates": [lon, lat]}, "properties": props})
    return {"type": "FeatureCollection", "features": feats}
