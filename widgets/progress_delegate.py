from __future__ import annotations

from PySide6.QtCore import Qt, QRect
from PySide6.QtGui import QColor, QPainter
from PySide6.QtWidgets import QStyledItemDelegate


class ProgressBarDelegate(QStyledItemDelegate):
    def __init__(self, max_value: float = 1.0, bar_color: QColor | None = None):
        super().__init__()
        self.max_value = float(max_value) if max_value and float(max_value) > 0 else 1.0
        self.bar_color = bar_color or QColor(37, 99, 235, 60)

    def set_max(self, v: float) -> None:
        self.max_value = float(v) if v and float(v) > 0 else 1.0

    def paint(self, painter: QPainter, option, index):
        painter.save()
        try:
            super().paint(painter, option, index)
        finally:
            painter.restore()

        try:
            raw = index.data(Qt.UserRole)
            value = float(raw) if raw is not None else 0.0
        except Exception:
            value = 0.0

        ratio = 0.0 if self.max_value <= 0 else max(0.0, min(1.0, value / self.max_value))
        if ratio <= 0:
            return

        r = QRect(option.rect)
        pad_x = 8
        pad_y = 6
        bar_h = max(6, int(r.height() * 0.22))
        bar_y = r.bottom() - pad_y - bar_h
        bar_w = max(0, int((r.width() - pad_x * 2) * ratio))
        bar_rect = QRect(r.left() + pad_x, bar_y, bar_w, bar_h)

        painter.save()
        painter.setRenderHint(QPainter.Antialiasing, True)
        painter.setPen(Qt.NoPen)
        painter.setBrush(self.bar_color)
        painter.drawRoundedRect(bar_rect, bar_h / 2, bar_h / 2)
        painter.restore()

