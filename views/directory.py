from pathlib import Path

import pandas as pd
import streamlit as st

from src import profile_db as db
from src import ui
from src.intel import species_profile

ui.page_setup()
ui.header("Animal Profiles", "What is known about each species, taken only from recorded data.", "owl")

IMG = (".jpg", ".jpeg", ".png", ".webp")
species, sightings, cams = db.list_species(), db.search_sightings(limit=100000), db.list_cameras()
LVL = {"high": "#dc2626", "medium": "#d97706", "low": "#059669", None: "#475569"}

rows = []
for sp in species:
    p = species_profile(sp["common_name"], sightings, cams)
    rows.append({"species": sp["common_name"], "category": sp["category"], "IUCN (global)": sp.get("iucn_status") or "not set",
                 "danger": sp.get("danger_level") or "not set", "alert rule": "ON" if sp.get("alert_enabled") else "off",
                 "records": p["records"], "verified": p["verified"], "cameras": len(p["by_camera"]),
                 "last seen": p["last"].astimezone().strftime("%Y-%m-%d") if p["last"] else "—"})
unk = species_profile("Unknown", sightings, cams)
if unk["records"]:
    rows.append({"species": "Unknown", "category": "", "IUCN (global)": "", "danger": "", "alert rule": "off", "records": unk["records"],
                 "verified": 0, "cameras": len(unk["by_camera"]), "last seen": unk["last"].astimezone().strftime("%Y-%m-%d") if unk["last"] else "—"})
q = st.text_input("Search species")
table = pd.DataFrame(rows)
if q:
    table = table[table["species"].str.contains(q, case=False, na=False)]
st.dataframe(table, hide_index=True, width="stretch")
st.caption("Counts come only from stored detections. 0 records means not recorded yet, not absent. IUCN status is the global listing: check your region.")

pick = st.selectbox("Open a species profile", [r["species"] for r in rows] or [None])
if pick:
    sp = next((s for s in species if s["common_name"] == pick), None)
    p = species_profile(pick, sightings, cams)
    with st.container(border=True):
        a, b = st.columns([3, 2])
        with a:
            st.markdown(f"### {pick}")
            if sp:
                d = sp.get("danger_level")
                st.markdown(f"*{sp.get('scientific_name') or ''}* · {sp.get('category') or ''}  \n"
                            f"<span class='lvl' style='background:{LVL[d]}33;color:{LVL[d]};border:1px solid {LVL[d]}66'>danger: {d or 'not set'}</span> "
                            f"<span class='wid-pill'>IUCN: {sp.get('iucn_status') or 'not set'}</span> "
                            f"<span class='wid-pill {'on' if sp.get('alert_enabled') else ''}'>village alert: {'ON' if sp.get('alert_enabled') else 'off'}</span>",
                            unsafe_allow_html=True)
                if sp.get("notes"):
                    st.write(sp["notes"])
                st.caption(f"Individual Re-ID: {'experimental (not validated)' if sp.get('reid_supported') else 'not available, individuals can only be named by hand'}")
        with b:
            st.metric("Records", p["records"])
            st.caption(f"{p['verified']} human-verified" + (f" · first {p['first']:%Y-%m-%d}, last {p['last']:%Y-%m-%d}" if p["first"] else ""))
    if not p["records"]:
        st.info("No detections of this species recorded yet.")
    else:
        c1, c2 = st.columns(2)
        with c1, st.container(border=True):
            ui.section("schedule", "Time of day")
            st.bar_chart(pd.DataFrame({"records": p["by_hour"]}, index=[f"{h:02d}" for h in range(24)]), color="#d9762b", height=230,
                         alt=f"Records of {pick} per hour of the day, most at {max(range(24), key=lambda h: p['by_hour'][h]):02d} o'clock")
            st.caption("Local hour of each recorded detection. Cameras that only run at night will show a night pattern whatever the animal does.")
        with c2, st.container(border=True):
            ui.section("location_on", "Where it was recorded")
            places = sorted(p["by_camera"].items(), key=lambda t: -t[1])
            ui.bars([k for k, _ in places], [v for _, v in places], horizontal=True, alt=f"Records of {pick} per camera, most at {places[0][0]}" if places else "No camera records")
        photos = [s["image_path"] for s in sightings if (s["species"] or "Unknown") == pick and s.get("image_path")
                  and Path(s["image_path"]).suffix.lower() in IMG and Path(s["image_path"]).exists()][:8]
        if photos:
            grid = st.grid("auto", min_column_width=200)
            for ph in photos:
                grid.image(ui.close_up(ph), width="stretch", alt=f"{pick} recorded by a camera")
        if p["individuals"]:
            st.write("Named individuals seen: " + ", ".join(p["individuals"]))

if ui.allowed("edit_species"):
    with st.expander("Add or edit a species"):
        names = [""] + [s["common_name"] for s in species]
        sel = st.selectbox("Edit existing (or leave blank for a new one)", names)
        cur = next((s for s in species if s["common_name"] == sel), {})
        with st.form("sp_edit"):
            a, b, c = st.columns(3)
            name = a.text_input("Common name", cur.get("common_name", ""))
            sci = b.text_input("Scientific name", cur.get("scientific_name") or "")
            cat = c.text_input("Category", cur.get("category") or "")
            qt = a.text_input("Detector prompt", cur.get("query_text") or "", help="Phrase the detector looks for, e.g. 'a leopard'")
            iucn = b.text_input("IUCN status", cur.get("iucn_status") or "")
            lv = c.selectbox("Danger level", ["low", "medium", "high"], index=["low", "medium", "high"].index(cur.get("danger_level") or "low"))
            reid = a.checkbox("Individual Re-ID supported", bool(cur.get("reid_supported")))
            en = b.checkbox("Enabled for detection", bool(cur.get("enabled", 1)))
            al = c.checkbox("Alert nearby villages", bool(cur.get("alert_enabled")))
            notes = st.text_area("Notes", cur.get("notes") or "")
            if st.form_submit_button("Save species") and name.strip():
                db.upsert_species(name.strip(), sci or None, cat or None, qt or None, int(reid), int(en), iucn_status=iucn or None,
                                  danger_level=lv, alert_enabled=int(al), notes=notes or None)
                db.audit(ui.user(), "species_save", name); st.rerun()
