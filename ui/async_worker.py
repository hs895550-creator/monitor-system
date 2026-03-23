from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Callable

from PySide6.QtCore import QObject, QRunnable, QThreadPool, Signal, Slot


class WorkerSignals(QObject):
    result = Signal(object)
    error = Signal(str)
    finished = Signal()


@dataclass
class Worker(QRunnable):
    fn: Callable[[], Any]

    def __post_init__(self):
        super().__init__()
        self.signals = WorkerSignals()

    @Slot()
    def run(self):
        try:
            out = self.fn()
            try:
                self.signals.result.emit(out)
            except RuntimeError:
                pass
        except Exception as e:
            try:
                self.signals.error.emit(str(e))
            except RuntimeError:
                pass
        finally:
            try:
                self.signals.finished.emit()
            except RuntimeError:
                pass


class AsyncRunner(QObject):
    def __init__(self, parent: QObject | None = None):
        super().__init__(parent)
        self.pool = QThreadPool.globalInstance()
        self._active: set[int] = set()
        self._keepalive: dict[int, Worker] = {}

    def submit(self, fn: Callable[[], Any], on_result: Callable[[Any], None], on_error: Callable[[str], None] | None = None) -> Worker:
        w = Worker(fn=fn)
        w.signals.result.connect(on_result)
        if on_error is not None:
            w.signals.error.connect(on_error)
        wid = id(w)
        self._active.add(wid)
        self._keepalive[wid] = w

        def _cleanup():
            self._active.discard(wid)
            self._keepalive.pop(wid, None)

        w.signals.finished.connect(_cleanup)
        self.pool.start(w)
        return w
