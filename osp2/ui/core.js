'use strict';
/* Shared by the OSP window (app.js) and by phones and other computers (remote.js). */

/* ------------------------------------------------------------------ link to OSP: one WebSocket that comes back by itself */
class Oops extends Error {}
const link = { ws: null, n: 0, wait: new Map(), up: false, hello: () => ({}), onup() {}, ondown() {}, onrefuse() {}, stop: false, tries: 0 };
function connect() {
  if (link.stop) return;
  const ws = link.ws = new WebSocket(`ws://${location.host}/ws`);
  ws.onopen = () => ws.send(JSON.stringify(link.hello()));
  ws.onmessage = e => {
    const m = JSON.parse(e.data);
    if (!Array.isArray(m)) { if (m.hello) { link.up = true; link.tries = 0; link.onup(m); } else { link.stop = true; link.onrefuse(m); } return; }
    const w = link.wait.get(m[0]); if (!w) return;
    link.wait.delete(m[0]); m[1] ? w[0](m[2]) : w[1](new Oops(m[2]));
  };
  ws.onclose = () => {
    const was = link.up; link.up = false;
    for (const [, no] of link.wait.values()) no(new Oops('The connection to OSP was interrupted.')); link.wait.clear();
    if (was) link.ondown(); if (!link.stop) setTimeout(connect, Math.min(3000, 250 * ++link.tries));
  };
}
async function api(name, ...args) {
  for (let i = 0; !link.up; i++) { if (i > 40 || link.stop) throw new Oops('OSP is not answering right now.'); await new Promise(r => setTimeout(r, 100)); }
  return new Promise((yes, no) => { const id = ++link.n; link.wait.set(id, [yes, no]); link.ws.send(JSON.stringify([id, name, args])); });
}
/* The window runs calls side by side, so calls whose order matters (press then release) wait for each other. */
let line = Promise.resolve();
const inOrder = (name, ...a) => { const r = line.then(() => api(name, ...a)); line = r.catch(() => {}); return r; };
/* run a user action and show any problem */
async function act(fn) {
  try { return await fn(); } catch (e) { toast(e instanceof Oops ? e.message : `Something went wrong: ${e.message}`, 'error'); if (!(e instanceof Oops)) console.error(e); }
}
const run = (name, ...a) => act(() => api(name, ...a));

/* ------------------------------------------------------------------ dom helpers. Text always becomes text nodes, never HTML. */
const $ = q => document.querySelector(q);
function h(tag, p, ...kids) {
  const [t, ...cls] = tag.split('.');
  const e = document.createElement(t || 'div');
  if (cls.length) e.className = cls.join(' ');
  for (const [k, v] of Object.entries(p || {})) {
    if (v == null || v === false) continue;
    if (k.startsWith('on')) e.addEventListener(k.slice(2), v);
    else if (k === 'style') for (const [a, b] of Object.entries(v)) e.style.setProperty(a, b);
    else if (k === 'value' || k === 'checked' || k === 'disabled' || k === 'hidden') e[k] = v;
    else e.setAttribute(k, v === true ? '' : v);
  }
  e.append(...kids.flat(9).filter(x => x != null && x !== false));
  return e;
}
const NS = 'http://www.w3.org/2000/svg';
/* Solid symbols, and after them the drawn ones: single lines that show what a thing does */
const ICON = {
  chev: '<path d="M9 5l7 7-7 7"/>',
  stop: '<path d="M5 5h14v14H5z"/>', rec: '<circle cx="12" cy="12" r="7.5"/>', play: '<path d="M7 4l13 8-13 8z"/>',
  back: '<path d="M12 4a8 8 0 1 1-7.7 5.8l2.5.7A5.4 5.4 0 1 0 12 6.6V10L6.5 5.3 12 .8z"/><path d="M11 8.5h2v4l3 1.8-1 1.6-4-2.4z"/>',
  mic: '<path d="M12 2a3.5 3.5 0 0 1 3.5 3.5v6a3.5 3.5 0 0 1-7 0v-6A3.5 3.5 0 0 1 12 2z"/><path d="M5 11h2.2a4.8 4.8 0 0 0 9.6 0H19a7 7 0 0 1-5.9 6.9V22h-2.2v-4.1A7 7 0 0 1 5 11z"/>',
  micoff: '<path d="M12 2a3.5 3.5 0 0 1 3.5 3.5v4L8.6 3.8A3.5 3.5 0 0 1 12 2zM8.5 8l7 7a3.5 3.5 0 0 1-7-3.5zM3.5 2 2 3.5l18.500 18.500 1.500-1.500z"/><path d="M5 11h2.200a4.800 4.800 0 0 0 6 4.700l1.700 1.700a7 7 0 0 1-1.800.5V22h-2.200v-4.100A7 7 0 0 1 5 11z"/>',
  power: '<path d="M10.800 2h2.400v10h-2.400z"/><path d="M7.500 5.300l1.300 2A5.600 5.600 0 1 0 15.200 7.300l1.300-2a8 8 0 1 1-9 0z"/>',
  more: '<circle cx="5" cy="12" r="2.200"/><circle cx="12" cy="12" r="2.200"/><circle cx="19" cy="12" r="2.200"/>',
  grip: '<path d="M12 1l4 4h-3v6h6V8l4 4-4 4v-3h-6v6h3l-4 4-4-4h3v-6H5v3l-4-4 4-4v3h6V5H8z"/>',
  bin: '<path d="M9 3h6l1 2h4v2H4V5h4zM6 9h12l-1 12H7z"/>', folder: '<path d="M3 5h7l2 2h9v12H3z"/>', pad: '<path d="M4 4h16v12l-4 4H4z"/>',
  x: '<path d="M6.200 4.800 12 10.600l5.800-5.800 1.400 1.400L13.400 12l5.800 5.800-1.400 1.400L12 13.400l-5.800 5.800-1.400-1.400L10.600 12 4.800 6.200z"/>',
  pause: '<path d="M6 4.500h4.200v15H6zM13.800 4.500H18v15h-4.200z"/>', cut: '<path d="M4 4h2.200v16H4zM17.800 4H20v16h-2.200zM8 11h8v2H8z"/>',
  loop: '<path d="M4 11a6 6 0 0 1 6-6h8M15 2l3 3-3 3M20 13a6 6 0 0 1-6 6H6M9 22l-3-3 3-3"/>', hold: '<path d="M12 3v9M8 9l4 4 4-4M4 19h16"/>', toggle: '<path d="M5 6v12l7-6zM16 6v12M20 6v12"/>',
};
const LINES = {
  update: '<path d="M12 4v11M7.500 10.500L12 15l4.500-4.500"/><path d="M4.500 16.500v3h15v-3"/>',
  pads: '<rect x="3.500" y="3.500" width="7" height="7" rx="1.500"/><rect x="13.500" y="3.500" width="7" height="7" rx="1.500"/><rect x="3.500" y="13.500" width="7" height="7" rx="1.500"/><circle cx="17" cy="17" r="3.500"/><circle cx="17" cy="17" r=".6"/>',
  voice: '<path d="M4 10v4M8 6.500v11M12 3v18M16 7.500v9M20 10.500v3"/>', cables: '<circle cx="5" cy="6" r="2.300"/><circle cx="19" cy="18" r="2.300"/><path d="M7.300 6H11c5 0-1 12 5.700 12"/>',
  takes: '<circle cx="6.800" cy="11" r="4"/><circle cx="17.200" cy="11" r="4"/><path d="M6.800 15h10.400"/><circle cx="6.800" cy="11" r=".7"/><circle cx="17.200" cy="11" r=".7"/>', setup: '<path d="M5 3.500v3M5 11.500v9M12 3.500v9M12 17.500v3M19 3.500v2M19 10.500v10"/><circle cx="5" cy="9" r="2.300"/><circle cx="12" cy="15" r="2.300"/><circle cx="19" cy="8" r="2.300"/>',
  mix: '<path d="M6 4v16M12 4v16M18 4v16"/><path d="M3.500 15h5M9.500 8h5M15.500 12h5"/>',
  micl: '<rect x="9" y="2.500" width="6" height="11" rx="3"/><path d="M5.500 11a6.500 6.500 0 0 0 13 0M12 17.500V21"/>', app: '<rect x="3" y="4.500" width="18" height="15" rx="2"/><path d="M3 9h18M7 13.500v2.500M10 12v4M13 14v2"/>', input: '<path d="M3 12h11M10 7.500l4.500 4.500-4.500 4.500"/><path d="M14 4h6.500v16H14"/>', again: '<path d="M19 5v5a4 4 0 0 1-4 4H5M9 9.500L4.500 14 9 18.500"/>',
  ears: '<path d="M4 15v-3a8 8 0 0 1 16 0v3"/><rect x="3" y="14" width="4.500" height="6.500" rx="1.500"/><rect x="16.500" y="14" width="4.500" height="6.500" rx="1.500"/>', cast: '<circle cx="12" cy="12" r="1.800"/><path d="M8 16a5.700 5.700 0 0 1 0-8M16 8a5.700 5.700 0 0 1 0 8M5 19a9.900 9.900 0 0 1 0-14M19 5a9.900 9.900 0 0 1 0 14"/>', out: '<path d="M10 12h11M16.500 7.500L21 12l-4.500 4.500"/><path d="M10 4H3.500v16H10"/>',
  level: '<path d="M4 17a8.500 8.500 0 1 1 16 0M12 14l4-6"/>', low: '<path d="M3 19c5 0 4.500-12 10-12h8"/>', iso: '<circle cx="12" cy="12" r="9.300" stroke-dasharray="3.200 2.640"/><path d="M8.500 10.500v3M12 7.500v9M15.500 10.500v3"/>', noise: '<path d="M2.500 12l1.500-4 2 8 2-9 2 7.500 1.500-2.500h10"/>', eq: '<path d="M2.500 14c3.500 0 3.500-7.500 6.500-7.500S12 17.500 15 17.500s3-6 6.500-6"/>', gate: '<path d="M2.500 18H8V6.500h8V18h5.500"/>',
  comp: '<path d="M4 20l8-9.500L20 7"/><path d="M4 4v16h16" opacity=".45"/>', ess: '<path d="M2.500 12H10l1.200-5 1.600 10 1.600-9 1.600 7 1.200-3h4.300"/>', star: '<path d="M12 3l2 7 7 2-7 2-2 7-2-7-7-2 7-2z"/>', person: '<circle cx="12" cy="8" r="4"/><path d="M4.500 20.500c.7-4.500 3.800-6.500 7.500-6.500s6.800 2 7.500 6.500"/>', steps: '<path d="M3 18.500h4.500v-4H12v-4h4.500v-4H21"/>',
  echo: '<path d="M4 5v14M9 7.500v9M14 9.500v5M19 11v2"/>', room: '<path d="M5 9.500a4.500 4.500 0 0 1 0 5M9.500 6.500a9.500 9.500 0 0 1 0 11M14 3.500a14.500 14.500 0 0 1 0 17"/>', limit: '<path d="M2.500 6h19" opacity=".45"/><path d="M3 19l4.500-12.500h9L21 19"/>',
  leaf: '<path d="M5 20C5 10 10 4.500 20 4c.5 10-4 15.500-12 14.500M5 20c2-5.500 5-8.500 9-10.500"/>', tower: '<circle cx="12" cy="8.500" r="1.800"/><path d="M12 10.500V21M7.700 13a6.200 6.200 0 0 1 0-9M16.300 4a6.200 6.200 0 0 1 0 9"/>', screen: '<rect x="3" y="4.500" width="18" height="13" rx="2"/><path d="M10 8.500l5 2.500-5 2.500zM8 21h8"/>', moon: '<path d="M20 14.500A8.500 8.500 0 0 1 9.500 4a8.500 8.500 0 1 0 10.500 10.500z"/>', sine: '<path d="M2.500 12c2.500-9.500 7-9.500 9.500 0s7 9.500 9.500 0"/>',
  phone: '<rect x="6.500" y="2.500" width="11" height="19" rx="2.300"/><path d="M11 18.500h2"/>', look: '<circle cx="12" cy="12" r="9"/><path d="M12 3a9 9 0 0 1 0 18zM12 7.500a4.500 4.500 0 0 0 0 9"/>', plus: '<path d="M12 5v14M5 12h14"/>', min: '<path d="M6 12.500h12"/>', max: '<rect x="6.500" y="6.500" width="11" height="11" rx="1"/>', unmax: '<path d="M9 9V6.500h8.500V15H15"/><rect x="6.500" y="9" width="8.500" height="8.500" rx="1"/>', close: '<path d="M7 7l10 10M17 7L7 17"/>',
};
function icon(n) { const s = document.createElementNS(NS, 'svg'), l = LINES[n]; s.setAttribute('viewBox', '0 0 24 24'); s.setAttribute('aria-hidden', 'true'); if (l) s.setAttribute('class', 'ln'); s.innerHTML = l || ICON[n]; return s; }
/* Every voice has a print that is drawn from its own settings: more waves are higher, teeth are rough, corners are machines, a second ring is an echo or a room. */
const prints = {};
function print(k, p) {
  if (prints[k]) return prints[k].cloneNode(true);
  const seed = [...k].reduce((a, c) => a * 31 + c.charCodeAt(0) | 0, 7), rnd = i => { const x = Math.sin(seed % 997 + i * 78.233) * 43758.5453; return x - Math.floor(x); };
  const waves = k === 'off' ? 0 : p.aim ? clamp(Math.round(3 + Math.log2(p.aim / 58) * 3.300), 3, 13) : clamp(Math.round(6 + (p.pitch || 0) * .75), 3, 13);
  const machine = (p.ring || 0) + (p.crush || 0), rough = p.rough || 0, amp = k === 'off' ? 0 : .13 + Math.abs(p.form || p.pitch || 0) * .012 + ((p.expr ?? 1) - 1) * .08, N = machine > .5 ? waves * 4 : 96;
  const ring = (R, turn, a) => { let d = ''; for (let i = 0; i < N; i++) { const q = i / N * 6.2832; let r = 1 + a * (machine > .5 ? (i % 4 < 2 ? 1 : -1) : Math.sin(q * waves + turn)) + (p.vib || 0) * .07 * Math.sin(q * (waves * 2 + 1)) + (k === 'off' ? 0 : .045 * Math.sin(q * (2 + (seed & 3)) + rnd(1) * 6)); if (rough > .2) r += (rnd(i) - .5) * rough * .22; d += `${i ? 'L' : 'M'}${(24 + Math.cos(q) * R * r).toFixed(1)} ${(24 + Math.sin(q) * R * r).toFixed(1)}`; } return d + 'Z'; };
  const s = document.createElementNS(NS, 'svg'); s.setAttribute('viewBox', '0 0 48 48'); s.setAttribute('aria-hidden', 'true'); s.setAttribute('class', 'print');
  const far = p.echo_on || p.rev_on, R = far ? 13.500 : 16, turn = rnd(2) * 6.300; let o = '';
  if (p.rev_on) o += `<path d="${ring(R + 6.500, turn, amp * .8)}" opacity=".34"/>`; if (p.echo_on) o += `<path d="${ring(R * .62, turn + .9, amp)}" opacity=".5"/>`; if (p.chorus > .3) o += `<path d="${ring(R * .9, turn + 1.600, amp)}" opacity=".5"/>`;
  o += `<path d="${ring(R, turn, amp)}" ${(p.breath || 0) > .3 ? 'stroke-dasharray="2.200 2.400"' : ''} stroke-width="${p.muff ? 4.500 : 2.600}"/>`;
  if (p.phone > .5) o += '<path d="M6 19.500h36M6 28.500h36" opacity=".55"/>'; if (p.tune) o += [0, 1, 2, 3, 4].map(i => `<circle class="d" cx="${(24 + Math.cos(i * 1.257) * 5.500).toFixed(1)}" cy="${(24 + Math.sin(i * 1.257) * 5.500).toFixed(1)}" r="1.300"/>`).join('');
  else o += `<circle class="d" cx="24" cy="24" r="${p.rough > .5 ? 3.500 : 2.200}"/>`;
  s.innerHTML = o; prints[k] = s; return s.cloneNode(true);
}
const btn = (text, fn, cls = '', p = {}) => h('button.btn' + (cls && '.' + cls), { type: 'button', onclick: fn, ...p }, text);
const ico = (n, label, fn, p = {}) => h('button.ico', { type: 'button', 'aria-label': label, title: label, onclick: fn, ...p }, icon(n));
const sw = (label, on, fn, p = {}) => h('button.sw', { type: 'button', role: 'switch', 'aria-checked': String(!!on), onclick: e => { const b = e.currentTarget, v = b.getAttribute('aria-checked') !== 'true'; b.setAttribute('aria-checked', v); fn(v, b); }, ...p }, h('span', {}, label));
function seg(items, val, fn, label) {
  const g = h('.seg', { role: 'group', 'aria-label': label });
  for (const [v, t, tip] of items) g.append(h('button', { type: 'button', 'aria-pressed': String(v === val), title: tip, onclick: e => { [...g.children].forEach(b => b.setAttribute('aria-pressed', b === e.currentTarget)); fn(v); } }, t));
  return g;
}
const span = s => s < 60 ? `${s} s` : s % 60 ? `${Math.floor(s / 60)} min ${s % 60} s` : `${s / 60} min`;
const clamp = (x, a, b) => Math.min(b, Math.max(a, x));
const mmss = s => `${String(Math.floor(s / 60)).padStart(2, '0')}:${String(Math.floor(s % 60)).padStart(2, '0')}`;
let shades = {}; /* colours of the look. Asking the browser for them is slow, so once per look is enough */
const css = n => shades[n] || (shades[n] = getComputedStyle(document.documentElement).getPropertyValue(n).trim());
const wear = look => { if (document.documentElement.dataset.theme !== look) document.documentElement.dataset.theme = look; shades = {}; };
const setText = (e, t) => { if (e._t !== t) { e._t = t; e.textContent = t; } };
function fit(c) { /* sharp canvas at the current size */
  const r = devicePixelRatio || 1, w = c.clientWidth, hh = c.clientHeight;
  if (c.width !== Math.round(w * r) || c.height !== Math.round(hh * r)) { c.width = Math.round(w * r); c.height = Math.round(hh * r); }
  const g = c.getContext('2d'); g.setTransform(r, 0, 0, r, 0, 0); g.clearRect(0, 0, w, hh);
  return [g, w, hh];
}
function toast(text, kind = 'info', undo, label = 'Undo') {
  const t = h('.toast.' + kind, { style: { '--stay': (undo ? 7000 : kind === 'error' ? 6500 : 3200) + 'ms' } }, h('span', {}, text), undo && h('button', { type: 'button', onclick: () => { t.remove(); undo(); } }, label));
  const same = [...$('#toasts').children].find(x => x.firstChild.textContent === text);
  if (same) same.remove();
  $('#toasts').append(t);
  while ($('#toasts').children.length > 3) $('#toasts').firstChild.remove();
  setTimeout(() => { t.classList.add('gone'); setTimeout(() => t.remove(), 220); }, undo ? 7000 : kind === 'error' ? 6500 : 3200);
}

/* ------------------------------------------------------------------ anything that slides or turns */
const FMT = {
  aim: v => v < 40 ? 'Your pitch' : Math.round(v) + ' Hz',
  db: v => (v > 0 ? '+' : '') + v.toFixed(1) + ' dB', dbn: v => v.toFixed(0) + ' dB', hz: v => v >= 1000 ? (v / 1000).toFixed(v >= 10000 ? 1 : 2) + ' kHz' : Math.round(v) + ' Hz', ms: v => v < 10 ? v.toFixed(1) + ' ms' : Math.round(v) + ' ms',
  pct: v => Math.round(v * 100) + ' %', x: v => v.toFixed(1), ratio: v => v.toFixed(1) + ' : 1', st: v => (v > 0 ? '+' : '') + v.toFixed(1), s: v => v.toFixed(2) + ' s', pan: v => Math.abs(v) < .02 ? 'Centre' : (v < 0 ? 'L ' : 'R ') + Math.round(Math.abs(v) * 100), sp: v => v.toFixed(2) + ' x',
};
function control(el, o) { /* shared drag, wheel, keyboard and reset behaviour */
  const lo = o.min, hi = o.max, toT = o.toT || (v => o.log ? Math.log(v / lo) / Math.log(hi / lo) : (v - lo) / (hi - lo)), toV = o.toV || (t => o.log ? lo * (hi / lo) ** t : lo + t * (hi - lo));
  let v = o.value, t = toT(v);
  const put = (nt, send = true) => {
    t = clamp(nt, 0, 1); v = toV(t);
    if (o.snap != null && Math.abs(t - toT(o.snap)) < .012) v = o.snap;
    v = +v.toPrecision(5);
    el.setAttribute('aria-valuenow', v); el.setAttribute('aria-valuetext', o.fmt(v)); o.draw(toT(v), v);
    if (send) o.set(v);
  };
  Object.entries({ role: 'slider', tabindex: 0, 'aria-label': o.label, 'aria-valuemin': lo, 'aria-valuemax': hi }).forEach(([k, x]) => el.setAttribute(k, x));
  el.title = `${o.label}. Drag or scroll. Double-click to reset.`;
  el.addEventListener('pointerdown', e => {
    if (e.button) return;
    el.setPointerCapture(e.pointerId); dragging++;
    let y = e.clientY, tt = t;
    const mv = e => { tt = clamp(tt + (y - e.clientY) / o.px() * (e.shiftKey ? .2 : 1), 0, 1); y = e.clientY; put(tt); };
    const up = () => { dragging--; el.removeEventListener('pointermove', mv); el.removeEventListener('pointerup', up); el.removeEventListener('pointercancel', up); };
    el.addEventListener('pointermove', mv); el.addEventListener('pointerup', up); el.addEventListener('pointercancel', up);
  });
  el.addEventListener('wheel', e => { e.preventDefault(); put(t - Math.sign(e.deltaY) * (e.shiftKey ? .005 : .02)); }, { passive: false });
  el.addEventListener('dblclick', () => put(toT(o.def)));
  el.addEventListener('keydown', e => {
    const d = { ArrowUp: .02, ArrowRight: .02, ArrowDown: -.02, ArrowLeft: -.02, PageUp: .1, PageDown: -.1 }[e.key];
    if (d) put(t + d * (e.shiftKey ? .25 : 1)); else if (e.key === 'Home') put(0); else if (e.key === 'End') put(1); else return;
    e.preventDefault();
  });
  put(t, false);
  el.put = nv => put(toT(nv), false);
  return el;
}
const fT = v => ((clamp(v, -60, 12) + 60) / 72) ** 1.8, fV = t => t <= 0 ? -60 : 72 * t ** (1 / 1.8) - 60;
const mT = d => clamp((d + 60) / 60, 0, 1);

/* ------------------------------------------------------------------ files to pads. Formats that OSP cannot read itself are decoded by the browser. */
const b64 = u8 => { let s = ''; for (let i = 0; i < u8.length; i += 32768) s += String.fromCharCode(...u8.subarray(i, i + 32768)); return btoa(s); };
async function send(u8, name, bank, key) {
  const id = Math.random().toString(36).slice(2) + Date.now().toString(36), N = 768 * 1024;
  let r;
  for (let i = 0; i === 0 || i < u8.length; i += N) r = await api('upload', id, name, b64(u8.subarray(i, i + N)), i + N >= u8.length, bank, key);
  return r;
}
async function toWav(buf) {
  const a = await new OfflineAudioContext(2, 1, 48000).decodeAudioData(buf), n = a.length, L = a.getChannelData(0), R = a.getChannelData(Math.min(1, a.numberOfChannels - 1));
  const o = new Uint8Array(44 + n * 4), d = new DataView(o.buffer), str = (p, s) => [...s].forEach((c, i) => o[p + i] = c.charCodeAt());
  str(0, 'RIFF'); d.setUint32(4, 36 + n * 4, true); str(8, 'WAVEfmt '); d.setUint32(16, 16, true); d.setUint16(20, 1, true); d.setUint16(22, 2, true); d.setUint32(24, 48000, true); d.setUint32(28, 192000, true); d.setUint16(32, 4, true); d.setUint16(34, 16, true); str(36, 'data'); d.setUint32(40, n * 4, true);
  for (let i = 0; i < n; i++) { d.setInt16(44 + i * 4, clamp(L[i], -1, 1) * 32767, true); d.setInt16(46 + i * 4, clamp(R[i], -1, 1) * 32767, true); }
  return o;
}
async function upload(f, bank, key) {
  if (f.size > 300e6) throw new Oops(`"${f.name}" is over 300 MB. Use a shorter clip.`);
  if (!f.size) throw new Oops(`"${f.name}" is empty.`);
  const buf = await f.arrayBuffer();
  try { return await send(new Uint8Array(buf), f.name, bank, key); } catch (e) {
    if (!/not a sound file/.test(e.message)) throw e;
    let w; try { w = await toWav(buf); } catch { throw e; }
    return send(w, f.name.replace(/\.[^.]*$/, '') + '.wav', bank, key);
  }
}
const fill = (e, ...kids) => { e.replaceChildren(); e.append(...kids.flat(9).filter(x => x != null && x !== false)); };
