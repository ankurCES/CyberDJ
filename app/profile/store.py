"""Taste profile: liked/disliked tracks → feature summary that biases the brief (SPEC §9.3 likes mode)."""
from __future__ import annotations

import json
import sqlite3
from pathlib import Path

import numpy as np

from app.paths import data_dir
from app.skills.matcher import fingerprint_from_analysis, rank
from app.skills.registry import Skill


class ProfileStore:
    def __init__(self, path: str | Path | None = None):
        self.path = Path(path) if path else data_dir() / "profile.db"
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._db = sqlite3.connect(str(self.path))
        self._db.execute("""CREATE TABLE IF NOT EXISTS ratings(
            id INTEGER PRIMARY KEY AUTOINCREMENT, source_hash TEXT, fingerprint TEXT,
            rating INTEGER, ts TEXT DEFAULT CURRENT_TIMESTAMP)""")
        self._db.commit()

    def rate(self, analysis: dict, rating: int) -> None:
        """rating: +1 like, -1 dislike, 0 clear."""
        assert rating in (-1, 0, 1)
        fp = fingerprint_from_analysis(analysis)
        h = analysis.get("source_hash", "unknown")
        self._db.execute("DELETE FROM ratings WHERE source_hash=? AND rating!=0", (h,))
        if rating != 0:
            self._db.execute("INSERT INTO ratings(source_hash, fingerprint, rating) VALUES(?,?,?)",
                             (h, json.dumps(fp), rating))
        self._db.commit()

    def counts(self) -> dict:
        rows = self._db.execute("SELECT rating, COUNT(*) FROM ratings GROUP BY rating").fetchall()
        c = {r: n for r, n in rows}
        return {"likes": c.get(1, 0), "dislikes": c.get(-1, 0)}

    def _rows(self, rating: int) -> list[dict]:
        return [json.loads(fp) for (fp,) in self._db.execute(
            "SELECT fingerprint FROM ratings WHERE rating=? ORDER BY id DESC LIMIT 50", (rating,))]

    def summary(self, builtin: list[Skill] | None = None) -> dict | None:
        """Aggregate of liked tracks (+ nearest genres from the skills registry)."""
        liked = self._rows(1)
        if not liked:
            return None
        dims = ("bpm", "minorness", "centroid", "flatness", "pulse", "density", "swing", "low")
        mean = {k: float(np.mean([r[k] for r in liked if k in r])) for k in dims}
        bpm = 60.0 + 120.0 * mean["bpm"]
        out = {
            "n_likes": len(liked), "n_dislikes": self.counts()["dislikes"],
            "bpm_mean": round(bpm, 1), "bpm_band": [round(bpm - 8, 1), round(bpm + 8, 1)],
            "minorness": round(mean["minorness"], 2), "brightness": round(mean["centroid"], 2),
            "swing": round(mean["swing"], 2), "density": round(mean["density"], 2),
            "nearest_genres": [],
        }
        if builtin:
            ranked = rank(builtin, mean)
            out["nearest_genres"] = [{"id": s.id, "distance": round(d, 2)} for s, d in ranked[:3]]
        return out
