import io
import json
import time
from urllib.error import HTTPError

import pytest

from src import google_tiles as gt
from src import mapview
from src import wildlife_map as wm

KEY = "AIza" + "x" * 35


@pytest.fixture(autouse=True)
def clean(tmp_path, monkeypatch):
    monkeypatch.delenv("GOOGLE_MAPS_API_KEY", raising=False)
    monkeypatch.setattr(gt, "KEY_FILE", tmp_path / "k.txt")
    monkeypatch.setattr(gt, "_sessions", {})
    monkeypatch.setattr(gt, "_failed", {})


def google(monkeypatch, reply):
    calls = []

    def fake(req, timeout=0):
        calls.append((req.full_url, json.loads(req.data)))
        return reply()
    monkeypatch.setattr(gt, "urlopen", fake)
    return calls


def test_without_key_free_maps_are_used(monkeypatch):
    calls = google(monkeypatch, lambda: None)
    assert mapview.base_layer_names()[0] == "Satellite" and gt.available() == ({}, "") and calls == []
    html = wm.build_map([], "Satellite").get_root().render()
    assert "World_Imagery" in html and "World_Boundaries_and_Places" in html and "googleapis.com/v1" not in html


def test_accepted_key_gives_google_layers_and_reuses_the_session(monkeypatch):
    calls = google(monkeypatch, lambda: io.BytesIO(json.dumps({"session": "SES", "expiry": str(time.time() + 1e6)}).encode()))
    gt.save_key(f" {KEY}\n")
    assert mapview.base_layer_names()[:2] == ["Google Map", "Google Satellite"]
    html = wm.build_map([], "Google Map").get_root().render()
    assert f"2dtiles/{{z}}/{{x}}/{{y}}?session=SES&key={KEY}" in html.replace("\\u0026", "&") and "Google Maps" in html
    assert len(calls) == 2 and calls[0][1]["mapType"] == "roadmap" and calls[1][1]["layerTypes"] == ["layerRoadmap"]


def test_refused_key_is_not_saved_and_not_retried_every_refresh(monkeypatch):
    def refuse():
        raise HTTPError("u", 403, "x", {}, io.BytesIO(json.dumps({"error": {"message": "API key not valid"}}).encode()))
    calls = google(monkeypatch, refuse)
    with pytest.raises(ValueError, match="API key not valid"):
        gt.save_key(KEY)
    assert not gt.KEY_FILE.exists()
    with pytest.raises(ValueError, match="does not look like"):
        gt.save_key("hello")
    monkeypatch.setenv("GOOGLE_MAPS_API_KEY", KEY)
    n = len(calls)
    assert "not valid" in gt.available()[1] and "not valid" in gt.available()[1] and len(calls) <= n + 1
    assert mapview.base_layer_names()[0] == "Satellite"
