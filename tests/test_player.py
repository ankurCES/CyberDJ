"""Threaded PlaybackService: producer fills a ring + computes spectrum off the GUI thread."""
import os
import time

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.pop("QT_PLUGIN_PATH", None)
os.environ.pop("QML2_IMPORT_PATH", None)

pytest.importorskip("PySide6")

SONG = '''import { chord, song, sound } from "walzerjs";
const kick = sound("bd*4").gain(0.85);
const bass = chord("<Am F C G>").rootNotes(2).struct("x ~ x ~").sound("bass").gain(0.22);
export default song({ title: "Player test", bpm: 124, bars: 4, seed: 1 }, { kick, bass });
'''


def _run(app, p, seconds):
    t0 = time.time()
    while time.time() - t0 < seconds:
        app.processEvents(); p._drain_to_sink(); time.sleep(0.01)


def test_playback_service_threaded(tmp_path):
    from PySide6.QtWidgets import QApplication
    app = QApplication.instance() or QApplication([])
    from app.bridge import compile_song
    from app.ui.player import PlaybackService
    song = tmp_path / "s.music.js"; song.write_text(SONG)
    c = compile_song(song, out_dir=tmp_path / "out")
    p = PlaybackService(enable_audio=False)
    try:
        p.load(c)
        assert p.tracks == ["kick", "bass"] and abs(p.loop_seconds - 4 * 4 * 60 / 124) < 0.01
        got = []
        p.position_changed.connect(lambda pos, loop: got.append(pos))
        p.play()
        _run(app, p, 2.2)
        assert p.playing
        assert got and max(got) > 0.35, got[-3:]
        assert float(p.bands.max()) > 0.01, "spectrum bands must be computed by the render thread"
        # live controls are queued commands on the render thread (must not crash / block)
        p.set_intensity(0.9); p.set_track_trim(0, 0.5); p.set_volume(0.7)
        _run(app, p, 0.3)
        # seek into the second half
        p.seek_fraction(0.5)
        _run(app, p, 0.8)
        assert max(got) > p.loop_seconds * 0.45
        # pause stops rendering; ring is flushed
        p.pause()
        n = len(got)
        _run(app, p, 0.4)
        assert len(got) <= n + 1
        p.play(); _run(app, p, 0.5); p.stop()
        assert not p.playing
    finally:
        p.shutdown()


def test_library_list_does_not_rehash(synth_dir, tmp_path, monkeypatch):
    import app.library as L
    lib = L.Library(tmp_path / "library")
    lib.add(title="Hash Test", path=synth_dir / "pop.wav", duration=24.0)
    calls = {"n": 0}
    real = L.file_hash

    def counting(p):
        calls["n"] += 1
        return real(p)

    monkeypatch.setattr(L, "file_hash", counting)
    rows = lib.list(); lib.list(); lib.list()
    assert calls["n"] == 0, "list() must use the hash stored in meta.json — never hash audio in the state loop"
    assert rows and rows[0]["hash"]
    meta = lib.cached_analysis_meta(rows[0])
    assert isinstance(meta, dict)
