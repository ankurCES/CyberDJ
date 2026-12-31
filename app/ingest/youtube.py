"""Ingest: YouTube URL → WAV (yt-dlp + ffmpeg), local files passthrough. User-initiated, local-only."""
from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

from app.analysis.engine import load_audio


class IngestError(RuntimeError):
    pass


def fetch_youtube(url: str, out_dir: str | Path, timeout: float = 600.0) -> Path:
    """Download the best audio of a YouTube URL and decode to 48 kHz stereo float WAV."""
    out_dir = Path(out_dir); out_dir.mkdir(parents=True, exist_ok=True)
    if not shutil.which("yt-dlp") and not shutil.which("ffmpeg"):
        raise IngestError("yt-dlp and ffmpeg are required for YouTube ingest")
    raw = out_dir / "source.audio"
    wav = out_dir / "source.wav"
    cmd = ["yt-dlp", "--no-playlist", "-f", "bestaudio", "-o", str(raw), "--force-overwrites", "--", url]
    try:
        p = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
    except FileNotFoundError as e:
        raise IngestError("yt-dlp not found — install it (pip install yt-dlp)") from e
    except subprocess.TimeoutExpired as e:
        raise IngestError("yt-dlp timed out") from e
    if p.returncode != 0:
        raise IngestError(f"yt-dlp failed: {(p.stderr or p.stdout)[-400:]}")
    try:
        y, sr = load_audio(raw, target_sr=48000)
    except Exception as e:
        raise IngestError(f"decode failed: {e}") from e
    import soundfile as sf
    sf.write(str(wav), y, sr, subtype="FLOAT")
    try:
        raw.unlink()
    except OSError:
        pass
    return wav


def import_local(path: str | Path, out_dir: str | Path) -> Path:
    """Copy/normalise a local file to a 48 kHz stereo float WAV."""
    path = Path(path)
    if not path.exists():
        raise IngestError(f"file not found: {path}")
    y, sr = load_audio(path, target_sr=48000)
    out_dir = Path(out_dir); out_dir.mkdir(parents=True, exist_ok=True)
    wav = out_dir / "source.wav"
    import soundfile as sf
    sf.write(str(wav), y, sr, subtype="FLOAT")
    return wav
