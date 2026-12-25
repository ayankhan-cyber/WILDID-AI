"""Live video first: the picture from the camera with its animal boxes, what was just seen beside it, and plain help when there is no signal."""
from datetime import datetime

import streamlit as st

import config
from src import health, phone_gps, procs, ui
from src import profile_db as db
from src import streaming as sm
from views.parts import connection

ui.page_setup()
ui.header("Live Stream", "Continuous video from your cameras. Photos are only saved when an animal is detected.", "eyes", slim=True)

cams = {c["camera_id"]: c for c in db.list_cameras()}
extra = list(sm.read_state().get("cameras", {})) if procs.service_pid("stream") else []       # cameras given on the command line (tests)
ids = list(dict.fromkeys([c["camera_id"] for c in health.video_cameras(cams.values())] + extra))
if not ids:
    connection.tracker("live")
    st.stop()

name = lambda i: cams.get(i, {}).get("name") or i
cam = st.segmented_control("Camera", ids, default=ids[0], required=True, format_func=name) if len(ids) > 1 else ids[0]
PLAYERS = {"fast": "Fast, with animal boxes", "steady": "Steady (a few seconds behind, no boxes)"}
OFF = {"server_up": False, "live": False, "uptime_s": 0, "viewers": 0}


def _uptime(sec):
    h, r = divmod(int(sec), 3600)
    return f"{h} h {r // 60:02d} min" if h else f"{r // 60} min {r % 60:02d} s"


@st.cache_data(ttl=15, show_spinner=False)
def _probe(camera_id):
    return sm.probe_video(camera_id)


def _readout(rows):
    st.html("<dl class='wid-read'>" + "".join(f"<div><dt>{k}</dt><dd>{v}</dd></div>" for k, v in rows) + "</dl>")


def _where():
    """(text, map link) of where the camera is right now; the text never contains coordinates for roles that may not see them."""
    c = cams.get(cam, {})
    lat, lon, note = c.get("latitude"), c.get("longitude"), "fixed position"
    if lat is None:
        fix = db.latest_gps_fix(cam)
        age = (datetime.now().astimezone() - datetime.fromisoformat(fix["timestamp"])).total_seconds() if fix else None
        if not fix or age > config.GPS_MAX_AGE_S:
            return "not received yet" if phone_gps.is_phone(c) else "not set", None
        lat, lon, note = fix["latitude"], fix["longitude"], f"{int(max(0, age))} s ago" + (f", ±{fix['accuracy_m']:.0f} m" if fix["accuracy_m"] else "")
    if not ui.allowed("view_coordinates"):
        return "known (hidden for your role)", None
    return f"{lat:.5f}, {lon:.5f}<br><small>{note}</small>", phone_gps.maps_link(lat, lon)


@st.fragment(run_every=4)
def stage():
    stat = sm.stream_status(cam) if procs.service_pid("stream") else OFF
    status = connection.detector_status()
    d = next((v for k, v in (status or {}).items() if sm.path_name(k) == sm.path_name(cam)), None)
    fast = st.session_state.get("player", "fast") == "fast"
    video, side = st.columns([3.1, 1], gap="large")
    with video, st.container(key="wid_stage"):
        if stat["live"]:
            url = (f"http://127.0.0.1:{config.LIVE_API_PORT}/player/{sm.path_name(cam)}" if d and fast else sm.webrtc_url(cam) if fast else sm.hls_url(cam))
            st.iframe(url, height=460, alt=f"Live video from {name(cam)}")
            if not d and fast:
                st.caption("Animal detection is off or still loading, so there are no boxes yet.")
        else:
            on, who = procs.service_pid("stream"), ui.html.escape(name(cam))
            st.html(f"<div class='wid-offair' role='img' aria-label='No video from {who}'><b>{'No signal' if on else 'Monitoring is off'}</b>"
                    f"<span>{f'{who} is not sending video. The picture comes back here by itself.' if on else 'Start live monitoring below to see the picture here.'}</span></div>")
    with side:
        place, link = _where()
        _readout([("Camera", ui.html.escape(name(cam))), ("Video", f"live for {_uptime(stat['uptime_s'])}" if stat["live"] else "no signal"),
                  ("Detection", f"{d['processing_fps']} pictures/s" if d and stat["live"] else "ready" if d else "starting" if procs.service_pid("detect") else "off"), ("Location", place)])
        if link:
            st.link_button("Open in Google Maps", link, icon=":material/near_me:", width="stretch")
        seen = [s for s in db.search_sightings(camera_id=cam, limit=20)]
        if seen:
            st.markdown("**Last seen here**")
            ui.film_strip(seen, 2, stack=True)


stage()
connection.tracker("live")

with st.expander("Video details and player", icon=":material/tune:"):
    st.segmented_control("Player", list(PLAYERS), default="fast", required=True, format_func=PLAYERS.get, key="player")

    @st.fragment(run_every=5)
    def details():
        stat = sm.stream_status(cam) if procs.service_pid("stream") else OFF
        info = _probe(cam) if stat["live"] else {}
        pub = sm.read_state().get("cameras", {}).get(cam, {})
        d = next((v for k, v in (connection.detector_status() or {}).items() if sm.path_name(k) == sm.path_name(cam)), {})
        with st.grid(4):
            st.metric("Picture size", f"{info['width']}×{info['height']}" if info.get("width") else "–")
            st.metric("Video pictures per second", info.get("fps") or "–")
            st.metric("People watching", stat["viewers"])
            st.metric("Reconnected", f"{pub.get('restarts', 0)} times")
            st.metric("Pictures checked per second", d.get("processing_fps", "–"))
            st.metric("Time per check", f"{d['latency_ms']} ms" if d else "–")
            st.metric("Repeat sightings merged", d.get("suppressed_duplicates", "–"))
            st.metric("Analysis errors", d.get("errors", "–"))
        st.caption("Video opens on this computer only. Phone and remote access with a login come in the security stage.")
    details()
