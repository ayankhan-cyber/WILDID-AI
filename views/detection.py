import os
import subprocess
import sys
import tempfile

import cv2
import streamlit as st
from PIL import Image

import config
from src.phone_gps import maps_link
from src import profile_db as db
from src import ui
from src import procs
from src.procs import live_running, monitor_pid, stop_monitor
from views.parts import connection

ui.page_setup()
ui.header("Live Detection", "Animals are detected from live cameras only. Photos and videos are used just as reference material for identification.", "eyes")
ui.require("run_detection")
t_live, t_ref = st.tabs([":material/sensors: Live monitoring", ":material/pets: Tiger reference photos / video"])

with t_live:
    connection.tracker("det", always=True)
    legacy, running = monitor_pid(), live_running()
    if legacy:
        st.warning(f"The old monitor (PID {legacy}) is still running. It would save every animal twice next to the new live pipeline, "
                   "so the new pipeline will not start until it is stopped.")
        if ui.allowed("manage_cameras") and st.button("Stop the old monitor"):
            stop_monitor(); db.audit(ui.user(), "legacy_monitor_stop"); st.rerun()
    elif running and ui.allowed("manage_cameras"):
        with st.container(horizontal=True, vertical_alignment="center"):
            ui.page_link("views/live_stream.py", "Watch it in Live Stream", ":material/live_tv:")
            if st.button("Stop live monitoring", icon=":material/stop_circle:"):
                procs.stop_service("detect"); procs.stop_service("stream")
                db.audit(ui.user(), "live_pipeline_stop"); st.rerun()
    sp_on = [s["common_name"] for s in db.list_species(enabled_only=True)]
    st.caption("Looking for: " + (", ".join(sp_on) or "no species enabled") + ", and animals it does not know. Every animal is saved once per sighting. "
               "What it says is a **suggestion** until a person confirms it in Individual Animals: the AI has not been tested on your own footage.")

    ui.section("history", "Latest live detections")
    feed = [s for s in db.search_sightings(limit=200) if s.get("source") == "live"][:12]
    if not feed:
        st.caption("Nothing detected live yet.")
    grid = st.grid("auto", min_column_width=220)
    for s in feed:
        with grid.cell(), st.container(border=True):
            pic = ui.close_up(s.get("image_path"))
            if pic:
                st.image(pic, width="stretch", alt=f"{s['species']} recorded {ui.when(s['timestamp'])}")
            where = ("location unavailable" if s.get("latitude") is None else "location hidden" if not ui.allowed("view_coordinates")
                     else f"[{s['latitude']:.4f}, {s['longitude']:.4f}]({maps_link(s['latitude'], s['longitude'])})")
            st.markdown(f"**{s['tiger_id'] or s['species']}**" + (f", {s['species']}" if s["tiger_id"] else "") + f"  \n{ui.when(s['timestamp'])}, {s.get('camera_name') or s['camera_id']}")
            st.caption(where)

    for name, title in (("detect", "Detection"), ("stream", "Video")):
        logf = config.LOGS_DIR / f"{name}.log"
        if logf.exists():
            with st.expander(f"{title} log (for finding problems)", icon=":material/terminal:"):
                st.code("\n".join(logf.read_text(errors="ignore").splitlines()[-25:]))

with t_ref:
    if ui.check("manage_gallery", "Your role cannot add reference photos."):
        st.markdown("Upload **photos or a short video of a tiger you already know**. They become that tiger's reference for stripe matching. "
                    "They are not saved as sightings and trigger no alerts.")
        files = st.file_uploader("Photos or video", type=["jpg", "jpeg", "png", "webp", "mp4", "avi", "mov"], accept_multiple_files=True)
        reid = ui.load_reid()
        known = [t["tiger_id"] for t in db.list_tigers()]
        choice = st.selectbox("Which tiger?", ["New tiger"] + known)
        name = st.text_input("Name / ID for the new tiger", placeholder="e.g. Raja or T-12") if choice == "New tiger" else choice
        if files and st.button("Find the tiger and save as reference", type="primary"):
            det = ui.load_detector()
            crops = []
            for f in files:
                if f.name.lower().endswith((".mp4", ".avi", ".mov")):
                    with tempfile.NamedTemporaryFile(suffix=os.path.splitext(f.name)[1], delete=False) as tmp:
                        tmp.write(f.getvalue())
                    cap = cv2.VideoCapture(tmp.name)
                    n, total = 0, int(cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
                    step = max(1, total // 12)
                    frames = []
                    while len(frames) < 12:
                        cap.set(cv2.CAP_PROP_POS_FRAMES, n)
                        ok, fr = cap.read()
                        if not ok:
                            break
                        frames.append(Image.fromarray(cv2.cvtColor(fr, cv2.COLOR_BGR2RGB)))
                        n += step
                    cap.release(); os.unlink(tmp.name)
                else:
                    frames = [Image.open(f).convert("RGB")]
                for im in frames:
                    for d in det.detect(im)[:1]:
                        x1, y1, x2, y2 = d["box"]
                        if min(x2 - x1, y2 - y1) >= config.MIN_CROP_SIDE:
                            crops.append(im.crop((x1, y1, x2, y2)))
            if not crops:
                st.error("No tiger found in these files (or too small). Nothing saved.")
            elif not name.strip():
                st.error("Give the tiger a name first.")
            else:
                from src.registry import add_reference
                tid, n = add_reference(reid, name, crops, ui.is_demo())
                db.audit(ui.user(), "tiger_reference_added", f"{tid} +{n}")
                st.success(f"{n} reference crop(s) saved for {tid}.")
                st.image(crops[:6], width=140)
