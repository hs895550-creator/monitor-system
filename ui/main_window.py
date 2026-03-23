from __future__ import annotations

from datetime import datetime
import time
from typing import Any, Callable

from PySide6.QtCore import Qt, QEvent, QTimer
from PySide6.QtWidgets import QApplication, QHBoxLayout, QListWidget, QMainWindow, QStackedWidget, QVBoxLayout, QWidget

from services.db import Db
from services.server_status import check_health
from services.utils import format_time_bj
from ui.async_worker import AsyncRunner
from ui.pages import (
    AbnormalPage,
    AlertsPage,
    OverviewPage,
    NotesPage,
    SoftwarePage,
    RiskPage,
    StatusPage,
    build_abnormal_payload,
    build_alerts_payload,
    build_overview_payload,
    build_notes_payload,
    build_software_payload,
    build_risk_payload,
    build_status_payload,
)
from ui.styles import app_stylesheet
from widgets.top_bar import TopBar


class MainWindow(QMainWindow):
    def __init__(self, db: Db, window_title: str, leader_name: str | None = None):
        super().__init__()
        self.db = db
        self.setWindowTitle(window_title)
        self.resize(1280, 820)

        self.runner = AsyncRunner(self)
        self._loading_flags: dict[str, bool] = {}
        self._last_data_updated_at: str = ""
        self._notes_reselect_key: str = ""
        self._notes_preserve_form: bool = False
        self._last_user_action_ts: float = time.time()

        root = QWidget()
        root_layout = QVBoxLayout(root)
        root_layout.setContentsMargins(0, 0, 0, 0)
        root_layout.setSpacing(0)

        self.top_bar = TopBar("金泰监控管理端 - 老板端" if not db.leader_id else f"金泰监控管理端 - 组长端（{db.leader_id}）")
        root_layout.addWidget(self.top_bar)

        body = QWidget()
        body_layout = QHBoxLayout(body)
        body_layout.setContentsMargins(0, 0, 0, 0)
        body_layout.setSpacing(0)

        nav_wrap = QWidget()
        nav_wrap.setObjectName("Nav")
        nav_layout = QVBoxLayout(nav_wrap)
        nav_layout.setContentsMargins(0, 0, 0, 0)
        nav_layout.setSpacing(0)
        self.nav = QListWidget()
        self.nav.addItems(["首页总览", "员工状态", "软件监控", "告警", "备注管理", "风险排行", "异常员工"])
        self.nav.setFixedWidth(220)
        nav_layout.addWidget(self.nav, 1)

        self.stack = QStackedWidget()
        self.page_overview = OverviewPage()
        self.page_status = StatusPage()
        self.page_software = SoftwarePage()
        self.page_alerts = AlertsPage()
        self.page_notes = NotesPage(db.leader_id, leader_name)
        self.page_risk = RiskPage()
        self.page_abnormal = AbnormalPage()
        self.page_notes.bind_db(db)

        self.stack.addWidget(self.page_overview)
        self.stack.addWidget(self.page_status)
        self.stack.addWidget(self.page_software)
        self.stack.addWidget(self.page_alerts)
        self.stack.addWidget(self.page_notes)
        self.stack.addWidget(self.page_risk)
        self.stack.addWidget(self.page_abnormal)

        body_layout.addWidget(nav_wrap)
        body_layout.addWidget(self.stack, 1)
        root_layout.addWidget(body, 1)

        self.setCentralWidget(root)
        self.setStyleSheet(app_stylesheet())
        QApplication.instance().installEventFilter(self)

        self.nav.currentRowChanged.connect(self._on_nav_changed)
        self.nav.setCurrentRow(0)

        self.top_bar.refresh_clicked.connect(lambda: self.refresh_current_page(force=True))
        self.page_status.refresh_btn.clicked.connect(lambda: self.refresh_current_page(force=True))
        self.page_software.refresh_btn.clicked.connect(lambda: self.refresh_current_page(force=True))
        self.page_alerts.refresh_btn.clicked.connect(lambda: self.refresh_current_page(force=True))
        self.page_risk.refresh_btn.clicked.connect(lambda: self.refresh_current_page(force=True))
        self.page_abnormal.refresh_btn.clicked.connect(lambda: self.refresh_current_page(force=True))
        self.page_notes.save_btn.clicked.connect(self._on_notes_save)
        self.page_notes.clear_btn.clicked.connect(self._on_notes_clear)

        self._timer_clock = QTimer(self)
        self._timer_clock.setInterval(1000)
        self._timer_clock.timeout.connect(self._tick_clock)
        self._timer_clock.start()
        self._tick_clock()

        self._timer_health = QTimer(self)
        self._timer_health.setInterval(5000)
        self._timer_health.timeout.connect(self._refresh_health_async)
        self._timer_health.start()
        self._refresh_health_async()

        self._timer_auto = QTimer(self)
        self._timer_auto.setInterval(10000)
        self._timer_auto.timeout.connect(lambda: self.refresh_current_page(force=False))
        self._timer_auto.start()
        self.refresh_current_page(force=True)

    def eventFilter(self, obj, event):
        t = event.type()
        if t in {QEvent.MouseButtonPress, QEvent.KeyPress, QEvent.Wheel, QEvent.MouseMove}:
            self._last_user_action_ts = time.time()
        return super().eventFilter(obj, event)

    def _apply_notes_payload(self, data: Any) -> None:
        self.page_notes.apply_data(data if isinstance(data, dict) else {"error": "invalid_payload"}, preserve_form=self._notes_preserve_form)
        k = (self._notes_reselect_key or "").strip()
        if k:
            self.page_notes.select_note_key(k)
            self.page_notes.on_employee_selected()
        self._notes_reselect_key = ""
        self._notes_preserve_form = False

    def _refresh_notes(self, reselect_key: str | None = None, force: bool = False) -> None:
        self._notes_reselect_key = (reselect_key or "").strip()
        self._notes_preserve_form = bool((not force) and self.page_notes.should_preserve_form())
        self.page_notes.set_loading(True)
        self._loading_flags["notes"] = False
        self._submit_unique("notes", lambda: build_notes_payload(self.db), self._apply_notes_payload)

    def _tick_clock(self) -> None:
        now_local = datetime.now().astimezone().isoformat(timespec="seconds")
        self.top_bar.set_time_text(format_time_bj(now_local))
        if self._last_data_updated_at:
            self.top_bar.set_updated_text(f"数据更新时间：{self._last_data_updated_at}")
        else:
            self.top_bar.set_updated_text("数据更新时间：-")

    def _refresh_health_async(self) -> None:
        def load() -> tuple[bool, str]:
            return check_health()

        def apply(res: tuple[bool, str]) -> None:
            ok, err = res
            if ok:
                self.top_bar.set_server_text("服务端：正常", ok=True)
            else:
                self.top_bar.set_server_text("服务端：异常", ok=False)

        self.runner.submit(load, apply)

    def _on_nav_changed(self, idx: int) -> None:
        self.stack.setCurrentIndex(idx)
        self.refresh_current_page(force=True)

    def _submit_unique(self, key: str, fn: Callable[[], Any], apply_fn: Callable[[Any], None]) -> None:
        if self._loading_flags.get(key):
            return
        self._loading_flags[key] = True
        self._set_refresh_enabled(key, False)

        def on_done(_res: Any) -> None:
            self._loading_flags[key] = False
            self._set_refresh_enabled(key, True)
            if isinstance(_res, dict) and not _res.get("error"):
                self._last_data_updated_at = format_time_bj(datetime.now().astimezone().isoformat(timespec="seconds"))
            apply_fn(_res)

        def on_err(_err: str) -> None:
            self._loading_flags[key] = False
            self._set_refresh_enabled(key, True)
            apply_fn({"error": _err})

        self.runner.submit(fn, on_done, on_err)

    def _set_refresh_enabled(self, key: str, enabled: bool) -> None:
        if key == "overview":
            self.top_bar.refresh_btn.setEnabled(bool(enabled))
        elif key == "status":
            self.page_status.refresh_btn.setEnabled(bool(enabled))
        elif key == "software":
            self.page_software.refresh_btn.setEnabled(bool(enabled))
        elif key == "alerts":
            self.page_alerts.refresh_btn.setEnabled(bool(enabled))
        elif key == "risk":
            self.page_risk.refresh_btn.setEnabled(bool(enabled))
        elif key == "abnormal":
            self.page_abnormal.refresh_btn.setEnabled(bool(enabled))

    def refresh_current_page(self, force: bool = False) -> None:
        if (not force) and (time.time() - float(self._last_user_action_ts)) < 5.0:
            return
        idx = int(self.stack.currentIndex())
        if idx == 0:
            self.page_overview.set_loading(True)
            self._submit_unique("overview", lambda: build_overview_payload(self.db), self.page_overview.apply_data)
        elif idx == 1:
            self.page_status.set_loading(True)
            self._submit_unique("status", lambda: build_status_payload(self.db), self.page_status.apply_data)
        elif idx == 2:
            self.page_software.set_loading(True)
            self._submit_unique("software", lambda: build_software_payload(self.db), self.page_software.apply_data)
        elif idx == 3:
            self.page_alerts.set_loading(True)
            self._submit_unique("alerts", lambda: build_alerts_payload(self.db), self.page_alerts.apply_data)
        elif idx == 4:
            self._refresh_notes(force=bool(force))
        elif idx == 5:
            self.page_risk.set_loading(True)
            self._submit_unique("risk", lambda: build_risk_payload(self.db), self.page_risk.apply_data)
        elif idx == 6:
            self.page_abnormal.set_loading(True)
            self._submit_unique("abnormal", lambda: build_abnormal_payload(self.db), self.page_abnormal.apply_data)

    def _on_notes_save(self) -> None:
        ident = self.page_notes.get_selected_identity()
        if not ident:
            self.page_notes.show_save_result(False, "请先选择员工")
            return
        note_text = self.page_notes.get_note_text()
        device_alias_text = self.page_notes.get_device_alias_text()
        note_key = ident.get("note_key", "")
        print(
            "DEBUG:notes_save_click",
            {
                "employee_id": ident.get("employee_id", ""),
                "leader_id": ident.get("leader_id", ""),
                "device_id": ident.get("device_id", ""),
                "device_alias": device_alias_text,
                "note_length": len(note_text or ""),
            },
        )

        def do_save() -> dict[str, Any]:
            rid = self.db.upsert_device_registry_alias_and_note(
                employee_id=ident["employee_id"],
                employee_name=ident.get("employee_name", ""),
                leader_id=ident.get("leader_id", ""),
                leader_name=ident.get("leader_name", ""),
                device_id=ident.get("device_id", ""),
                device_alias=device_alias_text,
                note=note_text,
            )
            return {"ok": True, "id": rid}

        def apply(res: dict[str, Any]) -> None:
            if res.get("ok"):
                self.page_notes.show_save_result(True, "")
                self.page_notes.set_dirty(False)
                self._refresh_notes(note_key, force=True)
            else:
                self.page_notes.show_save_result(False, str(res.get("error") or ""))

        def apply_err(err: str) -> None:
            self.page_notes.show_save_result(False, err)

        self.runner.submit(do_save, apply, apply_err)

    def _on_notes_clear(self) -> None:
        ident = self.page_notes.get_selected_identity()
        self.page_notes.note.setPlainText("")
        self.page_notes.set_dirty(True)
        if not ident:
            self.page_notes.show_save_result(True, "已清空输入框")
            return
        self.page_notes.note.setEnabled(True)
        self.page_notes.note.setReadOnly(False)
        self.page_notes.note.setFocus()
        self.page_notes.show_save_result(True, "已清空输入框（未保存）")
        print(
            "DEBUG:notes_clear_click",
            {
                "employee_id": ident.get("employee_id", ""),
                "leader_id": ident.get("leader_id", ""),
                "device_id": ident.get("device_id", ""),
            },
        )
