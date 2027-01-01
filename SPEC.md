# CyberDJ — Technical Specification

**Version:** 0.1.0-draft · **Status:** planning · **Date:** 2026-12-31

> **Two apps.** `make ui` starts the **studio**, the on-device auto DJ specified in §16. Sections 1 to 15 describe the
> earlier LLM harness, now `make ui-llm`. Where they differ (time-stretching, non-goals, UI, storage), §16 governs the studio.

An LLM-driven **music harness**: a Qt desktop app (macOS + Linux) built on the
[Walzer](https://github.com/DominikScholz/walzer) engine that analyses real music on
device and — via a configurable LLM — creates new beats/songs, remixes, enhances or
re-imagines whatever you feed it: a YouTube link, a local file, a mood, or nothing at all.

---

## 1. Vision & Goals

### 1.1 One-paragraph vision

You paste a YouTube link (or drop a file), CyberDJ pulls the audio, analyses it **entirely
on device** (pure sound-wave analysis: tempo, beats, key, structure, energy, timbre), and
then you *ask* the built-in LLM-DJ for anything: *"remix this darker"*, *"add a background
beat under this"*, *"make it a 124 BPM house edit"*, *"give me something like this but
happier"*, *"surprise me"*. The LLM, armed with the analysis and a music-theory engine,
writes a **Walzer song**; CyberDJ compiles it, plays it through the native Walzer engine,
and shows every waveform, beat grid and track lane in an interactive Qt UI you can tweak
live — faders, intensity, mute/solo — while it plays. Everything musical it generates is
code you can read, edit and re-render.

### 1.2 Goals

| # | Goal |
|---|------|
| G1 | Cross-platform Qt UI (macOS, Linux) with waveform/track visualization in the spirit of the Walzer editor |
| G2 | Walzer as the sound engine: songs are Walzer JS, played natively via its Rust C ABI; no stock MIDI synth |
| G3 | On-device audio analysis of arbitrary tracks (no cloud DSP): tempo, beat/downbeat grid, key, chroma, energy curve, structure, timbre |
| G4 | YouTube-link ingest (user-responsibility, personal use) plus local file import |
| G5 | Configurable LLM (from `.env`; Anthropic-compatible endpoint first, OpenAI-compatible second) that drives all music creation/remix |
| G6 | Remix path that can *sample the analysed source*: slices of the real recording staged into the engine, re-arranged by the LLM |
| G7 | Harness modes: **mood** (valence/arousal → musical parameters), **liking** (profile of +/− tracks biases generation), **remix**, **random** |
| G8 | The agent loop is closed: generate → compile (repair with Walzer's line-numbered errors) → render → *listen back* (re-analyze its own output) → refine |
| G9 | A built-in **skills library** — researched music creation, remix, DJ and sound-engineering craft — injected into every generation brief (§8) |
| G10 | **Self-evolving**: the first analysis of any unseen style learns a new skill (novelty gate → provisional → reinforced → stable), and future briefs use it (§8.3) |

### 1.3 Non-goals (v1)

- No live microphone input, no MIDI input (Walzer doesn't do MIDI yet).
- No time-stretching/pitch-shifting of arbitrary audio (Walzer has none; remixes *re-compose* instead — see §94).
- No cloud music generation as a core path (ElevenLabs key is an optional extra, §105).
- No distribution of downloaded YouTube content; ingest is local, personal, user-initiated.
- No cloud/central skill sharing in v1 — learned skills stay in the local user store.

---

## 2. System Overview

```
                         ┌────────────────────────────────────────────────┐
                         │                 CyberDJ (Qt / PySide6)         │
                         │                                                │
  YouTube URL ──yt-dlp──▶│  Ingest ──▶ Analysis Pipeline (numpy/librosa)  │
  local file ───────────▶│                 │                              │
                         │                 ▼                              │
                         │        MusicBrain (deterministic theory)       │
                         │   key/Camelot · BPM fold · sections · Euclid   │
                         │                 │                              │
                         │                 ▼        TrackAnalysis JSON    │
                         │        LLM Orchestrator ◀── user request       │
                         │        (Anthropic-/OpenAI-compat, .env)        │
                         │           │  song.music.js                     │
                         │           ▼                                    │
                         │  Compile Bridge (Node sidecar, walzerjs)       │
                         │           │  Score v2 JSON   ▲ repair loop     │
                         │           ▼                  └─ line errors     │
                         │  Playback Engine ── ctypes ──▶ libmusic_engine │
                         │   (QAudioSink + render thread)   (Rust cdylib) │
                         │           │                                    │
                         │  UI: Deck · Track Lanes · Mixer · Spectrum     │
                         └────────────────────────────────────────────────┘
```

### 2.1 Core stack decision

| Layer | Choice | Why |
|---|---|---|
| UI / app shell | **Python 3.12 + PySide6 (Qt 6)** | Fastest path to a rich cross-platform Qt UI; Qt Multimedia gives audio output; Python owns the DSP ecosystem |
| DSP / analysis | **numpy, scipy, librosa, soundfile** | Beat tracking (DP), chroma/CQT, onset strength, segmentation — all on device |
| Audio engine | **Walzer native Rust crate as cdylib**, driven through `ctypes` | Sample-accurate, real-time-safe `music_render` pull API; identical output to Walzer's WASM editor |
| Song compiler | **Node 22 sidecar** (`walzerjs`) | Walzer's compiler is TypeScript; a tiny bundled CLI turns `song.music.js` → Score v2 JSON and streams compile errors back |
| Download/decode | **yt-dlp + ffmpeg** | De-facto standard; output decoded to float32 WAV before analysis |
| LLM | **Anthropic-compatible Messages API client** (MiniMax `Minimax-M3` via `MINIMAX_BASE_URL`), optional OpenAI-compatible adapter | `.env`-driven; base-URL sniffing picks the protocol |

### 2.2 Repository layout (target)

```
CyberDJ/
├── README.md            # what it is, install, quickstart
├── SPEC.md              # this file
├── AGENTS.md            # how coding agents must work in this repo
├── docs/
│   └── walzer-notes.md  # pinned digest of the Walzer APIs we rely on (version-locked)
├── engine-bridge/       # Node sidecar: package.json, compile.ts → Score v2 JSON
├── native/              # build script + ctypes binding for the Walzer cdylib
├── app/
│   ├── main.py
│   ├── ingest/          # yt-dlp wrapper, decoder, file import
│   ├── analysis/        # feature extractors, segmentation, TrackAnalysis schema
│   ├── musicbrain/      # Camelot, Euclid banks, groove profiles, remix grammar
│   ├── skills/          # builtin/ (researched md+yaml) · registry · learner · store
│   ├── llm/             # provider clients, prompt builder, repair/listen loops
│   ├── playback/        # ctypes engine wrapper, render thread, QAudioSink, transport
│   ├── ui/              # deck, lanes, mixer, spectrum, chat dock
│   └── profile/         # likes store, mood mapping
├── tests/
└── .env.example
```

---

## 3. Research Digest — the science this app stands on

This section is the distilled research base; every claim below is *used* somewhere in §5–§10.

### 3.1 Music theory fundamentals

- **Pitch organisation.** Western 12-TET: 12 pitch classes, octaves at double frequency;
  MIDI note 60 = C4 (middle C) — exactly Walzer's convention (`c4`), so the theory engine
  speaks MIDI natively.
- **Scales, modes, keys.** Major/minor + church modes are rotation-indexed interval
  patterns; key = tonic + mode. Mode sets the emotional baseline (major ≈ bright,
  aeolian/dorian ≈ dark/groovy, phrygian ≈ tense).
- **Functional harmony.** Chords carry tension roles — tonic (rest), subdominant/pre-dominant
  (motion), dominant (tension) — the engine that makes I–V–vi–IV loops work. Generation
  prompts bias progressions by requested mood (e.g. melancholic: vi–IV–I–V with 7ths; anthemic:
  I–V–vi–IV with sus2 colour).
- **Voice leading.** Minimal movement between chord tones. We don't implement it — **Walzer
  does**: `chord(...).voicing()` spreads chords under an `.anchor()` with `.mode("below")`,
  keeping voices near the previous chord. The LLM is told to always use it.
- **Modulation.** Direct (abrupt key change at a phrase boundary) and pivot-chord
  modulation are the two remix-friendly tricks; phrase boundaries come from §3.4, so the
  planner can place modulations on bar lines.

### 3.2 Rhythm science

- **Euclidean rhythms** (Toussaint 2004/2005): distributing *k* onsets as evenly as possible
  over *n* steps reproduces most traditional/trance/afrobeat bell patterns. **Walzer has
  this built in** (`"rim(5,16)"`, `(k,n,rot)` for rotation). The pattern bank in §7.3 is
  expressed in Euclid form wherever possible.
- **Backbeat & accent structure.** 4/4 kick-on-1, snare-on-2/4 is the perception anchor for
  most popular genres; house puts kick on every beat (four-on-the-floor 120–128 BPM),
  boom-bap sits at 85–95, DnB double-times 160–180. These priors live in the genre bank.
- **Groove & microtiming.** Groove = the *feel* of a propulsive, repeating pattern; systematic
  microtiming deviations (±5–20 ms) and swing ratios (delayed off-beats) create it. Walzer
  exposes `.swing(amount, slices)` and `.nudge(seconds)` — the groove profiles in §7.3 map
  genre → those two parameters, and the LLM is instructed to apply them.
- **Syncopation** (events on weak beats/off-beats) is the main "interest" dial for
  percussive parts; generation uses it as a named dial (low = martial, high = broken).

### 3.3 Audio analysis (MIR) — how we read a track

All on device, pure signal analysis:

| Feature | Method | Used for |
|---|---|---|
| Onset strength | Spectral-flux novelty envelope (librosa) | beat tracking, slicing points, LLM "where things happen" |
| Tempo / BPM | Autocorrelation of onset envelope + DP beat tracker (Ellis 2007); **octave-fold into 70–140** (halve/double until inside) | genre priors, remix target, pattern bank selection |
| Beat / downbeat grid | DP beat positions; downbeat inferred from kick-accent phase + bar-length consistency over ±2 s windows | beat grid UI overlay, phrase/section alignment, slice quantisation |
| Key & mode | **Krumhansl–Schmuckler** profile correlation over averaged **chroma-CQT** (major/minor templates; report confidence) | harmonic mixing, remix re-keying, prompt "source key" |
| Chroma | CQT chromagram, median-smoothed | key, chord-change detection, compatibility math |
| Energy curve | RMS in 0.5 s windows, LUFS-ish normalised | section map, intensity automation, mood matching |
| Structure | Novelty (Foote) over MFCC + chroma self-similarity → segment boundaries; each segment gets RMS/flux/centroid summary → labels {intro, A, build, drop, breakdown, outro} | "remix the drop", energy targets, arrangement map |
| Timbre | MFCC mean/var, spectral centroid/flatness, pulse clarity | genre/mood fingerprint, "like this" profile vectors |
| Stems (optional) | Demucs (flagged, heavy, downloaded separately) | clean remix material; v1 fallback = band-limited slicing |

### 3.4 DJ & remix science

- **Beatmatching** (tempo-matching two records so kicks align) and **phrasing** (mixing in
  8/16-bar multiples so sections line up) are the temporal laws. CyberDJ inherits them:
  everything is quantised to the beat grid; remix operations act on **phrase multiples**.
- **Harmonic mixing** (the Camelot system): every key gets a number 1A–12B; compatible =
  same key, ±1 neighbour, or relative major/minor (e.g. 8A ↔ 8B... i.e. Am ↔ C). The
  MusicBrain (§7.1) implements the full wheel and exposes `compatible(key)`; the LLM is
  given the source/target Camelot codes and the rule.
- **Energy management.** A DJ set is an energy curve; a remix is too. The section map
  (§3.3) becomes the **arrangement brief**: e.g. "drop must exceed source RMS by +2 dB",
  "breakdown = −6 dB, high-pass 300 Hz".
- **The remix grammar** (operations the LLM can request, all expressible in Walzer):
  1. **Re-drum** — keep nothing, rebuild drums at source tempo in the source key.
  2. **Layer** — add drums/bass/pads *under* the source playing as a staged sample.
  3. **Chop** — slice the source at onsets/phrase lines into samples, rearrange (the "mashup" move).
  4. **Re-harmonise** — same melody material, new progression (pivot modulation in).
  5. **Filter journey** — automation of `.lpf/.hpf` over the arrangement (build → open).
  6. **Duck/sidechain** — `.duck()` pumping under kick (the EDM signature).
  7. **Extend / radio-edit** — rearrange sections to a target length/energy shape.
  8. **Mood-shift** — re-key, change mode, swap the groove profile, shift BPM band.
- **Loudness.** Rendered output is normalised to ≈ −14 LUFS integrated for preview/export
  (streaming reference), with true-peak headroom −1 dBTP.

### 3.5 Psychology: mood, liking, surprise

- **Valence–arousal (Russell circumplex)** is the mood coordinate system: valence
  (negative↔positive) × arousal (calm↔energetic). §7.4 maps the plane to concrete musical
  parameters (BPM band, mode, harmonic tension budget, density, brightness).
- **Liking profile** = feature vectors (BPM, Camelot, centroid, pulse clarity, mood
  estimate, genre tags) of tracks you ⭐/👎; generation retrieves nearest neighbours and
  converts them into prompt constraints ("stay within +/− 8 BPM of likes' centroid").
- **Random mode** samples the prior space *smoothly* (genre bank, Euclid patterns, mode
  choice, energy arc archetypes) so "surprise me" is structured, not noise.
- **Rhythm perception** (Povel & Essens' internal-clock model): patterns are judged
  against an induced beat — why we always send the LLM an explicit BPM and grid instead of
  free notation.

### 3.6 AI-first music generation

- **Notation-as-code** lineage: TidalCycles' mini-notation (which Walzer credits) →
  Strudel → Walzer's JS. Code-as-score is ideal for LLMs: diffable, parameterised,
  and — Walzer's key feature — **errors come back with line numbers**
  (`Line 3: sound(...).revreb is not a function`), which turns generation into a
  mechanical repair loop instead of a guessing game.
- **Closed loop / "agent ears"**: after compiling, the app renders the result to WAV and
  *re-runs the analyser on it* (BPM hit? key hit? energy arc? drum density?), feeding a
  numeric comparison back to the LLM for a bounded second pass. The LLM never has to
  "imagine" whether its music is right — it measures.
- **Deterministic seeds**: Walzer's `seed` makes random notation (`?`, `|`) reproducible —
  every generated artifact is exactly replayable and A/B-testable.

---

## 4. Walzer Integration (the sound engine)

**Pinned version:** `walzerjs@0.2.x` / walzer repo `main` at integration date. The exact
C ABI and language surface we rely on is copied into `docs/walzer-notes.md` at that commit
(Walzer is 0.x and self-declared unstable — **the repo must never trust memory over the
vendored notes**; see AGENTS.md).

### 4.1 What Walzer gives us

1. **A song language** (JS module): `note()`, `sound()`, `degree()`, `chord()`, `stack()`,
   with `.fast/.slow/.struct/.arp/.swing/.during/.every/.off/.superimpose`, pitch via
   `.scale/.transpose/.voicing/.anchor/.inversion/.rootNotes`, sound via `.sound/.lpf/.hpf/.room/.duck/.gain/.pan`,
   arrangement via intensity groups (`0.5: { keys }`) and `.during`.
2. **Score v2 JSON** — the compiled, JS-free artifact the engine plays; our stored/cacheable format.
3. **A native Rust engine** with a C ABI (`music_engine.h`):

| Function | Our use |
|---|---|
| `music_new` / `music_destroy` | one engine handle per deck |
| `music_sample(id, sr, L, R, frames)` | **stage remix source audio** (slices of the analysed track) — this is the remix spine (§94) |
| `music_load(json, sr)` | load compiled Score v2 (samples must be staged or inline) |
| `music_render(frames≤4096)` | pull interleaved stereo f32 — the audio thread of the app (§9) |
| `music_intensity(v)` | bring intensity-grouped tracks in/out (arrangement automation, harness "energy" dial) |
| `music_track_trim(idx, v)` | **per-track fader**, live (glides ~20 ms) — the UI mixer |
| `music_load_live(src, json, sr)` | swap the song while playing, sharing samples (live edit!) |
| `music_seek/jump/cut/fade_voices` | transport: seek, phrase-jump, quantised restart |
| `music_position/frame/loop_seconds/looping/ended` | playhead sync, loop display |
| `music_finish_after(loops, tail)` | clean exports/ring-outs |
| `music_error_ptr/len` | load-time error text → surfaced to UI/LLM |

4. **Offline rendering** (`music-render` CLI or the same `music_render` API) → WAV for export
   and for the *listen-back* loop.

### 4.2 Compile bridge (Node sidecar)

`engine-bridge/` is a tiny npm project depending on `walzerjs`:

```
node compile.js song.music.js --out score.json
# stdout: score JSON path (or JSON on --stdout)
# stderr on failure: the exact Walzer error ("Line 4: ']' is missing.") + exit 1
```

- The sidecar **never** evaluates network code; songs run in a fresh Node process with a
  10 s timeout, `--no-experimental-fetch` where possible.
- Compile errors are structured (`{line, message}`) and appended to the LLM conversation
  verbatim — Walzer's designed repair affordance.
- External samples: the sidecar can be told `--samples-dir`; the score must only reference
  asset ids CyberDJ has staged, enforced by validator before `music_load`.

### 4.3 Sample staging (the remix path)

Analysis slices the source into WAV segments (§94). Each segment:
1. decoded to float32 stereo at the engine rate (48 kHz),
2. staged via `music_sample(id, ...)` **before** `music_load`,
3. referenced by the LLM's song code through Walzer's sample-asset mechanism (`samples()` sources),
with the manifest (ids, durations, time ranges, RMS, spectral character) included in the prompt.
Long recordings go through `music_sample` rather than inline JSON (64 MiB JSON cap).

---

## 5. Ingest

| Source | Path | Output |
|---|---|---|
| YouTube link | `yt-dlp -f bestaudio` → ffmpeg → 48 kHz float32 WAV | `audio.wav` + metadata (title, channel, duration) |
| Local file | ffmpeg/soundfile decode (mp3/flac/wav/aiff/m4a) | same |
| Mic/line (later) | Qt Multimedia capture | same |

Rules: download only on explicit user action; no rehosting; the user owns compliance with
the source site's ToS (surfaced once in first-run dialog).

---

## 6. Analysis Pipeline (on device)

**Input:** float32 stereo WAV (48 kHz). **Output:** `TrackAnalysis v1` JSON:

```jsonc
{
  "schema": "cyberdj.analysis/1",
  "duration_s": 213.4, "sample_rate": 48000,
  "tempo": { "bpm": 124.1, "folded_bpm": 124.1, "confidence": 0.91 },
  "beats":   { "times_s": [ /* … */ ], "downbeats_s": [ /* … */ ], "meter_guess": "4/4" },
  "key":     { "tonic": "A", "mode": "minor", "camelot": "8A", "confidence": 0.78,
               "chroma_mean": [ /* 12 */ ] },
  "energy":  { "rms_500ms": [ /* … */ ], "peak_db": -0.4, "lufs_est": -12.9 },
  "timbre":  { "mfcc_mean": [ /* 13 */ ], "spectral_centroid_hz": 2140, "flatness": 0.21,
               "pulse_clarity": 0.63 },
  "sections":[ { "start_s": 0, "end_s": 18.2, "label": "intro",  "rms_db": -18.1 },
               { "start_s": 18.2, "end_s": 50.0, "label": "build", "rms_db": -12.0 } ],
  "mood_estimate": { "valence": -0.2, "arousal": 0.7 },   // §7.4 heuristics
  "chord_hints": [ { "start_s": 18.2, "chord": "Am" } ]    // chroma-template, best-effort
}
```

Pipeline stages (all swappable behind interfaces, testable offline):
1. decode → mono/stereo floats, resample 48 kHz
2. onset envelope → tempo (octave-folded) → DP beats → downbeat phase
3. chroma-CQT → KS key → Camelot code
4. RMS/flux curves → Foote novelty → segmentation → section labels
5. timbre stats + mood heuristic (valence from major/mode+chroma colour+centroid; arousal from tempo+energy+pulse clarity)
6. slice manifest for remix staging (§94)

Performance target: ≤ 60 s for a 4-minute track on M-series/AVX2 laptop, single pass.

---

## 7. MusicBrain (deterministic theory engine)

Pure-python module, fully unit-tested, **no LLM inside**. It converts `TrackAnalysis` +
request into the *constrained brief* the LLM must obey.

### 7.1 Harmonic compatibility
- Full Camelot wheel; `compatible(a, b)` → {same, ±1, relative, energy-jump(±2 allowed flagged)}.
- For remix: if LLM wants a different key, it must be Camelot-compatible with source or
  the brief requires `.transpose` of staged samples notes... (samples transpose = whole
  asset transpose; allowed ±2 semitones only, else re-chop).

### 7.2 Tempo & metre
- BPM band normalisation (70–140), metre = 4/4 default (7/8 flag passes through),
  phrase grid = 8-bar multiples anchored at downbeats.

### 7.3 Pattern & genre bank (YAML data, versioned)
- genres → bpm bands, Euclid drum cores (`bd(4,16)`, `snare(2,16,rot)`, `rim(5,16)`…),
  swing/nudge ranges, typical progressions (functional-harmony tagged), timbre palette
  (Walzer sound names), energy-arc archetypes (DJ intro→peak→outro shapes).

### 7.4 Mood → parameters (valence/arousal → brief)

| Mood quadrant | BPM band | Mode bias | Harmony budget | Density | Brightness |
|---|---|---|---|---|---|
| high-val high-arous (euphoric) | 122–132 | major | I/V/IV, sus colour | high, 4-floor | high (lpf open, hats bright) |
| high-val low-arous (content)   | 90–110 | major/ionian | I–vi–IV–V | medium | medium |
| low-val high-arous (angry/dark)| 128–160 | phrygian/minor | i–♭II, tritone colour | high, broken | medium, saturated |
| low-val low-arous (melancholic)| 70–95  | aeolian/dorian | vi–IV–I–V, 7ths/9ths | low–medium | low (lpf ~2–6 kHz) |

### 7.5 Remix grammar → brief compiler
Each §3.4 operation becomes a structured brief: which source slices exist, allowed
operations, energy targets per section (from §6 section map), harmonic constraints (§7.1),
and the arrangement skeleton (bars, intensity groupings). The brief is JSON; the LLM's job
is *only* to turn brief → Walzer JS. The brief also draws on the skills registry: top-k
matching skills' knowledge and params are embedded (§8.3 step 6).

---

## 8. Skills System — the self-evolving skill library

CyberDJ carries an explicit, inspectable **skill library**: researched skills for music
creation, remixing and sound engineering, plus **learned skills** that the harness writes
itself whenever it meets a style it has not seen before. A skill is data + prose: a
numeric **fingerprint** used by code and a **knowledge** text used by the LLM prompt.

### 8.1 Skill anatomy

One file per skill (builtin: `app/skills/builtin/`; learned: `<appdata>/skills/learned/<id>.yaml`):

| Field | Used by | Meaning |
|---|---|---|
| `id, name, kind` | registry | kind ∈ {theory, creation, remix, engineering, dj, genre, learned_style} |
| `knowledge` | LLM prompt | short, concrete craft text (rules, recipes, pitfalls) |
| `fingerprint` | matcher / learner | per-dimension centroid + tolerance (builtin genres: researched values; learned: observed stats) |
| `params` | brief compiler | bpm band, mode bias, euclid cores, swing range, progression tags, timbre palette, energy-arc archetype |
| `evidence` | audit / UI | source hashes, observation count, timestamps, confidence 0–1, status `provisional → reinforced → stable` |

### 8.2 Builtin skills (researched, versioned, shipped with the app)

- **creation** — melody & hook writing, tension/release, 8/16-bar arrangement archetypes,
  functional progressions per mood, swing/groove application, seed discipline.
- **remix** — chop-and-rearrange, layering under a source, re-harmonisation, filter
  journeys, sidechain ducking, edit/length surgery, key/tempo strategies, mashup rules.
- **engineering** — gain staging, EQ (carve, don't boost), compression & transients,
  reverb/delay as depth not mud, mono bass, LUFS targets (−14 streaming, −1 dBTP), reference A/B.
- **dj** — beatmatch logic, phrase-aligned transitions, harmonic mixing (Camelot), energy
  curve management, cueing and drops.
- **genre/style** (fingerprint + bank each): house, techno, hip-hop/boom-bap, trap,
  drum & bass, dubstep, pop, R&B, lo-fi, ambient, disco, funk, reggae/dancehall, afrobeat,
  jazz, cinematic, rock, synthwave — bpm band, Euclidean rhythm cores, mode/key bias,
  timbre centroid/flatness/pulse-clarity ranges, energy-arc archetype.

### 8.3 The self-evolving learner (novelty detection on first analysis)

Runs as the **last step of every first analysis** (pipeline §6):

1. **Fingerprint** the track: `[folded_bpm, mode_index, chroma(12), pulse_clarity,
   centroid, flatness, onset_density, swing_estimate, energy_arc(8), structure_stats] → vector`.
2. **Match** against the whole registry (builtin genre fingerprints ∪ learned skills):
   distance = weighted, normalised per-dimension distance using each skill's tolerances.
3. **Novelty gate**: nearest distance > `τ_novel` ⇒ the harness has not seen this style ⇒
   **learn**: synthesise a candidate `learned_style` skill (status `provisional`,
   auto-name like "learned 2026-12-31 · 124 BPM · Am · 4-floor"), store the stats,
   auto-write craft notes, link the nearest builtin as **parent**. Validate it (beat/key
   confidence thresholds, min duration, not a duplicate) → persist to the learned store
   → emit event (`skill.learned`): UI toast + chat log.
4. **Reinforce**: if nearest ≤ `τ_match` against a **learned** skill → running-mean update
   of its fingerprint, `observations += 1`, confidence up; ≥ 5 observations → `stable`.
   Match against a *builtin* skill → no new skill (the style is known).
5. **Merge/refine**: two learned skills whose centroids converge (< `τ_merge`) merge;
   co-selection with a builtin parent is recorded as a weight. The library *evolves*.
6. **Use**: the brief builder injects top-k matching skills (learned first when relevant)
   into the LLM prompt and lets their `params` override genre-bank defaults; the LLM is
   told which skills were applied — so future work in that style carries what was learned
   at first encounter.

Boundaries: learning is **local only** (user data dir), inspectable/editable, freezeable
(`skills.frozen`) or resettable; a learned skill is data + prompt text and can never
execute code — numeric/whitelisted fields only.

### 8.4 Lifecycle in the loop

```
analysis ─▶ fingerprint ─▶ match registry ─┬─ known (builtin)          → use builtin
        (first time per hash)              ├─ close to learned skill  → reinforce + use
                                           └─ novel                    → learn → use
brief ← registry (builtin ∪ learned) ← skills (knowledge + params)
LLM song → compile → render → listen-back → verdict → optional skill quality signal
```

### 8.5 UI

A **Skills** tab: builtin + learned skills, status chip, observation count, nearest parent,
and a "what was learned" card after each novel first analysis

---
## 9. Playback Engine & UI

### 9.1 Audio threading (the tricky part, get it right)

- **Render thread** (Python `threading`, prio-raised): owns the engine handle; loop:
  `music_render(min(4096, needed))` → memcpy into a lock-free-ish ring buffer (≥ 500 ms),
  chunked ≤ 4096 frames; GIL released during ctypes call + memcpy (`ctypes` calls release GIL).
- **Output**: `QAudioSink` (push mode, 48 kHz stereo f32) drains the ring buffer on its own
  thread; underrun → zero-fill + warning state; engine position read via `music_position`
  (seconds) for the playhead, drift-corrected against `QElapsedTimer`.
- **Control path** (UI thread): all engine setters (`intensity`, `track_trim`, `seek`, `jump`,
  `load_live`) marshalled as commands onto the render thread — Walzer requires all access to
  a handle to be serialised, never locked inside a callback. We honour that literally.
- **Offline render**: same engine, same code path, `music_finish_after` → WAV export.

### 9.2 UI (PySide6, Widgets + QPainter; QML not needed)

```
┌────────────────────────────────────────────────────────────────────────┐
│ Toolbar: [source] [mode: mood|likes|remix|random] [BPM/key targets]    │
├───────────────────────────────────────────────┬────────────────────────┤
│  DECK  (source waveform, beat grid,           │  DJ CHAT (LLM dock)    │
│  section map, playhead, loop region)          │  request → status →    │
│  + drag-drop file / paste URL                 │  compile/log lines     │
├───────────────────────────────────────────────┴────────────────────────┤
│  TRACK LANES (per score track): waveform strip · trim fader · M/S      │
│  (music_track_trim live; peaks from offline render bins)               │
├────────────────────────────────────────────────────────────────────────┤
│  MIXER: intensity slider · master gain · spectrum analyser · transport │
│  ⏮ ⏯ ⏭  · seek bar · loop toggle · EXPORT WAV                          │
└────────────────────────────────────────────────────────────────────────┘
```

- **Waveform strip**: per-file min/max peak bins (2,048/lane, precomputed like Walzer's
  editor); beat ticks + section shading overlays; click-to-seek; phrase-snapped loop brace.

> **Implementation note (v0.3):** the UI ships as a **three.js frontend** (`ui-web/`) rendered by
> `QWebEngineView` and bridged over `QWebChannel` — dark glass HUD over a bloom-lit WebGL scene:
> fresnel core + wireframe shell, 288-instance radial spectrum halo, source/song waveform rings
> built from the analysis peaks, 7,000-point spectrum-reactive particle field (custom GLSL),
> volumetric light shafts (additive noise-streaked cones), starfield, floor rings, UnrealBloom +
> ACES. Python pushes a ~20 Hz state JSON (`spectrum`, `peaks`, `position`, analysis, tracks,
> mood, profile, busy); the HUD sends `cmd(action, payload)` actions. The original Qt-widget
> layout above remains as the fallback window (`CYBERDJ_CLASSIC_UI=1`).
- **Live spectrum**: 60 fps numpy FFT of the last rendered ring-buffer block → 48 log-band
  bars (QPainter), plus RMS meter (LUFS-ish ballistics).
- **Chat dock** doubles as the *console of record*: every LLM turn, compile error, repair
  and listen-back verdict is logged as a visible, copyable step.
- Keyboard: Space play/pause, L loop, ←/→ 4-bar jump (quantised via `music_jump`).

### 9.3 Harness modes

| Mode | Brief source |
|---|---|
| **mood** | mood picker (2-D pad + text) → §7.4 table |
| **likes** | profile vectors of ⭐ tracks → constraints + genre priors |
| **remix** | source analysis + §7.5 grammar brief |
| **mix** | selected library songs → `prepare_mix_sources` (per-source bed/alt segments on each source's downbeat grid, Camelot + `.speed()` beatmatch ratios) → one continuous arrangement with phrase-locked DJ transitions; `duration_s` → bars |
| **random** | smooth prior sampling over the bank (seeded) |

### 9.4 Remix slicing (concretely)

1. choose slice points: downbeat grid ∩ strong onsets; slice = 1/2/4 bars (LLM picks from manifest).
2. slice WAVs: `slices/slice_017.wav` (48 kHz f32), manifest: `{id, t0, t1, bars, rms_db, centroid, chroma_peak}`.
3. stage all slices via `music_sample` before `music_load`.
4. LLM writes the score referencing slice ids (time-stretched: **never** — re-arranged, re-pitched ±2 st, filtered, ducked).
5. validation: every asset id in score ∈ manifest, else compile-reject with a precise message (cheaper than an engine error).

---

## 10. LLM Layer

### 10.1 Providers (from `.env`, never committed)

| Vars | Meaning |
|---|---|
| `MINIMAX_API_KEY`, `MINIMAX_BASE_URL`, `MINIMAX_MODEL` | primary; `MINIMAX_BASE_URL=https://api.minimax.io/anthropic/v1` → Anthropic Messages protocol (`/messages`, `x-api-key`) |
| `ELEVEN_LABS_API_KEY` | optional extra (cloud voice/music) — explicitly off by default |

Adapter rule: if base URL ends `/anthropic` (or `ANTHROPIC_COMPAT=1`) use Messages API;
if it ends `/v1` + `OPENAI_COMPAT=1` use chat-completions. One interface, two transports.
All calls: timeout 120 s, 2 retries, streaming **off** (we need whole files), temperature
0.7 creation / 0.2 repair passes.

### 10.2 Prompt contract

**System** (condensed, version-locked): "You are a DJ/producer writing Walzer songs.
Here is the Walzer API digest for version X (verbatim, from vendored notes). Rules:
only documented functions; always `.voicing()` on chords; always set `seed`; use provided
sample ids verbatim; output only the song module in a ```js block." (digest auto-injected
from `docs/walzer-notes.md` so it can never drift from the pinned version)

**User turn**: request + `TrackAnalysis` JSON + MusicBrain brief JSON + slice manifest +
profile/mode constraints.

**Output format**: fenced ```js song + one ```json sidecar `{title, bpm, key, mode,
tracks[], uses_samples[], rationale}` (validated; a missing/invalid sidecar = one retry).

### 10.3 The loops (bounded, logged)

1. **Compile loop** (≤ 3): compile → on error append `{line, message}` → retry.
2. **Listen loop** (≤ 2): offline render 1 loop + tail → run analyser → compare vs brief
   (BPM ±3 %, key/Camelot via the song's chord symbols — audio chroma is too noisy under drums —,
   LUFS, loop duration) → numeric verdicts back to LLM → revised song (goes through compile loop again).
3. **Accept gate**: validator (asset ids, sidecar consistency, silence detection on render)
   → success/fail banner in chat dock; failures keep the best-scoring attempt.

### 10.4 Guardrails
- Prompt-injection surface is small (analysis JSON is machine-made); still: brief fields
  are whitelisted, song code runs only in the compile sandbox (§4.2), never in-app.
- Token budget: analysis JSON trimmed (drop raw arrays > 1k points, send decimations).
- Cost meter in the chat dock (tokens per request, running total).

### 10.5 Optional ElevenLabs extra
Behind `ENABLE_ELEVENLABS=1`: text-to-speech "MC" mode and (when available) cloud music
generation as an *additional source track* staged like a slice. Default off; never required.

---

## 11. Data model & storage

SQLite (`~/Library/Application Support/CyberDJ` / `~/.local/share/CyberDJ`):

- `projects(id, name, created, source_ref, analysis_json, score_json, song_js, brief_json)`
- `tracks_cache(source_hash → analysis)` — never re-analyse the same audio
- `profile(event: track_hash, features_json, rating ∈ {−1,0,1}, ts)`
- `settings(key, value)` — engine sample rate, UI state, LLM params, `skills.frozen`
- Skills: builtin skills ship in-repo (`app/skills/builtin/`); **learned skills** live in
  `<appdata>/skills/learned/*.yaml` (one file per skill, §8.1) plus a `skill_events`
  audit log (`learned/reinforced/merged`, source hash, timestamp)

Generated artifacts live per-project in the app-data dir; `.env` stays in the workspace
(never in app data, never committed).

---

## 12. Roadmap (each phase ships something usable)

| Phase | Deliverable | Acceptance |
|---|---|---|
| **M0** repo+docs | this spec, AGENTS.md, CI skeleton | docs reviewed, repo public |
| **M1** engine bridge | build Walzer cdylib (mac+linux), ctypes wrapper, Node compile sidecar | render a demo score to WAV headless on both OSes |
| **M2** playback shell | PySide6 window, ring-buffer playback, waveform of a WAV, transport | 5 min glitch-free playback of a demo score |
| **M3** analysis | full pipeline + TrackAnalysis + caches; local-file UI | analysis JSON for 3 diverse tracks, beat/key spot-checked |
| **M4** LLM creation | provider client, prompts, loops, chat dock | "make a 100 BPM dorian groove" produces compiling, verified song from scratch |
| **M5** skills | builtin skills library (theory/creation/remix/engineering/dj/genre) + **self-evolving learner** (§8) | novel synthetic style → learned skill file created; repeat → reinforced; known → nothing |
| **M6** YouTube + remix | ingest, slicing, sample staging, lanes/mixer | remix a real YouTube track with ≥1 staged slice audible |
| **M7** harness polish | mood pad, likes profile, random mode, export | all four modes produce valid songs; profile influences output |

**Status (2026-12-31):** M0–M7 implemented and verified on macOS. Live with MiniMax-M3:
create (one-shot, all listen-back checks pass), remix (YouTube ingest → slices → staged slices
audibly replayed → verdict pass), YouTube ingest, learner lifecycle on real + generated audio
(a generated remix produced a new *learned style* skill). 38 tests green. Additions beyond
the original plan: `check_slices()` validator in the repair loop (a remix must actually play
its slices), chord-symbol key check for listen-back (`app/musicbrain/chords.py`). Later additions: song **library**
with per-hash analysis cache, **MIX mode** (multi-track overlay via `prepare_mix_sources` +
`.speed()` beatmatching + DJ-transition brief; `duration_s` → bars), three.js UI, bass-reactive
volumetric pulses; 35 builtin skills incl. `dj.multi_track_mix` and `remix.overlay_beats`.

---

## 13. Risks & mitigations

| Risk | Impact | Mitigation |
|---|---|---|
| Walzer 0.x API drift | broken bridge | version pin + vendored `docs/walzer-notes.md` + CI smoke test that compiles a canary song |
| Native macOS engine untested upstream | silent wrong audio | M1 includes an A/B: native vs `npm run render` WAV byte-compare (small tolerance) |
| Python real-time audio jitter | dropouts | big ring buffer (≥500 ms), GIL-releasing ctypes, offline-render fallback toggle |
| Python 3.14 wheel gaps (librosa/PySide6) | setup pain | pin 3.12 venv (uv/conda) in AGENTS.md + CI |
| yt-dlp breakage / ToS | ingest fails | pluggable ingest; local file import always available; user-responsibility notice |
| LLM writes invalid/ugly music | weak product | bounded repair loops + listen-back gate + brief constraints (LLM never free-styles structure) |
| Big ML stems (demucs) too heavy | slow remixes | optional download, band-limited slicing fallback |
| Secret leakage | security | `.env` git-ignored, no keys in logs, redaction in chat dock |
| Bad learning (noise becomes a "skill") | polluted library | validation gates, provisional status, promote at ≥5 observations, merge rule, user reset/freeze (§8.3) |

---

## 14. Testing strategy

- **Unit**: MusicBrain (Camelot math, BPM fold, Euclid bank), analyser on synthetic WAVs
  (generated with known BPM/key — the tests *synthesise ground truth*), brief compilers.
- **Golden audio**: canary scores → WAV hashes (windowed) per platform; catches engine/ABI drift.
- **Loop tests**: fake LLM (scripted outputs incl. broken ones) drives compile/listen loops.
- **UI**: Qt test runner for transport/mixer wiring; visual smoke (offscreen platform) in CI.
- **Skills**: synthetic novel-style WAV triggers `learned` skill; a second similar track reinforces it; known/dup tracks create nothing; merge rule; learned skill changes the brief; freeze/reset.
- **End-to-end** (nightly, local file): import → analyse → scripted-LLM remix → render → analyse output vs brief.

---

## 15. Licensing

- Walzer: MIT ✓. Our code: MIT. PySide6: LGPL-3 — keep it a *dynamically linked, pip-installed*
  dependency (no static linking, no copy-paste of its source) ✓. yt-dlp: Unlicense ✓.
- YouTube content: ingested locally for personal use only; the app never uploads or
  redistributes; first-run notice states this.

---

## 16. Studio: the on-device auto DJ

**Goal.** Any number of the listener's own songs plus a mood become one continuous, danceable set, with no cloud and no
waiting. Python standard-library server, browser page, no Qt, no LLM, no Walzer.

### 16.1 Flow

```
playlist link / signed-in browser / files ─▶ crate ─▶ listen ─▶ split voice ─▶ ready
mood + picks (or none) ─▶ plan (JSON) ─▶ page plays: recordings rendered per section + beat, bass, chops synthesised live
```

### 16.2 Listening (`cyberdj.groove/1`)

Band-wise spectral flux onsets → autocorrelation tempo → dynamic-programming beats → comb refinement → downbeat phase.
Per beat: tuning-corrected chroma, sung activity, sung pitch per 16th, level. Per song: key, a 16-step × 3-band groove
profile, micro-timing, 8th swing, Longuet-Higgins & Lee syncopation. Voice split: macOS `AUSoundIsolation`, music = mix − voice;
elsewhere a centre-channel mask.

### 16.3 Planning

- **Pairing**: a voice sits on another song's music by harmony (.40), tempo with half/double time (.35) and groove profile (.25), after AutoMashUpper.
- **Order**: shortest path over pair costs plus distance from the mood's energy arc.
- **Tempo**: least squares in log tempo between each song's own, its neighbours' and the mood's line, limited to ±.32 octave (about 25 %). Two-song sets share one tempo; longer sets glide while two songs share the floor.
- **Key**: each song shifts up to 4 semitones towards the voice before it.
- **Phrases**: 4-bar grid, hooks (loud and sung) for drops, no cuts through a sung line, no repeats while others are left.
- **Transitions**: blend with a bass swap when harmony and tempo allow, otherwise filter, echo-out or cut.
- Instrumental songs never get a voice part.

### 16.4 Twist

Eight drum styles. One is chosen by likeness to the song's groove, tempo range, mood, taste and not repeating the last; then bred
for lock with the original, medium syncopation (Witek et al. 2014) and staying off the singer's attacks. Bass follows kick and
chords; chops re-pitch sung syllables to the chord.

### 16.5 Storage and privacy

`<data>/crate/<id>/` (audio, voice, music, `track.json`), `taste.json`, `studio.json` (browser name only), `mixes/` (cache, cleared at
start, last three sets kept). Songs in the older library are read in place and never deleted. Cookies are used to list playlists only.
The server binds to 127.0.0.1, checks `Host`, requires `X-CyberDJ` on POST and sends a strict content security policy.

### 16.6 Checks

`tests/test_studio.py`: ground-truth tempo, beats, key and voice; warp timing and purity; planner invariants for 1, 2, 3 and 7 songs in
every mood; link and cookie rules; crate clean-up; server refusals and clips.
