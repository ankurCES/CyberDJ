import sys
from pathlib import Path

import numpy as np
import pytest
import soundfile as sf

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


@pytest.fixture(scope="session")
def synth_dir(tmp_path_factory):
    from app.analysis.synth import make_track
    d = tmp_path_factory.mktemp("synth")
    specs = {
        "house":   dict(bpm=124, root_midi=57, minor=True, drums="four_floor"),
        "boombap": dict(bpm=88, root_midi=52, minor=True, drums="boom_bap", swing=0.3, seed=2),
        "pop":     dict(bpm=100, root_midi=60, minor=False, drums="four_floor", seed=4),
        "odd":     dict(bpm=127, root_midi=53, minor=True, drums="odd", pad_on=False, seed=3),
    }
    for name, kw in specs.items():
        y, gt = make_track(seconds=24, **kw)
        sf.write(d / f"{name}.wav", y, 48000)
    return d


@pytest.fixture(scope="session")
def analyses(synth_dir):
    from app.analysis.engine import analyze_file
    out = {}
    for name in ("house", "boombap", "pop", "odd"):
        a = analyze_file(synth_dir / f"{name}.wav")
        a["source_hash"] = f"test-{name}"
        out[name] = a
    return out
