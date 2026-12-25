import ipaddress
import json
import socket
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest

from src import health, netcheck, phone_gps, procs, streaming
from src import profile_db as db


def adapter(name, ip, bits=24, vpn=False):
    return {"name": name, "ip": ip, "net": ipaddress.ip_network(f"{ip}/{bits}", strict=False), "vpn": vpn}


WIFI, TUNNEL = adapter("Wi-Fi", "192.168.43.55"), adapter("ProTUN", "10.2.0.2", 32, True)
PHONE = "http://192.168.43.24:8080/video"


@pytest.mark.parametrize("error,nets,source,code,says", [
    (ConnectionRefusedError(), [WIFI], PHONE, "refused", "Start server"),
    (PermissionError(13, "forbidden"), [WIFI, TUNNEL], PHONE, "blocked", "VPN"),
    (PermissionError(13, "forbidden"), [WIFI], PHONE, "blocked", "Firewall"),
    (TimeoutError(), [WIFI], PHONE, "silent", "Find my phone"),
    (TimeoutError(), [WIFI, TUNNEL], PHONE, "silent", "ProTUN"),
    (TimeoutError(), [WIFI], "http://192.168.1.50:8080/video", "other_network", "same Wi-Fi"),
    (TimeoutError(), [TUNNEL], PHONE, "offline", "same Wi-Fi"),
])
def test_diagnosis_names_the_real_problem(monkeypatch, error, nets, source, code, says):
    def fail(*a, **k):
        raise error
    monkeypatch.setattr(netcheck.socket, "create_connection", fail)
    monkeypatch.setattr(netcheck, "adapters", lambda: nets)
    d = netcheck.diagnose(source)
    assert d["code"] == code and says in d["why"] + d["fix"]


def test_latest_never_waits(monkeypatch):
    import time
    gate = threading.Event()
    monkeypatch.setattr(netcheck, "_known", {})
    monkeypatch.setattr(netcheck, "diagnose", lambda s: gate.wait(5) and {"code": "silent"})
    t = time.time()
    assert netcheck.latest("x") is None and netcheck.latest("x") is None and time.time() - t < .5
    assert netcheck._busy == {"x"}                                            # one measurement at a time
    gate.set()
    for _ in range(100):
        if netcheck.latest("x"):
            break
        time.sleep(.02)
    assert netcheck.latest("x") == {"code": "silent"} and not netcheck._busy


def test_webcam_and_file_have_no_network_diagnosis():
    assert netcheck.diagnose("0") is None and netcheck.diagnose("C:/clip.mp4") is None


def test_adapters_tell_wifi_from_vpn_and_virtual(monkeypatch):
    A = lambda ip, mask: type("A", (), {"family": socket.AF_INET, "address": ip, "netmask": mask})()
    up = type("S", (), {"isup": True})()
    down = type("S", (), {"isup": False})()
    monkeypatch.setattr(netcheck.psutil, "net_if_addrs", lambda: {
        "Wi-Fi": [A("192.168.43.55", "255.255.255.0")], "ProTUN": [A("10.2.0.2", "255.255.255.255")], "vEthernet (WSL)": [A("172.20.0.1", "255.255.240.0")],
        "Ethernet": [A("192.168.0.9", "255.255.255.0")], "Loopback": [A("127.0.0.1", "255.0.0.0")]})
    monkeypatch.setattr(netcheck.psutil, "net_if_stats", lambda: {"Wi-Fi": up, "ProTUN": up, "vEthernet (WSL)": up, "Ethernet": down, "Loopback": up})
    assert [(a["name"], a["vpn"]) for a in netcheck.adapters()] == [("Wi-Fi", False), ("ProTUN", True)]
    assert [netcheck.prefix(a) for a in netcheck.wifi()] == ["192.168.43."]
    hosts = netcheck._hosts()
    assert len(hosts) == 253 and "192.168.43.55" not in hosts and "192.168.43.24" in hosts


@pytest.fixture()
def server():
    pages = {}

    class H(BaseHTTPRequestHandler):
        def do_GET(self):
            self.send_response(200 if self.path in pages else 404)
            self.end_headers()
            self.wfile.write(pages.get(self.path, b"no"))

        def log_message(self, *a):
            pass
    s = HTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=s.serve_forever, daemon=True).start()
    yield pages, s.server_port
    s.shutdown()
    s.server_close()


def test_finder_accepts_only_a_camera_app(server):
    pages, port = server
    look = lambda: netcheck.find_phones(["127.0.0.1"], (port,), .5)
    assert look() == []                                                      # some other web server on that port
    pages["/status.json"] = b'{"hello": 1}'
    assert look() == []
    pages["/status.json"] = json.dumps({"curvals": {}, "deviceInfo": {"manufacturer": "OPPO", "model": "A5"}}).encode()
    assert look() == [{"address": f"127.0.0.1:{port}", "name": "OPPO A5"}]
    assert netcheck.find_phones([]) == []


def test_health_points_at_the_first_missing_step(tmp_path, monkeypatch):
    import config
    monkeypatch.setattr(config, "DATABASE_PATH", tmp_path / "h.db")
    db.init_db()
    running, live = set(), set()
    monkeypatch.setattr(procs, "service_pid", lambda n: 1 if n in running else None)
    monkeypatch.setattr(streaming, "stream_status", lambda c: {"live": c in live})
    states = lambda: {s["key"]: s["state"] for s in health.check(db.list_cameras())}
    assert states() == {"camera": "todo", "monitoring": "later", "video": "later", "location": "later"}
    db.upsert_camera("P", "Phone", None, None, 1, PHONE, camera_type="PHONE")
    assert states() == {"camera": "done", "monitoring": "todo", "video": "later", "location": "later"}
    running |= {"stream", "detect"}
    assert states()["video"] == "todo"
    live.add("P")
    assert states() == {"camera": "done", "monitoring": "done", "video": "done", "location": "todo"}
    phone_gps.save_fix("P", {"latitude": 20.0, "longitude": 79.0, "accuracy_m": 5, "timestamp": __import__("datetime").datetime.now().astimezone().isoformat()})
    assert set(states().values()) == {"done"}


def test_new_address_keeps_everything_else(tmp_path):
    p = tmp_path / "c.db"
    db.init_db(p)
    db.upsert_camera("P", "North gate", None, None, 0, "http://1.1.1.1:8080/video", path=p, camera_type="PHONE")
    db.set_camera_source("P", PHONE, p)
    c = db.list_cameras(p)[0]
    assert (c["name"], c["source"], c["camera_type"], c["status"], c["is_demo"]) == ("North gate", PHONE, "PHONE", "unknown", 0)
