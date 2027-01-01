"""Auto DJ: any number of songs + a mood → one continuous set, planned in milliseconds and rendered section by section.

Order, tempo ride, key, overlays and transitions all come from measurements. The pairing follows AutoMashUpper
(Davies et al. 2014): a voice sits on another song's music where harmony, rhythm and tempo agree.
"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path

import numpy as np
import soundfile as sf

from app.studio import groove
from app.studio.stems import SR, split_drums, warp

# bpm: where the set wants to live. pull: how hard it bends songs towards that. rise: tempo gained over the set.
# arc: energy from first to last song. sync: target syncopation. pump: sidechain depth.
MOODS = {
    "party":      dict(name="Party", bpm=114, pull=.5, rise=.06, arc=(.45, 1), sync=5, swing=.1, pump=.5,
                       styles=("House", "Dembow", "Bhangra", "Afro", "Disco"), build=True),
    "late-night": dict(name="Late night", bpm=102, pull=.5, rise=.0, arc=(.5, .5), sync=6, swing=.25, pump=.4,
                       styles=("Afro", "Funk", "House", "Dembow"), build=False),
    "chill":      dict(name="Chill", bpm=86, pull=.5, rise=-.03, arc=(.5, .2), sync=4, swing=.45, pump=.25,
                       styles=("Boom bap", "Trap", "Funk"), build=False),
    "workout":    dict(name="Workout", bpm=132, pull=.6, rise=.08, arc=(.6, 1), sync=3, swing=0, pump=.6,
                       styles=("House", "Disco"), build=True),
}
LANES = ("voice", "music", "drums")
SCALES = {"major": (0, 2, 4, 5, 7, 9, 11), "minor": (0, 2, 3, 5, 7, 8, 10)}


class Song:
    """A listened-to track, seen at its own beat or at half/double time (mult)."""

    def __init__(self, t: dict, mult: float = 1.0):
        self.t, self.id, self.title, self.groove = t, t["id"], t["title"], t["groove"]
        v = t["voice"]
        n = min(len(v["act"]), len(t["beats"]) - 1)
        beats, start = np.array(t["beats"][:n + 1]), t["phase"]
        act, chroma, bed = np.array(v["act"][:n]), np.array(v["chroma"][:n]), np.array(v["bed"][:n])
        midi, db = np.array(v["midi"][:n * 4], float).reshape(n, 4), np.array(v["bed_beat_db"][:n])
        if mult == 2:
            beats = np.interp(np.arange(2 * n + 1) / 2, np.arange(n + 1), beats)
            act, chroma, bed, db = (np.repeat(x, 2, 0) for x in (act, chroma, bed, db))
            midi = np.repeat(midi.reshape(n * 2, 2), 2, 1)
            start *= 2
        elif mult == .5:
            s, m = start % 2, (n - start % 2) // 2
            pair = lambda x: x[s:s + 2 * m].reshape(m, 2, *x.shape[1:]).mean(1)
            beats, midi = beats[s::2][:m + 1], midi[s:s + 2 * m].reshape(m, 8)[:, ::2]
            act, chroma, bed, db = map(pair, (act, chroma, bed, db))
            start //= 2
        self.start, self.beats, self.act, self.chroma, self.bed = start, beats, act, chroma, bed
        self.midi, self.db = midi, db
        self.bpm = 60 / float(np.median(np.diff(beats)))
        self.bars = (len(act) - start) // 4
        self.tuning = -t["tuning"] if abs(t["tuning"]) > .05 else 0.0
        self.sings = float(act.mean()) > .08

    def bar(self, x: np.ndarray) -> np.ndarray:
        return x[self.start:self.start + self.bars * 4].reshape(self.bars, 4, *x.shape[1:]).mean(1)

    @property
    def energy(self) -> float:
        hits = np.array(self.groove["profile"])
        return float(np.percentile(self.db, 75) / 12 + hits.mean() * 2 + np.log2(self.bpm / 100))


def _centred(c: np.ndarray) -> np.ndarray:
    c = c - c.mean(-1, keepdims=True)
    return c / (np.linalg.norm(c, axis=-1, keepdims=True) + 1e-6)


def _sung(s: Song) -> np.ndarray:
    return (s.chroma * s.act[:, None]).sum(0) if s.sings else s.bed.mean(0)


def best_shift(voice: np.ndarray, bed: np.ndarray, reach: int = 4) -> tuple[int, float]:
    """Semitones to move `bed` so it agrees with `voice` (12-bin profiles), and the agreement. Small moves preferred."""
    v, b = _centred(voice), _centred(bed)
    s = max(range(-reach, reach + 1), key=lambda k: float(v @ np.roll(b, k)) - .03 * abs(k))
    return s, float(v @ np.roll(b, s))


def fit(a: Song, b: Song) -> dict:
    """How well a's voice sits on b's music, 0..100, and why."""
    gap = abs(((np.log2(a.bpm / b.bpm) + .5) % 1) - .5)            # half and double time count as the same
    shift, key = best_shift(_sung(a), b.bed.mean(0))
    rhythm = groove._corr(a.groove["profile"], b.groove["profile"])
    parts = {"tempo": float(np.exp(-(gap / .3) ** 2)), "key": float(np.clip(key, 0, 1)), "groove": float(np.clip((rhythm + .2) / 1.2, 0, 1))}
    return {"score": round(100 * (.4 * parts["key"] + .35 * parts["tempo"] + .25 * parts["groove"])), "shift": shift,
            **{k: round(100 * v) for k, v in parts.items()}}


def order(songs: list[Song], mood: dict, rng) -> list[int]:
    """Shortest path through the songs: neighbours should fit, and energy should follow the mood's arc."""
    n = len(songs)
    if n < 2:
        return list(range(n))
    cost = np.array([[0 if i == j else 1 - fit(a, b)["score"] / 100 for j, b in enumerate(songs)] for i, a in enumerate(songs)])
    rank = np.argsort(np.argsort([s.energy for s in songs])) / (n - 1)
    want = np.linspace(*mood["arc"], n)
    total = lambda p: cost[p[:-1], p[1:]].sum() + .5 * np.abs(rank[p] - want).sum()
    best = None
    for _ in range(6):                          # ponytail: swap search with restarts; fine to ~40 songs, 2-opt beyond
        p = rng.permutation(n)
        c, moved = total(p), True
        while moved:
            moved = False
            for i in range(n):
                for j in range(i + 1, n):
                    q = p.copy()
                    q[i], q[j] = q[j], q[i]
                    if (d := total(q)) < c - 1e-9:
                        p, c, moved = q, d, True
        if best is None or c < best[0]:
            best = (c, p)
    return best[1].tolist()


def ride(native: list[float], mood: dict, push: float = 1.0) -> np.ndarray:
    """A tempo for each song: near its own, near its neighbours', near the mood's line. Least squares in log tempo."""
    n, t = len(native), np.log2(native)
    line = np.log2(mood["bpm"] * np.linspace(1 - mood["rise"] / 2, 1 + mood["rise"] / 2, n) if n > 1 else [mood["bpm"]])
    smooth, pull = 1.5, mood["pull"]
    A, b = np.eye(n) * (1 + pull), t + pull * line
    for i in range(n - 1):
        A[i, i] += smooth; A[i + 1, i + 1] += smooth
        A[i, i + 1] -= smooth; A[i + 1, i] -= smooth
    return 2 ** np.clip(np.linalg.solve(A, b) + np.log2(push), t - .32, t + .32)   # never past ±25 %: voices stop sounding human


class Picker:
    """Chooses phrases from a song without repeating itself."""

    def __init__(self, s: Song):
        self.s, self.used = s, np.zeros(s.bars + 64)
        self.sing, self.loud = s.bar(s.act), s.bar(s.db)
        self.loud = (self.loud - self.loud.min()) / (np.ptp(self.loud) + 1e-6)
        last = np.r_[0, s.act[s.start + 3::4][:s.bars]][:s.bars]    # still singing into the bar line?
        first = s.act[s.start::4][:s.bars]
        self.cut = np.minimum(last, first)
        new = np.abs(np.diff(self.loud, prepend=self.loud[0])) + np.maximum(0, np.diff(self.sing, prepend=0))
        self.hyper = int(np.argmax([new[h::4].mean() if len(new[h::4]) else 0 for h in range(4)]))   # 4-bar phrase grid

    def _pick(self, score: np.ndarray, bars: int) -> int:
        k = np.arange(len(score))
        score = score + .18 * ((k - self.hyper) % 4 == 0) - .3 * np.array([self.used[i:i + bars].mean() for i in k])
        i = int(score.argmax())
        self.used[i:i + bars] += 1
        return i

    def _means(self, x: np.ndarray, bars: int) -> np.ndarray:
        if len(x) <= bars:
            return np.array([x.mean()])
        c = np.cumsum(np.r_[0, x])
        return (c[bars:] - c[:-bars]) / bars

    def voice(self, bars: int, hook: bool) -> int:
        sc = self._means(self.sing, bars) + (.7 if hook else .1) * self._means(self.loud, bars)
        return self._pick(sc - .5 * self.cut[:len(sc)], bars)

    def music(self, bars: int, drive: float, voice: np.ndarray | None, shift: int) -> int:
        sc = drive * self._means(self.loud, bars)
        if voice is not None and len(self.s.bed) >= self.s.start + bars * 4:
            s = self.s
            bed = _centred(np.roll(s.bed, shift, 1))
            w = np.lib.stride_tricks.sliding_window_view(bed, bars * 4, axis=0)[s.start::4][:len(sc)]   # start, 12, beat
            v = _centred(voice)[:bars * 4].T
            sc = sc[:len(w)] + 1.2 * np.einsum("spb,pb->s", w[:, :, :v.shape[1]], v) / max(1, v.shape[1])
        return self._pick(sc, bars)


def _script(n: int, mood: dict) -> list[tuple]:
    """(name, bars, song singing, song playing, lanes on, drive). The set's shape before any phrase is chosen."""
    v, m, d, b, s, c = "voice", "music", "drums", "beat", "bass", "chops"
    if n == 1:
        return [("Intro", 4, 0, 0, (m, c), 0), ("Verse", 8, 0, 0, (v, m, b), .2), ("Build", 4, 0, 0, (v, m), .2),
                ("Drop", 8, 0, 0, (v, m, b, s), 1), ("Break", 4, 0, 0, (v, m), -.6),
                ("Drop again", 8, 0, 0, (v, m, d, b, s, c), 1), ("Outro", 4, 0, 0, (m, b, c), 0)]
    if n == 2:                                  # a two-song mashup trades voices over each other's music
        return [("Intro", 4, 0, 1, (m, c), 0), ("Mash", 8, 0, 1, (v, m, b), .3), ("Build", 4, 0, 1, (v, m), .1),
                ("Drop", 8, 0, 1, (v, m, d, b, s), 1), ("Swap", 8, 1, 0, (v, m, b), .4),
                ("Drop", 8, 1, 0, (v, m, d, b, s), 1), ("Break", 4, 0, 0, (v, m), -.6),
                ("Finale", 8, 0, 1, (v, m, d, b, s, c), 1), ("Outro", 4, 1, 1, (m, b, c), 0)]
    out = [("Intro", 4, 0, 0, (m, b), 0), ("Drop", 8, 0, 0, (v, m, d, b, s), 1)]
    for i in range(1, n):
        last = i == n - 1
        out.append(("Mash", 8, i - 1, i, (v, m, b, s), .5))         # last singer over the next song's music
        if mood["build"]:
            out.append(("Build", 4, i, i, (v, m), .1))
            out.append(("Drop", 8, i, i, (v, m, d, b, s) + ((c,) if i % 2 == 0 or last else ()), 1))
        else:
            out.append(("Groove", 8, i, i, (v, m, d, s) if i % 2 else (v, m, b, s, c), .6))
    return out + [("Outro", 4, n - 1, n - 1, (m, b, c), 0)]


def _move(f: dict, name: str, rng) -> str:
    """The transition into a new song. Only blend two songs' music when their harmony allows it."""
    if f["key"] >= 45 and f["tempo"] >= 40:
        return "blend" if rng.random() < .75 else "filter"
    return "echo" if name != "Build" else "cut"


def plan(tracks: list[dict], mood_id: str, seed: int = 0, push: float = 1.0, taste: dict | None = None) -> dict:
    mood, rng = MOODS[mood_id], np.random.default_rng(seed)
    songs = []
    for t in tracks:
        mult = min((1.0, .5, 2.0), key=lambda m: abs(np.log2(t["bpm"] * m / mood["bpm"])) + (.0 if m == 1 else .12))
        songs.append(Song(t, mult))
    if len(songs) == 2:                         # the better singer-over-music pairing opens
        a, b = songs
        if fit(b, a)["score"] * (1 + b.sings) > fit(a, b)["score"] * (1 + a.sings):
            songs = [b, a]
        tempo = ride([s.bpm for s in songs], mood, push)
        t = np.log2([s.bpm for s in songs])                         # one tempo both can live with
        lo, hi = t.max() - .32, t.min() + .32
        tempo[:] = 2 ** (np.clip(np.log2(tempo).mean(), lo, hi) if lo < hi else t.mean())
    else:
        songs = [songs[i] for i in order(songs, mood, rng)]
        tempo = ride([s.bpm for s in songs], mood, push)

    shift = [0]                                 # semitones from each song's own key, chosen neighbour to neighbour
    for a, b in zip(songs, songs[1:]):
        shift.append(best_shift(np.roll(_sung(a), shift[-1]), b.bed.mean(0))[0])
    pick = [Picker(s) for s in songs]
    script = _script(len(songs), mood)

    # phrases
    secs, prev_music, lead = [], None, {}
    for i, (name, bars, vi, mi, on, drive) in enumerate(script):
        if not songs[vi].sings:                                     # nothing to sing: the other song does, or nobody
            vi = mi
            if not songs[mi].sings:
                on = [x for x in on if x not in ("voice", "chops")]
        sv, sm = songs[vi], songs[mi]
        if name == "Build" and i + 1 < len(script):                 # choose the drop first, build on the bars before it
            hook = pick[vi].voice(script[i + 1][1], True)
            lead[i + 1] = hook
            vb = hook - bars if hook >= bars and pick[vi].sing[hook - bars:hook].mean() > .25 else pick[vi].voice(bars, False)
        else:
            vb = lead.get(i, None)
            if vb is None:
                vb = pick[vi].voice(bars, drive > .5)
        vr = slice(sv.start + vb * 4, sv.start + (vb + bars) * 4)
        vc = np.roll(sv.chroma[vr], shift[vi], 1) if sv.sings and "voice" in on else None
        rel = shift[mi]
        cont = prev_music and prev_music[0] == mi and name in ("Build", "Break") and prev_music[1] + bars <= sm.bars
        mb = prev_music[1] if cont else pick[mi].music(bars, drive, vc, rel)
        f = fit(sv, sm)
        sec = {"name": name, "bars": bars, "voice": {"song": vi, "bar": int(vb)}, "music": {"song": mi, "bar": int(mb)},
               "on": list(on), "fit": f["score"], "move": "cut"}
        if prev_music and prev_music[0] != mi:
            sec["move"] = _move(fit(songs[prev_music[0]], sm), name, rng)
            if sec["move"] == "blend":                              # the outgoing music plays on under the new one
                tail = min(4, bars, songs[prev_music[0]].bars - prev_music[1])
                if tail >= 2:
                    sec["out"] = {"song": prev_music[0], "bar": int(prev_music[1]), "bars": int(tail)}
                else:
                    sec["move"] = "filter"
        elif name == "Build":
            sec["move"] = "build"
        elif name in ("Break", "Outro"):
            sec["move"] = "filter"
        prev_music = (mi, mb + bars)
        secs.append(sec)

    # one clock for the whole set: steady inside a song, gliding while two songs share the floor
    grid, t, now = [0.0], 0.0, tempo[script[0][3]]
    for sec in secs:
        to = tempo[sec["music"]["song"]]
        n = sec["bars"] * 4
        sec["beat"], sec["bpm"] = len(grid) - 1, [round(float(now), 1), round(float(to), 1)]
        glide = np.linspace(0, 1, n) if len(songs) > 2 else np.ones(n)
        for g in glide:
            t += 60 / (now * (to / now) ** g)
            grid.append(t)
        now = to
    p = {"mood": mood_id, "seed": seed, "push": push, "pump": mood["pump"],
         "songs": [{"id": s.id, "title": s.title, "bpm": round(s.bpm, 1), "to": round(float(x), 1), "shift": k,
                    "key": f"{s.t['key']['tonic']} {s.t['key']['mode']}"} for s, x, k in zip(songs, tempo, shift)],
         "grid": [round(x, 5) for x in grid], "sections": secs}
    p["id"] = hashlib.sha256(json.dumps(p).encode()).hexdigest()[:12]
    p["_songs"] = songs
    return twist(p, seed, taste)


def _span(s: Song, part: dict, bars: int, per_beat: np.ndarray) -> np.ndarray:
    a = s.start + part["bar"] * 4
    x = per_beat[a:a + bars * 4]
    return np.concatenate([x, np.zeros((bars * 4 - len(x), *x.shape[1:]))]) if len(x) < bars * 4 else x


def twist(p: dict, seed: int, taste: dict | None = None) -> dict:
    """(Re)write the parts CyberDJ plays itself: beat, bass and chops. Instant, and no audio is re-rendered."""
    songs, mood = p["_songs"], MOODS[p["mood"]]
    beats = []
    for i, s in enumerate(songs):
        hits = (np.diff(np.r_[0, s.midi.ravel()]) != 0) & (s.midi.ravel() > 0)
        h = hits[s.start * 4:][:s.bars * 16].reshape(-1, 16).mean(0)
        b = groove.make_beat(s.t, h / (h.max() + 1e-6), p["songs"][i]["to"], mood, taste, 0 if seed == 0 else seed * 31 + i,
                             beats[-1]["style"] if beats else None)
        beats.append({**b, "bass": groove.make_bass(b, s.t, seed * 31 + i)})
    p["beats"] = beats
    for n, sec in enumerate(p["sections"]):
        sv, sm = songs[sec["voice"]["song"]], songs[sec["music"]["song"]]
        kv, km = p["songs"][sec["voice"]["song"]]["shift"], p["songs"][sec["music"]["song"]]["shift"]
        k = sm.t["key"]
        scale = {(k["tonic_pc"] + km + d) % 12 for d in SCALES[k["mode"]]}
        sec["beat_of"] = sec["music"]["song"]
        sec["roots"] = groove.chords(np.roll(_span(sm, sec["music"], sec["bars"], sm.bed), km, 1), scale)
        midi = _span(sv, sec["voice"], sec["bars"], sv.midi).ravel()
        midi = np.where(midi > 0, midi + kv, 0)
        act = _span(sv, sec["voice"], sec["bars"], sv.act)
        sec["chops"] = groove.make_chops(midi, act, sec["roots"], scale, seed * 131 + n)
        notes, i = [], 0                                            # the sung melody, as [step, length, midi]
        while i < len(midi):
            j = i + 1
            while j < len(midi) and midi[i] > 0 and abs(midi[j] - midi[i]) < .8:
                j += 1
            if midi[i] > 0 and act[i // 4] > .15:
                notes.append([i, j - i, round(float(midi[i]), 1)])
            i = j
        sec["notes"] = notes
    p["twist"] = seed
    return p


def public(p: dict) -> dict:
    return {k: v for k, v in p.items() if not k.startswith("_")}


def _cut(path: str, a: float, b: float) -> np.ndarray:
    """Seconds a..b of a stem, silence past the end."""
    with sf.SoundFile(path) as f:
        f.seek(min(f.frames, int(a * SR)))
        return f.read(int((b - a) * SR), dtype="float32", always_2d=True, fill_value=0)


def render(p: dict, index: int, lane: str) -> dict[str, np.ndarray]:
    """Audio for one section. `lane` is voice, music, drums or out; music and drums come back together."""
    sec = p["sections"][index]
    part = sec["out"] if lane == "out" else sec["voice" if lane == "voice" else "music"]
    s, k = p["_songs"][part["song"]], p["songs"][part["song"]]["shift"]
    bars = part.get("bars", sec["bars"])
    dst = np.array(p["grid"][sec["beat"]:sec["beat"] + bars * 4 + 1])
    i = s.start + part["bar"] * 4 + np.arange(bars * 4 + 1)
    step = float(np.median(np.diff(s.beats)))
    last = len(s.beats) - 1
    src = np.where(i <= last, s.beats[np.minimum(i, last)], s.beats[-1] + (i - last) * step)
    level = s.t["voice"]
    lo = max(0.0, src[0] - .5)
    audio = _cut(s.t["voice_file" if lane == "voice" else "bed_file"], lo, src[-1] + .5)
    if lane == "voice":
        gain = 10 ** (np.clip(-17 - level["voice_db"], -12, 12) / 20) if s.sings else 0.0
        out = {"voice": warp(audio, src - lo, dst, k + s.tuning) * gain}
    else:
        here = 20 * np.log10(np.sqrt(np.mean(audio ** 2)) + 1e-6)   # a quiet passage comes half-way up, a loud one half-way down
        even = np.clip((level["bed_db"] - here) / 2, -4, 5)
        gain = 10 ** (np.clip(-17 - level["bed_db"] + even, -12, 15) / 20)
        if lane == "out":
            out = {"out": warp(audio, src - lo, dst, k + s.tuning) * gain}
        else:
            music, drums = split_drums(audio)
            out = {"music": warp(music, src - lo, dst, k + s.tuning) * gain, "drums": warp(drums, src - lo, dst) * gain}
    ramp = np.linspace(0, 1, int(.004 * SR), dtype=np.float32)[:, None]
    fade = np.linspace(1, 0, int(.04 * SR), dtype=np.float32)[:, None]
    for y in out.values():
        y[:len(ramp)] *= ramp
        y[-len(fade):] *= fade
    return out


def write(p: dict, index: int, lane: str, folder: Path) -> Path:
    """Render a clip to disk (once) and return its file."""
    want = folder / p["id"] / f"{index}-{lane}.wav"
    if not want.exists():
        want.parent.mkdir(parents=True, exist_ok=True)
        for name, y in render(p, index, lane).items():
            f = want.with_name(f"{index}-{name}.wav")
            sf.write(str(f) + ".part", np.clip(y, -1, 1), SR, format="WAV", subtype="PCM_16")
            Path(str(f) + ".part").rename(f)
    return want
