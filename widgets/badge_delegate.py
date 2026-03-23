from __future__ import annotations

from PySide6.QtCore import Qt, QRect
from PySide6.QtGui import QColor, QPainter, QPen
from PySide6.QtWidgets import QStyledItemDelegate


class BadgeDelegate(QStyledItemDelegate):
    def __init__(self, mapping: dict[str, tuple[QColor, QColor]]):
        super().__init__()
        self.mapping = mapping

    def paint(self, painter: QPainter, option, index):
        text = str(index.data(Qt.DisplayRole) or "")
        colors = self.mapping.get(text)
        if not colors:
            super().paint(painter, option, index)
            return

        bg, fg = colors
        painter.save()
        painter.setRenderHint(QPainter.Antialiasing, True)

        r = QRect(option.rect)
        pad_x = 10
        pad_y = 8
        badge_h = max(18, r.height() - pad_y * 2)
        badge_w = r.width() - pad_x * 2
        badge_rect = QRect(r.left() + pad_x, r.top() + (r.height() - badge_h) // 2, badge_w, badge_h)

        painter.setPen(Qt.NoPen)
        painter.setBrush(bg)
        painter.drawRoundedRect(badge_rect, badge_h / 2, badge_h / 2)

        painter.setPen(QPen(fg))
        painter.drawText(badge_rect, Qt.AlignCenter, text)
        painter.restore()
