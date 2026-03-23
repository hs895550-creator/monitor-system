from __future__ import annotations

from pathlib import Path

from PySide6.QtGui import QIcon
from PySide6.QtWidgets import QApplication, QStyle


def _icons_dir() -> Path:
    return Path(__file__).resolve().parents[1] / "icons"


def get_app_icon(app_name: str) -> QIcon:
    name = (app_name or "").strip().lower()
    mapping = {
        "whatsapp": "whatsapp.svg",
        "wechat": "wechat.svg",
        "facebook": "facebook.svg",
        "telegram": "telegram.svg",
        "chrome": "chrome.svg",
        "discord": "discord.svg",
        "chatgpt": "chatgpt.svg",
        "signal": "signal.svg",
        "safari": "safari.svg",
        "finder": "finder.svg",
        "terminal": "terminal.svg",
    }
    icon_file = None
    for k, v in mapping.items():
        if k in name:
            icon_file = v
            break
    if icon_file:
        p = _icons_dir() / icon_file
        if p.exists():
            return QIcon(str(p))
    p2 = _icons_dir() / "default_app.svg"
    if p2.exists():
        return QIcon(str(p2))
    return QApplication.style().standardIcon(QStyle.SP_DesktopIcon)
