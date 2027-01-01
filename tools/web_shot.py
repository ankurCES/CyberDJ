"""Dev utility: screenshot the three.js UI (demo mode) with a real WebEngine window.

  python tools/web_shot.py out.png [--wait 4] [--w 1440] [--h 900] [--js "..."]
"""
from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

os.environ.pop("QT_QPA_PLATFORM", None)
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from PySide6.QtCore import QTimer, QUrl
from PySide6.QtWebEngineCore import QWebEnginePage
from PySide6.QtWebEngineWidgets import QWebEngineView
from PySide6.QtWidgets import QApplication


class Page(QWebEnginePage):
    def javaScriptConsoleMessage(self, level, msg, line, src):
        print(f"[js:{level.name}] {msg} ({Path(src).name}:{line})")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("out")
    ap.add_argument("--wait", type=float, default=4.0)
    ap.add_argument("--w", type=int, default=1440)
    ap.add_argument("--h", type=int, default=900)
    ap.add_argument("--js", default="")
    args = ap.parse_args()
    app = QApplication(sys.argv)
    from app.ui.web_server import UiServer
    ui_server = UiServer(ROOT / "ui-web")
    url = ui_server.start()
    v = QWebEngineView()
    page = Page(v)
    v.setPage(page)
    v.resize(args.w, args.h)
    v.load(QUrl(url))
    v.show()

    def shoot():
        if args.js:
            v.page().runJavaScript(args.js)
        QTimer.singleShot(160 if args.js else 400, lambda: (v.grab().save(args.out), print("saved", args.out), app.quit()))

    QTimer.singleShot(int(args.wait * 1000), shoot)
    QTimer.singleShot(int(args.wait * 1000) + 12000, app.quit)
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
