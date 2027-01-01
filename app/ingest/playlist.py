"""YouTube playlists → track lists, and one track's audio → disk. yt-dlp does the talking.

Signing in means reading the YouTube session of a browser on this Mac (yt-dlp --cookies-from-browser). It is used
only to list playlists; songs are fetched without it, and only the browser's name is ever saved.
"""
from __future__ import annotations

import json
import re
import subprocess
import time
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from app.ingest.youtube import IngestError, ytdlp_cmd

BROWSERS = {"chrome": "Google Chrome", "safari": "Safari", "firefox": "Firefox", "brave": "Brave Browser",
            "edge": "Microsoft Edge", "vivaldi": "Vivaldi", "opera": "Opera", "chromium": "Chromium"}
HOSTS = {"youtube.com", "www.youtube.com", "m.youtube.com", "music.youtube.com", "youtu.be"}
VIDEO_ID = re.compile(r"^[\w-]{11}$")
LIST_ID = re.compile(r"^[\w-]{2,64}$")


def installed_browsers() -> list[dict]:
    apps = (Path("/Applications"), Path.home() / "Applications", Path("/System/Cryptexes/App/System/Applications"))
    found = [b for b, name in BROWSERS.items() if any((a / f"{name}.app").exists() for a in apps)]
    return [{"id": b, "name": BROWSERS[b]} for b in found or BROWSERS]


def clean_url(text: str) -> str:
    """A pasted link → the playlist or video address we will ask for. Anything that is not YouTube is refused."""
    u = urlparse(text.strip() if "//" in text else "https://" + text.strip())
    if u.scheme not in ("http", "https") or (u.hostname or "").lower() not in HOSTS:
        raise IngestError("That isn't a YouTube link. Paste the address of a playlist or a song.")
    q = parse_qs(u.query)
    lst = q.get("list", [""])[0]
    vid = q.get("v", [u.path.strip("/") if u.hostname == "youtu.be" else ""])[0]
    if lst and LIST_ID.match(lst):
        if lst.startswith("RD") and VIDEO_ID.match(vid):            # endless radio mixes only exist next to a song
            return f"https://www.youtube.com/watch?v={vid}&list={lst}"
        return f"https://www.youtube.com/playlist?list={lst}"
    if VIDEO_ID.match(vid):
        return f"https://www.youtube.com/watch?v={vid}"
    raise IngestError("That link has no playlist or song in it. Open the playlist on YouTube and copy its address.")


def _ask(url: str, browser: str | None, *args: str) -> dict:
    if browser and browser not in BROWSERS:
        raise IngestError("unknown browser")
    cmd = ytdlp_cmd() + ["--flat-playlist", "--yes-playlist", "--dump-single-json", "--no-warnings", *args]
    if browser:
        cmd += ["--cookies-from-browser", browser]
    try:
        p = subprocess.run(cmd + ["--", url], capture_output=True, text=True, timeout=120)
    except subprocess.TimeoutExpired as e:
        raise IngestError("YouTube took too long to answer. Try again.") from e
    if p.returncode != 0 or not p.stdout.strip():
        raise IngestError(explain(p.stderr, browser))
    return json.loads(p.stdout)


def explain(err: str, browser: str | None = None) -> str:
    """yt-dlp's complaint → what to do about it."""
    low, name = err.lower(), BROWSERS.get(browser or "", "your browser")
    if "operation not permitted" in low or "permission denied" in low:
        return (f"macOS won't let CyberDJ read {name}'s session. Allow your terminal under System Settings, "
                "Privacy & Security, Full Disk Access, or pick another browser.")
    if "could not find" in low and "cookies" in low:
        return f"No {name} profile found on this Mac. Pick the browser where you use YouTube."
    if "sign in" in low or "private" in low or "login" in low or "does not exist" in low:
        return (f"YouTube says you aren't signed in. Open youtube.com in {name}, sign in, then try again."
                if browser else "That playlist is private. Connect YouTube first, or make it unlisted.")
    if "video unavailable" in low or "video is not available" in low:
        return "YouTube doesn't offer this video here any more."
    if "403" in low:
        return "YouTube refused this download. Try again in a minute."
    last = [x for x in err.strip().splitlines() if x.strip()][-1:] or ["no answer"]
    return f"YouTube didn't answer as expected: {last[0][:200]}"


def my_playlists(browser: str) -> list[dict]:
    """The signed-in listener's own playlists, liked songs first."""
    d = _ask("https://www.youtube.com/feed/playlists", browser)
    out = [{"id": "LL", "title": "Liked videos", "url": "https://www.youtube.com/playlist?list=LL"}]
    for e in d.get("entries") or []:
        if e and LIST_ID.match(e.get("id") or "") and e["id"] not in ("LL", "WL"):
            out.append({"id": e["id"], "title": e.get("title") or "Untitled playlist",
                        "url": f"https://www.youtube.com/playlist?list={e['id']}"})
    return out


def tracks(url: str, browser: str | None = None, start: int = 1, count: int = 25) -> dict:
    """{title, total, next, tracks:[{id, title, by, duration}]}. Skips hour-long mixes and clips under a minute."""
    url = clean_url(url)
    d = _ask(url, browser, "--playlist-items", f"{start}:{start + count - 1}")
    rows = d.get("entries") if d.get("_type") == "playlist" else [d]
    out = []
    for e in rows or []:
        dur = (e or {}).get("duration") or 0
        if e and VIDEO_ID.match(e.get("id") or "") and 60 <= dur <= 600:
            out.append({"id": e["id"], "title": e.get("title") or e["id"], "by": e.get("channel") or e.get("uploader") or "",
                        "duration": dur})
    total = d.get("playlist_count") or len(out)
    return {"title": d.get("title") or "Playlist", "url": url, "total": total, "tracks": out,
            "next": start + count if total > start + count - 1 else None}


def fetch_audio(video_id: str, folder: Path) -> Path:
    """Best audio of one video, kept compressed (about 4 MB a song)."""
    if not VIDEO_ID.match(video_id):
        raise IngestError("bad video id")
    cmd = ytdlp_cmd() + ["-f", "bestaudio[ext=m4a]/bestaudio", "--no-playlist", "--no-warnings", "-o",
                         str(folder / "audio.%(ext)s"), "--", f"https://www.youtube.com/watch?v={video_id}"]
    for wait in (2, 6, 0):                                          # YouTube now and then refuses a download it allows seconds later
        try:
            p = subprocess.run(cmd, capture_output=True, text=True, timeout=600)
        except subprocess.TimeoutExpired as e:
            raise IngestError("The download took too long.") from e
        if p.returncode == 0 or "403" not in p.stderr:
            break
        time.sleep(wait)
    got = [f for f in folder.glob("audio.*") if f.suffix not in (".part", ".ytdl")]
    if p.returncode != 0 or not got:
        raise IngestError(explain(p.stderr))
    return got[0]
