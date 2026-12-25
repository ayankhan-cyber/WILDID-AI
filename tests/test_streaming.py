from src import streaming as sm


def test_path_name_sanitises():
    assert sm.path_name("CAM 01/Tadoba") == "cam-01-tadoba"
    assert sm.path_name("///") == "camera"


def test_urls():
    assert sm.rtsp_url("CAM1").endswith(":8554/cam1")
    assert sm.hls_url("CAM1").endswith("/cam1/")
    assert sm.webrtc_url("CAM1", "10.0.0.2").startswith("http://10.0.0.2:")


def test_is_streamable(tmp_path):
    assert not sm.is_streamable("")
    assert not sm.is_streamable(None)
    assert not sm.is_streamable(str(tmp_path))          # image folder = stills, not video
    assert sm.is_streamable("rtsp://cam/stream")
    assert sm.is_streamable("0")


def test_ffmpeg_command_variants(tmp_path):
    f = tmp_path / "clip.mp4"
    f.write_bytes(b"x")
    cmd = sm.build_ffmpeg_cmd(str(f), "rtsp://x/y", "ffmpeg")
    assert "-stream_loop" in cmd and cmd[-1] == "rtsp://x/y"
    assert "testsrc2" in " ".join(sm.build_ffmpeg_cmd("testsrc", "rtsp://x/y", "ffmpeg"))
    assert "-reconnect" in sm.build_ffmpeg_cmd("http://1.2.3.4:8080/video", "rtsp://x/y", "ffmpeg")
    try:
        sm.build_ffmpeg_cmd("nonexistent.mp4", "rtsp://x/y", "ffmpeg")
        assert False
    except RuntimeError:
        pass


def test_status_when_server_down(monkeypatch):
    monkeypatch.setattr(sm, "api_get", lambda *a, **k: None)
    s = sm.stream_status("cam1")
    assert s["live"] is False and s["server_up"] is False


def test_state_roundtrip(tmp_path, monkeypatch):
    import config
    monkeypatch.setattr(config, "STREAM_STATE_FILE", tmp_path / "s.json")
    sm.write_state({"cameras": {"a": 1}})
    assert sm.read_state() == {"cameras": {"a": 1}}
