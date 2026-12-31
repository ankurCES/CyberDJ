# CyberDJ 🎧

**An LLM-driven music harness.** Paste a YouTube link or drop a file — CyberDJ analyses
the music **entirely on your device** (beats, key, structure, energy, timbre) and then a
built-in LLM-DJ creates whatever you ask for: a brand-new beat, a remix of what you
played, a background groove under it, a mood-shifted re-imagining — or just *surprise me*.

Under the hood every piece of music is a [**Walzer**](https://github.com/DominikScholz/walzer)
song — a few lines of readable code — rendered by Walzer's native Rust engine, and shown
in a Qt UI with waveforms, beat grids, section maps and live track faders, in the spirit
of the Walzer editor.

> Status: **planning / M0** — specification phase. See [SPEC.md](SPEC.md) for the full
> architecture and [roadmap](SPEC.md#11-roadmap-each-phase-ships-something-usable).

## What it will do

- 🔗 **Feed it a YouTube link** (or any local audio) — it downloads, decodes and analyses
  the real sound waves on device: tempo, beat/downbeat grid, key (Camelot), energy curve,
  song structure, timbre.
- 🧠 **Ask the DJ** — an LLM you configure in `.env` (MiniMax-M3 by default) receives the
  analysis plus a deterministic music-theory brief (harmonic compatibility, Euclidean
  rhythm banks, groove profiles, mood→parameter mapping) and writes the music.
- 🔁 **Real remixes** — the analysed track is sliced on phrase boundaries and staged into
  the engine as samples, so remixes can literally replay the original recording — chopped,
  re-arranged, filtered, sidechained.
- 🎛️ **Interactive Qt UI** — deck waveform with beat grid and section map, per-track lanes
  with live faders (Walzer `music_track_trim`), intensity automation, live spectrum
  analyser, phrase-quantised transport.
- ✍️ **Music you can read** — every result is a Walzer song module you can edit and
  re-render; the LLM's compile errors and "listen-back" self-checks are fully logged.
- 📚 **Skills library** — researched music-creation, remixing, DJ and sound-engineering
  skills (plus ~18 genre fingerprints) are built in and injected into every brief.
- 🧬 **Self-evolving** — the first analysis of a style it has never seen **learns a new
  skill** (novelty gate → provisional → reinforced → stable) and future briefs use it;
  learned skills live locally and are inspectable.

## Architecture in one line

```
YouTube/file → on-device DSP analysis → music-theory brief → LLM writes Walzer song
→ Node sidecar compiles → Walzer Rust engine plays → Qt UI visualises & mixes
```

Details: [SPEC.md](SPEC.md) · agent rules: [AGENTS.md](AGENTS.md).

## Platforms

macOS (Apple Silicon) and Linux (x86_64/aarch64). Windows: unplanned for v1.

## Prerequisites (when the code lands)

- Python 3.12, Node.js ≥ 22, Rust (stable), ffmpeg; `yt-dlp` for YouTube ingest.
- A `.env` in the workspace with your LLM config (see `.env.example`):
  MiniMax (Anthropic-compatible endpoint) is the default provider; any
  Anthropic- or OpenAI-compatible endpoint works.

## License

MIT — see [LICENSE](LICENSE). Walzer is MIT. Third-party notices will be maintained as
code lands. Downloaded/streamed media remains the property of its rights holders; ingest
is for personal, local use at your own responsibility.

