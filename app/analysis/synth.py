"""Synthetic tracks with known ground truth — the analysis tests' only fixture source."""
from __future__ import annotations

import numpy as np

SR = 48000
NOTE_FREQ = lambda midi: 440.0 * 2 ** ((midi - 69) / 12)


def _env(n: int, attack: float, decay: float, sr: int = SR) -> np.ndarray:
    t = np.arange(n) / sr
    return np.minimum(t / max(attack, 1e-4), 1.0) * np.exp(-t / max(decay, 1e-4))


def kick(sr: int = SR, length: float = 0.28) -> np.ndarray:
    n = int(length * sr); t = np.arange(n) / sr
    f = 45 + 90 * np.exp(-t * 28)
    return (np.sin(2 * np.pi * np.cumsum(f) / sr) * _env(n, 0.001, 0.09, sr)).astype(np.float32)


def snare(sr: int = SR, length: float = 0.18, rng=None) -> np.ndarray:
    rng = rng or np.random.default_rng(7)
    n = int(length * sr); t = np.arange(n) / sr
    noise = rng.standard_normal(n).astype(np.float32)
    # rough band-pass 180–6000 Hz by spectral shaping
    spec = np.fft.rfft(noise); freqs = np.fft.rfftfreq(n, 1 / sr)
    spec *= ((freqs > 180) & (freqs < 6000))
    body = np.fft.irfft(spec, n).astype(np.float32)
    tone = np.sin(2 * np.pi * 190 * t).astype(np.float32) * 0.4
    return ((body / (np.abs(body).max() + 1e-9) + tone) * _env(n, 0.001, 0.05, sr)).astype(np.float32)


def hat(sr: int = SR, length: float = 0.05, rng=None) -> np.ndarray:
    rng = rng or np.random.default_rng(11)
    n = int(length * sr)
    noise = rng.standard_normal(n).astype(np.float32)
    spec = np.fft.rfft(noise); freqs = np.fft.rfftfreq(n, 1 / sr)
    spec *= (freqs > 6500)
    out = np.fft.irfft(spec, n).astype(np.float32)
    return (out / (np.abs(out).max() + 1e-9) * _env(n, 0.0005, 0.012, sr)).astype(np.float32)


def bass_note(freq: float, dur: float, sr: int = SR) -> np.ndarray:
    n = int(dur * sr); t = np.arange(n) / sr
    saw = 2 * (t * freq % 1.0) - 1
    lp = np.convolve(saw, np.ones(64) / 64, mode="same")
    return (lp * _env(n, 0.004, dur * 0.7, sr)).astype(np.float32)


def pad(freqs, dur: float, sr: int = SR) -> np.ndarray:
    n = int(dur * sr); t = np.arange(n) / sr
    out = np.zeros(n, dtype=np.float32)
    for f in freqs:
        out += np.sin(2 * np.pi * f * t).astype(np.float32) + 0.3 * np.sin(2 * np.pi * 2 * f * t).astype(np.float32)
    env = np.minimum(1, t / 0.05) * np.minimum(1, (dur - t) / 0.05).clip(0, 1)
    return (out / max(len(freqs), 1) * env).astype(np.float32)


def _mix_into(buf: np.ndarray, sample: np.ndarray, start: int, gain: float = 1.0) -> None:
    end = min(start + len(sample), len(buf))
    if end > start:
        buf[start:end] += gain * sample[: end - start]


def make_track(*, bpm: float, root_midi: int, minor: bool = True, seconds: float = 24.0,
               drums: str = "four_floor", bass: bool = True, pad_on: bool = True,
               sr: int = SR, seed: int = 1, swing: float = 0.0) -> tuple[np.ndarray, dict]:
    """Render a stereo float32 track. Returns (audio[n,2], ground_truth dict).

    drums: "four_floor" (kick every beat, snare on 2 & 4, 8th hats) | "boom_bap"
    (kick 1 & 2-and, snare 2 & 4) | "none" (harmony only) | "odd" (7/8-ish, no backbeat).
    """
    rng = np.random.default_rng(seed)
    n = int(seconds * sr)
    buf = np.zeros(n, dtype=np.float32)
    beat = 60.0 / bpm
    bar = 4 * beat
    k, s, h = kick(sr), snare(sr, rng=rng), hat(sr, rng=rng)
    scale = [0, 2, 3, 5, 7, 8, 10] if minor else [0, 2, 4, 5, 7, 9, 11]
    prog = [0, 5, 3, 4] if minor else [0, 4, 5, 3]  # i–VI–iv–v-ish / I–IV–V–vi-ish
    n_bars = int(seconds / bar)
    for b in range(n_bars):
        t0 = b * bar
        start = int(t0 * sr)
        if drums == "four_floor":
            for i in range(4):
                _mix_into(buf, k, int((t0 + i * beat) * sr), 0.9)
            for i in (1, 3):
                _mix_into(buf, s, int((t0 + i * beat) * sr), 0.35)
            for i in range(8):
                pos = t0 + i * beat / 2 + (swing * beat / 4 if i % 2 else 0)
                _mix_into(buf, h, int(pos * sr), 0.18)
        elif drums == "boom_bap":
            for pos, g in ((0, 0.9), (1.5 * beat, 0.8), (2.25 * beat, 0.7)):
                _mix_into(buf, k, int((t0 + pos) * sr), g)
            for i in (1, 3):
                _mix_into(buf, s, int((t0 + i * beat) * sr), 0.4)
            for i in range(8):
                pos = t0 + i * beat / 2 + (swing * beat / 4 if i % 2 else 0)
                _mix_into(buf, h, int(pos * sr), 0.15)
        elif drums == "odd":
            for i, pos in enumerate((0, 0.75, 1.5, 2.25, 2.75)):  # syncopated, no backbeat
                _mix_into(buf, k, int((t0 + pos * beat) * sr), 0.85)
            for i in (0.5, 1.25, 2.0, 3.25):
                _mix_into(buf, h, int((t0 + i * beat) * sr), 0.2)
        if bass:
            deg = scale[prog[b % 4] % 7]
            f = NOTE_FREQ(root_midi - 24 + deg)
            _mix_into(buf, bass_note(f, beat * 0.9), int((t0 + 0.0) * sr), 0.5)
            _mix_into(buf, bass_note(f, beat * 0.9), int((t0 + 2 * beat) * sr), 0.45)
        if pad_on:
            d = prog[b % 4] % 7
            tones = [scale[d], scale[(d + 2) % 7] + (12 if d + 2 > 6 else 0), scale[(d + 4) % 7] + (12 if d + 4 > 6 else 0)]
            chord = pad([NOTE_FREQ(root_midi + t) for t in tones], bar)
            _mix_into(buf, chord, start, 0.25)
    y = np.stack([buf, buf * 0.94], axis=1)
    peak = np.abs(y).max()
    if peak > 0.9:
        y *= 0.9 / peak
    gt = {"bpm": bpm, "root_midi": root_midi, "minor": minor, "seconds": seconds,
          "drums": drums, "swing": swing, "bars": n_bars}
    return y.astype(np.float32), gt
