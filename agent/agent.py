import argparse
import json
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path
from threading import Lock


def _now_local():
    return datetime.now().astimezone()


def _iso_seconds(dt):
    return dt.isoformat(timespec="seconds")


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

if sys.platform == "win32":
    try:
        import psutil
    except Exception:
        psutil = None
    try:
        import win32gui
        import win32process
    except Exception:
        win32gui = None
        win32process = None
else:
    psutil = None
    win32gui = None
    win32process = None


def load_config(config_path: str) -> dict:
    p = Path(config_path)
    raw = p.read_text(encoding="utf-8")
    cfg = json.loads(raw)
    if not isinstance(cfg, dict):
        raise ValueError("config_invalid")

    employee_id = cfg.get("employee_id")
    employee_name = cfg.get("employee_name", "")
    device_id = cfg.get("device_id", "")
    role = cfg.get("role", "member")
    leader_id = cfg.get("leader_id", "")
    leader_name = cfg.get("leader_name", "")
    server_url = cfg.get("server_url")
    interval = cfg.get("interval", 1.0)

    if not isinstance(employee_id, str) or not employee_id.strip():
        raise ValueError("employee_id_invalid")
    if employee_name is None:
        employee_name = ""
    if not isinstance(employee_name, str):
        raise ValueError("employee_name_invalid")
    if device_id is None:
        device_id = ""
    if not isinstance(device_id, str):
        raise ValueError("device_id_invalid")
    if not isinstance(role, str) or role.strip() not in ("admin", "leader", "member"):
        raise ValueError("role_invalid")
    if leader_id is None:
        leader_id = ""
    if not isinstance(leader_id, str):
        raise ValueError("leader_id_invalid")
    if leader_name is None:
        leader_name = ""
    if not isinstance(leader_name, str):
        raise ValueError("leader_name_invalid")
    if not isinstance(server_url, str) or not server_url.strip():
        raise ValueError("server_url_invalid")

    try:
        interval_f = float(interval)
    except Exception:
        raise ValueError("interval_invalid")

    if interval_f <= 0:
        interval_f = 1.0

    server_url = server_url.strip().rstrip("/")
    return {
        "employee_id": employee_id.strip(),
        "employee_name": employee_name.strip(),
        "device_id": device_id.strip(),
        "role": role.strip(),
        "leader_id": leader_id.strip(),
        "leader_name": leader_name.strip(),
        "server_url": server_url,
        "interval": interval_f,
    }


def get_foreground_window_info():
    if sys.platform != "win32":
        raise RuntimeError("only_windows")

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

    return {"pid": int(pid) if pid else None, "app_name": app_name, "window_title": title}


def _run_osascript(script: str):
    if sys.platform != "darwin":
        raise RuntimeError("only_macos")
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
    if sys.platform == "win32":
        return get_foreground_window_info()
    if sys.platform == "darwin":
        app_name = get_frontmost_app_name_macos()
        if not app_name:
            return None
        return {"pid": None, "app_name": app_name, "window_title": ""}
    raise RuntimeError("unsupported_platform")


class IdleTracker:
    def __init__(self):
        self._lock = Lock()
        self.last_input_time = time.time()
        self._keyboard_listener = None
        self._mouse_listener = None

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

    def get_current_status(self) -> str:
        return "idle" if self.get_idle_seconds() >= 10 else "active"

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
        self._keyboard_listener = kb
        self._mouse_listener = ms


def _make_record(
    employee_id,
    employee_name,
    device_id,
    role,
    leader_id,
    leader_name,
    app_name,
    window_title,
    start_dt,
    end_dt,
    duration_seconds,
    idle_seconds,
    current_status,
):
    payload = {
        "employee_id": employee_id,
        "employee_name": employee_name,
        "device_id": device_id,
        "role": role,
        "leader_id": leader_id,
        "leader_name": leader_name,
        "app_name": app_name,
        "window_title": window_title,
        "start_time": _iso_seconds(start_dt),
        "end_time": _iso_seconds(end_dt),
        "duration_seconds": duration_seconds,
        "idle_seconds": idle_seconds,
        "current_status": current_status,
    }
    return payload


def _post_record(server_url, payload):
    url = f"{server_url}/app_usage"
    try:
        if requests is None:
            raise RuntimeError("requests_not_available")
        requests.post(url, json=payload, timeout=5)
    except Exception as e:
        print(f"post_failed: {e}", file=sys.stderr)


def monitor_app_usage(employee_id, employee_name, device_id, role, leader_id, leader_name, server_url, interval_seconds=1.0):
    if interval_seconds <= 0:
        interval_seconds = 1.0

    idle_tracker = IdleTracker()
    idle_tracker.start()

    current_app = None
    current_title = None
    current_start = None

    heartbeat_interval_seconds = 5.0
    heartbeat_next_tick = time.monotonic() + heartbeat_interval_seconds

    next_tick = time.monotonic()
    try:
        while True:
            next_tick += interval_seconds
            now_dt = _now_local()
            idle_seconds = idle_tracker.get_idle_seconds()
            current_status = "idle" if idle_seconds >= 10 else "active"
            now_mono = time.monotonic()

            info = None
            try:
                info = get_active_app_info()
            except Exception:
                info = None

            if info and info.get("app_name"):
                app = info.get("app_name")
                title = info.get("window_title") or ""

                if current_app is None:
                    current_app = app
                    current_title = title
                    current_start = now_dt
                elif app != current_app:
                    end_dt = now_dt
                    duration = int((end_dt - current_start).total_seconds())
                    if duration < 0:
                        duration = 0
                    payload = _make_record(
                        employee_id,
                        employee_name,
                        device_id,
                        role,
                        leader_id,
                        leader_name,
                        current_app,
                        current_title or "",
                        current_start,
                        end_dt,
                        duration,
                        idle_seconds,
                        current_status,
                    )
                    print(json.dumps(payload, ensure_ascii=False))
                    _post_record(server_url, payload)
                    current_app = app
                    current_title = title
                    current_start = now_dt
                else:
                    current_title = title

            if now_mono >= heartbeat_next_tick:
                if current_app is not None and current_start is not None:
                    end_dt = now_dt
                    duration = int((end_dt - current_start).total_seconds())
                    if duration < 0:
                        duration = 0
                    payload = _make_record(
                        employee_id,
                        employee_name,
                        device_id,
                        role,
                        leader_id,
                        leader_name,
                        current_app,
                        current_title or "",
                        current_start,
                        end_dt,
                        duration,
                        idle_seconds,
                        current_status,
                    )
                    print(json.dumps(payload, ensure_ascii=False))
                    _post_record(server_url, payload)
                heartbeat_next_tick += heartbeat_interval_seconds

            sleep_s = next_tick - time.monotonic()
            if sleep_s > 0:
                time.sleep(sleep_s)
    except KeyboardInterrupt:
        if current_app is not None and current_start is not None:
            end_dt = _now_local()
            duration = int((end_dt - current_start).total_seconds())
            if duration < 0:
                duration = 0
            idle_seconds = idle_tracker.get_idle_seconds()
            current_status = "idle" if idle_seconds >= 10 else "active"
            payload = _make_record(
                employee_id,
                employee_name,
                device_id,
                role,
                leader_id,
                leader_name,
                current_app,
                current_title or "",
                current_start,
                end_dt,
                duration,
                idle_seconds,
                current_status,
            )
            print(json.dumps(payload, ensure_ascii=False))
            _post_record(server_url, payload)
        return 0


def main(argv=None):
    p = argparse.ArgumentParser(prog="agent", description="软件使用监控：前台应用切换与时长统计")
    p.add_argument("--config", default=str(Path(__file__).with_name("config.json")), help="配置文件路径")
    args = p.parse_args(argv)

    if sys.platform not in ("win32", "darwin"):
        raise SystemExit("仅支持 Windows 或 macOS")

    if requests is None:
        raise SystemExit("缺少依赖：请安装 requests")
    if pynput_keyboard is None or pynput_mouse is None:
        raise SystemExit("缺少依赖：请安装 pynput")
    if sys.platform == "win32":
        if psutil is None or win32gui is None or win32process is None:
            raise SystemExit("缺少依赖：请安装 pywin32、psutil")

    cfg = load_config(args.config)
    if cfg["role"] != "member":
        return 0
    return monitor_app_usage(
        employee_id=cfg["employee_id"],
        employee_name=cfg["employee_name"],
        device_id=cfg["device_id"],
        role=cfg["role"],
        leader_id=cfg["leader_id"],
        leader_name=cfg["leader_name"],
        server_url=cfg["server_url"],
        interval_seconds=cfg["interval"],
    )


if __name__ == "__main__":
    raise SystemExit(main())
