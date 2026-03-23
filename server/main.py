import os
import asyncio
import uuid
import json
import sqlite3
from contextlib import asynccontextmanager
from datetime import datetime

from fastapi import FastAPI, File, Form, UploadFile
from fastapi.responses import RedirectResponse
from pydantic import BaseModel, Field

from server.database import cleanup_older_than, get_elimination_candidates, get_employee_name, get_overdue_closing_signals, get_overdue_followups, init_db, insert_activity_log, insert_analysis_result, insert_app_usage, is_work_time_now, record_employee_daily_stats, should_send_high_intent, start_pending_closing_followups, update_daily_summary, update_employee_stats
from server.ai_analyzer import analyze_session
from server.ai_analyzer import evaluate_action_execution
from server.discord_notifier import send_action_not_executed_alert, send_closing_opportunity_loss_alert, send_closing_signal_alert, send_daily_sales_report, send_deal_alert, send_elimination_suggestion_alert, send_employee_daily_report, send_employee_low_performance_alert, send_follow_up_timeout_alert, send_force_follow_up_alert, send_high_intent_alert, send_high_value_customer_alert, send_manager_anomaly_alert, send_off_hours_customer_signal, send_today_employee_ranking, send_workflow_warning
from server.ocr import resolve_customer_name, run_ocr


def _get_db_path() -> str:
    return os.environ.get("APP_USAGE_DB_PATH", "app_usage.sqlite")

def _get_screenshots_dir() -> str:
    return os.environ.get("SCREENSHOTS_DIR", "uploaded_screenshots")


class AppUsageIn(BaseModel):
    employee_id: str = Field(..., min_length=1)
    employee_name: str = Field("", min_length=0)
    device_id: str = Field("", min_length=0)
    role: str = Field("member", min_length=1)
    leader_id: str = Field("", min_length=0)
    leader_name: str = Field("", min_length=0)
    app_name: str = Field(..., min_length=1)
    window_title: str = Field(..., min_length=0)
    start_time: str = Field(..., min_length=1)
    end_time: str = Field(..., min_length=1)
    duration_seconds: int
    idle_seconds: int = 0
    current_status: str = Field("", min_length=0)


DB_PATH = _get_db_path()
SCREENSHOTS_DIR = _get_screenshots_dir()
_kpi_daily_sent: dict[str, str] = {}
_sales_daily_sent: str = ""
_follow_up_timeout_sent: dict[str, str] = {}
_action_not_executed_sent: dict[str, str] = {}
_employee_priority_sent: dict[str, str] = {}
_closing_loss_sent: dict[str, str] = {}
_manager_daily_sent: str = ""

@asynccontextmanager
async def _lifespan(_app: FastAPI):
    print("DISCORD_WEBHOOK_URL_set =", bool(os.environ.get("DISCORD_WEBHOOK_URL")))
    init_db(DB_PATH)
    os.makedirs(SCREENSHOTS_DIR, exist_ok=True)

    def _ensure_columns(table: str, columns: dict[str, str]) -> None:
        with sqlite3.connect(DB_PATH) as conn:
            rows = conn.execute(f"PRAGMA table_info({table})").fetchall()
            existing = {r[1] for r in rows}
            for col, col_def in columns.items():
                if col in existing:
                    continue
                conn.execute(f"ALTER TABLE {table} ADD COLUMN {col} {col_def}")

    _ensure_columns(
        "analysis_results",
        {
            "action_verified": "INTEGER NOT NULL DEFAULT 0",
            "action_match_score": "INTEGER NOT NULL DEFAULT 0",
        },
    )
    _ensure_columns(
        "employee_stats",
        {
            "action_execution_rate": "REAL NOT NULL DEFAULT 0",
        },
    )

    async def _cleanup_loop():
        while True:
            try:
                res = cleanup_older_than(DB_PATH, keep_days=7, screenshots_dir=SCREENSHOTS_DIR)
                print("cleanup_7d", res)
            except Exception as e:
                print("cleanup_7d_error", str(e))
            await asyncio.sleep(3600)

    task = asyncio.create_task(_cleanup_loop())
    async def _kpi_loop():
        global _sales_daily_sent
        global _manager_daily_sent
        while True:
            try:
                stats = update_employee_stats(DB_PATH)
                try:
                    from zoneinfo import ZoneInfo

                    tz_bj = ZoneInfo("Asia/Shanghai")
                except Exception:
                    from datetime import timezone, timedelta

                    tz_bj = timezone(timedelta(hours=8))
                now_bj = datetime.now().astimezone().astimezone(tz_bj)
                today_bj = now_bj.strftime("%Y-%m-%d")
                if now_bj.hour == 0:
                    if _manager_daily_sent != today_bj:
                        ranking_rows: list[dict] = []
                        for s in sorted(stats, key=lambda x: (float(x.get("conversion_score") or 0), float(x.get("execution_rate") or 0)), reverse=True)[:10]:
                            ranking_rows.append(
                                {
                                    "employee_id": str(s.get("employee_id") or ""),
                                    "employee_name": get_employee_name(DB_PATH, str(s.get("employee_id") or "")) or "",
                                    "conversion_score": float(s.get("conversion_score") or 0),
                                    "execution_rate": float(s.get("execution_rate") or 0),
                                    "high_value_customers": int(s.get("high_value_customers") or 0),
                                }
                            )
                        ok_rank = send_today_employee_ranking(
                            date_bj=today_bj,
                            ranking_rows=ranking_rows,
                            created_at=datetime.now().astimezone().isoformat(timespec="seconds"),
                        )
                        if ok_rank:
                            _manager_daily_sent = today_bj

                        record_employee_daily_stats(DB_PATH, today_bj, stats)
                        for eid in get_elimination_candidates(DB_PATH, today_bj):
                            send_elimination_suggestion_alert(
                                employee_id=eid,
                                employee_name=get_employee_name(DB_PATH, eid) or "",
                                created_at=datetime.now().astimezone().isoformat(timespec="seconds"),
                            )

                        for s in stats:
                            eid = str(s.get("employee_id") or "")
                            if not eid:
                                continue
                            name = get_employee_name(DB_PATH, eid) or ""
                            exe = float(s.get("execution_rate") or 0)
                            closing_total = int(s.get("closing_total_sessions") or 0)
                            closing_success = int(s.get("closing_success_sessions") or 0)
                            hv = int(s.get("high_value_customers") or 0)
                            suggested = int(s.get("suggested_cnt") or 0)
                            executed = int(s.get("executed_cnt") or 0)
                            if exe < 50 and suggested >= 3:
                                send_manager_anomaly_alert(
                                    "❌【员工未执行AI】",
                                    employee_id=eid,
                                    employee_name=name,
                                    detail=f"执行率过低：{int(round(exe))}%（{executed}/{suggested}）",
                                    created_at=datetime.now().astimezone().isoformat(timespec="seconds"),
                                )
                            if closing_total > 0 and closing_success == 0:
                                send_manager_anomaly_alert(
                                    "❌【成交能力弱】",
                                    employee_id=eid,
                                    employee_name=name,
                                    detail=f"成交信号触发：{closing_total} 次，但未产生成交",
                                    created_at=datetime.now().astimezone().isoformat(timespec="seconds"),
                                )
                            if hv > 0 and suggested > 0 and executed == 0:
                                send_manager_anomaly_alert(
                                    "❌【浪费资源】",
                                    employee_id=eid,
                                    employee_name=name,
                                    detail="存在高价值客户，但跟进执行为0，请立即复核。",
                                    created_at=datetime.now().astimezone().isoformat(timespec="seconds"),
                                )

                    if _sales_daily_sent != today_bj:
                        ds = update_daily_summary(DB_PATH, date_bj=today_bj)
                        ranking: list[tuple[str, float]] = []
                        try:
                            with sqlite3.connect(DB_PATH) as conn:
                                rows = conn.execute(
                                    """
                                    SELECT employee_id, COALESCE(SUM(deal_amount), 0) AS total
                                    FROM analysis_results
                                    WHERE substr(timestamp, 1, 10) = ? AND deal_status = '已成交'
                                    GROUP BY employee_id
                                    ORDER BY total DESC
                                    LIMIT 5
                                    """,
                                    (today_bj,),
                                ).fetchall()
                            for eid, total in rows:
                                name = get_employee_name(DB_PATH, str(eid or "")) or str(eid or "")
                                ranking.append((name, float(total or 0)))
                        except Exception:
                            ranking = []
                        ok_ds = send_daily_sales_report(
                            total_customers=int(ds.get("total_customers") or 0),
                            high_value_customers=int(ds.get("high_value_customers") or 0),
                            conversion_rate=float(ds.get("conversion_rate") or 0),
                            execution_rate=float(ds.get("execution_rate") or 0),
                            main_issues=list(ds.get("main_issues") or []),
                            improvement_suggestions=list(ds.get("improvement_suggestions") or []),
                            deal_customers=int(ds.get("deal_customers") or 0),
                            total_revenue=float(ds.get("total_revenue") or 0),
                            ranking=ranking,
                            created_at=datetime.now().astimezone().isoformat(timespec="seconds"),
                        )
                        if ok_ds:
                            _sales_daily_sent = today_bj
                    for s in stats:
                        employee_id = str(s.get("employee_id") or "")
                        if not employee_id:
                            continue
                        if _kpi_daily_sent.get(employee_id) == today_bj:
                            continue
                        employee_name = get_employee_name(DB_PATH, employee_id) or ""
                        ok = send_employee_daily_report(
                            employee_id=employee_id,
                            employee_name=employee_name,
                            total_customers=int(s.get("total_customers") or 0),
                            high_value_customers=int(s.get("high_value_customers") or 0),
                            avg_intent_score=float(s.get("avg_intent_score") or 0),
                            avg_workflow_score=float(s.get("avg_workflow_score") or 0),
                            conversion_score=float(s.get("conversion_score") or 0),
                            level=str(s.get("level") or ""),
                            created_at=datetime.now().astimezone().isoformat(timespec="seconds"),
                        )
                        if ok:
                            _kpi_daily_sent[employee_id] = today_bj
                        if float(s.get("conversion_score") or 0) < 40:
                            send_employee_low_performance_alert(
                                employee_id=employee_id,
                                employee_name=employee_name,
                                conversion_score=float(s.get("conversion_score") or 0),
                                created_at=datetime.now().astimezone().isoformat(timespec="seconds"),
                            )
            except Exception as e:
                print("kpi_loop_error", str(e))
            await asyncio.sleep(3600)

    task2 = asyncio.create_task(_kpi_loop())
    async def _followup_loop():
        while True:
            try:
                if not is_work_time_now():
                    await asyncio.sleep(60)
                    continue
                rows = get_overdue_followups(DB_PATH)
                now_ts = datetime.now().astimezone().isoformat(timespec="seconds")
                for r in rows:
                    sid = str(r.get("session_id") or "")
                    if not sid:
                        continue
                    last_deadline = str(r.get("follow_up_deadline") or "")
                    if _follow_up_timeout_sent.get(sid) == last_deadline:
                        continue
                    ok = send_follow_up_timeout_alert(
                        employee_id=str(r.get("employee_id") or ""),
                        customer_name=str(r.get("customer_name") or ""),
                        session_id=sid,
                        created_at=now_ts,
                    )
                    if ok:
                        _follow_up_timeout_sent[sid] = last_deadline
            except Exception as e:
                print("followup_loop_error", str(e))
            await asyncio.sleep(60)

    task3 = asyncio.create_task(_followup_loop())

    async def _closing_loop():
        while True:
            try:
                if not is_work_time_now():
                    await asyncio.sleep(60)
                    continue
                now_ts = datetime.now().astimezone().isoformat(timespec="seconds")
                started = start_pending_closing_followups(DB_PATH, now_ts=now_ts)
                for s in started:
                    send_closing_signal_alert(
                        customer_name=str(s.get("customer_name") or ""),
                        status="上班后优先处理",
                        closing_script=str(s.get("closing_script") or ""),
                        created_at=now_ts,
                    )
                rows = get_overdue_closing_signals(DB_PATH, within_seconds=300)
                for r in rows:
                    sid = str(r.get("session_id") or "")
                    rid = str(r.get("id") or "")
                    if not sid or not rid:
                        continue
                    key = f"{sid}:{rid}"
                    if _closing_loss_sent.get(key) == "1":
                        continue
                    ok = send_closing_opportunity_loss_alert(
                        employee_id=str(r.get("employee_id") or ""),
                        customer_name=str(r.get("customer_name") or ""),
                        created_at=now_ts,
                    )
                    if ok:
                        _closing_loss_sent[key] = "1"
            except Exception as e:
                print("closing_loop_error", str(e))
            await asyncio.sleep(60)

    task5 = asyncio.create_task(_closing_loop())

    async def _execution_loop():
        while True:
            try:
                work_time = is_work_time_now()
                now_dt = datetime.now().astimezone()
                with sqlite3.connect(DB_PATH) as conn:
                    conn.row_factory = sqlite3.Row
                    rows = conn.execute(
                        """
                        SELECT
                          id,
                          employee_id,
                          session_id,
                          customer_name,
                          timestamp,
                          next_action,
                          follow_up_required,
                          follow_up_deadline,
                          action_verified
                        FROM analysis_results
                        WHERE follow_up_required = 1 AND follow_up_deadline != ''
                        ORDER BY timestamp DESC, id DESC
                        LIMIT 200
                        """
                    ).fetchall()

                    for r in rows:
                        rid = int(r["id"])
                        sid = str(r["session_id"] or "").strip()
                        if not sid:
                            continue
                        deadline_dt = None
                        try:
                            deadline_dt = datetime.fromisoformat(str(r["follow_up_deadline"] or ""))
                            if deadline_dt.tzinfo is None:
                                deadline_dt = deadline_dt.replace(tzinfo=now_dt.tzinfo)
                        except Exception:
                            continue
                        if now_dt <= deadline_dt:
                            continue

                        analysis_dt = None
                        try:
                            analysis_dt = datetime.fromisoformat(str(r["timestamp"] or ""))
                            if analysis_dt.tzinfo is None:
                                analysis_dt = analysis_dt.replace(tzinfo=now_dt.tzinfo)
                        except Exception:
                            analysis_dt = None

                        follow_text_parts: list[str] = []
                        if analysis_dt is not None:
                            acts = conn.execute(
                                """
                                SELECT window_title
                                FROM activity_logs
                                WHERE session_id = ? AND datetime(end_time) > datetime(?)
                                ORDER BY end_time ASC, id ASC
                                LIMIT 50
                                """,
                                (sid, analysis_dt.isoformat(timespec="seconds")),
                            ).fetchall()
                            follow_text_parts = [str(x[0] or "") for x in acts if x and x[0]]
                        follow_text = "\n".join(follow_text_parts)

                        verified, match_score = evaluate_action_execution(str(r["next_action"] or ""), follow_text)
                        conn.execute(
                            "UPDATE analysis_results SET action_verified = ?, action_match_score = ? WHERE id = ?",
                            (1 if verified else 0, int(match_score or 0), rid),
                        )

                        if (not verified) and str(r["action_verified"] or "0") in {"0", "", "False", "false"}:
                            if not work_time:
                                continue
                            key = f"{sid}_{rid}"
                            if _action_not_executed_sent.get(key) != str(r["follow_up_deadline"] or ""):
                                ok = send_action_not_executed_alert(
                                    employee_id=str(r["employee_id"] or ""),
                                    customer_name=str(r["customer_name"] or ""),
                                    ai_suggestion=str(r["next_action"] or "引导入金"),
                                    created_at=now_dt.isoformat(timespec="seconds"),
                                )
                                if ok:
                                    _action_not_executed_sent[key] = str(r["follow_up_deadline"] or "")

                    rate_rows = conn.execute(
                        """
                        SELECT
                          employee_id,
                          SUM(CASE WHEN follow_up_required = 1 THEN 1 ELSE 0 END) AS suggested_cnt,
                          SUM(CASE WHEN follow_up_required = 1 AND action_verified = 1 THEN 1 ELSE 0 END) AS executed_cnt
                        FROM analysis_results
                        GROUP BY employee_id
                        """
                    ).fetchall()
                    for rr in rate_rows:
                        eid = str(rr["employee_id"] or "").strip()
                        if not eid:
                            continue
                        suggested = int(rr["suggested_cnt"] or 0)
                        executed = int(rr["executed_cnt"] or 0)
                        rate = (float(executed) / float(suggested)) if suggested > 0 else 0.0
                        if not work_time:
                            continue
                        conn.execute(
                            """
                            INSERT INTO employee_stats (employee_id, last_updated, action_execution_rate)
                            VALUES (?, ?, ?)
                            ON CONFLICT(employee_id) DO UPDATE SET
                              action_execution_rate=excluded.action_execution_rate,
                              last_updated=excluded.last_updated
                            """,
                            (eid, now_dt.isoformat(timespec="seconds"), rate),
                        )
            except Exception as e:
                print("execution_loop_error", str(e))
            await asyncio.sleep(60)

    task4 = asyncio.create_task(_execution_loop())
    yield
    task.cancel()
    task2.cancel()
    task3.cancel()
    task4.cancel()
    task5.cancel()


app = FastAPI(lifespan=_lifespan)

@app.get("/", include_in_schema=False)
def root():
    return RedirectResponse(url="/docs")

@app.get("/health", include_in_schema=False)
def health():
    return {"ok": True, "db_path": DB_PATH}


@app.post("/app_usage")
def post_app_usage(payload: AppUsageIn):
    insert_app_usage(
        db_path=DB_PATH,
        employee_id=payload.employee_id,
        employee_name=payload.employee_name,
        device_id=payload.device_id,
        role=payload.role,
        leader_id=payload.leader_id,
        leader_name=payload.leader_name,
        app_name=payload.app_name,
        window_title=payload.window_title,
        start_time=payload.start_time,
        end_time=payload.end_time,
        duration_seconds=payload.duration_seconds,
        idle_seconds=payload.idle_seconds,
        current_status=payload.current_status,
    )
    return {"ok": True}


@app.post("/ingest")
async def ingest(
    employee_id: str = Form(...),
    employee_name: str = Form(""),
    leader_id: str = Form(""),
    leader_name: str = Form(""),
    device_id: str = Form(""),
    app_name: str = Form(...),
    window_title: str = Form(""),
    start_time: str = Form(...),
    end_time: str = Form(...),
    duration_seconds: int = Form(...),
    idle_seconds: int = Form(0),
    current_status: str = Form(""),
    screenshot: UploadFile | None = File(None),
):
    screenshot_rel = ""
    out_path = ""
    ocr_result: dict[str, object] = {"is_chat_app": False, "text": "", "raw_text": ""}
    if screenshot is not None:
        ext = ".png"
        if (screenshot.content_type or "").lower().endswith("jpeg"):
            ext = ".jpg"
        day_dir = datetime.now().astimezone().strftime("%Y-%m-%d")
        os.makedirs(os.path.join(SCREENSHOTS_DIR, day_dir), exist_ok=True)
        safe_e = (employee_id or "").strip().replace("/", "_")
        safe_l = (leader_id or "").strip().replace("/", "_")
        safe_d = (device_id or "").strip().replace("/", "_")
        fname = f"{safe_e}_{safe_l}_{safe_d}_{uuid.uuid4().hex}{ext}"
        screenshot_rel = f"{day_dir}/{fname}"
        out_path = os.path.join(SCREENSHOTS_DIR, screenshot_rel)
        data = await screenshot.read()
        with open(out_path, "wb") as f:
            f.write(data)

    if screenshot_rel and out_path:
        try:
            ocr_result = run_ocr(out_path)
            print("OCR结果:", ocr_result)
        except Exception as e:
            print("OCR结果:", {"is_chat_app": False, "text": "", "raw_text": "", "error": str(e)})

    customer_name = resolve_customer_name(str(window_title or ""), str(ocr_result.get("raw_text") or ""))
    session_id = f"{str(employee_id or '').strip()}_{customer_name or 'unknown'}"

    insert_app_usage(
        db_path=DB_PATH,
        employee_id=employee_id,
        employee_name=employee_name,
        device_id=device_id,
        role="member",
        leader_id=leader_id,
        leader_name=leader_name,
        app_name=app_name,
        window_title=window_title,
        start_time=start_time,
        end_time=end_time,
        duration_seconds=duration_seconds,
        idle_seconds=idle_seconds,
        current_status=current_status,
        screenshot_path=screenshot_rel,
        customer_name=customer_name,
    )
    insert_activity_log(
        db_path=DB_PATH,
        employee_id=employee_id,
        employee_name=employee_name,
        device_id=device_id,
        role="member",
        leader_id=leader_id,
        leader_name=leader_name,
        app_name=app_name,
        window_title=window_title,
        start_time=start_time,
        end_time=end_time,
        duration_seconds=duration_seconds,
        idle_seconds=idle_seconds,
        current_status=current_status,
        screenshot_path=screenshot_rel,
        customer_name=customer_name,
        session_id=session_id,
    )

    if screenshot_rel and out_path:
        try:
            ai_result = analyze_session(
                db_path=DB_PATH,
                session_id=session_id,
                current_text=str(ocr_result.get("text") or ""),
                customer_name=customer_name,
            )
            print("AI分析:", ai_result)
            work_time = is_work_time_now()
            allow_send_high_intent = should_send_high_intent(DB_PATH, session_id=session_id, now_ts=end_time, within_seconds=300)
            insert_analysis_result(
                db_path=DB_PATH,
                employee_id=employee_id,
                timestamp=end_time,
                customer_name=customer_name,
                session_id=session_id,
                is_customer_chat=bool(ai_result.get("is_customer_chat")),
                intent_score=int(ai_result.get("intent_score") or 0),
                deal_stage=str(ai_result.get("deal_stage") or ""),
                sales_quality_score=int(ai_result.get("sales_quality_score") or 0),
                risk_tags=json.dumps(ai_result.get("risk_tags") or [], ensure_ascii=False),
                workflow_stage=str(ai_result.get("workflow_stage") or ""),
                missing_points=json.dumps(ai_result.get("missing_points") or [], ensure_ascii=False),
                funding_keywords=json.dumps(ai_result.get("funding_keywords") or [], ensure_ascii=False),
                improvement_advice=json.dumps(ai_result.get("improvement_advice") or [], ensure_ascii=False),
                workflow_progress=json.dumps(ai_result.get("workflow_progress") or [], ensure_ascii=False),
                missing_steps=json.dumps(ai_result.get("missing_steps") or [], ensure_ascii=False),
                workflow_score=int(ai_result.get("workflow_score") or 0),
                priority_score=int(ai_result.get("priority_score") or 0),
                priority_level=str(ai_result.get("priority_level") or ""),
                next_action=str(ai_result.get("next_action") or ""),
                urgency_level=str(ai_result.get("urgency_level") or ""),
                follow_up_required=bool(ai_result.get("follow_up_required")),
                follow_up_deadline=str(ai_result.get("follow_up_deadline") or ""),
                deal_status=str(ai_result.get("deal_status") or ""),
                deal_amount=float(ai_result.get("deal_amount") or 0),
                deposit_amount=float(ai_result.get("deposit_amount") or 0),
                revenue_estimate=float(ai_result.get("revenue_estimate") or 0),
                customer_value_level=str(ai_result.get("customer_value_level") or ""),
                deal_probability=int(ai_result.get("deal_probability") or 0),
                closing_signal=bool(ai_result.get("closing_signal")),
                closing_urgency=str(ai_result.get("closing_urgency") or ""),
                closing_script=str(ai_result.get("closing_script") or ""),
                pending_follow_up=bool(ai_result.get("closing_signal")) and (not work_time),
                pending_follow_up_start="",
            )
            print("AI已入库")
            print("AI流程阶段:", ai_result.get("workflow_stage"))
            print("资金关键词:", ai_result.get("funding_keywords"))
            print("缺少内容:", ai_result.get("missing_points"))
            try:
                if str(ai_result.get("deal_status") or "") == "已成交":
                    with sqlite3.connect(DB_PATH) as conn:
                        row = conn.execute(
                            """
                            SELECT COALESCE(SUM(deal_amount), 0)
                            FROM analysis_results
                            WHERE substr(timestamp, 1, 10) = substr(?, 1, 10)
                              AND deal_status = '已成交'
                            """,
                            (str(end_time or ""),),
                        ).fetchone()
                    today_total = float(row[0] or 0) if row else 0.0
                    send_deal_alert(
                        employee_id=employee_id,
                        employee_name=employee_name,
                        customer_name=customer_name,
                        deal_amount=float(ai_result.get("deal_amount") or 0),
                        deposit_amount=float(ai_result.get("deposit_amount") or 0),
                        today_total_revenue=today_total,
                        created_at=end_time,
                    )
                if str(ai_result.get("customer_value_level") or "") == "high":
                    send_high_value_customer_alert(
                        customer_name=customer_name,
                        deposit_amount=float(ai_result.get("deposit_amount") or 0),
                        created_at=end_time,
                    )
                if bool(ai_result.get("closing_signal")):
                    if work_time:
                        send_closing_signal_alert(
                            customer_name=customer_name,
                            status="即将入金",
                            closing_script=str(ai_result.get("closing_script") or ""),
                            created_at=end_time,
                        )
                    else:
                        send_off_hours_customer_signal(created_at=end_time)
                if str(ai_result.get("priority_level") or "") == "high":
                    if work_time:
                        send_force_follow_up_alert(
                            employee_id=employee_id,
                            customer_name=customer_name,
                            session_id=session_id,
                            next_action=str(ai_result.get("next_action") or ""),
                            created_at=end_time,
                        )
                missing_steps = ai_result.get("missing_steps") or []
                workflow_score = int(ai_result.get("workflow_score") or 0)
                if missing_steps and workflow_score < 80:
                    ok2 = send_workflow_warning(
                        employee_id=employee_id,
                        employee_name=employee_name,
                        device_id=device_id,
                        device_alias="",
                        workflow_stage=str(ai_result.get("workflow_stage") or ""),
                        missing_steps=list(missing_steps),
                        next_action_suggestion=str(ai_result.get("next_action_suggestion") or ""),
                        created_at=end_time,
                        workflow_score=workflow_score,
                        leader_name=str(leader_name or ""),
                    )
                    if ok2:
                        print("已发送流程异常提醒")
            except Exception as e:
                print("流程异常提醒发送失败:", str(e))
            try:
                priority_level = str(ai_result.get("priority_level") or "")
                priority_score = int(ai_result.get("priority_score") or 0)
                if priority_level != "high":
                    return {"ok": True, "screenshot_path": screenshot_rel}

                with sqlite3.connect(DB_PATH) as conn:
                    row = conn.execute(
                        """
                        SELECT MAX(priority_score)
                        FROM analysis_results
                        WHERE employee_id = ? AND priority_level = 'high'
                          AND datetime(timestamp) >= datetime(?, '-10 minutes')
                        """,
                        ((employee_id or "").strip(), (end_time or "").strip()),
                    ).fetchone()
                max_score = int(row[0] or 0) if row else 0
                if priority_score < max_score:
                    return {"ok": True, "screenshot_path": screenshot_rel}

                if not allow_send_high_intent:
                    print("高意向告警去重：5分钟内不重复发送")
                    return {"ok": True, "screenshot_path": screenshot_rel}

                if _employee_priority_sent.get(str(employee_id or "").strip()) == str(end_time or ""):
                    return {"ok": True, "screenshot_path": screenshot_rel}
                _employee_priority_sent[str(employee_id or "").strip()] = str(end_time or "")

                ok = send_high_intent_alert(
                    employee_id=employee_id,
                    employee_name=employee_name,
                    leader_id=leader_id,
                    leader_name=leader_name,
                    device_id=device_id,
                    device_alias="",
                    intent_score=int(ai_result.get("intent_score") or 0),
                    deal_stage=str(ai_result.get("deal_stage") or ""),
                    risk_tags=ai_result.get("risk_tags"),
                    workflow_stage=str(ai_result.get("workflow_stage") or ""),
                    funding_keywords=ai_result.get("funding_keywords"),
                    missing_points=ai_result.get("missing_points"),
                    created_at=end_time,
                    customer_name=customer_name,
                    session_id=session_id,
                    priority_score=priority_score,
                    priority_level=priority_level,
                    current_stage=str(ai_result.get("current_stage") or ""),
                    next_target=str(ai_result.get("next_target") or ""),
                    recommended_script=str(ai_result.get("recommended_script") or ""),
                )
                if ok:
                    print("已发送高优先客户提醒")
                else:
                    print("高优先客户提醒未发送")
            except Exception as e:
                print("高意向告警发送失败:", str(e))
        except Exception as e:
            print("OCR/AI处理失败:", str(e))
    return {"ok": True, "screenshot_path": screenshot_rel}


@app.post("/ocr")
def ocr_placeholder():
    return {"ok": False, "error": "not_implemented"}


@app.post("/ai")
def ai_placeholder():
    return {"ok": False, "error": "not_implemented"}


if __name__ == "__main__":
    import uvicorn

    port = int(os.environ.get("PORT", 8000))
    uvicorn.run(
        "server.main:app",
        host="0.0.0.0",
        port=port,
        reload=False,
    )
