"""Runs the engine on this computer's real audio devices.

A quiet tone goes out through a virtual cable and is recorded back, so every step is measured:
real Windows streams, separate clocks, resampling and dropouts. The mic is only measured, never saved.
"""
import sys
import time
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).parent.parent))
from osp2.engine import SR, Engine
from spare import spare_cable

sec = float(sys.argv[1]) if len(sys.argv) > 1 else 12
e = Engine()
names = lambda k: [d['name'] for d in e.devices[k] if d['api'] == 'WASAPI']
print('defaults:', {k: v and v['name'] for k, v in e.defaults.items()})
W = lambda n: {'name': n, 'api': 'WASAPI'}
cab_in = spare_cable(e)
cab_out = cab_in.replace(' Input ', ' Output ')
t0 = time.time()
print('mic     ', e.select('in', 0, 'default'))
print('phones  ', e.select('out', 0, 'default'))
print('stream  ', e.select('out', 1, W(cab_in)))
print('line    ', e.select('in', 1, W(cab_out)))
print(f'opened in {time.time() - t0:.1f} s')
t = np.arange(SR * 40) / SR
x = np.repeat((.1 * np.sin(2 * np.pi * 1000 * t))[:, None], 2, 1).astype(np.float32)
e.load(9, x)
e.set('strip', 2, 'routeB', 1)      # tone only into the cable, not into anyone's ears
e.set('global', 0, 'tap1', 5)       # record what comes back on the line input
e.play(9)
time.sleep(1.5)
keys = [('in', 0), ('out', 0), ('out', 1), ('in', 1)]
base = {k: e.stat(*k)['drops'] for k in keys}
a = e.tap_pos(1)
c0 = time.time()
lv = []
while time.time() - c0 < sec:
    time.sleep(.2)
    lv.append(e.meters())
b = e.tap_pos(1)
el = time.time() - c0
y = e.tap_read(1, a, b - a)
print(f'engine speed {(b - a) / el:.0f} Hz over {el:.0f} s, load {lv[-1][-2] * 100:.1f}%')
for k in keys:
    s = e.stat(*k)
    print(f'{k[0]}{k[1]}: {s["ms"]} ms buffer, {s["drops"] - base[k]} dropouts while measuring')
m = y[:, 0].astype(np.float64)
f = np.fft.rfft(m[:SR] * np.hanning(SR))
print('tone came back at', np.abs(f).argmax(), 'Hz,', round(20 * np.log10(np.abs(m).max() + 1e-9), 1), 'dB peak')
# a sine obeys x[n+1] + x[n-1] = 2 cos(w) x[n]; any click or gap breaks that
r = np.abs(m[2:] + m[:-2] - 2 * np.cos(2 * np.pi * 1000 / SR) * m[1:-1])
print(f'clicks: {(r > .004).sum()} samples out of {len(r)}, worst {r.max():.5f}')
mic = [q[0] for q in lv]
print(f'mic level: quietest {min(mic):.0f} dB, loudest {max(mic):.0f} dB')
for k in ('iso_on', 'routeB'):
    e.set('strip', 0, k, k == 'iso_on')
time.sleep(1.5)
late = e.clean()['late']
e.dll.osp_test_slow(100)  # as if the computer had been too slow for the large voice network for a moment
time.sleep(.3)
modes = [e.clean()['mode']]
time.sleep(4)
modes.append(e.clean()['mode'])
print('ok  ' if modes == [1, 2] and e.clean()['late'] == late else 'FAIL', 'the large voice network comes back by itself', modes, e.clean()['ms'], 'ms')
print('closing...')
t0 = time.time()
e.close()
print(f'closed in {time.time() - t0:.1f} s')
