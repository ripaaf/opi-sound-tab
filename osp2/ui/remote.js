'use strict';
/* OSP on another device. It may only do what server.py lists under REMOTE. */
let S = null, T = null, about = null, tab = 'pads', bank = null, busy = false, held = 0, padEls = {}, rows = [];
const me = Math.random().toString(36).slice(2, 12), store = { get: () => { try { return localStorage.osp; } catch { return null; } }, set: v => { try { v ? localStorage.osp = v : localStorage.removeItem('osp'); } catch { /* private window: it asks for the PIN next time */ } } };
const calm = () => S && S.motion === 'calm' || matchMedia('(prefers-reduced-motion: reduce)').matches, buzz = ms => { try { navigator.vibrate && navigator.vibrate(ms); } catch { /* no motor */ } };
const wait = ms => new Promise(r => setTimeout(r, ms));

/* ---- moves that come faster than the network: only the newest per control is sent */
const pend = new Map(); let sending = false;
function mix(scope, i, name, v) {
  pend.set(`${scope}|${i}|${name}`, [scope, i, name, v]); if (sending) return; sending = true;
  (async () => { try { while (pend.size) { const [k, a] = pend.entries().next().value; pend.delete(k); await api('mix', ...a); } } catch (e) { pend.clear(); toast(e.message, 'error'); } sending = false; })();
}
async function refresh() {
  if (busy) return; busy = true;
  try { about = about || await api('about'); S = await api('remote_state'); S.soft = T ? T.soft : -1; if (bank == null || !S.banks[bank]) bank = S.bank; wear(S.theme); document.documentElement.classList.toggle('calm', calm()); draw(); } finally { busy = false; }
}
function draw() {
  drawTop();
  const old = [...document.querySelectorAll('.pane')].map(p => p.scrollTop);
  $('#panes').replaceChildren(...[['pads', pads()], ['voice', voice()], ['mix', mixer()]].map(([k, kids]) => h('section.pane' + (k === tab ? '.open' : ''), { 'data-k': k }, kids)));
  document.querySelectorAll('.pane').forEach((p, i) => { p.scrollTop = old[i] || 0; });
  drawNav();
}
function drawNav() {
  const box = $('#nav');
  if (!box.firstChild) box.append(h('i.here'), ...[['pads', 'Pads'], ['voice', 'Voice'], ['mix', 'Mixer']].map(([k, t]) => h('button.tab', { type: 'button', role: 'tab', 'data-k': k, onclick: () => { tab = k; document.querySelectorAll('.pane').forEach(p => p.classList.toggle('open', p.dataset.k === k)); drawNav(); } }, icon(k), t)));
  for (const b of box.querySelectorAll('.tab')) b.setAttribute('aria-selected', String(b.dataset.k === tab));
  const b = box.querySelector('[aria-selected=true]'), i = box.firstChild; i.style.transform = `translateX(${b.offsetLeft}px)`; i.style.width = `${b.offsetWidth}px`;
}
function drawTop() {
  const mic = S.strips[0], rec = T && T.rec != null, k = (i, t, label, fn, cls = '') => h('button.tkey' + cls, { type: 'button', 'aria-label': label, onclick: () => { buzz(12); fn(); } }, icon(i), h('span', {}, t));
  $('#transport').replaceChildren(k('stop', 'Stop', 'Stop all sounds', () => run('stop_all')),
    S.rec_on && k('rec', rec ? 'Finish' : 'Record', rec ? 'Finish recording' : 'Record', () => act(async () => { await api('record'); await refresh(); }), rec ? '.hot' : '') || '', S.rec_on && S.rec_keep && k('back', S.replay_sec % 60 ? `Last ${S.replay_sec}s` : `Last ${S.replay_sec / 60}m`, `Save the last ${span(S.replay_sec)}`, () => run('save_replay')) || '',
    k(mic.mute > .5 ? 'micoff' : 'mic', mic.mute > .5 ? 'Muted' : 'Mic on', mic.mute > .5 ? 'Unmute the mic' : 'Mute the mic', () => { mic.mute = mic.mute > .5 ? 0 : 1; mix('strip', 0, 'mute', mic.mute); draw(); }, mic.mute > .5 ? '.hot' : '.live'),
    k('power', S.power ? 'On' : 'Off', S.power ? 'Switch OSP off' : 'Switch OSP on', () => act(async () => { await api('power', !S.power); await refresh(); }), S.power ? '.live.down' : ''));
}
function pads() {
  padEls = {};
  const keys = Object.keys(S.pads).filter(k => +k.split(':')[0] === bank).sort((a, b) => a.split(':')[1] - b.split(':')[1]);
  const grid = h('div', {}, keys.map(k => pad(k, S.pads[k])), h('button.slot.first', { type: 'button', onclick: () => { const f = $('#file'); f.value = ''; f.click(); } }, h('b', {}, '+'), 'Add sound')); grid.id = 'grid';
  return [!S.power ? h('.note.warn', {}, 'OSP is switched off on the computer.') : !S.out && h('.note.warn', {}, 'No output is connected on the computer.'),
    h('.banks', { role: 'group', 'aria-label': 'Banks' }, S.banks.map((b, i) => h('button.bank' + (Object.keys(S.pads).some(k => k.startsWith(i + ':')) ? '.has' : ''), { type: 'button', 'aria-pressed': String(i === bank), onclick: () => { bank = i; draw(); } }, b))), grid];
}
function pad(key, p) {
  let id = null, x = 0, y = 0;
  const go = down => act(() => inOrder('play', key, down)), hold = p.mode === 'hold';
  const press = e => { buzz(16); if (!calm()) { const r = el.getBoundingClientRect(), o = h('i.ripple', { style: { left: (e.clientX || r.x + r.width / 2) - r.left + 'px', top: (e.clientY || r.y + r.height / 2) - r.top + 'px' } }); body.append(o); setTimeout(() => o.remove(), 620); } go(true); };
  const end = e => { if (id !== e.pointerId) return; id = null; if (hold) { held--; go(false); } else if (e.type === 'pointerup' && Math.hypot(e.clientX - x, e.clientY - y) < 14 && e.pointerType === 'touch') press(e); };
  /* a finger may want to scroll, so touch plays when it lifts, unless the pad has to be held */
  const body = h('button.body', { type: 'button', 'aria-label': `Play ${p.name}`, onpointerdown: e => { if (e.button) return; id = e.pointerId; x = e.clientX; y = e.clientY; if (hold) { held++; body.setPointerCapture(id); press(e); } else if (e.pointerType !== 'touch') press(e); }, onpointerup: end, onpointercancel: end, oncontextmenu: e => e.preventDefault(),
    onkeydown: e => { if ((e.key === 'Enter' || e.key === ' ') && !e.repeat) { e.preventDefault(); press(e); } }, onkeyup: e => { if (hold && (e.key === ' ' || e.key === 'Enter')) go(false); } }, h('.sticker', {}, h('span', {}, p.name)), h('.cap', {}, p.loop ? icon('loop') : hold ? icon('hold') : ''), h('.win', {}, h('.disc'), h('.shutter')), h('.laser'));
  if (hold) body.style.touchAction = 'none';
  const el = padEls[key] = h(`.pad.k${p.color}` + (p.missing ? '.miss' : ''), {}, body); el.bar = body.lastChild; return el;
}
const TONE_ICON = { isolation: 'iso', natural: 'leaf', broadcast: 'tower', stream: 'screen', soft: 'moon', raw: 'sine' };
function voice() {
  const pick = k => act(async () => { buzz(12); await api('set_voice', k); await refresh(); }), tile = k => h('button.vo', { type: 'button', 'aria-pressed': String(S.voice === k), onclick: () => pick(k) }, h('i', { style: { '--i': k.length } }, h('span', {}, print(k, about.voices[k].p))), h('b', {}, about.voices[k].label));
  const groups = [...new Set(Object.values(about.voices).map(v => v.group))].filter(Boolean);
  return [h('.vox', {}, tile('off'), S.voice !== 'off' && tile(S.voice)), groups.flatMap(g => [h('h2', {}, g), h('.vox', {}, Object.keys(about.voices).filter(k => about.voices[k].group === g).map(tile))]),
    h('h2', {}, 'Mic sound'), h('.tones', {}, Object.entries(about.tones).map(([k, t]) => h('button.tone', { type: 'button', 'aria-pressed': String(S.tone === k), onclick: () => act(async () => { await api('set_tone', k); await refresh(); }) }, h('b', {}, icon(TONE_ICON[k]), t.label))))];
}
function mixer() {
  rows = [];
  const row = (scope, x, name, o) => {
    const out = h('output'), r = h('input', { type: 'range', min: 0, max: 1, step: .004, value: fT(x.gain), 'aria-label': `${name} volume` }), say = () => { out.textContent = x.gain <= -59.900 ? 'Off' : FMT.db(x.gain); };
    r.addEventListener('input', () => { x.gain = +fV(+r.value).toFixed(1); if (Math.abs(x.gain) < .5) x.gain = 0; say(); mix(scope, x.i, 'gain', x.gain); });
    r.addEventListener('pointerdown', () => { held++; const up = () => { held--; removeEventListener('pointerup', up); removeEventListener('pointercancel', up); }; addEventListener('pointerup', up); addEventListener('pointercancel', up); });
    say(); rows.push({ r, o, v: 0 });
    return h('.fd', {}, h('div', { style: { 'min-width': 0, overflow: 'hidden', 'text-overflow': 'ellipsis', 'white-space': 'nowrap' } }, h('b', {}, name), out), h('button.mu', { type: 'button', 'aria-pressed': String(x.mute > .5), onclick: e => { x.mute = x.mute > .5 ? 0 : 1; e.currentTarget.setAttribute('aria-pressed', x.mute > .5); mix(scope, x.i, 'mute', x.mute); if (scope === 'strip' && x.i === 0) drawTop(); } }, 'Mute'), r);
  };
  const talk = S.ptt && h('button', { type: 'button', id: 'talk', onpointerdown: e => { e.currentTarget.setPointerCapture(e.pointerId); e.currentTarget.classList.add('on'); held++; buzz(20); act(() => inOrder('talk', true)); }, onpointerup: e => off(e), onpointercancel: e => off(e), oncontextmenu: e => e.preventDefault() }, 'Hold to talk'), off = e => { if (!e.currentTarget.classList.contains('on')) return; e.currentTarget.classList.remove('on'); held--; act(() => inOrder('talk', false)); };
  const sc = Object.entries(S.scenes);
  return [talk, h('h2', {}, 'Sources'), S.strips.map(x => row('strip', x, x.name, x.i * 5 + 1)), h('h2', {}, 'Outputs'), S.buses.map(x => row('bus', x, x.name.replace(/^[A-F] /, ''), about.in_strip.length * 5 + 5 + x.i * 4)),
    sc.length ? [h('h2', {}, 'Scenes'), h('.scenes', {}, sc.map(([i, n]) => btn(n, () => act(async () => { await api('load_scene', i); await refresh(); toast(`Loaded ${n}`, 'ok'); }))))] : ''];
}
let recWas = false;
async function loop() {
  const bar = h('i'), a = h('span'), b = h('span.num'); $('#now').replaceChildren(a, b, bar);
  for (;;) {
    const t0 = performance.now();
    try {
      T = await api('tick', -1, me);
      if (S && !document.hidden) {
        const on = Object.keys(T.p), last = S.pads[on[on.length - 1]], at = last ? T.p[on[on.length - 1]] : 0;
        for (const k in padEls) { const v = T.p[k], e = padEls[k]; if ((v != null) !== !!e.on) { e.on = v != null; e.classList.toggle('on', e.on); } if (v != null) e.bar.style.transform = `scaleX(${v})`; }
        setText(a, !S.power ? 'Switched off' : last ? last.name : S.voice !== 'off' ? about.voices[S.voice].label : 'Ready'); setText(b, T.rec != null ? `REC ${mmss(T.rec)}` : on.length > 1 ? `${on.length} playing` : ''); bar.style.transform = `scaleX(${at})`;
        for (const x of rows) { const v = Math.max(mT(T.m[x.o]), mT(T.m[x.o + 1]), x.v - .05); if (Math.abs(v - x.v) > .004) x.r.style.setProperty('--v', v.toFixed(3)); x.v = v; }
        if ((T.rec != null) !== recWas) { recWas = T.rec != null; drawTop(); }
      }
      for (const e of T.ev) toast(e.text, e.kind);
      if (S && (T.rev !== S.rev || T.soft !== S.soft) && !held && !sending) { await refresh(); S.soft = T.soft; }
    } catch (e) { await wait(500); }
    await wait(Math.max(10, (document.hidden ? 1500 : 70) - (performance.now() - t0)));
  }
}

/* ---- the PIN, once per device */
let pin = (location.hash.match(/^#(\d{6})$/) || [])[1] || '', started = false;
function gate(why) {
  const g = $('#gate'), inp = h('input', { inputmode: 'numeric', autocomplete: 'off', maxlength: 7, 'aria-label': 'PIN', placeholder: '000000' }), say = h('p', { role: 'alert' }, why || '');
  const go = () => { pin = inp.value.replace(/\D/g, ''); if (pin.length !== 6) { say.textContent = 'The PIN has 6 numbers.'; return; } link.stop = false; link.tries = 0; connect(); };
  inp.addEventListener('input', () => { if (inp.value.replace(/\D/g, '').length === 6) go(); });
  g.replaceChildren(h('div', {}, h('h1', {}, 'Type the PIN from your computer'), h('p.dim', {}, 'In OSP on the computer, open Setup and look for "Control from other devices".'), inp, say, btn('Connect', go, 'go'))); g.hidden = false; g.onsubmit = e => { e.preventDefault(); go(); }; inp.focus();
}
let veil = 0;
if (pin) history.replaceState(null, '', '/');
link.hello = () => pin ? { pin } : { token: store.get() || '' };
link.onup = m => { clearTimeout(veil); if (m.token) store.set(m.token); pin = ''; $('#gate').hidden = true; $('#lost').hidden = true; about = null; refresh().then(() => { if (!started) { started = true; loop(); } }).catch(e => toast(e.message, 'error')); };
link.ondown = () => { veil = setTimeout(() => { $('#lost').hidden = false; }, 900); };
link.onrefuse = m => { if (!pin) store.set(null); $('#lost').hidden = true; clearTimeout(veil); const was = pin; pin = ''; if (was && store.get()) { link.stop = false; return connect(); } gate(m.why); };
$('#file').addEventListener('change', async e => { let n = 0; const l = [...e.target.files]; if (l.length) toast(l.length > 1 ? `Sending ${l.length} sounds` : 'Sending the sound'); for (const f of l) try { await upload(f, bank, null); n++; } catch (x) { toast(x.message, 'error'); } if (n) toast(n > 1 ? `${n} sounds added` : 'Sound added', 'ok'); await act(refresh); });
addEventListener('resize', () => S && drawNav());
if (pin || store.get()) connect(); else gate();
