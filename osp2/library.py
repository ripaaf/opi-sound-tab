"""Pads, settings and sound files on disk."""
import ctypes as C
import json
import os
import re
import shutil
import sys
import tempfile
import threading
import time
from pathlib import Path

import numpy as np
import soundfile as sf

from .engine import SR, resample
from .unpack import unpack

OLD_DIR = Path.home() / '.py_soundboard'
AUDIO_EXT = {'.mp3', '.mp2', '.mp1', '.wav', '.wave', '.w64', '.rf64', '.bwf', '.ogg', '.oga', '.opus', '.flac', '.aif', '.aiff', '.aifc', '.caf', '.au', '.snd', '.voc', '.sf', '.ircam',
             '.nist', '.sph', '.svx', '.8svx', '.iff', '.paf', '.pvf', '.avr', '.htk', '.sds', '.xi', '.wve', '.m4a', '.m4b', '.m4r', '.aac', '.adts', '.wma', '.asf', '.ac3', '.eac3', '.ec3', '.amr', '.3gp', '.3g2',
             '.mp4', '.m4v', '.mov', '.webm', '.weba', '.mkv', '.mka', '.avi', '.wmv', '.ts', '.m2ts', '.mpg', '.mpeg', '.flv', '.ape', '.wv', '.tta', '.tak', '.mpc', '.dts', '.dsf', '.dff', '.ra', '.rm', '.gsm'}
MISSING = ' (missing)'
MEMORY_BUDGET = 700 * 2 ** 20
NPADS = 24
NBANKS = 8

PAD = {'name': '', 'file': '', 'hotkey': '', 'mode': 'once', 'gain': 0.0, 'pan': 0.0, 'speed': 1.0, 'start': 0.0, 'end': 0.0,
       'fade_in': 0.0, 'fade_out': 0.0, 'loop': False, 'reverse': False, 'solo': False, 'color': 0}
MODES = ('once', 'restart', 'overlap', 'toggle', 'hold')  # 'once' does what the setting for all pads says
TAKE_FMT = {'wav': ('WAV', 'PCM_24'), 'flac': ('FLAC', 'PCM_24'), 'mp3': ('MP3', 'MPEG_LAYER_III')}
MAX_MIN = 30  # longer sounds do not belong on a pad: they would fill the memory
LONG = 600 * SR  # recordings are played in parts of 10 minutes, so an hour never has to fit in memory


def data_dir():
    """~/.osp2, or an "OSP2-Data" folder next to the .exe when one exists (for USB sticks)."""
    if os.environ.get('OSP2_DATA'):
        return Path(os.environ['OSP2_DATA'])
    if getattr(sys, 'frozen', False):
        side = Path(sys.executable).parent / 'OSP2-Data'
        if side.is_dir():
            return side
    return Path.home() / '.osp2'


def clean_name(name):
    """Old versions saved "(missing)" into names. It is a state, not a name."""
    name = name or ''
    while name.endswith(MISSING):
        name = name[:-len(MISSING)]
    return name


def pretty_name(filename):
    stem = re.sub(r'[_\s]+', ' ', Path(clean_name(filename)).stem).strip()
    return stem or 'Untitled'


def num(v, lo, hi, default):
    try:
        v = float(v)
    except (TypeError, ValueError, OverflowError):
        return default
    return min(hi, max(lo, v)) if np.isfinite(v) else default


def clean_pad(d):
    """Accept only known fields with sane values, so a damaged or foreign file can never break the app."""
    p = dict(PAD)
    for k in ('name', 'file', 'hotkey'):
        p[k] = str(d.get(k) or '')[:200]
    p['name'], p['file'] = clean_name(p['name']), Path(p['file']).name
    p['mode'] = d.get('mode') if d.get('mode') in MODES else 'once'
    for k, lo, hi in (('gain', -40, 12), ('pan', -1, 1), ('speed', .25, 4), ('start', 0, 1e5), ('end', 0, 1e5), ('fade_in', 0, 30), ('fade_out', 0, 30)):
        p[k] = num(d.get(k), lo, hi, PAD[k])
    for k in ('loop', 'reverse', 'solo'):
        p[k] = bool(d.get(k))
    p['color'] = int(num(d.get('color'), 0, 7, 0))
    return p


class TooLong(Exception):
    pass


def stereo(x):
    """Any number of channels to two. Surround sound is folded together, so the voice in the middle speaker is not lost."""
    ch = x.shape[1]
    if ch == 2:
        return x
    if ch == 1:
        return np.repeat(x, 2, axis=1)
    h = .7071
    # left, right, center, bass, back left, back right, side left, side right: the order that WAV, FLAC and Windows use
    m = {3: [(1, 0), (0, 1), (h, h)], 4: [(1, 0), (0, 1), (h, 0), (0, h)], 5: [(1, 0), (0, 1), (h, h), (h, 0), (0, h)],
         6: [(1, 0), (0, 1), (h, h), (0, 0), (h, 0), (0, h)], 7: [(1, 0), (0, 1), (h, h), (0, 0), (.5, .5), (h, 0), (0, h)],
         8: [(1, 0), (0, 1), (h, h), (0, 0), (h, 0), (0, h), (h, 0), (0, h)]}.get(ch) or [(1, 0) if i % 2 == 0 else (0, 1) for i in range(ch)]
    y = (x @ np.array(m, np.float32)).astype(np.float32)
    top = float(np.abs(y).max()) if len(y) else 0
    return y / top if top > 1 else y


def tidy_settings(s):
    """Settings of the right kind only. A file that was edited by hand or damaged must never stop OSP from starting."""
    s = dict(s) if isinstance(s, dict) else {}
    want = {'strips': dict, 'buses': dict, 'globals': dict, 'devices': dict, 'keys': dict, 'voice_keys': dict, 'scenes': dict, 'bends': dict, 'cables': list, 'remote': dict, 'old_dirs': list, 'old_kept': str, 'tone': str, 'voice': str, 'my_voice': str}
    for k, t in want.items():
        if k in s and not isinstance(s[k], t):
            print('[library] dropped a damaged setting:', k)
            del s[k]
    real = lambda v: isinstance(v, (int, float)) and -1e12 < v < 1e12
    for k in ('strips', 'buses'):
        if k in s:
            s[k] = {n: {p: v for p, v in d.items() if real(v)} for n, d in s[k].items() if isinstance(d, dict)}
    if 'globals' in s:
        s['globals'] = {k: v for k, v in s['globals'].items() if real(v)}
    if 'devices' in s:
        s['devices'] = {k: w for k, w in s['devices'].items() if re.fullmatch(r'in[0-8]|out[0-5]', k) and (w is None or w == 'default' or isinstance(w, dict) and isinstance(w.get('name'), str) and all(isinstance(x, str) for x in w.values()))}
    for k in ('keys', 'voice_keys'):
        if k in s:
            s[k] = {a: v for a, v in s[k].items() if isinstance(v, str)}
    if 'scenes' in s:
        s['scenes'] = {k: {**v, 'name': str(v.get('name', 'Scene')), 'tone': str(v.get('tone', 'raw')), 'voice': str(v.get('voice', 'off')), **{x: tidy_settings({x: v[x]}).get(x, {}) for x in ('strips', 'buses')}}
                       for k, v in s['scenes'].items() if isinstance(v, dict) and isinstance(v.get('strips'), dict) and isinstance(v.get('buses'), dict)}
    if 'bends' in s:
        s['bends'] = {k: v for k, v in s['bends'].items() if isinstance(v, list) and len(v) == 2 and all(map(real, v))}
    if 'old_dirs' in s:
        s['old_dirs'] = [d for d in s['old_dirs'] if isinstance(d, str)][-6:]
    if 'cables' in s:
        s['cables'] = [c for c in s['cables'] if isinstance(c, dict) and all(isinstance(c.get(k), str) for k in ('name', 'near', 'far', 'near_was', 'far_was')) and isinstance(c.get('formats'), list) and len(c['formats']) in (0, 2)]
    if 'remote' in s:
        d = s['remote'].get('devices')
        s['remote'] = {'on': s['remote'].get('on') is True, 'port': s['remote']['port'] if isinstance(s['remote'].get('port'), int) and 1024 < s['remote']['port'] < 65536 else 8777,
                       'devices': {k: {'name': str(v.get('name', 'Device'))[:40], 'hash': str(v['hash']), 'seen': v['seen'] if isinstance(v.get('seen'), int) else 0} for k, v in (d if isinstance(d, dict) else {}).items() if isinstance(v, dict) and isinstance(v.get('hash'), str)}}
    return s


class Library:
    def __init__(self, dll, root=None):
        self.dll = dll
        self.root = Path(root or data_dir())
        self.sounds, self.takes = self.root / 'sounds', self.root / 'takes'
        for d in (self.sounds, self.takes):
            d.mkdir(parents=True, exist_ok=True)
        self.lock = threading.RLock()
        self.pads = {}      # 'bank:pos' -> pad
        self.banks = ['A', 'B', 'C', 'D', 'E', 'F', 'G', 'H']
        self.settings = {}
        self.first_run = True
        self.notice = ''
        self._timer = None
        self.unsaved = ''   # why the last save failed
        self.trouble = lambda text: None  # tells the user
        self._info = {}     # length of each recording, so the list is not read again on every refresh
        self._load()

    # -- persistence --------------------------------------------------------
    @property
    def file(self):
        return self.root / 'osp2.json'

    def _load(self):
        older = sorted((self.root / 'backups').glob('osp2-*.json'), reverse=True)
        for f in (self.file, self.file.with_suffix('.bak'), *older):
            if not f.exists():
                continue
            try:
                d = json.loads(f.read_text(encoding='utf-8'), parse_constant=lambda _: None, parse_float=lambda x: float(x) if abs(float(x)) < 1e300 else None)
                if not isinstance(d, dict) or not isinstance(d.get('pads'), dict):
                    raise ValueError('not a settings file')
                self._apply(d)
                self.first_run = not self.settings.get('setup_done')
                if f != self.file:
                    self.notice = 'Your settings file was damaged, so OSP went back to ' + ('the last backup.' if f.suffix == '.bak' else f'the backup of {f.stem[5:]}.')
                return
            except Exception as e:
                print('[library] could not read', f, e)
                try:
                    shutil.copy2(f, f.with_name(f'{f.name}.damaged'))
                except OSError:
                    pass
        self.migrate()

    def _apply(self, d):
        pads = {}
        for k, v in dict(d.get('pads') or {}).items():
            m = re.fullmatch(r'(\d+):(\d+)', k)
            if m and int(m[1]) < NBANKS and int(m[2]) < NPADS and isinstance(v, dict):
                pads[f'{int(m[1])}:{int(m[2])}'] = clean_pad(v)
        banks = [b[:16] if isinstance(b, str) else 'ABCDEFGH'[i] for i, b in enumerate(d['banks'][:NBANKS])] if isinstance(d.get('banks'), list) else []
        self.pads, self.settings = pads, tidy_settings(d.get('settings'))
        self.banks = banks + self.banks[len(banks):]

    def save(self, now=False):
        """Writes are delayed a little, so dragging a fader does not write the file 60 times a second."""
        with self.lock:
            if self._timer:
                self._timer.cancel()
                self._timer = None
            if not now:
                self._timer = threading.Timer(.6, self.save, (True,))
                self._timer.daemon = True
                self._timer.start()
                return
            data = {'version': 2, 'pads': self.pads, 'banks': self.banks, 'settings': self.settings}
            for wait in (.05, .1, .3, .8, 0):  # virus scanners and sync programs may hold the file for a moment
                try:
                    text = json.dumps(data, indent=1, ensure_ascii=False)
                    self._write(text)
                    break
                except RuntimeError:  # something changed while it was written down
                    time.sleep(.02)
                except OSError as e:
                    if wait:
                        time.sleep(wait)
                        continue
                    print('[library] could not save:', e)
                    if not self.unsaved:
                        self.unsaved = str(e)
                        self.trouble('Your changes could not be saved. Is the disk full or the folder locked? OSP keeps trying.')
                    self._timer = threading.Timer(10, self.save, (True,))
                    self._timer.daemon = True
                    self._timer.start()
                    return
            if self.unsaved:
                self.unsaved = ''
                self.trouble('Saving works again.')

    def _write(self, text):
        tmp = self.file.with_suffix('.tmp')
        with open(tmp, 'w', encoding='utf-8') as f:
            f.write(text)
            f.flush()
            os.fsync(f.fileno())  # on the disk before it replaces the old one, in case the power fails
        if self.file.exists():
            shutil.copy2(self.file, self.file.with_suffix('.bak'))
        os.replace(tmp, self.file)
        day = self.root / 'backups' / f'osp2-{time.strftime("%Y-%m-%d")}.json'
        if not day.exists():  # one a day, for a week
            try:
                day.parent.mkdir(exist_ok=True)
                shutil.copy2(self.file, day)
                for f in sorted(day.parent.glob('osp2-*.json'))[:-7]:
                    f.unlink()
            except OSError as e:
                print('[library] no daily backup:', e)

    def migrate(self, old=None):
        """Bring over sounds and hotkeys from OpiSoundTab 1. The old folder is only read, never changed."""
        old = Path(old or OLD_DIR)
        done = 0
        try:
            maps = json.loads((old / 'mappings.json').read_text(encoding='utf-8'))
        except Exception:
            maps = {}
        used = set()
        for hk, info in maps.items():
            src = Path(info.get('path') or '')
            pad = clean_pad({'name': pretty_name(info.get('name') or src.name), 'hotkey': hk, 'color': done})
            if src.is_file():
                pad['file'] = self.add_file(src)
                used.add((src.stat().st_size, src.read_bytes()[:65536]))
            else:
                pad['file'] = src.name
            if self.put(pad):
                done += 1
        # files that were imported but never got a hotkey were invisible in version 1
        if old.is_dir():
            for src in sorted(old.iterdir()):
                if src.is_file() and src.suffix.lower() in AUDIO_EXT:
                    key = (src.stat().st_size, src.read_bytes()[:65536])
                    if key in used:
                        continue
                    used.add(key)
                    if self.put(clean_pad({'name': pretty_name(src.name), 'file': self.add_file(src), 'color': done})):
                        done += 1
        self.settings['migrated'] = done
        self.save(True)
        return done

    # -- files --------------------------------------------------------------
    def free_path(self, folder, name):
        name = re.sub(r'[<>:"/\\|?*\x00-\x1f]', '_', Path(name).name).strip(' .') or 'sound'
        stem, ext = Path(name).stem[:120], Path(name).suffix
        p, i = folder / f'{stem}{ext}', 1
        while p.exists():
            p, i = folder / f'{stem}_{i}{ext}', i + 1
        return p

    def add_file(self, src, name=None):
        dest = self.free_path(self.sounds, name or Path(src).name)
        shutil.copy2(src, dest)
        return dest.name

    def path(self, pad):
        return self.sounds / pad['file'] if pad.get('file') else None

    def missing(self, pad):
        p = self.path(pad)
        return not p or not p.is_file()

    def put(self, pad, key=None):
        """Store a pad at key or in the first free position. Returns the key."""
        with self.lock:
            if key is None:
                key = next((f'{b}:{i}' for b in range(NBANKS) for i in range(NPADS) if f'{b}:{i}' not in self.pads), None)
                if key is None:
                    return None
            self.pads[key] = pad
            return key

    def put_in_bank(self, pad, bank):
        with self.lock:
            key = next((f'{bank}:{i}' for i in range(NPADS) if f'{bank}:{i}' not in self.pads), None)
            return self.put(pad, key)

    # -- decoding -----------------------------------------------------------
    def decode(self, path):
        """Any audio file to 48 kHz stereo float. Raises ValueError with a readable reason."""
        path = Path(path)
        if not path.is_file():
            raise ValueError(f'"{path.name}" is no longer there.')
        if not path.stat().st_size:
            raise ValueError(f'"{path.name}" is empty.')
        x, empty = None, False
        for read in (self._sndfile, self._windows, self._unpacked, self._ffmpeg):  # each knows formats that the others do not
            try:
                x, rate = read(path)
                if x is not None and len(x):
                    break
                empty = empty or x is not None
            except TooLong:
                raise ValueError(f'"{path.name}" is longer than {MAX_MIN} minutes. Cut out the part you need first.') from None
            except Exception as e:
                print('[decode]', read.__name__, path.name, e)
            x = None
        if x is None:
            raise ValueError(f'"{path.name}" is empty.' if empty else f'"{path.name}" is not a sound file this app can read.')
        return resample(self.dll, stereo(np.clip(np.nan_to_num(x, nan=0.0, posinf=1.0, neginf=-1.0), -4, 4)), rate)  # damaged files can hold absurdly loud samples

    @staticmethod
    def _sndfile(path):
        """Read in pieces, so a damaged file still gives everything up to the damage."""
        with sf.SoundFile(str(path)) as f:
            out, n = [], 0
            while True:
                try:
                    x = f.read(1 << 18, dtype='float32', always_2d=True)
                except (sf.LibsndfileError, RuntimeError):
                    if not out:
                        raise
                    break
                if not len(x):
                    break
                out.append(x)
                n += len(x)
                if n > MAX_MIN * 60 * f.samplerate:
                    raise TooLong
            return (np.concatenate(out) if len(out) != 1 else out[0]) if out else np.empty((0, 2), np.float32), f.samplerate

    def _unpacked(self, path):
        """The sound inside FLV, MPG and Ogg FLAC files."""
        got = unpack(path.read_bytes()) if path.stat().st_size < 2 ** 30 else None
        if not got:
            return None, 0
        with tempfile.TemporaryDirectory(prefix='osp2-') as d:
            f = Path(d) / ('sound' + got[1])
            f.write_bytes(got[0])
            try:
                return self._sndfile(f)
            except (sf.LibsndfileError, RuntimeError):
                return self._windows(f)

    def _windows(self, path):
        if path.suffix.lower() in ('.dts', '.wv', '.tta', '.ape', '.dsf', '.dff'):  # it would take these for something else and play noise
            return None, 0
        info = (C.c_int * 4)()
        p = self.dll.osp_decode(str(path), MAX_MIN * 60 + 1, info)
        if not p:
            return None, 0
        try:
            rate, ch, n = info[0], info[1], info[2]
            if n > MAX_MIN * 60 * rate:
                raise TooLong
            return np.ctypeslib.as_array(C.cast(p, C.POINTER(C.c_float)), (n, ch)).copy(), rate
        finally:
            self.dll.osp_free(p)

    @staticmethod
    def _ffmpeg(path):
        exe = shutil.which('ffmpeg')
        if not exe:
            return None, 0
        import subprocess
        try:
            r = subprocess.run([exe, '-v', 'error', '-i', str(path), '-t', str(MAX_MIN * 60 + 1), '-vn', '-f', 'f32le', '-ac', '2', '-ar', str(SR), '-'],
                               capture_output=True, stdin=subprocess.DEVNULL, creationflags=0x08000000, timeout=120)
        except (OSError, subprocess.TimeoutExpired):
            return None, 0
        x = np.frombuffer(r.stdout[:len(r.stdout) // 8 * 8], np.float32).reshape(-1, 2)
        if len(x) > MAX_MIN * 60 * SR:
            raise TooLong
        return (x.copy(), SR) if len(x) else (None, 0)

    @staticmethod
    def peaks(x, n=600):
        """Waveform outline for drawing: n pairs of min and max."""
        m = x.mean(axis=1) if x.ndim == 2 else x
        n = min(n, len(m))
        edges = np.linspace(0, len(m), n, endpoint=False).astype(int)
        lo, hi = np.minimum.reduceat(m, edges), np.maximum.reduceat(m, edges)
        return [[round(float(a), 3), round(float(b), 3)] for a, b in zip(lo, hi)]

    @staticmethod
    def level_gain(x):
        """Gain that brings a sound to about -18 dB RMS over its loud parts, without going past full scale."""
        m = np.sqrt(np.mean(np.square(x), axis=1))
        n = len(m) // 2400 * 2400
        blocks = np.sqrt(np.mean(np.square(m[:n].reshape(-1, 2400)), axis=1)) if n else m
        loud = blocks[blocks > blocks.max() * .1] if len(blocks) and blocks.max() > 0 else None
        if loud is None:
            return 0.0
        rms = 20 * np.log10(np.sqrt(np.mean(np.square(loud))) + 1e-9)
        peak = 20 * np.log10(float(np.abs(x).max()) + 1e-9)
        return round(float(np.clip(min(-18 - rms, -peak + 3), -24, 12)), 1)

    # -- takes --------------------------------------------------------------
    def list_takes(self, busy=None):
        """Newest first. busy is the file that is being recorded right now."""
        found, out = [], []
        for f in self.takes.iterdir():
            if f.suffix.lower()[1:] in TAKE_FMT and f != busy:
                try:
                    st = f.stat()
                    found.append((st.st_mtime, st.st_size, f))
                except OSError:
                    continue
        for t, size, f in sorted(found, key=lambda x: x[0], reverse=True)[:200]:
            sig = (f.name, t, size)
            if sig not in self._info:
                try:
                    i = sf.info(str(f))
                    if i.frames >= 1 << 60:
                        continue  # cut off, it is being repaired
                    self._info[sig] = round(i.frames / i.samplerate, 1)
                except Exception:
                    continue  # still being written, or not a real recording
            out.append({'file': f.name, 'sec': self._info[sig], 'time': t, 'mb': round(size / 1e6, 1)})
        return out

    def repair_takes(self):
        """A recording that was cut off by a crash or a power cut has no length yet. Give it one. Returns the repaired names."""
        done = []
        for f in list(self.takes.glob('*.flac')):
            try:
                if sf.info(str(f)).frames < 1 << 60:
                    continue
                tmp = f.with_suffix('.repair')
                with sf.SoundFile(str(f)) as r, sf.SoundFile(str(tmp), 'w', r.samplerate, r.channels, 'PCM_24', format='FLAC') as w:
                    while True:
                        try:
                            x = r.read(1 << 17, dtype='int32', always_2d=True)
                        except (sf.LibsndfileError, RuntimeError):
                            break
                        if not len(x):
                            break
                        w.write(x)
                os.replace(tmp, f)
                done.append(f.name)
            except Exception as e:
                print('[library] could not repair', f.name, e)
        for f in self.takes.glob('*.repair'):
            f.unlink(missing_ok=True)
        return done

    def new_take(self, kind, fmt='wav'):
        return self.free_path(self.takes, f'{kind} {time.strftime("%Y-%m-%d %H.%M.%S")}.{fmt}')

    @staticmethod
    def open_take(path):
        """A new recording, in the format its name ends with."""
        f, sub = TAKE_FMT[path.suffix[1:].lower()]
        more = {'bitrate_mode': 'CONSTANT', 'compression_level': .44} if f == 'MP3' else {}  # about 192 kbit/s
        if f != 'WAV':
            return sf.SoundFile(str(path), 'w', SR, 2, sub, format=f, **more)
        w = sf.SoundFile(str(path), 'w', SR, 2, sub, format='RF64')  # a plain WAV file, unless it grows past 4 GB
        sf._snd.sf_command(w._file, 0x1210, sf._ffi.NULL, 1)
        return w

    @staticmethod
    def keep_safe(w):
        """Bring the start of an open recording up to date, so it can be played even if the PC goes off now."""
        w.flush()
        if w.format in ('WAV', 'RF64'):
            sf._snd.sf_command(w._file, 0x1060, sf._ffi.NULL, 0)

    def take_path(self, name):
        p = self.takes / Path(name).name
        if not p.is_file():
            raise ValueError('That recording no longer exists.')
        return p

    def take_part(self, name, at=0.0, frames=LONG):
        """(sound from this second on, length of the whole recording in seconds)"""
        path = self.take_path(name)
        try:
            with sf.SoundFile(str(path)) as f:
                rate, sec = f.samplerate, f.frames / f.samplerate
                f.seek(int(min(max(0, at), max(0, sec - .05)) * rate))
                x = f.read(int(frames * rate / SR), dtype='float32', always_2d=True)
        except (sf.LibsndfileError, OSError) as e:
            raise ValueError(f'"{path.name}" cannot be read.') from e
        if not len(x):
            raise ValueError(f'"{path.name}" is empty.')
        return resample(self.dll, stereo(np.clip(np.nan_to_num(x, nan=0.0, posinf=1.0, neginf=-1.0), -4, 4)), rate), sec

    def take_peaks(self, name, n):
        """Outline of a whole recording, read in small blocks."""
        with sf.SoundFile(str(self.take_path(name))) as f:
            total, out = f.frames, []
            n = max(1, min(n, total))
            for i in range(n):
                k = (i + 1) * total // n - i * total // n
                lo = hi = 0.0
                while k > 0:
                    x = f.read(min(k, 1 << 18), dtype='float32', always_2d=True)
                    if not len(x):
                        break
                    m = x.mean(axis=1)
                    lo, hi, k = min(lo, float(m.min())), max(hi, float(m.max())), k - len(x)
                out.append([round(lo, 3), round(hi, 3)])
            return out, total / f.samplerate
