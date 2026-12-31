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
