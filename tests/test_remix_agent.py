"""Full remix path: analysis → slices → staged samples → LLM song → compile → render → verdict."""
from pathlib import Path

from app.analysis.slicing import make_slices
from app.llm.agent import SongAgent
from app.llm.fake import FakeClient
from app.skills.registry import load_builtin

REMIX_REPLY = '''```js
import { chord, samples, song, sound } from "walzerjs";

samples({ slice_001: "slice_001.wav", slice_002: "slice_002.wav" }, "cyberdj://samples");

const prog = "<Am F C G>";
const src = sound("slice_001").gain(0.55);
const kick = sound("bd*4").gain(0.7);
const clap = sound("~ cp ~ cp").gain(0.3);
const hats = sound("hh*8").gain(0.15).swing(0.2, 4);
const bass = chord(prog).rootNotes(2).struct("x ~ x x ~ x ~ x").sound("bass").gain(0.22).duck(0.4);
const keys = chord(prog).voicing().sound("keys").gain(0.05).room(0.3);

export default song({ title: "Slice Remix", bpm: 124, bars: 4, seed: 9 },
  { src, kick, clap, bass, 0.4: { hats }, 0.7: { keys } });
```
```json
{"title": "Slice Remix", "bpm": 124, "key": "A minor", "camelot": "8A", "tracks": ["src","kick","clap","bass","hats","keys"], "uses_samples": ["slice_001","slice_002"], "rationale": "source slice as spine, Am progression, four-on-floor"}
```'''


def test_remix_with_staged_slices(tmp_path, synth_dir, analyses):
    sdir = tmp_path / "samples"
    slices = make_slices(synth_dir / "house.wav", analyses["house"], sdir, max_slices=6)
    assert len(slices) >= 2
    agent = SongAgent(FakeClient([REMIX_REPLY]), load_builtin(), workdir=tmp_path / "work")
    res = agent.generate({"mode": "remix", "text": "remix this track", "bpm": 124, "bars": 4,
                          "key": "A minor", "camelot": "8A"},
                         analyses["house"], slices=slices, slices_dir=sdir)
    assert res.ok, res.error
    assert res.attempts == 1
    ids = [a["id"] for a in res.compiled.manifest["assets"]]
    assert any("slice_001" in i for i in ids), ids
    assert res.compiled.warnings == []
    assert any("slice_001" in c for c in res.brief["constraints"])
    assert res.brief["assets"] == slices
    assert any(s["id"] == "remix.chop_and_rearrange" for s in res.brief["skills_applied"])
    checks = {c["name"]: c for c in res.verdict["checks"]}
    assert checks["key"]["ok"] and checks["bpm"]["ok"] and checks["duration"]["ok"]


MISSING_TRACK = REMIX_REPLY.replace(
    "{ src, kick, clap, bass, 0.4: { hats }, 0.7: { keys } }",
    "{ kick, clap, bass, 0.4: { hats }, 0.7: { keys } }")


def test_remix_without_playing_slices_is_sent_back(tmp_path, synth_dir, analyses):
    """The song compiles but omits the slice track from song(): the repair loop must catch it."""
    sdir = tmp_path / "samples"
    slices = make_slices(synth_dir / "house.wav", analyses["house"], sdir, max_slices=6)
    assert "src" in REMIX_REPLY and "src" not in MISSING_TRACK.split("export default")[1].split("```")[0]
    agent = SongAgent(FakeClient([MISSING_TRACK, REMIX_REPLY]), load_builtin(), workdir=tmp_path / "work")
    res = agent.generate({"mode": "remix", "text": "remix this", "bpm": 124, "bars": 4, "key": "A minor", "camelot": "8A"},
                         analyses["house"], slices=slices, slices_dir=sdir)
    assert res.ok and res.attempts == 2
    steps = [e["step"] for e in res.log]
    assert "slice_check_failed" in steps
    assert any("slice" in m["content"].lower() and m["role"] == "user" for m in agent.client.calls[-1]["messages"])
    assert any("slice_001" in a["id"] for a in res.compiled.manifest["assets"])
