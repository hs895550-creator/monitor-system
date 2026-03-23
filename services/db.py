from __future__ import annotations

import sqlite3
from datetime import datetime
from typing import Any

from server.database import (
    compute_risk_daily_scores,
    init_db,
    is_in_work_period_bj,
    list_device_registry,
    list_risk_daily_scores,
    list_today_abnormal_employees,
    upsert_device_registry,
)

from services.utils import get_today_work_windows_utc, now_bj, parse_dt


class Db:
    def __init__(self, db_path: str, leader_id: str | None = None):
        self.db_path = db_path
        self.leader_id = (leader_id or "").strip() or None
        init_db(self.db_path)
        self._risk_cache_date: str = ""
        self._risk_cache_last_ts: float = 0.0
        self._ensure_employee_notes_table()

    def connect(self) -> sqlite3.Connection:
        return sqlite3.connect(self.db_path)

    def _ensure_employee_notes_table(self) -> None:
        with self.connect() as conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS employee_notes (
                  employee_id TEXT PRIMARY KEY,
                  employee_name TEXT,
                  leader_id TEXT,
                  device_id TEXT,
                  note TEXT,
                  updated_at TEXT
                )
                """
            )
            conn.commit()

    def get_employee_note(self, employee_id: str) -> dict[str, str] | None:
        eid = (employee_id or "").strip().upper()
        if not eid:
            return None
        with self.connect() as conn:
            row = conn.execute(
                """
                SELECT employee_id, employee_name, leader_id, device_id, note, updated_at
                FROM employee_notes
                WHERE employee_id = ?
                """,
                (eid,),
            ).fetchone()
            if not row:
                print("DEBUG:get_employee_note", {"employee_id": eid, "exists": False})
                return None
            out = {
                "employee_id": str(row[0] or ""),
                "employee_name": str(row[1] or ""),
                "leader_id": str(row[2] or ""),
                "device_id": str(row[3] or ""),
                "note": str(row[4] or ""),
                "updated_at": str(row[5] or ""),
            }
            print("DEBUG:get_employee_note", {"employee_id": eid, "exists": True, "note_len": len(out["note"])})
            return out

    def upsert_employee_note(self, employee_id: str, employee_name: str, leader_id: str, device_id: str, note: str) -> None:
        eid = (employee_id or "").strip().upper()
        if not eid:
            raise ValueError("employee_id_required")
        with self.connect() as conn:
            conn.execute(
                """
                INSERT INTO employee_notes (employee_id, employee_name, leader_id, device_id, note, updated_at)
                VALUES (?, ?, ?, ?, ?, ?)
                ON CONFLICT(employee_id) DO UPDATE SET
                  employee_name = excluded.employee_name,
                  leader_id = excluded.leader_id,
                  device_id = excluded.device_id,
                  note = excluded.note,
                  updated_at = excluded.updated_at
                """,
                (
                    eid,
                    str(employee_name or ""),
                    str(leader_id or ""),
                    str(device_id or ""),
                    str(note or ""),
                    datetime.now().astimezone().isoformat(timespec="seconds"),
                ),
            )
            conn.commit()
        print("DEBUG:upsert_employee_note", {"employee_id": eid, "note_len": len(str(note or ""))})

    def clear_employee_note(self, employee_id: str) -> None:
        self.upsert_employee_note(employee_id=employee_id, employee_name="", leader_id="", device_id="", note="")
        print("DEBUG:clear_employee_note", {"employee_id": (employee_id or "").strip().upper()})

    def list_employee_notes_marked(self) -> dict[str, dict[str, str]]:
        with self.connect() as conn:
            rows = conn.execute(
                """
                SELECT employee_id, employee_name, leader_id, device_id, note, updated_at
                FROM employee_notes
                """
            ).fetchall()
        out: dict[str, dict[str, str]] = {}
        for employee_id, employee_name, leader_id, device_id, note, updated_at in rows:
            eid = str(employee_id or "").strip().upper()
            if not eid:
                continue
            note_s = str(note or "").strip()
            if not note_s:
                continue
            out[eid] = {
                "employee_id": eid,
                "employee_name": str(employee_name or ""),
                "leader_id": str(leader_id or ""),
                "device_id": str(device_id or ""),
                "note": note_s,
                "updated_at": str(updated_at or ""),
            }
        print("DEBUG:list_employee_notes_marked", {"count": len(out)})
        return out

    def list_employees_for_notes(self, limit: int = 500) -> list[dict[str, str]]:
        rows = self.fetch_live_status_rows()
        best: dict[str, tuple[float, tuple[Any, ...]]] = {}
        for r in rows:
            employee_id = str(r[0] or "").strip().upper()
            if not employee_id:
                continue
            if not employee_id.startswith("E"):
                continue
            suffix = employee_id[1:]
            if (not suffix.isdigit()) or len(suffix) < 3:
                continue
            leader_id = str(r[2] or "").strip()
            device_id = str(r[4] or "").strip()
            if not leader_id or not device_id:
                continue
            end_time = str(r[9] or "")
            dt = parse_dt(end_time)
            ts = dt.timestamp() if dt else 0.0
            prev = best.get(employee_id)
            if prev is None or ts >= prev[0]:
                best[employee_id] = (ts, r)

        out: list[dict[str, str]] = []
        for employee_id, (_ts, r) in best.items():
            _employee_id, employee_name, leader_id, leader_name, device_id, _current_status, _app_name, _title, _idle_s, _end_time = r
            out.append(
                {
                    "employee_id": str(employee_id or ""),
                    "employee_name": str(employee_name or ""),
                    "leader_id": str(leader_id or ""),
                    "leader_name": str(leader_name or ""),
                    "device_id": str(device_id or ""),
                }
            )
        out.sort(key=lambda x: (str(x.get("leader_id", "")).upper(), str(x.get("employee_id", "")).upper()))
        out = out[: int(limit)]
        print("DEBUG:list_employees_for_notes", {"count": len(out), "sample": out[:2]})
        return out

    def get_registry_by_emp_leader_device(self) -> dict[tuple[str, str, str], dict[str, str]]:
        rows = list_device_registry(self.db_path)
        mapping: dict[tuple[str, str, str], dict[str, str]] = {}
        for r in rows:
            (
                _id,
                employee_id,
                employee_name,
                leader_id,
                leader_name,
                device_id,
                device_alias,
                group_name,
                note,
                created_at,
                updated_at,
            ) = r
            if self.leader_id and str(leader_id or "") != self.leader_id:
                continue
            key = (str(employee_id or ""), str(leader_id or ""), str(device_id or ""))
            if key in mapping:
                continue
            mapping[key] = {
                "employee_id": str(employee_id or ""),
                "employee_name": str(employee_name or ""),
                "leader_id": str(leader_id or ""),
                "leader_name": str(leader_name or ""),
                "device_id": str(device_id or ""),
                "device_alias": str(device_alias or ""),
                "group_name": str(group_name or ""),
                "note": str(note or ""),
                "created_at": str(created_at or ""),
                "updated_at": str(updated_at or ""),
            }
        return mapping

    def list_device_registry_rows(self) -> list[tuple[Any, ...]]:
        rows = list_device_registry(self.db_path)
        if not self.leader_id:
            return rows
        return [r for r in rows if str(r[3] or "") == self.leader_id]

    def save_device_registry(
        self,
        employee_id: str,
        employee_name: str,
        leader_id: str,
        leader_name: str,
        device_id: str,
        device_alias: str,
        group_name: str,
        note: str,
    ) -> int:
        return int(
            upsert_device_registry(
                db_path=self.db_path,
                employee_id=employee_id,
                employee_name=employee_name,
                leader_id=leader_id,
                leader_name=leader_name,
                device_id=device_id,
                device_alias=device_alias,
                group_name=group_name,
                note=note,
            )
            or 0
        )

    def get_device_registry_entry(self, employee_id: str, leader_id: str, device_id: str) -> dict[str, str] | None:
        eid = (employee_id or "").strip()
        lid = (leader_id or "").strip()
        did = (device_id or "").strip()
        if not eid or not lid or not did:
            return None
        with self.connect() as conn:
            row = conn.execute(
                """
                SELECT employee_id, employee_name, leader_id, leader_name, device_id, device_alias, group_name, note
                FROM device_registry
                WHERE employee_id = ? AND leader_id = ? AND device_id = ?
                """,
                (eid, lid, did),
            ).fetchone()
        if not row:
            return None
        return {
            "employee_id": str(row[0] or ""),
            "employee_name": str(row[1] or ""),
            "leader_id": str(row[2] or ""),
            "leader_name": str(row[3] or ""),
            "device_id": str(row[4] or ""),
            "device_alias": str(row[5] or ""),
            "group_name": str(row[6] or ""),
            "note": str(row[7] or ""),
        }

    def upsert_device_registry_note(
        self,
        employee_id: str,
        employee_name: str,
        leader_id: str,
        leader_name: str,
        device_id: str,
        note: str,
    ) -> int:
        eid = (employee_id or "").strip()
        lid = (leader_id or "").strip()
        did = (device_id or "").strip()
        if not eid or not lid or not did:
            raise ValueError("employee_id/leader_id/device_id_required")

        existing = self.get_device_registry_entry(eid, lid, did) or {}
        leader_name_final = str(existing.get("leader_name") or "") or str(leader_name or "")
        device_alias = str(existing.get("device_alias") or "")
        group_name = str(existing.get("group_name") or "")
        employee_name_final = str(existing.get("employee_name") or "") or str(employee_name or "")

        rid = self.save_device_registry(
            employee_id=eid,
            employee_name=employee_name_final,
            leader_id=lid,
            leader_name=leader_name_final,
            device_id=did,
            device_alias=device_alias,
            group_name=group_name,
            note=str(note or ""),
        )
        print(
            "DEBUG:upsert_device_registry_note",
            {"employee_id": eid, "leader_id": lid, "device_id": did, "note_length": len(str(note or ""))},
        )
        return rid

    def upsert_device_registry_alias_and_note(
        self,
        employee_id: str,
        employee_name: str,
        leader_id: str,
        leader_name: str,
        device_id: str,
        device_alias: str,
        note: str,
    ) -> int:
        eid = (employee_id or "").strip()
        lid = (leader_id or "").strip()
        did = (device_id or "").strip()
        if not eid or not lid or not did:
            raise ValueError("employee_id/leader_id/device_id_required")

        existing = self.get_device_registry_entry(eid, lid, did) or {}
        leader_name_final = str(existing.get("leader_name") or "") or str(leader_name or "")
        group_name = str(existing.get("group_name") or "")
        employee_name_final = str(existing.get("employee_name") or "") or str(employee_name or "")
        device_alias_final = str(device_alias or "").strip() if str(device_alias or "").strip() else str(existing.get("device_alias") or "")

        rid = self.save_device_registry(
            employee_id=eid,
            employee_name=employee_name_final,
            leader_id=lid,
            leader_name=leader_name_final,
            device_id=did,
            device_alias=device_alias_final,
            group_name=group_name,
            note=str(note or ""),
        )
        print(
            "DEBUG:upsert_device_registry_alias_and_note",
            {
                "employee_id": eid,
                "leader_id": lid,
                "device_id": did,
                "device_alias": device_alias_final,
                "note_length": len(str(note or "")),
            },
        )
        return rid

    def list_device_registry_notes_map(self) -> dict[str, dict[str, str]]:
        rows = self.list_device_registry_rows()
        out: dict[str, dict[str, str]] = {}
        for r in rows:
            (
                _id,
                employee_id,
                employee_name,
                leader_id,
                leader_name,
                device_id,
                device_alias,
                group_name,
                note,
                created_at,
                updated_at,
            ) = r
            eid = str(employee_id or "").strip()
            lid = str(leader_id or "").strip()
            did = str(device_id or "").strip()
            if not eid or not lid or not did:
                continue
            key = f"{eid}|{lid}|{did}"
            out[key] = {
                "employee_id": eid,
                "employee_name": str(employee_name or ""),
                "leader_id": lid,
                "leader_name": str(leader_name or ""),
                "device_id": did,
                "device_alias": str(device_alias or ""),
                "group_name": str(group_name or ""),
                "note": str(note or ""),
                "updated_at": str(updated_at or ""),
            }
        print("DEBUG:list_device_registry_notes_map", {"count": len(out)})
        return out

    def fetch_live_status_rows(self) -> list[tuple[Any, ...]]:
        with self.connect() as conn:
            if self.leader_id:
                return conn.execute(
                    """
                    SELECT
                      a.employee_id,
                      a.employee_name,
                      a.leader_id,
                      a.leader_name,
                      a.device_id,
                      a.current_status,
                      a.app_name,
                      a.window_title,
                      a.idle_seconds,
                      a.end_time
                    FROM app_usage_logs a
                    JOIN (
                      SELECT employee_id, leader_id, device_id, MAX(id) AS max_id
                      FROM app_usage_logs
                      WHERE leader_id = ?
                      GROUP BY employee_id, leader_id, device_id
                    ) m ON a.id = m.max_id
                    ORDER BY a.employee_id ASC, a.device_id ASC
                    """,
                    (self.leader_id,),
                ).fetchall()
            return conn.execute(
                """
                SELECT
                  a.employee_id,
                  a.employee_name,
                  a.leader_id,
                  a.leader_name,
                  a.device_id,
                  a.current_status,
                  a.app_name,
                  a.window_title,
                  a.idle_seconds,
                  a.end_time
                FROM app_usage_logs a
                JOIN (
                  SELECT employee_id, leader_id, device_id, MAX(id) AS max_id
                  FROM app_usage_logs
                  GROUP BY employee_id, leader_id, device_id
                ) m ON a.id = m.max_id
                ORDER BY a.employee_id ASC, a.leader_id ASC, a.device_id ASC
                """
            ).fetchall()

    def fetch_alert_rows_recent(self, limit: int = 2000) -> list[tuple[Any, ...]]:
        with self.connect() as conn:
            if self.leader_id:
                return conn.execute(
                    """
                    SELECT
                      employee_id,
                      employee_name,
                      leader_id,
                      leader_name,
                      device_id,
                      alert_type,
                      message,
                      created_at,
                      status
                    FROM alerts
                    WHERE leader_id = ?
                    ORDER BY created_at DESC, id DESC
                    LIMIT ?
                    """,
                    (self.leader_id, int(limit)),
                ).fetchall()
            return conn.execute(
                """
                SELECT
                  employee_id,
                  employee_name,
                  leader_id,
                  leader_name,
                  device_id,
                  alert_type,
                  message,
                  created_at,
                  status
                FROM alerts
                ORDER BY created_at DESC, id DESC
                LIMIT ?
                """,
                (int(limit),),
            ).fetchall()

    def fetch_today_alert_count_worktime(self) -> int:
        now_bj_dt = now_bj()
        windows_utc = get_today_work_windows_utc(now_bj_dt)
        params: list[str] = []
        parts = []
        for s, e in windows_utc:
            parts.append("(datetime(created_at) >= ? AND datetime(created_at) < ?)")
            params.extend([s, e])
        where_sql = "(" + " OR ".join(parts) + ")"
        with self.connect() as conn:
            if self.leader_id:
                row = conn.execute(f"SELECT COUNT(*) FROM alerts WHERE leader_id = ? AND {where_sql}", [self.leader_id, *params]).fetchone()
                return int(row[0] if row else 0)
            row = conn.execute(f"SELECT COUNT(*) FROM alerts WHERE {where_sql}", params).fetchone()
            return int(row[0] if row else 0)

    def fetch_leaderboard_top(self, limit: int = 10) -> list[tuple[Any, ...]]:
        now_bj_dt = now_bj()
        windows_utc = get_today_work_windows_utc(now_bj_dt)
        params: list[str] = []
        parts = []
        for s, e in windows_utc:
            parts.append("(datetime(start_time) >= ? AND datetime(start_time) < ?)")
            params.extend([s, e])
        where_sql = "(" + " OR ".join(parts) + ")"
        with self.connect() as conn:
            if self.leader_id:
                return conn.execute(
                    f"""
                    SELECT
                      employee_id,
                      leader_id,
                      device_id,
                      COALESCE(SUM(duration_seconds), 0) AS total_duration_seconds,
                      COUNT(DISTINCT app_name) AS app_count,
                      COUNT(*) AS usage_count
                    FROM app_usage_logs
                    WHERE leader_id = ? AND {where_sql}
                    GROUP BY employee_id, leader_id, device_id
                    ORDER BY total_duration_seconds DESC, usage_count DESC
                    LIMIT ?
                    """,
                    [self.leader_id, *params, int(limit)],
                ).fetchall()
            return conn.execute(
                f"""
                SELECT
                  employee_id,
                  leader_id,
                  device_id,
                  COALESCE(SUM(duration_seconds), 0) AS total_duration_seconds,
                  COUNT(DISTINCT app_name) AS app_count,
                  COUNT(*) AS usage_count
                FROM app_usage_logs
                WHERE {where_sql}
                GROUP BY employee_id, leader_id, device_id
                ORDER BY total_duration_seconds DESC, usage_count DESC
                LIMIT ?
                """,
                [*params, int(limit)],
            ).fetchall()

    def fetch_today_usage_stats(self) -> dict[tuple[str, str, str], dict[str, int]]:
        now_bj_dt = now_bj()
        windows_utc = get_today_work_windows_utc(now_bj_dt)
        params: list[str] = []
        parts = []
        for s, e in windows_utc:
            parts.append("(datetime(start_time) >= ? AND datetime(start_time) < ?)")
            params.extend([s, e])
        where_sql = "(" + " OR ".join(parts) + ")"
        with self.connect() as conn:
            if self.leader_id:
                rows = conn.execute(
                    f"""
                    SELECT employee_id, leader_id, device_id,
                           COALESCE(SUM(duration_seconds), 0) AS total_duration_seconds,
                           COUNT(DISTINCT app_name) AS app_count,
                           COUNT(*) AS usage_count
                    FROM app_usage_logs
                    WHERE leader_id = ? AND {where_sql}
                    GROUP BY employee_id, leader_id, device_id
                    """,
                    [self.leader_id, *params],
                ).fetchall()
            else:
                rows = conn.execute(
                    f"""
                    SELECT employee_id, leader_id, device_id,
                           COALESCE(SUM(duration_seconds), 0) AS total_duration_seconds,
                           COUNT(DISTINCT app_name) AS app_count,
                           COUNT(*) AS usage_count
                    FROM app_usage_logs
                    WHERE {where_sql}
                    GROUP BY employee_id, leader_id, device_id
                    """,
                    params,
                ).fetchall()

        out: dict[tuple[str, str, str], dict[str, int]] = {}
        for employee_id, leader_id, device_id, dur, apps, cnt in rows:
            key = (str(employee_id or ""), str(leader_id or ""), str(device_id or ""))
            out[key] = {
                "total_duration_seconds": int(dur or 0),
                "app_count": int(apps or 0),
                "usage_count": int(cnt or 0),
            }
        return out

    def compute_and_list_risk(self, score_date: str, limit: int = 50) -> list[tuple[Any, ...]]:
        compute_risk_daily_scores(self.db_path, score_date, self.leader_id)
        return list_risk_daily_scores(self.db_path, score_date, self.leader_id, limit=int(limit))

    def list_abnormal_employees_today(self, score_date: str, limit: int = 200) -> list[tuple[Any, ...]]:
        return list_today_abnormal_employees(self.db_path, score_date, leader_id=self.leader_id, limit=int(limit))

    def summarize_live_counts(self, live_rows: list[tuple[Any, ...]]) -> dict[str, int]:
        now_local = datetime.now().astimezone()
        in_work = is_in_work_period_bj(now_local)
        now_dt = now_local
        online = 0
        idle = 0
        offline = 0
        if not in_work:
            return {"online": 0, "idle": 0, "offline": len(live_rows)}

        for r in live_rows:
            _employee_id, _employee_name, _leader_id, _leader_name, _device_id, current_status, _app, _title, _idle_s, end_time = r
            end_dt = parse_dt(str(end_time))
            if end_dt is None:
                offline += 1
                continue
            if (now_dt - end_dt).total_seconds() > 30:
                offline += 1
                continue
            s = str(current_status or "").strip().lower()
            if s == "idle":
                idle += 1
                online += 1
            else:
                online += 1
        return {"online": online, "idle": idle, "offline": offline}

    def get_overview_stats(self) -> dict[str, int]:
        live_raw = self.fetch_live_status_rows()
        counts = self.summarize_live_counts(live_raw)
        alerts_today = int(self.fetch_today_alert_count_worktime())
        score_date = now_bj().strftime("%Y-%m-%d")
        abnormal_rows = self.list_abnormal_employees_today(score_date, limit=200)
        out = {**counts, "alerts_today": alerts_today, "abnormal_today": int(len(abnormal_rows))}
        print("DEBUG:get_overview_stats", out)
        return out

    def get_live_employees(self, limit: int = 200) -> list[tuple[Any, ...]]:
        rows = self.fetch_live_status_rows()
        out = list(rows[: int(limit)])
        print("DEBUG:get_live_employees", {"count": len(out), "sample": out[:2]})
        return out

    def get_recent_alerts(self, limit: int = 50, today_worktime_only: bool = True) -> list[tuple[Any, ...]]:
        rows_raw = self.fetch_alert_rows_recent(limit=2000)
        if not today_worktime_only:
            out = list(rows_raw[: int(limit)])
            print("DEBUG:get_recent_alerts", {"count": len(out), "sample": out[:2]})
            return out

        now_bj_dt = now_bj()
        tz_bj = now_bj_dt.tzinfo
        today_bj = now_bj_dt.date()
        out: list[tuple[Any, ...]] = []
        for r in rows_raw:
            _employee_id, _employee_name, _leader_id, _leader_name, _device_id, _alert_type, _message, created_at, _status = r
            dt = parse_dt(str(created_at or ""))
            if dt is None:
                continue
            if not is_in_work_period_bj(dt):
                continue
            if dt.astimezone(tz_bj).date() != today_bj:
                continue
            out.append(r)
            if len(out) >= int(limit):
                break
        print("DEBUG:get_recent_alerts", {"count": len(out), "sample": out[:2]})
        return out

    def get_top_risk(self, score_date: str, limit: int = 10, allow_compute: bool = False) -> list[tuple[Any, ...]]:
        rows = list_risk_daily_scores(self.db_path, score_date, self.leader_id, limit=int(limit))
        if rows:
            print("DEBUG:get_top_risk(hit)", {"date": score_date, "count": len(rows), "sample": rows[:2]})
            return rows
        if not allow_compute:
            print("DEBUG:get_top_risk(empty_no_compute)", {"date": score_date, "count": 0})
            return []

        import time

        now_ts = time.time()
        if self._risk_cache_date == score_date and (now_ts - float(self._risk_cache_last_ts)) < 120.0:
            print("DEBUG:get_top_risk(skip_compute_recent)", {"date": score_date, "count": 0})
            return []

        self._risk_cache_date = score_date
        self._risk_cache_last_ts = float(now_ts)

        compute_risk_daily_scores(self.db_path, score_date, self.leader_id)
        rows2 = list_risk_daily_scores(self.db_path, score_date, self.leader_id, limit=int(limit))
        print("DEBUG:get_top_risk(compute)", {"date": score_date, "count": len(rows2), "sample": rows2[:2]})
        return rows2

    def get_status_rows(self, limit: int = 500) -> list[dict[str, Any]]:
        registry = self.get_registry_by_emp_leader_device()
        live_raw = self.fetch_live_status_rows()
        usage_stats = self.fetch_today_usage_stats()

        now_local = datetime.now().astimezone()
        in_work = is_in_work_period_bj(now_local)
        out: list[dict[str, Any]] = []
        for r in live_raw:
            employee_id, employee_name, leader_id, _leader_name, device_id, current_status, _app_name, _title, _idle_s, end_time = r
            end_dt = parse_dt(str(end_time))
            if (not in_work) or end_dt is None or (now_local - end_dt).total_seconds() > 30:
                status_show = "离线"
            else:
                s = str(current_status or "").strip().lower()
                status_show = "空闲" if s == "idle" else "在线"

            reg = registry.get((str(employee_id or ""), str(leader_id or ""), str(device_id or "")), {})
            employee_name_show = (reg.get("employee_name") or "").strip() or str(employee_name or "")
            device_alias_show = (reg.get("device_alias") or "").strip()

            stats = usage_stats.get((str(employee_id or ""), str(leader_id or ""), str(device_id or "")), {})
            out.append(
                {
                    "employee_id": str(employee_id or ""),
                    "employee_name": employee_name_show,
                    "leader_id": str(leader_id or ""),
                    "device_id": str(device_id or ""),
                    "device_alias": device_alias_show,
                    "status": status_show,
                    "last_active": str(end_time or ""),
                    "today_duration_seconds": int(stats.get("total_duration_seconds", 0)),
                    "today_app_count": int(stats.get("app_count", 0)),
                    "today_usage_count": int(stats.get("usage_count", 0)),
                }
            )
            if len(out) >= int(limit):
                break

        print("DEBUG:get_status_rows", {"count": len(out), "sample": out[:2]})
        return out

    def software_employee_stats(self, limit: int = 200) -> list[tuple[Any, ...]]:
        sql_base = """
        SELECT
          employee_id,
          COALESCE(MAX(NULLIF(employee_name, '')), '') AS employee_name,
          leader_id,
          COALESCE(MAX(NULLIF(leader_name, '')), '') AS leader_name,
          device_id,
          COALESCE(SUM(duration_seconds), 0) AS total_duration_seconds,
          COUNT(DISTINCT app_name) AS app_count
        FROM app_usage_logs
        WHERE app_name IS NOT NULL AND TRIM(app_name) <> ''
        """
        params: list[Any] = []
        if self.leader_id:
            sql_base += " AND leader_id = ?"
            params.append(self.leader_id)
        sql_base += """
        GROUP BY employee_id, leader_id, device_id
        ORDER BY total_duration_seconds DESC
        LIMIT ?
        """
        params.append(int(limit))
        with self.connect() as conn:
            rows = conn.execute(sql_base, params).fetchall()
        print("DEBUG:software_employee_stats", {"count": len(rows), "sample": rows[:2]})
        return rows

    def software_app_ranking(self, limit: int = 100) -> list[tuple[Any, ...]]:
        sql_base = """
        SELECT
          app_name,
          COALESCE(SUM(duration_seconds), 0) AS total_duration_seconds,
          COUNT(*) AS usage_count,
          COUNT(DISTINCT employee_id) AS employee_count
        FROM app_usage_logs
        WHERE app_name IS NOT NULL AND TRIM(app_name) <> ''
        """
        params: list[Any] = []
        if self.leader_id:
            sql_base += " AND leader_id = ?"
            params.append(self.leader_id)
        sql_base += """
        GROUP BY app_name
        ORDER BY total_duration_seconds DESC, usage_count DESC
        LIMIT ?
        """
        params.append(int(limit))
        with self.connect() as conn:
            rows = conn.execute(sql_base, params).fetchall()
        print("DEBUG:software_app_ranking", {"count": len(rows), "sample": rows[:2]})
        return rows

    def software_usage_details(self, limit: int = 500) -> list[tuple[Any, ...]]:
        sql_base = """
        SELECT
          employee_id,
          employee_name,
          leader_id,
          leader_name,
          device_id,
          app_name,
          window_title,
          COALESCE(duration_seconds, 0) AS duration_seconds,
          start_time
        FROM app_usage_logs
        WHERE app_name IS NOT NULL AND TRIM(app_name) <> ''
        """
        params: list[Any] = []
        if self.leader_id:
            sql_base += " AND leader_id = ?"
            params.append(self.leader_id)
        sql_base += """
        ORDER BY datetime(start_time) DESC, id DESC
        LIMIT ?
        """
        params.append(int(limit))
        with self.connect() as conn:
            rows = conn.execute(sql_base, params).fetchall()
        print("DEBUG:software_usage_details", {"count": len(rows), "sample": rows[:2]})
        return rows
