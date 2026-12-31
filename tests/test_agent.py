import pytest

from app.llm.agent import SongAgent, extract_song, listen_back
from app.llm.fake import FakeClient
from app.skills.registry import load_builtin
from app.skills.store import SkillStore

GOOD = '''```js
import { chord, song, sound } from "walzerjs";

const prog = "<Am F C G>";
const kick = sound("bd*4").gain(0.85);
const clap = sound("~ cp ~ cp").gain(0.35);
const hats = sound("hh*8").gain(0.18).swing(0.2, 4);
const bass = chord(prog).rootNotes(2).struct("x ~ x x ~ x ~ x").sound("bass").gain(0.24).duck(0.4);
const keys = chord(prog).voicing().sound("keys").gain(0.06).room(0.3);

export default song({ title: "Loop A", bpm: 124, bars: 4, seed: 5 },
  { kick, clap, bass, 0.4: { hats }, 0.7: { keys } });
```
```json
{"title": "Loop A", "bpm": 124, "key": "A minor", "camelot": "8A", "tracks": ["kick","clap","bass","hats","keys"], "uses_samples": [], "rationale": "Am, 124 BPM, four-on-floor"}
```'''

BROKEN = '''```js
import { chord, song, sound } from "walzerjs";
const kick = sound("bd*4").gain(0.85).revreb(0.3);
export default song({ title: "T", bpm: 124, bars: 4 }, { kick });
```
```json
{"title": "T", "bpm": 124}
```'''


def test_extract_song():
    js, side = extract_song(GOOD)
    assert js.startswith("import { chord, song, sound }")
    assert side["title"] == "Loop A" and side["camelot"] == "8A"
    assert extract_song("no blocks") == (None, None)


def test_repair_then_listen_back_passes(tmp_path):
    client = FakeClient([BROKEN, GOOD])
    store = SkillStore(tmp_path / "skills")
    agent = SongAgent(client, load_builtin(), store=store, workdir=tmp_path / "work")
    res = agent.generate({"mode": "create", "text": "make a 124 bpm A minor house groove",
                          "bpm": 124, "key": "A minor", "camelot": "8A", "bars": 4})
    assert res.ok and res.attempts == 2
    steps = [e["step"] for e in res.log]
    assert steps == ["llm_reply", "compile_error", "llm_reply", "compiled", "listen_back"]
    assert "revreb" in res.log[1]["detail"]
    assert res.verdict["ok"] is True
    checks = {c["name"]: c for c in res.verdict["checks"]}
    assert checks["bpm"]["ok"] and checks["key"]["ok"] and checks["loudness"]["ok"] and checks["duration"]["ok"]
    assert res.render_wav and res.render_wav.exists()
    assert res.sidecar["title"] == "Loop A"


def test_listen_back_failure_triggers_revision(tmp_path):
    # target bpm 90 but the song says 124 → listen-back bpm check fails → one revision allowed
    client = FakeClient([GOOD, GOOD, GOOD])
    agent = SongAgent(client, load_builtin(), workdir=tmp_path / "work")
    res = agent.generate({"mode": "create", "text": "90 bpm", "bpm": 90, "bars": 4}, max_repairs=1, max_listen=1)
    assert res.attempts == 2
    assert any(e["step"] == "accepted_with_warnings" for e in res.log)
    # the revision request mentioned the failed bpm check
    assert any("bpm" in m["content"] and "FAIL" in m["content"] for m in client.calls[-1]["messages"] if m["role"] == "user")


def test_learn_from_output_updates_store(tmp_path, analyses):
    client = FakeClient([GOOD])
    store = SkillStore(tmp_path / "skills")
    agent = SongAgent(client, load_builtin(), store=store, workdir=tmp_path / "work", learn_from_output=True)
    res = agent.generate({"mode": "create", "text": "x", "bpm": 124, "key": "A minor", "camelot": "8A", "bars": 4})
    assert res.ok and res.learned_from_output is not None
    assert res.learned_from_output["outcome"] in ("known", "learned", "reinforced", "merged", "uncertain")
    assert store.events(), "the learner must log an audit event"


def test_listen_back_verdict_shape(tmp_path):
    client = FakeClient([GOOD])
    agent = SongAgent(client, load_builtin(), workdir=tmp_path / "work")
    res = agent.generate({"mode": "create", "text": "x", "bpm": 124, "key": "A minor", "camelot": "8A", "bars": 4})
    v = listen_back(res.render_wav, res.brief, tail_s=1.5)
    assert {"ok", "checks", "analysis"} <= set(v)
    assert [c["name"] for c in v["checks"]] == ["bpm", "key", "loudness", "duration"]
