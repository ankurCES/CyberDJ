"""Playback service: dedicated render thread + PCM ring buffer + QAudioSink drain.

Engine calls all happen on ONE render thread (Walzer requires serialised handle access).
That thread renders ahead into a 2 s PCM ring buffer (target ≈ 0.5 s lead), converts to
int16 and computes the 48-band spectrum. The GUI thread only copies pre-rendered bytes to
the audio sink on a cheap timer — no numpy/FFT/engine work on the event loop, so WebEngine
and HUD work can never starve the audio (and vice versa).
"""
from __future__ import annotations

import json
import queue
import threading
import time

import numpy as np
from PySide6.QtCore import QObject, QTimer, Signal

from app.bridge import CompiledSong
from app.playback.engine import WalzerEngine

try:  # Qt Multimedia may be unavailable in headless environments
    from PySide6.QtMultimedia import QAudioFormat, QAudioSink, QMediaDevices
    HAVE_QTMM = True
except Exception:  # pragma: no cover
    HAVE_QTMM = False

BANDS = 48
WIN = 8192
CHUNK = 4096
RING_SECONDS = 2.0
TARGET_LEAD = 0.5          # pre-render ahead of the sink


class PlaybackService(QObject):
    position_changed = Signal(float, float)   # position_s, loop_s (emitted from the render thread)
    state_changed = Signal(str)               # playing | paused | stopped | error:<msg>
    chunk_rendered = Signal(object)           # np.ndarray (frames,2) f32 — classic-window tap (queued)

    def __init__(self, parent=None, rate: int = 48000, enable_audio: bool = True):
        super().__init__(parent)
        self.rate = int(rate)
        self._compiled: CompiledSong | None = None
        self._engine: WalzerEngine | None = None     # touched ONLY by the render thread
        self._playing = False
        self._volume = 1.0
        self._loop_seconds = 0.0
        self.tracks: list[str] = []
        self._sink = None
        self._io = None
        self._enable_audio = bool(enable_audio and HAVE_QTMM)
        self._underruns = 0
        self._vtime = time.monotonic()

        # PCM ring buffer (int16 stereo frames)
        self._ring = np.zeros((int(self.rate * RING_SECONDS), 2), dtype=np.int16)
        self._cap = len(self._ring)
        self._head = 0          # frames written (render thread)
        self._tail = 0          # frames consumed (gui thread)
        self._lock = threading.Lock()

        # commands for the render thread
        self._cmds: queue.Queue = queue.Queue()
        self._alive = True

        # spectrum (computed on the render thread; read by the GUI)
        self.bands = np.zeros(BANDS, dtype=np.float32)
        self._hann = np.hanning(WIN).astype(np.float32)
        freqs = np.fft.rfftfreq(WIN, 1.0 / self.rate)
        edges = np.geomspace(35.0, 16000.0, BANDS + 1)
        b = np.searchsorted(edges, freqs, side="right") - 1
        b[(freqs < edges[0]) | (b >= BANDS)] = -1
        self._band_of_bin = b
        self._counts = np.maximum(1, np.bincount(b[b >= 0], minlength=BANDS)).astype(np.float32)
        self._valid = b >= 0
        self._spec_buf = np.zeros(0, dtype=np.float32)

        self._thread = threading.Thread(target=self._run, name="cyberdj-audio", daemon=True)
        self._thread.start()
        self._feed_timer = QTimer(self)
        self._feed_timer.setInterval(10)
        self._feed_timer.timeout.connect(self._drain_to_sink)

    # ------------------------------------------------------------------ GUI thread API
    @property
    def playing(self) -> bool:
        return self._playing

    @property
    def loop_seconds(self) -> float:
        return self._loop_seconds

    def load(self, compiled: CompiledSong) -> None:
        self._playing = False
        self._feed_timer.stop()
        self._stop_sink()
        self._reset_ring()
        self._compiled = compiled
        # synchronous metadata so the UI can build lanes immediately
        self.tracks = [t["name"] for t in compiled.manifest.get("tracks", [])]
        self._loop_seconds = float(compiled.score.get("seconds") or 0.0)
        self.bands = np.zeros(BANDS, dtype=np.float32)
        self._cmds.put(("load", compiled))

    def play(self) -> None:
        if self._compiled is None or self._playing:
            return
        self._reset_ring()
        self._playing = True
        self._ensure_sink()
        self._vtime = time.monotonic()
        self._feed_timer.start()
        self.state_changed.emit("playing")

    def pause(self) -> None:
        if not self._playing:
            return
        self._playing = False
        self._feed_timer.stop()
        self._stop_sink()
        self._reset_ring()
        self.state_changed.emit("paused")

    def toggle(self) -> None:
        self.pause() if self._playing else self.play()

    def stop(self) -> None:
        was = self._playing
        self._playing = False
        self._feed_timer.stop()
        self._stop_sink()
        self._reset_ring()
        self._cmds.put(("seek", 0.0))
        self.position_changed.emit(0.0, self._loop_seconds)
        if was:
            self.state_changed.emit("stopped")

    def seek_fraction(self, frac: float) -> None:
        if self._compiled is None or self._loop_seconds <= 0:
            return
        frac = min(max(float(frac), 0.0), 0.999)
        self._cmds.put(("seek", frac * self._loop_seconds * self.rate))

    def set_intensity(self, value: float) -> None:
        self._cmds.put(("intensity", float(value)))

    def set_track_trim(self, index: int, value: float) -> None:
        self._cmds.put(("trim", int(index), float(value)))

    def set_volume(self, value: float) -> None:
        self._volume = max(0.0, min(2.0, float(value)))

    # ------------------------------------------------------------------ sink (GUI thread)
    def _ensure_sink(self) -> None:
        if not self._enable_audio:
            return
        try:
            if self._sink is None:
                fmt = QAudioFormat()
                fmt.setSampleRate(self.rate); fmt.setChannelCount(2)
                fmt.setSampleFormat(QAudioFormat.SampleFormat.Int16)
                dev = QMediaDevices.defaultAudioOutput()
                if dev is None or dev.isNull():
                    return
                self._sink = QAudioSink(dev, fmt, self)
                self._sink.setBufferSize(int(self.rate * 4 * 0.40))
            if self._io is None:
                self._io = self._sink.start()
        except Exception as e:  # no audio device → stay virtual
            self._sink = None; self._io = None
            self.state_changed.emit(f"error:{e}")

    def _stop_sink(self) -> None:
        try:
            if self._sink is not None:
                self._sink.stop()
        except Exception:
            pass
        self._io = None

    def _drain_to_sink(self) -> None:
        """Main-thread timer: copy already-rendered PCM out of the ring. Cheap by design."""
        if not self._playing:
            return
        if self._io is not None:
            try:
                frames_free = self._sink.bytesFree() // 4
            except Exception:
                frames_free = 0
            if frames_free > 0:
                data = self._read_frames(min(frames_free, 16384))
                if data:
                    try:
                        self._io.write(data)
                    except Exception as e:
                        self.pause(); self.state_changed.emit(f"error:{e}")
        else:
            # virtual clock (headless / no audio device): consume at real-time pace
            now = time.monotonic()
            dt = min(0.1, now - self._vtime)
            self._vtime = now
            n = int(dt * self.rate)
            if n > 0:
                self._read_frames(n)

    # ------------------------------------------------------------------ ring buffer
    def _reset_ring(self) -> None:
        with self._lock:
            self._tail = self._head

    def _read_frames(self, n: int) -> bytes:
        with self._lock:
            avail = self._head - self._tail
            if avail <= 0:
                if self._playing and self._io is not None:
                    self._underruns += 1
                return b""
            take = min(avail, n)
            start = self._tail % self._cap
            first = min(take, self._cap - start)
            if first == take:
                out = self._ring[start:start + take].tobytes()
            else:
                out = np.concatenate([self._ring[start:], self._ring[:take - first]]).tobytes()
            self._tail += take
            return out

    def _write_frames(self, pcm: np.ndarray) -> None:
        n = len(pcm)
        with self._lock:
            start = self._head % self._cap
            first = min(n, self._cap - start)
            self._ring[start:start + first] = pcm[:first]
            if first < n:
                self._ring[:n - first] = pcm[first:]
            self._head += n

    def _queued_frames(self) -> int:
        with self._lock:
            return self._head - self._tail

    # ------------------------------------------------------------------ render thread
    def _apply_cmd(self, item) -> None:
        kind = item[0]
        if kind == "load":
            compiled: CompiledSong = item[1]
            if self._engine is not None:
                try:
                    self._engine.close()
                except Exception:
                    pass
                self._engine = None
            try:
                e = WalzerEngine(self.rate)
                for aid, left, right, sr in compiled.staged_samples():
                    e.stage_sample(aid, left, right, sr)
                e.load(json.dumps(compiled.score))
            except Exception as ex:
                self.state_changed.emit(f"error:{ex}")
                return
            self._engine = e
            self._loop_seconds = float(e.loop_seconds or self._loop_seconds or 0.0)
            self._reset_ring()
            return
        e = self._engine
        if e is None:
            return
        try:
            if kind == "intensity":
                e.set_intensity(float(item[1]))
            elif kind == "trim":
                e.set_track_trim(int(item[1]), float(item[2]))
            elif kind == "seek":
                frame = float(item[1])
                e.seek(frame, frame)
                self._reset_ring()
        except Exception as ex:
            self.state_changed.emit(f"error:{ex}")

    def _update_spectrum(self, audio: np.ndarray) -> None:
        mono = audio.mean(axis=1).astype(np.float32)
        buf = np.concatenate([self._spec_buf, mono])[-WIN:]
        self._spec_buf = buf
        if len(buf) < WIN:
            return
        spec = np.abs(np.fft.rfft(buf * self._hann)) ** 2
        sums = np.bincount(self._band_of_bin[self._valid], weights=spec[self._valid], minlength=BANDS)
        out = sums / self._counts
        db = 10.0 * np.log10(out + 1e-9)
        norm = np.clip((db + 5.0) / 55.0, 0.0, 1.0).astype(np.float32)
        self.bands = 0.45 * self.bands + 0.55 * norm

    def _run(self) -> None:
        lead = int(self.rate * TARGET_LEAD)
        last_pos = 0.0
        while self._alive:
            try:
                while True:
                    self._apply_cmd(self._cmds.get_nowait())
            except queue.Empty:
                pass
            e = self._engine
            if e is None or not self._playing:
                time.sleep(0.01)
                continue
            worked = False
            try:
                while self._playing and self._queued_frames() < lead:
                    audio = e.render(CHUNK)                       # (CHUNK, 2) f32
                    if not self._playing:
                        break
                    pcm = np.clip(audio * (32767.0 * self._volume), -32768.0, 32767.0).astype(np.int16)
                    self._write_frames(pcm)
                    self._update_spectrum(audio)
                    self.chunk_rendered.emit(audio)
                    worked = True
            except Exception as ex:
                self._playing = False
                self.state_changed.emit(f"error:{ex}")
                continue
            now = time.monotonic()
            if now - last_pos > 0.07:
                last_pos = now
                try:
                    self.position_changed.emit(float(e.position), self._loop_seconds)
                except Exception:
                    pass
            if not worked:
                time.sleep(0.006)

    def shutdown(self) -> None:
        self._alive = False
        self._playing = False
        self._feed_timer.stop()
        self._stop_sink()
