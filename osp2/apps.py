"""Finds running programs, so their sound can be a source in the mixer."""
import ctypes as C
import os
from ctypes import wintypes as W

ALL = '*'  # everything on this computer except OSP itself
# captured together with a call, these would send the other people their own voices back
CHAT = {'discord.exe', 'discordptb.exe', 'discordcanary.exe', 'ms-teams.exe', 'teams.exe', 'zoom.exe', 'skype.exe', 'ts3client_win64.exe', 'teamspeak.exe',
        'whatsapp.exe', 'whatsapp.root.exe', 'telegram.exe', 'slack.exe', 'mumble.exe', 'webexhost.exe'}
HIDE = {'nvcontainer.exe', 'rundll32.exe', 'svchost.exe', 'audiodg.exe', 'system', 'explorer.exe', 'shellexperiencehost.exe'}

k32 = C.WinDLL('kernel32', use_last_error=True)
ver = C.WinDLL('version')


class Entry(C.Structure):
    _fields_ = [('size', W.DWORD), ('usage', W.DWORD), ('pid', W.DWORD), ('heap', C.c_size_t), ('module', W.DWORD), ('threads', W.DWORD),
                ('parent', W.DWORD), ('pri', W.LONG), ('flags', W.DWORD), ('exe', C.c_wchar * 260)]


k32.CreateToolhelp32Snapshot.restype = W.HANDLE
k32.CreateToolhelp32Snapshot.argtypes = [W.DWORD, W.DWORD]
k32.Process32FirstW.argtypes = k32.Process32NextW.argtypes = [W.HANDLE, C.POINTER(Entry)]
k32.CloseHandle.argtypes = [W.HANDLE]
k32.OpenProcess.restype, k32.OpenProcess.argtypes = W.HANDLE, [W.DWORD, W.BOOL, W.DWORD]
k32.QueryFullProcessImageNameW.argtypes = [W.HANDLE, W.DWORD, W.LPWSTR, C.POINTER(W.DWORD)]
ver.GetFileVersionInfoSizeW.argtypes = [W.LPCWSTR, C.POINTER(W.DWORD)]
ver.GetFileVersionInfoW.argtypes = [W.LPCWSTR, W.DWORD, W.DWORD, C.c_void_p]
ver.VerQueryValueW.argtypes = [C.c_void_p, W.LPCWSTR, C.POINTER(C.c_void_p), C.POINTER(C.c_uint)]


def processes():
    """pid -> (exe name, parent pid)"""
    snap, out = k32.CreateToolhelp32Snapshot(2, 0), {}
    e = Entry(size=C.sizeof(Entry))
    ok = k32.Process32FirstW(snap, C.byref(e))
    while ok:
        out[e.pid] = (e.exe, e.parent)
        ok = k32.Process32NextW(snap, C.byref(e))
    k32.CloseHandle(snap)
    return out


def pids():
    """Only the numbers, fifty times faster than processes()."""
    b, n = (W.DWORD * 8192)(), W.DWORD()
    return frozenset(b[:n.value // 4]) if k32.K32EnumProcesses(b, C.sizeof(b), C.byref(n)) else frozenset()


def top(pid, procs):
    """The first process of the same program: browsers and Discord play sound from a child process."""
    seen, name = set(), procs[pid][0].lower()
    while pid not in seen:
        seen.add(pid)
        up = procs[pid][1]
        if up not in procs or procs[up][0].lower() != name:
            break
        pid = up
    return pid


def sessions(dll):
    b = (W.DWORD * 1024)()
    n = dll.osp_sessions(b, 512)
    out = {}
    for i in range(n):
        out[b[i * 2]] = out.get(b[i * 2], False) or bool(b[i * 2 + 1])
    return out


def find(dll, exe, procs=None):
    """The process to capture for a program name, or None when it is not running."""
    procs = procs or processes()
    tops = {top(p, procs) for p, (n, _) in procs.items() if n.lower() == exe.lower()}
    if len(tops) > 1:  # several copies are open: take the one that makes sound
        best = {top(p, procs): on for p, on in sorted(sessions(dll).items(), key=lambda kv: kv[1]) if p in procs}
        hit = [t for t in tops if t in best]
        if hit:
            return max(hit, key=lambda t: (best[t], -t))
    return min(tops, default=None)


_labels = {}


def label(pid, exe):
    """Friendly name, e.g. "Google Chrome" for chrome.exe."""
    if exe in _labels:
        return _labels[exe]
    name = os.path.splitext(exe)[0]
    h = k32.OpenProcess(0x1000, False, pid)
    if h:
        path, n = C.create_unicode_buffer(1024), W.DWORD(1024)
        if k32.QueryFullProcessImageNameW(h, 0, path, C.byref(n)):
            size = ver.GetFileVersionInfoSizeW(path.value, None)
            data, p, ln = C.create_string_buffer(size or 1), C.c_void_p(), C.c_uint()
            if size and ver.GetFileVersionInfoW(path.value, 0, size, data) and ver.VerQueryValueW(data, r'\VarFileInfo\Translation', C.byref(p), C.byref(ln)) and ln.value >= 4:
                lang = '%04x%04x' % tuple((C.c_uint16 * 2).from_address(p.value))
                if ver.VerQueryValueW(data, rf'\StringFileInfo\{lang}\FileDescription', C.byref(p), C.byref(ln)) and ln.value > 1:
                    name = C.wstring_at(p.value).strip()[:40] or name
        k32.CloseHandle(h)
    _labels[exe] = name
    return name


def listing(dll):
    """Programs that have sound open now, the ones making sound first."""
    procs, me, out = processes(), os.getpid(), {}
    for pid, on in sessions(dll).items():
        if pid not in procs:
            continue
        chain, p = set(), pid  # leave out OSP and its own window
        while p in procs and p not in chain:
            chain.add(p)
            p = procs[p][1]
        exe = procs[pid][0]
        if me in chain or exe.lower() in HIDE:
            continue
        t = top(pid, procs)
        old = out.get(exe.lower())
        out[exe.lower()] = {'app': exe, 'name': label(t, exe), 'on': on or bool(old and old['on'])}
    return sorted(out.values(), key=lambda a: (not a['on'], a['name'].lower()))
