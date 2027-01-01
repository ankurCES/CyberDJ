"""Multi-song DJ mix: library, mix preparation, brief, agent loop with staged segments."""
import json

import pytest

from app.analysis.slicing import prepare_mix_sources
from app.library import Library, analyze_cached
from app.llm.agent import SongAgent
from app.llm.fake import FakeClient
from app.musicbrain.brief import build_brief
from app.skills.registry import load_builtin


@pytest.fixture()
def two_sources(analyses, synth_dir):
    return [
        {"path": synth_dir / "house.wav", "analysis": analyses["house"], "label": "House Banger", "title": "House Banger"},
        {"path": synth_dir / "boombap.wav", "analysis": analyses["boombap"], "label": "Boomap Joint", "title": "Boomap Joint"},
    ]


def test_prepare_mix_sources(synth_dir, analyses, two_sources, tmp_path):
    manifest = prepare_mix_sources(two_sources, tmp_path / "mix")
    beds = [m for m in manifest if m["kind"] == "bed"]
    alts = [m for m in manifest if m["kind"] == "alt"]
    assert len(beds) == 2 and len(alts) >= 1
    for m in manifest:
        assert (tmp_path / "mix" / m["file"]).exists()
        assert m["bars"] in (8, 4)
        assert 0 < m["seconds"] < 30
        assert m["camelot"] in ("8A", "9A")
        assert abs(m["speed_to_mix"] - round(125.0 / m["bpm"], 4)) < 0.01
    assert beds[0]["id"] == "mix01_bed" and beds[1]["id"] == "mix02_bed"


def test_brief_mix_mode(analyses, two_sources, tmp_path):
    manifest = prepare_mix_sources(two_sources, tmp_path / "mix")
    brief = build_brief({"mode": "mix", "text": "mix these two into one continuous DJ set",
                         "bpm": 124, "duration_s": 60}, analyses["house"], load_builtin(), slices=manifest)
    assert brief["mode"] == "mix"
    assert brief["targets"]["duration_s"] == 60.0
    assert brief["targets"]["bars"] == 31        # 60 s at 124 BPM
    assert any(s["id"] == "dj.multi_track_mix" for s in brief["skills_applied"])
    mix_lines = [c for c in brief["constraints"] if "DJ-style MIX of 2 track" in c]
    assert mix_lines and ".speed(" in mix_lines[0] and "bass swap" in " ".join(brief["constraints"])
    assert [a["id"] for a in brief["assets"]][:2] == ["mix01_bed", "mix01_alt"]


def test_library_and_analysis_cache(synth_dir, analyses, tmp_path):
    lib = Library(tmp_path / "library")
    entry = lib.add(title="Test Song", url="u", path=synth_dir / "house.wav", duration=24.0)
    rows = lib.list()
    assert rows[0]["id"] == entry["id"] and rows[0]["title"] == "Test Song"
    a1, ev1 = analyze_cached(entry["file"], lib, learn=False)
    assert a1["tempo"]["folded_bpm"] == analyses["house"]["tempo"]["folded_bpm"]
    a2, ev2 = analyze_cached(entry["file"], lib, learn=False)
    assert ev2["outcome"] == "cached" and a2["source_hash"] == a1["source_hash"]
    assert lib.get(entry["id"]) is not None
    assert lib.remove(entry["id"]) and lib.list() == []


MIX_REPLY = '''```js
import { chord, samples, song, sound, stack } from "walzerjs";
samples({ mix01_bed: "mix01_bed.wav", mix01_alt: "mix01_alt.wav", mix02_bed: "mix02_bed.wav" }, "cyberdj://samples");
const segA = sound("mix01_bed").speed(1.0).gain(0.6).during("0-8");
const segB = sound("mix02_bed").speed(1.4222).gain(0.55).during("8-16");
const bed = stack(sound("bd*4").gain(0.8), sound("hh(8,16)").gain(0.15).swing(0.15, 4)).duck(0.35);
const bass = chord("<Am F C G>").rootNotes(2).struct("x ~ x ~").sound("bass").gain(0.2).duck(0.4);
export default song({ title: "Test Mix", bpm: 124, bars: 16, seed: 3 }, { segA, segB, bed, bass });
```
```json
{"title": "Test Mix", "bpm": 124, "key": "A minor", "camelot": "8A", "tracks": ["segA","segB","bed","bass"], "uses_samples": ["mix01_bed","mix01_alt","mix02_bed"], "rationale": "two segments beatmatched, one bed"}
```'''


def test_agent_generates_multi_track_mix(tmp_path, two_sources):
    sdir = tmp_path / "mix"
    manifest = prepare_mix_sources(two_sources, sdir)
    agent = SongAgent(FakeClient([MIX_REPLY]), load_builtin(), workdir=tmp_path / "work")
    res = agent.generate({"mode": "mix", "text": "mix them", "bpm": 124, "duration_s": 30},
                         two_sources[0]["analysis"], slices=manifest, slices_dir=sdir)
    assert res.ok, (res.error, [e["step"] for e in res.log])
    ids = [a["id"] for a in res.compiled.manifest["assets"]]
    assert any("mix01_bed" in i for i in ids) and any("mix02_bed" in i for i in ids)
    checks = {c["name"]: c for c in res.verdict["checks"]}
    assert checks["bpm"]["ok"] and checks["key"]["ok"] and checks["duration"]["ok"]
    assert res.sidecar["uses_samples"] == ["mix01_bed", "mix01_alt", "mix02_bed"]


def test_agent_mix_without_playing_segments_is_sent_back(tmp_path, two_sources):
    sdir = tmp_path / "mix"
    manifest = prepare_mix_sources(two_sources, sdir)
    broken = MIX_REPLY.split("export default song")[0] + 'export default song({ title: "Test Mix", bpm: 124, bars: 16, seed: 3 }, { bed, bass });\n```\n```json\n{"title": "T", "bpm": 124, "key": "A minor", "camelot": "8A", "tracks": ["bed","bass"], "uses_samples": [], "rationale": "x"}\n```'
    agent = SongAgent(FakeClient([broken, MIX_REPLY]), load_builtin(), workdir=tmp_path / "work")
    res = agent.generate({"mode": "mix", "text": "mix them", "bpm": 124, "duration_s": 30},
                         two_sources[0]["analysis"], slices=manifest, slices_dir=sdir)
    assert res.ok and res.attempts == 2
    assert any(e["step"] == "slice_check_failed" for e in res.log)
