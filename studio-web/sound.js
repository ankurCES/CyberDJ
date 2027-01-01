// The sound: plays a planned set live, and bounces the same graph to a WAV. Web Audio only.
//
// Graph wires one set into an AudioContext (live or offline): section clips from the server plus the beat, bass and chops
// that are made here. Player keeps time: a short look-ahead loop, so every edit is heard on the next step.

export const LANES = ['voice', 'music', 'drums', 'beat', 'bass', 'chops'];
const STEMS = ['voice', 'music', 'drums'];
const hz = (m) => 440 * 2 ** ((m - 69) / 12);

/** Drum one-shots, synthesised once per style. */
function kit(ctx, style) {
  const sr = ctx.sampleRate, make = (sec, f) => { const b = ctx.createBuffer(1, sec * sr, sr), d = b.getChannelData(0); let st = {}; for (let i = 0; i < d.length; i++) d[i] = f(i / sr, st) * Math.min(1, (d.length - i) / 200); return b; };
  const noise = () => Math.random() * 2 - 1, hp = (st, x, k, n = 'h') => { const y = x - (st[n] || 0); st[n] = (st[n] || 0) + y * k; return y; };
  const tone = (st, f, n = 'p') => Math.sin((st[n] = (st[n] || 0) + 6.2832 * f / sr));
  const dhol = style === 'Bhangra', trap = style === 'Trap', soft = style === 'Boom bap' || style === 'Funk';
  return {
    kick: dhol ? make(.5, (t, s) => tone(s, 62 + 46 * Math.exp(-t * 16)) * Math.exp(-t * 9) + .35 * tone(s, 168, 'q') * Math.exp(-t * 26) + .25 * noise() * Math.exp(-t * 260))
      : make(trap ? .75 : .42, (t, s) => Math.tanh(1.6 * tone(s, (trap ? 42 : 47) + (soft ? 70 : 130) * Math.exp(-t * 34))) * Math.exp(-t * (trap ? 4.2 : soft ? 11 : 8.5)) + .3 * noise() * Math.exp(-t * 420)),
    snare: make(.28, (t, s) => { const clap = soft || style === 'Dembow' ? Math.exp(-t * 20) : (t < .03 ? Math.abs(Math.sin(t * 314)) : 1) * Math.exp(-t * 17); return .75 * hp(s, noise(), soft ? .18 : .32) * clap + (soft ? .55 : .25) * tone(s, 185 + 60 * Math.exp(-t * 60)) * Math.exp(-t * 26); }),
    hat: make(.07, (t, s) => .6 * hp(s, hp(s, noise(), .7), .7, 'g') * Math.exp(-t * (soft ? 75 : 60))),
    open: make(.28, (t, s) => .5 * hp(s, hp(s, noise(), .7), .7, 'g') * Math.exp(-t * 13)),
    perc: dhol ? make(.12, (t, s) => .7 * tone(s, 430 + 260 * Math.exp(-t * 90)) * Math.exp(-t * 42) + .3 * hp(s, noise(), .5) * Math.exp(-t * 120))
      : make(.16, (t, s) => .6 * tone(s, 340 + 90 * Math.exp(-t * 50)) * Math.exp(-t * 30) + .15 * noise() * Math.exp(-t * 200)),
    crash: make(1.6, (t, s) => .35 * hp(s, noise(), .45) * Math.exp(-t * 2.6)),
    riser: make(1, () => noise()),
  };
}

export class Graph {
  constructor(ctx, mix, set) {
    this.ctx = ctx; this.mix = mix; this.set = set; this.kits = {}; this.live = []; this.onhit = () => {};
    const g = (v, to) => { const n = ctx.createGain(); n.gain.value = v; if (to) n.connect(to); return n; }, comp = (o, to) => { const c = ctx.createDynamicsCompressor(); for (const k in o) c[k].value = o[k]; c.connect(to); return c; };
    this.out = g(.88, ctx.destination);       // headroom: the limiter lets the odd transient through
    const limit = comp({ threshold: -2, ratio: 20, knee: 0, attack: .001, release: .08 }, this.out);
    this.master = g(.9, comp({ threshold: -13, ratio: 2.5, knee: 8, attack: .012, release: .16 }, limit));
    this.duck = g(1, this.master); this.echo = ctx.createDelay(2); const back = g(.42), tone = ctx.createBiquadFilter(); tone.type = 'bandpass'; tone.frequency.value = 1500; tone.Q.value = .5;
    this.echo.connect(tone); tone.connect(back); back.connect(this.echo); tone.connect(g(.8, this.master));
    this.echo.delayTime.value = .75 * 60 / mix.sections[0].bpm[0];
    this.throw = g(0, this.echo); this.chopEcho = g(.28, this.echo);
    this.bus = {}; for (const l of LANES) this.bus[l] = g(set.level[l], l === 'music' || l === 'drums' || l === 'bass' ? this.duck : this.master);
    this.bus.voice.connect(this.throw); this.bus.chops.connect(this.chopEcho);
  }
  kit(style) { return (this.kits[style] ||= kit(this.ctx, style)); }
  time(step) { const g = this.mix.grid, b = Math.min(g.length - 2, step >> 2), f = step / 4 - b; return g[b] + (g[b + 1] - g[b]) * f; }
  isOn(i, lane) { return this.mix.sections[i].on.includes(lane); }
  /** Start section i's recordings at context time `at`, `skip` seconds in. */
  section(i, clips, at, skip = 0) {
    const { ctx, mix } = this, sec = mix.sections[i], t0 = mix.grid[sec.beat], len = mix.grid[sec.beat + sec.bars * 4] - t0, when = Math.max(at, ctx.currentTime), next = mix.sections[i + 1];
    const auto = (p, pts) => { // automation given as [seconds into the section, value]; joins half-way when skipping in
      const val = (x) => { let k = 0; while (k < pts.length - 1 && pts[k + 1][0] <= x) k++; const [a, v] = pts[k], b = pts[k + 1]; return !b || x <= a ? v : v * (b[1] / v) ** ((x - a) / (b[0] - a)); };
      p.setValueAtTime(val(skip), when); for (const [x, v] of pts) if (x > skip) p.exponentialRampToValueAtTime(v, when + x - skip);
    };
    for (const lane of sec.out ? [...STEMS, 'out'] : STEMS) {
      const buf = clips[lane]; if (!buf || skip >= buf.duration) continue; const src = ctx.createBufferSource(); src.buffer = buf; const cell = ctx.createGain(), home = lane === 'out' ? 'music' : lane; let head = cell;
      cell.gain.value = this.isOn(i, home) ? 1 : 0;
      if (lane !== 'voice') {
        const hi = ctx.createBiquadFilter(), lo = ctx.createBiquadFilter(); hi.type = 'highpass'; hi.frequency.value = 20; lo.type = 'lowpass'; lo.frequency.value = 19000; hi.connect(lo); lo.connect(cell); head = hi;
        if (lane === 'out') { const d = buf.duration, v = ctx.createGain(); auto(hi.frequency, [[0, 20], [d * .5, 30], [d * .56, 320], [d, 900]]); auto(v.gain, [[0, 1], [d * .55, .9], [d, .001]]); src.connect(v); v.connect(hi); head = null; }   // bass swap half-way
        else if (sec.move === 'blend' && sec.out) { const d = len * sec.out.bars / sec.bars; auto(hi.frequency, [[0, 260], [d * .5, 240], [d * .56, 20]]); }
        else if (sec.move === 'filter') { if (sec.name === 'Outro') auto(lo.frequency, [[0, 19000], [len, 420]]); else if (sec.name === 'Break') auto(hi.frequency, [[0, 260], [len * .75, 200], [len, 30]]); else auto(lo.frequency, [[0, 420], [len * .45, 19000]]); }
        else if (sec.name === 'Intro') auto(lo.frequency, [[0, 700], [len, 19000]]);
        else if (sec.move === 'build') auto(hi.frequency, [[0, 20], [len * .3, 60], [len, 520]]);
      }
      if (head) src.connect(head); cell.connect(this.bus[home]); src.start(when, skip); this.live.push({ i, lane: home, src, cell }); src.onended = () => { this.live = this.live.filter((x) => x.src !== src); };
    }
    // the singer echoes into the next song instead of stopping dead
    if (next && (next.move === 'echo' || next.move === 'build' || next.voice.song !== sec.voice.song)) { const b = len / sec.bars / 4, x = when + len - b - skip; if (x > ctx.currentTime) { this.throw.gain.setTargetAtTime(.55, x, .03); this.throw.gain.setTargetAtTime(this.set.echo, x + b, .05); } }
    if (!skip) this.throw.gain.setTargetAtTime(this.set.echo, when, .05);
    if (sec.name === 'Build' && len - skip > 1) { const s = ctx.createBufferSource(), f = ctx.createBiquadFilter(), v = ctx.createGain(); s.buffer = this.kit('House').riser; s.loop = true; f.type = 'bandpass'; f.Q.value = 1.2; auto(f.frequency, [[0, 300], [len, 7000]]); auto(v.gain, [[0, .004], [len * .96, .16], [len, .001]]); s.connect(f); f.connect(v); v.connect(this.master); s.start(when); s.stop(when + len - skip); this.live.push({ i, lane: 'fx', src: s, cell: v }); }
  }
  shot(buf, at, vel, bus, { rate = 1, offset = 0, dur, env } = {}) { const s = this.ctx.createBufferSource(), v = this.ctx.createGain(); s.buffer = buf; s.playbackRate.value = rate; if (env) { v.gain.setValueAtTime(0, at); v.gain.linearRampToValueAtTime(vel, at + .006); v.gain.setTargetAtTime(0, at + Math.max(.02, env - .05), .02); } else v.gain.value = vel; s.connect(v); v.connect(bus); s.start(at, offset, dur); }
  /** Everything CyberDJ itself plays on one 16th. `at` is the context time of the straight grid position. */
  step(n, i, clips, at) {
    const { mix, set, ctx } = this, sec = mix.sections[i], rel = n - sec.beat * 4, s16 = rel % 16, bar = rel >> 4, beat = mix.beats[sec.beat_of], kit = this.kit(beat.style), len = this.time(n + 1) - this.time(n);
    const feel = set.swing / 50, t = Math.max(ctx.currentTime, at + beat.late[s16] * feel * len), last = bar === sec.bars - 1, rows = last && sec.bars >= 4 ? beat.fill : beat;
    if (rel === 0 && /Drop|Finale/.test(sec.name) && this.isOn(i, 'beat')) this.shot(kit.crash, at, .5, this.bus.beat);
    if (this.isOn(i, 'beat')) {
      const light = sec.name === 'Intro' ? .0 : 1; for (const r of ['kick', 'snare', 'hat', 'perc']) { let v = rows[r][s16]; if (r === 'kick') v *= light; if (!v) continue; v *= .94 + Math.random() * .12; const off8 = r === 'hat' && s16 % 4 === 2 && (beat.style === 'House' || beat.style === 'Disco');
        this.shot(off8 ? kit.open : kit[r], t, v * { kick: 1, snare: .72, hat: .34, perc: .4 }[r], this.bus.beat); this.onhit(t, r, v);
        if (r === 'kick' && v > .4) { const d = this.duck.gain; d.setTargetAtTime(1 - set.pump / 100 * .8, t, .004); d.setTargetAtTime(1, t + .05, .075); } }
    } else if (sec.name === 'Build' && rel % (bar < 2 ? 4 : bar < 3 ? 2 : 1) === 0) { const v = .18 + .5 * rel / (sec.bars * 16); if (rel < sec.bars * 16 - 2) { this.shot(kit.snare, at, v * .7, this.bus.beat); this.onhit(at, 'snare', v); } }
    if (this.isOn(i, 'bass')) for (const b of beat.bass) if (b.step === s16) {
      const root = sec.roots[Math.min(sec.roots.length - 1, bar * 2 + (s16 >> 3))], m = 28 + ((root + 8) % 12) + b.up, d = b.len * len * .92, v = ctx.createGain(), f = ctx.createBiquadFilter(); f.type = 'lowpass'; f.Q.value = 3; f.frequency.setValueAtTime(900, t); f.frequency.setTargetAtTime(190, t + .01, .09);
      for (const [type, k, mul] of [['sine', .85, 1], ['sawtooth', .28, 1], ['triangle', .22, 2]]) { const o = ctx.createOscillator(), a = ctx.createGain(); o.type = type; o.frequency.value = hz(m) * mul; a.gain.value = k; o.connect(a); a.connect(f); o.start(t); o.stop(t + d + .12); }
      f.connect(v); v.gain.setValueAtTime(0, t); v.gain.linearRampToValueAtTime(.5, t + .008); v.gain.setTargetAtTime(0, t + d, .03); v.connect(this.bus.bass); this.onhit(t, 'bass', .8, m + 12);
    }
    if (this.isOn(i, 'chops') && clips?.voice) for (const c of sec.chops) if (c.step === rel) { const from = this.time(sec.beat * 4 + c.cut) - mix.grid[sec.beat]; this.shot(clips.voice, t, .85, this.bus.chops, { rate: 2 ** (c.move / 12), offset: from, dur: len * 2.4, env: len * 1.7 }); this.onhit(t, 'chop', .9, 72 + (s16 % 7)); }
  }
  refresh(now = this.ctx.currentTime) { for (const x of this.live) if (x.lane !== 'fx') x.cell.gain.setTargetAtTime(this.isOn(x.i, x.lane) ? 1 : 0, now, .015); for (const l of LANES) this.bus[l].gain.setTargetAtTime(this.set.level[l], now, .02); this.throw.gain.setTargetAtTime(this.set.echo, now, .05); }
  silence() { const t = this.ctx.currentTime; this.out.gain.setTargetAtTime(0, t, .012); const all = this.live; this.live = []; setTimeout(() => { for (const x of all) try { x.src.stop(); } catch { /* not started yet */ } this.out.disconnect(); }, 120); }
}

export class Player {
  constructor() { this.set = { level: { voice: 1, music: .9, drums: .8, beat: .8, bass: .75, chops: .6 }, swing: 50, pump: 50, echo: .06 }; this.clips = new Map(); this.playing = false; this.pos = 0; this.loop = false; this.hits = []; this.onchange = () => {}; this.onerror = () => {}; }
  _ctx() { return (this.ctx ||= new AudioContext({ latencyHint: 'playback', sampleRate: 44100 })); }
  load(mix) { const on = this.playing; this.stop(); this.mix = mix; this.clips.clear(); this.pos = 0; this.set.pump = Math.round(mix.pump * 100); return on; }
  get length() { return this.mix ? this.mix.grid.at(-1) : 0; }
  at(t) { let i = this.mix.sections.findIndex((s) => t < this.mix.grid[s.beat + s.bars * 4]); return i < 0 ? this.mix.sections.length - 1 : i; }
  /** Song time as heard right now. */
  get now() { return this.playing && !this.waiting ? Math.max(0, this.ctx.currentTime - this.zero - (this.ctx.outputLatency || 0)) : this.pos; }
  /** One section's decoded clips (cached promise). */
  need(i) {
    const { mix } = this; if (!mix.sections[i]) return null; if (!this.clips.has(i)) { const p = this._fetch(mix, i); p.then((got) => { p.ready = got; }, () => setTimeout(() => this.clips.get(i) === p && this.clips.delete(i), 3000)); this.clips.set(i, p); }      // a failed clip is asked for again, but not on every tick
    return this.clips.get(i);
  }
  async _fetch(mix, i) {
    const ctx = this._ctx(), got = {}; await Promise.all([...STEMS, ...(mix.sections[i].out ? ['out'] : [])].map(async (l) => { const r = await fetch(`/clip/${mix.id}/${i}/${l}.wav`); if (!r.ok) throw new Error('CyberDJ could not prepare this part. Start the set again.'); got[l] = await ctx.decodeAudioData(await r.arrayBuffer()); })); return got;
  }
  async play(from = this.pos) {
    if (!this.mix) return; this.stop(); const mix = this.mix, ctx = this._ctx(), run = (this.run = {}); this.playing = true; this.waiting = true; this.pos = Math.min(Math.max(0, from), this.length - .05); this.onchange(); const i = this.at(this.pos);
    try { await ctx.resume(); await this.need(i); } catch (e) { if (this.run === run) { this.stop(); this.onerror(e); } return; } if (this.run !== run || this.mix !== mix) return;
    this._start(); clearInterval(this.timer); this.timer = setInterval(() => this._tick(), 25); this._tick(); this.onchange();
  }
  _start() {
    const g = (this.graph = new Graph(this.ctx, this.mix, this.set)); this.meter ||= Object.assign(this.ctx.createAnalyser(), { fftSize: 1024 }); g.master.connect(this.meter); g.onhit = (t, kind, vel, midi) => this.hits.push({ t: t - this.zero, kind, vel, midi });
    this.zero = this.ctx.currentTime + .06 - this.pos; this.waiting = false; this.sec = this.at(this.pos); const s = this.mix.sections[this.sec]; g.section(this.sec, this.need(this.sec).ready, this.zero + this.pos, this.pos - this.mix.grid[s.beat]); this.step = Math.ceil(this._stepAt(this.pos) - .001); this.hits = [];
  }
  _stepAt(t) { const g = this.mix.grid; let b = g.findIndex((x) => x > t) - 1; if (b < 0) b = g.length - 2; return b * 4 + 4 * (t - g[b]) / (g[b + 1] - g[b]); }
  _tick() {
    const { ctx, graph, mix } = this; if (!this.playing || this.waiting) return; const horizon = ctx.currentTime + (document.hidden ? 1.6 : .22);
    const n = mix.sections.length, near = [0, 1, 2].map((k) => (this.sec + k) % n);      // the set starts over at the end, so "next" wraps
    for (const k of near) this.need(k); for (const k of this.clips.keys()) if (k !== this.sec - 1 && !near.includes(k)) this.clips.delete(k);
    for (;;) {
      const sec = mix.sections[this.sec], end = (sec.beat + sec.bars * 4) * 4;
      if (this.step >= end) {
        const t1 = mix.grid[sec.beat + sec.bars * 4]; if (this.zero + t1 > horizon) return;
        const to = this.loop ? this.sec : (this.sec + 1) % mix.sections.length, t0 = mix.grid[mix.sections[to].beat], clip = this.need(to);
        if (!clip.ready) { if (this.zero + t1 - ctx.currentTime < .05) { this.play(t0); } return; }       // not cooked yet: pause on the bar line, go on when it is
        if (t0 !== t1) { const shift = t1 - t0; this.zero += shift; for (const h of this.hits) h.t -= shift; } this.sec = to; this.step = mix.sections[to].beat * 4; graph.section(to, clip.ready, this.zero + t0);
      }
      const t = this.zero + graph.time(this.step); if (t > horizon) return; graph.step(this.step, this.sec, this.need(this.sec).ready, t); this.step++;
    }
  }
  stop() { if (this.playing) this.pos = this.now; this.playing = this.waiting = false; this.run = null; clearInterval(this.timer); this.graph?.silence(); this.graph = null; this.hits = []; this.onchange(); }
  toggle() { this.playing ? this.stop() : this.play(); }
  /** Loudness now, 0..1. */
  level() { if (!this.meter || !this.playing) return 0; const d = (this.wave ||= new Float32Array(1024)); this.meter.getFloatTimeDomainData(d); let s = 0; for (const x of d) s += x * x; return Math.min(1, Math.sqrt(s / 1024) * 2); }
  /** The whole set through the same graph, faster than real time → 16-bit WAV. Wired up a bar at a time: thousands of waiting nodes would cost more than the sound. */
  async bounce(progress = () => {}) {
    const mix = this.mix, sr = 44100, ctx = new OfflineAudioContext(2, Math.ceil((this.length + 2.5) * sr), sr), g = new Graph(ctx, mix, structuredClone(this.set)), bars = mix.sections.flatMap((s, i) => Array.from({ length: s.bars }, (_, k) => [i, k])); const get = (i) => { const p = !mix.sections[i] ? null : (this.mix === mix && this.clips.get(i)) || this._fetch(mix, i); p?.catch(() => {}); return p; }; let clips, fail, ahead = get(0);
    const wire = async ([i, k]) => { const s = mix.sections[i], n = (s.beat + k * 4) * 4; if (!k) { clips = await ahead; ahead = get(i + 1); g.section(i, clips, mix.grid[s.beat]); } for (let j = n; j < n + 16; j++) g.step(j, i, clips, g.time(j)); progress((s.beat + k * 4) / (mix.grid.length - 1)); };
    await wire(bars[0]); for (const b of bars.slice(1)) ctx.suspend(mix.grid[mix.sections[b[0]].beat + b[1] * 4] - .1).then(() => wire(b)).catch((e) => { fail = e; }).then(() => ctx.resume());
    const out = await ctx.startRendering(); if (fail) throw fail; return wav(out);
  }
}

function wav(buf) {
  const n = buf.length, v = new DataView(new ArrayBuffer(44 + n * 4)), str = (o, s) => [...s].forEach((c, i) => v.setUint8(o + i, c.charCodeAt(0))), L = buf.getChannelData(0), R = buf.getChannelData(1), sr = buf.sampleRate;
  str(0, 'RIFF'); v.setUint32(4, 36 + n * 4, true); str(8, 'WAVEfmt '); v.setUint32(16, 16, true); v.setUint16(20, 1, true); v.setUint16(22, 2, true); v.setUint32(24, sr, true); v.setUint32(28, sr * 4, true); v.setUint16(32, 4, true); v.setUint16(34, 16, true); str(36, 'data'); v.setUint32(40, n * 4, true);
  for (let i = 0, o = 44; i < n; i++, o += 4) { v.setInt16(o, Math.max(-1, Math.min(1, L[i])) * 32767, true); v.setInt16(o + 2, Math.max(-1, Math.min(1, R[i])) * 32767, true); } return new Blob([v], { type: 'audio/wav' });
}
