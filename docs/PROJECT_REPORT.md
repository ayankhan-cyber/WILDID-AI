# WildID-AI: Project Report (brief, workflow se status tak)

Date: 2026-12-22 | Branch: `dev/platform-redesign` (sab uncommitted) | Tests: 75 pytest + 11 e2e pass

## 1. Yeh kya hai
Tiger (aur baaki jaanvar) detect karne, tiger ko stripes se pehchaanne, camera location ke hisaab se nearby gaon ko SOS alert bhejne wala platform. Alert insaan ke approve karne ke baad hi jaata hai.

## 2. Workflow (input se output tak)
1. **Input:** photo upload / camera snapshot / video / camera folder / phone IP camera URL / webcam.
2. **Detection:** OWLv2 (text-prompt based) animal ka box dhundta hai. "Tigers only" ya "All enabled species".
3. **Re-ID (sirf tiger):** crop -> DINOv2 embedding -> gallery se compare (threshold + margin). Result: `TGR-xxx` ya `UNKNOWN`. Kam bharosa = UNKNOWN.
4. **Naya tiger:** monitor naya ID (`TGR-001...`, status auto-unverified) aur naya folder banata hai. Purana tiger: photo `pending` mein, reviewer approve kare tab gallery mein jaati hai.
5. **Location:** camera ki coordinates, ya photo ka EXIF GPS, ya haath se daali hui. Kuch nahi hai to location blank, banayi nahi jaati.
6. **Save:** sighting database mein (species, tiger ID, camera, time, confidence, verification = unverified).
7. **Distance:** camera se har gaon tak. RED <= 2 km, YELLOW <= 5 km (Settings se badal sakte hain).
8. **Alert:** pending banta hai (duplicate cooldown 30 min / camera+gaon 10 min). Officer **Approve** kare tab Telegram / Twilio SMS + Hindi voice call (RED) / webhook se jaata hai. Default **dry-run**: kuch asli nahi jaata jab tak `ALERTS_LIVE=1` aur credentials na ho.
9. **Review:** har automatic tiger ID reviewer ke queue mein: Confirm / Not this tiger / Reassign. Sab audit log mein.
10. **Output:** Dashboard, Live Map, Directory, History, Analytics (CSV, PDF), GeoJSON export.

## 3. App ke 11 pages
Overview (summary, live map, analysis, reports in one page) | Live Detection (live cameras only; start/stop; tiger reference photos/video) | Individual Animals | Previous Data (folders: every species, and one folder per tiger, with coordinates) | Animal Profiles | Sightings & History | Camera Management | Alert Center | Settings & Users.

## 4. Technology
Python 3.14, Streamlit multipage, SQLite, PyTorch (CUDA, RTX 5050), OWLv2, DINOv2, folium/Leaflet (Esri tiles, API key nahi chahiye), OpenCV, fpdf2, pytest.
Run: `.\venv\Scripts\python.exe app.py`. Credentials sirf environment variables se (`TELEGRAM_BOT_TOKEN`, `TWILIO_*`, `ALERT_WEBHOOK_URL`, `ALERTS_LIVE`).

## 5. Security
Login (PBKDF2) + roles admin / officer / viewer. Viewer ko coordinates aur export nahi. Audit log. Koi key code mein nahi. Aakhri admin hataya nahi ja sakta. **Risk:** pehla admin banne tak sab admin (banner dikhta hai).

## 6. Kya genuinely test hua
- Alerts dry-run, approval, cooldown, retry. Review flow. Roles. Camera status (jhootha "online" nahi). Area report (confirmed vs automatic). Reports CSV/PDF. Settings validation. Pehla admin UI se. Poori app teeno roles mein.
- Asli Chrome mein: Dashboard aur Live Map.
- Ek asli tiger photo par detector 0.86 score ke saath sahi box (pichhle phase mein).

## 7. Kya validate NAHI hua
| Cheez | Sach |
|---|---|
| Re-ID accuracy | Tiger data par train/evaluate nahi hua. Match sirf candidate. |
| Baaki species detection | Zero-shot, kisi asli jaanvar photo par nahi chala. |
| Photo -> save -> alert UI flow, video, monitor, asli camera | Asli data/hardware ke saath nahi chala. |
| Asli SMS / Telegram / Twilio | Kabhi nahi bheja. |
| Villager silent-phone SOS app | Bana hi nahi. |
| Baaki 9 pages browser mein | Sirf headless tests. |
| Map | Regions circle hain, polygon nahi; Esri free tiles. |

## 8. Is phase mein mile aur fix hue bugs
Viewer ko tabs gayab; GPS default 20/79; time-zone se galat count; last admin hat sakta tha; date filter; camera delete confirmation; deprecated `use_container_width`; Dashboard par code dump.

## 9. Baaki kaam (priority order)
1. Commit + purana toota `.venv` hatana.
2. Asli tiger photo aur phone IP camera se test.
3. Labelled tiger data (jaise ATRW) se Re-ID train + evaluate.
4. Apne phone par ek asli test alert.
5. Polygon regions, sab pages ka ek style, villager SOS Android app.
6. Network par chalane se pehle: pehla admin, HTTPS, backups, phone numbers ka encryption.

Detail: `docs/AUDIT.md` (architecture), `docs/STATUS_REPORT.md` (check results).
