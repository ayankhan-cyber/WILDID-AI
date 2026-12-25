"""Start, stop and inspect the background services (stream + detect) from the dashboard or scripts.

Each service writes logs/<name>.pid. A pid only counts if that process is really running the matching script, so a stale
pid file (after a crash or reboot) never shows as 'running'.
"""
import os
import signal
import subprocess
import sys
import time
from pathlib import Path

import psutil

import config

SERVICES = {"stream": "stream_service.py", "detect": "detect_service.py", "monitor": "monitor.py"}   # monitor = legacy


def _pidfile(name):
    return config.LOGS_DIR / f"{name}.pid"


def write_pidfile(name):
    import atexit
    config.LOGS_DIR.mkdir(parents=True, exist_ok=True)
    _pidfile(name).write_text(str(os.getpid()))
    atexit.register(lambda: _pidfile(name).unlink(missing_ok=True))


def service_pid(name):
    try:
        pid = int(_pidfile(name).read_text().strip())
        proc = psutil.Process(pid)
        if proc.is_running() and any(Path(part).name == SERVICES[name] for part in proc.cmdline()):
            return pid
    except (OSError, ValueError, psutil.Error):
        pass
    return None


def start_service(name, args=()):
    """Launch scripts/<service> detached, output to logs/<name>.log. Returns the pid (existing one if already running)."""
    if (pid := service_pid(name)):
        return pid
    clear_stop(name)
    config.LOGS_DIR.mkdir(parents=True, exist_ok=True)
    flags = subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0
    with open(config.LOGS_DIR / f"{name}.log", "ab") as log:
        p = subprocess.Popen([sys.executable, "-u", str(config.BASE_DIR / "scripts" / SERVICES[name]), *args],
                             stdout=log, stderr=log, cwd=str(config.BASE_DIR), env=os.environ.copy(), creationflags=flags)
    return p.pid


def _stopfile(name):
    return config.LOGS_DIR / f"{name}.stop"


def stop_requested(name):
    return _stopfile(name).exists()


def clear_stop(name):
    _stopfile(name).unlink(missing_ok=True)


def install_signal_handlers(callback):
    """Ctrl+C / Ctrl+Break / SIGTERM call `callback()` once so the service can shut down cleanly."""
    for sig in (getattr(signal, n, None) for n in ("SIGINT", "SIGTERM", "SIGBREAK")):
        if sig is not None:
            signal.signal(sig, lambda *_: callback())


def stop_service(name, wait=12.0):
    """Ask the service to stop (stop-file, polled by its main loop); force-kill only if it has not exited in `wait` s."""
    pid = service_pid(name)
    if not pid:
        return None
    config.LOGS_DIR.mkdir(parents=True, exist_ok=True)
    _stopfile(name).write_text("stop")
    proc = psutil.Process(pid)
    try:
        proc.wait(wait)
    except psutil.TimeoutExpired:
        proc.kill()
    finally:
        clear_stop(name)
    return pid


# legacy names used by the old dashboard page and tests
def monitor_pid():
    return service_pid("monitor")


def stop_monitor():
    pid = monitor_pid()
    if pid:
        psutil.Process(pid).terminate()
    return pid


def live_running():
    """True when the new live pipeline (stream + detect) is up."""
    return bool(service_pid("stream") and service_pid("detect"))
