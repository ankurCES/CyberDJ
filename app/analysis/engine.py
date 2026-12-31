"""On-device audio analysis → TrackAnalysis v1 (SPEC §6). Pure DSP, no cloud, no LLM."""
from __future__ import annotations

import hashlib
from pathlib import Path

import numpy as np
import soundfile as sf

SR = 48000
HOP = 512
PC_NAMES = ["C", "Db", "D", "Eb", "E", "F", "F#", "G", "Ab", "A", "Bb", "B"]

# Krumhansl–Kessler key profiles (Krumhansl 1990; Krumhansl & Schmuckler 1986)
KS_MAJOR = np.array([6.35, 2.23, 3.48, 2.33, 4.38, 4.09, 2.52, 5.19, 2.39, 3.66, 2.29, 2.88])
KS_MINOR = np.array([6.33, 2.68, 3.52, 5.38, 2.60, 3.53, 2.54, 4.75, 3.98, 2.69, 3.34, 3.17])

# Camelot wheel: (pitch-class, mode) → wheel code. A minor = 8A, C major = 8B.
_CAMELOT_MAJOR = {0: "8B", 7: "9B", 2: "10B", 9: "11B", 4: "12B", 11: "1B", 6: "2B", 1: "3B", 8: "4B", 3: "5B", 10: "6B", 5: "7B"}
_CAMELOT_MINOR = {9: "8A", 4: "9A", 11: "10A", 6: "11A", 1: "12A", 8: "1A", 3: "2A", 10: "3A", 5: "4A", 0: "5A", 7: "6A", 2: "7A"}


def camelot(pc: int, mode: str) -> str:
    return (_CAMELOT_MINOR if mode == "minor" else _CAMELOT_MAJOR)[pc % 12]


def load_audio(path: str | Path, target_sr: int = SR) -> tuple[np.ndarray, int]:
    """Decode any soundfile to stereo float32 at target_sr. Returns (y[n,2], sr)."""
    import librosa
    data, sr = sf.read(str(path), always_2d=True, dtype="float32")
    if data.shape[0] == 0:
        raise ValueError("empty audio file")
    if data.shape[1] == 1:
        data = np.repeat(data, 2, axis=1)
    elif data.shape[1] > 2:
        data = data[:, :2]
    if sr != target_sr:
        data = librosa.resample(data.T, orig_sr=sr, target_sr=target_sr).T.astype(np.float32)
    return np.ascontiguousarray(data), target_sr


def _lufs(y: np.ndarray, sr: int) -> float:
    """Integrated loudness (BS.1770-style K-weighting + gating), 48 kHz coefficients."""
    from scipy.signal import lfilter
    x = y if y.ndim == 2 else y[:, None]
    b1 = [1.53512485958697, -2.69169618940638, 1.19839281085285]
    a1 = [1.0, -1.69065929318241, 0.73248077421585]
    b2 = [1.0, -2.0, 1.0]
    a2 = [1.0, -1.99004745483398, 0.99007225036621]
    k = lfilter(b2, a2, lfilter(b1, a1, x, axis=0), axis=0)
    block, hop = int(0.4 * sr), int(0.1 * sr)
    if len(k) < block:
        return float(-0.691 + 10 * np.log10(np.mean(k ** 2, axis=0).sum() + 1e-12))
    ms = np.array([np.mean(k[i:i + block] ** 2, axis=0).sum() for i in range(0, len(k) - block + 1, hop)])
    l = -0.691 + 10 * np.log10(ms + 1e-12)
    gated = ms[l > -70]
    if len(gated) == 0:
        return -70.0
    rel = -0.691 + 10 * np.log10(np.mean(gated)) - 10
    gated = ms[(l > -70) & (l > rel)]
    return float(-0.691 + 10 * np.log10(np.mean(gated) + 1e-12))


def _key(chroma_mean: np.ndarray, bass_chroma: np.ndarray | None = None,
         chord_hints: list[dict] | None = None) -> dict:
    """Key estimate combining three evidences (Krumhansl–Schmuckler 1990 is not enough alone):
    (1) KS profile correlation over the averaged chroma,
    (2) the bass pitch-class histogram (the tonic is usually the most frequent bass note;
        this breaks the relative major/minor ambiguity, e.g. Am vs C),
    (3) the chord-hint roots/qualities (best-effort triads from the chord analysis)."""
    cm = chroma_mean / (chroma_mean.sum() + 1e-12)
    bc = bass_chroma / (bass_chroma.sum() + 1e-12) if bass_chroma is not None else np.ones(12) / 12
    root_votes = np.zeros(12); qual = {"maj": 0.0, "min": 0.0}
    if chord_hints:
        for h in chord_hints:
            dur = max(0.05, float(h.get("end_s", 0)) - float(h.get("start_s", 0)))
            name = str(h.get("chord", ""))
            is_minor = name.endswith("min")
            root = name[:-3] if is_minor else name
            if root in PC_NAMES:
                root_votes[PC_NAMES.index(root)] += dur
                qual["min" if is_minor else "maj"] += dur
    rp = root_votes / root_votes.sum() if root_votes.sum() > 0 else np.ones(12) / 12
    qs = qual["min"] / max(1e-9, qual["maj"] + qual["min"])
    first_pc = None
    if chord_hints:
        nm = str(chord_hints[0].get("chord", ""))
        fr = nm[:-3] if nm.endswith("min") else nm
        if fr in PC_NAMES:
            first_pc = PC_NAMES.index(fr)
    scores = []
    for mode, prof in (("major", KS_MAJOR), ("minor", KS_MINOR)):
        for tonic in range(12):
            r = float(np.corrcoef(np.roll(cm, -tonic), prof)[0, 1])
            qual_bonus = qs if mode == "minor" else (1.0 - qs)
            # KS profile fit + chord-root votes (hints) + chord-quality agreement + first-chord tonic prior
            # (bass-pitch histograms proved unreliable on mixes: the kick drum dominates them)
            score = (0.55 * r + 0.70 * float(rp[tonic]) + 0.25 * qual_bonus
                     + (0.10 if tonic == first_pc else 0.0))
            scores.append((score, r, tonic, mode))
    scores.sort(reverse=True)
    (best_s, r, tonic, mode), (second_s, _, _, _) = scores[0], scores[1]
    conf = float(np.clip((best_s - second_s) / max(1e-6, abs(best_s)), 0, 1)) * 0.6 + float(np.clip(r, 0, 1)) * 0.4
    return {"tonic": PC_NAMES[tonic], "tonic_pc": tonic, "mode": mode,
            "camelot": camelot(tonic, mode), "confidence": round(conf, 3),
            "chroma_mean": [round(float(v), 5) for v in cm]}


def _downbeat_phase(mono: np.ndarray, sr: int, beat_frames: np.ndarray) -> int:
    """Pick the beat phase (mod 4) with the strongest low-band (kick) energy."""
    from scipy.signal import butter, sosfilt
    if len(beat_frames) < 8:
        return 0
    sos = butter(4, 150, "lowpass", fs=sr, output="sos")
    low = sosfilt(sos, mono)
    hop = HOP
    energies = []
    for bf in beat_frames:
        i = int(bf * hop)
        seg = low[i:i + int(0.12 * sr)]
        energies.append(float(np.mean(seg ** 2)) if len(seg) else 0.0)
    energies = np.array(energies)
    scores = [energies[p::4].mean() if len(energies[p::4]) else 0 for p in range(4)]
    return int(np.argmax(scores))


def _segments(beat_sync: np.ndarray, beat_times: np.ndarray, energy_db: np.ndarray,
              beat_frames_in_sec: np.ndarray, duration: float) -> list[dict]:
    """Foote novelty over beat-synchronous features → segment boundaries → labels."""
    n = beat_sync.shape[1]
    if n < 12:
        return [{"start_s": 0.0, "end_s": round(duration, 2), "label": "main", "rms_db": round(float(np.mean(energy_db)), 2)}]
    bs = np.nan_to_num(beat_sync, nan=0.0, posinf=0.0, neginf=0.0)
    bs = (bs - bs.mean(axis=1, keepdims=True)) / (bs.std(axis=1, keepdims=True) + 1e-3)
    bs = np.clip(bs, -6.0, 6.0)
    feat = (bs / (np.linalg.norm(bs, axis=0, keepdims=True) + 1e-9)).astype(np.float64)
    ssm = feat.T @ feat
    half = min(16, max(4, n // 6))
    k = np.outer(np.hanning(2 * half + 1), np.hanning(2 * half + 1))
    k[:half, half:] *= -1; k[half:, :half] *= -1
    novelty = np.zeros(n)
    for i in range(half, n - half):
        novelty[i] = np.sum(ssm[i - half:i + half + 1, i - half:i + half + 1] * k)
    novelty = np.maximum(novelty, 0)
    # peak pick: 4-bar minimum distance, threshold above the noise floor
    thr = np.mean(novelty) + 0.8 * np.std(novelty)
    min_dist = max(16, n // 6)
    peaks = []
    for i in range(1, n - 1):
        if novelty[i] > thr and novelty[i] >= novelty[i - 1] and novelty[i] >= novelty[i + 1]:
            if not peaks or i - peaks[-1] >= min_dist:
                peaks.append(i)
            elif novelty[i] > novelty[peaks[-1]]:
                peaks[-1] = i
    bounds = [0] + peaks + [n]
    segs = []
    mean_db = float(np.mean(energy_db))
    for a, b in zip(bounds[:-1], bounds[1:]):
        if b <= a:
            continue
        t0 = 0.0 if a == 0 else float(beat_times[min(a, len(beat_times) - 1)])
        t1 = duration if b >= n else float(beat_times[min(b, len(beat_times) - 1)])
        db = float(np.mean(energy_db[a:b])) if b > a else mean_db
        segs.append({"start_s": round(t0, 2), "end_s": round(t1, 2), "rms_db": round(db, 2), "_i": (a, b)})
    # labels relative to the loudest section: intro / verse / drop / breakdown / outro
    max_db = max(s["rms_db"] for s in segs)
    if len(segs) == 1:
        segs[0]["label"] = "main"
        return segs
    for i, s in enumerate(segs):
        db = s["rms_db"]
        if i == 0 and db < max_db - 1.0:
            s["label"] = "intro"
        elif i == len(segs) - 1 and db < max_db - 1.0:
            s["label"] = "outro"
        elif db >= max_db - 0.8:
            s["label"] = "drop"
        elif db >= max_db - 3.0:
            s["label"] = "verse"
        else:
            s["label"] = "breakdown"
        s.pop("_i", None)
    return segs


def _chord_hints(chroma: np.ndarray, hop_time: float, min_s: float = 0.25) -> list[dict]:
    """Best-effort triad templates over ~2 s windows, consecutive duplicates collapsed."""
    import librosa
    templates = {}
    for q, ivs in (("maj", (0, 4, 7)), ("min", (0, 3, 7))):
        for root in range(12):
            v = np.zeros(12); v[list(ivs)] = 1
            templates[f"{PC_NAMES[root]}{q}"] = np.roll(v, root)
    win = max(1, int(2.0 / hop_time))
    hints, last = [], None
    for i in range(0, chroma.shape[1] - win + 1, win):
        c = chroma[:, i:i + win].mean(axis=1)
        c = c / (np.linalg.norm(c) + 1e-9)
        best, score = None, -1
        for name, tmpl in templates.items():
            t = tmpl / np.linalg.norm(tmpl)
            sc = float(c @ t)
            if sc > score:
                best, score = name, sc
        t0 = round(i * hop_time, 2); t1 = round((i + win) * hop_time, 2)
        if last and last["chord"] == best and abs(last["end_s"] - t0) < 0.05:
            last["end_s"] = t1
        else:
            last = {"start_s": t0, "end_s": t1, "chord": best.replace("maj", "")}
            hints.append(last)
    return hints


def analyze_audio(y: np.ndarray, sr: int = SR) -> dict:
    """TrackAnalysis v1 from audio samples (n,) or (n,2) float32."""
    import librosa
    if y.ndim == 2 and y.shape[1] == 1:
        y = y[:, 0]
    mono = y.mean(axis=1) if y.ndim == 2 else y
    mono = np.ascontiguousarray(mono, dtype=np.float32)
    duration = len(mono) / sr
    if duration < 2.0:
        raise ValueError("audio too short to analyse (< 2 s)")

    oenv = librosa.onset.onset_strength(y=mono, sr=sr, hop_length=HOP)
    tempo_raw, beat_frames = librosa.beat.beat_track(onset_envelope=oenv, sr=sr, hop_length=HOP)
    tempo_raw = float(np.atleast_1d(tempo_raw)[0])
    beat_frames = np.asarray(beat_frames, dtype=int)
    beat_times = librosa.frames_to_time(beat_frames, sr=sr, hop_length=HOP)

    folded = tempo_raw
    while folded < 70: folded *= 2
    while folded >= 140: folded /= 2

    # pulse clarity: normalised autocorrelation peak at the beat lag
    ac = librosa.autocorrelate(oenv, max_size=min(len(oenv), int(4 * 60 / max(tempo_raw, 40) * sr / HOP) + 8))
    lag = int(round(60.0 / max(tempo_raw, 40) * sr / HOP))
    lo, hi = max(1, lag - 2), min(len(ac) - 1, lag + 2)
    pulse = float(np.max(ac[lo:hi + 1]) / (ac[0] + 1e-9)) if hi > lo else 0.0
    pulse = float(np.clip(pulse, 0, 1))

    phase = _downbeat_phase(mono, sr, beat_frames)
    downbeats = beat_times[phase::4] if len(beat_times) else beat_times

    S = np.abs(librosa.stft(mono, n_fft=2048, hop_length=HOP)) ** 2
    chroma_s = librosa.feature.chroma_stft(S=np.sqrt(S), sr=sr, hop_length=HOP)
    chroma_c = librosa.feature.chroma_cqt(y=mono, sr=sr, hop_length=2048, bins_per_octave=36)
    chroma_bass = librosa.feature.chroma_cqt(y=mono, sr=sr, hop_length=2048, fmin=32.7, n_octaves=3, bins_per_octave=36)
    hints_early = _chord_hints(chroma_s, HOP / sr)[:80]
    key = _key(chroma_c.mean(axis=1), chroma_bass.mean(axis=1), chord_hints=hints_early)

    rms = librosa.feature.rms(y=mono, frame_length=24000, hop_length=24000)[0]
    rms_db = 20 * np.log10(np.maximum(rms, 1e-9))
    n_out = min(400, len(rms_db))
    idx = np.linspace(0, len(rms_db) - 1, n_out).astype(int)
    peak_db = float(20 * np.log10(np.abs(mono).max() + 1e-9))

    freqs = librosa.fft_frequencies(sr=sr, n_fft=2048)
    low_ratio = float(S[freqs < 200].sum() / (S.sum() + 1e-12))
    centroid = float(np.mean(librosa.feature.spectral_centroid(S=np.sqrt(S), sr=sr)))
    flatness = float(np.mean(librosa.feature.spectral_flatness(S=np.sqrt(S))))
    mfcc = librosa.feature.mfcc(S=librosa.power_to_db(S), n_mfcc=13)
    mfcc_mean = [round(float(v), 3) for v in mfcc.mean(axis=1)]

    onset_frames = librosa.onset.onset_detect(onset_envelope=oenv, sr=sr, hop_length=HOP)
    onset_times = librosa.frames_to_time(onset_frames, sr=sr, hop_length=HOP)
    onset_density = float(len(onset_frames) / duration)

    # swing estimate: median position of off-beat onsets relative to the tracked beat grid
    # (straight 8ths sit at ~0.5 of the beat; swung 8ths at ~0.66 → measure 0..1)
    swing = 0.0
    if len(beat_times) > 4 and len(onset_times) > 4:
        prev = np.searchsorted(beat_times, onset_times, side="right") - 1
        ok = prev >= 0
        if ok.any():
            bt = beat_times[prev[ok]]
            nxt = beat_times[np.minimum(prev[ok] + 1, len(beat_times) - 1)]
            seg = np.maximum(nxt - bt, 1e-6)
            rel = (onset_times[ok] - bt) / seg
            sel = rel[(rel > 0.25) & (rel < 0.95) & (seg > 0.2)]
            if len(sel) > 8:
                swing = float(np.clip((np.median(sel) - 0.5) / 0.16, 0, 1))

    # beat-synchronous features for segmentation + chord hints (STFT chroma: fast, same hop)
    rms_fine = librosa.feature.rms(y=mono, frame_length=2048, hop_length=HOP)[0]
    feats = np.vstack([chroma_s, mfcc, rms_fine[None, :] * 30])
    if len(beat_frames) > 2:
        bs = librosa.util.sync(feats, beat_frames, aggregate=np.mean)
    else:
        bs = feats[:, ::max(1, chroma_s.shape[1] // 16)]
    energy_db = rms_db
    sections = _segments(bs, beat_times, energy_db, beat_times, duration)
    hints = hints_early[:60]

    cent_norm = float(np.clip((np.log10(centroid + 1) - np.log10(200)) / (np.log10(8000) - np.log10(200)), 0, 1))
    arousal = float(np.clip(0.5 * ((folded - 70) / 70) + 0.35 * ((np.mean(rms_db) + 30) / 30) + 0.15 * pulse, 0, 1)) * 2 - 1
    valence = float(np.clip((0.6 if key["mode"] == "major" else -0.6) + 0.4 * (cent_norm * 2 - 1) * 0.5, -1, 1))

    return {
        "schema": "cyberdj.analysis/1",
        "duration_s": round(duration, 2), "sample_rate": sr,
        "tempo": {"bpm": round(tempo_raw, 2), "folded_bpm": round(float(folded), 2), "confidence": round(pulse, 3)},
        "beats": {"times_s": [round(float(t), 3) for t in beat_times],
                  "downbeats_s": [round(float(t), 3) for t in downbeats], "meter_guess": "4/4"},
        "key": key,
        "energy": {"rms_500ms_db": [round(float(v), 2) for v in rms_db[idx]],
                   "peak_db": round(peak_db, 2), "lufs_est": round(_lufs(y if y.ndim == 2 else np.stack([y, y], 1), sr), 2)},
        "timbre": {"mfcc_mean": mfcc_mean, "spectral_centroid_hz": round(centroid, 1),
                   "flatness": round(flatness, 5), "pulse_clarity": round(pulse, 3),
                   "low_ratio": round(low_ratio, 3), "onset_density": round(onset_density, 2)},
        "swing_estimate": round(swing, 3),
        "sections": sections,
        "mood_estimate": {"valence": round(valence, 3), "arousal": round(arousal, 3)},
        "chord_hints": hints,
    }


def analyze_file(path: str | Path) -> dict:
    y, sr = load_audio(path)
    out = analyze_audio(y, sr)
    out["source_hash"] = hashlib.sha256(Path(path).read_bytes()).hexdigest()[:16]
    return out
