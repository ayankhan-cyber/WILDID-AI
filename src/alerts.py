"""Alert composition and delivery.

Safety defaults: DRY-RUN unless ALERTS_LIVE=1, and (config.ALERT_REQUIRE_APPROVAL) a person must approve each alert
in the dashboard before it is sent.
"""
import base64
import json
import os
import urllib.parse
import urllib.request
from datetime import datetime, timedelta
from xml.sax.saxutils import escape

import config
from src import profile_db as db

ADVICE_EN = {"RED": "DANGER: stay indoors, keep children and livestock inside, do not go to the forest edge. Inform the forest department.",
             "YELLOW": "CAUTION: avoid forest edges and travelling alone, especially at dawn, dusk and night."}
ADVICE_HI = {"RED": "खतरा: घर के अंदर रहें, बच्चों और पशुओं को अंदर रखें, जंगल के किनारे न जाएं। वन विभाग को सूचित करें।",
             "YELLOW": "सावधानी: जंगल के किनारे और अकेले यात्रा से बचें, खासकर सुबह-शाम और रात में।"}
FOREST = "Forest Department"
HI_NAME = {"Tiger": "बाघ", "Leopard": "तेंदुआ", "Lion": "शेर", "Elephant": "हाथी", "Bear": "भालू", "Wild boar": "जंगली सूअर"}


def _species(ev):
    return ev.get("species") or "Tiger"


def _hi(ev):
    return HI_NAME.get(_species(ev), _species(ev))    # unknown species keep their English name rather than a guessed translation


def _who(ev, mark):
    """Individual's ID plus an 'unverified' mark. A species-only label ('Elephant') has no ID to verify."""
    if ev["tiger_id"] == _species(ev):
        return ""
    return ev["tiger_id"] + ("" if ev.get("identity_reliable") else mark)


def build_message(ev: dict, village: dict, distance_km: float, level: str) -> str:
    tiger = _who(ev, " (identity unverified)")
    sp, hi = _species(ev), _hi(ev)
    maps = ""
    cam = ev["camera"]
    if cam.get("latitude") is not None:
        maps = f"\nMap: https://maps.google.com/?q={cam['latitude']:.5f},{cam['longitude']:.5f}"
    when = ev["timestamp"][:16].replace("T", " ")
    return (f"[{level}] {sp} alert - {village['name']}\n"
            f"{sp}: {tiger or 'seen (individual not identified)'}\nSeen by camera: {cam.get('name') or cam['camera_id']} at {when}\n"
            f"Distance from {village['name']}: {distance_km:.1f} km{maps}\n{ADVICE_EN[level]}\n\n"
            f"[{level}] {hi} चेतावनी - {village['name']}\n{hi}: {tiger or 'देखा गया (व्यक्तिगत पहचान नहीं)'}\nकैमरा: {cam.get('name') or cam['camera_id']}, समय {when}\n"
            f"गाँव से दूरी: {distance_km:.1f} किमी\n{ADVICE_HI[level]}")


def build_sms(ev: dict, village_name: str, distance_km: float, level: str) -> str:
    """Compact bilingual text for SMS (long Hindi messages split into many costly segments)."""
    tiger = _who(ev, "?")
    cam = ev["camera"]
    link = f" https://maps.google.com/?q={cam['latitude']:.4f},{cam['longitude']:.4f}" if cam.get("latitude") is not None else ""
    act = "घर के अंदर रहें, बच्चे-पशु अंदर रखें" if level == "RED" else "जंगल किनारे न जाएं"
    return f"[{level}] {_hi(ev)}{(' ' + tiger) if tiger else ''}, {village_name} से {distance_km:.1f}km. {act}.{link}"


def build_voice(village_name: str, distance_km: float, species: str = "Tiger") -> str:
    """Short Hindi text for an automated phone call."""
    hi = HI_NAME.get(species, species)
    return (f"{hi} चेतावनी। {village_name} से लगभग {distance_km:.1f} किलोमीटर दूर {hi} देखा गया है। "
            "कृपया घर के अंदर रहें। बच्चों और पशुओं को अंदर रखें। जंगल के किनारे न जाएं।")


def split_contacts(text):
    return [c.strip() for c in (text or "").split(",") if c.strip()]


def is_phone(contact):
    return contact.startswith("+") and contact[1:].isdigit()


def _post(url, data: bytes, headers):
    req = urllib.request.Request(url, data=data, headers=headers)
    with urllib.request.urlopen(req, timeout=15) as r:
        return 200 <= r.status < 300


class TelegramChannel:
    name = "telegram"
    def __init__(self):
        self.token, self.default_chat = os.getenv("TELEGRAM_BOT_TOKEN"), os.getenv("TELEGRAM_CHAT_ID")
    def available(self): return bool(self.token)
    def send(self, text, village, level=None, voice=None, short=None):
        contacts = split_contacts(village.get("contact"))
        chats = [c for c in contacts if not is_phone(c)] or ([self.default_chat] if self.default_chat and not contacts else [])
        ok = False
        for chat in chats:
            body = urllib.parse.urlencode({"chat_id": chat, "text": text}).encode()
            ok |= _post(f"https://api.telegram.org/bot{self.token}/sendMessage", body,
                        {"Content-Type": "application/x-www-form-urlencoded"})
        return ok


class TwilioChannel:
    """SMS to every +phone contact; on RED also an automated Hindi voice call."""
    name = "twilio"
    def __init__(self):
        self.sid, self.token, self.sender = (os.getenv("TWILIO_ACCOUNT_SID"), os.getenv("TWILIO_AUTH_TOKEN"), os.getenv("TWILIO_FROM"))
        self.calls = os.getenv("TWILIO_CALL", "1") != "0"
    def available(self): return bool(self.sid and self.token and self.sender)
    def _call(self, path, fields):
        auth = base64.b64encode(f"{self.sid}:{self.token}".encode()).decode()
        return _post(f"https://api.twilio.com/2010-04-01/Accounts/{self.sid}/{path}.json",
                     urllib.parse.urlencode(fields).encode(),
                     {"Authorization": f"Basic {auth}", "Content-Type": "application/x-www-form-urlencoded"})
    def send(self, text, village, level=None, voice=None, short=None):
        ok = False
        for phone in (c for c in split_contacts(village.get("contact")) if is_phone(c)):
            ok |= self._call("Messages", {"To": phone, "From": self.sender, "Body": (short or text)[:1000]})
            if level == "RED" and voice and self.calls:
                twiml = f'<Response><Say language="hi-IN" voice="Polly.Aditi">{escape(voice)}</Say></Response>'
                ok |= self._call("Calls", {"To": phone, "From": self.sender, "Twiml": twiml})
        return ok


class WebhookChannel:
    name = "webhook"
    def __init__(self): self.url = os.getenv("ALERT_WEBHOOK_URL")
    def available(self): return bool(self.url)
    def send(self, text, village, level=None, voice=None, short=None):
        payload = json.dumps({"text": text, "village": village["name"], "contact": village.get("contact"),
                              "level": level, "voice": voice}).encode()
        return _post(self.url, payload, {"Content-Type": "application/json"})


class AlertManager:
    def __init__(self, live=None, channels=None, cooldown_min=None, db_path=None,
                 require_approval=None, forest_contacts=None):
        self.live = (os.getenv("ALERTS_LIVE") == "1") if live is None else live
        self.channels = [c for c in (channels or [TelegramChannel(), TwilioChannel(), WebhookChannel()]) if c.available()]
        self.cooldown, self.db_path = timedelta(minutes=config.ALERT_COOLDOWN_MIN if cooldown_min is None else cooldown_min), db_path
        self.camera_cooldown = timedelta(minutes=config.ALERT_CAMERA_COOLDOWN_MIN)
        self.operator_contacts = os.getenv("OPERATOR_CONTACTS", "")
        self.require_approval = config.ALERT_REQUIRE_APPROVAL if require_approval is None else require_approval
        self.forest_contacts = os.getenv("FOREST_DEPT_CONTACTS", "") if forest_contacts is None else forest_contacts

    def _cooling(self, tiger_id, camera_id, village, now):
        last = db.last_alert_time(tiger_id, camera_id, village, self.db_path)
        if last and now - datetime.fromisoformat(last) < self.cooldown:
            return True
        # same camera + village is suppressed too, whatever the tiger is called (stops a re-named tiger from re-alerting)
        last = db.last_camera_alert_time(camera_id, village, self.db_path)
        return bool(last) and now - datetime.fromisoformat(last) < self.camera_cooldown

    def _deliver(self, text, recipient, level, voice, short=None):
        sent = []
        if self.live:
            for ch in self.channels:
                try:
                    if ch.send(text, recipient, level, voice, short):
                        sent.append(ch.name)
                except Exception as exc:       # one failing channel must not stop the others
                    print(f"[alert] {ch.name} failed: {exc}")
        return sent

    def _log(self, ev, village, level, status, sent):
        config.LOGS_DIR.mkdir(parents=True, exist_ok=True)
        with open(config.LOGS_DIR / "alerts.log", "a", encoding="utf-8") as f:
            f.write(f"{ev['timestamp']} {status.upper()} {'LIVE' if self.live else 'DRY'} {level} {village} {ev['tiger_id']} sent={sent}\n")

    def dispatch(self, ev: dict, villages_in_range) -> list[dict]:
        """ev: tiger_id, camera(dict), timestamp(iso), image_path, identity_reliable. Returns alert records."""
        now, records = datetime.fromisoformat(ev["timestamp"]), []
        targets = [(v, d, lvl, v) for v, d, lvl in villages_in_range if lvl in ("RED", "YELLOW")]
        reds = [t for t in targets if t[2] == "RED"]
        if reds and split_contacts(self.forest_contacts):      # RED also escalates to the forest department
            _, dist, _, red_village = reds[0]
            forest = {"name": FOREST, "contact": self.forest_contacts}
            targets.append((forest, dist, "RED", red_village))
        for recipient, dist, level, subject in targets:
            if self._cooling(ev["tiger_id"], ev["camera"]["camera_id"], recipient["name"], now):
                continue
            text = build_message(ev, subject, dist, level)
            if recipient["name"] == FOREST:
                text = f"[Forest Department copy]\n{text}"
            voice = build_voice(subject["name"], dist, _species(ev))
            short = build_sms(ev, subject["name"], dist, level)
            if self.require_approval:
                status, sent = "pending", []
            else:
                sent = self._deliver(text, recipient, level, voice, short)
                status = "sent" if sent else ("dry_run" if not self.live else "failed")
            rec = {"timestamp": ev["timestamp"], "tiger_id": ev["tiger_id"], "camera_id": ev["camera"]["camera_id"],
                   "village": recipient["name"], "distance_km": dist, "level": level, "message": text,
                   "channels": ",".join(sent), "delivered": int(bool(sent)), "dry_run": int(not self.live),
                   "image_path": ev.get("image_path"), "status": status, "short_message": short}
            rec["id"] = db.save_alert(rec, self.db_path)
            records.append(rec)
            self._log(ev, recipient["name"], level, status, sent)
        pending = [r for r in records if r["status"] == "pending"]
        if pending:
            self.notify_operator(ev, pending)
        return records

    def notify_operator(self, ev, pending):
        """Tell the person who approves SOS that something is waiting (otherwise it sits unseen in the dashboard)."""
        if not split_contacts(self.operator_contacts):
            return False
        worst = "RED" if any(r["level"] == "RED" for r in pending) else "YELLOW"
        url = os.getenv("DASHBOARD_URL", "")
        text = (f"[{worst}] SOS waiting for approval: {ev['tiger_id']} at {ev['camera'].get('name') or ev['camera']['camera_id']}, "
                f"{len(pending)} message(s) to {', '.join(sorted({r['village'] for r in pending}))}. Open the dashboard and Approve or Reject. {url}")
        voice = "बाघ चेतावनी। एसओएस की मंज़ूरी का इंतज़ार है। कृपया डैशबोर्ड खोलें।"
        ok = False
        for ch in self.channels:                       # operator pings are internal, so they do not need ALERTS_LIVE
            try:
                ok |= bool(ch.send(text, {"name": "Operator", "contact": self.operator_contacts}, worst, voice, text[:300]))
            except Exception as exc:
                print(f"[alert] operator ping via {ch.name} failed: {exc}")
        return ok

    def expire_pending(self, now=None):
        """Expire stale unapproved alerts; optionally auto-send RED ones nobody answered. Returns (expired, auto_sent)."""
        now = now or datetime.now().astimezone()
        expired = auto = 0
        for row in db.pending_alerts(self.db_path):
            age = now - datetime.fromisoformat(row["timestamp"])
            if row["level"] == "RED" and config.ALERT_AUTO_APPROVE_RED_MIN and age >= timedelta(minutes=config.ALERT_AUTO_APPROVE_RED_MIN) \
                    and age < timedelta(minutes=config.ALERT_PENDING_EXPIRE_MIN):
                self.approve(row["id"], now=now); auto += 1
            elif age >= timedelta(minutes=config.ALERT_PENDING_EXPIRE_MIN):
                db.set_alert_result(row["id"], "expired", "", 0, int(not self.live), self.db_path); expired += 1
        return expired, auto

    def _recipient(self, name):
        if name == FOREST:
            return {"name": FOREST, "contact": self.forest_contacts}
        return next((v for v in db.list_villages(self.db_path) if v["name"] == name), {"name": name, "contact": None})

    def retry(self, alert_id) -> dict:
        """Re-send an alert whose delivery failed."""
        return self.approve(alert_id, allow_failed=True)

    def approve(self, alert_id, now=None, allow_failed=False) -> dict:
        """Send a pending alert (person pressed 'Approve & send')."""
        row = db.get_alert(alert_id, self.db_path)
        if not row or row["status"] not in (("pending", "failed") if allow_failed else ("pending",)):
            raise ValueError("Alert is not pending" if not allow_failed else "Only failed alerts can be retried")
        now = now or datetime.now().astimezone()
        if now - datetime.fromisoformat(row["timestamp"]) >= timedelta(minutes=config.ALERT_PENDING_EXPIRE_MIN):
            db.set_alert_result(alert_id, "expired", "", 0, int(not self.live), self.db_path)
            raise ValueError(f"This alert is older than {config.ALERT_PENDING_EXPIRE_MIN} minutes and has expired; it would be stale.")
        voice = build_voice(row["village"] if row["village"] != FOREST else "आपके क्षेत्र", row["distance_km"] or 0.0)
        sent = self._deliver(row["message"], self._recipient(row["village"]), row["level"], voice, row.get("short_message"))
        status = "sent" if sent else ("dry_run" if not self.live else "failed")
        db.set_alert_result(alert_id, status, ",".join(sent), int(bool(sent)), int(not self.live), self.db_path)
        self._log({"timestamp": row["timestamp"], "tiger_id": row["tiger_id"]}, row["village"], row["level"], status, sent)
        return db.get_alert(alert_id, self.db_path)

    def reject(self, alert_id):
        db.set_alert_result(alert_id, "rejected", "", 0, int(not self.live), self.db_path)


def events_for_sightings(sightings, camera, timestamp, image_path=None, db_path=None):
    """One alert event per species whose rule says 'alert' and whose sighting is inside an alert radius.

    Species with the rule switched off (deer, birds ...) never produce an event, however close they are.
    """
    best = {}
    for r in sightings:
        sp = r.get("species") or "Tiger"
        if r.get("alert_level") not in ("RED", "YELLOW") or not db.species_alert_enabled(sp, db_path):
            continue
        if sp not in best or (r.get("confidence") or 0) > (best[sp].get("confidence") or 0):
            best[sp] = r
    events = []
    for sp, r in best.items():
        label = r.get("tiger_id") or sp
        events.append({"tiger_id": label, "species": sp, "camera": camera, "timestamp": timestamp,
                       "image_path": image_path, "identity_reliable": False})
    return events
