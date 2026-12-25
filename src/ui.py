"""Shared Streamlit helpers: the look (scenes, photos, status), login, permissions, cached model loaders."""
import html
import io
import os
import random
import re
from base64 import b64encode
from contextlib import contextmanager
from datetime import datetime
from functools import lru_cache
from pathlib import Path

import cv2
import numpy as np
import pandas as pd
import streamlit as st
from streamlit.errors import StreamlitAPIException

import config
from src import auth, health, scene, settings
from src import profile_db as db
from src.intel import aware
from src.procs import live_running, monitor_pid
from src.profile_db import init_db

STYLE = config.BASE_DIR / "assets" / "style.css"
OPEN_MODE = ("Open mode: no user accounts exist, so everyone using this app is an administrator. "
             "Anyone who can open this app has full access, so do not share it on a network.")

# layers that belong to another layer and must move with it
INSIDE = {"subject": ("iris", "glint", "lids"), "far": ("eyesa", "eyesb")}
BIRDS = ("<svg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 210 78' fill='none' stroke='%s' stroke-width='3' stroke-linecap='round'>"
         "<path d='M8 40q9 -11 17 0q9 -11 17 0M58 20q8 -10 15 0q8 -10 15 0M84 52q9 -11 17 0q9 -11 17 0M122 14q7 -9 13 0q7 -9 13 0M142 40q8 -10 15 0q8 -10 15 0M176 24q6 -8 12 0q6 -8 12 0'/></svg>")
# The scene rests while it is scrolled out of sight. With a mouse it also follows the pointer a little, near layers more than far ones;
# not for people who asked for less motion. (No "less than" sign in here: the HTML filter of the browser side would drop the script.)
POINTER = """<script>(()=>{const now=[...document.querySelectorAll('.wid-scene')].pop();if(now)new IntersectionObserver(e=>now.classList.toggle('off',!e.at(-1).isIntersecting)).observe(now);
if(window.widPointer||!matchMedia('(pointer:fine)').matches||matchMedia('(prefers-reduced-motion:reduce)').matches)return;window.widPointer=1;let q=0;
addEventListener('pointermove',e=>{if(q)return;q=requestAnimationFrame(()=>{q=0;const s=document.querySelector('.wid-scene');if(!s)return;const r=s.getBoundingClientRect();
if(0>r.bottom||!r.width)return;const c=v=>Math.max(-1.1,Math.min(1.1,v)).toFixed(3);s.style.setProperty('--mx',c((e.clientX-r.left)/r.width*2-1));s.style.setProperty('--my',c((e.clientY-r.top)/r.height*2-1));})},{passive:true});})()</script>"""


@lru_cache(maxsize=40)
def _scene(kind, light, front):
    """(css, html) of one picture. The css carries the drawings, the html only stacks them."""
    drawn, p = scene.layers(kind, light), scene.LIGHT[light]
    css = "".join(f".wid-scene .{n}{{background-image:url({u})}}" for n, u in drawn.items()) + f".wid-scene{{--mist:{p['mist']};--fly:{p['fly']}}}"
    if front and light != "night":
        css += f".wid-scene>.birds{{background-image:url(data:image/svg+xml;base64,{b64encode((BIRDS % p['front']).encode()).decode()})}}"
    outside = kind not in ("eyes", "stripes", "map")
    inner = lambda n: "".join(f'<i class="{k}"></i>' for k in INSIDE.get(n, ()) if k in drawn)
    layer = lambda n: f'<i class="{n}">{inner(n)}</i>' if n in drawn or inner(n) else ""
    r = random.Random(4)
    dots = "".join(f'<b style="left:{r.randint(34, 97)}%;top:{r.randint(38, 88)}%;--z:{r.choice((4, 5, 6))}px;--d:-{r.uniform(0, 7):.1f}s"></b>'
                   for _ in range(0 if kind in ("stripes", "map") else 15 if front else 8))
    parts = [layer("sky"), '<i class="birds"></i>' if front and light != "night" else "", layer("far"), '<i class="mist"></i>' if outside else "", layer("mid"), layer("rays"), layer("beam"),
             '<i class="mist b"></i>' if outside else "", layer("subject"), layer("front"), dots, '<b class="ping"></b>' if kind == "map" else "", '<i class="scrim"></i><i class="grain"></i>']
    return css, '<div class="wid-scene" aria-hidden="true">' + "".join(parts) + "</div>"


@contextmanager
def hero(kind="owl", front=False, slim=False):
    """The painted scene behind a page title, edge to edge, with the real system state above the title. front=True: tall, for the first page."""
    css, picture = _scene(kind, scene.phase(), front)
    st.html(f"<style>{css}</style>")
    with st.container(key="wid_hero_front" if front else "wid_hero_slim" if slim else "wid_hero"):
        st.html(picture + POINTER, unsafe_allow_javascript=True)
        yield


def header(title, subtitle="", kind="owl", slim=False):
    with hero(kind, slim=slim):
        status_bar()
        st.title(title, anchor=False)
        if subtitle:
            st.markdown(f"<div class='wid-sub'>{subtitle}</div>", unsafe_allow_html=True)


def status_bar():
    """What is really running now, never decoration. Shown above every page title."""
    with st.container(horizontal=True, vertical_alignment="center", gap="small", key="wid_state"):
        _pulse()
        if st.session_state.get("open_mode"):
            with st.popover("No login set", icon=":material/lock_open:"):
                st.write(OPEN_MODE)


@st.fragment(run_every=6)
def _pulse():
    """Keeps the pills true while a page stays open, and says so when a new animal was recorded."""
    pills, cams = [], db.list_cameras()
    if live_running() or monitor_pid() is not None:
        live = health.live_ids(cams)
        names = [html.escape(c.get("name") or c["camera_id"]) for c in cams if c["camera_id"] in live]
        pills.append((f"Live: {names[0]}" if len(names) == 1 else f"{len(names)} cameras live", "on") if names else ("Monitoring on, no video", "warn"))
    else:
        pills.append(("Monitoring off", ""))
    pills.append(("Alerts are sent for real", "warn") if os.getenv("ALERTS_LIVE") == "1" else ("Alerts: test mode", "plain"))
    if user() != "local":                      # open mode has no accounts: real users see who is signed in
        pills.append((f"{html.escape(user())}, {role()}", "plain"))
    st.html("<div class='wid-pills'>" + "".join(f"<span class='wid-pill {c}'>{t}</span>" for t, c in pills) + "</div>")
    _announce_new_animal()


def section(icon, title):
    """Heading of one block. icon: a Material symbol name, or empty."""
    st.subheader(title, icon=f":material/{icon}:" if icon else None, anchor=False)


def page_setup(styles=False):
    """Every page calls this first. app.py passes styles=True, so the style sheet is sent once."""
    init_db()
    settings.apply()
    if styles:
        st.html(STYLE)


def page_link(page, label, icon, **kw):
    """st.page_link that is simply left out when a page runs on its own (tests), where there is no menu to link into."""
    try:
        st.page_link(page, label=label, icon=icon, **kw)
    except StreamlitAPIException:
        pass


def number(value):
    """A headline number that counts up once. Screen readers get the plain value."""
    if isinstance(value, int) and 0 <= value < 1000:
        return f"<span class='num' role='img' aria-label='{value}' style='--to:{value}'></span>"
    return f"<span class='num text'>{f'{value:,}' if isinstance(value, int) else html.escape(str(value))}</span>"


def bars(names, values, alt, unit="records", horizontal=False, height=240):
    """One series of bars with its numbers written on them. Longest first is up to the caller."""
    data = pd.DataFrame({"name": names, unit: values})
    cat = {"field": "name", "type": "nominal", "sort": None, "title": None, "axis": {"labelAngle": 0, "ticks": False, "domain": False, "labelLimit": 170, "labelFontSize": 13, "labelColor": "#cddacf"}}
    num = {"field": unit, "type": "quantitative", "title": None, "axis": None, "scale": {"nice": False, "domainMin": 0}}
    text = {"type": "text", "fontSize": 14, "fontWeight": 600, "color": "#eef3ea", **({"align": "left", "dx": 7} if horizontal else {"dy": -11})}
    st.vega_lite_chart(data, {
        "height": max(60, 38 * len(data)) if horizontal else height, "padding": {"top": 6, "right": 34 if horizontal else 4, "left": 2, "bottom": 2},
        "encoding": {"y" if horizontal else "x": cat, "x" if horizontal else "y": num, "tooltip": [{"field": "name", "title": " "}, {"field": unit}]},
        "layer": [{"mark": {"type": "bar", "size": 22, "cornerRadiusEnd": 4, "color": "#d9762b"}},
                  {"mark": text, "transform": [{"filter": f"datum['{unit}'] > 0"}], "encoding": {"text": {"field": unit}}}]}, alt=alt)


# ---------------------------------------------------------------- photos
@st.cache_data(max_entries=400, show_spinner=False)
def _close_up(path, mtime, size):
    from PIL import Image, ImageEnhance, ImageFilter, ImageOps
    p = Path(path)
    crop = p.with_name(f"{p.stem}_crop{p.suffix}")
    try:
        im = Image.open(crop if crop.is_file() else p).convert("RGB")
    except OSError:
        return b""
    fit = [size[0] / im.width, size[1] / im.height]
    if max(fit) / min(fit) < 1.9:
        out = ImageOps.fit(im, size, centering=(.5, .38))
    else:                                       # tall or wide animal: show all of it on a soft, dark copy of itself
        out = ImageEnhance.Brightness(ImageOps.fit(im, size).filter(ImageFilter.GaussianBlur(28))).enhance(.5)
        whole = im.resize((max(1, round(im.width * min(fit))), max(1, round(im.height * min(fit)))), Image.LANCZOS)
        out.paste(whole, ((size[0] - whole.width) // 2, (size[1] - whole.height) // 2))
    buf = io.BytesIO()
    out.save(buf, "JPEG", quality=80)
    return buf.getvalue()


def close_up(path, size=(640, 400)):
    """The animal itself as an evenly sized picture (from the saved crop, so without boxes and with less of the surroundings), or b""."""
    p = Path(path) if path else None
    return _close_up(str(p), p.stat().st_mtime, size) if p and p.is_file() and p.suffix.lower() in (".jpg", ".jpeg", ".png", ".webp") else b""


def when(ts, now=None):
    """'today 12:17', 'yesterday 09:05' or '23 Dec, 15:41'."""
    t = aware(ts)
    if not t:
        return "unknown time"
    t, today = t.astimezone(), (now or datetime.now()).date()
    days = (today - t.date()).days
    return f"today {t:%H:%M}" if days == 0 else f"yesterday {t:%H:%M}" if days == 1 else f"{t:%d %b, %H:%M}" if t.year == today.year else f"{t:%d %b %Y}"


def film_strip(sightings, n=8, stack=False):
    """The newest camera photos, side by side (stack=True: below each other). Only real recorded pictures. Returns how many were shown."""
    out = []
    for s in sightings[:200]:
        pic = close_up(s.get("image_path"))
        if pic:
            name = html.escape(s.get("species") or "Unknown")
            where = html.escape(s.get("camera_name") or s.get("camera_id") or "photo")
            out.append(f"<figure style='--i:{len(out)}'><img src='data:image/jpeg;base64,{b64encode(pic).decode()}' alt='{name} recorded at {where}'>"
                       f"<figcaption>{name}<small>{when(s['timestamp'])} at {where}</small></figcaption></figure>")
        if len(out) == n:
            break
    if out:
        st.html(f"<div class='{'wid-stack' if stack else 'wid-film'}' tabindex='0' role='group' aria-label='Newest camera photos'>{''.join(out)}</div>")
    return len(out)


def _announce_new_animal():
    """A short message, on whatever page is open, when an animal has been recorded since the last look."""
    newest = (db.search_sightings(limit=1) or [None])[0]
    known = st.session_state.get("wid_newest")
    st.session_state["wid_newest"] = max(known or 0, newest["id"] if newest else 0)
    if newest and known is not None and newest["id"] > known:
        st.toast(f"**{newest.get('species') or 'Animal'}** seen at {newest.get('camera_name') or newest.get('camera_id') or 'a camera'}", icon=":material/pets:", duration="long")


# ---------------------------------------------------------------- login / roles
def login_gate():
    """Stops the script until the visitor is signed in. Open mode (no users, no password) is flagged, never silent."""
    if st.session_state.get("user"):
        return
    if auth.users_exist():
        with hero("front", front=True):
            st.title("WildID AI", anchor=False)
            st.markdown("<div class='wid-sub'>Sign in to see your cameras and wildlife records.</div>", unsafe_allow_html=True)
        with st.form("login"):
            u = st.text_input("Username")
            p = st.text_input("Password", type="password")
            if st.form_submit_button("Sign in", type="primary"):
                role = auth.authenticate(u, p)
                if role:
                    st.session_state.update(user=u.strip(), role=role)
                    from src.profile_db import audit
                    audit(u.strip(), "login")
                    st.rerun()
                st.error("Wrong username or password")
        st.stop()
    if auth.password_required():
        with hero("front", front=True):
            st.title("WildID AI", anchor=False)
            st.markdown("<div class='wid-sub'>Sign in to see your cameras and wildlife records.</div>", unsafe_allow_html=True)
        pw = st.text_input("Password", type="password")
        if pw and auth.password_ok(pw):
            st.session_state.update(user="shared-password", role="admin")
            st.rerun()
        elif pw:
            st.error("Wrong password")
        st.stop()
    st.session_state.update(user="local", role="admin", open_mode=True)


def role():
    return st.session_state.get("role", "admin")           # direct page runs (tests) behave like open mode


def user():
    return st.session_state.get("user", "local")


def allowed(action):
    return auth.can(role(), action)


def require(action, message=None):
    if not allowed(action):
        st.warning(message or f"Your role ({role()}) is not allowed to do this. Ask an administrator.")
        st.stop()


def check(action, message=None):
    """Like require() but never stops the script, so other tabs on the page still render. Returns True when allowed."""
    if allowed(action):
        return True
    st.warning(message or f"Your role ({role()}) is not allowed to do this. Ask an administrator.")
    return False


def sidebar_user():
    if user() == "local":                      # open mode: no accounts, nothing to show
        return
    with st.sidebar:
        st.markdown(f"**{user()}** · {role()}")
        if st.session_state.get("user") not in (None, "local") and st.button("Sign out"):
            for k in ("user", "role"):
                st.session_state.pop(k, None)
            st.rerun()


# ---------------------------------------------------------------- misc helpers
def is_demo():
    return int(st.session_state.get("is_demo", config.DEMO_MODE))


def now():
    return datetime.now().astimezone().isoformat()


def safe_id(text):
    return re.sub(r"[^A-Za-z0-9_-]", "_", text.strip())[:64]


@st.cache_resource(show_spinner="Loading detector (first run downloads weights)...")
def load_detector():
    from src.detect import TigerDetector
    return TigerDetector()


@st.cache_resource(show_spinner="Loading re-ID model and gallery embeddings...")
def load_reid():
    from src.reid import TigerReidentifier
    return TigerReidentifier()


def annotate(image, rows):
    out = cv2.cvtColor(np.array(image), cv2.COLOR_RGB2BGR)
    for det, match in rows:
        x1, y1, x2, y2 = det["box"]
        color = (30, 180, 70) if match["tiger_id"] != "UNKNOWN" else (0, 170, 255)
        cv2.rectangle(out, (x1, y1), (x2, y2), color, 3)
        cv2.putText(out, f"{match['tiger_id']} | det {det['score']:.2f}", (x1, max(24, y1 - 8)), cv2.FONT_HERSHEY_SIMPLEX, 0.65, color, 2)
    return cv2.cvtColor(out, cv2.COLOR_BGR2RGB)


def detection_sidebar():
    """Model controls used on the detection / tiger pages. Defaults come from config (editable in Settings)."""
    from src.profile_db import list_cameras
    with st.sidebar:
        st.header("Detection settings")
        det_thr = st.slider("Detector threshold", 0.05, 0.9, float(config.DETECT_THRESHOLD), 0.05)
        reid_thr = st.slider("Re-ID similarity threshold", 0.3, 0.99, float(config.REID_THRESHOLD), 0.01,
                             help="Uncalibrated default. Run scripts/evaluate_reid.py to choose a value.")
        reid_margin = st.slider("Re-ID margin over 2nd candidate", 0.0, 0.2, float(config.REID_MARGIN), 0.005)
        camera_id = st.selectbox("Camera (for saved sightings)", [None] + [c["camera_id"] for c in list_cameras()])
        save_ok = st.checkbox("Save sightings to database", value=True)
    return det_thr, reid_thr, reid_margin, camera_id, save_ok
