"""CyberDJ on localhost: a small JSON API and the page, standard library only.   python -m app.studio.server

Only this Mac can reach it. Requests must name localhost (stops DNS rebinding) and anything that changes state must
carry our own header (other sites cannot send it without a preflight, which is never answered).
"""
from __future__ import annotations

import argparse
import json
import mimetypes
import re
import shutil
import threading
import webbrowser
from collections import OrderedDict
from concurrent.futures import Future, ThreadPoolExecutor
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlparse

from app.ingest import playlist
from app.ingest.youtube import IngestError
from app.paths import ROOT, data_dir
from app.studio import dj
from app.studio.crate import Crate

WEB = ROOT / "studio-web"
PORT = 8777
CLIP = re.compile(r"^/clip/([0-9a-f]{12})/(\d{1,3})/(voice|music|drums|out)\.wav$")
MAX_UPLOAD = 200_000_000
CSP = "default-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; connect-src 'self'; frame-ancestors 'none'"


class Studio:
    """Everything the page can ask for."""

    def __init__(self, crate: Crate | None = None):
        self.crate = crate or Crate()
        self.mixes: OrderedDict[str, dict] = OrderedDict()
        self.clips: dict[tuple, Future] = {}
        self.lock = threading.Lock()
        self.pool = ThreadPoolExecutor(3, "render")
        self.folder = data_dir() / "mixes"                          # a cache: sets do not outlive the server
        shutil.rmtree(self.folder, ignore_errors=True)
        self.lists: list[dict] = []
        self.more: dict | None = None
        self.settings = data_dir() / "studio.json"
        try:
            self.browser = json.loads(self.settings.read_text()).get("browser")
        except (OSError, ValueError):
            self.browser = None

    # ---- GET
    def state(self) -> dict:
        return {"tracks": self.crate.rows(), "taste": self.crate.describe_taste(), "playlists": self.lists, "more": self.more,
                "browser": self.browser, "browsers": playlist.installed_browsers(),
                "moods": [{"id": k, "name": m["name"], "bpm": m["bpm"]} for k, m in dj.MOODS.items()]}

    def clip(self, mix: str, index: int, lane: str) -> Path:
        p = self.mixes.get(mix)
        if p is None or index >= len(p["sections"]) or (lane == "out" and "out" not in p["sections"][index]):
            raise KeyError("no such clip")
        return self._render(p, index, lane).result(timeout=120)

    def _render(self, p: dict, index: int, lane: str) -> Future:
        key = (p["id"], index, "music" if lane == "drums" else lane)
        with self.lock:
            f = self.clips.get(key)
            if f is None or (f.done() and f.exception()):
                f = self.clips[key] = self.pool.submit(dj.write, p, index, key[2], self.folder)
        if lane != "drums":
            return f
        out: Future = Future()
        f.add_done_callback(lambda f: out.set_exception(f.exception()) if f.exception()
                            else out.set_result(f.result().with_name(f"{index}-drums.wav")))
        return out

    # ---- POST
    def signin(self, browser: str) -> dict:
        self.lists = playlist.my_playlists(browser)
        self.browser = browser
        self.settings.write_text(json.dumps({"browser": browser}))
        return {"playlists": self.lists}

    def signout(self) -> dict:
        self.lists, self.browser = [], None
        self.settings.unlink(missing_ok=True)
        return {}

    def playlist(self, url: str, start: int = 1) -> dict:
        got = playlist.tracks(url, self.browser, max(1, int(start)))
        new = self.crate.add(got["tracks"])
        self.more = {"title": got["title"], "url": got["url"], "start": got["next"], "total": got["total"]} if got["next"] else None
        return {"title": got["title"], "found": len(got["tracks"]), "new": new}

    def remove(self, id: str) -> dict:
        self.crate.remove(id)
        return {}

    def retry(self, id: str) -> dict:
        t = self.crate.tracks.get(id)
        if t and t["state"] == "failed":
            self.crate._queue(t)
        return {}

    def mix(self, mood: str, ids: list[str] | None = None, seed: int = 0, push: float = 1.0) -> dict:
        if mood not in dj.MOODS:
            raise ValueError("unknown mood")
        seed, push = int(seed), min(1.25, max(.8, float(push)))
        ready = {t["id"]: t for t in self.crate.ready()}
        picked = [ready[i] for i in dict.fromkeys(ids or []) if i in ready] or self.crate.choose(mood, seed, push)
        if not picked:
            raise ValueError("No songs are ready yet. Add a playlist and give CyberDJ a few seconds per song.")
        p = dj.plan(picked[:40], mood, seed, push, self.crate.taste)
        p["auto"] = not ids
        with self.lock:
            self.mixes[p["id"]] = p
            old = [self.mixes.popitem(last=False)[1] for _ in range(len(self.mixes) - 3)]
        for o in old:
            self._forget(o["id"])
        for i, sec in enumerate(p["sections"][:2]):                 # a head start; the player asks for the rest as it goes
            for lane in ("voice", "music") + (("out",) if "out" in sec else ()):
                self._render(p, i, lane)
        return dj.public(p)

    def _forget(self, mix: str) -> None:
        with self.lock:
            gone = [self.clips.pop(k) for k in list(self.clips) if k[0] == mix]
        for f in gone:
            f.cancel()
        for f in (self.folder / mix).glob("*.wav"):
            f.unlink(missing_ok=True)

    def _mix(self, id: str) -> dict:
        if id not in self.mixes:
            raise ValueError("That set is gone. Start a new one.")
        return self.mixes[id]

    def twist(self, id: str, seed: int) -> dict:
        return dj.public(dj.twist(self._mix(id), int(seed), self.crate.taste))

    def rate(self, id: str, like: bool) -> dict:
        self.crate.rate([b["style"] for b in self._mix(id)["beats"]], bool(like))
        return {"taste": self.crate.describe_taste()}


POSTS = {"signin", "signout", "playlist", "remove", "retry", "mix", "twist", "rate"}


def handler(studio: Studio, hosts: set[str]):
    class H(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def log_message(self, *a) -> None:
            pass

        def _send(self, code: int, body: bytes, kind: str, **headers) -> None:
            self.send_response(code)
            base = {"Content-Type": kind, "Content-Length": str(len(body)), "Cache-Control": "no-store",
                    "X-Content-Type-Options": "nosniff", "Content-Security-Policy": CSP}
            for k, v in (base | headers).items():
                self.send_header(k, v)
            self.end_headers()
            try:
                self.wfile.write(body)
            except (BrokenPipeError, ConnectionResetError):
                pass

        def _json(self, code: int, obj) -> None:
            self._send(code, json.dumps(obj).encode(), "application/json")

        def _ours(self) -> bool:
            if self.headers.get("Host", "") in hosts:
                return True
            self.close_connection = True
            self._json(403, {"error": "CyberDJ only answers this computer."})
            return False

        def do_GET(self) -> None:
            if not self._ours():
                return
            path = unquote(urlparse(self.path).path)
            if path == "/api/state":
                return self._json(200, studio.state())
            if m := CLIP.match(path):
                try:
                    f = studio.clip(m[1], int(m[2]), m[3])
                    return self._send(200, f.read_bytes(), "audio/wav")
                except (KeyError, OSError):
                    return self._json(404, {"error": "no such clip"})
                except Exception as e:
                    return self._json(500, {"error": str(e)[:200]})
            f = (WEB / (path.lstrip("/") or "index.html")).resolve()
            if f.is_relative_to(WEB) and f.is_file():
                return self._send(200, f.read_bytes(), mimetypes.guess_type(f.name)[0] or "application/octet-stream")
            self._json(404, {"error": "not found"})

        def do_POST(self) -> None:
            if not self._ours():
                return
            url, size = urlparse(self.path), int(self.headers.get("Content-Length") or 0)
            if self.headers.get("X-CyberDJ") != "1" or not 0 <= size <= MAX_UPLOAD:
                self.close_connection = True
                return self._json(403, {"error": "refused"})
            data, name = self.rfile.read(size), url.path.removeprefix("/api/")
            try:
                if name == "upload":
                    out = studio.crate.add_file(Path(parse_qs(url.query).get("name", ["song"])[0]).name, data)
                    return self._json(200, {"id": out["id"]})
                if name not in POSTS:
                    return self._json(404, {"error": "not found"})
                return self._json(200, getattr(studio, name)(**json.loads(data or b"{}")))
            except (IngestError, ValueError, TypeError) as e:
                return self._json(400, {"error": str(e)})
            except Exception as e:
                return self._json(500, {"error": f"{type(e).__name__}: {e}"[:200]})
    return H


def serve(port: int = PORT, studio: Studio | None = None) -> tuple[ThreadingHTTPServer, str]:
    httpd = ThreadingHTTPServer(("127.0.0.1", port), BaseHTTPRequestHandler)
    port = httpd.server_address[1]
    httpd.daemon_threads = True
    httpd.RequestHandlerClass = handler(studio or Studio(), {f"127.0.0.1:{port}", f"localhost:{port}"})
    return httpd, f"http://localhost:{port}/"


def main() -> int:
    ap = argparse.ArgumentParser(description="CyberDJ: mixes your playlists, on your Mac")
    ap.add_argument("--port", type=int, default=PORT)
    ap.add_argument("--no-open", action="store_true", help="do not open the browser")
    args = ap.parse_args()
    try:
        httpd, url = serve(args.port)
    except OSError:
        print(f"Port {args.port} is in use. CyberDJ may already be running at http://localhost:{args.port}/ (or pass --port).")
        return 1
    print(f"CyberDJ is at {url}  (Ctrl-C to quit)")
    if not args.no_open:
        webbrowser.open(url)
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        pass
    import os
    os._exit(0)                                                     # don't wait for half-done songs; they resume next time


if __name__ == "__main__":
    raise SystemExit(main())
