"""Why can't this computer reach the phone? Plain answers from the computer's own network state, and a finder for the phone.

Nothing here changes any setting. The finder only looks at the Wi-Fi this computer is on, only at the camera app's port, and only when
a person presses the button.
"""
import ipaddress
import json
import re
import socket
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from urllib.parse import urlsplit
from urllib.request import urlopen

import psutil

from src import phone_gps

VPN = re.compile(r"vpn|\btun|tun\b|\btap|wireguard|proton|nordlynx|warp|tailscale|zerotier|\bppp", re.I)
VIRTUAL = re.compile(r"vethernet|hyper-v|virtualbox|vmware|\bwsl|docker|bluetooth|loopback", re.I)
APP_PORT = 8080                         # IP Webcam's own default
STATUS_KEYS = {"curvals", "video_connections", "video_status"}


def adapters():
    """[{'name', 'ip', 'net', 'vpn'}] of network adapters that are switched on and have a usable IPv4 address."""
    stats, out = psutil.net_if_stats(), []
    for name, addrs in psutil.net_if_addrs().items():
        if not (name in stats and stats[name].isup) or VIRTUAL.search(name):
            continue
        for a in addrs:
            if a.family != socket.AF_INET or a.address.startswith(("127.", "169.254.")):
                continue
            net = ipaddress.ip_network(f"{a.address}/{a.netmask or '255.255.255.255'}", strict=False)
            out.append({"name": name, "ip": a.address, "net": net, "vpn": bool(VPN.search(name)) or net.prefixlen >= 31})
    return out


def wifi(found=None):
    """The adapters a phone on the same Wi-Fi or hotspot could be reached through."""
    return [a for a in (adapters() if found is None else found) if not a["vpn"] and ipaddress.ip_address(a["ip"]).is_private]


def prefix(a):
    """'192.168.43.' for a normal home network: what the phone's address must start with."""
    return a["ip"].rsplit(".", 1)[0] + "."


def diagnose(source, timeout=2.0):
    """{'code', 'why', 'fix'}: can the camera's web server be reached and, if not, what should the person do next?

    code: ok | blocked | refused | offline | other_network | silent. None when the source is not a network address (webcam, file).
    """
    base = phone_gps.base_url(source)
    if not base:
        return None
    u = urlsplit(base[0])
    host, port = u.hostname, u.port or (443 if u.scheme == "https" else 80)
    try:
        socket.create_connection((host, port), timeout).close()
        return {"code": "ok", "why": "", "fix": ""}
    except ConnectionRefusedError:
        return {"code": "refused", "why": "The phone was found, but its camera app is not sending video.",
                "fix": "Open IP Webcam on the phone and press **Start server**. Keep the app open and the screen on."}
    except PermissionError:
        blocked = True
    except OSError:
        blocked = False
    nets = adapters()
    vpn = ", ".join(a["name"] for a in nets if a["vpn"])
    home = wifi(nets)
    if blocked:
        return {"code": "blocked", "why": f"This computer is blocking the connection{f' (a VPN is on: {vpn})' if vpn else ''}.",
                "fix": "Disconnect the VPN, or allow local network access in its settings." if vpn else "Allow Python in Windows Firewall, or switch off any VPN."}
    if not home:
        return {"code": "offline", "why": "This computer is not on a Wi-Fi network.", "fix": "Join the same Wi-Fi or hotspot as the phone."}
    try:
        inside = any(ipaddress.ip_address(host) in a["net"] for a in home)
    except ValueError:                                          # a host name, not a number: cannot tell which network it is on
        inside = True
    if not inside:
        return {"code": "other_network", "why": f"{host} is not on this computer's Wi-Fi. Here, addresses start with {prefix(home[0])}",
                "fix": "The phone probably has a new address, or is on another Wi-Fi. Put both on the same Wi-Fi, then press **Find my phone**."}
    return {"code": "silent", "why": f"No answer from {host}.",
            "fix": "Open IP Webcam and press **Start server**, keep the screen on, then press **Find my phone**: the address may have changed."
                   + (f" A VPN is on ({vpn}); switch it off if this does not help." if vpn else "")}


_known, _busy, _lock = {}, set(), threading.Lock()


def _measure(source):
    try:
        result = diagnose(source)
    finally:
        with _lock:
            _busy.discard(source)
    with _lock:
        _known[source] = (time.time(), result)


def latest(source, max_age=8.0):
    """The newest diagnosis without waiting: it is measured in the background, because an unreachable phone takes 2 s to give up on.
    None until the first result is there."""
    now = time.time()
    with _lock:
        at, result = _known.get(source, (0.0, None))
        start = now - at > max_age and source not in _busy
        if start:
            _busy.add(source)
    if start:
        threading.Thread(target=_measure, args=(source,), daemon=True, name="netcheck").start()
    return result if now - at < 60 else None


def _hosts():
    out = []
    for a in wifi():
        net = a["net"] if a["net"].prefixlen >= 24 else ipaddress.ip_network(f"{a['ip']}/24", strict=False)
        out += [str(h) for h in net.hosts() if str(h) != a["ip"]]
    return list(dict.fromkeys(out))[:1024]


def _camera_app(host, port, timeout):
    """{'address', 'name'} if a camera app that speaks IP Webcam's status page answers there."""
    try:
        socket.create_connection((host, port), timeout).close()
        with urlopen(f"http://{host}:{port}/status.json", timeout=3) as r:
            d = json.loads(r.read(200_000))
    except (OSError, ValueError):
        return None
    if not isinstance(d, dict) or not STATUS_KEYS & set(d):
        return None
    info = d.get("deviceInfo")
    name = " ".join(str(info[k]) for k in ("manufacturer", "model", "name") if info.get(k)) if isinstance(info, dict) else str(info or "")
    return {"address": f"{host}:{port}", "name": name[:40]}


def find_phones(hosts=None, ports=(APP_PORT,), timeout=1.2):
    """Phones on this Wi-Fi whose camera app is running: [{'address': '10.0.0.5:8080', 'name'}]. Takes about 4 seconds."""
    todo = [(h, p) for h in (_hosts() if hosts is None else hosts) for p in ports]
    if not todo:
        return []
    with ThreadPoolExecutor(96) as pool:
        return [r for r in pool.map(lambda t: _camera_app(*t, timeout), todo) if r]
