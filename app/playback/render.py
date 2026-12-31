"""Offline render of a compiled song (SPEC §9.1) — shared by listen-back and export."""
from __future__ import annotations

import json
from pathlib import Path

from app.bridge import CompiledSong
from app.playback.engine import WalzerEngine


def render_compiled(compiled: CompiledSong, out_wav: str | Path, loops: float = 1, tail: float = 1.5,
                    intensity: float = 1.0, engine_rate: float = 48000.0) -> Path:
    out_wav = Path(out_wav)
    e = WalzerEngine(engine_rate)
    try:
        for aid, left, right, sr in compiled.staged_samples():
            e.stage_sample(aid, left, right, sr)
        e.load(json.dumps(compiled.score))
        e.render_to_wav(str(out_wav), loops=loops, tail=tail, intensity=intensity)
    finally:
        e.close()
    return out_wav
