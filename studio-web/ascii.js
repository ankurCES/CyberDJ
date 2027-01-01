// The stage: a song drawn in flying characters.
//
// The character drawing comes from Astrid, the 3D ASCII game engine (github.com/ankurCES/gen-ascii-game, MIT,
// Copyright (c) 2026-2027 ankurCES and the Astrid contributors): the glyph atlas with its 2x4 ink table, the cell
// pass that picks the character whose SHAPE matches the light in a cell, and the text grid on top. Its 3D passes
// (shadows, bounce light, volumetrics) and three.js are left out: this scene is points, so it runs on three small
// draw calls at a few hundred pixels square.

const GLYPHS = Array.from({ length: 95 }, (_, i) => String.fromCharCode(32 + i)).join('');
const FULL = `#version 300 es
void main(){vec2 p=vec2((gl_VertexID<<1)&2,gl_VertexID&2);gl_Position=vec4(p*2.-1.,0.,1.);}`;
const POINT_V = `#version 300 es
layout(location=0) in vec4 a;layout(location=1) in vec4 c;out vec4 k;uniform vec2 uR;
void main(){k=c;gl_Position=vec4(a.x/uR.x*2.-1.,1.-a.y/uR.y*2.,0.,1.);gl_PointSize=max(1.,a.z);}`;
const POINT_F = `#version 300 es
precision highp float;in vec4 k;out vec4 o;
void main(){vec2 d=gl_PointCoord-.5;o=vec4(k.rgb*k.a*smoothstep(.5,.1,length(d)),1.);}`;
const FADE_F = `#version 300 es
precision highp float;uniform float uK;out vec4 o;void main(){o=vec4(0.,0.,0.,uK);}`;
// one fragment per character cell: 2x4 light samples against the ink table of every printable glyph
const CELL_F = `#version 300 es
precision highp float;uniform sampler2D tL,tG;out vec4 o;
void main(){ivec2 b=ivec2(gl_FragCoord.xy)*ivec2(2,4);float v[8];vec3 F=vec3(0.);float mx=0.,w=0.;
 for(int i=0;i<8;i++){vec3 c=texelFetch(tL,b+ivec2(i&1,i>>1),0).rgb;c=c/(c+.55)*1.5;float l=dot(c,vec3(.3,.5,.2));v[i]=l;F+=c*(l+.01);w+=l+.01;mx=max(mx,l);}
 int g=0;if(mx>.035){float d=clamp(pow(mx,.45)*1.05,0.,1.),best=1e9;vec4 a,e;for(int i=0;i<4;i++){a[i]=pow(v[i]/mx,2.)*d;e[i]=pow(v[i+4]/mx,2.)*d;}
  for(int i=0;i<95;i++){if((i>15&&i<26)||(i>32&&i<59)||(i>64&&i<91))continue;vec4 p=a-texelFetch(tG,ivec2(i,0),0),q=e-texelFetch(tG,ivec2(i,1),0);float s=dot(p,p)+dot(q,q);if(s<best){best=s;g=i;}}}
 F/=w;F*=clamp(.34+.95*sqrt(mx),0.,1.)/max(max(F.r,F.g),max(F.b,1e-4));o=vec4(F,float(g)/255.);}`;
const FINAL_F = `#version 300 es
precision highp float;uniform sampler2D tC,tA,tU,tL;uniform vec2 uCell,uOut;uniform vec3 uBg;uniform float uLod;out vec4 o;
float gl(int i,vec2 f){return textureLod(tA,(vec2(float(i%16),float(i/16))+vec2(f.x,1.-f.y))/vec2(16.,6.),uLod).r;}
void main(){vec2 q=gl_FragCoord.xy/uCell,f=fract(q);ivec2 c=ivec2(q),n=textureSize(tU,0);vec4 a=texelFetch(tC,c,0);
 vec3 glow=texture(tL,gl_FragCoord.xy/uOut).rgb;glow=glow/(glow+1.);vec3 col=uBg+glow*.2;col=mix(col,max(col,a.rgb),gl(int(a.a*255.+.5),f));
 vec4 t=texelFetch(tU,ivec2(c.x,n.y-1-c.y),0);int u=int(t.a*255.+.5);if(u>0){col=mix(col,uBg,.55);col=mix(col,t.rgb,gl(u,f));}
 o=vec4(col,1.);}`;

function atlas(w = 32, h = 64) {
  const cv = Object.assign(document.createElement('canvas'), { width: 16 * w, height: 6 * h });
  const x = cv.getContext('2d', { willReadFrequently: true });
  const fam = "Menlo,'SF Mono',Consolas,'DejaVu Sans Mono',monospace";
  x.fillStyle = '#000'; x.fillRect(0, 0, cv.width, cv.height); x.fillStyle = '#fff';
  x.font = `bold 50px ${fam}`; x.font = `bold ${50 * w / x.measureText('M').width}px ${fam}`;
  for (let i = 0; i < 95; i++) { x.save(); x.beginPath(); x.rect((i % 16) * w, (i >> 4) * h, w, h); x.clip(); x.fillText(GLYPHS[i], (i % 16) * w, (i >> 4) * h + h * .77); x.restore(); }
  // how much ink each glyph puts in each of 2x4 regions (region 0 = bottom left, to match gl_FragCoord)
  const img = x.getImageData(0, 0, cv.width, cv.height).data, ink = new Float32Array(95 * 8); let mx = 0;
  for (let g = 0; g < 95; g++) for (let r = 0; r < 8; r++) {
    const ox = (g % 16) * w + (r % 2) * 16, oy = (g >> 4) * h + (3 - (r >> 1)) * 16; let s = 0;
    for (let b = 0; b < 16; b++) for (let a = 0; a < 16; a++) s += img[((oy + b) * cv.width + ox + a) * 4];
    mx = Math.max(mx, ink[g * 8 + r] = s);
  }
  const table = new Float32Array(95 * 2 * 4);
  for (let g = 0; g < 95; g++) for (let r = 0; r < 8; r++) table[((r >> 2) * 95 + g) * 4 + (r & 3)] = ink[g * 8 + r] / mx;
  return { cv, table };
}

export const rgb = (hex) => [1, 3, 5].map((i) => parseInt(hex.slice(i, i + 2), 16) / 255);
const NAMES = ['C', 'C#', 'D', 'D#', 'E', 'F', 'F#', 'G', 'G#', 'A', 'A#', 'B'];
const MAX = 5200, SPARKS = 2600, DUST = 760;

export class Stage {
  constructor(canvas, background = '#0a2c26') {
    this.canvas = canvas; this.bg = rgb(background);
    const gl = (this.gl = canvas.getContext('webgl2', { antialias: false, alpha: false, powerPreference: 'low-power' }));
    this.ok = !!gl; if (!gl) return;
    const float = gl.getExtension('EXT_color_buffer_float') || gl.getExtension('EXT_color_buffer_half_float');
    this.fmt = float ? [gl.RGBA16F, gl.HALF_FLOAT] : [gl.RGBA8, gl.UNSIGNED_BYTE];
    const prog = (v, f) => {
      const p = gl.createProgram();
      for (const [t, s] of [[gl.VERTEX_SHADER, v], [gl.FRAGMENT_SHADER, f]]) { const h = gl.createShader(t); gl.shaderSource(h, s); gl.compileShader(h); if (!gl.getShaderParameter(h, gl.COMPILE_STATUS)) throw new Error(gl.getShaderInfoLog(h)); gl.attachShader(p, h); }
      gl.linkProgram(p); const u = {}; for (let i = gl.getProgramParameter(p, gl.ACTIVE_UNIFORMS); i--;) { const n = gl.getActiveUniform(p, i).name; u[n] = gl.getUniformLocation(p, n); } return { p, u };
    };
    this.pPoint = prog(POINT_V, POINT_F); this.pFade = prog(FULL, FADE_F); this.pCell = prog(FULL, CELL_F); this.pFinal = prog(FULL, FINAL_F);
    const { cv, table } = atlas();
    this.tA = this._tex(gl.LINEAR_MIPMAP_LINEAR); gl.texImage2D(gl.TEXTURE_2D, 0, gl.RGBA8, gl.RGBA, gl.UNSIGNED_BYTE, cv); gl.generateMipmap(gl.TEXTURE_2D);
    this.tG = this._tex(gl.NEAREST); gl.texImage2D(gl.TEXTURE_2D, 0, gl.RGBA32F, 95, 2, 0, gl.RGBA, gl.FLOAT, table);
    this.tL = this._tex(gl.LINEAR); this.tC = this._tex(gl.NEAREST); this.tU = this._tex(gl.NEAREST);
    this.fL = gl.createFramebuffer(); this.fC = gl.createFramebuffer();
    this.data = new Float32Array(MAX * 8); this.vao = gl.createVertexArray(); this.empty = gl.createVertexArray(); gl.bindVertexArray(this.vao);
    this.buf = gl.createBuffer(); gl.bindBuffer(gl.ARRAY_BUFFER, this.buf); gl.bufferData(gl.ARRAY_BUFFER, this.data.byteLength, gl.DYNAMIC_DRAW);
    for (const i of [0, 1]) { gl.enableVertexAttribArray(i); gl.vertexAttribPointer(i, 4, gl.FLOAT, false, 32, i * 16); }
    this.s = new Float32Array(SPARKS * 9); this.si = 0;                         // x y vx vy life full r g b
    this.d = new Float32Array(DUST * 3).map(() => Math.random());               // x, height, depth
    this.push = 0; this.time = 0; this.calm = matchMedia('(prefers-reduced-motion: reduce)').matches;
    new ResizeObserver(() => this.resize()).observe(canvas); this.resize();
  }
  _tex(min) { const gl = this.gl, t = gl.createTexture(); gl.bindTexture(gl.TEXTURE_2D, t); for (const [k, v] of [[gl.TEXTURE_MIN_FILTER, min], [gl.TEXTURE_MAG_FILTER, min === gl.NEAREST ? gl.NEAREST : gl.LINEAR], [gl.TEXTURE_WRAP_S, gl.CLAMP_TO_EDGE], [gl.TEXTURE_WRAP_T, gl.CLAMP_TO_EDGE]]) gl.texParameteri(gl.TEXTURE_2D, k, v); return t; }
  resize() {
    const gl = this.gl, c = this.canvas, dpr = Math.min(2, devicePixelRatio || 1), cw = Math.round(7 * dpr), ch = cw * 2;
    this.cols = Math.max(20, Math.ceil(c.clientWidth * dpr / cw)); this.rows = Math.max(8, Math.ceil(c.clientHeight * dpr / ch));
    c.width = this.cols * cw; c.height = this.rows * ch; this.cw = cw; this.W = this.cols * 2; this.H = this.rows * 4;
    for (const [t, f, w, h, fmt, type] of [[this.tL, this.fL, this.W, this.H, ...this.fmt], [this.tC, this.fC, this.cols, this.rows, gl.RGBA8, gl.UNSIGNED_BYTE]]) {
      gl.bindTexture(gl.TEXTURE_2D, t); gl.texImage2D(gl.TEXTURE_2D, 0, fmt, w, h, 0, gl.RGBA, type, null); gl.bindFramebuffer(gl.FRAMEBUFFER, f); gl.framebufferTexture2D(gl.FRAMEBUFFER, gl.COLOR_ATTACHMENT0, gl.TEXTURE_2D, t, 0); gl.clearColor(0, 0, 0, 1); gl.clear(gl.COLOR_BUFFER_BIT);
    }
    this.text = new Uint8Array(this.cols * this.rows * 4);
    gl.bindFramebuffer(gl.FRAMEBUFFER, null); gl.clearColor(...this.bg, 1); gl.clear(gl.COLOR_BUFFER_BIT);      // not black until the next frame
  }
  /** Height of a pitch on the stage, in light-buffer pixels. C2 sits low, C6 high. */
  y(midi) { return this.H * (.93 - .84 * Math.min(1, Math.max(0, (midi - 36) / 48))); }
  burst(x, y, color, n, speed, life = .8) {
    if (!this.ok) return; if (this.calm) n = Math.ceil(n / 5); const s = this.s;
    for (let k = 0; k < n; k++) { const o = (this.si = (this.si + 1) % SPARKS) * 9, a = Math.random() * 6.283, q = speed * (.25 + Math.random() * .75); s[o] = x; s[o + 1] = y; s[o + 2] = Math.cos(a) * q - speed * .35; s[o + 3] = Math.sin(a) * q * .8; s[o + 4] = s[o + 5] = life * (.5 + Math.random() * .8); s.set(color, o + 6); }
  }
  /** Something was played: it lands at the playhead. */
  hit(kind, vel, color, midi) {
    const x = this.W * .3, H = this.H;
    if (kind === 'kick') { this.push = Math.min(1.4, this.push + vel); this.burst(x, H * .9, color, 46 * vel, 95, .55); }
    else if (kind === 'snare') for (let i = 0; i < 9; i++) this.burst(x, H * (.2 + .07 * i), color, 6 * vel, 70, .4);
    else if (kind === 'hat') this.burst(x, H * (.05 + Math.random() * .06), color, 5 * vel, 60, .3);
    else if (kind === 'perc') this.burst(x, H * .16, color, 10 * vel, 65, .4);
    else this.burst(x, this.y(midi), color, (kind === 'bass' ? 26 : 34) * vel, kind === 'bass' ? 40 : 75, kind === 'bass' ? 1 : .9);
  }
  _text(col, row, str, c) { if (row < 0 || row >= this.rows) return; for (let i = 0; i < str.length; i++) { const x = col + i; if (x < 0 || x >= this.cols) continue; this.text.set([c[0] * 255, c[1] * 255, c[2] * 255, str.charCodeAt(i) - 32], (row * this.cols + x) * 4); } }
  /**
   * Draw one frame. now: song time. notes: [{t, end, midi, color, on}] near now. chord: pitch classes sounding. tint: colour of the
   * music under the voice. level: 0..1 loudness. speed: how fast the song flies past (1 = normal, near 0 when paused).
   */
  frame(dt, { now = 0, notes = [], chord = [], tint = [.6, .8, .7], level = 0, speed = 1, voice = true } = {}) {
    if (!this.ok || !this.cols) return; const { gl, W, H, data, s, d } = this, t = (this.time += dt), x0 = W * .3, pps = W * .15; let n = 0;
    const put = (x, y, size, c, k) => { if (n >= MAX || x < -4 || x > W + 4 || k <= 0) return; const o = n++ * 8; data[o] = x; data[o + 1] = y; data[o + 2] = size; data[o + 4] = c[0]; data[o + 5] = c[1]; data[o + 6] = c[2]; data[o + 7] = k; };
    this.push *= Math.exp(-dt * 7); this.text.fill(0);
    // dust: the music itself. It streams past in bands at the pitches of the chord and is thrown outwards by the kick.
    for (let i = 0; i < DUST; i++) {
      const o = i * 3, z = .35 + d[o + 2] * .65; d[o] -= dt * (.015 + .16 * speed) * z; if (d[o] < -.02) { d[o] = 1.02; d[o + 1] = Math.random(); }
      let y = d[o + 1]; if (chord.length) { const m = 40 + chord[i % chord.length] + 12 * (i % 3), want = this.y(m) / H; d[o + 1] += (want + (d[o + 2] - .5) * .09 - y) * Math.min(1, dt * 1.1); }
      const x = d[o] * W, dx = x - x0, r = Math.abs(dx) / W; y = y * H + Math.sin(t * (.6 + z) + i * 1.7) * H * .03 + Math.sin(d[o] * 9 - t * 2.2 * speed + i % 3) * H * .035 * (0.4 + level);
      const kick = this.calm ? 0 : this.push * Math.exp(-r * r * 26) * H * .2; y += (y > H * .55 ? 1 : -1) * kick * z;
      put(x + Math.sign(dx) * kick * .7, y, 1 + z * 1.6 + level * 1.6, tint, (.3 + .7 * level) * z);
    }
    // the sung melody: each note flies in at its own pitch, carrying its letter, and breaks up once it has been sung
    for (const q of notes) {
      const a = x0 + (q.t - now) * pps, b = x0 + (q.end - now) * pps, y = this.y(q.midi); if (b < -W * .2 || a > W) continue;
      const live = q.t <= now && q.end > now, past = q.end <= now, k = (voice ? 1 : .22) * (past ? Math.max(0, 1 - (now - q.end) * 1.1) : 1);
      const count = Math.min(26, 3 + (b - a) / 2.2); for (let i = 0; i < count; i++) { const f = i / count, w = Math.sin(t * 5 + f * 9 + q.midi) * (live ? 2.4 : 1) + (past ? (Math.sin(i * 77.7) * (now - q.end) * H * .12) : 0); put(a + (b - a) * f, y + w, live ? 4.5 : 3, q.color, k * (live ? 1.5 : .62)); }
      if (!past) this._text(Math.round(Math.max(a, live ? x0 : a) / 2), Math.round(y / 4) - 1, NAMES[((Math.round(q.midi) % 12) + 12) % 12], voice ? [1, 1, .94] : q.color);
    }
    for (let i = 0; i < SPARKS; i++) { const o = i * 9; if (s[o + 4] <= 0) continue; s[o + 4] -= dt; const g = Math.exp(-2.1 * dt); s[o + 2] = s[o + 2] * g - 26 * dt * speed; s[o + 3] = s[o + 3] * g + Math.sin(t * 4 + i) * 30 * dt; s[o] += s[o + 2] * dt; s[o + 1] += s[o + 3] * dt; const k = s[o + 4] / s[o + 5]; put(s[o], s[o + 1], 1 + 2.6 * k, [s[o + 6], s[o + 7], s[o + 8]], 1.5 * k * k); }
    for (let i = 0; i < 14; i++) put(x0, H * (i + .5) / 14, 1.2, [1, 1, .9], .16 + this.push * .5);           // the playhead

    gl.bindFramebuffer(gl.FRAMEBUFFER, this.fL); gl.viewport(0, 0, W, H); gl.enable(gl.BLEND); gl.bindVertexArray(this.empty);
    gl.useProgram(this.pFade.p); gl.blendFunc(gl.ZERO, gl.SRC_ALPHA); gl.uniform1f(this.pFade.u.uK, this.calm ? 0 : Math.exp(-dt * 11)); gl.drawArrays(gl.TRIANGLES, 0, 3);      // last frame lingers: trails
    gl.useProgram(this.pPoint.p); gl.blendFunc(gl.ONE, gl.ONE); gl.uniform2f(this.pPoint.u.uR, W, H); gl.bindVertexArray(this.vao); gl.bindBuffer(gl.ARRAY_BUFFER, this.buf); gl.bufferSubData(gl.ARRAY_BUFFER, 0, data, 0, n * 8); gl.drawArrays(gl.POINTS, 0, n);
    gl.disable(gl.BLEND); gl.bindVertexArray(this.empty);
    const use = (p, ...tx) => { gl.useProgram(p.p); tx.forEach(([name, tex], i) => { gl.activeTexture(gl.TEXTURE0 + i); gl.bindTexture(gl.TEXTURE_2D, tex); gl.uniform1i(p.u[name], i); }); };
    gl.bindFramebuffer(gl.FRAMEBUFFER, this.fC); gl.viewport(0, 0, this.cols, this.rows); use(this.pCell, ['tL', this.tL], ['tG', this.tG]); gl.drawArrays(gl.TRIANGLES, 0, 3);
    gl.activeTexture(gl.TEXTURE0); gl.bindTexture(gl.TEXTURE_2D, this.tU); gl.texImage2D(gl.TEXTURE_2D, 0, gl.RGBA8, this.cols, this.rows, 0, gl.RGBA, gl.UNSIGNED_BYTE, this.text);
    gl.bindFramebuffer(gl.FRAMEBUFFER, null); gl.viewport(0, 0, this.canvas.width, this.canvas.height); use(this.pFinal, ['tC', this.tC], ['tA', this.tA], ['tU', this.tU], ['tL', this.tL]);
    gl.uniform2f(this.pFinal.u.uCell, this.cw, this.cw * 2); gl.uniform2f(this.pFinal.u.uOut, this.canvas.width, this.canvas.height); gl.uniform3f(this.pFinal.u.uBg, ...this.bg); gl.uniform1f(this.pFinal.u.uLod, Math.max(0, Math.log2(32 / this.cw) - .6)); gl.drawArrays(gl.TRIANGLES, 0, 3);
    this.count = n;
  }
}
