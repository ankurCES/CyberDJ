# Lessons from building CyberDJ

A review of the whole codebase after two builds landed in it: the **LLM song writer** (Qt + three.js + Walzer
engine) and the **studio auto DJ** (Python stdlib server + browser page, no Qt, no LLM). What follows is what the
code does, what is worth copying from it, and the traps it hit so nobody hits them again.

State at this review: **76 tests green** (46 for the LLM harness + 30 for the studio), no uncommitted drift.

---

## 1. The studio auto DJ — what it is

| Module | Role | Notable idea |
|---|---|---|
| `app/studio/listen.py` | song → everything the mashup needs, ≈1 s/song | 22.05 kHz mono; one small STFT for rhythm, one long STFT for harmony; flux **per band** (kick / snare / hat zones), log-compressed; tempo by autocorrelation with a log-normal walking-pace prior; DP beats + comb refinement; per-beat tuning-corrected chroma, sung activity, sung pitch per 16th, level; 16-step × 3-band groove profile; 8th swing, micro-timing; LHL syncopation |
| `app/studio/stems.py` | voice split + time warp | macOS `AUSoundIsolation` via a 38-line Swift CLI (`native/stems.swift`), compiled on first use into `<data>/bin/stems-<srchash>`; chunked parallel render with **latency compensation** (lead-in 88 200 frames − unit latency); fallback = centre-channel mask; drums/music via median filter (Fitzgerald 2010); phase-locked vocoder `warp()` (Laroche & Dolson 1999) following any beat map |
| `app/studio/groove.py` | the twist: beat, bass, chops | 8 drum styles as 4×16 strings; style picked by affinity (groove correlation − tempo miss + mood + taste), then **bred** for lock with the song, medium syncopation (Witek et al. 2014) and staying off the singer's attacks; bass follows kick + chords; chops re-pitch sung syllables to the chord |
| `app/studio/dj.py` | plan (ms) + render (per section) | see below |
| `app/studio/crate.py` | storage + taste + job queues | reads the older library **in place** (never deletes); separate net (3) and CPU (1) executors; RLock around state; taste as Beta-style counts per style |
| `app/studio/server.py` | localhost JSON API + page | 127.0.0.1 only, **Host check** (DNS rebinding), **`X-CyberDJ: 1` on every POST** (cross-site pages cannot send a custom header without a preflight we never answer), strict CSP, clip path regex + size caps, runtime cache wiped at start |
| `studio-web/` | the page | Web Audio graph shared by live playback **and** WAV bounce; beat/bass/chops synthesised in the page so edits are instant; only recordings rendered in Python, on demand near playback; `ascii.js` draws the song in flying glyphs with WebGL2 (2×4 light samples vs a 95-glyph ink table per cell in a fragment shader — 3 draw calls, no three.js) |

**Planning (`dj.plan`)** — every decision comes from a measurement, not a heuristic:

- **Pairing** (AutoMashUpper, Davies et al. 2014): a voice sits on another song's music by harmony (.40),
  tempo with half/double counted equal (.35), groove profile (.25). `best_shift()` searches ±4 semitones with a
  small-move penalty. The better singer-over-music pairing opens a two-song mashup.
- **Order**: shortest path over pair costs + distance from the mood's energy arc (6 restarts of a swap local
  search, admitted to be "fine to ~40 songs").
- **Tempo ride**: least squares in **log tempo** between each song's own, its neighbours' and the mood's line,
  clipped to ±0.32 octave ("voices stop sounding human" past ±25 %).
- **Phrases**: a `Picker` per song scores bar windows by how much the singer sings, loudness, a 4-bar hypermetre
  guess, a "don't cut through a sung line" penalty, and repetition avoidance; builds pick the drop **first** and
  choose the bar before it.
- **Transitions**: `blend` (with a bass swap) only when key ≥ 45 and tempo ≥ 40, otherwise `filter`, `echo` or
  `cut`; `build` before a drop; a blend keeps the outgoing music under the incoming one for up to 4 bars.
- **One clock**: `plan.grid` = seconds per beat for the whole set (steady inside a song, gliding while two songs
  share the floor). Nothing else keeps time — the page reads this array.
- The plan is a **pure JSON** with a content-hash id; rendering is a separate step (`render(plan, index, lane)` →
  clips of one section + 40 ms tail). Plans are cheap; audio is lazy — "render sections as playback nears them,
  never a whole set up front".

## 2. Lessons worth keeping

1. **Measure, then decide.** Every constant in `listen.py` traces to a measurement or a named paper: the flux lag
   (`.009 s`, measured on synthetic drums), LHL metrical weights, syncopation targets, the ±25 % tempo limit,
   the pairing weights. When a number is a guess, the code says so ("ponytail: swap search with restarts").
2. **Take the cheap path to the same answer.** 22.05 kHz mono + targeted STFTs → about a second per song,
   versus minutes for a full 48 kHz pipeline. Synthesis of what we invent (drums/bass/chops) happens in the
   browser where it is free; only recordings are rendered.
3. **One source of truth per concern.** `mix.grid` owns time; clips own samples; `track.json`
   (`cyberdj.groove/1`) owns every measurement, and its schema version is bumped when fields change. Live audio
   and the WAV bounce share one `Graph` class so they cannot drift.
4. **Boundaries are where correctness is won.** Localhost server: bind 127.0.0.1, check `Host`, require a custom
   header on POST, CSP, path regexes, size caps. Downloads never see cookies; the browser name is the only thing
   persisted. Voice split: versioned helper binary keyed by source hash, latency-compensated, with a portable
   fallback.
5. **Validate what the model actually produced, not what it said.** The LLM harness's lesson, applied twice:
   `check_slices()` refuses a remix that compiled but never plays its slice track; the listen-back key check is
   computed from the song's **chord symbols** because audio chroma under drums is noise. The studio analogue:
   tests assert planning **invariants** (1, 2, 3 and 7 songs × 4 moods all yield playable plans), not snapshots.
6. **Test the properties that matter, with ground truth you control.** Synthetic songs with known tempo, key,
   beats and a sung line; warp purity + beat landing; server refusals; crate clean-up; link/cookie rules. A test
   that can't fail without the feature is noise.
7. **Front-load the analysis; keep generation deterministic.** Plans carry a seed and a hash id; Walzer songs
   carry a `seed`. Same input → same output → diffs and A/B are meaningful.
8. **Document the outcome first.** README: five-line install, a "how it works" table with timings on an M4,
   privacy, contribute. The old app moved to `docs/llm-song-writer.md` rather than disappearing. Community files
   (Code of Conduct, Contributing, Security, issue templates) make the repo open-source complete, not just public.
9. **Reuse the earlier build where it is right.** The studio imports `_key` / `_chord_hints` from the LLM
   harness's analysis engine and reads its library in place — two products, one body of knowledge.
10. **Performance is a design property, not a tuning step.** See §4 — the LLM harness went from choppy to smooth
    only after the audio engine left the GUI thread and the state loop stopped hashing files.

## 3. Traps that were hit (and fixed) — keep these fixed

| Symptom | Root cause | Rule |
|---|---|---|
| Choppy audio | Walzer render + PCM convert + FFT on the Qt main thread in a 10 ms timer; sink buffer 0.25 s | Render on a dedicated thread into a 2 s PCM ring (0.5 s lead); GUI timer only copies bytes (≈0.2 ms/tick) |
| App slow after adding songs | `Library.list()` sha256-hashed **every audio file on every state push** (20 Hz) | Store the hash in `meta.json` at add time; cache library rows; never do file I/O in the state loop |
| Spectrum bars flat/jumpy | 2048-pt FFT has 23 Hz bins → nothing under ~110 Hz; dB mapping saturated | 8192-pt window, power bands, −5…+50 dB → 0..1, computed on the render thread |
| Quality tiers collapsed to "no bloom" | Adaptive logic keyed on **fps**, but rAF is OS-paced at 30 Hz in background windows | Adapt on measured cost (`renderMs`), not fps; pixel ratio 1; 60 fps cap; idle 30 fps |
| Remix silently had no source audio | LLM defined the slice track but omitted it from `song()`; bundled-only loader also dropped remote slices | `check_slices()` validator in the repair loop; local HTTP sample server with `fetch` enabled |
| Key check flapped on generated songs | Krumhansl–Schmuckler on a drum-heavy mix confuses relative keys | Key from **chord symbols** for generated songs (`app/musicbrain/chords.py`), chord-hint + bass evidence for listening |
| `Credits: numpy 2.6 + numba 0.63b1` → `np.row_stack` crash | Venv drifted past the pinned numpy | `numpy<2.3` pinned; libsndfile "System error" was a **moved fixture** — `Library.add` must copy unless told to move |
| PySide6 refuses to start: "could not load Qt platform plugin" | Inherited `QT_PLUGIN_PATH` from another Qt app | `make ui-llm` runs `env -u QT_PLUGIN_PATH -u QML2_IMPORT_PATH` |
| ES modules didn't load in WebEngine | `file://` blocks module imports; `qrc://` blocked from http | Serve `ui-web/` over `http://127.0.0.1:<port>`; vendor `qwebchannel.js` locally |
| yt-dlp produced an undecodable file | `-f bestaudio` gives webm/opus; name `*.audio` confused the decoder | `-x --audio-format wav` postprocessor; `python -m yt_dlp` fallback when the binary isn't on PATH |

## 4. Performance budget (keep it)

- Audio: engine render + spectrum FFT on the **render thread**; GUI drain 0.17 ms mean / 0.5 ms max; 0 underruns.
- State: ≤20 Hz playing/busy, 4 Hz idle, dirty flag; no disk I/O in `_build_state`.
- three.js: ~0.7 ms per frame measured on M4; scene at CSS resolution; 60 fps cap; adaptive tiers on `renderMs`.
- Studio: ~1 s analysis + ~6 s voice split per song; plan in ~0.1 s; <1 s mood → sound; ~1 ms per animation frame.

## 5. Open questions / next

- Studio on Linux: the voice split needs a non-macOS isolator (the centre-channel mask is the current fallback).
- `order()` admits swap search is fine to ~40 songs; 2-opt beyond.
- The LLM harness's learned-skills store and the studio's taste file are both preferences — a future unifier could
  share one taste model across both apps.
- Demucs-quality stems and multi-mood transitions remain the obvious next quality steps for the studio.
