import pandas as pd
import streamlit as st

import config
from src import auth, settings
from src import profile_db as db
from src import ui

ui.page_setup()
ui.header("Settings & Users", "Thresholds, accounts, roles and the audit log.", "owl")

t_users, t_thr, t_sys, t_audit = st.tabs(["Users & roles", "Thresholds", "System", "Audit log"])

with t_users:
    if not auth.users_exist():
        st.warning("No user accounts exist, so the app is in open mode. Create the first administrator now.")
        with st.form("first"):
            u = st.text_input("Username")
            p = st.text_input("Password (min 8 characters)", type="password")
            if st.form_submit_button("Create administrator"):
                try:
                    auth.create_user(u, p, "admin"); db.audit(u, "first_admin_created")
                    st.session_state.update(user=u.strip(), role="admin"); st.session_state.pop("open_mode", None)
                    st.rerun()
                except ValueError as exc:
                    st.error(str(exc))
    else:
        if ui.check("manage_users"):
            users = auth.list_users()
            st.dataframe(pd.DataFrame(users), hide_index=True)
            with st.form("newuser", clear_on_submit=True):
                a, b, c = st.columns(3)
                u = a.text_input("New username")
                p = b.text_input("Password (min 8)", type="password")
                r = c.selectbox("Role", list(auth.ROLES))
                if st.form_submit_button("Create user"):
                    try:
                        auth.create_user(u, p, r); db.audit(ui.user(), "user_create", f"{u} ({r})"); st.rerun()
                    except Exception as exc:
                        st.error(str(exc))
            with st.form("edituser"):
                a, b, c = st.columns(3)
                who = a.selectbox("User", [x["username"] for x in users])
                role = b.selectbox("Role", ["(unchanged)"] + list(auth.ROLES))
                act = c.selectbox("Active", ["(unchanged)", "yes", "no"])
                newpw = st.text_input("New password (optional)", type="password")
                if st.form_submit_button("Update"):
                    try:
                        auth.set_user(who, None if role == "(unchanged)" else role, None if act == "(unchanged)" else act == "yes", newpw or None)
                        db.audit(ui.user(), "user_update", who); st.rerun()
                    except Exception as exc:
                        st.error(str(exc))
    st.caption("Roles: admin = everything; officer = detection, review, alerts, cameras, exports; viewer = read-only without coordinates.")

with t_thr:
    if ui.check("edit_settings"):
        cur = {k: getattr(config, k) for k in settings.EDITABLE}
        new = {}
        cols = st.columns(2)
        for i, (k, (typ, lo, hi)) in enumerate(settings.EDITABLE.items()):
            new[k] = cols[i % 2].number_input(k, typ(lo), typ(hi), typ(cur[k]), step=(0.01 if typ is float else 1))
        new["ALERT_REQUIRE_APPROVAL"] = st.checkbox("Require human approval before any alert is sent", value=bool(config.ALERT_REQUIRE_APPROVAL))
        if not new["ALERT_REQUIRE_APPROVAL"]:
            st.warning("Without approval a false detection can alert a whole village.")
        if st.button("Save settings", type="primary"):
            try:
                settings.save(new); db.audit(ui.user(), "settings_save"); st.success("Saved and applied.")
            except ValueError as exc:
                st.error(str(exc))

with t_sys:
    st.checkbox("Mark newly saved data as demo/sample", value=bool(ui.is_demo()), key="is_demo")
    import os
    st.write("Credentials are read from environment variables only (never stored here):")
    st.table(pd.DataFrame([{"variable": v, "set": "yes" if os.getenv(v) else "no"} for v in
                           ["ALERTS_LIVE", "TELEGRAM_BOT_TOKEN", "TWILIO_ACCOUNT_SID", "TWILIO_AUTH_TOKEN", "ALERT_WEBHOOK_URL", "WILDID_PASSWORD"]]))
    st.write(f"Database: `{config.DATABASE_DIR}`")

with t_audit:
    if ui.check("manage_users"):
        rows = db.recent_audit(300)
        if rows:
            st.dataframe(pd.DataFrame(rows), hide_index=True, width="stretch")
        else:
            st.caption("No entries yet.")
