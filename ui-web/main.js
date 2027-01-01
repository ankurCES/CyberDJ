// CyberDJ three.js UI — scene + HUD glue + QWebChannel bridge to the Python backend.
import * as THREE from 'three';
import { EffectComposer } from 'three/addons/postprocessing/EffectComposer.js';
import { RenderPass } from 'three/addons/postprocessing/RenderPass.js';
import { UnrealBloomPass } from 'three/addons/postprocessing/UnrealBloomPass.js';
import { OutputPass } from 'three/addons/postprocessing/OutputPass.js';

const $ = (id) => document.getElementById(id);
const BANDS = 48;
const DEMO = (typeof qt === 'undefined' || !window.qt || !qt.webChannelTransport);

const state = {
  playing: false, position: 0, loop: 0, spectrum: new Array(BANDS).fill(0),
  source: null, song: null, mood: { v: 0, a: 0, touched: false }, profile: { likes: 0, dislikes: 0 }, library: [],
  busy: false, llm: { model: 'offline', protocol: '' }, mode: 'create',
};
let backend = null;
const pending = [];
function cmd(action, payload = {}) {
  if (DEMO) { demoCmd(action, payload); return; }
  if (backend) backend.cmd(action, JSON.stringify(payload));
  else pending.push([action, payload]);
}

// ============================================================ colour palette
const STOPS = [
  [1.00, 0.16, 0.80],   // bass — magenta
  [0.95, 0.25, 0.60],   // low-mid — hot pink
  [0.55, 0.42, 1.00],   // violet
  [0.22, 0.88, 1.00],   // cyan
  [0.30, 1.00, 0.86],   // teal
  [0.74, 1.00, 0.36],   // lime highs
];
function bandColor(t, out) {
  t = Math.min(0.9999, Math.max(0, t)) * (STOPS.length - 1);
  const i = Math.floor(t), f = t - i, a = STOPS[i], b = STOPS[i + 1];
  out.r = a[0] + (b[0] - a[0]) * f; out.g = a[1] + (b[1] - a[1]) * f; out.b = a[2] + (b[2] - a[2]) * f;
  return out;
}

// ============================================================ three.js scene
const spec = new Float32Array(BANDS);        // smoothed spectrum used by the visuals
let renderer, composer, bloom, scene, camera;
let core, coreMat, shell, halo, haloMesh, ringGroup, srcRing, songRing, srcPts, songPts, particles, partMat;
let shafts = [], stars, floorRings, pulseShells = [], haloGlow = null;
let specTex, specData;
const dummy = new THREE.Object3D();
const tmpColor = new THREE.Color();
let mouseX = 0, mouseY = 0, camZ = 8.7;
const BAR_COUNT = 144;                        // 3 bars per band
let srcPeaks = null, songPeaks = null;
let srcRingDirty = false, songRingDirty = false;

const NOISE_GLSL = `
float hash13(vec3 p){ return fract(sin(dot(p, vec3(127.1, 311.7, 74.7))) * 43758.5453); }
float vnoise(vec3 p){ vec3 i = floor(p), f = fract(p); f = f*f*(3.0-2.0*f);
  return mix(mix(mix(hash13(i), hash13(i+vec3(1,0,0)), f.x), mix(hash13(i+vec3(0,1,0)), hash13(i+vec3(1,1,0)), f.x), f.y),
             mix(mix(hash13(i+vec3(0,0,1)), hash13(i+vec3(1,0,1)), f.x), mix(hash13(i+vec3(0,1,1)), hash13(i+vec3(1,1,1)), f.x), f.y), f.z); }
`;

// ---- adaptive quality (frame rate vs visual cost) ----
const quality = { tier: 0, dpr: 1, fps: 60, frames: 0, acc: 0, lastT: 0 };
function applySize() {
  if (!renderer || !composer) return;
  const w = window.innerWidth, h = window.innerHeight;
  renderer.setPixelRatio(quality.dpr);
  renderer.setSize(w, h);
  composer.setPixelRatio(quality.dpr);
  composer.setSize(w, h);
  camera.aspect = w / h;
  camera.updateProjectionMatrix();
  if (partMat) partMat.uniforms.uPR.value = quality.dpr;
}
function applyTier() {
  const t = quality.tier;
  quality.dpr = t === 0 ? 1 : (t === 1 ? 0.78 : 0.6);
  applySize();
  if (shafts) for (const s of shafts) s.cone.visible = t < 2;          // tier 2: shafts off
  if (particles) particles.geometry.setDrawRange(0, t >= 2 ? 3200 : 7000);
  if (haloMesh) haloMesh.visible = true;
  if (bloom) bloom.enabled = t < 3;                                     // tier 3: no bloom
  window.__qualityTier = t;
}
function adaptQuality(rawDt) {
  // Decide on the actual cost of a frame (CPU submit measured around render()), not raw fps:
  // rAF can be paced at 30 Hz by the OS/occlusion even when the scene is nearly free.
  quality.frames++; quality.acc += rawDt;
  if (quality.acc < 1.5) return;
  quality.fps = quality.frames / quality.acc;
  quality.frames = 0; quality.acc = 0; window.__fps = quality.fps;
  const ms = window.__renderMs || 0;
  quality.avgMs = quality.avgMs ? quality.avgMs * 0.7 + ms * 0.3 : ms;
  window.__avgMs = Math.round(quality.avgMs * 100) / 100;
  const heavy = quality.avgMs > 9 || (quality.fps < 42 && quality.avgMs > 4);
  if (heavy && quality.tier < 3) { quality.tier++; applyTier(); quality.good = 0; return; }
  if (quality.avgMs < 3.5 && quality.fps > 24 && quality.tier > 0) {
    quality.good = (quality.good || 0) + 1;
    if (quality.good >= 2) { quality.good = 0; quality.tier--; applyTier(); }
    return;
  }
  quality.good = 0;
}

function init3D() {
  const canvas = $('scene');
  renderer = new THREE.WebGLRenderer({ canvas, antialias: true, powerPreference: 'high-performance' });
  renderer.setPixelRatio(quality.dpr);
  renderer.setSize(window.innerWidth, window.innerHeight);
  renderer.toneMapping = THREE.ACESFilmicToneMapping;
  renderer.toneMappingExposure = 0.9;

  scene = new THREE.Scene();
  scene.background = new THREE.Color(0x03040a);
  scene.fog = new THREE.FogExp2(0x03040a, 0.022);

  camera = new THREE.PerspectiveCamera(46, window.innerWidth / window.innerHeight, 0.1, 300);
  camera.position.set(0, 1.45, camZ);
  camera.lookAt(0, 0.05, 0);

  // ---- stars (deep space) ----
  {
    const N = 2600, pos = new Float32Array(N * 3), col = new Float32Array(N * 3);
    const c = new THREE.Color();
    for (let i = 0; i < N; i++) {
      const r = 26 + Math.random() * 52, th = Math.random() * Math.PI * 2, ph = Math.acos(2 * Math.random() - 1);
      pos[i * 3] = Math.sin(ph) * Math.cos(th) * r;
      pos[i * 3 + 1] = Math.cos(ph) * r * 0.55 + 2;
      pos[i * 3 + 2] = Math.sin(ph) * Math.sin(th) * r;
      c.setHSL(0.55 + Math.random() * 0.25, 0.7, 0.55 + Math.random() * 0.35);
      col[i * 3] = c.r; col[i * 3 + 1] = c.g; col[i * 3 + 2] = c.b;
    }
    const g = new THREE.BufferGeometry();
    g.setAttribute('position', new THREE.BufferAttribute(pos, 3));
    g.setAttribute('color', new THREE.BufferAttribute(col, 3));
    stars = new THREE.Points(g, new THREE.PointsMaterial({
      size: 0.30, sizeAttenuation: true, vertexColors: true, transparent: true, opacity: 0.62,
      depthWrite: false, blending: THREE.AdditiveBlending, toneMapped: false, fog: false }));
    scene.add(stars);
  }

  // ---- core: displaced glowing sphere ----
  coreMat = new THREE.ShaderMaterial({
    uniforms: { uTime: { value: 0 }, uBass: { value: 0 }, uEnergy: { value: 0 } },
    vertexShader: `uniform float uTime; uniform float uBass; varying vec3 vNormal; varying vec3 vView; varying float vN;
      ${NOISE_GLSL}
      void main(){
        float n = vnoise(position * 1.7 + vec3(0.0, uTime * 0.45, uTime * 0.25));
        float n2 = vnoise(position * 3.6 - vec3(uTime * 0.6));
        vN = n;
        vec3 p = position + normal * (n * 0.10 + n2 * 0.035 + uBass * 0.10 * sin(position.y * 6.0 + uTime * 4.0));
        vec4 mv = modelViewMatrix * vec4(p, 1.0);
        vNormal = normalize(normalMatrix * normal);
        vView = normalize(-mv.xyz);
        gl_Position = projectionMatrix * mv;
      }`,
    fragmentShader: `uniform float uTime; uniform float uEnergy; uniform float uBass; varying vec3 vNormal; varying vec3 vView; varying float vN;
      void main(){
        float f = pow(1.0 - clamp(dot(normalize(vNormal), normalize(vView)), 0.0, 1.0), 2.0);
        vec3 deep = vec3(0.09, 0.03, 0.30);
        vec3 cyan = vec3(0.16, 0.82, 1.0);
        vec3 mag  = vec3(1.0, 0.22, 0.82);
        vec3 col = mix(deep, cyan, f);
        col = mix(col, mag, smoothstep(0.62, 1.0, f) * 0.65);
        col *= 0.17 + f * 0.70 + uBass * 0.34 + vN * 0.08 + uEnergy * 0.10;
        gl_FragColor = vec4(col, 1.0);
      }`,
  });
  core = new THREE.Mesh(new THREE.IcosahedronGeometry(0.98, 8), coreMat);
  scene.add(core);

  shell = new THREE.LineSegments(
    new THREE.WireframeGeometry(new THREE.IcosahedronGeometry(1.28, 2)),
    new THREE.LineBasicMaterial({ color: 0x27b8e8, transparent: true, opacity: 0.16, toneMapped: false }));
  scene.add(shell);

  // ---- spectrum halo: 144 bars up + 144 down ----
  {
    const geo = new THREE.BoxGeometry(0.034, 1, 0.034);
    geo.translate(0, 0.5, 0);
    haloMesh = new THREE.InstancedMesh(geo, new THREE.MeshBasicMaterial({ side: THREE.DoubleSide, toneMapped: false }), BAR_COUNT * 2);
    haloMesh.instanceMatrix.setUsage(THREE.DynamicDrawUsage);
    const c = new THREE.Color(1, 1, 1);
    for (let i = 0; i < BAR_COUNT * 2; i++) haloMesh.setColorAt(i, c);
    halo = new THREE.Group();
    halo.add(haloMesh);
    halo.position.y = 0.05;
    scene.add(halo);
    const baseRing = new THREE.Mesh(new THREE.TorusGeometry(2.52, 0.008, 8, 220),
      new THREE.MeshBasicMaterial({ color: 0x2fb8ff, toneMapped: false }));
    baseRing.rotation.x = Math.PI / 2;
    halo.add(baseRing);
  }

  // ---- waveform rings (source outer / song inner) ----
  function makeWaveRing(radius, color, N) {
    const g = new THREE.BufferGeometry();
    g.setAttribute('position', new THREE.BufferAttribute(new Float32Array(N * 3), 3));
    const line = new THREE.LineLoop(g, new THREE.LineBasicMaterial({ color, toneMapped: false, transparent: true, opacity: 0.95 }));
    const pg = new THREE.BufferGeometry();
    pg.setAttribute('position', new THREE.BufferAttribute(new Float32Array(N * 3), 3));
    const pts = new THREE.Points(pg, new THREE.PointsMaterial({ color, size: 0.055, sizeAttenuation: true, toneMapped: false,
      transparent: true, opacity: 0.9, depthWrite: false, blending: THREE.AdditiveBlending }));
    const grp = new THREE.Group(); grp.add(line); grp.add(pts);
    return { grp, line, pts, radius, N, peaks: null };
  }
  ringGroup = new THREE.Group();
  songRing = makeWaveRing(3.25, 0xff3fd8, 384);
  srcRing = makeWaveRing(3.95, 0x39e6ff, 384);
  ringGroup.add(songRing.grp); ringGroup.add(srcRing.grp);
  ringGroup.rotation.x = 0.0;
  scene.add(ringGroup);

  function fillRing(ring, peaks) {
    const posL = ring.line.geometry.attributes.position.array;
    const posP = ring.pts.geometry.attributes.position.array;
    const n = ring.N;
    for (let i = 0; i < n; i++) {
      const a = (i / n) * Math.PI * 2;
      const p = peaks ? peaks[Math.floor(i / n * peaks.length) % peaks.length] : 0.05;
      const amp = (p - 0.22) * 1.05;
      const x = Math.cos(a) * ring.radius, z = Math.sin(a) * ring.radius, y = amp;
      posL[i * 3] = x; posL[i * 3 + 1] = y; posL[i * 3 + 2] = z;
      const q = (i % 4 === 0) ? (p * 1.0) : 0.0;
      posP[i * 3] = Math.cos(a) * (ring.radius + 0.06); posP[i * 3 + 1] = amp * 1.15 + (q - 0.2) * 0.5; posP[i * 3 + 2] = Math.sin(a) * (ring.radius + 0.06);
    }
    ring.line.geometry.attributes.position.needsUpdate = true;
    ring.pts.geometry.attributes.position.needsUpdate = true;
    ring.peaks = peaks;
    ring.line.geometry.computeBoundingSphere(); ring.pts.geometry.computeBoundingSphere();
  }
  window.__fillRing = fillRing;

  // ---- particles: projection of the spectrum into a rotating particle cloud ----
  {
    const N = 7000;
    const aAngle = new Float32Array(N), aBand = new Float32Array(N), aY = new Float32Array(N),
      aR = new Float32Array(N), aSeed = new Float32Array(N), aSize = new Float32Array(N), pos = new Float32Array(N * 3);
    for (let i = 0; i < N; i++) {
      aAngle[i] = Math.random() * Math.PI * 2;
      aBand[i] = Math.random();
      const yy = (Math.random() * 2 - 1);
      aY[i] = Math.sign(yy) * Math.pow(Math.abs(yy), 2.2) * 2.4;
      aR[i] = 2.3 + Math.pow(Math.random(), 1.5) * 2.6;
      aSeed[i] = Math.random();
      aSize[i] = 1.1 + Math.random() * 2.1;
    }
    const g = new THREE.BufferGeometry();
    g.setAttribute('position', new THREE.BufferAttribute(pos, 3));
    g.setAttribute('aAngle', new THREE.BufferAttribute(aAngle, 1));
    g.setAttribute('aBand', new THREE.BufferAttribute(aBand, 1));
    g.setAttribute('aY', new THREE.BufferAttribute(aY, 1));
    g.setAttribute('aR', new THREE.BufferAttribute(aR, 1));
    g.setAttribute('aSeed', new THREE.BufferAttribute(aSeed, 1));
    g.setAttribute('aSize', new THREE.BufferAttribute(aSize, 1));
    g.boundingSphere = new THREE.Sphere(new THREE.Vector3(0, 0, 0), 12);
    specData = new Float32Array(BANDS);
    specTex = new THREE.DataTexture(specData, BANDS, 1, THREE.RedFormat, THREE.FloatType);
    specTex.minFilter = specTex.magFilter = THREE.NearestFilter;
    specTex.needsUpdate = true;
    partMat = new THREE.ShaderMaterial({
      uniforms: { uTime: { value: 0 }, uEnergy: { value: 0 }, uPulse: { value: 0 }, uSpec: { value: specTex }, uPR: { value: renderer.getPixelRatio() } },
      vertexShader: `uniform float uTime; uniform float uEnergy; uniform float uPulse; uniform sampler2D uSpec; uniform float uPR;
        attribute float aAngle, aBand, aY, aR, aSeed, aSize;
        varying vec3 vColor; varying float vA;
        ${NOISE_GLSL}
        vec3 palette(float t){
          vec3 m = vec3(1.0, 0.16, 0.80), v = vec3(0.55, 0.42, 1.0), c = vec3(0.22, 0.88, 1.0), l = vec3(0.74, 1.0, 0.36);
          return t < 0.33 ? mix(m, v, t / 0.33) : (t < 0.66 ? mix(v, c, (t - 0.33) / 0.33) : mix(c, l, (t - 0.66) / 0.34));
        }
        void main(){
          float band = texture2D(uSpec, vec2((floor(aBand * 47.0) + 0.5) / 48.0, 0.5)).r;
          float ang = aAngle + uTime * (0.025 + 0.11 * aSeed) * (0.35 + uEnergy);
          float r = aR + band * (0.55 + 1.9 * aSeed) + (vnoise(vec3(aSeed*9.0, uTime*0.25, 0.0)) - 0.5) * 0.35 + uPulse * (0.18 + 0.9 * aSeed);
          float y = aY * (1.0 + band * 1.25) + sin(uTime * 0.9 + aSeed * 31.0) * 0.10 + band * aSeed * 0.55;
          vec3 p = vec3(cos(ang) * r, y, sin(ang) * r);
          vec4 mv = modelViewMatrix * vec4(p, 1.0);
          gl_Position = projectionMatrix * mv;
          gl_PointSize = aSize * (17.0 / max(0.5, -mv.z)) * uPR * (0.65 + band * 1.25);
          vColor = palette(aBand) * (0.22 + band * 0.80 + uPulse * 0.35);
          vA = 0.24 + band * 0.36;
        }`,
      fragmentShader: `varying vec3 vColor; varying float vA;
        void main(){
          float d = length(gl_PointCoord - 0.5);
          float a = smoothstep(0.5, 0.05, d);
          gl_FragColor = vec4(vColor * a, a * vA);
        }`,
      transparent: true, depthWrite: false, blending: THREE.AdditiveBlending,
    });
    particles = new THREE.Points(g, partMat);
    particles.frustumCulled = false;
    scene.add(particles);
  }

  // ---- volumetric light shafts (additive cones from the core) ----
  {
    const shaftMat = (cA, cB) => new THREE.ShaderMaterial({
      uniforms: { uTime: { value: 0 }, uIntensity: { value: 0.35 }, uPulse: { value: 0 },
                  uColorA: { value: new THREE.Color(cA) }, uColorB: { value: new THREE.Color(cB) } },
      vertexShader: `varying vec2 vUv; void main(){ vUv = uv; gl_Position = projectionMatrix * modelViewMatrix * vec4(position, 1.0); }`,
      fragmentShader: `uniform float uTime; uniform float uIntensity; uniform float uPulse; uniform vec3 uColorA; uniform vec3 uColorB; varying vec2 vUv;
        void main(){
          float streak = 0.55 + 0.45 * sin(vUv.x * 113.0 + sin(vUv.x * 37.0) * 3.0);
          streak *= 0.72 + 0.28 * sin(vUv.x * 61.0 + uTime * 0.35);
          float along = smoothstep(0.0, 0.16, vUv.y) * (1.0 - smoothstep(0.55, 1.0, vUv.y));
          float a = streak * along * (uIntensity + uPulse * 1.45);
          vec3 col = mix(uColorA, uColorB, vUv.y);
          col += uPulse * vec3(1.0, 0.62, 0.95) * 0.32;      // hot pink-white flash on a bass hit
          gl_FragColor = vec4(col * a, a);
        }`,
      transparent: true, depthWrite: false, blending: THREE.AdditiveBlending, side: THREE.DoubleSide,
    });
    const cols = [[0xff35c8, 0x7b5cff], [0x39e6ff, 0x8b6cff], [0x8b6cff, 0xff3fd8], [0x39e6ff, 0xb6ff5a], [0xff3fd8, 0x39e6ff]];
    for (let i = 0; i < 5; i++) {
      const pivot = new THREE.Group();
      pivot.rotation.y = (i / 5) * Math.PI * 2 + 0.4;
      const geo = new THREE.CylinderGeometry(4.2, 0.14, 15, 32, 1, true);
      const cone = new THREE.Mesh(geo, shaftMat(cols[i][0], cols[i][1]));
      cone.position.y = 7.5;
      cone.rotation.z = 0.42 + (i % 2) * 0.12;
      cone.renderOrder = 2;
      pivot.add(cone);
      scene.add(pivot);
      shafts.push({ pivot, mat: cone.material, cone });
    }
  }

  // ---- floor rings for depth ----
  {
    floorRings = new THREE.Group();
    for (const [r, y, c] of [[3.1, -1.65, 0x16305e], [4.5, -1.75, 0x102448], [6.2, -1.9, 0x0c1a36]]) {
      const ring = new THREE.Mesh(new THREE.TorusGeometry(r, 0.012, 8, 240),
        new THREE.MeshBasicMaterial({ color: c, toneMapped: false }));
      ring.rotation.x = Math.PI / 2; ring.position.y = y;
      floorRings.add(ring);
    }
    scene.add(floorRings);
  }

  // ---- bass-pulse volumetrics: expanding light shells + camera-facing core halo ----
  {
    const shellMat = () => new THREE.ShaderMaterial({
      uniforms: { uFade: { value: 0 }, uColorA: { value: new THREE.Color(0xff3fd8) }, uColorB: { value: new THREE.Color(0x59e6ff) } },
      vertexShader: `varying vec3 vN; varying vec3 vV;
        void main(){ vec4 mv = modelViewMatrix * vec4(position, 1.0); vN = normalize(normalMatrix * normal); vV = normalize(-mv.xyz);
          gl_Position = projectionMatrix * mv; }`,
      fragmentShader: `uniform float uFade; uniform vec3 uColorA; uniform vec3 uColorB; varying vec3 vN; varying vec3 vV;
        void main(){
          float f = pow(1.0 - abs(dot(normalize(vN), normalize(vV))), 2.4);
          float band = smoothstep(0.15, 0.95, f);
          vec3 col = mix(uColorA, uColorB, band);
          gl_FragColor = vec4(col * band * uFade * 1.2, band * uFade);
        }`,
      transparent: true, depthWrite: false, blending: THREE.AdditiveBlending, side: THREE.DoubleSide,
    });
    for (let i = 0; i < 3; i++) {
      const m = new THREE.Mesh(new THREE.SphereGeometry(1, 40, 24), shellMat());
      m.visible = false; m.renderOrder = 3; scene.add(m);
      pulseShells.push({ mesh: m, life: 99, dur: 1.0, active: false });
    }
    haloGlow = new THREE.Mesh(new THREE.PlaneGeometry(1, 1), new THREE.ShaderMaterial({
      uniforms: { uAlpha: { value: 0 }, uColorA: { value: new THREE.Color(0xff4fd8) }, uColorB: { value: new THREE.Color(0x46e0ff) } },
      vertexShader: `varying vec2 vUv; void main(){ vUv = uv; gl_Position = projectionMatrix * modelViewMatrix * vec4(position, 1.0); }`,
      fragmentShader: `uniform float uAlpha; uniform vec3 uColorA; uniform vec3 uColorB; varying vec2 vUv;
        void main(){
          float d = length(vUv - 0.5) * 2.0;
          float a = pow(max(0.0, 1.0 - d), 3.2) * uAlpha;
          vec3 col = mix(uColorB, uColorA, smoothstep(0.0, 0.55, d));
          gl_FragColor = vec4(col * a, a);
        }`,
      transparent: true, depthWrite: false, blending: THREE.AdditiveBlending,
    }));
    haloGlow.renderOrder = 1;
    scene.add(haloGlow);
  }

  // ---- post-processing: bloom ----
  composer = new EffectComposer(renderer);
  composer.addPass(new RenderPass(scene, camera));
  bloom = new UnrealBloomPass(new THREE.Vector2(window.innerWidth, window.innerHeight), 0.45, 0.5, 0.62);
  composer.addPass(bloom);
  composer.addPass(new OutputPass());

  window.addEventListener('resize', applySize);
  window.addEventListener('pointermove', (e) => {
    mouseX = (e.clientX / window.innerWidth) * 2 - 1;
    mouseY = (e.clientY / window.innerHeight) * 2 - 1;
  });
  renderer.setAnimationLoop(render);
}

let lastT = performance.now(), tAcc = 0, spinAcc = 0, ringSpin = 0, energyS = 0, bassS = 0, firstFrame = true;
let bassFast = 0, bassSlow = 0, pulse = 0, lastOnset = -1;
function triggerPulse(strength) {
  let sh = null;
  for (const q of pulseShells) { if (!q.active) { sh = q; break; } if (!sh || q.life > sh.life) sh = q; }
  if (!sh) return;
  pulseCount++; window.__pulseCount = pulseCount;
  sh.active = true; sh.life = 0; sh.dur = 0.95 + (1 - Math.min(1, strength)) * 0.35;
  sh.mesh.visible = true; sh.mesh.scale.setScalar(1.1);
}
window.__cyberdjPulse = () => { pulse = 1.0; triggerPulse(0.8); };   // deterministic hook (tests / screenshots)
let pulseCount = 0;
function render(now) {
  if (document.hidden && !firstFrame) return;
  const p0 = performance.now();
  const rawDt = (now - lastT) / 1000;
  const minInterval = (state.playing || state.busy || pulse > 0.02) ? 0.0125 : 0.026;   // 60 fps active, ~30 fps idle
  if (!firstFrame && rawDt < minInterval) return;
  const dt = Math.min(0.05, rawDt); lastT = now; tAcc += dt; firstFrame = false;
  adaptQuality(Math.min(0.2, rawDt));

  // smooth spectrum (real when playing, gentle idle breathing otherwise)
  let sum = 0, bass = 0;
  for (let i = 0; i < BANDS; i++) {
    let target;
    if (state.playing) target = state.spectrum[i] || 0;
    else if (state.busy) target = 0.22 + 0.2 * Math.sin(tAcc * 5.0 + i * 0.5) * (0.5 + 0.5 * Math.sin(tAcc * 1.7));
    else target = 0.07 + 0.055 * Math.sin(tAcc * 0.9 + i * 0.37) + 0.03 * Math.sin(tAcc * 0.31 + i * 0.9);
    spec[i] += (target - spec[i]) * Math.min(1, dt * 9);
    sum += spec[i]; if (i < 9) bass += spec[i];
  }
  const energy = sum / BANDS, bassE = bass / 9;
  energyS += (energy - energyS) * Math.min(1, dt * 5); bassS += (bassE - bassS) * Math.min(1, dt * 8);
  // bass-onset (kick) detector: fast vs slow envelope → volumetric pulse
  bassFast += (bassE - bassFast) * Math.min(1, dt * 26);
  bassSlow += (bassE - bassSlow) * Math.min(1, dt * 2.2);
  if (state.playing && bassFast - bassSlow > 0.085 && tAcc - lastOnset > 0.11) {
    lastOnset = tAcc; pulse = 1.0; triggerPulse(bassFast);
  }
  pulse *= Math.exp(-dt * 3.4);

  // uniforms
  for (let i = 0; i < BANDS; i++) specData[i] = spec[i];
  specTex.needsUpdate = true;
  coreMat.uniforms.uTime.value = tAcc; coreMat.uniforms.uBass.value = bassS * 0.5 + bassFast * 0.35 + pulse * 0.45; coreMat.uniforms.uEnergy.value = energyS;
  partMat.uniforms.uTime.value = tAcc; partMat.uniforms.uEnergy.value = energyS; partMat.uniforms.uPulse.value = pulse;
  for (const s of shafts) {
    s.mat.uniforms.uTime.value = tAcc;
    s.mat.uniforms.uIntensity.value = 0.04 + energyS * 0.15 + bassS * 0.12;
    s.mat.uniforms.uPulse.value = pulse * 0.9;
    const sc = 1 + pulse * 0.20 + bassFast * 0.06; s.cone.scale.set(sc, 1, sc);
  }
  // pulse shells: expanding rim-lit spheres
  for (const sh of pulseShells) {
    if (!sh.active) continue;
    sh.life += dt; const k = sh.life / sh.dur;
    if (k >= 1) { sh.active = false; sh.mesh.visible = false; continue; }
    const e = 1 - Math.pow(1 - k, 2.4);
    sh.mesh.scale.setScalar(1.15 + e * 4.4);
    sh.mesh.material.uniforms.uFade.value = Math.pow(1 - k, 1.5) * (0.72 + 0.6 * bassFast) * 0.9;
  }
  // camera-facing core halo haze
  if (haloGlow) {
    haloGlow.position.set(0, 0.05, 0);
    haloGlow.quaternion.copy(camera.quaternion);
    const hs = 4.6 + bassFast * 1.3 + pulse * 1.6;
    haloGlow.scale.set(hs, hs, 1);
    haloGlow.material.uniforms.uAlpha.value = 0.10 + bassFast * 0.20 + pulse * 0.17;
  }

  // motion
  spinAcc += dt * (0.25 + (state.busy ? 2.2 : 0));
  core.rotation.y = spinAcc * 0.5; core.rotation.x = Math.sin(tAcc * 0.3) * 0.2;
  const cs = 1.0 + bassFast * 0.08 + pulse * 0.10 + (state.busy ? 0.03 * Math.sin(tAcc * 9.0) : 0);
  core.scale.setScalar(cs);
  shell.rotation.y = -spinAcc * 0.35; shell.rotation.z = tAcc * 0.07;
  shell.scale.setScalar(1.0 + bassS * 0.06);

  halo.rotation.y += dt * (0.10 + energyS * 0.55);
  {
    const R = 2.52;
    for (let i = 0; i < BAR_COUNT; i++) {
      const a = (i / BAR_COUNT) * Math.PI * 2;
      const v = spec[Math.floor(i / BAR_COUNT * BANDS) % BANDS];
      const vv = Math.pow(Math.min(1, v), 1.35);
      const h = 0.06 + vv * 0.92 * (1 + pulse * 0.20) + (state.busy ? 0.04 : 0);
      const x = Math.cos(a) * R, z = Math.sin(a) * R;
      dummy.position.set(x, 0, z); dummy.rotation.set(0, -a, 0); dummy.scale.set(1, h, 1); dummy.updateMatrix();
      haloMesh.setMatrixAt(i, dummy.matrix);
      dummy.position.set(x, 0, z); dummy.scale.set(1, -h, 1); dummy.updateMatrix();
      haloMesh.setMatrixAt(i + BAR_COUNT, dummy.matrix);
      bandColor(i / BAR_COUNT, tmpColor).multiplyScalar(0.20 + vv * 0.85 + pulse * 0.17);
      haloMesh.setColorAt(i, tmpColor); haloMesh.setColorAt(i + BAR_COUNT, tmpColor);
    }
    haloMesh.instanceMatrix.needsUpdate = true;
    if (haloMesh.instanceColor) haloMesh.instanceColor.needsUpdate = true;
  }

  ringSpin += dt * (state.playing ? 0.20 : 0.05);
  srcRing.grp.rotation.y = ringSpin; songRing.grp.rotation.y = -ringSpin * 1.3;
  srcRing.grp.position.y = 0.45 + Math.sin(tAcc * 0.4) * 0.08;
  songRing.grp.position.y = -0.25 + Math.cos(tAcc * 0.5) * 0.06;
  if (srcRingDirty) { window.__fillRing(srcRing, srcPeaks); srcRingDirty = false; }
  if (songRingDirty) { window.__fillRing(songRing, songPeaks); songRingDirty = false; }
  stars.rotation.y += dt * 0.006;
  floorRings.rotation.y -= dt * 0.02;
  for (const s of shafts) s.pivot.rotation.y += dt * (0.05 + energyS * 0.25);

  // camera: parallax + bass pulse
  camZ += ((8.7 - bassFast * 0.25 - pulse * 1.0 * 0.15) - camZ) * Math.min(1, dt * 3);
  camera.position.x += (mouseX * 0.75 - camera.position.x) * Math.min(1, dt * 2.2);
  camera.position.y += ((1.45 - mouseY * 0.35) - camera.position.y) * Math.min(1, dt * 2.2);
  camera.position.z = camZ;
  camera.lookAt(0, 0.05, 0);

  bloom.strength = 0.30 + energyS * 0.30 + bassS * 0.10 + pulse * 0.18;
  composer.render();
  window.__renderMs = Math.round((performance.now() - p0) * 100) / 100;
}
window.__setTier = (t) => { quality.tier = Math.max(0, Math.min(3, t | 0)); applyTier(); };
window.__getPerf = () => ({ fps: Math.round(window.__fps || 0), tier: quality.tier, dpr: quality.dpr, renderMs: window.__renderMs || 0, hidden: document.hidden, visibility: document.visibilityState });

// ============================================================ HUD
const ui = {};
function bindUI() {
  for (const id of ['url', 'btn-fetch', 'btn-open', 'modes', 'bpm', 'bars', 'status', 'status-text',
    'src-title', 'src-badges', 'src-sections', 'src-hint', 'btn-like', 'btn-dislike', 'taste',
    'mood-hint', 'moodpad', 'song-title', 'song-badges', 'song-hint', 'tracks',
    'lib-list', 'lib-hint', 'btn-lib-clear', 'dur',
    'chat-log', 'ask', 'btn-gen', 'btn-skills', 'btn-play', 'btn-stop', 'pos', 'time',
    'intensity', 'volume', 'btn-export', 'skills-modal', 'skills-backdrop', 'skills-body',
    'skills-count', 'btn-skills-close', 'btn-skills-reset', 'toast']) ui[id] = $(id);

  ui['btn-play'].onclick = () => cmd('toggle');
  ui['btn-stop'].onclick = () => cmd('stop');
  ui['btn-export'].onclick = () => cmd('export');
  ui['btn-open'].onclick = () => cmd('open');
  ui['btn-fetch'].onclick = () => { const u = ui.url.value.trim(); if (u) cmd('fetch', { url: u }); };
  ui.url.addEventListener('keydown', (e) => { if (e.key === 'Enter') ui['btn-fetch'].onclick(); });
  ui['btn-like'].onclick = () => cmd('rate', { rating: 1 });
  ui['btn-lib-clear'].onclick = () => cmd('lib_clear');
  ui['btn-dislike'].onclick = () => cmd('rate', { rating: -1 });

  ui.modes.querySelectorAll('.pill').forEach((p) => {
    p.onclick = () => { ui.modes.querySelectorAll('.pill').forEach((q) => q.classList.remove('active')); p.classList.add('active'); state.mode = p.dataset.mode; };
  });

  const gen = () => {
    const dur = Number(ui.dur.value) || 0;
    const payload = { text: ui.ask.value.trim(), mode: state.mode, bpm: Number(ui.bpm.value) || 0,
                      bars: Number(ui.bars.value) || 0,
                      duration_s: dur || (state.mode === 'mix' ? 60 : 0),
                      library_ids: (state.library || []).filter((r) => r.selected).map((r) => r.id) };
    cmd('generate', payload); ui.ask.value = '';
  };
  ui['btn-gen'].onclick = gen;
  ui.ask.addEventListener('keydown', (e) => { if (e.key === 'Enter') gen(); });

  let posDrag = false;
  ui.pos.addEventListener('pointerdown', () => { posDrag = true; });
  ui.pos.addEventListener('input', () => setFill(ui.pos));
  ui.pos.addEventListener('change', () => { posDrag = false; cmd('seek', { frac: Number(ui.pos.value) / 1000 }); });
  ui.intensity.addEventListener('input', () => { setFill(ui.intensity); cmd('intensity', { v: Number(ui.intensity.value) / 100 }); });
  ui.volume.addEventListener('input', () => { setFill(ui.volume); cmd('volume', { v: Number(ui.volume.value) / 100 }); });

  // skills modal
  ui['btn-skills'].onclick = () => { ui['skills-backdrop'].classList.remove('hidden'); ui['skills-modal'].classList.remove('hidden'); cmd('skills_refresh'); };
  ui['btn-skills-close'].onclick = () => { ui['skills-backdrop'].classList.add('hidden'); ui['skills-modal'].classList.add('hidden'); };
  ui['skills-backdrop'].onclick = ui['btn-skills-close'].onclick;
  ui['btn-skills-reset'].onclick = () => cmd('skills_reset');

  for (const el of [ui.intensity, ui.volume, ui.pos]) setFill(el);
  initMoodPad();
}

function setFill(el) {
  const min = Number(el.min || 0), max = Number(el.max || 100), v = Number(el.value);
  el.style.setProperty('--fill', `${((v - min) / (max - min)) * 100}%`);
}
function fmt(s) { s = Math.max(0, Math.floor(s || 0)); return `${Math.floor(s / 60)}:${String(s % 60).padStart(2, '0')}`; }

// ---- mood pad ----
const mood = { v: 0, a: 0, touched: false, dragging: false, lastSent: 0 };
function initMoodPad() {
  const c = ui.moodpad, ctx = c.getContext('2d');
  const draw = () => {
    const w = c.width, h = c.height;
    ctx.clearRect(0, 0, w, h);
    const quads = [
      [0, 0, w / 2, h / 2, 'rgba(120, 40, 200, 0.55)', 'rgba(60, 20, 120, 0.25)'],   // angry/dark top-left
      [w / 2, 0, w / 2, h / 2, 'rgba(255, 170, 60, 0.5)', 'rgba(60, 140, 170, 0.3)'], // euphoric top-right
      [0, h / 2, w / 2, h / 2, 'rgba(40, 60, 160, 0.5)', 'rgba(20, 30, 80, 0.3)'],   // melancholic bottom-left
      [w / 2, h / 2, w / 2, h / 2, 'rgba(60, 200, 170, 0.42)', 'rgba(30, 90, 90, 0.25)'], // content bottom-right
    ];
    for (const [x, y, ww, hh, c1, c2] of quads) {
      const g = ctx.createRadialGradient(x + ww / 2, y + hh / 2, 4, x + ww / 2, y + hh / 2, Math.max(ww, hh) * 0.7);
      g.addColorStop(0, c1); g.addColorStop(1, c2);
      ctx.fillStyle = g; ctx.fillRect(x, y, ww, hh);
    }
    ctx.strokeStyle = 'rgba(255,255,255,0.14)'; ctx.lineWidth = 1;
    ctx.beginPath(); ctx.moveTo(w / 2, 0); ctx.lineTo(w / 2, h); ctx.moveTo(0, h / 2); ctx.lineTo(w, h / 2); ctx.stroke();
    ctx.fillStyle = 'rgba(233,240,250,0.72)'; ctx.font = '600 18px -apple-system, Helvetica, Arial';
    ctx.textAlign = 'left'; ctx.fillText('angry · dark', 12, 26); ctx.fillText('melancholic', 12, h - 12); ctx.textAlign = 'left';
    ctx.textAlign = 'right'; ctx.fillText('euphoric', w - 12, 26); ctx.fillText('content', w - 12, h - 12);
    const x = (mood.v + 1) / 2 * w, y = (1 - mood.a) / 2 * h;
    const g2 = ctx.createRadialGradient(x, y, 0, x, y, 26);
    g2.addColorStop(0, 'rgba(255,255,255,0.95)'); g2.addColorStop(0.35, 'rgba(255,93,200,0.85)'); g2.addColorStop(1, 'rgba(255,60,200,0)');
    ctx.fillStyle = g2; ctx.beginPath(); ctx.arc(x, y, 26, 0, Math.PI * 2); ctx.fill();
    ctx.strokeStyle = '#fff'; ctx.lineWidth = 3; ctx.beginPath(); ctx.arc(x, y, 9, 0, Math.PI * 2); ctx.stroke();
    ui['mood-hint'].textContent = mood.touched ? `v ${mood.v.toFixed(2)} · a ${mood.a.toFixed(2)}` : 'auto';
  };
  const set = (e) => {
    const r = c.getBoundingClientRect();
    mood.v = Math.max(-1, Math.min(1, ((e.clientX - r.left) / r.width) * 2 - 1));
    mood.a = Math.max(-1, Math.min(1, 1 - ((e.clientY - r.top) / r.height) * 2));
    mood.touched = true;
    draw();
    const now = performance.now();
    if (now - mood.lastSent > 140 || e.type === 'pointerup') { mood.lastSent = now; cmd('mood', { v: mood.v, a: mood.a }); }
  };
  c.addEventListener('pointerdown', (e) => { mood.dragging = true; c.setPointerCapture(e.pointerId); set(e); });
  c.addEventListener('pointermove', (e) => { if (mood.dragging) set(e); });
  c.addEventListener('pointerup', (e) => { mood.dragging = false; set(e); });
  mood.draw = draw;
  draw();
}

// ---- chat log / toast / skills modal ----
function classify(text) {
  if (/^→/.test(text)) return 'user';
  if (/^✓/.test(text)) return 'ok';
  if (/^✗|failed|error/i.test(text)) return 'err';
  if (/^SKILLS/i.test(text)) return 'skill';
  if (/^\s+·/.test(text)) return 'agent';
  return 'sys';
}
function onLog(text) {
  if (!ui['chat-log']) return;
  const div = document.createElement('div');
  div.className = 'line ' + classify(text); div.textContent = text;
  ui['chat-log'].appendChild(div);
  while (ui['chat-log'].children.length > 400) ui['chat-log'].removeChild(ui['chat-log'].firstChild);
  ui['chat-log'].scrollTop = ui['chat-log'].scrollHeight;
  const learned = text.match(/new style learned:\s*(.+)$/i);
  if (learned) toast('🧬 New style learned: ' + learned[1]);
  const song = text.match(/^✓ SONG:\s*(.+)$/);
  if (song) toast('✓ Song ready: ' + song[1]);
}
let toastTimer = null;
function toast(text) {
  const el = ui.toast || $('toast');
  el.textContent = text.length > 120 ? text.slice(0, 117) + '…' : text;
  el.classList.add('show');
  clearTimeout(toastTimer); toastTimer = setTimeout(() => el.classList.remove('show'), 3800);
}
function onSkills(json) {
  let rows; try { rows = JSON.parse(json); } catch (e) { return; }
  rows.sort((a, b) => (a.source === 'learned' ? 0 : 1) - (b.source === 'learned' ? 0 : 1) || a.kind.localeCompare(b.kind));
  const body = ui['skills-body']; body.innerHTML = '';
  for (const r of rows) {
    const d = document.createElement('div');
    d.className = 'skill' + (r.source === 'learned' ? ' learned' : '');
    const id = document.createElement('div'); id.className = 'id'; id.textContent = r.name || r.id;
    const meta = document.createElement('div'); meta.className = 'meta';
    for (const [txt, cls] of [[r.kind, 'k'], [r.source === 'learned' ? 'learned' : 'builtin', r.source === 'learned' ? 'learned' : 'builtin'],
      [r.status, r.status], [r.observations ? `${r.observations} obs` : 'v1', ''], [r.parent ? 'parent: ' + r.parent.replace('genre.', '') : '', '']]) {
      if (!txt) continue;
      const s = document.createElement('span'); s.className = 'chip ' + cls; s.textContent = txt; meta.appendChild(s);
    }
    d.appendChild(id); d.appendChild(meta); body.appendChild(d);
  }
  const learned = rows.filter((r) => r.source === 'learned').length;
  ui['skills-count'].textContent = `${learned} learned · ${rows.length - learned} builtin`;
}

// ---- state → HUD + 3D ----
let lastTracksKey = '', lastSrcKey = '';
function applyState(st) {
  state.playing = st.playing; state.position = st.position; state.loop = st.loop;
  state.spectrum = st.spectrum || state.spectrum; state.busy = st.busy; state.profile = st.profile; state.llm = st.llm || state.llm;
  window.__cyberdj_state = st; window.__cyberdj_ready = true;

  ui['btn-play'].textContent = st.playing ? '⏸' : '▶';
  ui['btn-play'].classList.toggle('playing', !!st.playing);
  if (document.activeElement !== ui.pos) {
    ui.pos.value = st.loop > 0 ? Math.round(st.position / st.loop * 1000) : 0; setFill(ui.pos);
  }
  ui.time.textContent = fmt(st.position) + ' / ' + fmt(st.loop);
  ui.status.classList.toggle('busy', !!st.busy);
  ui['status-text'].textContent = (st.busy ? 'GENERATING · ' : '') + (st.llm.model || 'llm') + (st.playing ? ' · PLAYING' : ' · READY');
  ui['btn-gen'].disabled = !!st.busy;
  ui.taste.textContent = `👍 ${st.profile.likes} · 👎 ${st.profile.dislikes}`;

  // mood pad echo when changed elsewhere (e.g. reset)
  if (!mood.dragging && st.mood && (st.mood.touched !== mood.touched)) {
    mood.v = st.mood.v; mood.a = st.mood.a; mood.touched = st.mood.touched; mood.draw && mood.draw();
  }

  // -- source card --
  const s = st.source;
  if (!s) {
    if (lastSrcKey !== '') {
      lastSrcKey = '';
      ui['src-title'].textContent = 'Drop in a track'; ui['src-badges'].innerHTML = ''; ui['src-sections'].innerHTML = '';
      ui['src-hint'].textContent = 'no track loaded'; srcPeaks = null; srcRingDirty = true;
    }
  } else {
    const key = s.title + '|' + s.bpm + '|' + s.camelot + '|' + (s.sections || []).length;
    if (key !== lastSrcKey) {
      lastSrcKey = key;
      ui['src-title'].textContent = s.title || 'source';
      ui['src-hint'].textContent = `${Math.round(s.duration || 0)}s analysed`;
      ui['src-badges'].innerHTML = [['bpm', `${Math.round(s.bpm)} BPM`, ''], ['key', `${s.tonic} ${s.mode.toUpperCase()}`, 'vio'],
        ['camelot', s.camelot, 'mag'], ['lufs', `${s.lufs} LUFS`, ''], ['swing', `swing ${Number(s.swing).toFixed(2)}`, ''],
        ['density', `${Number(s.density).toFixed(1)}/s`, ''], ['mood', `v ${s.mood ? s.mood.valence.toFixed(2) : '—'} · a ${s.mood ? s.mood.arousal.toFixed(2) : '—'}`, 'lime']]
        .map(([k, v, c]) => `<span class="badge ${c}">${v}</span>`).join('');
      ui['src-sections'].innerHTML = (s.sections || []).map((x) => `<span class="sec ${x.label}">${x.label} · ${Math.round(x.end - x.start)}s</span>`).join('');
      srcPeaks = s.peaks; srcRingDirty = true;
    }
  }

  // -- library (multi-select) --
  const lib = st.library || [];
  state.library = lib;
  const libKey = lib.map((r) => r.id + (r.selected ? '1' : '0') + (r.bpm || '')).join('|');
  if (libKey !== state.__libKey) {
    state.__libKey = libKey;
    const box = ui['lib-list']; box.innerHTML = '';
    const nsel = lib.filter((r) => r.selected).length;
    ui['lib-hint'].textContent = nsel ? `${nsel} selected — pick MIX + a duration, then GENERATE` :
      'Fetch a link or open a file — songs land here. Tick several → MIX.';
    for (const r of lib) {
      const row = document.createElement('div'); row.className = 'lib-row' + (r.selected ? ' sel' : '');
      const bx = document.createElement('span'); bx.className = 'box';
      const t = document.createElement('span'); t.className = 't'; t.textContent = r.title; t.title = r.title;
      const bd = document.createElement('span'); bd.className = 'badges';
      if (r.bpm) {
        const b1 = document.createElement('span'); b1.className = 'mini hot'; b1.textContent = `${Math.round(r.bpm)} BPM`;
        const b2 = document.createElement('span'); b2.className = 'mini'; b2.textContent = r.camelot || '';
        const b3 = document.createElement('span'); b3.className = 'mini'; b3.textContent = `${Math.round(r.duration || 0)}s`;
        bd.append(b1, b2, b3);
      } else {
        const b0 = document.createElement('span'); b0.className = 'mini'; b0.textContent = 'unanalysed';
        bd.append(b0);
      }
      const x = document.createElement('button'); x.className = 'x'; x.textContent = '✕'; x.title = 'remove';
      x.onclick = (e) => { e.stopPropagation(); cmd('lib_remove', { id: r.id }); };
      row.onclick = () => cmd('lib_toggle', { id: r.id, on: !r.selected });
      row.ondblclick = () => cmd('lib_load', { id: r.id });
      row.append(bx, t, bd, x); box.appendChild(row);
    }
  }

  // -- song card --
  const g = st.song;
  if (g) {
    ui['song-title'].textContent = g.title || 'song';
    const key = (g.title || '') + '|' + (g.tracks || []).join(',');
    ui['song-hint'].textContent = `${Math.round(g.duration || 0)}s loop`;
    const badges = [['bpm', `${g.bpm || '?'} BPM`, ''], ['key', `${g.key || ''}`, 'vio'], ['camelot', g.camelot || '', 'mag']];
    ui['song-badges'].innerHTML = badges.map(([k, v, c]) => `<span class="badge ${c}">${v}</span>`).join('');
    if (key !== lastTracksKey) {
      lastTracksKey = key; songPeaks = g.peaks; songRingDirty = true;
      const box = ui.tracks; box.innerHTML = '';
      (g.tracks || []).forEach((name, i) => {
        const row = document.createElement('div'); row.className = 'track';
        const nm = document.createElement('span'); nm.className = 'name'; nm.textContent = name;
        const sl = document.createElement('input'); sl.type = 'range'; sl.min = 0; sl.max = 200; sl.value = 100;
        const val = document.createElement('span'); val.className = 'val'; val.textContent = '1.00';
        const mute = document.createElement('button'); mute.className = 'mute'; mute.textContent = 'M';
        let prev = 100;
        sl.addEventListener('input', () => { const v = Number(sl.value); val.textContent = (v / 100).toFixed(2); setFill(sl); cmd('trim', { index: i, value: v / 100 }); });
        mute.onclick = () => { const on = mute.classList.toggle('on'); sl.value = on ? 0 : prev; if (!on) sl.value = prev; const v = Number(sl.value); val.textContent = (v / 100).toFixed(2); setFill(sl); cmd('trim', { index: i, value: v / 100 }); };
        sl.addEventListener('pointerup', () => { prev = Number(sl.value) || prev; });
        setFill(sl);
        row.append(nm, sl, val, mute); box.appendChild(row);
      });
    }
  }
}

// ============================================================ bridge / demo
function connectBridge() {
  if (DEMO) { startDemo(); return; }
  new QWebChannel(qt.webChannelTransport, (ch) => {
    backend = ch.objects.backend;
    window.backend = backend;
    if (ui['chat-log']) ui['chat-log'].innerHTML = '';
    backend.state.connect((s) => { try { applyState(JSON.parse(s)); } catch (e) { console.error(e); } });
    backend.log.connect(onLog);
    backend.skills.connect(onSkills);
    for (const [a, p] of pending.splice(0)) backend.cmd(a, JSON.stringify(p));
    backend.cmd('hello', '{}');
  });
}

let demoLogged = false;
function startDemo() {
  window.__cyberdj_ready = true;
  if (!demoLogged) {
    demoLogged = true;
    ['CyberDJ demo scene — no backend connected (browser preview mode).',
     'ANALYSIS: 124 BPM (conf 0.80) · A minor 8A (conf 0.38) · swing 0.00 · density 5.0/s · centroid 1459 Hz · LUFS −14.5 · sections [drop, outro]',
     'SKILLS: LEARNED — new style learned: Learned style · 120 BPM · A minor · near Jazz (nearest genre.jazz @ 1.97)',
     '→ [remix] remix this into a laid-back house groove with my own beat under it',
     '  · llm reply (3108 chars, js=True sidecar=True)', '  · compiled: tracks=[kick, clap, bass, hats, keys] assets=25',
     '  · listen_back: ok', '✓ SONG: Golden Hour House · 120 BPM · A major (11B) · tracks [source, kick, snare, hats, bass, keys, pad, vibraphone, brass]',
     '  listen-back bpm: PASS — target 120 BPM, heard 119.7 BPM (folded)', '  listen-back key: PASS — chords say A major (11B, 4 chords) — same_key',
     '  listen-back loudness: PASS — integrated loudness −15.0 LUFS', '  listen-back duration: PASS — rendered 17.6s, expected ~17.5s',
     'SKILLS (from output): learned — new style learned: Learned style · 120 BPM · A minor · near Jazz'].forEach((t) => onLog(t));
    onSkills(JSON.stringify([
      { id: 'learned.style-20261231-1750', name: 'Learned style · 120 BPM · A minor · near Jazz', kind: 'learned_style', source: 'learned', status: 'provisional', observations: 1, parent: 'genre.jazz' },
      { id: 'genre.house', name: 'House', kind: 'genre', source: 'builtin', status: 'builtin', observations: 0, parent: '' },
      { id: 'genre.techno', name: 'Techno', kind: 'genre', source: 'builtin', status: 'builtin', observations: 0, parent: '' },
      { id: 'remix.chop_and_rearrange', name: 'Chop & rearrange', kind: 'remix', source: 'builtin', status: 'builtin', observations: 0, parent: '' },
      { id: 'engineering.mix_balance_and_gain', name: 'Mix balance', kind: 'engineering', source: 'builtin', status: 'builtin', observations: 0, parent: '' },
      { id: 'dj.harmonic_and_energy_mixing', name: 'Harmonic mixing', kind: 'dj', source: 'builtin', status: 'builtin', observations: 0, parent: '' },
    ]));
  }
  const peaks = Array.from({ length: 256 }, (_, i) => 0.25 + 0.55 * Math.abs(Math.sin(i * 0.11) * Math.sin(i * 0.037 + 1)) * (0.6 + 0.4 * Math.sin(i * 0.5)));
  const demoState = () => {
    const tt = performance.now() / 1000;
    const beatLen = 60 / 124, ph = (tt % beatLen) / beatLen;
    const kickE = Math.pow(Math.max(0, 1 - ph), 2.4);
    const spectrum = Array.from({ length: BANDS }, (_, i) => {
      const base = Math.max(0, 0.80 - i / 60) * (0.28 + 0.55 * Math.pow(Math.abs(Math.sin(tt * (2.2 + i * 0.05) + i * 0.7)), 1.6)) + 0.05;
      const kick = i < 12 ? kickE * (1 - i / 14) * 1.05 : 0;
      return Math.min(1, (i < 12 ? base * 0.5 : base) + kick);
    });
    applyState({
      playing: true, position: (tt % 17.6), loop: 17.6, spectrum, busy: false,
      source: { title: 'source.wav (YouTube)', bpm: 119.7, tonic: 'A', mode: 'major', camelot: '11B', lufs: -12.9, swing: 0.18, density: 4.6,
        centroid: 2140, duration: 19, mood: { valence: -0.2, arousal: 0.7 }, peaks,
        sections: [{ label: 'intro', start: 0, end: 4 }, { label: 'verse', start: 4, end: 11 }, { label: 'drop', start: 11, end: 17 }, { label: 'outro', start: 17, end: 19 }] },
      song: { title: 'Golden Hour House', bpm: 120, key: 'A major', camelot: '11B', duration: 17.6, peaks: peaks.map((p) => Math.abs(Math.sin(p * 9)) * 0.8),
        tracks: ['srcBed', 'kick', 'hats', 'snare', 'bass', 'srcHook', 'keys', 'pad', 'brass'], trims: [] },
      mood: { v: -0.2, a: 0.4, touched: true }, profile: { likes: 3, dislikes: 1 }, busy: false, llm: { model: 'demo', protocol: 'demo' },
    });
  };
  setInterval(demoState, 60); demoState();
}
function demoCmd(action, payload) {
  if (action === 'toggle') { state.playing = !state.playing; }
  if (action === 'seek') { state.position = payload.frac * state.loop; }
  if (action === 'generate') { onLog('→ [' + payload.mode + '] ' + (payload.text || 'generate')); toast('(demo) generation requested'); }
  if (action === 'mood') { mood.v = payload.v; mood.a = payload.a; mood.touched = true; }
  if (action === 'rate') onLog('Rated current track ' + (payload.rating > 0 ? '👍' : '👎'));
}

// ============================================================ boot
bindUI();
try { init3D(); } catch (e) { console.error('3D init failed', e); document.body.classList.add('no3d'); }
connectBridge();
