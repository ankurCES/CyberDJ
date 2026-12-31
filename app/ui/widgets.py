"""Qt widgets: deck waveform (beats + sections + playhead), spectrum, track lanes."""
from __future__ import annotations

import numpy as np
from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QColor, QFont, QPainter, QPen
from PySide6.QtWidgets import (QHBoxLayout, QLabel, QPushButton, QSlider, QVBoxLayout, QWidget)

BG = QColor("#0f1216"); WAVE = QColor("#3ec6b8"); WAVE2 = QColor("#2a8f86")
BEAT = QColor(255, 255, 255, 38); DOWNBEAT = QColor(255, 255, 255, 90)
PLAY = QColor("#ff5d5d"); TXT = QColor("#cfd6dd")
SECTION_COLORS = {
    "intro": QColor(70, 110, 160, 46), "verse": QColor(60, 140, 120, 40), "drop": QColor(200, 90, 70, 52),
    "breakdown": QColor(90, 90, 160, 46), "outro": QColor(90, 100, 120, 42), "main": QColor(70, 90, 110, 30),
}


def peaks_from_audio(path, bins: int = 1400) -> tuple[np.ndarray, float]:
    import soundfile as sf
    y, sr = sf.read(str(path), always_2d=True, dtype="float32")
    mono = y.mean(axis=1)
    dur = len(mono) / sr
    if len(mono) == 0:
        return np.zeros((bins, 2), np.float32), 0.0
    n = min(bins, len(mono))
    edges = np.linspace(0, len(mono), n + 1).astype(int)
    out = np.zeros((n, 2), np.float32)
    for i in range(n):
        seg = mono[edges[i]:max(edges[i] + 1, edges[i + 1])]
        out[i, 0] = seg.min(); out[i, 1] = seg.max()
    return out, dur


class DeckWidget(QWidget):
    """Waveform strip with beat grid, section map and playhead (0..1)."""

    def __init__(self, parent=None, title: str = ""):
        super().__init__(parent)
        self.setMinimumHeight(130)
        self.peaks: np.ndarray | None = None
        self.duration = 0.0
        self.beats: list[float] = []
        self.downbeats: set[int] = set()
        self.sections: list[dict] = []
        self.playhead: float | None = None
        self.title = title

    def set_source(self, wav_path, analysis: dict | None = None, title: str = "") -> None:
        self.peaks, self.duration = peaks_from_audio(wav_path)
        self.beats = list(analysis["beats"]["times_s"]) if analysis else []
        db = set(analysis["beats"]["downbeats_s"]) if analysis else set()
        self.beats = list(analysis["beats"]["times_s"]) if analysis else []
        self.downbeats = {i for i, t in enumerate(self.beats) if t in db}
        self.sections = list(analysis["sections"]) if analysis else []
        self.title = title
        self.playhead = None
        self.update()

    def set_wave(self, wav_path, title: str = "") -> None:
        self.peaks, self.duration = peaks_from_audio(wav_path)
        self.beats, self.downbeats, self.sections = [], set(), []
        self.title = title
        self.playhead = None
        self.update()

    def set_playhead(self, frac: float | None) -> None:
        self.playhead = frac
        self.update()

    def paintEvent(self, ev):
        p = QPainter(self)
        p.fillRect(self.rect(), BG)
        w, h = self.width(), self.height()
        mid = h * 0.56
        amp = h * 0.42
        if self.sections and self.duration > 0:
            for s in self.sections:
                x0 = s["start_s"] / self.duration * w
                x1 = s["end_s"] / self.duration * w
                p.fillRect(int(x0), 0, max(2, int(x1 - x0)), h, SECTION_COLORS.get(s.get("label", "main"), SECTION_COLORS["main"]))
                p.setPen(TXT); p.setFont(QFont("Helvetica", 8))
                p.drawText(int(x0) + 4, 12, s.get("label", ""))
        if self.peaks is not None and len(self.peaks) > 1 and self.duration > 0:
            n = len(self.peaks)
            p.setPen(QPen(WAVE, 1))
            for x in range(w):
                i = min(n - 1, int(x / max(w, 1) * n))
                lo, hi = float(self.peaks[i, 0]), float(self.peaks[i, 1])
                p.drawLine(x, int(mid - hi * amp), x, int(mid - lo * amp))
        if self.beats and self.duration > 0:
            spacing = (self.beats[1] - self.beats[0]) / self.duration * w if len(self.beats) > 1 else 99
            if spacing >= 3:
                for i, t in enumerate(self.beats):
                    x = int(t / self.duration * w)
                    p.setPen(QPen(DOWNBEAT if i in self.downbeats else BEAT, 1))
                    p.drawLine(x, 0, x, h if i in self.downbeats else h * 0.22)
            elif len(self.beats) > 1:
                # too dense for every beat: draw bar lines only
                for i, t in enumerate(self.beats):
                    if i in self.downbeats:
                        p.setPen(QPen(DOWNBEAT, 1))
                        p.drawLine(int(t / self.duration * w), 0, int(t / self.duration * w), h * 0.22)
        if self.playhead is not None:
            x = int(min(max(self.playhead, 0.0), 1.0) * w)
            p.setPen(QPen(PLAY, 2)); p.drawLine(x, 0, x, h)
        p.setPen(TXT); p.setFont(QFont("Helvetica", 9))
        if self.title:
            p.drawText(8, h - 6, self.title)
        p.end()


class SpectrumWidget(QWidget):
    def __init__(self, parent=None, bands: int = 48):
        super().__init__(parent)
        self.bands = bands
        self.values = np.zeros(bands, dtype=np.float32)
        self.setMinimumHeight(70)

    def set_bands(self, v: np.ndarray) -> None:
        self.values = v
        self.update()

    def paintEvent(self, ev):
        p = QPainter(self)
        p.fillRect(self.rect(), BG)
        w, h = self.width(), self.height()
        bw = w / max(self.bands, 1)
        for i, v in enumerate(self.values):
            bh = float(v) * (h - 4)
            p.fillRect(int(i * bw) + 1, int(h - bh), max(1, int(bw) - 2), int(bh), WAVE2 if i > 4 else WAVE)
        p.end()


class TrackLanes(QWidget):
    """Per-track faders wired to Walzer's live music_track_trim."""
    trim_changed = Signal(int, float)

    def __init__(self, parent=None):
        super().__init__(parent)
        self._layout = QVBoxLayout(self)
        self._layout.setContentsMargins(4, 4, 4, 4); self._layout.setSpacing(2)
        self._rows: list[QWidget] = []

    def set_tracks(self, names: list[str]) -> None:
        for r in self._rows:
            r.deleteLater()
        self._rows = []
        for i, name in enumerate(names):
            row = QWidget(self)
            hl = QHBoxLayout(row); hl.setContentsMargins(0, 0, 0, 0)
            lbl = QLabel(name); lbl.setMinimumWidth(90); lbl.setStyleSheet("color:#cfd6dd;")
            sl = QSlider(Qt.Orientation.Horizontal); sl.setRange(0, 200); sl.setValue(100)
            val = QLabel("1.00"); val.setMinimumWidth(38); val.setStyleSheet("color:#8a96a3;")
            mute = QPushButton("M"); mute.setFixedWidth(26); mute.setCheckable(True)
            sl.valueChanged.connect(lambda v, i=i, l=val: (l.setText(f"{v / 100:.2f}"), self.trim_changed.emit(i, v / 100.0)))
            def _mute(checked, s=sl, i=i):
                if checked:
                    s.setValue(0)
                else:
                    s.setValue(100)
            mute.toggled.connect(_mute)
            hl.addWidget(lbl); hl.addWidget(sl, 1); hl.addWidget(val); hl.addWidget(mute)
            self._layout.addWidget(row)
            self._rows.append(row)
        self.updateGeometry()


class MoodPad(QWidget):
    """2-D valence × arousal pad (Russell's circumplex): click/drag to set the mood."""
    mood_changed = Signal(float, float)      # valence −1..1, arousal −1..1

    QUADS = [("angry / dark", -1, 1), ("euphoric", 1, 1), ("melancholic", -1, -1), ("content", 1, -1)]

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setMinimumSize(150, 110)
        self.setMaximumWidth(190)
        self.valence = 0.0
        self.arousal = 0.0
        self.touched = False

    def set_mood(self, v: float, a: float, touched: bool = True) -> None:
        self.valence = max(-1.0, min(1.0, float(v)))
        self.arousal = max(-1.0, min(1.0, float(a)))
        self.touched = touched
        self.update()

    def value(self) -> tuple[float, float]:
        return self.valence, self.arousal

    def _set_from_pos(self, x: int, y: int) -> None:
        w, h = max(self.width(), 1), max(self.height(), 1)
        self.set_mood((x / w) * 2 - 1, 1 - (y / h) * 2, True)
        self.mood_changed.emit(self.valence, self.arousal)

    def mousePressEvent(self, ev):
        self._set_from_pos(int(ev.position().x()), int(ev.position().y()))

    def mouseMoveEvent(self, ev):
        if ev.buttons():
            self._set_from_pos(int(ev.position().x()), int(ev.position().y()))

    def paintEvent(self, ev):
        p = QPainter(self)
        w, h = self.width(), self.height()
        quads = [QColor(200, 90, 70, 60), QColor(230, 190, 80, 60), QColor(80, 110, 190, 60), QColor(80, 170, 140, 60)]
        for i, q in enumerate(quads):
            p.fillRect(int((i % 2) * w / 2), int((i // 2) * h / 2), w // 2, h // 2, q)
        p.setPen(QPen(QColor(255, 255, 255, 60), 1))
        p.drawLine(w // 2, 0, w // 2, h); p.drawLine(0, h // 2, w, h // 2)
        p.setPen(TXT); p.setFont(QFont("Helvetica", 8))
        p.drawText(4, 12, "angry/dark"); p.drawText(w - 58, 12, "euphoric")
        p.drawText(4, h - 4, "melancholic"); p.drawText(w - 52, h - 4, "content")
        x = int((self.valence + 1) / 2 * w); y = int((1 - self.arousal) / 2 * h)
        p.setPen(QPen(PLAY, 2)); p.setBrush(QColor(255, 93, 93, 180))
        p.drawEllipse(x - 5, y - 5, 10, 10)
        p.end()
