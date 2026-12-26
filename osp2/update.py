"""Looks for a newer OSP on GitHub, and installs it when the user says so.

Only a version number is asked for, nothing about the user or this computer is sent. A download is used only if its SHA-256 is the one
GitHub lists for that file, and the new program has to start once before it takes the place of the old one.
"""
import ctypes
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path

from . import __version__

REPO = 'ripaaf/opi-sound-tab'
API = f'https://api.github.com/repos/{REPO}/releases/latest'
FILES = f'https://github.com/{REPO}/releases/download/'
PAGE = f'https://github.com/{REPO}/releases/latest'
EVERY = 24 * 3600
BIGGEST = 400 << 20


class UpdateError(Exception):
    """Something the user can understand."""


def number(text):
    """'v3.2.0' -> (3, 2, 0). Nothing for test versions and other names."""
    m = re.fullmatch(r'v?(\d{1,4})\.(\d{1,4})(?:\.(\d{1,4}))?', str(text).strip())
    return tuple(int(x or 0) for x in m.groups()) if m else None


def _open(url, timeout=15):
    return urllib.request.urlopen(urllib.request.Request(url, headers={'User-Agent': 'OSP2', 'Accept': 'application/vnd.github+json' if url == API else '*/*'}), timeout=timeout)


def program():
    """(kind, file): installed by the setup, one portable file, or running from the source code."""
    if not getattr(sys, 'frozen', False):
        return 'source', None
    exe = Path(sys.executable)
    return ('setup' if (exe.parent.parent / 'Uninstall.exe').is_file() else 'portable' if hasattr(sys, '_MEIPASS') and Path(sys._MEIPASS).parent != exe.parent else 'folder'), exe


class Updater:
    def __init__(self, say, busy, leave):
        """say(text, kind): tells the user. busy(): why it cannot restart now. leave(): closes OSP."""
        self.say, self.busy, self.leave = say, busy, leave
        self.state, self.new, self.error, self.pct, self.at = 'idle', None, '', 0, 0
        self.lock = threading.Lock()
        self.changed = lambda: None

    def info(self):
        n = self.new
        return {'state': self.state, 'version': n and n['version'], 'notes': n and n['notes'], 'pct': self.pct, 'error': self.error, 'can': program()[0] in ('setup', 'portable'), 'at': self.at, 'page': PAGE}

    def _set(self, state, error=''):
        self.state, self.error = state, error
        self.changed()

    # ---------------------------------------------------------------- look
    def latest(self):
        try:
            with _open(API) as r:
                d = json.loads(r.read(4 << 20))
        except urllib.error.HTTPError as e:
            if e.code == 404:
                return None  # nothing released yet
            raise UpdateError('GitHub is busy. Try again later.' if e.code in (403, 429) else f'GitHub answered with error {e.code}.') from None
        except (OSError, ValueError) as e:
            print('[update]', repr(e))
            raise UpdateError('OSP could not reach GitHub. Is the internet on?') from None
        v = number(d.get('tag_name')) if isinstance(d, dict) else None
        if not v or d.get('draft') or d.get('prerelease'):
            return None
        files = {a['name']: a for a in d.get('assets') or [] if isinstance(a, dict) and isinstance(a.get('name'), str)}
        return {'number': v, 'version': '.'.join(map(str, v)), 'notes': str(d.get('body') or '')[:4000], 'files': files}

    def check(self):
        """True when there is a newer version."""
        with self.lock:
            if self.state in ('loading', 'restarting'):
                return True
            self._set('checking')
            try:
                n = self.latest()
            except UpdateError as e:
                self._set('new' if self.new else 'idle', str(e))
                raise
            except Exception as e:
                print('[update]', repr(e))
                self._set('new' if self.new else 'idle', 'GitHub sent an answer that OSP does not understand.')
                raise UpdateError(self.error) from None
            self.at = int(time.time())
            self.new = n if n and n['number'] > number(__version__) else None
            self._set('new' if self.new else 'idle')
            return bool(self.new)

    def watch(self, wanted, told, tell):
        """In the background: soon after the start, then once a day. told/tell: each version is announced once."""
        def run():
            time.sleep(12)
            wait = tries = 0
            while True:
                if wait <= 0 and wanted():
                    wait, tries = EVERY, tries + 1
                    try:
                        if self.check() and self.state == 'new' and told() != self.new['version']:
                            self.say(f'OSP {self.new["version"]} is out. Open it under Setup or at the top of the window.', 'ok')
                            tell(self.new['version'])
                    except UpdateError as e:
                        print('[update]', e)
                        wait = 120 if tries < 4 else 3600  # no internet right now. Right after the PC started it only needs a moment
                    else:
                        tries = 0
                time.sleep(60)
                wait -= 60
        threading.Thread(target=run, daemon=True, name='osp-update').start()

    # ---------------------------------------------------------------- get
    def _fetch(self, name, to):
        a = self.new['files'].get(name)
        if not a:
            raise UpdateError(f'This release has no {name}.')
        url, digest, size = str(a.get('browser_download_url')), str(a.get('digest') or ''), a.get('size')
        if not url.startswith(FILES) or not re.fullmatch(r'sha256:[0-9a-f]{64}', digest) or not isinstance(size, int) or not 0 < size < BIGGEST:
            raise UpdateError('OSP cannot check that this download is genuine, so it was not used. Get it from the release page.')
        h, n = hashlib.sha256(), 0
        try:
            with _open(url, 30) as r, open(to, 'wb') as f:
                while x := r.read(1 << 17):
                    n += len(x)
                    if n > size:
                        break
                    h.update(x)
                    f.write(x)
                    pct = int(n * 100 / size)
                    if pct != self.pct:
                        self.pct = pct
                f.flush()
                os.fsync(f.fileno())
        except PermissionError:
            raise UpdateError(f'OSP may not write in {to.parent}. Move OSP to another folder, or get the new version from the release page.') from None
        except (OSError, ValueError) as e:
            print('[update]', repr(e))
            raise UpdateError('The download stopped. Try again.') from None
        if n != size or 'sha256:' + h.hexdigest() != digest:
            raise UpdateError('The download arrived damaged and was thrown away. Try again.')

    def install(self):
        kind, exe = program()
        if kind not in ('setup', 'portable'):
            raise UpdateError('This copy cannot update itself. Get the new version from the release page.')
        why = self.busy()
        if why:
            raise UpdateError(why)
        with self.lock:
            if not self.new or self.state != 'new':
                raise UpdateError('There is nothing to update.')
            self.pct = 0
            self._set('loading')
        threading.Thread(target=self._install, args=(kind, exe), daemon=True, name='osp-install').start()

    def _install(self, kind, exe):
        got = None
        try:
            if kind == 'setup':
                got = Path(tempfile.mkdtemp(prefix='osp2-update-')) / 'OSP2-Setup.exe'
                self._fetch('OSP2-Setup.exe', got)
                args = f'"{got}" /S /run /D={exe.parent.parent}'
            else:
                got = exe.with_name(exe.name + '.new.exe')
                self._fetch('OSP2-Portable.exe', got)
                self._try(got)
            why = self.busy()
            if why:
                raise UpdateError(why)
            if kind == 'portable':
                self._swap(exe, got)
                args = f'"{exe}" --updated'
            self._set('restarting')
            self._run(args)
            self.leave()
        except Exception as e:
            print('[update]', repr(e))
            if got:
                try:
                    got.unlink(missing_ok=True)
                except OSError:
                    pass
            self._set('new', str(e) if isinstance(e, UpdateError) else f'The update did not work: {e}')
            self.say(self.error, 'error')

    @staticmethod
    def _run(args, wait=0):
        """Starts a program that shares nothing with this one, which is about to go away."""
        env = {k: v for k, v in os.environ.items() if not k.startswith('_PYI') and k != '_MEIPASS2'}
        env['PYINSTALLER_RESET_ENVIRONMENT'] = '1'
        k = ctypes.windll.kernel32
        k.SetDllDirectoryW(None)
        try:
            p = subprocess.Popen(args, env=env, cwd=tempfile.gettempdir(), close_fds=True)
        finally:
            if hasattr(sys, '_MEIPASS'):
                k.SetDllDirectoryW(sys._MEIPASS)
        return p.wait(wait) if wait else None

    def _try(self, new):
        """The new program has to start once before it may replace the old one."""
        try:
            code = self._run(f'"{new}" --self-test={self.new["version"]}', 90)
        except (OSError, subprocess.TimeoutExpired) as e:
            print('[update]', repr(e))
            code = -1
        if code != 0:
            raise UpdateError('The new version does not start on this computer, so OSP kept the old one.')

    @staticmethod
    def _swap(exe, new):
        old = exe.with_name(exe.name + '.old')
        try:
            old.unlink(missing_ok=True)
            os.rename(exe, old)  # Windows allows this while it runs
        except OSError as e:
            raise UpdateError(f'OSP could not replace its own file ({e.strerror}). Get the new version from the release page.') from None
        try:
            os.rename(new, exe)
        except OSError:
            os.rename(old, exe)
            raise UpdateError('OSP could not put the new version in place, so it kept the old one.') from None


def tidy():
    """Remove what the last update left behind."""
    kind, exe = program()
    if kind == 'setup':
        for d in Path(tempfile.gettempdir()).glob('osp2-update-*'):
            if time.time() - d.stat().st_mtime > 600:
                shutil.rmtree(d, ignore_errors=True)
    if kind != 'portable':
        return

    def run():
        for _ in range(30):
            try:
                for x in ('.old', '.new.exe'):
                    exe.with_name(exe.name + x).unlink(missing_ok=True)
                return
            except OSError:  # the old one is still closing
                time.sleep(2)
    threading.Thread(target=run, daemon=True).start()


def self_test(version):
    """Exit code for the old version: can this one run here?"""
    from .engine import Engine, base_dir
    from .server import FILES as PAGES
    e = Engine(start=False)
    ok = __version__ == version and len(e.info['strip']) > 20 and e.clean()['mode'] == 2 and all((base_dir() / 'ui' / f).is_file() for f in ('index.html', 'app.js', 'core.js', 'style.css')) and PAGES
    import webview  # noqa: F401
    return 0 if ok else 3
