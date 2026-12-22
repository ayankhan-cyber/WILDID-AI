"""WildID-AI entry point: `python app.py` or `streamlit run app.py`. Pages live in views/."""
import sys
from pathlib import Path

import streamlit as st
from streamlit.runtime.scriptrunner import get_script_run_ctx

# `python app.py` (or the IDE Run button) re-launches this file through Streamlit.
if get_script_run_ctx() is None:
    from streamlit.web import cli as stcli
    sys.argv = ["streamlit", "run", str(Path(__file__).resolve())]
    sys.exit(stcli.main())

st.set_page_config(page_title="WildID AI", page_icon="🐅", layout="wide")

from src import ui

ui.page_setup(bar=False)
ui.login_gate()

PAGES = {
    "Overview": [
        st.Page("views/overview.py", title="Overview: Map & Analysis", icon=":material/dashboard:", default=True),
    ],
    "Live": [
        st.Page("views/detection.py", title="Live Detection", icon=":material/sensors:"),
        st.Page("views/tiger.py", title="Individual Animals", icon=":material/pets:"),
    ],
    "Records": [
        st.Page("views/records.py", title="Previous Data", icon=":material/folder_open:"),
        st.Page("views/directory.py", title="Animal Profiles", icon=":material/menu_book:"),
        st.Page("views/sightings.py", title="Sightings & History", icon=":material/history:"),
    ],
    "Operations": [
        st.Page("views/cameras.py", title="Camera Management", icon=":material/videocam:"),
        st.Page("views/alerts.py", title="Alert Center", icon=":material/notifications_active:"),
    ],
    "Admin": [
        st.Page("views/settings.py", title="Settings & Users", icon=":material/settings:"),
    ],
}
st.logo(str(Path(__file__).parent / "assets" / "logo.svg"), size="large")
page = st.navigation(PAGES)
ui.sidebar_user()
page.run()
