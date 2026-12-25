import io
import zipfile
from pathlib import Path

import pandas as pd
import streamlit as st

from src import animal_store as store
from src import ui
from src.intel import aware

ui.page_setup()
ui.header("Previous Data", "Every live capture, filed by animal: one folder per species, and inside Tiger one folder per tiger.", "prints")

folders = store.list_species()
if not folders:
    st.info("No captures yet. They appear here automatically when **Live Detection** sees an animal.")
    st.stop()

can_xy = ui.allowed("view_coordinates")
left, right = st.columns([1, 3])
with left:
    ui.section("folder", "Animal folders")
    pick = st.radio("Species", [f"{n}  ({c})" for n, c in folders], label_visibility="collapsed")
species = pick.rsplit("  (", 1)[0]
with right:
    individual = None
    if species == store.INDIVIDUAL_SPECIES:
        inds = store.list_individuals(species)
        names = ["All tigers"] + [f"{n}  ({c})" for n, c in inds]
        sel = st.selectbox("Tiger folder", names)
        individual = None if sel == "All tigers" else sel.rsplit("  (", 1)[0]
    items = store.list_captures(species, individual)
    title = f"{species}" + (f" / {individual}" if individual else "")
    ui.section("photo_library", f"{title}: {len(items)} capture(s)")
    if not items:
        st.caption("This folder is empty.")
    else:
        df = pd.DataFrame([{"time": (aware(i["timestamp"]) or aware("1970-01-01T00:00:00+00:00")).astimezone().strftime("%Y-%m-%d %H:%M"),
                            "individual": i.get("individual") or "", "camera": i.get("camera_id"),
                            "latitude": i.get("latitude") if can_xy else None, "longitude": i.get("longitude") if can_xy else None,
                            "confidence": round(i["confidence"], 2) if i.get("confidence") is not None else None} for i in items])
        if not can_xy:
            st.caption("Coordinates are hidden for your role.")
        cols = st.columns(4)
        for k, i in enumerate(items[:24]):
            with cols[k % 4].container(border=True):
                pic = ui.close_up(i["path"])
                if pic:
                    st.image(pic, width="stretch", alt=f"{species} recorded {df.iloc[k]['time']}")
                st.caption(f"{ui.when(i['timestamp'])}, {i.get('camera_name') or i.get('camera_id')}" + (f"  \n{i['latitude']:.4f}, {i['longitude']:.4f}" if can_xy and i.get("latitude") is not None else ""))
        if len(items) > 24:
            st.caption(f"Showing the newest 24 of {len(items)}. The table below lists all.")
        st.dataframe(df, hide_index=True, width="stretch")
        if ui.allowed("export_data"):
            buf = io.BytesIO()
            with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
                for i in items[:500]:
                    for p in (i["path"], i["path"].replace(".jpg", ".json")):
                        if Path(p).is_file() and (can_xy or not p.endswith(".json")):
                            z.write(p, f"{Path(p).parent.name}/{Path(p).name}")
            st.download_button("Download this folder (zip, newest 500)", buf.getvalue(), f"{title.replace(' / ', '_')}.zip", "application/zip")
