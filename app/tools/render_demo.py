"""CLI: python -m app.tools.render_demo [--out demo.wav] — compile a built-in demo song and render it."""
from __future__ import annotations

import argparse
import json
import tempfile
from pathlib import Path

from app.bridge import compile_song
from app.playback.render import render_compiled

DEMO_SONG = '''import { chord, song, sound } from "walzerjs";

const prog = "<Am7 Fmaj7 Cmaj7 G7>";
const kick = sound("bd*4").gain(0.85);
const clap = sound("~ cp ~ cp").gain(0.35);
const hats = sound("hh*8").gain(0.18).swing(0.2, 4);
const bass = chord(prog).rootNotes(2).struct("x ~ x x ~ x ~ x").sound("bass").gain(0.22).duck(0.4);
const pad  = chord(prog).voicing().sound("pad").gain(0.045).room(0.35);
const hook = sound("e4 ~ a4 c5 b4 ~ a4 ~").sound("lead").gain(0.09).room(0.25);

export default song({ title: "CyberDJ demo", bpm: 118, bars: 8, seed: 3 },
  { kick, clap, bass, 0.4: { hats }, 0.65: { pad }, 0.85: { hook } });
'''


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default="cyberdj_demo.wav")
    ap.add_argument("--loops", type=float, default=2)
    args = ap.parse_args()
    tmp = Path(tempfile.mkdtemp(prefix="cyberdj-demo-"))
    song = tmp / "demo.music.js"; song.write_text(DEMO_SONG)
    c = compile_song(song, out_dir=tmp / "out")
    print("compiled:", json.dumps({"tracks": [t["name"] for t in c.manifest["tracks"]], "assets": len(c.manifest["assets"]),
                                   "bpm": c.manifest["bpm"], "bars": c.manifest["bars"]}))
    out = render_compiled(c, args.out, loops=args.loops, tail=2.0, intensity=1.0)
    print("rendered →", out)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
