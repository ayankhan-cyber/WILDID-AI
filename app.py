import hashlib
import io
import re
import sys
import tempfile
from datetime import datetime
from pathlib import Path

import streamlit as st
from streamlit.runtime.scriptrunner import get_script_run_ctx

# `python app.py` (or the IDE Run button) re-launches this file through Streamlit.
if get_script_run_ctx() is None:
    from streamlit.web import cli as stcli
    sys.argv = ["streamlit", "run", str(Path(__file__).resolve())]
    sys.exit(stcli.main())

import cv2
import numpy as np
import pandas as pd
from PIL import Image

import config
from src.profile_db import (add_village, delete_village, init_db, list_cameras, list_tigers, list_villages,
                            get_recent_sightings, recent_alerts, save_sighting, sighting_counts,
                            upsert_camera, upsert_tiger)

st.set_page_config(page_title="WildID AI", page_icon="🐅", layout="wide")
init_db()

from src.auth import password_ok, password_required
if password_required() and not st.session_state.get("authed"):
    st.title("🐅 WildID AI")
    pw = st.text_input("Password", type="password")
    if pw and password_ok(pw):
        st.session_state["authed"] = True
        st.rerun()
    elif pw:
        st.error("Wrong password")
    st.stop()


@st.cache_resource(show_spinner="Loading detector (first run downloads weights)...")
def load_detector():
    from src.detect import TigerDetector
    return TigerDetector()


@st.cache_resource(show_spinner="Loading re-ID model and gallery embeddings...")
def load_reid():
    from src.reid import TigerReidentifier
    return TigerReidentifier()


def now():
    return datetime.now().astimezone().isoformat()


def safe_id(text):
    return re.sub(r"[^A-Za-z0-9_-]", "_", text.strip())[:64]


def annotate(image, rows):
    out = cv2.cvtColor(np.array(image), cv2.COLOR_RGB2BGR)
    for det, match in rows:
        x1, y1, x2, y2 = det["box"]
        color = (30, 180, 70) if match["tiger_id"] != "UNKNOWN" else (0, 170, 255)
        cv2.rectangle(out, (x1, y1), (x2, y2), color, 3)
        cv2.putText(out, f"{match['tiger_id']} | det {det['score']:.2f}", (x1, max(24, y1 - 8)),
                    cv2.FONT_HERSHEY_SIMPLEX, 0.65, color, 2)
    return cv2.cvtColor(out, cv2.COLOR_BGR2RGB)



st.markdown("""<style>
.block-container{padding-top:1.5rem;max-width:1400px}
.wid-banner{border-radius:12px;padding:14px 20px;margin-bottom:14px;display:flex;gap:14px;align-items:center;font-weight:600}
.wid-red{background:#7a1f1a;color:#fff}.wid-yellow{background:#5a4210;color:#fff}.wid-ok{background:#10241a;color:#6fd69b;border:1px solid #1f5a38}
.wid-tag{background:#fff;color:#7a1f1a;border-radius:6px;padding:2px 10px;font-size:13px;font-weight:700}
.wid-card{background:#16211b;border:1px solid #223329;border-radius:14px;padding:14px 16px;margin-bottom:12px}
.wid-card small{color:#9db0a5}.wid-big{font-size:28px;font-weight:700;line-height:1.1}
.wid-row{display:flex;justify-content:space-between;gap:10px;padding:8px 0;border-bottom:1px solid #223329;font-size:14px}
.wid-nav{display:flex;flex-wrap:wrap;gap:8px;margin:4px 0 8px}.wid-nav a{background:#16211b;border:1px solid #2a3d32;color:#e8efea!important;text-decoration:none;padding:6px 14px;border-radius:999px;font-size:14px}.wid-nav a:hover{background:#1f3a2b}
.wid-dot{display:inline-block;width:9px;height:9px;border-radius:50%;margin-right:8px}
</style>""", unsafe_allow_html=True)

st.title("🐅 WildID AI")
st.info("Detection and visual similarity are experimental. A match is a candidate, not verified identity; "
        "uncertain results stay UNKNOWN. Expert review is required.")

with st.sidebar:
    st.header("Settings")
    det_thr = st.slider("Detector threshold", 0.05, 0.9, config.DETECT_THRESHOLD, 0.05)
    reid_thr = st.slider("Re-ID similarity threshold", 0.3, 0.99, float(config.REID_THRESHOLD), 0.01,
                         help="Uncalibrated default. Run scripts/evaluate_reid.py to choose a value.")
    reid_margin = st.slider("Re-ID margin over 2nd candidate", 0.0, 0.2, float(config.REID_MARGIN), 0.005)
    camera_ids = [c["camera_id"] for c in list_cameras()]
    camera_id = st.selectbox("Camera (for saved sightings)", [None] + camera_ids)
    save_ok = st.checkbox("Save sightings to database", value=True)
    is_demo = int(st.checkbox("Mark saved data as demo", value=config.DEMO_MODE))

# One scrolling page: every section is visible, and the links below jump straight to it.
SECTIONS = [("live-map", "🗺️ Live map"), ("image", "📷 Image"), ("video", "🎞️ Video"),
            ("sightings", "📍 Sightings & map"), ("gallery", "🖼️ Gallery"), ("live-alerts", "🚨 Live & alerts")]
st.markdown("<div class='wid-nav'>" + "".join(f"<a href='#{k}'>{t}</a>" for k, t in SECTIONS) + "</div>", unsafe_allow_html=True)
_boxes = []
for _key, _title in SECTIONS:
    st.header(_title, anchor=_key, divider="green")
    _boxes.append(st.container())
tab_map, tab_img, tab_vid, tab_log, tab_gal, tab_live = _boxes

# ---------------------------------------------------------------- Live map (home)
with tab_map:
    import html as _html
    import folium
    from streamlit_folium import st_folium

    from src.alerts import AlertManager as _AM
    from src.profile_db import pending_alerts as _pending
    _AM().expire_pending()
    n_pending = len(_pending())
    if n_pending:
        st.markdown(f"<div class='wid-banner wid-red'><span class='wid-tag'>SOS</span><span>{n_pending} alert(s) waiting for your approval "
                    "- open the <b>Live &amp; alerts</b> tab</span></div>", unsafe_allow_html=True)
    if not password_required():
        st.caption("⚠ No dashboard password is set (WILDID_PASSWORD). Anyone who can open this page can approve SOS messages.")
    all_s, cams_m, vill_m = get_recent_sightings(500), list_cameras(), list_villages()
    from src.mapview import with_photo_locations
    cams_m, all_s = with_photo_locations(cams_m, all_s)
    tigers_m = {t["tiger_id"]: t for t in list_tigers()}
    today = datetime.now().astimezone().date().isoformat()
    todays = [x for x in all_s if (x["timestamp"] or "")[:10] == today]
    cutoff = (datetime.now().astimezone() - __import__("datetime").timedelta(hours=24)).isoformat()
    hot = next((x for x in all_s if x.get("alert_level") in ("RED", "YELLOW") and (x["timestamp"] or "") >= cutoff), None)
    cls = {"RED": "wid-red", "YELLOW": "wid-yellow"}
    if hot:
        place = f" · {hot['distance_km']:.1f} km from {_html.escape(hot['nearest_village'] or 'village')}" if hot.get("distance_km") is not None else ""
        st.markdown(f"<div class='wid-banner {cls[hot['alert_level']]}'><span class='wid-tag'>{hot['alert_level']}</span>"
                    f"<span>{_html.escape(hot['tiger_id'] or 'UNIDENTIFIED')} seen at camera {_html.escape(str(hot['camera_id']))}{place}"
                    f" · {(hot['timestamp'] or '')[11:16]}</span></div>", unsafe_allow_html=True)
    else:
        st.markdown("<div class='wid-banner wid-ok'>No active alerts</div>", unsafe_allow_html=True)

    k = st.columns(4)
    for col, (label, val) in zip(k, [("Tigers registered", len(tigers_m)), ("Sightings today", len(todays)),
                                     ("Cameras live", len([c for c in cams_m if c.get("source")])),
                                     ("Alerts sent (live)", sum(1 for a in recent_alerts(500) if a["delivered"]))]):
        col.markdown(f"<div class='wid-card'><small>{label}</small><div class='wid-big'>{val}</div></div>", unsafe_allow_html=True)

    from src.mapview import build_map, describe
    mcol, rcol = st.container(), st.container()
    with mcol:
        sentence = describe(all_s, cams_m, vill_m)
        if sentence:
            st.markdown(f"<div class='wid-card' style='font-size:17px'>🐅 <b>{_html.escape(sentence[0])}</b><br>"
                        f"<span style='color:#9db0a5'>{_html.escape(sentence[1])}</span></div>", unsafe_allow_html=True)
        if not (cams_m or vill_m):
            st.info("Add cameras (Sightings & map tab) and villages (Live & alerts tab) to see them here.")
        live_map = build_map(cams_m, vill_m, all_s, config.RED_ALERT_DISTANCE_KM, config.YELLOW_ALERT_DISTANCE_KM)
        st_folium(live_map, height=720, use_container_width=True, returned_objects=[], key="live_map",
                  center=tuple(live_map.location), zoom=live_map.options["zoom"])
        st.caption("Use the layer switch (top right of the map) for Street, Satellite or Dark. Click a tiger marker for its photo and details.")
    with rcol:
        st.markdown("<div class='wid-card'><small>LATEST DETECTION</small></div>", unsafe_allow_html=True)
        last = all_s[0] if all_s else None
        if last:
            ip = last.get("image_path")
            if ip and Path(ip).exists() and Path(ip).suffix.lower() in (".jpg", ".jpeg", ".png"):
                st.image(ip, use_container_width=True)
            t = tigers_m.get(last["tiger_id"] or "", {})
            st.markdown(f"**{last['tiger_id'] or 'UNIDENTIFIED'}**  \n"
                        f"<small>{t.get('status') or 'no profile'} · camera {last['camera_id'] or '-'} · {(last['timestamp'] or '')[:16].replace('T', ' ')}</small>",
                        unsafe_allow_html=True)
        else:
            st.caption("No detections yet.")
        st.markdown("<div class='wid-card'><small>TODAY</small></div>", unsafe_allow_html=True)
        rows = "".join(
            f"<div class='wid-row'><span><span class='wid-dot' style='background:{ {'RED':'#ff5a4d','YELLOW':'#f2a93b'}.get(x['alert_level'],'#2f9e5f') }'></span>"
            f"{_html.escape(x['tiger_id'] or '?')} · {_html.escape(str(x['camera_id'] or '-'))}</span><span style='color:#9db0a5'>{(x['timestamp'] or '')[11:16]}</span></div>"
            for x in todays[:6])
        st.markdown(rows or "<small style='color:#9db0a5'>Nothing today.</small>", unsafe_allow_html=True)

# ---------------------------------------------------------------- Image
with tab_img:
    mode = st.radio("Input", ["Upload image", "Camera snapshot"], horizontal=True)
    up = (st.file_uploader("Choose an image", type=["jpg", "jpeg", "png", "webp"])
          if mode == "Upload image" else st.camera_input("Capture"))
    if up:
        try:
            data = up.getvalue()
            image = Image.open(io.BytesIO(data)).convert("RGB")
            detector = load_detector()
            detector.threshold = det_thr
            detections = detector.detect(image)
            reid = load_reid()
            reid.threshold, reid.margin = reid_thr, reid_margin
            rows = [(d, reid.identify(image.crop(tuple(d["box"])))) for d in detections]
            left, right = st.columns([3, 2])
            left.image(annotate(image, rows), caption="Detected tiger candidates", use_container_width=True)
            with right:
                if not rows:
                    st.warning("No tiger candidate detected. Nothing saved.")
                for i, (d, m) in enumerate(rows, 1):
                    st.subheader(f"Detection {i}: {m['tiger_id']}")
                    st.write(f"Detector score {d['score']:.3f} (not identity confidence)")
                    sim = f"{m['similarity']:.3f}" if m["similarity"] is not None else "n/a"
                    st.write(f"Best similarity {sim}")
                    st.caption(m["reason"])
                    if m["ranking"]:
                        st.dataframe(pd.DataFrame(m["ranking"], columns=["candidate", "score"]), hide_index=True)
                from src.exif import read_photo_meta
                from src.geo import alert_level, villages_in_range
                from src.mapview import build_map
                meta = read_photo_meta(data) if mode == "Upload image" else {"latitude": None, "longitude": None, "taken_at": None}
                cam_sel = next((c for c in list_cameras() if c["camera_id"] == camera_id and c.get("latitude") is not None), None)
                loc = None
                if cam_sel:
                    loc = (cam_sel["latitude"], cam_sel["longitude"], f"camera {cam_sel['name'] or cam_sel['camera_id']}")
                elif meta["latitude"] is not None:
                    loc = (meta["latitude"], meta["longitude"], "GPS stored inside the photo")
                elif rows:
                    st.caption("No GPS in this photo. WhatsApp and social apps remove it, so send the original file and keep the phone's "
                               "camera location tag on. Or choose a camera in the sidebar, or enter the place below.")
                    if st.checkbox("Enter the location manually", key="manual_loc"):
                        m1, m2 = st.columns(2)
                        loc = (m1.number_input("Latitude", -90.0, 90.0, 20.0, format="%.5f", key="mlat"),
                               m2.number_input("Longitude", -180.0, 180.0, 79.0, format="%.5f", key="mlon"), "entered manually")
                if loc and rows:
                    st.info(f"📍 Location {loc[0]:.5f}, {loc[1]:.5f} ({loc[2]})")
                taken = meta["taken_at"] or now()
                digest = hashlib.sha256(data).hexdigest()
                saved = st.session_state.setdefault("saved_digests", set())
                if rows and save_ok and digest not in saved and st.button("Save sighting and check alerts", type="primary"):
                    img_dir = config.OUTPUT_DIR / "images"
                    img_dir.mkdir(parents=True, exist_ok=True)
                    path = img_dir / f"{digest[:16]}.jpg"
                    image.save(path)
                    vills = list_villages()
                    pseudo = cam_sel or ({"camera_id": f"photo-{digest[:8]}", "name": "Photo location", "latitude": loc[0], "longitude": loc[1]} if loc else None)
                    near = villages_in_range(pseudo, vills, max_km=1e6)[:1] if pseudo else []
                    dist = near[0][1] if near else None
                    fresh = (datetime.now().astimezone() - datetime.fromisoformat(taken)).total_seconds() < 3600
                    made = []
                    for d, m in rows:
                        rec = {"tiger_id": m["tiger_id"], "camera_id": camera_id, "timestamp": taken, "image_path": str(path),
                               "confidence": d["score"], "similarity": m["similarity"], "source": "image", "is_demo": is_demo,
                               "latitude": loc[0] if loc else None, "longitude": loc[1] if loc else None, "distance_km": dist,
                               "nearest_village": near[0][0]["name"] if near else None, "alert_level": alert_level(dist) if near else None}
                        rec["id"] = save_sighting(rec)
                        made.append(rec)
                    saved.add(digest)
                    st.success(f"{len(made)} sighting(s) saved.")
                    if pseudo and near and made and made[0]["alert_level"] in ("RED", "YELLOW"):
                        if not fresh:
                            st.warning("This photo was taken more than an hour ago, so no alert was created.")
                        else:
                            from src.alerts import AlertManager
                            recs = AlertManager().dispatch({"tiger_id": made[0]["tiger_id"], "camera": pseudo, "timestamp": taken,
                                                            "image_path": str(path), "identity_reliable": False},
                                                           villages_in_range(pseudo, vills))
                            st.warning(f"{len(recs)} alert(s) created and waiting for approval in the 'Live & alerts' section.") if recs else \
                                st.caption("Alert skipped: the same camera/village was alerted recently.")
                    if pseudo:
                        from streamlit_folium import st_folium as _stf
                        _stf(build_map([pseudo], vills, [{"id": 0, "tiger_id": made[0]["tiger_id"], "camera_id": pseudo["camera_id"],
                                                          "timestamp": taken, "alert_level": made[0]["alert_level"], "image_path": str(path)}]),
                             height=420, use_container_width=True, returned_objects=[], key="photo_map")
        except Exception as exc:
            st.error(f"Could not process this image: {exc}")

# ---------------------------------------------------------------- Video
with tab_vid:
    vup = st.file_uploader("Upload a camera-trap video", type=["mp4", "avi", "mov", "mkv"])
    use_default = config.VIDEO_PATH.exists() and st.checkbox(f"Use {config.VIDEO_PATH.name.strip()}")
    c1, c2 = st.columns(2)
    skip = c1.number_input("Process every Nth frame", 1, 120, config.FRAME_SKIP)
    max_frames = c2.number_input("Max processed frames (0 = all)", 0, 100000, 60)
    if (vup or use_default) and st.button("Run video analysis", type="primary"):
        from src.video import process_video
        if vup:
            tmp = Path(tempfile.mkdtemp()) / safe_id(Path(vup.name).stem)
            tmp = tmp.with_suffix(Path(vup.name).suffix)
            tmp.write_bytes(vup.getvalue())
            src_path = tmp
        else:
            src_path = config.VIDEO_PATH
        detector, reid = load_detector(), load_reid()
        detector.threshold, reid.threshold, reid.margin = det_thr, reid_thr, reid_margin
        bar = st.progress(0.0, "Analysing video...")
        try:
            st.session_state["video_result"] = process_video(
                src_path, detector, reid, frame_skip=int(skip), max_frames=int(max_frames) or None,
                progress=lambda p: bar.progress(p, "Analysing video..."))
        except Exception as exc:
            st.error(f"Video analysis failed: {exc}")
        bar.empty()
    res = st.session_state.get("video_result")
    if res:
        st.write(f"{res['frames_processed']} frames processed, {len(res['tracks'])} track(s) kept "
                 f"(tracks seen < {config.TRACK_MIN_HITS} times are discarded as noise).")
        if res["annotated_video"] and Path(res["annotated_video"]).exists():
            st.caption(f"Annotated video: {res['annotated_video']}")
        for t in res["tracks"]:
            a, b = st.columns([1, 3])
            if t["best_crop"] is not None:
                a.image(t["best_crop"], use_container_width=True)
            sim = f"{t['similarity']:.3f}" if t["similarity"] is not None else "n/a"
            b.markdown(f"**Track {t['track_id']} → {t['tiger_id']}**  \nsimilarity {sim} · detector {t['detector_score']:.2f} · "
                       f"seen {t['hits']}× · {t['first_time_s']:.1f}s–{t['last_time_s']:.1f}s")
            b.caption(t["reason"])
        if res["tracks"] and save_ok and st.button("Save tracks to database"):
            for t in res["tracks"]:
                save_sighting({"tiger_id": t["tiger_id"], "camera_id": camera_id, "timestamp": res["processed_at"],
                               "image_path": Path(res["video"]).name, "confidence": t["detector_score"],
                               "similarity": t["similarity"], "source": "video", "is_demo": is_demo})
            st.success("Saved.")

# ---------------------------------------------------------------- Sightings & map
with tab_log:
    counts = sighting_counts()
    if counts:
        st.subheader("Sightings per tiger")
        st.dataframe(pd.DataFrame(counts), hide_index=True)
    sightings = get_recent_sightings(500)
    st.subheader("Recent sightings")
    if sightings:
        df = pd.DataFrame(sightings)
        st.dataframe(df, hide_index=True)
        st.download_button("Download CSV", df.to_csv(index=False), "sightings.csv", "text/csv")
    else:
        st.caption("No sightings yet.")
    st.subheader("Camera map")
    with st.expander("Add / update a camera"):
        with st.form("cam"):
            cid = st.text_input("Camera ID")
            cname = st.text_input("Name")
            lat = st.number_input("Latitude", -90.0, 90.0, 20.0, format="%.5f")
            lon = st.number_input("Longitude", -180.0, 180.0, 79.0, format="%.5f")
            csrc = st.text_input("Live source (optional)", help="0 = webcam, rtsp://..., a video file, or a folder that the camera trap saves images into")
            if st.form_submit_button("Save camera") and cid.strip():
                upsert_camera(safe_id(cid), cname, lat, lon, is_demo, csrc.strip() or None)
                st.rerun()
    cams = list_cameras()
    if cams:
        import folium
        from streamlit_folium import st_folium
        fmap = folium.Map(location=[cams[0]["latitude"], cams[0]["longitude"]], zoom_start=11)
        per_cam = {}
        for s in sightings:
            if s["camera_id"]:
                per_cam.setdefault(s["camera_id"], []).append(s)
        for c in cams:
            ss = per_cam.get(c["camera_id"], [])
            ids = sorted({s["tiger_id"] or "?" for s in ss})
            folium.Marker([c["latitude"], c["longitude"]], tooltip=c["name"] or c["camera_id"],
                          popup=f"{c['camera_id']}: {len(ss)} sightings; {', '.join(ids) or 'none'}").add_to(fmap)
        st_folium(fmap, height=420, use_container_width=True)
        st.caption("Camera coordinates are sensitive (poaching risk). Do not publish this database or map.")
    else:
        st.caption("Add a camera to see the map.")

# ---------------------------------------------------------------- Gallery
with tab_gal:
    st.write("Reference photos live in `data/gallery/<tiger-id>/`. Use **one ID per flank** "
             "(e.g. `T01_left`, `T01_right`) because stripes differ on each side. Only add expert-verified images.")
    gal_dir = config.GALLERY_DIR
    existing = sorted(d.name for d in gal_dir.iterdir() if d.is_dir()) if gal_dir.exists() else []
    if existing:
        st.dataframe(pd.DataFrame([{"tiger_id": d, "images": sum(1 for p in (gal_dir / d).iterdir() if p.is_file())}
                                   for d in existing]), hide_index=True)
    else:
        st.caption("Gallery is empty, so every result is UNKNOWN.")
    with st.form("add_ref", clear_on_submit=True):
        tid = st.text_input("Tiger ID (new or existing)")
        flank = st.selectbox("Flank in these photos", ["not specified", "left", "right"],
                             help="Stripes differ on each side, so each flank is stored as its own ID (e.g. Raja_left).")
        files = st.file_uploader("Reference images", type=["jpg", "jpeg", "png", "webp"], accept_multiple_files=True)
        verified = st.checkbox("I confirm these images are expert-verified for this ID")
        if st.form_submit_button("Add to gallery"):
            if not (tid.strip() and files and verified):
                st.error("Provide an ID, at least one image, and confirm verification.")
            else:
                tid = tid.strip() + ("" if flank == "not specified" else f"_{flank}")
                folder = gal_dir / safe_id(tid)
                folder.mkdir(parents=True, exist_ok=True)
                for f in files:
                    h = hashlib.sha256(f.getvalue()).hexdigest()[:12]
                    (folder / f"{h}{Path(f.name).suffix.lower()}").write_bytes(f.getvalue())
                upsert_tiger(safe_id(tid), is_demo=is_demo)
                load_reid().refresh()
                st.success(f"Added {len(files)} image(s) to {safe_id(tid)}; embeddings refreshed.")
                st.rerun()

# ---------------------------------------------------------------- Live & alerts
with tab_live:
    import os
    import subprocess
    import sys
    from src.alerts import AlertManager, build_message
    from src.geo import villages_in_range
    from src.registry import rename_tiger

    am = AlertManager()
    chans = ", ".join(c.name for c in am.channels) or "none configured"
    if am.live:
        st.error(f"Alerts are LIVE (channels: {chans}). Real messages are sent to villages.") if am.channels else \
            st.warning("ALERTS_LIVE=1 but no channel is configured (TELEGRAM_BOT_TOKEN / ALERT_WEBHOOK_URL).")
    else:
        st.info(f"Alerts are in DRY-RUN: they are logged and shown below but nothing is sent. Channels available: {chans}. "
                "To send for real, set ALERTS_LIVE=1 plus TELEGRAM_BOT_TOKEN (and a chat id per village) or ALERT_WEBHOOK_URL, then restart.")

    st.subheader("1. Villages to warn")
    vill = list_villages()
    if vill:
        st.dataframe(pd.DataFrame(vill)[["village_id", "name", "latitude", "longitude", "contact"]], hide_index=True)
        rm = st.selectbox("Remove village", [None] + [v["village_id"] for v in vill],
                          format_func=lambda i: "-" if i is None else next(v["name"] for v in vill if v["village_id"] == i))
        if rm is not None and st.button("Remove"):
            delete_village(rm); st.rerun()
    with st.form("village", clear_on_submit=True):
        c1, c2, c3, c4 = st.columns(4)
        vname = c1.text_input("Village name")
        vlat = c2.number_input("Latitude", -90.0, 90.0, 20.0, format="%.5f")
        vlon = c3.number_input("Longitude", -180.0, 180.0, 79.0, format="%.5f")
        vcontact = c4.text_input("Contacts", help="Comma separated: Telegram chat ids and phone numbers like +919876543210 (SMS + Hindi voice call on RED via Twilio)")
        if st.form_submit_button("Add village") and vname.strip():
            add_village(vname.strip(), vlat, vlon, vcontact.strip() or None, is_demo); st.rerun()
    st.caption(f"RED alert within {config.RED_ALERT_DISTANCE_KM} km of a camera, YELLOW within {config.YELLOW_ALERT_DISTANCE_KM} km "
               "(edit in config.py). Cameras (with location and live source) are added in the 'Sightings & map' tab.")

    st.subheader("2. Live monitoring")
    cams_live = [c for c in list_cameras() if c.get("source")]
    st.write(f"{len(cams_live)} camera(s) with a live source: " + (", ".join(c["camera_id"] for c in cams_live) or "none"))
    from src.procs import monitor_pid, stop_monitor
    pid = monitor_pid()
    running = pid is not None
    b1, b2 = st.columns(2)
    if not running and b1.button("Start monitoring", type="primary", disabled=not cams_live):
        config.LOGS_DIR.mkdir(parents=True, exist_ok=True)
        log = open(config.LOGS_DIR / "monitor.log", "ab")
        subprocess.Popen([sys.executable, str(ROOT / "scripts" / "monitor.py")] + ([] if is_demo else ["--real-data"]),
                         stdout=log, stderr=log, cwd=str(ROOT), env=os.environ.copy())
        st.rerun()
    if running and b2.button("Stop monitoring"):
        stop_monitor(); st.rerun()
    st.write(f"Status: **running** (pid {pid})" if running else "Status: stopped")
    logf = config.LOGS_DIR / "monitor.log"
    if logf.exists():
        with st.expander("Monitor log (last lines)"):
            st.code("\n".join(logf.read_text(errors="ignore").splitlines()[-25:]))

    st.subheader("3. Tigers and names")
    tigers = list_tigers()
    if tigers:
        st.dataframe(pd.DataFrame(tigers)[["tiger_id", "name", "status", "first_seen"]], hide_index=True)
        with st.form("rename"):
            old = st.selectbox("Tiger", [t["tiger_id"] for t in tigers])
            new = st.text_input("New name / ID (e.g. Raja, T-12)")
            if st.form_submit_button("Rename") and new.strip():
                try:
                    rename_tiger(load_reid(), old, new); st.rerun()
                except Exception as exc:
                    st.error(str(exc))
        if len(tigers) > 1:
            with st.form("merge"):
                st.write("Same tiger under two IDs? Merge them.")
                m1, m2 = st.columns(2)
                src_t = m1.selectbox("Merge this ID ...", [t["tiger_id"] for t in tigers], key="merge_src")
                dst_t = m2.selectbox("... into this one", [t["tiger_id"] for t in tigers], key="merge_dst")
                if st.form_submit_button("Merge"):
                    from src.registry import merge_tigers
                    try:
                        merge_tigers(load_reid(), src_t, dst_t); st.rerun()
                    except Exception as exc:
                        st.error(str(exc))
        st.caption("New tigers get an automatic ID (TGR-001...) with status auto-unverified. Rename them once experts confirm.")
    else:
        st.caption("No tigers registered yet. They appear automatically when the monitor sees a new tiger.")

    st.subheader("4. SOS approvals and alerts")
    from src.profile_db import pending_alerts
    pend = pending_alerts()
    if config.ALERT_REQUIRE_APPROVAL:
        st.caption("Approval is ON: no SOS leaves the system until a person presses Approve & send.")
    if pend:
        st.warning(f"{len(pend)} alert(s) waiting for your decision")
    for a in pend:
        with st.container(border=True):
            st.markdown(f"**{a['level']}** · {a['tiger_id']} · {a['village']} · {a['distance_km']:.1f} km · {a['timestamp'][:16].replace('T', ' ')}")
            if a.get("image_path") and Path(a["image_path"]).exists():
                st.image(a["image_path"], width=320)
            st.code(a["message"])
            b1, b2 = st.columns(2)
            if b1.button("Approve & send", key=f"ap{a['id']}", type="primary"):
                try:
                    res = am.approve(a["id"])
                    st.session_state["alert_note"] = f"Alert {a['id']}: {res['status']}" + (f" via {res['channels']}" if res["channels"] else "")
                except ValueError as exc:
                    st.session_state["alert_note"] = str(exc)
                st.rerun()
            if b2.button("Reject (false alarm)", key=f"rj{a['id']}"):
                am.reject(a["id"]); st.rerun()
    if st.session_state.get("alert_note"):
        st.info(st.session_state.pop("alert_note"))
    if st.button("Preview a test alert (not sent)"):
        cams = list_cameras()
        if cams and vill:
            cam = cams[0]
            inr = villages_in_range(cam, vill)
            if inr:
                v, d, lvl = inr[0]
                st.code(build_message({"tiger_id": "TGR-TEST", "camera": cam, "timestamp": now(), "identity_reliable": False}, v, d, lvl))
            else:
                st.warning("No village is within the alert radius of the first camera.")
        else:
            st.warning("Add at least one camera and one village first.")
    alerts = recent_alerts(100)
    if alerts:
        st.dataframe(pd.DataFrame(alerts)[["timestamp", "status", "level", "tiger_id", "camera_id", "village", "distance_km", "channels"]],
                     hide_index=True)
    else:
        st.caption("No alerts yet.")

    st.subheader("5. Photos waiting for review")
    from src.registry import approve_pending, list_pending, reject_pending
    waiting = list_pending(config.GALLERY_DIR)
    if not waiting:
        st.caption("When the monitor matches a known tiger, the new photo waits here. Approve it only if it really is that tiger.")
    for tid_, ppath in waiting[:12]:
        c1, c2, c3 = st.columns([1, 2, 2])
        c1.image(str(ppath), width=140)
        c2.markdown(f"**{tid_}**  \n{ppath.stem}")
        if c3.button("Approve into gallery", key=f"pa{tid_}{ppath.name}"):
            approve_pending(load_reid(), tid_, ppath.name); st.rerun()
        if c3.button("Reject", key=f"pr{tid_}{ppath.name}"):
            reject_pending(config.GALLERY_DIR, tid_, ppath.name); st.rerun()

    st.subheader("6. Tiger profile")
    if tigers:
        import folium as _folium
        from streamlit_folium import st_folium as _st_folium
        pick = st.selectbox("Tiger", [t["tiger_id"] for t in tigers], key="profile_pick")
        mine = [x for x in get_recent_sightings(2000) if x["tiger_id"] == pick]
        folder = config.GALLERY_DIR / pick
        photos = sorted(p for p in folder.glob("*") if p.suffix.lower() in (".jpg", ".jpeg", ".png", ".webp"))[:8] if folder.exists() else []
        if photos:
            st.image([str(p) for p in photos], width=120)
        st.write(f"{len(mine)} sighting(s). Location log: `{folder / 'sightings.jsonl'}`")
        cam_by_id = {c["camera_id"]: c for c in list_cameras()}
        trail = [(cam_by_id[x["camera_id"]]["latitude"], cam_by_id[x["camera_id"]]["longitude"], x) for x in reversed(mine)
                 if x["camera_id"] in cam_by_id and cam_by_id[x["camera_id"]].get("latitude") is not None]
        if trail:
            from src.mapview import DARK, view_for
            _c, _z = view_for([(a_, b_) for a_, b_, _ in trail], pad_km=1.0)
            tm = _folium.Map(location=_c, zoom_start=_z, tiles=DARK, attr="Esri Dark Gray Canvas")
            if len(trail) > 1:
                _folium.PolyLine([(a, b) for a, b, _ in trail], color="#f2a93b", weight=3, dash_array="6").add_to(tm)
            for i, (a, b, x) in enumerate(trail, 1):
                _folium.CircleMarker([a, b], radius=8, color="#fff", fill=True, fill_color="#ff5a4d" if i == len(trail) else "#2f9e5f",
                                     fill_opacity=1, tooltip=f"#{i} {x['camera_id']} {x['timestamp'][:16].replace('T', ' ')}").add_to(tm)
            _st_folium(tm, height=360, use_container_width=True, returned_objects=[], key="profile_map", center=tuple(tm.location), zoom=tm.options["zoom"])
            st.caption("Green = earlier sightings, red = latest; the dashed line is the order of cameras that saw this tiger.")
        elif mine:
            st.caption("Add the cameras' coordinates to see this tiger's trail on a map.")
        if mine:
            st.dataframe(pd.DataFrame(mine)[["timestamp", "camera_id", "alert_level", "nearest_village", "distance_km", "similarity"]], hide_index=True)
    else:
        st.caption("No tigers yet.")

st.divider()
st.caption("No behaviour or danger-prediction model is included. Detection confidence is not identity confidence.")
