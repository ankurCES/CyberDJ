# CyberDJ 🎧

**An LLM-driven music harness.** Paste a YouTube link or drop a file — CyberDJ analyses the
music **entirely on your device** (beats, key, structure, energy, timbre) and then a
built-in LLM-DJ creates whatever you ask for: a brand-new beat, a remix of what you
played, a background groove under it, a mood-shifted re-imagining — or just *surprise me*.

Every piece of music is a [**Walzer**](https://github.com/DominikScholz/walzer) song — a
few lines of readable code — rendered by Walzer's native Rust engine, in a PySide6 (Qt 6)
desktop UI with waveform decks, beat grids, section maps, live track faders, a spectrum
analyser and a "DJ chat".

![CyberDJ three.js UI — live run: YouTube-derived source analysis + compiled remix song playing](docs/images/ui-screenshot.png)

## What works today

| Capability | State |
|---|---|
| On-device analysis (BPM, DP beat/downbeat grid, key + Camelot, sections, energy, timbre, chord hints, mood) | ✅ `app/analysis` — verified against synthetic ground-truth tracks |
| **Skills library** — 35 researched skills (creation, remix, sound engineering, DJ craft incl. multi-track mixing, theory, 18 genres) | ✅ `app/skills/builtin/*.yaml` |
| **Self-evolving learner** — first analysis of an unseen style learns a new skill; repeats reinforce it; close skills merge | ✅ `app/skills/learner.py` (learned → reinforced → stable, audit log, freeze/reset) |
| LLM song writer (Anthropic-compatible endpoint from `.env`; MiniMax-M3 by default; OpenAI-compatible fallback) | ✅ `app/llm` — live-verified |
| Generate → compile → **repair with Walzer's line-numbered errors** → render → **listen back** (re-analyse own audio vs brief) | ✅ `app/llm/agent.py` |
| Walzer native engine via ctypes (`music_render`, `music_track_trim`, `music_intensity`, `music_sample`, seek/jump) | ✅ `app/playback` + `engine-bridge/` (Node sidecar) |
| Remix of the analysed source: slice on downbeats → stage as samples → LLM re-arranges them | ✅ `app/analysis/slicing.py` (`samples(..., "cyberdj://samples")`) |
| **Song library** — YouTube links become named, analysed library entries (BPM, Camelot, duration) with multi-select | ✅ `app/library.py` (per-content-hash analysis cache) |
| **MIX mode (DJ overlay)** — select songs + duration + mood → one continuous mix: all sources staged as beatmatched segments (`.speed()` pitch-ride), phrase-locked transitions (bass swap / EQ swap / filter sweep / reverb-delay wash), ducked drum bed, energy arc, `duration_s` → bars | ✅ `prepare_mix_sources` + brief `mix` mode — live-verified (2-track 45 s mix, all listen-back checks PASS) |
| **three.js 3D UI** (QWebEngineView + QWebChannel): bloom-lit scene — glowing core, radial spectrum halo, source/song waveform rings, 7k spectrum-reactive particles, volumetric light shafts, ACES tone mapping — inside a dark glass HUD (source card, mood pad, track faders, transport, DJ chat, skills modal, toasts) | ✅ `ui-web/` + `app/ui/web_window.py` (classic Qt window kept as fallback: `CYBERDJ_CLASSIC_UI=1`) |
| YouTube ingest (yt-dlp + ffmpeg) and local file import | ✅ `app/ingest` — live-verified (fetch → analyse → learner → remix) |
| Mood pad (valence×arousal), 👍/👎 taste profile driving **likes** mode, **random** mode, slice-usage validator in the repair loop | ✅ `app/ui`, `app/profile`, `app/llm/agent.py` |
| Reference CLI tools | `make demo`, `make analyze FILE=…`, `make generate MODE=… TEXT=…` |

## Quickstart (macOS / Linux)

```sh
# 1) Python 3.12 env
uv venv --python 3.12 .venv
uv pip install --python .venv/bin/python PySide6 "numpy<2.3" scipy librosa soundfile httpx python-dotenv pyyaml pytest yt-dlp

# 2) Walzer engine + compiler (Rust cdylib + Node parser)
git clone https://github.com/DominikScholz/walzer third_party/walzer
cd third_party/walzer && npm ci && cargo build --release -p walzer && cd ../..
(cd engine-bridge && npm install)

# 3) LLM config
cp .env.example .env    # fill MINIMAX_API_KEY (or any Anthropic/OpenAI-compatible endpoint)

# 4) run
make ui         # the app (unsets foreign QT_PLUGIN_PATH — see below)
make test       # 44 tests: theory, analysis, skills, bridge/engine, agent loops, remix, profile, classic UI + WebEngine bridge tests
```

> **Qt env gotcha:** if another Qt app on the machine exports `QT_PLUGIN_PATH` (e.g. an IDE
> shell), PySide6 picks up the wrong Qt plugins. `make ui` runs with
> `env -u QT_PLUGIN_PATH -u QML2_IMPORT_PATH`; do the same manually if you launch
> `python -m app.ui.app` yourself.

**Try it headless without any network:**

```sh
make demo                                        # compile + render the built-in demo song
make analyze FILE=some.wav                       # TrackAnalysis + self-evolving learner
.venv/bin/python -m app.tools.generate --fake --out /tmp/out   # scripted LLM; full agent loop
```

### Live-verified runs (MiniMax-M3 over the Anthropic-compatible endpoint)

- **Create** — *"make a moody 118 bpm A minor techno groove, 8 bars"* → one shot, compile+render,
  all four listen-back checks PASS (117.2 BPM, A minor 8A, −14.7 LUFS, 17.8 s).
- **Remix from YouTube** — real video → yt-dlp WAV → on-device analysis → 4 downbeat slices →
  LLM wrote "Golden Hour Layback House": source slices as bed/hook/chop/reversed pointer
  (15 slice assets staged into the engine) + original house beat, first attempt hit two
  compile errors (`Track "pad" appears more than once in song()`) which the repair loop fixed.
- **Self-evolution** — the learner fired on a generated output and wrote
  *"Learned style · 120 BPM · A minor · near Jazz"* into the user skill store.

## The UI

The default window is a **three.js** scene (`ui-web/`, three.js 0.188 vendored locally — no CDN)
rendered by a **QWebEngineView** and driven over **QWebChannel**:

- **Scene** — displaced fresnel core + wireframe shell, 288-instance radial spectrum halo
  (bass → magenta, mids → violet/cyan, highs → lime), source & generated-loop **waveform rings**
  from the analysed peaks, a 7,000-point **particle projection** of the spectrum (custom GLSL,
  additive), **bass-reactive volumetric lighting pulses** — a fast/slow bass-onset (kick)
  detector fires: an expanding rim-lit light shell, a hot flare of the volumetric light shafts
  (additive noise-streaked cones), the core halo glow, halo-bar flare, bloom kick and a camera
  thump — plus starfield, floor rings, **UnrealBloom** post-processing + ACES tone mapping.
- **Spectrum feed** — an 8192-sample power spectrum (≈0.17 s window; 2048 leaves the sub-100 Hz
  bands between bins) mapped from −5…+50 dB to 0..1 at chunk rate, so kicks visibly jump.
- **HUD** (HTML/CSS glassmorphism) — source analysis card (BPM/key/Camelot/LUFS/sections/mood
  badges), mood pad (valence×arousal canvas), song track faders → `music_track_trim`,
  transport + intensity/volume → `music_intensity`, DJ chat, skills modal (learned skills
  highlighted), toasts for "new style learned" / "song ready".
- **Bridge** — Python pushes a ~20 Hz state JSON (spectrum, peaks, position, analysis, tracks,
  mood, profile, busy) via `bridge.state`; the HUD sends actions via `bridge.cmd(action, payload)`
  (`play`, `seek`, `trim`, `intensity`, `generate`, `mood`, `rate`, `fetch`, `open`, `export`, `hello`…).
- **Performance**: audio renders on its own thread into a PCM ring (GUI thread only copies bytes
  — ~0.2 ms/tick, 0 underruns in tests); the HUD state is throttled (20 Hz playing / 4 Hz idle);
  the scene runs at CSS resolution with a 60 fps cap and adaptive quality tiers keyed on the
  measured frame cost (~0.7 ms/frame on an M4).
- `ui-web/` is served to the WebEngine from a localhost `UiServer` (file:// blocks ES modules).
  **Demo mode**: open the page without Qt (or `python tools/web_shot.py out.png`) to preview the
  visuals with synthetic data. `CYBERDJ_CLASSIC_UI=1` forces the original Qt-widget window.

## How it works

```
YouTube / file ─▶ ingest (yt-dlp, ffmpeg)
      ─▶ on-device analysis (librosa/numpy): BPM · beats · key/Camelot · sections · energy · timbre · chords · mood
      ─▶ skills registry: 33 builtin + learned skills; fingerprint match → known | reinforce | LEARN new skill
      ─▶ brief builder (music theory + matched skills + slice manifest + constraints)
      ─▶ LLM (Anthropic-compatible, .env) → Walzer song JS + sidecar
      ─▶ compile sidecar (walzerjs, Node) ── errors: "Line N: …" ──▶ repair loop (≤3)
      ─▶ Walzer native engine (Rust cdylib, ctypes): stage samples → load Score v2 → render
      ─▶ listen-back: re-analyse own render vs targets (BPM, key by chord symbols, loudness, duration) → revise (≤2)
      ─▶ three.js UI (WebEngine + QWebChannel): bloom scene · spectrum halo · waveform rings · particles · light shafts · glass HUD
```

### The self-evolving skills loop

- **First analysis of any content hash** runs the learner (`app/skills/learner.py`):
  fingerprint → nearest-skill distance over the registry →
  `≤ TAU_MATCH` known/reinforce · `> TAU_NOVEL` **learn** (new `learned_style` skill YAML in
  `<appdata>/skills/learned/`, status `provisional` → `reinforced` → `stable` at 5 observations,
  parent = nearest builtin) · converging learned skills merge.
- Learned skills live locally (`~/Library/Application Support/CyberDJ/skills` or
  `~/.local/share/CyberDJ/skills`), are data + prompt text (never code), and every moment is
  logged to `events.jsonl`. The brief builder injects the top matching skills — learned ones
  first when relevant — into the LLM prompt and lets their params shape the brief.
- The learner also runs on **generated output** (`learn_from_output`), so the library grows
  from what the harness makes as well as from what it analyses.

Full architecture and research base: [SPEC.md](SPEC.md). Agent rules: [AGENTS.md](AGENTS.md).
Pinned Walzer API digest: [docs/walzer-notes.md](docs/walzer-notes.md) · LLM cheat-sheet: [docs/walzer-prompt.md](docs/walzer-prompt.md).

## Platforms

macOS (Apple Silicon) and Linux. Windows: unplanned for v1.

## License

MIT — see [LICENSE](LICENSE). Walzer is MIT. Downloaded/streamed media remains the property
of its rights holders; ingest is local, personal, user-initiated (you are responsible for
compliance with the source site's terms).
