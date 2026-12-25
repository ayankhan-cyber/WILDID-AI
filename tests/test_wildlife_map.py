import json

import config
from src import profile_db as db
from src import wildlife_map as wm
from src.geo import haversine_km
from src.species_icons import ICONS, icon_for, marker_html

CAMS = [{"camera_id": "C1", "name": "Gate", "latitude": 20.0, "longitude": 79.0},
        {"camera_id": "C2", "name": "No GPS cam", "latitude": None, "longitude": None}]


def rec(i, species="Deer", cam="C1", lat=None, lon=None, ts="2026-12-20T10:00:00", **kw):
    return {"id": i, "species": species, "camera_id": cam, "latitude": lat, "longitude": lon, "timestamp": ts,
            "confidence": 0.8, "verification_status": "unverified", **kw}


def test_every_default_species_has_its_own_logo():
    names = [s[0] for s in db.DEFAULT_SPECIES]
    logos = [icon_for(n)[0] for n in names]
    assert all(l != "🐾" and l != "❓" for l in logos), "a default species has no logo"
    assert len(set(logos)) == len(logos), "two species share a logo"
    assert len({icon_for(n)[1] for n in names}) == len(names), "two species share a colour"


def test_unknown_and_new_species_never_get_a_wrong_animal():
    assert icon_for(config.UNKNOWN_LABEL)[0] == "❓"
    e1, c1 = icon_for("Pangolin")
    assert e1 == "🐾" and icon_for("Pangolin") == (e1, c1) and icon_for("Quokka")[1] != c1       # paw + stable own colour
    assert icon_for("tiger") == icon_for("Tiger")
    assert "🐅" in marker_html("Tiger") and ICONS["tiger"][1] in marker_html("Tiger")


def test_position_prefers_detection_gps_then_camera_then_nothing():
    cams = {c["camera_id"]: c for c in CAMS}
    assert wm.position(rec(1, lat=19.5, lon=78.5), cams) == (19.5, 78.5, "detection GPS")
    assert wm.position(rec(2), cams) == (20.0, 79.0, "camera location")
    assert wm.position(rec(3, cam="C2"), cams) is None
    assert wm.position(rec(4, cam=None), cams) is None


def test_records_without_location_are_never_mapped():
    ok, missing = wm.prepare([rec(1), rec(2, cam="C2"), rec(3, cam=None)], CAMS, True)
    assert [r["id"] for r in ok] == [1] and [r["id"] for r in missing] == [2, 3]


def test_blur_hides_exact_point_but_stays_nearby():
    lat, lon = 21.349704, 80.113635
    b = wm.blur(lat, lon)
    assert b != (lat, lon) and haversine_km(lat, lon, *b) < wm.BLUR_KM
    assert wm.blur(*b) == b and wm.blur(b[0] + 0.01, b[1] - 0.01) == b   # spots inside one grid cell share one blurred point


def test_roles_and_sensitive_species_precision():
    rows = [rec(1, "Cat", lat=21.349704, lon=80.113635), rec(2, "Tiger", lat=21.349704, lon=80.113635)]
    viewer, _ = wm.prepare(rows, CAMS, exact_allowed=False)
    assert all(not r["_exact"] and (r["_lat"], r["_lon"]) != (21.349704, 80.113635) for r in viewer)
    officer, _ = wm.prepare(rows, CAMS, exact_allowed=True)
    assert all(r["_exact"] and r["_lat"] == 21.349704 for r in officer)
    present, _ = wm.prepare(rows, CAMS, exact_allowed=True, blur_sensitive=True)
    by = {r["species"]: r for r in present}
    assert by["Cat"]["_exact"] and not by["Tiger"]["_exact"]


def test_filters():
    rows, _ = wm.prepare([rec(1, "Deer", ts="2026-12-01T10:00:00"), rec(2, "Tiger", ts="2026-12-20T10:00:00"),
                          rec(3, "Deer", ts="2026-12-22T10:00:00", verification_status="verified")], CAMS, True)
    ids = lambda **k: [r["id"] for r in wm.apply_filters(rows, **k)]
    assert ids(species=["Deer"]) == [1, 3] and ids(verification=["verified"]) == [3]
    assert ids(since="2026-12-15T00:00:00") == [2, 3] and ids(until="2026-12-10T00:00:00") == [1] and ids(camera=["C2"]) == []


def test_map_shows_each_species_logo_clusters_and_heat():
    rows, _ = wm.prepare([rec(1, "Tiger", lat=20.0, lon=79.0), rec(2, "Elephant", lat=20.01, lon=79.01)], CAMS, True)
    html = wm.build_map(rows, heat=True, show_coords=True).get_root().render()
    for token in ("🐅", "🐘", "MarkerCluster", "heat", "#1", "#2", "Satellite", "Street"):
        assert token in html, token
    assert "20.00000, 79.00000" in html                                    # exact coordinates only for allowed roles
    blurred, _ = wm.prepare([rec(1, "Tiger", lat=20.0, lon=79.0)], CAMS, False)
    assert "20.00000, 79.00000" not in wm.build_map(blurred).get_root().render()


def test_empty_map_does_not_crash():
    assert "leaflet" in wm.build_map([]).get_root().render().lower()


def test_exports_carry_precision_and_geojson_is_lon_lat():
    rows, _ = wm.prepare([rec(1, "Tiger", lat=20.0, lon=79.0)], CAMS, False)
    csv_text = wm.to_csv(rows)
    assert "blurred" in csv_text and "20.0," not in csv_text.split("\n")[1]
    g = wm.to_geojson(rows)
    lon, lat = g["features"][0]["geometry"]["coordinates"]
    assert (lat, lon) == (rows[0]["_lat"], rows[0]["_lon"]) and json.dumps(g)


def test_by_location_counts():
    rows, _ = wm.prepare([rec(1, "Deer"), rec(2, "Deer"), rec(3, "Tiger")], CAMS, True)
    place, n, animals = wm.by_location(rows, CAMS)[0]
    assert (place, n) == ("Gate", 3) and "Deer 2" in animals


def _pixels(center, zoom, lat, lon):
    import math
    n = 256 * 2 ** zoom
    y = lambda la: (1 - math.asinh(math.tan(math.radians(la))) / math.pi) / 2 * n
    return abs((lon - center[1]) / 360 * n), abs(y(lat) - y(center[0]))


def test_every_marker_is_inside_the_first_view():
    """Points spread north-south used to end up above and below the visible map."""
    from src.mapview import build_map, view_for
    for pts in ([(21.243778, 80.1459), (21.349704, 80.113635)], [(19.8, 79.3), (19.8, 79.9)], [(8.0, 77.0), (30.0, 79.0)], [(19.8, 79.3)]):
        c, z = view_for(pts, pad_km=0.5, width_px=900, height_px=560)
        assert all(dx <= 450 and dy <= 250 for dx, dy in (_pixels(c, z, *p) for p in pts)), (pts, z)
    # overview: only sightings have a position (a phone camera has none of its own)
    s = [{"id": 1, "camera_id": "P", "species": "Cat", "timestamp": "2026-12-25T10:00:00+05:30", "latitude": 19.84, "longitude": 79.34}]
    m = build_map([{"camera_id": "P", "latitude": None, "longitude": None}], [], s, sighting_markers=True)
    assert m.location == [19.84, 79.34] and m.options["zoom"] >= 14


def test_same_content_gives_the_same_map_code():
    """The browser reloads the whole map when its code changes, so an unchanged map must produce identical code every time."""
    from datetime import datetime
    from streamlit_folium import _get_map_string, generate_js_hash
    rows = [{"id": i, "species": "Cat", "timestamp": "2026-12-25T10:00:00+05:30", "_lat": 19.8 + i / 10, "_lon": 79.3, "_exact": True,
             "_pos_source": "detection GPS"} for i in range(3)]
    phone = [{"camera_id": "P", "latitude": 19.9, "longitude": 79.3, "accuracy_m": 9, "live": True, "seen": datetime.now()}]

    def code(view=0):
        m = wm.build_map(rows, show_coords=True, phones=phone, view=view)
        m.get_root().render()
        return generate_js_hash(_get_map_string(m), "wildlife_map")          # what the browser component compares
    assert code() == code() != code(view=1)
