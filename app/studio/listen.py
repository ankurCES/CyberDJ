"""Fast on-device listening: audio file → everything the mashup engine needs, in about a second a song.

One small STFT for rhythm, one long STFT for harmony, numpy throughout.
"""
from __future__ import annotations

import subprocess
from pathlib import Path

import numpy as np
import scipy.fft as fft

from app.analysis.engine import _chord_hints, _key

SR = 22050
HOP = 256
N = 1024
SCHEMA = "cyberdj.groove/1"
LAG = .009          # spectral flux peaks this many seconds before the hit (measured on synthetic drums)
BANDS_HZ = ((30, 150), (200, 3000), (5000, 11000))     # where kicks, snares and hats live
# Metrical weight of each 16th in a 4/4 bar (Longuet-Higgins & Lee 1984): the downbeat is strongest.
LHL = np.array([0, -4, -3, -4, -2, -4, -3, -4, -1, -4, -3, -4, -2, -4, -3, -4])


def decode(path: str | Path, sr: int = SR, channels: int = 1) -> np.ndarray:
    """Any audio file → float32 (n,) or (n, channels), through ffmpeg."""
    p = subprocess.run(["ffmpeg", "-v", "error", "-nostdin", "-i", str(path), "-vn", "-ac", str(channels),
                        "-ar", str(sr), "-f", "f32le", "-"], capture_output=True, timeout=180)
    y = np.frombuffer(p.stdout, "<f4")
    if p.returncode != 0 or not len(y):
        raise ValueError(f"could not decode {Path(path).name}: {p.stderr.decode('utf-8', 'replace')[-200:]}")
    return y if channels == 1 else y.reshape(-1, channels)


def spectrogram(y: np.ndarray, n: int, hop: int) -> np.ndarray:
    """Centred magnitude STFT, (frames, bins)."""
    frames = np.lib.stride_tricks.sliding_window_view(np.pad(y, n // 2), n)[::hop]
    return np.abs(fft.rfft(frames * np.hanning(n).astype(np.float32), axis=1, workers=-1))


def onset_bands(mag: np.ndarray, sr: int = SR) -> tuple[np.ndarray, np.ndarray]:
    """Spectral flux: (all bands, per kick/snare/hat band). Log-compressed, half-wave rectified."""
    freqs = np.fft.rfftfreq((mag.shape[1] - 1) * 2, 1 / sr)
    lg = np.log1p(30 * mag)
    flux = np.maximum(0, np.diff(lg, axis=0, prepend=lg[:1]))
    edges = np.unique(np.searchsorted(freqs, np.geomspace(30, sr / 2 * .98, 33)))
    full = (np.add.reduceat(flux, edges[:-1], axis=1) / np.diff(edges)).mean(1)
    bands = np.stack([flux[:, (freqs >= lo) & (freqs < hi)].mean(1) for lo, hi in BANDS_HZ])
    return full, bands / (np.percentile(bands, 98, axis=1, keepdims=True) + 1e-6)


def beat_grid(env: np.ndarray, duration: float) -> tuple[np.ndarray, float, bool]:
    """Beat times, BPM, and whether the song runs on a machine-steady clock."""
    import librosa
    fps = SR / HOP
    # Tempo: autocorrelation at the beat, two beats and a bar, leaning towards a walking pace (log-normal prior).
    n = 2 ** int(np.ceil(np.log2(2 * len(env))))
    ac = np.fft.irfft(np.abs(np.fft.rfft(env - env.mean(), n)) ** 2)[:len(env)]
    cand = np.geomspace(55, 200, 400)
    lag = 60 * fps / cand
    s = sum(w * np.interp(m * lag, np.arange(len(ac)), ac) for m, w in ((1, 1), (2, .6), (4, .6)))
    s = s * np.exp(-.5 * (np.log2(cand / 108) / .8) ** 2)
    _, fr = librosa.beat.beat_track(onset_envelope=env, sr=SR, hop_length=HOP, bpm=float(cand[s.argmax()]),
                                    tightness=120, trim=False)
    if len(fr) < 8:
        raise ValueError("no steady beat found")
    k = np.arange(len(fr))
    period, phase = np.polyfit(k, fr, 1)
    med = float(np.median(np.diff(fr)))
    if abs(period - med) > .04 * med:          # the tracker slipped a beat somewhere: trust the median gap
        period = med
    t = np.arange(len(env))
    sm = np.convolve(env, [.25, .5, .25], "same")
    for width, steps in ((.02, 161), (.0015, 61)):        # comb search, coarse then fine
        ps = period * (1 + np.linspace(-width, width, steps))
        best = (-1.0, period, phase)
        for p in ps:
            off = np.linspace(0, p, 48, endpoint=False)
            grid = off[:, None] + p * np.arange(int((len(env) - p) // p))[None]
            s = np.interp(grid, t, sm).mean(1)
            i = int(s.argmax())
            if s[i] > best[0]:
                best = (float(s[i]), float(p), float(off[i]))
        _, period, phase = best
    on_grid = np.interp(phase + period * np.arange(int((len(env) - phase) // period)), t, sm).mean()
    tracked = np.interp(fr, t, sm).mean()
    steady = bool(on_grid > .72 * tracked)
    if steady:
        beats = (phase + period * np.arange(int((len(env) - phase) // period))) / fps + LAG
    else:
        beats = fr / fps + LAG
        period = float(np.median(np.diff(fr)))
    bpm = 60 * fps / period
    while bpm >= 150:                          # felt pulse: keep every other beat
        beats, bpm = beats[::2], bpm / 2
    while bpm < 70:
        mid = (beats[:-1] + beats[1:]) / 2
        beats, bpm = np.sort(np.concatenate([beats, mid])), bpm * 2
    return beats[beats < duration], float(bpm), steady


def chroma(y: np.ndarray, tuning: float | None = None) -> tuple[np.ndarray, float, float]:
    """(frames, 12) pitch-class energy, tuning in semitones from A440, seconds per frame."""
    n, hop = 8192, 2048
    mag = spectrogram(y, n, hop)
    freqs = np.fft.rfftfreq(n, 1 / SR)
    lo, hi = np.searchsorted(freqs, (65, 2100))
    m = mag[:, lo:hi]
    if tuning is None:                         # spectral peaks, parabolic interpolation, circular mean
        mid = m[:, 1:-1]
        pk = (mid > m[:, :-2]) & (mid > m[:, 2:]) & (mid > m.max(1, keepdims=True) * .1)
        r, c = np.nonzero(pk)
        a, b, d = m[r, c], m[r, c + 1], m[r, c + 2]
        f = (c + 1 + lo + .5 * (a - d) / (a - 2 * b + d + 1e-9)) * SR / n
        dev = 12 * np.log2(f / 440)
        tuning = float(np.angle(np.sum(b * np.exp(2j * np.pi * dev))) / (2 * np.pi)) if len(f) else 0.0
    midi = 69 + 12 * np.log2(freqs[lo:hi] / 440) - tuning
    w = np.exp(-.5 * (((midi[:, None] - np.arange(12)[None] + 6) % 12 - 6) / .28) ** 2)
    w *= np.exp(-.5 * ((midi - 62) / 15) ** 2)[:, None]         # voice and chord range counts most
    with np.errstate(all="ignore"):            # Accelerate raises false floating-point flags in matmul
        c = np.sqrt(m) @ w
    c -= c.min(1, keepdims=True)
    return (c / (c.sum(1, keepdims=True) + 1e-9)).astype(np.float32), tuning, hop / SR


def sync(x: np.ndarray, times: np.ndarray, spf: float) -> np.ndarray:
    """Average rows of x between consecutive times."""
    i = np.clip((times / spf).astype(int), 0, len(x) - 1)
    cs = np.concatenate([np.zeros((1, x.shape[1])), np.cumsum(x, 0)])
    j = np.maximum(i[1:], i[:-1] + 1)
    return (cs[j] - cs[i[:-1]]) / (j - i[:-1])[:, None]


def syncopation(hits) -> float:
    """Longuet-Higgins & Lee: each onset that leaves a stronger position silent adds the difference."""
    on = [i for i, h in enumerate(hits) if h > 0]
    total = 0
    for a, b in zip(on, on[1:] + [on[0] + 16] if on else []):
        rests = [LHL[j % 16] for j in range(a + 1, b)]
        if rests and max(rests) > LHL[a]:
            total += max(rests) - LHL[a]
    return float(total)


def groove(bands: np.ndarray, beats: np.ndarray, phase: int) -> dict:
    """16-step onset profile per band, and how early or late each step is really played."""
    fps = SR / HOP
    b = beats[phase:]
    bars = (len(b) - 1) // 4
    steps = (np.interp(np.arange(bars * 16 + 1) / 4, np.arange(len(b)), b) - LAG) * fps
    gap = float(np.median(np.diff(steps)))
    look = np.linspace(-.45, .45, 19)
    pos = steps[:-1, None] + look[None] * gap
    v = np.stack([np.interp(pos, np.arange(bands.shape[1]), x) for x in bands])    # band, step, offset
    amp, off = v.max(2), look[v.argmax(2)]
    amp, off = amp.reshape(3, bars, 16), off.reshape(3, bars, 16)
    prof = amp.mean(1)
    prof = (prof - prof.min(1, keepdims=True)) / (np.ptp(prof, axis=1, keepdims=True) + 1e-6)
    w = np.maximum(0, amp - .35)
    late = (w * off).sum((0, 1)) / (w.sum((0, 1)) + 1e-6)
    conf = np.clip(w.sum((0, 1)) / (.15 * bars), 0, 1)
    late = (late - late[[0, 4, 8, 12]].mean()) * conf
    hits = [(p > .45).astype(int) for p in prof]
    # Swing 0..1 (1 = full triplet), on 16ths or on 8ths, whichever the song uses. Swung 8ths fall between steps.
    off8 = np.interp((np.arange(bars * 4)[:, None] * 4 + np.linspace(1.8, 2.9, 23)) , np.arange(len(steps)), steps)
    bump = np.interp(off8, np.arange(bands.shape[1]), bands[1:].mean(0)).mean(0)
    s8 = (np.linspace(1.8, 2.9, 23)[bump.argmax()] - 2) / .667 if bump.max() > 1.5 * np.median(bands[1:]) else 0
    swing = float(np.clip(max(late[1::2].mean() / .333, s8), 0, 1))
    return {"profile": prof.round(3).tolist(), "late": late.round(3).tolist(), "swing": round(swing, 3),
            "syncopation": round(float(np.mean([syncopation(h) for h in hits[:2]])), 2)}


def listen(path: str | Path) -> dict:
    y = decode(path)
    duration = len(y) / SR
    if duration < 8:
        raise ValueError("too short to remix (under 8 seconds)")
    mag = spectrogram(y, N, HOP)
    freqs = np.fft.rfftfreq(N, 1 / SR)
    full, bands = onset_bands(mag)
    beats, bpm, steady = beat_grid(full, duration)
    c, tuning, spf = chroma(y)
    cb = sync(c, beats, spf)

    # Downbeat: kicks land there, snares land one beat later, and chords change there.
    fr = np.clip(((beats[:-1] - LAG) * SR / HOP).astype(int), 0, len(full) - 1)
    at = np.stack([np.max([x[np.clip(fr + d, 0, len(x) - 1)] for d in range(-2, 4)], axis=0) for x in bands])
    change = np.concatenate([[0], np.linalg.norm(np.diff(cb, axis=0), axis=1)])
    z = lambda x: (x - x.mean()) / (x.std() + 1e-6)
    kick, snare, change = z(at[0]), z(at[1]), z(change)
    phase = int(np.argmax([kick[p::4].mean() + kick[(p + 2) % 4::4].mean() * .3 + change[p::4].mean() * 1.5
                           + .5 * (snare[(p + 1) % 4::4].mean() + snare[(p + 3) % 4::4].mean()) for p in range(4)]))

    power = mag ** 2
    bar_db = 10 * np.log10(sync(np.stack([power[:, (freqs >= lo) & (freqs < hi)].sum(1)
                                          for lo, hi in ((20, 200), (200, 3000), (3000, 11000))], 1),
                                beats[phase::4], HOP / SR) + 1e-9)
    return {"schema": SCHEMA, "duration_s": round(duration, 2), "bpm": round(bpm, 2), "steady": steady,
            "beats": beats.round(4).tolist(), "phase": phase, "tuning": round(tuning, 3),
            "chroma": cb.round(4).tolist(), "bar_db": bar_db.round(1).tolist(), "groove": groove(bands, beats, phase),
            "key": {k: v for k, v in _key(c.mean(0), None, _chord_hints(c.T, spf)).items() if k != "chroma_mean"}}


def _pitch(y: np.ndarray, hop: int = 441) -> tuple[np.ndarray, np.ndarray]:
    """Sung pitch every 20 ms as MIDI (0 = no clear pitch), by normalised autocorrelation; and frame level."""
    n = 2048
    fr = np.lib.stride_tricks.sliding_window_view(np.pad(y, (n // 2, n)), n)[::hop]
    ac = fft.irfft(np.abs(fft.rfft(fr, 2 * n, axis=1, workers=-1)) ** 2, axis=1, workers=-1)[:, :n // 2]
    sq = np.cumsum(np.pad(fr ** 2, ((0, 0), (1, 0))), axis=1)
    lag = np.arange(n // 2)
    norm = ac * 2 / (sq[:, n - lag] + sq[:, -1:] - sq[:, lag] + 1e-6)
    lo, hi = SR // 800, SR // 75
    part = norm[:, lo:hi]
    first = (part > .88 * part.max(1, keepdims=True)) & (part >= np.pad(part, ((0, 0), (1, 0)))[:, :-1]) \
        & (part >= np.pad(part, ((0, 0), (0, 1)))[:, 1:])
    i = first.argmax(1)
    level = np.sqrt(sq[:, -1] / n)
    clear = part[np.arange(len(part)), i] > .7
    return np.where(clear & (level > .01), 69 + 12 * np.log2(SR / (i + lo) / 440), 0), level


def listen_voice(voice: str | Path, bed: str | Path, a: dict) -> dict:
    """What the singer does on every beat, and the harmony of the music without them."""
    v, bed = decode(voice), decode(bed)
    n = len(v)
    beats = np.asarray(a["beats"])
    at = np.clip((beats * SR).astype(int), 0, n - 1)
    db = lambda x: 10 * np.log10(np.add.reduceat(x[:n] ** 2, at)[:-1] / np.maximum(1, np.diff(at)) + 1e-9)
    vdb, bdb = db(v), db(bed)
    loud = float(np.percentile(vdb, 92))
    act = np.clip((vdb - (loud - 24)) / 16, 0, 1) if loud > -45 else np.zeros_like(vdb)
    vc, _, spf = chroma(v, a["tuning"])
    bc, _, _ = chroma(bed, a["tuning"])
    midi, _ = _pitch(v)
    edge = np.interp(np.arange((len(beats) - 1) * 4 + 1) / 4, np.arange(len(beats)), beats) * SR / 441
    steps = []
    for x, y in zip(edge[:-1].astype(int), edge[1:].astype(int)):
        m = midi[x:y][midi[x:y] > 0]
        steps.append(round(float(np.median(m)), 1) if len(m) > (y - x) * .5 else 0)
    return {"act": act.round(2).tolist(), "chroma": sync(vc, beats, spf).round(4).tolist(),
            "bed": sync(bc, beats, spf).round(4).tolist(), "midi": steps, "bed_beat_db": bdb.round(1).tolist(),
            "voice_db": round(loud, 1), "bed_db": round(float(np.percentile(bdb, 80)), 1)}
