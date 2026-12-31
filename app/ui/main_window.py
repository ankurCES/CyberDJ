"""Main window chooser: the three.js WebEngine UI by default, classic Qt widgets as fallback.

Set CYBERDJ_CLASSIC_UI=1 to force the classic Qt window (or if WebEngine fails to start).
"""
from __future__ import annotations

import os


def MainWindow(enable_audio: bool = True):
    if os.environ.get("CYBERDJ_CLASSIC_UI") != "1":
        try:
            from app.ui.web_window import WebMainWindow
            return WebMainWindow(enable_audio=enable_audio)
        except Exception as e:  # pragma: no cover - environment dependent
            print(f"[cyberdj] three.js UI unavailable ({e}); falling back to classic Qt window")
    from app.ui.classic_window import MainWindow as ClassicMainWindow
    return ClassicMainWindow(enable_audio=enable_audio)
