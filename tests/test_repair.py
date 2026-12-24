"""Damage on purpose: broken settings, a locked file, cut-off recordings, nonsense commands. Run: python tests/test_repair.py [seed]"""
import copy
import json
import os
import random
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import numpy as np
import soundfile as sf

ROOT = Path(__file__).parent.parent
sys.path.insert(0, str(ROOT))
from osp2 import library
from osp2.app import App, Bridge
from osp2.engine import SR, Engine

seed = int(sys.argv[1]) if len(sys.argv) > 1 else 7
rnd = random.Random(seed)
tmp = Path(tempfile.mkdtemp())
library.OLD_DIR = tmp / 'none'


def new(root):
    e = Engine(start=False)
    e.select = lambda kind, idx, want: e.status.__setitem__((kind, idx), {'state': 'on' if want else 'off', 'error': '', 'name': 'fake'}) or e.status[kind, idx]
    e.close = lambda: None  # there is no device thread here
    e.call = lambda *x: (_ for _ in ()).throw(TimeoutError('no devices in this test'))
    return App(root, e, hotkeys=False)


tone = np.repeat((.5 * np.sin(np.arange(SR // 2) * .05))[:, None], 2, 1)
sf.write(tmp / 'beep.wav', tone, SR)
base = tmp / 'base'
a = new(base)
for i in range(4):
    a.add_sound_path(str(tmp / 'beep.wav'), 0, None, f'Beep {i}')
a.set_device('out', 0, 'default')
a.save_scene(1, 'One')
a.set_voice('witch')
a.set_voice_key('robot', 'ctrl+alt+r')
a.add_output('default')
a.add_source({'app': 'chrome.exe', 'name': 'Chrome'})
a.bends({'0A': [10, 20]})
a._s['remote']['devices']['ab'] = {'name': 'Phone', 'hash': 'x' * 64, 'seen': 5}
a._s['cables'] = [{'name': 'My cable', 'near': 'n', 'far': 'f', 'near_was': 'a', 'far_was': 'b', 'formats': ['x', 'y']}]
a._close()
good = json.loads((base / 'osp2.json').read_text(encoding='utf-8'))
assert len(good['pads']) == 4 and good['settings']['voice'] == 'witch'

# ---------------------------------------------------------------- a damaged or hand-edited settings file
JUNK = [None, True, 'x', '', -1, 0, 1e300, float('nan'), float('inf'), 10 ** 400, [], {}, [None], {'a': None}, {'a': {'b': []}}, 'NaN', '\ud800'.encode('utf-16', 'surrogatepass').decode('utf-16', 'replace'), 'ctrl+', [[1, 2]], 3.7, '../../x', 'a' * 5000]


def strange(d, at=''):
    for k in (d if isinstance(d, dict) else range(len(d)) if isinstance(d, (list, tuple)) else ()):
        if isinstance(d[k], float) and not np.isfinite(d[k]):
            yield f'{at}/{k}'
        yield from strange(d[k], f'{at}/{k}')


def spots(d, at=()):
    for k in (list(d) if isinstance(d, dict) else range(len(d)) if isinstance(d, list) else ()):
        yield d, k
        yield from spots(d[k])


def looks_fine(app, what):
    b = Bridge(app)
    for cmd, args in (('state', []), ('about', []), ('tick', [0]), ('remote_state', []), ('stats', []), ('listeners', []), ('cable_list', []), ('set_voice', ['robot']), ('set_tone', ['natural']), ('stop_all', []), ('load_scene', [1])):
        r = b.call(cmd, args)
        assert not list(strange(r)), (what, cmd, list(strange(r)))
        assert r['ok'] or 'Unexpected' not in r['error'], (what, cmd, r)
        json.dumps(r, allow_nan=False)
    for k in list(app._lib.pads):
        r = b.call('play', [k, True])
        assert r['ok'] or 'Unexpected' not in r['error'], (what, 'play', k, app._lib.pads[k], r)


count, t0 = 0, time.time()
for n in range(260):
    d = copy.deepcopy(good)
    done = []
    for _ in range(rnd.choice((1, 1, 1, 2, 5, 12))):
        box, k = rnd.choice(list(spots(d)))
        if rnd.random() < .12:
            done.append(('gone', k))
            del box[k]
        elif rnd.random() < .12 and isinstance(box, dict):
            box[rnd.choice(('9:99', 'zz', '0:-1', '', '7:23'))] = rnd.choice(JUNK)
            done.append(('new', k))
        else:
            box[k] = rnd.choice(JUNK)
            done.append((k, str(box[k])[:20]))
    r = tmp / f'f{n % 4}'
    shutil.rmtree(r, ignore_errors=True)
    shutil.copytree(base, r)
    shutil.rmtree(r / 'backups', ignore_errors=True)
    (r / 'osp2.bak').unlink(missing_ok=True)
    (r / 'osp2.json').write_text(json.dumps(d), encoding='utf-8')
    app = new(r)
    if isinstance(d.get('pads'), dict):  # damage in one place must not cost anything else
        want = [k for k, v in d['pads'].items() if k in good['pads'] and isinstance(v, dict)]
        assert set(want) <= set(app._lib.pads), (done, want, list(app._lib.pads))
    looks_fine(app, done)
    app._close()
    again = json.loads((r / 'osp2.json').read_text(encoding='utf-8'))
    assert isinstance(again['pads'], dict)
    count += 1
print(f'ok   {count} damaged settings files: OSP starts, plays and saves every time ({time.time() - t0:.0f} s)')

raw = (base / 'osp2.json').read_bytes()
for what, junk in (('empty', b''), ('half', raw[:len(raw) // 2]), ('zeros', bytes(len(raw))), ('noise', rnd.randbytes(3000)), ('a list', b'[1,2]'), ('deep', b'[' * 100000)):
    for keep in ('bak', 'day'):
        r = tmp / f'back-{what}-{keep}'
        shutil.copytree(base, r)
        shutil.rmtree(r / 'backups', ignore_errors=True)
        (r / 'osp2.json').write_bytes(junk)
        (r / 'osp2.bak').write_bytes(raw if keep == 'bak' else junk)
        (r / 'backups').mkdir()
        (r / 'backups' / 'osp2-2026-12-01.json').write_bytes(raw)
        app = new(r)
        assert len(app._lib.pads) == 4 and app.state()['notice'], (what, keep, app._lib.notice)
        app._close()
        assert len(json.loads((r / 'osp2.json').read_text(encoding='utf-8'))['pads']) == 4
print('ok   an unreadable settings file is replaced by the last copy or the daily backup, and the user is told')

# ---------------------------------------------------------------- the file cannot be written
r = tmp / 'lock'
shutil.copytree(base, r)
app = new(r)
app.tick()
app._lib.settings['motion'] = 'calm'
real = os.replace
os.replace = lambda *x: (_ for _ in ()).throw(PermissionError('locked'))
app._lib.save(True)
os.replace = real
said = [e['text'] for e in app.tick()['ev']]
assert any('could not be saved' in t for t in said), said
app._lib.save(True)
assert any('works again' in e['text'] for e in app.tick()['ev']) and json.loads((r / 'osp2.json').read_text(encoding='utf-8'))['settings']['motion'] == 'calm'
app._close()
print('ok   a locked file or full disk is reported, retried, and nothing is lost')

# ---------------------------------------------------------------- recordings that were cut off by a crash
code = '''
import sys, os, numpy as np
sys.path.insert(0, sys.argv[1])
from pathlib import Path
from osp2.library import Library
w = Library.open_take(Path(sys.argv[2]))
x = np.repeat((.5 * np.sin(np.arange(48000) * .05))[:, None], 2, 1).astype('f4')
for i in range(12):
    w.write(x)
    if i == 9:
        Library.keep_safe(w)
os._exit(9)  # as if the power went off
'''
for fmt in ('wav', 'flac', 'mp3'):
    r = tmp / f'cut-{fmt}'
    (r / 'takes').mkdir(parents=True)
    f = r / 'takes' / f'cut.{fmt}'
    subprocess.run([sys.executable, '-c', code, str(ROOT), str(f)])
    app = new(r)
    for _ in range(60):
        got = [t for t in app.state()['takes'] if t['file'] == f.name]
        if got:
            break
        time.sleep(.1)
    assert got and got[0]['sec'] >= 9, (fmt, got, f.stat().st_size)
    x, _ = app._lib.take_part(f.name, 5, SR)
    assert .3 < np.abs(x).max() < .6, (fmt, np.abs(x).max())
    app._close()
print('ok   WAV, FLAC and MP3 recordings survive a crash or power cut')

# ---------------------------------------------------------------- nonsense from the page
SKIP = {'start_with_windows', 'update_check', 'update_install', 'update_page', 'quit', 'rename_cable', 'get_cable', 'add_cable', 'open_sound_settings', 'undo_cable', 'open_cable_site', 'reveal', 'backup', 'restore', 'window', 'window_colors', 'test_cable', 'tune_cable', 'mic_test', 'tune_noise', 'tune_voice', 'learn_key', 'log', 'remote_on', 'rescan'}
cmds = [n for n in vars(App) if not n.startswith('_') and callable(getattr(App, n)) and n not in SKIP]
app = new(base)
b = Bridge(app)
VALUES = JUNK + ['0:0', '0:1', '0:2', '7:23', 'strip', 'bus', 'global', 'in', 'out', 'gain', 'mute', 'pitch', 'default', 1, 2, 5, 99, -5, .5, True, False, 'robot', 'raw', 'A', 'B', {'app': 'x.exe', 'name': 'x'}, {'gain': 'x'}, {'start': 5, 'end': 1}, {'hotkey': 'a'}, 'beep.wav', '..\\osp2.json']
bad, t0, n, last = {}, time.time(), 0, []
while time.time() - t0 < 14:
    c = rnd.choice(cmds)
    args = [rnd.choice(VALUES) for _ in range(rnd.choice((0, 1, 1, 2, 2, 3, 4)))]
    r = b.call(c, args)
    assert not list(strange(app._s)) and not list(strange(app._lib.pads)), (c, args)
    n += 1
    if not r['ok'] and 'Unexpected' in r['error']:
        bad.setdefault((c, r['error'][:70]), args)
    if n % 50 == 0:
        x = app._e.render(480) if hasattr(app._e, 'render') else None
        assert not list(strange(app.state())), (c, args, list(strange(app.state())))
wrong_kind = {k: v for k, v in bad.items() if not any(w in k[1] for w in ('argument', 'operand', 'not supported', 'has no attribute', 'unhashable', 'subscriptable', 'iterable', 'must be', 'expected', 'type', 'convert'))}
app._close()
assert (base / 'osp2.json').exists() and json.loads((base / 'osp2.json').read_text(encoding='utf-8'))
left = new(base)
looks_fine(left, 'after nonsense')
left._close()
print(f'{"ok  " if not wrong_kind else "FAIL"} {n} nonsense commands: nothing breaks, OSP starts again afterwards (seed {seed})')
for k, v in wrong_kind.items():
    print('    ', k, str(v)[:120])
sys.exit(bool(wrong_kind))
