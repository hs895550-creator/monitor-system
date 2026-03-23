import sqlite3
import re
import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

from server.discord_notifier import send_discord_alert


def _get_bj_tz():
    try:
        from zoneinfo import ZoneInfo

        return ZoneInfo("Asia/Shanghai")
    except Exception:
        return timezone(timedelta(hours=8))


def is_in_work_period_bj(dt: datetime) -> bool:
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=datetime.now().astimezone().tzinfo)
    dt_bj = dt.astimezone(_get_bj_tz())
    t = dt_bj.time()
    s = t.hour * 3600 + t.minute * 60 + t.second
    return (0 <= s < 5 * 3600) or (7 * 3600 <= s < 12 * 3600)


def is_work_time_now() -> bool:
    tz_bj = _get_bj_tz()
    now_bj = datetime.now().astimezone().astimezone(tz_bj)
    t = now_bj.time()
    s = t.hour * 3600 + t.minute * 60 + t.second
    return (0 <= s < 5 * 3600) or (7 * 3600 <= s < 12 * 3600)


def _ensure_parent_dir(db_path: str) -> None:
    p = Path(db_path)
    parent = p.parent
    if parent and str(parent) not in (".", ""):
        parent.mkdir(parents=True, exist_ok=True)


def _connect(db_path: str) -> sqlite3.Connection:
    _ensure_parent_dir(db_path)
    conn = sqlite3.connect(db_path)
    return conn


def _ensure_columns(conn: sqlite3.Connection, table_name: str, columns_sql: dict) -> None:
    rows = conn.execute(f"PRAGMA table_info({table_name})").fetchall()
    existing = {r[1] for r in rows}
    for col_name, col_def_sql in columns_sql.items():
        if col_name in existing:
            continue
        conn.execute(f"ALTER TABLE {table_name} ADD COLUMN {col_name} {col_def_sql}")


def init_db(db_path: str) -> None:
    with _connect(db_path) as conn:
        conn.execute("PRAGMA journal_mode=WAL;")
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS app_usage_logs (
              id INTEGER PRIMARY KEY AUTOINCREMENT,
              employee_id TEXT NOT NULL,
              employee_name TEXT NOT NULL DEFAULT '',
              role TEXT NOT NULL DEFAULT '',
              leader_id TEXT NOT NULL DEFAULT '',
              leader_name TEXT NOT NULL DEFAULT '',
              device_id TEXT NOT NULL DEFAULT '',
              app_name TEXT NOT NULL,
              window_title TEXT NOT NULL,
              start_time TEXT NOT NULL,
              end_time TEXT NOT NULL,
              duration_seconds INTEGER NOT NULL,
              idle_seconds INTEGER NOT NULL DEFAULT 0,
              current_status TEXT NOT NULL DEFAULT '',
              screenshot_path TEXT NOT NULL DEFAULT '',
              customer_name TEXT NOT NULL DEFAULT ''
            )
            """
        )
        _ensure_columns(
            conn,
            "app_usage_logs",
            {
                "employee_name": "TEXT NOT NULL DEFAULT ''",
                "role": "TEXT NOT NULL DEFAULT ''",
                "leader_id": "TEXT NOT NULL DEFAULT ''",
                "leader_name": "TEXT NOT NULL DEFAULT ''",
                "device_id": "TEXT NOT NULL DEFAULT ''",
                "idle_seconds": "INTEGER NOT NULL DEFAULT 0",
                "current_status": "TEXT NOT NULL DEFAULT ''",
                "screenshot_path": "TEXT NOT NULL DEFAULT ''",
                "customer_name": "TEXT NOT NULL DEFAULT ''",
            },
        )
        conn.execute("CREATE INDEX IF NOT EXISTS idx_app_usage_logs_employee_time ON app_usage_logs(employee_id, start_time)")
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS activity_logs (
              id INTEGER PRIMARY KEY AUTOINCREMENT,
              employee_id TEXT NOT NULL,
              employee_name TEXT NOT NULL DEFAULT '',
              role TEXT NOT NULL DEFAULT '',
              leader_id TEXT NOT NULL DEFAULT '',
              leader_name TEXT NOT NULL DEFAULT '',
              device_id TEXT NOT NULL DEFAULT '',
              app_name TEXT NOT NULL,
              window_title TEXT NOT NULL,
              start_time TEXT NOT NULL,
              end_time TEXT NOT NULL,
              duration_seconds INTEGER NOT NULL,
              idle_seconds INTEGER NOT NULL DEFAULT 0,
              current_status TEXT NOT NULL DEFAULT '',
              screenshot_path TEXT NOT NULL DEFAULT '',
              customer_name TEXT NOT NULL DEFAULT '',
              session_id TEXT NOT NULL DEFAULT ''
            )
            """
        )
        _ensure_columns(
            conn,
            "activity_logs",
            {
                "employee_name": "TEXT NOT NULL DEFAULT ''",
                "role": "TEXT NOT NULL DEFAULT ''",
                "leader_id": "TEXT NOT NULL DEFAULT ''",
                "leader_name": "TEXT NOT NULL DEFAULT ''",
                "device_id": "TEXT NOT NULL DEFAULT ''",
                "idle_seconds": "INTEGER NOT NULL DEFAULT 0",
                "current_status": "TEXT NOT NULL DEFAULT ''",
                "screenshot_path": "TEXT NOT NULL DEFAULT ''",
                "customer_name": "TEXT NOT NULL DEFAULT ''",
                "session_id": "TEXT NOT NULL DEFAULT ''",
            },
        )
        conn.execute("CREATE INDEX IF NOT EXISTS idx_activity_logs_employee_time ON activity_logs(employee_id, start_time)")
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS alerts (
              id INTEGER PRIMARY KEY AUTOINCREMENT,
              employee_id TEXT NOT NULL,
              employee_name TEXT NOT NULL DEFAULT '',
              leader_id TEXT NOT NULL DEFAULT '',
              leader_name TEXT NOT NULL DEFAULT '',
              device_id TEXT NOT NULL DEFAULT '',
              alert_type TEXT NOT NULL,
              status TEXT NOT NULL DEFAULT 'active',
              message TEXT NOT NULL,
              created_at TEXT NOT NULL
            )
            """
        )
        _ensure_columns(
            conn,
            "alerts",
            {
                "employee_id": "TEXT NOT NULL",
                "employee_name": "TEXT NOT NULL DEFAULT ''",
                "leader_id": "TEXT NOT NULL DEFAULT ''",
                "leader_name": "TEXT NOT NULL DEFAULT ''",
                "device_id": "TEXT NOT NULL DEFAULT ''",
                "alert_type": "TEXT NOT NULL",
                "status": "TEXT NOT NULL DEFAULT 'active'",
                "message": "TEXT NOT NULL",
                "created_at": "TEXT NOT NULL",
            },
        )
        conn.execute("CREATE INDEX IF NOT EXISTS idx_alerts_created_at ON alerts(created_at)")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_alerts_leader_time ON alerts(leader_id, created_at)")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_alerts_employee_time ON alerts(employee_id, created_at)")
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS device_registry (
              id INTEGER PRIMARY KEY AUTOINCREMENT,
              employee_id TEXT NOT NULL,
              employee_name TEXT NOT NULL DEFAULT '',
              leader_id TEXT NOT NULL DEFAULT '',
              leader_name TEXT NOT NULL DEFAULT '',
              device_id TEXT NOT NULL DEFAULT '',
              device_alias TEXT NOT NULL DEFAULT '',
              group_name TEXT NOT NULL DEFAULT '',
              note TEXT NOT NULL DEFAULT '',
              created_at TEXT NOT NULL,
              updated_at TEXT NOT NULL,
              UNIQUE(employee_id, leader_id, device_id)
            )
            """
        )
        _ensure_columns(
            conn,
            "device_registry",
            {
                "employee_id": "TEXT NOT NULL",
                "employee_name": "TEXT NOT NULL DEFAULT ''",
                "leader_id": "TEXT NOT NULL DEFAULT ''",
                "leader_name": "TEXT NOT NULL DEFAULT ''",
                "device_id": "TEXT NOT NULL DEFAULT ''",
                "device_alias": "TEXT NOT NULL DEFAULT ''",
                "group_name": "TEXT NOT NULL DEFAULT ''",
                "note": "TEXT NOT NULL DEFAULT ''",
                "created_at": "TEXT NOT NULL",
                "updated_at": "TEXT NOT NULL",
            },
        )
        conn.execute("CREATE INDEX IF NOT EXISTS idx_device_registry_emp_leader_device ON device_registry(employee_id, leader_id, device_id)")
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS agent_last_seen (
              id INTEGER PRIMARY KEY AUTOINCREMENT,
              employee_id TEXT NOT NULL,
              employee_name TEXT NOT NULL DEFAULT '',
              leader_id TEXT NOT NULL DEFAULT '',
              leader_name TEXT NOT NULL DEFAULT '',
              device_id TEXT NOT NULL DEFAULT '',
              last_seen_at TEXT NOT NULL,
              last_status TEXT NOT NULL DEFAULT '',
              created_at TEXT NOT NULL,
              updated_at TEXT NOT NULL,
              UNIQUE(employee_id, leader_id, device_id)
            )
            """
        )
        _ensure_columns(
            conn,
            "agent_last_seen",
            {
                "employee_id": "TEXT NOT NULL",
                "employee_name": "TEXT NOT NULL DEFAULT ''",
                "leader_id": "TEXT NOT NULL DEFAULT ''",
                "leader_name": "TEXT NOT NULL DEFAULT ''",
                "device_id": "TEXT NOT NULL DEFAULT ''",
                "last_seen_at": "TEXT NOT NULL",
                "last_status": "TEXT NOT NULL DEFAULT ''",
                "created_at": "TEXT NOT NULL",
                "updated_at": "TEXT NOT NULL",
            },
        )
        conn.execute("CREATE INDEX IF NOT EXISTS idx_agent_last_seen_time ON agent_last_seen(last_seen_at)")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_agent_last_seen_leader_time ON agent_last_seen(leader_id, last_seen_at)")
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS risk_daily_scores (
              id INTEGER PRIMARY KEY AUTOINCREMENT,
              employee_id TEXT NOT NULL,
              employee_name TEXT NOT NULL DEFAULT '',
              leader_id TEXT NOT NULL DEFAULT '',
              leader_name TEXT NOT NULL DEFAULT '',
              device_id TEXT NOT NULL DEFAULT '',
              score_date TEXT NOT NULL,
              risk_score INTEGER NOT NULL DEFAULT 0,
              idle_count INTEGER NOT NULL DEFAULT 0,
              idle_seconds INTEGER NOT NULL DEFAULT 0,
              online_seconds INTEGER NOT NULL DEFAULT 0,
              abnormal_exit_count INTEGER NOT NULL DEFAULT 0,
              created_at TEXT NOT NULL,
              UNIQUE(employee_id, leader_id, device_id, score_date)
            )
            """
        )
        _ensure_columns(
            conn,
            "risk_daily_scores",
            {
                "employee_id": "TEXT NOT NULL",
                "employee_name": "TEXT NOT NULL DEFAULT ''",
                "leader_id": "TEXT NOT NULL DEFAULT ''",
                "leader_name": "TEXT NOT NULL DEFAULT ''",
                "device_id": "TEXT NOT NULL DEFAULT ''",
                "score_date": "TEXT NOT NULL",
                "risk_score": "INTEGER NOT NULL DEFAULT 0",
                "idle_count": "INTEGER NOT NULL DEFAULT 0",
                "idle_seconds": "INTEGER NOT NULL DEFAULT 0",
                "online_seconds": "INTEGER NOT NULL DEFAULT 0",
                "abnormal_exit_count": "INTEGER NOT NULL DEFAULT 0",
                "created_at": "TEXT NOT NULL",
            },
        )
        conn.execute("CREATE INDEX IF NOT EXISTS idx_risk_daily_date_score ON risk_daily_scores(score_date, risk_score)")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_risk_daily_leader_date_score ON risk_daily_scores(leader_id, score_date, risk_score)")
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS analysis_results (
              id INTEGER PRIMARY KEY AUTOINCREMENT,
              employee_id TEXT NOT NULL,
              timestamp TEXT NOT NULL,
              customer_name TEXT NOT NULL DEFAULT '',
              session_id TEXT NOT NULL DEFAULT '',
              is_customer_chat INTEGER NOT NULL DEFAULT 0,
              intent_score INTEGER NOT NULL DEFAULT 0,
              deal_stage TEXT NOT NULL DEFAULT '',
              sales_quality_score INTEGER NOT NULL DEFAULT 0,
              risk_tags TEXT NOT NULL DEFAULT '',
              workflow_stage TEXT NOT NULL DEFAULT '',
              missing_points TEXT NOT NULL DEFAULT '',
              funding_keywords TEXT NOT NULL DEFAULT '',
              improvement_advice TEXT NOT NULL DEFAULT '',
              workflow_progress TEXT NOT NULL DEFAULT '',
              missing_steps TEXT NOT NULL DEFAULT '',
              workflow_score INTEGER NOT NULL DEFAULT 0,
              priority_score INTEGER NOT NULL DEFAULT 0,
              priority_level TEXT NOT NULL DEFAULT '',
              next_action TEXT NOT NULL DEFAULT '',
              urgency_level TEXT NOT NULL DEFAULT '',
              follow_up_required INTEGER NOT NULL DEFAULT 0,
              follow_up_deadline TEXT NOT NULL DEFAULT '',
              deal_status TEXT NOT NULL DEFAULT '跟进中',
              deal_amount REAL NOT NULL DEFAULT 0,
              deposit_amount REAL NOT NULL DEFAULT 0,
              revenue_estimate REAL NOT NULL DEFAULT 0,
              customer_value_level TEXT NOT NULL DEFAULT '',
              deal_probability INTEGER NOT NULL DEFAULT 0,
              closing_signal INTEGER NOT NULL DEFAULT 0,
              closing_urgency TEXT NOT NULL DEFAULT '',
              closing_script TEXT NOT NULL DEFAULT '',
              pending_follow_up INTEGER NOT NULL DEFAULT 0,
              pending_follow_up_start TEXT NOT NULL DEFAULT ''
            )
            """
        )
        _ensure_columns(
            conn,
            "analysis_results",
            {
                "employee_id": "TEXT NOT NULL",
                "timestamp": "TEXT NOT NULL",
                "customer_name": "TEXT NOT NULL DEFAULT ''",
                "session_id": "TEXT NOT NULL DEFAULT ''",
                "is_customer_chat": "INTEGER NOT NULL DEFAULT 0",
                "intent_score": "INTEGER NOT NULL DEFAULT 0",
                "deal_stage": "TEXT NOT NULL DEFAULT ''",
                "sales_quality_score": "INTEGER NOT NULL DEFAULT 0",
                "risk_tags": "TEXT NOT NULL DEFAULT ''",
                "workflow_stage": "TEXT NOT NULL DEFAULT ''",
                "missing_points": "TEXT NOT NULL DEFAULT ''",
                "funding_keywords": "TEXT NOT NULL DEFAULT ''",
                "improvement_advice": "TEXT NOT NULL DEFAULT ''",
                "workflow_progress": "TEXT NOT NULL DEFAULT ''",
                "missing_steps": "TEXT NOT NULL DEFAULT ''",
                "workflow_score": "INTEGER NOT NULL DEFAULT 0",
                "priority_score": "INTEGER NOT NULL DEFAULT 0",
                "priority_level": "TEXT NOT NULL DEFAULT ''",
                "next_action": "TEXT NOT NULL DEFAULT ''",
                "urgency_level": "TEXT NOT NULL DEFAULT ''",
                "follow_up_required": "INTEGER NOT NULL DEFAULT 0",
                "follow_up_deadline": "TEXT NOT NULL DEFAULT ''",
                "deal_status": "TEXT NOT NULL DEFAULT '跟进中'",
                "deal_amount": "REAL NOT NULL DEFAULT 0",
                "deposit_amount": "REAL NOT NULL DEFAULT 0",
                "revenue_estimate": "REAL NOT NULL DEFAULT 0",
                "customer_value_level": "TEXT NOT NULL DEFAULT ''",
                "deal_probability": "INTEGER NOT NULL DEFAULT 0",
                "closing_signal": "INTEGER NOT NULL DEFAULT 0",
                "closing_urgency": "TEXT NOT NULL DEFAULT ''",
                "closing_script": "TEXT NOT NULL DEFAULT ''",
                "pending_follow_up": "INTEGER NOT NULL DEFAULT 0",
                "pending_follow_up_start": "TEXT NOT NULL DEFAULT ''",
            },
        )
        conn.execute("CREATE INDEX IF NOT EXISTS idx_analysis_employee_time ON analysis_results(employee_id, timestamp)")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_analysis_session_time ON analysis_results(session_id, timestamp)")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_analysis_followup_deadline ON analysis_results(follow_up_deadline)")
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS employee_stats (
              employee_id TEXT PRIMARY KEY,
              total_customers INTEGER NOT NULL DEFAULT 0,
              high_value_customers INTEGER NOT NULL DEFAULT 0,
              avg_intent_score REAL NOT NULL DEFAULT 0,
              avg_workflow_score REAL NOT NULL DEFAULT 0,
              conversion_score REAL NOT NULL DEFAULT 0,
              last_updated TEXT NOT NULL
            )
            """
        )
        _ensure_columns(
            conn,
            "employee_stats",
            {
                "employee_id": "TEXT PRIMARY KEY",
                "total_customers": "INTEGER NOT NULL DEFAULT 0",
                "high_value_customers": "INTEGER NOT NULL DEFAULT 0",
                "avg_intent_score": "REAL NOT NULL DEFAULT 0",
                "avg_workflow_score": "REAL NOT NULL DEFAULT 0",
                "conversion_score": "REAL NOT NULL DEFAULT 0",
                "last_updated": "TEXT NOT NULL",
            },
        )
        conn.execute("CREATE INDEX IF NOT EXISTS idx_employee_stats_score ON employee_stats(conversion_score)")
        _ensure_columns(
            conn,
            "employee_stats",
            {
                "execution_rate": "REAL NOT NULL DEFAULT 0",
                "closing_success_rate": "REAL NOT NULL DEFAULT 0",
            },
        )
        conn.execute("CREATE INDEX IF NOT EXISTS idx_employee_stats_exec ON employee_stats(execution_rate)")
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS employee_daily_stats (
              date TEXT NOT NULL,
              employee_id TEXT NOT NULL,
              conversion_score REAL NOT NULL DEFAULT 0,
              execution_rate REAL NOT NULL DEFAULT 0,
              closing_success_rate REAL NOT NULL DEFAULT 0,
              PRIMARY KEY(date, employee_id)
            )
            """
        )
        _ensure_columns(
            conn,
            "employee_daily_stats",
            {
                "date": "TEXT NOT NULL",
                "employee_id": "TEXT NOT NULL",
                "conversion_score": "REAL NOT NULL DEFAULT 0",
                "execution_rate": "REAL NOT NULL DEFAULT 0",
                "closing_success_rate": "REAL NOT NULL DEFAULT 0",
            },
        )
        conn.execute("CREATE INDEX IF NOT EXISTS idx_employee_daily_stats_date ON employee_daily_stats(date)")
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS daily_summary (
              date TEXT PRIMARY KEY,
              total_customers INTEGER NOT NULL DEFAULT 0,
              high_value_customers INTEGER NOT NULL DEFAULT 0,
              conversion_rate REAL NOT NULL DEFAULT 0,
              avg_response_time REAL NOT NULL DEFAULT 0,
              execution_rate REAL NOT NULL DEFAULT 0,
              main_issues TEXT NOT NULL DEFAULT '',
              improvement_suggestions TEXT NOT NULL DEFAULT ''
            )
            """
        )
        _ensure_columns(
            conn,
            "daily_summary",
            {
                "date": "TEXT PRIMARY KEY",
                "total_customers": "INTEGER NOT NULL DEFAULT 0",
                "high_value_customers": "INTEGER NOT NULL DEFAULT 0",
                "conversion_rate": "REAL NOT NULL DEFAULT 0",
                "avg_response_time": "REAL NOT NULL DEFAULT 0",
                "execution_rate": "REAL NOT NULL DEFAULT 0",
                "main_issues": "TEXT NOT NULL DEFAULT ''",
                "improvement_suggestions": "TEXT NOT NULL DEFAULT ''",
            },
        )
        conn.execute("CREATE INDEX IF NOT EXISTS idx_daily_summary_date ON daily_summary(date)")


def _now_iso_seconds() -> str:
    return datetime.now().astimezone().isoformat(timespec="seconds")


def _parse_iso_datetime(dt_s: str) -> datetime | None:
    if not dt_s:
        return None
    try:
        dt = datetime.fromisoformat(dt_s)
    except Exception:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=datetime.now().astimezone().tzinfo)
    return dt


def _normalize_status(status: str) -> str:
    s = str(status or "").strip().lower()
    return "idle" if s == "idle" else "active"


def _get_device_alias(conn: sqlite3.Connection, employee_id: str, leader_id: str, device_id: str) -> str:
    row = conn.execute(
        """
        SELECT device_alias
        FROM device_registry
        WHERE employee_id = ? AND leader_id = ? AND device_id = ?
        ORDER BY updated_at DESC, id DESC
        LIMIT 1
        """,
        (employee_id, leader_id, device_id),
    ).fetchone()
    return str(row[0] or "") if row else ""


def _upsert_agent_last_seen_conn(
    conn: sqlite3.Connection,
    employee_id: str,
    employee_name: str,
    leader_id: str,
    leader_name: str,
    device_id: str,
    last_seen_at: str,
    last_status: str,
) -> None:
    now_s = _now_iso_seconds()
    conn.execute(
        """
        INSERT INTO agent_last_seen (
          employee_id, employee_name, leader_id, leader_name, device_id,
          last_seen_at, last_status, created_at, updated_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT(employee_id, leader_id, device_id) DO UPDATE SET
          employee_name=excluded.employee_name,
          leader_name=excluded.leader_name,
          last_seen_at=excluded.last_seen_at,
          last_status=excluded.last_status,
          updated_at=excluded.updated_at
        """,
        (
            (employee_id or "").strip(),
            (employee_name or "").strip(),
            (leader_id or "").strip(),
            (leader_name or "").strip(),
            (device_id or "").strip(),
            str(last_seen_at or ""),
            str(last_status or ""),
            now_s,
            now_s,
        ),
    )


def insert_alert_event(
    db_path: str,
    employee_id: str,
    employee_name: str,
    leader_id: str,
    leader_name: str,
    device_id: str,
    alert_type: str,
    status: str,
    message: str,
    created_at: str | None = None,
) -> int:
    init_db(db_path)
    created_at_s = (created_at or "").strip() or _now_iso_seconds()
    created_dt = _parse_iso_datetime(created_at_s)
    allow_alert = created_dt is not None and is_in_work_period_bj(created_dt)
    if not allow_alert:
        return 0

    with _connect(db_path) as conn:
        device_alias = _get_device_alias(conn, employee_id, leader_id, device_id)
        cur = conn.execute(
            """
            INSERT INTO alerts (employee_id, employee_name, leader_id, leader_name, device_id, alert_type, status, message, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                (employee_id or "").strip(),
                (employee_name or "").strip(),
                (leader_id or "").strip(),
                (leader_name or "").strip(),
                (device_id or "").strip(),
                str(alert_type or ""),
                str(status or ""),
                str(message or ""),
                created_at_s,
            ),
        )
        send_discord_alert(
            employee_id=(employee_id or "").strip(),
            employee_name=(employee_name or "").strip(),
            leader_id=(leader_id or "").strip(),
            leader_name=(leader_name or "").strip(),
            device_id=(device_id or "").strip(),
            device_alias=device_alias,
            alert_type=str(alert_type or ""),
            message=str(message or ""),
            created_at=created_at_s,
        )
        conn.execute(
            """
            DELETE FROM alerts
            WHERE employee_id = ?
              AND id IN (
                SELECT id
                FROM alerts
                WHERE employee_id = ?
                ORDER BY created_at DESC, id DESC
                LIMIT -1 OFFSET 200
              )
            """,
            ((employee_id or "").strip(), (employee_id or "").strip()),
        )
        return int(cur.lastrowid)


def insert_app_usage(
    db_path: str,
    employee_id: str,
    employee_name: str,
    device_id: str,
    role: str,
    leader_id: str,
    leader_name: str,
    app_name: str,
    window_title: str,
    start_time: str,
    end_time: str,
    duration_seconds: int,
    idle_seconds: int,
    current_status: str,
    screenshot_path: str = "",
    customer_name: str = "",
) -> int:
    duration_int = int(duration_seconds)
    if duration_int < 0:
        duration_int = 0
    idle_int = int(idle_seconds)
    if idle_int < 0:
        idle_int = 0

    with _connect(db_path) as conn:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS alerts (
              id INTEGER PRIMARY KEY AUTOINCREMENT,
              employee_id TEXT NOT NULL,
              employee_name TEXT NOT NULL DEFAULT '',
              leader_id TEXT NOT NULL DEFAULT '',
              leader_name TEXT NOT NULL DEFAULT '',
              device_id TEXT NOT NULL DEFAULT '',
              alert_type TEXT NOT NULL,
              status TEXT NOT NULL DEFAULT 'active',
              message TEXT NOT NULL,
              created_at TEXT NOT NULL
            )
            """
        )
        _ensure_columns(
            conn,
            "alerts",
            {
                "employee_id": "TEXT NOT NULL",
                "employee_name": "TEXT NOT NULL DEFAULT ''",
                "leader_id": "TEXT NOT NULL DEFAULT ''",
                "leader_name": "TEXT NOT NULL DEFAULT ''",
                "device_id": "TEXT NOT NULL DEFAULT ''",
                "alert_type": "TEXT NOT NULL",
                "status": "TEXT NOT NULL DEFAULT 'active'",
                "message": "TEXT NOT NULL",
                "created_at": "TEXT NOT NULL",
            },
        )
        conn.execute("CREATE INDEX IF NOT EXISTS idx_alerts_created_at ON alerts(created_at)")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_alerts_leader_time ON alerts(leader_id, created_at)")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_alerts_employee_time ON alerts(employee_id, created_at)")
        _ensure_columns(
            conn,
            "app_usage_logs",
            {
                "employee_name": "TEXT NOT NULL DEFAULT ''",
                "role": "TEXT NOT NULL DEFAULT ''",
                "leader_id": "TEXT NOT NULL DEFAULT ''",
                "leader_name": "TEXT NOT NULL DEFAULT ''",
                "device_id": "TEXT NOT NULL DEFAULT ''",
                "idle_seconds": "INTEGER NOT NULL DEFAULT 0",
                "current_status": "TEXT NOT NULL DEFAULT ''",
                "screenshot_path": "TEXT NOT NULL DEFAULT ''",
                "customer_name": "TEXT NOT NULL DEFAULT ''",
            },
        )
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS device_registry (
              id INTEGER PRIMARY KEY AUTOINCREMENT,
              employee_id TEXT NOT NULL,
              employee_name TEXT NOT NULL DEFAULT '',
              leader_id TEXT NOT NULL DEFAULT '',
              leader_name TEXT NOT NULL DEFAULT '',
              device_id TEXT NOT NULL DEFAULT '',
              device_alias TEXT NOT NULL DEFAULT '',
              group_name TEXT NOT NULL DEFAULT '',
              note TEXT NOT NULL DEFAULT '',
              created_at TEXT NOT NULL,
              updated_at TEXT NOT NULL,
              UNIQUE(employee_id, leader_id, device_id)
            )
            """
        )
        _ensure_columns(
            conn,
            "device_registry",
            {
                "employee_id": "TEXT NOT NULL",
                "employee_name": "TEXT NOT NULL DEFAULT ''",
                "leader_id": "TEXT NOT NULL DEFAULT ''",
                "leader_name": "TEXT NOT NULL DEFAULT ''",
                "device_id": "TEXT NOT NULL DEFAULT ''",
                "device_alias": "TEXT NOT NULL DEFAULT ''",
                "group_name": "TEXT NOT NULL DEFAULT ''",
                "note": "TEXT NOT NULL DEFAULT ''",
                "created_at": "TEXT NOT NULL",
                "updated_at": "TEXT NOT NULL",
            },
        )

        created_at = end_time or start_time or _now_iso_seconds()
        created_dt = _parse_iso_datetime(created_at)
        allow_alert = created_dt is not None and is_in_work_period_bj(created_dt)
        _upsert_agent_last_seen_conn(
            conn,
            employee_id=employee_id,
            employee_name=employee_name,
            leader_id=leader_id,
            leader_name=leader_name,
            device_id=device_id,
            last_seen_at=created_at,
            last_status=current_status,
        )

        if allow_alert:
            device_alias = _get_device_alias(conn, employee_id, leader_id, device_id)
            prev_status_row = conn.execute(
                """
                SELECT current_status
                FROM app_usage_logs
                WHERE employee_id = ? AND leader_id = ? AND device_id = ?
                ORDER BY start_time DESC, id DESC
                LIMIT 1
                """,
                (employee_id, leader_id, device_id),
            ).fetchone()
            prev_status = _normalize_status(prev_status_row[0] if prev_status_row else "active")
            next_status = _normalize_status(current_status)

            if prev_status == "active" and next_status == "idle" and idle_int >= 10:
                alert_row = (employee_id, employee_name, leader_id, leader_name, device_id, "idle", "active", "进入空闲状态（超过10秒无操作）", created_at)
                conn.execute(
                    """
                    INSERT INTO alerts (employee_id, employee_name, leader_id, leader_name, device_id, alert_type, status, message, created_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    alert_row,
                )
                send_discord_alert(
                    employee_id=employee_id,
                    employee_name=employee_name,
                    leader_id=leader_id,
                    leader_name=leader_name,
                    device_id=device_id,
                    device_alias=device_alias,
                    alert_type="idle",
                    message="进入空闲状态（超过10秒无操作）",
                    created_at=created_at,
                )
                conn.execute(
                    """
                    DELETE FROM alerts
                    WHERE employee_id = ?
                      AND id IN (
                        SELECT id
                        FROM alerts
                        WHERE employee_id = ?
                        ORDER BY created_at DESC, id DESC
                        LIMIT -1 OFFSET 200
                      )
                    """,
                    (employee_id, employee_id),
                )
            elif prev_status == "idle" and next_status == "active":
                conn.execute(
                    """
                    INSERT INTO alerts (employee_id, employee_name, leader_id, leader_name, device_id, alert_type, status, message, created_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (employee_id, employee_name, leader_id, leader_name, device_id, "recovery", "resolved", "恢复活跃状态", created_at),
                )
                send_discord_alert(
                    employee_id=employee_id,
                    employee_name=employee_name,
                    leader_id=leader_id,
                    leader_name=leader_name,
                    device_id=device_id,
                    device_alias=device_alias,
                    alert_type="recovery",
                    message="恢复活跃状态",
                    created_at=created_at,
                )
                conn.execute(
                    """
                    DELETE FROM alerts
                    WHERE employee_id = ?
                      AND id IN (
                        SELECT id
                        FROM alerts
                        WHERE employee_id = ?
                        ORDER BY created_at DESC, id DESC
                        LIMIT -1 OFFSET 200
                      )
                    """,
                    (employee_id, employee_id),
                )

        cur = conn.execute(
            """
            INSERT INTO app_usage_logs (
              employee_id, employee_name, device_id, role, leader_id, leader_name, app_name, window_title, start_time, end_time, duration_seconds, idle_seconds, current_status, screenshot_path, customer_name
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                employee_id,
                employee_name,
                device_id,
                role,
                leader_id,
                leader_name,
                app_name,
                window_title,
                start_time,
                end_time,
                duration_int,
                idle_int,
                current_status,
                str(screenshot_path or ""),
                str(customer_name or ""),
            ),
        )
        return int(cur.lastrowid)


def insert_activity_log(
    db_path: str,
    employee_id: str,
    employee_name: str,
    device_id: str,
    role: str,
    leader_id: str,
    leader_name: str,
    app_name: str,
    window_title: str,
    start_time: str,
    end_time: str,
    duration_seconds: int,
    idle_seconds: int,
    current_status: str,
    screenshot_path: str = "",
    customer_name: str = "",
    session_id: str = "",
) -> int:
    init_db(db_path)
    duration_int = int(duration_seconds)
    if duration_int < 0:
        duration_int = 0
    idle_int = int(idle_seconds)
    if idle_int < 0:
        idle_int = 0

    with _connect(db_path) as conn:
        _ensure_columns(
            conn,
            "activity_logs",
            {
                "employee_name": "TEXT NOT NULL DEFAULT ''",
                "role": "TEXT NOT NULL DEFAULT ''",
                "leader_id": "TEXT NOT NULL DEFAULT ''",
                "leader_name": "TEXT NOT NULL DEFAULT ''",
                "device_id": "TEXT NOT NULL DEFAULT ''",
                "idle_seconds": "INTEGER NOT NULL DEFAULT 0",
                "current_status": "TEXT NOT NULL DEFAULT ''",
                "screenshot_path": "TEXT NOT NULL DEFAULT ''",
                "customer_name": "TEXT NOT NULL DEFAULT ''",
                "session_id": "TEXT NOT NULL DEFAULT ''",
            },
        )
        cur = conn.execute(
            """
            INSERT INTO activity_logs (
              employee_id, employee_name, device_id, role, leader_id, leader_name, app_name, window_title,
              start_time, end_time, duration_seconds, idle_seconds, current_status, screenshot_path, customer_name, session_id
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                (employee_id or "").strip(),
                (employee_name or "").strip(),
                (device_id or "").strip(),
                (role or "").strip(),
                (leader_id or "").strip(),
                (leader_name or "").strip(),
                str(app_name or ""),
                str(window_title or ""),
                str(start_time or ""),
                str(end_time or ""),
                duration_int,
                idle_int,
                str(current_status or ""),
                str(screenshot_path or ""),
                str(customer_name or ""),
                str(session_id or ""),
            ),
        )
        return int(cur.lastrowid)


def insert_analysis_result(
    db_path: str,
    employee_id: str,
    timestamp: str,
    customer_name: str,
    session_id: str,
    is_customer_chat: bool,
    intent_score: int,
    deal_stage: str,
    sales_quality_score: int,
    risk_tags: str,
    workflow_stage: str = "",
    missing_points: str = "",
    funding_keywords: str = "",
    improvement_advice: str = "",
    workflow_progress: str = "",
    missing_steps: str = "",
    workflow_score: int = 0,
    priority_score: int = 0,
    priority_level: str = "",
    next_action: str = "",
    urgency_level: str = "",
    follow_up_required: bool = False,
    follow_up_deadline: str = "",
    deal_status: str = "跟进中",
    deal_amount: float = 0.0,
    deposit_amount: float = 0.0,
    revenue_estimate: float = 0.0,
    customer_value_level: str = "",
    deal_probability: int = 0,
    closing_signal: bool = False,
    closing_urgency: str = "",
    closing_script: str = "",
    pending_follow_up: bool = False,
    pending_follow_up_start: str = "",
) -> int:
    init_db(db_path)
    ts = (timestamp or "").strip() or _now_iso_seconds()
    with _connect(db_path) as conn:
        _ensure_columns(
            conn,
            "analysis_results",
            {
                "employee_id": "TEXT NOT NULL",
                "timestamp": "TEXT NOT NULL",
                "customer_name": "TEXT NOT NULL DEFAULT ''",
                "session_id": "TEXT NOT NULL DEFAULT ''",
                "is_customer_chat": "INTEGER NOT NULL DEFAULT 0",
                "intent_score": "INTEGER NOT NULL DEFAULT 0",
                "deal_stage": "TEXT NOT NULL DEFAULT ''",
                "sales_quality_score": "INTEGER NOT NULL DEFAULT 0",
                "risk_tags": "TEXT NOT NULL DEFAULT ''",
                "workflow_stage": "TEXT NOT NULL DEFAULT ''",
                "missing_points": "TEXT NOT NULL DEFAULT ''",
                "funding_keywords": "TEXT NOT NULL DEFAULT ''",
                "improvement_advice": "TEXT NOT NULL DEFAULT ''",
                "workflow_progress": "TEXT NOT NULL DEFAULT ''",
                "missing_steps": "TEXT NOT NULL DEFAULT ''",
                "workflow_score": "INTEGER NOT NULL DEFAULT 0",
                "priority_score": "INTEGER NOT NULL DEFAULT 0",
                "priority_level": "TEXT NOT NULL DEFAULT ''",
                "next_action": "TEXT NOT NULL DEFAULT ''",
                "urgency_level": "TEXT NOT NULL DEFAULT ''",
                "follow_up_required": "INTEGER NOT NULL DEFAULT 0",
                "follow_up_deadline": "TEXT NOT NULL DEFAULT ''",
                "deal_status": "TEXT NOT NULL DEFAULT '跟进中'",
                "deal_amount": "REAL NOT NULL DEFAULT 0",
                "deposit_amount": "REAL NOT NULL DEFAULT 0",
                "revenue_estimate": "REAL NOT NULL DEFAULT 0",
                "customer_value_level": "TEXT NOT NULL DEFAULT ''",
                "deal_probability": "INTEGER NOT NULL DEFAULT 0",
                "closing_signal": "INTEGER NOT NULL DEFAULT 0",
                "closing_urgency": "TEXT NOT NULL DEFAULT ''",
                "closing_script": "TEXT NOT NULL DEFAULT ''",
                "pending_follow_up": "INTEGER NOT NULL DEFAULT 0",
                "pending_follow_up_start": "TEXT NOT NULL DEFAULT ''",
            },
        )
        cur = conn.execute(
            """
            INSERT INTO analysis_results (
              employee_id, timestamp, customer_name, session_id, is_customer_chat, intent_score, deal_stage, sales_quality_score, risk_tags,
              workflow_stage, missing_points, funding_keywords, improvement_advice,
              workflow_progress, missing_steps, workflow_score,
              priority_score, priority_level,
              next_action, urgency_level, follow_up_required, follow_up_deadline,
              deal_status, deal_amount, deposit_amount, revenue_estimate, customer_value_level,
              deal_probability, closing_signal, closing_urgency, closing_script
              , pending_follow_up, pending_follow_up_start
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                (employee_id or "").strip(),
                ts,
                str(customer_name or ""),
                str(session_id or ""),
                1 if bool(is_customer_chat) else 0,
                int(intent_score or 0),
                str(deal_stage or ""),
                int(sales_quality_score or 0),
                str(risk_tags or ""),
                str(workflow_stage or ""),
                str(missing_points or ""),
                str(funding_keywords or ""),
                str(improvement_advice or ""),
                str(workflow_progress or ""),
                str(missing_steps or ""),
                int(workflow_score or 0),
                int(priority_score or 0),
                str(priority_level or ""),
                str(next_action or ""),
                str(urgency_level or ""),
                1 if bool(follow_up_required) else 0,
                str(follow_up_deadline or ""),
                str(deal_status or "跟进中"),
                float(deal_amount or 0),
                float(deposit_amount or 0),
                float(revenue_estimate or 0),
                str(customer_value_level or ""),
                int(deal_probability or 0),
                1 if bool(closing_signal) else 0,
                str(closing_urgency or ""),
                str(closing_script or ""),
                1 if bool(pending_follow_up) else 0,
                str(pending_follow_up_start or ""),
            ),
        )
        return int(cur.lastrowid)


def get_overdue_closing_signals(db_path: str, within_seconds: int = 300) -> list[dict]:
    init_db(db_path)
    now_dt = datetime.now().astimezone()
    window_s = int(within_seconds or 300)
    if window_s <= 0:
        window_s = 300
    with _connect(db_path) as conn:
        conn.row_factory = sqlite3.Row
        rows = conn.execute(
            """
            SELECT
              a.id,
              a.employee_id,
              a.customer_name,
              a.session_id,
              a.timestamp AS analysis_time,
              a.closing_script,
              a.pending_follow_up,
              a.pending_follow_up_start
            FROM analysis_results a
            JOIN (
              SELECT session_id, MAX(id) AS max_id
              FROM analysis_results
              WHERE closing_signal = 1
              GROUP BY session_id
            ) t ON t.session_id = a.session_id AND t.max_id = a.id
            """,
        ).fetchall()

        out: list[dict] = []
        for r in rows:
            sid = str(r["session_id"] or "").strip()
            if not sid:
                continue
            pending = int(r["pending_follow_up"] or 0) == 1
            start_s = str(r["pending_follow_up_start"] or "").strip()
            if pending and (not start_s):
                continue
            base_dt = _parse_iso_datetime(start_s) if start_s else _parse_iso_datetime(str(r["analysis_time"] or ""))
            if base_dt is None:
                continue
            if (now_dt - base_dt).total_seconds() <= float(window_s):
                continue
            last_activity = conn.execute(
                """
                SELECT end_time
                FROM activity_logs
                WHERE session_id = ?
                ORDER BY end_time DESC, id DESC
                LIMIT 1
                """,
                (sid,),
            ).fetchone()
            if last_activity and last_activity[0]:
                last_act_dt = _parse_iso_datetime(str(last_activity[0] or ""))
                if last_act_dt and last_act_dt > base_dt:
                    continue
            out.append(
                {
                    "id": int(r["id"]),
                    "employee_id": str(r["employee_id"] or ""),
                    "customer_name": str(r["customer_name"] or ""),
                    "session_id": sid,
                    "closing_script": str(r["closing_script"] or ""),
                }
            )
        return out


def start_pending_closing_followups(db_path: str, now_ts: str) -> list[dict]:
    init_db(db_path)
    now_s = (now_ts or "").strip() or _now_iso_seconds()
    with _connect(db_path) as conn:
        conn.row_factory = sqlite3.Row
        rows = conn.execute(
            """
            SELECT a.id, a.session_id, a.customer_name, a.closing_script
            FROM analysis_results a
            JOIN (
              SELECT session_id, MAX(id) AS max_id
              FROM analysis_results
              WHERE closing_signal = 1 AND pending_follow_up = 1 AND (pending_follow_up_start = '' OR pending_follow_up_start IS NULL)
              GROUP BY session_id
            ) t ON t.session_id = a.session_id AND t.max_id = a.id
            """,
        ).fetchall()
        out: list[dict] = []
        for r in rows:
            rid = int(r["id"])
            sid = str(r["session_id"] or "").strip()
            if not sid:
                continue
            conn.execute(
                "UPDATE analysis_results SET pending_follow_up_start = ? WHERE id = ?",
                (now_s, rid),
            )
            out.append(
                {
                    "id": rid,
                    "session_id": sid,
                    "customer_name": str(r["customer_name"] or ""),
                    "closing_script": str(r["closing_script"] or ""),
                }
            )
        return out


def get_overdue_followups(db_path: str) -> list[dict]:
    init_db(db_path)
    now_dt = datetime.now().astimezone()
    with _connect(db_path) as conn:
        conn.row_factory = sqlite3.Row
        rows = conn.execute(
            """
            SELECT
              a.employee_id,
              a.customer_name,
              a.session_id,
              a.timestamp AS analysis_time,
              a.follow_up_deadline,
              a.next_action
            FROM analysis_results a
            JOIN (
              SELECT session_id, MAX(id) AS max_id
              FROM analysis_results
              WHERE follow_up_required = 1 AND follow_up_deadline != ''
              GROUP BY session_id
            ) t ON t.session_id = a.session_id AND t.max_id = a.id
            """,
        ).fetchall()

        out: list[dict] = []
        for r in rows:
            deadline_dt = _parse_iso_datetime(str(r["follow_up_deadline"] or ""))
            if deadline_dt is None:
                continue
            if now_dt <= deadline_dt:
                continue
            analysis_dt = _parse_iso_datetime(str(r["analysis_time"] or "")) or deadline_dt
            last_activity = conn.execute(
                """
                SELECT end_time
                FROM activity_logs
                WHERE session_id = ?
                ORDER BY end_time DESC, id DESC
                LIMIT 1
                """,
                (str(r["session_id"] or ""),),
            ).fetchone()
            if last_activity and last_activity[0]:
                last_act_dt = _parse_iso_datetime(str(last_activity[0] or ""))
                if last_act_dt and last_act_dt > analysis_dt:
                    continue
            out.append(
                {
                    "employee_id": str(r["employee_id"] or ""),
                    "customer_name": str(r["customer_name"] or ""),
                    "session_id": str(r["session_id"] or ""),
                    "follow_up_deadline": str(r["follow_up_deadline"] or ""),
                    "next_action": str(r["next_action"] or ""),
                }
            )
        return out


def get_recent_session_context(db_path: str, session_id: str, limit: int = 10) -> str:
    init_db(db_path)
    sid = (session_id or "").strip()
    if not sid:
        return ""
    n = int(limit or 0)
    if n <= 0:
        n = 10
    if n > 20:
        n = 20
    with _connect(db_path) as conn:
        rows = conn.execute(
            """
            SELECT app_name, window_title
            FROM activity_logs
            WHERE session_id = ?
            ORDER BY end_time DESC, id DESC
            LIMIT ?
            """,
            (sid, n),
        ).fetchall()
    parts: list[str] = []
    for app_name, window_title in rows:
        a = str(app_name or "").strip()
        w = str(window_title or "").strip()
        if a and w:
            parts.append(f"{a}｜{w}")
        elif w:
            parts.append(w)
    parts = list(reversed(parts))
    return "\n".join(parts)


def should_send_high_intent(db_path: str, session_id: str, now_ts: str, within_seconds: int = 300) -> bool:
    init_db(db_path)
    sid = (session_id or "").strip()
    now_dt = _parse_iso_datetime(str(now_ts or "")) or datetime.now().astimezone()
    if not sid:
        return True
    with _connect(db_path) as conn:
        conn.row_factory = sqlite3.Row
        row = conn.execute(
            """
            SELECT timestamp
            FROM analysis_results
            WHERE session_id = ? AND intent_score >= 70
            ORDER BY timestamp DESC, id DESC
            LIMIT 1
            """,
            (sid,),
        ).fetchone()
    if not row:
        return True
    dt = _parse_iso_datetime(str(row["timestamp"] or ""))
    if dt is None:
        return True
    return (now_dt - dt).total_seconds() >= float(int(within_seconds or 300))


def compute_employee_level(conversion_score: float) -> str:
    s = float(conversion_score or 0)
    if s >= 80:
        return "S"
    if s >= 60:
        return "A"
    if s >= 40:
        return "B"
    return "C"


def compute_manager_grade(conversion_score: float, execution_rate: float) -> str:
    conv = float(conversion_score or 0)
    exe = float(execution_rate or 0)
    if conv >= 80 and exe >= 80:
        return "S"
    if conv >= 60:
        return "A"
    if conv >= 40:
        return "B"
    return "C"


def get_employee_name(db_path: str, employee_id: str) -> str:
    init_db(db_path)
    eid = (employee_id or "").strip()
    if not eid:
        return ""
    with _connect(db_path) as conn:
        row = conn.execute(
            """
            SELECT employee_name
            FROM app_usage_logs
            WHERE employee_id = ? AND employee_name != ''
            ORDER BY end_time DESC, id DESC
            LIMIT 1
            """,
            (eid,),
        ).fetchone()
        if row and row[0]:
            return str(row[0] or "")
        row2 = conn.execute(
            """
            SELECT employee_name
            FROM activity_logs
            WHERE employee_id = ? AND employee_name != ''
            ORDER BY end_time DESC, id DESC
            LIMIT 1
            """,
            (eid,),
        ).fetchone()
        return str(row2[0] or "") if row2 else ""


def update_employee_stats(db_path: str) -> list[dict]:
    init_db(db_path)
    now_ts = _now_iso_seconds()
    with _connect(db_path) as conn:
        conn.row_factory = sqlite3.Row
        _ensure_columns(
            conn,
            "employee_stats",
            {
                "total_revenue": "REAL NOT NULL DEFAULT 0",
                "avg_deal_value": "REAL NOT NULL DEFAULT 0",
                "execution_rate": "REAL NOT NULL DEFAULT 0",
                "closing_success_rate": "REAL NOT NULL DEFAULT 0",
            },
        )

        rows = conn.execute(
            """
            SELECT
              employee_id,
              COUNT(DISTINCT session_id) AS total_customers,
              COUNT(DISTINCT CASE WHEN priority_level = 'high' THEN session_id END) AS high_value_customers,
              AVG(intent_score) AS avg_intent_score,
              AVG(workflow_score) AS avg_workflow_score,
              COALESCE(SUM(CASE WHEN deal_status = '已成交' THEN deal_amount ELSE 0 END), 0) AS total_revenue,
              AVG(CASE WHEN deal_status = '已成交' AND deal_amount > 0 THEN deal_amount ELSE NULL END) AS avg_deal_value,
              COUNT(DISTINCT CASE WHEN deal_status = '已成交' THEN session_id END) AS deal_customers
            FROM analysis_results
            GROUP BY employee_id
            """,
        ).fetchall()

        work_rows = conn.execute(
            """
            SELECT employee_id, session_id, timestamp, follow_up_required, action_verified, closing_signal, deal_status, pending_follow_up_start
            FROM analysis_results
            """,
        ).fetchall()

        work_exec: dict[str, dict[str, int]] = {}
        work_closing: dict[str, dict[str, set[str]]] = {}
        for r2 in work_rows:
            eid = str(r2["employee_id"] or "").strip()
            if not eid:
                continue
            ts_s = str(r2["timestamp"] or "")
            ts_dt = _parse_iso_datetime(ts_s)
            if ts_dt is None:
                continue
            if is_in_work_period_bj(ts_dt):
                d = work_exec.setdefault(eid, {"suggested": 0, "executed": 0})
                if int(r2["follow_up_required"] or 0) == 1:
                    d["suggested"] += 1
                    if int(r2["action_verified"] or 0) == 1:
                        d["executed"] += 1

            if int(r2["closing_signal"] or 0) == 1:
                base_s = str(r2["pending_follow_up_start"] or "").strip() or ts_s
                base_dt = _parse_iso_datetime(base_s)
                if base_dt is None:
                    continue
                if not is_in_work_period_bj(base_dt):
                    continue
                sid = str(r2["session_id"] or "").strip()
                if not sid:
                    continue
                d2 = work_closing.setdefault(eid, {"total": set(), "success": set()})
                d2["total"].add(sid)
                if str(r2["deal_status"] or "") == "已成交":
                    d2["success"].add(sid)

        out: list[dict] = []
        for r in rows:
            employee_id_v = str(r["employee_id"] or "").strip()
            total_customers = int(r["total_customers"] or 0)
            high_value_customers = int(r["high_value_customers"] or 0)
            avg_intent = float(r["avg_intent_score"] or 0.0)
            avg_workflow = float(r["avg_workflow_score"] or 0.0)
            total_revenue = float(r["total_revenue"] or 0.0)
            avg_deal_value = float(r["avg_deal_value"] or 0.0)
            deal_customers = int(r["deal_customers"] or 0)
            suggested_cnt = int((work_exec.get(employee_id_v) or {}).get("suggested") or 0)
            executed_cnt = int((work_exec.get(employee_id_v) or {}).get("executed") or 0)
            closing_total_sessions = len((work_closing.get(employee_id_v) or {}).get("total") or set())
            closing_success_sessions = len((work_closing.get(employee_id_v) or {}).get("success") or set())

            conversion = (float(deal_customers) / float(total_customers) * 100.0) if total_customers > 0 else 0.0
            execution_rate = (float(executed_cnt) / float(suggested_cnt) * 100.0) if suggested_cnt > 0 else 0.0
            closing_success_rate = (
                (float(closing_success_sessions) / float(closing_total_sessions) * 100.0) if closing_total_sessions > 0 else 0.0
            )
            level = compute_manager_grade(conversion, execution_rate)

            conn.execute(
                """
                INSERT INTO employee_stats (
                  employee_id, total_customers, high_value_customers, avg_intent_score, avg_workflow_score, conversion_score, execution_rate, closing_success_rate, last_updated,
                  total_revenue, avg_deal_value
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(employee_id) DO UPDATE SET
                  total_customers=excluded.total_customers,
                  high_value_customers=excluded.high_value_customers,
                  avg_intent_score=excluded.avg_intent_score,
                  avg_workflow_score=excluded.avg_workflow_score,
                  conversion_score=excluded.conversion_score,
                  execution_rate=excluded.execution_rate,
                  closing_success_rate=excluded.closing_success_rate,
                  total_revenue=excluded.total_revenue,
                  avg_deal_value=excluded.avg_deal_value,
                  last_updated=excluded.last_updated
                """,
                (
                    employee_id_v,
                    total_customers,
                    high_value_customers,
                    avg_intent,
                    avg_workflow,
                    conversion,
                    execution_rate,
                    closing_success_rate,
                    now_ts,
                    total_revenue,
                    avg_deal_value,
                ),
            )
            out.append(
                {
                    "employee_id": employee_id_v,
                    "total_customers": total_customers,
                    "high_value_customers": high_value_customers,
                    "avg_intent_score": avg_intent,
                    "avg_workflow_score": avg_workflow,
                    "conversion_score": conversion,
                    "execution_rate": execution_rate,
                    "closing_success_rate": closing_success_rate,
                    "total_revenue": total_revenue,
                    "avg_deal_value": avg_deal_value,
                    "level": level,
                    "last_updated": now_ts,
                    "deal_customers": deal_customers,
                    "suggested_cnt": suggested_cnt,
                    "executed_cnt": executed_cnt,
                    "closing_total_sessions": closing_total_sessions,
                    "closing_success_sessions": closing_success_sessions,
                }
            )
        return out


def record_employee_daily_stats(db_path: str, date_bj: str, stats: list[dict]) -> None:
    init_db(db_path)
    day = (date_bj or "").strip()
    if not day:
        return
    with _connect(db_path) as conn:
        for s in stats:
            eid = str(s.get("employee_id") or "").strip()
            if not eid:
                continue
            conn.execute(
                """
                INSERT INTO employee_daily_stats (
                  date, employee_id, conversion_score, execution_rate, closing_success_rate
                ) VALUES (?, ?, ?, ?, ?)
                ON CONFLICT(date, employee_id) DO UPDATE SET
                  conversion_score=excluded.conversion_score,
                  execution_rate=excluded.execution_rate,
                  closing_success_rate=excluded.closing_success_rate
                """,
                (
                    day,
                    eid,
                    float(s.get("conversion_score") or 0),
                    float(s.get("execution_rate") or 0),
                    float(s.get("closing_success_rate") or 0),
                ),
            )


def get_elimination_candidates(db_path: str, date_bj: str) -> list[str]:
    init_db(db_path)
    day = (date_bj or "").strip()
    if not day:
        return []
    try:
        dt = datetime.fromisoformat(day + "T00:00:00+08:00")
        prev_day = (dt - timedelta(days=1)).strftime("%Y-%m-%d")
    except Exception:
        return []
    with _connect(db_path) as conn:
        conn.row_factory = sqlite3.Row
        rows = conn.execute(
            """
            SELECT a.employee_id,
                   a.execution_rate AS exe_a,
                   a.conversion_score AS conv_a,
                   b.execution_rate AS exe_b,
                   b.conversion_score AS conv_b
            FROM employee_daily_stats a
            JOIN employee_daily_stats b
              ON b.employee_id = a.employee_id AND b.date = ?
            WHERE a.date = ?
            """,
            (prev_day, day),
        ).fetchall()
    out: list[str] = []
    for r in rows:
        exe_a = float(r["exe_a"] or 0)
        conv_a = float(r["conv_a"] or 0)
        exe_b = float(r["exe_b"] or 0)
        conv_b = float(r["conv_b"] or 0)
        if (exe_a < 40 and exe_b < 40) or (conv_a < 30 and conv_b < 30):
            out.append(str(r["employee_id"] or ""))
    return out


def update_daily_summary(db_path: str, date_bj: str | None = None) -> dict:
    init_db(db_path)
    tz_bj = _get_bj_tz()
    now_bj = datetime.now().astimezone().astimezone(tz_bj)
    day = (date_bj or "").strip() or now_bj.strftime("%Y-%m-%d")

    with _connect(db_path) as conn:
        conn.row_factory = sqlite3.Row
        _ensure_columns(
            conn,
            "daily_summary",
            {
                "total_revenue": "REAL NOT NULL DEFAULT 0",
                "total_deposit": "REAL NOT NULL DEFAULT 0",
                "conversion_value_rate": "REAL NOT NULL DEFAULT 0",
            },
        )

        a_rows = conn.execute(
            """
            SELECT session_id, priority_level, workflow_stage, follow_up_required, action_verified, timestamp, deal_status, deal_amount, deposit_amount
            FROM analysis_results
            WHERE substr(timestamp, 1, 10) = ?
            """,
            (day,),
        ).fetchall()

        session_ids: set[str] = set()
        high_sessions: set[str] = set()
        converted_sessions: set[str] = set()
        suggested = 0
        executed = 0
        total_revenue = 0.0
        total_deposit = 0.0
        deal_customers: set[str] = set()
        for r in a_rows:
            sid = str(r["session_id"] or "").strip()
            if sid:
                session_ids.add(sid)
                if str(r["priority_level"] or "") == "high":
                    high_sessions.add(sid)
                if str(r["workflow_stage"] or "") == "成交推进":
                    converted_sessions.add(sid)
            if int(r["follow_up_required"] or 0) == 1:
                suggested += 1
                if int(r["action_verified"] or 0) == 1:
                    executed += 1
            if str(r["deal_status"] or "") == "已成交":
                try:
                    total_revenue += float(r["deal_amount"] or 0)
                except Exception:
                    pass
                if sid:
                    deal_customers.add(sid)
            try:
                total_deposit += float(r["deposit_amount"] or 0)
            except Exception:
                pass

        total_customers = len(session_ids)
        high_value_customers = len(high_sessions)
        conversion_rate = (float(len(converted_sessions)) / float(total_customers)) if total_customers > 0 else 0.0
        execution_rate = (float(executed) / float(suggested)) if suggested > 0 else 0.0
        conversion_value_rate = (float(total_revenue) / float(total_deposit)) if total_deposit > 0 else 0.0

        act_rows = conn.execute(
            """
            SELECT session_id, end_time
            FROM activity_logs
            WHERE substr(end_time, 1, 10) = ? AND session_id != ''
            ORDER BY session_id ASC, end_time ASC, id ASC
            """,
            (day,),
        ).fetchall()

    deltas_min: list[float] = []
    prev_sid = ""
    prev_dt: datetime | None = None
    for r in act_rows:
        sid = str(r["session_id"] or "").strip()
        dt = _parse_iso_datetime(str(r["end_time"] or ""))
        if not sid or dt is None:
            continue
        if sid != prev_sid:
            prev_sid = sid
            prev_dt = dt
            continue
        if prev_dt is not None:
            delta = (dt - prev_dt).total_seconds()
            if delta >= 0:
                deltas_min.append(delta / 60.0)
        prev_dt = dt
    avg_response_time = (sum(deltas_min) / float(len(deltas_min))) if deltas_min else 0.0

    issues: list[str] = []
    suggestions: list[str] = []
    if execution_rate < 0.6:
        issues.append("员工执行AI建议不足")
        suggestions.append("加强入金引导话术训练")
        suggestions.append("强制执行跟进")
    if conversion_rate < 0.3:
        issues.append("成交推进能力不足")
        suggestions.append("重点跟进高优先客户")
        suggestions.append("强化成交推进话术")
    if avg_response_time > 5.0:
        issues.append("客户跟进不及时")
        suggestions.append("提高响应速度（建议3分钟内）")

    suggestions = list(dict.fromkeys(suggestions))
    main_issues_s = json.dumps(issues, ensure_ascii=False)
    improvement_suggestions_s = json.dumps(suggestions, ensure_ascii=False)

    with _connect(db_path) as conn2:
        conn2.execute(
            """
            INSERT INTO daily_summary (
              date, total_customers, high_value_customers, conversion_rate, avg_response_time, execution_rate, main_issues, improvement_suggestions,
              total_revenue, total_deposit, conversion_value_rate
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(date) DO UPDATE SET
              total_customers=excluded.total_customers,
              high_value_customers=excluded.high_value_customers,
              conversion_rate=excluded.conversion_rate,
              avg_response_time=excluded.avg_response_time,
              execution_rate=excluded.execution_rate,
              main_issues=excluded.main_issues,
              improvement_suggestions=excluded.improvement_suggestions,
              total_revenue=excluded.total_revenue,
              total_deposit=excluded.total_deposit,
              conversion_value_rate=excluded.conversion_value_rate
            """,
            (
                day,
                int(total_customers),
                int(high_value_customers),
                float(conversion_rate),
                float(avg_response_time),
                float(execution_rate),
                main_issues_s,
                improvement_suggestions_s,
                float(total_revenue),
                float(total_deposit),
                float(conversion_value_rate),
            ),
        )

    return {
        "date": day,
        "total_customers": int(total_customers),
        "high_value_customers": int(high_value_customers),
        "conversion_rate": float(conversion_rate),
        "avg_response_time": float(avg_response_time),
        "execution_rate": float(execution_rate),
        "total_revenue": float(total_revenue),
        "total_deposit": float(total_deposit),
        "conversion_value_rate": float(conversion_value_rate),
        "deal_customers": len(deal_customers),
        "main_issues": issues,
        "improvement_suggestions": suggestions,
    }


def cleanup_older_than(db_path: str, keep_days: int = 7, screenshots_dir: str | None = None) -> dict[str, int]:
    init_db(db_path)
    now_dt = datetime.now().astimezone()
    cutoff_dt = now_dt - timedelta(days=int(keep_days))
    cutoff_date = cutoff_dt.strftime("%Y-%m-%d")

    deleted_usage = 0
    deleted_alerts = 0
    deleted_risk = 0
    deleted_analysis = 0
    deleted_files = 0

    with _connect(db_path) as conn:
        conn.row_factory = sqlite3.Row

        usage_rows = conn.execute(
            """
            SELECT id, end_time, screenshot_path
            FROM app_usage_logs
            WHERE substr(end_time, 1, 10) < ?
            """,
            (cutoff_date,),
        ).fetchall()
        usage_ids: list[int] = []
        file_paths: list[str] = []
        for r in usage_rows:
            dt = _parse_iso_datetime(str(r["end_time"] or ""))
            if dt is None:
                continue
            if dt >= cutoff_dt:
                continue
            usage_ids.append(int(r["id"]))
            p = str(r["screenshot_path"] or "").strip()
            if p:
                file_paths.append(p)

        if usage_ids:
            conn.execute(
                f"DELETE FROM app_usage_logs WHERE id IN ({','.join(['?'] * len(usage_ids))})",
                usage_ids,
            )
            deleted_usage = len(usage_ids)

        alert_rows = conn.execute(
            """
            SELECT id, created_at
            FROM alerts
            WHERE substr(created_at, 1, 10) < ?
            """,
            (cutoff_date,),
        ).fetchall()
        alert_ids: list[int] = []
        for r in alert_rows:
            dt = _parse_iso_datetime(str(r["created_at"] or ""))
            if dt is None:
                continue
            if dt >= cutoff_dt:
                continue
            alert_ids.append(int(r["id"]))
        if alert_ids:
            conn.execute(
                f"DELETE FROM alerts WHERE id IN ({','.join(['?'] * len(alert_ids))})",
                alert_ids,
            )
            deleted_alerts = len(alert_ids)

        risk_rows = conn.execute(
            """
            SELECT id, created_at
            FROM risk_daily_scores
            WHERE substr(created_at, 1, 10) < ?
            """,
            (cutoff_date,),
        ).fetchall()
        risk_ids: list[int] = []
        for r in risk_rows:
            dt = _parse_iso_datetime(str(r["created_at"] or ""))
            if dt is None:
                continue
            if dt >= cutoff_dt:
                continue
            risk_ids.append(int(r["id"]))
        if risk_ids:
            conn.execute(
                f"DELETE FROM risk_daily_scores WHERE id IN ({','.join(['?'] * len(risk_ids))})",
                risk_ids,
            )
            deleted_risk = len(risk_ids)

        analysis_rows = conn.execute(
            """
            SELECT id, timestamp
            FROM analysis_results
            WHERE substr(timestamp, 1, 10) < ?
            """,
            (cutoff_date,),
        ).fetchall()
        analysis_ids: list[int] = []
        for r in analysis_rows:
            dt = _parse_iso_datetime(str(r["timestamp"] or ""))
            if dt is None:
                continue
            if dt >= cutoff_dt:
                continue
            analysis_ids.append(int(r["id"]))
        if analysis_ids:
            conn.execute(
                f"DELETE FROM analysis_results WHERE id IN ({','.join(['?'] * len(analysis_ids))})",
                analysis_ids,
            )
            deleted_analysis = len(analysis_ids)

    base = Path(str(screenshots_dir or "").strip()) if screenshots_dir else None
    for p in file_paths:
        try:
            fp = Path(p)
            if not fp.is_absolute() and base:
                fp = base / fp
            if fp.exists():
                fp.unlink()
                deleted_files += 1
        except Exception:
            continue

    if base and base.exists():
        try:
            for d in base.glob("*"):
                if d.is_dir():
                    try:
                        next(d.iterdir())
                    except StopIteration:
                        d.rmdir()
        except Exception:
            pass

    return {
        "deleted_app_usage": int(deleted_usage),
        "deleted_alerts": int(deleted_alerts),
        "deleted_risk": int(deleted_risk),
        "deleted_analysis": int(deleted_analysis),
        "deleted_files": int(deleted_files),
    }


def list_device_registry(db_path: str) -> list[tuple]:
    init_db(db_path)
    with _connect(db_path) as conn:
        rows = conn.execute(
            """
            SELECT
              id,
              employee_id,
              employee_name,
              leader_id,
              leader_name,
              device_id,
              device_alias,
              group_name,
              note,
              created_at,
              updated_at
            FROM device_registry
            ORDER BY updated_at DESC, id DESC
            """
        ).fetchall()
        return rows


def upsert_device_registry(
    db_path: str,
    employee_id: str,
    employee_name: str,
    leader_id: str,
    leader_name: str,
    device_id: str,
    device_alias: str,
    group_name: str,
    note: str,
) -> int:
    init_db(db_path)
    now_s = _now_iso_seconds()
    employee_id_s = (employee_id or "").strip()
    leader_id_s = (leader_id or "").strip()
    device_id_s = (device_id or "").strip()

    with _connect(db_path) as conn:
        conn.execute(
            """
            INSERT INTO device_registry (
              employee_id, employee_name, leader_id, leader_name,
              device_id, device_alias, group_name, note,
              created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(employee_id, leader_id, device_id) DO UPDATE SET
              employee_name=excluded.employee_name,
              leader_name=excluded.leader_name,
              device_alias=excluded.device_alias,
              group_name=excluded.group_name,
              note=excluded.note,
              updated_at=excluded.updated_at
            """,
            (
                employee_id_s,
                (employee_name or "").strip(),
                leader_id_s,
                (leader_name or "").strip(),
                device_id_s,
                (device_alias or "").strip(),
                (group_name or "").strip(),
                (note or "").strip(),
                now_s,
                now_s,
            ),
        )
        row = conn.execute(
            """
            SELECT id
            FROM device_registry
            WHERE employee_id = ? AND leader_id = ? AND device_id = ?
            """,
            (employee_id_s, leader_id_s, device_id_s),
        ).fetchone()
        return int(row[0]) if row else 0


def get_agent_last_seen(db_path: str, employee_id: str, leader_id: str, device_id: str) -> tuple | None:
    init_db(db_path)
    with _connect(db_path) as conn:
        row = conn.execute(
            """
            SELECT employee_id, employee_name, leader_id, leader_name, device_id, last_seen_at, last_status, updated_at
            FROM agent_last_seen
            WHERE employee_id = ? AND leader_id = ? AND device_id = ?
            """,
            ((employee_id or "").strip(), (leader_id or "").strip(), (device_id or "").strip()),
        ).fetchone()
        return row


def _get_work_windows_for_date_bj(score_date: str) -> list[tuple[str, str]]:
    try:
        y, m, d = [int(x) for x in score_date.split("-")]
    except Exception:
        dt_bj = datetime.now().astimezone().astimezone(_get_bj_tz())
        y, m, d = dt_bj.year, dt_bj.month, dt_bj.day
    tz_bj = _get_bj_tz()
    base = datetime(y, m, d, 0, 0, 0, tzinfo=tz_bj)
    w1_start = base
    w1_end = base + timedelta(hours=5)
    w2_start = base + timedelta(hours=7)
    w2_end = base + timedelta(hours=12)

    def to_utc_sql(dt_bj: datetime) -> str:
        return dt_bj.astimezone(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")

    return [(to_utc_sql(w1_start), to_utc_sql(w1_end)), (to_utc_sql(w2_start), to_utc_sql(w2_end))]


def _get_date_candidates_bj(score_date: str) -> list[str]:
    try:
        y, m, d = [int(x) for x in score_date.split("-")]
        tz_bj = _get_bj_tz()
        base = datetime(y, m, d, 0, 0, 0, tzinfo=tz_bj)
    except Exception:
        tz_bj = _get_bj_tz()
        base = datetime.now().astimezone().astimezone(tz_bj).replace(hour=0, minute=0, second=0, microsecond=0)
    prev_d = (base - timedelta(days=1)).strftime("%Y-%m-%d")
    cur_d = base.strftime("%Y-%m-%d")
    next_d = (base + timedelta(days=1)).strftime("%Y-%m-%d")
    return [prev_d, cur_d, next_d]


def compute_risk_daily_scores(db_path: str, score_date: str, leader_id: str | None = None) -> list[tuple]:
    init_db(db_path)
    tz_bj = _get_bj_tz()
    date_candidates = _get_date_candidates_bj(score_date)
    valid_apps = [
        "DingTalk",
        "WeChat",
        "Slack",
        "Teams",
        "Telegram",
        "Outlook",
        "Chrome",
        "Edge",
        "Safari",
        "Excel",
        "Word",
        "PowerPoint",
        "WPS",
        "PyCharm",
        "IntelliJ IDEA",
        "WebStorm",
        "VSCode",
        "Visual Studio Code",
    ]
    valid_set = set(valid_apps)

    with _connect(db_path) as conn:
        like_params = []
        like_parts = []
        for d in date_candidates:
            like_parts.append("substr(start_time, 1, 10) = ?")
            like_params.append(d)
        like_where = "(" + " OR ".join(like_parts) + ")"

        leader_where = ""
        leader_params: list[str] = []
        if leader_id:
            leader_where = " AND leader_id = ?"
            leader_params.append((leader_id or "").strip())

        usage_rows = conn.execute(
            f"""
            SELECT employee_id, employee_name, leader_id, leader_name, device_id,
                   app_name, duration_seconds, idle_seconds, current_status, start_time
            FROM app_usage_logs
            WHERE {like_where}{leader_where}
            """,
            [*like_params, *leader_params],
        ).fetchall()

        agg: dict[tuple[str, str, str], dict[str, int | str]] = {}
        for r in usage_rows:
            employee_id_v, employee_name_v, leader_id_v, leader_name_v, device_id_v, app_name, duration_seconds, idle_seconds, current_status, start_time = r
            dt = _parse_iso_datetime(str(start_time or ""))
            if dt is None:
                continue
            dt_bj = dt.astimezone(tz_bj)
            if dt_bj.strftime("%Y-%m-%d") != str(score_date or ""):
                continue
            if not is_in_work_period_bj(dt):
                continue

            key = (str(employee_id_v or ""), str(leader_id_v or ""), str(device_id_v or ""))
            if key not in agg:
                agg[key] = {
                    "employee_name": str(employee_name_v or ""),
                    "leader_name": str(leader_name_v or ""),
                    "idle_count": 0,
                    "idle_seconds": 0,
                    "online_seconds": 0,
                    "valid_seconds": 0,
                    "nonwork_seconds": 0,
                }

            dur = int(duration_seconds or 0)
            idle_s = int(idle_seconds or 0)
            status_s = str(current_status or "").strip().lower()
            app_s = str(app_name or "")

            agg[key]["online_seconds"] = int(agg[key]["online_seconds"]) + max(0, dur)
            if status_s == "idle" and idle_s >= 10:
                agg[key]["idle_count"] = int(agg[key]["idle_count"]) + 1
                agg[key]["idle_seconds"] = int(agg[key]["idle_seconds"]) + max(0, idle_s)
            if app_s in valid_set:
                agg[key]["valid_seconds"] = int(agg[key]["valid_seconds"]) + max(0, dur)
            else:
                agg[key]["nonwork_seconds"] = int(agg[key]["nonwork_seconds"]) + max(0, dur)

        abnormal_like_params = []
        abnormal_like_parts = []
        for d in date_candidates:
            abnormal_like_parts.append("substr(created_at, 1, 10) = ?")
            abnormal_like_params.append(d)
        abnormal_like_where = "(" + " OR ".join(abnormal_like_parts) + ")"

        abnormal_rows = conn.execute(
            f"""
            SELECT employee_id, leader_id, device_id, created_at, status
            FROM alerts
            WHERE alert_type = 'agent_offline'
              AND status = 'active'
              AND {abnormal_like_where}{leader_where}
            """,
            [*abnormal_like_params, *leader_params],
        ).fetchall()

        abnormal_count: dict[tuple[str, str, str], int] = {}
        for employee_id_v, leader_id_v, device_id_v, created_at_v, status_v in abnormal_rows:
            dt = _parse_iso_datetime(str(created_at_v or ""))
            if dt is None:
                continue
            dt_bj = dt.astimezone(tz_bj)
            if dt_bj.strftime("%Y-%m-%d") != str(score_date or ""):
                continue
            if not is_in_work_period_bj(dt):
                continue
            key = (str(employee_id_v or ""), str(leader_id_v or ""), str(device_id_v or ""))
            abnormal_count[key] = abnormal_count.get(key, 0) + 1

        now_s = _now_iso_seconds()
        out_rows: list[tuple] = []
        for key, m in agg.items():
            employee_id_v, leader_id_v, device_id_v = key
            employee_name_v = str(m["employee_name"] or "")
            leader_name_v = str(m["leader_name"] or "")
            idle_count_i = int(m["idle_count"])
            idle_seconds_i = int(m["idle_seconds"])
            online_seconds_i = int(m["online_seconds"])
            nonwork_seconds_i = int(m["nonwork_seconds"])
            abnormal_exit_count_i = int(abnormal_count.get(key, 0))

            nonwork_ratio = (float(nonwork_seconds_i) / float(online_seconds_i)) if online_seconds_i > 0 else 0.0
            idle_ratio = (float(idle_seconds_i) / float(online_seconds_i)) if online_seconds_i > 0 else 0.0
            score = int(min(100, max(0, nonwork_ratio * 60 + idle_ratio * 30 + abnormal_exit_count_i * 10 + idle_count_i * 2)))

            conn.execute(
                """
                INSERT INTO risk_daily_scores (
                  employee_id, employee_name, leader_id, leader_name, device_id,
                  score_date, risk_score, idle_count, idle_seconds, online_seconds, abnormal_exit_count, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(employee_id, leader_id, device_id, score_date) DO UPDATE SET
                  employee_name=excluded.employee_name,
                  leader_name=excluded.leader_name,
                  risk_score=excluded.risk_score,
                  idle_count=excluded.idle_count,
                  idle_seconds=excluded.idle_seconds,
                  online_seconds=excluded.online_seconds,
                  abnormal_exit_count=excluded.abnormal_exit_count,
                  created_at=excluded.created_at
                """,
                (
                    employee_id_v,
                    employee_name_v,
                    leader_id_v,
                    leader_name_v,
                    device_id_v,
                    str(score_date or ""),
                    int(score),
                    idle_count_i,
                    idle_seconds_i,
                    online_seconds_i,
                    abnormal_exit_count_i,
                    now_s,
                ),
            )
            out_rows.append(
                (
                    employee_id_v,
                    employee_name_v,
                    leader_id_v,
                    leader_name_v,
                    device_id_v,
                    str(score_date or ""),
                    int(score),
                    idle_count_i,
                    idle_seconds_i,
                    online_seconds_i,
                    abnormal_exit_count_i,
                )
            )
        return out_rows


def list_risk_daily_scores(db_path: str, score_date: str, leader_id: str | None = None, limit: int = 50) -> list[tuple]:
    init_db(db_path)
    with _connect(db_path) as conn:
        if leader_id:
            return conn.execute(
                """
                SELECT employee_id, employee_name, leader_id, leader_name, device_id, score_date, risk_score, idle_count, idle_seconds, online_seconds, abnormal_exit_count
                FROM risk_daily_scores
                WHERE score_date = ? AND leader_id = ?
                ORDER BY risk_score DESC, abnormal_exit_count DESC, idle_seconds DESC
                LIMIT ?
                """,
                (str(score_date or ""), (leader_id or "").strip(), int(limit)),
            ).fetchall()
        return conn.execute(
            """
            SELECT employee_id, employee_name, leader_id, leader_name, device_id, score_date, risk_score, idle_count, idle_seconds, online_seconds, abnormal_exit_count
            FROM risk_daily_scores
            WHERE score_date = ?
            ORDER BY risk_score DESC, abnormal_exit_count DESC, idle_seconds DESC
            LIMIT ?
            """,
            (str(score_date or ""), int(limit)),
        ).fetchall()


def list_today_abnormal_employees(db_path: str, score_date: str, leader_id: str | None = None, limit: int = 200) -> list[tuple]:
    init_db(db_path)
    tz_bj = _get_bj_tz()
    date_candidates = _get_date_candidates_bj(score_date)
    params: list[str] = []
    parts = []
    for d in date_candidates:
        parts.append("substr(created_at, 1, 10) = ?")
        params.append(d)
    where_sql = "(" + " OR ".join(parts) + ")"
    with _connect(db_path) as conn:
        leader_where = ""
        leader_params: list[str] = []
        if leader_id:
            leader_where = " AND leader_id = ?"
            leader_params.append((leader_id or "").strip())

        rows_raw = conn.execute(
            f"""
            SELECT employee_id, employee_name, leader_id, leader_name, device_id, message, created_at, status
            FROM alerts
            WHERE alert_type = 'agent_offline'
              AND {where_sql}{leader_where}
            ORDER BY created_at DESC, id DESC
            LIMIT 2000
            """,
            [*params, *leader_params],
        ).fetchall()

        rows: list[tuple] = []
        for r in rows_raw:
            employee_id_v, employee_name_v, leader_id_v, leader_name_v, device_id_v, message_v, created_at_v, status_v = r
            dt = _parse_iso_datetime(str(created_at_v or ""))
            if dt is None:
                continue
            dt_bj = dt.astimezone(tz_bj)
            if dt_bj.strftime("%Y-%m-%d") != str(score_date or ""):
                continue
            if not is_in_work_period_bj(dt):
                continue
            rows.append(r)
            if len(rows) >= int(limit):
                break
        return rows
