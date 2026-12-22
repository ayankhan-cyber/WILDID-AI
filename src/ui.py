"""Shared Streamlit helpers: styling, login, permissions, cached model loaders."""
import re
from datetime import datetime

import cv2
import numpy as np
import streamlit as st

import config
from src import auth, settings
from src.profile_db import init_db

CSS = """<style>
.block-container{padding-top:3.2rem;max-width:1500px}
[data-testid="stSidebar"]{background:#040912;border-right:1px solid #16263a}
[data-testid="stSidebarNav"] a[aria-current="page"]{background:#0d2a2a;border:1px solid #14b8a655;border-radius:10px}
div[data-testid="stVerticalBlockBorderWrapper"]{border-radius:14px;border-color:#1c2e44;background:#08111f}
div[data-testid="stForm"]{border-radius:14px;border-color:#1c2e44;background:#08111f}
.wid-banner{border-radius:12px;padding:14px 20px;margin-bottom:14px;display:flex;gap:14px;align-items:center;font-weight:600}
.wid-red{background:#7a1f1a;color:#fff}.wid-yellow{background:#5a4210;color:#fff}.wid-ok{background:#0d2a2a;color:#5eead4;border:1px solid #14b8a655}
.wid-tag{background:#fff;color:#7a1f1a;border-radius:6px;padding:2px 10px;font-size:13px;font-weight:700}
.wid-card{background:#08111f;border:1px solid #1c2e44;border-radius:14px;padding:14px 16px;margin-bottom:12px}
.wid-card small{color:#9fb3c8}.wid-big{font-size:28px;font-weight:700;line-height:1.1}
.wid-row{display:flex;justify-content:space-between;gap:10px;padding:8px 0;border-bottom:1px solid #1c2e44;font-size:14px}
.wid-dot{display:inline-block;width:9px;height:9px;border-radius:50%;margin-right:8px}
.wid-sub{color:#9fb3c8;margin:-8px 0 14px}
.wid-pills{display:flex;justify-content:flex-end;gap:8px;margin:-6px 0 6px;flex-wrap:wrap}
.wid-pill{background:#0f1b2d;border:1px solid #1c2e44;border-radius:999px;padding:4px 14px;font-size:13px;font-weight:600;color:#e6edf3}
.wid-pill.on{background:#059669;border-color:#10b981;color:#fff;box-shadow:0 0 14px #10b98155}
.wid-pill.warn{background:#3a2a08;border-color:#f59e0b88;color:#fbbf24}
.wid-sec{display:flex;align-items:center;gap:10px;font-size:22px;font-weight:700;margin:2px 0 12px}
.wid-sec span{color:#14b8a6}
.wid-item{background:#0b1626;border:1px solid #16263a;border-radius:12px;padding:12px 14px;margin-bottom:10px;display:flex;gap:14px}
.wid-item .t{min-width:62px;color:#9fb3c8;font-size:13px}.wid-item b{font-size:15px}.wid-item .d{color:#9fb3c8;font-size:13px}
.lvl{display:inline-block;border-radius:999px;padding:1px 12px;font-size:12px;font-weight:700;margin-bottom:4px}
.lvl-RED{background:#4a1519;color:#f87171;border:1px solid #f8717166}.lvl-YELLOW{background:#3a2a08;color:#fbbf24;border:1px solid #fbbf2466}
.lvl-OK{background:#0d2a2a;color:#5eead4;border:1px solid #5eead466}
.sp-pill{display:inline-block;border-radius:999px;padding:2px 12px;font-size:12px;font-weight:700;background:#2563eb;color:#fff;margin-right:6px}
.cf-pill{display:inline-block;border-radius:999px;padding:2px 10px;font-size:12px;font-weight:700;color:#fff}
</style>"""


def status_bar():
    """Honest top-right status pills: they show real state (alert mode, monitor), never decoration."""
    import os
    from src.procs import monitor_pid
    live = os.getenv("ALERTS_LIVE") == "1"
    mon = monitor_pid() is not None
    pills = [f"<span class='wid-pill {'warn' if live else ''}'>Alerts: {'LIVE' if live else 'DRY-RUN'}</span>",
             f"<span class='wid-pill {'on' if mon else ''}'>Monitor: {'RUNNING' if mon else 'stopped'}</span>",
             f"<span class='wid-pill'>{user()} · {role()}</span>"]
    st.markdown("<div class='wid-pills'>" + "".join(pills) + "</div>", unsafe_allow_html=True)


def section(icon, title):
    st.markdown(f"<div class='wid-sec'><span>{icon}</span>{title}</div>", unsafe_allow_html=True)


def page_setup(bar=True):
    init_db()
    settings.apply()
    st.markdown(CSS, unsafe_allow_html=True)
    if bar:
        status_bar()


def header(title, subtitle=""):
    if st.session_state.get("open_mode"):
        st.warning("Open mode: no user accounts exist, so everyone using this app is an administrator. "
                   "Create an administrator in Settings & Users before sharing access.")
    st.title(title)
    if subtitle:
        st.markdown(f"<div class='wid-sub'>{subtitle}</div>", unsafe_allow_html=True)


# ---------------------------------------------------------------- login / roles
def login_gate():
    """Stops the script until the visitor is signed in. Open mode (no users, no password) is flagged, never silent."""
    if st.session_state.get("user"):
        return
    if auth.users_exist():
        st.title("🐅 WildID AI")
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
        st.title("🐅 WildID AI")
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
    with st.sidebar:
        st.markdown(f"**{user()}** · {role()}")
        if st.session_state.get("open_mode"):
            st.caption("⚠ Open mode: no users exist. Create an administrator in Settings.")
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
