"""Ingest: YouTube URL → WAV (yt-dlp + ffmpeg), local files passthrough. User-initiated, local-only."""
from __future__ import annotations

import shutil
import subprocess
import sys
from pathlib import Path

from app.analysis.engine import load_audio


class IngestError(RuntimeError):
    pass


def fetch_youtube(url: str, out_dir: str | Path, timeout: float = 600.0) -> Path:
    """Download the best audio of a YouTube URL and decode to 48 kHz stereo float WAV."""
    out_dir = Path(out_dir); out_dir.mkdir(parents=True, exist_ok=True)
    raw = out_dir / "source.%(ext)s"           # yt-dlp + ffmpeg postprocessor → source.wav
    wav = out_dir / "source.wav"
    ytdlp = [shutil.which("yt-dlp")] if shutil.which("yt-dlp") else [sys.executable, "-m", "yt_dlp"]
    args = ["--no-playlist", "-f", "bestaudio", "-x", "--audio-format", "wav", "--audio-quality", "0",
            "-o", str(raw), "--force-overwrites", "--", url]
    try:
        p = subprocess.run(ytdlp + args, capture_output=True, text=True, timeout=timeout)
    except FileNotFoundError as e:
        raise IngestError("yt-dlp not found — install it (pip install yt-dlp)") from e
    except subprocess.TimeoutExpired as e:
        raise IngestError("yt-dlp timed out") from e
    if p.returncode != 0:
        raise IngestError(f"yt-dlp failed: {(p.stderr or p.stdout)[-400:]}")
    if not wav.exists():
        cands = sorted(out_dir.glob("source.*"))
        if not cands:
            raise IngestError("yt-dlp produced no audio file")
        src = cands[0]
    else:
        src = wav
    try:
        y, sr = load_audio(src, target_sr=48000)
    except Exception as e:
        raise IngestError(f"decode failed: {e}") from e
    import soundfile as sf
    sf.write(str(wav), y, sr, subtype="FLOAT")
    if src != wav:
        try:
            src.unlink()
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
