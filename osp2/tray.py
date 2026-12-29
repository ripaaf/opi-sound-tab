"""The icon near the clock. Closing the window only hides it, so the mic, the pads and the hotkeys go on. "Quit" in the menu ends OSP.

Everything with a window here belongs to the thread of the window. Other programs (a second start of OSP, the installer) use two
named events, because a hidden window cannot be asked to close in the usual way."""
import ctypes
import threading

SHOW, QUIT = 'Local\\OSP2-show', 'Local\\OSP2-quit'


def _k():
    k = ctypes.WinDLL('kernel32')
    k.CreateEventW.restype = k.OpenEventW.restype = ctypes.c_void_p
    k.WaitForMultipleObjects.argtypes = (ctypes.c_ulong, ctypes.c_void_p, ctypes.c_int, ctypes.c_ulong)
    return k


def there(name):
    k = _k()
    h = k.OpenEventW(0x100000, False, name)
    if h:
        k.CloseHandle(ctypes.c_void_p(h))
    return bool(h)


def signal(name):
    """Tells the OSP that is running to show itself or to quit. False: nobody listens (an older version, or none)."""
    k = _k()
    h = k.OpenEventW(2, False, name)
    if not h:
        return False
    ctypes.windll.user32.AllowSetForegroundWindow(-1)
    k.SetEvent(ctypes.c_void_p(h))
    k.CloseHandle(ctypes.c_void_p(h))
    return True


class Tray:
    def __init__(self, form, icon, app, title='OSP 2', names=(SHOW, QUIT)):
        """app(): the App, or nothing while it still starts."""
        import System.Windows.Forms as Forms
        from System import Action
        from System.Drawing import Icon
        self.form, self.app, self.quitting, self.Forms, self.Action = form, app, False, Forms, Action
        menu = Forms.ContextMenuStrip()
        self.items, self.before_hiding = {}, lambda: None
        for key, text, do in (('open', f'Open {title}', self.show), ('mute', 'Mute mic', lambda: self._do('mute')), ('stop', 'Stop all sounds', lambda: self._do('stop')), ('', '', None), ('quit', f'Quit {title}', self.quit)):
            if not key:
                menu.Items.Add(Forms.ToolStripSeparator())
                continue
            self.items[key] = i = Forms.ToolStripMenuItem(text)
            i.Click += lambda s, e, do=do: do()
            menu.Items.Add(i)
        self.items['open'].Font = type(menu.Font)(menu.Font, menu.Font.Style.Bold)
        menu.Opening += lambda s, e: self._look()
        self.icon = n = Forms.NotifyIcon()
        self.title, self.icons = title, self._draw(Icon(str(icon), Forms.SystemInformation.SmallIconSize))
        n.Icon, n.Text, n.ContextMenuStrip = self.icons[0], title, menu
        n.MouseClick += lambda s, e: self.show() if e.Button == Forms.MouseButtons.Left else None
        n.BalloonTipClicked += lambda s, e: self.show()
        n.Visible = True
        form.FormClosing += self._closing
        form.FormClosed += lambda s, e: self._gone()
        k = _k()
        h = (ctypes.c_void_p * 2)(*(k.CreateEventW(None, False, False, x) for x in names))
        threading.Thread(target=self._listen, args=(k, h), daemon=True, name='osp-tray').start()

    def _listen(self, k, h):
        while True:
            r = k.WaitForMultipleObjects(2, h, False, 0xFFFFFFFF)
            if r not in (0, 1):
                return
            self.call(self.quit if r else self.show)

    def call(self, do):
        """From any thread."""
        try:
            self.form.BeginInvoke(self.Action(do))
        except Exception as e:
            print('[tray]', e)

    @staticmethod
    def _draw(plain):
        """The icon, and the same one with a red dot for a muted mic."""
        from System.Drawing import Bitmap, Brushes, Graphics, Icon, Rectangle
        b = Bitmap(plain.Width, plain.Height)
        g, d = Graphics.FromImage(b), b.Width * 0.62
        g.DrawIcon(Icon.FromHandle(plain.Handle), Rectangle(0, 0, b.Width, b.Height))  # by its handle: .NET itself turns icons made of PNG pictures into noise
        g.SmoothingMode = g.SmoothingMode.AntiAlias
        g.FillEllipse(Brushes.White, float(b.Width - d), float(b.Height - d), float(d), float(d))
        g.FillEllipse(Brushes.Crimson, float(b.Width - d + 1), float(b.Height - d + 1), float(d - 2), float(d - 2))
        g.Dispose()
        return plain, Icon.FromHandle(b.GetHicon())

    def look(self):
        a = self.app()
        off = bool(a and a._s['strips']['mic'].get('mute'))
        self.icon.Icon, self.icon.Text = self.icons[off], self.title + (', mic muted' if off else '')

    def _look(self):
        a = self.app()
        self.items['mute'].Checked = bool(a and a._s['strips']['mic'].get('mute'))
        self.items['mute'].Enabled = self.items['stop'].Enabled = bool(a)

    def _do(self, what):
        a = self.app()
        if a:
            threading.Thread(target=a._fire, args=(('action', what), True), daemon=True).start()

    def hide(self):
        self.before_hiding()  # the page only notices this while the window is still there
        self.form.Hide()

    def show(self):
        f, state = self.form, self.Forms.FormWindowState
        f.Show()
        if f.WindowState == state.Minimized:
            f.WindowState = state.Normal
        f.Activate()

    def quit(self):
        self.quitting = True
        self.form.Close()

    def _closing(self, sender, e):
        a = self.app()
        if self.quitting or e.CloseReason != self.Forms.CloseReason.UserClosing or not a or not a._s['tray']:
            return
        e.Cancel = True
        self.hide()
        if not a._s.get('tray_told'):
            a._s['tray_told'] = True
            a._lib.save()
            self.icon.ShowBalloonTip(8000, 'OSP 2 is still running', 'Your mic, pads and hotkeys keep working. Right-click this icon to quit.', self.Forms.ToolTipIcon.Info)

    def _gone(self):
        self.icon.Visible = False
        self.icon.Dispose()
