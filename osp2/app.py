"""Everything the interface can ask for. Each public method of App is callable from the UI through Bridge."""
import base64
import ctypes
import json
import os
import subprocess
import tempfile
import threading
import re
import time
import webbrowser
import zipfile
from pathlib import Path

import numpy as np
import soundfile as sf

from . import __version__, apps, cable, copies, server, startup, update
from .engine import VIRTUAL, BUSES, IN_STRIP, NOUT, PROBE, SR, STRIPS, TAP_REC, FP, Engine
from .hotkeys import Hotkeys, normalize, typed
from .library import AUDIO_EXT, LONG, MEMORY_BUDGET, NBANKS, NPADS, TAKE_FMT, Library, clean_pad, num, pretty_name
from .presets import OLD_NATURAL, TONES, VOICES

TEST_SLOT, CHIME_SLOT, VIEW_SLOT, FIRST_SLOT, LAST_SLOT = 0, 1, 2, 8, 1000
START = {
    **{n: {} for n in STRIPS}, 'mic': {'routeB': 1, 'routeR': 1, 'mono': 1}, 'pads': {'routeA': 1, 'routeB': 1, 'routeR': 1, 'gain': -4},
}
OUT_NAMES = ('A Headphones', 'B Stream', 'C Aux', 'D Aux 2', 'E Aux 3', 'F Aux 4', 'Recording')
ACTIONS = {'stop': 'Stop all sounds', 'mute': 'Mute or unmute mic', 'ptt': 'Push to talk (hold)', 'replay': 'Save the last seconds',
           'record': 'Start or stop recording', 'voice': 'Voice effect on or off', 'bank_next': 'Next bank', 'bank_prev': 'Previous bank'}
DEFAULT_KEYS = {'stop': 'ctrl+shift+x', 'replay': 'ctrl+shift+s'}
PREFS = {'theme': 'md', 'motion': 'full', 'tone': 'raw', 'voice': 'off', 'power': True, 'bank': 0, 'ptt': False,
         'again': 'restart', 'again_max': 8, 'one': False,  # what pressing a playing pad does, copies at most, one pad at a time
         'rec_on': True, 'rec_keep': True, 'replay_sec': 30, 'rec_pre': 0, 'rec_fmt': 'wav', 'rec_max': 0, 'vox_open': [], 'start_min': True, 'updates': True, 'tray': True, 'share': False}
PAGE_PREFS = tuple(PREFS)
REMOTE_KNOBS = {'gain', 'mute', 'solo', 'mono'}  # what other devices may change in the mixer
CABLE_URL = 'https://vb-audio.com/Cable/'


class AppError(Exception):
    """A problem the user can understand and act on."""


class App:
    def __init__(self, root=None, engine=None, hotkeys=True, hub=None, careful=False):
        """careful: OSP kept crashing while it started, so it starts switched off."""
        self._e = engine or Engine()
        self._lib = Library(self._e.dll, root)
        self._lib.trouble = lambda text: self._say(text, 'error')
        self._hub = hub
        self._status = {}
        self._tray = None       # the icon near the clock
        self._took, self._old = {}, []  # the older OSP that made room for this one, and files of older versions
        self._cable_lock, self._ask_cable = threading.Lock(), False  # the installer promised a cable: the page asks for it
        self._hwnd = 0          # the window, when OSP draws its own title bar
        self._framed = False
        self._s = s = self._lib.settings
        self._window = None
        self._rev = 1
        self._events, self._count, self._seen = [], 0, {}
        self._soft = 0          # small changes that the page made itself, which other devices want to see too
        self._told = False
        self._at = {}           # where the page was when it was last seen, because it does not stay while the window is hidden
        self._slots = {}        # file -> [slot, frames, last used]
        self._slot_lock = threading.RLock()
        self._play_lock = threading.RLock()
        self._voices = {}       # voice id -> pad key
        self._rec = None
        self._rec_lock = threading.RLock()
        self._now = None        # the sound that a play button in the window started
        self._uploads = {}
        self._ptt = False
        self._last_voice = 'robot'
        self._cut_scenes = {}   # deleted scenes, for Undo
        if not s.get('strips'):  # new users start with a clean, tidy mic instead of a raw one
            s['strips'], s['tone'] = {'mic': {**START['mic'], **TONES['isolation']['p']}}, 'isolation'
            s['globals'] = {'tap0': TAP_REC}
        if s.get('tone') == 'natural' and 'room' not in (s['strips'].get('mic') or {}):  # until 3.2.0 it used the simple noise removal
            s['strips'].setdefault('mic', {}).update({k: TONES['natural']['p'][k] for k in ('iso_on', 'iso', 'room', 'nr_on', 'gate_on')})
        for n in STRIPS:
            s['strips'][n] = {**START[n], **self._sane('strip', s['strips'].get(n))}
            s['strips'][n].pop('solo', None)
        self._isolate()
        self._no_echo()
        s['buses'] = {b: self._sane('bus', (s.get('buses') or {}).get(b)) for b in BUSES}
        s['globals'] = self._sane('global', s.get('globals'))
        s.setdefault('devices', {})
        s.setdefault('remote', {'on': False, 'port': server.PORT, 'devices': {}})
        if careful:
            s['power'] = False
            self._lib.notice = 'OSP closed by itself while it was starting, so it is switched off now. Check your devices under Setup, then press the power button.'
        s.setdefault('keys', dict(DEFAULT_KEYS))
        s.setdefault('scenes', {})
        s['voice_keys'] = {k: v for k, v in dict(s.get('voice_keys') or {}).items() if k in VOICES and v}
        self._defaults()
        self._no_loops()
        self._push_all()
        self._remember()
        self._know_me()
        self._e.set('global', 0, 'tap1', 3)
        self._hot = Hotkeys(self._fire)
        self._rebind()
        self._hot.enabled = s['power']
        if hotkeys:
            self._hot.start()
        self._e.changed = self._moved
        if s['power']:
            self._open_devices()
        if hub and s['remote']['on']:
            try:
                hub.open_remote(s['remote']['port'])
            except OSError as e:
                self._say(f'Other devices cannot connect: {e}', 'error')
        threading.Thread(target=self._preload, daemon=True).start()
        self._up = update.Updater(self._say, lambda: 'Finish your recording first.' if self._rec else '', self.quit)
        self._up.changed = self._bump

    # ---------------------------------------------------------------- helpers
    def _sane(self, scope, params):
        info = self._e.info[scope]
        return {k: num(v, info[k]['min'], info[k]['max'], info[k]['def']) for k, v in dict(params or {}).items() if k in info}

    def _no_echo(self):
        """The sound of the speakers is always taken out of the mic. Only Raw keeps exactly what the mic hears."""
        self._s['strips']['mic']['aec'] = int(self._s.get('tone') != 'raw')

    def _isolate(self):
        s = self._s
        if not s.get('isolation'):  # voice isolation is the standard since 2.6: move everyone over once who used the old one
            s['isolation'] = True
            if s.get('tone') == 'natural':
                mic = s['strips']['mic']
                same = all(abs(mic.get(k, -99) - v) < .01 for k, v in OLD_NATURAL.items() if k != 'nr')  # the setup measures nr
                mic.update(TONES['isolation']['p'] if same else {k: TONES['isolation']['p'][k] for k in ('iso_on', 'iso', 'nr_on', 'gate_on')})
                s['tone'] = 'isolation'

    def _defaults(self):
        for k, v in PREFS.items():
            if k not in self._s or (k in self._RULES and not self._RULES[k](self._s[k])):
                self._s[k] = v
            elif isinstance(v, bool):
                self._s[k] = v if self._s[k] is None else bool(self._s[k])
        self._s['tone'] = self._s['tone'] if self._s['tone'] in TONES else 'raw'
        self._s['voice'] = self._s['voice'] if self._s['voice'] in VOICES else 'off'

    def _changed(self):
        self._rev += 1
        self._lib.save()

    def _say(self, text, kind='info'):
        self._count += 1
        self._events.append((self._count, {'text': text, 'kind': kind}, time.monotonic()))
        del self._events[:-20]

    def _new_events(self, page):
        """Every page (the window, a phone) sees each message once. A page that just opened does not get old ones."""
        page = str(page)[:20]
        seen, self._seen[page] = self._seen.get(page, 0 if page == 'main' else self._count), self._count
        if len(self._seen) > 60:
            self._seen = {'main': self._seen.get('main', 0), page: self._count}
        if seen >= self._count:
            return []
        now = time.monotonic()  # after hours next to the clock only what is new or went wrong matters
        return [e for n, e, t in self._events if n > seen and (e['kind'] == 'error' or now - t < 60)]

    def _moved(self, key, old, new):
        """A device came or went by itself. Say so, because silence is hard to explain."""
        self._rev += 1
        w = self._s['devices'].get(f'{key[0]}{key[1]}')
        if isinstance(w, dict) and (w.get('app') or w.get('bus')):
            return
        name = self._e.status[key].get('name') or (w or {}).get('name', '') if isinstance(w, dict) else self._e.status[key].get('name', '')
        name = (name or 'The device').split(' (')[0]
        if old == 'on' and new in ('missing', 'lost', 'error'):
            self._say(f'{name} is gone. OSP connects again by itself when it is back.', 'error')
        elif new == 'on' and old in ('missing', 'lost', 'error'):
            self._say(f'{name} is connected again', 'ok')

    def _push(self, scope, idx, name, value):
        if scope == 'strip' and idx == 0 and name == 'mute' and self._s['ptt'] and not self._ptt:
            value = 1
        if scope == 'strip' and idx == 0 and name == 'aec':
            self._e.echo = value > .5
        self._e.set(scope, idx, name, value)
        if scope == 'strip' and idx == 0 and name == 'mute' and self._tray:
            self._tray.call(self._tray.look)

    def _push_all(self):
        for i, n in enumerate(STRIPS):
            for k, spec in self._e.info['strip'].items():
                self._push('strip', i, k, self._s['strips'][n].get(k, spec['def']))
        for i, b in enumerate(BUSES):
            for k, spec in self._e.info['bus'].items():
                self._push('bus', i, k, self._s['buses'][b].get(k, spec['def']))
        for k in ('tap0', 'safety', 'preview'):
            self._push('global', 0, k, self._s['globals'].get(k, self._e.info['global'][k]['def']))

    def _open_devices(self):
        self._e.share = self._s['share']
        for key, want in sorted(list(self._s['devices'].items()), key=lambda d: d[0] == 'out0'):  # the headphones open differently when there is a cable
            kind, idx = key[:-1], int(key[-1])
            if kind in ('in', 'out') and want:
                try:
                    self._e.select(kind, idx, want)
                except Exception as e:
                    self._say(f'Could not open a device: {e}', 'error')
        self._rev += 1

    def _rebind(self):
        items = [(p['hotkey'], ('pad', k)) for k, p in dict(self._lib.pads).items() if p['hotkey']]
        items += [(v, ('act', a)) for a, v in dict(self._s['keys']).items() if v and a in ACTIONS]
        items += [(v, ('voice', k)) for k, v in dict(self._s['voice_keys']).items() if k in VOICES]
        self._bad_keys = self._hot.bind(items)

    # ---------------------------------------------------------------- state
    def state(self):
        s, e = self._s, self._e
        full = lambda scope, d: {k: d.get(k, v['def']) for k, v in e.info[scope].items()}
        return {
            'rev': self._rev,
            'strips': [full('strip', s['strips'][n]) for n in STRIPS], 'buses': [full('bus', s['buses'][b]) for b in BUSES],
            'globals': full('global', s['globals']),
            'pads': {k: {**p, 'missing': self._lib.missing(p), 'bad_key': p['hotkey'] in self._bad_keys} for k, p in dict(self._lib.pads).items()},
            'banks': self._lib.banks,
            'devices': e.devices, 'wanted': s['devices'], 'bends': s.get('bends', {}), 'cables': {str(i): bool(self._far_end(i)) for i in range(NOUT)},
            'feeds': {str(i): b for i in range(len(STRIPS)) if (b := self._fed_by(i)) is not None}, 'chat': [i for i in self._used() if self._is_chat(i)],
            'status': {f'{k}{i}': v for (k, i), v in dict(e.status).items()},
            'defaults': {k: (e.default_device(k) or {}).get('name', '') for k in ('in', 'out')},
            'typed': self._typed(), 'warnings': self._warnings(), 'hotkey_error': self._hot.error,
            'keys': s['keys'], 'voice_keys': s['voice_keys'], 'scenes': {k: v['name'] for k, v in dict(s['scenes']).items()},
            **{k: s[k] for k in PAGE_PREFS},
            'remote': {'on': bool(self._hub and self._hub.remote), 'live': sum(map(self._hub.online, list(s['remote']['devices']))) if self._hub else 0},
            'has_tray': bool(self._tray), 'cable': 'on' if self._vb_cable() else 'restart' if s.get('cable_wait') else '', 'ask_cable': self._ask_cable, 'old': self._old, 'ask_old': bool(self._old) and s.get('old_kept') != __version__, 'knows_me': bool(s.get('my_voice')), 'startup': startup.look(), 'update': self._up.new['version'] if self._up.new else '', 'first_run': self._lib.first_run, 'migrated': s.get('migrated', 0), 'notice': self._lib.notice,
            'takes': self._lib.list_takes(self._rec and self._rec['path']), 'folder': str(self._lib.root),
        }

    def about(self):
        """What never changes while OSP runs, so the page asks for it once."""
        plain = VOICES['off']['p']
        return {'at': self._at, 'version': __version__, 'info': self._e.info, 'npads': NPADS, 'in_strip': IN_STRIP, 'actions': ACTIONS, 'framed': self._framed,
                'tones': {k: {'label': v['label'], 'hint': v['hint']} for k, v in TONES.items()},
                'voices': {k: {'label': v['label'], 'group': v['group'], 'p': {x: y for x, y in v['p'].items() if y != plain[x]}} for k, v in VOICES.items()}}

    def tick(self, spec=-1, page='main'):
        playing, preview, alive = {}, None, set()
        by_slot = {v[0]: v for v in list(self._slots.values())}
        now, pos_now = self._now, None
        known = list(self._voices)  # before asking the engine, so a pad pressed meanwhile is never forgotten
        for slot, vid, route, pos in self._e.voices():
            alive.add(vid)
            if now and vid == now['vid']:
                pos_now = pos / SR
            if route:
                preview = round(pos / SR, 3) if route == 1 else preview
                continue
            key = self._voices.get(vid)
            if key and slot in by_slot:
                p = self._lib.pads.get(key)
                if p:
                    total = by_slot[slot][1] / SR
                    end = p['end'] or total
                    playing[key] = round(min(1, max(0, (pos / SR - p['start']) / max(.01, end - p['start']))), 4)
        for v in [v for v in known if v not in alive]:
            self._voices.pop(v, None)
        if now and pos_now is None and not now['next'] and self._now is now:
            self._now = None
        if self._e.stuck and not self._told:
            self._told = True
            self._say('Windows sound stopped answering. Close OSP and open it again. If that does not help, restart the PC.', 'error')
        st = {k: v['state'] for k, v in list(self._e.status.items())}
        if st != self._status:
            self._status = st
            self._rev += 1
        ev, rec = self._new_events(page), self._rec
        return {'m': self._e.meters(), 'p': playing, 'v': preview, 'rev': self._rev, 'soft': self._soft, 'ev': ev,
                'rec': round(rec['n'] / SR, 1) if rec else None, 'paused': bool(rec and rec['pause']),
                'mem': round(self._e.tap_have(0) / SR, 1) if self._s['rec_on'] and self._s['rec_keep'] else 0,
                'now': {'id': now['id'], 'name': now['name'], 'pos': round(now['off'] + pos_now, 2), 'len': round(now['len'], 2)} if now and pos_now is not None else None,
                's': self._e.spectrum(int(spec), 48) if spec >= 0 else None}

    def stats(self):
        return {**{f'{k}{i}': {**self._e.stat(k, i), 'state': v['state']} for (k, i), v in list(self._e.status.items())}, 'clean': self._e.clean()}

    @staticmethod
    def _cable_pair(name):
        """The recording side of a virtual cable, e.g. "CABLE Input (...)" -> "CABLE Output (...)"."""
        return name.replace(' Input ', ' Output ', 1) if 'cable' in name.lower() and ' Input ' in name else ''

    def _typed(self):
        """Keys that switch the mic, and are also typed all day: action -> key."""
        return {a: k for a, k in self._s['keys'].items() if k and (a == 'mute' or a == 'ptt' and self._s['ptt']) and typed(k)}

    def _warnings(self):
        st, out = self._e.status, []
        names = {k: v['name'] for k, v in st.items() if v['state'] == 'on'}
        outs = {i: names.get(('out', i)) for i in range(NOUT) if names.get(('out', i))}
        for i, a in outs.items():
            for j, b in outs.items():
                if i < j and a == b:
                    out.append(f'Outputs {BUSES[i]} and {BUSES[j]} use the same device, so everything there plays twice.')
        for i, strip in enumerate(IN_STRIP):
            src, n = names.get(('in', i)), STRIPS[strip]
            want = self._s['devices'].get(f'in{i}')
            if src and isinstance(want, dict) and want.get('app'):
                if want['app'] == apps.ALL and self._s['strips'][n].get('routeB'):
                    out.append('The sound of this PC goes to Stream, and that includes calls. People you talk to on this PC would hear themselves.')
                elif want['app'].lower() in apps.CHAT and self._s['strips'][n].get('routeB'):
                    out.append(f'{src} goes to Stream. People in that call would hear themselves.')
        return out

    # ---------------------------------------------------------------- outputs that are sources again
    def _want(self, strip):
        """What was chosen for the input behind this strip."""
        w = self._s['devices'].get(f'in{IN_STRIP.index(strip)}') if strip in IN_STRIP else None
        return w if isinstance(w, dict) else {}

    def _is_chat(self, strip):
        return self._want(strip).get('app', '').lower() in apps.CHAT

    def _fed_by(self, strip):
        """The output whose sound comes back in through this strip: taken directly, or over a virtual cable."""
        w = self._want(strip)
        if w.get('bus'):
            return BUSES.index(w['bus'])
        outs = [self._s['devices'].get(f'out{b}') for b in range(NOUT)]
        return next((b for b, o in enumerate(outs) if isinstance(o, dict) and w and not w.get('app') and self._cable_pair(o['name']) == w['name']), None)

    def _loops(self, strip, bus):
        """True when this cable would send a sound back into itself, which howls."""
        src, seen, todo = self._fed_by(strip), set(), [bus]
        if src is None:
            return False
        back = {i: b for i in range(len(STRIPS)) if (b := self._fed_by(i)) is not None}
        while todo:
            b = todo.pop()
            if b == src:
                return True
            if b not in seen:
                seen.add(b)
                todo += [y for i, x in back.items() if x == b for y in range(NOUT) if self._s['strips'][STRIPS[i]].get('route' + BUSES[y])]
        return False

    def _no_loops(self):
        """Unplug every cable that makes a sound go round in circles."""
        for i, n in enumerate(STRIPS):
            for b in range(NOUT):
                if self._s['strips'][n].get('route' + BUSES[b]) and self._loops(i, b):
                    self._s['strips'][n]['route' + BUSES[b]] = 0
                    self._push('strip', i, 'route' + BUSES[b], 0)
                    self._say(f'{self._want(i)["name"].split(" (")[0]} was unplugged from {OUT_NAMES[b]}, because it would go round in circles and howl.')

    # ---------------------------------------------------------------- mixer
    def set(self, scope, idx, name, value):
        info = self._e.info.get(scope, {}).get(name)
        if not info or (scope == 'global' and name == 'tap1'):
            raise AppError('Unknown control.')
        value = num(value, info['min'], info['max'], info['def'])
        idx = int(num(idx, -1, 99, -1))
        if not 0 <= idx < {'strip': len(STRIPS), 'bus': len(BUSES)}.get(scope, 1):
            raise AppError('Unknown control.')
        store = self._s['globals'] if scope == 'global' else self._s['strips'][STRIPS[idx]] if scope == 'strip' else self._s['buses'][BUSES[idx]]
        flip = name.startswith('route') and bool(store.get(name)) != bool(value)  # a cable was plugged in or out
        if flip and value and self._loops(idx, BUSES.index(name[5:])):
            raise AppError(f'That would send {OUT_NAMES[self._fed_by(idx)]} back into itself, and it would howl.')
        if flip and value and name == 'routeR':
            self._use_cables()
        store[name] = value
        self._push(scope, idx, name, value)
        self._soft += 1
        self._lib.save()
        if flip:
            self._rev += 1
        return value

    def _use_cables(self, tell=True):
        """Record what is plugged into Recording. A recording that is running keeps its sound."""
        if self._s['globals'].get('tap0', 1) != TAP_REC and not self._rec:
            self.set('global', 0, 'tap0', TAP_REC)
            if tell:
                self._say('Recordings now take everything that is plugged into Recording')
            self._rev += 1

    def _set_many(self, idx, params):
        for k, v in params.items():
            self._s['strips'][STRIPS[idx]][k] = v
            self._push('strip', idx, k, v)

    def set_tone(self, name):
        if name not in TONES:
            raise AppError('Unknown preset.')
        self._set_many(0, TONES[name]['p'])
        self._s['tone'] = name
        self._changed()

    def set_voice(self, name):
        if name not in VOICES:
            raise AppError('Unknown voice.')
        self._set_many(0, VOICES[name]['p'])
        if name != 'off':
            self._last_voice = name
        self._s['voice'] = name
        self._changed()

    def eq_curve(self, idx, freqs):
        return self._e.eq_curve(int(idx), freqs[:400])

    def save_scene(self, slot, name):
        self._s['scenes'][str(slot)[:2]] = {'name': str(name)[:24] or 'Scene', 'strips': json.loads(json.dumps(self._s['strips'])),
                                            'buses': json.loads(json.dumps(self._s['buses'])), 'tone': self._s['tone'], 'voice': self._s['voice']}
        self._changed()

    def delete_scene(self, slot):
        sc = self._s['scenes'].pop(str(slot), None)
        if not sc:
            raise AppError('This scene is empty.')
        self._cut_scenes[str(slot)] = sc
        self._changed()

    def undo_delete_scene(self, slot):
        if str(slot) in self._cut_scenes:
            self._s['scenes'].setdefault(str(slot), self._cut_scenes.pop(str(slot)))
            self._changed()

    def load_scene(self, slot):
        sc = self._s['scenes'].get(str(slot))
        if not sc:
            raise AppError('This scene is empty.')
        sc = json.loads(json.dumps(sc))
        sc['strips'] = {n: sc['strips'].get(n) or dict(self._s['strips'][n]) for n in STRIPS}
        for n in STRIPS:  # scenes from before there was a Recording output
            sc['strips'][n].setdefault('routeR', self._s['strips'][n].get('routeR', 0))
        self._s.update({k: sc[k] for k in ('strips', 'buses', 'tone', 'voice')})
        self._s['buses'] = {b: sc['buses'].get(b) or {} for b in BUSES}
        self._no_loops()
        self._no_echo()
        self._push_all()
        self._changed()

    # ---------------------------------------------------------------- devices
    def set_device(self, kind, idx, want):
        idx = int(idx)
        if kind not in ('in', 'out') or not 0 <= idx < (len(IN_STRIP) if kind == 'in' else NOUT):
            raise AppError('Unknown device slot.')
        if want and want != 'default':
            if want.get('bus') and (kind != 'in' or idx == 0 or want['bus'] not in BUSES[:NOUT]):
                raise AppError('An output can only be an extra source.')
            want = {'name': str(want['name'])[:200], **({'bus': want['bus']} if want.get('bus') else {'app': str(want['app'])[:200]} if want.get('app') else {'api': str(want.get('api', ''))})}
            if want.get('app') and (kind != 'in' or idx == 0):
                raise AppError('A program can only be an extra source.')
        self._s['devices'][f'{kind}{idx}'] = want or None
        self._no_loops()
        st = self._e.select(kind, idx, want or None) if self._s['power'] else {'state': 'off', 'error': ''}
        self._changed()
        if st['state'] in ('error', 'missing'):
            raise AppError(st['error'])
        return st

    # ---------------------------------------------------------------- cables
    def sources(self):
        """Everything that can be added as a source."""
        return {'apps': apps.listing(self._e.dll), 'inputs': [d for d in self._e.devices['in'] if d['api'] == 'WASAPI']}

    def add_source(self, want):
        """Put a program, an input or one of our own outputs on the next free source."""
        dev = self._s['devices']
        if want.get('bus') in BUSES[:NOUT]:
            want = {'bus': want['bus'], 'name': OUT_NAMES[BUSES.index(want['bus'])]}
        key = lambda w: (bool(w.get('app')), bool(w.get('bus')), (w.get('app') or w['name']).lower())
        same = lambda w: isinstance(w, dict) and key(w) == key(want)
        if any(same(dev.get(f'in{i}')) for i in range(len(IN_STRIP))):
            raise AppError(f'{want["name"]} is already a source.')
        i = next((i for i in range(1, len(IN_STRIP)) if not dev.get(f'in{i}')), None)
        if i is None:
            raise AppError('All eight extra sources are in use. Remove one first.')
        # a call only goes to the recording, or the people in it would hear themselves. An output is plugged in by hand, or it would play twice.
        dev[f'in{i}'] = want
        chat, back = self._is_chat(IN_STRIP[i]), self._fed_by(IN_STRIP[i]) is not None
        self._reset_strip(IN_STRIP[i], {} if back else {'routeR': 1} if chat else {'routeB': 1, 'routeR': 1})
        try:
            self.set_device('in', i, want)
        except AppError:
            dev[f'in{i}'] = None
            self._e.select('in', i, None)
            self._changed()
            raise
        if chat:
            self._use_cables(False)
        return i

    def add_output(self, want):
        """Put a device on the next free output."""
        dev = self._s['devices']
        if any(isinstance(w, dict) and w['name'] == want['name'] for k, w in dev.items() if k.startswith('out')):
            raise AppError(f'{want["name"]} is already an output.')
        b = next((b for b in range(2, NOUT) if not dev.get(f'out{b}')), None)
        if b is None:
            raise AppError('All six outputs are in use. Remove one first.')
        self._clear_bus(b)
        try:
            self.set_device('out', b, want)
        except AppError:
            dev[f'out{b}'] = None
            self._e.select('out', b, None)
            self._changed()
            raise
        return b

    def remove_output(self, b):
        b = int(b)
        if not 2 <= b < NOUT:
            raise AppError('Headphones and Stream always stay.')
        for i in range(1, len(IN_STRIP)):  # it cannot be a source any more
            if (self._want(IN_STRIP[i]) or {}).get('bus') == BUSES[b]:
                self.remove_source(i)
        self.set_device('out', b, None)
        self._clear_bus(b)
        self._changed()

    def _clear_bus(self, b):
        self._s['buses'][BUSES[b]] = {}
        for k, spec in self._e.info['bus'].items():
            self._push('bus', b, k, spec['def'])
        for i in range(len(STRIPS)):
            self._route(i, BUSES[b], 0)
        self._s['bends'] = {k: v for k, v in self._s.get('bends', {}).items() if k[1] != str(b)}

    def _route(self, i, bus, value):
        self._s['strips'][STRIPS[i]]['route' + bus] = value
        self._push('strip', i, 'route' + bus, value)

    def remove_source(self, i):
        i = int(i)
        if not 1 <= i < len(IN_STRIP):
            raise AppError('Unknown source.')
        self.set_device('in', i, None)
        self._reset_strip(IN_STRIP[i], {})
        self._changed()

    def _reset_strip(self, idx, values):
        name = STRIPS[idx]
        self._s['strips'][name] = dict(values)
        self._s['bends'] = {k: v for k, v in self._s.get('bends', {}).items() if k[0] != str(idx)}
        for k, spec in self._e.info['strip'].items():
            self._push('strip', idx, k, values.get(k, spec['def']))

    def _used(self):
        """Strips that are in use now: mic, pads, and every extra source that was added."""
        return [s for i, s in enumerate(IN_STRIP) if i == 0 or self._s['devices'].get(f'in{i}')] + [2]

    def merge(self, bus='B'):
        """Every source into one output, except what would play twice there: calls (people would hear themselves) and outputs."""
        if bus not in BUSES:
            raise AppError('Unknown output.')
        for i in self._used():
            if not self._s['strips'][STRIPS[i]].get('route' + bus) and self._fed_by(i) is None and not (bus == 'B' and self._is_chat(i)):
                self._route(i, bus, 1)
        self._changed()

    def default_cables(self):
        for i in self._used():
            for b in BUSES:
                on = START[STRIPS[i]].get('route' + b, 0) if i in (0, 2) else 0 if self._fed_by(i) is not None else int(b == 'R' or b == 'B' and not self._is_chat(i))
                self._route(i, b, on)
        self._changed()

    def _far_end(self, bus):
        """The recording side of the virtual cable on this output, if there is one."""
        st = self._e.status.get(('out', bus), {})
        pair = self._cable_pair(st.get('name', '')) if st.get('state') == 'on' else ''
        return pair if any(d['name'] == pair for d in self._e.devices['in']) else ''

    def test_cable(self, bus):
        """Send a soft tone through the cable, record the other end and measure what changed."""
        bus = int(bus)
        far = self._far_end(bus)
        if not far:
            raise AppError('Choose a virtual cable on this output first, for example "CABLE Input".')
        t = np.arange(int(SR * 2.4)) / SR
        self._e.load(TEST_SLOT, np.repeat((.1 * np.sin(2 * np.pi * 1000 * t))[:, None], 2, axis=1).astype(np.float32))
        for _ in range(3):
            x, own, wait = self._send_tone(bus, far)
            r = self._judge(x)
            if not own:  # OSP itself stumbled while recording, so that says nothing about the cable
                break
        if 'ms' in r:
            r['ms'] = max(0, round(r['ms'] - wait))
        return {**r, 'ends': self._ends(bus, far), 'far': far.split(' (')[0]}

    def _send_tone(self, bus, far):
        """Returns the recording, the dropouts of the recorder itself and how much delay the recorder adds in ms."""
        st = self._e.probe(far)
        try:
            if st['state'] != 'on':
                raise AppError(f'"{far}" could not be opened: {st["error"]}')
            self._e.set('global', 0, 'tap1', 7)
            time.sleep(.5)
            before = self._e.stat('in', PROBE)
            at = self._e.tap_pos(1)
            self._e.play(TEST_SLOT, fade_in=48, fade_out=480, preview=2 + bus)
            time.sleep(2.7)
            x = self._e.tap_read(1, at, self._e.tap_pos(1) - at)
            return x, self._e.stat('in', PROBE)['drops'] - before['drops'], before['ms']
        finally:
            self._e.set('global', 0, 'tap1', 3)
            self._e.probe(None)

    def _ends(self, bus, far):
        return [self._e.format('out', self._e.status['out', bus]['name'])[:2], self._e.format('in', far)[:2]]

    def tune_cable(self, bus, formats=None):
        """Find the Windows format in which this cable is cleanest, by measuring. With formats, just set those.

        Cables convert internally when Windows uses another rate than they do, and the rate they use is not visible from outside.
        Returns the old formats, for Undo, and the last test."""
        bus, far = int(bus), self._far_end(int(bus))
        if not far:
            raise AppError('Choose a virtual cable on this output first, for example "CABLE Input".')
        old = now = self._ends(bus, far)
        if formats:
            self._set_ends(bus, formats)
            return {'old': old}
        best = None
        try:
            for f in (old, [[SR, 24]] * 2, [[44100, 24]] * 2, [[2 * SR, 24]] * 2):
                if f != now:
                    if best and f == old:
                        continue
                    try:
                        self._set_ends(bus, f)
                    except AppError:
                        continue  # this cable cannot do it
                    now = f
                elif best:
                    continue
                r = self.test_cable(bus)
                score = (r['silent'], r.get('clicks', 0), r.get('floor', 0))
                if best is None or score < best[0]:
                    best = (score, f, r)
                if r['ok'] or r['silent']:
                    break
        finally:
            want = best[1] if best else old
            if now != want:
                self._set_ends(bus, want)
        return {'old': old, 'test': best[2]}

    def _set_ends(self, bus, formats):
        near, far = self._e.status['out', bus]['name'], self._far_end(bus)
        old = self._ends(bus, far)
        self._e.select('out', bus, None)
        try:
            for kind, name, f, was in (('out', near, formats[0], old[0]), ('in', far, formats[1], old[1])):
                if list(f) != was:
                    self._e.format(kind, name, int(f[0]), int(f[1]))
        except ValueError as err:
            for kind, name, was in (('out', near, old[0]), ('in', far, old[1])):  # both ends or nothing
                if self._e.format(kind, name)[:2] != was:
                    self._e.format(kind, name, *was)
            raise AppError(str(err)) from None
        finally:
            time.sleep(.3)
            self._e.select('out', bus, self._s['devices'].get(f'out{bus}'))
            self.rescan()

    @staticmethod
    def _judge(x):
        """Compare the received 1 kHz tone (sent at 0.1) with a perfect one."""
        m = x[:, 0].astype(np.float64)
        on = np.flatnonzero(np.abs(m) > .003)
        if not len(on) or np.abs(m).max() < .003:
            return {'ok': False, 'silent': True}
        # Other sound may still be on its way through the cable, so look for the moment the tone itself is there to stay.
        z = np.concatenate([[0], np.cumsum(m * np.exp(-2j * np.pi * 1000 * np.arange(len(m)) / SR))])
        tone = np.abs(z[480:] - z[:-480])
        low = np.flatnonzero(tone[:SR * 6 // 10] < .5 * np.median(tone[SR * 6 // 10:SR * 2]))
        start = int(low[-1]) + 240 if len(low) else int(on[0])
        y = m[start + SR // 10:][:SR + SR // 2]
        f = np.abs(np.fft.rfft(y * np.blackman(len(y)))) ** 2
        k = round(1000 * len(y) / SR)
        tone = f[k - 40:k + 41].sum()
        noise = 10 * np.log10((f[20:].sum() - tone + 1e-15) / tone)
        level = 20 * np.log10(np.sqrt(2 * np.mean(y ** 2)) / .1)
        jump = np.abs(y[2:] + y[:-2] - 2 * np.cos(2 * np.pi * 1000 / SR) * y[1:-1]) > max(.0005, np.abs(y).max() * .02)
        clicks = int(np.count_nonzero(np.diff(np.flatnonzero(jump), prepend=-9999) > 480))
        return {'ok': bool(abs(level) < .5 and noise - 20 < -85 and not clicks), 'silent': False, 'level': round(float(level), 1), 'floor': round(float(noise)) - 20,
                'clicks': clicks, 'ms': round(start / SR * 1000)}

    def cable_list(self):
        """Installed virtual cables, the ones OSP uses first. "was" is the old name of a renamed one."""
        e = self._e
        ins = {d['name'] for d in e.devices['in'] if d['api'] == 'WASAPI'}
        made, mine = {c['near']: c for c in self._s.get('cables', [])}, {w['name'] for w in self._s['devices'].values() if isinstance(w, dict)}
        out = []
        for d in e.devices['out']:
            near, far = d['name'], self._cable_pair(d['name'])
            if d['api'] == 'WASAPI' and (far in ins or near in made):
                c = made.get(near)
                far = c['far'] if c else far
                used = 'by OSP' if {near, far} & mine else 'by another program' if e.busy('out', near) or e.busy('in', far) else ''
                short = c['name'] if c else near[:near.rfind(' (')].replace(' Input', '')
                out.append({'id': near, 'name': short, 'far': far, 'used': used, 'was': c['near_was'].replace(' Input', '') if c else ''})
        return sorted(out, key=lambda c: (('by OSP', 'by another program', '').index(c['used']), c['name']))

    def rename_cable(self, near, name):
        """Give an installed cable another name in Windows. Everything else stays: where it is plugged in, and its format."""
        name = ' '.join(re.sub(r'[()\\/{}\x00-\x1f]', ' ', str(name)).split())[:24]
        if not name:
            raise AppError('Give the cable a name.')
        e, had = self._e, next((c for c in self._s.get('cables', []) if c['near'] == near), None)
        if near not in [c['id'] for c in self.cable_list()]:
            raise AppError('This cable is no longer there. Try again.')
        far = had['far'] if had else self._cable_pair(near)
        new = {'near': f'{name} Input{near[near.rfind(" ("):]}', 'far': f'{name} Output{far[far.rfind(" ("):]}'}
        if new['near'] == near:
            return new
        if any(d['name'].lower().startswith((f'{name} input ('.lower(), f'{name} output ('.lower())) and d['name'] not in (near, far) for k in ('in', 'out') for d in e.devices[k]):
            raise AppError(f'There already is a cable called {name}.')
        now = {'near': e.rename('out', near), 'far': e.rename('in', far)}
        self._swap_names([('out', near, f'{name} Input', new['near'], now['near']), ('in', far, f'{name} Output', new['far'], now['far'])])
        if had:
            had.update(name=name, **new)
        else:
            self._s.setdefault('cables', []).append({'name': name, **new, 'near_was': now['near'], 'far_was': now['far'], 'formats': []})
        self._changed()
        return new

    def _vb_cable(self):
        """Both ends of VB-CABLE, whatever they are called now."""
        e = self._e
        find = lambda kind: next((d['name'] for d in e.devices[kind] if d['api'] == 'WASAPI' and d['name'].endswith(cable.TAIL)), '')
        near, far = find('out'), find('in')
        return (near, far) if near and far else None

    def get_cable(self):
        """Downloads VB-CABLE from its maker, unless it is here already."""
        cable.fetch(self._lib.root / 'vb-cable' / cable.PACK)

    def add_cable(self):
        """Opens the setup of VB-CABLE. Afterwards the cable gets its name and is plugged into Stream."""
        if self._vb_cable():
            raise AppError('VB-CABLE is already installed. Windows can only have one of it.')
        if not self._cable_lock.acquire(blocking=False):
            raise AppError('The setup of the cable is already open.')
        try:
            before = (self._e.default_device('out') or {}).get('name')
            if not cable.run_setup(cable.unpack(cable.fetch(self._lib.root / 'vb-cable' / cable.PACK), self._lib.root / 'vb-cable' / 'setup'), self._hwnd):
                return {'state': 'refused'}
            for _ in range(12):
                self.rescan()
                if self._vb_cable():
                    break
                time.sleep(1)
            else:  # closed without installing, or Windows wants to restart first. Then OSP goes on after that
                installed = cable.present()
                self._s['cable_wait'] = installed
                self._changed()
                return {'state': 'restart' if installed else 'closed'}
            got = self._finish_cable()
            now = (self._e.default_device('out') or {}).get('name') or ''
            return {'state': 'ready', **got, 'took_over': now.endswith(cable.TAIL) and now != before}  # Windows likes to play everything into a new device
        finally:
            self._cable_lock.release()

    def _finish_cable(self):
        near, far = self._vb_cable()
        self._s['cable_wait'] = False
        if near.startswith('CABLE Input '):  # a name that somebody chose stays
            try:
                got = self.rename_cable(near, cable.NAME)
                near, far = got['near'], got['far']
            except AppError as e:
                print('[cable]', e)  # it works with its old name just as well
        plugged = not self._s['devices'].get('out1')
        if plugged:
            self.set_device('out', 1, {'name': near, 'api': 'WASAPI'})
        self._changed()
        return {'far': far, 'plugged': plugged}

    def _resume_cable(self):
        """After the restart. Windows may need a while until it shows the cable."""
        for _ in range(12):
            if self._vb_cable():
                break
            time.sleep(5)
            self.rescan()
        if self._s.get('cable_wait') and self._vb_cable():
            got = self._finish_cable()
            self._say(f'Your virtual cable is ready. In Discord, OBS or a game, choose "{got["far"].split(" (")[0]}" as the microphone.', 'ok')

    def open_sound_settings(self):
        os.startfile('ms-settings:sound')

    def bends(self, value):
        """How the cables on the page were pulled: "strip bus" -> [x, y]. Only looks, no sound."""
        self._s['bends'] = {str(k)[:2]: [round(min(max(float(n), -4000), 4000), 4) for n in v[:2]] for k, v in list(dict(value).items())[:70]}
        self._lib.save()

    def undo_cable(self, name):
        """Give a renamed cable its old name back. Up to 3.2.1 OSP also changed its format: then that one too."""
        c = next((c for c in self._s.get('cables', []) if c['name'] == name), None)
        if not c:
            raise AppError('Unknown cable.')
        tail = lambda n: n[n.rfind(' ('):]
        near, far = c['near_was'] + tail(c['near']), c['far_was'] + tail(c['far'])
        here = {(k, d['name']) for k in ('in', 'out') for d in self._e.devices[k]}
        if ('out', c['near']) in here and ('in', c['far']) in here:  # it may have been uninstalled or renamed by hand
            self._swap_names([('out', c['near'], c['near_was'], near, c['name'] + ' Input'), ('in', c['far'], c['far_was'], far, c['name'] + ' Output')])
            bus = next((i for i in range(NOUT) if (self._e.status.get(('out', i)) or {}).get('name') == near), None)
            try:
                if not c['formats']:
                    pass
                elif bus is not None:
                    self.tune_cable(bus, c['formats'])
                else:
                    for kind, n, was in (('out', near, c['formats'][0]), ('in', far, c['formats'][1])):
                        if self._e.format(kind, n)[:2] != was:
                            self._e.format(kind, n, *was)
            except (ValueError, AppError):
                pass
        self._s['cables'].remove(c)
        self._changed()

    def _swap_names(self, steps):
        """steps: (kind, name now, new short name, new full name, short name now). Both ends change, or none."""
        done = []
        try:
            for step in steps:
                self._e.rename(step[0], step[1], step[2])
                done.append(step)
        except ValueError as err:
            for kind, _, _, full, old in done:
                self._e.rename(kind, full, old)
            raise AppError(str(err)) from None
        for kind, now, _, full, _ in steps:
            for k, w in dict(self._s['devices']).items():
                if k.startswith(kind) and isinstance(w, dict) and w['name'] == now:
                    w['name'] = full
                    self._e.want[kind, int(k[-1])] = dict(w)
        for _ in range(10):  # Windows needs a moment before every program sees the new name
            self.rescan()
            if all(any(d['name'] == full for d in self._e.devices[kind]) for kind, _, _, full, _ in steps):
                return
            time.sleep(.3)

    def rescan(self):
        self._e.rescan()
        self._rev += 1

    def suggest(self):
        """Best first guess for every slot, used by the first-time setup."""
        e = self._e
        inp, out = e.default_device('in') or {}, e.default_device('out') or {}
        virtual = VIRTUAL
        real = lambda kind: next((d for d in e.devices[kind] if d['api'] == 'WASAPI' and not any(v in d['name'] for v in virtual)), {})
        if any(v in out.get('name', '') for v in virtual):
            out = real('out') or out
        if any(v in inp.get('name', '') for v in virtual):
            inp = real('in') or inp
        cables = [d for d in e.devices['out'] if d['api'] == 'WASAPI' and self._cable_pair(d['name'])]
        made = [c['near'] for c in self._s.get('cables', [])]
        cable = min(cables, key=lambda d: (d['name'] not in made, not d['name'].startswith('CABLE Input')), default={})
        if cable.get('name') == out.get('name'):
            cable = {}
        return {'in0': inp, 'out0': out, 'out1': cable, 'cable_out': self._cable_pair(cable.get('name', ''))}

    def power(self, on):
        """Off = like Stop in version 1: silence, hotkeys off, devices free for other programs."""
        self._s['power'] = on = bool(on)
        self._hot.enabled = on
        if on:
            self._open_devices()
        else:
            self.record(False)
            self.stop_all()
            time.sleep(.03)
            for key in sorted(list(self._e.status)):  # headphones before cables
                self._e.select(*key, None)
        self._changed()

    def chime(self, bus=0):
        """A short test sound. Says where it plays, so silence can be explained."""
        bus = int(bus)
        st = self._e.status.get(('out', bus), {})
        if not self._s['power']:
            raise AppError('OSP is switched off. Press the power button first.')
        if st.get('state') != 'on':
            raise AppError(st.get('error') or 'Choose a device first.')
        vol, muted = self._e.volume('out', st['name'])
        if muted or vol == 0:
            raise AppError(f'{st["name"]} is muted in Windows. Turn its volume up and try again.')
        self.stop_preview()
        t = np.arange(int(SR * 1.6)) / SR
        x = sum(np.where(t >= d, np.sin(2 * np.pi * f * (t - d)) * np.exp(-3.5 * np.maximum(0, t - d)), 0) for d, f in ((0, 523.25), (.16, 659.25), (.32, 987.77)))
        x = np.repeat((x * .2)[:, None], 2, axis=1).astype(np.float32)
        self._e.load(CHIME_SLOT, x)
        self._mark(f'test:{bus}', 'Test sound', self._e.play(CHIME_SLOT, fade_in=100, preview=2 + bus), len(x) / SR)  # straight to the device, past mute and faders
        return {'name': st['name'], 'volume': vol}

    def listeners(self):
        """Which programs use the mic right now, and whether they hear OSP (the cable) or go around it."""
        e, procs, out = self._e, apps.processes(), {}
        mic = e.status.get(('in', 0), {})
        ends = [(self._far_end(b), 'cable') for b in range(NOUT)] + [(mic.get('name') if mic.get('state') == 'on' else '', 'mic')]
        for name, where in ends:
            for pid in e.users('in', name) if name else ():
                if pid in procs and procs[pid][0].lower() not in apps.HIDE:
                    exe = procs[pid][0]
                    out.setdefault(apps.label(apps.top(pid, procs), exe), where)
        return {'far': self._far_end(1), 'mic': mic.get('name', ''), 'apps': [{'name': n, 'hears': w == 'cable'} for n, w in sorted(out.items())]}

    # ---------------------------------------------------------------- pads
    def _slot(self, file):
        """Slot that holds a decoded sound, loading it if needed."""
        with self._slot_lock:
            hit = self._slots.get(file)
            if hit:
                hit[2] = time.monotonic()
                return hit
            x = self._lib.decode(self._lib.sounds / file)
            used = sum(v[1] for v in list(self._slots.values())) * 8
            busy = {v[0] for v in self._e.voices()}
            for f, v in sorted(self._slots.items(), key=lambda kv: kv[1][2]):
                if used + x.nbytes <= MEMORY_BUDGET:
                    break
                if v[0] not in busy:
                    self._e.unload(v[0])
                    del self._slots[f]
                    used -= v[1] * 8
            taken = {v[0] for v in self._slots.values()}
            slot = next(i for i in range(FIRST_SLOT, LAST_SLOT) if i not in taken)
            self._e.load(slot, x)
            self._slots[file] = hit = [slot, len(x), time.monotonic()]
            return hit

    def _preload(self):
        for name in self._lib.repair_takes():
            self._say(f'"{name}" was cut off last time. It is repaired.', 'ok')
        total = 0
        for p in list(dict(self._lib.pads).values()):
            if not self._lib.missing(p) and p['file'] not in self._slots:
                try:
                    total += self._slot(p['file'])[1] * 8
                except Exception as e:
                    print('[preload]', e)
                if total > MEMORY_BUDGET * .6:
                    return

    def _drop(self, file):
        with self._slot_lock:
            v = self._slots.pop(file, None)
            if v:
                self._e.unload(v[0])

    def _voices_of(self, key):
        alive = {v[1] for v in self._e.voices()}
        return [v for v, k in list(self._voices.items()) if k == key and v in alive]

    def _stop_pad(self, key, quick=False):
        """quick skips the pad's own fade out, for when the same pad starts over."""
        p = {} if quick else self._lib.pads.get(key) or {}
        for v in self._voices_of(key):
            self._e.stop(voice=v, fade=int(max(.015, p.get('fade_out', 0)) * SR))

    def play(self, key, down=True):
        p = self._lib.pads.get(key)
        if not p:
            raise AppError('This pad is empty.')
        if not down:
            if p['mode'] == 'hold':
                self._stop_pad(key)
            return
        if not self._s['power']:
            raise AppError('OSP is switched off. Turn on the power first.')
        if self._lib.missing(p):
            raise AppError(f'The sound file for "{p["name"]}" is missing. Drop the file on the pad to fix it.')
        if not any(s['state'] == 'on' for (k, _), s in dict(self._e.status).items() if k == 'out'):
            raise AppError('No output is connected. Choose your headphones in Setup.')
        with self._play_lock:  # the page and the hotkeys can press at the same moment
            mode = self._s['again'] if p['mode'] == 'once' else p['mode']
            if p['loop'] and mode != 'hold':
                mode = 'toggle'  # so a loop can always be stopped
            if mode == 'toggle' and self._voices_of(key):
                return self._stop_pad(key)
            slot, n, _ = self._slot(p['file'])
            if mode != 'overlap':
                self._stop_pad(key, quick=True)
            else:
                for v in sorted(self._voices_of(key))[:-self._s['again_max'] + 1 or None]:
                    self._e.stop(voice=v, fade=720)
                    self._voices.pop(v, None)
            if p['solo'] or self._s['one']:
                for v, k in list(self._voices.items()):
                    if k != key:
                        self._e.stop(voice=v, fade=2400)
            v = self._e.play(slot, int(p['start'] * SR), int(p['end'] * SR), int(p['fade_in'] * SR), int(p['fade_out'] * SR),
                             p['gain'], p['pan'], p['speed'], p['loop'], p['reverse'])
            if v > 0:
                self._voices[v] = key

    def stop_all(self):
        self._now = None
        self._e.stop(fade=1200)

    def add_sound_path(self, src, bank=0, key=None, name=None):
        src = Path(src)
        x = self._lib.decode(src)  # refuse unreadable files before copying anything
        file = self._lib.add_file(src, name)
        return self._place(file, name or src.name, x, bank, key)

    def _place(self, file, name, x, bank, key):
        old = self._lib.pads.get(key) if key else None
        if old:  # dropping on a pad replaces its sound but keeps hotkey and mode
            pad = {**old, 'file': file, 'name': pretty_name(name), 'gain': self._lib.level_gain(x), 'start': 0.0, 'end': 0.0, 'fade_in': 0.0, 'fade_out': 0.0}
            old_file = old['file']
        else:
            pad = clean_pad({'name': pretty_name(name), 'file': file, 'gain': self._lib.level_gain(x), 'color': sum(map(ord, name)) % 8})
            old_file = None
        key = self._lib.put(pad, key) if key else self._lib.put_in_bank(pad, min(NBANKS - 1, max(0, int(bank))))
        if not key:
            (self._lib.sounds / file).unlink(missing_ok=True)
            raise AppError('Every pad is in use. Delete one first.')
        if old_file:
            self._forget(old_file)
        self._changed()
        return key

    def _forget(self, file):
        """Free a sound that no pad uses any more. The file goes to the "removed" folder, so nothing is ever lost."""
        if not file or any(p['file'] == file for p in dict(self._lib.pads).values()):
            return
        with self._slot_lock:  # wait for a decode that is still reading the file
            self._drop(file)
            self._retire(self._lib.sounds / file)

    def _retire(self, src):
        """Move a file to the "removed" folder. Virus scanners and players may hold it for a moment."""
        if not src.is_file():
            return None
        bin_ = self._lib.root / 'removed'
        bin_.mkdir(exist_ok=True)
        for _ in range(20):
            try:
                dst = self._lib.free_path(bin_, src.name)
                os.replace(src, dst)
                return dst
            except FileNotFoundError:  # a second click was faster
                return None
            except PermissionError:
                time.sleep(.05)
        raise AppError(f'"{src.name}" is open in another program, so it could not be removed.')

    def _add_many(self, paths, bank, key=None):
        done, errors = [], []
        for p in paths:
            try:
                done.append(self.add_sound_path(p, bank, key))
            except (AppError, ValueError, OSError, MemoryError) as e:
                errors.append(str(e))
        return {'added': done, 'errors': errors}

    def upload(self, uid, name, chunk, last, bank=0, key=None):
        """Files dropped on the window arrive in pieces."""
        d = Path(tempfile.gettempdir()) / 'osp2-drop'
        d.mkdir(exist_ok=True)
        uid = ''.join(c for c in str(uid) if c.isalnum())[:32]
        f = d / f'{uid}{Path(name).suffix.lower()[:8]}'
        if uid not in self._uploads:
            f.unlink(missing_ok=True)
            self._uploads[uid] = f
        with open(f, 'ab') as w:
            w.write(base64.b64decode(chunk))
        if not last:
            return None
        self._uploads.pop(uid, None)
        try:
            return self.add_sound_path(f, bank, key or None, Path(name).name)
        except ValueError as e:
            raise AppError(str(e).replace(f.name, Path(name).name)) from e
        finally:
            f.unlink(missing_ok=True)

    def update_pad(self, key, patch):
        p = self._lib.pads.get(key)
        if not p:
            raise AppError('This pad is empty.')
        patch = {k: v for k, v in patch.items() if k != 'file'}
        if 'hotkey' in patch:
            patch['hotkey'] = self._check_key(patch['hotkey'], key)
        self._lib.pads[key] = clean_pad({**p, **patch})
        if 'hotkey' in patch:
            self._rebind()
        self._changed()

    def _check_key(self, text, pad=None, action=None, voice=None):
        if not (text or '').strip():
            return ''
        try:
            text = normalize(text)
        except ValueError as e:
            raise AppError(str(e)) from None
        for k, p in dict(self._lib.pads).items():
            if k != pad and p['hotkey'] == text:
                raise AppError(f'{text} already plays "{p["name"]}".')
        for a, v in dict(self._s['keys']).items():
            if a != action and v == text:
                raise AppError(f'{text} is already used for "{ACTIONS.get(a, a)}".')
        for k, v in dict(self._s['voice_keys']).items():
            if k != voice and v == text:
                raise AppError(f'{text} already switches to the voice "{VOICES[k]["label"]}".')
        return text

    def set_key(self, action, text):
        if action not in ACTIONS:
            raise AppError('Unknown action.')
        self._s['keys'][action] = self._check_key(text, action=action)
        self._rebind()
        self._changed()

    def set_voice_key(self, voice, text):
        """Pressing it switches to the voice, pressing it again goes back to your own."""
        if voice not in VOICES:
            raise AppError('Unknown voice.')
        text = self._check_key(text, voice=voice)
        keys = {k: v for k, v in dict(self._s['voice_keys']).items() if k != voice}
        self._s['voice_keys'] = {**keys, voice: text} if text else keys
        self._rebind()
        self._changed()

    def rest(self, at):
        """The page is not seen any more."""
        if not isinstance(at, dict):
            raise AppError('Unknown page.')
        self._at = {'page': str(at.get('page'))[:20], 'view': str(at.get('view'))[:20], 'busy': bool(at.get('busy'))}

    def typing(self, on):
        """Hotkeys pause while a text field in this window has the focus, so naming a pad plays nothing."""
        self._hot.enabled = self._s['power'] and not on

    def learn_key(self):
        """Waits for the next key press and returns its name, or None when cancelled."""
        if self._hot.error:
            raise AppError(self._hot.error)
        ev, box = threading.Event(), []
        self._hot.learn(lambda t: (box.append(t), ev.set()))
        if not ev.wait(10):
            self._hot.learning = None
        return box[0] if box else None

    def cancel_learn(self):
        done, self._hot.learning = self._hot.learning, None
        if done:
            done(None)

    def move_pad(self, a, b):
        with self._lib.lock:
            pads = self._lib.pads
            if a == b or a not in pads or not all(0 <= int(x) < n for x, n in zip(b.split(':'), (NBANKS, NPADS))):
                return
            pa, pb = pads.pop(a), pads.pop(b, None)
            pads[b] = pa
            if pb:
                pads[a] = pb
            for v, k in list(self._voices.items()):
                self._voices[v] = b if k == a else a if k == b else k
        self._rebind()
        self._changed()

    def duplicate_pad(self, key):
        p = self._lib.pads.get(key)
        if not p:
            raise AppError('This pad is empty.')
        k = self._lib.put_in_bank({**p, 'hotkey': '', 'name': p['name'][:190] + ' 2'}, int(key.split(':')[0]))
        if not k:
            raise AppError('Every pad is in use. Delete one first.')
        self._changed()
        return k

    def delete_pad(self, key):
        p = self._lib.pads.get(key)
        if not p:
            return None
        self._stop_pad(key)
        self._lib.pads.pop(key)
        self._forget(p['file'])
        self._rebind()
        self._changed()
        return p

    def restore_pad(self, key, pad):
        """Undo for delete."""
        pad = clean_pad(pad)
        src = self._lib.root / 'removed' / pad['file']
        if pad['file'] and not (self._lib.sounds / pad['file']).exists() and src.is_file():
            os.replace(src, self._lib.sounds / pad['file'])
        if key in self._lib.pads:
            key = None
        self._lib.put(pad, key)
        self._rebind()
        self._changed()

    def rename_bank(self, i, name):
        self._lib.banks[int(i)] = str(name).strip()[:16] or 'ABCDEFGH'[int(i)]
        self._changed()

    def waveform(self, key):
        p = self._lib.pads.get(key)
        if not p or self._lib.missing(p):
            raise AppError('The sound file is missing.')
        x = self._lib.decode(self._lib.path(p))
        return {'peaks': self._lib.peaks(x), 'sec': round(len(x) / SR, 3), 'auto_gain': self._lib.level_gain(x), 'trim': self._silence(x)}

    @staticmethod
    def _silence(x):
        """Start and end without silence, for the Trim silence button."""
        m = np.abs(x).max(axis=1)
        on = np.flatnonzero(m > max(.004, m.max() * .01))
        return [round(max(0, on[0] / SR - .01), 3), round(min(len(x), on[-1] + SR * .05) / SR, 3)] if len(on) else [0, round(len(x) / SR, 3)]

    def _phones(self):
        """Say why nothing can be heard, instead of playing into nowhere."""
        if not self._s['power']:
            raise AppError('OSP is switched off. Press the power button first.')
        if self._e.status.get(('out', 0), {}).get('state') != 'on':
            raise AppError('Your headphones are not connected. Choose them in Setup.')

    def _mark(self, id, name, vid, sec, off=0.0, next=None):
        """Remember what a play button started, so the window can show it and stop it."""
        self._now = {'id': id, 'name': name, 'vid': vid, 'len': sec, 'off': off, 'next': next} if vid > 0 else None
        return self._now

    def preview(self, key, patch=None, at=None):
        """Play a pad with unsaved edits, in the headphones only."""
        p = self._lib.pads.get(key)
        if not p:
            raise AppError('This pad is empty.')
        if self._lib.missing(p):
            raise AppError('The sound file is missing. Choose Replace sound.')
        self._phones()
        p = clean_pad({**p, **(patch or {})})
        slot, n, _ = self._slot(p['file'])
        self.stop_preview()
        start = p['start'] if at is None else num(at, 0, n / SR, 0)
        end = p['end'] or n / SR
        v = self._e.play(slot, int(start * SR), int(p['end'] * SR), int(p['fade_in'] * SR) if at is None else 0, int(p['fade_out'] * SR),
                         p['gain'], p['pan'], p['speed'], p['loop'], p['reverse'], preview=True)
        self._mark(f'pad:{key}', p['name'], v, end - p['start'], -p['start'])

    def stop_preview(self):
        now, self._now = self._now, None
        for slot, vid, route, _ in self._e.voices():
            if route == 1 or now and vid == now['vid']:
                self._e.stop(voice=vid, fade=480)

    # ---------------------------------------------------------------- recording
    def _remember(self):
        """Tell the engine how long to remember. Off means that nothing is kept in memory at all."""
        s = self._s
        want = max(s['replay_sec'], s['rec_pre']) if s['rec_on'] and s['rec_keep'] else 0
        if want != getattr(self, '_kept', None) and not self._rec:
            self._e.tap_keep(want)
            self._kept = want

    def record(self, on=None):
        with self._rec_lock:
            if on is None:
                on = not self._rec
            if on and not self._rec:
                s = self._s
                if not s['rec_on']:
                    raise AppError('Recording is switched off. Switch it on under Recordings.')
                if not s['power']:
                    raise AppError('OSP is switched off. Turn on the power first.')
                if not self._kept:
                    self._e.tap_keep(5)  # only a short buffer on the way to the file
                    self._kept = -1
                path = self._lib.new_take('Recording', s['rec_fmt'])
                pre = min(self._e.tap_have(0), s['rec_pre'] * SR) if self._kept > 0 else 0
                r = {'n': 0, 'stop': threading.Event(), 'pause': False, 'path': path, 'pos': self._e.tap_pos(0) - pre, 'max': s['rec_max'] * 60 * SR}
                r['thread'] = threading.Thread(target=self._rec_work, args=(r,), daemon=True)
                self._rec = r
                r['thread'].start()
            elif not on and self._rec:
                r = self._rec
                r['stop'].set()
                r['thread'].join(10)
                return r['path'].name if r['n'] else None
            self._rev += 1

    def pause(self, on=None):
        """Leave a part out of the recording."""
        r = self._rec
        if r:
            r['pause'] = not r['pause'] if on is None else bool(on)
            self._rev += 1

    def _rec_work(self, r):
        error, full = None, False
        try:
            with self._lib.open_take(r['path']) as f:
                safe = time.monotonic()
                while True:
                    if time.monotonic() - safe > 3:
                        safe = time.monotonic()
                        self._lib.keep_safe(f)
                    end, last = self._e.tap_pos(0), r['stop'].is_set()
                    if r['pause']:
                        r['pos'] = end
                    while r['pos'] < end and not full:
                        n = min(SR, end - r['pos'])
                        if r['max']:
                            n = min(n, r['max'] - r['n'])
                        x = self._e.tap_read(0, r['pos'], n)
                        if x is None:
                            r['pos'] = end
                            break
                        f.write(x)
                        r['pos'] += n
                        r['n'] += n
                        full = bool(r['max']) and r['n'] >= r['max']
                    if last or full:
                        break
                    r['stop'].wait(.1)
        except Exception as e:
            error = e
        self._rec = None
        if self._kept == -1:
            self._kept = None
        self._remember()
        if not r['n']:
            try:
                r['path'].unlink(missing_ok=True)
            except OSError:
                pass
        self._rev += 1
        if error:
            self._say(f'Recording stopped: {error}', 'error')
        elif not r['n']:
            self._say('Nothing was recorded.')
        else:
            self._say(f'Saved "{r["path"].name}"' + (', because it reached the length you set' if full else ''), 'ok')

    def save_replay(self, seconds=None):
        s = self._s
        if not s['rec_on']:
            raise AppError('Recording is switched off. Switch it on under Recordings.')
        if not s['rec_keep']:
            raise AppError('OSP does not remember the last seconds right now. Switch it on under Recordings.')
        x = self._e.tap_last(0, num(seconds or s['replay_sec'], 1, 300, 30))
        if x is None or np.abs(x).max() < 1e-4:
            raise AppError('The last seconds were silent, so nothing was saved.')
        path = self._lib.new_take('Replay', s['rec_fmt'])
        with self._lib.open_take(path) as f:
            f.write(x)
        self._rev += 1
        self._say(f'Saved the last {len(x) / SR:.0f} seconds', 'ok')
        return path.name

    def take_wave(self, name, n=160):
        peaks, sec = self._lib.take_peaks(name, int(num(n, 10, 1000, 160)))
        return {'peaks': peaks, 'sec': round(sec, 2)}

    def take_play(self, name, at=0, end=None):
        """Play a recording in the headphones, from any second, optionally only up to end."""
        self._phones()
        at = num(at, 0, 1e6, 0)
        x, sec = self._lib.take_part(name, at)
        at = min(at, max(0, sec - .05))
        stop = num(end, 0, sec, sec) if end is not None else sec
        self.stop_preview()
        self._e.load(VIEW_SLOT, x)
        part = at + len(x) / SR
        now = self._mark(f'take:{name}', Path(name).stem, self._e.play(VIEW_SLOT, end=max(1000, int((stop - at) * SR)) if stop < part else 0, fade_in=96, preview=True), sec, at,
                         part if part < stop - .1 else None)
        if now and now['next']:
            threading.Thread(target=self._go_on, args=(now, name, end), daemon=True).start()

    def _go_on(self, now, name, end):
        """The next part of a very long recording."""
        while self._now is now and any(v[1] == now['vid'] for v in self._e.voices()):
            time.sleep(.05)
        if self._now is now:
            try:
                self.take_play(name, now['next'], end)
            except (AppError, ValueError) as e:
                self._now = None
                self._say(str(e), 'error')

    def take_cut(self, name, start, end):
        """Save a part of a recording as a new one. The original stays."""
        src = self._lib.take_path(name)
        at, end = num(start, 0, 1e6, 0), num(end, 0, 1e6, 0)
        if end - at < .05:
            raise AppError('Select a longer part first.')
        path = self._lib.free_path(self._lib.takes, f'{src.stem} cut{src.suffix.lower()}')
        with self._lib.open_take(path) as f:
            while at < end - 1e-4:
                x, sec = self._lib.take_part(name, at, min(60 * SR, round((end - at) * SR)))
                f.write(x)
                at += len(x) / SR
                if at >= sec - 1e-4:
                    break
        self._rev += 1
        return path.name

    def take_to_pad(self, name, bank=0):
        if self._lib.take_part(name, 0, 1)[1] > LONG / SR:
            raise AppError('A pad can hold 10 minutes at most. Cut the best part out first.')
        return self.add_sound_path(self._lib.take_path(name), bank)

    def take_rename(self, name, new):
        src = self._lib.take_path(name)
        new = str(new).strip()[:100] or src.stem
        if new != src.stem:
            dst = self._lib.free_path(self._lib.takes, new + src.suffix)
            os.replace(src, dst)
            if self._now and self._now['id'] == f'take:{name}':
                self._now.update(id=f'take:{dst.name}', name=dst.stem)
        self._rev += 1

    def take_delete(self, name):
        """Returns the name it has in the "removed" folder, for undo."""
        src = self._lib.take_path(name)
        if self._now and self._now['id'] == f'take:{name}':
            self.stop_preview()
        gone = self._retire(src)
        self._rev += 1
        if not gone:
            raise AppError('That recording is already deleted.')
        return gone.name

    def take_restore(self, gone, name):
        src = self._lib.root / 'removed' / Path(gone).name
        if not src.is_file():
            raise AppError('That recording is no longer in the "removed" folder.')
        os.replace(src, self._lib.free_path(self._lib.takes, name))
        self._rev += 1

    def reveal(self, what='folder', name=''):
        p = self._lib.take_path(name) if what == 'take' else self._lib.takes if what == 'takes' else self._lib.root
        subprocess.Popen(['explorer', '/select,', str(p)] if p.is_file() else ['explorer', str(p)])

    # ---------------------------------------------------------------- voice tools
    def _capture(self, source, sec):
        if self._e.status.get(('in', 0), {}).get('state') != 'on':
            raise AppError('Choose a microphone first.')
        self._e.set('global', 0, 'tap1', source)
        a = self._e.tap_pos(1)
        time.sleep(sec + .05)
        x = self._e.tap_read(1, a, min(int(sec * SR), self._e.tap_pos(1) - a))
        if x is None:
            raise AppError('The microphone gave no sound.')
        return x

    def mic_test(self, sec=4):
        """Record the finished mic sound and play it back in the headphones."""
        self._phones()
        self.stop_preview()
        x = self._capture(3, num(sec, 1, 10, 4))
        if np.abs(x).max() < 1e-3:
            raise AppError('I heard nothing. Check that the mic is not muted and is the right one.')
        self._e.load(TEST_SLOT, x)
        self._mark('mic', 'Your voice', self._e.play(TEST_SLOT, fade_in=480, fade_out=960, preview=True), len(x) / SR)
        return round(len(x) / SR, 1)

    @staticmethod
    def _levels(x):
        m = x.mean(axis=1)
        m = m - m.mean()
        b = m[:len(m) // 960 * 960].reshape(-1, 960)
        return 20 * np.log10(np.sqrt(np.mean(np.square(b), axis=1)) + 1e-7)

    # ---------------------------------------------------------------- only your voice
    def _know_me(self):
        try:
            v = np.frombuffer(base64.b64decode(self._s.get('my_voice') or ''), np.float32)
        except ValueError:
            v = np.zeros(0)
        ok = v.size == 256 and np.isfinite(v).all()
        if not ok:
            self._s.pop('my_voice', None)
        self._e.dll.osp_me(np.ascontiguousarray(v, np.float32).ctypes.data_as(FP) if ok else None)
        return ok

    def learn_me(self):
        """Start to collect your voice. Only what sounds like talking is kept, and only until it is learned."""
        if self._e.status.get(('in', 0), {}).get('state') != 'on':
            raise AppError('Choose your microphone in Setup first.')
        if self._s['strips']['mic'].get('mute'):
            raise AppError('Your mic is muted. Unmute it first.')
        if not self._s['strips']['mic'].get('iso_on'):
            self._e.set('strip', 0, 'iso_on', 1)
        self._e.set('strip', 0, 'me', 0)
        self._e.dll.osp_listen(1)

    def learn_state(self):
        """How much was heard, 0 to 1. At 1 the voice is learned and switched on."""
        got = self._e.dll.osp_heard() / (SR * 6)
        if got < 1:
            return round(got, 3)
        v = np.zeros(256, np.float32)
        self._e.dll.osp_listen(0)
        n = self._e.dll.osp_learned(v.ctypes.data_as(FP))
        self._learn_end()
        if n < 0 or not np.isfinite(v).all():
            raise AppError('That did not work. Try again and talk a little louder.')
        self._s['my_voice'] = base64.b64encode(v.tobytes()).decode()
        self._know_me()
        self.set('strip', 0, 'me', 1)
        self._changed()
        return 1

    def _learn_end(self):
        self._e.dll.osp_listen(0)
        for k in ('iso_on', 'me'):
            self._e.set('strip', 0, k, self._s['strips']['mic'].get(k, 0))

    def learn_cancel(self):
        self._learn_end()

    def forget_me(self):
        self._s.pop('my_voice', None)
        self.set('strip', 0, 'me', 0)
        self._know_me()
        self._changed()

    def tune_noise(self):
        self._noise = float(np.percentile(self._levels(self._capture(4, 2.2)), 60))
        return round(self._noise, 1)

    def tune_voice(self):
        """Set level, gate and noise removal from a sample of real talking."""
        x = self._capture(4, 5)
        return self._tune_from(x, getattr(self, '_noise', -65.0))

    def _tune_from(self, x, noise):
        lv = self._levels(x)
        loud = lv[lv > max(lv.max() - 18, noise + 6)]
        peak = 20 * np.log10(np.abs(x).max() + 1e-7)
        voice = float(np.mean(loud)) if len(loud) else noise
        if len(loud) < 15 or voice - noise < 14:
            raise AppError('I could not hear you clearly over the room. Move closer to the mic and try again.')
        trim = round(float(np.clip(min(-20 - voice, -3 - peak + 6), -20, 40)), 1)
        snr = voice - noise
        thr = round(float(np.clip(noise + trim + max(6, snr * .35), -70, -30)), 1)
        nr = 12 if snr > 45 else 18 if snr > 32 else 24 if snr > 22 else 32
        if self._s['tone'] == 'raw':
            self.set_tone('isolation')
        iso = bool(self._s['strips']['mic'].get('iso_on'))
        self._set_many(0, {'trim': trim, 'gate_thr': thr, 'nr': nr, 'nr_on': 0 if iso else 1})
        self._changed()
        return {'trim': trim, 'gate': thr, 'nr': nr, 'iso': iso, 'snr': round(snr), 'clipped': bool(peak > -.5)}

    # ---------------------------------------------------------------- window
    def window(self, what):
        """The page draws the title bar, so its buttons end up here. Returns True while the window is maximised."""
        cmd = {'state': -1, 'min': 0, 'max': 1, 'close': 2, 'move': 3, 'top': 4}
        if what not in cmd:
            raise AppError('Unknown window command.')
        return self._e.dll.osp_window(self._hwnd, cmd[what]) == 1 if self._hwnd else False

    def quit(self):
        """Really ends OSP. The X only hides the window, while the icon near the clock is there."""
        if self._tray:
            self._tray.call(self._tray.quit)
        else:
            self.window('close')

    def window_colors(self, bar, text, line):
        """For the border, and for the normal title bar in case Windows did not allow our own."""
        if not self._hwnd:
            return
        for attr, c in ((34, line), (35, bar), (36, text)):
            m = re.fullmatch(r'#([0-9a-fA-F]{2})([0-9a-fA-F]{2})([0-9a-fA-F]{2})', str(c))
            if m:
                v = ctypes.c_uint32(int(m[3] + m[2] + m[1], 16))
                ctypes.windll.dwmapi.DwmSetWindowAttribute(ctypes.c_void_p(self._hwnd), attr, ctypes.byref(v), 4)

    def log(self, text):
        """Problems of the page end up in the log file."""
        print('[page]', str(text)[:2000])

    # ---------------------------------------------------------------- control from other devices
    def _need_hub(self):
        if not self._hub:
            raise AppError('Control from other devices is only available in the app.')
        return self._hub

    def remote_info(self):
        """Address, PIN and QR code for the card under Setup."""
        r, hub = self._s['remote'], self._hub
        out = {'on': bool(hub and hub.remote), 'devices': [{'id': k, 'name': d['name'], 'seen': d['seen'], 'live': bool(hub and hub.online(k))} for k, d in sorted(dict(r['devices']).items(), key=lambda x: -x[1]['seen'])]}
        if out['on']:
            port, pin = hub.remote.server_address[1], hub.current_pin()
            urls = [f'http://{a}:{port}' for a in server.addresses()]
            out.update(urls=urls, pin=pin, qr=self._qr(f'{urls[0]}/#{pin}') if urls else None)
        return out

    @staticmethod
    def _qr(text):
        try:
            import qrcode
            q = qrcode.QRCode(error_correction=qrcode.constants.ERROR_CORRECT_M, border=0)
            q.add_data(text)
            q.make(fit=True)
            return [''.join('1' if c else '0' for c in row) for row in q.get_matrix()]
        except Exception as e:
            print('[remote] no QR code:', e)
            return None

    def remote_on(self, on):
        hub, r = self._need_hub(), self._s['remote']
        if on:
            try:
                r['port'] = hub.open_remote(r['port'])
            except OSError as e:
                raise AppError(f'Windows did not allow it: {e}') from None
        else:
            hub.close_remote()
        r['on'] = bool(on)
        self._changed()

    def remote_forget(self, dev):
        if self._s['remote']['devices'].pop(str(dev), None) and self._hub:
            self._hub.forget(str(dev))
        self._changed()

    def remote_state(self):
        """What a phone needs. Nothing about files, folders or devices of this computer."""
        s, now = self._s, self._e.status
        used = self._used()
        name = lambda i: 'Mic' if i == 0 else 'Pads' if i == 2 else (self._want(i).get('name') or 'Input').split(' (')[0]
        outs = [b for b in range(NOUT) if b < 2 or s['devices'].get(f'out{b}')]
        return {
            'rev': self._rev, 'theme': s['theme'], 'motion': s['motion'], 'power': s['power'], 'bank': s['bank'], 'banks': self._lib.banks,
            'pads': {k: {x: p[x] for x in ('name', 'mode', 'color', 'loop')} | {'missing': self._lib.missing(p)} for k, p in dict(self._lib.pads).items()},
            'strips': [{'i': i, 'name': name(i), **{k: s['strips'][STRIPS[i]].get(k, self._e.info['strip'][k]['def']) for k in ('gain', 'mute')}} for i in [0, 2, *[u for u in used if u not in (0, 2)]]],
            'buses': [{'i': b, 'name': OUT_NAMES[b], **{k: s['buses'][BUSES[b]].get(k, self._e.info['bus'][k]['def']) for k in ('gain', 'mute')}} for b in outs],
            'tone': s['tone'], 'voice': s['voice'], 'scenes': {k: v['name'] for k, v in dict(s['scenes']).items()}, 'ptt': s['ptt'], 'rec_on': s['rec_on'], 'rec_keep': s['rec_keep'], 'replay_sec': s['replay_sec'],
            'out': any(v['state'] == 'on' for (k, _), v in list(now.items()) if k == 'out'),
        }

    def mix(self, scope, idx, name, value):
        """The part of set() that other devices may use."""
        if scope not in ('strip', 'bus') or name not in REMOTE_KNOBS or not 0 <= int(idx) < (len(STRIPS) if scope == 'strip' else NOUT):
            raise AppError('This can only be done on the computer.')
        v = self.set(scope, idx, name, value)
        self._rev += 1
        return v

    def talk(self, down):
        """Hold to talk, from the hotkey or from a phone."""
        if self._s['ptt']:
            self._ptt = bool(down)
            self._e.set('strip', 0, 'mute', 0 if down else 1)

    def set_ptt(self, on):
        self._s['ptt'] = bool(on)
        self._push('strip', 0, 'mute', self._s['strips']['mic'].get('mute', 0))
        self._changed()

    # ---------------------------------------------------------------- hotkey actions
    def _fire(self, target, down):
        kind, what = target
        try:
            if kind == 'pad':
                self.play(what, down)
            elif kind == 'voice':
                if down:
                    self.set_voice('off' if self._s['voice'] == what else what)
            elif what == 'ptt':
                self.talk(down)
            elif down:
                if what == 'stop':
                    self.stop_all()
                elif what == 'mute':
                    self.set('strip', 0, 'mute', 0 if self._s['strips']['mic'].get('mute') else 1)
                    self._rev += 1
                elif what == 'replay':
                    self.save_replay()
                elif what == 'record':
                    self.record()
                elif what == 'voice':
                    self.set_voice('off' if self._s['voice'] != 'off' else self._last_voice)
                elif what in ('bank_next', 'bank_prev'):
                    self._s['bank'] = (self._s['bank'] + (1 if what == 'bank_next' else -1)) % NBANKS
                    self._changed()
        except (AppError, ValueError, OSError, MemoryError) as e:
            self._say(str(e), 'error')

    # ---------------------------------------------------------------- preferences and backup
    _RULES = {
        'share': lambda v: v in (True, False), 'tray': lambda v: v in (True, False), 'start_min': lambda v: v in (True, False), 'updates': lambda v: v in (True, False),
        'theme': lambda v: v in ('md', 'liminal', 'candy', 'carnival', 'yoru', 'ocean', 'horizon', 'velvet'), 'motion': lambda v: v in ('full', 'calm'), 'bank': lambda v: v in range(NBANKS), 'setup_done': lambda v: v in (True, False),
        'again': lambda v: v in ('restart', 'overlap', 'toggle'), 'again_max': lambda v: v in (2, 4, 8, 16), 'vox_open': lambda v: isinstance(v, list) and len(v) < 20 and all(isinstance(x, str) and len(x) < 40 for x in v), 'one': lambda v: v in (True, False),
        'rec_on': lambda v: v in (True, False), 'rec_keep': lambda v: v in (True, False), 'replay_sec': lambda v: isinstance(v, int) and 5 <= v <= 300,
        'rec_pre': lambda v: v in (0, 5, 10, 30, 60), 'rec_fmt': lambda v: str(v) in TAKE_FMT, 'rec_max': lambda v: v in (0, 5, 15, 30, 60, 120),
    }

    def pref(self, name, value):
        if name not in self._RULES or not self._RULES[name](value):
            raise AppError('Unknown preference.')
        self._s[name] = value
        self._soft += 1
        if name == 'setup_done':
            self._lib.first_run = not value
        if name == 'rec_on' and not value and self._rec:
            self.record(False)
        if name in ('rec_on', 'rec_keep', 'replay_sec', 'rec_pre'):
            self._remember()
        if name == 'share':
            self._e.set_share(value)
        self._lib.save()

    def _bump(self):
        self._rev += 1

    def update_info(self):
        return {**self._up.info(), 'auto': self._s['updates']}

    def update_check(self):
        try:
            return self._up.check()
        except update.UpdateError as e:
            raise AppError(str(e)) from None

    def update_install(self):
        try:
            self._up.install()
        except update.UpdateError as e:
            raise AppError(str(e)) from None

    def update_page(self):
        webbrowser.open(update.PAGE)

    def _begin(self):
        """Only the real window does this: start with Windows, and look for updates."""
        def tell(v):
            self._s['update_told'] = v
            self._lib.save()
        before = self._autostart()
        if self._took:
            self._say(f'OSP {__version__} took over from OSP {self._took["version"]}.', 'ok')
        threading.Thread(target=self._find_old, args=([self._took.get('file'), before],), daemon=True).start()
        if 'mute' in self._typed():
            k = self._typed()['mute'].upper()
            self._say(f'The key that mutes your mic is just {k}. Every time you type {k}, in any program, your mic goes off or on. You can change it under Setup.', 'error')
        if self._s.get('cable_wait'):
            threading.Thread(target=self._resume_cable, daemon=True).start()
        update.tidy()
        self._up.watch(lambda: self._s['updates'], lambda: self._s.get('update_told'), tell)

    def _autostart(self):
        """Returns the file of another copy that Windows started until now."""
        before = ''
        try:
            before = startup.repair(self._s['start_min'])
            asked = self._s.get('start_asked')
            if startup.begin(self._s):
                self._say('OSP now starts with Windows, next to the clock. You can switch this off under Setup.', 'ok')
            if not asked:
                self._changed()
        except OSError as e:
            print('[startup]', e)
        return before

    # ---------------------------------------------------------------- files of older versions
    def _find_old(self, known=()):
        """Looks where OSP was started from before, next to this file and in Downloads. Only in the finished app."""
        me = startup.me()
        if not me:
            return
        dirs = [d for d in dict.fromkeys([*self._s.get('old_dirs', []), *(os.path.dirname(f) for f in known if f)]) if os.path.isdir(d)][-6:]
        if dirs != self._s.get('old_dirs', []):
            self._s['old_dirs'] = dirs
            self._lib.save()
        near = [] if startup._installed(me) else [os.path.dirname(me)]
        self._old = copies.find([*dirs, *near, Path.home() / 'Downloads'], known)
        if self._old:
            self._changed()

    def old_remove(self):
        """Puts the files of older versions into the Recycle Bin. Returns [how many are gone, names of those that stayed]."""
        files, stay = self._old, []
        for f in files:
            if not copies.recycle(f['path']):
                stay.append(f)
        self._old = stay
        self._s['old_kept'] = __version__
        self._changed()
        return [len(files) - len(stay), [f['name'] for f in stay]]

    def old_keep(self):
        """Do not ask again for this version. Setup still offers it."""
        self._s['old_kept'] = __version__
        self._changed()

    def start_with_windows(self, on, small=True):
        if not startup.me():
            raise AppError('This only works in the finished app, not from the source code.')
        self._s['start_min'], self._s['start_asked'] = bool(small), True
        try:
            startup.switch(bool(on), bool(small))
        except OSError as e:
            raise AppError(f'Windows did not allow this change: {e.strerror or e}') from None
        self._changed()

    def _save_dialog(self, name):
        if not self._window:
            raise AppError('The file window is only available in the app.')
        got = self._window.create_file_dialog(30, save_filename=name, file_types=('OSP backup (*.osp2)',))
        return (got if isinstance(got, str) else got[0]) if got else None

    def backup(self, path=None):
        """One file with every sound, hotkey and setting."""
        path = path or self._save_dialog(f'OSP backup {time.strftime("%Y-%m-%d")}.osp2')
        if not path:
            return None
        self._lib.save(True)
        d = json.loads(self._lib.file.read_text(encoding='utf-8'))
        for k in ('my_voice', 'remote'):  # what describes your voice, and who may connect, stays on this computer
            d['settings'].pop(k, None)
        with zipfile.ZipFile(path, 'w', zipfile.ZIP_STORED) as z:
            z.writestr('osp2.json', json.dumps(d, indent=1, ensure_ascii=False))
            for f in {p['file'] for p in dict(self._lib.pads).values() if not self._lib.missing(p)}:
                z.write(self._lib.sounds / f, f'sounds/{f}')
        return str(path)

    def restore(self, path=None):
        """Reads an OSP 2 backup, or an exported settings file from version 1."""
        if not path:
            if not self._window:
                raise AppError('The file window is only available in the app.')
            got = self._window.create_file_dialog(10, file_types=('OSP backup (*.osp2;*.json)',))
            if not got:
                return None
            path = got[0]
        try:
            if zipfile.is_zipfile(path):
                with zipfile.ZipFile(path) as z:
                    data = json.loads(z.read('osp2.json'))
                    self.stop_all()
                    for n in z.namelist():
                        name = Path(n).name
                        if n.startswith('sounds/') and Path(name).suffix.lower() in AUDIO_EXT:
                            new, old = z.read(n), self._lib.sounds / name
                            with self._slot_lock:
                                if old.is_file() and old.read_bytes() == new:
                                    continue
                                self._drop(name)
                                self._retire(old)  # a different sound with the same name is kept in "removed"
                                old.write_bytes(new)
                keep = {k: self._s[k] for k in ('devices', 'setup_done', 'power', 'remote', 'start_min', 'start_asked', 'updates', 'update_told', 'my_voice', 'tray', 'tray_told', 'share', 'old_dirs', 'old_kept') if k in self._s}  # these belong to this computer
                self._lib._apply(data)
                self._lib.settings.update(keep)
                n = len(self._lib.pads)
                self._s = s = self._lib.settings
                for name in STRIPS:
                    s.setdefault('strips', {}).setdefault(name, dict(START[name]))
                    s['strips'][name].setdefault('routeR', START[name].get('routeR', 0))
                self._isolate()
                s['voice_keys'] = {k: v for k, v in dict(s.get('voice_keys') or {}).items() if k in VOICES and v}
                s.setdefault('buses', {})
                for b in BUSES:
                    s['buses'].setdefault(b, {})
                for k, v in {'globals': {}, 'keys': dict(DEFAULT_KEYS), 'scenes': {}}.items():
                    s.setdefault(k, v)
                self._defaults()
                self._no_loops()
                for i in range(1, len(IN_STRIP)):  # sources belong to the devices of this computer
                    if not s['devices'].get(f'in{i}'):
                        s['strips'][STRIPS[IN_STRIP[i]]] = dict(START[STRIPS[IN_STRIP[i]]])
                self._push_all()
                self._remember()
            else:
                maps = json.loads(Path(path).read_text(encoding='utf-8'))['mappings']
                n = 0
                for hk, i in maps.items():
                    src = Path(i.get('path') or '')
                    try:
                        hk = self._check_key(hk)
                    except AppError:
                        hk = ''
                    pad = clean_pad({'name': pretty_name(i.get('name') or src.name), 'hotkey': hk, 'file': self._lib.add_file(src) if src.is_file() else src.name})
                    n += bool(self._lib.put(pad))
        except (KeyError, ValueError, zipfile.BadZipFile, AttributeError, TypeError) as e:
            raise AppError('This file is not an OSP backup.') from e
        self._rebind()
        self._changed()
        return n

    def open_cable_site(self):
        webbrowser.open(CABLE_URL)

    def _close(self):
        for step in (lambda: self._rec and self.record(False), lambda: self._hub and self._hub.close_remote(), lambda: self._lib.save(True)):
            try:  # a recording that cannot be finished must not keep the settings from being saved
                step()
            except Exception as e:
                print('[close]', e)
        if self._e.stuck:
            os._exit(1)  # waiting for Windows would leave OSP running without a window
        self._e.close()


class Bridge:
    """The only object the page can reach."""

    def __init__(self, app):
        self._app = app

    def call(self, name, args=None):
        fn = None if name.startswith('_') else getattr(type(self._app), name, None)
        if not callable(fn):
            return {'ok': False, 'error': f'Unknown command {name}'}
        try:
            return {'ok': True, 'data': fn(self._app, *(args or []))}
        except (AppError, ValueError, MemoryError, TimeoutError) as e:
            return {'ok': False, 'error': str(e)}
        except Exception as e:
            import traceback
            traceback.print_exc()
            return {'ok': False, 'error': f'Unexpected problem: {e}'}
