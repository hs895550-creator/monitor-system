import argparse
import json
import os
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path

from server.database import get_agent_last_seen, insert_alert_event, init_db


def _now_local():
    return datetime.now().astimezone()


def _ensure_logs_dir() -> Path:
    p = Path(__file__).resolve().with_name("logs")
    p.mkdir(parents=True, exist_ok=True)
    return p


def _log_line(msg: str) -> None:
    ts = _now_local().strftime("%Y-%m-%d %H:%M:%S")
    line = f"[{ts}] {msg}\n"
    try:
        log_path = _ensure_logs_dir() / "watchdog.log"
        with log_path.open("a", encoding="utf-8") as f:
            f.write(line)
    except Exception:
        return


def _load_agent_config(path: str) -> dict:
    p = Path(path)
    cfg = json.loads(p.read_text(encoding="utf-8"))
    if not isinstance(cfg, dict):
        return {}
    return {
        "employee_id": str(cfg.get("employee_id") or "").strip(),
        "employee_name": str(cfg.get("employee_name") or "").strip(),
        "leader_id": str(cfg.get("leader_id") or "").strip(),
        "leader_name": str(cfg.get("leader_name") or "").strip(),
        "device_id": str(cfg.get("device_id") or "").strip(),
    }


def _parse_dt(dt_s: str) -> datetime | None:
    if not dt_s:
        return None
    try:
        dt = datetime.fromisoformat(dt_s)
    except Exception:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=datetime.now().astimezone().tzinfo)
    return dt


class Watchdog:
    def __init__(self, db_path: str, agent_config: str, interval_seconds: int = 5, heartbeat_timeout_seconds: int = 15):
        self.db_path = db_path
        self.agent_config = agent_config
        self.interval_seconds = int(interval_seconds)
        self.heartbeat_timeout_seconds = int(heartbeat_timeout_seconds)
        self.proc: subprocess.Popen | None = None
        self.offline_active = False

        init_db(self.db_path)

    def _get_identity(self) -> dict:
        cfg = _load_agent_config(self.agent_config)
        if not cfg.get("employee_id") or not cfg.get("leader_id") or not cfg.get("device_id"):
            raise RuntimeError("agent_config_missing_fields")
        return cfg

    def _start_agent(self) -> None:
        agent_py = str(Path(__file__).resolve().with_name("agent.py"))
        cmd = [sys.executable, agent_py, "--config", self.agent_config]
        self.proc = subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        _log_line(f"agent_started pid={self.proc.pid}")

    def _ensure_agent_running(self, identity: dict) -> None:
        if self.proc is None:
            self._start_agent()
            insert_alert_event(
                db_path=self.db_path,
                employee_id=identity["employee_id"],
                employee_name=identity["employee_name"],
                leader_id=identity["leader_id"],
                leader_name=identity["leader_name"],
                device_id=identity["device_id"],
                alert_type="agent_restart",
                status="resolved",
                message="守护程序自动拉起",
                created_at=_now_local().isoformat(timespec="seconds"),
            )
            return

        rc = self.proc.poll()
        if rc is None:
            return

        _log_line(f"agent_exited pid={self.proc.pid} code={rc}")
        if rc == 0:
            insert_alert_event(
                db_path=self.db_path,
                employee_id=identity["employee_id"],
                employee_name=identity["employee_name"],
                leader_id=identity["leader_id"],
                leader_name=identity["leader_name"],
                device_id=identity["device_id"],
                alert_type="agent_offline",
                status="resolved",
                message="监控进程正常退出",
                created_at=_now_local().isoformat(timespec="seconds"),
            )
        else:
            insert_alert_event(
                db_path=self.db_path,
                employee_id=identity["employee_id"],
                employee_name=identity["employee_name"],
                leader_id=identity["leader_id"],
                leader_name=identity["leader_name"],
                device_id=identity["device_id"],
                alert_type="agent_offline",
                status="active",
                message="监控进程异常停止",
                created_at=_now_local().isoformat(timespec="seconds"),
            )
            self.offline_active = True

        self.proc = None
        self._start_agent()
        insert_alert_event(
            db_path=self.db_path,
            employee_id=identity["employee_id"],
            employee_name=identity["employee_name"],
            leader_id=identity["leader_id"],
            leader_name=identity["leader_name"],
            device_id=identity["device_id"],
            alert_type="agent_restart",
            status="resolved",
            message="守护程序自动拉起",
            created_at=_now_local().isoformat(timespec="seconds"),
        )

    def _check_heartbeat(self, identity: dict) -> None:
        row = get_agent_last_seen(self.db_path, identity["employee_id"], identity["leader_id"], identity["device_id"])
        now_dt = _now_local()

        last_seen_dt = None
        last_seen_s = ""
        if row:
            last_seen_s = str(row[5] or "")
            last_seen_dt = _parse_dt(last_seen_s)

        stale = True
        if last_seen_dt is not None:
            stale = (now_dt - last_seen_dt).total_seconds() > float(self.heartbeat_timeout_seconds)

        if stale and not self.offline_active:
            insert_alert_event(
                db_path=self.db_path,
                employee_id=identity["employee_id"],
                employee_name=identity["employee_name"],
                leader_id=identity["leader_id"],
                leader_name=identity["leader_name"],
                device_id=identity["device_id"],
                alert_type="agent_offline",
                status="active",
                message="监控进程异常停止（心跳超时）",
                created_at=_now_local().isoformat(timespec="seconds"),
            )
            _log_line(f"heartbeat_timeout last_seen_at={last_seen_s}")
            self.offline_active = True
        elif (not stale) and self.offline_active:
            insert_alert_event(
                db_path=self.db_path,
                employee_id=identity["employee_id"],
                employee_name=identity["employee_name"],
                leader_id=identity["leader_id"],
                leader_name=identity["leader_name"],
                device_id=identity["device_id"],
                alert_type="agent_offline",
                status="resolved",
                message="监控进程已恢复",
                created_at=_now_local().isoformat(timespec="seconds"),
            )
            _log_line("heartbeat_recovered")
            self.offline_active = False

    def run(self, once: bool = False) -> int:
        identity = self._get_identity()
        _log_line(
            "watchdog_started "
            + " ".join(
                [
                    f"employee_id={identity['employee_id']}",
                    f"leader_id={identity['leader_id']}",
                    f"device_id={identity['device_id']}",
                    f"interval={self.interval_seconds}",
                    f"timeout={self.heartbeat_timeout_seconds}",
                ]
            )
        )

        while True:
            try:
                self._ensure_agent_running(identity)
                self._check_heartbeat(identity)
            except Exception as e:
                _log_line(f"watchdog_error: {e}")

            if once:
                return 0
            time.sleep(max(1, self.interval_seconds))


def main(argv=None) -> int:
    p = argparse.ArgumentParser(prog="watchdog", description="Agent 守护程序")
    p.add_argument("--db", default="", help="SQLite 路径（默认 app_usage.sqlite）")
    p.add_argument("--agent-config", default=str(Path(__file__).resolve().with_name("agent").joinpath("config.json")), help="agent 配置路径")
    p.add_argument("--interval", type=int, default=5)
    p.add_argument("--timeout", type=int, default=15)
    p.add_argument("--once", action="store_true")
    args = p.parse_args(argv)

    db_path = (args.db or "").strip() or str(Path(__file__).resolve().with_name("app_usage.sqlite"))
    w = Watchdog(db_path=db_path, agent_config=args.agent_config, interval_seconds=args.interval, heartbeat_timeout_seconds=args.timeout)
    return w.run(once=bool(args.once))


if __name__ == "__main__":
    raise SystemExit(main())
