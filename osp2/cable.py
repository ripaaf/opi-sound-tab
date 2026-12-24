"""The virtual cable that comes with OSP: VB-CABLE by VB-Audio, untouched.

Windows only loads sound drivers that Microsoft has signed, so OSP cannot bring a cable of its own. VB-Audio allows to
pass VB-CABLE on together with another program (https://vb-audio.com/Services/licensing.htm), as long as everybody can see
where it comes from and that it is donationware. So the package stays as it is, VB-Audio's own setup installs it, and
OSP only gives it another name afterwards."""
import ctypes
import hashlib
import shutil
import zipfile
from ctypes import wintypes
from pathlib import Path

PACK = 'VBCABLE_Driver_Pack46.zip'
SHA256 = 'bc44e8974191a5a2427d6c979e2dab08dbb09925f3f435dfa2f0ba3e45b6eb90'
SETUP = 'VBCABLE_Setup_x64.exe'
TAIL = '(VB-Audio Virtual Cable)'
NAME = 'OSP Virtual Cable'


class Info(ctypes.Structure):
    _fields_ = [('size', wintypes.DWORD), ('mask', wintypes.ULONG), ('hwnd', wintypes.HWND), ('verb', wintypes.LPCWSTR), ('file', wintypes.LPCWSTR), ('args', wintypes.LPCWSTR),
                ('dir', wintypes.LPCWSTR), ('show', ctypes.c_int), ('inst', wintypes.HINSTANCE), ('idl', ctypes.c_void_p), ('cls', wintypes.LPCWSTR), ('key', wintypes.HKEY),
                ('hot', wintypes.DWORD), ('icon', wintypes.HANDLE), ('process', wintypes.HANDLE)]


def unpack(pack, to):
    """The setup, fresh from the checked package. It stays there, because the same program removes the cable again."""
    try:
        data = Path(pack).read_bytes()
    except OSError:
        raise ValueError('This copy of OSP came without the cable. Get it from vb-cable.com.') from None
    if hashlib.sha256(data).hexdigest() != SHA256:
        raise ValueError('The cable package is damaged. Download OSP again.')
    to = Path(to)
    shutil.rmtree(to, ignore_errors=True)
    try:
        to.mkdir(parents=True, exist_ok=True)
        with zipfile.ZipFile(pack) as z:
            z.extractall(to)
    except OSError as e:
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
