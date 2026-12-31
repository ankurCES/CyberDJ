"""Deterministic music-theory helpers (no LLM, no I/O): Camelot wheel, mood table, Euclid."""
from __future__ import annotations

PC_NAMES = ["C", "Db", "D", "Eb", "E", "F", "F#", "G", "Ab", "A", "Bb", "B"]
# Camelot wheel codes: 1A..12A minor, 1B..12B major
_MINOR_TO_CODE = {9: "8A", 4: "9A", 11: "10A", 6: "11A", 1: "12A", 8: "1A", 3: "2A", 10: "3A", 5: "4A", 0: "5A", 7: "6A", 2: "7A"}
_MAJOR_TO_CODE = {0: "8B", 7: "9B", 2: "10B", 9: "11B", 4: "12B", 11: "1B", 6: "2B", 1: "3B", 8: "4B", 3: "5B", 10: "6B", 5: "7B"}
_CODE_TO_KEY = {}
for _pc, _c in _MINOR_TO_CODE.items():
    _CODE_TO_KEY[_c] = (PC_NAMES[_pc], "minor")
for _pc, _c in _MAJOR_TO_CODE.items():
    _CODE_TO_KEY[_c] = (PC_NAMES[_pc], "major")


def parse_camelot(code: str) -> tuple[int, str]:
    """'8A' → (8, 'A'); raises ValueError on nonsense."""
    code = code.strip().upper()
    if len(code) < 2 or code[-1] not in "AB":
        raise ValueError(f"bad Camelot code: {code!r}")
    n = int(code[:-1])
    if not 1 <= n <= 12:
        raise ValueError(f"bad Camelot number: {code!r}")
    return n, code[-1]


def format_camelot(n: int, letter: str) -> str:
    n = ((n - 1) % 12) + 1
    return f"{n}{letter.upper()}"


def relationship(a: str, b: str) -> str:
    """Harmonic relationship between two Camelot codes (DJ harmonic-mixing rules)."""
    na, la = parse_camelot(a)
    nb, lb = parse_camelot(b)
    if la == lb and na == nb:
        return "same_key"
    if la != lb and na == nb:
        return "relative"            # 8A ↔ 8B: Am ↔ C
    d = (nb - na) % 12
    if d in (1, 11):
        return "adjacent"            # ±1 on the wheel (5th up/down): smooth, low energy change
    if d in (2, 10):
        return "energy_jump"         # ±2: lift/"energy boost" transition — allowed but flagged
    return "clash"                   # ≥3 steps away — avoid


def compatible(a: str, b: str, allow_energy_jump: bool = False) -> bool:
    rel = relationship(a, b)
    return rel in ("same_key", "relative", "adjacent") or (allow_energy_jump and rel == "energy_jump")


def neighbours(code: str) -> list[str]:
    n, letter = parse_camelot(code)
    return [format_camelot(n, letter), format_camelot(n + 1, letter), format_camelot(n - 1, letter),
            format_camelot(n, "B" if letter == "A" else "A")]


# Mood quadrant → concrete musical parameters (SPEC §7.4)
MOOD_TABLE = {
    "euphoric":  {"valence": (0.3, 1.0), "arousal": (0.3, 1.0), "bpm_band": [122, 132], "mode": "major",
                  "progressions": ["I V vi IV", "I IV V vi", "vi IV I V"], "density": "high",
                  "brightness": "high (lpf open, bright hats)", "swing": [0.0, 0.1],
                  "genres": ["house", "disco", "pop", "synthwave", "afrobeat"]},
    "content":   {"valence": (0.3, 1.0), "arousal": (-1.0, 0.3), "bpm_band": [90, 110], "mode": "major",
                  "progressions": ["I V vi IV", "I vi IV V", "I IV V vi"], "density": "medium",
                  "brightness": "medium", "swing": [0.05, 0.2],
                  "genres": ["pop", "rnb", "afrobeat", "disco", "lofi_hiphop"]},
    "angry_dark": {"valence": (-1.0, -0.3), "arousal": (0.3, 1.0), "bpm_band": [128, 160], "mode": "minor",
                   "progressions": ["i bII bVII", "i VI iv v", "i bVI bVII"], "density": "high, broken",
                   "brightness": "medium, saturated", "swing": [0.0, 0.08],
                   "genres": ["techno", "drum_and_bass", "dubstep", "trap", "rock"]},
    "melancholic": {"valence": (-1.0, -0.3), "arousal": (-1.0, 0.3), "bpm_band": [70, 95], "mode": "minor",
                    "progressions": ["i VI III VII", "i iv VI v", "i VII VI VII"], "density": "low–medium",
                    "brightness": "low (lpf 2–6 kHz)", "swing": [0.1, 0.4],
                    "genres": ["lofi_hiphop", "ambient", "cinematic", "rnb", "hip_hop_boom_bap"]},
}


def mood_quadrant(valence: float, arousal: float) -> str:
    v = 0.3 if valence > 0.3 else (-0.3 if valence < -0.3 else 0.0)
    a = 0.3 if arousal > 0.3 else (-0.3 if arousal < -0.3 else 0.0)
    if v >= 0 and a >= 0: return "euphoric"
    if v >= 0 and a <= 0: return "content"
    if v <= 0 and a >= 0: return "angry_dark"
    return "melancholic"


def euclid(k: int, n: int, rot: int = 0) -> str:
    """Bjorklund/Euclidean rhythm as a notation string: 'x' hits, '.' rests ('x...x...' etc)."""
    if n <= 0 or k <= 0:
        return "." * max(n, 0)
    k = min(k, n)
    pattern = []
    for i in range(n):
        pattern.append("x" if (i * k) % n < k else ".")
    pattern = pattern[-rot:] + pattern[:-rot] if rot else pattern
    return "".join(pattern)


def euclid_spec(k: int, n: int, rot: int = 0) -> str:
    """Walzer notation form: 'a(3,8)' / 'a(3,8,2)' — caller prefixes the sound name."""
    return f"({k},{n})" if not rot else f"({k},{n},{rot})"


def camelot_code(pc: int, mode: str) -> str:
    """(pitch class 0..11, 'major'|'minor') → Camelot wheel code."""
    return (_MINOR_TO_CODE if mode == "minor" else _MAJOR_TO_CODE)[pc % 12]
