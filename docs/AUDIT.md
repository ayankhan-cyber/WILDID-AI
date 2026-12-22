# WildID-AI audit (Phase 1)

Checkpoint commit: `b45f4ed` on branch `dev/platform-redesign` (`master` untouched).

## What exists and genuinely works (tested)
| Area | Evidence |
|---|---|
| Tiger detection (OWLv2, zero-shot) | Ran on a real tiger photo: box correct, score 0.86. Not validated on a labelled set, night/IR or video. |
| IoU tracker, per-track aggregation | Unit tests with a fake detector. Never run on real footage. |
| Gallery embeddings cache, open-set matching | Unit tests. Real quality unknown (see below). |
| SQLite layer, alerts, approval, expiry, cooldowns, merge, EXIF GPS, map | 38 unit tests; map and pages rendered in a real browser with sample data. |
| Dashboard | Single long page (replaced in Phase 2/3). |

## What is NOT working / not validated
1. **Individual tiger Re-ID is not reliable.** The default encoder is generic DINOv2; random-noise images scored ~0.99 similarity. The 0.92 threshold is a guess. `scripts/train_reid.py` and `scripts/evaluate_reid.py` exist but have never been run: there is no training data on this machine.
2. **Only tigers are detected.** The detector prompt is hard-coded to "tiger"; no species list, no unknown-animal handling (Phase 5).
3. **No real live camera was ever connected.** Camera "online" status was never checked, only configured (Phase 7).
4. **No real SMS / call / Telegram delivery was ever executed** (no credentials). Channels are written but unproven.
5. **No roles or users**, only an optional shared password.
6. **No areas, species table, identity-review records, audit log, model-version records** in the database.
7. Reports/exports: CSV only in a few tables; no PDF.

## Weaknesses found (and status)
- Duplicate/hard-coded values: thresholds were duplicated in `app.py` and `config.py` -> fixed (config is the single source).
- `data/` and `database/*.db` are git-ignored on purpose (sensitive coordinates).
- Sightings had no species field, no verification status -> added in Phase 2/3 migration.
- Image paths: uploads are stored under `data/outputs/images/<sha>.jpg` (stable); camera-trap snapshots under `data/outputs/alerts/`.
- Broken legacy `.venv` folder (points at an old Python path) - harmless, safe to delete.

## Architecture decisions
- **UI:** keep Streamlit, but migrate from one long page to a real multipage app (`st.navigation`) with a persistent sidebar. Streamlit is sufficient for an internal field/ranger tool; a React front-end would only be justified for public, high-traffic use.
- **Map:** Leaflet through folium. Google Maps JS needs a billing key, Mapbox needs a token, MapLibre needs a custom component. Leaflet with OpenStreetMap / Esri tiles needs no key. Trade-off: the tile providers have usage policies; for heavy production use, switch to a paid/self-hosted tile source. Coordinates are hidden from viewers by role.
- **Database:** stay on SQLite for now (single machine, tested, migrations are additive). PostgreSQL + PostGIS is the right move when several users/servers write concurrently or spatial queries grow; the data layer is isolated in `src/profile_db.py` for that migration.
- **Models:** separate modules (detector, Re-ID embedder); nothing is called "trained" or "accurate" until `scripts/evaluate_reid.py` has produced numbers on held-out data.

## Phase plan
1. Audit (this file). 2. Navigation/layout/dashboard. 3. One dedicated page per module. 4. Map and GPS. 5. Universal species detection. 6. Tiger Re-ID (needs data). 7. Camera management + live monitoring. 8. Database, alerts, analytics. 9. Security, tests, deployment.
