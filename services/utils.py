from __future__ import annotations

from datetime import datetime, timedelta, timezone


def get_bj_tz():
    try:
        from zoneinfo import ZoneInfo

        return ZoneInfo("Asia/Shanghai")
    except Exception:
        return timezone(timedelta(hours=8))


def now_bj() -> datetime:
    return datetime.now().astimezone().astimezone(get_bj_tz())


def parse_dt(dt_s: str) -> datetime | None:
    if not dt_s:
        return None
    try:
        dt = datetime.fromisoformat(dt_s)
    except Exception:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=datetime.now().astimezone().tzinfo)
    return dt


def format_time_bj(dt_s: str) -> str:
    dt = parse_dt(dt_s)
    if dt is None:
        return dt_s or ""
    return dt.astimezone(get_bj_tz()).strftime("%Y-%m-%d %H:%M")


def format_duration(seconds: int) -> str:
    try:
        s = int(seconds)
    except Exception:
        return ""
    if s < 0:
        s = 0
    if s < 60:
        return f"{s}s"
    if s < 3600:
        return f"{s // 60}m"
    hours = s // 3600
    minutes = (s % 3600) // 60
    return f"{hours}h {minutes}m"


def get_today_work_windows_utc(now_bj_dt: datetime) -> list[tuple[str, str]]:
    tz_bj = get_bj_tz()
    base = now_bj_dt.astimezone(tz_bj).replace(hour=0, minute=0, second=0, microsecond=0)
    w1_start = base
    w1_end = base + timedelta(hours=5)
    w2_start = base + timedelta(hours=7)
    w2_end = base + timedelta(hours=12)

    def to_utc_sql(dt_bj: datetime) -> str:
        return dt_bj.astimezone(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")

    return [(to_utc_sql(w1_start), to_utc_sql(w1_end)), (to_utc_sql(w2_start), to_utc_sql(w2_end))]


def format_device_display(device_id: str, device_alias: str) -> str:
    did = (device_id or "").strip()
    alias = (device_alias or "").strip()
    if not did:
        return ""
    if alias:
        return f"{did}（{alias}）"
    return did


def format_alert_status(status: str) -> str:
    s = (status or "").strip()
    mapping = {"active": "生效中", "resolved": "已恢复"}
    return mapping.get(s, s)


def format_alert_type(alert_type: str) -> str:
    t = (alert_type or "").strip()
    mapping = {
        "idle": "空闲告警",
        "recovery": "恢复活跃",
        "agent_offline": "监控离线",
        "agent_restart": "守护拉起",
    }
    return mapping.get(t, t)


def classify_app_name(app_name: str) -> str:
    s = (app_name or "").strip().lower()
    if not s:
        return "其他"
    customer_comm = ["whatsapp", "facebook", "messenger"]
    internal_comm = ["wechat", "企业微信", "dingtalk", "钉钉", "telegram", "signal", "discord", "slack", "qq"]
    browser = ["chrome", "safari", "edge", "firefox", "chromium", "opera", "brave"]
    office = ["notion", "office", "word", "excel", "powerpoint", "wps", "xmind", "figma", "vscode", "pycharm", "idea", "datagrip", "postman", "jira", "confluence", "teambition"]
    ent = ["music", "spotify", "qq音乐", "汽水音乐", "netease", "网易云", "bilibili", "douyin", "抖音", "youtube", "twitch", "steam"]
    risky = ["vpn", "tor", "proxy", "bitcoin", "eth", "usdt", "赌场", "博彩", "bet", "porn", "成人", "外挂", "cheat"]

    def hit(keys: list[str]) -> bool:
        return any(k.lower() in s for k in keys)

    if hit(risky):
        return "风险软件"
    if hit(customer_comm):
        return "客户沟通"
    if hit(internal_comm):
        return "内部沟通"
    if hit(browser):
        return "浏览器"
    if hit(ent):
        return "娱乐软件"
    if hit(office) or ("chatgpt" in s) or ("deepseek" in s) or ("claude" in s):
        return "办公软件"
    return "其他"
