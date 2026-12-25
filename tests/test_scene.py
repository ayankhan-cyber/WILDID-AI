import base64
import html
import xml.dom.minidom
from datetime import datetime

import pytest

from src import scene, ui


@pytest.mark.parametrize("kind", list(scene.SCENES))
def test_every_scene_is_valid_in_every_light(kind):
    for light in scene.LIGHT:
        drawn = scene.layers(kind, light)
        assert "sky" in drawn and sum(map(len, drawn.values())) < 120_000              # small enough to send with the page
        for uri in drawn.values():
            xml.dom.minidom.parseString(base64.b64decode(uri.split(",", 1)[1]))
        css, picture = ui._scene(kind, light, kind == "front")
        assert "aria-hidden" in picture and all(f'class="{n}"' in picture for n in drawn), "every drawn layer must be placed"
        assert css.count("url(") >= len(drawn)


def test_light_follows_the_clock():
    at = lambda h, m=0: scene.phase(datetime(2026, 12, 25, h, m))
    assert [at(4), at(6), at(12), at(17), at(18, 59), at(19), at(23)] == ["night", "dawn", "day", "dusk", "dusk", "night", "night"]


def test_less_motion_is_respected():
    css = ui.STYLE.read_text(encoding="utf-8")
    assert css.count("{") == css.count("}")
    assert "<" not in css, "Streamlit's HTML filter silently drops a style sheet that contains this sign"
    assert "<" not in ui.POINTER.removeprefix("<script>").removesuffix("</script>"), "the same filter drops the script"
    assert "prefers-reduced-motion: reduce" in css and "prefers-reduced-motion:reduce" in ui.POINTER


@pytest.fixture()
def shown(monkeypatch):
    out = []
    monkeypatch.setattr(ui.st, "html", lambda h, **k: out.append(h))
    return out


def test_film_strip_shows_only_real_photos_and_escapes_names(tmp_path, shown):
    from PIL import Image
    Image.new("RGB", (900, 600), "green").save(tmp_path / "a.jpg")
    row = {"species": "<b>Cat</b>", "timestamp": "2025-03-04T10:00:00+05:30", "camera_id": "C", "image_path": str(tmp_path / "a.jpg")}
    assert ui.film_strip([row, {**row, "image_path": "missing.jpg"}, {**row, "image_path": None}]) == 1
    assert "&lt;b&gt;Cat" in shown[0] and "<b>Cat" not in shown[0] and "04 Mar 2025" in shown[0]
    assert ui.film_strip([]) == 0 and len(shown) == 1


def test_close_up_uses_the_saved_crop_and_has_one_size(tmp_path):
    import io
    from PIL import Image
    Image.new("RGB", (1200, 700), "red").save(tmp_path / "x.jpg")                     # whole picture: red
    Image.new("RGB", (90, 300), (0, 200, 0)).save(tmp_path / "x_crop.jpg")            # the animal: green and tall
    im = Image.open(io.BytesIO(ui.close_up(str(tmp_path / "x.jpg"))))
    assert im.size == (640, 400)
    r, g, b = im.getpixel((320, 200))
    assert g > 150 and r < 60
    assert ui.close_up(None) == b"" and ui.close_up(str(tmp_path / "no.jpg")) == b""


def test_times_read_like_speech():
    now = datetime(2026, 12, 25, 15, 0)
    at = lambda *a: datetime(*a).astimezone().isoformat()
    assert ui.when(at(2026, 12, 25, 12, 17), now) == "today 12:17"
    assert ui.when(at(2026, 12, 24, 9, 5), now) == "yesterday 09:05"
    assert ui.when(at(2026, 12, 20, 9, 5), now) == "20 Dec, 09:05"
    assert ui.when(at(2025, 12, 20, 9, 5), now) == "20 Dec 2025"
    assert ui.when(None) == "unknown time"


def test_headline_number_is_readable_without_animation():
    assert "aria-label='19'" in ui.number(19) and "--to:19" in ui.number(19)
    assert ">12,345<" in ui.number(12345)
    assert html.escape("1 of <2>") in ui.number("1 of <2>")
