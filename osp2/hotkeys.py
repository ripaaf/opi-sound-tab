"""Global hotkeys. One keyboard hook handles press and release, so hold-to-play works.

Extra keys are allowed (holding W in a game must not block a sound), but extra modifiers are not:
"j" stays quiet when you press ctrl+j.
"""
import ctypes
import queue
import threading
import time

import keyboard

MODS = {'ctrl': 'ctrl', 'left ctrl': 'ctrl', 'right ctrl': 'ctrl', 'shift': 'shift', 'left shift': 'shift', 'right shift': 'shift',
        'alt': 'alt', 'left alt': 'alt', 'right alt': 'alt', 'alt gr': 'alt', 'windows': 'win', 'left windows': 'win', 'right windows': 'win', 'win': 'win'}
ORDER = ('ctrl', 'shift', 'alt', 'win')
VK = {'ctrl': (0x11,), 'shift': (0x10,), 'alt': (0x12,), 'win': (0x5B, 0x5C)}
_codes = {}


def _mod_codes():
    if not _codes:
        for name, m in MODS.items():
            try:
                for c in keyboard.key_to_scan_codes(name):
                    _codes[c] = m
            except ValueError:
                pass
    return _codes


def parse(text):
    """'ctrl+num 1' -> (mods, scan codes, is_keypad). Raises ValueError with a readable reason."""
    text = (text or '').strip().lower()
    if not text:
        raise ValueError('The hotkey is empty.')
    if ',' in text and text != ',' and not text.endswith('+,'):
        raise ValueError('Key sequences are not supported. Use one combination, like ctrl+1.')
    parts = [p.strip() for p in text.split('+')]
    if text == '+' or text.endswith('++'):
        parts = [p for p in parts if p] + ['plus']
    mods, key = set(), None
    for p in parts:
        if p in MODS:
            mods.add(MODS[p])
            continue
        if key is not None:
            raise ValueError(f'"{text}" has more than one main key. Use one key plus ctrl, shift or alt.')
        pad = p.startswith('num ') and p != 'num lock'
        try:
            key = (frozenset(keyboard.key_to_scan_codes(p[4:] if pad else p)), pad)
        except ValueError:
            raise ValueError(f'"{p or text}" is not a key on this keyboard.') from None
    if key is None:
        raise ValueError('Add a normal key, for example ctrl+1.')
    return frozenset(mods), key[0], key[1]


def normalize(text):
    text = (text or '').strip().lower()
    parse(text)
    parts = ['plus' if not p.strip() else p.strip() for p in text.split('+')] if '++' in text or text == '+' else [p.strip() for p in text.split('+')]
    seen = []
    for p in parts:
        if p not in seen:
            seen.append(p)
    mods = [m for m in ORDER if any(MODS.get(p) == m for p in seen)]
    return '+'.join(mods + [p for p in seen if p not in MODS])


def typed(text):
    """A key that also types something: a letter, a digit, a sign or the space bar. In another program it goes off with every word."""
    try:
        parts = normalize(text).split('+')
    except ValueError:
        return False
    return parts[-1] in ('space', 'plus', 'comma') or len(parts[-1]) == 1 if set(parts[:-1]) <= {'shift'} else False


class Hotkeys:
    """fire(target, down) is called on a worker thread, never inside the hook, so Windows cannot drop the hook."""

    def __init__(self, fire):
        self.fire = fire
        self.table = []
        self.enabled = True
        self.down = {}      # (scan code, keypad) -> targets started by this key
        self.seen = {}      # (scan code, keypad) -> time of the last press or repeat
        self.trust = False  # tests feed made-up keys, which Windows does not know about
        self.mods = set()   # held modifier scan codes
        self.learning = None
        self.error = ''
        self._q = queue.Queue()
        threading.Thread(target=self._work, daemon=True, name='osp-hotkeys').start()

    def start(self):
        try:
            _mod_codes()
            keyboard.hook(self._event)
        except Exception as e:
            self.error = f'Hotkeys are not available: {e}'
            print('[hotkeys]', self.error)

    def bind(self, items):
        """items: [(text, target)]. Returns the texts that are not valid."""
        table, bad = [], []
        for text, target in items:
            try:
                table.append((*parse(text), target))
            except ValueError:
                bad.append(text)
        self.table = table
        return bad

    def learn(self, done):
        self.learning = done

    def _event(self, e):
        code = e.scan_code or 0
        if code <= 0 and e.name:  # macro pads and tools like AutoHotkey may send a key without its scan code
            code = next((c for c in _safe(e.name) if c > 0), code)
        self._q.put((e.event_type == 'down', code, bool(e.is_keypad), e.name))

    def _work(self):
        while True:
            try:
                self.handle(*self._q.get())
            except Exception as e:
                print('[hotkeys]', e)

    def handle(self, down, code, pad, name):
        mod = _mod_codes().get(code)
        if mod:
            (self.mods.add if down else self.mods.discard)((code, mod))
            return
        k, now = (code, pad), time.monotonic()
        if not down:
            for t in self.down.pop(k, None) or ():
                self.fire(t, False)
            return
        last, self.seen[k] = self.seen.get(k, 0), now
        if k in self.down and now - last < 1.5:  # key repeat
            return
        for t in self.down.pop(k, None) or ():  # the release was lost, e.g. behind a UAC prompt
            self.fire(t, False)
        self.down[k] = []
        if not self.trust:
            self.mods = {(c, m) for c, m in self.mods if any(ctypes.windll.user32.GetAsyncKeyState(v) & 0x8000 for v in VK[m])}
        mods = {m for _, m in self.mods}
        if self.learning:
            done, self.learning = self.learning, None
            name = (name or '').lower()
            if name == 'esc' and not mods:
                return done(None)
            name = {'+': 'plus', ',': 'comma'}.get(name, name)
            if pad:
                name = 'num ' + name
            elif 'shift' in mods:  # shift+1 arrives as "!"; store the key itself
                name = next((c for c in '1234567890-=[];\'\\./`' if code in _safe(c)[:1]), name)
            return done('+'.join([m for m in ORDER if m in mods] + [name]))
        if not self.enabled:
            return
        hits = [t for m, codes, p, t in self.table if code in codes and p == pad and m == mods]
        self.down[k] = hits
        for t in hits:
            self.fire(t, True)


def _safe(name):
    try:
        return keyboard.key_to_scan_codes(name)
    except ValueError:
        return ()
