"""Wildlife map: where each animal was recorded, with a logo per species. Pure functions (no Streamlit) so they can be tested.

Positions come only from records: the detection's own GPS, else the camera's configured location. Records with neither are
counted as 'location unavailable' and never drawn. People without the view_coordinates right see a blurred position on a
coarse grid, never the exact point; people with the right can also choose to blur sensitive species (for presenting/exporting).
"""
import base64
import csv
import html
import io
import math
from datetime import datetime
from functools import lru_cache
from pathlib import Path

import folium
from folium.plugins import HeatMap, MarkerCluster

from src.geo import haversine_km
from src.mapview import FitContainer, add_base_layers, add_phones, view_for
from src.phone_gps import maps_link
from src.species_icons import icon_for, label, marker_html

BLUR_KM = 10.0                      # grid size used to blur a location
SENSITIVE = {"tiger", "leopard", "lion", "elephant", "rhino", "bear"}      # species whose exact spot is not shown to ordinary users


def position(rec, cams_by_id):
    """-> (lat, lon, source) or None. source: 'detection GPS' | 'camera location'."""
    lat, lon = rec.get("latitude"), rec.get("longitude")
    if lat is not None and lon is not None:
        return lat, lon, "detection GPS"
    c = cams_by_id.get(rec.get("camera_id"))
    if c and c.get("latitude") is not None and c.get("longitude") is not None:
        return c["latitude"], c["longitude"], "camera location"
    return None


def blur(lat, lon, km=BLUR_KM):
    """Snap to the centre of a km x km grid cell: many nearby points collapse to one, the exact spot is not recoverable.

    The cell width is computed from the latitude band's centre (not the point), so every point in a band shares one grid.
    """
    dlat = km / 111.0
    row = math.floor(lat / dlat)
    lat_c = (row + 0.5) * dlat
    dlon = km / (111.0 * max(0.2, math.cos(math.radians(lat_c))))
    return lat_c, (math.floor(lon / dlon) + 0.5) * dlon


def prepare(sightings, cameras, exact_allowed, blur_sensitive=False):
    """Split records into (mappable, no_location). Each mappable record gets `_lat/_lon/_exact/_pos_source`."""
    cams = {c["camera_id"]: c for c in cameras}
    mappable, missing = [], []
    for r in sightings:
        p = position(r, cams)
        if p is None:
            missing.append(r)
            continue
        lat, lon, src = p
        exact = bool(exact_allowed) and not (blur_sensitive and (r.get("species") or "").lower() in SENSITIVE)
        if not exact:
            lat, lon = blur(lat, lon)
        mappable.append({**r, "_lat": lat, "_lon": lon, "_exact": bool(exact), "_pos_source": src})
    return mappable, missing


def apply_filters(rows, species=None, camera=None, verification=None, since=None, until=None):
    out = []
    for r in rows:
        if species and (r.get("species") or "Unknown") not in species:
            continue
        if camera and r.get("camera_id") not in camera:
            continue
        if verification and (r.get("verification_status") or "unverified") not in verification:
            continue
        ts = r.get("timestamp") or ""
        if since and ts < since or until and ts > until:
            continue
        out.append(r)
    return out


@lru_cache(maxsize=512)
def _thumb_cached(path, mtime):
    from PIL import Image
    try:
        im = Image.open(path).convert("RGB")
        im.thumbnail((260, 200))
        buf = io.BytesIO()
        im.save(buf, "JPEG", quality=72)
        return "data:image/jpeg;base64," + base64.b64encode(buf.getvalue()).decode()
    except OSError:
        return ""


def thumb(path):
    p = Path(path) if path else None
    if not p or not p.is_file():
        return ""
    return _thumb_cached(str(p), p.stat().st_mtime)


def popup_html(r, show_coords):
    who = r.get("tiger_id") if r.get("tiger_id") not in (None, "", "UNKNOWN", "UNIDENTIFIED") else None
    t = r.get("timestamp") or ""
    when = f"{t[:10]} {t[11:16]}"
    ver = {"verified": "✅ verified", "rejected": "❌ rejected"}.get(r.get("verification_status"), "⏳ AI prediction, not verified")
    src = r["_pos_source"] + ("" if r["_exact"] else ", approximate area only")
    img = thumb(r.get("image_path"))
    conf = f"{float(r['confidence']) * 100:.0f}%" if r.get("confidence") is not None else "-"
    parts = [f"<img src='{img}' style='width:230px;border-radius:6px;display:block;margin-bottom:6px'>" if img else "",
             f"<div style='font:600 15px sans-serif'>{label(r.get('species'))}</div>",
             f"<div style='font:12px/1.5 sans-serif'>{'Individual: ' + html.escape(who) + '<br>' if who else ''}"
             f"🕒 {when}<br>📷 {html.escape(r.get('camera_name') or str(r.get('camera_id') or '-'))}<br>"
             f"🎯 Confidence {conf}<br>{ver}<br>📍 {html.escape(src)}"]
    if show_coords and r["_exact"]:
        parts.append(f"<br>{r['_lat']:.5f}, {r['_lon']:.5f}"
                     + (f" (±{r['gps_accuracy_m']:.0f} m)" if r.get("gps_accuracy_m") else "")
                     + f"<br><a href='{maps_link(r['_lat'], r['_lon'])}' target='_blank' rel='noopener'>Open in Google Maps</a>")
    parts.append(f"<br><span style='color:#6b7280'>Record #{r['id']}</span></div>")
    return "".join(parts)


# Several records at one place: show the logos of the animals there (up to 3 kinds, most frequent first) and how many records.
GROUP_ICON = """function(cluster) {
    var n = {}, all = cluster.getAllChildMarkers();
    all.forEach(function(k) { var h = k.options.icon.options.html; n[h] = (n[h] || 0) + 1; });
    var logos = Object.keys(n).sort(function(a, b) { return n[b] - n[a]; }).slice(0, 3), w = 40 * logos.length;
    return L.divIcon({className: 'empty', iconSize: [w, 40], iconAnchor: [w / 2, 54],
        html: "<div style='position:relative;display:flex;width:" + w + "px'>" + logos.join('') +
              "<span style='position:absolute;right:-8px;top:-8px;min-width:20px;height:20px;padding:0 4px;box-sizing:border-box;border-radius:10px;" +
              "background:#dc2626;color:#fff;font:700 12px/20px sans-serif;text-align:center'>" + all.length + "</span></div>"});
}"""


def split_track(fixes, gap_s=300, jump_km=2.0):
    """{camera_id: [[(lat, lon), ...], ...]}: a phone's path, broken where readings are missing so no line is drawn for an unseen stretch."""
    out, prev = {}, {}
    for f in fixes:
        t, cid, p = datetime.fromisoformat(f["timestamp"]), f["camera_id"], prev.get(f["camera_id"])
        parts = out.setdefault(cid, [])
        if not p or (t - p[0]).total_seconds() > gap_s or haversine_km(*p[1], f["latitude"], f["longitude"]) > jump_km:
            parts.append([])
        parts[-1].append((f["latitude"], f["longitude"]))
        prev[cid] = (t, (f["latitude"], f["longitude"]))
    return out


def build_map(rows, default_layer="Street", heat=False, center_zoom=None, show_coords=False, width_px=900, tracks=None, phones=(), view=0, height_px=560):
    """Folium map: one logo marker per record (clustered), layer switcher, optional heat layer."""
    tracks = tracks or {}
    pts = [(r["_lat"], r["_lon"]) for r in rows] + [(p["latitude"], p["longitude"]) for p in phones] or [p for parts in tracks.values() for part in parts for p in part]
    center, zoom = center_zoom or view_for(pts, pad_km=0.5, width_px=width_px, height_px=height_px)
    m = folium.Map(location=center, zoom_start=zoom, tiles=None, control_scale=True)
    add_base_layers(m, default_layer)
    for cid, parts in tracks.items():
        for part in parts:
            if len(part) > 1:
                folium.PolyLine(part, color="#2563eb", weight=4, opacity=0.75, tooltip=f"Path of phone {html.escape(str(cid))}").add_to(m)
        if parts:
            folium.CircleMarker(parts[-1][-1], radius=7, color="#fff", weight=2, fill=True, fill_color="#2563eb", fill_opacity=1,
                                tooltip=f"Last position of phone {html.escape(str(cid))}").add_to(m)
    add_phones(m, phones)
    FitContainer(view).add_to(m)
    cluster = MarkerCluster(name="Sightings", icon_create_function=GROUP_ICON).add_to(m)
    for r in rows:
        t = r.get("timestamp") or ""
        folium.Marker([r["_lat"], r["_lon"]],
                      icon=folium.DivIcon(html=marker_html(r.get("species")), icon_size=(40, 40), icon_anchor=(20, 54)),
                      popup=folium.Popup(popup_html(r, show_coords), max_width=270),
                      tooltip=f"{label(r.get('species'))} · {t[5:10]} {t[11:16]} · #{r['id']}").add_to(cluster)
    if rows:
        HeatMap([[r["_lat"], r["_lon"]] for r in rows], name="Heatmap (where animals are most often seen)", radius=28, blur=22,
                show=heat).add_to(m)
    folium.LayerControl(collapsed=True).add_to(m)
    return m


def by_location(rows, cameras):
    """[(place, count, species list)] busiest first. Place = camera name, or the grid cell for records without a camera."""
    names = {c["camera_id"]: c.get("name") or c["camera_id"] for c in cameras}
    agg = {}
    for r in rows:
        key = names.get(r.get("camera_id")) or f"{r['_lat']:.2f}, {r['_lon']:.2f}"
        a = agg.setdefault(key, {"n": 0, "sp": {}})
        a["n"] += 1
        sp = r.get("species") or "Unknown"
        a["sp"][sp] = a["sp"].get(sp, 0) + 1
    return sorted(((k, v["n"], ", ".join(f"{label(s)} {n}" for s, n in sorted(v["sp"].items(), key=lambda t: -t[1])))
                   for k, v in agg.items()), key=lambda t: -t[1])


def species_counts(rows):
    out = {}
    for r in rows:
        k = r.get("species") or "Unknown"
        out[k] = out.get(k, 0) + 1
    return sorted(out.items(), key=lambda t: -t[1])


EXPORT_FIELDS = ["detection_uid", "id", "timestamp", "species", "tiger_id", "confidence", "verification_status", "camera_id",
                 "camera_name", "latitude", "longitude", "position_source", "location_precision", "gps_status", "gps_accuracy_m"]


def _export_row(r):
    return {**{k: r.get(k) for k in EXPORT_FIELDS}, "latitude": round(r["_lat"], 6), "longitude": round(r["_lon"], 6),
            "position_source": r["_pos_source"], "location_precision": "exact" if r["_exact"] else f"blurred (~{BLUR_KM:g} km grid)"}


def to_csv(rows):
    buf = io.StringIO()
    w = csv.DictWriter(buf, fieldnames=EXPORT_FIELDS)
    w.writeheader()
    for r in rows:
        w.writerow(_export_row(r))
    return buf.getvalue()


def to_geojson(rows):
    return {"type": "FeatureCollection", "features": [
        {"type": "Feature", "geometry": {"type": "Point", "coordinates": [r["_lon"], r["_lat"]]},
         "properties": {k: v for k, v in _export_row(r).items() if k not in ("latitude", "longitude")}} for r in rows]}
