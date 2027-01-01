"""Ingest: YouTube URL → WAV (yt-dlp + ffmpeg), local files passthrough. User-initiated, local-only."""
from __future__ import annotations

import shutil
import subprocess
import sys
from pathlib import Path

from app.analysis.engine import load_audio


class IngestError(RuntimeError):
    pass


def ytdlp_cmd() -> list[str]:
    return [shutil.which("yt-dlp")] if shutil.which("yt-dlp") else [sys.executable, "-m", "yt_dlp"]


def youtube_meta(url: str, timeout: float = 120.0) -> dict:
    """Title + duration via yt-dlp (no download)."""
    try:
        p = subprocess.run(ytdlp_cmd() + ["--no-playlist", "--skip-download",
                                          "--print", "%(title)s|%(duration)s|%(id)s", "--", url],
                           capture_output=True, text=True, timeout=timeout)
    except Exception as e:
        raise IngestError(f"yt-dlp metadata failed: {e}") from e
    if p.returncode != 0 or not p.stdout.strip():
        raise IngestError(f"yt-dlp metadata failed: {(p.stderr or p.stdout)[-300:]}")
    title, dur, vid = (p.stdout.strip().splitlines()[-1].split("|", 2) + ["?", "?"])[:3]
    try:
        duration = float(dur)
    except ValueError:
        duration = 0.0
    return {"title": title.strip() or "track", "duration": duration, "id": vid.strip()}


def fetch_youtube(url: str, out_dir: str | Path, timeout: float = 600.0) -> tuple[Path, dict]:
    """Download the best audio of a YouTube URL → 48 kHz stereo float WAV named after the video.

    Returns (wav_path, meta{title, duration, id, url})."""
    out_dir = Path(out_dir); out_dir.mkdir(parents=True, exist_ok=True)
    try:
        meta = youtube_meta(url)
    except IngestError:
        meta = {"title": "track", "duration": 0.0, "id": ""}
    slug = f"{meta['id']}-{meta['title'][:60]}".strip("-") or "source"
    from app.library import slugify
    slug = slugify(slug, 70)
    raw = out_dir / f"dl-{slug}.%(ext)s"      # yt-dlp + ffmpeg postprocessor → dl-<slug>.wav
    wav = out_dir / f"{slug}.wav"
    args = ["--no-playlist", "-f", "bestaudio", "-x", "--audio-format", "wav", "--audio-quality", "0",
            "-o", str(raw), "--force-overwrites", "--", url]
    try:
        p = subprocess.run(ytdlp_cmd() + args, capture_output=True, text=True, timeout=timeout)
    except FileNotFoundError as e:
        raise IngestError("yt-dlp not found — install it (pip install yt-dlp)") from e
    except subprocess.TimeoutExpired as e:
        raise IngestError("yt-dlp timed out") from e
    if p.returncode != 0:
        raise IngestError(f"yt-dlp failed: {(p.stderr or p.stdout)[-400:]}")
    src = wav
    if not wav.exists():
        cands = sorted(out_dir.glob(f"dl-{slug}.*"))
        if not cands:
            raise IngestError("yt-dlp produced no audio file")
        src = cands[0]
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
    meta["url"] = url
    return wav, meta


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
