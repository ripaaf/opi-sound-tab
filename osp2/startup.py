"""Opens OSP when Windows starts. Uses the same per-user list that Windows shows under Settings > Apps > Startup."""
import os
import sys
import winreg as reg
from pathlib import Path

RUN = r'Software\Microsoft\Windows\CurrentVersion\Run'
ALLOWED = r'Software\Microsoft\Windows\CurrentVersion\Explorer\StartupApproved\Run'  # an odd first byte: switched off in Windows
NAME = 'OSP 2'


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


def begin(settings):
    """On from the start, but only set up once: whoever switches it off, here or in Windows, keeps it off. True when it was just set up."""
    s = look()
    if s is None or settings.get('start_asked'):
        return False
    settings['start_asked'] = True
    no = Path(me()).parent.parent / 'no-startup'  # the installer asked, and the answer was no
    if no.is_file():
        return False
    if s['on'] or s['other'] or _read(ALLOWED) is not None:
        return False
    switch(True, settings['start_min'])
    return True


def repair(small=True):
    """The portable file was moved or renamed: start it from where it is now."""
    s = look()
    if s and s['other'] and not os.path.exists(s['other']):
        switch(True, small)
