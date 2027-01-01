"""Shares the sound of this computer the way Discord does, and checks what is in it.

Tones far below hearing go to the speakers and to a cable that nobody uses. The recording leaves out one other program, like
Discord leaves out itself. Cables must never be in it, the headphones only without a cable or when switched on.
"""
import subprocess
import sys
import time
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).parent.parent))
from osp2.engine import PROBE, SR, Engine
from spare import spare_cable

W = lambda n: {'name': n, 'api': 'WASAPI'}
HZ = 17000  # above nearly all music and speech, so what else plays now does not disturb
e = Engine()
cable, phones = spare_cable(e), e.default_device('out')['name']
other = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(120)'])  # stands for Discord
t = np.arange(SR * 60) / SR
e.load(0, np.repeat((2e-4 * np.sin(2 * np.pi * HZ * t))[:, None], 2, 1).astype(np.float32))
bad = 0


def now():
    """The tone in what input 1 recorded: it is steady and everything else is not, so the quietest of many short pieces counts."""
    got = []
    for x in e.tap_last(1, 1.2)[:, 0].astype(np.float64)[:SR * 12 // 10].reshape(12, -1):
        f = np.abs(np.fft.rfft(x * np.hanning(len(x)))) / len(x) * 4
        got.append(np.sqrt((f[(HZ - 200) // 10:(HZ + 200) // 10] ** 2).sum()))
    return 20 * np.log10(min(got) + 1e-12)


def level():
    time.sleep(2)
    return now()


def check(what, heard):
    global bad
    v = level()
    ok = v > -80 if heard else v < -84  # the tone arrives at -72, other sound of this PC stays below
    bad += not ok
    print('ok  ' if ok else 'FAIL', what, round(v), 'dB, left out:', [e.dll.osp_hidden(i) for i in (0, 1)], [e.status.get(('out', i), {}).get('state') for i in (0, 1)])


try:
    e.set('global', 0, 'tap1', 5)  # remember what input 1 records
    for s, b in ((s, b) for s in (0, 1) for b in 'AB'):
        e.set('strip', s, 'route' + b, 0)
    for b in 'AB':
        e.set('strip', 2, 'route' + b, 1)
    r = e.dll.osp_open_app(1, other.pid, 1)
    assert r == 0, hex(r & 0xffffffff)
    e.play(0, loop=True)
    e.select('out', 0, W(phones))
    check('no cable: the pads are in the screen share', True)
    e.select('out', 1, W(cable))
    check('with a cable: nothing of OSP is in it', False)
    on = [level() for _ in range(2)]
    e.stop()
    off = [level() for _ in range(2)]
    print('     while the pad plays', [round(v) for v in on], 'and after it stopped', [round(v) for v in off])
    e.play(0, loop=True)
    e.set_share(True)
    check('headphones switched on: they are in it again', True)
    e.select('out', 0, None)
    check('the cable alone is never in it', False)
    e.set_share(False)
    e.select('out', 0, W(phones))
    check('switched off again: nothing', False)
    e.select('out', 1, None)
    check('cable removed: the pads are back', True)
    e.select('out', 1, W(cable))
    e.select('in', 1, W(cable.replace(' Input ', ' Output ')))
    check('programs that use the cable as microphone still hear it', True)
    e.select('in', 1, None)
    e.dll.osp_hear(0, phones)  # how the echo remover listens to the speakers; opens without an error
    time.sleep(.5)
    print('ok   the speakers can still be listened to' if e.stat('in', PROBE + 1)['open'] else '     (speakers not checked)')
finally:
    other.kill()
    e.close()
sys.exit(bad)
