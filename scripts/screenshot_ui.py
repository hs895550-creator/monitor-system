from __future__ import annotations

import os
from pathlib import Path

from PySide6.QtGui import QImage, QPainter
from PySide6.QtWidgets import QApplication
from PySide6.QtCore import QTimer

from boss_app import _get_db_path
from services.db import Db
from ui.main_window import MainWindow


def main() -> int:
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    out_dir = Path(__file__).resolve().parents[1] / "screenshots"
    out_dir.mkdir(parents=True, exist_ok=True)

    app = QApplication([])
    db = Db(db_path=_get_db_path(), leader_id=None)
    w = MainWindow(db=db, window_title="金泰监控管理端 - 老板端")
    w.resize(1400, 860)
    w.show()

    def _save_ppm(img: QImage, out_path: Path) -> None:
        rgb = img.convertToFormat(QImage.Format_RGB888)
        w2 = rgb.width()
        h2 = rgb.height()
        header = f"P3\n{w2} {h2}\n255\n"
        lines = [header]
        for y in range(h2):
            row = []
            for x in range(w2):
                c = rgb.pixelColor(x, y)
                row.append(f"{c.red()} {c.green()} {c.blue()}")
            lines.append(" ".join(row) + "\n")
        out_path.write_text("".join(lines), encoding="utf-8")

    def shot(name: str):
        img = QImage(w.size(), QImage.Format_ARGB32)
        img.fill(0)
        p = QPainter(img)
        try:
            w.render(p)
        finally:
            p.end()
        _save_ppm(img, out_dir / name)

    def step1():
        w.nav.setCurrentRow(2)
        w.refresh_current_page(force=True)
        QTimer.singleShot(1200, step2)

    def step2():
        shot("software.ppm")
        app.quit()

    QTimer.singleShot(200, step1)
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
