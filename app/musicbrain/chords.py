"""Key estimation from a song's own chord symbols (deterministic, for generated songs).

Method: parse every chord-like token in the module's string literals (notes/sounds are
lowercase, chord symbols are Uppercase → unambiguous), expand each chord into weighted
chord tones (root 3, third 2, fifth 1, 7th/9th 1), then score the 24 keys by diatonic fit
(share of tone weight inside the key's scale: major or natural minor). Ties are broken by
the first chord's root/quality (the first chord of a loop is the tonic or its relative),
then by the most frequent chord root.
"""
from __future__ import annotations

import re

from app.musicbrain.theory import PC_NAMES, camelot_code

_ENHARMONIC = {"A#": "Bb", "D#": "Eb", "G#": "Ab", "C#": "Db", "Fb": "E", "Cb": "B", "E#": "F", "B#": "C"}
_STRING_LITERAL = re.compile(r"[\"'`]([^\"'`\n]{1,200})[\"'`]")
_TOKEN_SPLIT = re.compile(r"[\s<>,\[\]|]+")
_CHORD_SYMBOL = re.compile(r"^[A-G][b#]?(?:maj|min|m|dim|aug|sus|add|°)?[0-9]*(?:sus[24]|add[0-9]+)?$")
_MAJOR_SCALE = {0, 2, 4, 5, 7, 9, 11}
_MINOR_SCALE = {0, 2, 3, 5, 7, 8, 10}


def _parse(symbol: str) -> tuple[int, str, set[int]] | None:
    """→ (root pc, 'major'|'minor', intervals)."""
    s = symbol.strip()
    if not s or s[0] not in "ABCDEFG":
        return None
    root, rest = s[0], s[1:]
    if rest[:1] in ("b", "#"):
        root, rest = root + rest[0], rest[1:]
    root = _ENHARMONIC.get(root, root)
    if root not in PC_NAMES:
        return None
    minor = rest.startswith("m") and not rest.startswith("maj")
    ivs = {0, 3 if minor else 4, 7}
    if "maj7" in rest:
        ivs.add(11)
    elif "7" in rest:
        ivs.add(10)
    if "9" in rest:
        ivs.add(2)
    if "sus2" in rest:
        ivs = {0, 2, 7}
    elif "sus" in rest:
        ivs = {0, 5, 7}
    return PC_NAMES.index(root), ("minor" if minor else "major"), ivs


def chord_symbols(song_js: str) -> list[str]:
    out: list[str] = []
    for m in _STRING_LITERAL.finditer(song_js or ""):
        for tok in _TOKEN_SPLIT.split(m.group(1)):
            if _CHORD_SYMBOL.match(tok) and _parse(tok):
                out.append(tok)
    return out


def key_from_chords(song_js: str) -> dict | None:
    syms = chord_symbols(song_js)
    parsed = [p for p in (_parse(s) for s in syms) if p]
    if len(parsed) < 2:
        return None
    root_counts: dict[int, int] = {}
    tone_weight = [0.0] * 12
    for pc, q, ivs in parsed:
        root_counts[pc] = root_counts.get(pc, 0) + 1
        for iv in ivs:
            tone_weight[(pc + iv) % 12] += 3.0 if iv == 0 else (2.0 if iv in (3, 4) else 1.0)
    total = sum(tone_weight)
    first_pc, first_q, _ = parsed[0]
    best = None
    for mode, scale in (("major", _MAJOR_SCALE), ("minor", _MINOR_SCALE)):
        for tonic in range(12):
            inside = sum(tone_weight[(tonic + iv) % 12] for iv in scale)
            fit = inside / total
            key = (round(fit, 4),
                   1 if tonic == first_pc else 0,
                   1 if (tonic == first_pc and mode == first_q) else 0,
                   root_counts.get(tonic, 0))
            if best is None or key > best[0]:
                best = (key, tonic, mode, fit)
    _, tonic, mode, fit = best
    return {"tonic": PC_NAMES[tonic], "tonic_pc": tonic, "mode": mode,
            "camelot": camelot_code(tonic, mode), "n_chords": len(parsed), "fit": round(fit, 3),
            "source": "chords"}
