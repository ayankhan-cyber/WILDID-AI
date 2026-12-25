"""Worldwide species library: one canonical entry (and one folder) per species, filled from authoritative sources.

* resolve(): maps any name a model or person may use (common name, scientific name, subspecies, spelling variant) to ONE
  entry, so 'Bengal tiger', 'tiger' and 'Panthera tigris' never create three folders.
* enrich(): fills class / order / family / genus and the IUCN Red List category from GBIF, and habitat, a short description and
  a reference photo from Wikipedia. Every enriched entry records its source; nothing is filled from guesses. Needs internet;
  without it entries simply stay un-enriched.
"""
import json
import re
import time
import urllib.parse
import urllib.request
from contextlib import closing
from datetime import datetime
from pathlib import Path

import config
from src import profile_db as db

UA = "WildID-AI/0.1 (local wildlife monitoring app)"
IUCN_NAMES = {"EX": "Extinct", "EW": "Extinct in the Wild", "CR": "Critically Endangered", "EN": "Endangered", "VU": "Vulnerable",
              "NT": "Near Threatened", "LC": "Least Concern", "DD": "Data Deficient", "NE": "Not Evaluated"}
CLASS_CATEGORY = {"Mammalia": "Mammal", "Aves": "Bird", "Reptilia": "Reptile", "Amphibia": "Amphibian", "Actinopterygii": "Fish",
                  "Chondrichthyes": "Fish", "Insecta": "Insect", "Arachnida": "Arachnid", "Malacostraca": "Crustacean",
                  "Gastropoda": "Mollusc", "Cephalopoda": "Mollusc", "Bivalvia": "Mollusc", "Anthozoa": "Marine invertebrate",
                  # GBIF's backbone has no 'Reptilia' / single fish class: it lists these groups as classes
                  "Squamata": "Reptile", "Testudines": "Reptile", "Crocodylia": "Reptile", "Sphenodontia": "Reptile",
                  "Teleostei": "Fish", "Elasmobranchii": "Fish", "Holocephali": "Fish", "Cladistia": "Fish", "Hyperoartia": "Fish",
                  "Chilopoda": "Myriapod", "Diplopoda": "Myriapod"}
MARINE_MAMMAL_ORDERS = {"Cetacea", "Sirenia"}


def norm(text):
    return db._norm_alias(text)


def species_rank_name(scientific):
    """'Panthera tigris tigris (Linnaeus, 1758)' -> 'panthera tigris' (species rank, no author, no subspecies)."""
    words = re.sub(r"\(.*?\)", " ", scientific or "").split()
    words = [w for w in words if re.fullmatch(r"[A-Za-z-]+", w)]
    return " ".join(words[:2]).lower() if len(words) >= 2 else ""


def _folder_name(common):
    return re.sub(r"[^A-Za-z0-9 _-]+", "", common).strip().replace(" ", "_") or "Unknown"


def get(species_id=None, name=None, path=None):
    if species_id is not None:
        rows = db._rows("SELECT * FROM species WHERE species_id=?", (species_id,), path)
    else:
        rows = db._rows("SELECT s.* FROM species_aliases a JOIN species s ON s.species_id=a.species_id WHERE a.alias=?", (norm(name),), path)
    return rows[0] if rows else None


def resolve(common=None, scientific=None, category=None, create=True, origin="model", path=None):
    """The canonical species row for these names, creating a new entry only if no existing entry matches."""
    sci_key = species_rank_name(scientific)
    with closing(db.get_connection(path)) as con, con:
        row = None
        if sci_key:                                              # 1. scientific name is the strongest identity
            row = con.execute("SELECT * FROM species WHERE lower(scientific_name)=?", (sci_key,)).fetchone()
            if not row:
                a = con.execute("SELECT species_id FROM species_aliases WHERE alias=?", (norm(sci_key),)).fetchone()
                row = con.execute("SELECT * FROM species WHERE species_id=?", (a["species_id"],)).fetchone() if a else None
        for name in (common, scientific):                        # 2. any known alias / common name
            if not row and name:
                a = con.execute("SELECT species_id FROM species_aliases WHERE alias=?", (norm(name),)).fetchone()
                row = con.execute("SELECT * FROM species WHERE species_id=?", (a["species_id"],)).fetchone() if a else None
        if row or not create:
            if row and common and norm(common) != norm(row["common_name"]):      # remember this spelling for next time
                con.execute("INSERT OR IGNORE INTO species_aliases (alias, species_id, source) VALUES (?,?,?)", (norm(common), row["species_id"], origin))
            return dict(row) if row else None
        display = (common or "").strip() or (scientific or "").strip()
        if not display:
            return None
        display = display[:1].upper() + display[1:] if display == display.lower() else display
        con.execute("INSERT INTO species (common_name, scientific_name, category, query_text, origin, enabled) VALUES (?,?,?,?,?,1)",
                    (display, sci_key.capitalize() if sci_key else None, category, f"a {display.lower()}", origin))
        sid = con.execute("SELECT species_id FROM species WHERE common_name=?", (display,)).fetchone()["species_id"]
        for a in (display, sci_key):
            if a:
                con.execute("INSERT OR IGNORE INTO species_aliases (alias, species_id, source) VALUES (?,?,?)", (norm(a), sid, origin))
        return dict(con.execute("SELECT * FROM species WHERE species_id=?", (sid,)).fetchone())


def folder_name(species_row):
    return _folder_name(species_row["common_name"])


# ----------------------------------------------------------------------------- enrichment
def _http_json(url, timeout=20):
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read())


def _gbif(sci):
    j = _http_json("https://api.gbif.org/v1/species/match?" + urllib.parse.urlencode({"name": sci, "kingdom": "Animalia"}))
    if j.get("matchType") in (None, "NONE") or j.get("rank") not in ("SPECIES", "GENUS", "FAMILY"):
        return None
    out = {k: j.get(k) for k in ("class", "order", "family", "genus")}
    out["taxon_key"] = j.get("usageKey")
    try:
        c = _http_json(f"https://api.gbif.org/v1/species/{j['usageKey']}/iucnRedListCategory")
        out["iucn"] = IUCN_NAMES.get(c.get("code"))
    except Exception:                                           # noqa: BLE001 - not every taxon has a Red List entry
        out["iucn"] = None
    return out


def _wiki(title):
    """(description, habitat, thumbnail url, page title) for a Wikipedia page, or None."""
    q = urllib.parse.urlencode({"action": "query", "prop": "extracts|pageimages", "explaintext": 1, "titles": title, "format": "json",
                                "redirects": 1, "piprop": "thumbnail", "pithumbsize": 480})
    pages = _http_json("https://en.wikipedia.org/w/api.php?" + q)["query"]["pages"]
    page = next(iter(pages.values()))
    text = page.get("extract")
    if not text:
        return None
    intro = re.split(r"\n==", text, 1)[0].strip()
    m = re.search(r"^==+ (?:Distribution and habitat|Habitat[^=]*|Range and habitat|Habitat and distribution) ==+\s*$(.*?)(?=^==+ [^=]+ ==+\s*$|\Z)",
                  text, re.M | re.S)
    habitat = re.sub(r"\s+", " ", m.group(1)).strip()[:700] if m else None
    return intro[:900], habitat, (page.get("thumbnail") or {}).get("source"), page.get("title")


def enrich(species_id, path=None, fetch_gbif=_gbif, fetch_wiki=_wiki, photo_dir=None, force=False):
    """Fill missing facts for one species. Returns the updated row. Safe to call repeatedly (no-op once enriched)."""
    row = get(species_id, path=path)
    if not row or (row.get("enriched_at") and not force):
        return row
    sci = species_rank_name(row.get("scientific_name")) or None
    upd, src = {}, []
    try:
        g = fetch_gbif(sci) if sci else None
    except Exception:                                           # noqa: BLE001 - offline etc.: leave un-enriched, retry later
        return row
    if g:
        for k, col in (("class", "class_name"), ("order", "order_name"), ("family", "family"), ("genus", "genus"), ("taxon_key", "taxon_key")):
            if g.get(k):
                upd[col] = g[k]
        if g.get("iucn") and not row.get("iucn_status"):
            upd["iucn_status"] = g["iucn"]
        if g.get("class") in CLASS_CATEGORY and not row.get("category"):
            cat = CLASS_CATEGORY[g["class"]]
            upd["category"] = "Marine mammal" if g.get("order") in MARINE_MAMMAL_ORDERS else cat
        src.append("GBIF")
    try:
        w = fetch_wiki(sci.capitalize() if sci else row["common_name"]) or fetch_wiki(row["common_name"])
    except Exception:                                           # noqa: BLE001
        w = None
    if w:
        desc, habitat, thumb, title = w
        if desc:
            upd["description"] = desc
        if habitat:
            upd["habitat"] = habitat
        if thumb:
            try:
                d = Path(photo_dir or config.DATA_DIR / "species_reference")
                d.mkdir(parents=True, exist_ok=True)
                f = d / f"{_folder_name(row['common_name'])}.jpg"
                f.write_bytes(urllib.request.urlopen(urllib.request.Request(thumb, headers={"User-Agent": UA}), timeout=30).read())
                upd["reference_photo"] = str(f)
            except Exception:                                   # noqa: BLE001
                pass
        src.append(f"Wikipedia ({title})")
    if src:
        upd["info_source"] = " + ".join(src)
        upd["enriched_at"] = datetime.now().astimezone().isoformat()
        with closing(db.get_connection(path)) as con, con:
            con.execute(f"UPDATE species SET {', '.join(c + '=?' for c in upd)} WHERE species_id=?", (*upd.values(), species_id))
    return get(species_id, path=path)


def enrich_pending(limit=5, path=None, delay=1.0, **kw):
    """Enrich a few not-yet-enriched species (polite rate; run from a background thread)."""
    done = 0
    for r in db._rows("SELECT species_id FROM species WHERE enriched_at IS NULL AND scientific_name IS NOT NULL ORDER BY species_id LIMIT ?",
                      (limit,), path):
        enrich(r["species_id"], path=path, **kw)
        done += 1
        time.sleep(delay)
    return done
