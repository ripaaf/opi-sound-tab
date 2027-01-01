"""Logic tests without devices, in a temporary folder. Run: python tests/test_app.py"""
import json
import os
import sys
import tempfile
import threading
import time
from pathlib import Path

import numpy as np
import soundfile as sf

sys.path.insert(0, str(Path(__file__).parent.parent))
from osp2 import library
from osp2.app import App, AppError, Bridge
from osp2.engine import IN_STRIP, SR, STRIPS, Engine

tmp = Path(tempfile.mkdtemp())
old = tmp / 'old'
old.mkdir()
tone = np.repeat((.5 * np.sin(np.arange(SR) * .05))[:, None], 2, 1)
sf.write(old / 'boom.wav', tone, SR)
sf.write(old / 'boom copy.wav', tone, SR)
sf.write(old / 'other_sound.wav', tone * .1, 44100)
(old / 'mappings.json').write_text(json.dumps({
    'j': {'path': str(old / 'boom.wav'), 'name': 'boom.wav (missing) (missing)'},
    'ctrl+alt+1': {'path': str(old / 'gone.mp3'), 'name': 'gone.mp3'}}))
library.OLD_DIR = old


def new(root):
    e = Engine(start=False)
    e.select = lambda kind, idx, want: e.status.__setitem__((kind, idx), {'state': 'on' if want else 'off', 'error': '', 'name': 'fake'}) or e.status[kind, idx]
    return App(root, e, hotkeys=False)


def fails(fn, *a):
    try:
        fn(*a)
    except (AppError, ValueError) as e:
        return str(e)
    raise AssertionError(f'{fn.__name__}{a} should have failed')


a = new(tmp / 'new')
p = a._lib.pads
assert [(x['name'], x['hotkey']) for x in p.values()] == [('boom', 'j'), ('gone', 'ctrl+alt+1'), ('other sound', '')], p
assert a.state()['pads']['0:1']['missing'] and not a.state()['pads']['0:0']['missing']
assert (old / 'boom.wav').exists()
print('ok   migration keeps hotkeys, cleans "(missing)", finds unassigned files, skips copies')

assert 'not a key' in fails(a.update_pad, '0:0', {'hotkey': 'foo+zzz'}) and p['0:0']['hotkey'] == 'j'
assert 'already plays' in fails(a.update_pad, '0:2', {'hotkey': 'J'})
assert 'already used' in fails(a.update_pad, '0:2', {'hotkey': 'ctrl+shift+x'})
assert 'missing' in fails(a.play, '0:1') and 'No output' in fails(a.play, '0:0')
print('ok   bad, duplicate and missing cases are refused with a reason')

a.set_device('out', 0, 'default')
z = np.zeros((12800, 2), np.float32)
n = lambda: len(a._e.voices())
hk = a._hot
hk.trust = True
press = lambda c, d=True, pad=False: (hk.handle(d, c, pad, 'x'), time.sleep(.01))
a.update_pad('0:0', {'mode': 'overlap'})  # so every accepted press can be counted
press(36); press(36); press(36)
assert n() == 1
press(36, False); press(36); press(36, False)
assert n() == 2
press(29); press(36); press(36, False); press(29, False)
assert n() == 2
press(17); press(36); press(36, False); press(17, False)
assert n() == 3
press(29); press(42); press(45); press(45, False); press(42, False); press(29, False)
assert n() == 0
from types import SimpleNamespace
from osp2.hotkeys import Hotkeys
got2 = []; hot2 = Hotkeys(lambda t, d: got2.append((t, d))); hot2.trust = True; hot2.bind([('f13', 'x')])
for ev in ('down', 'up'):
    hot2._event(SimpleNamespace(event_type=ev, scan_code=-124, is_keypad=False, name='f13'))
time.sleep(.2); assert got2 == [('x', True), ('x', False)], got2
print('ok   hotkeys: overlap, no key repeat, modifiers respected, W held is fine, stop-all key')

for mode, want in (('toggle', [1, 1, 0, 0]), ('hold', [1, 0, 1, 0]), ('once', [1, 1, 1, 1]), ('restart', [1, 1, 1, 1]), ('overlap', [1, 1, 2, 2])):
    a.update_pad('0:0', {'mode': mode}); a.stop_all(); a._e.test(z)
    got = []
    for d in (True, False) * 2:
        press(36, d); got.append(n())
    assert got == want, (mode, got)
a.update_pad('0:0', {'loop': True}); a.stop_all(); a._e.test(z)
a.play('0:0'); a.play('0:0')
assert n() == 0
# hammering a pad from the page and a hotkey while the screen refreshes must leave one voice, even with a long fade out
a.update_pad('0:0', {'mode': 'once', 'loop': False, 'fade_out': 2}); a.stop_all(); a._e.test(z)
go = [True]; real = a._e.voices
def slow(): v = real(); time.sleep(.002); return v
def refresh():
    while go[0]: a.tick()
a._e.voices = slow; ts = [threading.Thread(target=refresh)] + [threading.Thread(target=lambda: [a.play('0:0') for _ in range(60)]) for _ in range(2)]
for t in ts: t.start()
for t in ts[1:]: t.join()
go[0] = False; ts[0].join(); a._e.voices = real; a._e.test(z)
assert n() == 1 and len(a._voices_of('0:0')) == 1, (n(), a._voices)
a.update_pad('0:0', {'fade_out': 0})
from osp2.library import clean_pad
assert clean_pad({'mode': 'evil'})['mode'] == 'once'
print('ok   modes: toggle, hold, once never doubles, overlap, and loops can always be stopped')

a.power(False); press(36); press(36, False)
assert n() == 0 and 'switched off' in fails(a.play, '0:0')
a.power(True)
b = Bridge(a)
assert not b.call('_close')['ok'] and not b.call('nope')['ok'] and not b.call('__init__')['ok'] and b.call('tick', [3])['ok']
json.dumps([b.call('state'), b.call('tick', [0]), b.call('waveform', ['0:0'])])
print('ok   power off silences hotkeys, the page can only reach public commands')

a.update_pad('0:0', {'gain': 'NaN', 'speed': 99, 'mode': 'evil', 'start': None, 'file': '../../x'})
assert p['0:0']['gain'] == 0 and p['0:0']['speed'] == 4 and p['0:0']['mode'] == 'once' and p['0:0']['file'] == 'boom.wav'
a.move_pad('0:0', '1:5'); assert '1:5' in p and '0:0' not in p and p['1:5']['hotkey'] == 'j'
a.move_pad('1:5', '0:2'); assert p['0:2']['name'] == 'boom' and p['1:5']['name'] == 'other sound'
gone = a.delete_pad('0:2'); assert not (a._lib.sounds / 'boom.wav').exists()
a.restore_pad('0:2', gone); assert p['0:2']['hotkey'] == 'j' and (a._lib.sounds / 'boom.wav').exists()
(tmp / 'bad.mp3').write_text('not audio')
r = a._add_many([tmp / 'bad.mp3', old / 'boom.wav'], 0)
assert len(r['added']) == 1 and 'not a sound file' in r['errors'][0] and not list(a._lib.sounds.glob('bad*'))
print('ok   edit, move, swap, delete with undo, unreadable files refused')

import base64
raw = (old / 'other_sound.wav').read_bytes()
for i in range(0, len(raw), 40000):
    k = a.upload('u1', '<img src=x onerror=1>.wav', base64.b64encode(raw[i:i + 40000]).decode(), i + 40000 >= len(raw), 3)
assert k.startswith('3:') and a._lib.path(p[k]).read_bytes() == raw and '<' not in p[k]['file']
print('ok   drag and drop upload is byte-exact, odd names are safe')

from osp2.presets import GROUPS, TONES, VOICES
mic = lambda x: x.state()['strips'][0]
assert mic(a)['iso_on'] == 1 and a.state()['tone'] == 'isolation'
for k in TONES: a.set_tone(k); assert all(abs(mic(a)[n] - v) < 1e-3 for n, v in TONES[k]['p'].items()), k
for k in VOICES:
    a.set_voice(k)
    assert all(abs(mic(a)[n] - v) < 1e-3 for n, v in VOICES[k]['p'].items()) and all(a._e.info['strip'][n]['min'] <= v <= a._e.info['strip'][n]['max'] for n, v in VOICES[k]['p'].items()), k
assert len(VOICES) == 1 + sum(map(len, GROUPS.values())) and len({v['label'] for v in VOICES.values()}) == len(VOICES)
a.set_voice('softgirl'); a.set_voice('off'); assert not mic(a)['human'] and mic(a)['expr'] == 1 and not mic(a)['aim']
def upgraded(tone, **mic_):  # settings from version 2.5
    r = tmp / f'up{time.time_ns()}'; r.mkdir(); u = new(r); u._lib.save(); s = u._lib.settings; s.pop('isolation'); s['tone'] = tone
    for k in ('iso_on', 'iso', 'human', 'aim'): s['strips']['mic'].pop(k, None)
    s['strips']['mic'].update({'trim': 6.9, 'nr': 24, 'nr_on': 1, 'eq1g': 0, 'eq2f': 260, 'eq2g': -1.5, 'eq3g': 0, 'eq4g': 0, 'eq5f': 4500, 'eq5g': 1.5, 'eq6f': 11000, 'eq6g': 1.5, 'ds': .35, 'comp_thr': -20, 'comp_ratio': 2.2, 'comp_make': 3, **mic_})
    u._isolate(); u._push_all(); return u
u = upgraded('natural'); assert u.state()['tone'] == 'isolation' and mic(u)['iso_on'] == 1 and mic(u)['trim'] == 6.9 and not mic(u)['nr_on'] and mic(u)['eq6g'] == 2
u.set_tone('natural'); u._isolate(); assert u.state()['tone'] == 'natural' and mic(u)['room'] == .16 and mic(u)['iso'] == 0  # only once
u = upgraded('natural', eq2g=-9); assert mic(u)['iso_on'] == 1 and mic(u)['eq2g'] == -9  # own changes stay
u = upgraded('broadcast'); assert u.state()['tone'] == 'broadcast' and not mic(u)['iso_on']
print('ok   every mic sound and voice sets what it promises, voice isolation is the standard, old settings move over once')
a.set_voice('off'); a.set_voice_key('robot', 'F13'); a.set_voice_key('softgirl', 'ctrl+f14')
assert a.state()['voice_keys'] == {'robot': 'f13', 'softgirl': 'ctrl+f14'} and 'switches to the voice' in fails(a.update_pad, '1:5', {'hotkey': 'f13'}) and 'switches to' in fails(a.set_voice_key, 'child', 'f13')
assert 'already plays' in fails(a.set_voice_key, 'child', 'j') and 'already used' in fails(a.set_voice_key, 'child', 'ctrl+shift+x') and 'Unknown' in fails(a.set_voice_key, 'nobody', 'f15')
code = __import__('keyboard').key_to_scan_codes('f13')[0]; got = []
for _ in range(2): press(code); got.append(a.state()['voice']); press(code, False); got.append(a.state()['voice'])
assert got == ['robot', 'robot', 'off', 'off'], got  # once to switch, again to go back
a.set_voice_key('robot', 'f13'); a.set_voice_key('robot', ''); press(code); press(code, False); assert a.state()['voice'] == 'off' and 'robot' not in a.state()['voice_keys']
a.set_voice_key('softgirl', '')
box = []; w = threading.Thread(target=lambda: box.append(a.learn_key())); w.start(); time.sleep(.1); a.cancel_learn(); w.join(2); assert box == [None]  # closing the dialog ends the waiting
a.rest({'page': 'cables', 'view': 'studio', 'busy': 1}); assert a.about()['at'] == {'page': 'cables', 'view': 'studio', 'busy': True} and fails(a.rest, 7)
a.tick(-1); a._say('old news'); a._say('a problem', 'error'); a._events[:] = [(n, e, t - 90) for n, e, t in a._events]; a._say('fresh')  # nobody looked for a while
assert [e['text'] for e in a.tick(-1)['ev']] == ['a problem', 'fresh']
assert a.state()['share'] is False; a.pref('share', True); assert a._e.share and a.state()['share']; a.pref('share', False); assert not a._e.share and fails(a.pref, 'share', 'x')
a.pref('vox_open', ['People']); assert a.state()['vox_open'] == ['People'] and fails(a.pref, 'vox_open', 'x')
print('ok   voice hotkeys: switch, back, no doubles, removable')
a.set('strip', 0, 'gain', -7); a.set_tone('broadcast'); a.set_voice('demon'); a.save_scene(1, 'Live')
a.set('strip', 0, 'gain', 3); a.set_voice('off'); a.load_scene(1)
a.save_scene(2, 'Bye'); a.delete_scene(2); assert list(a.state()['scenes']) == ['1'] and 'empty' in fails(a.load_scene, 2) and 'empty' in fails(a.delete_scene, 2)
a.undo_delete_scene(2); assert a.state()['scenes']['2'] == 'Bye'; a.delete_scene(2)
assert a.state()['strips'][0]['gain'] == -7 and a.state()['voice'] == 'demon' and a.state()['strips'][0]['pitch'] == -8
a.backup(str(tmp / 'x.osp2'))
c = new(tmp / 'third'); [c.delete_pad(k) for k in list(c._lib.pads)]
assert c.restore(str(tmp / 'x.osp2')) == len(p) and c._lib.pads == p and c.state()['strips'][0]['gain'] == -7
assert not c.state()['pads']['0:2']['missing']
assert 'not an OSP backup' in fails(c.restore, str(tmp / 'bad.mp3'))
f = c._lib.path(c._lib.pads['0:2']); mine = b'mine' + f.read_bytes(); c._drop(f.name); f.write_bytes(mine)
c._s['power'] = False; c.restore(str(tmp / 'x.osp2'))
assert c._s['power'] is False and f.read_bytes() != mine and any(x.read_bytes() == mine for x in (c._lib.root / 'removed').iterdir())
print('ok   scenes, full backup and restore')

# ---- pads: the setting for all pads
b = new(tmp / 'again'); bk = b.add_sound_path(old / 'boom.wav'); b.set_device('out', 0, 'default')
m = lambda: len(b._voices_of(bk))
for want, setting in (((1, 1, 1), 'restart'), ((1, 0, 1), 'toggle'), ((1, 2, 3), 'overlap')):
    b.pref('again', setting); b.stop_all(); b._e.test(z); got = []
    for _ in want:
        b.play(bk); b._e.test(np.zeros((1280, 2), np.float32)); got.append(m())
    assert tuple(got) == want, (setting, got)
b.pref('again_max', 4); [(b.play(bk), b._e.test(np.zeros((128, 2), np.float32))) for _ in range(9)]; b._e.test(np.zeros((1280, 2), np.float32))
assert m() == 4 and len(b._e.voices()) == 4, m()
b.update_pad(bk, {'mode': 'restart'}); b.play(bk); b._e.test(np.zeros((1280, 2), np.float32)); assert m() == 1  # a pad's own choice wins
b2 = b.add_sound_path(old / 'other_sound.wav'); b.pref('one', True); b.play(b2); b._e.test(z[:6400]); assert m() == 0 and len(b._voices_of(b2)) == 1
for bad in (('again', 'x'), ('replay_sec', 4), ('replay_sec', 301), ('rec_fmt', 'exe'), ('nope', 1)): assert 'Unknown' in fails(b.pref, *bad)
print('ok   pressing a playing pad: start over, overlap with a limit, stop, one at a time')

# ---- recordings. The engine is stepped by hand, so every length is exact
rng = np.random.default_rng(1); sec = lambda k, lev=.1: b._e.test((rng.standard_normal((int(SR * k) // 128 * 128, 2)) * lev).astype(np.float32))
b.set_tone('raw'); b.pref('one', False); b.stop_all(); b._e.test(z); b.set('global', 0, 'tap0', 4)  # the raw mic, so what went in must come out
def rec(k, **o):
    for name, v in o.items(): b.pref(name, v)
    b.record(True); sec(k); time.sleep(.25); return b.record(False)
take = lambda f: sf.read(str(b._lib.takes / f))
import soundfile as sf
b.pref('replay_sec', 5); assert b._e.tap_have(0) == 0
sec(2); x, _ = take(rec(3, rec_pre=5)); assert abs(len(x) / SR - 5) < .02, len(x) / SR
sec(9); assert b._e.tap_have(0) / SR > 9; x, _ = take(b.save_replay()); assert abs(len(x) / SR - 5) < .01 and np.abs(x[:4800]).max() > .05
for fmt, big in (('wav', 6 * SR), ('flac', 6 * SR), ('mp3', 24000)):
    f = rec(4, rec_pre=0, rec_fmt=fmt); x, r8 = take(f); size = (b._lib.takes / f).stat().st_size / (len(x) / SR)
    assert f.endswith(fmt) and r8 == SR and abs(len(x) / SR - 4) < .1 and size < big * 1.05 and x.std() > .02, (f, len(x) / SR, size)
b.pref('rec_fmt', 'wav')
b.record(True); sec(1); time.sleep(.25); b.pause(); time.sleep(.15); sec(3); time.sleep(.25); assert b.tick()['paused']; b.pause(); sec(1); time.sleep(.25); x, _ = take(b.record(False)); assert abs(len(x) / SR - 2) < .15, len(x) / SR
b._s['rec_max'] = 1; b.record(True); [(sec(10), time.sleep(.15)) for _ in range(7)]; time.sleep(.3)
assert b._rec is None and b._lib.list_takes()[0]['sec'] == 60 and any('length you set' in e['text'] for _, e, _ in b._events); b._s['rec_max'] = 0
b.pref('replay_sec', 300); [sec(20) for _ in range(17)]; assert 300 <= b._e.tap_have(0) / SR <= 331; x, _ = take(b.save_replay()); assert abs(len(x) / SR - 300) < .01
b.pref('rec_keep', False); sec(2); assert b._e.tap_have(0) == 0 and b._e.tap_last(0, 5) is None and 'remember' in fails(b.save_replay)
x, _ = take(rec(1)); assert abs(len(x) / SR - 1) < .05 and b._e.tap_have(0) == 0
b.pref('rec_keep', True); assert b._e.tap_have(0) == 0; sec(1); assert b._e.tap_have(0) > 0
b.record(True); sec(1); time.sleep(.2); b.pref('rec_on', False); assert b._rec is None and b._e.tap_have(0) == 0 and 'off' in fails(b.record) and 'off' in fails(b.save_replay)
b.pref('rec_on', True); assert b.record(True) is None and b.record(False) is None and not any(t['sec'] == 0 for t in b._lib.list_takes())
b.record(True); sec(1); time.sleep(.2); b.power(False); assert b._rec is None and 'off' in fails(b.take_play, 'x.wav'); b.power(True)
print('ok   recording: seconds before, formats, pause, length limit, 5 minutes back, off means nothing is kept')

ten = b._lib.takes / 'ten.wav'; ramp = np.repeat(np.linspace(0, .5, 10 * SR, endpoint=False)[:, None], 2, 1); sf.write(str(ten), ramp, SR, 'PCM_24')
step = lambda k: b._e.test(np.zeros((int(SR * k) // 128 * 128, 2), np.float32))
b.take_play('ten.wav', 4); step(1); w = b.tick()['now']; assert w['id'] == 'take:ten.wav' and abs(w['pos'] - 5) < .1 and w['len'] == 10, w
b.take_rename('ten.wav', 'Tenth'); assert b.tick()['now']['id'] == 'take:Tenth.wav'
step(6); assert b.tick()['now'] is None
b.take_play('Tenth.wav', 2, 3); step(.5); assert b.tick()['now']; step(1); assert b.tick()['now'] is None
b.take_play('Tenth.wav'); step(.1); b.stop_preview(); assert b.tick()['now'] is None; step(.1); assert not b._e.voices()
import osp2.app as mod
from osp2.library import Library
b.take_play('Tenth.wav'); b.stop_preview(); step(.1); keep = Library.take_part; mod.Library.take_part = lambda s, n, at=0., frames=2 * SR: keep(s, n, at, min(frames, 2 * SR))  # pretend a part is 2 seconds
b.take_play('Tenth.wav'); seen = []
for _ in range(130): step(.1); time.sleep(.012); w = b.tick()['now']; seen.append(w and w['pos'])
mod.Library.take_part = keep; got = [v for v in seen if v]; assert max(got) > 9.5 and got == sorted(got) and seen[-1] is None, seen
f = b.take_cut('Tenth.wav', 2, 5); y, _ = take(f); assert abs(len(y) / SR - 3) < .001 and np.allclose(y, ramp[2 * SR:5 * SR], atol=1e-5)
g = b.take_delete(f); assert not (b._lib.takes / f).exists(); b.take_restore(g, f); assert np.array_equal(take(f)[0], y)
pk, _ = b._lib.take_peaks('Tenth.wav', 100); assert len(pk) == 100 and abs(pk[-1][1] - .5) < .01
b.set_device('out', 0, None); assert 'headphones' in fails(b.take_play, f) and 'headphones' in fails(b.preview, bk)
print('ok   playing recordings: position, seek, parts, rename while playing, cut is exact, undo delete')

a._lib.save(True); a.set('strip', 0, 'gain', -9); a._lib.save(True)
a._lib.file.write_text('{broken')
d = new(tmp / 'new')
assert d._lib.pads == p and 'backup' in d._lib.notice
print('ok   a damaged settings file is recovered from the backup')

# ---- sources and cables
q = new(tmp / 'cables')
rt = lambda x, i: tuple(int(x._s['strips'][n].get('route' + b, 0)) for n in [STRIPS[i]] for b in 'ABC')
i = q.add_source({'app': 'Game.exe', 'name': 'Game'})
j = q.add_source({'name': 'Mic 2 (USB)', 'api': 'WASAPI'})
assert (i, j) == (1, 2) and rt(q, 1) == rt(q, 3) == (0, 1, 0)
assert 'already' in fails(q.add_source, {'app': 'game.EXE', 'name': 'Game'})
q.set('strip', 3, 'routeB', .5); q.merge('C')
assert q._s['strips']['x2']['routeB'] == .5 and all(rt(q, k)[2] == 1 for k in (0, 1, 2, 3)) and rt(q, 4) == (0, 0, 0)
[q.add_source({'app': f'{n}.exe', 'name': n}) for n in 'abcdef']
assert 'in use' in fails(q.add_source, {'app': 'z.exe', 'name': 'z'})
q.remove_source(1)
assert rt(q, 1) == (0, 0, 0) and q._s['devices']['in1'] is None and q.add_source({'app': '*', 'name': 'Everything'}) == 1
assert 'extra source' in fails(q.set_device, 'in', 0, {'app': 'x.exe', 'name': 'x'})
q.default_cables(); assert rt(q, 0) == (0, 1, 0) and rt(q, 2) == (1, 1, 0) and rt(q, 3) == (0, 1, 0)
q.save_scene('0', 's'); sc = q._s['scenes']['0']
[sc['strips'].pop(n) for n in ('x2', 'x3', 'x4')]; sc['strips']['mic'].pop('routeR'); [sc['buses'].pop(b) for b in 'DEFR']; q.load_scene('0')  # a scene from before extra sources existed
assert set(q._s['strips']) == set(STRIPS)
assert q._s['strips']['mic']['routeR'] == 1 and set(q._s['buses']) == set('ABCDEFR')
print('ok   sources: add, merge, remove, old scenes')

# ---- more outputs, outputs as sources, and a recording that takes what is plugged in
q0, q = q, new(tmp / 'outs'); r = lambda x, i, b: x._s['strips'][STRIPS[i]].get('route' + b, 0)
assert q._s['globals']['tap0'] == 15 and r(q, 0, 'R') == r(q, 2, 'R') == 1
q.set('global', 0, 'tap0', 0)
dc = q.add_source({'app': 'Discord.exe', 'name': 'Discord'}); s = IN_STRIP[dc]
assert [r(q, s, b) for b in 'ABCR'] == [0, 0, 0, 1] and q._s['globals']['tap0'] == 15 and q.state()['chat'] == [s]  # the other people are recorded, and never hear themselves
q.merge('B'); assert not r(q, s, 'B'); q.default_cables(); assert [r(q, s, b) for b in 'ABR'] == [0, 0, 1]
q.set('global', 0, 'tap0', 1); q.set('strip', 0, 'routeR', 0); assert q._s['globals']['tap0'] == 1
q.set('strip', 0, 'routeR', 1); assert q._s['globals']['tap0'] == 15
cd = lambda n: {'name': f'CABLE-{n} Input (VB-Audio Cable {n})', 'api': 'WASAPI'}
q._s['devices']['out1'] = cd('C'); assert q.add_output(cd('D')) == 2 and q.add_output(cd('E')) == 3 and 'already' in fails(q.add_output, cd('E')) and 'already' in fails(q.add_output, cd('C'))
b = IN_STRIP[q.add_source({'bus': 'B', 'name': 'x'})]; assert q._want(b)['name'] == 'B Stream' and not any(r(q, b, x) for x in 'ABCDEFR')
assert 'already' in fails(q.add_source, {'bus': 'B', 'name': 'B Stream'}) and 'Unknown' in fails(q.set, 'strip', 99, 'nope', 1)
q.set('strip', b, 'routeC', 1); assert 'howl' in fails(q.set, 'strip', b, 'routeB', 1)
c = IN_STRIP[q.add_source({'bus': 'C', 'name': 'x'})]; assert 'howl' in fails(q.set, 'strip', c, 'routeB', 1)  # B > C > B
q.set('strip', c, 'routeD', 1); q.set('strip', c, 'routeR', 1)
far = IN_STRIP[q.add_source({'name': 'CABLE-C Output (VB-Audio Cable C)', 'api': 'WASAPI'})]; assert q._fed_by(far) == 1 and not r(q, far, 'B') and 'howl' in fails(q.set, 'strip', far, 'routeB', 1)
q.set('strip', far, 'routeC', 1)  # the user's own wish: cable C on into cable D
q._s['strips'][STRIPS[c]]['routeB'] = 1; q._no_loops(); assert r(q, c, 'D') == 1 and r(q, c, 'R') == 1 and not (r(q, c, 'B') and r(q, b, 'C'))
q.remove_output(2); assert q._s['devices']['out2'] is None and not any(w and w.get('bus') == 'C' for w in q._s['devices'].values()) and not any(r(q, i, 'C') for i in range(len(STRIPS)))
assert 'always stay' in fails(q.remove_output, 1); [q.add_output(cd(n)) for n in 'XYZ']; assert 'All six' in fails(q.add_output, cd('Q'))
k = q.add_source({'app': 'Song.exe', 'name': 'Song'}); q.remove_source(dc); i2 = q.add_source({'app': 'Song2.exe', 'name': 'Song2'}); assert i2 == 1
q._lib.save(True); q2 = new(tmp / 'outs')
assert [q2._s['strips']['line'].get('route' + x, 0) for x in 'ABCR'] == [0, 1, 0, 1]  # the first extra source used to jump into the headphones after a restart
assert q2._s['devices'] == q._s['devices'] and q2._s['strips'] == q._s['strips']
q = q0
print('ok   more outputs, output as source, loops are refused, calls only go to the recording')


class Windows:
    """Stands in for the Windows sound settings, so no real setting is touched."""
    def __init__(self, e, refuse=()):
        self.now = {('out', 'CABLE-D Input (VB D)'): [48000, 24], ('in', 'CABLE-D Output (VB D)'): [44100, 16], ('out', 'Speakers (R)'): [48000, 24]}
        self.e, self.refuse = e, refuse
        e.rename, e.format, e.rescan, e.busy, e.probe = self.rename, self.format, self.rescan, lambda *a: 0, lambda n: {'state': 'on'}
        e.select = lambda k, i, w: e.want.__setitem__((k, i), w) or e.status.__setitem__((k, i), {'state': 'on' if w else 'off', 'error': '', 'name': w['name'] if w else ''}) or e.status[k, i]
        self.rescan()

    def rename(self, kind, name, to=None):
        if to:
            if to in self.refuse:
                raise ValueError('refused')
            self.now[kind, to + name[name.rfind(' ('):]] = self.now.pop((kind, name))
            return to
        assert (kind, name) in self.now
        return name[:name.rfind(' (')]

    def format(self, kind, name, rate=0, bits=0):
        if rate:
            self.now[kind, name] = [rate, bits]
        return self.now[kind, name] + [2]

    def rescan(self):
        self.e.devices = {k: [{'name': n, 'api': 'WASAPI', 'rate': f[0]} for (kk, n), f in self.now.items() if kk == k] for k in ('in', 'out')}
        for key, want in self.e.want.items():  # the real one reopens every device
            if key[0] == 'out' and isinstance(want, dict):
                self.e.select(*key, want)


w = Windows(q._e); before = {k: list(v) for k, v in w.now.items()}
def measured(bus):  # like the real CABLE-D: only clean at 44.1 kHz
    ends = q._ends(bus, q._far_end(bus))
    ok = ends == [[44100, 24], [44100, 24]]
    return {'ok': ok, 'silent': False, 'clicks': 0, 'floor': -95 if ok else -70, 'ends': ends, 'far': q._far_end(bus)}


q.test_cable = measured
D = 'CABLE-D Input (VB D)'
assert [(c['id'], c['name'], c['was']) for c in q.cable_list()] == [(D, 'CABLE-D', '')]
q.set_device('out', 1, {'name': D, 'api': 'WASAPI'}); routes = json.dumps(q._s['strips'])
assert q.rename_cable(D, ' My (cool)  cable ')['far'] == 'My cool cable Output (VB D)'
assert w.now[('in', 'My cool cable Output (VB D)')] == [44100, 16] and w.now[('out', 'My cool cable Input (VB D)')] == [48000, 24]  # only the name changes, never the format
assert q._s['devices']['out1']['name'] == 'My cool cable Input (VB D)' and json.dumps(q._s['strips']) == routes
assert [(c['name'], c['was'], c['used']) for c in q.cable_list()] == [('My cool cable', 'CABLE-D', 'by OSP')] and q.suggest()['out1']['name'] == 'My cool cable Input (VB D)'
q.rename_cable('My cool cable Input (VB D)', 'Second'); q.rename_cable('Second Input (VB D)', 'My cool cable')  # again and again, the first name is kept
assert [c['was'] for c in q.cable_list()] == ['CABLE-D'] and len(q._s['cables']) == 1
q._e.volume, q._e.users = lambda k, n: (30, n == 'Speakers (R)'), lambda k, n: [os.getpid()] if n.startswith('My cool') else []
assert q.chime(1) == {'name': 'My cool cable Input (VB D)', 'volume': 30} and 'Choose' in fails(q.chime, 2)
r = q.listeners(); assert r['far'].startswith('My cool cable Output') and [x['hears'] for x in r['apps']] == [True], r
q.set_device('out', 0, {'name': 'Speakers (R)', 'api': 'WASAPI'}); assert 'muted' in fails(q.chime, 0); q.set_device('out', 0, None)
print('ok   test sound explains silence, OSP knows who listens')
q.undo_cable('My cool cable')
assert w.now == before and q._s['devices']['out1']['name'] == 'CABLE-D Input (VB D)' and not q._s['cables']
w.refuse = ('X Output',)
assert 'refused' in fails(q.rename_cable, D, 'X') and w.now == before and not q._s['cables']
assert 'name' in fails(q.rename_cable, D, ' () ') and 'no longer' in fails(q.rename_cable, 'Gone Input (VB)', 'Y')
q.test_cable = lambda bus: {**measured(bus), 'ok': False, 'floor': -80 if q._ends(bus, q._far_end(bus))[0][0] == 48000 else -60}
r = q.tune_cable(1); assert r['old'] == list(before.values())[:2] and r['test']['floor'] == -80 and w.now[('out', 'CABLE-D Input (VB D)')] == [48000, 24], (r, w.now)
q.tune_cable(1, r['old']); assert w.now == before
q.bends({'1B': [.1, 50], '3B': [0, 9]}); q._reset_strip(1, {}); assert q.state()['bends'] == {'3B': [0, 9]}
q._s['cables'] = [{'name': 'Old', 'near': D, 'far': 'CABLE-D Output (VB D)', 'near_was': 'CABLE-D Input', 'far_was': 'CABLE-D Output', 'formats': [[48000, 24], [44100, 16]]}]
w.now[('out', D)] = [44100, 24]; q.undo_cable('Old'); assert w.now == before and not q._s['cables']  # made by an older version, which also changed the format
print('ok   renaming a cable: only the name, undone completely, all or nothing')

# ---------------------------------------------------------------- the virtual cable. Nothing is downloaded or installed here
import hashlib
import io
import zipfile
from osp2 import cable
pack = io.BytesIO()
with zipfile.ZipFile(pack, 'w') as z:
    z.writestr(cable.SETUP, 'pretend'); z.writestr('readme.txt', 'by VB-Audio')
good, truth, asked = pack.getvalue(), cable.SHA256, []
def site(data):
    def opener(request, timeout):
        asked.append(request.full_url)
        if isinstance(data, Exception):
            raise data
        return io.BytesIO(data)
    return opener
to = tmp / 'cable' / 'pack.zip'
assert 'not the one' in fails(cable.fetch, to, site(good)) and not to.exists()  # anything else than the known file is thrown away
cable.SHA256 = hashlib.sha256(good).hexdigest()
assert 'internet' in fails(cable.fetch, to, site(OSError('offline'))) and 'not the one' in fails(cable.fetch, to, site(good[:-3])) and not to.exists()
assert cable.fetch(to, site(good)) == to and set(asked) == {'https://download.vb-audio.com/Download_CABLE/VBCABLE_Driver_Pack46.zip'}
n = len(asked); cable.fetch(to, site(OSError('offline'))); assert len(asked) == n  # it is here already
to.write_bytes(good[:-3]); assert 'damaged' in fails(cable.unpack, to, tmp / 'cable2') and not (tmp / 'cable2').exists()
assert cable.fetch(to, site(good)).read_bytes() == good
exe = cable.unpack(to, tmp / 'cable' / 'setup'); assert exe.is_file() and to.is_file()
get = cable.fetch; cable.fetch = lambda to: get(to, site(good)); q.get_cable()
VB, FAR = f'CABLE Input {cable.TAIL}', f'CABLE Output {cable.TAIL}'
real, there, slept = (cable.run_setup, cable.present, time.sleep), [False], []
def setup(does, answer=True):
    def run(exe, hwnd=0):
        assert exe.is_file()
        if does:
            w.now[('out', VB)], w.now[('in', FAR)] = [48000, 24], [48000, 24]
        return answer
    return run
cable.present, time.sleep, w.refuse = lambda: there[0], lambda s: slept.append(s), ()
q.set_device('out', 1, None)
cable.run_setup = setup(False, False); assert q.add_cable() == {'state': 'refused'} and q.state()['cable'] == ''
cable.run_setup = setup(False); assert q.add_cable() == {'state': 'closed'} and not q._s['cable_wait']
there[0] = True; assert q.add_cable() == {'state': 'restart'} and q.state()['cable'] == 'restart'  # Windows shows it after a restart
setup(True)(exe); q._e.rescan(); q._resume_cable(); assert q.state()['cable'] == 'on' and q._s['devices']['out1']['name'] == f'OSP Virtual Cable Input {cable.TAIL}' and not q._s['cable_wait']
assert 'already' in fails(q.add_cable)
q.undo_cable('OSP Virtual Cable'); del w.now[('out', VB)], w.now[('in', FAR)]; q._e.rescan(); q.set_device('out', 1, {'name': D, 'api': 'WASAPI'})
q._e.default_device = lambda k: {'name': VB if ('out', VB) in w.now or ('out', f'OSP Virtual Cable Input {cable.TAIL}') in w.now else 'Speakers (R)'}
cable.run_setup = setup(True); got = q.add_cable()
assert got == {'state': 'ready', 'far': f'OSP Virtual Cable Output {cable.TAIL}', 'plugged': False, 'took_over': True} and q._s['devices']['out1']['name'] == D, got  # a cable in use stays plugged in
q.undo_cable('OSP Virtual Cable'); del w.now[('out', VB)], w.now[('in', FAR)]; q._e.rescan(); cable.run_setup, cable.present, time.sleep = real; cable.fetch, cable.SHA256 = get, truth
print('ok   the virtual cable: checked download, refused, closed, after a restart, named and plugged in')
from osp2.hotkeys import typed
assert [k for k in ('u', 'shift+u', '1', 'space', ';', 'plus') if not typed(k)] == [] and [k for k in ('ctrl+u', 'f8', 'num 1', 'alt+d', 'ctrl+plus', 'enter', '', '?!') if typed(k)] == []
q._s['keys'] = {'mute': 'u', 'ptt': 'd', 'stop': 'x'}; q._s['ptt'] = False
assert q.state()['typed'] == {'mute': 'u'}; q._s['ptt'] = True; assert q._typed() == {'mute': 'u', 'ptt': 'd'}; q._s['ptt'] = False
was = mic(q).get('mute', 0); q._fire(('action', 'mute'), True); assert mic(q)['mute'] != was; q._fire(('action', 'mute'), True); assert mic(q)['mute'] == was
q._s['keys'] = {'mute': 'ctrl+shift+u'}; assert q.state()['typed'] == {}
print('ok   a mute key that is also typed is noticed')
q.set_tone('natural'); q._s['strips']['mic']['aec'] = 0; q._no_echo(); assert mic(q)['aec'] == 1; q.set_tone('raw'); q._no_echo(); assert mic(q)['aec'] == 0; q.set_tone('isolation'); assert mic(q)['aec'] == 1
q.save_scene(0, 'Old one'); q._s['scenes']['0']['strips']['mic']['aec'] = 0; q.load_scene(0); assert mic(q)['aec'] == 1; q.delete_scene(0)
print('ok   the sound of the speakers is always taken out, except in Raw')

n = np.arange(SR * 2) / SR
s1 = (.1 * np.sin(2 * np.pi * 1000 * n))[:, None].repeat(2, 1)
hole = s1.copy(); hole[30000:30300] = 0
assert App._judge(s1)['ok'] and App._judge(hole)['clicks'] >= 1 and App._judge(s1 * .5)['level'] == -6 and App._judge(s1 * 0)['silent']
assert not App._judge(s1 + np.random.default_rng(1).normal(0, 1e-4, s1.shape))['ok']
late = np.concatenate([np.random.default_rng(2).normal(0, .1, (4800, 2)), s1]); assert App._judge(late)['ok'] and abs(App._judge(late)['ms'] - 100) < 3, App._judge(late)
noisy = App._judge(np.concatenate([np.zeros((9600, 2)), s1 + np.random.default_rng(3).normal(0, 1e-3, s1.shape)])); assert abs(noisy['ms'] - 200) < 3 and not noisy['ok'], noisy
hole2 = s1.copy(); hole2[60000:60300] = 0; assert App._judge(hole2)['clicks'] >= 1
print('ok   cable test finds gaps, wrong volume, noise and silence')

rng = np.random.default_rng(0)
t = np.arange(SR * 5) / SR
v = (np.sin(2 * np.pi * 150 * t) * .02 * (np.sin(2 * np.pi * 1.5 * t) > -.3) + rng.normal(0, .0003, len(t)))[:, None].repeat(2, 1).astype(np.float32)
r = a._tune_from(v, -70)
assert 12 < r['trim'] < 19 and -70 <= r['gate'] <= -30 and not r['clipped'], r
assert r['iso'] == bool(mic(a)['iso_on']) and bool(mic(a)['nr_on']) != r['iso'], r
assert 'could not hear' in fails(a._tune_from, v * 0 + rng.normal(0, .0003, v.shape).astype(np.float32), -70)
print('ok   auto voice setup', r)
sys.stdout.flush()
os._exit(0)
