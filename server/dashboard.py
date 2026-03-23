import os
import sqlite3
from datetime import datetime, timedelta, timezone
from html import escape

from fastapi import APIRouter
from fastapi.responses import HTMLResponse

from server.database import init_db, is_in_work_period_bj


def _get_db_path() -> str:
    return os.environ.get("APP_USAGE_DB_PATH", "app_usage.sqlite")


def _get_bj_tz():
    try:
        from zoneinfo import ZoneInfo

        return ZoneInfo("Asia/Shanghai")
    except Exception:
        return timezone(timedelta(hours=8))


def _now_bj() -> datetime:
    return datetime.now().astimezone().astimezone(_get_bj_tz())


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


def _work_windows_where_clause(column_name: str, windows_utc: list[tuple[str, str]]) -> tuple[str, list[str]]:
    parts = []
    params: list[str] = []
    for start_utc, end_utc in windows_utc:
        parts.append(f"(datetime({column_name}) >= ? AND datetime({column_name}) < ?)")
        params.extend([start_utc, end_utc])
    return "(" + " OR ".join(parts) + ")", params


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


def _format_time_bj(dt_s: str) -> str:
    if not dt_s:
        return ""
    try:
        dt = datetime.fromisoformat(dt_s)
    except Exception:
        return str(dt_s)
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=datetime.now().astimezone().tzinfo)
    try:
        from zoneinfo import ZoneInfo

        tz = ZoneInfo("Asia/Shanghai")
        dt_bj = dt.astimezone(tz)
        return dt_bj.strftime("%Y-%m-%d %H:%M:%S")
    except Exception:
        tz = timezone(timedelta(hours=8))
        dt_bj = dt.astimezone(tz)
        return dt_bj.strftime("%Y-%m-%d %H:%M:%S")


def _parse_dt(dt_s: str):
    if not dt_s:
        return None
    try:
        dt = datetime.fromisoformat(dt_s)
    except Exception:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=datetime.now().astimezone().tzinfo)
    return dt


def _now_local():
    return datetime.now().astimezone()


router = APIRouter()


@router.get("/dashboard", response_class=HTMLResponse)
def get_dashboard(leader_id: str | None = None):
    db_path = _get_db_path()
    init_db(db_path)
    now_bj = _now_bj()
    windows_utc = _get_today_work_windows_utc(now_bj)
    in_work_period = is_in_work_period_bj(datetime.now().astimezone())
    work_where_usage, work_params_usage = _work_windows_where_clause("start_time", windows_utc)
    work_where_alerts, work_params_alerts = _work_windows_where_clause("created_at", windows_utc)

    with sqlite3.connect(db_path) as conn:
        if leader_id:
            live_rows = conn.execute(
                """
                SELECT
                  a.employee_id,
                  a.leader_id,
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
                  )
                ORDER BY a.employee_id ASC
                """,
                (leader_id,),
            ).fetchall()
        else:
            live_rows = conn.execute(
                """
                SELECT
                  a.employee_id,
                  a.leader_id,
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
                )
                ORDER BY a.employee_id ASC
                """
            ).fetchall()

        if leader_id:
            leaderboard_rows = conn.execute(
                f"""
                SELECT
                  employee_id,
                  leader_id,
                  COALESCE(SUM(duration_seconds), 0) AS total_duration_seconds,
                  COUNT(DISTINCT app_name) AS app_count,
                  COUNT(*) AS usage_count
                FROM app_usage_logs
                WHERE leader_id = ? AND {work_where_usage}
                GROUP BY employee_id, leader_id
                ORDER BY total_duration_seconds DESC, usage_count DESC
                """,
                [leader_id, *work_params_usage],
            ).fetchall()
        else:
            leaderboard_rows = conn.execute(
                f"""
                SELECT
                  employee_id,
                  leader_id,
                  COALESCE(SUM(duration_seconds), 0) AS total_duration_seconds,
                  COUNT(DISTINCT app_name) AS app_count,
                  COUNT(*) AS usage_count
                FROM app_usage_logs
                WHERE {work_where_usage}
                GROUP BY employee_id, leader_id
                ORDER BY total_duration_seconds DESC, usage_count DESC
                """,
                work_params_usage,
            ).fetchall()

        if leader_id:
            summary_rows = conn.execute(
                f"""
                SELECT
                  employee_id,
                  role,
                  leader_id,
                  COALESCE(SUM(duration_seconds), 0) AS total_duration_seconds,
                  COUNT(DISTINCT app_name) AS app_count,
                  COALESCE(SUM(CASE WHEN app_name = 'ChatGPT' THEN duration_seconds ELSE 0 END), 0) AS chatgpt_duration_seconds,
                  COALESCE(SUM(CASE WHEN app_name = 'Telegram' THEN duration_seconds ELSE 0 END), 0) AS telegram_duration_seconds,
                  COALESCE(SUM(CASE WHEN app_name = 'Electron' THEN duration_seconds ELSE 0 END), 0) AS electron_duration_seconds,
                  COALESCE(SUM(CASE WHEN app_name = 'Signal' THEN duration_seconds ELSE 0 END), 0) AS signal_duration_seconds,
                  COALESCE(SUM(CASE WHEN app_name NOT IN ('ChatGPT', 'Telegram', 'Electron', 'Signal') THEN duration_seconds ELSE 0 END), 0) AS other_duration_seconds
                FROM app_usage_logs
                WHERE leader_id = ? AND {work_where_usage}
                GROUP BY employee_id, role, leader_id
                ORDER BY total_duration_seconds DESC
                """,
                [leader_id, *work_params_usage],
            ).fetchall()
        else:
            summary_rows = conn.execute(
                f"""
                SELECT
                  employee_id,
                  role,
                  leader_id,
                  COALESCE(SUM(duration_seconds), 0) AS total_duration_seconds,
                  COUNT(DISTINCT app_name) AS app_count,
                  COALESCE(SUM(CASE WHEN app_name = 'ChatGPT' THEN duration_seconds ELSE 0 END), 0) AS chatgpt_duration_seconds,
                  COALESCE(SUM(CASE WHEN app_name = 'Telegram' THEN duration_seconds ELSE 0 END), 0) AS telegram_duration_seconds,
                  COALESCE(SUM(CASE WHEN app_name = 'Electron' THEN duration_seconds ELSE 0 END), 0) AS electron_duration_seconds,
                  COALESCE(SUM(CASE WHEN app_name = 'Signal' THEN duration_seconds ELSE 0 END), 0) AS signal_duration_seconds,
                  COALESCE(SUM(CASE WHEN app_name NOT IN ('ChatGPT', 'Telegram', 'Electron', 'Signal') THEN duration_seconds ELSE 0 END), 0) AS other_duration_seconds
                FROM app_usage_logs
                WHERE {work_where_usage}
                GROUP BY employee_id, role, leader_id
                ORDER BY total_duration_seconds DESC
                """,
                work_params_usage,
            ).fetchall()

        if leader_id:
            software_rows = conn.execute(
                f"""
                SELECT
                  employee_id,
                  leader_id,
                  app_name,
                  COALESCE(SUM(duration_seconds), 0) AS total_duration_seconds,
                  COUNT(*) AS usage_count
                FROM app_usage_logs
                WHERE leader_id = ? AND {work_where_usage}
                GROUP BY employee_id, leader_id, app_name
                ORDER BY total_duration_seconds DESC, usage_count DESC
                """,
                [leader_id, *work_params_usage],
            ).fetchall()
        else:
            software_rows = conn.execute(
                f"""
                SELECT
                  employee_id,
                  leader_id,
                  app_name,
                  COALESCE(SUM(duration_seconds), 0) AS total_duration_seconds,
                  COUNT(*) AS usage_count
                FROM app_usage_logs
                WHERE {work_where_usage}
                GROUP BY employee_id, leader_id, app_name
                ORDER BY total_duration_seconds DESC, usage_count DESC
                """,
                work_params_usage,
            ).fetchall()

        if leader_id:
            rows = conn.execute(
                f"""
                SELECT
                  employee_id,
                  role,
                  leader_id,
                  app_name,
                  window_title,
                  duration_seconds,
                  start_time
                FROM app_usage_logs
                WHERE leader_id = ? AND {work_where_usage}
                ORDER BY start_time DESC, id DESC
                LIMIT 200
                """,
                [leader_id, *work_params_usage],
            ).fetchall()
        else:
            rows = conn.execute(
                f"""
                SELECT
                  employee_id,
                  role,
                  leader_id,
                  app_name,
                  window_title,
                  duration_seconds,
                  start_time
                FROM app_usage_logs
                WHERE {work_where_usage}
                ORDER BY start_time DESC, id DESC
                LIMIT 200
                """,
                work_params_usage,
            ).fetchall()

        if leader_id:
            alerts_rows_raw = conn.execute(
                """
                SELECT employee_id, leader_id, alert_type, status, message, created_at
                FROM alerts
                WHERE leader_id = ?
                ORDER BY created_at DESC, id DESC
                LIMIT 2000
                """,
                (leader_id,),
            ).fetchall()
        else:
            alerts_rows_raw = conn.execute(
                """
                SELECT employee_id, leader_id, alert_type, status, message, created_at
                FROM alerts
                ORDER BY created_at DESC, id DESC
                LIMIT 2000
                """
            ).fetchall()

        tz_bj = _get_bj_tz()
        today_bj = now_bj.date()
        alerts_rows = []
        for r in alerts_rows_raw:
            employee_id_v, leader_id_v, alert_type_v, status_v, message_v, created_at_v = r
            created_dt = _parse_dt(str(created_at_v))
            if created_dt is None:
                continue
            if not is_in_work_period_bj(created_dt):
                continue
            created_bj = created_dt.astimezone(tz_bj)
            if created_bj.date() != today_bj:
                continue
            alerts_rows.append(r)
            if len(alerts_rows) >= 200:
                break

    work_period_tip = "当前工作时段：00:00-05:00，07:00-12:00（北京时间）"
    work_status_tip = "当前为非工作时段，不触发监控告警" if not in_work_period else ""

    head = f"""
<!doctype html>
<html lang="zh-CN">
  <head>
    <meta charset="utf-8" />
    <meta name="viewport" content="width=device-width, initial-scale=1" />
    <meta http-equiv="refresh" content="5" />
    <title>应用使用监控面板</title>
    <style>
      body {{ font-family: -apple-system, BlinkMacSystemFont, Segoe UI, Roboto, Helvetica, Arial, sans-serif; margin: 16px; }}
      table {{ border-collapse: collapse; width: 100%; }}
      th, td {{ border: 1px solid #ddd; padding: 8px; text-align: left; vertical-align: top; }}
      th {{ background: #f5f5f5; }}
      tr:nth-child(even) {{ background: #fafafa; }}
      .muted {{ color: #666; }}
      .status-active {{ color: #c00; font-weight: 600; }}
      .status-resolved {{ color: #0a0; font-weight: 600; }}
      .live-active {{ color: #0a0; font-weight: 700; }}
      .live-idle {{ color: #b58900; font-weight: 700; }}
      .live-offline {{ color: #c00; font-weight: 700; }}
      .live-nonwork {{ color: #666; font-weight: 700; }}
    </style>
    <script>
      setInterval(() => {{
        const url = new URL(window.location.href);
        url.searchParams.set('_ts', String(Date.now()));
        history.replaceState(null, '', url.toString());
        location.reload();
      }}, 5000);
    </script>
  </head>
  <body>
    <h1>应用使用监控面板</h1>
    <p class="muted">{escape(work_period_tip)}</p>
    <p class="muted">{escape(work_status_tip)}</p>
    <p class="muted">统计范围：仅统计当前北京时间当天，且处于工作时段内的数据</p>
    <h2>今日排行榜</h2>
    <table>
      <thead>
        <tr>
          <th>排名</th>
          <th>员工ID</th>
          <th>组长ID</th>
          <th>总使用时长</th>
          <th>使用软件数量</th>
          <th>使用次数</th>
        </tr>
      </thead>
      <tbody>
"""

    leaderboard_body = []
    for i, r in enumerate(leaderboard_rows, start=1):
        employee_id, leader_id, total_duration_seconds, app_count, usage_count = r
        leaderboard_body.append(
            "        <tr>"
            f"<td>{escape(str(i))}</td>"
            f"<td>{escape(str(employee_id))}</td>"
            f"<td>{escape(str(leader_id))}</td>"
            f"<td>{escape(_format_duration(total_duration_seconds))}</td>"
            f"<td>{escape(str(app_count))}</td>"
            f"<td>{escape(str(usage_count))}</td>"
            "</tr>"
        )

    live_head = """
      </tbody>
    </table>
    <h2>当前员工状态表</h2>
    <table>
      <thead>
        <tr>
          <th>员工ID</th>
          <th>组长ID</th>
          <th>当前状态</th>
          <th>当前软件</th>
          <th>当前窗口</th>
          <th>idle_seconds</th>
          <th>最后更新时间</th>
        </tr>
      </thead>
      <tbody>
"""

    now_dt = _now_local()
    live_body = []
    for r in live_rows:
        employee_id, leader_id, current_status, app_name, window_title, idle_seconds, end_time = r
        if not in_work_period:
            state = "非工作时段"
            state_class = "live-nonwork"
        else:
            end_dt = _parse_dt(str(end_time))
            if end_dt is None:
                state = "offline"
            else:
                delta_s = (now_dt - end_dt).total_seconds()
                if delta_s > 30:
                    state = "offline"
                else:
                    s = str(current_status or "").strip().lower()
                    state = "idle" if s == "idle" else "active"

            if state == "active":
                state_class = "live-active"
            elif state == "idle":
                state_class = "live-idle"
            else:
                state_class = "live-offline"

        try:
            idle_i = int(idle_seconds)
        except Exception:
            idle_i = 0
        if idle_i < 0:
            idle_i = 0

        live_body.append(
            "        <tr>"
            f"<td>{escape(str(employee_id))}</td>"
            f"<td>{escape(str(leader_id))}</td>"
            f"<td><span class=\"{escape(state_class)}\">{escape(state)}</span></td>"
            f"<td>{escape(str(app_name))}</td>"
            f"<td>{escape(str(window_title or ''))}</td>"
            f"<td>{escape(str(idle_i))}</td>"
            f"<td>{escape(_format_time_bj(str(end_time)))}</td>"
            "</tr>"
        )

    alert_head = """
      </tbody>
    </table>
    <h2>告警表</h2>
    <table>
      <thead>
        <tr>
          <th>员工ID</th>
          <th>组长ID</th>
          <th>告警类型</th>
          <th>状态</th>
          <th>告警内容</th>
          <th>时间</th>
        </tr>
      </thead>
      <tbody>
"""

    alert_body = []
    for r in alerts_rows:
        employee_id, leader_id, alert_type, status, message, created_at = r
        status_s = str(status or "")
        status_class = "status-active" if status_s == "active" else "status-resolved"
        alert_body.append(
            "        <tr>"
            f"<td>{escape(str(employee_id))}</td>"
            f"<td>{escape(str(leader_id))}</td>"
            f"<td>{escape(str(alert_type))}</td>"
            f"<td><span class=\"{escape(status_class)}\">{escape(status_s)}</span></td>"
            f"<td>{escape(str(message))}</td>"
            f"<td>{escape(_format_time_bj(str(created_at)))}</td>"
            "</tr>"
        )

    employee_head = """
      </tbody>
    </table>
    <h2>员工统计表</h2>
    <table>
      <thead>
        <tr>
          <th>员工ID</th>
          <th>角色</th>
          <th>组长ID</th>
          <th>总使用时长（秒）</th>
          <th>使用软件数量</th>
          <th>ChatGPT</th>
          <th>Telegram</th>
          <th>Electron</th>
          <th>Signal</th>
          <th>其他</th>
        </tr>
      </thead>
      <tbody>
"""

    summary_body = []
    for r in summary_rows:
        (
            employee_id,
            role,
            leader_id,
            total_duration_seconds,
            app_count,
            chatgpt_duration_seconds,
            telegram_duration_seconds,
            electron_duration_seconds,
            signal_duration_seconds,
            other_duration_seconds,
        ) = r
        summary_body.append(
            "        <tr>"
            f"<td>{escape(str(employee_id))}</td>"
            f"<td>{escape(str(role))}</td>"
            f"<td>{escape(str(leader_id))}</td>"
            f"<td>{escape(_format_duration(total_duration_seconds))}</td>"
            f"<td>{escape(str(app_count))}</td>"
            f"<td>{escape(_format_duration(chatgpt_duration_seconds))}</td>"
            f"<td>{escape(_format_duration(telegram_duration_seconds))}</td>"
            f"<td>{escape(_format_duration(electron_duration_seconds))}</td>"
            f"<td>{escape(_format_duration(signal_duration_seconds))}</td>"
            f"<td>{escape(_format_duration(other_duration_seconds))}</td>"
            "</tr>"
        )

    software_head = """
      </tbody>
    </table>
    <h2>软件汇总表</h2>
    <table>
      <thead>
        <tr>
          <th>员工ID</th>
          <th>组长ID</th>
          <th>软件名称</th>
          <th>总使用时长</th>
          <th>使用次数</th>
        </tr>
      </thead>
      <tbody>
"""

    software_body = []
    for r in software_rows:
        employee_id, leader_id, app_name, total_duration_seconds, usage_count = r
        software_body.append(
            "        <tr>"
            f"<td>{escape(str(employee_id))}</td>"
            f"<td>{escape(str(leader_id))}</td>"
            f"<td>{escape(str(app_name))}</td>"
            f"<td>{escape(_format_duration(total_duration_seconds))}</td>"
            f"<td>{escape(str(usage_count))}</td>"
            "</tr>"
        )

    detail_head = """
      </tbody>
    </table>
    <h2>明细表</h2>
    <table>
      <thead>
        <tr>
          <th>员工ID</th>
          <th>角色</th>
          <th>组长ID</th>
          <th>软件名称</th>
          <th>窗口标题</th>
          <th>使用时长（秒）</th>
          <th>开始时间</th>
        </tr>
      </thead>
      <tbody>
"""

    body = []
    for r in rows:
        employee_id, role, leader_id, app_name, window_title, duration_seconds, start_time = r
        body.append(
            "        <tr>"
            f"<td>{escape(str(employee_id))}</td>"
            f"<td>{escape(str(role))}</td>"
            f"<td>{escape(str(leader_id))}</td>"
            f"<td>{escape(str(app_name))}</td>"
            f"<td>{escape(str(window_title or ''))}</td>"
            f"<td>{escape(_format_duration(duration_seconds))}</td>"
            f"<td>{escape(_format_time_bj(str(start_time)))}</td>"
            "</tr>"
        )

    tail = """
      </tbody>
    </table>
  </body>
</html>
"""

    content = (
        head
        + "\n".join(leaderboard_body)
        + live_head
        + "\n".join(live_body)
        + alert_head
        + "\n".join(alert_body)
        + employee_head
        + "\n".join(summary_body)
        + software_head
        + "\n".join(software_body)
        + detail_head
        + "\n".join(body)
        + tail
    )
    return HTMLResponse(
        content=content,
        headers={
            "Cache-Control": "no-store, no-cache, must-revalidate, max-age=0",
            "Pragma": "no-cache",
            "Expires": "0",
        },
    )
