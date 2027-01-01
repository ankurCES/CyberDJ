"""Entrypoint: python -m app.ui.app"""
from __future__ import annotations

import os
import sys


def main() -> int:
    from PySide6.QtWidgets import QApplication
    from app.ui.main_window import MainWindow
    app = QApplication(sys.argv)
    app.setApplicationName("CyberDJ")
    enable_audio = os.environ.get("CYBERDJ_NO_AUDIO") != "1"
    w = MainWindow(enable_audio=enable_audio)
    w.show()
    w.raise_()
    w.activateWindow()
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
