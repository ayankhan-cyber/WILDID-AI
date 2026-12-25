import json
import subprocess

import numpy as np
import pytest

import config
from src import movement as mv
from src import profile_db as db
from src import streaming

T0 = 1_800_000_000.0
SIZE = (320, 240)


@pytest.fixture()
def rec(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "CLIPS_DIR", tmp_path / "clips")
    dbp = tmp_path / "t.db"
    db.init_db(dbp)
    logs = []
    r = mv.MovementRecorder({"camera_id": "P1", "name": "Phone"}, db_path=dbp, log=logs.append,
                            locate=lambda: {"status": "live", "latitude": 20.0, "longitude": 79.0, "accuracy_m": 6.0})
    r.logs, r.rows = logs, lambda: db.list_movements(path=dbp)[::-1]
    return r


def play(rec, seconds, animal, start=0.0, fps=20, size=SIZE):
    """Feed `seconds` of video; animal(t) -> list of boxes, analysed 4 times a second."""
    for i in range(int(seconds * fps)):
        t = start + i / fps
        rec.add_frame(np.full((size[1], size[0], 3), int(t * 5) % 255, np.uint8), T0 + t)
        if i % (fps // 4) == 0:
            rec.update([{"box": b, "label": "Deer"} for b in animal(t)], size, T0 + t)


def walk(t0, t1):
    return lambda t: [[int(20 + 40 * (t - t0)), 100, int(80 + 40 * (t - t0)), 160]] if t0 <= t < t1 else []


def test_visit_becomes_one_clip(rec):
    play(rec, 20, walk(5, 10))
    rec.close()
    (m,) = rec.rows()
    assert rec.logs == [] and m["species"] == "Deer" and m["animals"] == 1 and m["direction"] == "left to right"
    assert (m["latitude"], m["gps_status"], m["end_longitude"]) == (20.0, "live", 79.0)
    path = json.loads(m["path_json"])
    assert path[0][0] == 0 and path[-1][0] == pytest.approx(4.75)
    out = subprocess.run([streaming.find_binary("ffprobe"), "-v", "error", "-show_entries", "stream=codec_name,pix_fmt,width:format=duration",
                          "-of", "json", m["clip_path"]], capture_output=True, text=True, check=True).stdout
    info = json.loads(out)
    assert (info["streams"][0]["codec_name"], info["streams"][0]["pix_fmt"], info["streams"][0]["width"]) == ("h264", "yuv420p", 320)
    assert 15 <= float(info["format"]["duration"]) <= 17            # 5 s before + 5 s visit + 6 s after


def test_single_false_alarm_is_not_a_visit(rec):
    play(rec, 12, lambda t: [[10, 10, 60, 60]] if t < 0.3 else [])
    rec.close()
    assert rec.rows() == []


def test_short_gap_is_same_visit_long_gap_is_two(rec):
    play(rec, 40, lambda t: walk(0, 99)(t % 5) if t < 5 or 8 < t < 12 or 25 < t < 30 else [])
    rec.close()
    assert len(rec.rows()) == 2


def test_long_visit_is_saved_in_parts(rec, monkeypatch):
    monkeypatch.setattr(config, "CLIP_MAX_S", 5)
    play(rec, 12, lambda t: [[100, 100, 160, 160]])
    rec.close()
    rows = rec.rows()
    assert len(rows) == 3 and all(m["clip_path"] for m in rows)
    assert all(a["ended"] == b["started"] for a, b in zip(rows, rows[1:]))         # nothing lost between parts


def test_stream_down_and_rotation_close_the_visit(rec):
    play(rec, 3, walk(0, 9))
    rec.tick(T0 + 20)
    assert rec.cur is None
    play(rec, 3, walk(30, 39), start=30)
    rec.add_frame(np.zeros((320, 240, 3), np.uint8), T0 + 33.5)                    # phone turned
    assert rec.cur is None
    rec.close()
    assert len(rec.rows()) == 2 and all(m["clip_path"] for m in rec.rows())


def test_low_disk_keeps_the_record(rec, monkeypatch):
    monkeypatch.setattr(config, "CLIP_MIN_FREE_GB", 10 ** 9)
    play(rec, 3, walk(0, 9))
    rec.close()
    assert rec.rows()[0]["clip_path"] is None and "GB free" in rec.logs[0]


@pytest.mark.parametrize("pts,words", [
    ([(0.9, 0.5, 0.02), (0.1, 0.5, 0.02)], "right to left"),
    ([(0.5, 0.5, 0.02), (0.5, 0.5, 0.08)], "coming closer"),
    ([(0.5, 0.5, 0.02), (0.51, 0.5, 0.02)], "stayed in place"),
    ([(0.5, 0.5, 0.02), (0.9, 0.5, 0.02), (0.5, 0.5, 0.02)], "moved around, ended near where it started"),
    ([(0.5, 0.5, 0.02)], "seen briefly"),
])
def test_direction_words(pts, words):
    assert mv.describe([(i, *p) for i, p in enumerate(pts)]) == words
