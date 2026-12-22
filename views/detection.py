import os
import subprocess
import sys
import tempfile

import cv2
import streamlit as st
from PIL import Image

import config
from src import animal_store as store
from src import profile_db as db
from src import ui
from src.intel import aware
from src.procs import monitor_pid, stop_monitor

ui.page_setup()
ui.header("Live Detection", "Animals are detected from live cameras only. Photos and videos are used just as reference material for identification.")
ui.require("run_detection")
st.info("Zero-shot detection (text-prompted) and the generic stripe model are **not validated** on your own data. Treat every identity as a "
        "candidate until a person verifies it in **Individual Animals**. Alerts still need approval by default.")
t_live, t_ref = st.tabs(["🎥 Live monitoring", "🐅 Tiger reference photos / video"])

with t_live:
    cams = db.list_cameras()
    live = [c for c in cams if c.get("source")]
    sp_on = [s["common_name"] for s in db.list_species(enabled_only=True)]
    st.write(f"**{len(live)}** camera(s) with a live source: " + (", ".join(c["camera_id"] for c in live) or "none. Add one in Camera Management (or connect your phone)."))
    st.caption("Looking for: " + (", ".join(sp_on) or "no species enabled") + " (+ unknown animals). Every animal is saved once per sighting into "
               "`data/animals/<species>/`; tigers into `data/animals/Tiger/<tiger id>/`, with camera, time and coordinates.")
    pid = monitor_pid()
    running = pid is not None
    b1, b2 = st.columns(2)
    if ui.allowed("manage_cameras"):
        if not running and b1.button("Start live detection", type="primary", disabled=not live):
            config.LOGS_DIR.mkdir(parents=True, exist_ok=True)
            log = open(config.LOGS_DIR / "monitor.log", "ab")
            subprocess.Popen([sys.executable, str(config.BASE_DIR / "scripts" / "monitor.py")] + ([] if ui.is_demo() else ["--real-data"]),
                             stdout=log, stderr=log, cwd=str(config.BASE_DIR), env=os.environ.copy())
            db.audit(ui.user(), "monitor_start"); st.rerun()
        if running and b2.button("Stop live detection"):
            stop_monitor(); db.audit(ui.user(), "monitor_stop"); st.rerun()
    st.write(f"Status: **running** (pid {pid})" if running else "Status: stopped")
    logf = config.LOGS_DIR / "monitor.log"
    if logf.exists():
        with st.expander("Monitor log (last lines)"):
            st.code("\n".join(logf.read_text(errors="ignore").splitlines()[-25:]))
    ui.section("🕑", "Latest live detections")
    feed = [s for s in db.search_sightings(limit=200) if s.get("source") == "live"][:12]
    if not feed:
        st.caption("Nothing detected live yet.")
    cols = st.columns(4)
    for i, s in enumerate(feed):
        with cols[i % 4].container(border=True):
            from pathlib import Path
            if s.get("image_path") and Path(s["image_path"]).is_file():
                st.image(s["image_path"], width="stretch")
            t = aware(s["timestamp"])
            st.markdown(f"**{s['tiger_id'] or s['species']}**" + (f" · {s['species']}" if s["tiger_id"] else ""))
            where = f"{s['latitude']:.4f}, {s['longitude']:.4f}" if (s.get("latitude") is not None and ui.allowed("view_coordinates")) else "location hidden"
            st.caption(f"{t.astimezone():%d %b %H:%M} · {s['camera_id']} · {where}")

with t_ref:
    if ui.check("manage_gallery", "Your role cannot add reference photos."):
        st.markdown("Upload **photos or a short video of a tiger you already know**. They become that tiger's reference for stripe matching. "
                    "They are not saved as sightings and trigger no alerts.")
        files = st.file_uploader("Photos or video", type=["jpg", "jpeg", "png", "webp", "mp4", "avi", "mov"], accept_multiple_files=True)
        reid = ui.load_reid()
        known = [t["tiger_id"] for t in db.list_tigers()]
        choice = st.selectbox("Which tiger?", ["➕ New tiger"] + known)
        name = st.text_input("Name / ID for the new tiger", placeholder="e.g. Raja or T-12") if choice.startswith("➕") else choice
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
