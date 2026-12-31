import json

import numpy as np
import pytest
import soundfile as sf

from app.bridge import BridgeError, compile_song
from app.playback.engine import WalzerEngine, WalzerError

SONG = '''import { chord, song, sound } from "walzerjs";
const kick = sound("bd*4").gain(0.8);
const bass = chord("<Am F C G>").rootNotes(2).struct("x ~ x ~").sound("bass").gain(0.2);
export default song({ title: "Bridge test", bpm: 124, bars: 4, seed: 1 }, { kick, bass });
'''


def test_compile_manifest_and_score(tmp_path):
    p = tmp_path / "s.music.js"; p.write_text(SONG)
    c = compile_song(p, out_dir=tmp_path / "out")
    assert c.manifest["ok"] is True
    assert [t["name"] for t in c.manifest["tracks"]] == ["kick", "bass"]
    assert len(c.manifest["assets"]) >= 1   # kick samples; the "bass" preset is synthesized
    assert c.score["version"] == 2 and c.score["bpm"] == 124 and c.score["bars"] == 4
    assert c.warnings == []


def test_engine_load_render_and_live_controls(tmp_path):
    p = tmp_path / "s.music.js"; p.write_text(SONG)
    c = compile_song(p, out_dir=tmp_path / "out")
    e = WalzerEngine(48000)
    for aid, left, right, sr in c.staged_samples():
        e.stage_sample(aid, left, right, sr)
    e.load(json.dumps(c.score))
    assert e.version == 2 and e.looping
    assert abs(e.loop_seconds - 4 * 4 * 60 / 124) < 0.01
    y = e.render(4096)
    assert y.shape == (4096, 2) and np.isfinite(y).all()
    # live controls must not crash
    e.set_intensity(0.8); e.set_track_trim(0, 0.4); e.seek(48000.0, 48000.0); e.jump(0.0); e.fade_voices()
    for cut in (0.0, 1.0):
        e.cut(cut * 48000.0)
    out = tmp_path / "out.wav"
    n = e.render_to_wav(str(out), loops=1, tail=0.5)
    y2, sr = sf.read(str(out))
    assert sr == 48000 and len(y2) == n
    assert np.abs(y2).max() > 0.05 and float(np.sqrt((y2 ** 2).mean())) > 0.01
    assert e.ended()
    e.close()


def test_compile_error_has_line_number(tmp_path):
    p = tmp_path / "bad.music.js"
    p.write_text(SONG.replace(".gain(0.8)", ".revreb(0.8)"))
    with pytest.raises(BridgeError) as ei:
        compile_song(p, out_dir=tmp_path / "out")
    assert "Line" in str(ei.value) and "revreb" in str(ei.value)


def test_engine_rejects_bad_score():
    e = WalzerEngine(48000)
    with pytest.raises(WalzerError):
        e.load('{"version": 2}')
    e.close()
