"""CLI: python -m app.tools.generate — ask the LLM-DJ for a song (headless).

  python -m app.tools.generate --mode create --text "make a 118 bpm A minor house groove" --bpm 118 --key "A minor" --camelot 8A
  python -m app.tools.generate --mode remix --text "remix this darker" --source track.wav
  python -m app.tools.generate --fake --out /tmp/out        # scripted LLM, no network

Prints every agent step (brief → LLM → compile/repair → listen-back) and writes
<out>/song.music.js + <out>/render.wav + <out>/brief.json.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from app.llm.agent import SongAgent
from app.skills.registry import load_builtin
from app.skills.store import SkillStore

FAKE_REPLY = '''```js
import { chord, song, sound } from "walzerjs";

const prog = "<Am F C G>";
const kick = sound("bd*4").gain(0.85);
const clap = sound("~ cp ~ cp").gain(0.35);
const hats = sound("hh*8").gain(0.18).swing(0.2, 4);
const bass = chord(prog).rootNotes(2).struct("x ~ x x ~ x ~ x").sound("bass").gain(0.24).duck(0.4);
const keys = chord(prog).voicing().sound("keys").gain(0.06).room(0.3);

export default song({ title: "Fake demo loop", bpm: 124, bars: 4, seed: 5 },
  { kick, clap, bass, 0.4: { hats }, 0.7: { keys } });
```
```json
{"title": "Fake demo loop", "bpm": 124, "key": "A minor", "camelot": "8A", "tracks": ["kick","clap","bass","hats","keys"], "uses_samples": [], "rationale": "scripted fake reply for tests/demos"}
```'''


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--mode", default="create")
    ap.add_argument("--text", default="create a beat")
    ap.add_argument("--bpm", type=float)
    ap.add_argument("--bars", type=int)
    ap.add_argument("--key")
    ap.add_argument("--camelot")
    ap.add_argument("--valence", type=float)
    ap.add_argument("--arousal", type=float)
    ap.add_argument("--source", help="audio file to analyse + remix (wav/mp3/...)")
    ap.add_argument("--fake", action="store_true", help="use a scripted offline LLM (no network)")
    ap.add_argument("--out", default="cyberdj-out")
    ap.add_argument("--no-learn", action="store_true", help="do not run the learner on the output")
    args = ap.parse_args()

    out = Path(args.out); out.mkdir(parents=True, exist_ok=True)
    store = SkillStore()
    builtin = load_builtin()
    analysis = slices = sdir = None
    if args.source:
        from app.analysis.engine import analyze_file
        from app.analysis.slicing import make_slices
        from app.skills.learner import observe
        analysis = analyze_file(args.source)
        lr = observe(analysis, builtin, store)
        print(f"[skills] first analysis: {lr.outcome} — {lr.message}")
        if args.mode in ("remix", "enhance"):
            sdir = out / "slices"
            slices = make_slices(args.source, analysis, sdir, max_slices=8)
            print(f"[slices] {[s['id'] for s in slices]}")
    registry = builtin + store.list_learned()

    if args.fake:
        from app.llm.fake import FakeClient
        client = FakeClient([FAKE_REPLY])
    else:
        from app.llm.client import LLMClient
        client = LLMClient()

    req = {"mode": args.mode, "text": args.text, "bpm": args.bpm, "bars": args.bars,
           "key": args.key, "camelot": args.camelot, "valence": args.valence, "arousal": args.arousal}
    agent = SongAgent(client, registry, store=store, workdir=out / "work", learn_from_output=not args.no_learn)
    res = agent.generate(req, analysis, slices=slices, slices_dir=sdir)
    (out / "brief.json").write_text(json.dumps(res.brief, ensure_ascii=False, indent=1))
    for e in res.log:
        print(f"  · {e['step']}: {e.get('detail', '')[:200]}")
    if res.verdict:
        for c in res.verdict["checks"]:
            print(f"  listen-back {c['name']}: {'PASS' if c['ok'] else 'FAIL'} — {c['detail']}")
    if res.learned_from_output:
        print(f"[skills] output observation: {res.learned_from_output['outcome']} — {res.learned_from_output['message']}")
    if res.ok and res.compiled is not None:
        (out / "song.music.js").write_text(res.song_js)
        from app.playback.render import render_compiled
        wav = render_compiled(res.compiled, out / "render.wav", loops=2, tail=2.0)
        print(f"✓ song written: {out / 'song.music.js'} · audio: {wav}")
        if res.sidecar:
            print("", json.dumps(res.sidecar, ensure_ascii=False))
        return 0
    print("✗ generation failed:", res.error)
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
