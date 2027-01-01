"""Brief builder: request + TrackAnalysis + skills registry → the constrained JSON the LLM turns into a song."""
from __future__ import annotations

import random
from typing import Any, Optional

from app.musicbrain.theory import (MOOD_TABLE, compatible, mood_quadrant, relationship)
from app.skills.matcher import fingerprint_from_analysis, rank
from app.skills.registry import Skill

CRAFT_BY_MODE = {
    "create": ["creation.arrangement_arc", "creation.melody_and_hooks", "creation.groove_and_swing", "theory.functional_harmony"],
    "mood": ["creation.arrangement_arc", "theory.modes_and_mood", "creation.groove_and_swing", "engineering.mix_balance_and_gain"],
    "random": ["creation.arrangement_arc", "creation.melody_and_hooks", "creation.groove_and_swing", "engineering.space_and_depth"],
    "remix": ["remix.chop_and_rearrange", "remix.layering_under_source", "remix.filter_journey_and_edits", "engineering.eq_and_dynamics"],
    "mix": ["dj.multi_track_mix", "remix.overlay_beats", "dj.phrase_and_transitions", "engineering.mix_balance_and_gain", "creation.arrangement_arc"],
    "enhance": ["remix.layering_under_source", "engineering.mix_balance_and_gain", "engineering.space_and_depth", "dj.harmonic_and_energy_mixing"],
    "likes": ["creation.arrangement_arc", "creation.melody_and_hooks", "engineering.mix_balance_and_gain", "dj.harmonic_and_energy_mixing"],
}


def compact_analysis(a: dict) -> dict:
    """Trim TrackAnalysis for the prompt: drop long arrays, keep the music-relevant summary."""
    e = a["energy"]
    rms = e["rms_500ms_db"]
    step = max(1, len(rms) // 16)
    return {
        "duration_s": a["duration_s"], "bpm": a["tempo"]["folded_bpm"], "bpm_confidence": a["tempo"]["confidence"],
        "key": {k: a["key"][k] for k in ("tonic", "mode", "camelot", "confidence")},
        "swing": a.get("swing_estimate"), "timbre": a["timbre"],
        "loudness": {"lufs_est": e["lufs_est"], "peak_db": e["peak_db"]},
        "energy_curve_db": [round(v) for v in rms[::step]][:24],
        "sections": [{"start_s": s["start_s"], "end_s": s["end_s"], "label": s["label"], "rms_db": s["rms_db"]} for s in a["sections"]],
        "mood_estimate": a["mood_estimate"],
        "chords": [h["chord"] for h in a.get("chord_hints", [])][:12],
        "beats_s": a["beats"]["times_s"][:8], "downbeats_s": a["beats"]["downbeats_s"][:4],
    }


def _skill_card(s: Skill, dist: Optional[float] = None) -> dict:
    card = {"id": s.id, "name": s.name, "kind": s.kind, "source": s.source, "status": s.status,
            "params": s.params, "knowledge": s.knowledge}
    if dist is not None:
        card["distance"] = round(dist, 2)
    return card


def build_brief(request: dict, analysis: Optional[dict], registry: list[Skill],
                slices: Optional[list[dict]] = None) -> dict:
    """request: {mode, text, valence, arousal, style, bpm, key, bars, seed, profile}."""
    auto = "remix"
    if analysis is not None and slices:
        if len({s.get("label") for s in slices}) > 1:
            auto = "mix"
    mode = (request.get("mode") or (auto if analysis is not None else "create")).lower()
    if mode not in CRAFT_BY_MODE:
        mode = "remix" if analysis is not None else "create"
    rng = random.Random(request.get("seed", 0) if request.get("seed") is not None else None)
    by_id = {s.id: s for s in registry}

    # --- mood ---------------------------------------------------------
    valence = request.get("valence")
    arousal = request.get("arousal")
    if valence is None or arousal is None:
        if analysis is not None:
            valence = analysis["mood_estimate"]["valence"]; arousal = analysis["mood_estimate"]["arousal"]
        else:
            valence, arousal = rng.uniform(-0.6, 0.8), rng.uniform(-0.4, 0.8)
    quadrant = mood_quadrant(valence, arousal)
    mood = dict(MOOD_TABLE[quadrant], quadrant=quadrant, valence=round(valence, 2), arousal=round(arousal, 2))

    # --- skills: fingerprint matches (source / any) + genre + core craft --------
    applied: list[dict] = []
    seen = set()

    def add(skill: Skill, dist: Optional[float] = None):
        if skill and skill.id not in seen:
            seen.add(skill.id); applied.append(_skill_card(skill, dist))

    matches: list[tuple[Skill, float]] = []
    if analysis is not None and registry:
        fp = fingerprint_from_analysis(analysis)
        matches = rank(registry, fp)

    style = (request.get("style") or "").strip().lower()
    genre_skill = None
    if style:
        for s in registry:
            if s.kind == "genre" and (style in s.id.lower() or style in s.name.lower()):
                genre_skill = s; break
    if genre_skill is None and matches:
        genre_skill = next((s for s, _ in matches if s.kind == "genre"), None)
    if genre_skill is None:
        names = mood.get("genres", [])
        if mode == "random":
            names = rng.sample(names, min(2, len(names)))
        for nm in names:
            cand = by_id.get(f"genre.{nm}")
            if cand:
                genre_skill = cand; break
    if genre_skill is not None:
        d = next((dd for s, dd in matches if s.id == genre_skill.id), None)
        add(genre_skill, d)

    # learned skills: always surface the closest ones (they are what the harness evolved)
    learned = [(s, d) for s, d in matches if s.source == "learned"]
    for s, d in learned[:2]:
        if d <= 3.0:
            add(s, d)
    if not matches:
        # no source audio: use learned skills whose bpm band contains the target
        for s in registry:
            if s.source == "learned":
                lo, hi = (s.params.get("bpm_band") or [0, 999])[:2]
                tb = request.get("bpm") or (sum(mood["bpm_band"]) / 2)
                if lo <= tb <= hi:
                    add(s); break

    for sid in CRAFT_BY_MODE.get(mode, CRAFT_BY_MODE["create"]):
        if sid in by_id:
            add(by_id[sid])
    # theory/mode helper when building from scratch
    if analysis is None and "theory.modes_and_mood" not in seen and "theory.modes_and_mood" in by_id:
        add(by_id["theory.modes_and_mood"])

    # --- targets ---------------------------------------------------------
    targets: dict[str, Any] = {}
    src = compact_analysis(analysis) if analysis is not None else None
    profile = request.get("profile") or None
    if request.get("bpm"):
        targets["bpm"] = float(request["bpm"])
    elif analysis is not None:
        targets["bpm"] = round(float(analysis["tempo"]["folded_bpm"]), 1)
    elif profile and profile.get("bpm_mean"):
        targets["bpm"] = float(profile["bpm_mean"])
    elif genre_skill is not None and genre_skill.params.get("bpm_band"):
        lo, hi = genre_skill.params["bpm_band"]
        targets["bpm"] = round(rng.uniform(lo, hi), 1)
    else:
        targets["bpm"] = round(rng.uniform(*mood["bpm_band"]), 1)

    if request.get("key"):
        targets["key"] = request["key"]
        targets["camelot"] = request.get("camelot")
    elif analysis is not None:
        targets["key"] = f"{analysis['key']['tonic']} {analysis['key']['mode']}"
        targets["camelot"] = analysis["key"]["camelot"]
    else:
        targets["key"] = f"{mood['mode']} (pick a tonic in that mode)"
    if analysis is not None and request.get("key") and request.get("camelot"):
        targets["key_relation_to_source"] = relationship(analysis["key"]["camelot"], request["camelot"])

    targets["bars"] = int(request.get("bars") or 0)
    if not targets["bars"] and request.get("duration_s"):
        bar_s = 4 * 60.0 / max(targets["bpm"], 20.0)
        targets["bars"] = int(min(512, max(4, round(float(request["duration_s"]) / bar_s))))
        targets["duration_s"] = round(float(request["duration_s"]), 1)
    if not targets["bars"]:
        targets["bars"] = 16 if mode == "remix" else 8
    targets["mood"] = {"quadrant": quadrant, "valence": round(valence, 2), "arousal": round(arousal, 2),
                       "mode_bias": mood["mode"], "bpm_band": mood["bpm_band"],
                       "brightness": mood["brightness"], "suggested_progressions": mood["progressions"]}
    if genre_skill is not None and genre_skill.params.get("progressions"):
        targets["suggested_progressions"] = genre_skill.params["progressions"]
    if genre_skill is not None and genre_skill.params.get("palette"):
        targets["palette"] = genre_skill.params["palette"]
    if genre_skill is not None and genre_skill.params.get("swing"):
        targets["swing"] = genre_skill.params["swing"]
    learned_match = next(((s, d) for s, d in learned if d <= 3.0), None)
    if learned_match:
        lp = learned_match[0].params
        targets["learned_style"] = {"skill_id": learned_match[0].id, "bpm_band": lp.get("bpm_band"),
                                    "swing": lp.get("swing"), "mode_bias": lp.get("mode_bias"),
                                    "tonic": lp.get("tonic"), "camelot": lp.get("camelot"),
                                    "observed": round(learned_match[1], 2)}

    # --- constraints -------------------------------------------------------
    constraints = [
        "Only use documented Walzer functions and bundled sound names.",
        "Always use .voicing() on chord() parts; bass = chord(...).rootNotes(2).",
        "Set a seed in song(); the loop is seamless — arrange within `bars` bars.",
        f"Target tempo: {targets['bpm']} BPM (song bpm field). Keep within ±2 BPM unless the user asks for a tempo change.",
    ]
    if analysis is not None:
        src_cam = analysis["key"]["camelot"]
        constraints.append(
            f"Source key is {targets.get('camelot', src_cam)} ({targets['key']}). Write chords in a Camelot-compatible key: "
            f"same key, relative ({src_cam[:-1]}{'B' if src_cam.endswith('A') else 'A'}), or ±1 neighbour — unless the user explicitly asks for a lift (+2) or a clash."
        )
        constraints.append(f"Source tempo is {targets['bpm']:.0f} BPM; stay within ±4% unless asked.")
    if mode == "mix":
        by_label: dict[str, list[dict]] = {}
        for seg in (slices or []):
            by_label.setdefault(seg.get("label", "?"), []).append(seg)
        parts = []
        for label, segs in by_label.items():
            ids = ", ".join(x["id"] for x in segs)
            parts.append(f"{label}: segments [{ids}] at {segs[0]['bpm']} BPM ({segs[0]['camelot']}), "
                         f"{segs[0]['bars']}-bar bed + {segs[0].get('kind','alt')} material, beatmatch with .speed({segs[0].get('speed_to_mix')})")
        constraints.append("This is a DJ-style MIX of " + str(len(by_label)) + " track(s) overlaid into ONE continuous arrangement: " + "; ".join(parts) + ".")
        constraints.append("Sequence segments in 8/16-bar phrases with .during() windows; never cut mid-phrase; use proper DJ transitions: bass swap, EQ swap (close the outgoing's highs while the incoming opens), filter sweep, or a reverb/delay wash that rings into the next segment.")
        constraints.append("Keep ONE drum bed driving the whole mix and duck it under whichever segment is the focus; alternate A-material (beds) and B-material (alt segments) for an energy arc.")
    elif mode == "remix":
        constraints.append("This is a REMIX of the source: use the staged slice assets (see assets) as the musical spine, plus bundled sounds for new layers.")
    elif mode == "enhance":
        constraints.append("Enhance: keep the source prominent (slice asset track) and add complementary layers in its key and tempo.")
    if slices:
        constraints.append("Use ONLY these slice ids in samples({...}, \"cyberdj://samples\"): " + ", ".join(s["id"] for s in slices))

    brief = {
        "brief_version": 1, "mode": mode, "request": request.get("text", ""),
        "targets": targets,
        "source": src,
        "assets": slices or [],
        "skills_applied": applied,
        "constraints": constraints,
    }
    if profile:
        brief["profile"] = profile
        if profile.get("n_likes"):
            genres = ", ".join(g["id"].replace("genre.", "") for g in profile.get("nearest_genres", [])) or "unspecified"
            constraints.append(
                f"User taste profile (from {profile['n_likes']} liked tracks): centre on ~{profile.get('bpm_mean')} BPM "
                f"(stay within {profile.get('bpm_band')} BPM), nearest genres: {genres}, "
                f"minor-leaning={profile.get('minorness')}, brightness={profile.get('brightness')}, "
                f"swing={profile.get('swing')}, onset-density={profile.get('density')}. Bias groove, timbre and harmony toward this."
            )
        if profile.get("n_dislikes"):
            constraints.append(f"User has disliked {profile['n_dislikes']} track(s): avoid repeating an obviously similar vibe to those.")
    if request.get("seed") is not None:
        brief["seed"] = request["seed"]

    # hard check: a requested key shift must be explainable
    if analysis is not None and request.get("camelot"):
        rel = relationship(analysis["key"]["camelot"], request["camelot"])
        brief["targets"]["key_relation_to_source"] = rel
    return brief
