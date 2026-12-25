"""First page: what the cameras saw, whether watching works, and the week in numbers."""
import html
import sys
from datetime import datetime, timedelta
from pathlib import Path

import pandas as pd
import streamlit as st

from src import health, ui
from src import profile_db as db
from src.intel import aware, since
from src.species_icons import label
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from views.parts import analysis_tab, connection, map_tab

ui.page_setup()
now = datetime.now().astimezone()
sightings = db.search_sightings(limit=100000)
cams, tigers, species = db.list_cameras(), db.list_tigers(), db.list_species(enabled_only=True)
alerts, pending = db.recent_alerts(500), db.pending_alerts()


@st.fragment(run_every=10)
def last_seen():
    top = (db.search_sightings(limit=1) or [None])[0]
    if top:
        st.html(f"<div class='wid-last'>{label(html.escape(top['species'] or 'Unknown'))}<span>last seen {ui.when(top['timestamp'])} at "
                f"{html.escape(top.get('camera_name') or top.get('camera_id') or 'an uploaded photo')}</span></div>")


@st.fragment(run_every=10)
def newest_photos():
    with st.container(key="wid_strip"):
        ui.film_strip(db.search_sightings(limit=40))


with ui.hero("front", front=True):
    ui.status_bar()
    st.title("Watching the wild, day and night", anchor=False)
    st.markdown("<div class='wid-sub'>Live cameras, animal detection and maps in one place. Every number here comes from your own records.</div>",
                unsafe_allow_html=True)
    last_seen()
    with st.container(horizontal=True):
        with st.container(key="wid_go_first", width="content"):
            ui.page_link("views/live_stream.py", "Watch live", ":material/live_tv:")
        ui.page_link("views/wildlife_map.py", "Open the map", ":material/map:")
        ui.page_link("views/movements.py", "Animal movements", ":material/movie:")
newest_photos()

if pending:
    st.html(f"<div class='wid-banner wid-red'><span class='wid-tag'>SOS</span><span>{len(pending)} alert(s) waiting for approval</span></div>")
    ui.page_link("views/alerts.py", "Open Alert Center", ":material/notifications_active:")
connection.tracker("home")

# ------------------------------------------------------------------ numbers
@st.fragment(run_every=15)
def numbers():
    sightings, now = db.search_sightings(limit=100000), datetime.now().astimezone()
    named = sorted({s["species"] for s in sightings if (s["species"] or "Unknown").lower() not in ("unknown", "unknown animal")},
                   key=lambda n: -sum(s["species"] == n for s in sightings))
    cams = db.list_cameras()
    video, live = health.video_cameras(cams), health.live_ids(cams)
    to_check = sum(1 for s in sightings if (s["verification_status"] or "unverified") == "unverified")
    big = [(len(sightings), "Animals recorded", f"{len(since(sightings, 168, now))} in the last 7 days"),
           (len(named), "Species seen", ", ".join(named[:3]) + (f" and {len(named) - 3} more" if len(named) > 3 else "") or "none yet"),
           (f"{len(live)} of {len(video)}" if video else 0, "Cameras live now", "sending video at this moment"),
           (to_check, "Waiting for your check", "confirm or correct what the AI saw")]
    st.html("<div class='wid-nums'>" + "".join(f"<div>{ui.number(v)}<b>{t}</b><small>{html.escape(s)}</small></div>" for v, t, s in big) + "</div>")


numbers()
identity = sum(1 for s in sightings if s["species"] == "Tiger" and s["verification_status"] == "unverified" and s["tiger_id"] not in (None, "UNKNOWN", "UNIDENTIFIED"))
count = lambda *states: sum(1 for c in cams if (c["status"] or "unknown") in states)
facts = [("Registered species", len(species)), ("Individual animals", len(tigers)), ("Verified tiger profiles", sum(1 for t in tigers if t["status"] == "verified")),
         ("Tiger identities to check", identity), ("Alerts in 24 h", len(since(alerts, 24, now))), ("SOS awaiting approval", len(pending)),
         ("Cameras at their last check", f"{count('online')} online, {count('offline')} offline, {count('unknown')} not checked")]
st.html("<dl class='wid-facts'>" + "".join(f"<div><dt>{k}</dt><dd>{v}</dd></div>" for k, v in facts) + "</dl>")

# ------------------------------------------------------------------ details
t_sum, t_map, t_ana, t_rep = st.tabs([":material/monitoring: Summary", ":material/map: Live map", ":material/query_stats: Analysis", ":material/description: Reports & export"])
with t_sum:
    wk_l, wk_r = st.columns([3, 2])
    days = [(now - timedelta(days=i)).date() for i in range(6, -1, -1)]
    per_day = {d: 0 for d in days}
    for s in sightings:
        t = aware(s["timestamp"])
        if t and t.astimezone().date() in per_day:
            per_day[t.astimezone().date()] += 1
    with wk_l, st.container(border=True, height="stretch"):
        ui.section("calendar_month", "Animals per day, this week")
        if not any(per_day.values()):
            st.caption("No animals recorded in the last 7 days.")
        else:
            busiest = max(per_day, key=per_day.get)
            ui.bars(["Today" if d == now.date() else f"{d:%a} {d.day}" for d in days], list(per_day.values()), unit="animals",
                    alt=f"Animals recorded per day this week, most on {busiest:%A} with {per_day[busiest]}")
    with wk_r, st.container(border=True, height="stretch"):
        ui.section("pets", "Which animals")
        if not sightings:
            st.caption("No detections yet.")
        else:
            cnt = pd.Series([s["species"] or "Unknown" for s in sightings]).value_counts()
            top = cnt.head(6)
            if len(cnt) > 6:
                top["Other"] = cnt.iloc[6:].sum()
            ui.bars(list(top.index), [int(v) for v in top.values], horizontal=True, alt=f"Records per species, most for {top.index[0]} with {top.iloc[0]}")

    l, r = st.columns([3, 2])
    with l, st.container(border=True, height="stretch"):
        ui.section("history", "Recent sightings")
        if sightings:
            st.dataframe(pd.DataFrame([{"Animal": label(s["species"] or "Unknown"), "When": ui.when(s["timestamp"]), "Camera": s.get("camera_name") or s["camera_id"] or "photo",
                                        "Sure": None if s.get("confidence") is None else round(s["confidence"] * 100), "Checked": s["verification_status"]} for s in sightings[:8]]),
                         hide_index=True, width="stretch", alt="The eight newest sightings", column_config={"Sure": st.column_config.NumberColumn("AI is sure", format="%d%%"), "Animal": st.column_config.TextColumn(width="medium")})
            ui.page_link("views/sightings.py", "See all sightings", ":material/arrow_forward:")
        else:
            st.caption("No sightings yet.")
    with r, st.container(border=True, height="stretch"):
        ui.section("warning", "Recent threats")
        if not alerts:
            st.caption("No alerts yet. When a tiger is detected near a village, the alert appears here for approval.")
        for a in alerts[:4]:
            lvl = a["level"] if a["level"] in ("RED", "YELLOW") else "OK"
            st.html(f"<div class='wid-item'><div class='t'>{ui.when(a['timestamp'])}</div><div><span class='lvl lvl-{lvl}'>{a['level']}</span><br>"
                    f"<b>{html.escape(a['tiger_id'] or 'Unidentified tiger')} near {html.escape(a['village'] or '-')}</b><br>"
                    f"<span class='d'>{a['distance_km']:.1f} km from camera {html.escape(a['camera_id'] or '-')}, {a['status']}</span></div></div>")

with t_map:
    map_tab.render()
with t_ana:
    analysis_tab.explorer()
with t_rep:
    analysis_tab.reports_tab()
