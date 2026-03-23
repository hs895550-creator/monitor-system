from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor
from PySide6.QtWidgets import QGraphicsDropShadowEffect, QHBoxLayout, QLabel, QVBoxLayout, QWidget


class StatCard(QWidget):
    def __init__(self, title: str, value: str = "-", icon_text: str = "●"):
        super().__init__()
        self.setObjectName("StatCard")
        effect = QGraphicsDropShadowEffect(self)
        effect.setBlurRadius(18)
        effect.setOffset(0, 4)
        effect.setColor(QColor(0, 0, 0, 28))
        self.setGraphicsEffect(effect)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(14, 12, 14, 12)
        layout.setSpacing(6)

        header = QHBoxLayout()
        header.setSpacing(8)

        self.icon_label = QLabel(icon_text)
        self.icon_label.setObjectName("StatCardIcon")
        self.icon_label.setAlignment(Qt.AlignLeft | Qt.AlignVCenter)

        self.title_label = QLabel(title)
        self.title_label.setObjectName("StatCardTitle")
        self.title_label.setAlignment(Qt.AlignLeft | Qt.AlignVCenter)

        self.value_label = QLabel(value)
        self.value_label.setObjectName("StatCardValue")
        self.value_label.setAlignment(Qt.AlignLeft | Qt.AlignVCenter)

        header.addWidget(self.icon_label, 0)
        header.addWidget(self.title_label, 1)
        layout.addLayout(header)
        layout.addWidget(self.value_label)

    def set_value(self, v: str) -> None:
        self.value_label.setText(v)
