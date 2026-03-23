import argparse
import json
from pathlib import Path

from boss_app import Db, MainWindow, _get_db_path


def _load_leader_config(path: str) -> dict:
    p = Path(path)
    cfg = json.loads(p.read_text(encoding="utf-8"))
    if not isinstance(cfg, dict):
        return {}
    leader_id = str(cfg.get("leader_id") or "").strip()
    leader_name = str(cfg.get("leader_name") or "").strip()
    return {"leader_id": leader_id, "leader_name": leader_name}


def main(argv=None) -> int:
    p = argparse.ArgumentParser(prog="leader_app", description="组长端管理客户端")
    p.add_argument("--config", default=str(Path(__file__).resolve().with_name("leader_config.json")), help="组长配置文件路径")
    p.add_argument("--leader-id", default="", help="覆盖 leader_id")
    p.add_argument("--leader-name", default="", help="覆盖 leader_name")
    p.add_argument("--db", default="", help="SQLite 路径（默认 app_usage.sqlite）")
    args = p.parse_args(argv)

    cfg = _load_leader_config(args.config)
    leader_id = (args.leader_id or "").strip() or cfg.get("leader_id", "")
    leader_name = (args.leader_name or "").strip() or cfg.get("leader_name", "")
    if not leader_id:
        raise SystemExit("leader_id_required")

    from PySide6.QtWidgets import QApplication
    import sys

    app = QApplication(sys.argv)
    db_path = (args.db or "").strip() or _get_db_path()
    db = Db(db_path=db_path, leader_id=leader_id)
    title = f"金泰监控管理端 - 组长端（{leader_id} / {leader_name}）" if leader_name else f"金泰监控管理端 - 组长端（{leader_id}）"
    w = MainWindow(db=db, window_title=title, leader_name=leader_name or None)
    w.show()
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
