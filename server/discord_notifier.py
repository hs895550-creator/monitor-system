import os
from datetime import datetime, timedelta, timezone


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
        return dt_bj.strftime("%Y-%m-%d %H:%M")
    except Exception:
        tz = timezone(timedelta(hours=8))
        dt_bj = dt.astimezone(tz)
        return dt_bj.strftime("%Y-%m-%d %H:%M")


def format_deal_stage_cn(deal_stage: str) -> str:
    s = (deal_stage or "").strip()
    mapping = {
        "cold": "冷客户",
        "interested": "感兴趣",
        "negotiation": "洽谈中",
        "ready_to_pay": "准备付款",
    }
    return mapping.get(s, "未知")


def format_risk_tags_cn(risk_tags: list[str] | str | None) -> str:
    if risk_tags is None:
        return "无明显风险"
    tags: list[str] = []
    if isinstance(risk_tags, str):
        s = risk_tags.strip()
        if not s:
            return "无明显风险"
        tags = [x.strip() for x in s.split(",") if x.strip()]
    else:
        tags = [str(x or "").strip() for x in risk_tags if str(x or "").strip()]
    if not tags:
        return "无明显风险"
    if any(t == "risk_concern" for t in tags):
        return "存在顾虑（需重点跟进）"
    return "存在顾虑（需重点跟进）"


def _send_discord_message(content: str) -> bool:
    webhook_url = os.environ.get("DISCORD_WEBHOOK_URL", "").strip()
    if not webhook_url:
        return False
    try:
        import requests
    except Exception:
        return False
    try:
        resp = requests.post(webhook_url, json={"content": content}, timeout=5)
        return bool(resp.ok)
    except Exception:
        return False


def send_discord_alert(
    employee_id: str,
    employee_name: str,
    leader_id: str,
    leader_name: str,
    device_id: str,
    device_alias: str,
    alert_type: str,
    message: str,
    created_at: str,
) -> None:
    employee_name_s = (employee_name or "").strip()
    leader_name_s = (leader_name or "").strip()
    device_alias_s = (device_alias or "").strip()

    employee_display = employee_name_s if employee_name_s else employee_id
    leader_display = leader_name_s if leader_name_s else leader_id
    device_display = device_alias_s if device_alias_s else (device_id or "")

    created_at_bj = _format_time_bj(created_at)
    content = "\n".join(
        [
            "🚨【员工告警】",
            f"员工：{employee_id}（{employee_name_s or '未知'}）",
            f"组长：{leader_id}（{leader_name_s or '未知'}）",
            f"设备：{device_id}（{device_alias_s or '无'}）",
            f"内容：{message}",
            f"上报时间：{created_at_bj}",
        ]
    )
    _send_discord_message(content)


def send_high_intent_alert(
    employee_id: str,
    employee_name: str,
    leader_id: str,
    leader_name: str,
    device_id: str,
    device_alias: str,
    intent_score: int,
    deal_stage: str,
    risk_tags: list[str] | str | None,
    customer_name: str = "",
    session_id: str = "",
    workflow_stage: str = "",
    funding_keywords: list[str] | str | None = None,
    missing_points: list[str] | str | None = None,
    priority_score: int = 0,
    priority_level: str = "",
    current_stage: str = "",
    next_target: str = "",
    recommended_script: str = "",
    created_at: str = "",
) -> bool:
    employee_id_s = (employee_id or "").strip()
    employee_name_s = (employee_name or "").strip() or "未知"
    leader_id_s = (leader_id or "").strip()
    leader_name_s = (leader_name or "").strip() or "未知"
    device_id_s = (device_id or "").strip()
    device_alias_s = (device_alias or "").strip() or "无"
    customer_name_s = (customer_name or "").strip() or "未识别"
    session_id_s = (session_id or "").strip() or "未生成"
    deal_stage_cn = format_deal_stage_cn(deal_stage)
    risk_cn = format_risk_tags_cn(risk_tags)
    created_at_bj = _format_time_bj(created_at)
    workflow_stage_s = (workflow_stage or "").strip()

    pr_score = int(priority_score or 0)
    pr_level = (priority_level or "").strip().lower()
    if pr_level == "high":
        pr_cn = f"🔥高优先级（{pr_score}分）"
    elif pr_level == "medium":
        pr_cn = f"⚠️中优先级（{pr_score}分）"
    else:
        pr_cn = f"💤低优先级（{pr_score}分）"

    funding_cn = "未提到资金关键词"
    if isinstance(funding_keywords, str):
        s = funding_keywords.strip()
        if s:
            funding_cn = s
    elif funding_keywords:
        kws = [str(x or "").strip() for x in funding_keywords if str(x or "").strip()]
        if kws:
            funding_cn = "、".join(sorted(set(kws)))

    missing_cn = "当前沟通较完整"
    if isinstance(missing_points, str):
        s = missing_points.strip()
        if s:
            missing_cn = s
    elif missing_points:
        mps = [str(x or "").strip() for x in missing_points if str(x or "").strip()]
        if mps:
            missing_cn = "、".join(mps)

    current_stage_s = (current_stage or "").strip()
    next_target_s = (next_target or "").strip()
    recommended_script_s = (recommended_script or "").strip()
    content = "\n".join(
        [
            "🔥【高优先客户提醒】",
            "📌 置顶提醒：请优先处理该客户",
            f"客户优先级：{pr_cn}",
            f"{pr_cn}",
            *(
                [
                    "🔥【必须优先处理】",
                    "👉 建议：立即跟进，不要超过5分钟",
                    "👉 建议：立即跟进，不要超过5分钟",
                ]
                if pr_level == "high"
                else []
            ),
            "",
            f"组长：{leader_id_s}（{leader_name_s}）",
            f"设备：{device_id_s}（{device_alias_s}）",
            f"客户名称：{customer_name_s}",
            f"客户会话ID：{session_id_s}",
            "",
            f"客户状态：{deal_stage_cn}",
            f"意向评分：{int(intent_score or 0)}分",
            "",
            f"推进阶段：{workflow_stage_s or '未知'}",
            f"资金关键词：{funding_cn}",
            f"沟通缺口：{missing_cn}",
            *(
                [
                    "",
                    f"客户阶段：{current_stage_s}",
                    f"下一目标：{next_target_s}",
                    f"建议话术：{recommended_script_s}",
                ]
                if (current_stage_s or next_target_s or recommended_script_s)
                else []
            ),
            "",
            f"风险情况：{risk_cn}",
            "",
            f"上报时间：{created_at_bj}",
        ]
    )
    return _send_discord_message(content)


def send_workflow_warning(
    employee_id: str,
    employee_name: str,
    device_id: str,
    device_alias: str,
    workflow_stage: str,
    missing_steps: list[str],
    next_action_suggestion: str,
    created_at: str,
    workflow_score: int = 0,
    leader_name: str = "",
) -> bool:
    employee_id_s = (employee_id or "").strip()
    employee_name_s = (employee_name or "").strip() or "未知"
    leader_name_s = (leader_name or "").strip() or "未知"
    device_id_s = (device_id or "").strip()
    device_alias_s = (device_alias or "").strip() or "无"
    stage_s = (workflow_stage or "").strip() or "未知"
    created_at_bj = _format_time_bj(created_at)

    ms = [str(x or "").strip() for x in (missing_steps or []) if str(x or "").strip()]
    divider = "━━━━━━━━━━━━━━━"
    score_int = int(workflow_score or 0)
    if score_int < 50:
        title = "🚨【严重违规｜立即处理】"
        risk_level = "高 🔥"
        deadline = "立即（5分钟内） ⏰"
    elif score_int < 70:
        title = "⚠️【流程异常｜尽快处理】"
        risk_level = "中 ⚠️"
        deadline = "10分钟内 ⏰"
    else:
        title = "ℹ️【流程提醒】"
        risk_level = "低 ℹ️"
        deadline = "30分钟内 ⏰"
    score_line = f"流程完成度：{score_int}%（未达标）"

    missing_block = ["❌ 缺失关键步骤："] + [f"- {x}" for x in ms] if ms else ["❌ 缺失关键步骤：无"]

    must_do = [
        "✅ 必须立即执行：",
        "",
        "1. 补充收益说明（必须提收益）",
        "2. 引导首次入金（建议100USDT）",
        "3. 推进成交阶段",
    ]

    next_s = (next_action_suggestion or "").strip()
    if not next_s:
        next_s = "建议：先补齐关键步骤，再用引导性提问推动客户进入下一环节。"

    content = "\n".join(
        [
            title,
            "",
            f"员工：{employee_id_s}（{employee_name_s}）",
            f"负责人：{leader_name_s}",
            f"设备：{device_id_s}（{device_alias_s}）",
            "",
            f"当前阶段：{stage_s}",
            score_line,
            f"风险等级：{risk_level}",
            f"处理时限：{deadline}",
            "",
            divider,
            "",
            *missing_block,
            "",
            divider,
            "",
            "⚠️ 风险提示：",
            "客户正在流失，未完成关键成交引导",
            "",
            divider,
            "",
            "🔥 后果提示：",
            "若未及时处理，可能导致客户流失或转化失败",
            "",
            divider,
            "",
            *must_do,
            "",
            divider,
            "",
            "💬 建议话术：",
            next_s,
            "",
            divider,
            "",
            f"⏰ 上报时间：{created_at_bj}",
        ]
    )
    return _send_discord_message(content)


def send_employee_daily_report(
    employee_id: str,
    employee_name: str,
    total_customers: int,
    high_value_customers: int,
    avg_intent_score: float,
    avg_workflow_score: float,
    conversion_score: float,
    level: str,
    created_at: str,
) -> bool:
    name_s = (employee_name or "").strip() or "未知"
    eid_s = (employee_id or "").strip()
    lvl = (level or "").strip().upper() or "C"
    if lvl == "S":
        lvl_cn = "S级🔥"
    elif lvl == "A":
        lvl_cn = "A级"
    elif lvl == "B":
        lvl_cn = "B级"
    else:
        lvl_cn = "C级"

    content = "\n".join(
        [
            "📊【员工表现日报】",
            "",
            f"员工：{eid_s}（{name_s}）",
            "",
            f"客户总数：{int(total_customers or 0)}",
            f"高价值客户：{int(high_value_customers or 0)}",
            f"平均意向分：{int(round(float(avg_intent_score or 0)))}",
            f"流程执行：{int(round(float(avg_workflow_score or 0)))}",
            "",
            f"综合评分：{int(round(float(conversion_score or 0)))}（{lvl_cn}）",
            "",
            f"上报时间：{_format_time_bj(created_at)}",
        ]
    )
    return _send_discord_message(content)


def send_employee_low_performance_alert(employee_id: str, employee_name: str, conversion_score: float, created_at: str) -> bool:
    name_s = (employee_name or "").strip() or "未知"
    eid_s = (employee_id or "").strip()
    content = "\n".join(
        [
            "⚠️【员工绩效异常】",
            "",
            f"员工：{eid_s}（{name_s}）",
            f"综合评分：{int(round(float(conversion_score or 0)))}",
            "",
            "该员工转化能力较低，请检查沟通质量",
            "",
            f"上报时间：{_format_time_bj(created_at)}",
        ]
    )
    return _send_discord_message(content)


def send_follow_up_timeout_alert(employee_id: str, customer_name: str, session_id: str, created_at: str) -> bool:
    eid_s = (employee_id or "").strip()
    cname_s = (customer_name or "").strip() or "未识别"
    sid_s = (session_id or "").strip() or "未生成"
    content = "\n".join(
        [
            "⚠️【客户跟进超时】",
            "",
            f"员工：{eid_s}",
            f"客户：{cname_s}",
            f"会话：{sid_s}",
            "",
            "超过5分钟未跟进高意向客户",
            "",
            "👉 立即处理！",
            "",
            f"上报时间：{_format_time_bj(created_at)}",
        ]
    )
    return _send_discord_message(content)


def send_force_follow_up_alert(employee_id: str, customer_name: str, session_id: str, next_action: str, created_at: str) -> bool:
    eid_s = (employee_id or "").strip()
    cname_s = (customer_name or "").strip() or "未识别"
    sid_s = (session_id or "").strip() or "未生成"
    action_s = (next_action or "").strip() or "请立即跟进客户并推进流程"
    content = "\n".join(
        [
            "🔥【必须立即处理客户】",
            "",
            f"员工：{eid_s}",
            f"客户：{cname_s}",
            f"会话：{sid_s}",
            "",
            "建议动作：",
            action_s,
            "",
            f"上报时间：{_format_time_bj(created_at)}",
        ]
    )
    return _send_discord_message(content)


def send_action_not_executed_alert(employee_id: str, customer_name: str, ai_suggestion: str, created_at: str) -> bool:
    eid_s = (employee_id or "").strip()
    cname_s = (customer_name or "").strip() or "未识别"
    sug_s = (ai_suggestion or "").strip() or "引导入金"
    content = "\n".join(
        [
            "❌【员工未执行AI建议】",
            "",
            f"员工：{eid_s}",
            f"客户：{cname_s}",
            "",
            "AI建议：",
            sug_s,
            "",
            "但员工未执行！",
            "",
            "👉 立即整改",
            "",
            f"上报时间：{_format_time_bj(created_at)}",
        ]
    )
    return _send_discord_message(content)


def send_daily_sales_report(
    total_customers: int,
    high_value_customers: int,
    conversion_rate: float,
    execution_rate: float,
    main_issues: list[str],
    improvement_suggestions: list[str],
    created_at: str = "",
    deal_customers: int = 0,
    total_revenue: float = 0,
    ranking: list[tuple[str, float]] | None = None,
) -> bool:
    issues = [str(x or "").strip() for x in (main_issues or []) if str(x or "").strip()]
    sugg = [str(x or "").strip() for x in (improvement_suggestions or []) if str(x or "").strip()]
    issues_s = "、".join(issues) if issues else "无"
    sugg_s = " + ".join(sugg) if sugg else "保持当前节奏"

    content = "\n".join(
        [
            "📊【每日销售报告】",
            "",
            f"客户数：{int(total_customers or 0)}",
            f"成交客户：{int(deal_customers or 0)}",
            f"成交金额：{float(total_revenue or 0):g} USDT",
            "",
            "⚠️ 主要问题：",
            issues_s,
            "",
            "👉 优化建议：",
            sugg_s,
            "",
            "员工排行榜：",
            *(
                [f"{i+1}. {n}：{float(v or 0):g} USDT" for i, (n, v) in enumerate((ranking or [])[:5])]
                if ranking
                else ["暂无数据"]
            ),
            "",
            f"上报时间：{_format_time_bj(created_at)}",
        ]
    )
    return _send_discord_message(content)


def send_deal_alert(
    employee_id: str,
    employee_name: str,
    customer_name: str,
    deal_amount: float,
    deposit_amount: float,
    today_total_revenue: float,
    created_at: str,
) -> bool:
    eid_s = (employee_id or "").strip()
    ename_s = (employee_name or "").strip() or "未知"
    cname_s = (customer_name or "").strip() or "未识别"
    da = float(deal_amount or 0)
    dp = float(deposit_amount or 0)
    tr = float(today_total_revenue or 0)
    content = "\n".join(
        [
            "💰【成交提醒】",
            "",
            f"员工：{eid_s}（{ename_s}）",
            f"客户：{cname_s}",
            f"成交金额：{da:g} USDT",
            f"首笔入金：{dp:g} USDT",
            "",
            f"🔥 今日累计收入：{tr:g} USDT",
            "",
            f"上报时间：{_format_time_bj(created_at)}",
        ]
    )
    return _send_discord_message(content)


def send_high_value_customer_alert(customer_name: str, deposit_amount: float, created_at: str) -> bool:
    cname_s = (customer_name or "").strip() or "未识别"
    dp = float(deposit_amount or 0)
    content = "\n".join(
        [
            "🔥【高价值客户】",
            "",
            f"客户：{cname_s}",
            f"入金：{dp:g} USDT",
            "",
            "👉 必须优先跟进",
            "",
            f"上报时间：{_format_time_bj(created_at)}",
        ]
    )
    return _send_discord_message(content)


def send_closing_signal_alert(customer_name: str, status: str, closing_script: str, created_at: str) -> bool:
    cname_s = (customer_name or "").strip() or "未识别"
    status_s = (status or "").strip() or "成交信号"
    script_s = (closing_script or "").strip() or "我现在可以一步一步带你完成充值流程，先准备好USDT，你先小额测试100U，确认到账后再加大。"
    content = "\n".join(
        [
            "🔥【成交信号触发】",
            "",
            f"客户：{cname_s}",
            f"状态：{status_s}",
            "",
            "👉 必须立即跟进！！！",
            "",
            "📌 建议话术：",
            script_s,
            "",
            f"上报时间：{_format_time_bj(created_at)}",
        ]
    )
    return _send_discord_message(content)


def send_closing_opportunity_loss_alert(employee_id: str, customer_name: str, created_at: str) -> bool:
    eid_s = (employee_id or "").strip()
    cname_s = (customer_name or "").strip() or "未识别"
    content = "\n".join(
        [
            "❌【成交机会流失风险】",
            "",
            f"员工：{eid_s}",
            f"客户：{cname_s}",
            "",
            "成交信号已触发，但员工5分钟内未跟进",
            "",
            "👉 立即整改",
            "",
            f"上报时间：{_format_time_bj(created_at)}",
        ]
    )
    return _send_discord_message(content)


def send_off_hours_customer_signal(created_at: str) -> bool:
    content = "\n".join(
        [
            "🌙【非工作时间客户行为】",
            "",
            "客户出现入金信号（已记录）",
            "将在上班后优先处理",
            "",
            f"上报时间：{_format_time_bj(created_at)}",
        ]
    )
    return _send_discord_message(content)


def send_today_employee_ranking(date_bj: str, ranking_rows: list[dict], created_at: str) -> bool:
    day = (date_bj or "").strip()
    header = f"📊【今日员工排行榜】{(' ' + day) if day else ''}"
    lines: list[str] = [header, ""]
    medals = ["🥇", "🥈", "🥉"]
    for i, r in enumerate(ranking_rows[:10]):
        eid = str(r.get("employee_id") or "").strip()
        name = str(r.get("employee_name") or "").strip()
        conv = float(r.get("conversion_score") or 0)
        exe = float(r.get("execution_rate") or 0)
        hv = int(r.get("high_value_customers") or 0)
        prefix = medals[i] if i < len(medals) else f"第{i+1}名"
        lines.append(f"{prefix}：{eid}（{name or '未知'}）")
        lines.append(f"成交率：{int(round(conv))}%")
        lines.append(f"执行率：{int(round(exe))}%")
        lines.append(f"高价值客户：{hv}")
        lines.append("")
    if len(lines) > 0 and lines[-1] == "":
        lines = lines[:-1]
    lines += ["", f"上报时间：{_format_time_bj(created_at)}"]
    return _send_discord_message("\n".join(lines))


def send_manager_anomaly_alert(title: str, employee_id: str, employee_name: str, detail: str, created_at: str) -> bool:
    eid_s = (employee_id or "").strip()
    name_s = (employee_name or "").strip() or "未知"
    detail_s = (detail or "").strip()
    content = "\n".join(
        [
            title,
            "",
            f"员工：{eid_s}（{name_s}）",
            "",
            detail_s,
            "",
            f"上报时间：{_format_time_bj(created_at)}",
        ]
    )
    return _send_discord_message(content)


def send_elimination_suggestion_alert(employee_id: str, employee_name: str, created_at: str) -> bool:
    return send_manager_anomaly_alert(
        "⚠️【建议淘汰员工】",
        employee_id=employee_id,
        employee_name=employee_name,
        detail="连续2天执行率<40%或成交率<30%，建议重点复核并评估淘汰。",
        created_at=created_at,
    )
