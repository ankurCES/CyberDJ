# AGENTS.md — working rules for coding agents (and humans) in CyberDJ

This repo holds two apps. The main one (`make ui`) is the **studio**: an on-device auto DJ with a browser page
(`app/studio`, `studio-web`, SPEC §16). The earlier one (`make ui-llm`) is an LLM-driven music harness: a **PySide6 (Qt) desktop app** that analyses
music on device and generates/remixes songs as **Walzer** code, played by the **Walzer
native Rust engine**. Read `SPEC.md` first — it is the source of truth for architecture.
This file tells you how to work *inside* it without breaking things.

## Prime directives

1. **`SPEC.md` is law.** If code and spec disagree, fix one of them explicitly in the same
   change; never let them drift silently.
2. **Walzer is 0.x and unstable.** Never trust memory (yours or the model's) about its API.
   `docs/walzer-notes.md` is the vendored, version-pinned digest of everything we use.
   When touching engine/bridge code, re-read the notes and, if walzer was updated,
   regenerate them from the pinned walzer checkout (`docs/API.md`, `native/music_engine.h`).
3. **Secrets stay in `.env`** (git-ignored). Never log, print, or commit keys. Chat-dock
   logging must redact anything matching `(API_)?KEY|TOKEN|SECRET`.
4. **Downloaded music never leaves the machine.** No uploading, no committing audio,
   no rehosting; ingests are user-initiated, personal-use (YouTube ToS). Don't add
   features that violate that.
5. **Skills are data, never code.** Builtin skills (`app/skills/builtin/`) are researched
   knowledge + fingerprints and are edited deliberately (with tests). Learned skills are
   produced by the self-evolving learner (§8.3 SPEC) in the **user data store**
   (`<appdata>/skills/learned/`), never in the repo; a learned skill is YAML data + prompt
   text — no executable content, numeric/whitelisted fields only. Learning is local-only,
   freezeable (`skills.frozen`), resettable; never upload or sync it. "First analysis of a
   new track" must run the learner (novelty gate → learn/reinforce/merge) before any
   generation brief is built.
6. **All engine access is serialised.** The Walzer C ABI requires every call on a handle
   to be serialised; never touch the engine handle off the render thread; never lock in
   the audio path. See SPEC §9.1 before touching `app/playback/`.

## Setup (macOS / Linux)

```sh
# Python 3.12 pinned (3.14 has wheel gaps for librosa/PySide6)
uv venv --python 3.12 .venv && source .venv/bin/activate   # or: python3.12 -m venv .venv
pip install -e ".[dev]"          # PySide6, numpy, scipy, librosa, soundfile, yt-dlp, pytest…

# Walzer native engine (Rust) → cdylib
git clone https://github.com/DominikScholz/walzer third_party/walzer   # pinned tag, see docs/walzer-notes.md
bash scripts/build-walzer.sh     # cargo build --release -p walzer → libmusic_engine.{dylib,so}

# Compile sidecar (Node ≥ 22)
cd engine-bridge && npm ci && cd ..

cp .env.example .env             # then fill keys (MiniMax primary)
```

## Repo map

| Path | What | Rules |
|---|---|---|
| `app/studio/` | the auto DJ: `listen` (beat, key, groove), `stems` (voice split, warp), `groove` (drums, bass, chops), `dj` (plan + render), `crate` (songs, taste), `server` (localhost API) | no Qt, no LLM, no Walzer; the page gets plans as JSON and audio per section; changing a track's fields means bumping `cyberdj.groove/N` |
| `studio-web/` | the studio page: `app.js`, `sound.js` (Web Audio, live and bounce share one graph), `ascii.js` (WebGL2 glyph particles) | plain ES modules, no dependencies, no CDN; keep the Astrid MIT notice in `ascii.js` |
| `native/stems.swift` | Apple voice isolator as a command line tool | compiled on first use into `<data>/bin`; must stay sample-aligned |
| `app/analysis/` | DSP feature extractors | numpy/librosa only; every extractor pure (WAV in → dict out); synthetic ground-truth tests |
| `app/musicbrain/` | theory engine (Camelot, Euclid, mood, remix briefs) | no I/O, no LLM, no numpy-heavy code; pure + exhaustive unit tests |
| `app/skills/` | builtin skills (creation, remix, engineering, dj, genre), registry, matcher, **self-evolving learner**, store | builtin = versioned researched data (md+yaml); learner = deterministic, unit-tested on synthetic styles; learned store = user data dir, never in repo |
| `app/llm/` | provider clients, prompt builder, loops | no Qt imports; fake-LLM testable; bounded loops (SPEC §10.3) |
| `app/playback/` | ctypes engine wrapper, render thread, QAudioSink | the only place ctypes appears; GIL-releasing calls; ring buffer ≥ 500 ms |
| `app/ui/` | PySide6 widgets + `web_window.py` (WebEngine host + QWebChannel bridge) | no DSP, no LLM, no engine calls — everything through services; `classic_window.py` = fallback UI; `main_window.py` = chooser |
| `app/library.py` | song library (YouTube/local → named entries) + analysis cache | entries under `<data>/library/<id>/` (meta.json + audio.wav); `add(move=True)` ONLY for files we own (ingest dir) — otherwise copy; analysis cached per content hash in `<data>/analysis/` |
| `ui-web/` | **three.js 3D frontend** (scene, HUD, bridge glue) | no bundler/build step: plain ES modules + committed `vendor/three` + `vendor/qwebchannel.js`; never load from a CDN; must run in demo mode (no Qt) via `tools/web_shot.py`; HUD must stay usable if WebGL init fails |
| `app/ingest/` | yt-dlp + ffmpeg wrappers | subprocess with timeouts; never shells out with user text unescaped |
| `engine-bridge/` | Node sidecar compiling song JS → Score v2 | depends only on `walzerjs` + typescript; 10 s timeout; errors as `{line, message}` |
| `docs/walzer-notes.md` | pinned Walzer API digest | regenerate on version bumps only |
| `tests/` | pytest | see SPEC §14 |

## Conventions

- Python: `ruff check && ruff format`, type hints required (`mypy` on `app/musicbrain` + `app/analysis`).
- Commits: conventional (`feat:`, `fix:`, `docs:`, `engine:`, `ui:`); one logical change each.
- Tests must fail without the change they guard (no tautological tests).
- Any change to the analysis JSON must bump `schema: cyberdj.analysis/N` and update
  `docs/` + prompt builder in the same commit.
- Don't pin versions by hand in code — all pins live in `pyproject.toml` / `package.json`.
- Skill changes: bump the affected builtin skill's `version`; the learner's thresholds
  (`τ_novel`, `τ_match`, `τ_merge`) live in one config module with defaults from SPEC §8.3 —
  never scatter magic numbers.
- Prompt changes must not drop the "skills applied" block (§10.2 SPEC).

## Skills workflow (what the harness itself does — and what you must not break)

Every **first analysis** of a content hash runs, in order: fingerprint → registry match →
novelty gate → learn / reinforce / merge → persist → emit `skill.learned|reinforced|merged`.
- Never let a learned skill leak into the repo or into app data of another machine.
- Never bypass validation (beat/key confidence, min duration, duplicate check).
- The brief builder must inject top-k matching skills' knowledge + params; if you add a
  generation path, it goes through the same brief builder.
- Test invariants: novel → learned; similar → reinforced (no new); builtin match → nothing;
  frozen → no writes.

## What every task ends with (verification, SPEC §14)
Run `make check` (or: `pytest -q`, `ruff check`, `mypy app/musicbrain app/analysis app/skills`,
`cd engine-bridge && npm test`) before committing. A change that cannot be verified headless
gets a test first.

## Agent recipes

**Verify music end-to-end without the UI:**
```sh
python -m app.tools.render_demo      # demo score → WAV via engine
python -m app.tools.analyze track.wav > analysis.json
python -m app.tools.generate --brief brief.json --out song.music.js   # needs .env
```
If your change touches analysis, run the synthetic ground-truth suite first
(`pytest tests/analysis -x`); if it touches the bridge, run the canary compile
(`pytest tests/bridge -x`) and compare WAV hashes on your platform.

**Bumping the Walzer version** (rare, deliberate):
1. Update pin in `scripts/build-walzer.sh` + `engine-bridge/package.json`.
2. Rebuild cdylib; regenerate `docs/walzer-notes.md` from the new checkout.
3. Run golden-audio tests; if hashes change, update them *in a separate commit* with the
   reason in the message.

## Lessons

Read `docs/LESSONS.md` before changing anything structural: it records what the studio and the LLM
harness do, the traps that were hit (audio thread, state-loop hashing, spectrum window, quality tiers,
key detection, Qt env) and the rules that keep them fixed.

## Current phase

M0–M8 implemented and verified on macOS: engine bridge, playback, analysis, LLM agent loops
(with `check_slices`), skills library + self-evolving learner (35 builtin skills), three.js UI,
YouTube ingest with named **library** entries + analysis cache, **MIX mode** (multi-song overlay:
`prepare_mix_sources` → per-source bed/alt segments, `.speed()` beatmatching, phrase transitions,
duration→bars), mood pad, likes profile, random mode, export. Live-verified with MiniMax-M3
(create, remix, mix). 44 tests green. Next: stems (Demucs), per-track gain/eq automation polish,
packaging (py2app/PyInstaller).

### Verified commands (from the implementation session)

```sh
make test                                   # 34 tests (13.6 s; UI smoke included, offscreen)
make demo                                   # compile + native render of the demo song
.venv/bin/python -m app.tools.generate --fake --out /tmp/out          # scripted LLM agent loop
.venv/bin/python -m app.tools.generate --mode create --text "…" --bpm 118 --bars 8 --key "A minor" --camelot 8A
.venv/bin/python -m app.tools.learn_check track.wav [track2.wav]      # learner outcomes
make ui-llm                                 # LLM GUI (env -u QT_PLUGIN_PATH -u QML2_IMPORT_PATH)
```

### Studio rules

- `make ui` serves `http://localhost:8777`. Every request must name localhost and every POST must carry `X-CyberDJ: 1`; keep both checks.
- Browser cookies are read by yt-dlp only to **list** playlists. Never pass them to a download, log them or store them.
- Everything CyberDJ plays itself (beat, bass, chops) is synthesised in the page, so edits are instant. Only recordings are rendered in Python.
- Render sections as playback nears them, never a whole set up front: seeks would queue behind it and long sets would fill the disk.
- Clips are 1× tape of one section plus a 40 ms tail. Timing lives in `mix.grid` (seconds per beat); nothing else keeps time.
- Cost to hold: about 1 s analysis per song, about 0.1 s per six-song plan, under 1 s from mood to sound, about 1 ms per animation frame.

### UI rules (three.js frontend)

- The page is served over `http://127.0.0.1:<port>` (`app/ui/web_server.py`) — `file://` blocks ES modules.
- Python → JS: `bridge.state` (≤20 Hz compact JSON) / `bridge.log` / `bridge.skills`; JS → Python:
  `bridge.cmd(action, payload)` (`hello` replays the log backlog after reconnect — keep it).
- New HUD control = wire in `ui-web/main.js` `bindUI()` + `handle_cmd()` in `app/ui/web_window.py`.
- Visual tuning knobs: bloom threshold/strength in `init3D()`, per-bar brightness in `render()`,
  particle shader multipliers in `partMat`. Check with `python tools/web_shot.py /tmp/ui.png --wait 6`.
- Bass-reactive pulses: `triggerPulse()` is fired by the fast/slow bass-envelope onset detector
  in `render()` (threshold 0.085, min interval 0.11 s). Deterministic debug hooks:
  `window.__cyberdjPulse()` (force a pulse) and `window.__pulseCount` (onsets fired).
- The spectrum feed (`PlaybackService._update_spectrum` in `app/ui/player.py`, render thread) needs an
  8192-sample window and power bands (`10·log10`, mapped −5…+50 dB → 0..1) — a 2048 FFT leaves bands
  under ~110 Hz empty and the visuals saturate. `web_window`/`classic_window` only read `player.bands`.
- WebGL is unavailable under `QT_QPA_PLATFORM=offscreen` — the page must keep working (HUD only);
  screenshots with 3D need the cocoa platform.
- `CYBERDJ_CLASSIC_UI=1` selects the Qt-widget window (`classic_window.py`, still covered by `tests/test_ui.py`).

### Performance rules (learned the hard way — do not regress)

- **Audio:** `app/ui/player.py` renders on a dedicated thread into a 2 s PCM ring (target 0.5 s
  lead); the spectrum (8192-window FFT) is computed on that thread too. The GUI thread only
  drains pre-rendered int16 bytes (~0.2 ms/tick). Never call `engine.render`/FFT/numpy work on
  the GUI thread, and never put extra work in the 10 ms drain timer.
- **State loop:** `web_window._push_state` is throttled (20 Hz while playing/busy, 4 Hz idle,
  dirty flag + `_invalidate_library()`). `Library.list()` uses the hash stored in `meta.json` —
  it must never sha256 audio files; `_lib_rows` caches the rows for the HUD.
- **three.js:** pixel ratio 1 (CSS resolution — Retina 2× = 4× bloom pixels), 60 fps cap
  (rAF skip under 12.5 ms), adaptive tiers driven by measured render cost (`window.__renderMs`,
  `__avgMs`) NOT raw fps (rAF can be OS-paced at 30 Hz). Diagnostic hooks: `__getPerf()`,
  `__setTier(t)`, `__fps`. At tier 3 bloom is off; tier 2 also drops shafts + halves particles.
- WebEngine flags set in `app/ui/app.py`: `--enable-gpu-rasterization --ignore-gpu-blocklist`.

### Environment gotchas found on this machine

- `numpy<2.3` is required (numba 0.63b1 in the venv breaks on numpy 2.6: `np.row_stack`).
- Qt children inherit a foreign `QT_PLUGIN_PATH` when launched from another Qt app's
  shell — always launch the LLM UI through `make ui-llm` (or unset `QT_PLUGIN_PATH`/`QML2_IMPORT_PATH`).
- The `key` listen-back check is computed from the song's **chord symbols**
  (`app/musicbrain/chords.py`), not from audio chroma: a generated song's chords are
  quiet under drums and chroma key detection is unreliable there. Audio key is still
  reported in the detail string.
