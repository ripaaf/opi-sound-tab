"""The virtual cable that OSP can install: VB-CABLE by VB-Audio.

Windows only loads sound drivers that Microsoft has signed, so OSP cannot bring a cable of its own. OSP contains nothing of VB-CABLE.
When the user asks for it, the untouched package comes from VB-Audio's site, VB-Audio's own setup installs it, and OSP only gives
the cable another name afterwards. It is donationware, and OSP says so: https://vb-audio.com/Services/licensing.htm"""
import ctypes
import hashlib
import io
import shutil
import urllib.request
import zipfile
from ctypes import wintypes
from pathlib import Path

PACK = 'VBCABLE_Driver_Pack46.zip'
URL = f'https://download.vb-audio.com/Download_CABLE/{PACK}'
BIGGEST = 20 << 20
SHA256 = 'bc44e8974191a5a2427d6c979e2dab08dbb09925f3f435dfa2f0ba3e45b6eb90'
SETUP = 'VBCABLE_Setup_x64.exe'
TAIL = '(VB-Audio Virtual Cable)'
NAME = 'OSP Virtual Cable'


class Info(ctypes.Structure):
    _fields_ = [('size', wintypes.DWORD), ('mask', wintypes.ULONG), ('hwnd', wintypes.HWND), ('verb', wintypes.LPCWSTR), ('file', wintypes.LPCWSTR), ('args', wintypes.LPCWSTR),
                ('dir', wintypes.LPCWSTR), ('show', ctypes.c_int), ('inst', wintypes.HINSTANCE), ('idl', ctypes.c_void_p), ('cls', wintypes.LPCWSTR), ('key', wintypes.HKEY),
                ('hot', wintypes.DWORD), ('icon', wintypes.HANDLE), ('process', wintypes.HANDLE)]


def fetch(to, opener=urllib.request.urlopen):
    """The package from VB-Audio's own site, or the copy that is already here. Used only if it is exactly the one OSP was tested with."""
    to = Path(to)
    good = lambda data: hashlib.sha256(data).hexdigest() == SHA256
    try:
        if good(to.read_bytes()):
            return to
    except OSError:
        pass
    try:
        with opener(urllib.request.Request(URL, headers={'User-Agent': 'OSP2'}), timeout=30) as r:
            data = r.read(BIGGEST + 1)
    except (OSError, ValueError) as e:
        print('[cable]', repr(e))
        raise ValueError('OSP could not get the cable from vb-audio.com. Is the internet on?') from None
    if not good(data):  # VB-Audio may have a newer one
        raise ValueError('The cable on vb-audio.com is not the one OSP knows, so it was not used. Install it yourself from www.vb-cable.com, then choose "Plug one in" under Cables.')
    try:
        to.parent.mkdir(parents=True, exist_ok=True)
        to.write_bytes(data)
    except OSError as e:
        raise ValueError(f'The cable could not be saved: {e}') from None
    return to


def unpack(pack, to):
    """The setup, fresh from the package that fetch() checked. It stays there, because the same program removes the cable again."""
    to = Path(to)
    try:
        data = Path(pack).read_bytes()
        if hashlib.sha256(data).hexdigest() != SHA256:
            raise ValueError('The cable package is damaged. Try again.')
        shutil.rmtree(to, ignore_errors=True)
        to.mkdir(parents=True, exist_ok=True)
        with zipfile.ZipFile(io.BytesIO(data)) as z:
            z.extractall(to)
    except (OSError, zipfile.BadZipFile) as e:
        raise ValueError(f'The setup of the cable could not be unpacked: {e}') from None
    return to / SETUP


def run_setup(exe, hwnd=0):
    """Opens VB-Audio's setup, after Windows asked for permission, and waits until it is closed. False: permission was refused."""
    i = Info(size=ctypes.sizeof(Info), mask=0x40 | 0x100, hwnd=hwnd or None, verb='runas', file=str(exe), dir=str(Path(exe).parent), show=1)  # keep the process, wait for the start
    shell, k = ctypes.WinDLL('shell32', use_last_error=True), ctypes.WinDLL('kernel32')
    if not shell.ShellExecuteExW(ctypes.byref(i)):
        code = ctypes.get_last_error()
        if code == 1223:
            return False
        raise ValueError(f'Windows could not open the setup of the cable ({code}).')
    if i.process:
        k.WaitForSingleObject.argtypes, k.CloseHandle.argtypes = (wintypes.HANDLE, wintypes.DWORD), (wintypes.HANDLE,)
        k.WaitForSingleObject(i.process, 0xFFFFFFFF)
        k.CloseHandle(i.process)
    return True


def present():
    """Whether the driver is installed, also when Windows still waits for a restart to show it."""
    import winreg
    try:
        winreg.CloseKey(winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r'SYSTEM\CurrentControlSet\Services\VBAudioVACMME'))
        return True
    except OSError:
        return False
