from datetime import datetime, time, timedelta

import folium
import pandas as pd
import streamlit as st
from streamlit_folium import st_folium

from src import profile_db as db
from src import reports, ui
from src.intel import aware, cumulative_richness, group_stats, site_richness
from src.mapview import SAT, view_for


BLUE, ORANGE, GREY = "#60a5fa", "#fb923c", "#94a3b8"


def explorer():
    if not ui.check("export_data", "Your role cannot view or export reports."):
        return
    cams = db.list_cameras()
    allrows = db.search_sightings(limit=100000)
    cam_name = {c["camera_id"]: c.get("name") or c["camera_id"] for c in cams}
    ids = list(cam_name)
    times = [t for t in (aware(r["timestamp"]) for r in allrows) if t]
    dur = f"{min(times):%b %Y} – {max(times):%b %Y}" if times else "no data"
    named = {r["species"] for r in allrows if (r["species"] or "Unknown") not in ("Unknown", "UNKNOWN")}
    top_l, top_r = st.columns([1, 1.6])
    with top_l.container(border=True):
        ui.section("", "Project Summary")
        for k, v in (("Species (named)", len(named)), ("Detections", len(allrows)), ("Sites", len(cams)), ("Project duration", dur)):
            st.markdown(f"<div class='wid-row'><span>{k}</span><b>{v}</b></div>", unsafe_allow_html=True)
        st.caption("Values shown: project total. Unknown animals are not counted as a species.")
    with top_r.container(border=True):
        h1, h2 = st.columns([3, 1])
        h1.markdown("### Current comparison")
        if h2.button("Clear comparison", key="clr_cmp"):
            for k in ("grp_a", "grp_b"):
                st.session_state[k] = []
            st.rerun()
        ca, cb = st.columns(2)
        ga = ca.multiselect("Group A sites", ids, key="grp_a", format_func=cam_name.get, placeholder="Choose sites")
        gb = cb.multiselect("Group B sites", [i for i in ids if i not in ga], key="grp_b", format_func=cam_name.get, placeholder="Choose sites")
        for col, label, grp, colr in ((ca, "Group A", ga, BLUE), (cb, "Group B", gb, ORANGE)):
            stt = group_stats(grp, allrows, len(cams))
            col.markdown(f"<div class='wid-card' style='border-color:{colr}'><span class='wid-dot' style='background:{colr}'></span><b>{label}</b>"
                         + "".join(f"<div class='wid-row'><span>{k}</span><b>{v}</b></div>" for k, v in
                                   (("Species", stt["species"]), ("Detections", stt["detections"]), ("Sites in group", stt["sites"]), ("% of sites", f"{stt['pct_sites']}%")))
                         + "</div>", unsafe_allow_html=True)
    view = st.radio("View", ["Richness", "Detections"], horizontal=True, label_visibility="collapsed")
    st.caption("Species richness is a simple count of the number of different species in a given area, regardless of how many individuals of each species there are."
               if view == "Richness" else "Detections is the number of recorded sightings. A busy camera is not the same as a species-rich place.")
    c_l, c_r = st.columns(2)
    with c_l.container(border=True):
        ui.section("", f"Species {view} over time")
        freq_label = st.selectbox("Timeline", ["Monthly", "Daily"], label_visibility="collapsed")
        freq = "M" if freq_label == "Monthly" else "D"
        series = {}
        for label, grp in (("Group A", ga), ("Group B", gb)):
            rows = [r for r in allrows if r.get("camera_id") in set(grp)]
            if not rows:
                continue
            if view == "Richness":
                series[label] = cumulative_richness(rows, freq)
            else:
                key = pd.Series([(aware(r["timestamp"]) or datetime.now().astimezone()).astimezone().strftime("%Y-%m" if freq == "M" else "%Y-%m-%d") for r in rows])
                series[label] = key.value_counts().sort_index()
        if series:
            df = pd.DataFrame(series).sort_index()
            df = df.ffill().fillna(0) if view == "Richness" else df.fillna(0)
            st.line_chart(df, color=[{"Group A": BLUE, "Group B": ORANGE}[c] for c in df.columns])
        else:
            st.info("Choose sites for Group A and/or Group B to compare them.")
    with c_r.container(border=True):
        ui.section("", "Sites")
        placed = [c for c in cams if c.get("latitude") is not None]
        if not placed:
            st.caption("No sites with coordinates yet.")
        elif not ui.allowed("view_coordinates"):
            st.caption("The site map shows exact positions, which your role cannot see.")
        else:
            centre, zoom = view_for([(c["latitude"], c["longitude"]) for c in placed], pad_km=1.0, width_px=520)
            m = folium.Map(location=centre, zoom_start=zoom, tiles=SAT, attr="Esri World Imagery")
            for c in placed:
                grp = "Group A" if c["camera_id"] in ga else "Group B" if c["camera_id"] in gb else "Not in comparison"
                colr = BLUE if grp == "Group A" else ORANGE if grp == "Group B" else GREY
                rich = site_richness(c["camera_id"], allrows)
                n = sum(1 for r in allrows if r.get("camera_id") == c["camera_id"])
                size = rich if view == "Richness" else n
                folium.CircleMarker([c["latitude"], c["longitude"]], radius=7 + 3 * min(size, 12) ** 0.5 * 2, color="#e6edf3", weight=2, fill=True,
                                    fill_color=colr, fill_opacity=0.85,
                                    tooltip=f"{cam_name[c['camera_id']]} · Species richness: {rich} · Detections: {n} · {grp}").add_to(m)
            m.get_root().html.add_child(folium.Element(
                "<div style='position:fixed;bottom:14px;right:14px;z-index:9999;background:rgba(8,17,31,.92);color:#e6edf3;padding:10px 14px;border-radius:10px;font:13px sans-serif;line-height:1.7'>"
                f"<b>Site type</b><br><span style='color:{BLUE}'>●</span> Group A &nbsp;<span style='color:{ORANGE}'>●</span> Group B &nbsp;<span style='color:{GREY}'>●</span> other"
                f"<br><span style='color:#9fb3c8;font-size:11px'>Circle size = species {'richness' if view == 'Richness' else 'detections'}</span></div>"))
            st_folium(m, height=380, width="stretch", returned_objects=[], key="explorer_map", center=tuple(m.location), zoom=m.options["zoom"])



def reports_tab():
    if not ui.check("export_data", "Your role cannot view or export reports."):
        return
    c1, c2 = st.columns(2)
    end = c2.date_input("To", datetime.now().date())
    start = c1.date_input("From", datetime.now().date() - timedelta(days=30))
    tz = datetime.now().astimezone().tzinfo
    s_iso = datetime.combine(start, time.min, tz).isoformat()
    e_iso = datetime.combine(end, time.max, tz).isoformat()
    summ = reports.build_summary(s_iso, e_iso)
    st.write(f"**{summ['n_sightings']}** sighting(s) in this period.")
    if not summ["n_sightings"]:
        st.info("No data in this period.")
    else:
        names = {"daily": "Detections per day", "species": "Detections by species",
                 "camera_perf": "Camera performance", "tiger_history": "Tiger history", "verification": "Verification status"}
        for key, title in names.items():
            df = summ.get(key)
            st.subheader(title)
            if df is None or df.empty:
                st.caption("No data.")
                continue
            st.dataframe(df, hide_index=True, width="stretch")
            st.download_button(f"CSV: {title}", df.to_csv(index=False), f"{key}.csv", "text/csv", key=f"dl{key}")
        try:
            st.download_button("Download PDF report", reports.to_pdf(summ), "wildid_report.pdf", "application/pdf", type="primary")
        except Exception as exc:
            st.error(f"PDF could not be generated: {exc}")

