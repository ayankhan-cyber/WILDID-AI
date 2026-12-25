"""Is it working, and if not, what is the one next thing to do? Shared by the first page, Live Stream, Live Detection and Camera Management."""
import json
import time
from urllib.request import urlopen

import streamlit as st

import config
from src import cameras, health, netcheck, phone_gps, procs, streaming, ui
from src import profile_db as db

WORD = {"done": "", "todo": "Do this next", "later": "Comes after that"}


def detector_status():
    """{camera id: live numbers} from the detection service, or None while it is off or still loading its models."""
    if not procs.service_pid("detect"):
        return None
    try:
        with urlopen(f"http://127.0.0.1:{config.LIVE_API_PORT}/api/status", timeout=.8) as r:
            return {c["camera_id"]: c for c in json.loads(r.read())["cameras"]}
    except (OSError, ValueError):
        return None


def start_button(key):
    if procs.monitor_pid():
        st.warning("The old monitor is running. Stop it on the **Live Detection** page first.")
    elif not ui.allowed("manage_cameras"):
        st.caption("An administrator or officer can start it.")
    elif st.button("Start live monitoring", type="primary", icon=":material/play_arrow:", key=f"{key}_start"):
        procs.start_service("stream")
        procs.start_service("detect", [] if ui.is_demo() else ["--real-data"])
        db.audit(ui.user(), "live_pipeline_start")
        with st.spinner("Starting. The AI models need a little time to load..."):
            for _ in range(60):
                if detector_status() is not None and streaming.server_up():
                    break
                time.sleep(1)
        st.rerun()


def find_button(key, primary=True):
    """'Find my phone': returns the address of the phone the person means ('10.0.0.5:8080'), or None."""
    slot = f"{key}_found"
    if st.button("Find my phone", icon=":material/wifi_find:", type="primary" if primary else "secondary", key=f"{key}_find",
                 help="Looks on this computer's own Wi-Fi for a phone whose camera app is running. Takes a few seconds."):
        with st.spinner("Looking for your phone on this Wi-Fi..."):
            st.session_state[slot] = netcheck.find_phones()
    found = st.session_state.get(slot)
    if found is None:
        return None
    if not found:
        nets = netcheck.wifi()
        st.warning((f"No phone with a running camera app on {netcheck.prefix(nets[0])}x. " if nets else "This computer is not on a Wi-Fi network. ")
                   + "On the phone: open IP Webcam, press **Start server**, keep the screen on. Both must be on the same Wi-Fi, without a VPN. Then try again.")
        return None
    if len(found) == 1:
        return found[0]["address"]
    pick = st.selectbox("Several phones answered. Which one?", found, index=None, key=f"{key}_which", placeholder="Choose the phone",
                        format_func=lambda f: f["address"] + (f" ({f['name']})" if f["name"] else ""))
    return pick["address"] if pick else None


def _reconnect(cam, key):
    """Gives the camera the address the phone has now."""
    address = find_button(key)
    if not address:
        return
    st.session_state.pop(f"{key}_found", None)
    url = cameras.phone_url(address)
    if url == cam.get("source"):
        st.info(f"The phone answers at {address}, which is already its address here. Video should start within a minute.")
        return
    db.set_camera_source(cam["camera_id"], url)
    db.audit(ui.user(), "camera_address", f"{cam['camera_id']} -> {address}")
    st.toast(f"Phone found at {address}. Video starts in a few seconds.", icon=":material/check_circle:")
    st.rerun()


def _next(step, key):
    if step["key"] == "camera":
        st.markdown("**Connect your phone or add a camera.** It takes about two minutes.")
        ui.page_link("views/cameras.py", "Open Camera Management", ":material/videocam:")
    elif step["key"] == "monitoring":
        st.markdown("**Start live monitoring.** It switches on the video and the animal detection together.")
        start_button(key)
    elif step["key"] == "video":
        cam = step["cameras"][0]
        d = netcheck.latest(cam["source"]) if phone_gps.base_url(cam["source"]) else None
        if d is None and phone_gps.base_url(cam["source"]):
            st.markdown("**Checking the connection to the camera...**")
        elif d is None:
            said = streaming.read_state().get("cameras", {}).get(cam["camera_id"], {}).get("message")
            st.markdown(f"**{said or 'The camera is not sending video yet.'}** It is tried again automatically.")
        elif d["code"] == "ok":
            st.markdown("**The camera answers.** Its video should start within a minute.")
        else:
            st.markdown(f"**{d['why']}** {d['fix']}")
        if ui.allowed("manage_cameras"):
            with st.container(horizontal=True, vertical_alignment="center"):
                if d and d["code"] != "ok" and phone_gps.is_phone(cam):
                    _reconnect(cam, key)
                ui.page_link("views/cameras.py", "Type the address myself", ":material/edit:", query_params={"tab": "phone"})
    elif step["key"] == "location":
        cam = step["cameras"][0]
        if phone_gps.is_phone(cam):
            d = (detector_status() or {}).get(cam["camera_id"], {})
            st.markdown(f"**Waiting for the phone's location.** {d.get('gps_message') or phone_gps.NO_GPS}")
        else:
            st.markdown("**This camera has no position yet**, so its animals cannot be shown on the map.")
            ui.page_link("views/cameras.py", "Set its position", ":material/edit_location:")


@st.fragment(run_every=4)
def tracker(key, always=False):
    """Four steps from 'camera added' to 'location known'. Hidden once everything works, unless always=True."""
    steps = health.check(db.list_cameras())
    todo = next((s for s in steps if s["state"] == "todo"), None)
    if not todo and not always:
        return
    with st.container(border=True, key=f"wid_track_{key}"):
        st.html("<ol class='wid-steps'>" + "".join(
            f"<li class='{s['state']}'><b>{s['label']}</b>{ui.html.escape(s['text'])}" + (f"<br><em>{WORD[s['state']]}</em>" if s["state"] == "todo" else "") + "</li>"
            for s in steps) + "</ol>")
        if todo:
            _next(todo, key)
