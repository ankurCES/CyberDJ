"""Learned-skill store: <appdata>/skills/learned/<id>.yaml + events.log (audit)."""
from __future__ import annotations

import json
from pathlib import Path

import yaml

from app.paths import data_dir
from app.skills.registry import Skill, now_iso


class SkillStore:
    def __init__(self, root: str | Path | None = None):
        self.root = Path(root) if root else data_dir() / "skills"
        self.learned_dir = self.root / "learned"
        self.learned_dir.mkdir(parents=True, exist_ok=True)
        self.log_path = self.root / "events.jsonl"

    # -- learned skills --------------------------------------------------
    def list_learned(self) -> list[Skill]:
        out = []
        for f in sorted(self.learned_dir.glob("*.yaml")):
            try:
                d = yaml.safe_load(f.read_text())
                if d:
                    out.append(Skill.from_yaml_dict(d, source="learned"))
            except Exception:
                continue
        return out

    def save(self, skill: Skill) -> Path:
        skill.source = "learned"
        skill.updated_at = now_iso()
        if not skill.created_at:
            skill.created_at = skill.updated_at
        path = self.learned_dir / f"{skill.id}.yaml"
        path.write_text(yaml.safe_dump(skill.to_yaml_dict(), sort_keys=False, allow_unicode=True))
        return path

    def delete(self, skill_id: str) -> None:
        f = self.learned_dir / f"{skill_id}.yaml"
        if f.exists():
            f.unlink()

    def reset(self) -> int:
        n = 0
        for f in self.learned_dir.glob("*.yaml"):
            f.unlink(); n += 1
        return n

    # -- audit log ------------------------------------------------------
    def log_event(self, event: dict) -> None:
        event = dict(event, ts=now_iso())
        with self.log_path.open("a") as fh:
            fh.write(json.dumps(event, ensure_ascii=False) + "\n")

    def events(self, limit: int = 200) -> list[dict]:
        if not self.log_path.exists():
            return []
        lines = self.log_path.read_text().splitlines()[-limit:]
        out = []
        for ln in lines:
            try:
                out.append(json.loads(ln))
            except Exception:
                pass
        return out
