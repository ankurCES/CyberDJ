"""CLI: python -m app.tools.learn_check <audio files…> [--reset] — run the self-evolving learner on each file."""
from __future__ import annotations

import argparse

from app.analysis.engine import analyze_file
from app.skills.learner import observe
from app.skills.registry import load_builtin
from app.skills.store import SkillStore


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("files", nargs="*")
    ap.add_argument("--reset", action="store_true", help="delete all learned skills first")
    args = ap.parse_args()
    store = SkillStore()
    if args.reset:
        print("removed learned skills:", store.reset())
    builtin = load_builtin()
    for f in args.files:
        a = analyze_file(f)
        lr = observe(a, builtin, store)
        top = ", ".join(f"{m['id']}@{m['distance']}" for m in lr.nearest[:3])
        print(f"{f}: {lr.outcome} — {lr.message}\n    nearest: {top}")
    print("learned skills now:", [(s.id, s.status, s.observations) for s in store.list_learned()])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
