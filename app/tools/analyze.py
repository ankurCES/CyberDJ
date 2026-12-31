"""CLI: python -m app.tools.analyze <audio> [--json] [--learn]

Analyses a file on device and prints the TrackAnalysis summary. With --learn it also
runs the self-evolving learner (first-analysis hook) and prints the outcome.
"""
from __future__ import annotations

import argparse
import json
import sys

from app.analysis.engine import analyze_file


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("file")
    ap.add_argument("--json", action="store_true", help="print the full TrackAnalysis JSON")
    ap.add_argument("--learn", action="store_true", help="run the skills learner on the analysis")
    args = ap.parse_args()
    a = analyze_file(args.file)
    if args.json:
        print(json.dumps(a, ensure_ascii=False, indent=1))
    else:
        k, t = a["key"], a["tempo"]
        print(f"{args.file}: {t['folded_bpm']:.1f} BPM (conf {t['confidence']:.2f}) · {k['tonic']} {k['mode']} {k['camelot']} (conf {k['confidence']:.2f}) · "
              f"swing {a['swing_estimate']:.2f} · density {a['timbre']['onset_density']:.1f}/s · LUFS {a['energy']['lufs_est']:.1f} · "
              f"mood v={a['mood_estimate']['valence']:.2f} a={a['mood_estimate']['arousal']:.2f} · sections {[s['label'] for s in a['sections']]}")
    if args.learn:
        from app.skills.learner import observe
        from app.skills.registry import load_builtin
        from app.skills.store import SkillStore
        lr = observe(a, load_builtin(), SkillStore())
        print(f"[skills] {lr.outcome}: {lr.message}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
