"""Older copies of OSP: finding them, noticing that one records, never touching anything else. Run: python tests/test_copies.py"""
import os
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))
from osp2 import copies as c, startup as s
from osp2.library import Library

tmp = Path(tempfile.mkdtemp())
down, app = tmp / 'Downloads', tmp / 'OSP 2' / 'app'
for d in (down, app, tmp / 'takes'):
    d.mkdir(parents=True)
(tmp / 'OSP 2' / 'Uninstall.exe').touch()
versions = {}


def file(folder, name, v=None):
    f = folder / name
    f.write_bytes(b'x' * 100)
    if v:
        versions[str(f)] = v
    return str(f)


real = c.is_osp
assert not real(sys.executable) and not real(tmp / 'nothing.exe') and s._version(sys.executable)[:2] == sys.version_info[:2]
print('ok   other programs are not OSP')

c.is_osp, s._version = lambda f: str(f) in versions, lambda f: versions.get(str(f), ())
c.mine = lambda: (3, 3, 4)
me = file(down, 'OSP2-Portable.exe', (3, 3, 4))
s.me = lambda: me
old = file(down, 'OSP2-Portable-3.2.1.exe', (3, 2, 1))
setup = file(down, 'osp2-setup.EXE', (3, 3, 0))
file(down, 'OSP2-new.exe', (3, 4, 0))
file(down, 'wasp-game.exe')
file(down, 'OSP2 notes.txt')
file(app, 'OSP2.exe', (3, 3, 2))
renamed = file(tmp, 'my board.exe', (2, 6, 0))
got = c.find([down, down, app, tmp / 'gone'], [renamed, None, '', str(app / 'OSP2.exe'), str(tmp / 'gone.exe')])
assert [f['path'] for f in got] == [renamed, old, setup], got
assert got[1]['version'] == '3.2.1' and got[1]['name'] == 'OSP2-Portable-3.2.1.exe'
print('ok   only older OSP files are offered: not this one, not a newer one, not the installed one, no other files')

take = tmp / 'takes' / 'a.wav'
take.write_bytes(b'x')
assert not c.recording([tmp, tmp / 'gone'])
with open(take, 'ab'):
    assert c.recording([tmp])
assert not c.recording([tmp])
print('ok   a recording that is running is noticed')

c.program_of = lambda w: (1, old)
assert c.older(1) == (1, old, (3, 2, 1))
c.program_of = lambda w: (1, me)
assert c.older(1) is None
c.program_of = lambda w: (1, str(down / 'wasp-game.exe'))
assert c.older(1) is None
c.program_of = lambda w: (0, '')
assert c.older(1) is None
s.me = lambda: ''
c.program_of = lambda w: (1, old)
assert c.older(1) is None
print('ok   it only takes over from an older, finished OSP')
