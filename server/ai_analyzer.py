from __future__ import annotations

from datetime import datetime, timedelta
import re

from server.workflow_config import WORKFLOW_STEPS
from server.database import get_recent_session_context


def analyze_text(text: str, customer_name: str = "") -> dict:
    t = (text or "").strip()
    tl = t.lower()

    def has_any(keys: list[str]) -> bool:
        return any(k.lower() in tl for k in keys)

    is_customer_chat = has_any(["价格", "price", "usdt", "支付", "转账", "怎么做", "how", "注册", "account", "投资", "profit"])

    workflow_progress: list[dict[str, object]] = []
    last_done_step = ""
    done_count = 0
    for step in WORKFLOW_STEPS:
        step_name = str(step.get("name") or "").strip()
        keys = step.get("keywords") or []
        keys_s = [str(x or "").strip() for x in keys if str(x or "").strip()]
        done = bool(step_name) and bool(keys_s) and any(k.lower() in tl for k in keys_s)
        workflow_progress.append({"step": step_name, "done": bool(done)})
        if done:
            last_done_step = step_name
            done_count += 1

    workflow_stage = last_done_step or (str(WORKFLOW_STEPS[0].get("name") or "").strip() if WORKFLOW_STEPS else "")
    missing_steps: list[str] = []
    for step in WORKFLOW_STEPS:
        if not bool(step.get("required")):
            continue
        name = str(step.get("name") or "").strip()
        if not name:
            continue
        is_done = any((p.get("step") == name and bool(p.get("done"))) for p in workflow_progress)
        if not is_done:
            missing_steps.append(name)

    workflow_score = done_count * 15
    if workflow_score > 100:
        workflow_score = 100

    generic_workflow_defs: list[tuple[int, str, list[str]]] = [
        (1, "初步接触", ["你好", "hello", "hi", "在吗", "who are you"]),
        (2, "建立兴趣", ["怎么做", "怎么操作", "如何开始", "what is this", "interested"]),
        (3, "产品介绍", ["产品", "项目", "平台", "strategy", "方案", "功能", "优势"]),
        (4, "收益沟通", ["收益", "利润", "回报", "income", "profit", "return"]),
        (5, "资金沟通", ["存款", "入金", "充值", "转账", "usdt", "payment", "deposit", "账户金额", "本金", "账户余额"]),
        (6, "成交推进", ["现在开始", "立刻做", "ready", "注册", "开户", "付款", "打款"]),
        (7, "售后跟进", ["提现", "到账", "售后", "follow up", "继续操作", "后续"]),
    ]
    generic_workflow_stage = "初步接触"
    generic_workflow_idx = 1
    for idx, name, keys in generic_workflow_defs:
        if has_any(keys) and idx >= generic_workflow_idx:
            generic_workflow_idx = idx
            generic_workflow_stage = name

    funding_list = [
        "收入",
        "存款",
        "公司收益",
        "收益",
        "利润",
        "回报",
        "USDT",
        "入金",
        "充值",
        "转账",
        "本金",
        "账户余额",
        "payment",
        "deposit",
        "income",
        "profit",
        "return",
    ]
    funding_keywords_set: set[str] = set()
    for k in funding_list:
        if k.lower() in tl:
            funding_keywords_set.add(k)
    funding_keywords = sorted(funding_keywords_set)

    intent_score = 0
    if has_any(["多少钱", "price", "usdt"]):
        intent_score += 30
    if has_any(["怎么做", "如何", "how"]):
        intent_score += 20
    if has_any(["现在", "立刻", "ready"]):
        intent_score += 30
    if has_any(["考虑", "later", "再看看"]):
        intent_score -= 20
    if intent_score < 0:
        intent_score = 0
    if intent_score > 100:
        intent_score = 100

    if intent_score < 30:
        deal_stage = "cold"
    elif intent_score <= 60:
        deal_stage = "interested"
    elif intent_score <= 80:
        deal_stage = "negotiation"
    else:
        deal_stage = "ready_to_pay"

    sales_quality_score = 0
    if len(t) > 50:
        sales_quality_score += 20
    if has_any(["你好", "hello"]):
        sales_quality_score += 20
    if has_any(["谢谢", "thanks"]):
        sales_quality_score += 20
    if has_any(["指导", "help", "explain"]):
        sales_quality_score += 20
    if sales_quality_score > 100:
        sales_quality_score = 100

    risk_tags: list[str] = []
    if has_any(["截图", "风险", "被骗", "安全吗"]):
        risk_tags.append("risk_concern")

    missing_points: list[str] = []
    product_keys = ["产品", "项目", "平台"]
    profit_keys = ["收益", "利润", "回报", "income", "profit", "return"]
    fund_keys = ["入金", "充值", "usdt", "转账", "payment", "deposit"]
    safety_keys = ["风险", "安全", "到账", "流程"]

    if generic_workflow_stage == "初步接触" and (not has_any(product_keys)):
        missing_points.append("缺少产品介绍")
    if generic_workflow_stage == "产品介绍" and (not has_any(profit_keys)):
        missing_points.append("缺少收益说明")
    if generic_workflow_stage == "收益沟通" and (not has_any(fund_keys)):
        missing_points.append("缺少资金引导")
    if (has_any(fund_keys) or funding_keywords) and (not has_any(safety_keys)):
        missing_points.append("缺少资金安全说明")
    if len(t) < 30:
        missing_points.append("沟通内容过短")

    advice_map = {
        "缺少产品介绍": "补充平台/产品功能与优势说明",
        "缺少收益说明": "补充收益逻辑与案例说明",
        "缺少资金引导": "适时引导客户了解入金/充值流程",
        "缺少资金安全说明": "补充资金安全、到账、操作流程说明",
        "沟通内容过短": "增加连续跟进与引导性提问",
    }
    improvement_advice: list[str] = []
    for mp in missing_points:
        adv = advice_map.get(mp)
        if adv and adv not in improvement_advice:
            improvement_advice.append(adv)

    next_action_suggestion = ""
    if "收益说明" in missing_steps:
        next_action_suggestion = "可以这样说：我们这个方案的收益逻辑是清晰可解释的，整体回报会根据资金规模与执行周期变化，我先把核心机制给你讲明白。"
    elif "资金引导" in missing_steps:
        next_action_suggestion = "你可以先用少量资金测试，比如先从100USDT开始走一遍入金流程，确认到账和操作没问题后再逐步增加。"
    elif "建立信任" in missing_steps:
        next_action_suggestion = "可以这样说：我们这边是正规团队在做这套方案，我先简单介绍公司背景与服务流程，让你放心再继续。"
    elif "产品介绍" in missing_steps:
        next_action_suggestion = "可以这样说：我先把平台/产品的核心功能、优势和操作方式讲清楚，你看明白后我们再聊收益和下一步。"
    elif "破冰" in missing_steps:
        next_action_suggestion = "可以这样说：你好，我是负责对接的顾问，现在方便聊两分钟吗？我先了解下你的目标和时间安排。"
    elif "成交推进" in missing_steps:
        next_action_suggestion = "可以这样说：如果你这边确认没问题，我们现在就可以开始注册开户，我一步步带你完成，避免你操作出错。"

    now_dt = datetime.now().astimezone()
    next_action = ""
    urgency_level = "low"
    follow_up_required = False
    follow_up_deadline = ""

    if intent_score >= 80 and workflow_score >= 70:
        next_action = "立即引导客户入金（建议100USDT测试）"
        urgency_level = "high"
        follow_up_required = True
        follow_up_deadline = (now_dt + timedelta(minutes=5)).isoformat(timespec="seconds")
    elif intent_score >= 60 and workflow_score < 50:
        next_action = "继续建立信任 + 补充收益说明"
        urgency_level = "medium"
    elif intent_score < 40:
        next_action = "降低投入，轻跟进"
        urgency_level = "low"

    if urgency_level == "high":
        urgency_value = 100
    elif urgency_level == "medium":
        urgency_value = 60
    else:
        urgency_value = 30

    current_stage = ""
    next_target = ""
    recommended_script = ""
    if has_any(["怎么充值", "怎么买", "usdt"]):
        current_stage = "成交阶段"
        next_target = "完成入金"
        recommended_script = "我现在带你一步一步完成充值，先准备好USDT，我教你操作。"
    elif has_any(["收益", "利润", "回报"]):
        current_stage = "收益说明阶段"
        next_target = "引导入金"
        recommended_script = "我们这个方案平均收益在X%左右，可以根据资金规模调整，建议你先用100USDT测试一轮。"
    elif has_any(["是什么", "怎么做"]):
        current_stage = "产品了解阶段"
        next_target = "建立信任"
        recommended_script = "我们这个是一个自动化策略系统，主要帮助用户稳定获取收益，操作也很简单，我可以一步一步带你。"

    priority_score_f = (float(intent_score) * 0.5) + (float(workflow_score) * 0.3) + (float(urgency_value) * 0.2)
    if urgency_level == "high":
        priority_score_f += 20.0
    if funding_keywords:
        priority_score_f += 15.0
    if current_stage == "成交阶段":
        priority_score_f += 15.0
    priority_score = int(round(priority_score_f))
    if priority_score < 0:
        priority_score = 0
    if priority_score > 100:
        priority_score = 100

    if priority_score >= 80:
        priority_level = "high"
    elif priority_score >= 60:
        priority_level = "medium"
    else:
        priority_level = "low"

    def _extract_first_amount(after_keys: list[str]) -> float:
        src = text or ""
        for k in after_keys:
            idx = src.find(k)
            if idx < 0:
                continue
            tail = src[idx : idx + 40]
            m = re.search(r"(\d+(?:\.\d+)?)", tail)
            if m:
                try:
                    return float(m.group(1))
                except Exception:
                    return 0.0
        return 0.0

    def _extract_max_amount() -> float:
        nums = re.findall(r"(\d+(?:\.\d+)?)", text or "")
        vals: list[float] = []
        for n in nums:
            try:
                vals.append(float(n))
            except Exception:
                continue
        return max(vals) if vals else 0.0

    deal_status = "跟进中"
    if has_any(["已入金", "转账完成", "充值成功", "到账"]):
        deal_status = "已成交"
    elif intent_score <= 0 and (not is_customer_chat):
        deal_status = "未成交"

    deposit_amount = 0.0
    if has_any(["准备入金", "先试", "测试一下", "先试100", "试100"]):
        deposit_amount = _extract_first_amount(["准备入金", "先试", "先试100", "试100", "测试一下"])

    if deposit_amount >= 500:
        deposit_amount_score = 100
    elif deposit_amount >= 100:
        deposit_amount_score = 60
    else:
        deposit_amount_score = 20

    customer_value_score = (0.6 * float(deposit_amount_score)) + (0.25 * float(intent_score)) + (0.15 * float(workflow_score))
    if deposit_amount >= 500:
        customer_value_level = "high"
    elif deposit_amount >= 100:
        customer_value_level = "medium"
    else:
        customer_value_level = "low"

    if customer_value_level == "high":
        customer_value_bonus = 25
    elif customer_value_level == "medium":
        customer_value_bonus = 10
    else:
        customer_value_bonus = 0

    priority_score = int(priority_score + customer_value_bonus)
    if priority_score > 100:
        priority_score = 100
    if priority_score >= 80:
        priority_level = "high"
    elif priority_score >= 60:
        priority_level = "medium"
    else:
        priority_level = "low"

    deal_amount = 0.0
    if deal_status == "已成交":
        deal_amount = _extract_max_amount()
        if deal_amount <= 0 and deposit_amount > 0:
            deal_amount = deposit_amount

    revenue_estimate = 0.0

    closing_keywords = ["准备入金", "怎么充值", "usdt", "账户", "入金", "转账"]
    closing_by_keywords = has_any(closing_keywords)
    closing_by_intent = intent_score >= 80
    closing_by_stage = workflow_stage == "成交推进"
    closing_signal = bool(closing_by_keywords or closing_by_intent or closing_by_stage)

    deal_probability = int(round((0.5 * float(intent_score)) + (0.3 * float(workflow_score)) + (0.2 * float(priority_score))))
    if deal_probability < 0:
        deal_probability = 0
    if deal_probability > 100:
        deal_probability = 100

    if deposit_amount > 100 and intent_score > 70:
        closing_urgency = "high"
    elif closing_signal and (intent_score >= 60 or workflow_score >= 60):
        closing_urgency = "medium"
    else:
        closing_urgency = "low"

    if closing_signal:
        closing_script = "我现在可以一步一步带你完成充值流程，先准备好USDT，我这边帮你确认地址，你先小额测试100U，确认到账后再加大。"
    else:
        closing_script = ""

    return {
        "customer_name": str(customer_name or "").strip(),
        "is_customer_chat": bool(is_customer_chat),
        "intent_score": int(intent_score),
        "deal_stage": str(deal_stage),
        "sales_quality_score": int(sales_quality_score),
        "risk_tags": list(risk_tags),
        "workflow_stage": str(workflow_stage),
        "missing_points": list(missing_points),
        "funding_keywords": list(funding_keywords),
        "improvement_advice": list(improvement_advice),
        "workflow_progress": list(workflow_progress),
        "missing_steps": list(missing_steps),
        "workflow_score": int(workflow_score),
        "next_action_suggestion": str(next_action_suggestion),
        "priority_score": int(priority_score),
        "priority_level": str(priority_level),
        "next_action": str(next_action),
        "urgency_level": str(urgency_level),
        "follow_up_required": bool(follow_up_required),
        "follow_up_deadline": str(follow_up_deadline),
        "current_stage": str(current_stage),
        "next_target": str(next_target),
        "recommended_script": str(recommended_script),
        "deal_status": str(deal_status),
        "deal_amount": float(deal_amount),
        "deposit_amount": float(deposit_amount),
        "revenue_estimate": float(revenue_estimate),
        "customer_value_level": str(customer_value_level),
        "deal_probability": int(deal_probability),
        "closing_signal": bool(closing_signal),
        "closing_urgency": str(closing_urgency),
        "closing_script": str(closing_script),
    }


def evaluate_action_execution(next_action: str, followup_text: str) -> tuple[bool, int]:
    action = (next_action or "").strip()
    text = (followup_text or "").strip()
    tl = text.lower()

    if not action:
        return False, 0

    if "入金" in action or "充值" in action or "USDT" in action:
        keys = ["入金", "充值", "usdt", "转账", "钱包"]
        ok = any(k.lower() in tl for k in keys)
        return (True, 85) if ok else (False, 0)

    return False, 0


def analyze_session(db_path: str, session_id: str, current_text: str, customer_name: str = "") -> dict:
    history = get_recent_session_context(db_path=db_path, session_id=session_id, limit=10)
    parts: list[str] = []
    if history:
        parts.append(history)
    ct = (current_text or "").strip()
    if ct:
        parts.append(ct)
    context = "\n".join(parts).strip()
    return analyze_text(context, customer_name=customer_name)
