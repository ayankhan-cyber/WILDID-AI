"""Know whether the monitor process is already running (survives dashboard reloads)."""
from pathlib import Path

import psutil

import config

PIDFILE = config.LOGS_DIR / "monitor.pid"


def monitor_pid():
    try:
        pid = int(PIDFILE.read_text().strip())
        proc = psutil.Process(pid)
        if proc.is_running() and any(Path(part).name == "monitor.py" for part in proc.cmdline()):
            return pid
    except (OSError, ValueError, psutil.Error):
        pass
    return None


def stop_monitor():
    pid = monitor_pid()
    if pid:
        psutil.Process(pid).terminate()
    return pid
