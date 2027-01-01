"""Stems and time-warping, all on device.

Voice: the neural isolator that ships with macOS (native/stems.swift), a few seconds per song.
Music and drums: what is left, split into sustained and percussive sound by median filtering (Fitzgerald 2010).
warp(): phase vocoder with identity phase locking (Laroche & Dolson 1999) that follows any beat map.
"""
from __future__ import annotations

import hashlib
import os
import subprocess
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import numpy as np
import scipy.fft as fft
import soundfile as sf
from scipy.ndimage import median_filter
from scipy.signal import resample

from app.paths import ROOT, data_dir
from app.studio.listen import decode

SR = 44100
N, H = 2048, 512
WIN = np.hanning(N + 1)[:-1].astype(np.float32)


def _isolator() -> Path | None:
    """Build the Swift helper once per source version. None where macOS or its compiler is missing."""
    src = ROOT / "native" / "stems.swift"
    out = data_dir() / "bin" / f"stems-{hashlib.sha256(src.read_bytes()).hexdigest()[:10]}"
    if not out.exists():
        out.parent.mkdir(exist_ok=True)
        tmp = out.with_suffix(f".{os.getpid()}")
        try:
            subprocess.run(["swiftc", "-O", str(src), "-o", str(tmp)], check=True, capture_output=True, timeout=180)
            tmp.rename(out)
        except (OSError, subprocess.SubprocessError):
            return None
    return out


def _centre_voice(y: np.ndarray) -> np.ndarray:
    """Fallback without the neural model: keep what both channels share, in the voice range."""
    X = _stft(y)
    l, r = X[..., 0], X[..., 1]
    shared = 2 * np.abs(l * np.conj(r)) / (np.abs(l) ** 2 + np.abs(r) ** 2 + 1e-9)
    f = np.fft.rfftfreq(N, 1 / SR)
    return _istft(X * (shared ** 8 * ((f > 180) & (f < 7000)))[..., None], len(y))


def split_voice(audio: str | Path, folder: str | Path) -> tuple[Path, Path]:
    """Write voice.flac and bed.flac (everything else) for a song: 44.1 kHz stereo, aligned to the sample."""
    vf, bf = Path(folder) / "voice.flac", Path(folder) / "bed.flac"
    if vf.exists() and bf.exists():
        return vf, bf
    y = decode(audio, SR, 2)
    voice, tool = None, _isolator()
    if tool:
        with tempfile.TemporaryDirectory() as d:
            sf.write(f"{d}/in.wav", y, SR, subtype="PCM_16")
            p = subprocess.run(["nice", "-n", "5", str(tool), f"{d}/in.wav", f"{d}/v.f32"], capture_output=True, timeout=300)
            if p.returncode == 0:
                voice = np.fromfile(f"{d}/v.f32", "<f4").reshape(-1, 2)[:len(y)]
    if voice is None or len(voice) != len(y):
        voice = _centre_voice(y)
    for f, x in ((vf, voice), (bf, y - voice)):
        sf.write(str(f) + ".part", np.clip(x * .7, -1, 1), SR, format="FLAC", subtype="PCM_16")   # .7: headroom
        Path(str(f) + ".part").rename(f)
    return vf, bf


def _stft(y: np.ndarray) -> np.ndarray:
    pad = np.pad(y, ((N // 2, N), (0, 0)))
    fr = np.lib.stride_tricks.sliding_window_view(pad, N, axis=0)[::H]      # frames, channels, N
    return fft.rfft(fr * WIN, axis=-1, workers=-1).transpose(0, 2, 1)       # frames, bins, channels


def _ola(spec: np.ndarray) -> np.ndarray:
    """Overlap-add (frames, bins, channels); frame k is centred on sample k*H."""
    fr = fft.irfft(spec, N, axis=1, workers=-1).astype(np.float32) * WIN[None, :, None]
    q = N // H
    out = np.zeros((len(fr) * H + N, spec.shape[2]), np.float32)
    for g in range(q):                          # every q-th frame sits end to end, so each pass is one copy
        part = fr[g::q].reshape(-1, spec.shape[2])
        out[g * H:g * H + len(part)] += part
    return out[N // 2:] / 1.5                   # hann² at 75 % overlap sums to 1.5


def _istft(spec: np.ndarray, length: int) -> np.ndarray:
    y = _ola(spec)[:length]
    return np.pad(y, ((0, length - len(y)), (0, 0)))


def _median(x: np.ndarray, size: tuple[int, int], parts: int = 4) -> np.ndarray:
    """median_filter in threads (it releases the GIL), in overlapping slabs so the result is identical."""
    p, e = size[0] // 2, np.linspace(0, len(x), parts + 1).astype(int)

    def slab(i: int) -> np.ndarray:
        lo, hi = max(0, e[i] - p), min(len(x), e[i + 1] + p)
        return median_filter(x[lo:hi], size)[e[i] - lo:e[i + 1] - lo]
    with ThreadPoolExecutor(parts) as ex:
        return np.concatenate(list(ex.map(slab, range(parts))))


def split_drums(y: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """(sustained, percussive) parts of an instrumental."""
    X = _stft(y)
    mag = np.abs(X).mean(2)
    tonal = _median(mag, (17, 1))
    hits = _median(mag, (1, 23))
    m = (tonal ** 2 / (tonal ** 2 + hits ** 2 + 1e-9))[..., None]
    music = _istft(X * m, len(y))
    return music, y - music


def read_span(y: np.ndarray, a: float, b: float) -> np.ndarray:
    """Samples a..b (may run past either end; silence there)."""
    a, b = int(a), int(b)
    return np.pad(y[max(0, a):max(0, b)], ((max(0, -a), max(0, b - max(len(y), a))), (0, 0)))


def warp(y: np.ndarray, src: np.ndarray, dst: np.ndarray, semitones: float = 0.0, tail: float = .04) -> np.ndarray:
    """Play y so that the beat at src[i] seconds lands on dst[i] seconds, transposed by `semitones`.

    Output runs from dst[0] to dst[-1] plus `tail` seconds. Transients keep their original phase, so hits stay sharp.
    """
    src, dst = np.asarray(src, float), np.asarray(dst, float) - dst[0]
    n_out = int(round((dst[-1] + tail) * SR))
    # extend the map past both ends at the edge tempo
    s = np.r_[src[0] - (src[1] - src[0]), src, src[-1] + (src[-1] - src[-2])]
    d = np.r_[dst[0] - (dst[1] - dst[0]), dst, dst[-1] + (dst[-1] - dst[-2])]
    rate = np.diff(s) / np.diff(d)
    if abs(semitones) < .03 and np.abs(rate - 1).max() < .002:
        a = s[1] * SR
        return read_span(y, a, a + n_out).astype(np.float32)
    f = 2 ** (semitones / 12)
    n_st = int(round(n_out * f)) + N                                          # length before resampling
    k = np.arange(n_st // H + 1)
    at = np.interp(k * H / (f * SR), d, s) * SR
    lo = int(at[0]) - N - H
    seg = read_span(y, lo, at[-1] + N)
    at = (at - lo).astype(int) - N // 2
    view = np.lib.stride_tricks.sliding_window_view(seg, N, axis=0)
    X = fft.rfft(view[at] * WIN, axis=-1, workers=-1)                          # frames, channels, bins
    mid = X.mean(1)
    prev = fft.rfft(view[at - H].mean(1) * WIN, axis=-1, workers=-1)
    mag, ang = np.abs(mid), np.angle(mid)
    step = ang - np.angle(prev)
    # each bin follows its nearest spectral peak
    pk = np.zeros(mag.shape, bool)
    pk[:, 1:-1] = (mag[:, 1:-1] > mag[:, :-2]) & (mag[:, 1:-1] >= mag[:, 2:])
    pk[:, 0] = True
    idx = np.arange(mag.shape[1])
    left = np.maximum.accumulate(np.where(pk, idx, 0), 1)
    right = np.minimum.accumulate(np.where(pk, idx, 1 << 20)[:, ::-1], 1)[:, ::-1]
    own = np.where(right - idx < idx - left, right, left)
    rise = np.maximum(0, mag - np.abs(prev)).sum(1) / (mag.sum(1) + 1e-6)
    hit = (rise > .38) & (rise >= np.r_[0, rise[:-1]]) & (rise > np.r_[rise[1:], 0])
    hit[0] = True
    rot = np.zeros(mag.shape, np.float32)
    phase = ang[0]
    for i in range(1, len(k)):
        if not hit[i]:
            p = own[i]
            rot[i] = phase[p] + step[i][p] - ang[i][p]
        phase = ang[i] + rot[i]
    out = _ola((X * np.exp(1j * rot)[:, None]).transpose(0, 2, 1))[:n_st]
    if f != 1:
        m = fft.next_fast_len(len(out))
        out = resample(np.pad(out, ((0, m - len(out)), (0, 0))), int(round(m / f)))
    return out[:n_out].astype(np.float32)
