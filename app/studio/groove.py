"""The beat, bass and vocal-chop maker.

It starts from a style that suits the song, then breeds variations and keeps the one that locks best with what the
song really plays. "Groovy" is scored, not guessed: body-movement ratings peak at medium syncopation (Witek et al.
2014), so a pattern with none, or with too much, loses.
"""
from __future__ import annotations

import numpy as np

from app.studio.listen import LHL, syncopation

ROWS = ("kick", "snare", "hat", "perc")
# tempo range, swing on 16ths, swing on 8ths, rows
STYLES = {
    "House":    (110, 134, .05, 0, "x...x...x...x...", "....x.......x...", "..x...x...x...x.", "...x..x....x..x."),
    "Disco":    (104, 130, .05, 0, "x...x...x...x...", "....x.......x...", "x.xxx.xxx.xxx.xx", "x..x..x...x.x..."),
    "Dembow":   (84, 112, .00, 0, "x...x...x...x...", "...x..x....x..x.", "x.x.x.x.x.x.x.x.", "......x.......x."),
    "Afro":     (94, 122, .20, 0, "x.....x.x.....x.", "....x..x....x...", "x.xxx.xxx.xxx.xx", "x..x..x...x.x..."),
    "Bhangra":  (84, 116, .00, .6, "x.........x.x...", "....x.......x...", "x.x.x.x.x.x.x.x.", "x.x.x.x.x.x.x.x."),
    "Boom bap": (76, 104, .40, 0, "x..x......xx....", "....x.......x...", "x.x.x.x.x.x.x.x.", ".......x.......x"),
    "Trap":     (70, 100, .00, 0, "x.....x...x..x..", "........x.......", "xxxxxxxxxxxxxxxx", "....x.......x..."),
    "Funk":     (88, 118, .25, 0, "x.x...x...x..x..", "....x..x.x..x..x", "x.x.x.x.x.x.x.x.", "..x...x...x...x."),
}


def _corr(a, b) -> float:
    a, b = np.ravel(a) - np.mean(a), np.ravel(b) - np.mean(b)
    return float(a @ b / (np.linalg.norm(a) * np.linalg.norm(b) + 1e-9))


def _rows(style: str) -> np.ndarray:
    return np.array([[c == "x" for c in r] for r in STYLES[style][4:]], float)


def affinity(style: str, song: dict, bpm: float, mood_styles=(), taste: dict | None = None) -> float:
    """How well a style suits a song at a tempo, for this mood and this listener."""
    lo, hi = STYLES[style][:2]
    miss = max(0, np.log2(lo / bpm), np.log2(bpm / hi))
    likes, skips = (taste or {}).get("styles", {}).get(style, (0, 0))
    return (_corr(_rows(style)[:3], song["groove"]["profile"]) - 3 * miss + (.25 if style in mood_styles else 0)
            + .5 * ((likes + 1) / (likes + skips + 2) - .5))


def make_beat(song: dict, voice_hits: np.ndarray, bpm: float, mood: dict, taste: dict | None, seed: int,
              last: str | None = None) -> dict:
    """One bar of drums for a song. voice_hits: how often the singer attacks each 16th (0..1). last: the style before."""
    rng = np.random.default_rng(seed)
    names = list(STYLES)
    fit = np.array([affinity(s, song, bpm, mood["styles"], taste) - .25 * (s == last) for s in names])
    p = np.exp((fit - fit.max()) / (.05 if seed == 0 else .18))
    style = names[int(fit.argmax())] if seed == 0 else str(rng.choice(names, p=p / p.sum()))
    base, prof = _rows(style), np.array(song["groove"]["profile"])
    source = np.vstack([prof, prof[1:].mean(0)])
    target = mood["sync"]

    def score(r: np.ndarray) -> float:
        sync = syncopation(r[0]) + .5 * syncopation(r[3]) + .5 * syncopation(r[1])
        lock = np.mean([_corr(r[i], source[i]) for i in range(4) if r[i].any()])
        return (-.055 * abs(sync - target) + .8 * lock - .5 * (r[3] * voice_hits).sum() / (r[3].sum() + 1)
                - .05 * abs(r.sum() - base.sum() - 2) - .06 * np.abs(r - base).sum())

    best, best_s = base, score(base)
    add = np.array([.10, .05, .08, .14])[:, None] * (.3 + source)
    for _ in range(160):
        r = best.copy() if rng.random() < .7 else base.copy()
        flip = rng.random((4, 16)) < np.where(r > 0, .05, add)
        flip[0, 0] = flip[1, [4, 8, 12]] = False                  # the one and the backbeat are not up for debate
        r[flip] = 1 - r[flip]
        s = score(r)
        if s > best_s:
            best, best_s = r, s
    vel = best * (.78 + .05 * LHL / 4 + .22 * source) * np.where(base > 0, 1, .55)     # bred hits are ghost notes
    vel = np.clip(vel, 0, 1)
    lo16, lo8 = STYLES[style][2:4]
    feel = np.where(np.arange(16) % 2, .333 * max(lo16, mood["swing"]), 0) + np.where(np.arange(16) % 4 == 2, .667 * lo8, 0)
    late = np.clip(.55 * np.array(song["groove"]["late"]) + .6 * feel, -.2, .6)
    fill = vel.copy()                                             # last bar of a section
    fill[0, 12:] = 0
    fill[1, 8:] = np.where(rng.random(8) < .7, np.linspace(.35, .95, 8), 0)
    fill[3, 12:] = .6
    return {"style": style, **{n: vel[i].round(2).tolist() for i, n in enumerate(ROWS)},
            "fill": {n: fill[i].round(2).tolist() for i, n in enumerate(ROWS)}, "late": late.round(3).tolist(),
            "syncopation": round(syncopation(best[0]) + .5 * syncopation(best[3]), 1)}


def make_bass(beat: dict, song: dict, seed: int) -> list[dict]:
    """A one-bar bass rhythm as steps above the chord's root: with the kick, plus pushes where the song pushes."""
    rng = np.random.default_rng(seed + 77)
    kick, low = np.array(beat["kick"]) > .3, np.array(song["groove"]["profile"][0])
    push = (low * (LHL < -2) + .15 * rng.random(16)) * ~kick
    on = sorted(set(np.nonzero(kick)[0]) | set(np.argsort(-push)[:2 + int(rng.integers(0, 2))]) | {0})
    out = []
    for i, s in enumerate(on):
        nxt = on[i + 1] if i + 1 < len(on) else 16
        deg = 0 if s in (0, 8) else int(rng.choice([0, 0, 12, 7, 12]))
        out.append({"step": int(s), "len": int(min(nxt - s, 4)), "up": deg})
    return out


def chords(bed: np.ndarray, key_pcs: set[int]) -> list[int]:
    """Root pitch class for every two beats, from the harmony under the singer. Favours notes in the key."""
    half = bed[:len(bed) // 2 * 2].reshape(-1, 2, 12).mean(1)
    roots, last = [], None
    for c in half:
        s = [c[r] + .8 * c[(r + 7) % 12] + .6 * max(c[(r + 3) % 12], c[(r + 4) % 12])
             + (.05 if r in key_pcs else 0) + (.06 if r == last else 0) for r in range(12)]
        last = int(np.argmax(s))
        roots.append(last)
    return roots


def make_chops(midi: np.ndarray, act: np.ndarray, roots: list[int], scale: set[int], seed: int) -> list[dict]:
    """Cut a few clearly pitched syllables from this section's voice and play them as a riff on the chords.

    midi: sung pitch per 16th of the section. Each hit: when to play, where to cut, how far to transpose.
    """
    rng = np.random.default_rng(seed + 191)
    bars = len(midi) // 16
    start = [i for i in range(len(midi) - 1) if midi[i] > 0 and abs(midi[i] - midi[i + 1]) < .7
             and (i == 0 or midi[i - 1] == 0 or abs(midi[i] - midi[i - 1]) > 1) and act[i // 4] > .5]
    if not start:
        return []
    cuts = sorted(rng.choice(start, min(4, len(start)), replace=False).tolist())
    rhythm = ["x..x..x...x.x...", "x..x..x.x..x..x.", "..x..x..x..x..x.", "x.xx..x...x...x."][int(rng.integers(4))]
    steps = [i for i, c in enumerate(rhythm) if c == "x"]
    motif = [(int(rng.integers(len(cuts))), int(rng.integers(3))) for _ in steps]
    out = []
    for bar in range(bars):
        for (cut, tone), st in zip(motif, steps):
            if bar % 4 == 3 and st < 8:
                continue                                            # leave room before the answer
            root = roots[min(len(roots) - 1, bar * 2 + st // 8)]
            want = (root + (0, 7, 3 if (root + 3) % 12 in scale else 4)[tone]) % 12
            move = (want - midi[cuts[cut]] + 6) % 12 - 6            # nearest octave
            out.append({"step": bar * 16 + st, "cut": int(cuts[cut]), "move": round(float(move), 2)})
    return out
