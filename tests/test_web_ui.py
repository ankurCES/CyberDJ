"""Offscreen WebEngine bridge test: the three.js page loads, connects over QWebChannel,
receives state, and round-trips a command to Python."""
import os
import threading
import time

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.pop("QT_PLUGIN_PATH", None)
os.environ.pop("QML2_IMPORT_PATH", None)

pytest.importorskip("PySide6")


def _js(app, w, code, timeout=20.0):
    ev = threading.Event(); out = {}
    w.view.page().runJavaScript(code, lambda r: (out.__setitem__("v", r), ev.set()))
    t0 = time.time()
    while not ev.is_set() and time.time() - t0 < timeout:
        app.processEvents(); time.sleep(0.02)
    return out.get("v")


def test_web_window_bridge_roundtrip(tmp_path, monkeypatch):
    monkeypatch.setenv("CYBERDJ_DATA_DIR", str(tmp_path / "data"))
    from PySide6.QtWidgets import QApplication
    app = QApplication.instance() or QApplication([])
    from app.ui.web_window import WebMainWindow
    w = WebMainWindow(enable_audio=False)
    w.resize(1280, 800); w.show()
    try:
        deadline = time.time() + 45
        ready = False
        while time.time() < deadline and not ready:
            app.processEvents(); time.sleep(0.05)
            ready = bool(_js(app, w, "!!window.__cyberdj_ready", timeout=5))
        assert ready, "three.js page never became ready"
        # state arrived over the channel
        state = _js(app, w, "JSON.stringify(window.__cyberdj_state || {})")
        assert state and "llm" in state and "profile" in state and "spectrum" in state
        # the backlog handshake delivered the boot log lines
        log = _js(app, w, "document.getElementById('chat-log').textContent")
        assert "CyberDJ ready" in log and "Skills registry" in log
        # command round-trip: mood pad → Python
        _js(app, w, "backend.cmd('mood', JSON.stringify({v: 0.5, a: -0.5})); 'ok'")
        t0 = time.time()
        while time.time() - t0 < 5 and not w._mood["touched"]:
            app.processEvents(); time.sleep(0.02)
        assert w._mood["touched"] and abs(w._mood["v"] - 0.5) < 1e-6
        # skills list rendered in the modal body (33 builtin rows)
        n = _js(app, w, "document.querySelectorAll('#skills-body .skill').length")
        assert n is not None and int(n) >= 33
        from app.skills.registry import load_builtin
        assert f"{len(load_builtin())} builtin" in _js(app, w, "document.getElementById('skills-count').textContent")
    finally:
        w.close()
