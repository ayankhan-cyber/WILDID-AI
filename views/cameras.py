import pandas as pd
import streamlit as st

import config
from src import cameras as cam_check
from src import profile_db as db
from src import ui

ui.page_setup()
ui.header("Camera Management", "Status is shown only after a real connectivity check. Unchecked cameras are marked 'not checked'.")
cams = db.list_cameras()
ICON = {"online": "🟢 online", "offline": "🔴 offline"}

t_list, t_phone, t_add = st.tabs(["Cameras", "📱 Connect phone", "Add / edit"])

with t_list:
    if not cams:
        st.info("No cameras yet. Add one in the 'Add / edit' tab.")
    else:
        table = pd.DataFrame([{"id": c["camera_id"], "name": c["name"], "type": c.get("camera_type"), "status": ICON.get(c["status"], "⚪ not checked"),
                               "last checked": (c.get("last_checked") or "never")[:16].replace("T", " "),
                               "last capture": (c.get("last_capture") or "—")[:16].replace("T", " "),
                               "source": c.get("source") or "—", "battery %": c.get("battery_pct")} for c in cams])
        st.dataframe(table, hide_index=True, width="stretch")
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
        st.markdown("""**Use your phone as a live camera (about 3 minutes)**
1. Phone and this computer must be on the **same Wi-Fi**.
2. Android: install a free app such as **IP Webcam**, open it and press **Start server**. The screen shows an address like `http://192.168.1.5:8080`.
3. Paste that address (or just the IP) below and press **Test connection**. You should see a real frame from your phone.
4. Give the camera its real position, save it, then start it on the **Live Detection** page.

iPhone: use an app that offers an MJPEG or RTSP stream and paste its URL. Mobile data will not work; both devices need the same network.""")
        raw = st.text_input("Phone address", key="phone_addr", placeholder="192.168.1.5:8080")
        url = cam_check.phone_url(raw)
        if url:
            st.caption(f"Stream address used: `{url}`")
        if st.button("Test connection", disabled=not url):
            with st.spinner("Connecting to the phone..."):
                res = cam_check.check_source(url, timeout=10)
            st.session_state["phone_test"] = {"url": url, "status": res["status"], "message": res["message"], "frame": res.get("frame")}
        t = st.session_state.get("phone_test")
        if t and t["url"] == url:
            if t["status"] == "online":
                st.success("Connected. This is a live frame from your phone:")
                st.image(t["frame"][:, :, ::-1], width=420)
            else:
                st.error(f"Could not connect: {t['message']}")
                st.markdown("Check: same Wi-Fi, the app's server is running, the address is right (try it in the phone's own browser), and the PC firewall is not blocking it.")
            if t["status"] == "online":
                with st.form("phone_save"):
                    a, b = st.columns(2)
                    pid, pname = a.text_input("Camera ID", "PHONE1"), b.text_input("Location name")
                    plat = a.number_input("Latitude", -90.0, 90.0, None, format="%.5f")
                    plon = b.number_input("Longitude", -180.0, 180.0, None, format="%.5f")
                    if st.form_submit_button("Save phone camera", type="primary"):
                        if plat is None or plon is None or not pid.strip():
                            st.error("Camera ID and the phone's real latitude and longitude are required. Nothing is assumed.")
                        else:
                            db.upsert_camera(ui.safe_id(pid), pname or pid, plat, plon, ui.is_demo(), t["url"], camera_type="PHONE")
                            cam = next(c for c in db.list_cameras() if c["camera_id"] == ui.safe_id(pid))
                            cam_check.check_camera(cam, timeout=10)
                            db.audit(ui.user(), "phone_camera_added", ui.safe_id(pid))
                            st.session_state.pop("phone_test", None)
                            st.success("Saved and checked. Open Live Detection to start watching it.")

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
                if lat is None or lon is None:
                    st.error("Enter the camera's real latitude and longitude. Nothing is assumed.")
                else:
                    db.upsert_camera(ui.safe_id(cid), cname, lat, lon, ui.is_demo(), csrc.strip() or None, camera_type=ctype,
                                     battery_pct=batt or None)
                    db.audit(ui.user(), "camera_save", cid); st.rerun()
        st.caption("Camera coordinates are sensitive (poaching risk). Do not publish this database or map.")
