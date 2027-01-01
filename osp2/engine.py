"""Python side of the C audio engine: parameters, devices and samples. No audio is processed in Python."""
import ctypes as C
import importlib.util
import os
import queue
import sys
import threading
import time
from pathlib import Path

import numpy as np

from . import apps

SR = 48000
STRIPS = ('mic', 'line', 'pads', 'x2', 'x3', 'x4', 'x5', 'x6', 'x7', 'x8')  # line and x2-x8 are the extra sources
IN_STRIP = (0, 1, 3, 4, 5, 6, 7, 8, 9)  # which strip each input feeds
PROBE = len(IN_STRIP)       # spare input for measuring a cable
BUSES = ('A', 'B', 'C', 'D', 'E', 'F', 'R')  # six outputs and the recording
NOUT = 6                    # the recording has no device
VIRTUAL = ('CABLE', 'Voicemeeter', 'VBMatrix', 'Steam Streaming', 'Virtual')  # nobody hears these in the room
TAP_REC = 15                # recorder source: what is plugged into the recording
SCOPES = {'strip': 0, 'bus': 1, 'global': 2}
FP = C.POINTER(C.c_float)


def base_dir():
    """Folder that holds bin/ and ui/, both from source and inside the packaged app."""
    return Path(getattr(sys, '_MEIPASS', '')) / 'osp2' if getattr(sys, 'frozen', False) else Path(__file__).parent


def _fp(a):
    return a.ctypes.data_as(FP)


def load_dll():
    d = C.CDLL(str(base_dir() / 'bin' / 'osp_engine.dll'))
    f, i = C.c_float, C.c_int
    sigs = {
        'osp_init': (i, [C.c_wchar_p, i]), 'osp_shutdown': (None, []),
        'osp_param_count': (i, [i]),
        'osp_param_info': (i, [i, i, C.POINTER(C.c_char_p), FP, FP, FP]),
        'osp_set': (i, [i, i, i, f]),
        'osp_eq_curve': (None, [i, FP, FP, i]),
        'osp_decode': (C.c_void_p, [C.c_wchar_p, i, C.POINTER(i)]), 'osp_free': (None, [C.c_void_p]),
        'osp_resample': (i, [FP, i, C.c_double, C.c_double, FP, i]),
        'osp_load': (i, [i, FP, i]),
        'osp_play': (i, [i, i, i, i, i, f, f, f, i, i, i]),
        'osp_stop': (i, [i, i, i]),
        'osp_voices': (i, [C.POINTER(i), i]),
        'osp_tap_pos': (C.c_int64, [i]), 'osp_tap_have': (i, [i]), 'osp_tap_keep': (i, [i]), 'osp_tap_read': (i, [i, C.c_int64, FP, i]),
        'osp_open': (i, [i, i, i, i, C.c_double, C.c_double, C.c_void_p]), 'osp_close': (i, [i, i]), 'osp_feed': (i, [i, i]), 'osp_open_app': (i, [i, C.c_ulong, i]), 'osp_format': (i, [i, C.c_wchar_p, i, i, C.POINTER(i)]), 'osp_rename': (i, [i, C.c_wchar_p, C.c_wchar_p, C.c_wchar_p, i]), 'osp_default': (i, [i, C.c_wchar_p, i]), 'osp_frame': (i, [C.c_void_p]), 'osp_window': (i, [C.c_void_p, i]), 'osp_users': (i, [i, C.c_wchar_p, C.POINTER(C.c_ulong), i]), 'osp_volume': (i, [i, C.c_wchar_p, C.POINTER(i)]), 'osp_guard': (i, [C.c_wchar_p]), 'osp_kept_out': (i, []), 'osp_private': (None, [i, i]), 'osp_hidden': (i, [i]), 'osp_test_slow': (None, [i]), 'osp_test_store': (None, [i, C.c_double, C.c_double, C.c_double, C.POINTER(C.c_double)]), 'osp_sessions': (i, [C.POINTER(C.c_ulong), i]),
        'osp_dev_stat': (None, [i, i, C.POINTER(C.c_double)]),
        'osp_test': (i, [FP] * 5 + [i]),
        'osp_hear': (i, [i, C.c_wchar_p]), 'osp_me': (None, [FP]), 'osp_listen': (None, [i]), 'osp_heard': (i, []), 'osp_learned': (i, [FP]), 'osp_learn': (i, [FP, i, FP]), 'osp_clean_stat': (None, [FP]), 'osp_clean_test': (i, [FP, FP, FP, i, f, f, f, f, f, f]),
        'osp_meters': (i, [FP]), 'osp_spectrum': (None, [i, FP, i]),
    }
    for name, (res, args) in sigs.items():
        fn = getattr(d, name)
        fn.restype, fn.argtypes = res, args
    return d


def resample(dll, x, rate):
    """Convert interleaved stereo float32 to 48 kHz."""
    if rate == SR:
        return x
    if not 100 <= rate <= 6e6:
        raise ValueError(f'a sample rate of {rate} Hz makes no sense')
    x = np.ascontiguousarray(x, np.float32)
    out = np.empty((int(len(x) * SR / rate) + 8, 2), np.float32)
    n = dll.osp_resample(_fp(x), len(x), rate, SR, _fp(out), len(out))
    if n < 0:
        raise MemoryError('not enough memory to convert this sound')
    return out[:n].copy()


class Engine:
    def __init__(self, start=True):
        self.dll = load_dll()
        self.sd = None
        self.devices = {'in': [], 'out': []}
        self.defaults = {'in': None, 'out': None}
        self.want = {}      # ('out', 0) -> {'name', 'api'} | 'default'
        self.status = {}    # ('out', 0) -> {'state', 'error', 'name'}
        self.info = {}
        self.index = {}
        self.pids = {}      # input -> process that is being captured
        self._jobs = queue.Queue()
        self._since = None  # when the device thread began what it is doing now
        self._default = {}  # what Windows uses by default
        self.echo = False   # take the speakers out of the microphone
        self.share = False  # let screen shares record the headphones, even with a cable
        self._private = {}  # output -> whether it was opened so that screen shares leave it out
        self._near = [None, None]  # the speakers that are listened to for that
        self._seen = frozenset()  # the processes at the last look
        self._tried = {}    # device -> when it was last tried again
        self.changed = None  # called with (key, old state, new state) when a device comes or goes by itself
        self.dll.osp_init(None, 0)
        for scope, sid in SCOPES.items():
            self.info[scope] = {}
            for i in range(self.dll.osp_param_count(sid)):
                n, d, a, b = C.c_char_p(), C.c_float(), C.c_float(), C.c_float()
                self.dll.osp_param_info(sid, i, n, d, a, b)
                name = n.value.decode()
                self.info[scope][name] = {'def': round(d.value, 4), 'min': round(a.value, 4), 'max': round(b.value, 4)}
                self.index[scope, name] = i
        if start:
            # PortAudio and COM must always be used from the same thread
            threading.Thread(target=self._device_thread, daemon=True, name='osp-devices').start()
            self.call(self._start)

    # -- parameters ---------------------------------------------------------
    def set(self, scope, idx, name, value):
        return self.dll.osp_set(SCOPES[scope], idx, self.index[scope, name], float(value))

    # -- device thread ------------------------------------------------------
    def _device_thread(self):
        counts, checked = self._hw_counts(), time.monotonic()
        self._default = self._defaults_now()
        while True:
            try:
                fn, args, done, box = self._jobs.get(timeout=0.5)
            except queue.Empty:
                pass
            else:
                self._since = time.monotonic()
                try:
                    box.append((True, fn(*args)))
                except Exception as e:
                    box.append((False, e))
                self._since = None
                done.set()
                if fn == self._stop:
                    return
                continue
            if self.sd is None or time.monotonic() - checked < 1.5:
                continue
            checked = self._since = time.monotonic()
            before = {k: v['state'] for k, v in self.status.items()}
            try:
                now, default = self._hw_counts(), self._defaults_now()
                moved = [k for k in default if default[k] != self._default.get(k) and any(w == 'default' and key[0] == k for key, w in self.want.items())]
                self._default = default
                if now != counts or moved or self._came_back():
                    counts = now
                    self._rescan()
                else:
                    self._revive()
                    self._follow_apps()
                self._listen_to_speakers()
            except Exception as e:
                print('[devices]', e)
            self._since = None
            if self.changed:
                for k, st in list(self.status.items()):
                    if before.get(k) != st['state']:
                        self.changed(k, before.get(k), st['state'])

    @property
    def stuck(self):
        """True when Windows has not answered the device thread for a long time."""
        t = self._since
        return t is not None and time.monotonic() - t > 12

    def call(self, fn, *args):
        if self.stuck:
            raise TimeoutError('Windows sound is not answering. Close OSP and open it again.')
        done, box = threading.Event(), []
        self._jobs.put((fn, args, done, box))
        if not done.wait(25):
            raise TimeoutError('The audio device did not answer.')
        ok, val = box[0]
        if not ok:
            raise val
        return val

    @staticmethod
    def _hw_counts():
        w = C.windll.winmm
        return w.waveInGetNumDevs(), w.waveOutGetNumDevs()

    def _defaults_now(self):
        out = {}
        for kind in ('in', 'out'):
            b = C.create_unicode_buffer(256)
            self.dll.osp_default(kind == 'out', b, 256)
            out[kind] = b.value
        return out

    def _due(self, key, sec):
        """True once in this many seconds, so a device that stays away does not keep Windows busy."""
        now = time.monotonic()
        if now - self._tried.get(key, 0) < sec:
            return False
        self._tried[key] = now
        return True

    def _came_back(self):
        """A device can need a few seconds to be ready after Windows announced it, or replace another one."""
        lost = [(k, w) for k, w in self.want.items() if isinstance(w, dict) and not w.get('app') and not w.get('bus') and self.status.get(k, {}).get('state') in ('missing', 'lost')]
        return any(self._due(k, 5) and self.volume(k[0], w['name'])[0] >= 0 for k, w in lost)

    def _start(self):
        spec = importlib.util.find_spec('_sounddevice_data')
        for d in spec.submodule_search_locations if spec else ():
            f = os.path.join(d, 'portaudio-binaries', 'libportaudio64bit.dll')
            if os.path.exists(f) and self.dll.osp_guard(f) < 2:
                print('[devices] raw drivers could not be kept out')
        import sounddevice as sd
        self.sd = sd
        lib = getattr(sd, '_libname', None)
        r = self.dll.osp_init(str(lib), 1)
        if r:
            raise RuntimeError(f'audio engine could not start ({r})')
        self._scan()

    def _stop(self):
        self.dll.osp_shutdown()

    def _scan(self):
        apis = [a['name'] for a in self.sd.query_hostapis()]
        found = {'in': [], 'out': []}
        for i, d in enumerate(self.sd.query_devices()):
            api = apis[d['hostapi']]
            if 'WDM-KS' in api:  # raw driver pins: exclusive, confusing and unstable
                continue
            for kind, key in (('in', 'max_input_channels'), ('out', 'max_output_channels')):
                if d[key] > 0:
                    found[kind].append({'index': i, 'name': d['name'], 'api': api.replace('Windows ', ''), 'ch': d[key], 'rate': d['default_samplerate']})
        # cached, because other threads must never ask PortAudio while it restarts
        self.defaults = {k: next(iter(v), None) for k, v in found.items()}
        for a in self.sd.query_hostapis():
            if 'WASAPI' in a['name']:
                for kind, key in (('in', 'default_input_device'), ('out', 'default_output_device')):
                    self.defaults[kind] = next((d for d in found[kind] if d['index'] == a[key]), self.defaults[kind])
        self.devices = found

    def default_device(self, kind):
        return self.defaults[kind]

    def resolve(self, kind, want):
        """Devices are remembered by name, because Windows renumbers them after a reboot or replug."""
        if not want:
            return None
        if want == 'default':
            return self.default_device(kind)
        same = [d for d in self.devices[kind] if d['name'] == want['name']]
        return next((d for d in same if d['api'] == want.get('api')), same[0] if same else None)

    @staticmethod
    def _formats(d, out):
        """Ways to open a device, best first: (channels, rate, latency, let Windows convert)."""
        rate, two = d['rate'], min(2, d['ch'])
        if d['api'] != 'WASAPI':
            return [(two, SR, .05, False), (two, rate, .1, False)]
        # Windows loses audio when it converts rates at low latency, so use the device's own rate and
        # convert in the engine. Only rates that would need extra filtering are left to Windows, with more buffer.
        own = [(two, rate, .01, False)] + ([(d['ch'], rate, .01, False)] if 2 < d['ch'] <= 8 else [])
        windows = [(two, SR, .04, True)]
        return own + windows if (rate >= 44100 if out else rate <= SR) else windows + own

    def _open(self, kind, idx):
        want, key, out = self.want.get((kind, idx)), (kind, idx), kind == 'out'
        self.dll.osp_close(out, idx)
        if not out:
            self.dll.osp_feed(idx, -1)
            self.pids.pop(idx, None)
        if not want:
            self.status[key] = {'state': 'off', 'error': '', 'name': ''}
            return
        if want != 'default' and want.get('app'):
            return self._open_app(idx, want)
        if want != 'default' and want.get('bus'):  # one of our own outputs, taken inside the engine
            self.dll.osp_feed(idx, BUSES.index(want['bus']))
            self.status[key] = {'state': 'on', 'error': '', 'name': want['name']}
            return
        d = self.resolve(kind, want)
        if not d:
            self.status[key] = {'state': 'missing', 'error': 'This device is not connected.',
                                'name': '' if want == 'default' else want['name']}
            return
        if out:
            self._private[idx] = self._leave_out(idx)
            self.dll.osp_private(idx, self._private[idx])
        err = -1
        for ch, rate, latency, convert in self._formats(d, out):
            ref = self.sd.WasapiSettings(auto_convert=True) if convert else None
            info = int(self.sd._ffi.cast('uintptr_t', ref._streaminfo)) if ref else None
            err = self.dll.osp_open(out, idx, d['index'], ch, rate, latency, info)
            if not err:
                break
        if err:
            text = self.sd._ffi.string(self.sd._lib.Pa_GetErrorText(err)).decode(errors='replace')
            self.status[key] = {'state': 'error', 'error': f'Windows could not open it: {text}', 'name': d['name']}
        else:
            self.status[key] = {'state': 'on', 'error': '', 'name': d['name']}

    def _is_cable(self, idx):
        d = self.resolve('out', self.want.get(('out', idx)))
        return bool(d) and any(v in d['name'] for v in VIRTUAL)

    def _leave_out(self, idx):
        """Sharing the screen with sound records everything a computer plays, cables included. Whoever hears a cable as
        your microphone would hear it twice. Without a cable, a screen share is the only way to hear the pads, so then they stay in."""
        return self._is_cable(idx) or not self.share and any(self._is_cable(i) for k, i in self.want if k == 'out')

    def _match(self):
        """Open the outputs again whose place in screen shares has changed."""
        for (kind, idx), st in list(self.status.items()):
            if kind == 'out' and st['state'] == 'on' and self._private.get(idx) != self._leave_out(idx):
                self._open(kind, idx)

    def set_share(self, on):
        self.share = bool(on)
        if self.sd:
            self.call(self._match)

    def _open_app(self, idx, want):
        everything = want['app'] == apps.ALL
        pid = os.getpid() if everything else apps.find(self.dll, want['app'])
        st = {'state': 'waiting', 'error': '', 'name': want['name']}
        if pid:
            r = self.dll.osp_open_app(idx, pid, everything)
            if r:
                st.update(state='error', error='Windows could not capture this program. It needs Windows 10 version 2004 or newer.' if r & 0xffffffff in (0x80004001, 0x80070490, 0x80070002)
                          else f'Windows could not capture this program (0x{r & 0xffffffff:08x}).')
            else:
                st['state'], self.pids[idx] = 'on', pid
        self.status['in', idx] = st

    def _listen_to_speakers(self):
        """To take their sound out of the mic, the engine has to know what they play: your own output, and what Windows uses for everything else."""
        want = []
        if self.echo and self.status.get(('in', 0), {}).get('state') == 'on':
            a, d = self.status.get(('out', 0), {}), self._default.get('out') or ''
            want = [n for n in dict.fromkeys((a.get('name', '') if a.get('state') == 'on' else '', d)) if n and not any(v in n for v in VIRTUAL)][:2]
        want += [None] * (2 - len(want))
        if want[::-1] == self._near:
            want = want[::-1]  # the same two, no need to open them again
        for k in (0, 1):
            dead = want[k] and not self.stat('in', PROBE + 1 + k)['open']
            if want[k] != self._near[k] or dead and self._due(('near', k), 6):
                r = self.dll.osp_hear(k, want[k])
                self._near[k] = want[k]
                if r:
                    print('[devices] cannot listen to', want[k], hex(r & 0xffffffff))

    def clean(self):
        """How the microphone's cleaner is doing."""
        b = (C.c_float * 8)()
        self.dll.osp_clean_stat(b)
        return dict(zip(('mode', 'ms', 'late', 'delay', 'gone', 'talk', 'me', 'far'), (round(v, 2) for v in b)), speakers=[n for n in self._near if n])

    def _follow_apps(self):
        """Programs come and go. Connect when one starts, and again after it was restarted."""
        wanted = [i for (k, i), w in self.want.items() if k == 'in' and isinstance(w, dict) and w.get('app') and w['app'] != apps.ALL]
        if not wanted:
            return
        # the long list of programs costs time, so it is only made when it can say something new
        now, before = apps.pids(), self._seen
        self._seen = now
        mine = {i: self.pids.get(i) for i in wanted}
        gone = any(p and p not in now for p in mine.values())
        started = not all(mine.values()) and now - before
        quiet = {i: self.stat('in', i)['idle'] > 3 for i in wanted}
        silent = any(p and quiet[i] for i, p in mine.items()) and self._due('quiet', 6)  # it may have gone on in another process
        if now and not (gone or started or silent):
            return
        procs = apps.processes()
        for i in wanted:
            exe, pid = self.want['in', i]['app'], self.pids.get(i)
            alive = pid in procs and procs[pid][0].lower() == exe.lower()
            if self.status['in', i]['state'] == 'error' or alive and not quiet[i]:
                continue
            new = apps.find(self.dll, exe, procs)
            if new != pid or alive and not self.stat('in', i)['open']:
                self._open('in', i)

    def format(self, kind, name, rate=0, bits=0):
        """Windows format of a device as [rate, bits, channels]. With a rate it is changed first."""
        got = (C.c_int * 3)()
        r = self.dll.osp_format(kind == 'out', name, rate, bits, got)
        if r:
            raise ValueError(f'Windows did not allow this format for {name} (0x{r & 0xffffffff:08x}).')
        return list(got)

    def rename(self, kind, name, to=None):
        """The changeable part of a Windows device name. With `to` it is changed first."""
        got = C.create_unicode_buffer(256)
        r = self.dll.osp_rename(kind == 'out', name, to, got, 256)
        if r:
            raise ValueError(f'Windows did not allow a new name for {name} (0x{r & 0xffffffff:08x}).')
        return got.value

    def busy(self, kind, name):
        return self.dll.osp_users(kind == 'out', name, None, 0)

    def users(self, kind, name):
        """Process ids of the other programs that use this device right now."""
        b = (C.c_ulong * 64)()
        return list(b[:min(64, self.dll.osp_users(kind == 'out', name, b, 64))])

    def volume(self, kind, name):
        """(Windows volume in percent or -1, muted)"""
        m = C.c_int()
        return self.dll.osp_volume(kind == 'out', name, m), bool(m.value)

    def probe(self, name):
        """Open (or close, with None) the far end of a cable, only to measure it."""
        def job():
            self.want['in', PROBE] = {'name': name, 'api': 'WASAPI'} if name else None
            self._open('in', PROBE)
            self.want.pop(('in', PROBE))
            return self.status.pop(('in', PROBE))
        return self.call(job)

    def select(self, kind, idx, want):
        def job():
            self.want[kind, idx] = want
            self._open(kind, idx)
            if kind == 'out':
                self._match()
            return self.status[kind, idx]
        return self.call(job)

    def _rescan(self):
        """PortAudio only sees new devices after a restart, so close everything, restart it and reopen."""
        for (kind, idx) in list(self.want):
            self.dll.osp_close(kind == 'out', idx)
        self.sd._terminate()
        self.sd._initialize()
        self._scan()
        for (kind, idx) in list(self.want):
            self._open(kind, idx)

    def rescan(self):
        self.call(self._rescan)

    def _revive(self):
        """Reopen a device whose stream has silently died (sleep, driver reset, format change)."""
        for (kind, idx), st in list(self.status.items()):
            want = self.want.get((kind, idx))
            if st['state'] in ('on', 'lost') and not (kind == 'in' and idx in self.pids) and not (isinstance(want, dict) and want.get('bus')):
                s = self.stat(kind, idx)
                if s['idle'] > 2 or not s['open']:
                    self._open(kind, idx)
                    if self.status[kind, idx]['state'] != 'on':
                        self.status[kind, idx]['state'] = 'lost'
            elif st['state'] == 'error' and want and not (isinstance(want, dict) and want.get('app')) and self._due((kind, idx), 6):  # another program may have let go of it
                self._open(kind, idx)

    def stat(self, kind, idx):
        o = (C.c_double * 4)()
        self.dll.osp_dev_stat(kind == 'out', idx, o)
        return {'open': bool(o[0]), 'idle': o[1], 'drops': int(o[2]), 'ms': round(o[3], 1)}

    def close(self):
        try:
            self.call(self._stop)
        except Exception as e:
            print('[engine] shutdown:', e)

    # -- samples ------------------------------------------------------------
    def load(self, slot, x):
        x = np.ascontiguousarray(x, np.float32)
        r = self.dll.osp_load(slot, _fp(x), len(x))
        if r:
            raise MemoryError('not enough memory for this sound')

    def unload(self, slot):
        self.dll.osp_load(slot, None, 0)

    def play(self, slot, start=0, end=0, fade_in=0, fade_out=0, gain=0, pan=0, speed=1, loop=False, reverse=False, preview=False):
        return self.dll.osp_play(slot, start, end, fade_in, fade_out, gain, pan, speed, loop, reverse, preview)

    def stop(self, voice=0, slot=-1, fade=0):
        return self.dll.osp_stop(voice, slot, fade)

    def voices(self):
        b = (C.c_int * (48 * 4))()
        n = self.dll.osp_voices(b, 48)
        return [tuple(b[i * 4:i * 4 + 4]) for i in range(n)]

    # -- capture ------------------------------------------------------------
    def tap_pos(self, tap):
        return self.dll.osp_tap_pos(tap)

    def tap_have(self, tap):
        """Frames before now that can still be read."""
        return self.dll.osp_tap_have(tap)

    def tap_keep(self, seconds):
        """How long tap 0 remembers. 0 forgets everything. Starts empty."""
        return bool(self.dll.osp_tap_keep(int(seconds)))

    def tap_read(self, tap, start, n):
        out = np.empty((n, 2), np.float32)
        return out if n > 0 and self.dll.osp_tap_read(tap, start, _fp(out), n) == n else None

    def tap_last(self, tap, seconds):
        end = self.tap_pos(tap)
        n = min(int(seconds * SR), self.tap_have(tap))
        return self.tap_read(tap, end - n, n) if n else None

    # -- metering -----------------------------------------------------------
    def meters(self):
        b = (C.c_float * 128)()
        return [round(v, 2) for v in b[:self.dll.osp_meters(b)]]

    def spectrum(self, idx, n=64):
        b = (C.c_float * n)()
        self.dll.osp_spectrum(idx, b, n)
        return [round(v, 1) for v in b]

    def eq_curve(self, strip, freqs):
        f = np.asarray(freqs, np.float32)
        o = np.empty(len(f), np.float32)
        self.dll.osp_eq_curve(strip, _fp(f), _fp(o), len(f))
        return [round(float(v), 2) for v in o]

    def test(self, mic, line=None):
        """Offline render for tests: returns buses A, B, C."""
        mic = np.ascontiguousarray(mic, np.float32)
        line = np.zeros_like(mic) if line is None else np.ascontiguousarray(line, np.float32)
        outs = [np.zeros_like(mic) for _ in range(3)]
        self.dll.osp_test(_fp(mic), _fp(line), *[_fp(o) for o in outs], len(mic))
        return outs
