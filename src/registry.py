"""Tiger naming: enrol newly seen tigers into the gallery and rename them."""
import re
import shutil
from datetime import datetime

import config
from src import animal_store as store
from src import profile_db as db


def next_tiger_id(gallery_dir, prefix=config.AUTO_ENROLL_PREFIX, db_path=None):
    used = {d.name for d in gallery_dir.iterdir() if d.is_dir()} if gallery_dir.exists() else set()
    used |= {t["tiger_id"] for t in db.list_tigers(db_path)}
    nums = [int(m.group(1)) for u in used if (m := re.fullmatch(rf"{re.escape(prefix)}-(\d+)", u))]
    return f"{prefix}-{max(nums, default=0) + 1:03d}"


def enroll_new_tiger(reid, crops, is_demo=1, db_path=None):
    """Create a new tiger ID, save its crops as gallery references, refresh the index. Status: auto-unverified."""
    gallery_dir = reid.gallery.gallery_dir
    tiger_id = next_tiger_id(gallery_dir, db_path=db_path)
    folder = gallery_dir / tiger_id
    folder.mkdir(parents=True, exist_ok=True)
    for i, crop in enumerate(crops):
        crop.convert("RGB").save(folder / f"auto_{i:02d}.jpg")
    db.upsert_tiger(tiger_id, description="Auto-enrolled from camera footage; not expert-verified",
                    is_demo=is_demo, status="auto-unverified", first_seen=datetime.now().astimezone().isoformat(),
                    path=db_path)
    reid.refresh()
    return tiger_id


def rename_tiger(reid, old_id, new_id, db_path=None):
    new_id = re.sub(r"[^A-Za-z0-9_-]", "_", new_id.strip())[:64]
    if not new_id:
        raise ValueError("Empty name")
    src, dst = reid.gallery.gallery_dir / old_id, reid.gallery.gallery_dir / new_id
    if dst.exists():
        raise ValueError(f"{new_id} already exists")
    db.rename_tiger_record(old_id, new_id, db_path)
    if src.exists():
        shutil.move(str(src), str(dst))
    old_dir = store.folder_for("Tiger", old_id)
    moved = store.rename_individual(old_id, new_id)          # data/animals/Tiger/<id>/ follows the new name
    if moved:
        db.repath_images(old_dir, moved, db_path)
    reid.refresh()
    return new_id


# ---- per-tiger folder: sightings log (where/when) and photos awaiting human review
def _safe(text):
    return re.sub(r"[^A-Za-z0-9_-]", "_", str(text))[:40]


def log_sighting_to_folder(gallery_dir, tiger_id, ev):
    """Append where/when this tiger was seen to data/gallery/<id>/sightings.jsonl."""
    import json
    folder = gallery_dir / tiger_id
    folder.mkdir(parents=True, exist_ok=True)
    cam = ev["camera"]
    rec = {"timestamp": ev["timestamp"], "camera_id": cam["camera_id"], "camera_name": cam.get("name"),
           "latitude": cam.get("latitude"), "longitude": cam.get("longitude"),
           "similarity": ev.get("similarity"), "image": ev.get("image_path")}
    with open(folder / "sightings.jsonl", "a", encoding="utf-8") as f:
        f.write(json.dumps(rec, ensure_ascii=False) + "\n")


def add_pending_photo(gallery_dir, tiger_id, crop, ev):
    """Matched photos wait in <id>/pending/ until a person approves them into the reference gallery."""
    folder = gallery_dir / tiger_id / "pending"
    folder.mkdir(parents=True, exist_ok=True)
    stamp = ev["timestamp"][:19].replace(":", "").replace("-", "").replace("T", "_")
    path = folder / f"{stamp}_{_safe(ev['camera']['camera_id'])}.jpg"
    crop.convert("RGB").save(path)
    return path


def list_pending(gallery_dir):
    return [(d.name, p) for d in sorted(x for x in gallery_dir.iterdir() if x.is_dir())
            for p in sorted((d / "pending").glob("*.jpg"))] if gallery_dir.exists() else []


def approve_pending(reid, tiger_id, filename):
    src = reid.gallery.gallery_dir / tiger_id / "pending" / filename
    if not src.is_file():
        raise ValueError("Pending photo not found")
    shutil.move(str(src), str(reid.gallery.gallery_dir / tiger_id / f"approved_{filename}"))
    reid.refresh()


def reject_pending(gallery_dir, tiger_id, filename):
    (gallery_dir / tiger_id / "pending" / filename).unlink(missing_ok=True)


def merge_tigers(reid, src_id, dst_id, db_path=None):
    """Two IDs turned out to be the same tiger: move everything of src_id into dst_id."""
    if src_id == dst_id:
        raise ValueError("Choose two different tigers")
    g = reid.gallery.gallery_dir
    src, dst = g / src_id, g / dst_id
    if not dst.is_dir():
        raise ValueError(f"{dst_id} has no gallery folder")
    if src.is_dir():
        for item in list(src.iterdir()):
            if item.name == "sightings.jsonl":
                with open(dst / "sightings.jsonl", "a", encoding="utf-8") as out:
                    out.write(item.read_text(encoding="utf-8"))
            elif item.is_dir():                                   # pending/
                (dst / item.name).mkdir(exist_ok=True)
                for f in item.iterdir():
                    shutil.move(str(f), str(dst / item.name / f"{src_id}_{f.name}"))
            else:
                shutil.move(str(item), str(dst / f"{src_id}_{item.name}"))
        shutil.rmtree(src, ignore_errors=True)
    old_dir, new_dir = store.folder_for("Tiger", src_id), store.folder_for("Tiger", dst_id)
    if old_dir.is_dir():
        store.merge_individuals(src_id, dst_id)                  # files get the "<old id>_" prefix
        db.repath_images(old_dir, new_dir, db_path, tiger_id=src_id, file_prefix=f"{src_id}_")
    db.merge_tiger_records(src_id, dst_id, db_path)
    reid.refresh()


def add_reference(reid, tiger_id, crops, is_demo=1, db_path=None):
    """Photos/videos are only REFERENCE material: save crops of a known tiger into its gallery folder (new or existing id)."""
    tiger_id = re.sub(r"[^A-Za-z0-9_-]", "_", (tiger_id or "").strip())[:64]
    if not tiger_id:
        raise ValueError("Empty tiger name")
    if not crops:
        raise ValueError("No tiger crops to save")
    folder = reid.gallery.gallery_dir / tiger_id
    folder.mkdir(parents=True, exist_ok=True)
    start = len(list(folder.glob("ref_*.jpg")))
    for i, crop in enumerate(crops):
        crop.convert("RGB").save(folder / f"ref_{start + i:03d}.jpg")
    if not any(t["tiger_id"] == tiger_id for t in db.list_tigers(db_path)):
        db.upsert_tiger(tiger_id, description="Enrolled from reference photos/video", is_demo=is_demo,
                        status="reference-enrolled", first_seen=datetime.now().astimezone().isoformat(), path=db_path)
    reid.refresh()
    return tiger_id, len(crops)
