import time

import pytest

from app.musicbrain.brief import build_brief
from app.skills.learner import observe
from app.skills.matcher import TAU_MATCH, TAU_NOVEL, fingerprint_from_analysis, rank
from app.skills.registry import Skill, load_builtin
from app.skills.store import SkillStore


@pytest.fixture()
def store(tmp_path):
    return SkillStore(tmp_path / "skills")


@pytest.fixture(scope="module")
def builtin():
    return load_builtin()


def test_builtin_library_shape(builtin):
    kinds = {s.kind for s in builtin}
    assert {"theory", "creation", "remix", "engineering", "dj", "genre"} <= kinds
    genres = [s for s in builtin if s.kind == "genre"]
    assert len(genres) >= 16
    for s in builtin:
        assert s.knowledge.strip(), s.id
        if s.kind == "genre":
            assert {"bpm", "pulse", "density", "swing", "low"} <= set(s.fingerprint)
            assert len(s.fingerprint.get("arc", [])) == 8
        assert s.source == "builtin" and s.status == "builtin"


def test_genre_matching(builtin, analyses):
    for name, expected in (("house", "genre.house"), ("boombap", "genre.hip_hop_boom_bap"), ("pop", "genre.pop")):
        fp = fingerprint_from_analysis(analyses[name])
        best, dist = rank(builtin, fp)[0]
        assert best.id == expected, (name, best.id, dist)
        assert dist <= TAU_MATCH, (name, dist)


def test_novel_track_is_far_from_everything(builtin, analyses):
    fp = fingerprint_from_analysis(analyses["odd"])
    best, dist = rank(builtin, fp)[0]
    assert dist > TAU_NOVEL, (best.id, dist)


def test_learner_lifecycle(builtin, analyses, store):
    a_odd = dict(analyses["odd"]); a_odd["source_hash"] = "odd-1"
    r1 = observe(a_odd, builtin, store)
    assert r1.outcome == "learned" and r1.skill is not None
    s = r1.skill
    assert s.source == "learned" and s.status == "provisional" and s.observations == 1
    assert s.parent and s.parent.startswith("genre.")
    assert s.id in {x.id for x in store.list_learned()}
    assert [e["type"] for e in store.events()] == ["learned"]

    # a variant of the same style → reinforced, no new skill
    a2 = dict(analyses["odd"]); a2["source_hash"] = "odd-2"
    a2["tempo"] = dict(a2["tempo"], folded_bpm=a2["tempo"]["folded_bpm"] + 2.5)
    a2["swing_estimate"] = min(1.0, a2["swing_estimate"] + 0.03)
    r2 = observe(a2, builtin, store)
    assert r2.outcome == "reinforced" and r2.skill_id == s.id
    sk = [x for x in store.list_learned() if x.id == s.id][0]
    assert sk.observations == 2 and sk.status == "reinforced"

    # a known style → known, nothing learned
    r3 = observe(dict(analyses["house"], source_hash="house-1"), builtin, store)
    assert r3.outcome == "known" and r3.skill_id == "genre.house"
    assert len(store.list_learned()) == 1


def test_learner_promotes_to_stable(builtin, analyses, store):
    a = dict(analyses["odd"]); a["source_hash"] = "odd-0"
    observe(a, builtin, store)
    for i in range(4):
        v = dict(analyses["odd"]); v["source_hash"] = f"odd-{i + 2}"
        observe(v, builtin, store)
    sk = store.list_learned()[0]
    assert sk.observations == 5 and sk.status == "stable"


def test_learner_frozen_makes_no_writes(builtin, analyses, store):
    a = dict(analyses["odd"]); a["source_hash"] = "odd-f"
    r = observe(a, builtin, store, frozen=True)
    assert r.outcome == "frozen"
    assert store.list_learned() == []


def test_learner_uncertain_short_track(builtin, analyses, store):
    a = dict(analyses["odd"]); a["source_hash"] = "odd-short"; a["duration_s"] = 5.0
    r = observe(a, builtin, store)
    assert r.outcome == "uncertain" and store.list_learned() == []


def test_merge_close_learned_skills(builtin, analyses, store):
    a = dict(analyses["odd"]); a["source_hash"] = "odd-a"
    r = observe(a, builtin, store)
    sid = r.skill.id
    # plant a second learned skill with (almost) the same fingerprint as if it drifted closer
    dup = Skill(id="learned.style-dup", kind="learned_style", name="duplicate", knowledge="x",
                fingerprint=dict(r.skill.fingerprint), source="learned", status="provisional",
                observations=1, parent=r.skill.parent, created_at="2000-01-01T00:00:00", updated_at="2000-01-01T00:00:00")
    store.save(dup)
    r2 = observe(dict(analyses["odd"], source_hash="odd-b"), builtin, store)
    assert r2.outcome == "merged"
    assert len(store.list_learned()) == 1


def test_reset(store, builtin, analyses):
    observe(dict(analyses["odd"], source_hash="odd-r"), builtin, store)
    assert store.reset() == 1 and store.list_learned() == []


def test_brief_uses_learned_skill_and_assets(builtin, analyses, store):
    observe(dict(analyses["odd"], source_hash="odd-1"), builtin, store)
    registry = builtin + store.list_learned()
    slices = [{"id": "slice_001", "file": "slice_001.wav", "t0": 0.0, "t1": 3.8, "bars": 2, "rms_db": -15.0, "centroid_hz": 1200}]
    brief = build_brief({"mode": "remix", "text": "remix this darker", "valence": -0.6, "arousal": 0.6},
                        analyses["odd"], registry, slices=slices)
    ids = [s["id"] for s in brief["skills_applied"]]
    assert any(i.startswith("learned.") for i in ids)
    assert {"genre.hip_hop_boom_bap", "remix.chop_and_rearrange"} <= set(ids)
    assert brief["assets"] == slices
    assert brief["targets"]["bpm"] == round(analyses["odd"]["tempo"]["folded_bpm"], 1)
    assert brief["targets"]["camelot"] == analyses["odd"]["key"]["camelot"]
    assert any("slice_001" in c for c in brief["constraints"])
    assert brief["targets"]["mood"]["quadrant"] == "angry_dark"
    # skills knowledge travels into the prompt material
    learned_card = [s for s in brief["skills_applied"] if s["source"] == "learned"][0]
    assert "Auto-learned style" in learned_card["knowledge"]


def test_brief_mood_mode_without_analysis(builtin):
    brief = build_brief({"mode": "mood", "text": "something euphoric", "valence": 0.7, "arousal": 0.7, "bpm": 126}, None, builtin)
    assert brief["mode"] == "mood"
    assert brief["targets"]["bpm"] == 126.0
    assert brief["targets"]["mood"]["quadrant"] == "euphoric"
    assert brief["source"] is None
    assert any(s["kind"] == "genre" for s in brief["skills_applied"])
    assert any(s["id"] == "theory.modes_and_mood" for s in brief["skills_applied"])
