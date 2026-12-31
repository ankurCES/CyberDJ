"""Offscreen UI smoke test for the classic Qt window: builds, full generate flow wires deck/lanes/chat."""
import os
import time

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.pop("QT_PLUGIN_PATH", None)
os.environ.pop("QML2_IMPORT_PATH", None)

pytest.importorskip("PySide6")

from tests.test_remix_agent import REMIX_REPLY  # noqa: E402


@pytest.fixture()
def app_env(tmp_path, monkeypatch):
    monkeypatch.setenv("CYBERDJ_DATA_DIR", str(tmp_path / "data"))
    from PySide6.QtWidgets import QApplication
    app = QApplication.instance() or QApplication([])
    return app


def test_window_builds_and_generates(app_env, tmp_path, synth_dir, analyses, monkeypatch):
    from app.llm.fake import FakeClient
    import app.llm.client as client_mod
    monkeypatch.setattr(client_mod, "LLMClient", lambda: FakeClient([REMIX_REPLY]))
    from app.ui.classic_window import MainWindow
    w = MainWindow(enable_audio=False)
    w.resize(1280, 860)
    assert w.skills_table.rowCount() >= 33
    # show the source deck from a real analysis
    w.source_wav = synth_dir / "house.wav"
    w.analysis = analyses["house"]
    w.source_deck.set_source(w.source_wav, w.analysis, title="house")
    app_env.processEvents()
    # ask the DJ in remix mode
    w.mode_combo.setCurrentText("remix")
    w.bars_spin.setValue(4)          # the scripted song is 4 bars
    w.ask_edit.setText("remix this track")
    w.generate()
    deadline = time.time() + 120
    while time.time() < deadline and w.compiled is None:
        app_env.processEvents()
        time.sleep(0.05)
    assert w.compiled is not None, w.chat_log.toPlainText()[-500:]
    assert w.player.tracks and len(w.player.tracks) == 6
    text = w.chat_log.toPlainText()
    assert "SONG: Slice Remix" in text and "listen-back bpm: PASS" in text
    assert w.song_deck.peaks is not None
    app_env.processEvents()
    # live controls are wired
    w.intensity.setValue(80); w.volume.setValue(90)
    w.lanes.trim_changed.emit(0, 0.5)
    w.player.seek_fraction(0.5)
    w.player.play()
    for _ in range(10):
        app_env.processEvents(); time.sleep(0.02)
    w.player.stop()
    # mood pad + taste profile
    w.mood_pad.set_mood(-0.6, 0.6)
    assert w.mood_pad.touched and w.mood_pad.value() == (-0.6, 0.6)
    w.like_btn.click()
    assert w.profile.counts()["likes"] == 1
    assert "Taste profile" in w.taste_label.text()
    pix = w.grab()
    assert pix.width() == 1280
    w.close()
