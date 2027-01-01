"""The window and the page in it. The page is a small browser (WebView2) with processes of its own, so it is only there while somebody can
see it: a while after the window was hidden next to the clock it is thrown away, and it is made again when the window opens. Sound, pads,
hotkeys and the remote control do not need it.

Everything here belongs to the thread of the window. Without this OSP still has a normal window."""
import gc
import os
import shutil
import threading
import time

AWAY = float(os.environ.get('OSP2_AWAY') or 45)  # seconds next to the clock until the page goes
LIGHT = '--in-process-gpu --enable-features=NetworkServiceInProcess2 --disable-breakpad'  # two processes less
ENV = 'WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS'


def prepare(dll, box, icon, app, hidden=False, closed=lambda now: None):
    """box gets: hwnd, framed, tray, browser_gone. app(): the App, or nothing while it still starts."""
    import System.Windows.Forms as Forms
    from System import Action
    from webview.platforms import edgechromium, winforms
    Edge, Form = edgechromium.EdgeChrome, winforms.BrowserView.BrowserForm
    ready = Edge.on_webview_ready

    class Page:
        """Stands where pywebview expects its browser, and makes the real one when it is needed."""

        def __init__(self, form, window, folder):
            self.form, self.window, self.folder, self.edge = form, window, folder, None
            self.js_result_semaphore = threading.Semaphore(0)
            self.low, self.crashes, self.made, self.light = False, [], 0, not os.environ.get('OSP2_PLAIN_PAGE')
            try:
                box['hwnd'] = form.Handle.ToInt64()
                if not os.environ.get('OSP2_PLAIN_WINDOW'):
                    small = form.WindowState
                    box['framed'] = dll.osp_frame(box['hwnd']) == 0
                    form.WindowState = small  # a start as a minimised window is forgotten when the frame changes
            except Exception as e:
                print('[window] normal title bar:', e)
            form.FormClosed += lambda s, e: box.get('browser_gone') or closed(str(e.CloseReason) == 'WindowsShutDown')
            form.Resize += lambda *_: self.look()
            form.VisibleChanged += lambda *_: self.look()
            self.timer = Forms.Timer()
            self.timer.Interval = max(1, int(AWAY * 1000))
            self.timer.Tick += lambda *_: self.leave()
            try:
                from osp2.tray import Tray
                box['tray'] = Tray(form, icon, app)
                box['tray'].before_hiding = lambda: self.rest(True)
            except Exception as e:  # then closing the window ends OSP, as before
                print('[tray]', e)
            if not hidden:
                self.wake()
            elif 'tray' not in box:  # nothing next to the clock to open it with
                self.wake()
                form.BeginInvoke(Action(self.small))

        def __getattr__(self, name):
            return getattr(self.__dict__.get('edge'), name)

        @property
        def webview(self):
            return self.edge.webview if self.edge else self.form

        def small(self):
            self.form.WindowState = Forms.FormWindowState.Minimized
            self.form.Show()

        def wake(self):
            if self.edge:
                return
            self.made += 1
            self.low = False
            before = os.environ.get(ENV)
            if self.light:
                os.environ[ENV] = f'{LIGHT} {before or ""}'.strip()
            try:
                # a folder of its own every time, because the browser from before may still be closing
                self.edge = Edge(self.form, self.window, f'{self.folder}-{self.made}')
            finally:
                if before is None:
                    os.environ.pop(ENV, None)
                else:
                    os.environ[ENV] = before

        def look(self):
            """After the window was shown, hidden or minimised."""
            try:
                seen = self.form.Visible and self.form.Opacity > 0  # pywebview shows a hidden window for a moment, without anybody seeing it
                if seen:
                    self.timer.Stop()
                    self.wake()
                elif not self.timer.Enabled and not self.form.Visible:
                    self.timer.Start()
                self.rest(not seen or self.form.WindowState == Forms.FormWindowState.Minimized)
            except Exception as e:
                print('[window]', e)

        def rest(self, low):
            """Nobody sees the page: it stops drawing and gives memory back."""
            if self.low == low or not self.edge:  # a hidden window says of everything in it that it is hidden, so this is remembered here
                return
            self.low = low
            try:
                view = self.edge.webview
                view.Visible = not low
                if view.CoreWebView2:
                    level = type(view.CoreWebView2.MemoryUsageTargetLevel)
                    view.CoreWebView2.MemoryUsageTargetLevel = level.Low if low else level.Normal
            except Exception as e:
                print('[window]', e)

        def leave(self):
            a = app()
            if self.form.Visible:
                self.timer.Stop()
            elif self.edge and a and not a._at.get('busy'):  # with an open dialog it stays, or what was typed in there would be lost
                self.timer.Stop()
                self.drop()
                a.typing(False)
                threading.Thread(target=self._alone, args=(a,), daemon=True, name='osp-alone').start()

        def _alone(self, a):
            """The page asks for news all the time, and OSP tidies up at that moment. While there is no page this does it."""
            while not self.edge:
                time.sleep(5)
                try:
                    a.tick(-1, 'nobody')
                except Exception as e:
                    print('[window]', e)

        def drop(self):
            edge, self.edge = self.edge, None
            if not edge:
                return
            from System import GC
            from System.Diagnostics import Process
            folder, browser = edge.user_data_folder, None
            try:
                browser = Process.GetProcessById(int(edge.webview.CoreWebView2.BrowserProcessId))
            except Exception:  # it is gone already
                pass
            self.form.Controls.Remove(edge.webview)
            edge.webview.Dispose()

            def tidy():
                try:
                    if browser and not browser.WaitForExit(10000):
                        browser.Kill()
                        browser.WaitForExit(3000)
                except Exception as e:
                    print('[window]', e)
                for _ in range(10):
                    shutil.rmtree(folder, ignore_errors=True)
                    if not os.path.exists(folder):
                        break
                    time.sleep(.5)
                gc.collect()  # Python and .NET hold each other's halves of the old page
                GC.Collect()
                GC.WaitForPendingFinalizers()
                gc.collect()
                GC.Collect()
            threading.Thread(target=tidy, daemon=True, name='osp-tidy').start()

        def clear_user_data(self):  # the window has closed for good
            if self.edge:
                self.edge.clear_user_data()

        def gone(self):
            """The browser behind the page ended by itself, for example with the graphics driver. It is made again, the careful way."""
            now = time.monotonic()
            self.crashes = [t for t in self.crashes if now - t < 60] + [now]
            if len(self.crashes) < 4:
                self.light = False
                self.drop()
                if self.form.Visible:
                    self.wake()
                return
            box['browser_gone'] = True
            if 'tray' in box:
                box['tray'].quitting = True
            self.form.Close()

    def new_ready(edge, sender, args):
        page = edge.form.browser if getattr(edge.form, 'browser', None) else None
        try:
            if args.IsSuccess:
                core = sender.CoreWebView2
                core.Settings.IsNonClientRegionSupportEnabled = True
                core.ProcessFailed += lambda s, a: failed(edge, a)
            else:
                print('[window] the page could not start:', args.InitializationException)
        except Exception as e:
            print('[window]', e)
        ready(edge, sender, args)
        if page and page.edge is edge and (not edge.form.Visible or edge.form.WindowState == Forms.FormWindowState.Minimized):
            edge.webview.Visible = True  # it started this way: the page has to be told once that nobody sees it
            page.low = False
            page.rest(True)

    last = [-99]

    def failed(edge, a):
        kind = str(a.ProcessFailedKind)
        print('[window] a part of the page stopped:', kind)
        now = time.monotonic()
        if 'Render' in kind and now - last[0] > 5:
            last[0] = now
            edge.webview.Reload()
        elif 'BrowserProcessExited' in kind and edge.form.browser.edge is edge:
            edge.form.BeginInvoke(Action(edge.form.browser.gone))  # not from inside its own message

    Edge.on_webview_ready = new_ready
    edgechromium.EdgeChrome = Page
    # pywebview colours the title bar by the Windows theme. OSP does that by its own look.
    Form.update_title_bar_theme = lambda self: None
