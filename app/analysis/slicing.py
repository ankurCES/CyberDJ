"""Remix slicing (SPEC §9.4): cut the analysed source on phrase lines/onsets into staged samples."""
from __future__ import annotations

from pathlib import Path

import numpy as np
import soundfile as sf

from app.analysis.engine import load_audio

SR = 48000


def make_slices(audio_path: str | Path, analysis: dict, out_dir: str | Path,
                max_slices: int = 12, slice_bars: int = 2) -> list[dict]:
    """Cut the source into loop-friendly slices (default 2 bars at the source tempo).

    Prefers downbeats from the analysis; falls back to even time slices. Writes
    `<out_dir>/<id>.wav` (48 kHz float32) and returns the manifest list:
    [{id, file, t0, t1, bars, rms_db, centroid_hz}]
    """
    y, sr = load_audio(audio_path)               # 48 kHz stereo float32
    out = Path(out_dir); out.mkdir(parents=True, exist_ok=True)
    bpm = float(analysis["tempo"]["folded_bpm"])
    beat = 60.0 / max(bpm, 20.0)
    bar = 4 * beat
    dur = len(y) / sr
    downbeats = [t for t in analysis["beats"].get("downbeats_s", []) if 0 <= t < dur - bar]
    bounds: list[float] = []
    if len(downbeats) >= 2:
        step = max(1, int(round(slice_bars * bar / max(beat, 1e-6) / 4)))  # downbeats are per bar
        bounds = downbeats[::step]
    if len(bounds) < 2:
        bounds = [round(i * slice_bars * bar, 3) for i in range(int(dur // (slice_bars * bar)))]
    if len(bounds) < 2:
        bounds = [0.0, max(0.5, dur - 0.1)]
    # cap the count, keep the first N evenly spread over the track
    if len(bounds) > max_slices:
        idx = np.linspace(0, len(bounds) - 1, max_slices + 1).astype(int) if False else None
        keep = sorted(set(np.linspace(0, len(bounds) - 1, max_slices).astype(int).tolist()))
        bounds = [bounds[i] for i in keep]
    manifest: list[dict] = []
    for i, t0 in enumerate(bounds[:-1] if len(bounds) > 1 else []):
        # explicit end: the next bound, or end of track minus a hair
        t1 = bounds[i + 1] if i + 1 < len(bounds) else min(dur, bounds[-1] + slice_bars * bar)
        if t1 - t0 < 0.25 or t0 >= dur - 0.25:
            continue
        s0, s1 = int(t0 * sr), min(len(y), int(t1 * sr))
        seg = y[s0:s1]
        if len(seg) < int(0.25 * sr):
            continue
        sid = f"slice_{len(manifest) + 1:03d}"
        sf.write(out / f"{sid}.wav", seg, sr, subtype="FLOAT")
        mono = seg.mean(axis=1)
        rms_db = float(20 * np.log10(np.sqrt(np.mean(mono ** 2)) + 1e-9))
        spec = np.abs(np.fft.rfft(mono[: min(len(mono), sr * 2)]))
        freqs = np.fft.rfftfreq(min(len(mono), sr * 2), 1 / sr)
        centroid = float((spec * freqs).sum() / (spec.sum() + 1e-9))
        manifest.append({"id": sid, "file": f"{sid}.wav", "t0": round(t0, 2), "t1": round(t1, 2),
                         "bars": slice_bars, "rms_db": round(rms_db, 1), "centroid_hz": round(centroid)})
    return manifest
