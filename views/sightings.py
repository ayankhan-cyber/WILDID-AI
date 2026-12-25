from pathlib import Path

import pandas as pd
import streamlit as st

from src import profile_db as db
from src import ui
from src.intel import aware

ui.page_setup()
ui.header("Sightings & History", "Every stored detection, searchable and exportable.", "prints")

IMG = (".jpg", ".jpeg", ".png", ".webp")
species = ["All"] + sorted({s["common_name"] for s in db.list_species()} | {"Unknown"})
c = st.columns(5)
sp = c[0].selectbox("Species", species)
tid = c[1].selectbox("Tiger", ["All"] + [t["tiger_id"] for t in db.list_tigers()])
cam = c[2].selectbox("Camera", ["All"] + [x["camera_id"] for x in db.list_cameras()])
ver = c[3].selectbox("Verification", ["All", "unverified", "verified", "rejected"])
d1 = c[4].date_input("From", value=None)
rows = db.search_sightings(species=None if sp == "All" else sp, tiger_id=None if tid == "All" else tid,
                           camera_id=None if cam == "All" else cam, verification=None if ver == "All" else ver, limit=5000)
if d1:   # compared as local calendar days after parsing, so mixed UTC offsets cannot shift a record across the boundary
    rows = [r for r in rows if (aware(r["timestamp"]) or aware("1970-01-02T00:00:00")).astimezone().date() >= d1]

t_grid, t_table = st.tabs([":material/image_search: Identification results", ":material/table_rows: Table & export"])


def conf_pill(v):
    if v is None:
        return "<span class='cf-pill' style='background:#475569'>n/a</span>"
    p = round(v * 100)
    col = "#059669" if p >= 70 else "#d97706" if p >= 40 else "#dc2626"
    return f"<span class='cf-pill' style='background:{col}'>{p}%</span>"


with t_grid:
    f1, f2, f3 = st.columns([1, 1, 1])
    min_conf = f1.slider("Minimum detector confidence (%)", 0, 100, 0)
    best_only = f2.toggle("Best detection per image only", value=False)
    only_img = f3.toggle("Only records with a photo", value=True)
    shown = [r for r in rows if round((r.get("confidence") or 0) * 100) >= min_conf or (r.get("confidence") is None and min_conf == 0)]
    if only_img:
        shown = [r for r in shown if r.get("image_path") and Path(r["image_path"]).suffix.lower() in IMG and Path(r["image_path"]).exists()]
    by_img = {}
    for r in shown:
        by_img.setdefault(r.get("image_path") or f"rec-{r['id']}", []).append(r)
    cards = [(k, sorted(v, key=lambda x: -(x.get("confidence") or 0))) for k, v in by_img.items()]
    b1, b2, b3 = st.columns([1, 1, 4])
    b1.markdown(f"<span class='wid-pill'>{len(cards)} images</span>", unsafe_allow_html=True)
    b2.markdown(f"<span class='wid-pill'>{sum(1 for _, v in cards if any((x['species'] or 'Unknown') != 'Unknown' for x in v))} with species</span>", unsafe_allow_html=True)
    if not cards:
        st.info("No images match. Photos appear here after Live Detection records an animal.")
    page_size = 9
    pages = max(1, -(-len(cards) // page_size))
    page = st.number_input("Page", 1, pages, 1) if pages > 1 else 1
    chunk = cards[(page - 1) * page_size: page * page_size]
    for i in range(0, len(chunk), 3):
        cols = st.columns(3)
        for col, (path, dets) in zip(cols, chunk[i:i + 3]):
            with col, st.container(border=True):
                if Path(path).suffix.lower() in IMG and Path(path).exists():
                    st.image(path, width="stretch")
                top = dets[0]
                st.caption(Path(path).name)
                name = (top["species"] or "Unknown") if (top["species"] or "Unknown") != "Tiger" else (top["tiger_id"] or "Tiger")
                st.markdown(f"<span class='sp-pill'>{name}</span>{conf_pill(top.get('confidence'))}<br>"
                            f"<span style='color:#b4c6ba;font-size:12px'>{len(dets)} detection(s) · {top['timestamp'][:16].replace('T', ' ')}</span>", unsafe_allow_html=True)
                with st.expander("Detection details"):
                    for n, d in enumerate(dets[:1] if best_only else dets, 1):
                        sim = f"{d['similarity']:.3f}" if d.get("similarity") is not None else "n/a"
                        st.markdown(f"**Detection #{n}**  \nSpecies: {d['species'] or 'Unknown'}  \nTiger ID: {d['tiger_id'] or '—'}  \n"
                                    f"Detector confidence: {round((d.get('confidence') or 0) * 100)}%  \nRe-ID similarity: {sim}  \n"
                                    f"Verification: {d['verification_status']}  \nCamera: {d['camera_id'] or '—'}")

with t_table:
    st.write(f"{len(rows)} record(s)")
    if not rows:
        st.caption("No sightings match. Detections appear here after Live Detection records them.")
    else:
        df = pd.DataFrame(rows)
        if not ui.allowed("view_coordinates"):
            df = df.drop(columns=[c for c in ("latitude", "longitude") if c in df.columns])
        st.dataframe(df, hide_index=True, width="stretch")
        if ui.allowed("export_data"):
            st.download_button("Download CSV", df.to_csv(index=False), "sightings.csv", "text/csv")
        pick = st.selectbox("Open record", [r["id"] for r in rows[:300]], format_func=lambda i: f"#{i}")
        r = next(x for x in rows if x["id"] == pick)
        a, b = st.columns([1, 2])
        if r.get("image_path") and Path(r["image_path"]).exists() and Path(r["image_path"]).suffix.lower() in IMG:
            a.image(r["image_path"], width="stretch")
        b.json({k: v for k, v in r.items() if k not in ("image_path",) and (ui.allowed("view_coordinates") or k not in ("latitude", "longitude"))})
