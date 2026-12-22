# WildID-AI status report (full-app check, 2026-12-22)

Branch `dev/platform-redesign` (all work uncommitted; `master` untouched). About 3,200 lines in `src/` + `views/`.

## How it was checked
| Check | Result |
|---|---|
| `pytest` (75 tests: core, alerts/monitor, platform modules, page smoke tests, role tests) | 75 passed |
| `scripts/e2e_check.py` (11 end-to-end checks on a throw-away DB) | 11 passed |
| `compileall` of src, views, app, scripts, tests | ok |
| Whole app rendered through the `st.navigation` router as admin, officer and viewer | no exceptions |
| Real Chrome, demo database: Dashboard, Live Wildlife Map | rendered correctly |
| Secret scan (hard-coded keys/passwords) | none; credentials come from environment variables |
| Linter (pyflakes) | not run, not installed |

## What works (tested)
- 11-page multipage app with role-aware sidebar; viewer/officer/admin permissions; PBKDF2 users; audit log; first-admin creation.
- Alerts: dry-run by default, human approval required, duplicate suppression (cooldowns), retry, history. Approving in dry-run sends nothing.
- Identity review: confirm / reject / reassign, each logged with the before/after ID. New sightings are never auto-verified.
- Camera status is "online" only after a real frame/file read; otherwise "offline" or "not checked".
- Reports: CSV and PDF (PDF validity checked as bytes, not opened in a viewer). GeoJSON/CSV map export with real positions only.
- Map: per-camera activity circles, layer switch, filters, role-protected coordinates.
- Settings with validation (YELLOW >= RED), saved to `data/settings.json`.

## Problems found and fixed during this check
1. `use_container_width` is deprecated and scheduled for removal (date has passed). Replaced with `width="stretch"` in 18 places. Only the three `st_folium` calls keep the old argument, which belongs to another library. Verified by pytest only; not re-checked in the browser.

Earlier in this phase (also fixed, with tests): viewer saw only some tabs (`st.stop()` inside a tab); GPS fields pre-filled with 20/79; wrong "alerts in 24 h" count across time zones; `set_user` saved the change before refusing it (last admin could be removed); sightings date filter; camera delete had no confirmation.

## Not working or not verified (honest list)
| Area | Status |
|---|---|
| Re-ID accuracy | Generic image model, not trained or evaluated on tigers. Matches are candidates only. Needs labelled data (e.g. ATRW) and `scripts/evaluate_reid.py`. |
| Species detection | Zero-shot text prompts; logic unit-tested, model runs, but never tried on a real animal photo. Accuracy per species unknown. |
| Photo upload -> save -> alert (UI flow) | Never run with a real tiger photo (none on disk). |
| Video analysis, monitor subprocess, real camera/RTSP/phone stream | Not run end-to-end. |
| Real SMS / Telegram / Twilio / webhook delivery | Never sent. Alerts are dry-run unless `ALERTS_LIVE=1`. |
| Villager SOS phone app (silent-mode override) | Not built. Needs a separate Android app or Twilio phone calls. |
| Browser check | Only 2 of 11 pages seen in a real browser; the rest are covered by headless tests. |
| Satellite imagery | Esri free tiles, not Mapbox. Regions are circles, not real polygons. |
| Scale | Map loads at most 5,000 records; SQLite with one writer; not load-tested. |

## Risks to know about
- **Open mode:** until the first admin exists, everyone is admin (banner shown on every page). Create the admin before sharing the app.
- Village contact numbers are stored as plain text in the local database (gitignored). Encrypt or restrict the file in production.
- Everything is uncommitted; one disk problem loses it. The broken legacy `.venv` folder is still present.
- No backups, no HTTPS, no rate limiting on login. Fine for local use, not for the internet.

## Suggested next steps (in order)
1. Commit this work on the branch.
2. Test with real data: one real tiger photo through Animal Detection; a phone IP camera through Camera Management.
3. Collect labelled tiger images and evaluate Re-ID before trusting any match.
4. Send one real test message to your own phone/Telegram to prove delivery.
5. Polygon regions (GeoJSON upload), consistent styling on all pages, villager SOS app.
