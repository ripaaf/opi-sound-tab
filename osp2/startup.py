"""Opens OSP when Windows starts. Uses the same per-user list that Windows shows under Settings > Apps > Startup."""
import ctypes
import os
import sys
import winreg as reg
from pathlib import Path

from . import __version__

RUN = r'Software\Microsoft\Windows\CurrentVersion\Run'
ALLOWED = r'Software\Microsoft\Windows\CurrentVersion\Explorer\StartupApproved\Run'  # an odd first byte: switched off in Windows
NAME = os.environ.get('OSP2_STARTUP_NAME') or 'OSP 2'  # tests use another name, so the real entry is never touched


def me():
    """The program file, or nothing when OSP runs from its source code."""
    return sys.executable if getattr(sys, 'frozen', False) else ''


def _read(path):
    try:
        with reg.OpenKey(reg.HKEY_CURRENT_USER, path) as k:
            return reg.QueryValueEx(k, NAME)[0]
    except OSError:
        return None


def _remove(path):
    try:
        with reg.OpenKey(reg.HKEY_CURRENT_USER, path, 0, reg.KEY_SET_VALUE) as k:
            reg.DeleteValue(k, NAME)
    except FileNotFoundError:
        pass


def _file(line):
    line = str(line or '')
    return line[1:].split('"')[0] if line.startswith('"') else line.split(' --')[0]


def look():
    """None: not possible here. on: this file starts. other: a different copy of OSP starts instead."""
    if not me():
        return None
    line, allowed = _read(RUN), _read(ALLOWED)
    active = bool(line) and not (isinstance(allowed, bytes) and allowed and allowed[0] & 1)
    same = os.path.normcase(_file(line)) == os.path.normcase(me())
    return {'on': active and same, 'other': _file(line) if active and not same else ''}


def switch(on, small=True):
    if not on:
        return _remove(RUN)
    with reg.CreateKey(reg.HKEY_CURRENT_USER, RUN) as k:
        reg.SetValueEx(k, NAME, 0, reg.REG_SZ, f'"{me()}" --startup' + (' --min' if small else ''))
    _remove(ALLOWED)  # it may have been switched off in Windows before


def _installed(path):
    return (Path(path).parent.parent / 'Uninstall.exe').is_file()


def _refused():
    return (Path(me()).parent.parent / 'no-startup').is_file()  # the installer asked, and the answer was no


def _version(path):
    """The version in the properties of a program file, () when there is none."""
    v, p, n = ctypes.windll.version, ctypes.c_void_p(), ctypes.c_uint()
    size = v.GetFileVersionInfoSizeW(str(path), None)
    data = ctypes.create_string_buffer(size or 1)
    if not size or not v.GetFileVersionInfoW(str(path), 0, size, data) or not v.VerQueryValueW(data, '\\', ctypes.byref(p), ctypes.byref(n)) or n.value < 16:
        return ()
    high, low = (ctypes.c_uint32 * 4).from_address(p.value)[2:]
    return high >> 16, high & 0xFFFF, low >> 16


def _better(other):
    """This copy should start instead of the other one: an old portable file must not come back every time the PC starts."""
    mine, old = tuple(map(int, __version__.split('.'))), _version(other)
    if _installed(me()) and not _installed(other):
        return old <= mine and not _refused()
    return old < mine and not _installed(other)


def begin(settings):
    """On from the start, but only set up once: whoever switches it off, here or in Windows, keeps it off. True when it was just set up."""
    s = look()
    if s is None or settings.get('start_asked'):
        return False
    settings['start_asked'] = True
    if _refused():
        return False
    if s['on'] or s['other'] or _read(ALLOWED) is not None:
        return False
    switch(True, settings['start_min'])
    return True


def repair(small=None):
    """Windows starts a file that was moved or an older copy: from now on it starts this one. small: None keeps what it was. Returns the file that started until now."""
    s = look()
    if s and s['other'] and (not os.path.exists(s['other']) or _better(s['other'])):
        switch(True, ' --min' in _read(RUN) if small is None else small)
        return s['other']
    return ''
