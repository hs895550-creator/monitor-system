from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import QLabel, QPushButton, QHBoxLayout, QWidget


class TopBar(QWidget):
    refresh_clicked = Signal()

    def __init__(self, title: str):
        super().__init__()
        self.setObjectName("TopBar")
        layout = QHBoxLayout(self)
        layout.setContentsMargins(16, 12, 16, 12)
        layout.setSpacing(12)

        self.title_label = QLabel(title)
        self.title_label.setObjectName("TopBarTitle")

        self.spacer = QWidget()
        self.spacer.setSizePolicy(self.spacer.sizePolicy().horizontalPolicy(), self.spacer.sizePolicy().verticalPolicy())
        self.spacer.setMinimumWidth(1)

        self.time_label = QLabel("--")
        self.time_label.setObjectName("TopBarMeta")
        self.time_label.setAlignment(Qt.AlignRight | Qt.AlignVCenter)

        self.server_label = QLabel("服务端：-")
        self.server_label.setObjectName("TopBarMeta")
        self.server_label.setAlignment(Qt.AlignRight | Qt.AlignVCenter)

        self.updated_label = QLabel("数据更新时间：-")
        self.updated_label.setObjectName("TopBarMeta")
        self.updated_label.setAlignment(Qt.AlignRight | Qt.AlignVCenter)

        self.refresh_btn = QPushButton("刷新")
        self.refresh_btn.setObjectName("TopBarButton")
        self.refresh_btn.clicked.connect(self.refresh_clicked.emit)

        layout.addWidget(self.title_label, 1)
        layout.addWidget(self.time_label)
        layout.addWidget(self.server_label)
        layout.addWidget(self.updated_label)
        layout.addWidget(self.refresh_btn)

    def set_time_text(self, s: str) -> None:
        self.time_label.setText(s)

    def set_server_text(self, s: str, ok: bool) -> None:
        self.server_label.setText(s)
        self.server_label.setProperty("ok", bool(ok))
        self.server_label.style().unpolish(self.server_label)
        self.server_label.style().polish(self.server_label)

    def set_updated_text(self, s: str) -> None:
        self.updated_label.setText(s)
