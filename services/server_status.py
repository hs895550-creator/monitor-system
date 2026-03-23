from __future__ import annotations

import socket


def check_health(host: str = "127.0.0.1", port: int = 8000, timeout_seconds: float = 0.6) -> tuple[bool, str]:
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        s.settimeout(float(timeout_seconds))
        try:
            s.connect((host, int(port)))
            return True, ""
        finally:
            try:
                s.close()
            except Exception:
                pass
    except Exception as e:
        return False, str(e)
