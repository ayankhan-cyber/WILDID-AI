"""Helpers for comparing groups of sites, built from recorded data only."""
from datetime import datetime, timedelta


def _t(ts):
    try:
        return datetime.fromisoformat(ts)
    except (TypeError, ValueError):
        return None


def aware(ts):
    """Parse an ISO timestamp to an aware datetime (naive values are taken as local time), so offsets never break comparisons."""
    t = _t(ts)
    if t is not None and t.tzinfo is None:
        t = t.astimezone()
    return t


def since(rows, hours, now=None, key="timestamp"):
    now = now or datetime.now().astimezone()
    cut = now - timedelta(hours=hours)
    return [r for r in rows if (aware(r.get(key)) or datetime.min.astimezone()) >= cut]


# ---------------------------------------------------------------- data explorer (compare two groups of sites)
def _species_of(s):
    sp = s.get("species") or "Unknown"
    return None if sp in ("Unknown", "UNKNOWN") else sp


def group_stats(camera_ids, sightings, total_sites):
    """Species richness counts distinct *named* species only; 'Unknown' animals are not a species."""
    ids = set(camera_ids)
    mine = [s for s in sightings if s.get("camera_id") in ids]
    return {"species": len({_species_of(s) for s in mine} - {None}), "detections": len(mine), "sites": len(ids),
            "pct_sites": round(100 * len(ids) / total_sites) if total_sites else 0}


def cumulative_richness(sightings, freq="M"):
    """Cumulative number of distinct named species over time. freq 'D' (daily) or 'M' (monthly). Returns a pandas Series."""
    import pandas as pd
    rows = sorted(((aware(s.get("timestamp")), _species_of(s)) for s in sightings), key=lambda r: (r[0] is None, r[0]))
    seen, out = set(), {}
    for t, sp in rows:
        if t is None:
            continue
        key = t.astimezone().strftime("%Y-%m" if freq == "M" else "%Y-%m-%d")
        if sp:
            seen.add(sp)
        out[key] = len(seen)
    return pd.Series(out, dtype="int64")


def site_richness(camera_id, sightings):
    return len({_species_of(s) for s in sightings if s.get("camera_id") == camera_id} - {None})


def species_profile(species, sightings, cameras):
    """Facts about one species taken only from stored records (nothing inferred about the animals' real population)."""
    mine = [s for s in sightings if (s.get("species") or "Unknown") == species]
    hours = [0] * 24
    times = []
    for s in mine:
        t = aware(s.get("timestamp"))
        if t:
            hours[t.astimezone().hour] += 1
            times.append(t)
    cam_name = {c["camera_id"]: c.get("name") or c["camera_id"] for c in cameras}
    per_cam = {}
    for s in mine:
        k = cam_name.get(s.get("camera_id"), s.get("camera_id") or "photo / no camera")
        per_cam[k] = per_cam.get(k, 0) + 1
    ver = sum(1 for s in mine if s.get("verification_status") == "verified")
    return {"records": len(mine), "verified": ver, "first": min(times) if times else None, "last": max(times) if times else None,
            "by_hour": hours, "by_camera": per_cam, "individuals": sorted({s["tiger_id"] for s in mine if s.get("tiger_id") not in (None, "UNKNOWN", "UNIDENTIFIED")})}
