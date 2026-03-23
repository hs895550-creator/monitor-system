import argparse
import hashlib
import json
import os
import socket
import sys
import tempfile
import time
import uuid
from datetime import datetime
from pathlib import Path
from threading import Lock


def _now_local():
    return datetime.now().astimezone()


def _iso_seconds(dt):
    return dt.isoformat(timespec="seconds")


def _ensure_logs_dir() -> Path:
    p = Path(__file__).resolve().with_name("logs")
    p.mkdir(parents=True, exist_ok=True)
    return p


def _log_line(msg: str) -> None:
    ts = _now_local().strftime("%Y-%m-%d %H:%M:%S")
    line = f"[{ts}] {msg}\n"
    try:
        log_path = _ensure_logs_dir() / "agent.log"
        log_path.write_text(log_path.read_text(encoding="utf-8") + line, encoding="utf-8")
    except Exception:
        try:
            log_path = _ensure_logs_dir() / "agent.log"
            with log_path.open("a", encoding="utf-8") as f:
                f.write(line)
        except Exception:
            return


def _normalize_server_url(server_url: str) -> str:
    s = (server_url or "").strip()
    if not s:
        return s
    if s.endswith("/app_usage") or s.endswith("/ingest"):
        return s
    return s.rstrip("/") + "/ingest"


def _generate_device_id() -> str:
    host = socket.gethostname()
    mac = uuid.getnode()
    seed = f"{host}|{mac}".encode("utf-8", errors="ignore")
    h = hashlib.sha256(seed).hexdigest()[:12].upper()
    return f"D{h}"


def load_config(config_path: str) -> dict:
    p = Path(config_path)
    cfg = json.loads(p.read_text(encoding="utf-8"))
    if not isinstance(cfg, dict):
        raise ValueError("config_invalid")

    employee_id = cfg.get("employee_id", "")
    employee_name = cfg.get("employee_name", "")
    leader_id = cfg.get("leader_id", "")
    leader_name = cfg.get("leader_name", "")
    device_id = cfg.get("device_id", "") or ""
    server_url = cfg.get("server_url", "")
    interval = cfg.get("interval", 5)

    if not isinstance(employee_id, str) or not employee_id.strip():
        raise ValueError("employee_id_invalid")
    if employee_name is None:
        employee_name = ""
    if not isinstance(employee_name, str):
        raise ValueError("employee_name_invalid")
    if not isinstance(leader_id, str):
        raise ValueError("leader_id_invalid")
    if leader_name is None:
        leader_name = ""
    if not isinstance(leader_name, str):
        raise ValueError("leader_name_invalid")
    if device_id is None:
        device_id = ""
    if not isinstance(device_id, str):
        raise ValueError("device_id_invalid")
    if not isinstance(server_url, str) or not server_url.strip():
        raise ValueError("server_url_invalid")

    try:
        interval_f = float(interval)
    except Exception:
        interval_f = 5.0
    if interval_f < 3:
        interval_f = 3.0
    if interval_f > 5:
        interval_f = 5.0

    device_id = device_id.strip() or _generate_device_id()
    return {
        "employee_id": employee_id.strip(),
        "employee_name": employee_name.strip(),
        "leader_id": leader_id.strip(),
        "leader_name": leader_name.strip(),
        "device_id": device_id,
        "server_url": _normalize_server_url(server_url),
        "interval": interval_f,
    }


try:
    import requests
except Exception:
    requests = None


try:
    from pynput import keyboard as pynput_keyboard
    from pynput import mouse as pynput_mouse
except Exception:
    pynput_keyboard = None
    pynput_mouse = None


def _run_osascript(script: str):
    try:
        import subprocess
    except Exception:
        subprocess = None
    if subprocess is None:
        return None, "subprocess_not_available"
    try:
        p = subprocess.run(["osascript", "-e", script], capture_output=True, text=True, check=False)
    except FileNotFoundError:
        return None, "osascript_not_found"
    except Exception as e:
        return None, str(e)
    if p.returncode != 0:
        stderr = (p.stderr or "").strip()
        return None, stderr or f"exit_{p.returncode}"
    out = (p.stdout or "").strip()
    return out if out else None, None


def get_frontmost_app_name_macos():
    script = 'tell application "System Events" to get name of first application process whose frontmost is true'
    out, err = _run_osascript(script)
    if err or not out:
        return None
    return out


def get_active_app_info():
    if sys.platform == "darwin":
        app_name = get_frontmost_app_name_macos()
        if not app_name:
            return None
        return {"app_name": app_name, "window_title": ""}
    if sys.platform == "win32":
        try:
            import psutil
            import win32gui
            import win32process
        except Exception:
            return None
        hwnd = win32gui.GetForegroundWindow()
        if not hwnd:
            return None
        title = win32gui.GetWindowText(hwnd) or ""
        _, pid = win32process.GetWindowThreadProcessId(hwnd)
        app_name = None
        try:
            if pid:
                app_name = psutil.Process(pid).name()
        except Exception:
            app_name = None
        if not app_name:
            return None
        return {"app_name": app_name, "window_title": title}
    return None


class IdleTracker:
    def __init__(self):
        self._lock = Lock()
        self.last_input_time = time.time()

    def touch(self):
        now = time.time()
        with self._lock:
            self.last_input_time = now

    def get_idle_seconds(self) -> int:
        now = time.time()
        with self._lock:
            last = self.last_input_time
        idle = int(now - last)
        if idle < 0:
            return 0
        return idle

    def start(self):
        if pynput_keyboard is None or pynput_mouse is None:
            raise RuntimeError("pynput_not_available")

        def on_any_event(*_args, **_kwargs):
            self.touch()

        kb = pynput_keyboard.Listener(on_press=on_any_event, on_release=on_any_event)
        ms = pynput_mouse.Listener(on_move=on_any_event, on_click=on_any_event, on_scroll=on_any_event)
        kb.daemon = True
        ms.daemon = True
        kb.start()
        ms.start()


def _post_record(url: str, payload: dict) -> bool:
    if requests is None:
        _log_line("upload_failed: requests_not_available")
        return False
    try:
        resp = requests.post(url, json=payload, timeout=5)
        if not resp.ok:
            _log_line(f"upload_failed: status={resp.status_code}")
            return False
        return True
    except Exception as e:
        _log_line(f"upload_failed: {e}")
        return False


def _capture_screenshot_file() -> Path | None:
    try:
        import subprocess
    except Exception:
        subprocess = None
    if subprocess is None:
        return None

    out_path = Path(tempfile.gettempdir()) / f"agent_shot_{uuid.uuid4().hex}.png"
    try:
        if sys.platform == "darwin":
            p = subprocess.run(["screencapture", "-x", "-t", "png", str(out_path)], capture_output=True, text=True, check=False)
            if p.returncode != 0:
                return None
            return out_path if out_path.exists() else None
        if sys.platform == "win32":
            ps = (
                "Add-Type -AssemblyName System.Windows.Forms; "
                "Add-Type -AssemblyName System.Drawing; "
                "$bounds=[System.Windows.Forms.Screen]::PrimaryScreen.Bounds; "
                "$bmp=New-Object System.Drawing.Bitmap $bounds.Width, $bounds.Height; "
                "$graphics=[System.Drawing.Graphics]::FromImage($bmp); "
                "$graphics.CopyFromScreen($bounds.Location, [System.Drawing.Point]::Empty, $bounds.Size); "
                f"$bmp.Save('{str(out_path).replace('\\\\', '\\\\\\\\')}', [System.Drawing.Imaging.ImageFormat]::Png); "
                "$graphics.Dispose(); $bmp.Dispose();"
            )
            p = subprocess.run(["powershell", "-NoProfile", "-Command", ps], capture_output=True, text=True, check=False)
            if p.returncode != 0:
                return None
            return out_path if out_path.exists() else None
        return None
    except Exception:
        return None


def _post_ingest(url: str, payload: dict, screenshot_path: Path | None) -> bool:
    if requests is None:
        _log_line("upload_failed: requests_not_available")
        return False
    try:
        files = None
        if screenshot_path and screenshot_path.exists():
            files = {"screenshot": (screenshot_path.name, screenshot_path.read_bytes(), "image/png")}
        resp = requests.post(url, data={k: str(v) for k, v in payload.items()}, files=files, timeout=10)
        if not resp.ok:
            _log_line(f"upload_failed: status={resp.status_code}")
            return False
        return True
    except Exception as e:
        _log_line(f"upload_failed: {e}")
        return False
    finally:
        try:
            if screenshot_path and screenshot_path.exists():
                screenshot_path.unlink()
        except Exception:
            pass


def run_agent(config_path: str) -> int:
    cfg = load_config(config_path)
    _log_line(
        "agent_started "
        + " ".join(
            [
                f"employee_id={cfg['employee_id']}",
                f"leader_id={cfg['leader_id']}",
                f"device_id={cfg['device_id']}",
                f"server_url={cfg['server_url']}",
                f"interval={cfg['interval']}",
            ]
        )
    )

    idle_tracker = IdleTracker()
    try:
        idle_tracker.start()
    except Exception as e:
        _log_line(f"idle_tracker_start_failed: {e}")
        return 2

    interval_s = float(cfg["interval"])
    last_upload_ts = 0.0
    current_app = ""
    current_title = ""
    current_start = _now_local()

    while True:
        now_dt = _now_local()
        now_ts = time.time()
        info = get_active_app_info() or {}
        app_name = str(info.get("app_name") or "")
        window_title = str(info.get("window_title") or "")

        if app_name and app_name != current_app:
            current_app = app_name
            current_title = window_title
            current_start = now_dt
        elif window_title != current_title and window_title:
            current_title = window_title

        if now_ts - last_upload_ts >= interval_s:
            idle_seconds = idle_tracker.get_idle_seconds()
            current_status = "idle" if idle_seconds >= 10 else "active"
            duration_seconds = int((now_dt - current_start).total_seconds())
            if duration_seconds < 0:
                duration_seconds = 0

            payload = {
                "employee_id": cfg["employee_id"],
                "employee_name": cfg["employee_name"],
                "leader_id": cfg["leader_id"],
                "leader_name": cfg["leader_name"],
                "device_id": cfg["device_id"],
                "app_name": current_app or app_name or "unknown",
                "window_title": current_title or window_title or "",
                "start_time": _iso_seconds(current_start),
                "end_time": _iso_seconds(now_dt),
                "duration_seconds": duration_seconds,
                "idle_seconds": idle_seconds,
                "current_status": current_status,
            }

            shot = _capture_screenshot_file()
            ok = _post_ingest(cfg["server_url"], payload, shot)
            if (not ok) and cfg["server_url"].endswith("/ingest"):
                ok = _post_record(cfg["server_url"].replace("/ingest", "/app_usage"), {**payload, "role": "member"})
            if ok:
                _log_line(f"upload_ok status={current_status} idle_seconds={idle_seconds} duration_seconds={duration_seconds}")
                last_upload_ts = now_ts
            else:
                time.sleep(2.0)
                continue

        time.sleep(0.2)


def main(argv=None) -> int:
    p = argparse.ArgumentParser(prog="agent", description="业务员端：采集并上传（无界面）")
    p.add_argument("--config", default=str(Path(__file__).resolve().with_name("agent").joinpath("config.json")), help="配置文件路径")
    args = p.parse_args(argv)

    if sys.platform not in ("darwin", "win32"):
        _log_line(f"unsupported_platform: {sys.platform}")
        return 3
    return run_agent(args.config)


if __name__ == "__main__":
    raise SystemExit(main())
