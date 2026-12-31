"""Fingerprint extraction + registry matching (SPEC §8.3 steps 1–2)."""
from __future__ import annotations

import math

import numpy as np

from app.skills.registry import Skill

# name: (tolerance, weight) — distance is sqrt(Σ w·((a−b)/tol)² / Σ w); ≈1.0 = "one tolerance off"
DIMS = {
    "bpm":       (0.08, 1.6),
    "minorness": (0.30, 1.0),
    "centroid":  (0.13, 1.0),
    "flatness":  (0.06, 0.6),
    "pulse":     (0.12, 1.0),
    "density":   (0.10, 1.0),
    "swing":     (0.16, 0.8),
    "low":       (0.10, 0.8),
}
LIST_DIMS = {  # list-valued dims (same length both sides)
    "arc":    (0.16, 0.35),
    "chroma": (0.10, 0.30),
}

# novelty thresholds (SPEC §8.3) — the single home of these numbers
TAU_MATCH = 1.00   # ≤ this: the style is known (builtin) or an existing learned skill is reinforced
TAU_NOVEL = 1.55   # > this: the harness has never seen this style → learn a new skill
TAU_MERGE = 0.55   # two learned skills closer than this merge into one


def fingerprint_from_analysis(a: dict) -> dict:
    """TrackAnalysis → canonical fingerprint dict (scalars 0..1, arc[8], chroma[12])."""
    t, k, e = a["tempo"], a["key"], a["timbre"]
    fp = {
        "bpm": float(np.clip((t["folded_bpm"] - 60.0) / 120.0, 0.0, 1.0)),
        "minorness": 1.0 if k["mode"] == "minor" else 0.0,
        "centroid": float(np.clip((math.log10(e["spectral_centroid_hz"] + 1.0) - math.log10(200.0))
                                  / (math.log10(8000.0) - math.log10(200.0)), 0.0, 1.0)),
        "flatness": float(np.clip(e["flatness"], 0.0, 0.5)),
        "pulse": float(np.clip(e["pulse_clarity"], 0.0, 1.0)),
        "density": float(np.clip(e["onset_density"] / 8.0, 0.0, 1.0)),
        "swing": float(np.clip(a.get("swing_estimate", 0.0), 0.0, 1.0)),
        "low": float(np.clip(e["low_ratio"], 0.0, 1.0)),
    }
    # energy arc: 8 evenly spaced bins of the RMS(dB) curve, mapped from [-50, 0] dB to 0..1
    rms = np.asarray(a["energy"]["rms_500ms_db"], dtype=float)
    if len(rms):
        idx = np.linspace(0, len(rms) - 1, 8).astype(int)
        fp["arc"] = [float(np.clip((rms[i] + 50.0) / 50.0, 0.0, 1.0)) for i in idx]
    # chroma: unit-sum → ×6 so a balanced profile sits near 0.5
    cm = np.asarray(k.get("chroma_mean") or [], dtype=float)
    if len(cm) == 12 and cm.sum() > 0:
        fp["chroma"] = [float(v * 6.0) for v in (cm / cm.sum())]
    return fp


def distance(a: dict, b: dict) -> float:
    """Weighted, tolerance-normalised distance between two fingerprints (shared dims only)."""
    num, den = 0.0, 0.0
    for name, (tol, w) in DIMS.items():
        if name in a and name in b:
            num += w * ((a[name] - b[name]) / tol) ** 2
            den += w
    for name, (tol, w) in LIST_DIMS.items():
        va, vb = a.get(name), b.get(name)
        if va is not None and vb is not None and len(va) == len(vb):
            num += w * float(np.mean([((x - y) / tol) ** 2 for x, y in zip(va, vb)]))
            den += w
    return math.sqrt(num / den) if den else float("inf")


def rank(skills: list[Skill], fp: dict) -> list[tuple[Skill, float]]:
    scored = [(s, distance(fp, s.fingerprint)) for s in skills if s.fingerprint]
    scored.sort(key=lambda p: p[1])
    return scored


def match(skills: list[Skill], fp: dict, top_k: int = 3) -> list[tuple[Skill, float]]:
    return rank(skills, fp)[:top_k]
