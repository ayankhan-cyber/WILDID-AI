import numpy as np
import pytest

from src.metrics import rank_and_map, sweep_thresholds
from src.profile_db import (get_recent_sightings, init_db, list_cameras, save_sighting,
                            sighting_counts, upsert_camera)
from src.reid import Gallery, l2norm, match_embedding
from src.tracker import IoUTracker, iou


def unit(*v):
    return l2norm(np.array(v, dtype=np.float32))


REFS = np.stack([unit(1, 0, 0), unit(0.9, 0.1, 0), unit(0, 1, 0)])
IDS = ["A", "A", "B"]


def test_empty_gallery_unknown():
    assert match_embedding(unit(1, 0, 0), np.zeros((0, 3)), [], 0.5, 0.0)["tiger_id"] == "UNKNOWN"


def test_match_accepts_clear_winner():
    m = match_embedding(unit(1, 0.05, 0), REFS, IDS, 0.9, 0.1, topk=1)
    assert m["tiger_id"] == "A"


def test_threshold_rejects():
    assert match_embedding(unit(0, 0, 1), REFS, IDS, 0.5, 0.0)["tiger_id"] == "UNKNOWN"


def test_margin_rejects_ambiguous():
    q = unit(1, 1, 0)
    assert match_embedding(q, REFS, IDS, 0.5, 0.3, topk=1)["tiger_id"] == "UNKNOWN"


def test_iou():
    assert iou([0, 0, 10, 10], [0, 0, 10, 10]) == 1.0
    assert iou([0, 0, 10, 10], [20, 20, 30, 30]) == 0.0


def test_tracker_keeps_id_and_expires():
    t = IoUTracker(0.3, max_age=1)
    (a, _), = t.update([{"box": [0, 0, 100, 100], "score": 0.9}], 0)
    (b, _), = t.update([{"box": [5, 5, 105, 105], "score": 0.9}], 1)
    assert a.track_id == b.track_id and b.hits == 2
    t.update([], 2); t.update([], 3)
    assert t.tracks == []


def test_tracker_new_id_for_far_box():
    t = IoUTracker()
    t.update([{"box": [0, 0, 50, 50], "score": 1}], 0)
    pairs = t.update([{"box": [500, 500, 600, 600], "score": 1}], 1)
    assert pairs[0][0].track_id == 2


def test_rank_and_map_perfect():
    r = rank_and_map(REFS, IDS, REFS, IDS)
    assert r["rank1"] == 1.0 and r["mAP"] > 0.9


def test_sweep():
    rows = sweep_thresholds([("A", 0.9, 0.5, "A")], [("A", 0.6, 0.5, "UNKNOWN")], [0.5, 0.8], 0.0)
    assert rows[0]["unknown_false_accept_rate"] == 1.0 and rows[1]["unknown_false_accept_rate"] == 0.0
    assert rows[1]["known_correct_rate"] == 1.0


def test_db_roundtrip(tmp_path):
    db = tmp_path / "t.db"
    init_db(db); init_db(db)  # idempotent
    save_sighting({"tiger_id": "A", "timestamp": "2026-01-01", "similarity": 0.9, "source": "image", "junk": 1}, db)
    assert get_recent_sightings(5, db)[0]["similarity"] == 0.9
    assert sighting_counts(db)[0]["n"] == 1
    with pytest.raises(ValueError):
        save_sighting({"tiger_id": "A"}, db)
    upsert_camera("c1", "Cam", 1.0, 2.0, path=db); upsert_camera("c1", "Cam2", 1.0, 2.0, path=db)
    assert [c["name"] for c in list_cameras(db)] == ["Cam2"]


class FakeEmbedder:
    tag = "fake"
    def embed_many(self, images):
        return np.stack([unit(*(np.array(im).reshape(-1, 3).mean(0) + 1)) for im in images])


def test_gallery_cache(tmp_path):
    from PIL import Image
    g = tmp_path / "gal"
    for tid, col in (("A", (255, 0, 0)), ("B", (0, 255, 0))):
        (g / tid).mkdir(parents=True)
        Image.new("RGB", (8, 8), col).save(g / tid / "1.png")
    gal = Gallery(g, tmp_path / "cache").build(FakeEmbedder())
    assert gal.identities() == {"A": 1, "B": 1}
    class Boom(FakeEmbedder):
        def embed_many(self, images):
            raise AssertionError("cache should have been used")
    assert Gallery(g, tmp_path / "cache").build(Boom()).identities() == {"A": 1, "B": 1}
