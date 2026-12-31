# Walzer API notes — version-pinned digest

**Pinned source:** github.com/DominikScholz/walzer @ `main`, walzerjs **0.2.0**
(digest generated 2026-12-31 from `docs/API.md`, `native/README.md`, `native/music_engine.h`).
Walzer is 0.x and self-declared unstable — **regenerate this file when the pin moves**;
never trust memory over these notes. Originals live in `third_party/walzer/docs/`.

## Language surface we rely on (from docs/API.md)

- Parts: `note("c3 e3 [g3 c4]")` · `sound("bd ~ sd")` · `degree("0 2 4")` (with `.scale("C4:minor")`)
  · `chord("<Dm7 G7>")` (with `.voicing()`) · `stack(a, b)`.
- Notation: steps `a b c`, rest `~`, group `[a b]`, per-bar `<a b>`, alt `[a|b]`, hold `_`,
  repeat `a*2`, stretch `a/2`, length `a@3`, dup `a!3`, drop `a?` / `a?.2`, range `0..3`,
  Euclid `a(3,8)` (+rotation `a(3,8,2)`), carry `[a b c]%8`, variant `name:2`.
- Time/rhythm: `.fast .slow .late .early .nudge(s) .swing(amount, slices) .during("0-8")`
  · `.struct .arp .mask .ply .rev .prob .every(n, fn) .off(n, fn) .superimpose(fn)`.
- Pitch: `.add .transpose .scale .note .voicing("full") .anchor .mode("below") .inversion .rootNotes(n)`.
- Song: `export default song({ title, bpm, bars, seed, loop }, { kick, bass, 0.5: { keys } })`
  — numeric keys are **intensity groups** (engine brings them in as intensity rises).
- Errors arrive as `Line N: …` strings — the LLM repair loop consumes them verbatim.

## C ABI (music_engine.h) — the calls CyberDJ makes

| Call | Notes |
|---|---|
| `music_new` / `music_destroy` | one handle per deck; serialise all access |
| `music_sample(h, id, id_len, sr, L, R, frames)` | stage a recording (f32 −1..1, `right` NULL for mono); **long samples go here**, not in JSON (64 MiB cap) |
| `music_load(h, json, len, sr)` | prepare off the audio thread; every asset must be staged or inline |
| `music_render(h, frames)` | **0..4096 frames**; returns engine-owned interleaved stereo f32 — copy before next call |
| `music_intensity(h, v)` | 0..1, brings intensity groups in/out |
| `music_track_trim(h, idx, v)` | Score-v2 per-track fader 0..4 (score order), glides ~20 ms |
| `music_load_live(h, src, json, len, sr)` | replace score live, sharing unstaged samples/rooms |
| `music_seek / music_jump / music_cut(h, frame, …)` / `music_fade_voices(h)` | transport (frames as doubles) |
| `music_position(h)` / `music_frame(h)` | seconds into loop / frames on engine timeline |
| `music_loop_seconds / music_looping / music_loop_count / music_ended / music_version / music_active_voices` | state queries |
| `music_finish_after(h, loops, tail)` | clean ring-out for exports |
| `music_error_ptr / music_error_len` | load error text |

Threading contract (verbatim intent): all access to a handle must be serialised; enqueue
controls from the app thread, consume on the audio thread between `music_render` calls;
**never lock in the callback**. `process/render` allocates nothing after load.

## Compile pipeline

Songs = JS modules; compile via `engine-bridge` sidecar (Node ≥ 22, dep `walzerjs@0.2`):
`node compile.js song.music.js --out score.json` → **Score v2 JSON** (JS-free, portable).
Offline reference render: `npm run render -- song.music.js --wasm` (in the walzer checkout).
Native lib build: `cargo build --release -p walzer` → `libmusic_engine.{dylib,so}`
(macOS upstream validation is still pending — golden-WAV A/B test required, SPEC §12).
