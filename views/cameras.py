import pandas as pd
import streamlit as st

import config
from src import cameras as cam_check
from src import health, netcheck, phone_gps, procs
from src import profile_db as db
from src import ui
from views.parts import connection

ui.page_setup()
ui.header("Camera Management", "Status is shown only after a real connectivity check. Unchecked cameras are marked 'not checked'.", "trap")
cams = db.list_cameras()
ICON = {"online": "🟢 online", "offline": "🔴 offline"}         # shape and word both say it, not only the colour

TABS = [":material/videocam: Cameras", ":material/smartphone: Connect phone", ":material/edit: Add / edit"]
# no camera yet, or sent here by "Type the address myself": start with connecting the phone. Decided once, so saving does not switch the tab.
first_tab = st.session_state.setdefault("cam_first_tab", TABS[1] if not cams or st.query_params.get("tab") == "phone" else TABS[0])
t_list, t_phone, t_add = st.tabs(TABS, default=first_tab, key="cam_tabs")

with t_list:
    if not cams:
        st.info("No cameras yet. Connect your phone, or add another camera in the 'Add / edit' tab.")
    else:
        # what the video service receives right now beats the result of an older check
        sending, on = health.live_ids(cams), bool(procs.service_pid("stream"))
        video = {c["camera_id"] for c in health.video_cameras(cams)}
        state = lambda c: ("🟢 sending video now" if c["camera_id"] in sending else "🔴 no video right now" if on and c["camera_id"] in video
                           else ICON.get(c["status"], "⚪ not checked"))
        table = pd.DataFrame([{"id": c["camera_id"], "name": c["name"], "type": c.get("camera_type"), "status": state(c),
                               "last checked": (c.get("last_checked") or "never")[:16].replace("T", " "),
                               "last capture": (c.get("last_capture") or "—")[:16].replace("T", " "),
                               "source": c.get("source") or "—", "battery %": c.get("battery_pct")} for c in cams])
        st.dataframe(table, hide_index=True, width="stretch", alt="All cameras with their status")
        if ui.allowed("manage_cameras"):
            if st.button("Check all cameras now"):
                with st.spinner("Checking..."):
                    for c in cams:
                        if c.get("source"):
                            cam_check.check_camera(c)
                st.rerun()
            pick = st.selectbox("Camera", [c["camera_id"] for c in cams])
            c = next(x for x in cams if x["camera_id"] == pick)
            b1, b2 = st.columns(2)
            if b1.button("Test this camera"):
                res = cam_check.check_camera(c)
                (st.success if res["status"] == "online" else st.error)(f"{res['status']}: {res['message']}")
                if res.get("frame") is not None:
                    st.image(res["frame"][:, :, ::-1], caption="Frame received", width=420)
            sure = b2.checkbox("Yes, delete this camera permanently", key="del_cam_ok")
            if b2.button("Delete camera", disabled=not sure):
                db.delete_camera(pick); db.audit(ui.user(), "camera_delete", pick); st.rerun()
            hist = db.camera_health(pick, 20)
            if hist:
                with st.expander("Health history"):
                    st.dataframe(pd.DataFrame(hist), hide_index=True)

with t_phone:
    if ui.check("manage_cameras"):
        old = next((c for c in cams if phone_gps.is_phone(c)), None)
        a, b, c = st.columns(3)
        a.markdown("**1. Same Wi-Fi**  \nPhone and computer on the same Wi-Fi or hotspot. No VPN on either.")
        b.markdown("**2. Start the app**  \nOpen **IP Webcam** on the Android phone and press **Start server**. Keep the screen on.")
        c.markdown("**3. Find it**  \nTurn on the phone's Location, then press the button below. The position comes from the phone; there is nothing to type.")
        nets = netcheck.wifi()
        with st.container(border=True):
            found = connection.find_button("new")
            if found and st.session_state.get("new_used") != found:             # put it into the field below once and test it straight away
                st.session_state.update(phone_addr=found, new_used=found, new_test=True)
            raw = st.text_input("Phone address", key="phone_addr", placeholder=(netcheck.prefix(nets[0]) if nets else "192.168.1.") + "…:8080",
                                help="Only needed if the phone was not found: type what the app shows on the phone's screen. iPhone: paste the address of any MJPEG or RTSP camera app.")
            if nets:
                st.caption(f"This computer is on **{nets[0]['ip']}**, so the phone's address should start with **{netcheck.prefix(nets[0])}**")
            url = cam_check.phone_url(raw)
            pressed = st.button("Test connection", disabled=not url)
        if url and (pressed or st.session_state.pop("new_test", False)):
            with st.spinner("Connecting to the phone..."):
                res = cam_check.check_source(url, timeout=10)
                gps = phone_gps.first_fix(url) if res["status"] == "online" else None
                why = netcheck.diagnose(url) if res["status"] != "online" else None
            st.session_state["phone_test"] = {"url": url, "status": res["status"], "message": res["message"], "frame": res.get("frame"), "gps": gps, "why": why}
        t = st.session_state.get("phone_test")
        if t and t["url"] == url:
            if t["status"] != "online":
                w = t.get("why")
                if w and w["code"] != "ok":
                    st.error(w["fix"], title=w["why"], icon=":material/wifi_off:")
                else:
                    st.error(f"The address answers, but sends no video: {t['message']}. Is it the right app and page?", title="No video", icon=":material/videocam_off:")
            else:
                pic, form = st.columns([1.3, 1], gap="large")
                pic.image(t["frame"][:, :, ::-1], width="stretch", alt="Live picture from the phone")
                with form:
                    st.success("This is the live picture from your phone.", title="Connected", icon=":material/check_circle:")
                    gps = t.get("gps") or {"fix": None, "message": phone_gps.NO_GPS}
                    if gps["fix"]:
                        g = gps["fix"]
                        acc = f" (accurate to about {g['accuracy_m']:.0f} m)" if g["accuracy_m"] else ""
                        st.success(f"Phone location: {g['latitude']:.5f}, {g['longitude']:.5f}{acc}" if ui.allowed("view_coordinates") else f"Phone location received{acc}",
                                   icon=":material/location_on:")
                        st.link_button("Check it on Google Maps", phone_gps.maps_link(g["latitude"], g["longitude"]), icon=":material/near_me:")
                    else:
                        st.warning(f"{gps['message']} You can save now: the location is added by itself as soon as the phone sends it.", icon=":material/location_off:")
                    with st.form("phone_save"):
                        pname = st.text_input("Name of the place", (old or {}).get("name") or "", placeholder="e.g. North gate")
                        pid = st.text_input("Camera ID", (old or {}).get("camera_id") or "PHONE1", help="Keep the same ID to replace the phone's old address; its records stay.")
                        if st.form_submit_button("Save phone camera", type="primary"):
                            if not pid.strip():
                                st.error("Give the camera an ID.")
                            else:
                                # no fixed position: a phone moves, so only its own live GPS may say where it is
                                db.upsert_camera(ui.safe_id(pid), pname or pid, None, None, ui.is_demo(), t["url"], camera_type="PHONE")
                                if gps["fix"]:
                                    phone_gps.save_fix(ui.safe_id(pid), gps["fix"])
                                cam = next(c for c in db.list_cameras() if c["camera_id"] == ui.safe_id(pid))
                                cam_check.check_camera(cam, timeout=10)
                                db.audit(ui.user(), "phone_camera_added", ui.safe_id(pid))
                                for k in ("phone_test", "new_found", "new_used"):
                                    st.session_state.pop(k, None)
                                st.session_state["phone_saved"] = True
                    if st.session_state.pop("phone_saved", False):
                        st.success("Saved. Open Live Stream to watch it.")
                        ui.page_link("views/live_stream.py", "Watch live", ":material/live_tv:")

with t_add:
    if ui.check("manage_cameras"):
        with st.form("cam"):
            a, b = st.columns(2)
            cid = a.text_input("Camera ID")
            cname = b.text_input("Name")
            lat = a.number_input("Latitude", -90.0, 90.0, None, format="%.5f")
            lon = b.number_input("Longitude", -180.0, 180.0, None, format="%.5f")
            ctype = a.selectbox("Type", ["camera trap", "CCTV / IP camera", "phone camera", "webcam", "video file (simulation)", "image folder"])
            csrc = b.text_input("Live source (optional)", help="0 = webcam, rtsp:// or http:// URL, a video file, or a folder the camera saves images into")
            batt = b.number_input("Battery % (blank = 0 = unknown)", 0, 100, 0)
            if st.form_submit_button("Save camera") and cid.strip():
                if (lat is None or lon is None) and ctype != "phone camera":
                    st.error("Enter the camera's real latitude and longitude. Nothing is assumed.")
                else:
                    db.upsert_camera(ui.safe_id(cid), cname, lat, lon, ui.is_demo(), csrc.strip() or None, camera_type=ctype,
                                     battery_pct=batt or None)
                    db.audit(ui.user(), "camera_save", cid); st.rerun()
        st.caption("Camera coordinates are sensitive (poaching risk). Do not publish this database or map.")
