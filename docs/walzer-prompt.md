# Walzer song cheat-sheet (for the LLM) — pinned to walzerjs 0.2.x

A Walzer song is a **JavaScript ES module**. You write only the song module. It is compiled
by the Walzer compiler; mistakes come back as `Line N: …` errors — fix exactly those lines.

## Skeleton

```js
import { chord, degree, note, song, sound, stack, samples, rand, curve } from "walzerjs";
// import only names the song uses; ALL importable names: chord, degree, note, song, sound, stack, samples, euclid, seq, cat, weight, rest, sine, saw, tri, square, rand, perlin, curve

const kick  = sound("bd*4").gain(0.9);
const hats  = sound("~ hh ~ hh*2").gain(0.25).swing(0.2, 4);
const bass  = chord("<Am F C G>").rootNotes(2).struct("x ~ x [~ x]").sound("bass").gain(0.22).duck(0.4);
const keys  = chord("<Am F C G>").voicing().sound("keys").gain(0.05).room(0.3).during("8-16");
const lead  = degree("0 2 4 7 4 2 4 2").scale("A4:minor").sound("lead").gain(0.1);

export default song(
  { title: "My song", bpm: 124, bars: 8, seed: 7 },
  { kick, hats, bass, 0.5: { keys }, 0.75: { lead } },
);
```

- `song({ title, bpm (20–999), bars (1–1024), seed, loop, each, master }, tracks)` — exported as default.
- `tracks`: `{ name: part, 0.5: { keys, lead } }` — a number (0..1) groups tracks that join when the
  engine's **intensity** reaches it; groups are how you write arrangement layers.
- Every part is one **constant per track**; methods return new parts (immutable). Comment each part.
- A loop is `bars` bars of 4 beats (4/4); it repeats seamlessly. Arrange inside the loop.
- `master: { gain, limiter: "soft", ceiling: -1 }` optionally tunes the output stage.

## Parts (start a part from notation)

| Function | Meaning |
|---|---|
| `note("c3 e3 [g3 c4]")` | pitches by name (`c4` = middle C = MIDI 60; `f#2`, `eb3`) or MIDI number |
| `sound("bd ~ sd ~")` | sounds by name (drums, percussion, one-shots) |
| `degree("0 2 4 7")` | scale degrees; add `.scale("C4:minor")` (root + octave : scale name; default C4:major) |
| `chord("<Am F C G>")` | chord symbols (`C`, `Am`, `Fmaj7`, `G7`, `Dm7`, `Csus4`, `Ebmaj7`), root position |
| `stack(a, b)` | several parts as one track |

A note without `.sound()` plays a triangle wave. Settings are read when each note starts.

## Notation inside strings (one round per bar, repeats every bar; wrap whole thing in "[]" if unsure)

| Syntax | Meaning |
|---|---|
| `a b c` | steps share the bar evenly |
| `~` or `-` or `.` | rest |
| `[a b]` | group taking one step |
| `<a b>` | one item per bar, in turn (`chord("<Am F>")`) |
| `[a, b]` | at the same time |
| `[a\|b]` | random pick each bar (fixed by seed) |
| `a _ _` | `_` holds the step before |
| `a*2`, `a/2` | twice inside its step / stretched over two rounds |
| `a@3` | three times as long as neighbours |
| `a!3` | same step three times |
| `a?`, `a?.2` | dropped at random (50% / 20%) |
| `0..3` | the steps 0 1 2 3 |
| `a(3,8)` | Euclidean: 3 hits evenly over 8 steps; `a(3,8,2)` rotates 2 steps |
| `[a b c]%8` | 8 steps a bar taken from the group awake across bars |
| `name:2` | variant 2 of a multi-file sound (`bd:2`) |

## Methods (chain on a part)

- **Time:** `.fast(n)` `.slow(n)` `.late(bars)` `.early(bars)` `.nudge(seconds)` `.swing(amount0–1, slices=4)` `.during("0-8 16-24")` (bars, end excluded)
- **Rhythm:** `.struct("x ~ x x")` `.arp("0 2 1")` `.mask("1 0 1 1")` `.ply(n)` `.rev()` `.prob(0–1)` `.every(bars, part => …)` `.off(bars, part => …)` `.superimpose(part => …)`
- **Pitch:** `.add(n)` `.transpose(semitones)` `.scale("C4:minor")` `.note("d2")` (set pitch of a `sound()` part) `.voicing("full")` (voice chords near an anchor — always use on `chord()`) `.anchor("c5")` `.mode("below")` `.inversion(n)` `.rootNotes(2)` (bass note of each chord)
- **Dynamics:** `.accent("1 .6 .8 .6")` `.humanize(0.1)` `.duck(amount)` (dip under kick — by default when kick `bd` plays), `.duck(amount, release, "kick")`
- **Sound:** `.sound("bd")` `.gain(level)` `.velocity` `.pan(0..1, 0.5 centre)` `.gate(factor)` `.adsr(a,d,s,r)` `.release(s)` `.hold(s)`
- **Filters:** `.lpf(hz)`, `.hpf(hz)`, `.bpf(hz)` — also take values that change: `.lpf("400 8000")` or `.lpf(curve([300, 2400]).slow(4))`
- **Space:** `.room(send)` (reverb send 0..1, share the default bus), `.roomsize(size)` (1–8), `.delay(send, time, feedback)`
- **Shape:** `.distort(amount)`, `.crush(bits)`, `.chorus(mix)`, `.tremolo(hz, depth)`
- **Samples:** `.begin(0..1)` `.end(0..1)` (play a slice of the sample), `.loop(1)`, `.speed(ratio)`

Values that change: any setting accepts a number, a notation string (`.gain("0.9 0.5")` read per
bar), or a signal (`sine`, `saw`, `tri`, `square`, `rand`, `perlin` — chain `.range(a,b)`, `.slow(n)`,
`.fast(n)`; `curve([a, b]).slow(4)` interpolates a list over bars). Signals must be imported
(`import { rand } from "walzerjs"`) and move between 0 and 1 unless `.range(a, b)` says otherwise.

## Bundled sound names (offline, safe to use)

- **Drums (drum kit):** `bd, sd, hh, oh, cp, rim, cr, rd, lt, mt, ht, cb, sh, tb, misc, pulseKick` (`bd:2` variants exist)
- **Drums (recordings):** `kick, kick808, kickSoft, snare, snareSoft, snareElectronic, hat, openhat, crash, tom, snap, swoosh`
- **Synth presets:** `keys, bell, bass, sub, lead, pluck, pad, kickSynth, snareSynth, hatSynth, clap`
- **Synth waves:** `sine, triangle, sawtooth, square, pulse, supersaw, white, pink, brown`
- **Acoustic / orchestral (VCSL):** `grand` (`piano`), `tubularBells, timpani, timpaniRoll, gong, cymbalSwell, bassDrum, vibraphone, harp, marimba, kalimba_tanzania`
- **Voices / pads / brass:** `voxAh, voxOh, voxEh, voxOo, warmPad, brassChord, brassLead`
- **Extras:** `kalimba, glass, shaker, rimclick`
- Unknown names warn. Do NOT use `gm_*`, VCSL names, Dirt-Samples or `samples("github:…")`.

## Remix slices (when the brief provides staged samples)

The brief's `assets` list names slice ids (e.g. `slice_003`). Use them exactly:

```js
import { samples, song, sound } from "walzerjs";
samples({ slice_003: "slice_003.wav", slice_007: "slice_007.wav" }, "cyberdj://samples");

const src   = sound("slice_003").gain(0.6);                 // plays the staged recording
const chops = sound("slice_007 ~ slice_007 ~").gain(0.5).rev(); // arrange slices like a sampler
```

- `samples({ name: "file.wav" }, "cyberdj://samples")` MUST appear once at the top (after the import line) before using slice ids, and `samples` must be in the import list.
- Use only ids listed in the brief's `assets`. Never invent ids. A slice is a whole recording:
  trigger it with `sound("<id>")` (no `.note()`).
- Everything else (drums, bass, chords) uses the bundled sounds above.

## Multi-song DJ mix (mix mode brief)

When the brief is a MIX of staged song segments (ids like `mix01_bed`, `mix02_alt`):

```js
import { samples, song, sound, stack } from "walzerjs";
samples({ mix01_bed: "mix01_bed.wav", mix02_bed: "mix02_bed.wav" }, "cyberdj://samples");

const segA = sound("mix01_bed").speed(0.968).gain(0.62).during("0-16");        // beatmatched, 8-bar phrase x2
const segB = sound("mix02_bed").speed(0.968).gain("<0 0.2 0.6 0.62>").hpf(curve([11000, 300]).slow(4)).during("16-32");
const bed = stack(sound("bd*4").gain(0.78), sound("hh(8,16)").gain(0.15).swing(0.15, 4)).duck(0.35).during("0-32");
const pads = chord("<Am F C G>").voicing().sound("pad").gain(0.04).room(0.3).during("8-32");

export default song({ title: "DJ mix", bpm: 120, bars: 32, seed: 4 }, { segA, segB, bed, 0.5: { pads } });
```

- `.speed(ratio)` = the DJ pitch-ride: mix BPM ÷ segment BPM (±4% invisible, ≤8% ok).
- Transitions on the bar line only: bass swap (outgoing keeps kick+bass one extra bar), EQ swap
  (outgoing `.lpf` closes while incoming `.hpf` opens), filter sweep, or a reverb/delay wash
  (raise `.room`/`.delay` 1–2 bars, then cut; the tail rings into the next segment).
- One drum bed drives the mix, ducked under the focused segment (`.duck`, or thin to
  hats/percussion when the segment has its own strong drums). Use the brief's `duration_s` → bars.

## Good habits

- Always `.voicing()` on chord parts; bass = `chord(...).rootNotes(2)`.
- Use a small number of tracks (4–8) with clear jobs: drums (kick/hats/snare), bass, chords/pad, lead/hook.
- Use `.duck()` on bass/pads under the kick; `.room()` for depth; `.lpf/.hpf` to carve space.
- Energy: intensity groups + `.during()` windows + filter automation + layer count.
- Put `seed` in `song()` (deterministic). No `Math.random()`, no `Date.now()`.
- Then output: one ```js fenced block with the complete module, then one ```json fenced block:
  `{ "title": str, "bpm": number, "key": "A minor", "camelot": "8A", "tracks": [names], "uses_samples": [ids], "rationale": str }`.

## One more example (8-bar loop with arrangement)

```js
import { chord, note, song, sound } from "walzerjs";

const prog = "<Am7 Fmaj7 Cmaj7 G7>";
const kick = sound("bd*4").gain(0.85);
const hats = sound("hh(8,16)").gain(0.2).during("4-16");
const clap = sound("~ cp ~ cp").gain(0.35);
const bass = chord(prog).rootNotes(2).struct("x ~ x x ~ x ~ x").sound("bass").gain(0.22).duck(0.4);
const pad  = chord(prog).voicing().sound("pad").gain(0.045).room(0.35).lpf(curve([600, 3000]).slow(8));
const hook = note("e4 ~ a4 c5 b4 ~ a4 ~ e4 g4 ~ a4 ~ c5 b4").sound("lead").gain(0.09).room(0.25);

export default song({ title: "Demo loop", bpm: 118, bars: 8, seed: 3 },
  { kick, clap, bass, 0.35: { hats }, 0.6: { pad }, 0.8: { hook } });
```
