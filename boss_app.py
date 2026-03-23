import argparse
import os
import sqlite3
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QColor, QBrush
from PySide6.QtWidgets import (
    QApplication,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QMainWindow,
    QMessageBox,
    QPushButton,
    QPlainTextEdit,
    QSplitter,
    QStackedWidget,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
    QLineEdit,
)

from server.database import (
    compute_risk_daily_scores,
    init_db,
    is_in_work_period_bj,
    list_device_registry,
    list_risk_daily_scores,
    list_today_abnormal_employees,
    upsert_device_registry,
)


def _get_bj_tz():
    try:
        from zoneinfo import ZoneInfo

        return ZoneInfo("Asia/Shanghai")
    except Exception:
        return timezone(timedelta(hours=8))


def _now_bj() -> datetime:
    return datetime.now().astimezone().astimezone(_get_bj_tz())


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


def _format_time_bj(dt_s: str) -> str:
    dt = _parse_dt(dt_s)
    if dt is None:
        return dt_s or ""
    return dt.astimezone(_get_bj_tz()).strftime("%Y-%m-%d %H:%M:%S")


def _format_duration(seconds: int) -> str:
    try:
        s = int(seconds)
    except Exception:
        return ""
    if s < 0:
        s = 0
    if s < 60:
        return f"{s} 秒"
    if s < 3600:
        return f"{s // 60} 分钟"
    hours = s // 3600
    minutes = (s % 3600) // 60
    return f"{hours} 小时 {minutes} 分钟"


def _get_today_work_windows_utc(now_bj: datetime) -> list[tuple[str, str]]:
    tz_bj = _get_bj_tz()
    base = now_bj.astimezone(tz_bj).replace(hour=0, minute=0, second=0, microsecond=0)
    w1_start = base
    w1_end = base + timedelta(hours=5)
    w2_start = base + timedelta(hours=7)
    w2_end = base + timedelta(hours=12)

    def to_utc_sql(dt_bj: datetime) -> str:
        return dt_bj.astimezone(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")

    return [(to_utc_sql(w1_start), to_utc_sql(w1_end)), (to_utc_sql(w2_start), to_utc_sql(w2_end))]


def _status_brush(status: str) -> QBrush:
    s = (status or "").strip().lower()
    if s == "active":
        return QBrush(QColor(198, 239, 206))
    if s == "idle":
        return QBrush(QColor(255, 235, 156))
    if s == "offline":
        return QBrush(QColor(255, 199, 206))
    return QBrush(QColor(217, 217, 217))


class Db:
    def __init__(self, db_path: str, leader_id: str | None = None):
        self.db_path = db_path
        self.leader_id = (leader_id or "").strip() or None
        init_db(self.db_path)

    def connect(self) -> sqlite3.Connection:
        return sqlite3.connect(self.db_path)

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
                    WHERE a.leader_id = ?
                      AND a.id = (
                        SELECT MAX(id)
                        FROM app_usage_logs
                        WHERE employee_id = a.employee_id
                          AND leader_id = a.leader_id
                          AND device_id = a.device_id
                      )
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
                WHERE a.id = (
                  SELECT MAX(id)
                  FROM app_usage_logs
                  WHERE employee_id = a.employee_id
                    AND leader_id = a.leader_id
                    AND device_id = a.device_id
                )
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
        now_bj = _now_bj()
        windows_utc = _get_today_work_windows_utc(now_bj)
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

    def fetch_leaderboard_top10(self) -> list[tuple[Any, ...]]:
        now_bj = _now_bj()
        windows_utc = _get_today_work_windows_utc(now_bj)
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
                    LIMIT 10
                    """,
                    [self.leader_id, *params],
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
                LIMIT 10
                """,
                params,
            ).fetchall()


class OverviewPage(QWidget):
    def __init__(self):
        super().__init__()
        layout = QVBoxLayout(self)
        self.online_label = QLabel("在线人数：-")
        self.idle_label = QLabel("空闲人数：-")
        self.alert_label = QLabel("今日告警数：-")

        layout.addWidget(self.online_label)
        layout.addWidget(self.idle_label)
        layout.addWidget(self.alert_label)

        self.lb_table = QTableWidget(0, 7)
        self.lb_table.setHorizontalHeaderLabels(["排名", "员工ID", "组长ID", "设备ID", "总使用时长", "软件数", "次数"])
        self.lb_table.setEditTriggers(QTableWidget.NoEditTriggers)
        self.lb_table.setSelectionBehavior(QTableWidget.SelectRows)
        self.lb_table.horizontalHeader().setStretchLastSection(True)
        layout.addWidget(QLabel("今日排行榜前10"))
        layout.addWidget(self.lb_table)

    def refresh(self, db: Db):
        now_local = datetime.now().astimezone()
        in_work = is_in_work_period_bj(now_local)
        live = db.fetch_live_status_rows()
        online = 0
        idle = 0
        if in_work:
            now_dt = now_local
            for r in live:
                _employee_id, _employee_name, _leader_id, _leader_name, _device_id, current_status, _app, _title, _idle_s, end_time = r
                end_dt = _parse_dt(str(end_time))
                if end_dt is None:
                    continue
                if (now_dt - end_dt).total_seconds() > 30:
                    continue
                s = str(current_status or "").strip().lower()
                if s == "idle":
                    idle += 1
                    online += 1
                else:
                    online += 1

        self.online_label.setText(f"在线人数：{online}")
        self.idle_label.setText(f"空闲人数：{idle}")
        self.alert_label.setText(f"今日告警数：{db.fetch_today_alert_count_worktime()}")

        rows = db.fetch_leaderboard_top10()
        self.lb_table.setRowCount(len(rows))
        for i, r in enumerate(rows, start=1):
            employee_id, leader_id, device_id, total_duration, app_count, usage_count = r
            values = [
                str(i),
                str(employee_id),
                str(leader_id),
                str(device_id),
                _format_duration(int(total_duration)),
                str(app_count),
                str(usage_count),
            ]
            for c, v in enumerate(values):
                item = QTableWidgetItem(v)
                item.setFlags(item.flags() & ~Qt.ItemIsEditable)
                self.lb_table.setItem(i - 1, c, item)


class StatusPage(QWidget):
    def __init__(self):
        super().__init__()
        layout = QVBoxLayout(self)
        self.table = QTableWidget(0, 11)
        self.table.setHorizontalHeaderLabels(
            [
                "员工姓名",
                "员工ID",
                "组长姓名",
                "组长ID",
                "设备ID",
                "设备备注名",
                "当前状态",
                "当前软件",
                "当前窗口",
                "idle_seconds",
                "最后更新时间",
            ]
        )
        self.table.setEditTriggers(QTableWidget.NoEditTriggers)
        self.table.setSelectionBehavior(QTableWidget.SelectRows)
        self.table.horizontalHeader().setStretchLastSection(True)
        layout.addWidget(self.table)

    def refresh(self, db: Db):
        registry = db.get_registry_by_emp_leader_device()
        now_local = datetime.now().astimezone()
        in_work = is_in_work_period_bj(now_local)
        now_dt = now_local
        rows = db.fetch_live_status_rows()
        self.table.setRowCount(len(rows))

        for row_idx, r in enumerate(rows):
            employee_id, employee_name, leader_id, leader_name, device_id, current_status, app_name, window_title, idle_seconds, end_time = r
            reg = registry.get((str(employee_id or ""), str(leader_id or ""), str(device_id or "")), {})

            employee_name_show = (reg.get("employee_name") or "").strip() or str(employee_name or "")
            leader_name_show = (reg.get("leader_name") or "").strip() or str(leader_name or "")
            device_alias_show = (reg.get("device_alias") or "").strip()

            if not in_work:
                status_show = "非工作时段"
                status_color_key = "nonwork"
            else:
                end_dt = _parse_dt(str(end_time))
                if end_dt is None:
                    status_show = "offline"
                    status_color_key = "offline"
                else:
                    delta_s = (now_dt - end_dt).total_seconds()
                    if delta_s > 30:
                        status_show = "offline"
                        status_color_key = "offline"
                    else:
                        s = str(current_status or "").strip().lower()
                        status_show = "idle" if s == "idle" else "active"
                        status_color_key = status_show

            try:
                idle_i = int(idle_seconds)
            except Exception:
                idle_i = 0
            if idle_i < 0:
                idle_i = 0

            values = [
                employee_name_show,
                str(employee_id or ""),
                leader_name_show,
                str(leader_id or ""),
                str(device_id or ""),
                device_alias_show,
                status_show,
                str(app_name or ""),
                str(window_title or ""),
                str(idle_i),
                _format_time_bj(str(end_time)),
            ]

            brush = _status_brush(status_color_key)
            for col, v in enumerate(values):
                item = QTableWidgetItem(v)
                item.setFlags(item.flags() & ~Qt.ItemIsEditable)
                if col == 6:
                    item.setBackground(brush)
                self.table.setItem(row_idx, col, item)


class AlertsPage(QWidget):
    def __init__(self):
        super().__init__()
        layout = QVBoxLayout(self)
        self.table = QTableWidget(0, 10)
        self.table.setHorizontalHeaderLabels(
            [
                "员工姓名",
                "员工ID",
                "组长姓名",
                "组长ID",
                "设备ID",
                "设备备注名",
                "告警类型",
                "告警内容",
                "时间",
                "状态",
            ]
        )
        self.table.setEditTriggers(QTableWidget.NoEditTriggers)
        self.table.setSelectionBehavior(QTableWidget.SelectRows)
        self.table.horizontalHeader().setStretchLastSection(True)
        layout.addWidget(self.table)

    def refresh(self, db: Db):
        now_bj = _now_bj()
        today_bj = now_bj.date()
        tz_bj = _get_bj_tz()

        registry = db.get_registry_by_emp_leader_device()
        rows_raw = db.fetch_alert_rows_recent(limit=2000)
        rows = []
        for r in rows_raw:
            employee_id, employee_name, leader_id, leader_name, device_id, alert_type, message, created_at, status = r
            created_dt = _parse_dt(str(created_at))
            if created_dt is None:
                continue
            if not is_in_work_period_bj(created_dt):
                continue
            if created_dt.astimezone(tz_bj).date() != today_bj:
                continue
            rows.append(r)
            if len(rows) >= 200:
                break

        self.table.setRowCount(len(rows))
        for row_idx, r in enumerate(rows):
            employee_id, employee_name, leader_id, leader_name, device_id, alert_type, message, created_at, status = r
            reg = registry.get((str(employee_id or ""), str(leader_id or ""), str(device_id or "")), {})
            employee_name_show = (reg.get("employee_name") or "").strip() or str(employee_name or "")
            leader_name_show = (reg.get("leader_name") or "").strip() or str(leader_name or "")
            device_alias_show = (reg.get("device_alias") or "").strip()

            values = [
                employee_name_show,
                str(employee_id or ""),
                leader_name_show,
                str(leader_id or ""),
                str(device_id or ""),
                device_alias_show,
                str(alert_type or ""),
                str(message or ""),
                _format_time_bj(str(created_at)),
                str(status or ""),
            ]

            status_key = "active" if str(status or "") == "active" else "idle"
            for col, v in enumerate(values):
                item = QTableWidgetItem(v)
                item.setFlags(item.flags() & ~Qt.ItemIsEditable)
                if col == 9:
                    item.setBackground(_status_brush(status_key))
                self.table.setItem(row_idx, col, item)


class RiskPage(QWidget):
    def __init__(self):
        super().__init__()
        layout = QVBoxLayout(self)
        self.table = QTableWidget(0, 11)
        self.table.setHorizontalHeaderLabels(
            [
                "员工姓名",
                "员工ID",
                "组长姓名",
                "组长ID",
                "设备ID",
                "风险分",
                "idle次数",
                "idle秒数",
                "在线秒数",
                "异常退出次数",
                "日期",
            ]
        )
        self.table.setEditTriggers(QTableWidget.NoEditTriggers)
        self.table.setSelectionBehavior(QTableWidget.SelectRows)
        self.table.horizontalHeader().setStretchLastSection(True)
        layout.addWidget(self.table)

    def refresh(self, db: "Db"):
        score_date = _now_bj().strftime("%Y-%m-%d")
        compute_risk_daily_scores(db.db_path, score_date, leader_id=db.leader_id)
        rows = list_risk_daily_scores(db.db_path, score_date, leader_id=db.leader_id, limit=50)
        self.table.setRowCount(len(rows))
        for row_idx, r in enumerate(rows):
            (
                employee_id,
                employee_name,
                leader_id,
                leader_name,
                device_id,
                score_date,
                risk_score,
                idle_count,
                idle_seconds,
                online_seconds,
                abnormal_exit_count,
            ) = r
            values = [
                str(employee_name or ""),
                str(employee_id or ""),
                str(leader_name or ""),
                str(leader_id or ""),
                str(device_id or ""),
                str(int(risk_score or 0)),
                str(int(idle_count or 0)),
                str(int(idle_seconds or 0)),
                str(int(online_seconds or 0)),
                str(int(abnormal_exit_count or 0)),
                str(score_date or ""),
            ]
            for col, v in enumerate(values):
                item = QTableWidgetItem(v)
                item.setFlags(item.flags() & ~Qt.ItemIsEditable)
                if col == 5:
                    score_i = int(risk_score or 0)
                    if score_i >= 80:
                        item.setBackground(QBrush(QColor(255, 199, 206)))
                    elif score_i >= 50:
                        item.setBackground(QBrush(QColor(255, 235, 156)))
                    else:
                        item.setBackground(QBrush(QColor(198, 239, 206)))
                self.table.setItem(row_idx, col, item)


class AbnormalPage(QWidget):
    def __init__(self):
        super().__init__()
        layout = QVBoxLayout(self)
        self.table = QTableWidget(0, 8)
        self.table.setHorizontalHeaderLabels(
            [
                "员工姓名",
                "员工ID",
                "组长姓名",
                "组长ID",
                "设备ID",
                "异常原因",
                "时间",
                "状态",
            ]
        )
        self.table.setEditTriggers(QTableWidget.NoEditTriggers)
        self.table.setSelectionBehavior(QTableWidget.SelectRows)
        self.table.horizontalHeader().setStretchLastSection(True)
        layout.addWidget(self.table)

    def refresh(self, db: "Db"):
        score_date = _now_bj().strftime("%Y-%m-%d")
        rows = list_today_abnormal_employees(db.db_path, score_date, leader_id=db.leader_id, limit=200)
        self.table.setRowCount(len(rows))
        for row_idx, r in enumerate(rows):
            employee_id, employee_name, leader_id, leader_name, device_id, message, created_at, status = r
            values = [
                str(employee_name or ""),
                str(employee_id or ""),
                str(leader_name or ""),
                str(leader_id or ""),
                str(device_id or ""),
                str(message or ""),
                _format_time_bj(str(created_at)),
                str(status or ""),
            ]
            for col, v in enumerate(values):
                item = QTableWidgetItem(v)
                item.setFlags(item.flags() & ~Qt.ItemIsEditable)
                if col == 7:
                    s = str(status or "")
                    item.setBackground(_status_brush("offline" if s == "active" else "active"))
                self.table.setItem(row_idx, col, item)


class RegistryPage(QWidget):
    def __init__(self, leader_id: str | None, leader_name: str | None):
        super().__init__()
        self._fixed_leader_id = (leader_id or "").strip() or None
        self._fixed_leader_name = (leader_name or "").strip() or None

        root = QHBoxLayout(self)

        self.table = QTableWidget(0, 10)
        self.table.setHorizontalHeaderLabels(
            [
                "员工ID",
                "员工姓名",
                "组长ID",
                "组长姓名",
                "设备ID",
                "设备备注名",
                "组名",
                "备注",
                "创建时间",
                "更新时间",
            ]
        )
        self.table.setSelectionBehavior(QTableWidget.SelectRows)
        self.table.setEditTriggers(QTableWidget.NoEditTriggers)
        self.table.horizontalHeader().setStretchLastSection(True)
        self.table.itemSelectionChanged.connect(self._on_select)

        form_box = QWidget()
        form_layout = QVBoxLayout(form_box)
        self.form = QFormLayout()
        self.employee_id = QLineEdit()
        self.employee_name = QLineEdit()
        self.leader_id = QLineEdit()
        self.leader_name = QLineEdit()
        self.device_id = QLineEdit()
        self.device_alias = QLineEdit()
        self.group_name = QLineEdit()
        self.note = QPlainTextEdit()

        self.form.addRow("员工ID", self.employee_id)
        self.form.addRow("员工姓名", self.employee_name)
        self.form.addRow("组长ID", self.leader_id)
        self.form.addRow("组长姓名", self.leader_name)
        self.form.addRow("设备ID", self.device_id)
        self.form.addRow("设备备注名", self.device_alias)
        self.form.addRow("组名", self.group_name)
        self.form.addRow("备注", self.note)
        form_layout.addLayout(self.form)

        btn_row = QHBoxLayout()
        self.btn_new = QPushButton("新建/清空")
        self.btn_save = QPushButton("保存")
        btn_row.addWidget(self.btn_new)
        btn_row.addWidget(self.btn_save)
        form_layout.addLayout(btn_row)
        form_layout.addStretch(1)

        self.btn_new.clicked.connect(self._clear_form)
        self.btn_save.clicked.connect(self._save)

        splitter = QSplitter()
        left = QWidget()
        left_layout = QVBoxLayout(left)
        left_layout.addWidget(self.table)
        splitter.addWidget(left)
        splitter.addWidget(form_box)
        splitter.setStretchFactor(0, 3)
        splitter.setStretchFactor(1, 2)
        root.addWidget(splitter)

        self._rows: list[tuple[Any, ...]] = []
        self._db: Db | None = None

        if self._fixed_leader_id:
            self.leader_id.setText(self._fixed_leader_id)
            self.leader_id.setReadOnly(True)
        if self._fixed_leader_name:
            self.leader_name.setText(self._fixed_leader_name)
            self.leader_name.setReadOnly(True)

    def bind_db(self, db: Db):
        self._db = db
        self.refresh(db)

    def refresh(self, db: Db):
        self._rows = list_device_registry(db.db_path)
        if db.leader_id:
            self._rows = [r for r in self._rows if str(r[3] or "") == db.leader_id]
        self.table.setRowCount(len(self._rows))
        for idx, r in enumerate(self._rows):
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
            values = [
                str(employee_id or ""),
                str(employee_name or ""),
                str(leader_id or ""),
                str(leader_name or ""),
                str(device_id or ""),
                str(device_alias or ""),
                str(group_name or ""),
                str(note or ""),
                _format_time_bj(str(created_at)),
                _format_time_bj(str(updated_at)),
            ]
            for col, v in enumerate(values):
                item = QTableWidgetItem(v)
                item.setFlags(item.flags() & ~Qt.ItemIsEditable)
                self.table.setItem(idx, col, item)

    def _on_select(self):
        items = self.table.selectedItems()
        if not items:
            return
        row = items[0].row()
        if row < 0 or row >= len(self._rows):
            return
        r = self._rows[row]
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
            _created_at,
            _updated_at,
        ) = r
        self.employee_id.setText(str(employee_id or ""))
        self.employee_name.setText(str(employee_name or ""))
        if not self._fixed_leader_id:
            self.leader_id.setText(str(leader_id or ""))
        if not self._fixed_leader_name:
            self.leader_name.setText(str(leader_name or ""))
        self.device_id.setText(str(device_id or ""))
        self.device_alias.setText(str(device_alias or ""))
        self.group_name.setText(str(group_name or ""))
        self.note.setPlainText(str(note or ""))

    def _clear_form(self):
        self.employee_id.setText("")
        self.employee_name.setText("")
        if not self._fixed_leader_id:
            self.leader_id.setText("")
        if not self._fixed_leader_name:
            self.leader_name.setText("")
        self.device_id.setText("")
        self.device_alias.setText("")
        self.group_name.setText("")
        self.note.setPlainText("")

    def _save(self):
        if self._db is None:
            return
        employee_id = (self.employee_id.text() or "").strip()
        if not employee_id:
            QMessageBox.warning(self, "保存失败", "员工ID 不能为空")
            return

        leader_id = (self.leader_id.text() or "").strip()
        if self._fixed_leader_id:
            leader_id = self._fixed_leader_id
        leader_name = (self.leader_name.text() or "").strip()
        if self._fixed_leader_name:
            leader_name = self._fixed_leader_name

        upsert_device_registry(
            db_path=self._db.db_path,
            employee_id=employee_id,
            employee_name=(self.employee_name.text() or "").strip(),
            leader_id=leader_id,
            leader_name=leader_name,
            device_id=(self.device_id.text() or "").strip(),
            device_alias=(self.device_alias.text() or "").strip(),
            group_name=(self.group_name.text() or "").strip(),
            note=(self.note.toPlainText() or "").strip(),
        )
        self.refresh(self._db)


class MainWindow(QMainWindow):
    def __init__(self, db: Db, window_title: str, leader_name: str | None = None):
        super().__init__()
        self.db = db
        self.setWindowTitle(window_title)
        self.resize(1200, 800)

        root = QWidget()
        root_layout = QHBoxLayout(root)

        self.nav = QListWidget()
        self.nav.addItems(["首页总览", "员工状态", "告警", "备注管理", "风险排行", "异常员工"])
        self.nav.setFixedWidth(180)

        self.stack = QStackedWidget()
        self.page_overview = OverviewPage()
        self.page_status = StatusPage()
        self.page_alerts = AlertsPage()
        self.page_registry = RegistryPage(db.leader_id, leader_name)
        self.page_risk = RiskPage()
        self.page_abnormal = AbnormalPage()
        self.page_registry.bind_db(self.db)

        self.stack.addWidget(self.page_overview)
        self.stack.addWidget(self.page_status)
        self.stack.addWidget(self.page_alerts)
        self.stack.addWidget(self.page_registry)
        self.stack.addWidget(self.page_risk)
        self.stack.addWidget(self.page_abnormal)

        root_layout.addWidget(self.nav)
        root_layout.addWidget(self.stack, 1)
        self.setCentralWidget(root)

        self.nav.currentRowChanged.connect(self.stack.setCurrentIndex)
        self.nav.setCurrentRow(0)

        self.timer = QTimer(self)
        self.timer.setInterval(5000)
        self.timer.timeout.connect(self._refresh_auto)
        self.timer.start()
        self._refresh_auto()

    def _refresh_auto(self):
        idx = self.stack.currentIndex()
        if idx == 0:
            self.page_overview.refresh(self.db)
        elif idx == 1:
            self.page_status.refresh(self.db)
        elif idx == 2:
            self.page_alerts.refresh(self.db)
        elif idx == 4:
            self.page_risk.refresh(self.db)
        elif idx == 5:
            self.page_abnormal.refresh(self.db)


from services.db import Db as Db
from ui.main_window import MainWindow as MainWindow


def _get_db_path() -> str:
    db_path = os.environ.get("APP_USAGE_DB_PATH", "").strip()
    if db_path:
        return db_path
    return str(Path(__file__).resolve().with_name("app_usage.sqlite"))


def run_boss_app(db_path: str | None = None) -> int:
    app = QApplication(sys.argv)
    from services.db import Db as NewDb
    from ui.main_window import MainWindow as NewMainWindow

    db = NewDb(db_path=db_path or _get_db_path(), leader_id=None)
    w = NewMainWindow(db=db, window_title="金泰监控管理端 - 老板端")
    w.show()
    return app.exec()


def main(argv=None) -> int:
    p = argparse.ArgumentParser(prog="boss_app", description="老板端管理客户端")
    p.add_argument("--db", default="", help="SQLite 路径（默认 app_usage.sqlite）")
    args = p.parse_args(argv)
    db_path = (args.db or "").strip() or None
    return run_boss_app(db_path=db_path)


if __name__ == "__main__":
    raise SystemExit(main())
