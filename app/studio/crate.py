"""The crate: every song you brought in, what CyberDJ heard in it, and what that says about your taste."""
from __future__ import annotations

import hashlib
import json
import shutil
import threading
import traceback
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import numpy as np

from app.ingest import playlist
from app.library import Library
from app.paths import data_dir
from app.studio import dj, groove
from app.studio.listen import SCHEMA, listen, listen_voice
from app.studio.stems import split_voice

AUDIO = {".mp3", ".wav", ".flac", ".m4a", ".aac", ".ogg", ".opus", ".aiff", ".aif", ".webm"}


class Crate:
    def __init__(self, root: Path | None = None, legacy: bool = True):
        self.root = Path(root) if root else data_dir() / "crate"
        self.root.mkdir(parents=True, exist_ok=True)
        self.lock = threading.RLock()
        self.tracks: dict[str, dict] = {}
        self.net = ThreadPoolExecutor(3, "fetch")
        self.cpu = ThreadPoolExecutor(1, "listen")      # one song at a time: the isolator already uses four cores
        self.taste = self._read(self.root / "taste.json") or {"styles": {}}
        for f in sorted(self.root.glob("*/track.json"), key=lambda f: f.stat().st_mtime):
            if t := self._read(f):
                self.tracks[t["id"]] = t
        if legacy:                                       # songs from the earlier version stay where they are
            for m in Library().list():
                if "lib-" + m["id"] in self.taste.get("hidden", ()):
                    continue
                self.tracks.setdefault("lib-" + m["id"], {"id": "lib-" + m["id"], "title": m["title"], "by": "",
                                                          "audio": m["file"], "state": "new"})
        for t in self.tracks.values():
            if t["state"] != "ready" or t.get("schema") != SCHEMA:
                self._queue(t)

    @staticmethod
    def _read(f: Path) -> dict | None:
        try:
            return json.loads(f.read_text())
        except (OSError, ValueError):
            return None

    def _save(self, t: dict) -> None:
        d = self.root / t["id"]
        d.mkdir(exist_ok=True)
        tmp = d / "track.part"
        tmp.write_text(json.dumps(t))
        tmp.rename(d / "track.json")

    # ---- bringing songs in
    def add(self, rows: list[dict]) -> int:
        new = 0
        for r in rows:
            with self.lock:
                old = self.tracks.get(r["id"])
                if old and old["state"] != "failed":
                    continue
                t = self.tracks[r["id"]] = {"id": r["id"], "title": r["title"], "by": r.get("by", ""), "state": "new"}
            self._save(t)
            self._queue(t)
            new += 1
        return new

    def add_file(self, name: str, data: bytes) -> dict:
        ext = Path(name).suffix.lower()
        if ext not in AUDIO:
            raise ValueError(f"{ext or 'That'} isn't an audio file CyberDJ can open.")
        tid = "file-" + hashlib.sha256(data).hexdigest()[:12]
        (self.root / tid).mkdir(exist_ok=True)
        (self.root / tid / f"audio{ext}").write_bytes(data)
        self.add([{"id": tid, "title": Path(name).stem[:120]}])
        return self.tracks[tid]

    def remove(self, tid: str) -> None:
        """Forget a song. Only CyberDJ's own copy is deleted; files it merely points at are left alone."""
        with self.lock:
            t = self.tracks.pop(tid, None)
            if t and tid.startswith("lib-"):             # still in the old library, so remember not to list it
                self.taste.setdefault("hidden", []).append(tid)
                self._save_taste()
        if t:
            self._sweep(t)

    def _sweep(self, t: dict) -> bool:
        """Delete what a removed song left behind, also when a download or the listening finished after the removal."""
        if self.tracks.get(t["id"]) is t:
            return False
        if t["id"] not in self.tracks and (self.root / t["id"]).parent == self.root:
            shutil.rmtree(self.root / t["id"], ignore_errors=True)
        return True

    def _queue(self, t: dict) -> None:
        t.pop("error", None)
        have = t.get("audio") or next((str(f) for f in (self.root / t["id"]).glob("audio.*") if f.suffix in AUDIO), None)
        if have and Path(have).exists():
            t["audio"], t["state"] = have, "queued"
            self.cpu.submit(self._hear, t)
        else:
            t["state"] = "fetching"
            self.net.submit(self._fetch, t)

    def _fetch(self, t: dict) -> None:
        try:
            (self.root / t["id"]).mkdir(exist_ok=True)
            t["audio"] = str(playlist.fetch_audio(t["id"], self.root / t["id"]))
            if self._sweep(t):
                return
            t["state"] = "queued"
            self.cpu.submit(self._hear, t)
        except Exception as e:
            self._fail(t, e)

    def _hear(self, t: dict) -> None:
        if self.tracks.get(t["id"]) is not t:            # removed while waiting
            return
        try:
            t["state"] = "listening"
            heard = listen(t["audio"])
            t["state"] = "separating"
            d = self.root / t["id"]
            d.mkdir(exist_ok=True)
            voice, bed = split_voice(t["audio"], d)
            heard["voice"] = listen_voice(voice, bed, heard)
            t.update(heard, voice_file=str(voice), bed_file=str(bed), state="ready")
            t.pop("error", None)
            if not self._sweep(t):
                self._save(t)
        except Exception as e:
            self._fail(t, e)

    def _fail(self, t: dict, e: Exception) -> None:
        if self._sweep(t):
            return
        traceback.print_exception(e)
        t["state"], t["error"] = "failed", str(e)[:240]
        self._save(t)

    # ---- what the page shows
    def ready(self) -> list[dict]:
        return [t for t in list(self.tracks.values()) if t["state"] == "ready"]

    def rows(self) -> list[dict]:
        out = []
        for t in list(self.tracks.values()):
            r = {k: t.get(k) for k in ("id", "title", "by", "state", "error")}
            if t["state"] == "ready":
                r |= {"bpm": round(t["bpm"]), "key": f"{t['key']['tonic']} {t['key']['mode']}", "duration": t["duration_s"]}
            out.append(r)
        return out

    def describe_taste(self) -> dict | None:
        """Your music in numbers: the middle of the tempo range, mode, swing, and the beats that suit it."""
        ts = self.ready()
        if not ts:
            return None
        bpm = [t["bpm"] for t in ts]
        none: dict = {}
        fit = {s: np.mean([groove.affinity(s, t, t["bpm"], (), self.taste) for t in ts], dtype=float) for s in groove.STYLES} or none
        return {"songs": len(ts), "bpm": [round(float(x)) for x in np.percentile(bpm, (20, 80))],
                "minor": round(100 * float(np.mean([t["key"]["mode"] == "minor" for t in ts]))),
                "swing": round(100 * float(np.mean([t["groove"]["swing"] for t in ts]))),
                "beats": sorted(fit, key=fit.get, reverse=True)[:3]}

    def rate(self, styles: list[str], like: bool) -> None:
        with self.lock:
            for s in set(styles) & set(groove.STYLES):
                row = self.taste["styles"].setdefault(s, [0, 0])
                row[0 if like else 1] += 1
            self._save_taste()

    def _save_taste(self) -> None:
        (self.root / "taste.json").write_text(json.dumps(self.taste))

    def choose(self, mood_id: str, seed: int, push: float, n: int = 6) -> list[dict]:
        """No songs picked? Take the ones that need the least bending for this mood, a little different each time."""
        rng, mood = np.random.default_rng(seed), dj.MOODS[mood_id]
        centre = np.log2(mood["bpm"] * push)
        gap = lambda t: abs(((np.log2(t["bpm"]) - centre + .5) % 1) - .5)
        ts = sorted(self.ready(), key=lambda t: gap(t) + rng.normal(0, .04 if seed else 0))
        return ts[:n]
