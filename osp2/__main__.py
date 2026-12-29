"""Starts the OSP 2 window. Run: python -m osp2"""
import ctypes
import json
import os
import sys
import threading
import time

TITLE = 'OSP 2'
MUTEX = 'Local\\OSP2-single-instance'
COLORS = {'md': '#bfc5cf', 'yoru': '#0d0e11', 'liminal': '#c4d5ce', 'candy': '#8a62d2', 'ocean': '#031019', 'carnival': '#e2483d', 'horizon': '#07060c', 'velvet': '#16060b'}  # the window before the page is there


def fatal(text, kind=0x10):
    return ctypes.windll.user32.MessageBoxW(None, text, TITLE, kind)


def find_window():
    """The window of the OSP that is open. The page inside has a hidden window with the same title, so the kind counts too."""
    u, h, kind = ctypes.windll.user32, 0, ctypes.create_unicode_buffer(80)
    u.FindWindowExW.restype = ctypes.c_void_p
    while h := u.FindWindowExW(None, ctypes.c_void_p(h), None, TITLE):
        u.GetClassNameW(ctypes.c_void_p(h), kind, 80)
        if kind.value.startswith('WindowsForms'):
            return h
    return 0


def wait_for_old():
    """After an update: the old version needs a moment to save and close."""
    k = ctypes.windll.kernel32
    for _ in range(120):
        h = k.CreateMutexW(None, False, MUTEX)
        busy = k.GetLastError() == 183
        k.CloseHandle(ctypes.c_void_p(h))
        if not busy:
            return
        time.sleep(.25)


def take_over(window, took):
    """An older OSP is running and this one is newer: it closes and this one goes on. False: it stays, for example because it records."""
    from osp2 import copies, tray
    from osp2.library import data_dir
    old = copies.older(window)
    if not old:
        return False
    pid, file, v = old
    if copies.recording([data_dir(), os.path.join(os.path.dirname(file), 'OSP2-Data')]):
        fatal(f'OSP {copies.text(v)}, an older version, is recording right now, so it stays open.\n\nFinish the recording, then open this one again.', 0x40)
        return False
    if not copies.close(window, pid, tray.QUIT, 12):
        if pid not in copies.end_stuck():  # it was asked to go and records nothing, so it hangs
            return False
    took.update(version=copies.text(v), file=file)
    return True


def alone():
    """True when no other OSP is there. From then on this one is it. Nothing is held on to otherwise, or two that wait would wait for each other."""
    k = ctypes.windll.kernel32
    mutex = k.CreateMutexW(None, False, MUTEX)
    if k.GetLastError() != 183:
        return True
    k.CloseHandle(ctypes.c_void_p(mutex))
    return False


def already_running(quiet=False, took=None, patience=10):
    """took: gets the version and the file of an older OSP that made room for this one."""
    u = ctypes.windll.user32
    if alone():
        return False
    if quiet:
        return True
    from osp2 import copies, tray
    from osp2.library import data_dir
    tried, silent, end = False, None, time.monotonic() + patience + 8
    while time.monotonic() < end:
        w = find_window()
        if w and not tried and took is not None:
            tried = True
            if take_over(w, took):
                wait_for_old()
                if alone():
                    return False
            silent, end = None, time.monotonic() + patience + 8
            continue
        if w:
            h = ctypes.c_void_p(w)
            if not tray.signal(tray.SHOW):  # an old version, or one that is still starting
                u.ShowWindow(h, 9) if u.IsIconic(h) else None
                u.SetForegroundWindow(h)
                return True
            for _ in range(20):  # one that is closing right now takes the message, but never shows itself
                if u.IsWindowVisible(h):
                    return True
                time.sleep(.1)
        if w or tray.there(tray.SHOW):  # it is closing: normally that takes a few seconds, but it can get stuck
            silent = silent or time.monotonic()
            if time.monotonic() - silent > patience and not (w and copies.recording([data_dir()])):
                copies.end_stuck()
                silent = None
        if alone():
            return False
        time.sleep(.25)
    fatal('OSP 2 is still starting or closing in the background. Wait a moment and try again.\n\nIf this keeps happening, restart the PC.')
    return True


class Log:
    """What libraries and OSP print, with the time. The .exe has no console, and a file is easier to send than a screenshot."""

    def __init__(self, path):
        self.lock, self.new, self.left = threading.Lock(), True, 3_000_000
        path.parent.mkdir(parents=True, exist_ok=True)
        if path.exists() and path.stat().st_size > 400_000:
            os.replace(path, path.with_suffix('.old.log'))
        self.f = open(path, 'a', encoding='utf-8', errors='replace', buffering=1)

    def write(self, s):
        with self.lock:
            self.left -= len(s)
            if self.left < 0:  # the same error over and over must not fill the disk
                return len(s)
            for line in s.splitlines(True):
                self.f.write((time.strftime('%m-%d %H:%M:%S  ') if self.new else '') + line)
                self.new = line.endswith('\n')
        return len(s)

    def flush(self):
        self.f.flush()

    def fileno(self):
        return self.f.fileno()


class Guard:
    """Notices when OSP died. After two failed starts in a row the next one opens no device, so a broken driver cannot lock you out."""

    def __init__(self, folder):
        self.file, last = folder / 'run.txt', ''
        try:
            last = self.file.read_text()
        except OSError:
            pass
        self.failed = int(last.split()[1]) if last.startswith('starting ') and last.split()[1].isdigit() else 0
        self.careful = self.failed >= 2
        self._write(f'starting {self.failed + 1}')
        t = threading.Timer(45, self._write, ('running',))
        t.daemon = True
        t.start()
        self.timer = t

    def _write(self, s):
        try:
            self.file.write_text(s)
        except OSError:
            pass

    def done(self):
        self.timer.cancel()
        self._write('closed')


def start_log(root):
    if getattr(sys, 'frozen', False) or sys.stdout is None or os.environ.get('OSP2_LOG'):
        try:
            sys.stdout = sys.stderr = Log(root / 'logs' / 'osp2.log')
            import faulthandler
            faulthandler.enable(sys.stderr)
        except OSError:
            sys.stdout = sys.stdout or open(os.devnull, 'w')
            sys.stderr = sys.stderr or open(os.devnull, 'w')
    # Windows starts OSP again after a crash or a hang, not after a normal end or a restart of the PC
    ctypes.windll.kernel32.RegisterApplicationRestart('--again', 8)


def prepare_window(dll, box, icon, app, hidden=False, closed=lambda now: None):
    """Own title bar, a page that recovers, and less memory while minimised. Everything here is optional: without it OSP has a normal window."""
    from webview.platforms import edgechromium, winforms
    Edge, Form = edgechromium.EdgeChrome, winforms.BrowserView.BrowserForm
    init, ready = Edge.__init__, Edge.on_webview_ready
    tray_wanted = lambda: not app() or app()._s['tray']

    def new_init(self, form, window, cache_dir):
        init(self, form, window, cache_dir)
        try:
            box['hwnd'] = form.Handle.ToInt64()
            if not os.environ.get('OSP2_PLAIN_WINDOW'):
                small = form.WindowState
                box['framed'] = dll.osp_frame(box['hwnd']) == 0
                form.WindowState = small  # a start as a minimised window is forgotten when the frame changes
            form.FormClosed += lambda s, e: box.get('browser_gone') or closed(str(e.CloseReason) == 'WindowsShutDown')
            form.Resize += lambda *_: rest(self, form)
            form.VisibleChanged += lambda *_: rest(self, form)
        except Exception as e:
            print('[window] normal title bar:', e)
        try:
            from osp2.tray import Tray
            box['tray'] = Tray(form, icon, app)
            box['tray'].before_hiding = lambda: rest(self, form, True)
        except Exception as e:  # then closing the window ends OSP, as before
            print('[tray]', e)

    def rest(self, form, low=None):
        try:
            if low is None:
                low = str(form.WindowState) == 'Minimized' or not form.Visible
            if box.get('resting', False) != low:  # a hidden window says of everything in it that it is hidden, so this is remembered here
                box['resting'] = low
                self.webview.Visible = not low
                core = self.webview.CoreWebView2
                if core:
                    level = type(core.MemoryUsageTargetLevel)
                    core.MemoryUsageTargetLevel = level.Low if low else level.Normal
        except Exception as e:
            print('[window]', e)

    def new_ready(self, sender, args):
        try:
            if args.IsSuccess:
                core = sender.CoreWebView2
                core.Settings.IsNonClientRegionSupportEnabled = True
                core.ProcessFailed += lambda s, a: failed(self, a)
            else:
                print('[window] the page could not start:', args.InitializationException)
        except Exception as e:
            print('[window]', e)
        ready(self, sender, args)
        if hidden and ('tray' not in box or not args.IsSuccess):  # nothing next to the clock to open it with
            self.form.WindowState = type(self.form.WindowState).Minimized
            self.form.Show()
        if str(self.form.WindowState) == 'Minimized' or not self.form.Visible:  # it started this way: the page has to be told once that nobody sees it
            self.webview.Visible = True
            box['resting'] = False
            rest(self, self.form)
            if 'tray' in box and tray_wanted():
                box['tray'].hide()

    def failed(self, a):
        kind = str(a.ProcessFailedKind)
        print('[window] a part of the page stopped:', kind)
        now = time.monotonic()
        if 'Render' in kind and now - box.get('last', -99) > 5:
            box['last'] = now
            self.webview.Reload()
        elif 'BrowserProcessExited' in kind:
            box['browser_gone'] = True
            if 'tray' in box:
                box['tray'].quitting = True
            self.form.Close()

    Edge.__init__, Edge.on_webview_ready = new_init, new_ready
    # pywebview colours the title bar by the Windows theme. OSP does that by its own look.
    Form.update_title_bar_theme = lambda self: None


def main():
    test = next((a[12:] for a in sys.argv if a.startswith('--self-test=')), None)
    if test is not None:  # an older OSP asks whether this one works here, before it updates itself
        import osp2.update
        try:
            code = osp2.update.self_test(test)
        except Exception:
            code = 4
        os._exit(code)
    if '--updated' in sys.argv:
        wait_for_old()
    took = {}
    if already_running('--startup' in sys.argv, took):
        if '--startup' not in sys.argv:  # perhaps an old copy that Windows started: next time it starts this one
            try:
                from osp2 import startup
                startup.repair()
            except OSError:
                pass
        return
    small = '--min' in sys.argv  # started by Windows: stay out of the way
    import osp2  # noqa: F401  settings for numpy have to come first
    from osp2.engine import base_dir, load_dll
    from osp2.library import data_dir
    from osp2.server import Hub
    root = data_dir()
    start_log(root)
    try:
        (root / 'logs').mkdir(parents=True, exist_ok=True)
    except OSError as e:
        return fatal(f'OSP 2 cannot write to its folder.\n\n{root}\n\n{e}')
    guard = Guard(root / 'logs')
    ui = base_dir() / 'ui'
    hub, box, state = Hub(ui), {}, {}
    hidden = small  # with the icon next to the clock there is no window at all until somebody wants it
    try:
        s = json.loads((root / 'osp2.json').read_text(encoding='utf-8'))['settings']
        hidden = small and s.get('tray', True)
        hub.look = s['theme']
    except Exception:
        pass
    if hub.look not in COLORS:
        hub.look = 'md'

    def boot():  # sound and window start side by side
        try:
            from osp2.app import App, Bridge
            app = state['app'] = App(hub=hub, careful=guard.careful)
            for _ in range(200):  # the page needs to know which kind of title bar it has
                if 'hwnd' in box or state.get('plain'):
                    break
                time.sleep(.05)
            app._hwnd, app._framed = box.get('hwnd', 0), box.get('framed', False)
            app._window = state.get('win')
            app._tray = box.get('tray')
            if app._tray:
                app._tray.call(app._tray.look)
            app._ask_cable = '--add-cable' in sys.argv
            app._took = took
            hub.attach(app, Bridge(app))
            app._begin()
        except Exception as e:
            import traceback
            traceback.print_exc()
            fatal(f'OSP 2 could not start its audio engine.\n\n{e}\n\nMore about it is in {root / "logs"}')
            os._exit(1)

    t = threading.Thread(target=boot, daemon=True)
    t.start()
    once, back = threading.Lock(), threading.Event()

    def finish():
        """Saves and closes everything. Whoever comes second waits until it is done."""
        with once:
            if not state.get('finished'):
                state['finished'] = True
                t.join(60)
                if state.get('app'):
                    state['app']._close()
                guard.done()

    def closed(now):
        """The window is closed. Its thread belongs to Windows, and now and then that never ends: then OSP would stay without a
        window, and could not be opened again. So OSP saves right away, and does not wait long for that thread."""
        def end():
            finish()
            if not back.wait(4):
                print('[window] Windows did not finish closing the window, so OSP ended without waiting for it')
            os._exit(0)
        for f, wait in ((end, 0), (lambda: os._exit(0), 15)):  # a device that never answers must not keep OSP either
            x = threading.Timer(wait, f)
            x.daemon = True
            x.start()
        if now:  # Windows is going down and does not wait after this
            time.sleep(.1)
            if once.acquire(timeout=4):
                once.release()
    try:
        import webview
        from webview.platforms import winforms
        if winforms.renderer != 'edgechromium':
            raise ImportError('WebView2 is not installed')
        prepare_window(load_dll(), box, ui / 'icon.ico', lambda: state.get('app'), hidden, closed)
        state['win'] = win = webview.create_window(TITLE, hub.url, width=1360, height=890, min_size=(980, 670), background_color=COLORS[hub.look], minimized=small and not hidden, hidden=hidden)
        webview.start(debug=bool(os.environ.get('OSP2_DEBUG')), icon=str(ui / 'icon.ico'), private_mode=True)
        back.set()
        opened = win.native is not None and not box.get('browser_gone')
    except Exception as e:
        print('[window]', e)
        opened = False
    if not opened:  # without WebView2 the page still works in any browser
        state['plain'] = True
        t.join(60)
        if fatal('OSP 2 cannot open its own window. It needs the free Microsoft Edge WebView2 Runtime, which Windows 11 includes:\n'
                 'https://go.microsoft.com/fwlink/p/?LinkId=2124703\n\nOpen OSP in your browser instead?', 0x24) == 6:
            import webbrowser
            webbrowser.open(hub.url)
            fatal('OSP is running in your browser.\n\nPress OK here to close OSP.', 0x40)
    finish()
    os._exit(0)  # the libraries of the window may hang here as well


if __name__ == '__main__':
    main()
