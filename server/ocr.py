from __future__ import annotations

import re
from pathlib import Path


def _clean_text(s: str) -> str:
    t = (s or "").replace("\r", " ").replace("\n", " ")
    t = re.sub(r"\s+", " ", t).strip()
    return t


def _is_chat_text(text: str) -> bool:
    t = (text or "").lower()
    keys = [
        "whatsapp",
        "telegram",
        "signal",
        "discord",
        "facebook",
        "messenger",
        "wechat",
        "微信",
        "客户",
        "回复",
        "发送",
    ]
    return any(k.lower() in t for k in keys)


def extract_customer_name_from_window(window_title: str) -> str:
    s = (window_title or "").strip()
    if not s:
        return ""
    parts = re.split(r"\s[-—–]\s", s)
    if len(parts) < 2:
        return ""
    cand = (parts[-1] or "").strip()
    if not cand:
        return ""
    lower = cand.lower()
    if lower in {"whatsapp", "telegram", "wechat", "signal", "discord", "facebook", "messenger"}:
        return ""
    if len(cand) > 30:
        return ""
    return cand


def extract_customer_name_from_text(text: str) -> str:
    raw = text or ""
    lines = [ln.strip() for ln in raw.splitlines() if ln.strip()]
    for ln in lines[:5]:
        m = re.search(r"([\u4e00-\u9fff]{2,4}(?:总|经理|先生|女士)?)", ln)
        if m:
            cand = (m.group(1) or "").strip()
            if 2 <= len(cand) <= 6:
                return cand
        for m2 in re.findall(r"\b[A-Z][a-z]{2,15}\b", ln):
            if m2.lower() in {"whatsapp", "telegram", "wechat", "signal", "discord", "facebook", "messenger"}:
                continue
            return m2
    return ""


def resolve_customer_name(window_title: str, ocr_text: str) -> str:
    cand = extract_customer_name_from_window(window_title)
    if cand:
        return cand
    return extract_customer_name_from_text(ocr_text)


def run_ocr(image_path: str) -> dict:
    try:
        import pytesseract
        from PIL import Image
    except Exception:
        return {"is_chat_app": False, "text": "", "raw_text": ""}

    p = Path(image_path)
    if not p.exists():
        return {"is_chat_app": False, "text": "", "raw_text": ""}

    try:
        img = Image.open(str(p))
    except Exception:
        return {"is_chat_app": False, "text": "", "raw_text": ""}

    text_raw = ""
    try:
        try:
            text_raw = pytesseract.image_to_string(img, lang="chi_sim+eng")
        except Exception:
            text_raw = pytesseract.image_to_string(img, lang="eng")
    except Exception:
        return {"is_chat_app": False, "text": "", "raw_text": ""}

    text = _clean_text(text_raw)
    return {"is_chat_app": bool(_is_chat_text(text)), "text": text, "raw_text": str(text_raw or "")}
