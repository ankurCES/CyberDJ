"""Three.js (WebEngine) main window: QWebChannel bridge → PlaybackService / SongAgent / skills.

The page in ui-web/ does all rendering (three.js scene + glass HUD). Python owns all logic:
it pushes a compact state JSON ~20 times/second (`bridge.state`) and receives user actions
through `bridge.cmd(action, payload_json)`.
"""
from __future__ import annotations

import json
import queue
import tempfile
import threading
import traceback
from pathlib import Path

import numpy as np
from PySide6.QtCore import QObject, QTimer, QUrl, Signal, Slot
from PySide6.QtWebChannel import QWebChannel
from PySide6.QtWebEngineCore import QWebEngineSettings
from PySide6.QtWebEngineWidgets import QWebEngineView
from PySide6.QtWidgets import QFileDialog, QMainWindow

from app.analysis.engine import analyze_file
from app.analysis.slicing import make_slices
from app.config import llm_settings, redact
from app.ingest.youtube import fetch_youtube, import_local
from app.llm.agent import SongAgent
from app.paths import data_dir
from app.playback.render import render_compiled
from app.profile.store import ProfileStore
from app.skills.learner import observe
from app.skills.registry import load_builtin
from app.skills.store import SkillStore
from app.ui.player import PlaybackService
from app.ui.web_server import UiServer
from app.ui.widgets import peaks_from_audio

UI_DIR = Path(__file__).resolve().parents[2] / "ui-web"
BANDS = 48


def _downsample_peaks(peaks: np.ndarray, n: int = 256) -> list[float]:
    if peaks is None or len(peaks) == 0:
        return [0.0] * n
    m = np.max(np.abs(peaks), axis=1).astype(np.float32)
    idx = np.linspace(0, len(m) - 1, n).astype(int)
    out = m[idx]
    top = float(out.max()) or 1.0
    return [round(float(v / top), 3) for v in out]


class WebBridge(QObject):
    state = Signal(str)
    log = Signal(str)
    skills = Signal(str)

    @Slot(str, str)
    def cmd(self, action: str, payload: str) -> None:
        self._win.handle_cmd(action, payload or "{}")

    def __init__(self, win: "WebMainWindow"):
        super().__init__(win)
        self._win = win


class WebMainWindow(QMainWindow):
    def __init__(self, enable_audio: bool = True):
        super().__init__()
        self.setWindowTitle("CyberDJ — LLM music harness · Walzer engine")
        self.resize(1440, 900)
        self.store = SkillStore()
        self.profile = ProfileStore()
        self.builtin = load_builtin()
        self.registry = self.builtin + self.store.list_learned()
        self.analysis: dict | None = None
        self.source_wav: Path | None = None
        self.compiled = None
        self._busy = False
        self._mood = {"v": 0.0, "a": 0.0, "touched": False}
        self._source_state: dict | None = None
        self._song_state: dict | None = None
        self._trims: list[float] = []
        self._bands = np.zeros(BANDS, dtype=np.float32)
        self._last_chunk: np.ndarray | None = None
        self._pos, self._loop = 0.0, 0.0
        self._bgq: queue.Queue = queue.Queue()
        self._log_backlog: list[str] = []
        self._llm = llm_settings()

        self.player = PlaybackService(self, enable_audio=enable_audio)
        self.player.position_changed.connect(self._on_position)
        self.player.chunk_rendered.connect(self._on_chunk)

        self.view = QWebEngineView(self)
        self.view.setContextMenuPolicy(self.view.contextMenuPolicy())
        s = self.view.settings()
        s.setAttribute(QWebEngineSettings.WebAttribute.LocalContentCanAccessFileUrls, True)
        s.setAttribute(QWebEngineSettings.WebAttribute.JavascriptCanAccessClipboard, False)
        self.bridge = WebBridge(self)
        self.channel = QWebChannel(self)
        self.channel.registerObject("backend", self.bridge)
        self.view.page().setWebChannel(self.channel)
        self._ui_server = UiServer(UI_DIR)
        self.view.load(QUrl(self._ui_server.start()))
        self.setCentralWidget(self.view)

        self._poll = QTimer(self); self._poll.setInterval(80); self._poll.timeout.connect(self._drain_bg); self._poll.start()
        self._push = QTimer(self); self._push.setInterval(50); self._push.timeout.connect(self._push_state); self._push.start()
        self._page_ready = False
        self.view.loadFinished.connect(self._on_loaded)

    # ------------------------------------------------------------------ state → JS
    def _on_loaded(self, ok: bool) -> None:
        self._page_ready = bool(ok)
        self._emit_skills()
        self.log("CyberDJ ready — three.js deck online. Load a file or paste a YouTube link, then ask the DJ.")
        self.log(f"Skills registry: {len(self.registry)} ({len(self.builtin)} builtin, {len(self.store.list_learned())} learned) · LLM: {self._llm.model or 'unset'}")
        self._push_state()

    def _build_state(self) -> dict:
        return {
            "playing": self.player.playing,
            "position": round(self._pos, 3), "loop": round(self._loop, 3),
            "spectrum": [round(float(v), 3) for v in self._bands],
            "source": self._source_state,
            "song": self._song_state,
            "mood": dict(self._mood),
            "profile": self.profile.counts(),
            "busy": self._busy,
            "llm": {"model": self._llm.model or "unset", "protocol": self._llm.protocol},
        }

    def _push_state(self) -> None:
        if not self._page_ready:
            return
        try:
            self.bridge.state.emit(json.dumps(self._build_state()))
        except Exception:
            pass

    def _emit_skills(self) -> None:
        rows = [{"id": s.id, "name": s.name, "kind": s.kind, "source": s.source, "status": s.status,
                 "observations": s.observations, "parent": s.parent or ""}
                for s in (self.builtin + self.store.list_learned())]
        self.bridge.skills.emit(json.dumps(rows))

    def log(self, text: str) -> None:
        line = redact(str(text))
        self._log_backlog.append(line)
        if len(self._log_backlog) > 300:
            del self._log_backlog[:100]
        self.bridge.log.emit(line)

    # ------------------------------------------------------------------ background
    def _bg(self, fn, on_done) -> None:
        def run():
            try:
                self._bgq.put((on_done, fn(), None))
            except Exception as e:  # noqa
                self._bgq.put((on_done, None, f"{e}\n{traceback.format_exc(limit=3)}"))
        threading.Thread(target=run, daemon=True).start()

    def _drain_bg(self) -> None:
        try:
            while True:
                on_done, res, err = self._bgq.get_nowait()
                on_done(res, err)
        except queue.Empty:
            pass

    # ------------------------------------------------------------------ player taps
    def _on_position(self, pos: float, loop: float) -> None:
        self._pos, self._loop = pos, loop

    def _on_chunk(self, audio: np.ndarray) -> None:
        """Log-band spectrum for the visuals. An 8192-sample window (≈0.17 s) is needed for
        real resolution under 100 Hz (2048 samples has 23 Hz bins → low bands fall between bins);
        band power in dB is mapped from [-5, +50] dB to 0..1."""
        self._last_chunk = audio
        mono = audio.mean(axis=1).astype(np.float32)
        if not hasattr(self, "_spec_buf"):
            self._spec_buf = np.zeros(0, dtype=np.float32)
        self._spec_buf = np.concatenate([self._spec_buf, mono])[-8192:]
        n = len(self._spec_buf)
        if n < 8192:
            return
        spec = np.abs(np.fft.rfft(self._spec_buf * np.hanning(n))) ** 2
        freqs = np.fft.rfftfreq(n, 1 / self.player.rate)
        edges = np.geomspace(35, 16000, BANDS + 1)
        out = np.zeros(BANDS, dtype=np.float64)
        for i in range(BANDS):
            m = (freqs >= edges[i]) & (freqs < edges[i + 1])
            if m.any():
                out[i] = spec[m].mean()
        db = 10 * np.log10(out + 1e-9)
        norm = np.clip((db + 5.0) / 55.0, 0, 1).astype(np.float32)
        self._bands = 0.45 * self._bands + 0.55 * norm

    # ------------------------------------------------------------------ commands from JS
    def handle_cmd(self, action: str, payload: str) -> None:
        try:
            p = json.loads(payload) if payload else {}
        except Exception:
            p = {}
        try:
            if action == "hello":
                for line in self._log_backlog:
                    self.bridge.log.emit(line)
                self._emit_skills(); self._push_state()
            elif action == "play": self.player.play()
            elif action == "pause": self.player.pause()
            elif action == "toggle": self.player.toggle()
            elif action == "stop": self.player.stop()
            elif action == "seek": self.player.seek_fraction(float(p.get("frac", 0.0)))
            elif action == "intensity": self.player.set_intensity(float(p.get("v", 0.6)))
            elif action == "volume": self.player.set_volume(float(p.get("v", 1.0)))
            elif action == "trim":
                i = int(p.get("index", 0)); v = float(p.get("value", 1.0))
                self.player.set_track_trim(i, v)
                if i < len(self._trims): self._trims[i] = v
                if self._song_state: self._song_state["trims"] = list(self._trims)
            elif action == "mood":
                self._mood = {"v": float(p.get("v", 0.0)), "a": float(p.get("a", 0.0)), "touched": True}
            elif action == "rate": self.rate_source(int(p.get("rating", 0)))
            elif action == "open": self.open_file()
            elif action == "fetch": self.fetch_youtube(str(p.get("url", "")))
            elif action == "export": self.export_wav()
            elif action == "skills_refresh": self._emit_skills()
            elif action == "skills_reset":
                n = self.store.reset(); self.registry = self.builtin + self.store.list_learned()
                self._emit_skills(); self.log(f"Learned skills reset ({n} removed)."); self._push_state()
            elif action == "generate": self.generate(p)
            else:
                self.log(f"unknown command: {action}")
        except Exception as e:  # never crash the bridge
            self.log(f"command {action} failed: {e}")

    # ------------------------------------------------------------------ actions
    def open_file(self) -> None:
        path, _ = QFileDialog.getOpenFileName(self, "Open audio", str(Path.home()), "Audio (*.mp3 *.wav *.flac *.m4a *.aiff *.ogg)")
        if not path:
            return
        self.log(f"Importing {Path(path).name}…")
        self._bg(lambda: import_local(path, data_dir() / "ingest"), self._on_imported)

    def fetch_youtube(self, url: str) -> None:
        url = (url or "").strip()
        if not url:
            return
        self.log(f"Fetching {url} with yt-dlp (local use only)…")
        self._bg(lambda: fetch_youtube(url, data_dir() / "ingest"), self._on_imported)

    def _on_imported(self, wav, err) -> None:
        if err:
            self.log(f"Import failed: {err.splitlines()[0]}"); return
        self.source_wav = Path(wav)
        self.log("Audio ready — running on-device analysis …")
        self._bg(self._analyze_and_learn, self._on_analyzed)

    def _analyze_and_learn(self):
        a = analyze_file(self.source_wav)
        lr = observe(a, self.builtin, self.store, frozen=False)
        return a, lr

    def _on_analyzed(self, res, err) -> None:
        if err:
            self.log(f"Analysis failed: {err.splitlines()[0]}"); return
        a, lr = res
        self.analysis = a
        self.registry = self.builtin + self.store.list_learned()
        k, t = a["key"], a["tempo"]
        peaks, dur = peaks_from_audio(self.source_wav)
        self._source_state = {
            "title": self.source_wav.name, "bpm": t["folded_bpm"], "bpm_conf": t["confidence"],
            "tonic": k["tonic"], "mode": k["mode"], "camelot": k["camelot"], "key_conf": k["confidence"],
            "lufs": a["energy"]["lufs_est"], "swing": a["swing_estimate"],
            "density": a["timbre"]["onset_density"], "centroid": a["timbre"]["spectral_centroid_hz"],
            "duration": a["duration_s"], "peaks": _downsample_peaks(peaks),
            "sections": [{"label": s["label"], "start": s["start_s"], "end": s["end_s"]} for s in a["sections"]],
            "mood": a["mood_estimate"],
        }
        self.log(f"ANALYSIS: {t['folded_bpm']:.0f} BPM (conf {t['confidence']:.2f}) · {k['tonic']} {k['mode']} {k['camelot']} (conf {k['confidence']:.2f}) · "
                 f"swing {a['swing_estimate']:.2f} · density {a['timbre']['onset_density']:.1f}/s · centroid {a['timbre']['spectral_centroid_hz']:.0f} Hz · "
                 f"LUFS {a['energy']['lufs_est']:.1f} · sections {[s['label'] for s in a['sections']]}")
        self.log(f"SKILLS: {lr.outcome.upper()} — {lr.message}")
        self._emit_skills(); self._push_state()

    def rate_source(self, rating: int) -> None:
        if self.analysis is None:
            self.log("Analyse a track first, then rate it."); return
        self.profile.rate(self.analysis, rating)
        c = self.profile.counts()
        self.log(f"Rated current track {'👍' if rating > 0 else '👎'} — profile 👍 {c['likes']} / 👎 {c['dislikes']}")

    def generate(self, p: dict) -> None:
        text = str(p.get("text", "")).strip()
        mode = str(p.get("mode", "create"))
        text = text or {"create": "create a new beat", "mood": "write a track for this mood", "remix": "remix this track",
                        "enhance": "add a background groove under this track", "random": "surprise me", "likes": "make something I would like"}.get(mode, "create a beat")
        req = {"mode": mode, "text": text}
        if self._mood["touched"]:
            req["valence"], req["arousal"] = self._mood["v"], self._mood["a"]
        try:
            if p.get("bpm"): req["bpm"] = float(p["bpm"])
            if p.get("bars"): req["bars"] = int(p["bars"])
        except Exception:
            pass
        if mode == "likes":
            prof = self.profile.summary(self.builtin)
            if prof:
                req["profile"] = prof
                self.log(f"likes profile: {prof['n_likes']} likes · centre {prof['bpm_mean']} BPM · genres {[g['id'] for g in prof['nearest_genres']]}")
            else:
                self.log("likes profile is empty — rate some analysed tracks first; writing a generic track.")
        analysis, source_wav = self.analysis, self.source_wav
        self._busy = True
        self.log(f"→ [{mode}] {text}")

        def work():
            from app.llm.client import LLMClient
            try:
                client = LLMClient()
            except Exception as e:
                raise RuntimeError(f"LLM not configured: {e}")
            slices, sdir = None, None
            if mode in ("remix", "enhance") and analysis is not None and source_wav is not None:
                sdir = Path(tempfile.mkdtemp(prefix="cyberdj-slices-"))
                slices = make_slices(source_wav, analysis, sdir, max_slices=8)
            agent = SongAgent(client, self.registry, store=self.store, learn_from_output=True)
            res = agent.generate(req, analysis, slices=slices, slices_dir=sdir)
            loop_wav = None
            if res.ok and res.compiled is not None:
                loop_wav = agent.workdir / "song_loop.wav"
                render_compiled(res.compiled, loop_wav, loops=1, tail=0.3, intensity=1.0)
            return res, loop_wav

        self._bg(work, self._on_generated)

    def _on_generated(self, out, err) -> None:
        self._busy = False
        if err:
            self.log(f"Generation error: {err.splitlines()[0]}"); return
        res, loop_wav = out
        for entry in res.log:
            step = entry.get("step", "?")
            if step == "llm_reply":
                self.log(f"  · llm reply ({entry.get('detail', '')})")
            else:
                self.log(f"  · {step}: {entry.get('detail', '')}")
        if not res.ok:
            self.log(f"✗ generation failed: {res.error}")
            return
        side = res.sidecar or {}
        self.log(f"✓ SONG: {side.get('title', '?')} · {side.get('bpm', '?')} BPM · {side.get('key', '?')} ({side.get('camelot', '?')}) · tracks {side.get('tracks', '?')}")
        if side.get("rationale"):
            self.log(f"  rationale: {side['rationale']}")
        if res.verdict:
            for c in res.verdict["checks"]:
                self.log(f"  listen-back {c['name']}: {'PASS' if c['ok'] else 'FAIL'} — {c['detail']}")
        self.compiled = res.compiled
        if loop_wav is not None:
            peaks, dur = peaks_from_audio(loop_wav)
            self._trims = [1.0] * len(self.player.tracks) if self.player.tracks else []
            self.player.load(res.compiled)
            self._trims = [1.0] * len(self.player.tracks)
            self._song_state = {
                "title": side.get("title", "song"), "bpm": side.get("bpm"), "key": side.get("key"), "camelot": side.get("camelot"),
                "peaks": _downsample_peaks(peaks), "tracks": list(self.player.tracks), "trims": list(self._trims),
                "duration": round(dur, 2),
            }
            self.player.set_intensity(0.6)
        if res.learned_from_output:
            self.log(f"SKILLS (from output): {res.learned_from_output['outcome']} — {res.learned_from_output['message']}")
        self._emit_skills(); self._push_state()

    def export_wav(self) -> None:
        if self.compiled is None:
            self.log("Nothing to export — generate a song first."); return
        path, _ = QFileDialog.getSaveFileName(self, "Export WAV", str(Path.home() / "cyberdj_song.wav"), "WAV (*.wav)")
        if not path:
            return
        compiled = self.compiled
        self.log(f"Exporting → {path} …")
        self._bg(lambda: render_compiled(compiled, path, loops=2, tail=3.0, intensity=1.0),
                 lambda res, err: self.log(f"Export failed: {err.splitlines()[0]}" if err else f"Exported {res}"))
