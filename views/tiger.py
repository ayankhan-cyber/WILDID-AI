import io
from pathlib import Path

import folium
import pandas as pd
import streamlit as st
from PIL import Image
from streamlit_folium import st_folium

import config
from src import profile_db as db
from src import ui
from src.mapview import DARK, view_for
from src.registry import merge_tigers, rename_tiger

ui.page_setup()
ui.header("Individual Animals", "Review detections, name individual animals, and (for tigers) search by stripe pattern.", "stripes")
st.caption("Species and identity shown here are **candidates** until a reviewer confirms them. Tiger Re-ID uses a generic image model that has "
        "**not** been validated on tiger data. Other species can only be named by hand. Nothing is confirmed automatically.")

IMG = (".jpg", ".jpeg", ".png", ".webp")
species_list = [s["common_name"] for s in db.list_species()]
t_search, t_review, t_prof = st.tabs([":material/image_search: Tiger Re-ID search", ":material/fact_check: Review queue", ":material/pets: Individuals"])

# ------------------------------------------------------------ search (tigers only)
with t_search:
    if ui.check("run_detection"):
        det_thr, reid_thr, reid_margin, _cam, _save = ui.detection_sidebar()
        up = st.file_uploader("Upload a tiger photo to search the gallery", type=["jpg", "jpeg", "png", "webp"], key="reid_up")
        if up:
            try:
                image = Image.open(io.BytesIO(up.getvalue())).convert("RGB")
                det, reid = ui.load_detector(), ui.load_reid()
                det.threshold, reid.threshold, reid.margin = det_thr, reid_thr, reid_margin
                dets = det.detect(image)
                if not dets:
                    st.warning("No tiger found in this photo.")
                for i, d in enumerate(dets, 1):
                    crop = image.crop(tuple(d["box"]))
                    m = reid.identify(crop)
                    a, b = st.columns([1, 2])
                    a.image(crop, caption=f"Query (detector {d['score']:.2f})", width="stretch")
                    b.subheader(f"Result: {m['tiger_id']}" + ("  — unconfirmed candidate" if m["tiger_id"] != "UNKNOWN" else ""))
                    b.caption(m["reason"])
                    if m["ranking"]:
                        rank = pd.DataFrame(m["ranking"], columns=["candidate", "similarity"])
                        b.dataframe(rank, hide_index=True)
                        cols = st.columns(min(4, len(rank)))
                        for col, (cand, score) in zip(cols, m["ranking"][:4]):
                            folder = config.GALLERY_DIR / cand
                            refs = sorted(p for p in folder.glob("*") if p.suffix.lower() in IMG) if folder.exists() else []
                            if refs:
                                col.image(str(refs[0]), caption=f"{cand}  {score:.3f}", width="stretch")
                    else:
                        b.write("The reference gallery is empty, so there is nothing to compare against.")
            except Exception as exc:
                st.error(f"Could not process this image: {exc}")

# ------------------------------------------------------------ review queue (every species)
with t_review:
    f1, f2 = st.columns([1, 3])
    only = f1.selectbox("Species", ["All"] + species_list + ["Unknown"])
    queue = db.search_sightings(species=None if only == "All" else only, verification="unverified", limit=300)
    f2.write(f"{len(queue)} detection(s) wait for a human decision.")
    can_review = ui.allowed("review_identity")
    if not can_review:
        st.warning("Your role cannot review detections.")
    for s in queue[:20]:
        sp = s["species"] or "Tiger"
        with st.container(border=True):
            c1, c2 = st.columns([1, 3])
            if s.get("image_path") and Path(s["image_path"]).exists() and Path(s["image_path"]).suffix.lower() in IMG:
                c1.image(s["image_path"], width="stretch")
            conf = f"{round(s['confidence'] * 100)}%" if s.get("confidence") is not None else "n/a"
            who = f" · individual {s['tiger_id']}" if s.get("tiger_id") not in (None, "UNKNOWN", "UNIDENTIFIED") else ""
            c2.markdown(f"**#{s['id']} · detected as {sp}**{who} · detector {conf} · camera {s['camera_id'] or '—'} · {s['timestamp'][:16].replace('T', ' ')}")
            if not can_review:
                continue
            notes = c2.text_input("Reviewer notes", key=f"n{s['id']}")
            b1, b2, b3, b4 = c2.columns([1, 1, 2, 2])
            if b1.button("Confirm", key=f"ok{s['id']}", help="The species (and individual, if shown) is correct"):
                (db.review_identity(s["id"], "approve", ui.user(), notes) if sp == "Tiger" and s.get("tiger_id") not in (None, "UNKNOWN", "UNIDENTIFIED")
                 else db.review_species(s["id"], "confirm", ui.user(), notes)); st.rerun()
            if b2.button("Reject", key=f"no{s['id']}", help="Not this animal / not an animal"):
                db.review_species(s["id"], "reject", ui.user(), notes); st.rerun()
            with b3:
                new_sp = st.selectbox("It is actually", [x for x in species_list if x != sp], key=f"ns{s['id']}", label_visibility="collapsed")
                if st.button("Change species", key=f"cs{s['id']}"):
                    db.review_species(s["id"], "change", ui.user(), notes, new_species=new_sp); st.rerun()
            with b4:
                inds = [i["tiger_id"] for i in db.list_individuals(sp)]
                tgt = st.selectbox("Individual", inds or [None], key=f"ti{s['id']}", label_visibility="collapsed")
                if st.button("Assign individual", key=f"as{s['id']}", disabled=not inds):
                    db.assign_individual(s["id"], tgt, ui.user()); st.rerun()
    revs = db.list_reviews(50)
    srev = db.list_species_reviews(50)
    if revs or srev:
        with st.expander("Past decisions"):
            if srev:
                st.markdown("**Species decisions**")
                st.dataframe(pd.DataFrame(srev), hide_index=True)
            if revs:
                st.markdown("**Individual (ID) decisions**")
                st.dataframe(pd.DataFrame(revs), hide_index=True)

# ------------------------------------------------------------ individuals (every species)
with t_prof:
    inds = db.list_individuals()
    if ui.allowed("manage_gallery"):
        with st.expander("Name a new individual animal"):
            with st.form("new_ind", clear_on_submit=True):
                a, b, c = st.columns(3)
                nsp = a.selectbox("Species", species_list)
                nid = b.text_input("ID or name (e.g. ELE-001, Raja)")
                nn = c.text_input("Display name (optional)")
                nnotes = st.text_input("Notes (optional)")
                if st.form_submit_button("Create"):
                    try:
                        db.create_individual(nsp, nid, nn or None, nnotes or None, ui.is_demo())
                        db.audit(ui.user(), "individual_create", f"{nsp} {nid}"); st.rerun()
                    except ValueError as exc:
                        st.error(str(exc))
    if not inds:
        st.caption("No individuals yet. Tigers are added automatically by the monitor (TGR-001 ...); for other species create one above, then assign detections to it in the Review queue.")
    else:
        st.dataframe(pd.DataFrame(inds)[["tiger_id", "species", "name", "status", "first_seen"]], hide_index=True)
        pick = st.selectbox("Open profile", [t["tiger_id"] for t in inds])
        prof = next(t for t in inds if t["tiger_id"] == pick)
        psp = prof.get("species") or "Tiger"
        mine = db.search_sightings(tiger_id=pick, limit=2000)
        st.markdown(f"**{pick}** ({psp}) · status **{prof['status']}** · {len(mine)} sighting(s)")
        folder = config.GALLERY_DIR / pick
        photos = sorted(p for p in folder.glob("*") if p.suffix.lower() in IMG)[:8] if folder.exists() else []
        photos = photos or [m["image_path"] for m in mine if m.get("image_path") and Path(m["image_path"]).suffix.lower() in IMG and Path(m["image_path"]).exists()][:8]
        if photos:
            st.image([str(p) for p in photos], width=120)
        if ui.allowed("review_identity") and prof["status"] != "verified" and st.button("Mark profile verified (expert confirmed)"):
            db.upsert_tiger(pick, name=prof.get("name"), status="verified", is_demo=prof.get("is_demo", 1))
            db.audit(ui.user(), "profile_verified", pick); st.rerun()
        cam_by_id = {c["camera_id"]: c for c in db.list_cameras()}
        trail = [(cam_by_id[x["camera_id"]]["latitude"], cam_by_id[x["camera_id"]]["longitude"], x) for x in reversed(mine)
                 if x["camera_id"] in cam_by_id and cam_by_id[x["camera_id"]].get("latitude") is not None]
        if trail and ui.allowed("view_coordinates"):
            c, z = view_for([(a, b) for a, b, _ in trail], pad_km=1.0)
            tm = folium.Map(location=c, zoom_start=z, tiles=DARK, attr="Esri Dark Gray Canvas")
            if len(trail) > 1:
                folium.PolyLine([(a, b) for a, b, _ in trail], color="#f2a93b", weight=3, dash_array="6").add_to(tm)
            for i, (a, b, x) in enumerate(trail, 1):
                folium.CircleMarker([a, b], radius=8, color="#fff", fill=True, fill_color="#ff5a4d" if i == len(trail) else "#2f9e5f",
                                    fill_opacity=1, tooltip=f"#{i} {x['camera_id']} {x['timestamp'][:16].replace('T', ' ')}").add_to(tm)
            st_folium(tm, height=360, use_container_width=True, returned_objects=[], key="profile_map", center=tuple(tm.location), zoom=tm.options["zoom"])
            st.caption("Green = earlier, red = latest; dashed line = order of cameras that saw this animal.")
        if mine:
            st.dataframe(pd.DataFrame(mine)[["timestamp", "camera_id", "verification_status", "alert_level", "nearest_village", "similarity"]], hide_index=True)
        if ui.allowed("manage_gallery"):
            with st.form("rename"):
                new = st.text_input("Rename this individual (e.g. Raja)")
                if st.form_submit_button("Rename") and new.strip():
                    try:
                        if psp == "Tiger":
                            rename_tiger(ui.load_reid(), pick, new.strip())
                        else:
                            db.rename_tiger_record(pick, new.strip())
                        db.audit(ui.user(), "individual_rename", f"{pick}->{new}"); st.rerun()
                    except Exception as exc:
                        st.error(str(exc))
            tigers = [t for t in inds if (t.get("species") or "Tiger") == "Tiger"]
            if psp == "Tiger" and len(tigers) > 1:
                with st.form("merge"):
                    st.write("Same tiger under two IDs? Merge them.")
                    ids = [t["tiger_id"] for t in tigers]
                    m1, m2 = st.columns(2)
                    s_ = m1.selectbox("Merge this ID ...", ids, key="ms")
                    d_ = m2.selectbox("... into this one", ids, key="md")
                    if st.form_submit_button("Merge"):
                        try:
                            merge_tigers(ui.load_reid(), s_, d_); db.audit(ui.user(), "tiger_merge", f"{s_}->{d_}"); st.rerun()
                        except Exception as exc:
                            st.error(str(exc))
