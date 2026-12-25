"""Wildlife Map: where every animal was recorded, one logo per species. Updates by itself; no full-page refresh."""
import html
from datetime import date, datetime, time, timedelta

import streamlit as st
from streamlit_folium import st_folium

import config

from src import profile_db as db
from src import phone_gps
from src import google_tiles, ui
from src.mapview import base_layer_names
from src.phone_gps import maps_link
from src import wildlife_map as wm
from src.species_icons import icon_for, label

ui.page_setup()
ui.header("Wildlife Map", "Every recorded animal on the map, each species with its own logo. New detections appear automatically.", "map", slim=True)

HEIGHT = 640
exact_ok = ui.allowed("view_coordinates")
cams = db.list_cameras()
all_rows = db.search_sightings(limit=20000)

# ------------------------------------------------------------------ one row of controls, then the map
PERIODS = {"24 hours": 24, "7 days": 168, "30 days": 720, "All time": 0, "Dates": 0}
cam_names = {c["camera_id"]: c.get("name") or c["camera_id"] for c in cams}
since = until = None
with st.container(horizontal=True, vertical_alignment="bottom"):
    period = st.segmented_control("When", list(PERIODS), default="All time", required=True, size="large")
    layer = st.selectbox("Map style", base_layer_names(), format_func=lambda x: {"Street": "Street map", "Satellite": "Satellite + names"}.get(x, x), width=230)
    with st.popover("Filters", icon=":material/filter_list:"):
        sel_species = st.multiselect("Animals", sorted({r.get("species") or "Unknown" for r in all_rows}), format_func=label, placeholder="All animals")
        sel_cams = st.multiselect("Camera", list(cam_names), format_func=lambda c: cam_names[c], placeholder="All cameras")
        sel_ver = st.pills("Status", ["unverified", "verified", "rejected"], selection_mode="multi", help="'unverified' = AI prediction not yet confirmed by a person")
        heat = st.toggle("Heatmap", help="Shows the areas where animals are recorded most often")
        show_path = st.toggle("Phone path", disabled=not exact_ok, help="Draw where each phone camera went (its GPS), for the chosen dates")
        blur_sens = st.toggle("Blur sensitive species", value=not exact_ok, disabled=not exact_ok,
                              help="Tiger, leopard, lion, elephant, rhino, bear: show only the approximate area (use this when presenting or exporting)")
        live = st.toggle("Update automatically", value=True)
if period == "Dates":
    with st.container(horizontal=True):
        first = st.date_input("From", date.today() - timedelta(days=30), width=200)
        last = st.date_input("To", date.today(), width=200)
    since, until = first.isoformat(), datetime.combine(last, time.max).isoformat()
elif PERIODS[period]:
    since = (datetime.now().astimezone() - timedelta(hours=PERIODS[period])).isoformat()

g_layers, g_problem = google_tiles.available()
if g_problem:
    st.warning(f"Google Maps is not available, so the free map is shown. {g_problem}")
if not exact_ok:
    st.caption(":material/lock: Your role sees approximate areas only (about 10 km). Exact coordinates are for administrators and wildlife officers.")


@st.fragment(run_every=5 if live else None)
def map_view():
    rows = db.search_sightings(limit=20000)
    mappable, missing = wm.prepare(rows, cams, exact_ok, blur_sens)
    shown = wm.apply_filters(mappable, sel_species or None, sel_cams or None, sel_ver or None, since, until)
    no_loc = wm.apply_filters(missing, sel_species or None, sel_cams or None, sel_ver or None, since, until)

    if not shown:
        st.info("No detections with a location match these filters yet. When a camera detects an animal it appears here by itself. "
                "Make sure the camera has a position (Camera Management) or GPS enabled.")
    phones, no_gps = phone_gps.positions([c for c in cams if not sel_cams or c["camera_id"] in sel_cams]) if exact_ok else ([], [])
    kinds = len({r.get("species") for r in shown} - {None, "Unknown", config.UNKNOWN_LABEL})        # an unknown animal is not a species
    facts = [f"<b>{len(shown)}</b> on the map", f"<b>{kinds}</b> species"] + ([f"<b>{len(no_loc)}</b> without a location"] if no_loc else [])
    with st.container(horizontal=True, vertical_alignment="center"):
        st.html("<div class='wid-chips'>" + "".join(f"<span>{f}</span>" for f in facts) + "</div>", width="content")
        jumped = False
        for p in phones:
            if st.button(f"Show {p.get('name') or p['camera_id']} on the map" + ("" if p["live"] else f" (last seen {p['seen']:%d %b %H:%M})"),
                         icon=":material/my_location:", key=f"go_{p['camera_id']}"):
                st.session_state["map_view"], jumped = ((p["latitude"], p["longitude"]), 17), True
        show_all = st.button("Show all", icon=":material/zoom_out_map:", help="Zoom so that everything on the map is visible")
    for p in no_gps:
        st.caption(f":material/location_off: **{p.get('name') or p['camera_id']}** has not sent its location yet, so it is not on the map. "
                   "The Live Stream page shows what is missing.")
    # The browser reloads the map whenever its code differs, so the start view stays frozen until something on the map really changed.
    held = st.session_state.setdefault("wm_held", {"content": None, "filters": None, "where": None, "view": 0})
    filters = (sel_species, sel_cams, sel_ver, period, str(since)[:10] if period == "Dates" else "", str(until)[:10])
    refit = held["filters"] != filters or show_all
    tracks = wm.split_track([f for f in db.gps_track(since, until) if not sel_cams or f["camera_id"] in sel_cams]) if show_path and exact_ok else {}
    content = ([(r["id"], r.get("species"), r.get("tiger_id"), r.get("verification_status"), r["_lat"], r["_lon"]) for r in shown], layer, heat,
               {k: [len(p) for p in v] for k, v in tracks.items()}, [(p["camera_id"], p["latitude"], p["longitude"], p["live"]) for p in phones])
    if jumped or refit or held["content"] != content:
        # keep where the person was looking, unless they changed the filters or asked to go somewhere
        where = st.session_state.get("map_view") if jumped or not refit else None
        held.update(content=content, filters=filters, where=where if shown or phones else None, view=held["view"] + int(jumped or refit))
    mp = wm.build_map(shown, layer, heat, held["where"], show_coords=exact_ok, tracks=tracks, phones=phones, view=held["view"],
                      width_px=1000, height_px=HEIGHT)
    out = st_folium(mp, height=HEIGHT, use_container_width=True, key="wildlife_map",
                    returned_objects=["last_object_clicked_tooltip", "center", "zoom"])
    if out and out.get("center") and out.get("zoom") and not (jumped or refit):     # right after a jump the browser still reports the old view
        st.session_state["map_view"] = ((out["center"]["lat"], out["center"]["lng"]), out["zoom"])

    # species legend with counts
    counts = wm.species_counts(shown)
    if counts:
        st.html("<div class='wid-chips'>" + "".join(f"<span style='box-shadow:inset 0 0 0 2px {icon_for(k)[1]}'>{icon_for(k)[0]} {html.escape(k)} <b>{n}</b></span>" for k, n in counts) + "</div>")

    # clicked sighting -> detail panel
    tip = (out or {}).get("last_object_clicked_tooltip") or ""
    picked = None
    if "#" in tip:
        try:
            pid = int(tip.rsplit("#", 1)[1])
            picked = next((r for r in shown if r["id"] == pid), None)
        except ValueError:
            pass
    if picked:
        with st.container(border=True):
            st.markdown(f"#### {label(picked.get('species'))}")
            d1, d2 = st.columns([1, 2])
            from pathlib import Path
            if picked.get("image_path") and Path(picked["image_path"]).is_file():
                d1.image(picked["image_path"], width="stretch")
            ts = picked.get("timestamp") or ""
            d2.write(f"🕒 **{ts[:10]} {ts[11:19]}**  \n📷 {picked.get('camera_name') or picked.get('camera_id') or '-'}  \n"
                     f"🎯 Confidence: {float(picked['confidence']) * 100:.0f}%" if picked.get("confidence") is not None else "")
            d2.write(f"📍 {picked['_pos_source']}" + ("" if picked["_exact"] else " (approximate area)")
                     + (f": {picked['_lat']:.5f}, {picked['_lon']:.5f}" if exact_ok and picked["_exact"] else ""))
            if exact_ok and picked["_exact"]:
                d2.link_button("Open in Google Maps", maps_link(picked["_lat"], picked["_lon"]), icon=":material/near_me:")
            d2.write(f"Status: **{picked.get('verification_status') or 'unverified'}**" + (" (AI prediction, not confirmed)"
                     if (picked.get("verification_status") or "unverified") == "unverified" else ""))
            if picked.get("report_json"):
                import json
                rep = json.loads(picked["report_json"])
                with st.expander("Analysis report"):
                    st.write(f"{rep['record_history']['text']}  \nAnimals in view: {rep['animals_in_view']}  \n"
                             f"Apparent size: {rep['observations']['apparent_size']} · Light: {rep['observations']['light']}  \n"
                             f"{rep['individual_identity']}  \nModel: {rep['model']['name']} ({rep['model']['version']})")

    t1, t2 = st.tabs([":material/leaderboard: Where animals are seen most", ":material/download: Download"])
    with t1:
        loc = wm.by_location(shown, cams)
        if loc:
            st.dataframe([{"Place": p, "Detections": n, "Animals": a} for p, n, a in loc], hide_index=True, width="stretch")
        else:
            st.caption("Nothing to count yet.")
    with t2:
        if ui.allowed("export_data") and shown:
            d1, d2 = st.columns(2)
            d1.download_button("CSV", wm.to_csv(shown), "wildlife_sightings.csv", "text/csv")
            import json
            d2.download_button("GeoJSON", json.dumps(wm.to_geojson(shown)), "wildlife_sightings.geojson", "application/geo+json")
            st.caption("Exports use the same location precision as this map" + ("" if exact_ok else " (approximate)") + ".")
        else:
            st.caption("Exporting needs the export permission and at least one detection on the map.")
    if no_loc:
        with st.expander(f"{len(no_loc)} detection(s) with Location Unavailable"):
            st.caption("These have no GPS and no camera position, so they are not shown on the map. For a phone, switch on GPS in its camera app; for a fixed camera, set its location in Camera Management.")
            st.dataframe([{"Time": (r.get("timestamp") or "")[:16].replace("T", " "), "Animal": label(r.get("species")),
                           "Camera": r.get("camera_id") or "-"} for r in no_loc[:200]], hide_index=True, width="stretch")


map_view()

if ui.allowed("manage_cameras") and not g_layers:
    with st.expander("Use Google Maps (needs your own Google API key)", icon=":material/key:"):
        st.markdown("In [Google Cloud Console](https://console.cloud.google.com/) create a project, turn on billing, enable **Map Tiles API**, then create an "
                    "**API key** and restrict it to *Map Tiles API*. Google bills use above its free monthly amount, so set a daily quota there.")
        with st.form("google_key", border=False):
            k = st.text_input("Google Maps API key", type="password")
            if st.form_submit_button("Check and use Google Maps") and k.strip():
                try:
                    google_tiles.save_key(k)
                    db.audit(ui.user(), "google_maps_key_saved")
                    st.rerun()
                except ValueError as exc:
                    st.error(str(exc))
