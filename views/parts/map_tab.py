import datetime as _dt
import json

import pandas as pd
import streamlit as st
from streamlit_folium import st_folium

import config
from src import cameras as cam_check
from src import phone_gps
from src import profile_db as db
from src import ui
from src.geo import haversine_km
from src.intel import aware, since
from src.mapview import base_layer_names, build_map, to_geojson, with_photo_locations



def render():
    st.markdown("""<style>
    .st-key-edit_loc button{background:#0d6efd!important;color:#fff!important;border:0!important}
    .st-key-del_loc button{background:#6c757d!important;color:#fff!important;border:0!important}
    .st-key-add_cam button{background:#198754!important;color:#fff!important;border:0!important}
    .st-key-test_cam button{background:#6c757d!important;color:#fff!important;border:0!important}
    .st-key-toggle_cam button{background:#dc3545!important;color:#fff!important;border:0!important}
    .st-key-show_data button{background:#0d6efd!important;color:#fff!important;border:0!important;font-weight:600}
    .st-key-save_cam button{background:#6c757d!important;color:#fff!important;border:0!important}
    .tm-badge{display:inline-block;color:#fff;padding:1px 9px;border-radius:4px;font-size:12px;font-weight:600}
    .tm-tag{display:inline-block;background:#dee2e620;border:1px solid #6c757d55;color:inherit;padding:1px 8px;border-radius:4px;font-size:11px;margin:0 6px}
    .tm-leg{border:1px solid #6c757d55;border-radius:6px;padding:8px 12px;line-height:1.9;font-size:14px}
    .tm-dot{display:inline-block;width:11px;height:11px;border-radius:50%;margin-right:8px}
    </style>""", unsafe_allow_html=True)

    st.markdown("## Map")
    if st.session_state.get("open_mode"):
        st.warning("Open mode: no user accounts exist, so everyone using this app is an administrator. Anyone who can open this app has full access.")

    PALETTE = ["#ef5350", "#fb8c00", "#fdb813", "#7ecb12", "#4cb050", "#26a69a", "#1fa2b8", "#2f8ff0"]
    BADGE = {"online": "#198754", "offline": "#dc3545", "disabled": "#495057", "unknown": "#6c757d"}
    MODES = ["IMAGE_VIDEO", "IMAGE", "VIDEO", "LIVE_STREAM", "PHONE", "WEBCAM", "FILE_SIMULATION"]
    PERIODS = {"Last 24 hours": 24, "Last 7 days": 168, "Last 30 days": 720, "Last year": 8760, "All records": 24 * 3650, "Custom dates": 0}
    can_edit = ui.allowed("manage_cameras")
    show_coords = ui.allowed("view_coordinates")

    cams_all, vill = db.list_cameras(), db.list_villages()
    sightings_all = db.search_sightings(limit=5000)
    cams, sightings = with_photo_locations(cams_all, sightings_all)
    all_species = sorted({s["species"] or "Unknown" for s in sightings} | {sp["common_name"] for sp in db.list_species(True)})
    real = {c["camera_id"]: c for c in cams_all}


    def badge(status):
        st_ = status or "unknown"
        label = "NOT CHECKED" if st_ == "unknown" else st_.upper()
        return f"<span class='tm-badge' style='background:{BADGE.get(st_, '#6c757d')}'>{label}</span>"


    # ------------------------------------------------------------------ dialogs
    @st.dialog("New location & camera")
    def new_dialog(lat=None, lon=None):
        with st.form("new_cam"):
            a, b = st.columns(2)
            cid, name = a.text_input("Camera ID"), b.text_input("Location name")
            la = a.number_input("Latitude", -90.0, 90.0, lat, format="%.5f")
            lo = b.number_input("Longitude", -180.0, 180.0, lon, format="%.5f")
            mode = a.selectbox("Camera mode", MODES)
            src = b.text_input("Live source (optional)")
            if st.form_submit_button("Create", type="primary"):
                if not cid.strip() or la is None or lo is None:
                    st.error("Camera ID and real coordinates are required. Nothing is assumed.")
                else:
                    db.upsert_camera(ui.safe_id(cid), name or cid, la, lo, ui.is_demo(), src.strip() or None, camera_type=mode)
                    db.audit(ui.user(), "camera_create", cid)
                    st.session_state["loc_pick"] = ui.safe_id(cid)
                    st.rerun()
        st.caption("A new camera starts as NOT CHECKED. It becomes ONLINE only after a real connectivity test.")


    @st.dialog("Edit location")
    def edit_dialog(c):
        with st.form("edit_loc"):
            name = st.text_input("Location name", c.get("name") or "")
            la = st.number_input("Latitude", -90.0, 90.0, c["latitude"], format="%.5f")
            lo = st.number_input("Longitude", -180.0, 180.0, c["longitude"], format="%.5f")
            if st.form_submit_button("Save", type="primary"):
                db.upsert_camera(c["camera_id"], name, la, lo, c.get("is_demo", 1), c.get("source"))      # keep the live source
                db.audit(ui.user(), "location_edit", c["camera_id"]); st.rerun()


    @st.dialog("Delete location")
    def delete_dialog(c):
        st.warning(f"Delete **{c.get('name') or c['camera_id']}** and its camera? Recorded sightings stay in the database. This cannot be undone.")
        if st.button("Yes, delete", type="primary"):
            db.delete_camera(c["camera_id"]); db.audit(ui.user(), "camera_delete", c["camera_id"])
            st.session_state.pop("loc_pick", None); st.rerun()


    # ------------------------------------------------------------------ filters (kept compact, like the earlier panel)
    DEFAULTS = {"f_species": [], "f_period": "Last 30 days", "f_conf": (0, 100), "f_auto": True, "f_unknown": True, "f_villages": True}


    def _clear():
        for k in list(DEFAULTS) + ["f_from", "f_to"]:
            st.session_state.pop(k, None)


    left, right = st.columns([2, 1.1], gap="medium")
    with left:
        with st.container(border=True):
            h1, h2, h3 = st.columns([5, 2, 0.6], vertical_alignment="center")
            h1.markdown("### Interactive Map")
            layer = h2.selectbox("Base map", base_layer_names(), label_visibility="collapsed", key="f_layer")
            h3.button("", key="refresh", help="Reload", icon=":material/refresh:")
            with st.expander("Filters & download"):
                with st.form("map_filters"):
                    c1, c2, c3 = st.columns(3)
                    picked = c1.multiselect("Species", all_species, key="f_species", placeholder="All species", help="Empty = every species")
                    period = c2.selectbox("Period", list(PERIODS), index=list(PERIODS).index(DEFAULTS["f_period"]), key="f_period")
                    conf = c3.slider("Detection confidence (%)", 0, 100, DEFAULTS["f_conf"], key="f_conf")
                    d1, d2 = st.columns(2)
                    d_from = d1.date_input("From (Custom dates)", value=None, key="f_from")
                    d_to = d2.date_input("To (Custom dates)", value=None, key="f_to")
                    t1, t2, t4 = st.columns(3)
                    auto = t1.toggle("Automatic results", value=True, key="f_auto", help="Include records not yet human-verified")
                    unknown = t2.toggle("Unknown animals", value=True, key="f_unknown")
                    villages_on = t4.toggle("Villages", value=True, key="f_villages")
                    b1, b2 = st.columns(2)
                    b1.form_submit_button("Apply filters", type="primary", width="stretch")
                    b2.form_submit_button("Clear filters", on_click=_clear, width="stretch")
                hours = PERIODS[period] or 24 * 3650
                base = [s for s in sightings if (s["species"] or "Unknown") in (picked or all_species)]
                if period == "Custom dates":
                    lo_d, hi_d = d_from or _dt.date.min, d_to or _dt.date.max
                    shown = [s for s in base if (t := aware(s["timestamp"])) and lo_d <= t.astimezone().date() <= hi_d]
                else:
                    shown = since(base, hours)
                shown = [s for s in shown
                         if (conf[0] <= round((s.get("confidence") or 0) * 100) <= conf[1] or (s.get("confidence") is None and conf[0] == 0))
                         if (auto or s.get("verification_status") == "verified")
                         if (unknown or (s["species"] or "Unknown") not in ("Unknown", "UNKNOWN"))]
                st.caption(f"{len(shown)} record(s) match.")
                if ui.allowed("export_data") and shown:
                    fmt = st.radio("Download", ["CSV", "GeoJSON"], horizontal=True)
                    if fmt == "CSV":
                        df = pd.DataFrame(shown)
                        if not show_coords:
                            df = df.drop(columns=[c for c in ("latitude", "longitude") if c in df.columns])
                        st.download_button("⬇ Download CSV", df.to_csv(index=False), "wildlife_filtered.csv", "text/csv")
                    elif show_coords:
                        gj = to_geojson(shown, cams)
                        st.download_button(f"⬇ Download GeoJSON ({len(gj['features'])} points)", json.dumps(gj), "wildlife_filtered.geojson", "application/geo+json")
                    else:
                        st.caption("GeoJSON contains coordinates, which your role cannot see.")

            m = build_map(cams, vill, shown, config.RED_ALERT_DISTANCE_KM, config.YELLOW_ALERT_DISTANCE_KM, hours=min(hours, 24 * 3650),
                          show_coords=show_coords, default_layer=layer, activity=True,
                          show_villages=villages_on, camera_labels=True, sighting_markers=True,
                          phones=phone_gps.positions(cams_all)[0] if show_coords else ())
            out = st_folium(m, height=760, width="stretch", returned_objects=["last_clicked"], key=f"tm_{layer}_{villages_on}",
                            center=tuple(m.location), zoom=m.options["zoom"])
            click = (out or {}).get("last_clicked")
            if click and click != st.session_state.get("_handled_click"):
                st.session_state["_handled_click"] = click
                near = min(((haversine_km(click["lat"], click["lng"], c["latitude"], c["longitude"]), c["camera_id"]) for c in cams_all
                            if c.get("latitude") is not None), default=(None, None))
                if near[0] is not None and near[0] <= 0.3:
                    st.session_state["loc_pick"] = near[1]                      # clicked an existing location: select it
                elif can_edit:
                    st.session_state["_new_at"] = (round(click["lat"], 6), round(click["lng"], 6))   # clicked an empty area: offer a new one

    # ------------------------------------------------------------------ right card: location & camera editor
    with right:
        with st.container(border=True):
            st.markdown("### Location & Camera Editor")
            ids = list(real)
            if st.session_state.get("loc_pick") not in ids:
                st.session_state.pop("loc_pick", None)
            st.caption("Select a location on the map or in the dropdown.")
            r1, r2, r3 = st.columns([6, 1.2, 1.2], vertical_alignment="center")
            pick = r1.selectbox("Location", ids, key="loc_pick", label_visibility="collapsed", placeholder="No locations yet",
                                format_func=lambda i: real[i].get("name") or i) if ids else None
            c = real.get(pick)
            if r2.button("", key="edit_loc", icon=":material/edit:", disabled=not (c and can_edit), help="Edit location"):
                edit_dialog(c)
            if r3.button("", key="del_loc", icon=":material/delete:", disabled=not (c and can_edit), help="Delete location"):
                delete_dialog(c)
            st.caption("Create a new location by clicking an empty area on the map." if can_edit else "Your role cannot create locations.")
            st.divider()

            k1, k2 = st.columns([6, 1.2], vertical_alignment="center")
            k1.markdown("**Camera**")
            if k2.button("", key="add_cam", icon=":material/videocam:", disabled=not can_edit, help="Add camera / location"):
                new_dialog()
            if c is None:
                st.info("No location selected." if ids else "No cameras yet. Click the map or press the camera button to add one.")
            else:
                status = c.get("status") or "unknown"
                q1, q2, q3 = st.columns([6, 1.2, 1.2], vertical_alignment="center")
                q1.markdown(f"{c.get('name') or pick} <span class='tm-tag'>{c.get('camera_type') or 'type not set'}</span> {badge(status)}", unsafe_allow_html=True)
                if q2.button("", key="test_cam", icon=":material/sync:", disabled=not can_edit, help="Test connectivity now"):
                    res = cam_check.check_camera(c)
                    db.audit(ui.user(), "camera_test", f"{pick}: {res['status']}")
                    st.toast(f"{res['status']}: {res['message']}"); st.rerun()
                if q3.button("", key="toggle_cam", icon=(":material/block:" if status != "disabled" else ":material/play_arrow:"), disabled=not can_edit,
                             help="Disable camera" if status != "disabled" else "Enable camera"):
                    db.record_camera_check(pick, "disabled" if status != "disabled" else "unknown",
                                           f"{'Disabled' if status != 'disabled' else 'Enabled'} by {ui.user()}")
                    db.audit(ui.user(), "camera_disable" if status != "disabled" else "camera_enable", pick); st.rerun()
                m1, m2 = st.columns(2)
                cur = c.get("camera_type") or MODES[0]
                mode = m1.selectbox("Camera mode", MODES if cur in MODES else [cur] + MODES, index=(MODES if cur in MODES else [cur] + MODES).index(cur),
                                    key=f"mode_{pick}", disabled=not can_edit)
                m2.markdown("Camera status")
                m2.markdown(badge(status), unsafe_allow_html=True)
                m2.caption(f"checked {(c.get('last_checked') or 'never')[:16].replace('T', ' ')}")
                src = st.text_input("Live source", c.get("source") or "", key=f"src_{pick}", disabled=not can_edit,
                                    help="0 = webcam, rtsp/http URL, a video file or an image folder")
                st.caption("Status changes only through the sync button (real connectivity test) or the block button (disable). It cannot be typed in.")
                if show_coords:
                    st.caption(f"GPS {c['latitude']:.5f}, {c['longitude']:.5f}" if c.get("latitude") is not None and c.get("longitude") is not None
                               else "No fixed position (a phone sends its own location; see Wildlife Map)")
                d1, d2 = st.columns(2)
                if d1.button("Discard", width="stretch", disabled=not can_edit):
                    st.session_state.pop(f"mode_{pick}", None); st.session_state.pop(f"src_{pick}", None); st.rerun()
                if d2.button("Save changes", key="save_cam", width="stretch", disabled=not can_edit):
                    db.upsert_camera(pick, c.get("name"), c["latitude"], c["longitude"], c.get("is_demo", 1), src.strip() or None, camera_type=mode)
                    db.audit(ui.user(), "camera_edit", pick); st.toast("Saved"); st.rerun()
                st.divider()
                mine = [s for s in sightings if s.get("camera_id") == pick]
                g1, g2 = st.columns([1.1, 1])
                g1.markdown("**Most recorded species**")
                g2.markdown(f"{len(mine)} record(s)" + (f", last {max(s['timestamp'] for s in mine)[:10]}" if mine else ""))
                if mine:
                    counts = pd.Series([s["species"] or "Unknown" for s in mine]).value_counts()
                    top = counts.head(7)
                    if len(counts) > 7:
                        top["Other"] = counts.iloc[7:].sum()
                    data = pd.DataFrame({"species": top.index, "records": top.values})
                    scale = {"domain": list(data["species"]), "range": PALETTE[:len(data)]}
                    pc, lc = st.columns([1, 1.15])
                    with pc:
                        st.vega_lite_chart(data, {"mark": {"type": "arc"}, "height": 170, "width": 170,
                                                  "encoding": {"theta": {"field": "records", "type": "quantitative"},
                                                               "color": {"field": "species", "type": "nominal", "scale": scale, "legend": None},
                                                               "tooltip": [{"field": "species"}, {"field": "records"}]}})
                    lc.markdown("<div class='tm-leg'>" + "".join(f"<div><span class='tm-dot' style='background:{PALETTE[i]}'></span>{n} ({v})</div>"
                                                                  for i, (n, v) in enumerate(zip(data['species'], data['records']))) + "</div>", unsafe_allow_html=True)
                else:
                    st.caption("No records at this location.")
                if st.button("Show data for location", key="show_data", width="stretch", type="primary"):
                    st.session_state["show_loc_data"] = pick
    if st.session_state.get("show_loc_data") in real:
        loc_id = st.session_state["show_loc_data"]
        st.subheader(f"Data for {real[loc_id].get('name') or loc_id}")
        rows = [s for s in sightings if s.get("camera_id") == loc_id]
        if rows:
            st.dataframe(pd.DataFrame(rows)[["timestamp", "species", "tiger_id", "confidence", "verification_status", "alert_level"]], hide_index=True, width="stretch")
        else:
            st.caption("No records at this location.")

    if st.session_state.get("_new_at") and can_edit:
        lat, lon = st.session_state.pop("_new_at")
        new_dialog(lat, lon)

