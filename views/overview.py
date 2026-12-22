import sys
from datetime import datetime, timedelta
from pathlib import Path

import pandas as pd
import streamlit as st

from src import ui
from src.intel import aware, since
from src import profile_db as db
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from views.parts import analysis_tab, map_tab

ui.page_setup()
ui.header("Overview", "Dashboard, live map and analysis in one place. Everything is computed from recorded data; nothing is simulated.")
PAL = ["#14b8a6", "#f59e0b", "#ef4444", "#8b5cf6", "#3b82f6", "#ec4899", "#84cc16", "#94a3b8"]

now = datetime.now().astimezone()
sightings = db.search_sightings(limit=100000)
cams, tigers, species = db.list_cameras(), db.list_tigers(), db.list_species(enabled_only=True)
alerts, pending = db.recent_alerts(500), db.pending_alerts()

if pending:
    st.markdown(f"<div class='wid-banner wid-red'><span class='wid-tag'>SOS</span><span>{len(pending)} alert(s) waiting for approval "
                "- open <b>Alert Center</b></span></div>", unsafe_allow_html=True)


def card(col, label, value, help_=""):
    col.markdown(f"<div class='wid-card' title='{help_}'><small>{label}</small><div class='wid-big'>{value}</div></div>", unsafe_allow_html=True)


pending_ver = [s for s in sightings if s["species"] == "Tiger" and s["verification_status"] == "unverified"
               and s["tiger_id"] not in (None, "UNKNOWN", "UNIDENTIFIED")]
row1 = st.columns(5)
card(row1[0], "Total detections", len(sightings))
card(row1[1], "Registered species", len(species))
card(row1[2], "Verified tiger profiles", sum(1 for t in tigers if t["status"] == "verified"), "Profiles an authorised reviewer marked verified")
card(row1[3], "Individual animals", len(tigers), "Every individual profile (tigers are identified by stripes; other species only when a person assigns one)")
card(row1[4], "Pending identity verification", len(pending_ver))
row2 = st.columns(5)
card(row2[0], "Cameras online", sum(1 for c in cams if c["status"] == "online"), "Only counts cameras whose connectivity was actually checked")
card(row2[1], "Cameras offline", sum(1 for c in cams if c["status"] == "offline"))
card(row2[2], "Cameras not checked", sum(1 for c in cams if c["status"] in (None, "unknown")))
card(row2[3], "Alerts (24 h)", len(since(alerts, 24, now)))
card(row2[4], "SOS awaiting approval", len(pending))

if not sightings:
    st.info("No detections recorded yet. Add a camera on **Camera Management** and start **Live Detection**.")


t_sum, t_map, t_ana, t_rep = st.tabs(["📈 Summary", "🗺️ Live map", "🔬 Analysis", "📄 Reports & export"])
with t_sum:
    wk_l, wk_r = st.columns([3, 2])
    with wk_l:
        with st.container(border=True):
            ui.section("📈", "This week")
            days = [(now - timedelta(days=i)).date() for i in range(6, -1, -1)]
            det = {d: 0 for d in days}
            for s in sightings:
                t = aware(s["timestamp"])
                if t and t.astimezone().date() in det:
                    det[t.astimezone().date()] += 1
            alr = {d: 0 for d in days}
            for a in alerts:
                t = aware(a["timestamp"])
                if t and t.astimezone().date() in alr:
                    alr[t.astimezone().date()] += 1
            wk = pd.DataFrame({"detections": list(det.values()), "alerts": list(alr.values())}, index=pd.DatetimeIndex([pd.Timestamp(d) for d in days]))
            if wk.to_numpy().sum() == 0:
                st.caption("No detections or alerts in the last 7 days.")
            else:
                st.line_chart(wk, color=["#14b8a6", "#f59e0b"])
    with wk_r:
        with st.container(border=True):
            ui.section("◔", "Species detection")
            if not sightings:
                st.caption("No detections yet.")
            else:
                cnt = pd.Series([s["species"] or "Unknown" for s in sightings]).value_counts()
                top = cnt.head(7)
                if len(cnt) > 7:
                    top["Other"] = cnt.iloc[7:].sum()
                data = pd.DataFrame({"species": top.index, "records": top.values})
                data["share"] = (data["records"] / data["records"].sum() * 100).round(0).astype(int).astype(str) + "%"
                st.vega_lite_chart(data, {"height": 200, "width": 200, "padding": {"left": 12, "right": 8, "top": 8, "bottom": 8}, "layer": [
                    {"mark": {"type": "arc", "outerRadius": 95}, "encoding": {
                        "theta": {"field": "records", "type": "quantitative", "stack": True},
                        "color": {"field": "species", "type": "nominal", "scale": {"domain": list(data["species"]), "range": PAL[:len(data)]},
                                  "legend": {"orient": "right", "labelColor": "#e6edf3", "title": None}},
                        "tooltip": [{"field": "species"}, {"field": "records"}, {"field": "share"}]}}]})

    l, r = st.columns(2)
    with l:
        with st.container(border=True):
            ui.section("⚠", "Recent threats")
            recent = alerts[:4]
            if not recent:
                st.caption("No alerts yet. When a tiger is detected near a village, the alert appears here for approval.")
            for a in recent:
                when = (aware(a["timestamp"]) or now).astimezone().strftime("%H:%M")
                lvl = a["level"] if a["level"] in ("RED", "YELLOW") else "OK"
                st.markdown(f"<div class='wid-item'><div class='t'>{when}</div><div><span class='lvl lvl-{lvl}'>{a['level']}</span><br>"
                            f"<b>{a['tiger_id'] or 'Unidentified tiger'} near {a['village']}</b><br>"
                            f"<span class='d'>{a['distance_km']:.1f} km from camera {a['camera_id'] or '-'} · {a['status']}</span></div></div>",
                            unsafe_allow_html=True)
    with r:
        with st.container(border=True):
            ui.section("🕑", "Recent sightings")
            if sightings:
                st.dataframe(pd.DataFrame(sightings[:8])[["timestamp", "species", "tiger_id", "camera_id", "verification_status"]], hide_index=True, width="stretch")
            else:
                st.caption("No sightings yet.")



with t_map:
    map_tab.render()
with t_ana:
    analysis_tab.explorer()
with t_rep:
    analysis_tab.reports_tab()
