"""Live streaming support: locate binaries, publish camera sources to MediaMTX, read stream health.

Video flows camera -> ffmpeg publisher -> MediaMTX (RTSP in; WebRTC/HLS/RTSP out). Nothing here takes photographs.
"""
import json
import re
import shutil
import subprocess
import threading
import time
from datetime import datetime, timezone
from pathlib import Path
from urllib.error import URLError
from urllib.request import urlopen

import config
from src import winjob


def find_binary(name):
    """ffmpeg/ffprobe/mediamtx: PATH, then the project tools folder, then a winget install."""
    exe = name + (".exe" if not name.endswith(".exe") else "")
    found = shutil.which(name)
    if found:
        return found
    local = config.MEDIAMTX_DIR / exe if name == "mediamtx" else config.TOOLS_DIR / exe
    if local.is_file():
        return str(local)
    import os
    pkgs = Path(os.environ.get("LOCALAPPDATA", "")) / "Microsoft" / "WinGet" / "Packages"
    if pkgs.is_dir():
        for p in pkgs.rglob(exe):
            return str(p)
    return None


def path_name(camera_id):
    """MediaMTX path for a camera id: lowercase letters, digits, '-' and '_'."""
    return re.sub(r"[^a-z0-9_-]+", "-", str(camera_id).lower()).strip("-") or "camera"


def rtsp_url(camera_id):
    return f"rtsp://127.0.0.1:{config.STREAM_RTSP_PORT}/{path_name(camera_id)}"


def hls_url(camera_id, host="127.0.0.1"):
    return f"http://{host}:{config.STREAM_HLS_PORT}/{path_name(camera_id)}/"


def webrtc_url(camera_id, host="127.0.0.1"):
    return f"http://{host}:{config.STREAM_WEBRTC_PORT}/{path_name(camera_id)}"


def is_streamable(source):
    """Folders (camera-trap stills) are not video; everything else can be streamed."""
    s = str(source or "").strip()
    return bool(s) and not Path(s).is_dir()


# ---------------------------------------------------------------- publisher

def _dshow_devices(ffmpeg):
    out = subprocess.run([ffmpeg, "-hide_banner", "-list_devices", "true", "-f", "dshow", "-i", "dummy"],
                         capture_output=True, text=True, timeout=15).stderr
    return re.findall(r'"([^"]+)" \(video\)', out)


def build_ffmpeg_cmd(source, out_url, ffmpeg):
    """ffmpeg command that publishes `source` to `out_url` as a live H.264 stream.

    source: webcam index ('0'), rtsp:// or http:// URL, a video file (looped like a live feed), or 'testsrc'.
    """
    src = str(source).strip()
    base = [ffmpeg, "-hide_banner", "-loglevel", "warning", "-nostdin"]
    enc = ["-c:v", "libx264", "-preset", "veryfast", "-tune", "zerolatency", "-pix_fmt", "yuv420p",
           "-g", "50", "-an", "-f", "rtsp", "-rtsp_transport", "tcp", out_url]
    if src == "testsrc":
        return base + ["-re", "-f", "lavfi", "-i", "testsrc2=size=1280x720:rate=25"] + enc
    if src.isdigit():
        devs = _dshow_devices(ffmpeg)
        i = int(src)
        if i >= len(devs):
            raise RuntimeError(f"Webcam {i} not found (found: {devs or 'none'})")
        return base + ["-f", "dshow", "-framerate", "25", "-i", f"video={devs[i]}"] + enc
    if re.match(r"^rtsp://", src, re.I):
        return base + ["-rtsp_transport", "tcp", "-i", src] + enc
    if re.match(r"^https?://", src, re.I):
        return base + ["-reconnect", "1", "-reconnect_streamed", "1", "-reconnect_delay_max", "5", "-i", src] + enc
    if Path(src).is_file():
        return base + ["-re", "-stream_loop", "-1", "-i", src] + enc
    raise RuntimeError(f"Unsupported or missing source: {src}")


class Publisher:
    """Keeps one camera published. If ffmpeg exits (camera unplugged, network down) it is restarted with backoff."""

    def __init__(self, camera_id, source, log=print):
        self.camera_id, self.source, self.log = camera_id, source, log
        self.proc = None
        self.restarts = 0
        self.last_error = ""
        self.started_at = None            # when the current ffmpeg run started
        self._stop = threading.Event()
        self._thread = None

    def start(self):
        self._thread = threading.Thread(target=self._run, daemon=True, name=f"pub-{self.camera_id}")
        self._thread.start()

    def _run(self):
        ffmpeg = find_binary("ffmpeg")
        attempt = 0
        while not self._stop.is_set():
            try:
                if not ffmpeg:
                    raise RuntimeError("ffmpeg not found")
                cmd = build_ffmpeg_cmd(self.source, rtsp_url(self.camera_id), ffmpeg)
                config.LOGS_DIR.mkdir(exist_ok=True)
                logf = config.LOGS_DIR / f"ffmpeg-{path_name(self.camera_id)}.log"
                with open(logf, "wb") as errf:      # a file, not a pipe: a days-long run must not fill memory
                    self.proc = subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=errf)
                    winjob.adopt(self.proc)
                    self.started_at = time.time()
                    self.last_error = ""
                    self.log(f"[{self.camera_id}] publishing")
                    self.proc.wait()
                if self._stop.is_set():
                    return
                tail = logf.read_text(errors="replace").strip().splitlines()
                self.last_error = tail[-1] if tail else f"ffmpeg exited {self.proc.returncode}"
                if self.started_at and time.time() - self.started_at > 60:
                    attempt = 0               # it ran fine for a while: start the backoff over
            except Exception as exc:           # noqa: BLE001 - keep supervising whatever goes wrong
                self.last_error = str(exc)
            self.started_at = None
            delay = config.STREAM_RESTART_BACKOFF[min(attempt, len(config.STREAM_RESTART_BACKOFF) - 1)]
            attempt += 1
            self.restarts += 1
            self.log(f"[{self.camera_id}] stream lost ({self.last_error}); retry in {delay}s")
            self._stop.wait(delay)

    def stop(self):
        self._stop.set()
        if self.proc and self.proc.poll() is None:
            self.proc.terminate()

    def state(self):
        return {"camera_id": self.camera_id, "source_kind": _kind(self.source), "restarts": self.restarts,
                "last_error": self.last_error, "message": friendly_error(self.last_error, _kind(self.source)), "publishing": bool(self.started_at),
                "publisher_uptime_s": int(time.time() - self.started_at) if self.started_at else 0}


def friendly_error(raw, kind=""):
    """Plain-language version of an ffmpeg failure for the dashboard (the raw text stays in the log files)."""
    r = (raw or "").lower()
    if not r:
        return ""
    if "401" in r or "unauthorized" in r:
        return "The camera refused the login. Check the username and password in the camera address."
    if "-138" in r or "-111" in r or "refused" in r or "-110" in r or "timed out" in r or "no route" in r or "unreachable" in r:
        hint = " Is the phone app running, and the phone on the same Wi-Fi?" if kind == "http" else " Is the camera powered and on the network?"
        return "Cannot reach the camera." + hint
    if "not found" in r and "webcam" in r:
        return "The webcam was not found. Is it plugged in and not used by another app?"
    if "404" in r or "not found" in r:
        return "The camera address looks wrong (the camera did not know that path)."
    if "ffmpeg not found" in r:
        return "ffmpeg is not installed. Run setup_streaming.ps1."
    return "The camera stream stopped unexpectedly. It will retry automatically."


def _kind(source):
    s = str(source).strip()
    return ("test pattern" if s == "testsrc" else "webcam" if s.isdigit() else "rtsp" if s.lower().startswith("rtsp")
            else "http" if s.lower().startswith("http") else "file")


# ---------------------------------------------------------------- health

def api_get(path, timeout=2.0):
    try:
        with urlopen(f"http://127.0.0.1:{config.STREAM_API_PORT}{path}", timeout=timeout) as r:
            return json.loads(r.read())
    except (URLError, OSError, ValueError):
        return None


def server_up():
    return api_get("/v3/config/global/get") is not None


def stream_status(camera_id):
    """Live status straight from the media server: {'live', 'uptime_s', 'viewers', 'bitrate_kbps'...}."""
    info = api_get(f"/v3/paths/get/{path_name(camera_id)}")
    if not info:
        return {"server_up": server_up(), "live": False, "uptime_s": 0, "viewers": 0, "tracks": []}
    ready_time = info.get("readyTime")
    up = 0
    if ready_time:
        try:
            up = max(0, int((datetime.now(timezone.utc) - datetime.fromisoformat(ready_time.replace("Z", "+00:00"))).total_seconds()))
        except ValueError:
            pass
    return {"server_up": True, "live": bool(info.get("ready")), "uptime_s": up, "viewers": len(info.get("readers") or []),
            "tracks": info.get("tracks") or [], "bytes_in": info.get("inboundBytes", 0)}


def probe_video(camera_id, timeout=8):
    """Resolution, frame rate and codec of the live stream (ffprobe on the RTSP output)."""
    ffprobe = find_binary("ffprobe")
    if not ffprobe:
        return {}
    try:
        out = subprocess.run([ffprobe, "-v", "error", "-select_streams", "v:0", "-rtsp_transport", "tcp",
                              "-show_entries", "stream=width,height,avg_frame_rate,codec_name", "-of", "json", rtsp_url(camera_id)],
                             capture_output=True, text=True, timeout=timeout).stdout
        s = json.loads(out)["streams"][0]
        n, _, d = (s.get("avg_frame_rate") or "0/1").partition("/")
        fps = round(float(n) / float(d or 1), 1) if float(d or 1) else 0.0
        return {"width": s.get("width"), "height": s.get("height"), "fps": fps, "codec": s.get("codec_name")}
    except (subprocess.SubprocessError, ValueError, KeyError, IndexError, OSError):
        return {}


def read_state():
    for _ in range(3):
        try:
            return json.loads(Path(config.STREAM_STATE_FILE).read_text())
        except (OSError, ValueError):
            time.sleep(0.05)
    return {}


def write_state(state):
    """Publish service state for the dashboard. Never raises: on Windows another program may hold the file open for a moment
    (that used to crash the whole streaming service), so retry briefly and skip this update if it still cannot be written."""
    p = Path(config.STREAM_STATE_FILE)
    try:
        p.parent.mkdir(parents=True, exist_ok=True)
        tmp = p.with_suffix(".tmp")
        tmp.write_text(json.dumps(state))
    except OSError:
        return False
    for _ in range(5):
        try:
            tmp.replace(p)
            return True
        except OSError:
            time.sleep(0.05)
    return False


def desired_cameras(extra=None, use_db=True):
    """{camera_id: camera dict} of cameras that should be streamed/analysed right now (database + fixed extras)."""
    from src import profile_db as db
    cams = {}
    if use_db:
        for c in db.list_cameras():
            if is_streamable(c.get("source")):
                cams[c["camera_id"]] = dict(c)
    for cid, src in (extra or {}).items():
        cams[cid] = {"camera_id": cid, "name": cid, "source": src, "latitude": None, "longitude": None}
    return cams


def sync_publishers(pubs, wanted, log=print):
    """Start publishers for new cameras, restart ones whose source changed, stop removed ones. Mutates `pubs`."""
    for cid in list(pubs):
        if cid not in wanted or pubs[cid].source != wanted[cid]["source"]:
            pubs.pop(cid).stop()
            log(f"[{cid}] removed or source changed: stopped")
    for cid, cam in wanted.items():
        if cid not in pubs:
            pubs[cid] = Publisher(cid, cam["source"], log)
            pubs[cid].start()
            log(f"[{cid}] added")
