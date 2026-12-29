"""Other copies of OSP on this computer. A newer one takes over from an older one that is running, and offers to clean up old files.

Nothing is ever deleted by itself: files only go to the Recycle Bin, and only after a click."""
import ctypes
import ctypes.wintypes as W
import os
from pathlib import Path

from . import __version__, apps, startup

PRODUCT = 'OSP 2'


def mine():
    return tuple(map(int, __version__.split('.')))


def text(v):
    return '.'.join(map(str, v))


def is_osp(path):
    """By what the file says about itself, because anybody may rename it."""
    v, p, n = ctypes.windll.version, ctypes.c_void_p(), ctypes.c_uint()
    size = v.GetFileVersionInfoSizeW(str(path), None)
    data = ctypes.create_string_buffer(size or 1)
    if not size or not v.GetFileVersionInfoW(str(path), 0, size, data) or not v.VerQueryValueW(data, '\\VarFileInfo\\Translation', ctypes.byref(p), ctypes.byref(n)) or n.value < 4:
        return False
    lang, page = (ctypes.c_uint16 * 2).from_address(p.value)
    # the program files say 0409 in one place and 0000 in the other
    return any(v.VerQueryValueW(data, f'\\StringFileInfo\\{a:04x}{page:04x}\\ProductName', ctypes.byref(p), ctypes.byref(n)) and n.value and ctypes.wstring_at(p.value) == PRODUCT for a in (lang, 0x409, 0))


# -------------------------------------------------------------------- the one that is running
def _k():
    k = ctypes.WinDLL('kernel32', use_last_error=True)
    k.OpenProcess.restype = k.CreateFileW.restype = W.HANDLE
    k.OpenProcess.argtypes = (W.DWORD, W.BOOL, W.DWORD)
    k.CreateFileW.argtypes = (W.LPCWSTR, W.DWORD, W.DWORD, ctypes.c_void_p, W.DWORD, W.DWORD, W.HANDLE)
    k.QueryFullProcessImageNameW.argtypes = (W.HANDLE, W.DWORD, W.LPWSTR, ctypes.POINTER(W.DWORD))
    k.WaitForSingleObject.argtypes, k.CloseHandle.argtypes = (W.HANDLE, W.DWORD), (W.HANDLE,)
    return k


def program_of(window):
    """(process id, program file) behind a window."""
    k, pid, buf, n = _k(), W.DWORD(), ctypes.create_unicode_buffer(1024), W.DWORD(1024)
    ctypes.windll.user32.GetWindowThreadProcessId(ctypes.c_void_p(window), ctypes.byref(pid))
    h = k.OpenProcess(0x1000, False, pid.value)
    if not h:
        return 0, ''
    ok = k.QueryFullProcessImageNameW(h, 0, buf, ctypes.byref(n))
    k.CloseHandle(h)
    return pid.value, buf.value if ok else ''


def older(window):
    """(process id, file, version) when an older finished OSP has this window, and this is a finished OSP too."""
    if not startup.me():
        return None
    pid, file = program_of(window)
    v = startup._version(file) if file and is_osp(file) else ()
    return (pid, file, v) if v and v < mine() else None


def recording(folders):
    """An OSP that records keeps the file open, so nobody else can have it alone."""
    k = _k()
    for d in folders:
        try:
            files = sorted((f for f in (Path(d) / 'takes').iterdir() if f.is_file()), key=lambda f: f.stat().st_mtime, reverse=True)[:8]
        except OSError:
            continue
        for f in files:
            h = k.CreateFileW(str(f), 0x80000000, 0, None, 3, 0, None)
            if h and h != W.HANDLE(-1).value:
                k.CloseHandle(h)
            elif ctypes.get_last_error() == 32:
                return True
    return False


def close(window, pid, quit_event, wait=25):
    """Asks it to close, as Quit in its menu does, so it saves everything first. True when it is gone."""
    from . import tray
    k = _k()
    h = k.OpenProcess(0x100000, False, pid)
    if not h:
        return False
    try:
        if not tray.signal(quit_event):  # before 3.3.1 there was only the window
            ctypes.windll.user32.PostMessageW(ctypes.c_void_p(window), 0x10, 0, 0)
        return k.WaitForSingleObject(h, wait * 1000) == 0
    finally:
        k.CloseHandle(h)


def stuck(procs, me, age):
    """Which of these processes are an OSP that should have ended. procs: id -> (name, parent). age(id): seconds since its start.
    None that was opened about when this one was: that is a part of this one, or one that waits as well. And no installer."""
    old = [p for p, (name, _) in procs.items() if p != me and name.lower().endswith('.exe') and 'setup' not in name.lower() and age(p) > age(me) + 20 and is_osp(_file(p))]
    return [p for p in old if not any(procs[q][1] == p for q in old)]  # a portable one is two processes, and the outer one tidies up after the inner


def _file(pid):
    k, buf, n = _k(), ctypes.create_unicode_buffer(1024), W.DWORD(1024)
    h = k.OpenProcess(0x1000, False, pid)
    ok = h and k.QueryFullProcessImageNameW(h, 0, buf, ctypes.byref(n))
    if h:
        k.CloseHandle(h)
    return buf.value if ok else ''


def _age(pid):
    k, t, now = _k(), [W.FILETIME() for _ in range(4)], W.FILETIME()
    k.GetProcessTimes.argtypes = (W.HANDLE,) + (ctypes.c_void_p,) * 4
    h = k.OpenProcess(0x1000, False, pid)
    ok = h and k.GetProcessTimes(h, *map(ctypes.byref, t))
    if h:
        k.CloseHandle(h)
    k.GetSystemTimeAsFileTime(ctypes.byref(now))
    n = lambda f: (f.dwHighDateTime << 32) + f.dwLowDateTime
    return (n(now) - n(t[0])) / 1e7 if ok else -1


def end_stuck():
    """Ends an OSP that has closed its window long ago and still runs. Its settings are saved by then. Only a finished OSP does this.
    Returns the processes that are gone."""
    if not startup.me():
        return []
    k, gone = _k(), []
    k.TerminateProcess.argtypes = (W.HANDLE, W.UINT)
    for pid in stuck(apps.processes(), os.getpid(), _age):
        h = k.OpenProcess(0x100001, False, pid)
        if h:
            k.TerminateProcess(h, 0)
            if k.WaitForSingleObject(h, 5000) == 0:
                gone.append(pid)
            k.CloseHandle(h)
    return gone


# -------------------------------------------------------------------- old files
def find(folders, known=()):
    """Program files and installers of older versions: what lies in these folders, and files that are known to be OSP. Never the installed one."""
    me, seen, out = os.path.normcase(startup.me() or ''), set(), []
    files = [Path(f) for f in known if f]
    for d in folders:
        try:
            files += [f for f in Path(d).iterdir() if f.suffix.lower() == '.exe' and 'osp' in f.name.lower()]
        except OSError:
            continue
    for f in files:
        key = os.path.normcase(str(f))
        if key in seen or key == me:
            continue
        seen.add(key)
        try:
            if not f.is_file() or startup._installed(f) or f.name.lower() == 'uninstall.exe' or not is_osp(f):
                continue
            v = startup._version(f)
            if v and v < mine():
                out.append({'path': str(f), 'name': f.name, 'folder': str(f.parent), 'version': text(v), 'mb': round(f.stat().st_size / 1e6, 1), 'v': v})
        except OSError:
            continue
    return sorted(out, key=lambda x: x.pop('v'))


class _Op(ctypes.Structure):
    _fields_ = [('hwnd', W.HWND), ('func', W.UINT), ('src', ctypes.c_void_p), ('dst', ctypes.c_void_p), ('flags', ctypes.c_uint16), ('aborted', W.BOOL), ('names', ctypes.c_void_p), ('title', W.LPCWSTR)]


def recycle(path):
    """Into the Recycle Bin. True when the file is gone from its place. Where there is no Recycle Bin, Windows asks first."""
    src = ctypes.create_unicode_buffer(str(path) + '\0')  # a list that ends with an empty name
    op = _Op(None, 3, ctypes.addressof(src), None, 0x40 | 0x10 | 0x400 | 0x4000, False, None, None)
    ctypes.windll.shell32.SHFileOperationW(ctypes.byref(op))
    return not os.path.exists(path)
