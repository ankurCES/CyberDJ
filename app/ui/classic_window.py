"""CyberDJ main window: deck · chat (LLM) · lanes/mixer · skills tab · transport (SPEC §9.2)."""
from __future__ import annotations

import queue
import tempfile
import threading
import traceback
from pathlib import Path

import numpy as np
from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import (QComboBox, QFileDialog, QHBoxLayout, QLabel, QLineEdit,
                               QMainWindow, QPushButton, QSlider, QSpinBox, QSplitter,
                               QTabWidget, QTableWidget, QTableWidgetItem, QTextEdit,
                               QVBoxLayout, QWidget)

from app.analysis.engine import analyze_file
from app.analysis.slicing import make_slices
from app.ingest.youtube import fetch_youtube, import_local
from app.llm.agent import SongAgent
from app.paths import data_dir
from app.profile.store import ProfileStore
from app.playback.render import render_compiled
from app.skills.learner import observe
from app.skills.registry import load_builtin
from app.skills.store import SkillStore
from app.ui.player import PlaybackService
from app.ui.widgets import DeckWidget, MoodPad, SpectrumWidget, TrackLanes

MODES = ["create", "mood", "remix", "enhance", "random", "likes"]
MOODS = {"auto": None, "euphoric": (0.6, 0.6), "content": (0.6, -0.3), "angry/dark": (-0.6, 0.6),
         "melancholic": (-0.6, -0.5)}


class MainWindow(QMainWindow):
    def __init__(self, enable_audio: bool = True):
        super().__init__()
        self.setWindowTitle("CyberDJ — LLM music harness on Walzer")
        self.resize(1280, 860)
        self.store = SkillStore()
        self.profile = ProfileStore()
        self.builtin = load_builtin()
        self.registry = self.builtin + self.store.list_learned()
        self.analysis: dict | None = None
        self.source_wav: Path | None = None
        self.compiled = None
        self.last_loop_wav: Path | None = None
        self._last_chunk: np.ndarray | None = None
        self._bgq: queue.Queue = queue.Queue()
        self.player = PlaybackService(self, enable_audio=enable_audio)
        self._build_ui()
        self._wire()
        self._poll = QTimer(self); self._poll.setInterval(80); self._poll.timeout.connect(self._drain_bg); self._poll.start()
        self._spec_timer = QTimer(self); self._spec_timer.setInterval(40); self._spec_timer.timeout.connect(self._update_spectrum); self._spec_timer.start()
        self.refresh_skills()
        self.log("CyberDJ ready. Load a file or paste a YouTube link, then ask the DJ.")
        self.log(f"Skills registry: {len(self.registry)} ({len(self.builtin)} builtin, {len(self.store.list_learned())} learned) · data: {self.store.root}")

    # ------------------------------------------------------------------ UI
    def _build_ui(self) -> None:
        tb = self.addToolBar("main")
        tb.setMovable(False)
        open_btn = QPushButton("Open audio…"); tb.addWidget(open_btn); open_btn.clicked.connect(self.open_file)
        tb.addWidget(QLabel("  YouTube:"))
        self.url_edit = QLineEdit(); self.url_edit.setPlaceholderText("https://www.youtube.com/watch?v=…")
        self.url_edit.setMinimumWidth(320); tb.addWidget(self.url_edit)
        fetch_btn = QPushButton("Fetch"); tb.addWidget(fetch_btn); fetch_btn.clicked.connect(self.fetch_youtube)  # type: ignore[arg-type]
        tb.addWidget(QLabel("  Mode:"))
        self.mode_combo = QComboBox(); self.mode_combo.addItems(MODES); tb.addWidget(self.mode_combo)
        tb.addWidget(QLabel("Mood:"))
        self.mood_combo = QComboBox(); self.mood_combo.addItems(list(MOODS)); tb.addWidget(self.mood_combo)
        tb.addWidget(QLabel("BPM:"))
        self.bpm_spin = QSpinBox(); self.bpm_spin.setRange(0, 200); self.bpm_spin.setSpecialValueText("auto"); tb.addWidget(self.bpm_spin)
        tb.addWidget(QLabel("Bars:"))
        self.bars_spin = QSpinBox(); self.bars_spin.setRange(0, 64); self.bars_spin.setSpecialValueText("auto"); tb.addWidget(self.bars_spin)

        split = QSplitter(Qt.Orientation.Horizontal)
        left = QWidget(); lv = QVBoxLayout(left); lv.setContentsMargins(6, 6, 6, 6)
        lv.addWidget(QLabel("SOURCE (analysis: beat grid · sections)"))
        self.source_deck = DeckWidget(title="source"); lv.addWidget(self.source_deck)
        lv.addWidget(QLabel("GENERATED SONG LOOP (playhead)"))
        self.song_deck = DeckWidget(title="generated song"); lv.addWidget(self.song_deck)
        lv.addWidget(QLabel("TRACKS (live faders → music_track_trim)"))
        self.lanes = TrackLanes(); lv.addWidget(self.lanes, 1)
        mix = QHBoxLayout()
        mix.addWidget(QLabel("Intensity")); self.intensity = QSlider(Qt.Orientation.Horizontal); self.intensity.setRange(0, 100); self.intensity.setValue(60); mix.addWidget(self.intensity, 1)
        mix.addWidget(QLabel("Volume")); self.volume = QSlider(Qt.Orientation.Horizontal); self.volume.setRange(0, 150); self.volume.setValue(100); mix.addWidget(self.volume, 1)
        lv.addLayout(mix)
        self.spectrum = SpectrumWidget(); lv.addWidget(self.spectrum)
        mood_row = QHBoxLayout()
        mood_row.addWidget(QLabel("Mood pad"))
        self.mood_pad = MoodPad(); mood_row.addWidget(self.mood_pad)
        side = QVBoxLayout()
        like_row = QHBoxLayout()
        self.like_btn = QPushButton("👍 Like"); self.dislike_btn = QPushButton("👎 Dislike")
        like_row.addWidget(self.like_btn); like_row.addWidget(self.dislike_btn); like_row.addStretch(1)
        side.addLayout(like_row)
        self.taste_label = QLabel("Rate analysed tracks to build a taste profile for likes mode.")
        self.taste_label.setWordWrap(True); side.addWidget(self.taste_label); side.addStretch(1)
        mood_row.addLayout(side, 1)
        lv.addLayout(mood_row)
        tr = QHBoxLayout()
        self.play_btn = QPushButton("▶ Play"); self.play_btn.setFixedWidth(90); tr.addWidget(self.play_btn)
        self.stop_btn = QPushButton("■ Stop"); self.stop_btn.setFixedWidth(80); tr.addWidget(self.stop_btn)
        self.pos_slider = QSlider(Qt.Orientation.Horizontal); self.pos_slider.setRange(0, 999); tr.addWidget(self.pos_slider, 1)
        self.pos_label = QLabel("0:00 / 0:00"); tr.addWidget(self.pos_label)
        self.export_btn = QPushButton("Export WAV"); tr.addWidget(self.export_btn)
        lv.addLayout(tr)
        split.addWidget(left)

        tabs = QTabWidget()
        chat = QWidget(); cv = QVBoxLayout(chat)
        self.chat_log = QTextEdit(); self.chat_log.setReadOnly(True); cv.addWidget(self.chat_log, 1)
        row = QHBoxLayout()
        self.ask_edit = QLineEdit(); self.ask_edit.setPlaceholderText("Ask the DJ: 'remix this darker', 'add a background beat', 'make a 120 bpm house groove'…")
        self.gen_btn = QPushButton("Generate"); row.addWidget(self.ask_edit, 1); row.addWidget(self.gen_btn)
        cv.addLayout(row); tabs.addTab(chat, "DJ Chat")
        sk = QWidget(); sv = QVBoxLayout(sk)
        self.learn_label = QLabel("No analysis yet — the self-evolving learner runs on every first analysis.")
        self.learn_label.setWordWrap(True); sv.addWidget(self.learn_label)
        self.skills_table = QTableWidget(0, 6); self.skills_table.setHorizontalHeaderLabels(["id", "kind", "source", "status", "obs", "parent"])
        sv.addWidget(self.skills_table, 1)
        tabs.addTab(sk, "Skills")
        split.addWidget(tabs)
        split.setSizes([860, 420])
        self.setCentralWidget(split)

        def _connect_fetch(btn):
            btn.clicked.connect(self.fetch_youtube)
        _connect_fetch(fetch_btn)

    def _wire(self) -> None:
        self.play_btn.clicked.connect(self.player.toggle)
        self.stop_btn.clicked.connect(self.player.stop)
        self.pos_slider.sliderReleased.connect(lambda: self.player.seek_fraction(self.pos_slider.value() / 999.0))
        self.intensity.valueChanged.connect(lambda v: self.player.set_intensity(v / 100.0))
        self.volume.valueChanged.connect(lambda v: self.player.set_volume(v / 100.0))
        self.lanes.trim_changed.connect(self.player.set_track_trim)
        self.gen_btn.clicked.connect(self.generate)
        self.ask_edit.returnPressed.connect(self.generate)
        self.export_btn.clicked.connect(self.export_wav)
        self.like_btn.clicked.connect(lambda: self.rate_source(+1))
        self.dislike_btn.clicked.connect(lambda: self.rate_source(-1))
        self.player.position_changed.connect(self._on_position)
        self.player.state_changed.connect(self._on_state)
        self.player.chunk_rendered.connect(self._on_chunk)

    # ---------------------------------------------------------------- logging
    def log(self, text: str) -> None:
        from app.config import redact
        self.chat_log.append(redact(text))

    # ---------------------------------------------------------------- background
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

    # ---------------------------------------------------------------- ingest/analysis
    def open_file(self) -> None:
        path, _ = QFileDialog.getOpenFileName(self, "Open audio", str(Path.home()), "Audio (*.mp3 *.wav *.flac *.m4a *.aiff *.ogg)")
        if not path:
            return
        self.log(f"Importing {Path(path).name}…")
        self._bg(lambda: import_local(path, data_dir() / "ingest"), self._on_imported)

    def fetch_youtube(self) -> None:
        url = self.url_edit.text().strip()
        if not url:
            return
        self.log(f"Fetching {url} with yt-dlp (local use only)…")
        self._bg(lambda: fetch_youtube(url, data_dir() / "ingest")[0], self._on_imported)

    def _on_imported(self, wav, err) -> None:
        if err:
            self.log(f"Import failed: {err.splitlines()[0]}"); return
        self.source_wav = Path(wav)
        self.slicing_cache = None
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
        k = a["key"]; t = a["tempo"]
        self.source_deck.set_source(self.source_wav, a, title=f"{self.source_wav.name} · {t['folded_bpm']:.0f} BPM · {k['tonic']} {k['mode']} ({k['camelot']}) · {a['duration_s']:.0f}s")
        self.log(f"ANALYSIS: {t['folded_bpm']:.0f} BPM (conf {t['confidence']:.2f}) · {k['tonic']} {k['mode']} {k['camelot']} (conf {k['confidence']:.2f}) · "
                 f"swing {a['swing_estimate']:.2f} · density {a['timbre']['onset_density']:.1f}/s · centroid {a['timbre']['spectral_centroid_hz']:.0f} Hz · "
                 f"LUFS {a['energy']['lufs_est']:.1f} · sections {[s['label'] for s in a['sections']]}")
        self.log(f"SKILLS: {lr.outcome.upper()} — {lr.message}")
        self.learn_label.setText(f"Last analysis: {lr.outcome} — {lr.message}")
        self.refresh_skills()

    # ---------------------------------------------------------------- generation
    def generate(self) -> None:
        text = self.ask_edit.text().strip()
        mode = self.mode_combo.currentText()
        if not text:
            text = {"create": "create a new beat", "mood": "write a track for this mood", "remix": "remix this track",
                    "enhance": "add a background groove under this track", "random": "surprise me", "likes": "make something I would like"}[mode]
        moodv = MOODS[self.mood_combo.currentText()]
        req = {"mode": mode, "text": text}
        if self.mood_pad.touched:
            req["valence"], req["arousal"] = self.mood_pad.value()
        elif moodv:
            req["valence"], req["arousal"] = moodv
        if mode == "likes":
            prof = self.profile.summary(self.builtin)
            if prof:
                req["profile"] = prof
                self.log(f"likes profile: {prof['n_likes']} likes · centre {prof['bpm_mean']} BPM · genres {[g['id'] for g in prof['nearest_genres']]}")
            else:
                self.log("likes profile is empty — rate some analysed tracks first (👍/👎); writing a generic track.")
        if self.bpm_spin.value():
            req["bpm"] = float(self.bpm_spin.value())
        if self.bars_spin.value():
            req["bars"] = int(self.bars_spin.value())
        analysis = self.analysis
        source_wav = self.source_wav
        self.log(f"→ [{mode}] {text}")
        self.gen_btn.setEnabled(False)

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
            res = agent.generate(req, analysis if analysis is not None else None, slices=slices, slices_dir=sdir)
            loop_wav = None
            if res.ok and res.compiled is not None:
                loop_wav = agent.workdir / "song_loop.wav"
                render_compiled(res.compiled, loop_wav, loops=1, tail=0.3, intensity=1.0)
            return res, loop_wav

        self._bg(work, self._on_generated)

    def _on_generated(self, out, err) -> None:
        self.gen_btn.setEnabled(True)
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
        self.last_loop_wav = loop_wav
        if loop_wav is not None:
            self.song_deck.set_wave(loop_wav, title=f"{side.get('title', 'song')} · {side.get('camelot', '')}")
        self.player.load(res.compiled)
        self.lanes.set_tracks(self.player.tracks)
        self.player.set_intensity(self.intensity.value() / 100.0)
        if res.learned_from_output:
            self.log(f"SKILLS (from output): {res.learned_from_output['outcome']} — {res.learned_from_output['message']}")
            self.learn_label.setText(f"Last output observation: {res.learned_from_output['outcome']} — {res.learned_from_output['message']}")
        self.refresh_skills()

    def rate_source(self, rating: int) -> None:
        if self.analysis is None:
            self.log("Analyse a track first, then rate it to teach the likes profile."); return
        self.profile.rate(self.analysis, rating)
        c = self.profile.counts()
        self.taste_label.setText(f"Taste profile: 👍 {c['likes']} · 👎 {c['dislikes']} (likes mode uses these)")
        self.log(f"Rated current track {'👍' if rating > 0 else '👎'} — profile now 👍 {c['likes']} / 👎 {c['dislikes']}")

    # ---------------------------------------------------------------- playback/UI updates
    def _on_position(self, pos: float, loop: float) -> None:
        frac = (pos / loop) if loop > 0 else 0.0
        self.song_deck.set_playhead(frac)
        if not self.pos_slider.isSliderDown():
            self.pos_slider.blockSignals(True); self.pos_slider.setValue(int(frac * 999)); self.pos_slider.blockSignals(False)
        self.pos_label.setText(f"{int(pos // 60)}:{int(pos % 60):02d} / {int(loop // 60)}:{int(loop % 60):02d}")

    def _on_state(self, state: str) -> None:
        if state == "playing":
            self.play_btn.setText("⏸ Pause")
        elif state in ("paused", "stopped"):
            self.play_btn.setText("▶ Play")
        elif state.startswith("error:"):
            self.log(f"audio: {state}")

    def _on_chunk(self, audio: np.ndarray) -> None:
        self._last_chunk = audio

    def _update_spectrum(self) -> None:
        if self._last_chunk is None or not self.player.playing:
            return
        mono = self._last_chunk.mean(axis=1).astype(np.float32)
        if not hasattr(self, "_spec_buf"):
            self._spec_buf = np.zeros(0, dtype=np.float32)
        self._spec_buf = np.concatenate([self._spec_buf, mono])[-8192:]
        n = len(self._spec_buf)
        if n < 8192:
            return
        spec = np.abs(np.fft.rfft(self._spec_buf * np.hanning(n))) ** 2
        freqs = np.fft.rfftfreq(n, 1 / self.player.rate)
        edges = np.geomspace(35, 16000, self.spectrum.bands + 1)
        bands = np.zeros(self.spectrum.bands, dtype=np.float64)
        for i in range(self.spectrum.bands):
            m = (freqs >= edges[i]) & (freqs < edges[i + 1])
            bands[i] = spec[m].mean() if m.any() else 0.0
        db = 10 * np.log10(bands + 1e-9)
        self.spectrum.set_bands(np.clip((db + 5.0) / 55.0, 0, 1).astype(np.float32))

    def export_wav(self) -> None:
        if self.compiled is None:
            self.log("Nothing to export — generate a song first."); return
        path, _ = QFileDialog.getSaveFileName(self, "Export WAV", str(Path.home() / "cyberdj_song.wav"), "WAV (*.wav)")
        if not path:
            return
        compiled = self.compiled
        self.log(f"Exporting → {path} …")

        def work():
            return render_compiled(compiled, path, loops=2, tail=3.0, intensity=1.0)

        self._bg(work, lambda res, err: self.log(f"Export failed: {err.splitlines()[0]}" if err else f"Exported {res}"))

    # ---------------------------------------------------------------- skills tab
    def refresh_skills(self) -> None:
        rows = self.builtin + self.store.list_learned()
        t = self.skills_table
        t.setRowCount(len(rows))
        for i, s in enumerate(rows):
            vals = [s.id, s.kind, s.source, s.status, str(s.observations), s.parent or ""]
            for j, v in enumerate(vals):
                t.setItem(i, j, QTableWidgetItem(v))
        t.resizeColumnsToContents()
