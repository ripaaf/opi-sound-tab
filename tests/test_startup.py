"""Start with Windows, tried out under a different name so the real entry is never touched. Run: python tests/test_startup.py"""
import sys
import tempfile
import winreg as reg
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))
from osp2 import startup as s

assert s.look() is None and not s.begin({'start_min': True})
print('ok   not offered when OSP runs from its source code')
s.NAME = 'OSP 2 self-test'
tmp = Path(tempfile.mkdtemp())
one, two = tmp / 'A b' / 'OSP2 --x.exe', tmp / 'app' / 'OSP2.exe'
one.parent.mkdir()
two.parent.mkdir()
one.touch()
two.touch()
here = [str(one)]
s.me = lambda: here[0]


def windows(first):  # what the switch in the Windows settings writes
    with reg.CreateKey(reg.HKEY_CURRENT_USER, s.ALLOWED) as k:
        reg.SetValueEx(k, s.NAME, 0, reg.REG_BINARY, bytes([first]) + bytes(11))


try:
    d = {'start_min': True}
    assert s.begin(d) and s.look() == {'on': True, 'other': ''} and s._read(s.RUN) == f'"{one}" --startup --min'
    s.switch(False)
    assert not s.begin(d) and not s.look()['on']
    print('ok   on by itself the first time, and off stays off')
    (tmp / 'no-startup').touch()  # the switch in the installer was off
    fresh = {'start_min': True}
    assert not s.begin(fresh) and fresh['start_asked'] and not s.look()['on']
    print('ok   the answer in the installer counts')
    s.switch(True, False)
    assert s._read(s.RUN) == f'"{one}" --startup'
    windows(3)
    assert not s.look()['on']
    s.repair()
    assert not s.begin({'start_min': True}) and not s.look()['on'], 'Windows said no'
    s.switch(True)
    assert s.look()['on']
    windows(2)
    assert s.look()['on']
    print('ok   the switch in the Windows settings is respected')
    here[0] = str(two)
    s.repair()
    assert s.look() == {'on': False, 'other': str(one)} and not s.begin({'start_min': True})
    one.unlink()
    s.repair(False)
    assert s.look()['on'] and s._read(s.RUN) == f'"{two}" --startup'
    print('ok   a moved file is found again, another copy is left alone')
finally:
    s._remove(s.RUN)
    s._remove(s.ALLOWED)
assert s._read(s.RUN) is None
