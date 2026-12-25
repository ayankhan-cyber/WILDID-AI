from pathlib import Path

import pandas as pd
import streamlit as st

import config
from src import profile_db as db
from src import ui
from src.alerts import AlertManager, build_message
from src.geo import villages_in_range

ui.page_setup()
ui.header("Alert Center", "Nothing leaves the system without a person pressing Approve. Test mode never sends real messages.", "village")

am = AlertManager()
chans = ", ".join(c.name for c in am.channels) or "none configured"
if am.live:
    (st.error if am.channels else st.warning)(
        f"Alerts are LIVE (channels: {chans}). Real messages go to villages." if am.channels else "ALERTS_LIVE=1 but no channel is configured.")
else:
    st.caption(f":material/science: **Test mode (dry run):** alerts are logged but nothing is sent. Channels configured: {chans}. "
               "To send for real set ALERTS_LIVE=1 and the channel credentials as environment variables, then restart.")

t_pend, t_hist, t_rules, t_vill = st.tabs(["Pending approval", "History & delivery", "Species rules", "Villages & contacts"])

with t_pend:
    pend = db.pending_alerts()
    if config.ALERT_REQUIRE_APPROVAL:
        st.caption("Approval is ON. Repeated alerts for the same tiger/camera/village are suppressed during the cooldown.")
    if not pend:
        st.success("No alerts waiting.")
    for a in pend:
        with st.container(border=True):
            st.markdown(f"**{a['level']}** · {a['tiger_id']} · {a['village']} · {a['distance_km']:.1f} km · {a['timestamp'][:16].replace('T', ' ')}")
            if a.get("image_path") and Path(a["image_path"]).exists() and Path(a["image_path"]).suffix.lower() in (".jpg", ".jpeg", ".png", ".webp"):
                st.image(a["image_path"], width=320)
            st.code(a["message"])
            if ui.allowed("approve_alert"):
                b1, b2 = st.columns(2)
                if b1.button("Approve & send", key=f"ap{a['id']}", type="primary"):
                    try:
                        res = am.approve(a["id"])
                        db.audit(ui.user(), "alert_approve", f"{a['id']} -> {res['status']}")
                        st.session_state["alert_note"] = f"Alert {a['id']}: {res['status']}" + (f" via {res['channels']}" if res["channels"] else "")
                    except ValueError as exc:
                        st.session_state["alert_note"] = str(exc)
                    st.rerun()
                if b2.button("Reject (false alarm)", key=f"rj{a['id']}"):
                    am.reject(a["id"]); db.audit(ui.user(), "alert_reject", str(a["id"])); st.rerun()
            else:
                st.caption("Your role cannot approve alerts.")
    if st.session_state.get("alert_note"):
        st.info(st.session_state.pop("alert_note"))
    if st.button("Preview a test alert (never sent)"):
        cams, vill = db.list_cameras(), db.list_villages()
        inr = villages_in_range(cams[0], vill) if cams and vill else []
        if inr:
            v, d, lvl = inr[0]
            st.code(build_message({"tiger_id": "TGR-TEST", "camera": cams[0], "timestamp": ui.now(), "identity_reliable": False}, v, d, lvl))
        else:
            st.warning("Need a camera with a village inside the alert radius.")

with t_hist:
    alerts = db.recent_alerts(300)
    if not alerts:
        st.caption("No alerts yet.")
    else:
        df = pd.DataFrame(alerts)
        st.dataframe(df[["id", "timestamp", "status", "level", "tiger_id", "camera_id", "village", "distance_km", "channels", "delivered", "dry_run"]],
                     hide_index=True, width="stretch")
        if ui.allowed("export_data"):
            st.download_button("Download CSV", df.to_csv(index=False), "alerts.csv", "text/csv")
        failed = [a for a in alerts if a["status"] == "failed"]
        if failed and ui.allowed("approve_alert"):
            pick = st.selectbox("Retry a failed alert", [a["id"] for a in failed])
            if st.button("Retry delivery"):
                res = am.retry(pick); db.audit(ui.user(), "alert_retry", str(pick))
                st.info(f"Result: {res['status']}"); st.rerun()

with t_rules:
    st.write("Choose which species warn nearby villages. A species with the rule OFF never creates an alert, however close it is. "
             "Alerts for ON species still wait for human approval.")
    sp_rows = db.list_species()
    df = pd.DataFrame([{"species": s["common_name"], "danger": s.get("danger_level") or "low", "alert villages": bool(s.get("alert_enabled"))} for s in sp_rows])
    if ui.allowed("edit_species"):
        edited = st.data_editor(df, hide_index=True, width="stretch", disabled=["species"], key="rules_editor", column_config={
            "danger": st.column_config.SelectboxColumn("danger", options=["low", "medium", "high"], required=True),
            "alert villages": st.column_config.CheckboxColumn("alert villages")})
        if st.button("Save rules", type="primary"):
            for old, new in zip(df.to_dict("records"), edited.to_dict("records")):
                if old != new:
                    db.set_species_rule(new["species"], new["danger"], new["alert villages"])
                    db.audit(ui.user(), "species_rule", f"{new['species']}: danger {new['danger']}, alert {new['alert villages']}")
            st.success("Rules saved."); st.rerun()
        st.caption("Live Detection alerts every species whose rule is on and that is seen within the alert radius of a village.")
    else:
        st.dataframe(df, hide_index=True, width="stretch")
        st.caption("Only administrators can change these rules.")

with t_vill:
    vill = db.list_villages()
    if vill:
        st.dataframe(pd.DataFrame(vill)[["village_id", "name", "latitude", "longitude", "contact"]], hide_index=True)
    st.caption("Contacts are private. Comma separated: Telegram chat ids and phone numbers like +919876543210 (SMS + Hindi voice call on RED via Twilio).")
    if ui.allowed("manage_cameras"):
        if vill:
            rm = st.selectbox("Remove village", [None] + [v["village_id"] for v in vill],
                              format_func=lambda i: "—" if i is None else next(v["name"] for v in vill if v["village_id"] == i))
            if rm is not None and st.button("Remove"):
                db.delete_village(rm); st.rerun()
        with st.form("village", clear_on_submit=True):
            c1, c2, c3, c4 = st.columns(4)
            vname = c1.text_input("Village name")
            vlat = c2.number_input("Latitude", -90.0, 90.0, None, format="%.5f")
            vlon = c3.number_input("Longitude", -180.0, 180.0, None, format="%.5f")
            vc = c4.text_input("Contacts")
            if st.form_submit_button("Add village") and vname.strip():
                if vlat is None or vlon is None:
                    st.error("Enter the real latitude and longitude. Nothing is assumed.")
                else:
                    db.add_village(vname.strip(), vlat, vlon, vc.strip() or None, ui.is_demo()); st.rerun()
    st.caption(f"RED within {config.RED_ALERT_DISTANCE_KM} km of a camera, YELLOW within {config.YELLOW_ALERT_DISTANCE_KM} km (editable in Settings).")
