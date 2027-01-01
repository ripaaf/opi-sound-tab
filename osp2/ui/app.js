'use strict';
/* The OSP window. Helpers, symbols and the link to the engine are in core.js. */
/* ---- play buttons. Every one turns into Stop while its own sound plays, and shows how far it is. */
let want = null; /* what was just clicked, until the engine confirms it: {id, done} */
const nowId = () => want ? want.id : T && T.now ? T.now.id : '';
async function toggleSound(id, start) {
  const on = nowId() === id, w = want = { id: on ? '' : id, done: false };
  paintPlay();
  await act(() => on ? inOrder('stop_preview') : start());
  w.done = true;
}
/* text: a wide button with words. talk: something has to happen first, so the button runs start(button) and only then plays */
function playBtn(id, label, start, { text, talk } = {}) {
  const b = h((text ? 'button.btn' : 'button.ico') + '.pl', { type: 'button', 'data-play': id, onclick: async () => {
    if (!talk || nowId() === id) return toggleSound(id, start);
    b.disabled = true; try { await act(() => start(b)); } finally { b.disabled = false; b._on = null; paintPlay(); }
  } }, icon('play'), icon('stop'), text && h('span', {}, text));
  b._label = label; b._text = text; paintOne(b);
  return b;
}
function paintOne(b) {
  const id = b.dataset.play, on = nowId() === id, n = T && T.now;
  if (!b.disabled && b._on !== on) { b._on = on; b.classList.toggle('on', on); b.setAttribute('aria-label', `${on ? 'Stop' : 'Play'} ${b._label}`); b.title = on ? 'Stop' : 'Play'; if (b._text) b.lastChild.textContent = on ? 'Stop' : b._text; }
  const p = on && n && n.id === id ? clamp(n.pos / Math.max(.01, n.len), 0, 1) : on ? 0 : null;
  if (b._p !== p) { b._p = p; b.style.setProperty('--p', p || 0); b._prog && b._prog(p); }
}
function paintPlay() { document.querySelectorAll('[data-play]').forEach(paintOne); }
const setPref = (name, v) => { S[name] = v; return run('pref', name, v); };

/* ------------------------------------------------------------------ state */
let S = null, T = null, page = 'pads', view = 'simple', chan = 0, dragging = 0, busy = false;
const calm = () => S && S.motion === 'calm' || matchMedia('(prefers-reduced-motion: reduce)').matches;
/* Strips in display order. Extra sources are only shown once they were added. */
const FIXED = { 0: ['Mic', 'micl'], 2: ['Pads', 'pads'] };
const inOf = i => S.in_strip.indexOf(i);
const srcWant = i => S.wanted['in' + inOf(i)];
const short = n => n.replace(/\s*\(.*$/, '');
const brand = n => { const m = n.match(/^(Microphone|Headphones|Speakers|Headset|Line)[^(]*\((.+?)\)?$/); return m ? m[2] : short(n); }; /* "Microphone (Noir Voix)" is best known as Noir Voix */
const nameOf = i => { if (FIXED[i]) return FIXED[i]; const w = srcWant(i); return [w ? w === 'default' ? 'Input' : w.app === '*' ? 'PC sound' : brand(w.name) : 'Extra', w && w.app ? 'app' : w && w.bus ? 'again' : 'input']; };
const strips = () => [0, ...S.in_strip.slice(1).filter(srcWant), 2];
const OUTS = [['A', 'Headphones', 'ears'], ['B', 'Stream', 'cast'], ['C', 'Aux', 'out'], ['D', 'Aux 2', 'out'], ['E', 'Aux 3', 'out'], ['F', 'Aux 4', 'out'], ['R', 'Recording', 'takes']], REC = 6, TAP_REC = 15;
const outs = () => [0, 1, 2, 3, 4, 5].filter(b => b < 2 || S.wanted['out' + b]); /* Headphones and Stream always, the rest once added */
const outName = b => b === REC ? 'Recording' : `${OUTS[b][0]} ${OUTS[b][1]}`;
const loopsBack = (i, b) => { /* would this cable send a sound back into itself? */
  const src = S.feeds[i], seen = new Set(), todo = [b]; if (src == null) return false;
  while (todo.length) { const x = todo.pop(); if (x === src) return true; if (seen.has(x)) continue; seen.add(x); for (const [s, f] of Object.entries(S.feeds)) if (f === x) for (let y = 0; y < REC; y++) if (S.strips[s]['route' + OUTS[y][0]] > 0) todo.push(y); }
  return false;
};
const noLoop = (i, b) => { if (!loopsBack(i, b)) return true; toast(`That would send ${outName(S.feeds[i])} back into itself, and it would howl.`, 'error'); return false; };
let about = null; /* what never changes: controls, voices, version */
async function load() { about = about || await api('about'); S = { ...about, ...await api('state') }; document.documentElement.classList.toggle('calm', calm()); if (document.documentElement.dataset.theme !== S.theme) { wear(S.theme); amb = null; lcdCache.clear(); tint(); } }
async function refresh() {
  if (busy) return;
  busy = true;
  try { await load(); drawAll(); askOld(); } finally { busy = false; }
}
function drawAll() { drawTransport(); drawTabs(); drawMixer(); drawPage(false); drawBar(); holes = null; }

/* Sending every pointer move would queue up, so only the newest value per control is sent. */
const pend = new Map(); let sending = false;
function setP(scope, idx, name, v) {
  (scope === 'strip' ? S.strips[idx] : scope === 'bus' ? S.buses[idx] : S.globals)[name] = v;
  pend.set(`${scope}|${idx}|${name}`, [scope, idx, name, v]);
  if (sending) return;
  sending = true;
  (async () => { try { while (pend.size) { const [k, a] = pend.entries().next().value; pend.delete(k); await api('set', ...a); } } catch (e) { toast(e.message, 'error'); pend.clear(); setTimeout(refresh, 0); } sending = false; })();
}

const ARC = 'M 11.300 40.700 A 21 21 0 1 1 40.700 40.700';
function knob(o) {
  const el = h('.knob'), out = h('output'), s = document.createElementNS('http://www.w3.org/2000/svg', 'svg');
  s.setAttribute('viewBox', '0 0 52 52');
  s.innerHTML = `<path class="t" d="${ARC}" pathLength="100"/><path class="v" d="${ARC}" pathLength="100"/><circle class="c" cx="26" cy="26" r="15"/><line class="p" x1="26" y1="14" x2="26" y2="20"/>`;
  const v = s.children[1], p = s.children[3], mid = o.min < 0 && o.max > 0 && !o.zeroLeft ? -o.min / (o.max - o.min) : 0;
  el.append(s, h('label', {}, o.label), out);
  return control(el, { px: () => 170, snap: o.min < 0 && o.max > 0 ? 0 : null, ...o, draw: (t, val) => {
    const a = Math.min(t, mid) * 100, b = Math.abs(t - mid) * 100;
    v.setAttribute('stroke-dasharray', `0 ${a} ${b} 200`); p.setAttribute('transform', `rotate(${-135 + 270 * t} 26 26)`); out.textContent = o.fmt(val);
  } });
}
function pk(scope, idx, name, label, fmt, extra = {}) {
  const i = S.info[scope][name], src = scope === 'strip' ? S.strips[idx] : scope === 'bus' ? S.buses[idx] : S.globals;
  const { also, ...x } = extra;
  return knob({ label, fmt: FMT[fmt], min: i.min, max: i.max, def: i.def, value: src[name], set: v => { setP(scope, idx, name, v); also && also(v); }, ...x });
}
function fader(scope, idx) {
  const el = h('.fader'), th = h('.thumb'), z = h('.zero');
  const L = h('i'), R = h('i');
  el.append(h('.trk'), z, h('.met.l', {}, L), h('.met.r', {}, R), th); /* the cover over the colours slides, which costs the computer nothing */
  z.style.top = `calc(14px + (100% - 28px) * ${1 - fT(0)})`;
  const src = scope === 'strip' ? S.strips[idx] : S.buses[idx], val = h('.val');
  const nm = scope === 'strip' ? nameOf(idx)[0] : OUTS[idx][1];
  control(el, { label: `${nm} volume`, min: -60, max: 12, def: 0, value: src.gain, toT: fT, toV: fV, snap: 0, fmt: v => v <= -59.900 ? 'Off' : FMT.db(v), px: () => Math.max(60, el.clientHeight - 28),
    draw: (t, v) => { th.style.top = `calc((100% - 28px) * ${1 - t})`; val.textContent = v <= -59.900 ? 'Off' : (v > 0 ? '+' : '') + v.toFixed(1); }, set: v => setP(scope, idx, 'gain', v) });
  return { el, val, L, R, o: scope === 'strip' ? idx * 5 + 1 : S.strips.length * 5 + idx * 4 };
}

/* ------------------------------------------------------------------ mixer */
let MX = []; /* {el, val, L, R, o: where its left level is in the meter list} */
function drawMixer() {
  if (dragging) return;
  const box = $('#mixer'); MX = []; box.replaceChildren();
  const devline = (k, off) => {
    const st = S.status[k], ok = st && st.state === 'on', none = !st || st.state === 'off';
    return h('button.dev' + (ok || none || st.state === 'waiting' ? '' : '.err'), { type: 'button', title: ok ? st.name : 'Choose a device', onclick: () => go(k.startsWith('in') && k !== 'in0' ? 'cables' : 'setup') }, ok ? (S.wanted[k] || {}).app ? 'App' : (S.wanted[k] || {}).bus ? 'Output' : brand(st.name) : none ? off : st.state === 'waiting' ? 'Not open' : 'Not found');
  };
  const key = (scope, i, n, text, label, cls = '', p = {}) => h('button' + cls, { type: 'button', 'aria-pressed': String(S[scope === 'strip' ? 'strips' : 'buses'][i][n] > (n.startsWith('route') ? 0 : .5)), 'aria-label': label, title: label, onclick: e => { const v = e.currentTarget.getAttribute('aria-pressed') !== 'true'; if (v && n.startsWith('route') && !noLoop(i, OUTS.findIndex(o => 'route' + o[0] === n))) return; e.currentTarget.setAttribute('aria-pressed', v); setP(scope, i, n, v ? 1 : 0); if (n === 'mute') drawTransport(); if (n.startsWith('route') && page === 'cables') drawPage(false); }, ...p }, text);
  const use = strips(), to = outs(), cols = to.length === 4 ? 2 : Math.min(3, to.length); document.documentElement.style.setProperty('--extra', use.length + to.length - 5); document.documentElement.toggleAttribute('data-many', use.length + to.length > 7);
  box.style.setProperty('--cols', cols); box.style.setProperty('--rows', Math.ceil(to.length / cols));
  use.forEach(i => {
    const [n, j] = nameOf(i), k = inOf(i);
    const f = fader('strip', i); MX.push(f);
    box.append(h('section.strip', { 'aria-label': n }, h('button.nm', { type: 'button', title: `Open ${n} sound settings`, onclick: () => { chan = i; view = 'studio'; go('voice'); } }, h('span', {}, n), icon(j)),
      i !== 2 ? devline('in' + k, 'Not set') : h('.dev', {}, (n => `${n} sound${n === 1 ? '' : 's'}`)(Object.keys(S.pads).length)), f.el, f.val,
      h('.keys', {}, to.map(b => OUTS[b]).map(o => key('strip', i, 'route' + o[0], o[0], `Send ${n} to ${o[1]}`)), key('strip', i, 'mute', 'Mute', `Mute ${n}`, '.w.mu'), key('strip', i, 'solo', 'Solo', `Hear only ${n}`, '.w'))));
  });
  to.forEach(i => {
    const [a, n, j] = OUTS[i], f = fader('bus', i); MX.push(f);
    f.lufs = h('.val.dim', { title: 'Loudness in LUFS. Streams usually aim for about -16.' });
    box.append(h('section.strip' + (i ? '' : '.bus1'), { 'aria-label': n }, h('.nm', {}, h('span', {}, i ? n : 'Phones'), h('small', {}, icon(j), a)), devline('out' + i, i ? 'Not set' : 'Choose'), f.el, f.val,
      h('.keys', {}, h('.w.lufs', {}, f.lufs), key('bus', i, 'mute', 'Mute', `Mute ${n}`, '.w.mu'), key('bus', i, 'mono', 'Mono', `Make ${n} mono`, '.w'))));
  });
}

/* ------------------------------------------------------------------ transport and tabs */
function drawTransport() {
  const muted = S.strips[0].mute > .5, rec = T && T.rec != null;
  const k = (i, text, label, fn, cls = '', p = {}) => h('button.tkey' + cls, { type: 'button', 'aria-label': label, title: label + (p.key ? ` (${p.key})` : ''), onclick: fn }, icon(i), h('span', {}, text));
  $('#transport').replaceChildren(
    k('stop', 'Stop', 'Stop all sounds', () => run('stop_all'), '', { key: S.keys.stop }),
    S.rec_on ? k('rec', rec ? 'Finish' : 'Record', rec ? 'Finish recording' : 'Record', () => act(async () => { await api('record'); await refresh(); }), rec ? '.hot' : '', { key: S.keys.record }) : k('rec', 'Rec off', 'Recording is switched off. Open its settings', () => go('takes'), '.off'),
    S.rec_on && S.rec_keep ? k('back', S.replay_sec % 60 ? `Last ${S.replay_sec}s` : `Last ${S.replay_sec / 60}m`, `Save the last ${span(S.replay_sec)}`, () => run('save_replay'), '', { key: S.keys.replay }) : k('back', 'Last off', 'OSP does not remember the last seconds. Open the settings', () => go('takes'), '.off'),
    k(muted ? 'micoff' : 'mic', muted ? 'Muted' : 'Mic on', muted ? 'Unmute the mic' : 'Mute the mic', () => { setP('strip', 0, 'mute', muted ? 0 : 1); drawTransport(); drawMixer(); }, muted ? '.hot' : '.live', { key: S.keys.mute }),
    k('power', S.power ? 'On' : 'Off', S.power ? 'Switch OSP off' : 'Switch OSP on', () => act(async () => { await api('power', !S.power); await refresh(); }), S.power ? '.live.down' : ''));
}
const PAGES = [['pads', 'Pads'], ['voice', 'Voice'], ['cables', 'Cables'], ['takes', 'Recordings'], ['setup', 'Setup']];
function drawTabs() {
  const box = $('#tabs');
  if (!box.firstChild) box.append(h('i.here'), ...PAGES.map(([id, t]) => h('button.tab', { type: 'button', role: 'tab', 'data-id': id, onclick: () => go(id) }, icon(id), t)));
  for (const b of box.querySelectorAll('.tab')) b.setAttribute('aria-selected', String(b.dataset.id === page));
  const b = box.querySelector('[aria-selected=true]'), i = box.firstChild; /* the dark plate glides to the open page */
  i.style.transform = `translateX(${b.offsetLeft}px)`; i.style.width = `${b.offsetWidth}px`;
}
function go(id) { page = id; drawTabs(); drawPage(true); $('#page').scrollTop = 0; }
let eqG = null, grBars = [];
function drawPage(anim) {
  if (dragging) return;
  const a = document.activeElement; if (!anim && a && a.matches('#page input.text')) return;
  eqG = null; grBars = []; patch = null; document.documentElement.dataset.page = page;
  const y = $('#page').scrollTop, el = { pads: pgPads, voice: pgVoice, cables: pgCables, takes: pgTakes, setup: pgSetup }[page](anim);
  if (anim) el.classList.add('page');
  $('#page').replaceChildren(el); $('#page').scrollTop = y;
  if (eqG) eqG.draw();
  if (patch) patch.layout();
}

/* ------------------------------------------------------------------ pads */
let padEls = {}, pickKey = null, known = new Set();
function pickFiles(key) { pickKey = key || null; const f = $('#file'); f.multiple = !key; f.value = ''; f.click(); }
function pgPads(anim) {
  padEls = {};
  const banks = h('.banks', { role: 'group', 'aria-label': 'Banks' }, S.banks.map((b, i) => h('button.bank' + (Object.keys(S.pads).some(k => k.startsWith(i + ':')) ? '.has' : ''), {
    type: 'button', 'aria-pressed': String(i === S.bank), title: `Bank ${b}. Double-click to rename.`,
    onclick: () => { if (S.bank === i) return; S.bank = i; run('pref', 'bank', i); drawPage(true); }, ondblclick: () => renameBank(i),
    ondragover: e => { if (moving) { e.preventDefault(); e.currentTarget.classList.add('over'); } }, ondragleave: e => e.currentTarget.classList.remove('over'),
    ondrop: e => { if (!moving) return; e.preventDefault(); e.stopPropagation(); const free = [...Array(S.npads).keys()].find(n => !S.pads[`${i}:${n}`]); if (free == null) return toast('That bank is full.', 'error'); act(async () => { await api('move_pad', moving, `${i}:${free}`); await refresh(); }); },
  }, b)));
  const grid = h('#grid'.replace('#', 'div.g'), {}); grid.id = 'grid';
  let first = true;
  const n = S.npads;
  for (let i = 0; i < n; i++) {
    const key = `${S.bank}:${i}`, p = S.pads[key];
    if (p) { grid.append(padEl(key, p, anim || !known.has(key + p.file) ? i : -1)); known.add(key + p.file); }
    else { grid.append(dropTarget(h('button.slot' + (first ? '.first' : ''), { type: 'button', 'aria-label': `Empty pad ${i + 1}. Add a sound`, onclick: () => pickFiles(key) }, h('b', {}, '+'), first ? 'Add sound' : ''), key)); first = false; }
  }
  return h('div', {}, h('.row', {}, banks, btn('Add sounds', () => pickFiles(), 'go')),
    S.hotkey_error && h('.note.warn', {}, S.hotkey_error), againRow(), grid);
}
const AGAIN = { restart: 'starts over', overlap: 'plays on top of itself', toggle: 'stops' };
function againRow() {
  const max = h('label.inl', { hidden: S.again !== 'overlap' }, 'at most', h('select', { 'aria-label': 'Most copies of one pad at the same time', onchange: e => setPref('again_max', +e.target.value) }, [2, 4, 8, 16].map(n => h('option', { value: String(n), selected: n === S.again_max }, `${n} at once`))));
  return h('.row.again', {}, h('span', {}, 'Pressing a playing pad'), seg([['restart', 'Starts it over'], ['overlap', 'Overlaps'], ['toggle', 'Stops it']], S.again, v => { setPref('again', v); max.hidden = v !== 'overlap'; }, 'Pressing a playing pad'), max, h('.sp'), sw('One pad at a time', S.one, v => setPref('one', v)));
}
function renameBank(i) {
  const inp = h('input.text', { value: S.banks[i], maxlength: 16, 'aria-label': 'Bank name' });
  const save = () => act(async () => { await api('rename_bank', i, inp.value); closeModal(); await refresh(); });
  modal(h('form.dlg.wiz', { onsubmit: e => { e.preventDefault(); save(); } }, h('h2', {}, 'Rename bank'), h('.row', {}, inp, btn('Save name', save, 'go'), btn('Cancel', closeModal))));
  inp.focus(); inp.select();
}
let moving = null;
function dropTarget(el, key) {
  el.addEventListener('dragover', e => { e.preventDefault(); el.classList.add('over'); });
  el.addEventListener('dragleave', () => el.classList.remove('over'));
  el.addEventListener('drop', e => {
    e.preventDefault(); e.stopPropagation(); el.classList.remove('over'); document.body.classList.remove('dropping');
    if (moving) { const from = moving; moving = null; if (from !== key) act(async () => { await api('move_pad', from, key); await refresh(); }); }
    else if (e.dataTransfer.files.length) addFiles([...e.dataTransfer.files], key);
  });
  return el;
}
function ripple(el, e) { /* a ring that runs out from the finger */
  if (calm()) return; const r = el.getBoundingClientRect(), x = e && e.clientX ? e.clientX - r.left : r.width / 2, y = e && e.clientY ? e.clientY - r.top : r.height / 2, o = h('i.ripple', { style: { left: x + 'px', top: y + 'px' } });
  el.querySelector('.body').append(o); setTimeout(() => o.remove(), 620);
}
function padEl(key, p, i) {
  const loop = p.loop ? 'loop' : p.mode === 'hold' ? 'hold' : p.mode === 'toggle' ? 'toggle' : null;
  const press = e => { ripple(el, e); el.classList.add('wait'); act(() => inOrder('play', key, true)).then(() => setTimeout(() => el.classList.remove('wait'), 90)); };
  const down = e => { if (e.button) return; press(e); if (p.mode === 'hold') { const up = () => { removeEventListener('pointerup', up); removeEventListener('pointercancel', up); removeEventListener('blur', up); inOrder('play', key, false); }; addEventListener('pointerup', up); addEventListener('pointercancel', up); addEventListener('blur', up); } };
  const el = h(`.pad.k${p.color}` + (p.missing ? '.miss' : ''), { style: { '--i': Math.max(0, i) } },
    h('button.body', { type: 'button', 'aria-label': `Play ${p.name}` + (p.hotkey ? `, hotkey ${p.hotkey}` : ''), onpointerdown: down, oncontextmenu: e => { e.preventDefault(); editPad(key); },
      onkeydown: e => { if ((e.key === 'Enter' || e.key === ' ') && !e.repeat) { e.preventDefault(); press(e); } }, onkeyup: e => { if (e.key === ' ' || e.key === 'Enter') { e.preventDefault(); if (p.mode === 'hold') inOrder('play', key, false); } } },
      h('.sticker', {}, h('span', {}, p.name)), h('.cap', {}, p.hotkey && h('kbd' + (p.bad_key ? '.bad' : ''), { title: p.bad_key ? 'This key does not exist on your keyboard' : '' }, p.hotkey), loop && icon(loop)),
      h('.win', {}, h('.disc'), h('.shutter')), h('.laser')),
    h('button.more', { type: 'button', 'aria-label': `Edit ${p.name}`, title: 'Edit', onclick: () => editPad(key) }, icon('more')),
    h('.grip', { draggable: 'true', title: 'Drag to move', ondragstart: e => { moving = key; e.dataTransfer.effectAllowed = 'move'; e.dataTransfer.setData('text/plain', key); e.dataTransfer.setDragImage(el, 40, 40); }, ondragend: () => { moving = null; } }, icon('grip')));
  if (i < 0) el.style.animation = 'none';
  padEls[key] = el;
  return dropTarget(el, key);
}

async function addFiles(files, key) {
  let ok = 0;
  if (files.length > 1) toast(`Loading ${files.length} sounds`);
  for (const f of files) {
    try {
      await upload(f, S.bank, files.length === 1 ? key : null); ok++;
    } catch (e) { toast(e.message, 'error'); }
  }
  if (ok) toast(ok === 1 ? 'Sound added' : `${ok} sounds added`, 'ok');
  page = 'pads'; await act(refresh);
}

/* ------------------------------------------------------------------ dialogs */
let onClose = null, lastFocus = null;
function modal(el, close) { if ($('#modal').firstChild) el.classList.add('again'); else lastFocus = document.activeElement; el.setAttribute('role', 'dialog'); el.setAttribute('aria-modal', 'true'); $('#modal').replaceChildren(el); onClose = close || null; $('#app').inert = true; const f = el.querySelector('button, input, select'); f && f.focus(); }
function closeModal() { $('#modal').replaceChildren(); $('#app').inert = false; const f = onClose; onClose = null; f && f(); if (lastFocus && lastFocus.isConnected) lastFocus.focus(); }
addEventListener('keydown', e => { if (e.key === 'Escape' && $('#modal').firstChild && !learning && !$('#modal .noesc')) closeModal(); });
$('#modal').addEventListener('pointerdown', e => { if (e.target === e.currentTarget && !$('#modal .noesc')) closeModal(); });

/* Why nobody hears the mic: the two reasons that are easy to miss */
const typedKey = k => /^(shift\+)?(.|space|plus|comma)$/.test(k);
function micNote() {
  const k = S.typed.mute, K = k && k.toUpperCase(), key = v => act(async () => { await api('set_key', 'mute', v); await refresh(); toast(`${v} now mutes your mic`, 'ok'); }), link = (t, f) => h('button', { type: 'button', style: { 'text-decoration': 'underline' }, onclick: f }, t);
  return [S.strips[0].mute > .5 && S.wanted.in0 && h('.note.warn', {}, h('b', {}, 'Your mic is muted, so nobody hears it. '), link('Unmute', () => { setP('strip', 0, 'mute', 0); drawTransport(); drawMixer(); drawPage(false); })),
    k && h('.note.warn', {}, h('b', {}, `Your key for "Mute mic" is just ${K}. `), `Every time you type ${K}, in any program, your mic goes off or on. `, link(`Use ctrl+shift+${k.split('+').pop()}`, () => key('ctrl+shift+' + k.split('+').pop())), ' or ', link('choose another key', () => { go('setup'); setTimeout(() => { const b = document.querySelector('.keyrow[data-key=mute] .keybtn'); if (b) { b.scrollIntoView({ block: 'center' }); b.focus(); } }, 120); }))];
}
let learning = false;
function keyButton(value, save, label) {
  const b = h('button.keybtn', { type: 'button', 'aria-label': `${label}: ${value || 'none'}. Change`, onclick: () => act(async () => {
    if (learning) return;
    learning = true; b.classList.add('wait'); b.textContent = 'Press a key';
    try { const k = await api('learn_key'); if (k) { await save(k); value = k; if (typedKey(k)) { const safe = 'ctrl+shift+' + k.split('+').pop(); toast(`You also type ${k.toUpperCase()}. This key then works in every program, with every word.`, 'info', () => act(async () => { await save(safe); }), `Use ${safe}`); } } } finally { setTimeout(() => { learning = false; }, 60); b.classList.remove('wait'); b.textContent = value || 'Set key'; }
  }) }, value || 'Set key');
  return b;
}
async function editPad(key) {
  let p = S.pads[key], w = null, live = null;
  const save = patch => { Object.assign(p, patch); if (patch.name != null && padEls[key]) padEls[key].querySelector('.sticker span').textContent = patch.name; clearTimeout(live); return new Promise(r => { live = setTimeout(() => r(act(() => api('update_pad', key, patch.name != null || patch.hotkey != null ? patch : pick()))), 60); }); };
  const pick = () => Object.fromEntries(['name', 'mode', 'gain', 'pan', 'speed', 'start', 'end', 'fade_in', 'fade_out', 'loop', 'reverse', 'solo', 'color'].map(k => [k, p[k]]));
  const cv = h('canvas', { id: 'wave', role: 'img', 'aria-label': 'Waveform. Drag the edges to trim, drag the round handles for fades.' }), info = h('span.dim.num');
  const kGain = knob({ label: 'Volume', min: -40, max: 12, def: 0, value: p.gain, fmt: FMT.db, set: v => save({ gain: v }) });
  const ks = h('.ks.row', { style: { gap: '4px' } }, kGain, knob({ label: 'Pan', min: -1, max: 1, def: 0, value: p.pan, fmt: FMT.pan, set: v => save({ pan: v }) }), knob({ label: 'Speed', min: .25, max: 4, def: 1, log: true, snap: 1, value: p.speed, fmt: FMT.sp, set: v => save({ speed: v }) }),
    knob({ label: 'Fade in', min: 0, max: 5, def: 0, value: Math.min(5, p.fade_in), fmt: FMT.s, set: v => { save({ fade_in: v }); draw(); } }), knob({ label: 'Fade out', min: 0, max: 5, def: 0, value: Math.min(5, p.fade_out), fmt: FMT.s, set: v => { save({ fade_out: v }); draw(); } }));
  const name = h('input.text', { value: p.name, maxlength: 80, 'aria-label': 'Name', style: { flex: '1', 'font-size': '18px', height: '44px' }, oninput: e => save({ name: e.target.value }) });
  function draw() {
    if (!cv.isConnected) return;
    const [g, W, H] = fit(cv), lit = css('--lit'), un = css('--unlit'), ac = css('--accent');
    if (!w) { g.fillStyle = lit; g.font = '14px Bahnschrift'; g.fillText(p.missing ? 'The file is missing. Choose Replace sound.' : 'Reading', 16, 26); return; }
    const end = p.end || w.sec, X = s => s / w.sec * W, a = X(p.start), b = X(end), mid = H / 2, sc = (H / 2 - 12) * Math.min(3, 10 ** (p.gain / 20)), rise = draw.r = Math.min(1, (draw.r || 0) + (calm() ? 1 : .09));
    w.peaks.forEach(([lo, hi], i) => {
      const x = i / w.peaks.length * W, s = i / w.peaks.length * w.sec, on = s >= p.start && s <= end;
      let f = 1; if (on) { if (p.fade_in && s < p.start + p.fade_in) f = (s - p.start) / p.fade_in; if (p.fade_out && s > end - p.fade_out) f = Math.min(f, (end - s) / p.fade_out); }
      const t = clamp(-hi * sc * f * rise, -mid, 0), u = clamp(-lo * sc * f * rise, 0, mid);
      g.fillStyle = on ? lit : un; g.fillRect(x, mid + t, Math.max(1, W / w.peaks.length - .6), Math.max(1.500, u - t));
    });
    g.fillStyle = ac; g.fillRect(a, 0, 3, H); g.fillRect(b - 3, 0, 3, H); g.fillRect(a, 0, 14, 20); g.fillRect(b - 14, 0, 14, 20);
    g.strokeStyle = g.fillStyle = lit; g.lineWidth = 1.500; const fi = X(p.start + p.fade_in), fo = X(end - p.fade_out);
    g.beginPath(); g.moveTo(a, H - 8); g.lineTo(fi, 8); g.moveTo(b, H - 8); g.lineTo(fo, 8); g.stroke();
    for (const x of [clamp(fi, 20, W - 20), clamp(fo, 20, W - 20)]) { g.beginPath(); g.arc(x, 30, 6, 0, 7); g.fill(); }
    if (T && (T.v != null || T.p[key] != null)) { g.fillStyle = css('--accent'); g.fillRect(X(T.v != null ? T.v : p.start + T.p[key] * (end - p.start)), 0, 2, H); }
    info.textContent = `${(end - p.start).toFixed(2)} s of ${w.sec.toFixed(2)} s`;
    if (rise < 1) requestAnimationFrame(draw);
  }
  draw.key = key; waveDraw = draw;
  cv.addEventListener('pointerdown', e => {
    if (!w) return;
    cv.setPointerCapture(e.pointerId); dragging++;
    const W = cv.clientWidth, end = () => p.end || w.sec, X = s => s / w.sec * W, x0 = e.offsetX, y0 = e.offsetY;
    const near = [['start', X(p.start), 0], ['end', X(end()), 0], ['fade_in', clamp(X(p.start + p.fade_in), 20, W - 20), 30], ['fade_out', clamp(X(end() - p.fade_out), 20, W - 20), 30]].map(([n, x, y]) => [n, Math.abs(x - x0) + (y ? Math.abs(y - y0) : y0 > 22 && y0 < 42 ? 6 : 0)]).sort((a, b) => a[1] - b[1])[0];
    const what = near[1] < 22 ? near[0] : null;
    const mv = e => {
      const s = clamp(e.offsetX / W, 0, 1) * w.sec, E = end();
      if (what === 'start') p.start = clamp(s, 0, E - .03); else if (what === 'end') p.end = clamp(s, p.start + .03, w.sec);
      else if (what === 'fade_in') p.fade_in = clamp(s - p.start, 0, E - p.start - p.fade_out); else if (what === 'fade_out') p.fade_out = clamp(E - s, 0, E - p.start - p.fade_in);
      const len = end() - p.start; p.fade_in = Math.min(p.fade_in, len); p.fade_out = Math.min(p.fade_out, len - p.fade_in);
      if (what) { save({}); draw(); }
    };
    const up = () => { dragging--; cv.removeEventListener('pointermove', mv); cv.removeEventListener('pointerup', up); if (!what) { const at = clamp(x0 / W, 0, 1) * w.sec, q = want = { id: 'pad:' + key, done: false }; paintPlay(); act(() => inOrder('preview', key, pick(), at)).then(() => { q.done = true; }); } };
    cv.addEventListener('pointermove', mv); cv.addEventListener('pointerup', up);
  });
  const modes = { once: `Same as all pads: pressing it again ${AGAIN[S.again]}. Change that on the Pads page.`, restart: 'Every press starts it over.', overlap: 'Every press plays it again, on top of itself.', toggle: 'Press to play, press again to stop.', hold: 'Plays only while you hold the key.' };
  const hint = h('p.dim', {}, modes[p.mode]);
  const hk = h('.row', {});
  const drawHk = () => hk.replaceChildren(keyButton(p.hotkey, async k => { await api('update_pad', key, { hotkey: k }); p.hotkey = k; drawHk(); }, 'Hotkey'), p.hotkey ? btn('Clear', () => act(async () => { await api('update_pad', key, { hotkey: '' }); p.hotkey = ''; drawHk(); })) : '', p.hotkey && /^[a-z0-9]$/.test(p.hotkey) ? h('span.dim', {}, 'Also fires while you type in other apps. Add ctrl to avoid that.') : '');
  drawHk();
  modal(h('.dlg', { 'aria-label': `Edit ${p.name}` }, h('.row', {}, name, btn('Done', closeModal, 'go')), cv,
    h('.row', {}, playBtn('pad:' + key, p.name, () => inOrder('preview', key, pick()), { text: 'Play in headphones' }), btn('Trim silence', () => { if (w) { [p.start, p.end] = w.trim; save({}); draw(); } }), btn('Even out volume', () => { if (w) { kGain.put(w.auto_gain); save({ gain: w.auto_gain }); draw(); } }), h('.sp'), info),
    h('.cols', {}, h('div', {}, h('.row', {}, h('h3', {}, 'Hotkey'), hk), h('div', { style: { margin: '14px 0 6px' } }, seg([['once', 'Like all pads'], ['restart', 'Start over'], ['overlap', 'Overlap'], ['toggle', 'Stop'], ['hold', 'Hold']], p.mode, v => { hint.textContent = modes[v]; save({ mode: v }); }, 'Play mode')), hint,
      h('.row', { style: { 'margin-top': '10px' } }, sw('Loop', p.loop, v => save({ loop: v })), sw('Backwards', p.reverse, v => save({ reverse: v })), sw('Stop other pads', p.solo, v => save({ solo: v })))), ks),
    h('.row', { style: { 'margin-top': '16px' } }, h('.sws', { role: 'group', 'aria-label': 'Colour' }, [...Array(8).keys()].map(i => { const b = h('button.pad.k' + i, { type: 'button', 'aria-label': `Colour ${i + 1}`, 'aria-pressed': String(i === p.color), style: { background: 'var(--c)', animation: 'none', 'aspect-ratio': '1' }, onclick: () => { [...b.parentNode.children].forEach(x => x.setAttribute('aria-pressed', x === b)); save({ color: i }); } }); return b; })), h('.sp'),
      btn('Replace sound', () => { closeModal(); pickFiles(key); }), btn('Duplicate', () => act(async () => { await api('duplicate_pad', key); closeModal(); })), btn('Delete pad', () => act(async () => { const old = await api('delete_pad', key); closeModal(); toast(`Deleted "${p.name}"`, 'info', () => act(async () => { await api('restore_pad', key, old); await refresh(); })); }), 'bad'))),
  () => { waveDraw = null; api('stop_preview'); act(async () => { await new Promise(r => setTimeout(r, 80)); await refresh(); }); });
  name.blur(); draw();
  try { w = await api('waveform', key); } catch (e) { if (!p.missing) toast(e.message, 'error'); }
  draw();
}
let waveDraw = null;

/* ------------------------------------------------------------------ voice */
const pickVox = k => act(async () => { await api('set_voice', k); await refresh(); });
const voxTile = (k, i) => h('button.vo', { type: 'button', 'data-vo': k, 'aria-pressed': String(S.voice === k), title: 'Right-click to set a hotkey', style: { '--i': i }, onclick: () => pickVox(k), oncontextmenu: e => { e.preventDefault(); voxKey(k); } },
  h('i', {}, h('span', {}, print(k, S.voices[k].p))), h('b', {}, S.voices[k].label), S.voice_keys[k] && h('kbd', {}, S.voice_keys[k]));
function voxFold(g) { /* one kind of voice. Folded it shows how many there are and which one is on */
  const l = Object.keys(S.voices).filter(k => S.voices[k].group === g), on = l.includes(S.voice), body = h('.foldb', {}, h('div', {}, h('.vox', {}, l.map(voxTile))));
  const put = o => { head.setAttribute('aria-expanded', o); body.classList.toggle('open', o); body.inert = !o; };
  const head = h('button.foldh', { type: 'button', onclick: () => { const o = !S.vox_open.includes(g); setPref('vox_open', o ? [...S.vox_open, g] : S.vox_open.filter(x => x !== g)); put(o); foldAll.b.textContent = S.vox_open.length ? 'Fold all' : 'Open all'; } }, icon('chev'), h('b', {}, g), h('span.dim.num', {}, l.length), on && h('em', {}, S.voices[S.voice].label));
  put(S.vox_open.includes(g));
  return h('section.fold', { 'data-g': g }, head, body);
}
function foldAll(groups) {
  return foldAll.b = btn(S.vox_open.length ? 'Fold all' : 'Open all', () => { const o = !S.vox_open.length; for (const g of groups) if (S.vox_open.includes(g) !== o) document.querySelector(`[data-g="${g}"] .foldh`).click(); });
}
function voxKey(k) { /* right-click on a voice: the next key you press is its hotkey */
  const v = S.voices[k], had = S.voice_keys[k], done = async t => { await api('set_voice_key', k, t); closeModal(); await refresh(); toast(t ? `${t} now switches to ${v.label}` : `${v.label} has no hotkey any more`, 'ok'); const b = document.querySelector(`.quick [data-vo="${k}"], .foldb.open [data-vo="${k}"]`); b && b.focus(); };
  const kb = keyButton(had, done, `Hotkey for ${v.label}`);
  modal(h('.dlg.small', { 'aria-label': `Hotkey for ${v.label}` }, h('h2', {}, v.label), h('p.dim', {}, k === 'off' ? 'Press a key, for example F5 or ctrl+1. It brings your own voice back, in every program.' : 'Press a key, for example F5 or ctrl+1. It works in every program. Press it again to go back to your own voice.'),
    h('.row', { style: { 'margin-top': '14px' } }, kb, had && btn('Remove hotkey', () => act(() => done(''))), h('.sp'), btn('Close', closeModal))), () => api('cancel_learn'));
  if (!had) kb.click();
}
const TONE_ICON = { isolation: 'iso', natural: 'leaf', broadcast: 'tower', stream: 'screen', soft: 'moon', raw: 'sine' };
function pgVoice() {
  const m = S.strips[0], hear = m.routeA > .5, groups = [...new Set(Object.values(S.voices).map(v => v.group))].filter(Boolean), K = (n, l, f, x) => pk('strip', 0, n, l, f, x);
  const top = h('.row', {}, seg([['simple', 'Simple'], ['studio', 'Studio']], view, v => { view = v; drawPage(true); }, 'Detail'), h('.sp'),
    playBtn('mic', 'my voice', micTest, { text: 'Hear my voice', talk: true }), btn('Set up my voice for me', () => tuneFlow(), 'go'));
  if (view === 'studio') return h('div', {}, top, micNote(), studio());
  return h('div', {}, top, micNote(), h('h2', { style: { 'margin-top': '18px' } }, 'Mic sound'),
    h('.tones', {}, Object.entries(S.tones).map(([k, t]) => h('button.tone', { type: 'button', 'aria-pressed': String(S.tone === k), onclick: () => act(async () => { await api('set_tone', k); await refresh(); }) }, h('b', {}, icon(TONE_ICON[k]), t.label), h('span', {}, t.hint)))),
    m.iso_on > .5 ? h('.fine', {}, h('.ks', {}, S.tone === 'natural' ? pk('strip', 0, 'room', 'Room sound', 'pct') : pk('strip', 0, 'iso', 'How strict', 'pct')), h('p.dim', {}, S.tone === 'natural' ? 'How much of your room and its noises stays. At 0 % only voices are left.' : 'Higher also shuts out quieter voices, like a TV or someone else in the room. Lower it if your own soft words go missing.'), sw('Keep whispers', m.whis > .5, v => setP('strip', 0, 'whis', v ? 1 : 0), { title: 'Hears when you whisper close to the mic, lets it through and makes it a little louder' })) : '',
    h('.fine', {}, h('p', {}, h('b', {}, 'Only my voice'), h('br'), h('span.dim', {}, S.knows_me ? 'Also shuts out other people in your room, even when they are loud. Adds a little delay and uses more of your processor.' : 'Shuts out other people in your room too. OSP has to hear you talk once, for about ten seconds. What it learns stays on this computer.')),
      S.knows_me ? h('.row', {}, btn('Learn again', learnMe), btn('Forget', () => act(async () => { await api('forget_me'); await refresh(); toast('OSP forgot your voice', 'ok'); })), sw(m.me > .5 ? 'On' : 'Off', m.me > .5, v => act(async () => { await setP('strip', 0, 'me', v ? 1 : 0); drawPage(false); }))) : btn('Teach OSP my voice', learnMe, 'go')),
    h('.row', {}, h('h2', {}, 'Voice changer'), h('.sp'), foldAll(groups)),
    h('.vox.quick', {}, [...new Set(['off', S.voice, ...Object.keys(S.voices).filter(k => S.voice_keys[k])])].map(voxTile), h('p.dim', {}, 'Right-click a voice to give it a hotkey. Press the key again to go back to your own voice.')),
    S.voice !== 'off' ? h('.fine', {}, h('.ks', {}, m.human > .5 ? [K('pitch', 'Pitch', 'st'), K('form', 'Small mouth', 'st'), K('breath', 'Airy', 'pct'), K('expr', 'Melody', 'pct'), K('rough', 'Rough', 'pct')] : [K('pitch', 'Pitch', 'st'), K('drive', 'Drive', 'pct'), K('chorus', 'Chorus', 'pct')], m.rev_on > .5 ? K('rev_mix', 'Reverb', 'pct') : ''),
      h('p.dim', {}, h('b', {}, S.voices[S.voice].label), m.aim > 1 ? ' listens to how high you talk and adjusts itself. Turn these to make it fit you even better.' : ' is on. Turn these to make it your own.', h('br'), btn('Back to my voice', () => pickVox('off')))) : '',
    h('.folds', {}, groups.map(voxFold)),
    h('.row', { style: { 'margin-top': '14px' } }, sw('Hear myself in the headphones', hear, v => { setP('strip', 0, 'routeA', v ? 1 : 0); drawMixer(); if (v) toast('Use headphones, not speakers, or the mic will squeal.'); }), sw('Push to talk', S.ptt, (v, b) => act(async () => { if (v && !S.keys.ptt) { b.setAttribute('aria-checked', 'false'); go('setup'); throw new Oops('First choose a push-to-talk key under Hotkeys.'); } await api('set_ptt', v); await refresh(); }))));
}
async function micTest(b) {
  let n = 4; const say = t => { b.lastChild.textContent = t; }; say(`Talk now, ${n}`);
  const iv = setInterval(() => say(--n > 0 ? `Talk now, ${n}` : 'One moment'), 1000);
  try { await api('mic_test', 4); } finally { clearInterval(iv); say('Hear my voice'); }
}
function tuneUI(box, done) {
  const bar = h('i'), title = h('h3', { style: { 'font-size': '18px', margin: '14px 0 8px' } }, 'First stay quiet for 2 seconds, then talk for 5.'), msg = h('p.dim', {}, 'OSP measures your room and your voice, then sets the level, noise removal and gate.');
  const start = btn('Start', () => act(async () => {
    start.disabled = true;
    try {
      title.textContent = 'Stay quiet'; msg.textContent = 'Listening to the room.'; await api('tune_noise');
      title.textContent = 'Now talk'; msg.textContent = 'Say anything, as loud as you normally do.';
      const r = await api('tune_voice'); await load(); drawMixer();
      title.textContent = 'Your voice is set'; msg.textContent = `Level ${r.trim > 0 ? '+' : ''}${r.trim} dB, ${r.iso ? 'voice isolation on' : `noise removal ${r.nr} dB`}. Your voice is ${r.snr} dB above the room.` + (r.clipped ? ' It was too loud for Windows: lower the mic volume in Windows sound settings, then run this again.' : '');
      start.textContent = 'Run again'; done && done();
    } catch (e) { title.textContent = 'That did not work'; msg.textContent = e.message; start.textContent = 'Try again'; }
    start.disabled = false;
  }), 'go');
  meterBar = v => { bar.style.transform = `scaleX(${v})`; };
  box.append(title, h('.big', {}, bar), h('div', { style: { margin: '12px 0' } }, msg), start);
}
let meterBar = null;
/* OSP listens until it has heard six seconds of real talking */
function learnMe() {
  const bar = h('i', { style: { transform: 'scaleX(0)' } }), say = h('p.dim', {}, 'Talk the way you normally do, for example about your day or a game you like. The bar only moves while you talk.'), row = h('.row', { style: { 'margin-top': '18px' } }, h('.sp'), btn('Cancel', () => closeModal()));
  let done = false; const d = h('.dlg.wiz', { 'aria-label': 'Teach OSP my voice' }, h('h2', {}, 'Just talk'), say, h('.gauge.big', {}, bar), row);
  act(async () => {
    await api('learn_me'); modal(d, () => { if (!done) run('learn_cancel'); });
    while (d.isConnected && !done) {
      await wait(200); if (!d.isConnected) return;
      let v; try { v = await api('learn_state'); } catch (e) { closeModal(); throw e; }
      bar.style.transform = `scaleX(${Math.min(1, v)})`;
      if (v >= 1) { done = true; await refresh(); say.textContent = 'OSP knows your voice now. Other people in your room are shut out. You can switch this off at any time.'; d.querySelector('h2').textContent = 'Done'; fill(row, h('.sp'), btn('Good', () => { closeModal(); drawPage(false); }, 'go')); }
    }
  });
}
function tuneFlow() { const b = h('div'); modal(h('.dlg.wiz', {}, h('h2', {}, 'Set up my voice'), b, h('.row', { style: { 'margin-top': '18px' } }, h('.sp'), btn('Done', closeModal))), () => { meterBar = null; refresh(); }); tuneUI(b); }

function studio() {
  if (!strips().includes(chan)) chan = 0;
  const s = S.strips[chan], K = (n, l, f, x) => pk('strip', chan, n, l, f, x);
  const mod = (title, j, on, cls, ...kids) => h('section.mod' + cls, { 'aria-label': title }, h('header', {}, on ? sw(h('h3', {}, title), s[on] > .5, v => { setP('strip', chan, on, v ? 1 : 0); }) : h('h3', {}, title), h('.sp'), icon(j)), ...kids);
  const gr = kind => { const i = h('i'); grBars.push([kind, i]); return h('.gr', { title: 'How much it is turning down right now' }, i); };
  const ks = (...a) => h('.ks', {}, a);
  const m = [
    mod('Level', 'level', null, '', ks(K('trim', 'Input gain', 'db'), K('pan', 'Pan', 'pan'), ...(chan ? [K('duck', 'Duck', 'db', { fmt: v => v < .1 ? 'Off' : '-' + v.toFixed(0) + ' dB' })] : [])), chan ? h('p', {}, 'Duck lowers this while you talk.') : ''),
    mod('Low cut', 'low', 'hpf_on', '', ks(K('hpf', 'Below', 'hz', { log: true }))),
    mod('Voice isolation', 'iso', 'iso_on', '', ks(K('iso', 'How strict', 'pct'), chan === 0 && K('room', 'Room sound', 'pct')), sw('Keep whispers', s.whis > .5, v => setP('strip', chan, 'whis', v ? 1 : 0)), chan === 0 && S.knows_me && sw('Only my voice', s.me > .5, v => setP('strip', 0, 'me', v ? 1 : 0)), h('p', {}, 'Keeps voices, removes everything else.')),
    mod('Noise removal', 'noise', 'nr_on', '', ks(K('nr', 'Amount', 'dbn')), h('p', {}, 'Simple hiss filter. Rests while Voice isolation is on.')),
    mod('Equalizer', 'eq', 'eq_on', '.wide', eqPanel()),
    mod('Gate', 'gate', 'gate_on', '', ks(K('gate_thr', 'Opens at', 'db'), K('gate_range', 'Lowers by', 'dbn'), K('gate_hold', 'Hold', 'ms'), K('gate_att', 'Attack', 'ms', { log: true }), K('gate_rel', 'Release', 'ms', { log: true })), gr('gate')),
    mod('Compressor', 'comp', 'comp_on', '', ks(K('comp_thr', 'Threshold', 'db'), K('comp_ratio', 'Ratio', 'ratio', { log: true }), K('comp_make', 'Make-up', 'db'), K('comp_att', 'Attack', 'ms', { log: true }), K('comp_rel', 'Release', 'ms', { log: true }), K('comp_knee', 'Knee', 'dbn')), gr('comp')),
    mod('De-esser', 'ess', 'ds_on', '', ks(K('ds', 'Amount', 'pct'), K('ds_f', 'From', 'hz', { log: true }))),
    mod('Voice effects', 'star', 'fx_on', '', ks(K('pitch', 'Pitch', 'st'), K('ring', 'Robot', 'pct'), K('ring_f', 'Robot tone', 'hz', { log: true }), K('drive', 'Drive', 'pct'), K('crush', 'Crush', 'pct'), K('phone', 'Phone', 'pct'), K('chorus', 'Chorus', 'pct'), K('muff', 'Muffled', 'pct'))),
    mod('Human voice', 'person', 'human', '.wide', ks(K('aim', 'Talks at', 'aim'), K('form', 'Small mouth', 'st'), K('expr', 'Melody', 'pct'), K('breath', 'Airy', 'pct'), K('rough', 'Rough', 'pct'), K('vib', 'Trembling', 'pct'), K('bright', 'Bright', 'pct')), h('p', {}, 'Moves pitch and mouth size separately, so it still sounds like a person. Needs Voice effects on. For voices only, not music.')),
    mod('Hard tune', 'steps', null, '', ks(K('tune', 'Amount', 'pct')), h('.row', {}, h('select', { 'aria-label': 'Key', onchange: e => setP('strip', chan, 'key', +e.target.value) }, 'C C# D D# E F F# G G# A A# B'.split(' ').map((n, i) => h('option', { value: String(i), selected: i === s.key }, n))), h('select', { 'aria-label': 'Scale', onchange: e => setP('strip', chan, 'scale', +e.target.value) }, ['All notes', 'Major', 'Minor'].map((n, i) => h('option', { value: String(i), selected: i === s.scale }, n)))), h('p', { style: { 'margin-top': '6px' } }, 'Needs Voice effects on.')),
    mod('Echo', 'echo', 'echo_on', '', ks(K('echo_t', 'Time', 'ms', { log: true }), K('echo_fb', 'Repeats', 'pct'), K('echo_mix', 'Mix', 'pct'))),
    mod('Reverb', 'room', 'rev_on', '', ks(K('rev_mix', 'Mix', 'pct'), K('rev_size', 'Size', 'pct'), K('rev_decay', 'Tail', 's', { log: true }), K('rev_damp', 'Softness', 'pct'))),
    mod('Output limiter', 'limit', null, '', ks(...outs().map(b => OUTS[b]).map((o, _, l) => [o, OUTS.indexOf(o)]).map(([o, i]) => pk('bus', i, 'ceil', `${o[0]} ceiling`, 'db'))), h('p', {}, 'Nothing ever gets louder than this.')),
  ];
  const scenes = h('.row', { style: { margin: '14px 0 0' } }, h('h3', {}, 'Scenes'), [1, 2, 3, 4].map(i => { const n = S.scenes[i]; return h('.seg', {}, h('button', { type: 'button', disabled: !n, title: n ? 'Load this scene' : 'Empty', onclick: () => act(async () => { await api('load_scene', i); await refresh(); toast(`Loaded ${n}`, 'ok'); }) }, n || `Empty ${i}`), h('button', { type: 'button', title: 'Save the whole mixer here', 'aria-label': `Save scene ${i}`, onclick: () => act(async () => { await api('save_scene', i, `Scene ${i}`); await refresh(); toast(`Saved Scene ${i}`, 'ok'); }) }, 'Save'),
    n && h('button.del', { type: 'button', title: 'Delete this scene', 'aria-label': `Delete ${n}`, onclick: () => act(async () => { await api('delete_scene', i); await refresh(); toast(`Deleted ${n}`, 'info', () => act(async () => { await api('undo_delete_scene', i); await refresh(); })); }) }, icon('x'))); }));
  return h('div', {}, h('.row', { style: { 'margin-top': '14px' } }, seg(strips().map(i => [i, nameOf(i)[0]]), chan, v => { chan = v; drawPage(true); }, 'Channel')), scenes, h('.rack', {}, m));
}
const F0 = 20, F1 = 20000;
let band = 1;
function eqPanel() {
  const cv = h('canvas', { id: 'eq', role: 'img', 'aria-label': 'Equalizer curve. Drag a point to change it, scroll to change its width.' }), ks = h('.ks'), s = S.strips[chan], ch = chan;
  const X = (f, W) => Math.log(f / F0) / Math.log(F1 / F0) * W, Y = (g, H) => H / 2 - g / 18 * (H / 2 - 12);
  const freqs = [...Array(140).keys()].map(i => F0 * (F1 / F0) ** (i / 139));
  let curve = null, sp = [], wait = false, again = false, kn = [];
  const fetchC = async () => { if (wait) { again = true; return; } wait = true; do { again = false; curve = await api('eq_curve', ch, freqs).catch(() => curve); } while (again); wait = false; g.draw(); };
  const sel = b => { band = b; kn = ['f', 'g', 'q'].map((k, i) => pk('strip', ch, `eq${b}${k}`, ['Frequency', 'Gain', 'Focus'][i], ['hz', 'db', 'x'][i], { log: i !== 1, also: () => fetchC() })); ks.replaceChildren(...kn); g.draw(); };
  const touch = () => { if (s.eq_on < .5) { setP('strip', ch, 'eq_on', 1); const t = cv.closest('.mod').querySelector('.sw'); t && t.setAttribute('aria-checked', 'true'); } };
  const g = { spec: a => { sp = a.map((v, i) => Math.max(v, (sp[i] ?? -90) - 2.500)); g.draw(); }, draw: () => {
    if (!cv.isConnected) return;
    const [c, W, H] = fit(cv), lit = css('--lit'), un = css('--unlit');
    c.strokeStyle = un; c.fillStyle = lit; c.font = '11px Bahnschrift'; c.lineWidth = 1;
    for (const f of [50, 100, 200, 500, 1000, 2000, 5000, 10000]) { c.beginPath(); c.moveTo(X(f, W), 0); c.lineTo(X(f, W), H); c.stroke(); c.globalAlpha = .75; c.fillText(f >= 1000 ? f / 1000 + 'k' : f, X(f, W) + 3, H - 5); c.globalAlpha = 1; }
    for (const d of [-12, 0, 12]) { c.beginPath(); c.moveTo(0, Y(d, H)); c.lineTo(W, Y(d, H)); c.stroke(); }
    c.fillStyle = un; sp.forEach((v, i) => { const f0 = 30 * 600 ** (i / sp.length), f1 = 30 * 600 ** ((i + 1) / sp.length), hh = clamp((v + 80) / 80, 0, 1) * H; c.fillRect(X(f0, W), H - hh, X(f1, W) - X(f0, W) - 1.500, hh); });
    if (curve) { c.strokeStyle = lit; c.lineWidth = 2.500; c.beginPath(); curve.forEach((v, i) => c[i ? 'lineTo' : 'moveTo'](X(freqs[i], W), Y(s.eq_on > .5 ? v : 0, H))); c.stroke(); }
    for (let b = 1; b <= 6; b++) { const x = X(s[`eq${b}f`], W), y = Y(s[`eq${b}g`], H); c.beginPath(); c.arc(x, y, b === band ? 11 : 9, 0, 7); c.fillStyle = b === band ? css('--accent') : lit; c.fill(); c.fillStyle = b === band ? css('--on') : css('--lcd'); c.textAlign = 'center'; c.font = '600 11px Bahnschrift'; c.fillText(b, x, y + 4); c.textAlign = 'left'; }
  } };
  cv.addEventListener('pointerdown', e => {
    const W = cv.clientWidth, H = cv.clientHeight; let best = 1, d = 1e9;
    for (let b = 1; b <= 6; b++) { const q = Math.hypot(X(s[`eq${b}f`], W) - e.offsetX, Y(s[`eq${b}g`], H) - e.offsetY); if (q < d) { d = q; best = b; } }
    sel(best); if (d > 26) return;
    cv.setPointerCapture(e.pointerId); dragging++; touch();
    const mv = e => { const f = clamp(F0 * (F1 / F0) ** (e.offsetX / W), 20, 20000), gg = clamp((H / 2 - e.offsetY) / (H / 2 - 12) * 18, -18, 18); setP('strip', ch, `eq${best}f`, +f.toPrecision(4)); setP('strip', ch, `eq${best}g`, Math.abs(gg) < .4 ? 0 : +gg.toFixed(1)); kn[0].put(s[`eq${best}f`]); kn[1].put(s[`eq${best}g`]); g.draw(); fetchC(); };
    const up = () => { dragging--; cv.removeEventListener('pointermove', mv); cv.removeEventListener('pointerup', up); };
    cv.addEventListener('pointermove', mv); cv.addEventListener('pointerup', up);
  });
  cv.addEventListener('wheel', e => { e.preventDefault(); const n = `eq${band}q`; setP('strip', ch, n, +clamp(s[n] * (e.deltaY < 0 ? 1.120 : 1 / 1.120), .2, 10).toPrecision(3)); kn[2].put(s[n]); fetchC(); }, { passive: false });
  cv.addEventListener('dblclick', () => { setP('strip', ch, `eq${band}g`, 0); kn[1].put(0); fetchC(); });
  eqG = g; sel(band); fetchC();
  return h('div', {}, cv, h('.row', { style: { 'margin-top': '8px' } }, ks, h('p', { style: { flex: '1', 'min-width': '160px' } }, 'Drag a point. Scroll for focus. Double-click to reset it.')));
}

/* Plays the test sound and says where, because silence is usually a wrong device or a low Windows volume */
function testBtn(b) {
  const out = h('p', { role: 'status', style: { 'margin-top': '10px' } });
  return h('div', {}, playBtn('test:' + b, 'a test sound', async () => { out.textContent = ''; const r = await inOrder('chime', b); out.textContent = r ? `Playing on ${r.name}, Windows volume ${r.volume} %. Nothing to hear? Pick the other output, or turn that volume up.` : ''; }, { text: 'Play a test sound' }), out);
}
/* Says live whether Discord, OBS or a game hears OSP or goes around it */
function hearNote() {
  const box = h('.note', { role: 'status' }); let sig = '';
  const draw = r => {
    const far = r.far, bad = r.apps.filter(a => !a.hears).map(a => a.name), ok = r.apps.filter(a => a.hears).map(a => a.name), list = l => l.join(' and ');
    box.classList.toggle('warn', !far || !!bad.length);
    box.replaceChildren(...(!far ? ['Other people cannot hear OSP yet: B Stream needs a virtual cable. ', h('button', { type: 'button', style: { 'text-decoration': 'underline' }, onclick: plugCable }, 'Plug one in')]
      : bad.length ? [h('b', {}, `${list(bad)} ${bad.length > 1 ? 'use' : 'uses'} your microphone directly, so other people do not hear OSP.`), h('br'), bad.includes('Discord') ? 'In Discord: Settings, Voice & Video, Input Device, choose ' : 'There, choose this microphone: ', h('b', {}, `"${far}"`), '. This note changes by itself when it works.']
      : ok.length ? [h('b', {}, `${list(ok)} ${ok.length > 1 ? 'hear' : 'hears'} OSP.`), ' Your voice and pads go through.']
      : ['In Discord, OBS or your game, choose ', h('b', {}, `"${far}"`), ' as the microphone. In Discord: Settings, Voice & Video, Input Device.']));
  };
  const load = async () => { const r = await api('listeners').catch(() => null), now = JSON.stringify(r); if (r && now !== sig) { sig = now; draw(r); } if (box.isConnected) setTimeout(load, 1500); };
  setTimeout(load, 0); return box;
}

/* ------------------------------------------------------------------ cables */
let patch = null, armed = null, fresh = null;
const HUES = { 0: '#ef6a3c', 1: '#35a7c9', 2: '#d9a514', 3: '#8f6fe0', 4: '#3aa876', 5: '#e0679a', 6: '#8a9a2f', 7: '#c4574f', 8: '#4d74d6', 9: '#a5764a' };
let pinned = null;
const unbend = k => { if (S.bends[k]) { delete S.bends[k]; run('bends', S.bends); } };
const edge = e => { const p = $('#page'), r = p.getBoundingClientRect(); if (e.clientY > r.bottom - 44) p.scrollBy(0, 14); else if (e.clientY < r.top + 44) p.scrollBy(0, -14); }; /* long pages scroll along while you drag a plug */
const drop = (i, b, held) => { const g = kept.get(`${i}${b}`); if (g && g.at && !calm()) falling.push({ i, b: held === 's' ? b : null, at: g.at, t: performance.now() }); kept.delete(`${i}${b}`); };
const plugIn = (i, b) => { if (S.strips[i]['route' + OUTS[b][0]] > 0 || !noLoop(i, b)) return; unbend(`${i}${b}`); fresh = `${i}${b}`; setP('strip', i, 'route' + OUTS[b][0], 1); drawMixer(); drawPage(false); };
const unplug = (i, b, held) => { drop(i, b, held); unbend(`${i}${b}`); setP('strip', i, 'route' + OUTS[b][0], 0); drawMixer(); drawPage(false); };
/* A cable is a firm rope of 14 pieces: it swings once and lies still. Every piece is pulled to its place in the hanging curve and by its neighbours, so a tug travels along it. */
const NODES = 14, ropes = new Set(), kept = new Map(); let falling = [], ropeRun = 0, ropeLast = 0;
const paintRope = g => {
  const P = g.at, n = P.length - 1, f = v => v.toFixed(1); let d = `M${f(P[0][0])} ${f(P[0][1])}`;
  for (let i = 0; i < n; i++) { const a = P[i && i - 1], b = P[i], c = P[i + 1], e = P[Math.min(n, i + 2)]; d += `C${f(b[0] + (c[0] - a[0]) / 6)} ${f(b[1] + (c[1] - a[1]) / 6)} ${f(c[0] - (e[0] - b[0]) / 6)} ${f(c[1] - (e[1] - b[1]) / 6)} ${f(c[0])} ${f(c[1])}`; }
  for (const p of g.lines) p.setAttribute('d', d); g.hit && g.hit.setAttribute('d', d);
  [[0, 1], [n, n - 1]].forEach(([a, b], k) => g.plugs[k].setAttribute('transform', `translate(${f(P[a][0])} ${f(P[a][1])}) rotate(${f(Math.atan2(P[b][1] - P[a][1], P[b][0] - P[a][0]) * 57.296)})`));
};
const stepRopes = now => {
  let t = clamp((now - ropeLast) / 1000, .001, .034); ropeLast = now;
  for (; t > 0; t -= .004) { const h = Math.min(t, .004); for (const g of ropes) { const { at, to, v } = g, n = at.length - 1; at[0] = [...to[0]]; if (!g.fall) at[n] = [...to[n]];
    if (g.fall) for (const a of [0, 1]) v[n][a] += (60 * (to[n][a] - at[n][a]) + 2600 * (at[n - 1][a] - at[n][a] - to[n - 1][a] + to[n][a]) - 5 * v[n][a]) * h;
    for (let i = 1; i < n; i++) { const K = 200 + (g.hold == null ? 0 : 5000 * Math.exp(-((i - g.hold) ** 2) / 2)); for (const a of [0, 1]) v[i][a] += (K * (to[i][a] - at[i][a]) + 2600 * (at[i - 1][a] + at[i + 1][a] - 2 * at[i][a] - to[i - 1][a] - to[i + 1][a] + 2 * to[i][a]) - (g.hold == null ? 22 : 30) * v[i][a]) * h; }
    for (let i = 1; i < (g.fall ? n + 1 : n); i++) { at[i][0] += v[i][0] * h; at[i][1] += v[i][1] * h; } } }
  for (const g of ropes) {
    if (!g.isConnected) { ropes.delete(g); continue; }
    if (g.at.every((p, i) => Math.abs(p[0] - g.to[i][0]) + Math.abs(p[1] - g.to[i][1]) < .35 && Math.abs(g.v[i][0]) + Math.abs(g.v[i][1]) < 7)) { g.at = g.to.map(p => [...p]); g.v.forEach(p => p.fill(0)); ropes.delete(g); }
    paintRope(g);
  }
  ropeRun = ropes.size ? requestAnimationFrame(stepRopes) : 0;
};
const wake = g => { ropes.add(g); if (!ropeRun) { ropeLast = performance.now(); ropeRun = requestAnimationFrame(stepRopes); } };
const pose = (g, to) => { g.to = to; if (!g.at || calm()) { g.at = to.map(p => [...p]); g.v = to.map(() => [0, 0]); paintRope(g); } else wake(g); };
const PLUG = '<path class="boot" d="M5-7.500L19-6 31-4.200V4.200L19 6 5 7.500Z"/><path class="ribs" d="M14-6.500V6.500M18.500-6V6M23-5.300V5.300M27-4.700V4.700"/><g class="pin"><rect x="-29" y="-3" width="22" height="6" rx="2.500"/><path d="M-22-3V3M-16-3V3"/><rect class="barrel" x="-10" y="-8" width="17" height="16" rx="3"/><rect class="shine" x="-8" y="-6" width="13" height="3.500" rx="1.700"/></g><g class="cap"><circle class="rim" r="10.500"/><circle class="face" r="7.800"/><circle class="dot" r="2.600"/><path class="shine" d="M-5.500-3A6.300 6.300 0 0 1 2-6"/></g>';
function pgCables() {
  const svg = document.createElementNS(NS, 'svg'), use = strips(), to = [...outs(), REC], cabled = S.rec_on && S.globals.tap0 === TAP_REC, jacks = {}, bars2 = [], cables = [], grab = document.createElementNS(NS, 'svg');
  svg.setAttribute('class', 'wires'); grab.setAttribute('class', 'grab'); for (const s of [svg, grab]) s.setAttribute('aria-hidden', 'true');
  const wrap = h('.patch'), end = k => { const a = jacks[k].getBoundingClientRect(), w = wrap.getBoundingClientRect(); return [a.left - w.left + a.width / 2, a.top - w.top + a.height / 2]; };
  const wire = (i, free) => {
    const g = document.createElementNS(NS, 'g'); g.style.setProperty('--w', HUES[i]);
    g.lines = ['s', 'a', 'b', 'w', 'x', 'h', 'c'].map(c => { const p = document.createElementNS(NS, 'path'); p.setAttribute('class', c); g.append(p); return p; }); /* shadow, edge, cover, weave, weave, shine, signal */
    g.plugs = [0, 1].map(k => { const p = document.createElementNS(NS, 'g'); p.setAttribute('class', 'plug' + (free === k ? ' free' : '')); p.innerHTML = PLUG; g.append(p); return p; });
    svg.append(g); return g;
  };
  const shape = (g, a, b, sag, o, hit) => { if (hit) g.hit = hit; pose(g, Array.from({ length: NODES + 1 }, (_, k) => mid(a, b, sag, k / NODES, o))); };
  const mid = ([x0, y0], [x1, y1], sag, t, [ox, oy] = [0, 0]) => { const dx = Math.max(46, Math.abs(x1 - x0) * .42), u = 1 - t, f = (a, b, c, d) => u ** 3 * a + 3 * u * u * t * b + 3 * u * t * t * c + t ** 3 * d; return [f(x0, x0 + dx + ox, x1 - dx + ox, x1), f(y0, y0 + sag + oy, y1 + sag + oy, y1)]; };
  const under = (ev, from) => { const c = document.elementsFromPoint(ev.clientX, ev.clientY).map(n => n.closest('[data-end]')).find(Boolean); return c && c.dataset.end[0] !== from ? c : null; };
  const mark = () => { for (const [k, e] of Object.entries(jacks)) { e.classList.toggle('armed', k === armed); e.classList.toggle('want', !!armed && k[0] !== armed[0]); } };
  const join = (a, b) => { if (a[0] === b[0]) return false; const [s, o] = a[0] === 's' ? [a, b] : [b, a]; armed = null; plugIn(+s.slice(1), +o.slice(1)); mark(); return true; };
  const jack = (k, label) => {
    const e = h('button.jack', { type: 'button', 'aria-label': label, title: k[0] === 's' ? 'Drag a new cable from the empty hole, or pull a plug out' : 'Pull a plug out, or drag a cable to here' }, h('i'));
    if (k[0] === 's') e.style.setProperty('--w', HUES[+k.slice(1)]);
    jacks[k] = e;
    let moved = false;
    e.addEventListener('click', () => { if (moved) { moved = false; return; } if (armed && armed !== k && join(armed, k)) return; armed = armed === k ? null : k; mark(); });
    e.addEventListener('pointerdown', ev => {
      if (ev.button) return;
      const c = !(armed && armed[0] !== k[0]) && plugAt(k, ev); if (c) return pull(c, ev, k[0]); /* a plug that is in the socket comes out, an empty hole starts a new cable */
      moved = false; dragging++; e.setPointerCapture(ev.pointerId);
      const x = ev.clientX, y = ev.clientY; let g = null, over = null, sway = 0, last = y;
      const mv = ev => {
        if (!g) { if (Math.hypot(ev.clientX - x, ev.clientY - y) < 5) return; moved = true; g = wire(k[0] === 's' ? +k.slice(1) : 0, k[0] === 's' ? 1 : 0); g.classList.add('loose'); armed = k; mark(); }
        edge(ev); const w = wrap.getBoundingClientRect(), p = [ev.clientX - w.left, ev.clientY - w.top]; sway = sway * .8 + (last - ev.clientY) * .8; last = ev.clientY;
        shape(g, ...(k[0] === 's' ? [end(k), p] : [p, end(k)]), 70 + clamp(sway, -30, 30));
        const c = under(ev, k[0]); if (c !== over) { over && over.classList.remove('over'); c && c.classList.add('over'); over = c; }
      };
      const up = ev => {
        e.removeEventListener('pointermove', mv); e.removeEventListener('pointerup', up); e.removeEventListener('pointercancel', up);
        dragging--;
        if (!g) return;
        g.remove(); over && over.classList.remove('over'); armed = null; mark();
        const c = ev.type === 'pointerup' && under(ev, k[0]); if (c) join(k, c.dataset.end);
        setTimeout(() => { moved = false; }, 0);
      };
      e.addEventListener('pointermove', mv); e.addEventListener('pointerup', up); e.addEventListener('pointercancel', up);
    });
    return e;
  };
  const bar = o => { const i = h('i'); bars2.push([o, i]); return h('.lvl', {}, i); };
  const left = use.map(i => {
    const [n, j] = nameOf(i), k = inOf(i), st = S.status['in' + k], w = srcWant(i);
    const sub = i === 2 ? 'Your sounds' : !i ? null : st && st.state === 'waiting' ? 'Not open. It connects by itself when you start it.' : st && st.state === 'on' ? w.app === '*' ? 'Every program except OSP' : w.app ? 'Program' : w.bus ? 'The finished mix of this output' : S.feeds[i] != null ? `Input, fed by ${outName(S.feeds[i])}` : 'Input' : (st && st.error) || 'Off';
    return h('.end', { 'data-end': 's' + i, style: { '--w': HUES[i] } }, h('.what', {}, h('header', {}, icon(j), h('b', {}, n), h('.sp'), i !== 0 && i !== 2 && ico('x', `Remove ${n}`, () => act(async () => { await api('remove_source', k); await refresh(); }))), i ? h('small', {}, sub) : devSelect('in0'), bar(i * 5 + 1)), jack('s' + i, `${n}, output`));
  });
  const ns = S.strips.length * 5, right = to.map(b => {
    const [a, n, j] = OUTS[b]; if (b === REC) return recEnd(jack('o' + b, 'Recording, input'), bar(ns + b * 4), cabled);
    const again = !Object.values(S.wanted).some(w => w && w.bus === a), st = S.status['out' + b], cab = S.cables[b], pair = cab && short(st.name).replace(' Input', ' Output').replace(/Input$/, 'Output');
    return h('.end.dest', { 'data-end': 'o' + b }, jack('o' + b, `${n}, input`), h('.what', {}, h('header', {}, icon(j), h('b', {}, `${a} ${n}`), h('.sp'), b > 1 && ico('x', `Remove ${n}`, () => act(async () => { await api('remove_output', b); await refresh(); }))), devSelect('out' + b), pair ? h('small', {}, `${b === 1 ? 'Other programs hear it' : 'Comes out'} at "${pair}"`) : h('small', {}, ['What you hear', 'What other people hear. Needs a virtual cable.'][b] || 'One more place for your sound'),
      h('.row.acts', {}, cab && btn('Test cable', e => testCable(b, e.currentTarget)), again && btn('Use as source', () => addWant({ bus: a, name: outName(b) }), '', { title: `Show ${outName(b)} on the left too, so you can send it on` })), bar(ns + b * 4)));
  });
  use.forEach(i => to.forEach(b => {
    const [a, n] = OUTS[b], v = S.strips[i]['route' + a]; if (!(v > 0)) return;
    let tag = null; const quiet = v => tag && tag.classList.toggle('quiet', Math.abs(v - 1) < .005), g = wire(i), out = h('output'), kn = h('.lev'), nm = nameOf(i)[0], x = h('button', { type: 'button', 'aria-label': `Unplug ${nm} from ${n}`, title: 'Unplug', onclick: () => unplug(i, b) }, icon('x'));
    control(kn, { label: `${nm} to ${n}, volume`, min: .02, max: 2, def: 1, value: v, snap: 1, toT: v => v <= 1 ? v * .7 : .7 + (v - 1) * .3, toV: t => t <= .7 ? Math.max(.02, t / .7) : 1 + (t - .7) / .3, px: () => 150, fmt: FMT.pct, draw: (t, v) => { out.textContent = FMT.pct(v); quiet(v); g.style.setProperty('--thick', 4 + t * 5); }, set: v => setP('strip', i, 'route' + a, v) });
    kn.addEventListener('keydown', e => { if (e.key === 'Delete' || e.key === 'Backspace') unplug(i, b); });
    kn.append(out);
    tag = h('.tag', { style: { '--w': HUES[i] }, 'data-name': `${nm} to ${n}` }, kn, x); const hit = document.createElementNS(NS, 'path'), k = `${i}${b}`, bend = S.bends[k];
    const c = { i, b, k, g, tag, hit, sag: 58 + (i * 13 + b * 17) % 34, bend: bend ? [...bend] : [0, 0], t: .5, ys: 0, yo: 0 };
    { const old = kept.get(k); if (old && old.at) { g.at = old.at; g.v = old.v; } kept.set(k, g); } /* a redraw must not stop a cable that is still swinging */
    g.classList.toggle('idle', b === REC && !cabled); quiet(v); grab.append(hit); cables.push(c); hit.addEventListener('pointerdown', e => pull(nearest(e), e)); hit.addEventListener('pointerenter', e => { if (!dragging && Math.hypot(e.movementX, e.movementY) > 3) ripple(c, clamp(e.movementX * 45, -800, 800), clamp(e.movementY * 45, -800, 800), e); }); /* brushing past makes it twang */
    hit.addEventListener('pointermove', e => { const n = nearest(e); aim([n], e); }); hit.addEventListener('dblclick', e => { const c = nearest(e); c.bend = [0, 0]; keep(c); place(c); });
    tag.addEventListener('pointerenter', () => aim([c])); for (const x of [hit, tag]) x.addEventListener('pointerleave', e => aim(null, e));
    tag.addEventListener('focusin', () => show([c])); tag.addEventListener('focusout', () => show());
  }));
  const off = c => [c.bend[0] * wrap.clientWidth, c.bend[1]]; /* x is kept as a share of the width, so it survives another window size */
  const pe = (c, side) => { const p = end(side ? 'o' + c.b : 's' + c.i); return [p[0], p[1] + (side ? c.yo : c.ys)]; }; /* its own hole in the socket */
  const slots = () => { /* a socket grows with every cable, in the order in which they leave, so they cross less */
    for (const [k, e] of Object.entries(jacks)) { const s = k[0] === 's', l = cables.filter(c => (s ? 's' + c.i : 'o' + c.b) === k), room = s && l.length > 0 && l.length < to.length, n = l.length + (room ? 1 : 0), gap = Math.min(23, 74 / Math.max(1, n - 1)), far = c => { const r = jacks[s ? 'o' + c.b : 's' + c.i].getBoundingClientRect(); return r.top + r.height / 2; };
      e.style.height = `${44 + gap * Math.max(0, n - 1)}px`; e.classList.toggle('full', l.length > 0); e.classList.toggle('room', room); e.spare = room ? (n - 1) / 2 * gap : null; if (room) e.style.setProperty('--spare', `${e.spare}px`); l.sort((a, b) => far(a) - far(b)).forEach((c, i) => { c[s ? 'ys' : 'yo'] = (i - (n - 1) / 2) * gap; }); }
  };
  const plugAt = (k, ev) => { /* the plug under the pointer in this socket */
    const s = k[0] === 's', r = jacks[k].getBoundingClientRect(), y = ev.clientY - r.top - r.height / 2; let hit = null, best = jacks[k].spare == null ? 1e9 : Math.abs(y - jacks[k].spare);
    for (const c of cables) if ((s ? 's' + c.i : 'o' + c.b) === k) { const d = Math.abs(y - c[s ? 'ys' : 'yo']); if (d < best) { best = d; hit = c; } }
    return hit;
  };
  const keep = c => { if (c.bend[0] || c.bend[1]) S.bends[c.k] = c.bend; else delete S.bends[c.k]; run('bends', S.bends); tidy.hidden = !Object.keys(S.bends).length; };
  const show = sel => { /* bring some cables forward and fade the rest */
    if (dragging) return;
    sel = sel || cables.filter(c => c.k === pinned); const any = sel.length > 0;
    wrap.classList.toggle('focus', any);
    for (const c of cables) { const on = sel.includes(c); if (on && !c.g.classList.contains('hi')) svg.append(c.g); c.g.classList.toggle('hi', on); c.tag.classList.toggle('hi', on); }
    for (const e of wrap.querySelectorAll('[data-end]')) e.classList.toggle('hi', sel.some(c => e.dataset.end === 's' + c.i || e.dataset.end === 'o' + c.b));
  };
  let timer = 0, next = '';
  const aim = (sel, e) => { /* pointing: switch at once, but wait a moment near the shown label so it can be reached across other cables */
    const now = cables.filter(c => c.g.classList.contains('hi')), id = (sel || []).map(c => c.k).join(), tag = now.length === 1 && now[0].tag.getBoundingClientRect();
    if (id === now.map(c => c.k).join()) { clearTimeout(timer); next = ''; return; }
    const near = tag && e && Math.hypot(e.clientX - tag.left - tag.width / 2, e.clientY - tag.top - 13) < 75;
    if (!near && sel) { clearTimeout(timer); next = ''; return show(sel); }
    if (next === (next = id || '-') && sel) return;
    clearTimeout(timer); timer = setTimeout(() => { next = ''; if (wrap.isConnected) show(sel); }, 160);
  };
  const ripple = (c, x, y, e) => { /* a push where the pointer is, that then runs along the cable */
    if (calm() || !c.g.at) return;
    const w = wrap.getBoundingClientRect(), n = NODES, i0 = c.g.at.reduce((m, p, i) => { const d = Math.hypot(p[0] - e.clientX + w.left, p[1] - e.clientY + w.top); return d < m[0] ? [d, i] : m; }, [1e9, 0])[1];
    for (let i = 1; i < n; i++) { const k = Math.exp(-((i - i0) ** 2) / 5); c.g.v[i][0] += x * k; c.g.v[i][1] += y * k; } wake(c.g);
  };
  const shake = (c, [ax, ay]) => { /* a cable that was just plugged in drops into its curve */
    place(c); if (calm()) return;
    c.g.at.forEach((p, i) => { const k = Math.sin(i / NODES * Math.PI); p[0] += ax * k; p[1] += ay * k; }); wake(c.g);
  };
  const nearest = e => { /* where cables overlap, take the one closest to the pointer, not the one on top */
    const w = wrap.getBoundingClientRect(), x = e.clientX - w.left, y = e.clientY - w.top; let hit = cables[0], best = 1e9;
    for (const c of cables) {
      const p = pe(c, 0), q = pe(c, 1), o = off(c); let d = c.g.classList.contains('hi') ? -2 : 0, m = 1e9, a = p;
      for (let t = .04; t < 1.01; t += .04) { const b = mid(p, q, c.sag, t, o), dx = b[0] - a[0], dy = b[1] - a[1], u = clamp(((x - a[0]) * dx + (y - a[1]) * dy) / (dx * dx + dy * dy || 1), 0, 1); m = Math.min(m, Math.hypot(a[0] + u * dx - x, a[1] + u * dy - y)); a = b; }
      if ((d += m) < best) { best = d; hit = c; }
    }
    return hit;
  };
  const pull = (c, ev, side) => {
    if (ev.button) return;
    clearTimeout(timer); show([c]); dragging++; ev.preventDefault(); c.hit.setPointerCapture(ev.pointerId);
    const at = e => { const w = wrap.getBoundingClientRect(); return [clamp(e.clientX - w.left, 6, w.width - 6), clamp(e.clientY - w.top, 6, w.height - 6)]; }, far = (a, b) => Math.hypot(a[0] - b[0], a[1] - b[1]);
    const p = pe(c, 0), q = pe(c, 1), from = at(ev), o0 = off(c), zone = clamp(far(p, q) * .3, 64, 120), dq = far(from, q), dp = far(from, p), plug = side || (Math.min(dp, dq) > zone ? null : dq <= dp ? 'o' : 's'); /* near its end you hold the plug, further away the cable itself */
    let on = false, over = null, free = false, v = [0, 0], last = from, t = .5, best = 1e9;
    for (let s = .15; s < .86; s += .02) { const d = far(mid(p, q, c.sag, s, o0), from); if (d < best) { best = d; t = s; } }
    const k = 3 * t * (1 - t); /* how far the cable moves at this spot when both handles move by 1 */
    const mv = e => {
      if (plug) edge(e); const m = at(e);
      if (!on) { if (far(m, from) < 4) return; on = true; wrap.classList.add('pulling'); c.g.classList.toggle('loose', !!plug); if (plug) c.g.plugs[plug === 'o' ? 1 : 0].classList.add('free'); else c.g.hold = Math.round(t * NODES); }
      v = [v[0] * .7 + (m[0] - last[0]) * .3, v[1] * .7 + (m[1] - last[1]) * .3]; last = m;
      if (!plug) { c.bend = [(o0[0] + (m[0] - from[0]) / k) / wrap.clientWidth, o0[1] + (m[1] - from[1]) / k]; return place(c); }
      shape(c.g, plug === 'o' ? p : m, plug === 'o' ? m : q, 70, [0, 0], c.hit); c.tag.style.visibility = 'hidden';
      const u = under(e, plug === 'o' ? 's' : 'o'); if (u !== over) { over && over.classList.remove('over'); u && u.classList.add('over'); over = u; }
      free = !u && far(m, plug === 'o' ? q : p) > 46; c.g.classList.toggle('free', free); /* it is out of its socket: letting go leaves it out */
      tip.hidden = !free; if (free) tip.style.transform = `translate(${clamp(m[0], 70, wrap.clientWidth - 70)}px, ${m[1] + (m[1] > wrap.clientHeight - 60 ? -34 : 30)}px) translate(-50%, -50%)`;
    };
    const up = e => {
      c.hit.removeEventListener('pointermove', mv); c.hit.removeEventListener('pointerup', up); c.hit.removeEventListener('pointercancel', up);
      dragging--;
      if (!on) { pinned = pinned === c.k ? null : c.k; return show(pinned ? [c] : null); }
      c.g.hold = null; tip.hidden = true; wrap.classList.remove('pulling'); c.g.classList.remove('loose', 'free'); c.g.plugs.forEach(p => p.classList.remove('free')); c.tag.style.visibility = ''; over && over.classList.remove('over');
      if (!plug) { if (Math.hypot(...off(c).slice(0, 2)) < 9) c.bend = [0, 0]; keep(c); place(c); return ripple(c, clamp(v[0] * 50, -700, 700), clamp(v[1] * 50, -700, 700), e); }
      const to = e.type === 'pointerup' && over && +over.dataset.end.slice(1), i = plug === 's' ? to : c.i, b = plug === 'o' ? to : c.b;
      if (free && e.type === 'pointerup') {
        const a = 'route' + OUTS[c.b][0], vol = S.strips[c.i][a], bend = S.bends[c.k]; unplug(c.i, c.b, plug);
        return toast(`${nameOf(c.i)[0]} no longer goes to ${OUTS[c.b][1]}`, 'info', () => { if (bend) S.bends[c.k] = bend; fresh = c.k; setP('strip', c.i, a, vol); drawMixer(); drawPage(false); });
      }
      if (to === false || to === null || (i === c.i && b === c.b)) return place(c);
      if (!noLoop(i, b)) return place(c);
      const a = 'route' + OUTS[c.b][0], z = 'route' + OUTS[b][0], vol = S.strips[c.i][a]; /* the volume moves along with the plug */
      unbend(c.k); unbend(`${i}${b}`); setP('strip', c.i, a, 0); setP('strip', i, z, vol); fresh = `${i}${b}`; pinned = null; drawMixer(); drawPage(false);
    };
    c.hit.addEventListener('pointermove', mv); c.hit.addEventListener('pointerup', up); c.hit.addEventListener('pointercancel', up);
  };
  const tip = h('.pulltip', { hidden: true }, 'Let go to unplug');
  const tidy = btn('Tidy cables', () => { S.bends = {}; run('bends', {}); for (const c of cables) { c.bend = [0, 0]; place(c); } tidy.hidden = true; }); tidy.hidden = !Object.keys(S.bends).length;
  const label = (c, t, o) => { /* the label sits beside the cable, so the cable itself can be grabbed anywhere */
    const p = pe(c, 0), q = pe(c, 1), a = mid(p, q, c.sag, t - .03, o), b = mid(p, q, c.sag, t + .03, o), n = Math.hypot(b[0] - a[0], b[1] - a[1]) || 1;
    let nx = (b[1] - a[1]) / n, ny = -(b[0] - a[0]) / n; if (ny > .05) { nx = -nx; ny = -ny; }
    const m = mid(p, q, c.sag, t, o); return [clamp(m[0] + nx * 54, 44, wrap.clientWidth - 44), Math.max(14, m[1] + ny * 27)];
  };
  const spread = () => { /* find a free spot on every cable, so the volume labels never cover each other */
    const taken = [];
    for (const c of cables) {
      let best = null;
      for (const t of [.5, .42, .58, .34, .66, .26, .74, .2, .8]) {
        const [x, y] = label(c, t, off(c)), room = Math.min(...taken.map(([a, b]) => Math.max(Math.abs(a - x) / 88, Math.abs(b - y) / 31)), 1);
        if (!best || room > best[0] + .001) best = [room, t, x, y];
        if (room >= 1) break;
      }
      c.t = best[1]; taken.push([best[2], best[3]]);
    }
  };
  const place = c => { const p = pe(c, 0), q = pe(c, 1), o = off(c); shape(c.g, p, q, c.sag, o, c.hit); const [x, y] = label(c, c.t, [c.bend[0] * wrap.clientWidth, c.bend[1]]); c.tag.style.transform = `translate(${x}px, ${y}px) translate(-50%, -50%)`; };
  [...left, ...right].forEach(e => { e.addEventListener('pointerenter', () => show(cables.filter(c => e.dataset.end === 's' + c.i || e.dataset.end === 'o' + c.b))); e.addEventListener('pointerleave', () => show()); });
  wrap.append(grab, svg, h('.ends', {}, left, use.length < 10 ? h('button.addsrc', { type: 'button', onclick: addSource }, h('b', {}, '+'), 'Add a program, music, mic or output') : ''), h('.ends', {}, right, to.length < 7 ? h('button.addsrc', { type: 'button', onclick: addOutput }, h('b', {}, '+'), 'Add speakers or a virtual cable') : ''), ...cables.map(c => c.tag), tip);
  patch = {
    layout() {
      if (!wrap.isConnected) return;
      slots(); spread(); cables.forEach(place); mark();
      falling = falling.filter(f => performance.now() - f.t < 700); /* pulled out: it falls, still hanging from its source */
      for (const f of falling) { const o = f.b != null, j = o ? 'o' + f.b : 's' + f.i; if (!jacks[j]) continue; const g = wire(f.i, 1), [x, y] = end(j), age = performance.now() - f.t; g.classList.add('falls'); g.style.animationDelay = `${-age}ms`; g.at = f.at; g.v = f.v || (f.v = f.at.map(() => [0, 0])); g.fall = true; pose(g, f.at.map((_, n) => { const k = o ? f.at.length - 1 - n : n; return [x + (o ? -34 : 34) * Math.min(1, k / 2), y + k * 24]; })); setTimeout(() => g.remove(), Math.max(0, 700 - age)); }
      const c = cables.find(c => `${c.i}${c.b}` === fresh); fresh = null;
      if (c) { c.g.classList.add('fresh'); shake(c, [0, 56]); }
      show();
    },
    levels(m) {
      for (const [o, e] of bars2) { const v = Math.max(mT(m[o]), mT(m[o + 1]), (e.v || 0) - .05); if (Math.abs(v - (e.v ?? -1)) > .004) e.style.transform = `scaleX(${v})`; e.v = v; }
      for (const c of cables) { const on = m[c.i * 5 + 1] > -55; if (on !== c.on) c.g.classList.toggle('flow', (c.on = on) && !c.g.classList.contains('idle')); }
    },
  };
  return h('div', {}, h('.row', {}, h('p', {}, 'Drag from an empty hole to where that sound should go. Pull a plug out and let go to unplug it. Point at a cable to set its volume.'), h('.sp')),
    h('.row', { style: { margin: '10px 0 12px' } }, btn('Add a source', addSource, 'go'), btn('Add an output', addOutput, 'go'), btn('Add a virtual cable', () => addCable()), btn('Rename a cable', () => renameCable()), btn('Merge everything into Stream', () => act(async () => { await api('merge', 'B'); await refresh(); toast(S.chat.length ? 'Everything except your call now goes to Stream as one' : 'All sources now go to Stream as one', 'ok'); })), btn('Reset cables', () => act(async () => { const old = use.flatMap(i => OUTS.map(([a]) => [i, 'route' + a, S.strips[i]['route' + a]])); await api('default_cables'); await refresh(); toast('Cables reset', 'info', () => act(async () => { for (const [i, n, v] of old) await api('set', 'strip', i, n, v); await refresh(); })); })), tidy),
    micNote(), hearNote(), S.warnings.map(w => h('.note.warn', {}, w)), wrap);
}
function recEnd(jack, bar, cabled) { /* the recorder is a place to plug things into, like any output, but nobody hears it */
  const on = T && T.rec != null, now = { 0: 'what you hear', 1: 'what the stream hears', 3: 'only your mic', 6: 'only the pads' }[S.globals.tap0] || 'one source only';
  return h('.end.dest.recend' + (cabled ? '' : '.idle'), { 'data-end': 'o' + REC }, jack, h('.what', {}, h('header', {}, icon('takes'), h('b', {}, 'Recording'), h('.sp'), S.rec_on && btn(on ? 'Finish' : 'Record', () => act(async () => { await api('record'); await refresh(); }), on ? 'go' : '')),
    h('small', {}, !S.rec_on ? 'Recording is switched off.' : cabled ? 'Records what is plugged in. You do not hear it here, so nothing plays twice.' : `Not used now. Recordings take ${now}.`),
    !S.rec_on ? h('.row.acts', {}, btn('Open Recordings', () => go('takes'))) : !cabled && h('.row.acts', {}, btn('Record these cables', () => { setP('global', 0, 'tap0', TAP_REC); drawPage(false); })), bar));
}
const addWant = w => act(async () => {
  closeModal(); const i = S.in_strip[await api('add_source', w)]; await refresh(); const chat = S.chat.includes(i), back = S.feeds[i] != null;
  fresh = back ? null : `${i}${chat ? REC : 1}`; if (page !== 'cables') go('cables'); else drawPage(false);
  toast(back ? `${nameOf(i)[0]} is on the left now. Drag a cable from it.` : chat ? `${nameOf(i)[0]} is plugged into Recording only, so the people in it do not hear themselves` : `${nameOf(i)[0]} is plugged into Stream and Recording`, 'ok');
});
function addOutput() {
  const used = Object.entries(S.wanted).filter(([k, v]) => v && k.startsWith('out')).map(([, v]) => v.name), L = S.devices.out.filter(d => d.api === 'WASAPI' && !used.includes(d.name));
  const item = d => h('button', { type: 'button', onclick: () => act(async () => { closeModal(); const b = await api('add_output', { name: d.name, api: d.api }); await refresh(); if (page !== 'cables') go('cables'); toast(`${brand(d.name)} is output ${OUTS[b][0]} now. Drag a cable to it.`, 'ok'); }) }, h('i.led'), h('span', {}, h('b', {}, brand(d.name)), h('small', {}, brand(d.name) === short(d.name) ? (d.name.match(/\((.*?)\)?$/) || [0, 'Output'])[1] : short(d.name))));
  const part = (t, p, l) => l.length ? [h('h3', {}, t), h('p.dim', {}, p), h('.opts', {}, l.map(item))] : [];
  modal(h('.dlg.wiz', { 'aria-label': 'Add an output' }, h('.row', {}, h('h2', {}, 'Add an output'), h('.sp'), btn('Cancel', closeModal)), h('.pick', {}, part('Virtual cables', 'Another program then hears this output as a microphone.', L.filter(virt)), part('Speakers and headphones', 'You hear this output there.', L.filter(d => !virt(d))), L.length ? '' : h('p.dim', {}, 'Every output of this PC is already in use.'))));
}
const virt = d => /cable|vbmatrix|voicemeeter|steam streaming|virtual|voicemod/i.test(d.name);
function addSource() {
  const box = h('.pick'); let sig = '';
  const item = (w, sub, on) => h('button', { type: 'button', onclick: () => addWant(w) }, h('i.led' + (on ? '.on' : '')), h('span', {}, h('b', {}, w.app || w.bus ? w.name : brand(w.name)), h('small', {}, sub)));
  const used = Object.values(S.wanted).filter(Boolean), taken = (k, v) => used.some(u => u[k] === v);
  const load = async () => {
    if (!box.isConnected) return;
    const r = await api('sources').catch(() => null), now = r && JSON.stringify(r);
    if (r && now !== sig) {
      sig = now;
      box.replaceChildren(h('h3', {}, 'Programs'), h('p.dim', {}, 'You keep hearing the program as usual. OSP takes a perfect copy, no cable needed.'),
        h('.opts', {}, r.apps.filter(a => !taken('app', a.app)).map(a => item({ app: a.app, name: a.name }, a.on ? 'Sound is open' : 'Quiet', a.on)), !taken('app', '*') && item({ app: '*', name: 'Everything on this PC' }, 'All programs except OSP')),
        r.apps.length ? '' : h('p.dim', {}, 'No program is playing. Start a song or a game and it shows up here.'),
        ...(l => l.length ? [h('h3', {}, 'Your outputs, again'), h('p.dim', {}, 'Takes the finished mix of an output, so you can send it on to another one. No virtual cable needed.'), h('.opts', {}, l.map(b => item({ bus: OUTS[b][0], name: outName(b) }, 'Output')))] : [])(outs().filter(b => !taken('bus', OUTS[b][0]))),
        ...[['Microphones and inputs', d => !virt(d)], ['Virtual cables', virt]].flatMap(([t, f]) => { const l = r.inputs.filter(d => f(d) && !used.some(u => !u.app && u.name === d.name)); return l.length ? [h('h3', {}, t), h('.opts', {}, l.map(d => item({ name: d.name, api: d.api }, brand(d.name) === short(d.name) ? (d.name.match(/\((.*?)\)?$/) || [0, 'Input'])[1] : short(d.name))))] : []; }));
    }
    setTimeout(load, 1500);
  };
  modal(h('.dlg.wiz', { 'aria-label': 'Add a source' }, h('.row', {}, h('h2', {}, 'Add a source'), h('.sp'), btn('Cancel', closeModal)), box)); load();
}
const getCable = () => { run('open_cable_site'); toast('Install it, then come back and choose "Find devices again" in Setup'); };
/* the stream has no cable yet: take one that is installed, or bring one */
const plugCable = () => act(async () => {
  const c = (await api('suggest')).out1;
  if (!c || !c.name) return addCable();
  await api('set_device', 'out', 1, { name: c.name, api: c.api }); await refresh(); toast(`${brand(c.name)} is plugged into Stream`, 'ok');
});
/* The cable that comes with OSP. VB-Audio's own setup installs it, OSP names it and plugs it in */
function addCable(back) {
  const leave = () => { closeModal(); if (back) back(); }, box = h('div'), foot = h('.row', { style: { 'margin-top': '18px' } });
  const by = () => h('p.dim', { style: { 'margin-top': '14px' } }, 'The cable is VB-CABLE by VB-Audio. It is donationware: free to use, and if you like it you can support its maker at ', h('button.link', { type: 'button', onclick: () => run('open_cable_site') }, 'www.vb-cable.com'), '.');
  const show = (t, body, ...btns) => { box.replaceChildren(h('h2', {}, t), ...body, by()); fill(foot, h('.sp'), ...btns); };
  const step = (n, t, d) => h('li', {}, h('b', {}, t), h('span', {}, d));
  const start = () => act(async () => {
    const wait = (t, ...p) => show(t, [h('p', {}, ...p), h('.working', {}, h('i'))], btn('Close', leave));
    wait('Getting the cable', 'OSP downloads VB-CABLE from vb-audio.com, about 1.3 MB.');
    try { await api('get_cable'); } catch (e) { intro(); throw e; }
    if (!box.isConnected) return;
    wait('Setup is open', 'Allow it in the Windows question, choose "Install Driver" in the VB-Audio window, and close that window when it says it is done. OSP waits here.');
    let r; try { r = await api('add_cable'); } catch (e) { intro(); throw e; }
    await refresh(); if (!box.isConnected) return r.state === 'ready' && toast('Your virtual cable is ready', 'ok');
    if (r.state === 'ready') return show('Your cable is ready', [h('p', {}, r.plugged ? 'It is plugged into B Stream. ' : 'You can plug it in under Cables. ', 'In Discord, OBS or a game, choose this as the microphone:'), h('p.pickme', {}, short(r.far)),
      r.took_over && h('.note.warn', {}, 'Windows now plays all sound into the cable, so you hear nothing. Choose your headphones again as the output in ', h('button', { type: 'button', style: { 'text-decoration': 'underline' }, onclick: () => run('open_sound_settings') }, 'Windows sound settings'), '.')], btn('Done', leave, 'go'));
    if (r.state === 'restart') return show('Restart Windows once', [h('p', {}, 'The cable is installed, and Windows shows it after a restart. Then OSP names it and plugs it in by itself.')], btn('Done', leave, 'go'));
    intro(r.state === 'refused' ? 'Windows was not allowed to open the setup, so nothing was installed.' : 'The setup was closed before the cable was installed.');
  });
  const intro = why => show('Add the OSP Virtual Cable', [why ? h('.note.warn', {}, why) : '', h('p', {}, 'A virtual cable is a microphone that other programs can choose. It carries your voice and your sounds from OSP to Discord, OBS and games.'),
    h('ol.steps', {}, step(1, 'Allow it', 'OSP downloads the cable from vb-audio.com. Then Windows asks for permission, because this installs a driver.'), step(2, 'Choose "Install Driver"', 'The window of VB-Audio opens.'), step(3, 'Done', 'OSP names it OSP Virtual Cable and plugs it into Stream.'))], btn('Not now', leave), btn('Open setup', start, 'go'));
  if (S.cable === 'on') show('You already have this cable', [h('p', {}, 'VB-CABLE is installed on this PC, and Windows can only have one of it. You can give it another name. VB-Audio also offers more cables on its site.')], btn('More cables', getCable), btn('Close', leave), btn('Rename it', () => renameCable(), 'go'));
  else if (S.cable === 'restart') show('Restart Windows once', [h('p', {}, 'The cable is installed, and Windows shows it after a restart. Then OSP names it and plugs it in by itself.')], btn('Done', leave, 'go'));
  else intro();
  modal(h('.dlg.wiz', { 'aria-label': 'Add a virtual cable' }, box, foot)); const main = foot.querySelector('.go'); main && main.focus();
}
/* one line for each cable that is installed. Only the name changes, nothing else */
async function renameCable(focus) {
  const l = await run('cable_list'); if (!l) return; if (!l.length) return addCable();
  const rows = l.map(c => {
    const inp = h('input.text', { value: c.name, maxlength: 24, spellcheck: 'false', 'aria-label': `New name for ${c.name}` }), ok = btn('Rename', () => save(), 'go'), changed = () => { const v = inp.value.trim(); ok.disabled = !v || v === c.name; };
    const save = () => act(async () => { if (ok.disabled) return; ok.disabled = true; try { const n = await api('rename_cable', c.id, inp.value); await refresh(); toast(`Renamed. Other programs now call it "${short(n.far)}"`, 'ok'); renameCable(n.near); } finally { changed(); } });
    inp.addEventListener('input', changed); inp.addEventListener('keydown', e => { if (e.key === 'Enter') save(); }); changed();
    return h('.crow', { 'data-id': c.id }, inp, ok, h('small', {}, [`Microphone in other programs: "${short(c.far)}"`, c.used && `In use ${c.used}`].filter(Boolean).join('. ')),
      c.was && h('button.link', { type: 'button', onclick: () => act(async () => { await api('undo_cable', c.name); await refresh(); toast(`It is called ${c.was} again`, 'ok'); renameCable(); }) }, `Back to ${c.was}`));
  });
  modal(h('.dlg.wiz', { 'aria-label': 'Rename a cable' }, h('h2', {}, 'Rename a cable'),
    h('p', {}, 'Give an installed virtual cable a name you recognise in Discord, OBS or a game. Only the name changes. A program that is already open may need a restart to show it.'),
    h('.crows', {}, rows), h('.row', { style: { 'margin-top': '18px' } }, h('.sp'), btn('Close', closeModal))));
  const f = [...document.querySelectorAll('.crow')].find(r => r.dataset.id === focus) || document.querySelector('.crow'); if (f) { const i = f.querySelector('input'); i.focus(); i.select(); }
}
async function testCable(b, el) {
  const t = el && el.textContent; if (el) { el.disabled = true; el.textContent = 'Testing'; }
  const r = await run('test_cable', b);
  if (el && el.isConnected) { el.disabled = false; el.textContent = t; }
  if (r) showTest(b, r);
}
function showTest(b, r, tuned) {
  const k = v => (v / 1000).toFixed(v % 1000 ? 1 : 0) + ' kHz', row = (n, v, good) => h('.res' + (good ? '' : '.no'), {}, h('span', {}, n), h('b', {}, v));
  const fix = btn('Find the best format', () => act(async () => { fix.disabled = true; fix.textContent = 'Measuring, up to 20 s'; const { old, test } = await api('tune_cable', b); await refresh(); const same = JSON.stringify(old) === JSON.stringify(test.ends); toast(same ? 'This format is already the best one' : `Cable set to ${k(test.ends[0][0])}`, 'ok', same ? null : () => act(async () => { await api('tune_cable', b, old); await refresh(); toast('Old format is back'); })); showTest(b, test, true); }), 'go');
  modal(h('.dlg.wiz', { 'aria-label': 'Cable test' }, h('h2', {}, r.silent ? 'Nothing arrived' : r.ok ? 'This cable is clean' : 'This cable can sound better'),
    r.silent ? h('p', {}, `The test tone did not reach "${r.far}". Check in Windows sound settings that it is not muted.`) : [
      row('Volume', Math.abs(r.level) < .5 ? 'Unchanged' : `${r.level > 0 ? '+' : ''}${r.level} dB`, Math.abs(r.level) < .5), row('Noise', `${r.floor} dB`, r.floor < -85), row('Clicks or gaps', r.clicks ? String(r.clicks) : 'None', !r.clicks), row('Format, in and out', `${k(r.ends[0][0])}, ${r.ends[0][1]} bit and ${k(r.ends[1][0])}, ${r.ends[1][1]} bit`, r.ends[0][0] === r.ends[1][0]), row('Delay', `about ${r.ms} ms`, true)],
    !r.silent && Math.abs(r.level) >= .5 && h('.note', {}, `Set the volume of "${r.far}" to 100 in Windows sound settings.`),
    !r.ok && !r.silent && h('.note', {}, tuned ? 'This is the cleanest format OSP found for this cable.' : 'A cable is only clean in the format it uses inside. OSP can try the formats and keep the best one.'),
    h('.row', { style: { 'margin-top': '18px' } }, h('.sp'), !r.ok && !r.silent && !tuned && fix, btn('Done', closeModal, r.ok || tuned ? 'go' : ''))));
}

/* ------------------------------------------------------------------ recordings */
const waves = {};
let recLive = null, recMini = false;
const loudest = w => w.k || (w.k = 1 / Math.max(.05, ...w.peaks.flat().map(Math.abs))); /* quiet recordings are drawn larger, or there is nothing to see */
const getWave = async t => { const id = t.file + t.time; return waves[id] || (waves[id] = await api('take_wave', t.file).catch(() => null)); };
function recPanel() {
  const rec = T && T.rec != null, row = (t, ...c) => h('.opt', {}, h('span', {}, t), h('div', {}, c));
  const named = strips().filter(i => !FIXED[i]).map(i => [i === 1 ? 5 : i + 5, `Only ${nameOf(i)[0]}`]);
  const src = h('select', { 'aria-label': 'What to record', onchange: e => setP('global', 0, 'tap0', +e.target.value) }, [[TAP_REC, 'What is plugged into Recording'], [1, 'What the stream hears'], [0, 'What I hear'], [3, 'Only my mic'], [6, 'Only the pads'], ...named].map(([v, t]) => h('option', { value: String(v), selected: v === S.globals.tap0 }, t)));
  const key = (a, t) => keyButton(S.keys[a], async k => { await api('set_key', a, k); await refresh(); }, t);
  const val = h('b.num', {}, span(S.replay_sec)), bar = h('i'), state = h('span.dim.num', {}), clock = h('b.num.clock', {}, '00:00');
  const range = h('input', { type: 'range', min: 5, max: 300, step: 5, value: S.replay_sec, 'aria-label': 'How many seconds to remember', oninput: e => { val.textContent = span(+e.target.value); }, onchange: async e => { await setPref('replay_sec', +e.target.value); drawTransport(); } });
  range.addEventListener('pointerdown', () => { dragging++; const up = () => { dragging--; removeEventListener('pointerup', up); removeEventListener('pointercancel', up); }; addEventListener('pointerup', up); addEventListener('pointercancel', up); });
  const pause = btn('Pause', () => act(async () => { await api('pause'); await refresh(); }));
  recLive = () => {
    if (!val.isConnected) { recLive = null; return; }
    if (T.rec != null) { clock.textContent = mmss(T.rec); pause.textContent = T.paused ? 'Continue' : 'Pause'; }
    const m = Math.min(T.mem, S.replay_sec); bar.style.transform = `scaleX(${m / S.replay_sec})`;
    state.textContent = !S.power ? 'OSP is off' : m >= S.replay_sec ? `The last ${span(S.replay_sec)} are ready` : `${Math.floor(m)} s collected so far`;
  };
  setTimeout(() => recLive && T && recLive(), 0);
  const FM = { wav: 'Best quality, big files.', flac: 'Same quality as WAV, about half the size.', mp3: 'Small files, easy to send.' }, fm = h('small.dim', {}, FM[S.rec_fmt]);
  return h('.recset' + (recMini ? '.mini' : ''), {},
    h('section.box', { 'aria-label': 'Record' }, h('.row', {}, h('h3', {}, 'Record'), h('.sp'), rec && clock, rec && pause, h('button.btn.go', { type: 'button', onclick: () => act(async () => { await api('record'); await refresh(); }) }, rec ? 'Finish recording' : 'Record')),
      row('Sound', src, btn('Choose with cables', () => go('cables'))), row('Start early', seg([[0, 'Off'], [5, '5 s'], [10, '10 s'], [30, '30 s'], [60, '1 min']], S.rec_keep ? S.rec_pre : 0, v => { setPref('rec_pre', v); }, 'Start early'), h('small.dim', {}, S.rec_keep ? 'Adds the seconds from before you pressed Record.' : 'Needs "Remember the last seconds".')),
      row('File', seg([['wav', 'WAV'], ['flac', 'FLAC'], ['mp3', 'MP3']], S.rec_fmt, v => { setPref('rec_fmt', v); fm.textContent = FM[v]; }, 'File type'), fm),
      row('Stop by itself', h('select', { 'aria-label': 'Stop by itself', onchange: e => setPref('rec_max', +e.target.value) }, [[0, 'Never'], [5, 'After 5 minutes'], [15, 'After 15 minutes'], [30, 'After 30 minutes'], [60, 'After 1 hour'], [120, 'After 2 hours']].map(([v, t]) => h('option', { value: String(v), selected: v === S.rec_max }, t)))), row('Hotkey', key('record', S.actions.record))),
    h('section.box' + (S.rec_keep ? '' : '.dimmed'), { 'aria-label': 'Last seconds' }, h('.row', {}, sw(h('h3', {}, 'Remember the last seconds'), S.rec_keep, v => act(async () => { await api('pref', 'rec_keep', v); await refresh(); })), h('.sp'), S.rec_keep && btn('Save now', () => run('save_replay'), 'go')),
      S.rec_keep ? [row('How long', range, val), h('.fill', { 'aria-hidden': 'true' }, bar), h('p', {}, state), row('Hotkey', key('replay', S.actions.replay)), h('small.dim', {}, 'Something good happened? Save it afterwards. It stays in memory only, until you save it. Changing the length starts collecting again.')]
        : h('p.dim', {}, 'Off. OSP keeps nothing in memory, so you can only record from the moment you press Record.')));
}
function takeRow(t, i, anim) {
  const nm = t.file.replace(/\.\w+$/, ''), id = 'take:' + t.file;
  const cv = h('canvas', { title: 'Click to play from here' }), play = playBtn(id, nm, () => inOrder('take_play', t.file));
  let w = waves[t.file + t.time], last = null;
  const paint = p => {
    last = p; if (!cv.isConnected || !w) return;
    const [g, W, H] = fit(cv), ink = css('--ink'), ac = css('--accent'), n = w.peaks.length, k = loudest(w);
    w.peaks.forEach(([a, b], i) => { g.globalAlpha = p == null || i / n < p ? 1 : .4; g.fillStyle = p != null && i / n < p ? ac : ink; g.fillRect(i / n * W, H / 2 - b * k * H / 2, W / n - .4, Math.max(1, (b - a) * k * H / 2)); });
    if (p != null) { g.globalAlpha = 1; g.fillStyle = ac; g.fillRect(clamp(p * W, 0, W - 2), 0, 2, H); }
  };
  play._prog = paint;
  cv.addEventListener('click', e => { const at = e.offsetX / cv.clientWidth * t.sec, q = want = { id, done: false }; paintPlay(); act(() => inOrder('take_play', t.file, at)).then(() => { q.done = true; }); });
  if (w) setTimeout(() => paint(last), 0); else if (i < 60) setTimeout(async () => { w = await getWave(t); paint(last); }, 20 + i * 15);
  return h('.take' + (anim ? '' : '.still'), { style: { '--i': Math.min(i, 12) } }, play,
    h('input.text', { value: nm, maxlength: 100, 'aria-label': 'Name', onkeydown: e => e.key === 'Enter' && e.target.blur(), onchange: e => { const v = e.target.value; e.target.blur(); act(async () => { try { await api('take_rename', t.file, v); } finally { await refresh(); } }); } }), cv,
    h('span.num.dim', { title: new Date(t.time * 1000).toLocaleString() }, mmss(t.sec), h('small', {}, `${t.file.split('.').pop().toUpperCase()} ${t.mb < 10 ? t.mb.toFixed(1) : Math.round(t.mb)} MB`)),
    h('.row', { style: { gap: '5px', 'flex-wrap': 'nowrap' } }, btn('To pad', () => act(async () => { const k = await api('take_to_pad', t.file, S.bank); toast('Added as a pad', 'ok'); S.bank = +k.split(':')[0]; run('pref', 'bank', S.bank); await refresh(); })), ico('cut', 'Cut out a part', () => cutTake(t)), ico('folder', 'Show the file', () => run('reveal', 'take', t.file)),
      ico('bin', 'Delete', () => act(async () => { const gone = await api('take_delete', t.file); await refresh(); toast(`Deleted "${nm}"`, 'info', () => act(async () => { await api('take_restore', gone, t.file); await refresh(); })); }))));
}
/* choose a part of a recording and save it as a new one */
async function cutTake(t) {
  const cv = h('canvas', { id: 'wave', role: 'img', 'aria-label': 'Waveform. Drag the edges to choose a part.' }), info = h('span.dim.num'), id = 'take:' + t.file; let a = 0, b = t.sec, w = null;
  const draw = () => {
    if (!cv.isConnected) return;
    const [g, W, H] = fit(cv), lit = css('--lit'), un = css('--unlit'), ac = css('--accent'), X = s => s / t.sec * W;
    if (!w) { g.fillStyle = lit; g.font = '14px Bahnschrift'; g.fillText('Reading', 16, 26); return; }
    const n = w.peaks.length, k = loudest(w); w.peaks.forEach(([lo, hi], i) => { const s = i / n * t.sec; g.fillStyle = s >= a && s <= b ? lit : un; g.fillRect(i / n * W, H / 2 - hi * k * (H / 2 - 8), Math.max(1, W / n - .6), Math.max(1.500, (hi - lo) * k * (H / 2 - 8))); });
    g.fillStyle = ac; g.fillRect(X(a), 0, 3, H); g.fillRect(X(b) - 3, 0, 3, H); g.fillRect(X(a), 0, 14, 20); g.fillRect(X(b) - 14, 0, 14, 20);
    if (T && T.now && T.now.id === id) g.fillRect(X(T.now.pos), 0, 2, H);
    info.textContent = `${mmss(a)} to ${mmss(b)}, ${(b - a).toFixed(1)} s`;
  };
  cv.addEventListener('pointerdown', e => {
    if (!w) return; cv.setPointerCapture(e.pointerId); dragging++;
    const W = cv.clientWidth, at = x => clamp(x / W, 0, 1) * t.sec, left = Math.abs(e.offsetX - a / t.sec * W) < Math.abs(e.offsetX - b / t.sec * W);
    const mv = e => { if (left) a = clamp(at(e.offsetX), 0, b - .1); else b = clamp(at(e.offsetX), a + .1, t.sec); draw(); }, up = () => { dragging--; cv.removeEventListener('pointermove', mv); cv.removeEventListener('pointerup', up); cv.removeEventListener('pointercancel', up); };
    mv(e); cv.addEventListener('pointermove', mv); cv.addEventListener('pointerup', up); cv.addEventListener('pointercancel', up);
  });
  modal(h('.dlg', { 'aria-label': 'Cut out a part' }, h('.row', {}, h('h2', {}, 'Cut out a part'), h('.sp'), btn('Cancel', closeModal), btn('Save as new', () => act(async () => { await api('take_cut', t.file, a, b); closeModal(); toast('Saved as a new recording', 'ok'); }), 'go')), h('p.dim', {}, 'Drag the edges. The original stays as it is.'), cv,
    h('.row', {}, playBtn(id, 'this part', () => inOrder('take_play', t.file, a, b), { text: 'Play this part' }), h('.sp'), info)), () => { waveDraw = null; run('stop_preview'); refresh(); });
  waveDraw = draw; draw(); w = await api('take_wave', t.file, 600).catch(e => { toast(e.message, 'error'); return null; }); draw();
}
function pgTakes(anim) {
  const list = S.takes.map((t, i) => takeRow(t, i, anim));
  return h('div', {}, h('.row', {}, sw('Recording', S.rec_on, v => act(async () => { await api('pref', 'rec_on', v); await refresh(); })), h('.sp'), S.takes.length ? h('span.dim', {}, `${S.takes.length} recording${S.takes.length > 1 ? 's' : ''}, ${Math.round(S.takes.reduce((a, t) => a + t.mb, 0))} MB`) : '', S.rec_on && btn(recMini ? 'Show settings' : 'Hide settings', () => { recMini = !recMini; drawPage(false); }), btn('Open folder', () => run('reveal', 'takes'))),
    S.rec_on && S.globals.tap0 === TAP_REC && S.wanted.in0 && !(S.strips[0].routeR > 0) && h('.note.warn', {}, h('b', {}, 'Your voice is not in your recordings. '), 'The mic is not plugged into Recording. ', h('button', { type: 'button', style: { 'text-decoration': 'underline' }, onclick: () => { setP('strip', 0, 'routeR', 1); drawPage(false); } }, 'Plug it in')),
    S.rec_on ? recPanel() : h('.note', {}, 'Recording is switched off. The Record button and its hotkeys do nothing, and OSP keeps no sound in memory. Your recordings below still work.'),
    list.length ? h('div', { style: { 'margin-top': '14px' } }, list) : S.rec_on ? h('.empty', {}, h('h2', {}, 'No recordings yet'), h('p', {}, S.rec_keep ? `When something good happens, press Save now${S.keys.replay ? ` or ${S.keys.replay}` : ''} and the last ${span(S.replay_sec)} are saved here.` : 'Press Record to make the first one.')) : '');
}

/* ------------------------------------------------------------------ setup */
function devSelect(k, after) {
  const kind = k.startsWith('in') ? 'in' : 'out', want = S.wanted[k], val = !want ? '' : want === 'default' ? 'default' : JSON.stringify([want.name, want.api]);
  const opt = d => h('option', { value: JSON.stringify([d.name, d.api]) }, d.name), W = S.devices[kind].filter(d => d.api === 'WASAPI'), R = S.devices[kind].filter(d => d.api !== 'WASAPI' && !/Sound Mapper|^Primary Sound/.test(d.name));
  const s = h('select', { 'aria-label': 'Device' }, h('option', { value: '' }, 'Not used'), h('option', { value: 'default' }, `Windows default (${short(S.defaults[kind]) || 'none'})`), h('optgroup', { label: 'Devices' }, W.map(opt)), R.length && h('optgroup', { label: 'Older drivers, more delay' }, R.map(d => h('option', { value: JSON.stringify([d.name, d.api]) }, `${d.name} (${d.api})`))));
  if (val && ![...s.options].some(o => o.value === val)) s.append(h('option', { value: val }, `${want.name} (not connected)`));
  s.value = val;
  s.addEventListener('change', () => act(async () => { const v = s.value; s.disabled = true; try { if (!v && kind === 'out' && +k.slice(-1) > 1) await api('remove_output', +k.slice(-1)); else await api('set_device', kind, +k.slice(-1), !v ? null : v === 'default' ? v : { name: JSON.parse(v)[0], api: JSON.parse(v)[1] }); } finally { s.disabled = false; await load(); drawMixer(); after ? after() : drawPage(false); } }));
  return s;
}
function setTheme(t, e) {
  const go = () => { S.theme = t; wear(t); amb = null; lcdCache.clear(); tint(); drawPage(false); document.querySelectorAll('.theme').forEach(b => b.setAttribute('aria-pressed', b.dataset.theme === t)); };
  run('pref', 'theme', t).then(() => S.theme !== t && refresh()); /* a page update may have been on its way with the old look */
  document.documentElement.style.setProperty('--x', (e ? e.clientX : innerWidth / 2) + 'px'); document.documentElement.style.setProperty('--y', (e ? e.clientY : 0) + 'px');
  if (document.startViewTransition && !calm()) document.startViewTransition(go); else go();
}
const THEMES = [['md', 'MiniDisc'], ['liminal', 'Liminal'], ['candy', 'Y2K Candy'], ['carnival', 'Carnival'], ['yoru', 'Midnight'], ['ocean', 'Deep Ocean'], ['horizon', 'Event Horizon'], ['velvet', 'Velvet Noir']];
function themeCards() { /* each card shows its own moving background, and moves while you point at it */
  return h('.themes', { role: 'group', 'aria-label': 'Look' }, THEMES.map(([id, n], i) => {
    const c = h('canvas', { width: 240, height: 96, 'aria-hidden': 'true' }), g = c.getContext('2d'); let on = false, t = 20 + i * 7, last = 0;
    const paint = () => { g.setTransform(.3, 0, 0, .3, 0, 0); SCENES[id](g, 800, 320, t, true); }, go = now => { if (!on || !c.isConnected) return; if (now - last > 38) { t += Math.min(.1, (now - last) / 1000); last = now; paint(); } requestAnimationFrame(go); };
    const move = v => { if (v && !on && !calm()) { on = true; last = performance.now(); requestAnimationFrame(go); } else on = v && on; };
    paint(); return h('button.theme', { type: 'button', 'data-theme': id, 'aria-pressed': String(S.theme === id), onclick: e => setTheme(id, e), onpointerenter: () => move(true), onpointerleave: () => move(false) }, c, h('span', {}, n));
  }));
}
function pgSetup() {
  const plug = (k, t, d) => { const st = S.status[k] || { state: 'off' }; const ms = h('span.num.dim', { 'data-ms': k }); return h('.plug', {}, h('div', {}, h('b', {}, t), h('small', {}, d)), devSelect(k), h('div', {}, h('i.led.' + st.state), { on: 'On', off: 'Off', error: 'Failed', missing: 'Not found', lost: 'Lost', waiting: 'Not open' }[st.state], ' ', ms)); };
  const b = S.wanted.out1;
  const keyrow = ([a, t]) => h('.keyrow', { 'data-key': a }, h('span', {}, t), keyButton(S.keys[a], async k => { await api('set_key', a, k); await refresh(); }, t), S.keys[a] ? ico('x', `Clear key for ${t}`, () => act(async () => { await api('set_key', a, ''); await refresh(); }), { style: { width: '36px', height: '36px' } }) : '');
  setTimeout(showStats, 50);
  return h('div', {}, micNote(), S.warnings.map(w => h('.note.warn', {}, w)),
    h('section.sect', {}, h('.row', {}, h('h2', {}, 'Devices'), h('.sp'), btn('Find devices again', () => act(async () => { await api('rescan'); await refresh(); toast('Device list updated', 'ok'); })), btn('Run setup again', () => wizard())),
      plug('in0', 'Mic', 'Your microphone'), plug('out0', 'A Headphones', 'What you hear'), testBtn(0), plug('out1', 'B Stream', 'What other people hear'), outs().slice(2).map(b => plug('out' + b, outName(b), 'Added under Cables')),
      h('.note', {}, 'Second mic, game, music, one more output? ', h('button', { type: 'button', style: { 'text-decoration': 'underline' }, onclick: () => go('cables') }, 'Add it under Cables')),
      hearNote(),
      h('.row', {}, h('span', {}, 'Buffer'), seg([[0, 'Fast'], [1, 'Balanced'], [2, 'Safe'], [3, 'Safest']], S.globals.safety, v => act(async () => { setP('global', 0, 'safety', v); await new Promise(r => setTimeout(r, 120)); await api('power', false); await api('power', true); await refresh(); }), 'Buffer size'), h('span.dim', {}, 'If you hear crackling, choose a safer one.'))),
    Object.values(S.cables).some(Boolean) && h('section.sect', {}, h('h2', {}, 'Screen sharing'), h('p.dim', {}, 'When you share your screen with sound, OSP stays out of it. Your friends already hear you through the microphone, so nothing plays twice. Switch this on if they should hear your headphones there as well.'),
      h('.row', {}, sw('Headphones in screen shares', S.share, v => act(async () => { await api('pref', 'share', v); await refresh(); })))),
    remoteCard(),
    h('section.sect', {}, h('h2', {}, 'Hotkeys'), h('p.dim', {}, 'These work in every program. Pad hotkeys are set on each pad, voice hotkeys by right-clicking a voice.'), Object.entries(S.actions).map(keyrow)),
    S.startup && h('section.sect', {}, h('h2', {}, 'Start with Windows'), h('p.dim', {}, 'OSP opens by itself when you sign in to Windows, so your voice, pads and hotkeys are ready right away.'),
      S.startup.other && h('.note', {}, `Another copy of OSP starts now: ${S.startup.other}. Switch this on to start this one instead.`),
      h('.row', {}, sw('Start with Windows', S.startup.on, v => autostart(v, S.start_min)), S.startup.on && sw(S.tray ? 'Start near the clock' : 'Start minimised', S.start_min, v => autostart(true, v)))),
    S.has_tray && h('section.sect', {}, h('h2', {}, 'When you close the window'), h('p.dim', {}, 'OSP hides next to the clock and your mic, pads and hotkeys go on. Click its icon to open it again, right-click it to quit. No icon? Look behind the small arrow, and drag it out.'),
      h('.row', {}, sw('Keep running', S.tray, v => act(async () => { await api('pref', 'tray', v); await refresh(); })), h('.sp'), btn('Quit OSP', () => api('quit')))),
    h('section.sect', {}, h('h2', {}, 'Look'), themeCards(), sw('Full animation', S.motion === 'full', v => act(async () => { await api('pref', 'motion', v ? 'full' : 'calm'); await refresh(); }))),
    updateCard(),
    S.old.length > 0 && h('section.sect', {}, h('h2', {}, 'Old versions'), h('p.dim', {}, `${S.old.length} program file${S.old.length > 1 ? 's' : ''} of older versions, ${Math.round(S.old.reduce((n, f) => n + f.mb, 0))} MB.`), h('.row', { style: { 'margin-top': '10px' } }, btn('Clean up', oldDialog))),
    h('section.sect', {}, h('h2', {}, 'Your data'), h('p.dim', { style: { 'user-select': 'text' } }, S.folder), h('.row', { style: { 'margin-top': '10px' } }, btn('Back up everything', () => act(async () => { const p = await api('backup'); p && toast('Backup saved', 'ok'); })), btn('Restore a backup', () => act(async () => { const n = await api('restore'); if (n != null) { await refresh(); toast(`Restored ${n} pads`, 'ok'); } })), btn('Open folder', () => run('reveal'))), h('p.dim', { style: { 'margin-top': '12px' } }, `OSP ${S.version}`)));
}
/* phones, tablets and other computers: address, PIN, and who is allowed */
function remoteCard() {
  const box = h('section.sect.far', {}); let sig = '';
  const draw = r => {
    const list = r.devices.map(d => h('.res', {}, h('span', {}, h('i.led' + (d.live ? '.on' : '')), d.name, h('small.dim', {}, d.live ? ' connected' : d.seen ? ` last used ${new Date(d.seen * 1000).toLocaleDateString()}` : '')), btn('Remove', () => act(async () => { await api('remote_forget', d.id); load(true); }))));
    fill(box, h('.row', {}, h('h2', {}, 'Control from other devices'), h('.sp'), sw(r.on ? 'On' : 'Off', r.on, v => act(async () => { try { await api('remote_on', v); } finally { await load(true); } }))),
      h('p.dim', {}, 'Use a phone, tablet or another computer as a remote: play pads, switch voices, move the mixer, record. Only devices in your own network can connect, and only with the PIN.'),
      r.on && (r.qr ? h('.pair', {}, qrCanvas(r.qr), h('div', {}, h('p', {}, 'Scan this with the camera of your phone. Or open this address in its browser and type the PIN:'), h('b.addr', {}, r.urls[0].replace('http://', '')), h('b.pin.num', {}, `${r.pin.slice(0, 3)} ${r.pin.slice(3)}`), r.urls.length > 1 && h('small.dim', {}, `Does not open? Try ${r.urls.slice(1, 3).map(u => u.replace('http://', '')).join(' or ')}`),
        h('small.dim', {}, 'Both devices need the same Wi-Fi. If Windows asks whether OSP may use the network, allow private networks. The connection is not encrypted, so use it at home and not in a public Wi-Fi.'))) : h('.note.warn', {}, 'This computer is not in a network right now.')),
      ...list);
  };
  const load = async force => { const r = await api('remote_info').catch(() => null), now = JSON.stringify(r); if (r && (force || now !== sig)) { sig = now; draw(r); } if (!force && box.isConnected) setTimeout(load, 1500); };
  setTimeout(load, 0); return box;
}
function qrCanvas(rows) {
  const n = rows.length + 6, c = h('canvas.qr', { width: n, height: n, role: 'img', 'aria-label': 'QR code with the address and the PIN' }), g = c.getContext('2d');
  g.fillStyle = '#fff'; g.fillRect(0, 0, n, n); g.fillStyle = '#000'; rows.forEach((r, y) => [...r].forEach((v, x) => v === '1' && g.fillRect(x + 3, y + 3, 1, 1))); return c;
}
/* a new version from GitHub: OSP only looks by itself. Loading and installing starts with a click. */
/* program files of older versions: they only take up space, but they belong to the person, so one click decides */
function oldDialog() {
  const mb = S.old.reduce((n, f) => n + f.mb, 0), dirs = new Set(S.old.map(f => f.folder)), go = btn('Move to Recycle Bin', () => act(async () => { go.disabled = true; const [n, stay] = await api('old_remove'); closeModal(); await refresh(); n && toast(`${n} old file${n > 1 ? 's' : ''} moved to the Recycle Bin`, 'ok'); stay.length && toast(`Still in use or protected: ${stay.join(', ')}`, 'error'); }), 'go');
  modal(h('.dlg.wiz', { 'aria-label': 'Old versions' }, h('h2', {}, 'Clean up old versions?'), h('p', {}, `You have OSP ${S.version}. These program files are from older versions and are no longer needed.`),
    h('.oldlist', { tabindex: 0 }, S.old.map(f => h('.res', { title: f.path }, h('span', {}, f.name, dirs.size > 1 && h('small.dim', {}, f.folder)), h('b', {}, `${f.version}, ${Math.round(f.mb)} MB`)))),
    dirs.size === 1 && h('p.dim', {}, `In ${[...dirs][0]}`), h('p.dim', {}, 'Your sounds, hotkeys, recordings and settings are kept somewhere else and stay as they are.'),
    h('.row', { style: { 'margin-top': '18px' } }, h('b', {}, `${Math.round(mb)} MB`), h('.sp'), btn('Keep them', closeModal), go)), () => { if (S.ask_old) { S.ask_old = false; api('old_keep').catch(() => {}); } });
}
const askOld = () => { if (S.ask_old && !S.first_run && !$('#modal').firstChild && !document.hidden) oldDialog(); };
const updateState = (u, box) => fill(box, u.state === 'loading' ? [h('p', {}, `Loading OSP ${u.version}: ${u.pct} %`), h('.gauge', {}, h('i', { style: { transform: `scaleX(${u.pct / 100})` } }))] : u.state === 'restarting' ? h('p', {}, 'Installing. OSP opens again by itself in a moment.')
  : u.state === 'checking' ? h('p.dim', {}, 'Looking for a new version') : u.version ? h('p', {}, h('b', {}, `OSP ${u.version} is out. `), `You have ${S.version}.`) : h('p.dim', {}, `You have OSP ${S.version}.${u.at && !u.error ? ' That is the newest version.' : ''}`), u.error && h('p.note.warn', { role: 'alert' }, u.error));
function updateCard() {
  const say = h('div'), row = h('.row'), box = h('section.sect.upd', {}, h('h2', {}, 'Updates'), say, row); let sig = '';
  const load = async () => {
    const u = await api('update_info').catch(() => null), now = JSON.stringify(u);
    if (u && now !== sig) { sig = now; updateState(u, say); const work = u.state === 'loading' || u.state === 'restarting' || u.state === 'checking';
      fill(row, u.version ? btn("What's new", updateDialog, 'go') : btn('Check now', () => act(async () => { await api('update_check').catch(() => {}); load(); })), sw('Check by itself', u.auto, v => act(async () => { await api('pref', 'updates', v); load(); }))); for (const b of row.querySelectorAll('.btn')) b.disabled = work; }
    if (box.isConnected && !load.next) load.next = setTimeout(() => { load.next = 0; load(); }, 900);
  };
  setTimeout(load, 0); return box;
}
async function updateDialog() {
  const u = await api('update_info').catch(() => null); if (!u || !u.version) return;
  const say = h('div'), go = btn(u.can ? 'Update now' : 'Get it', () => act(async () => { if (!u.can) return run('update_page'); go.disabled = true; try { await api('update_install'); } catch (e) { go.disabled = false; throw e; } }), 'go');
  const notes = u.notes.replace(/\r/g, '').replace(/^#+ */gm, '').replace(/\*\*|`/g, '').replace(/\[([^\]]*)\]\([^)]*\)/g, '$1').replace(/^[-*] /gm, '\u2022 ').trim();
  const d = h('.dlg.wiz', { 'aria-label': 'Update' }, h('h2', {}, `OSP ${u.version}`), notes && h('.notes', { tabindex: 0 }, notes), say, h('p.dim', {}, 'Your sounds, hotkeys and settings stay as they are. OSP closes and opens again by itself.'),
    h('.row', { style: { 'margin-top': '18px' } }, btn('Read it on GitHub', () => run('update_page')), h('.sp'), btn('Later', closeModal), go));
  modal(d); updateState(u, say);
  const look = async () => { if (!d.isConnected) return; const n = await api('update_info').catch(() => null); if (n) { updateState(n, say); go.disabled = n.state === 'loading' || n.state === 'restarting'; } setTimeout(look, 300); }; look();
}
const autostart = (on, small) => act(async () => { try { await api('start_with_windows', on, small); toast(on ? small ? `OSP will start with Windows, ${S.tray ? 'next to the clock' : 'minimised'}` : 'OSP will start with Windows' : 'OSP no longer starts with Windows', 'ok'); } finally { await refresh(); } });
async function showStats() {
  const s = await api('stats').catch(() => ({}));
  for (const e of document.querySelectorAll('[data-ms]')) { const x = s[e.dataset.ms]; e.textContent = x && x.state === 'on' ? `${Math.round(x.ms)} ms` : ''; if (x && x.drops) e.title = `${x.drops} dropouts since it was opened`; }
}

/* ------------------------------------------------------------------ first-time setup */
async function wizard() {
  let i = 0; const g = await api('suggest').catch(() => ({}));
  const want = d => d && d.name ? { name: d.name, api: d.api } : null;
  const ensure = async (k, w) => { if (!S.wanted[k] && w) { await api('set_device', k.slice(0, -1), +k.slice(-1), w).catch(e => toast(e.message, 'error')); await load(); drawMixer(); } };
  const steps = [
    () => ['Welcome to OSP 2', h('div', {}, h('p', {}, S.migrated && S.first_run ? `Your ${S.migrated === 1 ? 'sound and its hotkey are' : S.migrated + ' sounds and their hotkeys are'} already here. Setup takes about a minute.` : 'Setup takes about a minute. First, choose a look.'), themeCards())],
    async () => { await ensure('out0', want(g.out0)); return ['Where do you listen?', h('div', {}, h('p', {}, 'Choose your headphones or speakers.'), devSelect('out0', show), testBtn(0))]; },
    async () => { await ensure('in0', want(g.in0)); const b = h('i'); meterBar = v => { b.style.transform = `scaleX(${v})`; }; return ['Which microphone?', h('div', {}, h('p', {}, 'Say something. The bar should move.'), devSelect('in0', show), h('.big', {}, b))]; },
    async () => { await ensure('out1', want(g.out1)); const st = S.status.out1, on = st && st.state === 'on', pair = on && S.cables[1] ? short(st.name).replace('Input', 'Output') : ''; return ['Let other people hear it', h('div', {}, h('p', {}, g.out1 && g.out1.name || on ? 'OSP sends your voice and your sounds through a virtual cable to calls, streams and games.' : 'This needs a virtual cable, a small free driver. You can skip it and add it later.'), devSelect('out1', show), pair ? hearNote() : !on ? btn('Add a virtual cable', () => addCable(show), 'go') : '')]; },
    () => { const b = h('div'); tuneUI(b); return ['Make your voice sound good', b]; },
    () => ['Ready', h('div', {}, h('p', { style: { 'font-size': '16px' } }, 'Drop sound files anywhere on the window. Click a disc to play it. Use the dots on a disc to set a hotkey or trim it.'), h('p', { style: { 'margin-top': '12px' } }, S.keys.replay && S.rec_on && S.rec_keep ? `Something funny happened? ${S.keys.replay} saves the last ${span(S.replay_sec)}.` : ''), S.startup && h('.row', { style: { 'margin-top': '14px' } }, sw('Start OSP with Windows', S.startup.on, v => autostart(v, S.start_min))))],
  ];
  const finish = () => { meterBar = null; closeModal(); };
  async function show() {
    meterBar = null;
    const [t, b] = await steps[i]();
    const last = i === steps.length - 1;
    modal(h('.dlg.wiz.noesc', { 'aria-label': 'Setup' }, h('h2', {}, t), h('.bodyw', {}, b), h('.row', {}, h('.dots', { 'aria-label': `Step ${i + 1} of ${steps.length}` }, steps.map((_, k) => h('i' + (k <= i ? '.d' : '')))), h('.sp'), i ? btn('Back', () => { i--; show(); }) : btn('Skip setup', finish), btn(last ? 'Start' : i === 4 ? 'Continue' : 'Next', () => { if (last) finish(); else { i++; show(); } }, 'go'))), () => { api('pref', 'setup_done', true); refresh(); });
  }
  show();
}

/* ------------------------------------------------------------------ display: any text, drawn as dots */
const lcdCache = new Map(), boot = performance.now();
function dots(text, size, color) {
  const k = size + color + text, bold = size > 14 && /^[\x20-\x7e]*$/.test(text);
  if (lcdCache.has(k)) return lcdCache.get(k);
  if (lcdCache.size > 80) lcdCache.clear();
  const c = document.createElement('canvas'), g = c.getContext('2d', { willReadFrequently: true }), f = `${bold ? 700 : 400} ${size}px "MS Gothic", Consolas, monospace`;
  g.font = f; c.width = Math.max(1, Math.ceil(g.measureText(text).width) + 2); c.height = size + 3; g.font = f; g.textBaseline = 'top'; g.fillStyle = color;
  if (bold) { let x = 0; for (const l of text) { g.font = /[MWmw@%&#]/.test(l) ? f.replace('700', '400') : f; g.fillText(l, x, 1); x += g.measureText(l).width; } } else g.fillText(text, 0, 1); /* wide letters turn into blobs when they are bold */
  const d = g.getImageData(0, 0, c.width, c.height); for (let i = 3; i < d.data.length; i += 4) d.data[i] = d.data[i] > 105 ? 255 : 0; g.putImageData(d, 0, 0);
  lcdCache.set(k, c); return c;
}
let bars = new Array(24).fill(0), ang = 0, title = '', tstart = 0, shown = '';
const rim = [...Array(64).keys()].flatMap(a => { const q = a / 64 * 6.283, p = [[Math.round(17 + Math.cos(q) * 13), Math.round(17 + Math.sin(q) * 13)]]; if (a % 3 === 0) p.push([Math.round(17 + Math.cos(q) * 4), Math.round(17 + Math.sin(q) * 4)]); return p; });
let lcdW = 0, lcdPx = 0; /* asked from the browser only after a change of size */
function drawLcd(now, dt) {
  const c = $('#lcdc');
  if (!lcdW) { lcdPx = c.clientHeight / 34; lcdW = Math.max(60, Math.floor(($('#lcd').clientWidth - 2 * c.offsetLeft) / lcdPx)); c.width = lcdW; c.style.width = lcdW * lcdPx + 'px'; shown = ''; }
  const W = lcdW, on = T ? Object.keys(T.p) : [], rec = T && T.rec != null, age = now - boot, np = T && T.now;
  if (on.length || np || rec && !T.paused) ang += dt * .0045;
  const bw = W > 210 ? 24 * 3 : 0, x0 = 36, w = W - x0 - bw - 6;
  let t1, t2;
  const p = on.length && S.pads[on[on.length - 1]];
  if (age < 2600) { t1 = 'HELLO'.slice(0, Math.floor(age / 170)); t2 = 'OSP 2'.slice(0, Math.max(0, Math.floor(age / 170) - 5)); }
  else if (!S.power) { t1 = 'POWER OFF'; t2 = 'Press the power button'; }
  else if (p) { t1 = p.name; t2 = `${S.banks[S.bank].length > 1 ? S.banks[S.bank] : 'BANK ' + S.banks[S.bank]}  ${String(Math.round(T.p[on[on.length - 1]] * 100)).padStart(3, ' ')}%${on.length > 1 ? `  +${on.length - 1}` : ''}`; }
  else if (np) { t1 = np.name; t2 = `PLAY ${mmss(np.pos)} / ${mmss(np.len)}`; }
  else if (rec) { t1 = T.paused ? 'PAUSED' : 'RECORDING'; t2 = ''; }
  else { t1 = S.voice !== 'off' ? S.voices[S.voice].label : 'READY'; t2 = S.strips[0].mute > .5 ? 'MIC OFF' : S.status.in0 && S.status.in0.state === 'on' ? `MIC ${S.tones[S.tone].label.toUpperCase()}` : 'NO MIC'; }
  if (rec) t2 = `REC ${mmss(T.rec)}  ${t2}`;
  if (t1 !== title) { title = t1; tstart = now; }
  const lit = css('--lit'), un = css('--unlit'), a = dots(t1, 16, lit), ox = a.width > w ? -(Math.max(0, now - tstart - 1200) / 38 % (a.width + 24)) | 0 : 0, h2 = bw ? bars.map(v => Math.round(v * 15)) : [], turn = Math.round(ang * 24) / 24;
  const key = [t1, t2, ox, turn, lit, W, ...h2].join('|'); if (key === shown) return; shown = key; /* nothing moved, so nothing is drawn */
  const g = c.getContext('2d', { willReadFrequently: true });
  g.fillStyle = un; g.fillRect(0, 0, W, 34); g.fillStyle = lit;
  for (const [x, y] of rim) g.fillRect(x, y, 1, 1);
  for (const o of [0, 2.094, 4.189]) for (let k = 6; k < 12; k++) g.fillRect(Math.round(17 + Math.cos(turn + o + k * .05) * k), Math.round(17 + Math.sin(turn + o + k * .05) * k), 1, 1);
  g.save(); g.beginPath(); g.rect(x0, 0, w, 34); g.clip();
  g.drawImage(a, x0 + ox, 1); if (a.width > w) g.drawImage(a, x0 + ox + a.width + 24, 1);
  g.drawImage(dots(t2, 12, lit), x0, 19); g.restore();
  h2.forEach((v, i) => { const x = W - bw + i * 3 - 2; for (let y = 0; y < v; y++) g.fillRect(x, 32 - y * 2, 2, 1); g.fillRect(x, 32, 2, 1); });
}

/* ------------------------------------------------------------------ ambient background, one scene per look */
let amb = null, tabsY = 0;
const SCENES = {
  md(g, W, H, t) { /* light sweeping over brushed metal */
    const x = (t * .035 % 1.600 - .3) * W, G = g.createLinearGradient(x - 320, 0, x + 320, 200); G.addColorStop(0, 'rgba(255,255,255,0)'); G.addColorStop(.5, 'rgba(255,255,255,.55)'); G.addColorStop(1, 'rgba(255,255,255,0)');
    g.fillStyle = '#bfc5cf'; g.fillRect(0, 0, W, H); g.fillStyle = G; g.fillRect(0, 0, W, H); g.fillStyle = 'rgba(40,50,70,.05)'; for (let y = 0; y < H; y += 3) g.fillRect(0, y, W, 1);
  },
  yoru(g, W, H, t) { /* city lights behind a night window */
    g.fillStyle = '#0d0e11'; g.fillRect(0, 0, W, H);
    for (let i = 0; i < 34; i++) { const s = Math.sin(i * 91.700) * .5 + .5, u = Math.sin(i * 47.300) * .5 + .5, x = ((s + t * .003 * (1 + u * 2)) % 1.100 - .05) * W, y = u * H, r = 8 + s * 34; g.globalAlpha = .12 + .1 * Math.sin(t * .6 + i) + pulse * .22 * (i % 3 === 0); g.fillStyle = i % 4 ? '#ffb545' : '#ff6f33'; g.beginPath(); g.arc(x, y, r, 0, 7); g.fill(); } g.globalAlpha = 1;
  },
  liminal(g, W, H, t) { /* an empty indoor pool that goes on for too long */
    const vx = W * .5, vy = H * .36, fl = Math.sin(t * 1.300) > .985 ? .82 : 1;
    g.fillStyle = '#d6e3db'; g.fillRect(0, 0, W, H); g.fillStyle = '#9ccbc4'; g.beginPath(); g.moveTo(0, H); g.lineTo(vx - 40, vy + 14); g.lineTo(vx + 40, vy + 14); g.lineTo(W, H); g.fill();
    g.strokeStyle = 'rgba(70,110,100,.2)'; g.lineWidth = 1; g.beginPath();
    for (let i = 0; i <= 26; i++) { const x = (i / 26) * W * 3 - W; g.moveTo(vx + (x - vx) * .03, vy); g.lineTo(x, H); g.moveTo(vx + (x - vx) * .03, vy); g.lineTo(x, -H * .3); }
    for (let i = 0; i < 13; i++) { const k = 1.550 ** ((i + t * .08) % 13) * .012; g.rect(vx - W * k, vy - H * k, W * 2 * k, H * 2 * k * 1.200); } g.stroke();
    g.strokeStyle = 'rgba(240,255,250,.4)'; g.lineWidth = 2; for (let r = 0; r < 9; r++) { const y = vy + 30 + (H - vy) * (r / 9) ** 1.500, a = 3 + r * 1.500, hw = (y - vy) / (H - vy) * W * .5; g.beginPath(); for (let x = -hw; x <= hw; x += 14) g.lineTo(vx + x, y + Math.sin(x * .02 + t * .9 + r) * a + Math.sin(x * .047 - t * .7) * a * .5); g.stroke(); }
    g.fillStyle = `rgba(255,255,235,${.75 * fl})`; for (let i = 0; i < 5; i++) { const k = .5 ** i, y = vy - H * .34 * k; g.beginPath(); g.moveTo(vx - 170 * k, y); g.lineTo(vx + 170 * k, y); g.lineTo(vx + 120 * k, y + 26 * k); g.lineTo(vx - 120 * k, y + 26 * k); g.fill(); }
  },
  candy(g, W, H, t) { /* translucent plastic bubbles */
    g.fillStyle = '#8a62d2'; g.fillRect(0, 0, W, H);
    for (let i = 0; i < 16; i++) { /* the way up only depends on the size a bubble was born with: sound makes it glow and swell, never jump */
      const s = Math.sin(i * 12.900) * .5 + .5, u = Math.sin(i * 78.200) * .5 + .5, b = 26 + u * 90, r = b * (1 + .025 * Math.sin(t * .9 + i) + pulse * .04), x = s * W + Math.sin(t * .2 + i) * 30, y = H + b * 1.200 - ((t * (9 + u * 14) + i * 137) % (H + b * 2.400));
      g.fillStyle = i % 3 ? `rgba(255,150,90,${.28 + pulse * .14})` : `rgba(205,238,78,${.26 + pulse * .14})`; g.beginPath(); g.arc(x, y, r, 0, 7); g.fill(); g.strokeStyle = 'rgba(255,255,255,.5)'; g.lineWidth = 2; g.beginPath(); g.arc(x, y, r * .8, 3.700, 4.600); g.stroke();
    }
  },
  ocean(g, W, H, t, mini) { /* far below the light: marine snow, glowing jellyfish, and now and then a lantern fish */
    let G = g.createLinearGradient(0, 0, 0, H); G.addColorStop(0, '#0c4358'); G.addColorStop(.35, '#06222f'); G.addColorStop(1, '#020a10'); g.fillStyle = G; g.fillRect(0, 0, W, H);
    for (let i = 0; i < 6; i++) { const x = W * (i / 5) + Math.sin(t * .11 + i * 2) * 60, a = .05 + .035 * Math.sin(t * .35 + i * 1.700); G = g.createLinearGradient(0, 0, 0, H * .7); G.addColorStop(0, `rgba(150,235,225,${a * 2})`); G.addColorStop(1, 'rgba(150,235,225,0)'); g.fillStyle = G; g.beginPath(); g.moveTo(x - 18, 0); g.lineTo(x + 26, 0); g.lineTo(x + 150, H * .7); g.lineTo(x - 90, H * .7); g.fill(); }
    g.fillStyle = '#bfe9e2'; for (let i = 0; i < 90; i++) { const s = Math.sin(i * 91.700) * .5 + .5, u = Math.sin(i * 47.300) * .5 + .5; g.globalAlpha = .12 + u * .35; const r = .8 + s * 1.500; g.fillRect(((u * 1.300 + Math.sin(t * .1 + i) * .012) % 1) * W, (s * H * 7 + t * (5 + u * 9)) % H, r, r); } g.globalAlpha = 1;
    for (let i = 0; i < 7; i++) {
      const s = Math.sin(i * 12.900) * .5 + .5, beat = Math.sin(t * 1.400 + i * 2.100), r = 17 + s * 20, x = W * ((i * .161 + .06) % 1) + Math.sin(t * .13 + i * 3) * 46, y = H + 130 - ((t * (7 + s * 7) + i * 191) % (H + 300)) - beat * 5, w = r * (1 + beat * .14), c = i % 3 ? '255,135,149' : '116,243,222';
      G = g.createRadialGradient(x, y, 0, x, y, r * 3.200); G.addColorStop(0, `rgba(${c},${.26 + pulse * .3})`); G.addColorStop(1, `rgba(${c},0)`); g.fillStyle = G; g.fillRect(x - r * 3.200, y - r * 3.200, r * 6.400, r * 6.400);
      g.strokeStyle = `rgba(${c},.42)`; g.lineWidth = 1.500; for (let k = -2; k <= 2; k++) { g.beginPath(); for (let q = 0; q <= 8; q++) g.lineTo(x + k * w * .36 + Math.sin(t * 1.600 + q * .7 + k + i) * q * .9, y + q * r * .3); g.stroke(); }
      g.fillStyle = `rgba(${c},.5)`; g.beginPath(); g.moveTo(x - w, y); g.bezierCurveTo(x - w, y - r * 1.300, x + w, y - r * 1.300, x + w, y); for (let k = 3; k >= 0; k--) g.quadraticCurveTo(x - w + (k + .5) * w * .5, y + r * .24, x - w + k * w * .5, y); g.fill();
      g.fillStyle = 'rgba(255,255,255,.35)'; g.beginPath(); g.ellipse(x - w * .3, y - r * .55, w * .2, r * .13, -.5, 0, 7); g.fill();
    }
    const p = (t % 46) / 26; if (p < 1.100) { const x = W * (1.050 - p), y = (mini ? H * .5 : tabsY || (tabsY = $('#tabs').offsetTop + 23)) + Math.sin(t * .8) * 4, tail = Math.sin(t * 5) * 4; /* swims past behind the tabs */
      G = g.createRadialGradient(x - 27, y - 13, 0, x - 27, y - 13, 46); G.addColorStop(0, 'rgba(255,240,170,.85)'); G.addColorStop(.12, 'rgba(255,214,110,.4)'); G.addColorStop(1, 'rgba(255,214,110,0)'); g.fillStyle = G; g.fillRect(x - 75, y - 60, 96, 96);
      g.strokeStyle = '#2c5563'; g.lineWidth = 1.500; g.beginPath(); g.moveTo(x - 2, y - 12); g.quadraticCurveTo(x - 16, y - 27, x - 27, y - 13); g.stroke();
      g.fillStyle = '#173a48'; g.beginPath(); g.ellipse(x, y, 20, 13, 0, 0, 7); g.moveTo(x + 15, y); g.lineTo(x + 33, y - 10 + tail); g.lineTo(x + 29, y + tail * .5); g.lineTo(x + 33, y + 10 + tail); g.fill();
      g.fillStyle = '#eafff8'; g.beginPath(); g.arc(x - 9, y - 4, 2.600, 0, 7); g.fill(); for (let k = 0; k < 4; k++) { g.beginPath(); g.moveTo(x - 18 + k * 4, y + 3); g.lineTo(x - 14 + k * 4, y + 3); g.lineTo(x - 16 + k * 4, y + 8); g.fill(); } }
  },
  carnival(g, W, H, t) { /* inside the big top: the canvas turns slowly, and confetti never stops */
    const cx = W * .5, cy = H * .17, R = Math.hypot(W, H), n = 28;
    g.fillStyle = '#ffe9c4'; g.fillRect(0, 0, W, H); g.fillStyle = '#e2483d'; g.beginPath();
    for (let i = 0; i < n; i += 2) { const a = t * .018 + i / n * 6.2832, b = a + 6.2832 / n; g.moveTo(cx, cy); g.lineTo(cx + Math.cos(a) * R, cy + Math.sin(a) * R); g.lineTo(cx + Math.cos(b) * R, cy + Math.sin(b) * R); } g.fill();
    const G = g.createRadialGradient(cx, cy, 0, cx, cy, W * .45); G.addColorStop(0, `rgba(255,217,104,${.7 + pulse * .3})`); G.addColorStop(1, 'rgba(255,217,104,0)'); g.fillStyle = G; g.fillRect(0, 0, W, H);
    const C = ['#ffd968', '#0a8f9a', '#fff7e6', '#7a2f8f', '#f58fb0'];
    for (let i = 0; i < 70; i++) { const s = Math.sin(i * 91.700) * .5 + .5, u = Math.sin(i * 47.300) * .5 + .5, x = ((u * 1.700 + i * .137) % 1) * W + Math.sin(t * .9 + i) * 14, y = (i * 97 + t * (16 + s * 26)) % (H + 30) - 15, q = t * (1 + s * 1.500) + i; g.save(); g.translate(x, y); g.rotate(q * .6); g.fillStyle = C[i % 5]; const w = 7 + s * 5; if (i % 4) g.fillRect(-w / 2, -w * .3 * Math.cos(q), w, w * .6 * Math.cos(q)); else { g.beginPath(); g.ellipse(0, 0, w * .45, Math.abs(w * .45 * Math.cos(q)) + .4, 0, 0, 7); g.fill(); } g.restore(); }
  },
  horizon(g, W, H, t) { /* a black hole bends the light of the disc around it, and stars fall in */
    const cx = W * .5, cy = H * .5, R = Math.min(W * .16, H * .27), tilt = .2;
    let G = g.createRadialGradient(cx, cy, R, cx, cy, Math.hypot(W, H) * .56); G.addColorStop(0, '#241640'); G.addColorStop(.45, '#0f0a1e'); G.addColorStop(1, '#07060c'); g.fillStyle = G; g.fillRect(0, 0, W, H);
    for (let i = 0; i < 130; i++) { /* stars spiral inwards, faster the closer they are */
      const s = Math.sin(i * 91.700) * .5 + .5, u = Math.sin(i * 47.300) * .5 + .5, k = 1 - (t * (.006 + s * .006) + i * .137) % 1, d = R * 1.250 + k * k * Math.hypot(W, H) * .56, a = i * 2.399 + 2.600 / (k + .24) + t * .01, x = cx + Math.cos(a) * d, y = cy + Math.sin(a) * d * .82, z = .8 + u * 1.700;
      g.globalAlpha = Math.min(1, (1 - k) * 6) * (.3 + u * .6); g.fillStyle = i % 5 ? '#e6ddff' : '#ffb98a'; g.fillRect(x, y, z, z);
    }
    g.globalAlpha = 1; g.save(); g.translate(cx, cy); g.rotate(-.16);
    G = g.createRadialGradient(0, 0, R * .9, 0, 0, R * 2.600); G.addColorStop(0, `rgba(255,150,90,${.34 + pulse * .3})`); G.addColorStop(.4, 'rgba(170,110,255,.15)'); G.addColorStop(1, 'rgba(120,80,220,0)'); g.fillStyle = G; g.fillRect(-R * 2.600, -R * 2.600, R * 5.200, R * 5.200);
    const ring = (from, to) => { for (let q = 0; q < 15; q++) { const r = R * (1.260 + q * .092), w = Math.sin(q * 2.300 + t * (.9 - q * .04)); g.globalAlpha = (.62 - q * .036) * (.8 + .2 * w) + pulse * .15; g.strokeStyle = q < 3 ? '#fff0da' : q < 8 ? '#ffb27a' : q < 12 ? '#e0708e' : '#8d63e6'; g.lineWidth = R * .062; g.beginPath(); g.ellipse(0, 0, r, r * tilt, 0, from, to); g.stroke(); } g.globalAlpha = 1; };
    ring(Math.PI, 6.2832); /* the far half of the disc */
    for (let q = 0; q < 5; q++) { g.globalAlpha = .5 - q * .09 + pulse * .2; g.strokeStyle = q < 2 ? '#ffe3c2' : '#ff9d6e'; g.lineWidth = R * .045; g.beginPath(); g.arc(0, 0, R * (1.050 + q * .045), Math.PI * .97, 6.2832 + Math.PI * .03); g.stroke(); } /* its light, bent over the top */
    g.globalAlpha = 1; g.fillStyle = '#020104'; g.beginPath(); g.arc(0, 0, R, 0, 7); g.fill(); g.strokeStyle = 'rgba(255,226,196,.55)'; g.lineWidth = 1.500; g.stroke();
    ring(0, Math.PI);
    for (let i = 0; i < 9; i++) { const r = R * (1.300 + (i % 5) * .22), a = t * (1.100 - (i % 5) * .13) + i * 1.900, f = Math.sin(a); if (f < 0 && Math.abs(Math.cos(a) * r) < R) continue; g.globalAlpha = .5 + .4 * f; g.fillStyle = '#fff6e8'; g.beginPath(); g.arc(Math.cos(a) * r, f * r * tilt, 1.700, 0, 7); g.fill(); } /* hot spots that go round */
    g.restore(); g.globalAlpha = 1;
  },
  velvet(g, W, H, t) { /* a small jazz club after midnight: heavy curtains, two slow spotlights, dust in the light */
    const n = Math.max(9, Math.round(W / 74)), w = W / n; g.fillStyle = '#16060b'; g.fillRect(0, 0, W, H);
    for (let i = -1; i <= n; i++) { /* folds that sway, more at the bottom */
      const s = Math.sin(t * .42 + i * .7) * 9 + Math.sin(t * .23 + i * 1.900) * 6, x = i * w, G = g.createLinearGradient(x, 0, x + w * 1.150, 0); G.addColorStop(0, '#1d060d'); G.addColorStop(.34, '#5e1526'); G.addColorStop(.5, '#7c2034'); G.addColorStop(.68, '#4a101d'); G.addColorStop(1, '#19050b');
      g.fillStyle = G; g.beginPath(); g.moveTo(x, 0); g.lineTo(x + w * 1.040, 0); g.quadraticCurveTo(x + w * 1.040, H * .5, x + w * 1.040 + s * 1.300, H); g.lineTo(x + s, H); g.quadraticCurveTo(x, H * .5, x, 0); g.fill();
    }
    let G = g.createLinearGradient(0, 0, 0, H); G.addColorStop(0, 'rgba(12,2,6,.72)'); G.addColorStop(.3, 'rgba(12,2,6,.12)'); G.addColorStop(.72, 'rgba(12,2,6,.2)'); G.addColorStop(1, 'rgba(12,2,6,.8)'); g.fillStyle = G; g.fillRect(0, 0, W, H);
    g.globalCompositeOperation = 'lighter';
    for (const [o, p, c] of [[.2, 0, '255,196,140'], [.8, 2.400, '255,140,150']]) { /* spotlights */
      const x0 = W * o, x1 = W * (.5 + Math.sin(t * .17 + p) * .32), y1 = H * .86, r = Math.max(70, W * .1), a = .17 + pulse * .2;
      G = g.createLinearGradient(x0, 0, x1, y1); G.addColorStop(0, `rgba(${c},${a * 1.500})`); G.addColorStop(1, `rgba(${c},${a * .25})`); g.fillStyle = G; g.beginPath(); g.moveTo(x0 - 9, -10); g.lineTo(x0 + 9, -10); g.lineTo(x1 + r, y1); g.lineTo(x1 - r, y1); g.fill();
      g.save(); g.translate(x1, y1); g.scale(1, .24); G = g.createRadialGradient(0, 0, 0, 0, 0, r * 1.250); G.addColorStop(0, `rgba(${c},${a * 2})`); G.addColorStop(.75, `rgba(${c},${a})`); G.addColorStop(1, `rgba(${c},0)`); g.fillStyle = G; g.fillRect(-r * 1.300, -r * 1.300, r * 2.600, r * 2.600); g.restore();
    }
    g.fillStyle = '#ffd9b0'; for (let i = 0; i < 60; i++) { const s = Math.sin(i * 91.700) * .5 + .5, u = Math.sin(i * 47.300) * .5 + .5, x = ((u * 1.700 + i * .137) % 1) * W + Math.sin(t * .3 + i) * 22, y = H - ((s * H * 5 + t * (4 + u * 8)) % H); g.globalAlpha = (.1 + .3 * (Math.sin(t * .8 + i * 2) * .5 + .5)) * (1 + pulse); g.beginPath(); g.arc(x, y, .8 + s * 1.700, 0, 7); g.fill(); }
    g.globalAlpha = 1; g.globalCompositeOperation = 'source-over';
  },
};
let ambLast = 0, sceneT = 10, pulse = 0, holes = null; /* pulse: how loud it is. The scene moves along with it */
function drawAmbient(now) {
  if (amb === S.theme && (calm() || now - ambLast < (away() ? 240 : 48))) return;
  if (!holes) holes = ['#deck', '#page', '#mixer'].map(q => $(q).getBoundingClientRect()).filter(r => r.width > 30 && r.height > 30);
  sceneT += Math.min(.3, (now - ambLast) / 1000) * (1 + pulse * (S.theme === 'candy' ? .25 : 1.800)); ambLast = now; amb = S.theme;
  const c = $('#ambient'), g = c.getContext('2d', { alpha: false }); if (c.width !== innerWidth || c.height !== innerHeight) { c.width = innerWidth; c.height = innerHeight; }
  g.save(); g.beginPath(); g.rect(0, 0, c.width, c.height); for (const r of holes) g.rect(r.x + 9, r.y + 9, r.width - 18, r.height - 18); g.clip('evenodd'); /* what is behind the panels is not drawn */
  SCENES[S.theme](g, c.width, c.height, sceneT); g.restore();
}
const relayout = () => { lcdW = 0; tabsY = 0; holes = null; amb = null; };
addEventListener('resize', () => { relayout(); patch && patch.layout(); eqG && eqG.draw(); waveDraw && waveDraw(); drawTabs(); winState(); });

/* ------------------------------------------------------------------ title bar */
const tint = () => run('window_colors', css('--bar'), css('--ink'), css('--line'));
async function winState() { if (!S || !S.framed) return; const m = await api('window', 'state').catch(() => false), b = $('#bar .mx'); b.replaceChildren(icon(m ? 'unmax' : 'max')); b.title = m ? 'Make smaller' : 'Fill the screen'; b.setAttribute('aria-label', b.title); }
function drawBar() {
  document.documentElement.classList.toggle('framed', !!S.framed);
  const b = $('#bar'), k = (n, label, cmd, cls = '') => h('button.wb' + cls, { type: 'button', tabindex: -1, 'aria-label': label, title: label, onclick: () => cmd() }, icon(n));
  b.replaceChildren(h('.edge', { onpointerdown: () => api('window', 'top') }), h('b', {}, 'OSP 2'), h('span.say', {}), h('.sp'),
    !S.remote.on ? '' : k('phone', S.remote.live ? `${S.remote.live} other device${S.remote.live > 1 ? 's' : ''} connected` : 'Other devices may connect', () => go('setup'), S.remote.live ? '.lit' : ''), S.update ? k('update', `OSP ${S.update} is out`, () => updateDialog(), '.lit') : '', k('look', 'Next look', () => { const i = THEMES.findIndex(t => t[0] === S.theme); setTheme(THEMES[(i + 1) % THEMES.length][0]); }),
    k('min', 'Minimise', () => api('window', 'min')), k('max', 'Fill the screen', () => api('window', 'max'), '.mx'), k('close', 'Close', () => api('window', 'close'), '.cl'));
  winState();
}

/* ------------------------------------------------------------------ live loop: ask the engine, then move everything at once, 30 times a second */
const lev = {};
const away = () => !document.hasFocus(); /* another program is in front, often a game: use as little of the computer as possible */
function meters() {
  const m = T.m;
  MX.forEach(x => {
    const o = x.o, lv = lev[o] || (lev[o] = [0, 0]);
    [x.L, x.R].forEach((e, c) => { const v = Math.max(mT(m[o + c]), lv[c] - .035); if (Math.abs(v - (e.v ?? -1)) > .004) { e.style.transform = `scaleY(${1 - v})`; e.v = v; } lv[c] = v; });
    if (x.lufs) { const l = m[o + 3]; setText(x.lufs, l < -70 ? '' : `${l.toFixed(0)} LUFS`); }
  });
  if (meterBar) meterBar(mT(m[0]));
  if (patch) patch.levels(m);
  for (const [k, e] of grBars) { const v = k === 'comp' ? clamp(m[chan * 5 + 3] / 24, 0, 1) : 1 - m[chan * 5 + 4]; if (Math.abs(v - (e.v ?? -1)) > .004) { e.v = v; e.style.transform = `scaleX(${v})`; } }
  if (T.s) { if (eqG) eqG.spec(T.s); for (let i = 0; i < 24; i++) bars[i] = Math.max(clamp((Math.max(T.s[i * 2], T.s[i * 2 + 1]) + 78) / 70, 0, 1), bars[i] - .07); }
  const loud = S.power ? Math.max(mT(m[0]) - .35, mT(Math.max(m[11], m[12])) - .2, 0) : 0; pulse += (Math.min(1, loud * 1.500) - pulse) * (loud > pulse ? .35 : .06);
}
let turnV = 0, dash = 0, tock = 0, playSig = '';
function moveThings(now, dt) { /* everything that never stops moving goes through here and not through CSS, so it costs 30 pictures a second and not 240 */
  if (now - tock > 560) { tock = now; document.documentElement.classList.toggle('tock'); }
  if (calm()) return;
  if (page === 'voice') { turnV = (turnV + dt * (.05 + pulse * .22)) % 360; const k = `rotate(${turnV.toFixed(1)}deg)`, u = `rotate(${(-turnV).toFixed(1)}deg) scale(${(1 + mT(T.m[0]) * .16).toFixed(3)})`; for (const e of document.querySelectorAll('.quick .vo[aria-pressed=true] i, .foldb.open .vo[aria-pressed=true] i')) { e.style.transform = k; e.firstChild.style.transform = u; } }
  for (const k in padEls) { const e = padEls[k]; if (e.on) { e.a = ((e.a || 0) + dt * .26) % 360; (e.disc || (e.disc = e.querySelector('.disc'))).style.transform = `rotate(${e.a.toFixed(0)}deg)`; } }
  if (patch) { dash = (dash - dt * .037) % 26.100; for (const e of document.querySelectorAll('.wires .flow .c')) e.style.strokeDashoffset = dash.toFixed(1); }
  const sp = $('#spool'); /* it lies over the bar and not in it: Windows would work out the drag area again at every turn */
   if (sp && S.framed && pulse > .02) { sp.a = ((sp.a || 0) + dt * (.06 + pulse * .3)) % 360; sp.style.transform = `rotate(${sp.a.toFixed(0)}deg)`; }
}
const wait = ms => new Promise(r => setTimeout(r, ms)), picture = () => new Promise(r => { const t = setTimeout(r, 300); requestAnimationFrame(() => { clearTimeout(t); r(); }); });
let recWas = false;
async function loop() {
  let last = performance.now();
  for (;;) {
    const t0 = performance.now();
    try {
      const eq = eqG && page === 'voice', seen = want && want.done ? want : null; /* a click that was answered before this look at the engine */
      T = await api('tick', document.hidden ? -1 : eq ? chan : S.status.out1 && S.status.out1.state === 'on' && !S.strips[2].routeA ? S.strips.length + 1 : S.strips.length);
      for (const e of T.ev) toast(e.text, e.kind);
      if (!document.hidden) {
        await picture();
        const now = performance.now(), dt = Math.min(160, now - last); last = now;
        meters(); drawAmbient(now); drawLcd(now, dt); moveThings(now, dt);
        for (const k in padEls) { const v = T.p[k], e = padEls[k]; if ((v != null) !== !!e.on) { e.on = v != null; e.classList.toggle('on', e.on); } if (v != null) (e.bar || (e.bar = e.querySelector('.laser'))).style.transform = `scaleX(${v})`; }
        if (seen && want === seen) want = null;
        const sig = `${nowId()}|${T.now ? T.now.pos : ''}`; if (sig !== playSig || want) { playSig = sig; paintPlay(); }
        recLive && recLive();
        { const b = $('#transport').firstChild; b && b.classList.toggle('busy', !!T.now || Object.keys(T.p).length > 0); }
        if (S.framed) { const e = $('#bar .say'), on = Object.keys(T.p), p = S.pads[on[on.length - 1]]; e && setText(e, !S.power ? 'Switched off' : T.rec != null ? `${T.paused ? 'Paused' : 'Recording'} ${mmss(T.rec)}` : p ? p.name : T.now ? T.now.name : S.voice !== 'off' ? S.voices[S.voice].label : ''); }
        if (waveDraw && !dragging) waveDraw();
        const rec = T.rec != null;
        if (rec !== recWas) { recWas = rec; drawTransport(); if (page === 'takes' || page === 'cables') await refresh(); }
      }
      if (T.rev !== S.rev && !dragging && !$('#modal').firstChild) await refresh();
    } catch (e) { if (!(e instanceof Oops)) console.error(e); await wait(400); }
    await wait(Math.max(4, (document.hidden ? 1000 : away() ? 140 : 32) - (performance.now() - t0)));
  }
}

/* ------------------------------------------------------------------ start */
addEventListener('dragover', e => { e.preventDefault(); if (!moving) document.body.classList.add('dropping'); });
addEventListener('dragleave', e => { if (!e.relatedTarget) document.body.classList.remove('dropping'); });
addEventListener('drop', e => { e.preventDefault(); document.body.classList.remove('dropping'); if (!moving && e.dataTransfer.files.length) addFiles([...e.dataTransfer.files]); });
addEventListener('contextmenu', e => { if (!e.target.matches('input')) e.preventDefault(); });
$('#file').accept = 'audio/*,video/*,.' + 'opus flac m4a m4b ogg oga aac adts wma ac3 eac3 amr aif aiff caf au snd voc w64 rf64 mka mkv webm weba flv ts mpg 3gp mp2 wv ape tta dts dsf gsm'.split(' ').join(',.'); $('#file').addEventListener('change', e => addFiles([...e.target.files], pickKey));
const isText = e => e.target.matches && e.target.matches('input.text');
addEventListener('focusin', e => isText(e) && inOrder('typing', true).catch(() => {})); addEventListener('focusout', e => isText(e) && inOrder('typing', false).catch(() => {}));
addEventListener('blur', () => { S && inOrder('typing', false).catch(() => {}); }); addEventListener('focus', () => { const a = document.activeElement; a && a.matches('input.text') && inOrder('typing', true).catch(() => {}); });
{ let n = 0; const note = t => { if (n++ < 30 && link.up) api('log', t).catch(() => {}); }; /* what goes wrong on the page ends up in the log file too */
  addEventListener('error', e => note(`${e.message} at ${e.lineno}:${e.colno}`)); addEventListener('unhandledrejection', e => { if (!(e.reason instanceof Oops)) note(`promise: ${e.reason && (e.reason.stack || e.reason)}`); }); const o = console.error; console.error = (...a) => { note(a.map(x => x && x.stack || x).join(' ')); o(...a); }; }
async function start() {
  try { await load(); } catch (e) { $('#lost p').textContent = `OSP could not start: ${e.message}`; $('#lost').hidden = false; return; }
  if (PAGES.some(p => p[0] === S.at.page)) page = S.at.page; if (['simple', 'studio'].includes(S.at.view)) view = S.at.view; /* where it was before the window was hidden */
  tint(); drawBar(); drawAll(); loop(); new ResizeObserver(() => { holes = null; amb = null; }).observe($('#page'));
  document.body.classList.add('ready');
  if (S.notice) toast(S.notice, 'error');
  if (S.first_run) wizard(); else if (S.ask_cable && S.cable !== 'on') addCable(); else askOld();
  document.addEventListener('visibilitychange', () => { askOld(); if (document.hidden) api('rest', { page, view, busy: !!$('#modal').firstChild }).catch(() => {}); }); /* questions wait next to the clock until somebody looks */
}
{ const k = new URLSearchParams(location.search).get('k'); if (k) { sessionStorage.k = k; history.replaceState(null, '', '/'); } }
let veil = 0;
link.hello = () => ({ token: sessionStorage.k });
link.onup = () => { clearTimeout(veil); $('#lost').hidden = true; if (!start.done) { start.done = true; start(); } else { about = null; act(refresh); } };
link.ondown = () => { veil = setTimeout(() => { $('#lost').hidden = false; }, 700); };
link.onrefuse = () => { $('#lost p').textContent = 'This page belongs to an OSP that is closed. Close this window and start OSP again.'; $('#lost').hidden = false; };
connect();
