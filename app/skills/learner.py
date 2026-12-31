"""The self-evolving learner (SPEC §8.3): first-analysis novelty detection → learn / reinforce / merge.

Runs at the end of every first analysis of a content hash. Deterministic, no LLM, no network.
Learned skills are YAML in the user store — data + prompt text, never code.
"""
from __future__ import annotations

import datetime as _dt
from dataclasses import dataclass, field
from typing import Optional

import numpy as np

from app.skills.matcher import (TAU_MATCH, TAU_MERGE, TAU_NOVEL, distance,
                                fingerprint_from_analysis, rank)
from app.skills.registry import Skill, now_iso
from app.skills.store import SkillStore

MIN_DURATION_S = 15.0
MIN_TEMPO_CONF = 0.20
MIN_KEY_CONF = 0.15
STABLE_AT = 5


@dataclass
class LearnResult:
    outcome: str                                   # known|reinforced|learned|merged|uncertain|frozen
    distance: float = float("inf")
    skill_id: Optional[str] = None
    nearest: list[dict] = field(default_factory=list)
    message: str = ""
    skill: Optional[Skill] = None


def _status_for(obs: int) -> str:
    return "provisional" if obs <= 1 else ("reinforced" if obs < STABLE_AT else "stable")


def _run_mean(old: dict, new: dict, n_old: int, n_new: int = 1) -> dict:
    out = {}
    tot = n_old + n_new
    for k, v in new.items():
        if k not in old:
            out[k] = v
            continue
        if isinstance(v, list) and len(old[k]) == len(v):
            out[k] = [(a * n_old + b * n_new) / tot for a, b in zip(old[k], v)]
        else:
            out[k] = (old[k] * n_old + v * n_new) / tot
    for k in old:
        if k not in out:
            out[k] = old[k]
    return out


def _describe(analysis: dict, parent: Optional[Skill], dist: float) -> str:
    t, k, tm = analysis["tempo"], analysis["key"], analysis["timbre"]
    secs = " → ".join(f"{s['label']}({round(s['end_s'] - s['start_s'])}s)" for s in analysis["sections"])
    parent_txt = f"Nearest known style: {parent.name} ({parent.id}, distance {dist:.2f})." if parent else ""
    return (
        f"Auto-learned style (observed {analysis.get('source_hash', '?')}). "
        f"~{t['folded_bpm']:.0f} BPM, {k['tonic']} {k['mode']} ({k['camelot']}), swing {analysis.get('swing_estimate', 0):.2f}, "
        f"onset density {tm['onset_density']:.1f}/s, low-end {tm['low_ratio']:.0%}, centroid {tm['spectral_centroid_hz']:.0f} Hz, "
        f"flatness {tm['flatness']:.3f}, pulse clarity {tm['pulse_clarity']:.2f}. Structure: {secs}. {parent_txt} "
        f"Use this fingerprint as the base brief for the style (tempo band, swing, brightness, density); "
        f"borrow the parent's arrangement feel where the observation is silent."
    )


def _slug(name: str) -> str:
    keep = [c.lower() if c.isalnum() else "-" for c in name]
    s = "".join(keep)
    while "--" in s:
        s = s.replace("--", "-")
    return s.strip("-")[:48] or "style"


def _learn(fp: dict, analysis: dict, parent: Optional[Skill], goff: float, store: SkillStore) -> Skill:
    now = _dt.datetime.now()
    base = f"learned.style-{now:%Y%m%d-%H%M%S}"
    sid, i = base, 1
    while (store.learned_dir / f"{sid}.yaml").exists():
        i += 1; sid = f"{base}-{i}"
    t, k = analysis["tempo"], analysis["key"]
    name = f"Learned style · {t['folded_bpm']:.0f} BPM · {k['tonic']} {k['mode']} · near {parent.name}" if parent \
        else f"Learned style · {t['folded_bpm']:.0f} BPM · {k['tonic']} {k['mode']}"
    swing = float(analysis.get("swing_estimate", 0.0))
    params = {
        "bpm_band": [round(t["folded_bpm"] * 0.96, 1), round(t["folded_bpm"] * 1.04, 1)],
        "swing": [round(max(0.0, swing - 0.08), 2), round(min(1.0, swing + 0.08), 2)],
        "mode_bias": k["mode"], "tonic": k["tonic"], "camelot": k["camelot"],
    }
    if parent:
        for key in ("palette", "cores", "progressions"):
            if key in parent.params:
                params[key] = parent.params[key]
    skill = Skill(
        id=sid, kind="learned_style", name=name, knowledge=_describe(analysis, parent, goff),
        params=params, fingerprint=fp, source="learned", status="provisional", observations=1,
        parent=parent.id if parent else None,
        evidence={"sources": [analysis.get("source_hash", "?")], "first_seen": now_iso(), "last_seen": now_iso()},
        created_at=now_iso(), updated_at=now_iso(),
    )
    store.save(skill)
    return skill


def _reinforce(skill: Skill, fp: dict, analysis: dict, store: SkillStore) -> Skill:
    n = max(1, skill.observations)
    skill.fingerprint = _run_mean(skill.fingerprint, fp, n)
    skill.observations = n + 1
    skill.status = _status_for(skill.observations)
    srcs = skill.evidence.get("sources", [])
    h = analysis.get("source_hash", "?")
    if h not in srcs:
        srcs.append(h)
    skill.evidence["sources"] = srcs[-10:]
    skill.evidence["last_seen"] = now_iso()
    if skill.observations == 1:
        skill.created_at = skill.created_at or now_iso()
    store.save(skill)
    return skill


def _merge_close(store: SkillStore) -> list[tuple[str, str]]:
    """Merge learned skills whose centroids converged (< TAU_MERGE). Keeps the older one."""
    merged = []
    learned = store.list_learned()
    changed = True
    while changed:
        changed = False
        for i in range(len(learned)):
            for j in range(i + 1, len(learned)):
                a, b = learned[i], learned[j]
                d = distance(a.fingerprint, b.fingerprint)
                if d <= TAU_MERGE:
                    if (a.observations, b.created_at) >= (b.observations, a.created_at):
                        keep, drop = a, b
                    else:
                        keep, drop = b, a
                    na, nb = max(1, keep.observations), max(1, drop.observations)
                    keep.fingerprint = _run_mean(keep.fingerprint, drop.fingerprint, na, nb)
                    keep.observations = na + nb
                    keep.status = _status_for(keep.observations)
                    srcs = keep.evidence.get("sources", []) + drop.evidence.get("sources", [])
                    keep.evidence["sources"] = list(dict.fromkeys(srcs))[-10:]
                    keep.evidence["last_seen"] = now_iso()
                    store.save(keep)
                    store.delete(drop.id)
                    merged.append((keep.id, drop.id))
                    learned = store.list_learned()
                    changed = True
                    break
            if changed:
                break
    return merged


def observe(analysis: dict, builtin: list[Skill], store: SkillStore, frozen: bool = False) -> LearnResult:
    """First-analysis hook: match → (learn | reinforce | known) → merge → audit event."""
    fp = fingerprint_from_analysis(analysis)
    learned = store.list_learned()
    ranked = rank(list(builtin) + learned, fp)
    if not ranked:
        return LearnResult(outcome="uncertain", message="registry empty")
    best, best_d = ranked[0]
    nearest = [{"id": s.id, "kind": s.kind, "source": s.source, "distance": round(d, 3)}
               for s, d in ranked[:5]]
    res = LearnResult(outcome="known", distance=best_d, skill_id=best.id, nearest=nearest, skill=best)

    if frozen:
        res.outcome = "frozen"
        res.message = "skills frozen — no learning"
    elif best_d <= TAU_MATCH or (best_d <= TAU_NOVEL and best.source == "learned"):
        # known builtin, or close enough to an existing learned skill → reinforce the learned one
        if best.source == "learned":
            sk = _reinforce(best, fp, analysis, store)
            res.outcome, res.skill, res.skill_id = "reinforced", sk, sk.id
            res.message = f"reinforced {sk.name} ({sk.observations} observations, {sk.status})"
        else:
            res.outcome = "known"
            res.message = f"matches known style {best.name} (distance {best_d:.2f})"
    elif best_d <= TAU_NOVEL:
        res.outcome = "known"
        res.message = f"near known style {best.name} (distance {best_d:.2f}) — not novel enough to learn"
    else:
        conf_ok = (analysis["tempo"]["confidence"] >= MIN_TEMPO_CONF
                   and analysis["key"]["confidence"] >= MIN_KEY_CONF
                   and analysis["duration_s"] >= MIN_DURATION_S)
        if not conf_ok:
            res.outcome = "uncertain"
            res.message = "novel but low analysis confidence / too short — not learned"
        else:
            parent = best if best.source == "builtin" else None
            sk = _learn(fp, analysis, parent, best_d, store)
            res.outcome, res.skill, res.skill_id = "learned", sk, sk.id
            res.message = f"new style learned: {sk.name} (nearest {best.id} @ {best_d:.2f})"

    merged = _merge_close(store) if res.outcome in ("learned", "reinforced") else []
    if merged and res.outcome != "learned":
        res.outcome = "merged"
        res.message += f"; merged {merged}"
    store.log_event({"type": res.outcome, "skill_id": res.skill_id, "distance": round(res.distance, 3),
                     "nearest": nearest[:3], "source": analysis.get("source_hash"),
                     "message": res.message, "merged": merged})
    return res
