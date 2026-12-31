from app.musicbrain.brief import build_brief
from app.profile.store import ProfileStore
from app.skills.registry import load_builtin


def test_profile_rate_summary(tmp_path, analyses):
    ps = ProfileStore(tmp_path / "profile.db")
    assert ps.summary() is None
    a = dict(analyses["house"]); a["source_hash"] = "h1"
    b = dict(analyses["pop"]); b["source_hash"] = "p1"
    d = dict(analyses["odd"]); d["source_hash"] = "o1"
    ps.rate(a, +1); ps.rate(b, +1); ps.rate(d, -1)
    assert ps.counts() == {"likes": 2, "dislikes": 1}
    s = ps.summary(load_builtin())
    assert s["n_likes"] == 2 and s["n_dislikes"] == 1
    assert 80 < s["bpm_mean"] < 130
    assert s["bpm_band"][0] == round(s["bpm_mean"] - 8, 1)
    assert s["nearest_genres"]
    # re-rating the same track replaces the old rating
    ps.rate(d, +1)
    assert ps.counts() == {"likes": 3, "dislikes": 0}
    # clearing
    ps.rate(d, 0)
    assert ps.counts() == {"likes": 2, "dislikes": 0}


def test_brief_likes_mode_uses_profile(tmp_path, analyses):
    builtin = load_builtin()
    ps = ProfileStore(tmp_path / "profile.db")
    a = dict(analyses["house"]); a["source_hash"] = "h1"; ps.rate(a, +1)
    prof = ps.summary(builtin)
    brief = build_brief({"mode": "likes", "text": "something I would like", "profile": prof}, None, builtin)
    assert brief["targets"]["bpm"] == float(prof["bpm_mean"])
    assert brief["profile"]["n_likes"] == 1
    assert any("taste profile" in c.lower() for c in brief["constraints"])
    assert any(s["id"] == "genre.house" for s in brief["skills_applied"]) or any(s["kind"] == "genre" for s in brief["skills_applied"])
