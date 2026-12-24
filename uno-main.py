"""
OSP - OpiSoundTab — updated: monitor (hearing) toggle, theme support, cleaner Tailwind UI, devtools disabled

Added input (microphone) loopback feature:
- New settings fields: "input_device" (index or null) and "input_enabled" (bool).
- When soundboard is running and input_enabled is true, a low-latency input stream is opened
  to route microphone audio to the selected output device. If monitor is enabled and a monitor_device
  is configured, microphone audio will also be routed to the monitor device (so both output + monitor hear mic).
- If output and monitor are the same device, a single output stream is used.
- Streams are restarted automatically if output/input device or the enable flags are changed.
- Settings persisted in settings.json.

Notes:
- Duplexing across different host APIs or devices that require matching sample rates/channels may still fail;
  errors are printed to the console. If you see glitches consider selecting devices that share the same host API
  or using system-level loopback tools (PulseAudio/BlackHole/etc).
- Devtools remain disabled (webview.start(debug=False)).
"""
import base64
import json
import threading
import subprocess
import sys
from pathlib import Path

import sounddevice as sd
from pydub import AudioSegment
import webview
import keyboard
import numpy as np

APP_DIR = Path.home() / '.py_soundboard'
APP_DIR.mkdir(exist_ok=True)
MAPPINGS_FILE = APP_DIR / 'mappings.json'
SETTINGS_FILE = APP_DIR / 'settings.json'

# Load mappings
if MAPPINGS_FILE.exists():
    try:
        with open(MAPPINGS_FILE, 'r', encoding='utf-8') as f:
            mappings = json.load(f)
    except Exception:
        mappings = {}
else:
    mappings = {}

# Load settings (persisted)
if SETTINGS_FILE.exists():
    try:
        with open(SETTINGS_FILE, 'r', encoding='utf-8') as f:
            _settings = json.load(f)
    except Exception:
        _settings = {}
else:
    _settings = {}

current_output_device = _settings.get('output_device', None)
monitor_device = _settings.get('monitor_device', None)
monitor_enabled = _settings.get('monitor_enabled', False)
theme_setting = _settings.get('theme', 'system')  # 'system' | 'light' | 'dark'

# New: input (microphone) device + enable flag for loopback
input_device = _settings.get('input_device', None)
input_enabled = _settings.get('input_enabled', False)

# Whether soundboard is started (hotkeys registered, playback allowed)
soundboard_running = False

# Cache of clips rendered for playback: (path, samplerate, channels) -> float32 array
loaded_cache = {}

MISSING_SUFFIX = ' (missing)'

def clean_name(name):
    """Strip '(missing)' markers that older versions saved into mapping names."""
    name = name or ''
    while name.endswith(MISSING_SUFFIX):
        name = name[:-len(MISSING_SUFFIX)]
    return name

def is_missing(path):
    return not path or not Path(path).exists()

def save_mappings():
    try:
        with open(MAPPINGS_FILE, 'w', encoding='utf-8') as f:
            json.dump(mappings, f, indent=2, ensure_ascii=False)
    except Exception as e:
        print('[save_mappings] error:', e)

def save_settings():
    try:
        with open(SETTINGS_FILE, 'w', encoding='utf-8') as f:
            data = {
                'output_device': current_output_device,
                'monitor_device': monitor_device,
                'monitor_enabled': bool(monitor_enabled),
                'theme': theme_setting,
                'input_device': input_device,
                'input_enabled': bool(input_enabled)
            }
            json.dump(data, f, indent=2, ensure_ascii=False)
    except Exception as e:
        print('[save_settings] error:', e)

def seg_to_numpy(seg: AudioSegment):
    samples = seg.get_array_of_samples()
    arr = np.array(samples)
    if seg.channels > 1:
        arr = arr.reshape((-1, seg.channels))

    if seg.sample_width == 2:
        arr = arr.astype(np.int16).astype(np.float32) / 32768.0
    elif seg.sample_width == 4:
        arr = arr.astype(np.int32).astype(np.float32) / 2147483648.0
    elif seg.sample_width == 1:
        arr = (arr.astype(np.int8)).astype(np.float32) / 128.0
    else:
        arr = arr.astype(np.float32)

    return arr, int(seg.frame_rate)

def load_clip(path, rate, channels):
    """
    Decode an audio file and convert it to the given samplerate and channel count.
    Returns a float32 array of shape (frames, channels).
    """
    key = (path, rate, channels)
    if key not in loaded_cache:
        arr, _ = seg_to_numpy(AudioSegment.from_file(path).set_frame_rate(rate))
        if arr.ndim == 1:
            arr = arr.reshape(-1, 1)
        if arr.shape[1] != channels:
            if arr.shape[1] == 1:
                arr = np.repeat(arr, channels, axis=1)
            elif channels == 1:
                arr = arr.mean(axis=1, keepdims=True)
            else:
                arr = arr[:, :channels]
        loaded_cache[key] = arr
    return loaded_cache[key]

class DeviceMixer:
    """One output stream for one device, mixing any number of overlapping clips."""

    def __init__(self, device):
        info = sd.query_devices(device, 'output')
        self.rate = int(info['default_samplerate'])
        self.channels = min(2, int(info['max_output_channels']))
        self._voices = []  # [clip, position] pairs
        self._lock = threading.Lock()
        self._stream = sd.OutputStream(samplerate=self.rate, device=device, channels=self.channels,
                                       dtype='float32', callback=self._callback)
        try:
            self._stream.start()
        except Exception:
            self._stream.close()
            raise

    @property
    def active(self):
        return self._stream.active

    def play(self, clip):
        with self._lock:
            self._voices.append([clip, 0])

    def close(self):
        try:
            self._stream.abort()
            self._stream.close()
        except Exception as e:
            print('[DeviceMixer] error closing stream:', e)

    def _callback(self, outdata, frames, time, status):
        outdata.fill(0)
        with self._lock:
            for voice in self._voices:
                clip, pos = voice
                chunk = clip[pos:pos + frames]
                outdata[:len(chunk)] += chunk
                voice[1] = pos + len(chunk)
            self._voices = [v for v in self._voices if v[1] < len(v[0])]
        np.clip(outdata, -1.0, 1.0, out=outdata)

# Open mixers by device index (None = system default)
mixers = {}
mixers_lock = threading.Lock()

def playback_devices():
    """Devices a sound should play on: the output, plus the monitor if it is a different device."""
    devices = [current_output_device]
    if monitor_enabled and monitor_device is not None:
        output = current_output_device
        if output is None:
            try:
                output = sd.query_devices(kind='output').get('index')
            except Exception:
                pass
        if monitor_device != output:
            devices.append(monitor_device)
    return devices

def get_mixer(device):
    """Return the open mixer for a device, opening it if needed. Caller must hold mixers_lock."""
    mixer = mixers.get(device)
    if mixer is not None and not mixer.active:
        # stream died (e.g. device unplugged), so reopen it
        mixers.pop(device).close()
        mixer = None
    if mixer is None:
        mixer = mixers[device] = DeviceMixer(device)
    return mixer

def close_unused_mixers():
    """Close mixers for devices that are no longer selected, or all of them when stopped."""
    with mixers_lock:
        wanted = playback_devices() if soundboard_running else []
        for device in [d for d in mixers if d not in wanted]:
            mixers.pop(device).close()

def play_sound(path):
    """
    Play a sound immediately (from GUI or hotkey) on the output device and, if enabled,
    the monitor device. Sounds overlap instead of cutting each other off.
    If soundboard is stopped, playback will be suppressed (defensive).
    """
    if not soundboard_running:
        print('[play_sound] suppressed because soundboard is stopped')
        return {'ok': False, 'error': 'soundboard not started'}
    errors = []
    ready = []
    with mixers_lock:
        # stop may have happened while waiting for the lock
        if not soundboard_running:
            return {'ok': False, 'error': 'soundboard not started'}
        # Prepare every device first so that they all start together.
        # One failing device must not silence the other.
        for device in playback_devices():
            try:
                mixer = get_mixer(device)
                ready.append((mixer, load_clip(path, mixer.rate, mixer.channels)))
            except Exception as e:
                print(f'Playback error on device {device}:', e)
                errors.append(str(e))
        for mixer, clip in ready:
            mixer.play(clip)
    if errors:
        return {'ok': False, 'error': '; '.join(errors)}
    return {'ok': True}

# Hotkey management
hotkey_handles = {}

def register_hotkey(hotkey, path):
    """
    Register a hotkey only if soundboard_running is True.
    Returns True if registered, False otherwise.
    """
    unregister_hotkey(hotkey)
    def _play():
        # Keep handler light - delegate to thread
        threading.Thread(target=play_sound, args=(path,), daemon=True).start()

    if not soundboard_running:
        # Do not register now; done when start_soundboard is called
        return False

    try:
        handle = keyboard.add_hotkey(hotkey, _play, suppress=False)
        hotkey_handles[hotkey] = handle
        print(f'Registered {hotkey} -> {path}')
        return True
    except Exception as e:
        print('Failed to register hotkey:', e)
        return False

def check_hotkey(hotkey):
    """
    Returns (error, warning). error: the hotkey itself is invalid.
    warning: it could not be checked, e.g. no permission to access the keyboard.
    """
    if not hotkey:
        return 'hotkey is empty', None
    try:
        keyboard.parse_hotkey(hotkey)
    except ValueError as e:
        return f'invalid hotkey "{hotkey}": {e.args[0] if e.args else e}', None
    except (Exception, SystemExit) as e:
        return None, f'keyboard is not accessible, so the hotkey may not work: {e}'
    return None, None

def unregister_hotkey(hotkey):
    if hotkey in hotkey_handles:
        try:
            keyboard.remove_hotkey(hotkey_handles[hotkey])
        except Exception:
            pass
        hotkey_handles.pop(hotkey, None)

def clear_all_hotkeys():
    for hk in list(hotkey_handles.keys()):
        unregister_hotkey(hk)

# Input loopback streams (global so we can stop them)
input_stream = None                 # sd.InputStream reading mic
input_out_stream = None             # sd.OutputStream for primary output
input_monitor_stream = None         # sd.OutputStream for monitor output (if different device)
input_stream_lock = threading.Lock()

def start_input_loopback():
    """
    Start an input stream and route microphone audio to:
      - primary output device (current_output_device or default)
      - if monitor_enabled and monitor_device set, also to monitor device
    Returns True if loopback started, False otherwise.
    """
    global input_stream, input_out_stream, input_monitor_stream
    with input_stream_lock:
        if input_stream is not None:
            # already running
            return True
        if not input_enabled or input_device is None:
            return False
        try:
            in_dev_idx = int(input_device)
            in_dev_info = sd.query_devices(in_dev_idx)
            out_idx = int(current_output_device) if current_output_device is not None else None
            out_dev_info = sd.query_devices(out_idx) if out_idx is not None else None
            mon_idx = int(monitor_device) if (monitor_enabled and monitor_device is not None) else None
            mon_dev_info = sd.query_devices(mon_idx) if mon_idx is not None else None

            # choose a samplerate; prefer input's default sample rate
            try:
                rate = int(in_dev_info.get('default_samplerate', 44100))
            except Exception:
                rate = 44100

            # channel counts
            in_ch = int(in_dev_info.get('max_input_channels', 1) or 1)
            out_ch = int(out_dev_info.get('max_output_channels', in_ch) if out_dev_info is not None else in_ch)
            mon_ch = int(mon_dev_info.get('max_output_channels', in_ch) if mon_dev_info is not None else in_ch)

            # clamp minimum channels to 1
            in_ch = max(1, in_ch)
            out_ch = max(1, out_ch)
            mon_ch = max(1, mon_ch)

            # If monitor device is same as output device, we only need one output stream
            same_output_and_monitor = (mon_idx is not None and out_idx is not None and mon_idx == out_idx)

            # Create output streams
            # Use None for device to pick default if device index is None
            try:
                input_out_stream = sd.OutputStream(samplerate=rate, device=(out_idx if out_idx is not None else None),
                                                   channels=out_ch, dtype='float32')
                input_out_stream.start()
            except Exception as e:
                # cleanup if partial
                print('[start_input_loopback] failed to open primary output stream:', e)
                try:
                    if input_out_stream is not None:
                        input_out_stream.close()
                except Exception:
                    pass
                input_out_stream = None
                # still continue if monitor only? but normally we want primary output
                # return False to indicate failure
                return False

            if not same_output_and_monitor and mon_idx is not None:
                try:
                    input_monitor_stream = sd.OutputStream(samplerate=rate, device=mon_idx,
                                                          channels=mon_ch, dtype='float32')
                    input_monitor_stream.start()
                except Exception as e:
                    print('[start_input_loopback] failed to open monitor output stream:', e)
                    try:
                        if input_monitor_stream is not None:
                            input_monitor_stream.close()
                    except Exception:
                        pass
                    input_monitor_stream = None
                    # don't fail completely; we can still proceed with primary output
            else:
                # If same device, reuse input_out_stream (set monitor stream reference to None to avoid double-writing)
                input_monitor_stream = None

            # input callback: read and forward to output streams
            def callback(indata, frames, time, status):
                if status:
                    # Non-fatal warnings from PortAudio
                    print('[input loopback] status:', status)
                try:
                    # indata shape: (frames, in_ch)
                    # prepare buffer for primary output
                    if input_out_stream is not None:
                        try:
                            if indata.shape[1] != input_out_stream.channels:
                                # adapt channels
                                if indata.shape[1] == 1 and input_out_stream.channels >= 2:
                                    outbuf = np.tile(indata, (1, input_out_stream.channels))
                                else:
                                    minch = min(indata.shape[1], input_out_stream.channels)
                                    outbuf = np.zeros((frames, input_out_stream.channels), dtype='float32')
                                    outbuf[:, :minch] = indata[:, :minch]
                            else:
                                outbuf = indata
                            input_out_stream.write(outbuf)
                        except Exception as e:
                            print('[input loopback] write to primary output failed:', e)
                    # prepare buffer for monitor output (if separate)
                    if input_monitor_stream is not None:
                        try:
                            if indata.shape[1] != input_monitor_stream.channels:
                                if indata.shape[1] == 1 and input_monitor_stream.channels >= 2:
                                    monbuf = np.tile(indata, (1, input_monitor_stream.channels))
                                else:
                                    minch = min(indata.shape[1], input_monitor_stream.channels)
                                    monbuf = np.zeros((frames, input_monitor_stream.channels), dtype='float32')
                                    monbuf[:, :minch] = indata[:, :minch]
                            else:
                                monbuf = indata
                            input_monitor_stream.write(monbuf)
                        except Exception as e:
                            print('[input loopback] write to monitor output failed:', e)
                except Exception as e:
                    print('[input loopback] callback error:', e)

            # Open input stream (non-blocking)
            input_stream = sd.InputStream(samplerate=rate, device=in_dev_idx, channels=in_ch, dtype='float32', callback=callback)
            input_stream.start()

            print(f'[start_input_loopback] started input loopback {input_device} -> {current_output_device} ' +
                  (f'and monitor {monitor_device}' if input_monitor_stream is not None else ''))
            return True
        except Exception as e:
            print('[start_input_loopback] error while starting loopback:', e)
            try:
                if input_stream is not None:
                    input_stream.close()
                if input_out_stream is not None:
                    input_out_stream.close()
                if input_monitor_stream is not None:
                    input_monitor_stream.close()
            except Exception:
                pass
            input_stream = None
            input_out_stream = None
            input_monitor_stream = None
            return False

def stop_input_loopback():
    """
    Stop and close the loopback streams if running.
    """
    global input_stream, input_out_stream, input_monitor_stream
    with input_stream_lock:
        if input_stream is None and input_out_stream is None and input_monitor_stream is None:
            return
        try:
            if input_stream is not None:
                try:
                    input_stream.stop()
                except Exception:
                    pass
                try:
                    input_stream.close()
                except Exception:
                    pass
        except Exception:
            pass
        try:
            if input_out_stream is not None:
                try:
                    input_out_stream.stop()
                except Exception:
                    pass
                try:
                    input_out_stream.close()
                except Exception:
                    pass
        except Exception:
            pass
        try:
            if input_monitor_stream is not None:
                try:
                    input_monitor_stream.stop()
                except Exception:
                    pass
                try:
                    input_monitor_stream.close()
                except Exception:
                    pass
        except Exception:
            pass
        input_stream = None
        input_out_stream = None
        input_monitor_stream = None
        print('[stop_input_loopback] stopped')

def start_soundboard():
    """
    Register hotkeys for all mappings where file exists.
    Also start input loopback if configured.
    """
    global soundboard_running
    if soundboard_running:
        return {'ok': True, 'msg': 'already running'}
    soundboard_running = True
    registered = 0
    failed = []
    for hk, info in mappings.items():
        path = info.get('path')
        if not is_missing(path):
            if register_hotkey(hk, path):
                registered += 1
            else:
                failed.append(hk)
                print(f'[start_soundboard] failed to register {hk}')
    # start input loopback if enabled
    if input_enabled and input_device is not None:
        ok = start_input_loopback()
        if not ok:
            print('[start_soundboard] warning: input loopback failed to start')
    print(f'[start_soundboard] started, registered {registered} hotkeys')
    return {'ok': True, 'registered': registered, 'failed': failed}

def stop_soundboard():
    """
    Unregister all hotkeys, stop sounds that are playing and block new ones.
    Also stop input loopback if running.
    """
    global soundboard_running
    clear_all_hotkeys()
    soundboard_running = False
    close_unused_mixers()
    # stop input loopback
    stop_input_loopback()
    print('[stop_soundboard] stopped, hotkeys unregistered')
    return {'ok': True}

# Clean up names saved by older versions
for info in mappings.values():
    info['name'] = clean_name(info.get('name'))

# API exposed to JS
class Api:
    def list_devices(self):
        """
        Returns {'ok': True, 'devices': [...], 'default_output': idx, 'selected_output': idx,
                 'monitor_device': idx, 'monitor_enabled': bool, 'theme': str,
                 'input_device': idx, 'input_enabled': bool}
        """
        try:
            hostapis = sd.query_hostapis()
            devices = sd.query_devices()
            # default output if available
            default_out = None
            try:
                d = sd.default.device
                if isinstance(d, (tuple, list)):
                    default_out = d[1]
                elif isinstance(d, int):
                    default_out = d
            except Exception:
                default_out = None

            outs = []
            for i, d in enumerate(devices):
                moc = d.get('max_output_channels', 0)
                mic = d.get('max_input_channels', 0)
                hostapi_name = None
                try:
                    if 'hostapi' in d and d['hostapi'] is not None and d['hostapi'] < len(hostapis):
                        hostapi_name = hostapis[d['hostapi']]['name']
                except Exception:
                    hostapi_name = None
                outs.append({
                    'index': i,
                    'name': d.get('name'),
                    'max_output_channels': moc,
                    'max_input_channels': mic,
                    'hostapi': hostapi_name
                })

            print(f'[Api.list_devices] called, found {len(outs)} devices, default_output={default_out}, selected_output={current_output_device}, monitor={monitor_device}/{monitor_enabled}, input={input_device}/{input_enabled}, theme={theme_setting}')
            return {'ok': True, 'devices': outs, 'default_output': default_out, 'selected_output': current_output_device,
                    'monitor_device': monitor_device, 'monitor_enabled': bool(monitor_enabled),
                    'input_device': input_device, 'input_enabled': bool(input_enabled), 'theme': theme_setting}
        except Exception as e:
            import traceback
            tb = traceback.format_exc()
            print('[Api.list_devices] ERROR:', tb)
            return {'ok': False, 'error': str(e), 'trace': tb}

    def set_output_device(self, index):
        global current_output_device
        try:
            if index is None or index == '':
                current_output_device = None
            else:
                current_output_device = int(index)
            save_settings()
            close_unused_mixers()
            print(f'[Api.set_output_device] set to {current_output_device}')
            # If input loopback is running, restart it so it uses the new output device
            try:
                if input_stream is not None:
                    stop_input_loopback()
                    if input_enabled:
                        start_input_loopback()
            except Exception as e:
                print('[Api.set_output_device] error restarting input loopback:', e)
            return {'ok': True}
        except Exception as e:
            return {'ok': False, 'error': str(e)}

    def set_monitor_device(self, index):
        global monitor_device
        try:
            if index is None or index == '':
                monitor_device = None
            else:
                monitor_device = int(index)
            save_settings()
            close_unused_mixers()
            print(f'[Api.set_monitor_device] set to {monitor_device}')
            # restart input loopback if running to pick up monitor changes
            try:
                if input_stream is not None:
                    stop_input_loopback()
                    if input_enabled and soundboard_running:
                        start_input_loopback()
            except Exception as e:
                print('[Api.set_monitor_device] error restarting input loopback:', e)
            return {'ok': True}
        except Exception as e:
            return {'ok': False, 'error': str(e)}

    def set_monitor_enabled(self, enabled):
        global monitor_enabled
        try:
            if enabled and monitor_device is None:
                return {'ok': False, 'error': 'select a Hear Myself device first'}
            monitor_enabled = bool(enabled)
            save_settings()
            close_unused_mixers()
            print(f'[Api.set_monitor_enabled] set to {monitor_enabled}')
            try:
                if input_stream is not None:
                    stop_input_loopback()
                    if input_enabled and soundboard_running:
                        start_input_loopback()
            except Exception as e:
                print('[Api.set_monitor_enabled] error restarting input loopback:', e)
            return {'ok': True}
        except Exception as e:
            return {'ok': False, 'error': str(e)}

    def set_theme(self, theme):
        """
        theme: 'system' | 'light' | 'dark'
        """
        global theme_setting
        if theme not in ('system', 'light', 'dark'):
            return {'ok': False, 'error': 'invalid theme'}
        theme_setting = theme
        save_settings()
        print('[Api.set_theme] theme set to', theme)
        return {'ok': True}

    def set_input_device(self, index):
        global input_device
        try:
            if index is None or index == '':
                input_device = None
            else:
                input_device = int(index)
            save_settings()
            print(f'[Api.set_input_device] set to {input_device}')
            # restart loopback (or start it, if it was waiting for a device)
            try:
                stop_input_loopback()
                if input_enabled and soundboard_running and input_device is not None:
                    if not start_input_loopback():
                        return {'ok': False, 'error': 'could not open the microphone, see console'}
            except Exception as e:
                print('[Api.set_input_device] error restarting input loopback:', e)
            return {'ok': True}
        except Exception as e:
            return {'ok': False, 'error': str(e)}

    def set_input_enabled(self, enabled):
        global input_enabled
        try:
            if enabled and input_device is None:
                return {'ok': False, 'error': 'select a microphone first'}
            input_enabled = bool(enabled)
            # start/stop loopback according to new flag and running state
            started = True
            if input_enabled and soundboard_running:
                started = start_input_loopback()
                input_enabled = started
            else:
                stop_input_loopback()
            save_settings()
            print(f'[Api.set_input_enabled] set to {input_enabled}')
            if not started:
                return {'ok': False, 'error': 'could not open the microphone, see console'}
            return {'ok': True}
        except Exception as e:
            return {'ok': False, 'error': str(e)}

    def get_mappings(self):
        # '(missing)' is only added for display, never saved
        return {
            hk: {**info, 'name': info.get('name', '') + (MISSING_SUFFIX if is_missing(info.get('path')) else '')}
            for hk, info in mappings.items()
        }

    def get_state(self):
        """
        Return runtime state to the UI so it can update Start/Stop and enable/disable controls.
        """
        return {
            'running': soundboard_running,
            'output_device': current_output_device,
            'monitor_device': monitor_device,
            'monitor_enabled': bool(monitor_enabled),
            'input_device': input_device,
            'input_enabled': bool(input_enabled),
            'theme': theme_setting
        }

    def save_imported_file(self, data_url, filename):
        """
        Expect data_url like "data:audio/xxx;base64,AAAA..."
        """
        try:
            filename = Path(filename).name
            if ',' in data_url:
                header, b64 = data_url.split(',', 1)
            else:
                b64 = data_url
            dest = APP_DIR / filename
            if dest.exists():
                base = dest.stem
                ext = dest.suffix
                i = 1
                while (APP_DIR / f"{base}_{i}{ext}").exists():
                    i += 1
                dest = APP_DIR / f"{base}_{i}{ext}"
            data = base64.b64decode(b64)
            with open(dest, 'wb') as wf:
                wf.write(data)
            print(f'[Api.save_imported_file] saved: {dest}')
            return {'ok': True, 'path': str(dest)}
        except Exception as e:
            import traceback
            tb = traceback.format_exc()
            print('[Api.save_imported_file] ERROR:', tb)
            return {'ok': False, 'error': str(e), 'trace': tb}

    def assign_hotkey(self, hotkey, path, name=None):
        """
        Save mapping; register if soundboard is running and file exists.
        Invalid hotkeys are rejected and not saved.
        """
        hotkey = (hotkey or '').strip()
        error, warning = check_hotkey(hotkey)
        if error:
            return {'ok': False, 'error': error}
        mappings[hotkey] = {'path': path, 'name': name or Path(path).name}
        save_mappings()
        if soundboard_running and not is_missing(path):
            if not register_hotkey(hotkey, path) and not warning:
                warning = 'the hotkey could not be registered, see console'
        return {'ok': True, 'warning': warning}

    def remove_mapping(self, hotkey):
        if hotkey in mappings:
            unregister_hotkey(hotkey)
            mappings.pop(hotkey)
            save_mappings()
            return {'ok': True}
        return {'ok': False, 'error': 'not found'}

    def play_now(self, path):
        """
        Play now from GUI (also respects soundboard_running).
        """
        result = play_sound(path)
        return result

    def start(self):
        return start_soundboard()

    def stop(self):
        return stop_soundboard()

    def export_settings_file(self):
        """
        Write settings JSON to APP_DIR and return the file path.
        Also attempt to reveal the file in the OS file manager (Explorer/Finder).
        """
        try:
            payload = {'mappings': mappings, 'output_device': current_output_device,
                       'monitor_device': monitor_device, 'monitor_enabled': bool(monitor_enabled),
                       'input_device': input_device, 'input_enabled': bool(input_enabled),
                       'theme': theme_setting}
            txt = json.dumps(payload, indent=2, ensure_ascii=False)
            dest = APP_DIR / 'py_soundboard_settings.json'
            with open(dest, 'w', encoding='utf-8') as wf:
                wf.write(txt)
            # Attempt to reveal the file in OS file manager
            try:
                p = str(dest)
                if sys.platform.startswith('win'):
                    # explorer /select,"path"
                    subprocess.run(['explorer', '/select,', p])
                elif sys.platform == 'darwin':
                    subprocess.run(['open', '-R', p])
                else:
                    # linux: open the containing folder
                    subprocess.run(['xdg-open', str(dest.parent)])
            except Exception as e:
                print('[export_settings_file] could not reveal file:', e)
            return {'ok': True, 'path': str(dest)}
        except Exception as e:
            import traceback
            tb = traceback.format_exc()
            print('[Api.export_settings_file] ERROR:', tb)
            return {'ok': False, 'error': str(e), 'trace': tb}

    def reveal_file(self, path):
        """
        Reveal a path in the file manager (if possible).
        """
        try:
            p = Path(path)
            if not p.exists():
                return {'ok': False, 'error': 'path does not exist'}
            if sys.platform.startswith('win'):
                subprocess.run(['explorer', '/select,', str(p)])
            elif sys.platform == 'darwin':
                subprocess.run(['open', '-R', str(p)])
            else:
                subprocess.run(['xdg-open', str(p.parent)])
            return {'ok': True}
        except Exception as e:
            return {'ok': False, 'error': str(e)}

    def import_settings(self, json_text):
        """
        Import settings JSON (string). Replace mappings and selected output/input.
        Will register hotkeys only for files that exist locally; missing files are marked.
        """
        global current_output_device, mappings, monitor_device, monitor_enabled, theme_setting, input_device, input_enabled
        try:
            obj = json.loads(json_text)
            new_mappings = obj.get('mappings', {})
            new_output = obj.get('output_device', None)
            new_monitor = obj.get('monitor_device', None)
            new_monitor_enabled = obj.get('monitor_enabled', False)
            new_input = obj.get('input_device', None)
            new_input_enabled = obj.get('input_enabled', False)
            new_theme = obj.get('theme', 'system')

            # Clear existing hotkeys
            clear_all_hotkeys()

            # Replace mappings
            mappings = {}
            for hk, info in new_mappings.items():
                path = info.get('path')
                name = clean_name(info.get('name')) or (Path(path).name if path else '')
                mappings[hk] = {'path': path, 'name': name}
                if path and Path(path).exists():
                    if soundboard_running:
                        try:
                            register_hotkey(hk, path)
                        except Exception:
                            pass

            # set output/monitor/input/theme
            current_output_device = new_output
            monitor_device = new_monitor
            monitor_enabled = bool(new_monitor_enabled)
            input_device = new_input
            input_enabled = bool(new_input_enabled)
            theme_setting = new_theme
            close_unused_mixers()
            save_mappings()
            save_settings()
            print('[Api.import_settings] imported settings, registered hotkeys where files exist.')
            return {'ok': True}
        except Exception as e:
            import traceback
            tb = traceback.format_exc()
            print('[Api.import_settings] ERROR:', tb)
            return {'ok': False, 'error': str(e), 'trace': tb}


# HTML UI (Tailwind + JS) with Monitor toggle + theme selector + improved layout + Input Device controls
html = r'''
<!doctype html>
<html>
<head>
  <meta charset="utf-8" />
  <title>OSP - OpiSoundTab</title>
  <script src="https://cdn.tailwindcss.com"></script>
  <style>
    body { -webkit-font-smoothing:antialiased; }
    td, th { word-break:break-all; }
    pre#diagnose { max-height: 160px; overflow: auto; background: #111827; color: #e5e7eb; padding: 8px; border-radius: 6px; font-size: 12px; }
    .muted { opacity: 0.6; }
    .card { background: white; border-radius: 8px; box-shadow: 0 1px 3px rgba(0,0,0,0.06); padding: 16px; }
    /* dark mode styles applied when .dark class is on <html> */
    .dark .card { background: #0b1220; color: #e6eef8; box-shadow: 0 1px 6px rgba(0,0,0,0.6); }
    .dark body { background: #071029; color: #d8e6f8; }

    /* Make controls (buttons/selects/inputs) adapt to dark mode */
    .card button, .card select, .card input[type="file"], .card input[type="text"] {
      transition: background-color .15s, color .15s, border-color .15s;
    }
    .dark .card button, .dark .card select, .dark .card input[type="file"], .dark .card input[type="text"], .dark .card .px-4, .dark .card .px-3 {
      background-color: #0f1724 !important;
      color: #e6eef8 !important;
      border-color: rgba(255,255,255,0.06) !important;
    }
    /* Specific override for default white utility backgrounds */
    .dark .bg-gray-50 { background-color: #071029 !important; }
    .dark .bg-white { background-color: #0b1220 !important; }
    .dark .bg-gray-100 { background-color: #0f1724 !important; color: #cfe6ff !important; }
    .dark .bg-gray-200 { background-color: #111827 !important; color: #cfe6ff !important; }
    .dark .bg-yellow-100 { background-color: #2a2f3b !important; color: #ffeebb !important; }
    .dark .bg-blue-600 { background-color: #0b4a6f !important; }
    .dark .bg-indigo-600 { background-color: #1f4692 !important; }
    .dark .bg-green-600 { background-color: #11684a !important; }
    .dark .text-gray-500 { color: #9fb0c8 !important; }
    .dark select { background-color: transparent !important; color: #e6eef8 !important; }

    /* Make small icon-only buttons tidy */
    .icon-btn { display:inline-flex; align-items:center; justify-content:center; gap:0.5rem; padding:6px 8px; border-radius:6px; border:1px solid rgba(0,0,0,0.04); }
    .icon-only { width:36px; height:36px; padding:0; }
    .icon-btn svg { width:18px; height:18px; fill:currentColor; }

    /* Prevent wrapping in output device row */
    .nowrap-row { display:flex; gap:0.5rem; align-items:center; flex-wrap:nowrap; }

    /* Ensure selects and small controls don't overflow */
    select, input[type="text"], .px-4, .px-3 { min-height:36px; }

    /* small responsive tweak to keep monitor controls aligned */
    @media (max-width: 768px) {
      .nowrap-row { flex-wrap:wrap; }
    }
  </style>
</head>
<body class="bg-gray-50 text-gray-900">
  <div class="max-w-4xl mx-auto p-6 space-y-6">
    <header class="flex items-start justify-between gap-4">
      <div>
        <h1 class="text-2xl font-semibold">OSP - OpiSoundTab</h1>
        <p class="text-sm text-gray-500 mt-1">Local soundboard — import audio, assign hotkeys, control playback.</p>
      </div>
      <div class="flex items-center gap-3">
        <!-- Single toggle button replaces Start/Stop -->
        <button id="toggleBtn" class="icon-btn bg-green-600 text-white rounded hover:bg-green-700" title="Start / Stop">
          <!-- play / stop icon is swapped in JS -->
          <svg id="toggleIcon" viewBox="0 0 24 24" class="w-4 h-4" aria-hidden="true"><path d="M8 5v14l11-7z"/></svg>
          <span id="toggleLabel" class="ml-1 text-sm font-medium">Start</span>
        </button>
      </div>
    </header>

    <!-- Controls row -->
    <div class="card flex flex-col md:flex-row md:items-center md:justify-between gap-4">
      <div class="flex items-center gap-3">
        <label class="cursor-pointer inline-flex items-center gap-2">
          <input id="fileinput" type="file" accept="audio/*" multiple class="hidden" />
          <span class="px-4 py-2 bg-indigo-600 text-white rounded hover:bg-indigo-700 icon-btn" title="Import audio">
            <!-- upload icon -->
            <svg viewBox="0 0 24 24" class="w-4 h-4"><path d="M5 20h14v-2H5v2zm7-18L5.33 9h3.34v6h6.66V9h3.34L12 2z"/></svg>
            <span class="hidden sm:inline">Import</span>
          </span>
        </label>

        <button id="refreshBtn" class="icon-btn bg-gray-100 rounded hover:bg-gray-200" title="Refresh">
          <svg viewBox="0 0 24 24"><path d="M12 6V3L8 7l4 4V8c2.76 0 5 2.24 5 5 0 .34-.03.67-.08 1h2.02c.05-.33.06-.66.06-1 0-3.87-3.13-7-7-7zM6.08 12c-.05.33-.08.66-.08 1 0 3.87 3.13 7 7 7v3l4-4-4-4v3c-2.76 0-5-2.24-5-5 0-.34.03-.67.08-1H6.08z"/></svg>
        </button>

        <button id="diagnoseBtn" class="icon-btn bg-yellow-100 rounded hover:bg-yellow-200" title="Diagnose">
          <svg viewBox="0 0 24 24"><path d="M11 7h2v6h-2zM11 15h2v2h-2z"/><path d="M12 2a10 10 0 1010 10A10.011 10.011 0 0012 2zm0 18a8 8 0 118-8 8.009 8.009 0 01-8 8z"/></svg>
        </button>
      </div>

      <div class="flex items-center gap-3">
        <button id="exportBtn" class="icon-btn bg-green-600 text-white rounded" title="Export settings">
          <svg viewBox="0 0 24 24"><path d="M5 20h14v-2H5v2zm7-18l-5 5h3v6h4V7h3z"/></svg>
          <span class="hidden sm:inline ml-1">Export</span>
        </button>

        <label class="cursor-pointer inline-block">
          <input id="importSettingsInput" type="file" accept=".json,application/json" class="hidden" />
          <span class="px-3 py-1 bg-blue-600 text-white rounded hover:bg-blue-700 icon-btn" title="Import settings">
            <svg viewBox="0 0 24 24"><path d="M19 9h-4V3H9v6H5l7 7 7-7z"/><path d="M5 18v2h14v-2H5z"/></svg>
            <span class="hidden sm:inline ml-1">Import</span>
          </span>
        </label>

        <div class="ml-2 text-sm text-gray-500">Theme:
          <select id="themeSelect" class="ml-2 border rounded p-1 text-sm">
            <option value="system">System</option>
            <option value="light">Light</option>
            <option value="dark">Dark</option>
          </select>
        </div>
      </div>
    </div>

    <!-- Output, Monitor & Input -->
    <div class="card grid grid-cols-1 md:grid-cols-3 gap-4 items-center">
      <div class="md:col-span-3">
        <h3 class="font-medium mb-2">Output Device</h3>
        <div class="nowrap-row mb-3">
          <select id="devices" class="w-full border rounded p-2"></select>
          <button id="setDeviceBtn" class="px-3 py-2 bg-indigo-600 text-white rounded hover:bg-indigo-700 icon-btn" title="Set output">
            <svg viewBox="0 0 24 24"><path d="M3 12h2v7h14v-7h2v9H3z"/><path d="M12 3l4 4h-3v4h-2V7H8z"/></svg>
            <span class="hidden sm:inline ml-1">Set</span>
          </button>
        </div>
      </div>

      <div class="md:col-span-3">
        <h3 class="font-medium mb-2">Hear Myself</h3>
        <select id="monitorDevices" class="w-full border rounded p-2 mb-2"></select>
        <div class="flex items-center gap-2 mb-4">
          <label class="flex items-center gap-2">
            <input type="checkbox" id="monitorToggle" />
            <span class="text-sm text-gray-600" title="hear soundboard and microphone">Enable Hear Myself</span>
          </label>
          <div id="monitorMsg" class="text-xs text-gray-500 ml-auto"></div>
        </div>
      </div>

      <div class="md:col-span-3">
        <h3 class="font-medium mb-2">Microphone Input</h3>
        <select id="inputDevices" class="w-full border rounded p-2 mb-2"></select>
        <div class="flex items-center gap-2">
          <label class="flex items-center gap-2">
            <input type="checkbox" id="inputToggle" />
            <span class="text-sm text-gray-600" title="Loopback (route mic -> output while running)">Enable Mic</span>
          </label>
          <div id="inputMsg" class="text-xs text-gray-500 ml-auto"></div>
        </div>
      </div>

      <div id="deviceMsg" class="text-sm text-red-500 mt-2 md:col-span-3"></div>
      <div id="diagnose-container" style="display:none;" class="md:col-span-3">
        <div class="text-xs text-gray-500 mb-1">Raw device response (debug):</div>
        <pre id="diagnose"></pre>
      </div>
    </div>

    <!-- Imported files -->
    <div class="card">
      <h3 class="font-medium mb-2">Imported Files (not yet mapped)</h3>
      <div id="importList" class="space-y-2 text-sm text-gray-700"></div>
    </div>

    <!-- Mappings -->
    <div class="card">
      <h3 class="font-medium mb-3">Mappings</h3>
      <div class="overflow-x-auto">
        <table id="maptable" class="min-w-full text-sm">
          <thead class="text-left text-gray-500">
            <tr><th class="p-2">Hotkey</th><th class="p-2">Name</th><th class="p-2">Path</th><th class="p-2">Actions</th></tr>
          </thead>
          <tbody id="mapBody" class="divide-y"></tbody>
        </table>
      </div>
    </div>

  </div>

  <script>
    // Theme helpers
    function applyTheme(theme) {
      // theme: 'system' | 'light' | 'dark'
      if (theme === 'system') {
        const prefersDark = window.matchMedia && window.matchMedia('(prefers-color-scheme: dark)').matches;
        document.documentElement.classList.toggle('dark', prefersDark);
      } else {
        document.documentElement.classList.toggle('dark', theme === 'dark');
      }
    }

    function waitForApi(timeout = 5000) {
      return new Promise((resolve, reject) => {
        const start = Date.now();
        (function check() {
          if (window.pywebview && window.pywebview.api) return resolve();
          if (Date.now() - start > timeout) return reject(new Error('pywebview.api not available'));
          setTimeout(check, 100);
        })();
      });
    }

    // Fill a device dropdown so that it always shows what is really configured.
    // selected === null means nothing is configured: show `emptyOption` instead of the first device.
    function fillDeviceSelect(sel, devices, describe, selected, emptyOption, noneText) {
      sel.innerHTML = '';
      const add = (value, text, disabled) => {
        const o = document.createElement('option');
        o.value = value;
        o.textContent = text;
        o.disabled = !!disabled;
        sel.appendChild(o);
      };
      if (devices.length === 0) {
        add('', noneText, true);
        sel.value = '';
        return;
      }
      add('', emptyOption.text, emptyOption.disabled);
      devices.forEach(d => add(d.index, describe(d)));
      if (selected === null) {
        sel.value = '';
      } else {
        if (!devices.some(d => d.index === selected)) add(selected, `Saved device #${selected} is not available`, true);
        sel.value = String(selected);
      }
    }

    async function populateDevices(showDebug=false) {
      const sel = document.getElementById('devices');
      const monitorSel = document.getElementById('monitorDevices');
      const inputSel = document.getElementById('inputDevices');
      const msg = document.getElementById('deviceMsg');
      const diag = document.getElementById('diagnose');
      sel.disabled = true;
      monitorSel.disabled = true;
      inputSel.disabled = true;
      msg.textContent = 'Scanning devices...';
      diag.textContent = '';

      let out;
      try {
        out = await window.pywebview.api.list_devices();
      } catch (err) {
        msg.textContent = 'API call failed: ' + err;
        console.error('list_devices call failed', err);
        sel.disabled = false;
        monitorSel.disabled = false;
        inputSel.disabled = false;
        return;
      }

      if (showDebug) {
        try { diag.textContent = JSON.stringify(out, null, 2); document.getElementById('diagnose-container').style.display = 'block'; } catch(e){ diag.textContent = String(out); }
      } else {
        document.getElementById('diagnose-container').style.display = 'none';
      }

      let devices = [];
      let selectedOutput = null;
      let selectedMonitor = null;
      let monitorEnabled = false;
      let selectedInput = null;
      let inputEnabled = false;
      let theme = 'system';

      if (Array.isArray(out)) {
        devices = out;
      } else if (out && out.ok === true && Array.isArray(out.devices)) {
        devices = out.devices;
        selectedOutput = out.selected_output ?? null;
        selectedMonitor = out.monitor_device ?? null;
        monitorEnabled = !!out.monitor_enabled;
        selectedInput = out.input_device ?? null;
        inputEnabled = !!out.input_enabled;
        theme = out.theme || 'system';
      } else if (out && Array.isArray(out.devices)) {
        devices = out.devices;
        selectedOutput = out.selected_output ?? null;
        selectedMonitor = out.monitor_device ?? null;
        monitorEnabled = !!out.monitor_enabled;
        selectedInput = out.input_device ?? null;
        inputEnabled = !!out.input_enabled;
        theme = out.theme || 'system';
      } else {
        msg.textContent = 'Failed to list devices: ' + (out && out.error ? out.error : 'no devices returned');
        console.warn('list_devices returned unexpected:', out);
        sel.disabled = false;
        monitorSel.disabled = false;
        inputSel.disabled = false;
        return;
      }

      const outs = devices.filter(d => d.max_output_channels && d.max_output_channels > 0);
      const ins = devices.filter(d => d.max_input_channels && d.max_input_channels > 0);

      msg.textContent = '';

      const outText = d => `${d.name} (outputs: ${d.max_output_channels})`;
      const inText = d => `${d.name} (inputs: ${d.max_input_channels})`;
      const pickOne = { text: 'Select a device...', disabled: true };
      fillDeviceSelect(sel, outs, outText, selectedOutput, { text: 'System default' }, 'No output devices found');
      fillDeviceSelect(monitorSel, outs, outText, selectedMonitor, pickOne, 'No output devices found');
      fillDeviceSelect(inputSel, ins, inText, selectedInput, pickOne, 'No input devices found');

      // "enabled" without a device does nothing, so don't show it as enabled
      monitorEnabled = monitorEnabled && selectedMonitor !== null;
      inputEnabled = inputEnabled && selectedInput !== null;

      document.getElementById('monitorToggle').checked = !!monitorEnabled;
      document.getElementById('monitorMsg').textContent = monitorEnabled ? 'Hear Myself enabled' : '';
      document.getElementById('inputToggle').checked = !!inputEnabled;
      document.getElementById('inputMsg').textContent = inputEnabled ? 'Mic enabled' : '';

      // apply theme selection from API
      document.getElementById('themeSelect').value = theme || 'system';
      applyTheme(theme || 'system');

      sel.disabled = false;
      monitorSel.disabled = false;
      inputSel.disabled = false;
      msg.textContent = 'Devices loaded';
    }

    async function refresh() {
      await populateDevices();
      try {
        const maps = await window.pywebview.api.get_mappings();
        const tbody = document.getElementById('mapBody');
        tbody.innerHTML = '';
        for(const hk in maps){
          const info = maps[hk];
          const tr = document.createElement('tr');
          tr.className = 'hover:bg-gray-50';
          const tdHot = document.createElement('td'); tdHot.className='p-2 font-medium'; tdHot.textContent = hk;
          const tdName = document.createElement('td'); tdName.className='p-2'; tdName.textContent = info.name;
          const tdPath = document.createElement('td'); tdPath.className='p-2 text-xs text-gray-600'; tdPath.textContent = info.path;
          const tdAct = document.createElement('td'); tdAct.className='p-2';
          const playBtn = document.createElement('button'); playBtn.className='px-2 py-1 mr-2 bg-green-500 text-white rounded'; playBtn.textContent='Play';
          playBtn.onclick = ()=> window.pywebview.api.play_now(info.path).then(()=>{});
          const remBtn = document.createElement('button'); remBtn.className='px-2 py-1 bg-red-500 text-white rounded'; remBtn.textContent='Remove';
          remBtn.onclick = async ()=>{ if(confirm('Remove '+hk+'?')){ await window.pywebview.api.remove_mapping(hk); refresh(); } };
          tdAct.appendChild(playBtn); tdAct.appendChild(remBtn);

          tr.appendChild(tdHot); tr.appendChild(tdName); tr.appendChild(tdPath); tr.appendChild(tdAct);
          tbody.appendChild(tr);
        }
      } catch (err) {
        console.error('Failed to load mappings', err);
      }

      // Update Start/Stop UI based on runtime state
      try {
        const state = await window.pywebview.api.get_state();
        setRunningState(state.running);
      } catch (err) {
        console.warn('Failed to get state:', err);
      }
    }

    // UI running state helper
    let running = false;
    function setRunningState(isRunning) {
      running = !!isRunning;
      const toggleBtn = document.getElementById('toggleBtn');
      const toggleIcon = document.getElementById('toggleIcon');
      const toggleLabel = document.getElementById('toggleLabel');

      // update toggle appearance: play vs stop
      if (running) {
        toggleBtn.classList.remove('bg-green-600');
        toggleBtn.classList.add('bg-red-600');
        toggleIcon.innerHTML = '<path d="M6 6h4v12H6zM14 6h4v12h-4z"/>';
        toggleLabel.textContent = 'Stop';
      } else {
        toggleBtn.classList.remove('bg-red-600');
        toggleBtn.classList.add('bg-green-600');
        toggleIcon.innerHTML = '<path d="M8 5v14l11-7z"/>';
        toggleLabel.textContent = 'Start';
      }

      // disable play actions visually when stopped
      document.querySelectorAll('#mapBody button').forEach(b => {
        if (b.textContent === 'Play') {
          b.disabled = !running;
          if (!running) b.classList.add('muted'); else b.classList.remove('muted');
        }
      });
      // also imported files play buttons
      document.querySelectorAll('#importList button').forEach(b => {
        if (b.textContent === 'Play') {
          b.disabled = !running;
          if (!running) b.classList.add('muted'); else b.classList.remove('muted');
        }
      });
    }

    const importedFiles = [];

    function addImportedFileUI(path, name) {
      importedFiles.push({path, name});
      renderImportedList();
    }

    function renderImportedList() {
      const node = document.getElementById('importList');
      node.innerHTML = '';
      importedFiles.forEach((f, idx) => {
        const row = document.createElement('div');
        row.className = 'flex items-center justify-between p-2 border rounded';
        const left = document.createElement('div');
        left.innerHTML = `<div class="font-medium">${f.name}</div><div class="text-xs text-gray-500">${f.path}</div>`;
        const right = document.createElement('div');
        right.className = 'flex gap-2';
        const assign = document.createElement('button');
        assign.className = 'px-2 py-1 bg-indigo-600 text-white rounded';
        assign.textContent = 'Assign hotkey';
        assign.onclick = async () => {
          const hk = prompt('Assign a hotkey for ' + f.name + ' (eg: ctrl+alt+1) - leave empty to skip');
          if (hk) {
            const res = await window.pywebview.api.assign_hotkey(hk, f.path, f.name);
            if (res && res.ok) {
              importedFiles.splice(idx, 1);
              renderImportedList();
              refresh();
              if (res.warning) alert('Hotkey saved, but ' + res.warning);
            } else {
              alert('Failed to assign hotkey: ' + (res && res.error ? res.error : 'unknown'));
            }
          }
        };
        const play = document.createElement('button');
        play.className = 'px-2 py-1 bg-green-500 text-white rounded';
        play.textContent = 'Play';
        play.onclick = ()=> window.pywebview.api.play_now(f.path);
        right.appendChild(play);
        right.appendChild(assign);
        row.appendChild(left);
        row.appendChild(right);
        node.appendChild(row);
      });
      // Reflect current running state to disable play buttons when stopped
      setRunningState(running);
    }

    // Wire up UI after DOM ready and api present
    document.addEventListener('DOMContentLoaded', async () => {
      try {
        await waitForApi(8000);
      } catch (err) {
        console.error('pywebview.api not available:', err);
        document.getElementById('deviceMsg').textContent = 'Internal error: api not available';
        return;
      }

      // Buttons
      document.getElementById('refreshBtn').addEventListener('click', () => populateDevices(false));
      document.getElementById('diagnoseBtn').addEventListener('click', () => populateDevices(true));

      document.getElementById('setDeviceBtn').addEventListener('click', async ()=>{
        const sel = document.getElementById('devices');
        const idx = sel.value;
        const res = await window.pywebview.api.set_output_device(idx);
        if(!res.ok) alert('Failed to set device: ' + (res.error || 'unknown'));
        else {
          alert('Output device set. Playback will use this device.');
        }
      });

      // Monitor device controls
      document.getElementById('monitorDevices').addEventListener('change', async ()=>{
        const idx = document.getElementById('monitorDevices').value;
        await window.pywebview.api.set_monitor_device(idx);
        document.getElementById('monitorMsg').textContent = 'Monitor device updated';
      });
      document.getElementById('monitorToggle').addEventListener('change', async (ev) => {
        const enabled = ev.target.checked;
        const res = await window.pywebview.api.set_monitor_enabled(enabled);
        if (!res.ok) {
          ev.target.checked = !enabled;
          alert('Failed to change monitor: ' + (res.error || 'unknown'));
        } else {
          document.getElementById('monitorMsg').textContent = enabled ? 'Hear Myself enabled' : '';
        }
      });

      // Input device controls
      document.getElementById('inputDevices').addEventListener('change', async ()=>{
        const idx = document.getElementById('inputDevices').value;
        const res = await window.pywebview.api.set_input_device(idx);
        document.getElementById('inputMsg').textContent = res.ok ? 'Input device updated' : 'Failed: ' + res.error;
      });
      document.getElementById('inputToggle').addEventListener('change', async (ev) => {
        const enabled = ev.target.checked;
        const res = await window.pywebview.api.set_input_enabled(enabled);
        if (!res.ok) {
          ev.target.checked = !enabled;
          document.getElementById('inputMsg').textContent = '';
          alert('Failed to change input loopback: ' + (res.error || 'unknown'));
        } else {
          document.getElementById('inputMsg').textContent = enabled ? 'Mic enabled' : '';
        }
      });

      // Theme selector
      document.getElementById('themeSelect').addEventListener('change', async (ev) => {
        const theme = ev.target.value;
        const res = await window.pywebview.api.set_theme(theme);
        if (res && res.ok) {
          applyTheme(theme);
        }
      });

      // Single Toggle Start / Stop soundboard
      document.getElementById('toggleBtn').addEventListener('click', async () => {
        if (!running) {
          const res = await window.pywebview.api.start();
          if (!res.ok) {
            alert('Failed to start: ' + (res.error || 'unknown'));
            return;
          }
          setRunningState(true);
          refresh();
          if (res.failed && res.failed.length) alert('These hotkeys could not be registered: ' + res.failed.join(', '));
        } else {
          const res = await window.pywebview.api.stop();
          if (!res.ok) {
            alert('Failed to stop: ' + (res.error || 'unknown'));
            return;
          }
          setRunningState(false);
          refresh();
        }
      });

      // Export settings: write file on Python side and reveal it
      document.getElementById('exportBtn').addEventListener('click', async () => {
        try {
          const res = await window.pywebview.api.export_settings_file();
          if (!res.ok) {
            alert('Export failed: ' + (res.error || 'unknown'));
            return;
          }
          const path = res.path;
          alert('Settings exported to: ' + path + '\nThe folder should be opened/revealed automatically.');
        } catch (err) {
          alert('Export error: ' + err);
        }
      });

      // Import settings file (.json)
      document.getElementById('importSettingsInput').addEventListener('change', async (ev) => {
        const f = ev.target.files && ev.target.files[0];
        if (!f) return;
        try {
          const text = await f.text();
          const res = await window.pywebview.api.import_settings(text);
          if (!res.ok) {
            alert('Import failed: ' + (res.error || 'unknown'));
            console.error(res);
            return;
          }
          alert('Settings imported. Files missing will be marked. Refreshing UI.');
          refresh();
        } catch (err) {
          alert('Import failed: ' + err);
        }
        ev.target.value = '';
      });

      // File import handler using FileReader.readAsDataURL
      document.getElementById('fileinput').addEventListener('change', async (ev)=>{
        const files = ev.target.files;
        if(!files || files.length === 0) return;
        for(const f of files){
          try{
            const reader = new FileReader();
            reader.onload = async (e) => {
              const dataUrl = e.target.result;
              const saved = await window.pywebview.api.save_imported_file(dataUrl, f.name);
              if(saved && saved.ok){
                addImportedFileUI(saved.path, f.name);
              } else {
                alert('Failed to save file: ' + (saved && saved.error ? saved.error : 'unknown'));
              }
            };
            reader.onerror = (err) => { alert('File read error: ' + err); };
            reader.readAsDataURL(f);
          } catch (err){
            alert('Import error: ' + err);
          }
        }
        ev.target.value = '';
      });

      // Initial state & refresh
      try {
        const state = await window.pywebview.api.get_state();
        setRunningState(state.running);
        // apply theme initially
        const theme = state.theme || 'system';
        document.getElementById('themeSelect').value = theme;
        applyTheme(theme);
      } catch (err) {
        console.warn('Failed to get initial state', err);
      }
      refresh();
    });
  </script>
</body>
</html>
'''

def start_gui():
    api = Api()
    window = webview.create_window('OSP - OpiSoundTab', html=html, js_api=api, width=920, height=720)
    # devtools disabled per request
    webview.start(debug=False)

if __name__ == '__main__':
    try:
        start_gui()
    finally:
        # cleanup hotkeys and save
        for hk in list(hotkey_handles.keys()):
            unregister_hotkey(hk)
        stop_input_loopback()
        save_mappings()
        save_settings()