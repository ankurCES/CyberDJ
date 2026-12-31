"""The song agent: brief → LLM → compile (repair ≤3) → render → listen-back (≤2) → verdict (SPEC §10.3)."""
from __future__ import annotations

import json
import re
import tempfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional

from app.analysis.engine import analyze_audio, load_audio
from app.bridge import BridgeError, CompiledSong, compile_song
from app.musicbrain.brief import build_brief
from app.musicbrain.theory import relationship
from app.playback.render import render_compiled
from app.skills.registry import Skill
from app.skills.store import SkillStore

_JS_RE = re.compile(r"```(?:js|javascript)\s*\n(.*?)```", re.S | re.I)
_JSON_RE = re.compile(r"```json\s*\n(.*?)```", re.S | re.I)


def extract_song(reply: str) -> tuple[Optional[str], Optional[dict]]:
    js, side = None, None
    m = _JS_RE.search(reply)
    if m:
        js = m.group(1).strip() + "\n"
    m = _JSON_RE.search(reply)
    if m:
        try:
            side = json.loads(m.group(1))
        except Exception:
            side = None
    return js, side


# ---------------------------------------------------------------- slice usage check

def check_slices(brief: dict, compiled: CompiledSong, sidecar: dict | None = None) -> str | None:
    """Remix/enhance briefs stage slices; the compiled score must actually play them.

    Returns an error message for the repair loop, or None when the song is fine."""
    want = [a["id"] for a in (brief.get("assets") or [])]
    if not want:
        return None
    used = [a["id"] for a in compiled.manifest.get("assets", [])
            if any(("slice" in a["id"] or a["id"].startswith("smp")) for _ in [0]) and "slice" in a["id"]]
    if used:
        return None
    return (
        "The song compiled, but it never plays the staged source slices. "
        "You declared `samples({ ... }, \"cyberdj://samples\")` and a slice track (e.g. `const source = sound(\"slice_001 ...\")`), "
        "but no slice asset reached the score — usually because that track was not passed in the tracks object of "
        "`song({...}, { ... })`. Add the slice track to `song()`'s second argument, use ONLY these ids: "
        + ", ".join(want) + ", and return the complete corrected module + sidecar."
    )


# ---------------------------------------------------------------- listen-back

def _bpm_matches(got: float, target: float, tol: float = 0.03) -> bool:
    return any(abs(got * k - target) / target <= tol for k in (0.5, 1.0, 2.0))


def listen_back(rendered_wav: str | Path, brief: dict, tail_s: float = 1.5,
                song_js: str | None = None) -> dict:
    """Re-analyse our own render and compare with the brief's targets.

    Key is checked from the song's own chord symbols when the song has them (reliable:
    generated songs state their harmony in code; the audio's chroma is noisy under drums),
    otherwise from the audio key estimate."""
    from app.musicbrain.chords import key_from_chords
    y, sr = load_audio(rendered_wav)
    a = analyze_audio(y, sr)
    t = brief["targets"]
    checks = []

    tb = float(t.get("bpm") or 0)
    got_bpm = float(a["tempo"]["folded_bpm"])
    ok_bpm = _bpm_matches(got_bpm, tb) if tb else True
    checks.append({"name": "bpm", "ok": ok_bpm, "detail": f"target {tb:.0f} BPM, heard {got_bpm:.1f} BPM (folded)"})

    tc = t.get("camelot")
    if tc:
        ck = key_from_chords(song_js) if song_js else None
        if ck is not None:
            rel = relationship(tc, ck["camelot"])
            checks.append({"name": "key", "ok": rel in ("same_key", "relative"),
                           "detail": f"target {t.get('key')} ({tc}), chords say {ck['tonic']} {ck['mode']} ({ck['camelot']}, {ck['n_chords']} chords) — {rel}; "
                                     f"audio estimate {a['key']['tonic']} {a['key']['mode']} ({a['key']['camelot']})"})
        else:
            gc = a["key"]["camelot"]
            rel = relationship(tc, gc)
            checks.append({"name": "key", "ok": rel in ("same_key", "relative"),
                           "detail": f"target {t.get('key')} ({tc}), heard {a['key']['tonic']} {a['key']['mode']} ({gc}) — {rel}"})

    lufs = float(a["energy"]["lufs_est"])
    checks.append({"name": "loudness", "ok": -34.0 < lufs < -5.0,
                   "detail": f"integrated loudness {lufs:.1f} LUFS (target ≈ −14 for export)"})

    exp = t.get("bars", 8) * 4 * 60.0 / max(tb or 120.0, 20.0) + tail_s
    dur = float(a["duration_s"])
    checks.append({"name": "duration", "ok": abs(dur - exp) <= max(2.5, 0.2 * exp),
                   "detail": f"rendered {dur:.1f}s, expected ~{exp:.1f}s (bars×beats + tail)"})

    ok = all(c["ok"] for c in checks)
    return {"ok": ok, "checks": checks, "analysis": {
        "bpm": got_bpm, "camelot": a["key"]["camelot"], "lufs_est": lufs, "duration_s": dur}}


# ---------------------------------------------------------------- remember (learn from output)

@dataclass
class AgentResult:
    ok: bool
    brief: dict
    song_js: str = ""
    sidecar: dict = field(default_factory=dict)
    compiled: Optional[CompiledSong] = None
    verdict: Optional[dict] = None
    log: list[dict] = field(default_factory=list)
    attempts: int = 0
    error: str = ""
    workdir: Optional[Path] = None
    render_wav: Optional[Path] = None
    learned_from_output: Optional[dict] = None


class SongAgent:
    def __init__(self, client, registry: list[Skill], store: Optional[SkillStore] = None,
                 workdir: Optional[Path] = None, learn_from_output: bool = False):
        self.client = client
        self.registry = registry
        self.store = store
        self.workdir = Path(workdir) if workdir else Path(tempfile.mkdtemp(prefix="cyberdj-song-"))
        self.workdir.mkdir(parents=True, exist_ok=True)
        self.learn_from_output = learn_from_output

    def _log(self, res: AgentResult, step: str, detail: str = "", **extra) -> None:
        res.log.append({"step": step, "detail": detail, **extra})

    def generate(self, request: dict, analysis: Optional[dict] = None,
                 slices: Optional[list[dict]] = None, slices_dir: Optional[Path] = None,
                 max_repairs: int = 3, max_listen: int = 2) -> AgentResult:
        from app.llm.prompts import brief_to_user, compile_error_message, system_prompt, verdict_message

        brief = build_brief(request, analysis, self.registry, slices=slices)
        res = AgentResult(ok=False, brief=brief, workdir=self.workdir)
        system = system_prompt()
        messages = [{"role": "user", "content": brief_to_user(brief)}]
        repairs_left, listens_left = max_repairs, max_listen
        song_path = self.workdir / "song.music.js"
        compile_dir = self.workdir / "compile"
        rendered: Optional[Path] = None

        while True:
            res.attempts += 1
            try:
                reply = self.client.chat(system, messages)
            except Exception as e:
                res.error = f"LLM error: {e}"
                self._log(res, "llm_error", res.error)
                return res
            js, sidecar = extract_song(reply)
            self._log(res, "llm_reply", f"{len(reply)} chars, js={bool(js)} sidecar={bool(sidecar)}",
                      reply=reply[-2000:] if len(reply) > 2000 else reply)
            if not js:
                if repairs_left <= 0:
                    res.error = "no ```js block in reply"
                    return res
                repairs_left -= 1
                messages += [{"role": "assistant", "content": reply},
                             {"role": "user", "content": compile_error_message("No ```js fenced block found — reply with the complete module inside ```js ... ``` then the ```json sidecar.")}]
                continue
            song_path.write_text(js)
            try:
                compiled = compile_song(song_path, samples_dir=slices_dir, out_dir=compile_dir)
            except BridgeError as e:
                self._log(res, "compile_error", str(e))
                if repairs_left <= 0:
                    res.error = f"compile failed: {e}"
                    res.song_js = js
                    return res
                repairs_left -= 1
                messages += [{"role": "assistant", "content": reply},
                             {"role": "user", "content": compile_error_message(str(e))}]
                continue

            res.song_js, res.sidecar, res.compiled = js, sidecar or {}, compiled
            self._log(res, "compiled", f"tracks={[t['name'] for t in compiled.manifest.get('tracks', [])]} "
                                       f"assets={len(compiled.manifest.get('assets', []))}",
                      warnings=compiled.warnings)
            slice_err = check_slices(brief, compiled, sidecar)
            if slice_err is not None:
                self._log(res, "slice_check_failed", slice_err[:160])
                if repairs_left <= 0:
                    res.error = slice_err
                    return res
                repairs_left -= 1
                messages += [{"role": "assistant", "content": reply},
                             {"role": "user", "content": "Compile OK, but: " + slice_err}]
                continue
            # listen-back
            rendered = self.workdir / "render.wav"
            render_compiled(compiled, rendered, loops=1, tail=1.5, intensity=1.0)
            res.render_wav = rendered
            verdict = listen_back(rendered, brief, tail_s=1.5, song_js=js)
            res.verdict = verdict
            self._log(res, "listen_back", "ok" if verdict["ok"] else "checks failed",
                      checks=verdict["checks"])
            if verdict["ok"]:
                res.ok = True
                break
            if listens_left <= 0:
                res.ok = True  # compiled + rendered; verdict kept as a warning
                res.error = ""
                self._log(res, "accepted_with_warnings", "listen-back checks not all passing")
                break
            listens_left -= 1
            messages += [{"role": "assistant", "content": reply},
                         {"role": "user", "content": verdict_message(verdict)}]

        if res.ok and self.learn_from_output and self.store is not None and rendered is not None:
            try:
                from app.skills.learner import observe
                y, sr = load_audio(rendered)
                a = analyze_audio(y, sr)
                a["source_hash"] = "generated:" + (res.sidecar.get("title", "song") or "song")
                lr = observe(a, self.registry, self.store)
                res.learned_from_output = {"outcome": lr.outcome, "message": lr.message}
                self._log(res, "skills_observe_output", lr.outcome, message=lr.message)
                # a newly written skill immediately affects the registry for the next request
                self.registry = self.registry + [s for s in self.store.list_learned()
                                                 if s.id not in {x.id for x in self.registry}]
            except Exception as e:  # never fail generation because of the learner
                self._log(res, "skills_observe_output_error", str(e))
        return res
