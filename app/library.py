"""Track library: downloaded songs become named, analysable library entries (multi-select sources).

Layout: <data>/library/<id>/  (meta.json + audio.wav)   · analysis cache: <data>/analysis/<hash>.json
"""
from __future__ import annotations

import hashlib
import json
import re
import time
from pathlib import Path

from app.paths import data_dir


def slugify(text: str, max_len: int = 48) -> str:
    s = re.sub(r"[^a-zA-Z0-9]+", "-", (text or "track").strip()).strip("-").lower()
    return (s[:max_len].rstrip("-")) or "track"


def file_hash(path: str | Path) -> str:
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()[:16]


class Library:
    def __init__(self, root: str | Path | None = None):
        self.root = Path(root) if root else data_dir() / "library"
        self.root.mkdir(parents=True, exist_ok=True)
        self.analysis_dir = data_dir() / "analysis"
        self.analysis_dir.mkdir(parents=True, exist_ok=True)

    # ---- entries ---------------------------------------------------------
    def add(self, *, title: str, url: str = "", path: str | Path, duration: float = 0.0,
            move: bool = False) -> dict:
        """Add an entry. `move=True` relocates the file (use only for files we own, e.g. the
        ingest dir); otherwise the source is copied and left in place."""
        entry_id = f"{slugify(title)}-{file_hash(path)[:6]}"
        d = self.root / entry_id
        d.mkdir(parents=True, exist_ok=True)
        dest = d / "audio.wav"
        if Path(path).resolve() != dest.resolve():
            if dest.exists():
                dest.unlink()
            if move:
                Path(path).rename(dest)
            else:
                import shutil
                shutil.copy2(path, dest)
        meta = {"id": entry_id, "title": title, "url": url, "duration": round(float(duration or 0), 2),
                "added": time.strftime("%Y-%m-%d %H:%M:%S"), "file": str(dest), "hash": file_hash(dest)}
        (d / "meta.json").write_text(json.dumps(meta, ensure_ascii=False, indent=1))
        return meta

    def list(self) -> list[dict]:
        """All entries. The content hash is stored in meta.json at add time — never hash the
        audio files here (list() is called from the state loop)."""
        out = []
        for d in sorted(self.root.iterdir(), key=lambda p: p.name):
            m = d / "meta.json"
            if m.exists():
                try:
                    meta = json.loads(m.read_text())
                    if "hash" not in meta:
                        meta["hash"] = file_hash(meta["file"])
                        m.write_text(json.dumps(meta, ensure_ascii=False, indent=1))
                    out.append(meta)
                except Exception:
                    continue
        return out

    def cached_analysis_meta(self, meta: dict) -> dict:
        """Badge data (bpm/camelot) for a library entry: meta.json fields or the cached analysis file."""
        if meta.get("bpm") is not None:
            return {"bpm": meta.get("bpm"), "camelot": meta.get("camelot")}
        h = meta.get("hash") or file_hash(meta["file"])
        p = self.analysis_path(h)
        if not p.exists():
            return {}
        try:
            a = json.loads(p.read_text())
            return {"bpm": a["tempo"]["folded_bpm"], "camelot": a["key"]["camelot"]}
        except Exception:
            return {}

    def get(self, entry_id: str) -> dict | None:
        for m in self.list():
            if m["id"] == entry_id:
                return m
        return None

    def remove(self, entry_id: str) -> bool:
        d = self.root / entry_id
        if d.exists():
            import shutil
            shutil.rmtree(d, ignore_errors=True)
            return True
        return False

    # ---- analysis cache ----------------------------------------------------
    def analysis_path(self, source_hash: str) -> Path:
        return self.analysis_dir / f"{source_hash}.json"

    def cached_analysis(self, path: str | Path):
        h = file_hash(path)
        p = self.analysis_path(h)
        if p.exists():
            try:
                a = json.loads(p.read_text())
                if a.get("schema") == "cyberdj.analysis/1":
                    a.setdefault("source_hash", h)
                    return a
            except Exception:
                pass
        return None

    def save_analysis(self, path: str | Path, analysis: dict) -> dict:
        a = dict(analysis)
        a["source_hash"] = file_hash(path)
        self.analysis_path(a["source_hash"]).write_text(json.dumps(a, ensure_ascii=False))
        return a


def analyze_cached(path: str | Path, library: Library, builtin=None, store=None, learn: bool = True):
    """Analyse once per content hash; learner runs on the first analysis only."""
    cached = library.cached_analysis(path)
    if cached is not None:
        return cached, {"outcome": "cached", "message": "analysis loaded from cache"}
    from app.analysis.engine import analyze_file
    a = analyze_file(path)
    a = library.save_analysis(path, a)
    ev = {"outcome": "analyzed", "message": "fresh analysis", "result": None}
    if learn and builtin is not None and store is not None:
        from app.skills.learner import observe
        lr = observe(a, builtin, store)
        ev = {"outcome": lr.outcome, "message": lr.message, "result": lr}
    return a, ev
