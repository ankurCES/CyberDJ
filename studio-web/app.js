import { Stage, rgb } from './ascii.js';
import { Player, LANES } from './sound.js';

const $ = (id) => document.getElementById(id);
const el = (tag, props = {}, ...kids) => { const n = Object.assign(document.createElement(tag), props); n.append(...kids); return n; };
const TAPES = ['#ff8a7a', '#8fd3ff', '#ffc857', '#c9b0ff', '#ff9fd0', '#7fe7dc', '#ffae5c', '#d5e48a'];      // one colour per song
const MADE = { beat: '#f4ecd0', bass: '#e3d9b4', chops: '#fff8e0' };                                          // parts CyberDJ plays
const LABEL = { voice: 'Voice', music: 'Music', drums: 'Old drums', beat: 'New beat', bass: 'New bass', chops: 'Voice chops' };
const BUSY = { new: 'Waiting', fetching: 'Fetching from YouTube', queued: 'Waiting its turn', listening: 'Listening for beat and key', separating: 'Lifting out the voice' };

let state = { tracks: [], moods: [], browsers: [], playlists: [] }, picks = [], mix = null, mood = null, seed = 0, twists = 0, push = 1, mixing = false, poll;
const player = new Player(), stage = new Stage($('stage'));
window.cyberdj = { player, stage, get mix() { return mix; } };

async function api(path, body) {
  const r = await fetch('/api/' + path, body === undefined ? {} : { method: 'POST', headers: { 'X-CyberDJ': '1' }, body: body instanceof Blob ? body : JSON.stringify(body) }).catch(() => { throw new Error('CyberDJ has stopped. Start it again with “make ui”.'); });
  const d = await r.json(); if (!r.ok) throw new Error(d.error || 'That did not work.'); return d;
}
function say(text, ms = 4200) { $('toast').textContent = text; $('toast').classList.add('on'); clearTimeout(say.t); say.t = setTimeout(() => $('toast').classList.remove('on'), ms); }
const tryTo = (fn) => async (...a) => { try { return await fn(...a); } catch (e) { say(e.message, 7000); } };
player.onerror = (e) => say(e.message, 7000);

// ---------------------------------------------------------------- songs
const short = (t) => t.replace(/\s*[([|].*$/, '').replace(/\s+-\s+(official|audio|video|lyric).*$/i, '').trim() || t;
const tapeOf = (id) => { const i = mix?.songs.findIndex((s) => s.id === id) ?? -1; return i >= 0 ? TAPES[i % TAPES.length] : null; };
const tape = (i) => TAPES[i % TAPES.length];

async function refresh() {
  state = await api('state'); clearTimeout(poll);
  if (state.tracks.some((t) => BUSY[t.state])) poll = setTimeout(tryTo(refresh), 1000);
  picks = picks.filter((id) => state.tracks.some((t) => t.id === id)); drawSongs(); drawMoods();
}
function drawSongs() {
  const q = $('find').value.trim().toLowerCase(), list = $('songs'), had = document.activeElement?.dataset?.id, top = list.scrollTop;
  $('find').hidden = state.tracks.length < 10; $('clear').hidden = !picks.length;
  list.replaceChildren(...state.tracks.filter((t) => !q || (t.title + ' ' + t.by).toLowerCase().includes(q)).map((t) => {
    const ready = t.state === 'ready', on = picks.includes(t.id), colour = tapeOf(t.id);
    const b = el('button', { className: 'song', title: t.title, onclick: () => { if (!ready) return; picks = on ? picks.filter((x) => x !== t.id) : [...picks, t.id]; drawSongs(); drawMoods(); } }, el('i'), el('b', { textContent: short(t.title) }), el('small', { textContent: ready ? `${t.bpm} BPM, ${t.key}` : t.error || BUSY[t.state] || '' }));
    b.dataset.id = t.id; b.setAttribute('aria-pressed', on); if (!ready) b.setAttribute('aria-disabled', true); if (colour) b.style.setProperty('--tape', colour);
    const li = el('li', {}, b); if (t.state === 'failed') li.append(el('button', { className: 'quiet retry', textContent: 'Retry', onclick: tryTo(async () => { await api('retry', { id: t.id }); await refresh(); }) }));
    li.append(el('button', { className: 'quiet', textContent: 'Remove', ariaLabel: `Remove ${t.title}`, onclick: tryTo(async () => { await api('remove', { id: t.id }); await refresh(); }) })); return li;
  }));
  list.scrollTop = top; if (had) list.querySelector(`[data-id="${CSS.escape(had)}"]`)?.focus();
  const m = state.more; $('more').hidden = !m; if (m) $('more').textContent = `Add 25 more from ${m.title}`;
  const t = state.taste; $('taste').replaceChildren(); if (!t) return;
  const [a, b] = t.bpm; $('taste').append('Your taste so far: ', el('strong', { textContent: a === b ? `${a} BPM` : `${a} to ${b} BPM` }), `, ${t.minor > 65 ? 'mostly minor keys' : t.minor < 35 ? 'mostly major keys' : 'major and minor'}, ${t.swing > 45 ? 'heavy swing' : t.swing > 15 ? 'a little swing' : 'straight timing'}. Suits `, el('strong', { textContent: t.beats.slice(0, 2).join(' and ') }), ' beats.');
}
function drawMoods() {
  const ready = state.tracks.filter((t) => t.state === 'ready').length, n = picks.length, waiting = state.tracks.length - ready;
  $('ask').textContent = !state.tracks.length ? 'Add a playlist to start.' : !ready ? 'Listening to your songs. The first is ready in a few seconds.' : n ? `Mix ${n === 1 ? 'this song' : `these ${n} songs`} for` : `Pick songs, or let CyberDJ choose${waiting ? ` from the ${ready} ready` : ''}, for`;
  $('mood-row').replaceChildren(...state.moods.map((m) => { const b = el('button', { textContent: m.name, disabled: !ready || mixing, onclick: () => start(m.id, { fresh: true }) }); b.setAttribute('aria-pressed', mood === m.id); return b; }));
}

// ---------------------------------------------------------------- the set
const start = tryTo(async (m, { fresh = false, reseed = false } = {}) => {
  if (fresh) { seed = mood === m ? seed + 1 : 0; push = 1; } if (reseed) seed++; twists = 0; mixing = true; mood = m; drawMoods();
  try { const was = mix, pos = player.pos; mix = await api('mix', { mood: m, ids: picks, seed, push }); player.load(mix); $('pump').value = player.set.pump; if (!fresh && !reseed && was) player.pos = Math.min(pos, player.length - 1); } finally { mixing = false; drawMoods(); }
  for (const id of ['mat', 'bench', 'transport']) $(id).hidden = false; drawSongs(); drawSet(); player.play();
});
function drawSet() {
  shown = -1; $('tape').replaceChildren(...mix.sections.map((s, i) => {
    const v = mix.songs[s.voice.song], m = mix.songs[s.music.song], [a, b] = s.bpm, sec = el('div', { className: 'sec' }); sec.style.setProperty('--bars', s.bars);
    sec.append(el('button', { className: 'go', title: `Play from ${s.name}`, onclick: () => player.play(mix.grid[s.beat]) }, s.name, ...(i && Math.round(a) === Math.round(b) ? [] : [el('small', { textContent: Math.round(a) === Math.round(b) ? Math.round(b) : `${Math.round(a)} to ${Math.round(b)}` })])));
    for (const lane of LANES) {
      const name = lane === 'voice' ? short(v.title) : lane === 'music' || lane === 'drums' ? short(m.title) : lane === 'beat' ? mix.beats[s.beat_of].style : lane === 'bass' ? 'Bass' : 'Chops';
      const c = el('button', { className: 'cell', textContent: name, title: `${LABEL[lane]}: ${name}` }); c.style.setProperty('--tape', MADE[lane] || tape(lane === 'voice' ? s.voice.song : s.music.song));
      if (lane === 'music' && s.out) { const t = el('span', { className: 'tail' }); t.style.width = `${100 * s.out.bars / s.bars}%`; t.style.setProperty('--was', tape(s.out.song)); c.prepend(t); }
      const show = () => { c.setAttribute('aria-pressed', s.on.includes(lane)); c.setAttribute('aria-label', `${LABEL[lane]} in ${s.name}: ${name}`); };
      c.onclick = () => { s.on = s.on.includes(lane) ? s.on.filter((x) => x !== lane) : [...s.on, lane]; show(); player.graph?.refresh(); }; show(); sec.append(c);
    }
    return sec;
  }), el('div', { id: 'head' }));
}
$('lanes').append(...LANES.map((l) => { const r = el('input', { type: 'range', min: 0, max: 1.4, step: .01, value: player.set.level[l], ariaLabel: `${LABEL[l]} volume`, oninput: () => { player.set.level[l] = +r.value; player.graph?.refresh(); } }); return el('label', {}, LABEL[l], r); }));

const why = (s) => {
  const line = (i) => { const x = mix.songs[i], d = Math.round(100 * (x.to / x.bpm - 1)), k = x.shift; return `${short(x.title)} ${Math.abs(d) < 1 ? 'keeps its tempo' : `${d > 0 ? 'sped up' : 'slowed'} ${Math.abs(d)}%`}${k ? `, ${k > 0 ? 'up' : 'down'} ${Math.abs(k)} semitone${Math.abs(k) > 1 ? 's' : ''}` : ''}`; };
  const a = s.voice.song, b = s.music.song; return (a === b ? line(a) : `${line(a)}. ${line(b)}`) + '. ' + ({ blend: 'The last song fades out underneath.', echo: 'The last voice echoes into this part.', filter: 'The music opens up through a filter.', build: 'Building to the drop.' }[s.move] || '');
};
let shown = -1;
function showPart(i) {
  if (i === shown) return; shown = i; const s = mix.sections[i], song = (k) => { const n = el('span', { textContent: short(mix.songs[k].title) }); n.style.setProperty('--tape', tape(k)); return n; };
  const title = el('div', { className: 'title' }, song(s.on.includes('voice') ? s.voice.song : s.music.song)); if (s.on.includes('voice') && s.voice.song !== s.music.song) title.append(el('em', { textContent: 'over' }), song(s.music.song));
  $('now').replaceChildren(title, el('p', { textContent: why(s) })); document.querySelectorAll('.sec').forEach((n, k) => n.classList.toggle('here', k === i)); drawPads(s);
  const n = document.querySelectorAll('.sec')[i], box = $('scroll'); if (n.offsetLeft < box.scrollLeft || n.offsetLeft + n.offsetWidth > box.scrollLeft + box.clientWidth) box.scrollTo({ left: n.offsetLeft - 40, behavior: 'smooth' });
}
let pads = [];
function drawPads(s) {
  const b = mix.beats[s.beat_of]; $('beat-name').replaceChildren(`${b.style} beat`, el('small', { textContent: `under ${short(mix.songs[s.beat_of].title)}` })); pads = [];
  $('pads').replaceChildren(...['kick', 'snare', 'hat', 'perc'].flatMap((r) => [el('span', { textContent: { kick: 'Kick', snare: 'Snare', hat: 'Hat', perc: 'Perc' }[r] }), ...b[r].map((_, i) => {
    const p = el('button', { className: 'pad' + (i % 8 < 4 ? ' q' : ''), ariaLabel: `${r} step ${i + 1}` }), show = () => { p.setAttribute('aria-pressed', b[r][i] > 0); p.style.setProperty('--v', `${30 + 70 * b[r][i]}%`); };
    p.onclick = () => { b[r][i] = b[r][i] ? 0 : .85; if (i < 8 || r === 'hat') b.fill[r][i] = b[r][i]; show(); }; show(); (pads[i] ||= []).push(p); return p; })]));
}

// ---------------------------------------------------------------- controls
$('add').onsubmit = tryTo(async (e) => { e.preventDefault(); const url = $('link').value.trim(); if (!url) return $('link').focus(); await bring(url); $('link').value = ''; });
async function bring(url, start = 1) { say('Reading the playlist…', 60000); const r = await api('playlist', { url, start }); say(r.new ? `Added ${r.new} song${r.new > 1 ? 's' : ''} from ${r.title}.` : r.found ? 'Those songs are already here.' : 'No songs between 1 and 10 minutes long in there.'); await refresh(); }
$('more').onclick = tryTo(() => bring(state.more.url, state.more.start));
$('files').onchange = tryTo(async (e) => { const fs = [...e.target.files]; e.target.value = ''; for (const f of fs) { say(`Adding ${f.name}…`, 60000); await api('upload?name=' + encodeURIComponent(f.name), f); await refresh(); } say(`Added ${fs.length} file${fs.length > 1 ? 's' : ''}.`); });
$('find').oninput = drawSongs; $('clear').onclick = () => { picks = []; drawSongs(); drawMoods(); };
$('connect').onclick = () => { account(); $('account').showModal(); };
function account(note) {
  const box = $('account-body'), pick = tryTo(async (b) => { box.replaceChildren(el('p', { textContent: `Asking YouTube through ${b.name}. Your Mac may ask permission to read its saved session.` })); try { state.playlists = (await api('signin', { browser: b.id })).playlists; state.browser = b.id; account(); } catch (e) { state.playlists = []; account(e.message); } });
  if (state.playlists.length) box.replaceChildren(el('p', { textContent: 'Choose a playlist to bring in.' }), el('div', { className: 'choices' }, ...state.playlists.map((p) => el('button', { textContent: p.title, onclick: tryTo(async () => { $('account').close(); await bring(p.url); }) })), el('button', { className: 'quiet', textContent: 'Disconnect YouTube', onclick: tryTo(async () => { await api('signout', {}); state.playlists = []; state.browser = null; account(); }) })));
  else box.replaceChildren(el('p', { textContent: note || 'Which browser are you signed in to YouTube with? CyberDJ reads that sign-in on this Mac to list your playlists. It is not stored or sent anywhere except YouTube.' }), el('div', { className: 'choices' }, ...state.browsers.map((b) => el('button', { textContent: b.name, onclick: () => pick(b) }))));
}
$('play').onclick = () => player.toggle();
$('loop').onclick = () => { player.loop = !player.loop; $('loop').setAttribute('aria-pressed', player.loop); };
$('twist').onclick = tryTo(async () => { const id = mix.id, d = await api('twist', { id, seed: ++twists }); if (mix.id !== id) return; mix.beats = d.beats; d.sections.forEach((s, i) => Object.assign(mix.sections[i], { chops: s.chops })); drawSet(); });
$('reshuffle').onclick = () => start(mood, { reseed: true });
for (const [id, k] of [['slower', 1 / 1.05], ['faster', 1.05]]) $(id).onclick = async () => { const was = push, to = mix.songs[0].to; push = Math.min(1.25, Math.max(.8, push * k)); await start(mood); if (mix.songs[0].to === to) { push = was; say('That is as far as these songs stretch and still sound like themselves.'); } };
for (const [id, scale] of [['swing', 1], ['pump', 1], ['echo', .01]]) { $(id).value = player.set[id] / scale; $(id).oninput = (e) => { player.set[id] = e.target.value * scale; player.graph?.refresh(); }; }
for (const [id, like] of [['like', true], ['skip', false]]) $(id).onclick = tryTo(async () => { state.taste = (await api('rate', { id: mix.id, like })).taste; drawSongs(); say(like ? 'Noted. Beats like these will come up more often.' : 'Noted. Beats like these will come up less often.'); });
$('save').onclick = tryTo(async () => {
  const b = $('save'); b.disabled = true; try { const blob = await player.bounce((p) => { b.textContent = p < 1 ? `Saving ${Math.round(p * 100)}%` : 'Writing file'; }); const a = el('a', { href: URL.createObjectURL(blob), download: `CyberDJ ${state.moods.find((m) => m.id === mood).name} - ${mix.songs.map((s) => short(s.title)).slice(0, 3).join(' x ')}.wav`.replace(/[/\\:]/g, '-') }); a.click(); setTimeout(() => URL.revokeObjectURL(a.href), 30000); say('Saved to your downloads.'); } finally { b.disabled = false; b.textContent = 'Save as WAV'; }
});
player.onchange = () => { const p = $('play'); p.className = player.waiting ? 'wait' : player.playing ? 'on' : ''; p.setAttribute('aria-label', player.playing ? 'Pause' : 'Play'); };
addEventListener('keydown', (e) => { if (e.code === 'Space' && mix && !e.target.closest('button,input,dialog')) { e.preventDefault(); player.toggle(); } });
addEventListener('dragover', (e) => e.preventDefault()); addEventListener('drop', (e) => { e.preventDefault(); if (e.dataTransfer.files.length) $('files').onchange({ target: { files: e.dataTransfer.files } }); });

// ---------------------------------------------------------------- drawing
const clock = (t) => `${Math.floor(t / 60)}:${String(Math.floor(t % 60)).padStart(2, '0')}`;
const INK = { kick: rgb('#ffd05a'), snare: rgb('#fff3d6'), hat: rgb('#bfeee0'), perc: rgb('#ffb27a'), bass: rgb('#ffd05a') }, IDLE = [0, 3, 7, 10];
const inks = TAPES.map(rgb); let last = 0;
function near(now) { // sung notes around the playhead, in song time
  const out = [], g = player.graph || { time: (n) => { const b = Math.min(mix.grid.length - 2, n >> 2); return mix.grid[b] + (mix.grid[b + 1] - mix.grid[b]) * (n / 4 - b); } }, i = player.at(now);
  for (const k of [i - 1, i, i + 1]) { const s = mix.sections[k]; if (!s) continue; const on = s.on.includes('voice'); for (const [st, len, midi] of s.notes) { const t = g.time(s.beat * 4 + st); if (t > now + 5.2 || t < now - 3) continue; out.push({ t, end: g.time(s.beat * 4 + st + len) - .03, midi, color: inks[s.voice.song % inks.length], on }); } }
  return out.filter((n) => n.on);
}
function draw(ms) {
  requestAnimationFrame(draw); const dt = (ms - last) / 1000, live = player.playing && !player.waiting; if (dt < (live ? .0135 : .045)) return; last = ms; const d = Math.min(.05, dt);   // 60 fps playing, 20 idle
  if (!mix) { stage.frame(d, { chord: IDLE, tint: inks[Math.floor(ms / 6000) % 4], level: .25, speed: .45 }); return; }
  const now = player.now, i = player.at(now), s = mix.sections[i], beat = (now - mix.grid[s.beat]) / (mix.grid[s.beat + s.bars * 4] - mix.grid[s.beat]), step = player.playing ? Math.floor(beat * s.bars * 16) : -1, root = s.roots[Math.min(s.roots.length - 1, Math.max(0, step) >> 3)] ?? 0;
  player.hits = player.hits.filter((h) => { if (h.t > now) return true; stage.hit(h.kind, h.vel, INK[h.kind] || inks[s.voice.song % inks.length], h.midi); return false; });
  stage.frame(d, { now, notes: near(now), chord: [root, root + 3, root + 7, root + 10], tint: inks[s.music.song % inks.length], level: player.level(), speed: live ? 1 : .12 });
  showPart(i); $('clock').textContent = `${clock(now)} / ${clock(player.length)}`;
  const n = $('tape').children[i], x = n.offsetLeft + n.offsetWidth * beat; $('head').style.transform = `translateX(${x}px)`;
  if (step !== draw.step) { pads[draw.step % 16]?.forEach((p) => p.classList.remove('now')); if (step >= 0) pads[step % 16]?.forEach((p) => p.classList.add('now')); draw.step = step; }
}
requestAnimationFrame(draw); tryTo(refresh)();
