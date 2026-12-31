"""Playback service: Walzer engine + QAudioSink push-mode feed (SPEC §9.1).

All engine calls happen on the GUI thread (the render is cheap, allocation-free) —
this trivially honours Walzer's serialise-all-access rule.
"""
from __future__ import annotations

import json

import numpy as np
from PySide6.QtCore import QObject, QTimer, Signal

from app.bridge import CompiledSong
from app.playback.engine import WalzerEngine

try:  # Qt Multimedia may be unavailable in headless environments
    from PySide6.QtMultimedia import QAudioFormat, QAudioSink, QMediaDevices
    HAVE_QTMM = True
except Exception:  # pragma: no cover
    HAVE_QTMM = False


class PlaybackService(QObject):
    position_changed = Signal(float, float)   # position_s, loop_s
    state_changed = Signal(str)               # playing | paused | stopped | error:<msg>
    chunk_rendered = Signal(object)           # np.ndarray (frames,2) f32 — for the spectrum tap

    def __init__(self, parent=None, rate: int = 48000, enable_audio: bool = True):
        super().__init__(parent)
        self.rate = rate
        self._engine: WalzerEngine | None = None
        self._compiled: CompiledSong | None = None
        self._sink = None
        self._io = None
        self._playing = False
        self._volume = 1.0
        self._virtual_clock = 0.0
        self.tracks: list[str] = []
        self.loop_seconds = 0.0
        self._enable_audio = enable_audio and HAVE_QTMM
        self._timer = QTimer(self)
        self._timer.setInterval(10)
        self._timer.timeout.connect(self._feed)

    # -- loading ------------------------------------------------------------
    def load(self, compiled: CompiledSong) -> None:
        self.stop()
        if self._engine is not None:
            self._engine.close(); self._engine = None
        e = WalzerEngine(self.rate)
        for aid, left, right, sr in compiled.staged_samples():
            e.stage_sample(aid, left, right, sr)
        e.load(json.dumps(compiled.score))
        self._engine = e
        self._compiled = compiled
        self.loop_seconds = float(e.loop_seconds or compiled.score.get("seconds") or 0.0)
        self.tracks = [t["name"] for t in compiled.manifest.get("tracks", [])]
        self._virtual_clock = 0.0
        self._setup_sink()

    def _setup_sink(self) -> None:
        self._sink = None; self._io = None
        if not self._enable_audio:
            return
        try:
            fmt = QAudioFormat()
            fmt.setSampleRate(self.rate); fmt.setChannelCount(2)
            fmt.setSampleFormat(QAudioFormat.SampleFormat.Int16)
            dev = QMediaDevices.defaultAudioOutput()
            if dev is None or dev.isNull():
                return
            self._sink = QAudioSink(dev, fmt, self)
            self._sink.setBufferSize(int(self.rate * 2 * 2 * 0.25))
            self._io = self._sink.start()
        except Exception as e:  # no audio device → stay virtual
            self._sink = None; self._io = None
            self.state_changed.emit(f"error:{e}")

    # -- transport ----------------------------------------------------------
    def play(self) -> None:
        if self._engine is None or self._playing:
            return
        self._playing = True
        self._timer.start()
        self.state_changed.emit("playing")

    def pause(self) -> None:
        if self._playing:
            self._playing = False; self._timer.stop()
            self.state_changed.emit("paused")

    def toggle(self) -> None:
        self.pause() if self._playing else self.play()

    def stop(self) -> None:
        self._playing = False
        self._timer.stop()
        self.state_changed.emit("stopped")

    def seek_fraction(self, frac: float) -> None:
        """Quantised seek into the loop (music_seek starts events at/after the frame)."""
        if self._engine is None or self.loop_seconds <= 0:
            return
        frac = min(max(frac, 0.0), 0.999)
        frame = frac * self.loop_seconds * self.rate
        try:
            self._engine.seek(frame, frame)
        except Exception as e:
            self.state_changed.emit(f"error:{e}")

    # -- live controls --------------------------------------------------------
    def set_intensity(self, value: float) -> None:
        if self._engine is not None:
            self._engine.set_intensity(value)

    def set_track_trim(self, index: int, value: float) -> None:
        if self._engine is not None:
            self._engine.set_track_trim(index, value)

    def set_volume(self, value: float) -> None:
        self._volume = max(0.0, min(2.0, float(value)))

    @property
    def playing(self) -> bool:
        return self._playing

    # -- audio feed ------------------------------------------------------------
    def _feed(self) -> None:
        if self._engine is None or not self._playing:
            return
        try:
            if self._sink is not None and self._io is not None:
                frames_free = self._sink.bytesFree() // 4
                wrote = 0
                while frames_free > 0 and wrote < 8:
                    n = int(min(2048, frames_free))
                    audio = self._engine.render(n)
                    self.chunk_rendered.emit(audio)
                    pcm = np.clip(audio * 32767.0 * self._volume, -32768, 32767).astype("<i2")
                    self._io.write(pcm.tobytes())
                    frames_free -= n; wrote += 1
            else:
                # virtual clock (headless / no audio device)
                n = int(self.rate * self._timer.interval() / 1000)
                while n > 0:
                    k = min(2048, n)
                    audio = self._engine.render(k)
                    self.chunk_rendered.emit(audio)
                    n -= k
        except Exception as e:
            self.pause()
            self.state_changed.emit(f"error:{e}")
            return
        self.position_changed.emit(float(self._engine.position), self.loop_seconds)
