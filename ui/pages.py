from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Any

from PySide6.QtCore import Qt, QSignalBlocker, QSortFilterProxyModel
from PySide6.QtGui import QColor, QStandardItem, QStandardItemModel
from PySide6.QtWidgets import (
    QApplication,
    QComboBox,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QPushButton,
    QSplitter,
    QTableView,
    QVBoxLayout,
    QWidget,
    QPlainTextEdit,
    QStyle,
)

from server.database import is_in_work_period_bj
from services.db import Db
from services.utils import (
    format_alert_status,
    format_alert_type,
    classify_app_name,
    format_device_display,
    format_duration,
    format_time_bj,
    now_bj,
    parse_dt,
)
from widgets.stat_card import StatCard
from widgets.badge_delegate import BadgeDelegate
from widgets.progress_delegate import ProgressBarDelegate
from widgets.app_icon_provider import get_app_icon


def _make_panel(title: str) -> tuple[QWidget, QVBoxLayout, QLabel]:
    panel = QWidget()
    panel.setObjectName("Panel")
    from PySide6.QtGui import QColor
    from PySide6.QtWidgets import QGraphicsDropShadowEffect

    effect = QGraphicsDropShadowEffect(panel)
    effect.setBlurRadius(18)
    effect.setOffset(0, 4)
    effect.setColor(QColor(0, 0, 0, 22))
    panel.setGraphicsEffect(effect)
    layout = QVBoxLayout(panel)
    layout.setContentsMargins(18, 16, 18, 16)
    layout.setSpacing(12)
    title_label = QLabel(title)
    title_label.setObjectName("PanelTitle")
    layout.addWidget(title_label)
    return panel, layout, title_label


def _style_table(table: QTableView) -> None:
    table.setAlternatingRowColors(True)
    table.verticalHeader().setVisible(False)
    table.verticalHeader().setDefaultSectionSize(46)
    table.setShowGrid(False)
    table.setWordWrap(False)
    table.setTextElideMode(Qt.ElideRight)
    header = table.horizontalHeader()
    header.setMinimumHeight(44)
    header.setDefaultSectionSize(140)
    header.setStretchLastSection(True)
    from PySide6.QtWidgets import QHeaderView

    header.setSectionResizeMode(QHeaderView.Stretch)


class PageBase(QWidget):
    def __init__(self):
        super().__init__()
        self.setObjectName("Page")
        self._loading = False
        self._error_text = ""

    def set_loading(self, loading: bool) -> None:
        self._loading = bool(loading)

    def set_error(self, text: str) -> None:
        self._error_text = (text or "").strip()


@dataclass(frozen=True)
class LiveStatusRow:
    employee_id: str
    employee_name: str
    leader_id: str
    leader_name: str
    device_id: str
    current_status: str
    app_name: str
    window_title: str
    idle_seconds: int
    end_time: str


class OverviewPage(PageBase):
    def __init__(self):
        super().__init__()
        root = QVBoxLayout(self)
        root.setContentsMargins(22, 22, 22, 22)
        root.setSpacing(16)

        cards_row = QHBoxLayout()
        cards_row.setSpacing(16)
        self.card_online = StatCard("在线人数", icon_text="●")
        self.card_idle = StatCard("空闲人数", icon_text="◐")
        self.card_alerts = StatCard("今日告警数", icon_text="!")
        self.card_abnormal = StatCard("异常员工数", icon_text="▲")
        for c in [self.card_online, self.card_idle, self.card_alerts, self.card_abnormal]:
            c.setMinimumHeight(76)
            cards_row.addWidget(c, 1)
        root.addLayout(cards_row)

        mid = QSplitter()
        mid.setOrientation(Qt.Horizontal)
        root.addWidget(mid, 1)

        left_panel, left_layout, _ = _make_panel("员工在线状态")
        self.status_table = QTableView()
        self.status_model = QStandardItemModel(0, 7)
        self.status_model.setHorizontalHeaderLabels(["员工ID", "员工名", "组长ID", "设备ID", "状态", "最后活跃", "当前软件"])
        self.status_proxy = QSortFilterProxyModel(self)
        self.status_proxy.setSourceModel(self.status_model)
        self.status_proxy.setSortCaseSensitivity(Qt.CaseInsensitive)
        self.status_table.setModel(self.status_proxy)
        self.status_table.setSortingEnabled(True)
        self.status_table.setSelectionBehavior(QTableView.SelectRows)
        self.status_table.setEditTriggers(QTableView.NoEditTriggers)
        self.status_table.horizontalHeader().setStretchLastSection(True)
        _style_table(self.status_table)
        left_layout.addWidget(self.status_table, 1)
        self.status_hint = QLabel("加载中…")
        self.status_hint.setObjectName("Hint")
        left_layout.addWidget(self.status_hint)
        mid.addWidget(left_panel)

        right_panel, right_layout, _ = _make_panel("今日风险排行（前10）")
        self.risk_table = QTableView()
        self.risk_model = QStandardItemModel(0, 6)
        self.risk_model.setHorizontalHeaderLabels(["排名", "员工ID", "组长ID", "设备ID", "风险分", "空闲次数"])
        self.risk_table.setModel(self.risk_model)
        self.risk_table.setSelectionBehavior(QTableView.SelectRows)
        self.risk_table.setEditTriggers(QTableView.NoEditTriggers)
        self.risk_table.horizontalHeader().setStretchLastSection(True)
        _style_table(self.risk_table)
        right_layout.addWidget(self.risk_table, 1)
        self.risk_hint = QLabel("加载中…")
        self.risk_hint.setObjectName("Hint")
        right_layout.addWidget(self.risk_hint)
        mid.addWidget(right_panel)
        mid.setStretchFactor(0, 3)
        mid.setStretchFactor(1, 2)

        bottom_panel, bottom_layout, _ = _make_panel("最近告警（仅显示工作时段/今日）")
        self.alerts_table = QTableView()
        self.alerts_model = QStandardItemModel(0, 7)
        self.alerts_model.setHorizontalHeaderLabels(["类型", "状态", "员工ID", "组长ID", "设备ID", "时间", "说明"])
        self.alerts_table.setModel(self.alerts_model)
        self.alerts_table.setSelectionBehavior(QTableView.SelectRows)
        self.alerts_table.setEditTriggers(QTableView.NoEditTriggers)
        self.alerts_table.horizontalHeader().setStretchLastSection(True)
        _style_table(self.alerts_table)
        bottom_layout.addWidget(self.alerts_table, 1)
        self.alerts_hint = QLabel("加载中…")
        self.alerts_hint.setObjectName("Hint")
        bottom_layout.addWidget(self.alerts_hint)
        root.addWidget(bottom_panel, 1)

        sw_split = QSplitter()
        sw_split.setOrientation(Qt.Horizontal)
        root.addWidget(sw_split, 1)

        sw_rank_panel, sw_rank_layout, _ = _make_panel("软件使用排行（前10）")
        self.sw_rank_table = QTableView()
        self.sw_rank_model = QStandardItemModel(0, 4)
        self.sw_rank_model.setHorizontalHeaderLabels(["软件名称", "软件分类", "总使用时长", "使用员工数"])
        self.sw_rank_table.setModel(self.sw_rank_model)
        self.sw_rank_table.setSelectionBehavior(QTableView.SelectRows)
        self.sw_rank_table.setEditTriggers(QTableView.NoEditTriggers)
        self.sw_rank_table.horizontalHeader().setStretchLastSection(True)
        _style_table(self.sw_rank_table)
        sw_rank_layout.addWidget(self.sw_rank_table, 1)
        self.sw_rank_hint = QLabel("加载中…")
        self.sw_rank_hint.setObjectName("Hint")
        sw_rank_layout.addWidget(self.sw_rank_hint)
        sw_split.addWidget(sw_rank_panel)

        sw_recent_panel, sw_recent_layout, _ = _make_panel("最近软件使用明细（前10）")
        self.sw_recent_table = QTableView()
        self.sw_recent_model = QStandardItemModel(0, 6)
        self.sw_recent_model.setHorizontalHeaderLabels(["员工ID", "设备ID", "软件名称", "软件分类", "使用时长", "开始时间"])
        self.sw_recent_table.setModel(self.sw_recent_model)
        self.sw_recent_table.setSelectionBehavior(QTableView.SelectRows)
        self.sw_recent_table.setEditTriggers(QTableView.NoEditTriggers)
        self.sw_recent_table.horizontalHeader().setStretchLastSection(True)
        _style_table(self.sw_recent_table)
        sw_recent_layout.addWidget(self.sw_recent_table, 1)
        self.sw_recent_hint = QLabel("加载中…")
        self.sw_recent_hint.setObjectName("Hint")
        sw_recent_layout.addWidget(self.sw_recent_hint)
        sw_split.addWidget(sw_recent_panel)

        sw_emp_panel, sw_emp_layout, _ = _make_panel("员工软件统计摘要（前10）")
        self.sw_emp_table = QTableView()
        self.sw_emp_model = QStandardItemModel(0, 4)
        self.sw_emp_model.setHorizontalHeaderLabels(["员工ID", "设备ID", "总使用时长", "软件数量"])
        self.sw_emp_table.setModel(self.sw_emp_model)
        self.sw_emp_table.setSelectionBehavior(QTableView.SelectRows)
        self.sw_emp_table.setEditTriggers(QTableView.NoEditTriggers)
        self.sw_emp_table.horizontalHeader().setStretchLastSection(True)
        _style_table(self.sw_emp_table)
        sw_emp_layout.addWidget(self.sw_emp_table, 1)
        self.sw_emp_hint = QLabel("加载中…")
        self.sw_emp_hint.setObjectName("Hint")
        sw_emp_layout.addWidget(self.sw_emp_hint)
        sw_split.addWidget(sw_emp_panel)
        sw_split.setStretchFactor(0, 2)
        sw_split.setStretchFactor(1, 3)
        sw_split.setStretchFactor(2, 2)

    def apply_data(self, data: dict[str, Any]) -> None:
        self.set_loading(False)
        err = str(data.get("error") or "")
        if err:
            self.status_hint.setText(f"加载失败：{err}")
            self.status_hint.setObjectName("Error")
            self.risk_hint.setText(f"加载失败：{err}")
            self.risk_hint.setObjectName("Error")
            self.alerts_hint.setText(f"加载失败：{err}")
            self.alerts_hint.setObjectName("Error")
            return

        counts = data.get("counts") or {}
        self.card_online.set_value(str(counts.get("online", 0)))
        self.card_idle.set_value(str(counts.get("idle", 0)))
        self.card_alerts.set_value(str(counts.get("alerts_today", 0)))
        self.card_abnormal.set_value(str(counts.get("abnormal_today", 0)))

        self.status_model.setRowCount(0)
        for r in data.get("status_rows") or []:
            items = [QStandardItem(str(v)) for v in r]
            for it in items:
                it.setEditable(False)
            if len(items) >= 5:
                s = str(items[4].text() or "")
                if s == "在线":
                    items[4].setBackground(QColor(198, 239, 206))
                elif s == "空闲":
                    items[4].setBackground(QColor(255, 235, 156))
                elif s == "离线":
                    items[4].setBackground(QColor(217, 217, 217))
            self.status_model.appendRow(items)
        if self.status_model.rowCount() == 0:
            self.status_hint.setText("暂无数据")
        else:
            self.status_hint.setText(f"共 {self.status_model.rowCount()} 条")
        self.status_hint.setObjectName("Hint")

        self.risk_model.setRowCount(0)
        for r in data.get("risk_rows") or []:
            items = [QStandardItem(str(v)) for v in r]
            for it in items:
                it.setEditable(False)
            if len(items) >= 1:
                rank = str(items[0].text() or "")
                if rank == "1":
                    items[0].setBackground(QColor(255, 199, 206))
                elif rank == "2":
                    items[0].setBackground(QColor(255, 235, 156))
                elif rank == "3":
                    items[0].setBackground(QColor(255, 242, 204))
            self.risk_model.appendRow(items)
        if self.risk_model.rowCount() == 0:
            self.risk_hint.setText("暂无数据")
        else:
            self.risk_hint.setText(f"共 {self.risk_model.rowCount()} 条")
        self.risk_hint.setObjectName("Hint")

        self.alerts_model.setRowCount(0)
        for r in data.get("alert_rows") or []:
            items = [QStandardItem(str(v)) for v in r]
            for it in items:
                it.setEditable(False)
            self.alerts_model.appendRow(items)
        if self.alerts_model.rowCount() == 0:
            self.alerts_hint.setText("暂无数据")
        else:
            self.alerts_hint.setText(f"共 {self.alerts_model.rowCount()} 条")
        self.alerts_hint.setObjectName("Hint")

        self.sw_rank_model.setRowCount(0)
        for r in data.get("sw_rank_rows") or []:
            items = [QStandardItem(str(v)) for v in r]
            for it in items:
                it.setEditable(False)
            items[0].setIcon(get_app_icon(items[0].text()))
            self.sw_rank_model.appendRow(items)
        self.sw_rank_hint.setText("暂无数据" if self.sw_rank_model.rowCount() == 0 else f"共 {self.sw_rank_model.rowCount()} 条")
        self.sw_rank_hint.setObjectName("Hint")

        self.sw_recent_model.setRowCount(0)
        for r in data.get("sw_recent_rows") or []:
            items = [QStandardItem(str(v)) for v in r]
            for it in items:
                it.setEditable(False)
            items[2].setIcon(get_app_icon(items[2].text()))
            self.sw_recent_model.appendRow(items)
        self.sw_recent_hint.setText("暂无数据" if self.sw_recent_model.rowCount() == 0 else f"共 {self.sw_recent_model.rowCount()} 条")
        self.sw_recent_hint.setObjectName("Hint")

        self.sw_emp_model.setRowCount(0)
        for r in data.get("sw_emp_rows") or []:
            items = [QStandardItem(str(v)) for v in r]
            for it in items:
                it.setEditable(False)
            self.sw_emp_model.appendRow(items)
        self.sw_emp_hint.setText("暂无数据" if self.sw_emp_model.rowCount() == 0 else f"共 {self.sw_emp_model.rowCount()} 条")
        self.sw_emp_hint.setObjectName("Hint")


class StatusPage(PageBase):
    def __init__(self):
        super().__init__()
        root = QVBoxLayout(self)
        root.setContentsMargins(22, 22, 22, 22)
        root.setSpacing(16)

        header = QHBoxLayout()
        header.setSpacing(10)
        self.search_edit = QLineEdit()
        self.search_edit.setPlaceholderText("搜索：员工ID / 设备ID")
        self.search_edit.textChanged.connect(self._on_search_changed)
        self.refresh_btn = QPushButton("刷新")
        header.addWidget(self.search_edit, 1)
        header.addWidget(self.refresh_btn)
        root.addLayout(header)

        self.table = QTableView()
        self.model = QStandardItemModel(0, 9)
        self.model.setHorizontalHeaderLabels(["员工ID", "员工名", "组长ID", "设备ID", "状态", "最后活跃", "今日使用时长", "软件数", "次数"])
        self.proxy = QSortFilterProxyModel(self)
        self.proxy.setSourceModel(self.model)
        self.proxy.setFilterCaseSensitivity(Qt.CaseInsensitive)
        self.proxy.setSortCaseSensitivity(Qt.CaseInsensitive)
        self.proxy.setFilterKeyColumn(-1)
        self.table.setModel(self.proxy)
        self.table.setSortingEnabled(True)
        self.table.setSelectionBehavior(QTableView.SelectRows)
        self.table.setEditTriggers(QTableView.NoEditTriggers)
        self.table.horizontalHeader().setStretchLastSection(True)
        _style_table(self.table)
        self.table.setItemDelegateForColumn(
            4,
            BadgeDelegate(
                {
                    "在线": (QColor(198, 239, 206), QColor(0, 97, 0)),
                    "空闲": (QColor(255, 235, 156), QColor(156, 87, 0)),
                    "离线": (QColor(217, 217, 217), QColor(55, 65, 81)),
                }
            ),
        )
        root.addWidget(self.table, 1)

        self.hint = QLabel("加载中…")
        self.hint.setObjectName("Hint")
        root.addWidget(self.hint)

    def _on_search_changed(self, text: str) -> None:
        self.proxy.setFilterFixedString((text or "").strip())

    def apply_data(self, data: dict[str, Any]) -> None:
        self.set_loading(False)
        err = str(data.get("error") or "")
        if err:
            self.hint.setText(f"加载失败：{err}")
            self.hint.setObjectName("Error")
            return

        self.model.setRowCount(0)
        for row in data.get("rows") or []:
            items = [QStandardItem(str(v)) for v in row]
            for it in items:
                it.setEditable(False)
            status_text = str(row[4] or "")
            if status_text == "在线":
                items[4].setBackground(QColor(198, 239, 206))
            elif status_text == "空闲":
                items[4].setBackground(QColor(255, 235, 156))
            elif status_text == "离线":
                items[4].setBackground(QColor(255, 199, 206))
            self.model.appendRow(items)
        if self.model.rowCount() == 0:
            self.hint.setText("暂无数据")
        else:
            self.hint.setText(f"共 {self.model.rowCount()} 条")
        self.hint.setObjectName("Hint")


class AlertsPage(PageBase):
    def __init__(self):
        super().__init__()
        root = QVBoxLayout(self)
        root.setContentsMargins(22, 22, 22, 22)
        root.setSpacing(16)

        header = QHBoxLayout()
        header.setSpacing(10)
        self.type_filter = QComboBox()
        self.type_filter.addItem("全部", "all")
        self.type_filter.addItem("空闲告警", "idle")
        self.type_filter.addItem("恢复活跃", "recovery")
        self.type_filter.addItem("进程异常（离线/重启）", "proc")
        self.type_filter.currentIndexChanged.connect(self._apply_filter)
        self.status_filter = QComboBox()
        self.status_filter.addItem("全部", "all")
        self.status_filter.addItem("生效中", "active")
        self.status_filter.addItem("已恢复", "resolved")
        self.status_filter.currentIndexChanged.connect(self._apply_filter)
        self.refresh_btn = QPushButton("刷新")
        header.addWidget(QLabel("类型筛选："))
        header.addWidget(self.type_filter)
        header.addWidget(QLabel("状态筛选："))
        header.addWidget(self.status_filter)
        header.addStretch(1)
        header.addWidget(self.refresh_btn)
        root.addLayout(header)

        self.panel_proc, proc_layout, _ = _make_panel("进程异常（离线/重启）")
        self.table_proc = QTableView()
        self.model_proc = QStandardItemModel(0, 7)
        self.model_proc.setHorizontalHeaderLabels(["类型", "状态", "员工ID", "组长ID", "设备ID", "时间", "说明"])
        self.table_proc.setModel(self.model_proc)
        self.table_proc.setSelectionBehavior(QTableView.SelectRows)
        self.table_proc.setEditTriggers(QTableView.NoEditTriggers)
        self.table_proc.horizontalHeader().setStretchLastSection(True)
        _style_table(self.table_proc)
        self.table_proc.setItemDelegateForColumn(
            1,
            BadgeDelegate({"生效中": (QColor(255, 199, 206), QColor(156, 0, 6)), "已恢复": (QColor(198, 239, 206), QColor(0, 97, 0))}),
        )
        proc_layout.addWidget(self.table_proc, 1)
        self.hint_proc = QLabel("加载中…")
        self.hint_proc.setObjectName("Hint")
        proc_layout.addWidget(self.hint_proc)
        root.addWidget(self.panel_proc, 1)

        self.panel_other, other_layout, _ = _make_panel("空闲 / 恢复")
        self.table_other = QTableView()
        self.model_other = QStandardItemModel(0, 7)
        self.model_other.setHorizontalHeaderLabels(["类型", "状态", "员工ID", "组长ID", "设备ID", "时间", "说明"])
        self.table_other.setModel(self.model_other)
        self.table_other.setSelectionBehavior(QTableView.SelectRows)
        self.table_other.setEditTriggers(QTableView.NoEditTriggers)
        self.table_other.horizontalHeader().setStretchLastSection(True)
        _style_table(self.table_other)
        self.table_other.setItemDelegateForColumn(
            1,
            BadgeDelegate({"生效中": (QColor(255, 199, 206), QColor(156, 0, 6)), "已恢复": (QColor(198, 239, 206), QColor(0, 97, 0))}),
        )
        other_layout.addWidget(self.table_other, 1)
        self.hint_other = QLabel("加载中…")
        self.hint_other.setObjectName("Hint")
        other_layout.addWidget(self.hint_other)
        root.addWidget(self.panel_other, 2)

        self.hint = QLabel("加载中…")
        self.hint.setObjectName("Hint")
        self.hint.hide()
        root.addWidget(self.hint)
        self._latest_rows: list[list[str]] = []

    def _apply_filter(self) -> None:
        self._render_rows(self._latest_rows)

    def _type_cn(self, raw_type: str) -> str:
        return format_alert_type(raw_type)

    def _type_group(self, raw_type: str) -> str:
        t = (raw_type or "").strip()
        if t in {"agent_offline", "agent_restart"}:
            return "proc"
        return "other"

    def _parse_time_epoch(self, s: str) -> float:
        text = (s or "").strip()
        if not text:
            return 0.0
        try:
            dt = datetime.strptime(text, "%Y-%m-%d %H:%M:%S")
            return dt.timestamp()
        except Exception:
            return 0.0

    def _match_type_filter(self, raw_type: str) -> bool:
        sel = str(self.type_filter.currentData() or "all")
        t = (raw_type or "").strip()
        if sel == "all":
            return True
        if sel == "idle":
            return t == "idle"
        if sel == "recovery":
            return t == "recovery"
        if sel == "proc":
            return t in {"agent_offline", "agent_restart"}
        return True

    def _match_status_filter(self, status: str) -> bool:
        sel = str(self.status_filter.currentData() or "all")
        s = (status or "").strip()
        if sel == "all":
            return True
        return s == sel

    def _render_rows(self, rows: list[list[str]]) -> None:
        self._latest_rows = list(rows or [])

        filtered: list[list[str]] = []
        for r in self._latest_rows:
            if len(r) < 7:
                continue
            raw_type = str(r[0] or "")
            status = str(r[1] or "")
            if not self._match_type_filter(raw_type):
                continue
            if not self._match_status_filter(status):
                continue
            filtered.append(r)

        proc_rows = [r for r in filtered if self._type_group(str(r[0] or "")) == "proc"]
        other_rows = [r for r in filtered if self._type_group(str(r[0] or "")) == "other"]

        def status_priority(s: str) -> int:
            return 0 if (s or "").strip() == "active" else 1

        proc_order = {"agent_offline": 0, "agent_restart": 1}
        other_order = {"idle": 0, "recovery": 1}

        proc_rows.sort(key=lambda r: (proc_order.get(str(r[0] or ""), 9), status_priority(str(r[1] or "")), -self._parse_time_epoch(str(r[5] or ""))))
        other_rows.sort(key=lambda r: (other_order.get(str(r[0] or ""), 9), status_priority(str(r[1] or "")), -self._parse_time_epoch(str(r[5] or ""))))

        self.model_proc.setRowCount(0)
        for row in proc_rows:
            raw_type = str(row[0] or "")
            status_raw = str(row[1] or "")
            status_cn = format_alert_status(status_raw)
            row2 = [self._type_cn(raw_type), status_cn, str(row[2] or ""), str(row[3] or ""), str(row[4] or ""), str(row[5] or ""), str(row[6] or "")]
            items = [QStandardItem(v) for v in row2]
            for it in items:
                it.setEditable(False)
            if len(items) >= 7 and len(items[6].text()) >= 20:
                items[6].setToolTip(items[6].text())
            bg = QColor(255, 199, 206) if status_raw == "active" else QColor(198, 239, 206)
            for it in items:
                it.setBackground(bg)
            self.model_proc.appendRow(items)

        self.model_other.setRowCount(0)
        for row in other_rows:
            raw_type = str(row[0] or "")
            status_raw = str(row[1] or "")
            status_cn = format_alert_status(status_raw)
            row2 = [self._type_cn(raw_type), status_cn, str(row[2] or ""), str(row[3] or ""), str(row[4] or ""), str(row[5] or ""), str(row[6] or "")]
            items = [QStandardItem(v) for v in row2]
            for it in items:
                it.setEditable(False)
            if len(items) >= 7 and len(items[6].text()) >= 20:
                items[6].setToolTip(items[6].text())
            bg = QColor(255, 199, 206) if status_raw == "active" else QColor(198, 239, 206)
            for it in items:
                it.setBackground(bg)
            self.model_other.appendRow(items)

        type_sel = str(self.type_filter.currentData() or "all")
        show_proc = True
        show_other = True
        if type_sel == "proc":
            show_other = False
        elif type_sel in {"idle", "recovery"}:
            show_proc = False

        self.panel_proc.setVisible(show_proc)
        self.panel_other.setVisible(show_other)

        if show_proc:
            self.hint_proc.setText("暂无数据" if self.model_proc.rowCount() == 0 else f"共 {self.model_proc.rowCount()} 条")
        if show_other:
            self.hint_other.setText("暂无数据" if self.model_other.rowCount() == 0 else f"共 {self.model_other.rowCount()} 条")

    def apply_data(self, data: dict[str, Any]) -> None:
        self.set_loading(False)
        err = str(data.get("error") or "")
        if err:
            self.hint_proc.setText(f"加载失败：{err}")
            self.hint_proc.setObjectName("Error")
            self.hint_other.setText(f"加载失败：{err}")
            self.hint_other.setObjectName("Error")
            return

        self.hint_proc.setObjectName("Hint")
        self.hint_other.setObjectName("Hint")
        rows = data.get("rows") or []
        self._render_rows(rows)


class SoftwarePage(PageBase):
    def __init__(self):
        super().__init__()
        root = QVBoxLayout(self)
        root.setContentsMargins(22, 22, 22, 22)
        root.setSpacing(16)

        header = QHBoxLayout()
        header.setSpacing(10)
        self.refresh_btn = QPushButton("刷新")
        header.addStretch(1)
        header.addWidget(self.refresh_btn)
        root.addLayout(header)

        self.panel_emp, emp_layout, _ = _make_panel("员工软件统计")
        self.panel_emp.setMinimumHeight(360)
        self.table_emp = QTableView()
        self.model_emp = QStandardItemModel(0, 7)
        self.model_emp.setHorizontalHeaderLabels(["员工ID", "员工名", "组长ID", "组长名", "设备ID", "总使用时长", "软件数量"])
        self.table_emp.setModel(self.model_emp)
        self.table_emp.setSortingEnabled(True)
        self.table_emp.setSelectionBehavior(QTableView.SelectRows)
        self.table_emp.setEditTriggers(QTableView.NoEditTriggers)
        self.table_emp.horizontalHeader().setStretchLastSection(True)
        _style_table(self.table_emp)
        emp_layout.addWidget(self.table_emp, 1)
        self.hint_emp = QLabel("加载中…")
        self.hint_emp.setObjectName("Hint")
        emp_layout.addWidget(self.hint_emp)
        root.addWidget(self.panel_emp, 1)

        self.panel_app, app_layout, _ = _make_panel("软件汇总排行")
        self.panel_app.setMinimumHeight(520)
        self.table_app = QTableView()
        self.model_app = QStandardItemModel(0, 6)
        self.model_app.setHorizontalHeaderLabels(["软件名称", "软件分类", "总使用时长", "使用占比", "使用次数", "使用员工数"])
        self.table_app.setModel(self.model_app)
        self.table_app.setSortingEnabled(True)
        self.table_app.setSelectionBehavior(QTableView.SelectRows)
        self.table_app.setEditTriggers(QTableView.NoEditTriggers)
        self.table_app.horizontalHeader().setStretchLastSection(True)
        _style_table(self.table_app)
        self._app_progress_delegate = ProgressBarDelegate(max_value=1.0)
        self.table_app.setItemDelegateForColumn(3, self._app_progress_delegate)
        app_layout.addWidget(self.table_app, 1)
        self.hint_app = QLabel("加载中…")
        self.hint_app.setObjectName("Hint")
        app_layout.addWidget(self.hint_app)
        root.addWidget(self.panel_app, 1)

        self.panel_detail, detail_layout, _ = _make_panel("软件使用明细")
        self.panel_detail.setMinimumHeight(680)
        self.table_detail = QTableView()
        self.model_detail = QStandardItemModel(0, 9)
        self.model_detail.setHorizontalHeaderLabels(["员工ID", "员工名", "组长ID", "设备ID", "软件名称", "软件分类", "窗口标题", "使用时长", "开始时间"])
        self.table_detail.setModel(self.model_detail)
        self.table_detail.setSortingEnabled(True)
        self.table_detail.setSelectionBehavior(QTableView.SelectRows)
        self.table_detail.setEditTriggers(QTableView.NoEditTriggers)
        self.table_detail.horizontalHeader().setStretchLastSection(True)
        _style_table(self.table_detail)
        detail_layout.addWidget(self.table_detail, 1)
        self.hint_detail = QLabel("加载中…")
        self.hint_detail.setObjectName("Hint")
        detail_layout.addWidget(self.hint_detail)
        root.addWidget(self.panel_detail, 2)

    def apply_data(self, data: dict[str, Any]) -> None:
        self.set_loading(False)
        err = str(data.get("error") or "")
        if err:
            self.hint_emp.setText(f"加载失败：{err}")
            self.hint_emp.setObjectName("Error")
            self.hint_app.setText(f"加载失败：{err}")
            self.hint_app.setObjectName("Error")
            self.hint_detail.setText(f"加载失败：{err}")
            self.hint_detail.setObjectName("Error")
            return

        emp_rows = data.get("employee_rows") or []
        app_rows = data.get("app_rows") or []
        detail_rows = data.get("detail_rows") or []

        self.model_emp.setRowCount(0)
        for r in emp_rows:
            items = [QStandardItem(str(v)) for v in r]
            for it in items:
                it.setEditable(False)
            self.model_emp.appendRow(items)
        self.hint_emp.setText("暂无数据" if self.model_emp.rowCount() == 0 else f"共 {self.model_emp.rowCount()} 条")
        self.hint_emp.setObjectName("Hint")

        self.model_app.setRowCount(0)
        total_seconds = 0.0
        raw_seconds_list: list[float] = []
        for r in app_rows:
            app_name = str(r[0] if len(r) > 0 else "")
            app_category = str(r[1] if len(r) > 1 else "")
            duration_text = str(r[2] if len(r) > 2 else "")
            usage_count = str(r[3] if len(r) > 3 else "")
            employee_count = str(r[4] if len(r) > 4 else "")
            raw_seconds = 0.0
            if len(r) > 5:
                try:
                    raw_seconds = float(r[5] or 0)
                except Exception:
                    raw_seconds = 0.0
            raw_seconds_list.append(raw_seconds)
            total_seconds += raw_seconds

            it0 = QStandardItem(app_name)
            it0.setEditable(False)
            it0.setIcon(get_app_icon(app_name))

            it1 = QStandardItem(app_category)
            it1.setEditable(False)

            it2 = QStandardItem(duration_text)
            it2.setEditable(False)
            it2.setToolTip(duration_text)

            ratio = 0.0 if total_seconds <= 0 else 0.0
            it3 = QStandardItem("")
            it3.setEditable(False)
            it4 = QStandardItem(usage_count)
            it4.setEditable(False)
            it5 = QStandardItem(employee_count)
            it5.setEditable(False)
            self.model_app.appendRow([it0, it1, it2, it3, it4, it5])

        total_seconds = sum(raw_seconds_list)
        for row_idx, raw_seconds in enumerate(raw_seconds_list):
            pct = 0.0 if total_seconds <= 0 else (raw_seconds / total_seconds) * 100.0
            pct_text = f"{pct:.1f}%"
            it = self.model_app.item(row_idx, 3)
            if it is not None:
                it.setText(pct_text)
                it.setToolTip(pct_text)
                it.setData(raw_seconds, Qt.UserRole)
                it.setEditable(False)
        self._app_progress_delegate.set_max(total_seconds)
        self.hint_app.setText("暂无数据" if self.model_app.rowCount() == 0 else f"共 {self.model_app.rowCount()} 条")
        self.hint_app.setObjectName("Hint")

        self.model_detail.setRowCount(0)
        for r in detail_rows:
            if len(r) < 9:
                continue
            items = [QStandardItem(str(v)) for v in r[:9]]
            for it in items:
                it.setEditable(False)
            items[4].setIcon(get_app_icon(items[4].text()))
            if len(items[6].text()) >= 24:
                items[6].setToolTip(items[6].text())
            self.model_detail.appendRow(items)
        self.hint_detail.setText("暂无数据" if self.model_detail.rowCount() == 0 else f"共 {self.model_detail.rowCount()} 条")
        self.hint_detail.setObjectName("Hint")


class NotesPage(PageBase):
    def __init__(self, fixed_leader_id: str | None = None, fixed_leader_name: str | None = None):
        super().__init__()
        self._fixed_leader_id = (fixed_leader_id or "").strip() or None
        self._fixed_leader_name = (fixed_leader_name or "").strip() or None

        root = QHBoxLayout(self)
        root.setContentsMargins(22, 22, 22, 22)
        root.setSpacing(16)

        splitter = QSplitter()
        splitter.setOrientation(Qt.Horizontal)
        root.addWidget(splitter, 1)

        left_panel, left_layout, _ = _make_panel("员工列表")
        self.search_edit = QLineEdit()
        self.search_edit.setPlaceholderText("搜索：员工ID / 员工名 / 设备ID")
        self.search_edit.textChanged.connect(self._refresh_list)
        left_layout.addWidget(self.search_edit)
        self.list_widget = QListWidget()
        self.list_widget.setSelectionMode(QListWidget.SingleSelection)
        self.list_widget.itemSelectionChanged.connect(self._on_select)
        self.list_widget.currentItemChanged.connect(self._on_current_item_changed)
        self.list_widget.itemClicked.connect(self._on_item_clicked)
        left_layout.addWidget(self.list_widget, 1)
        self.left_hint = QLabel("加载中…")
        self.left_hint.setObjectName("Hint")
        left_layout.addWidget(self.left_hint)
        splitter.addWidget(left_panel)

        right_panel, right_layout, _ = _make_panel("备注编辑")
        form = QFormLayout()
        form.setLabelAlignment(Qt.AlignRight)

        self.employee_id = QLineEdit()
        self.employee_name = QLineEdit()
        self.leader_id = QLineEdit()
        self.leader_name = QLineEdit()
        self.device_id = QLineEdit()
        self.device_alias = QLineEdit()
        self.note = QPlainTextEdit()
        self.note.setMinimumHeight(220)
        self.note.setReadOnly(False)
        self.note.setEnabled(False)
        self.note.setFocusPolicy(Qt.StrongFocus)
        self.note.setTextInteractionFlags(Qt.TextEditorInteraction)

        for w in [self.employee_id, self.employee_name, self.leader_id, self.leader_name, self.device_id]:
            w.setReadOnly(True)
        self.device_alias.setReadOnly(False)
        self.device_alias.setEnabled(False)

        form.addRow("员工ID", self.employee_id)
        form.addRow("员工名", self.employee_name)
        form.addRow("组长ID", self.leader_id)
        form.addRow("组长名", self.leader_name)
        form.addRow("设备ID", self.device_id)
        form.addRow("设备备注名", self.device_alias)
        form.addRow("备注", self.note)

        right_layout.addLayout(form)
        btn_row = QHBoxLayout()
        self.save_btn = QPushButton("保存备注")
        self.clear_btn = QPushButton("清空备注")
        self.save_btn.setEnabled(False)
        btn_row.addStretch(1)
        btn_row.addWidget(self.clear_btn)
        btn_row.addWidget(self.save_btn)
        right_layout.addLayout(btn_row)

        self.right_hint = QLabel("请先选择员工")
        self.right_hint.setObjectName("Hint")
        right_layout.addWidget(self.right_hint)

        splitter.addWidget(right_panel)
        splitter.setStretchFactor(0, 2)
        splitter.setStretchFactor(1, 3)

        self._rows: list[dict[str, Any]] = []
        self._note_map: dict[str, dict[str, str]] = {}
        self._db: Db | None = None
        self._dirty = False
        self._suppress_dirty = False

        self.note.textChanged.connect(self._on_note_changed)
        self.device_alias.textEdited.connect(self._on_alias_edited)

    def bind_db(self, db: Db):
        self._db = db

    def apply_data(self, data: dict[str, Any], preserve_form: bool = False) -> None:
        self.set_loading(False)
        err = str(data.get("error") or "")
        if err:
            self.left_hint.setText(f"加载失败：{err}")
            self.left_hint.setObjectName("Error")
            return

        current_key = ""
        current_item = self.list_widget.currentItem()
        if current_item is not None:
            payload = current_item.data(Qt.UserRole) or {}
            current_key = str(payload.get("note_key") or "")
        preserve = bool(preserve_form or self.should_preserve_form())
        keep_note_text = self.note.toPlainText()
        keep_alias_text = self.device_alias.text()
        keep_employee_id = self.employee_id.text()
        keep_employee_name = self.employee_name.text()
        keep_leader_id = self.leader_id.text()
        keep_leader_name = self.leader_name.text()
        keep_device_id = self.device_id.text()

        self._rows = list(data.get("rows") or [])
        self._note_map = dict(data.get("note_map") or {})
        with QSignalBlocker(self.list_widget):
            self._refresh_list()
            if current_key:
                self.select_note_key(current_key)
        self.left_hint.setObjectName("Hint")
        self.note.setReadOnly(False)
        print(
            "DEBUG:NotesPage.apply_data note_enabled",
            self.note.isEnabled(),
            "readonly",
            self.note.isReadOnly(),
            "flags",
            str(self.note.textInteractionFlags()),
        )

        self._sync_editor_state()
        if preserve and current_key:
            self._suppress_dirty = True
            try:
                self.employee_id.setText(keep_employee_id)
                self.employee_name.setText(keep_employee_name)
                self.leader_id.setText(keep_leader_id)
                self.leader_name.setText(keep_leader_name)
                self.device_id.setText(keep_device_id)
                self.device_alias.setText(keep_alias_text)
                self.note.setPlainText(keep_note_text)
            finally:
                self._suppress_dirty = False
            self.note.setEnabled(True)
            self.device_alias.setEnabled(True)
            self.save_btn.setEnabled(True)
        elif (not preserve) and current_key:
            self.on_employee_selected()
        print("DEBUG:NotesPage.apply_data preserve", preserve, "dirty", self._dirty, "editing", self.is_editing())

    def is_editing(self) -> bool:
        return bool(self.note.hasFocus() or self.device_alias.hasFocus())

    def should_preserve_form(self) -> bool:
        return bool(self._dirty or self.is_editing())

    def set_dirty(self, dirty: bool) -> None:
        self._dirty = bool(dirty)

    def _on_note_changed(self) -> None:
        if self._suppress_dirty:
            return
        if not self.note.isEnabled():
            return
        if self.list_widget.currentItem() is None:
            return
        self._dirty = True

    def _on_alias_edited(self, _text: str) -> None:
        if self._suppress_dirty:
            return
        if not self.device_alias.isEnabled():
            return
        if self.list_widget.currentItem() is None:
            return
        self._dirty = True

    def _on_current_item_changed(self, *_args) -> None:
        self.on_employee_selected()

    def _on_item_clicked(self, *_args) -> None:
        self.on_employee_selected()

    def on_employee_selected(self) -> None:
        item = self.list_widget.currentItem()
        if item is None:
            self.employee_id.setText("")
            self.employee_name.setText("")
            self.leader_id.setText("")
            self.leader_name.setText("")
            self.device_id.setText("")
            self.device_alias.setText("")
            self.note.setPlainText("")
            self.right_hint.setText("请先选择员工")
            self.right_hint.setObjectName("Hint")
            self._sync_editor_state()
            print("DEBUG:on_employee_selected none")
            self._dirty = False
            return

        payload = item.data(Qt.UserRole) or {}
        employee_id = str(payload.get("employee_id") or "")
        note_key = str(payload.get("note_key") or "")
        self._suppress_dirty = True
        try:
            self.employee_id.setText(employee_id)
            self.employee_name.setText(str(payload.get("employee_name") or ""))
            self.leader_id.setText(str(payload.get("leader_id") or ""))
            self.leader_name.setText(str(payload.get("leader_name") or ""))
            self.device_id.setText(str(payload.get("device_id") or ""))

            note_row = self._note_map.get(note_key, {})
            self.note.setPlainText(str(note_row.get("note") or ""))
            self.device_alias.setText(str(note_row.get("device_alias") or ""))
        finally:
            self._suppress_dirty = False
        self.right_hint.setText("可编辑备注后保存")
        self.right_hint.setObjectName("Hint")
        self._sync_editor_state()
        self.note.setFocus(Qt.OtherFocusReason)
        self._dirty = False
        print(
            "DEBUG:on_employee_selected",
            {
                "employee_id": employee_id,
                "enabled": self.note.isEnabled(),
                "readonly": self.note.isReadOnly(),
            },
        )

    def _sync_editor_state(self) -> None:
        has_selected = self.list_widget.currentItem() is not None
        self.note.setEnabled(bool(has_selected))
        self.note.setReadOnly(False)
        self.device_alias.setEnabled(bool(has_selected))
        self.save_btn.setEnabled(bool(has_selected))
        self.clear_btn.setEnabled(True)

        if not has_selected:
            self.note.setEnabled(False)
            self.device_alias.setEnabled(False)
            self.save_btn.setEnabled(False)
    def _refresh_list(self) -> None:
        q = (self.search_edit.text() or "").strip().lower()
        self.list_widget.clear()
        marked = 0
        shown = 0
        for r in self._rows:
            employee_id = str(r.get("employee_id") or "").strip()
            employee_name = str(r.get("employee_name") or "").strip()
            leader_id = str(r.get("leader_id") or "").strip()
            leader_name = str(r.get("leader_name") or "").strip()
            device_id = str(r.get("device_id") or "").strip()

            hay = " ".join([employee_id, employee_name, leader_id, leader_name, device_id]).lower()
            if q and q not in hay:
                continue

            key = f"{employee_id}|{leader_id}|{device_id}"
            note_text = str(self._note_map.get(key, {}).get("note", "") or "").strip()
            device_alias = str(self._note_map.get(key, {}).get("device_alias", "") or "").strip()
            has_mark = bool(note_text or device_alias)
            if has_mark:
                marked += 1
            tag = "  📝" if has_mark else ""
            device_display = format_device_display(device_id, device_alias)
            display = f"{employee_id} {employee_name}{tag}\n组长：{leader_id}  设备：{device_display}"
            item = QListWidgetItem(display)
            item.setData(
                Qt.UserRole,
                {
                    "employee_id": employee_id,
                    "employee_name": employee_name,
                    "leader_id": leader_id,
                    "leader_name": leader_name,
                    "device_id": device_id,
                    "device_alias": device_alias,
                    "note_key": key,
                },
            )
            self.list_widget.addItem(item)
            shown += 1

        if shown == 0:
            self.left_hint.setText("暂无数据")
        else:
            self.left_hint.setText(f"共 {shown} 条（已备注 {marked} 条）")
        self.left_hint.setObjectName("Hint")
    def _on_select(self) -> None:
        self.on_employee_selected()

    def get_selected_identity(self) -> dict[str, str] | None:
        items = self.list_widget.selectedItems()
        if not items:
            return None
        payload = items[0].data(Qt.UserRole) or {}
        employee_id = str(payload.get("employee_id") or "").strip()
        note_key = str(payload.get("note_key") or "").strip()
        if not employee_id:
            return None
        return {
            "employee_id": employee_id,
            "employee_name": str(payload.get("employee_name") or ""),
            "leader_id": str(payload.get("leader_id") or ""),
            "leader_name": str(payload.get("leader_name") or ""),
            "device_id": str(payload.get("device_id") or ""),
            "device_alias": str(payload.get("device_alias") or ""),
            "note_key": note_key,
        }

    def get_note_text(self) -> str:
        return self.note.toPlainText()

    def get_device_alias_text(self) -> str:
        return self.device_alias.text()

    def clear_cached_note(self, note_key: str) -> None:
        k = (note_key or "").strip()
        if not k:
            return
        self._note_map.pop(k, None)
        self._refresh_list()

    def select_note_key(self, note_key: str) -> None:
        k = (note_key or "").strip()
        if not k:
            return
        for i in range(self.list_widget.count()):
            it = self.list_widget.item(i)
            payload = it.data(Qt.UserRole) or {}
            if str(payload.get("note_key") or "").strip() == k:
                self.list_widget.setCurrentRow(i)
                return

    def show_save_result(self, ok: bool, msg: str) -> None:
        if ok:
            self.right_hint.setText("保存成功")
            self.right_hint.setObjectName("Hint")
        else:
            self.right_hint.setText(f"保存失败：{msg}")
            self.right_hint.setObjectName("Error")



class RiskPage(PageBase):
    def __init__(self):
        super().__init__()
        root = QVBoxLayout(self)
        root.setContentsMargins(22, 22, 22, 22)
        root.setSpacing(16)

        header = QHBoxLayout()
        header.setSpacing(10)
        self.refresh_btn = QPushButton("刷新")
        header.addStretch(1)
        header.addWidget(self.refresh_btn)
        root.addLayout(header)

        self.table = QTableView()
        self.model = QStandardItemModel(0, 7)
        self.model.setHorizontalHeaderLabels(["排名", "员工ID", "员工名", "组长ID", "组长名", "设备ID", "风险分"])
        self.table.setModel(self.model)
        self.table.setSelectionBehavior(QTableView.SelectRows)
        self.table.setEditTriggers(QTableView.NoEditTriggers)
        self.table.horizontalHeader().setStretchLastSection(True)
        _style_table(self.table)
        root.addWidget(self.table, 1)

        self.hint = QLabel("加载中…")
        self.hint.setObjectName("Hint")
        root.addWidget(self.hint)

    def apply_data(self, data: dict[str, Any]) -> None:
        self.set_loading(False)
        err = str(data.get("error") or "")
        if err:
            self.hint.setText(f"加载失败：{err}")
            self.hint.setObjectName("Error")
            return

        self.model.setRowCount(0)
        rows = data.get("rows") or []
        for i, r in enumerate(rows, start=1):
            employee_id, employee_name, leader_id, leader_name, device_id, score_date, risk_score, *_rest = r
            values = [str(i), str(employee_id or ""), str(employee_name or ""), str(leader_id or ""), str(leader_name or ""), str(device_id or ""), str(risk_score or "")]
            items = [QStandardItem(v) for v in values]
            for it in items:
                it.setEditable(False)
            try:
                rs = float(str(risk_score or "0"))
            except Exception:
                rs = 0.0
            if rs >= 70:
                items[6].setBackground(QColor(255, 199, 206))
            elif rs >= 30:
                items[6].setBackground(QColor(255, 235, 156))
            else:
                items[6].setBackground(QColor(198, 239, 206))
            self.model.appendRow(items)
        if len(rows) == 0:
            self.hint.setText(f"暂无数据（日期 {data.get('score_date','')}）")
        else:
            self.hint.setText(f"共 {len(rows)} 条（日期 {data.get('score_date','')}）")
        self.hint.setObjectName("Hint")


class AbnormalPage(PageBase):
    def __init__(self):
        super().__init__()
        root = QVBoxLayout(self)
        root.setContentsMargins(22, 22, 22, 22)
        root.setSpacing(16)

        header = QHBoxLayout()
        header.setSpacing(10)
        self.refresh_btn = QPushButton("刷新")
        header.addStretch(1)
        header.addWidget(self.refresh_btn)
        root.addLayout(header)

        self.table = QTableView()
        self.model = QStandardItemModel(0, 8)
        self.model.setHorizontalHeaderLabels(["员工ID", "员工名", "组长ID", "组长名", "设备ID", "异常原因", "时间", "状态"])
        self.table.setModel(self.model)
        self.table.setSelectionBehavior(QTableView.SelectRows)
        self.table.setEditTriggers(QTableView.NoEditTriggers)
        self.table.horizontalHeader().setStretchLastSection(True)
        _style_table(self.table)
        self.table.setItemDelegateForColumn(
            7,
            BadgeDelegate({"生效中": (QColor(255, 199, 206), QColor(156, 0, 6)), "已恢复": (QColor(198, 239, 206), QColor(0, 97, 0))}),
        )
        root.addWidget(self.table, 1)

        self.hint = QLabel("加载中…")
        self.hint.setObjectName("Hint")
        root.addWidget(self.hint)

    def apply_data(self, data: dict[str, Any]) -> None:
        self.set_loading(False)
        err = str(data.get("error") or "")
        if err:
            self.hint.setText(f"加载失败：{err}")
            self.hint.setObjectName("Error")
            return

        self.model.setRowCount(0)
        rows = data.get("rows") or []
        for r in rows:
            employee_id, employee_name, leader_id, leader_name, device_id, message, created_at, status = r
            status_raw = str(status or "")
            status_cn = format_alert_status(status_raw)
            values = [
                str(employee_id or ""),
                str(employee_name or ""),
                str(leader_id or ""),
                str(leader_name or ""),
                str(device_id or ""),
                str(message or ""),
                format_time_bj(str(created_at)),
                status_cn,
            ]
            items = [QStandardItem(v) for v in values]
            for it in items:
                it.setEditable(False)
            if status_raw == "active":
                items[7].setBackground(QColor(255, 199, 206))
            else:
                items[7].setBackground(QColor(198, 239, 206))
            self.model.appendRow(items)
        if len(rows) == 0:
            self.hint.setText(f"暂无数据（日期 {data.get('score_date','')}）")
        else:
            self.hint.setText(f"共 {len(rows)} 条（日期 {data.get('score_date','')}）")
        self.hint.setObjectName("Hint")


def build_overview_payload(db: Db) -> dict[str, Any]:
    try:
        registry = db.get_registry_by_emp_leader_device()
        live_raw = db.get_live_employees(limit=200)
        counts = db.get_overview_stats()
        score_date = now_bj().strftime("%Y-%m-%d")
        risk_rows_raw = db.get_top_risk(score_date, limit=10, allow_compute=False)
        alert_rows_raw = db.get_recent_alerts(limit=50, today_worktime_only=True)

        now_local = datetime.now().astimezone()
        in_work = is_in_work_period_bj(now_local)

        status_rows: list[list[str]] = []
        for r in live_raw:
            employee_id, employee_name, leader_id, leader_name, device_id, current_status, app_name, _title, _idle_s, end_time = r
            end_dt = parse_dt(str(end_time))
            if (not in_work) or end_dt is None or (now_local - end_dt).total_seconds() > 30:
                status_show = "离线"
            else:
                s = str(current_status or "").strip().lower()
                status_show = "空闲" if s == "idle" else "在线"

            reg = registry.get((str(employee_id or ""), str(leader_id or ""), str(device_id or "")), {})
            employee_name_show = (reg.get("employee_name") or "").strip() or str(employee_name or "")
            device_alias_show = (reg.get("device_alias") or "").strip()
            device_display = format_device_display(str(device_id or ""), device_alias_show)

            status_rows.append(
                [
                    str(employee_id or ""),
                    employee_name_show,
                    str(leader_id or ""),
                    device_display,
                    status_show,
                    format_time_bj(str(end_time)),
                    str(app_name or ""),
                ]
            )

        risk_rows: list[list[str]] = []
        for i, r in enumerate(risk_rows_raw, start=1):
            employee_id, _employee_name, leader_id, _leader_name, device_id, _score_date, risk_score, idle_count, *_rest = r
            reg = registry.get((str(employee_id or ""), str(leader_id or ""), str(device_id or "")), {})
            device_alias_show = (reg.get("device_alias") or "").strip()
            device_display = format_device_display(str(device_id or ""), device_alias_show)
            risk_rows.append([str(i), str(employee_id or ""), str(leader_id or ""), device_display, str(risk_score or ""), str(idle_count or "")])

        alert_rows: list[list[str]] = []
        for r in alert_rows_raw:
            employee_id, _employee_name, leader_id, _leader_name, device_id, alert_type, message, created_at, status = r
            reg = registry.get((str(employee_id or ""), str(leader_id or ""), str(device_id or "")), {})
            device_alias_show = (reg.get("device_alias") or "").strip()
            device_display = format_device_display(str(device_id or ""), device_alias_show)
            alert_rows.append(
                [
                    format_alert_type(str(alert_type or "")),
                    format_alert_status(str(status or "")),
                    str(employee_id or ""),
                    str(leader_id or ""),
                    device_display,
                    format_time_bj(str(created_at)),
                    str(message or ""),
                ]
            )

        sw_rank_rows: list[list[str]] = []
        for app_name, total_duration_seconds, _usage_count, employee_count in db.software_app_ranking(limit=10):
            sw_rank_rows.append(
                [
                    str(app_name or ""),
                    classify_app_name(str(app_name or "")),
                    format_duration(int(total_duration_seconds or 0)),
                    str(int(employee_count or 0)),
                ]
            )

        sw_recent_rows: list[list[str]] = []
        for r in db.software_usage_details(limit=10):
            employee_id, _employee_name, leader_id, _leader_name, device_id, app_name, _window_title, duration_seconds, start_time = r
            reg = registry.get((str(employee_id or ""), str(leader_id or ""), str(device_id or "")), {})
            device_alias_show = (reg.get("device_alias") or "").strip()
            device_display = format_device_display(str(device_id or ""), device_alias_show)
            sw_recent_rows.append(
                [
                    str(employee_id or ""),
                    device_display,
                    str(app_name or ""),
                    classify_app_name(str(app_name or "")),
                    format_duration(int(duration_seconds or 0)),
                    format_time_bj(str(start_time or "")),
                ]
            )

        sw_emp_rows: list[list[str]] = []
        for r in db.software_employee_stats(limit=10):
            employee_id, _employee_name, leader_id, _leader_name, device_id, total_duration_seconds, app_count = r
            reg = registry.get((str(employee_id or ""), str(leader_id or ""), str(device_id or "")), {})
            device_alias_show = (reg.get("device_alias") or "").strip()
            device_display = format_device_display(str(device_id or ""), device_alias_show)
            sw_emp_rows.append(
                [
                    str(employee_id or ""),
                    device_display,
                    format_duration(int(total_duration_seconds or 0)),
                    str(int(app_count or 0)),
                ]
            )

        payload = {
            "counts": counts,
            "status_rows": status_rows,
            "risk_rows": risk_rows,
            "alert_rows": alert_rows,
            "sw_rank_rows": sw_rank_rows,
            "sw_recent_rows": sw_recent_rows,
            "sw_emp_rows": sw_emp_rows,
        }
        print(
            "DEBUG:build_overview_payload",
            {
                "counts": counts,
                "status": len(status_rows),
                "risk": len(risk_rows),
                "alerts": len(alert_rows),
                "sw_rank": len(sw_rank_rows),
                "sw_recent": len(sw_recent_rows),
                "sw_emp": len(sw_emp_rows),
            },
        )
        return payload
    except Exception as e:
        print("DEBUG:build_overview_payload_error", str(e))
        return {"error": str(e)}


def build_status_payload(db: Db) -> dict[str, Any]:
    try:
        raw = db.get_status_rows(limit=500)
        rows: list[list[str]] = []
        for r in raw:
            device_display = format_device_display(str(r["device_id"]), str(r.get("device_alias", "")))
            rows.append(
                [
                    r["employee_id"],
                    r["employee_name"],
                    r["leader_id"],
                    device_display,
                    r["status"],
                    format_time_bj(str(r["last_active"])),
                    format_duration(int(r["today_duration_seconds"])),
                    str(r["today_app_count"]),
                    str(r["today_usage_count"]),
                ]
            )
        print("DEBUG:build_status_payload", {"count": len(rows)})
        return {"rows": rows}
    except Exception as e:
        print("DEBUG:build_status_payload_error", str(e))
        return {"error": str(e)}


def build_alerts_payload(db: Db) -> dict[str, Any]:
    try:
        registry = db.get_registry_by_emp_leader_device()
        rows: list[list[str]] = []
        for r in db.fetch_alert_rows_recent(limit=2000):
            employee_id, _employee_name, leader_id, _leader_name, device_id, alert_type, message, created_at, status = r
            reg = registry.get((str(employee_id or ""), str(leader_id or ""), str(device_id or "")), {})
            device_alias_show = (reg.get("device_alias") or "").strip()
            device_display = format_device_display(str(device_id or ""), device_alias_show)
            rows.append(
                [
                    str(alert_type or ""),
                    str(status or ""),
                    str(employee_id or ""),
                    str(leader_id or ""),
                    device_display,
                    format_time_bj(str(created_at)),
                    str(message or ""),
                ]
            )
            if len(rows) >= 500:
                break
        print("DEBUG:build_alerts_payload", {"count": len(rows), "sample": rows[:1]})
        return {"rows": rows}
    except Exception as e:
        print("DEBUG:build_alerts_payload_error", str(e))
        return {"error": str(e)}


def build_notes_payload(db: Db) -> dict[str, Any]:
    try:
        employees = db.list_employees_for_notes(limit=500)
        note_map = db.list_device_registry_notes_map()
        rows: list[dict[str, Any]] = []
        for e in employees:
            employee_id = str(e.get("employee_id") or "").strip()
            leader_id = str(e.get("leader_id") or "").strip()
            leader_name = str(e.get("leader_name") or "").strip()
            device_id = str(e.get("device_id") or "").strip()
            note_key = f"{employee_id}|{leader_id}|{device_id}"
            note_row = note_map.get(note_key, {})
            device_alias = str(note_row.get("device_alias", "") or "").strip()
            device_display = format_device_display(device_id, device_alias)
            has_mark = bool(str(note_row.get("note", "") or "").strip() or str(note_row.get("device_alias", "") or "").strip())
            rows.append(
                {
                    "employee_id": employee_id,
                    "employee_name": str(e.get("employee_name") or ""),
                    "leader_id": leader_id,
                    "leader_name": leader_name,
                    "device_id": device_id,
                    "device_alias": device_alias,
                    "device_display": device_display,
                    "has_note": has_mark,
                }
            )
        payload = {"rows": rows, "note_map": note_map}
        print("DEBUG:build_notes_payload", {"count": len(rows), "marked": len(note_map)})
        return payload
    except Exception as e:
        print("DEBUG:build_notes_payload_error", str(e))
        return {"error": str(e)}


def build_risk_payload(db: Db) -> dict[str, Any]:
    try:
        score_date = now_bj().strftime("%Y-%m-%d")
        registry = db.get_registry_by_emp_leader_device()
        rows_raw = db.get_top_risk(score_date, limit=50, allow_compute=True)
        rows = []
        for r in rows_raw:
            employee_id, employee_name, leader_id, leader_name, device_id, score_date, risk_score, *rest = r
            reg = registry.get((str(employee_id or ""), str(leader_id or ""), str(device_id or "")), {})
            device_alias_show = (reg.get("device_alias") or "").strip()
            device_display = format_device_display(str(device_id or ""), device_alias_show)
            rows.append((employee_id, employee_name, leader_id, leader_name, device_display, score_date, risk_score, *rest))
        print("DEBUG:build_risk_payload", {"score_date": score_date, "count": len(rows)})
        return {"rows": rows, "score_date": score_date}
    except Exception as e:
        print("DEBUG:build_risk_payload_error", str(e))
        return {"error": str(e)}


def build_abnormal_payload(db: Db) -> dict[str, Any]:
    try:
        score_date = now_bj().strftime("%Y-%m-%d")
        registry = db.get_registry_by_emp_leader_device()
        rows_raw = db.list_abnormal_employees_today(score_date, limit=200)
        rows = []
        for r in rows_raw:
            employee_id, employee_name, leader_id, leader_name, device_id, message, created_at, status = r
            reg = registry.get((str(employee_id or ""), str(leader_id or ""), str(device_id or "")), {})
            device_alias_show = (reg.get("device_alias") or "").strip()
            device_display = format_device_display(str(device_id or ""), device_alias_show)
            rows.append((employee_id, employee_name, leader_id, leader_name, device_display, message, created_at, status))
        print("DEBUG:build_abnormal_payload", {"score_date": score_date, "count": len(rows)})
        return {"rows": rows, "score_date": score_date}
    except Exception as e:
        print("DEBUG:build_abnormal_payload_error", str(e))
        return {"error": str(e)}


def build_software_payload(db: Db) -> dict[str, Any]:
    try:
        registry = db.get_registry_by_emp_leader_device()

        employee_rows: list[list[str]] = []
        for r in db.software_employee_stats(limit=200):
            employee_id, employee_name, leader_id, leader_name, device_id, total_duration_seconds, app_count = r
            reg = registry.get((str(employee_id or ""), str(leader_id or ""), str(device_id or "")), {})
            employee_name_show = (reg.get("employee_name") or "").strip() or str(employee_name or "")
            leader_name_show = (reg.get("leader_name") or "").strip() or str(leader_name or "")
            device_alias_show = (reg.get("device_alias") or "").strip()
            device_display = format_device_display(str(device_id or ""), device_alias_show)
            employee_rows.append(
                [
                    str(employee_id or ""),
                    employee_name_show,
                    str(leader_id or ""),
                    leader_name_show,
                    device_display,
                    format_duration(int(total_duration_seconds or 0)),
                    str(int(app_count or 0)),
                ]
            )

        app_rows: list[list[str]] = []
        for r in db.software_app_ranking(limit=100):
            app_name, total_duration_seconds, usage_count, employee_count = r
            category = classify_app_name(str(app_name or ""))
            app_rows.append(
                [
                    str(app_name or ""),
                    category,
                    format_duration(int(total_duration_seconds or 0)),
                    str(int(usage_count or 0)),
                    str(int(employee_count or 0)),
                    float(total_duration_seconds or 0),
                ]
            )

        detail_rows: list[list[str]] = []
        for r in db.software_usage_details(limit=500):
            employee_id, employee_name, leader_id, leader_name, device_id, app_name, window_title, duration_seconds, start_time = r
            reg = registry.get((str(employee_id or ""), str(leader_id or ""), str(device_id or "")), {})
            employee_name_show = (reg.get("employee_name") or "").strip() or str(employee_name or "")
            device_alias_show = (reg.get("device_alias") or "").strip()
            device_display = format_device_display(str(device_id or ""), device_alias_show)
            category = classify_app_name(str(app_name or ""))
            detail_rows.append(
                [
                    str(employee_id or ""),
                    employee_name_show,
                    str(leader_id or ""),
                    device_display,
                    str(app_name or ""),
                    category,
                    str(window_title or ""),
                    format_duration(int(duration_seconds or 0)),
                    format_time_bj(str(start_time or "")),
                ]
            )

        print(
            "DEBUG:build_software_payload",
            {"emp": len(employee_rows), "apps": len(app_rows), "detail": len(detail_rows), "leader_id": db.leader_id},
        )
        return {"employee_rows": employee_rows, "app_rows": app_rows, "detail_rows": detail_rows}
    except Exception as e:
        return {"error": str(e)}
