"""Animal Movements: a small cinema. One clip per visit, from the animal's arrival to its departure, with time, direction and place."""
import io
from datetime import datetime
from pathlib import Path

import streamlit as st

from src import profile_db as db
from src import ui
from src.phone_gps import maps_link
from src.species_icons import label
from views.parts import connection

ui.page_setup()
ui.header("Animal Movements", "One clip per visit, from when the animal came into view until it left. Recorded by itself while live monitoring runs.", "deer")

exact_ok = ui.allowed("view_coordinates")
every = db.list_movements(500)
if not every:
    st.info("When an animal is seen, its clip appears here a few seconds after it leaves the picture.", title="No clips yet", icon=":material/movie:")
    connection.tracker("moves")
    st.stop()


def duration(r):
    s = int((datetime.fromisoformat(r["ended"]) - datetime.fromisoformat(r["started"])).total_seconds())
    return f"{s // 60} min {s % 60:02d} s" if s >= 60 else f"{s} s"


@st.cache_data(max_entries=200, show_spinner=False)
def _poster(path, mtime):
    import cv2
    from PIL import Image, ImageOps
    cap = cv2.VideoCapture(path)
    cap.set(cv2.CAP_PROP_POS_FRAMES, int(cap.get(cv2.CAP_PROP_FRAME_COUNT) * .55))
    ok, frame = cap.read()
    cap.release()
    if not ok:
        return b""
    buf = io.BytesIO()
    ImageOps.fit(Image.fromarray(frame[:, :, ::-1]), (480, 300)).save(buf, "JPEG", quality=82)
    return buf.getvalue()


def clip(r):
    p = Path(r["clip_path"]) if r["clip_path"] else None
    return p if p and p.is_file() else None


sp = cam = []
kinds, places = sorted({r["species"] for r in every}), sorted({r["camera_id"] for r in every})
if len(kinds) > 1 or len(places) > 1:
    with st.container(horizontal=True):
        sp = st.pills("Animals", kinds, selection_mode="multi", format_func=label) if len(kinds) > 1 else []
        cam = st.pills("Camera", places, selection_mode="multi") if len(places) > 1 else []
rows = [r for r in every if (not sp or r["species"] in sp) and (not cam or r["camera_id"] in cam)]
if not rows:
    st.info("No clips match these filters.")
    st.stop()

ids = [r["id"] for r in rows]
if st.session_state.get("clip") not in ids:
    st.session_state["clip"] = ids[0]
at = ids.index(st.session_state["clip"])
play = lambda i: st.session_state.update(clip=i)
r = rows[at]

screen, about = st.columns([2.7, 1], gap="large")
with screen:
    if clip(r):
        st.video(str(clip(r)), autoplay=True, loop=True, muted=True, alt=f"{r['species']} at {r['camera_name'] or r['camera_id']}, {ui.when(r['started'])}: {r['direction']}")
    else:
        st.html("<div class='wid-offair'><b>No video for this visit</b><span>It could not be recorded, or the file was removed. The detection log on Live Detection says why.</span></div>")
with about:
    st.subheader(label(r["species"]), anchor=False)
    st.html("<dl class='wid-read'>" + "".join(f"<div><dt>{k}</dt><dd>{ui.html.escape(str(v))}</dd></div>" for k, v in (
        ("Came", ui.when(r["started"])), ("Last seen", r["ended"][11:19]), ("Stayed", duration(r)), ("In the picture", r["direction"]),
        ("Most at once", r["animals"]), ("Camera", r["camera_name"] or r["camera_id"]))) + "</dl>")
    if r["latitude"] is None:
        st.caption(":material/location_off: No fresh GPS reading at that moment.")
    elif exact_ok:
        st.caption(f"{r['latitude']:.5f}, {r['longitude']:.5f}" + (f" (±{r['gps_accuracy_m']:.0f} m)" if r["gps_accuracy_m"] else ""))
        st.link_button("Open in Google Maps", maps_link(r["latitude"], r["longitude"]), icon=":material/near_me:", width="stretch")
    else:
        st.caption(":material/lock: Location hidden for your role.")
    if len(rows) > 1:
        with st.container(horizontal=True):
            st.button("Newer", icon=":material/arrow_back:", disabled=at == 0, on_click=play, args=(ids[max(0, at - 1)],))
            st.button("Older", icon=":material/arrow_forward:", icon_position="right", disabled=at == len(ids) - 1, on_click=play, args=(ids[min(len(ids) - 1, at + 1)],))
st.caption("The place is where the camera or phone was, not the animal's exact spot. Direction is only meaningful when the phone was held still. "
           "The species is an AI prediction, not verified.")

if len(rows) > 1:
    ui.section("video_library", "More clips")
    grid = st.grid("auto", min_column_width=210)
    for x in rows[:24]:
        with grid.cell():
            pic = _poster(str(clip(x)), clip(x).stat().st_mtime) if clip(x) else b""
            if pic:
                st.image(pic, width="stretch", alt=f"{x['species']}, {ui.when(x['started'])}")
            st.button(f"{label(x['species'])}, {ui.when(x['started'])}", key=f"play_{x['id']}", on_click=play, args=(x["id"],), width="stretch",
                      type="primary" if x["id"] == r["id"] else "secondary")

with st.expander(f"All {len(rows)} movements as a table", icon=":material/table_rows:"):
    st.dataframe([{"Came": x["started"][:19].replace("T", " "), "Last seen": x["ended"][11:19], "Stayed": duration(x), "Animal": label(x["species"]),
                   "In the picture": x["direction"], "Most at once": x["animals"], "Camera": x["camera_id"], "Clip": "yes" if x["clip_path"] else "no"} for x in rows],
                 hide_index=True, width="stretch", alt="All recorded movements")
