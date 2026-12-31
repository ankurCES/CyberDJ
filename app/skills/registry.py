"""Skill registry: builtin researched skills (YAML banks) ∪ learned skills (user store)."""
from __future__ import annotations

import datetime as _dt
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional

import yaml

BUILTIN_DIR = Path(__file__).resolve().parent / "builtin"
SCALAR_DIMS = ("bpm", "minorness", "centroid", "flatness", "pulse", "density", "swing", "low")


def normalize_fingerprint(fp: dict) -> dict:
    """Fingerprints are stored human-readable (real BPM); the matcher speaks normalised 0..1."""
    out = dict(fp)
    if "bpm" in out and out["bpm"] > 1.5:
        out["bpm"] = float(min(1.0, max(0.0, (float(out["bpm"]) - 60.0) / 120.0)))
    return {k: ([float(x) for x in v] if isinstance(v, list) else float(v)) for k, v in out.items()}


@dataclass
class Skill:
    id: str
    kind: str                       # theory|creation|remix|engineering|dj|genre|learned_style
    name: str
    knowledge: str = ""
    params: dict = field(default_factory=dict)
    fingerprint: dict = field(default_factory=dict)
    version: int = 1
    source: str = "builtin"         # builtin | learned
    status: str = "builtin"         # builtin | provisional | reinforced | stable
    observations: int = 0
    parent: Optional[str] = None    # nearest known skill when learned
    evidence: dict = field(default_factory=dict)
    created_at: str = ""
    updated_at: str = ""

    def to_yaml_dict(self) -> dict:
        d = {"id": self.id, "kind": self.kind, "name": self.name, "knowledge": self.knowledge,
             "params": self.params, "fingerprint": self.fingerprint, "version": self.version,
             "source": self.source, "status": self.status, "observations": self.observations,
             "parent": self.parent, "evidence": self.evidence,
             "created_at": self.created_at, "updated_at": self.updated_at}
        return d

    @classmethod
    def from_yaml_dict(cls, d: dict, source: str = "builtin") -> "Skill":
        fp = normalize_fingerprint(d.get("fingerprint") or {})
        return cls(id=d["id"], kind=d.get("kind", "genre"), name=d.get("name", d["id"]),
                   knowledge=d.get("knowledge", ""), params=d.get("params") or {},
                   fingerprint=fp, version=int(d.get("version", 1)), source=source,
                   status=d.get("status", "builtin" if source == "builtin" else "provisional"),
                   observations=int(d.get("observations", 0)), parent=d.get("parent"),
                   evidence=d.get("evidence") or {}, created_at=d.get("created_at", ""),
                   updated_at=d.get("updated_at", ""))


def load_builtin() -> list[Skill]:
    skills: list[Skill] = []
    for f in sorted(BUILTIN_DIR.glob("*.yaml")):
        data = yaml.safe_load(f.read_text()) or {}
        for d in data.get("skills", []):
            skills.append(Skill.from_yaml_dict(d, source="builtin"))
    return skills


def now_iso() -> str:
    return _dt.datetime.now().replace(microsecond=0).isoformat()
