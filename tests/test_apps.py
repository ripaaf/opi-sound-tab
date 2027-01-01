"""Captures the sound of a real second program. It plays a soft tone into a virtual cable, so nothing is audible.

python tests/test_apps.py [start of the output name, default: a cable that is not in use] [repeats]
"""
import os
import subprocess
import sys
import time
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).parent.parent))
from spare import spare_cable  # noqa: E402
if sys.argv[1:2] == ['--child']:
    import sounddevice as sd
    api = next(i for i, a in enumerate(sd.query_hostapis()) if 'WASAPI' in a['name'])
    d = next(i for i, x in enumerate(sd.query_devices()) if x['hostapi'] == api and x['max_output_channels'] and x['name'].startswith(sys.argv[2]))
    r = int(sd.query_devices(d)['default_samplerate'])
    x = np.repeat((.1 * np.sin(2 * np.pi * 1000 * np.arange(r * 4) / r))[:, None], 2, 1).astype('f4')
    sd.play(x, r, device=d)
    sd.wait()
    sys.exit()
from osp2 import apps
from osp2.engine import SR, Engine

REPEAT = int(sys.argv[2]) if len(sys.argv) > 2 else 1
e = Engine()
CABLE = sys.argv[1] if len(sys.argv) > 1 else spare_cable(e)
assert e.dll.osp_kept_out() > 0 and not any(a['devices'] for a in e.sd.query_hostapis() if 'WDM-KS' in a['name']) and e.devices['out']
print('ok   raw drivers are never touched, all normal devices are there')
exe = str(Path(sys.executable).with_name('pythonw.exe'))
assert e.select('in', 2, {'app': 'pythonw.exe', 'name': 'Test'})['state'] == 'waiting', 'close other pythonw programs first'
e.set('global', 0, 'tap1', 8)
for turn in ('starts', 'was restarted') * REPEAT:
    p = subprocess.Popen([exe, __file__, '--child', CABLE])
    e.meters()  # peaks are kept until they are read
    t0 = time.time()
    while e.meters()[15] < -30 and time.time() - t0 < 15:  # strip 3, before its effects
        time.sleep(.05)
    took = time.time() - t0
    assert took < 15, f'no sound arrived, program ended: {p.poll()}, {e.status["in", 2]}, find {apps.find(e.dll, "pythonw.exe")} is {p.pid}'
    time.sleep(.3)
    a = e.tap_pos(1)
    time.sleep(2)
    y = e.tap_read(1, a, SR * 2 - 4800)[:, 0].astype(float)
    q = np.abs(y[2:] + y[:-2] - 2 * np.cos(2 * np.pi * 1000 / SR) * y[1:-1])
    lvl = 20 * np.log10(np.abs(y).max() + 1e-9)
    assert not e.stat('in', 2)['drops'], e.stat('in', 2)
    assert abs(lvl + 20) < .05 and not (q > .002).any(), (lvl, q.max())
    p.wait()
    time.sleep(2.5)
    assert e.status['in', 2]['state'] == 'waiting'
    print(f'ok   connects by itself when the program {turn}: level {lvl:.2f} dB (sent -20), no clicks, sound after {took:.1f} s')
assert e.select('in', 3, {'app': apps.ALL, 'name': 'Everything'})['state'] == 'on'
print('ok   everything on this PC')
busy = [0]
real, apps.processes = apps.processes, lambda: busy.__setitem__(0, busy[0] + 1) or real()
time.sleep(5)
assert busy[0] <= 4, busy
print('ok   the long list of programs is only made when a program was started or ended')
e.close()
