"""End-to-end check on a throwaway database: alerts (dry-run), review flow, roles, first-admin creation. Run: python scripts/e2e_check.py"""
import tempfile, pathlib, sys
ROOT = pathlib.Path(__file__).resolve().parent.parent; sys.path.insert(0, str(ROOT))
import config
d = pathlib.Path(tempfile.mkdtemp()); config.DATABASE_PATH = d / "e2e.db"
from streamlit.testing.v1 import AppTest
from src import profile_db as db, auth
from src.alerts import AlertManager
from src.geo import villages_in_range
from datetime import datetime
db.init_db()
res = {}
def ok(name, cond, extra=""): res[name] = "PASS" if cond else "FAIL " + str(extra); print(f"{res[name]:5} {name} {extra if not cond else ''}")

db.upsert_camera("C1","Gate",20.0,79.0,1,None); db.add_village("Vill",20.01,79.0,"+910000000000",1)
cam = db.list_cameras()[0]; v = db.list_villages()
am = AlertManager()
ok("alerts default to dry-run", not am.live)
ev = {"tiger_id":"TGR-001","camera":cam,"timestamp":datetime.now().astimezone().isoformat(),"image_path":None,"identity_reliable":False}
recs = am.dispatch(ev, villages_in_range(cam, v))
ok("alert created pending (needs approval)", recs and db.pending_alerts())
r2 = am.dispatch(ev, villages_in_range(cam, v))
ok("duplicate suppressed by cooldown", not r2)
r = am.approve(db.pending_alerts()[0]["id"])
ok("approve in dry-run sends nothing real", r["status"] in ("dry_run","sent_dry","dry-run") or "dry" in str(r), r)
# whole app through the router, every role
for role in ("admin","officer","viewer"):
    at = AppTest.from_file(str(ROOT) + "/app.py", default_timeout=90)
    at.session_state["user"]="t"; at.session_state["role"]=role
    at.run()
    ok(f"router renders ({role})", not at.exception, [e.value for e in at.exception])
# alerts page approve flow
db.save_alert  # exists
sid = db.save_sighting({"tiger_id":"TGR-001","camera_id":"C1","timestamp":ev["timestamp"],"image_path":"x","confidence":.9,"similarity":.5,"source":"image","is_demo":1,"species":"Tiger"})
at = AppTest.from_file(str(ROOT) + "/views/tiger.py", default_timeout=60); at.run()
btn=[b for b in at.button if b.label=="Confirm"]
ok("review queue shows the unverified sighting", len(btn)==1)
btn[0].click(); at.run()
ok("confirm click verifies + audit entry", db.get_sighting(sid)["verification_status"]=="verified" and any(a["action"]=="identity_approve" for a in db.recent_audit()))
# viewer cannot review
at = AppTest.from_file(str(ROOT) + "/views/tiger.py", default_timeout=60); at.session_state["role"]="viewer"; at.run()
ok("viewer has no review/approve buttons", not [b for b in at.button if b.label in ("Confirm","Reassign","Not this tiger")])
# first admin creation + login
at = AppTest.from_file(str(ROOT) + "/views/settings.py", default_timeout=60); at.run()
at.text_input[0].set_value("boss"); at.text_input[1].set_value("longpassword1")
[b for b in at.button if b.label=="Create administrator"][0].click(); at.run()
ok("first admin created from UI", auth.users_exist() and auth.authenticate("boss","longpassword1")=="admin")
