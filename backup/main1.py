"""
Py Soundboard — updated: monitor (hearing) toggle, theme support, cleaner Tailwind UI, devtools disabled

Changes made (only additions/modifications stated by you):
- Disabled webview devtools (debug=False).
- Added "hearing" feature (monitor): a Monitor Device select + Enable Monitor toggle button.
  When enabled, playback will be sent both to the configured soundboard output and to the monitor device
  so you (locally) can hear only the soundboard sounds.
  The monitor device and monitor enabled flag are persisted in settings.json.
- Added theme support (Light / Dark / System). Detects system theme on "System" and applies it dynamically.
  Theme selection is persisted in settings.json and applied live.
- Improved layout/styling with Tailwind; cleaner, modular sections; status badge updated.
- Kept all your original logic and behavior; only added the above features and small UI/UX improvements.

Note:
- I kept the existing API surface and storage layout; added a couple of fields to SETTINGS_FILE:
  { "output_device": ..., "monitor_device": ..., "monitor_enabled": bool, "theme": "system|light|dark" }
- The "monitor" works by issuing a second sd.play call to the monitor device concurrently. Depending on your
  audio drivers/backends this should be acceptable for short sounds. If you see glitches, we can instead open
  OutputStreams and write to both devices more carefully.
- The devtools are disabled (webview.start(debug=False)). If you need debugging later, set debug=True.

Run:
    pip install pywebview sounddevice soundfile pydub numpy keyboard
    python py_soundboard_app.py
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

# Whether soundboard is started (hotkeys registered, playback allowed)
soundboard_running = False

# Cache for audio data
loaded_cache = {}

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
                'theme': theme_setting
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

def play_sound(path):
    """
    Play a sound immediately (from GUI or hotkey). Respects current_output_device.
    If soundboard is stopped, playback will be suppressed (defensive).
    If monitor_enabled and monitor_device is set, playback will also be sent to monitor_device.
    """
    if not soundboard_running:
        print('[play_sound] suppressed because soundboard is stopped')
        return {'ok': False, 'error': 'soundboard not started'}
    try:
        if path not in loaded_cache:
            seg = AudioSegment.from_file(path)
            arr, rate = seg_to_numpy(seg)
            loaded_cache[path] = {"seg": seg, "np": arr, "rate": rate}
        else:
            arr = loaded_cache[path]["np"]
            rate = loaded_cache[path]["rate"]

        def _play_on_device(device):
            try:
                sd.play(arr, samplerate=rate, device=device)
            except Exception as e:
                print(f"Playback error (sounddevice) on device {device}:", e)

        # Play on primary output if available
        if current_output_device is not None:
            threading.Thread(target=_play_on_device, args=(current_output_device,), daemon=True).start()
        else:
            # If no selected device, play on default
            threading.Thread(target=_play_on_device, args=(None,), daemon=True).start()

        # If monitor is enabled and set, play on monitor device as well
        if monitor_enabled and monitor_device is not None:
            try:
                threading.Thread(target=_play_on_device, args=(monitor_device,), daemon=True).start()
            except Exception as e:
                print('Monitor playback spawn error:', e)

        return {'ok': True}
    except Exception as e:
        print('Playback error:', e)
        return {'ok': False, 'error': str(e)}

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

def start_soundboard():
    """
    Register hotkeys for all mappings where file exists.
    """
    global soundboard_running
    if soundboard_running:
        return {'ok': True, 'msg': 'already running'}
    soundboard_running = True
    registered = 0
    for hk, info in mappings.items():
        path = info.get('path')
        if path and Path(path).exists():
            if register_hotkey(hk, path):
                registered += 1
            else:
                print(f'[start_soundboard] failed to register {hk}')
        else:
            # mark missing if not already
            if path and ' (missing)' not in mappings[hk].get('name', ''):
                mappings[hk]['name'] = mappings[hk].get('name', Path(path).name if path else '') + ' (missing)'
    print(f'[start_soundboard] started, registered {registered} hotkeys')
    return {'ok': True, 'registered': registered}

def stop_soundboard():
    """
    Unregister all hotkeys and stop playback ability.
    """
    global soundboard_running
    clear_all_hotkeys()
    soundboard_running = False
    print('[stop_soundboard] stopped, hotkeys unregistered')
    return {'ok': True}

# Mark missing files for mappings on startup
for hk, info in list(mappings.items()):
    p = info.get('path')
    if not p or not Path(p).exists():
        mappings[hk]['name'] = mappings[hk].get('name', Path(p).name if p else '') + ' (missing)'

# API exposed to JS
class Api:
    def list_devices(self):
        """
        Returns {'ok': True, 'devices': [...], 'default_output': idx, 'selected_output': idx,
                 'monitor_device': idx, 'monitor_enabled': bool, 'theme': str}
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
                    'hostapi': hostapi_name
                })

            print(f'[Api.list_devices] called, found {len(outs)} devices, default_output={default_out}, selected_output={current_output_device}, monitor={monitor_device}/{monitor_enabled}, theme={theme_setting}')
            return {'ok': True, 'devices': outs, 'default_output': default_out, 'selected_output': current_output_device,
                    'monitor_device': monitor_device, 'monitor_enabled': bool(monitor_enabled), 'theme': theme_setting}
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
            print(f'[Api.set_output_device] set to {current_output_device}')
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
            print(f'[Api.set_monitor_device] set to {monitor_device}')
            return {'ok': True}
        except Exception as e:
            return {'ok': False, 'error': str(e)}

    def set_monitor_enabled(self, enabled):
        global monitor_enabled
        try:
            monitor_enabled = bool(enabled)
            save_settings()
            print(f'[Api.set_monitor_enabled] set to {monitor_enabled}')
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

    def get_mappings(self):
        return mappings

    def get_state(self):
        """
        Return runtime state to the UI so it can update Start/Stop and enable/disable controls.
        """
        return {
            'running': soundboard_running,
            'output_device': current_output_device,
            'monitor_device': monitor_device,
            'monitor_enabled': bool(monitor_enabled),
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
        """
        mappings[hotkey] = {'path': path, 'name': name or Path(path).name}
        save_mappings()
        if soundboard_running and Path(path).exists():
            register_hotkey(hotkey, path)
        return {'ok': True}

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
        Import settings JSON (string). Replace mappings and selected output.
        Will register hotkeys only for files that exist locally; missing files are marked.
        """
        global current_output_device, mappings, monitor_device, monitor_enabled, theme_setting
        try:
            obj = json.loads(json_text)
            new_mappings = obj.get('mappings', {})
            new_output = obj.get('output_device', None)
            new_monitor = obj.get('monitor_device', None)
            new_monitor_enabled = obj.get('monitor_enabled', False)
            new_theme = obj.get('theme', 'system')

            # Clear existing hotkeys
            clear_all_hotkeys()

            # Replace mappings
            mappings = {}
            for hk, info in new_mappings.items():
                path = info.get('path')
                name = info.get('name') or (Path(path).name if path else '')
                mappings[hk] = {'path': path, 'name': name}
                if path and Path(path).exists():
                    if soundboard_running:
                        try:
                            register_hotkey(hk, path)
                        except Exception:
                            pass
                else:
                    mappings[hk]['name'] = mappings[hk]['name'] + ' (missing)'

            # set output/monitor/theme
            current_output_device = new_output
            monitor_device = new_monitor
            monitor_enabled = bool(new_monitor_enabled)
            theme_setting = new_theme
            save_mappings()
            save_settings()
            print('[Api.import_settings] imported settings, registered hotkeys where files exist.')
            return {'ok': True}
        except Exception as e:
            import traceback
            tb = traceback.format_exc()
            print('[Api.import_settings] ERROR:', tb)
            return {'ok': False, 'error': str(e), 'trace': tb}


# HTML UI (Tailwind + JS) with Monitor toggle + theme selector + improved layout
html = r'''
<!doctype html>
<html>
<head>
  <meta charset="utf-8" />
  <title>Py Soundboard</title>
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
        <h1 class="text-2xl font-semibold">Py Soundboard</h1>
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

    <!-- Output & Monitor -->
    <div class="card grid grid-cols-1 md:grid-cols-3 gap-4 items-center">
      <div class="md:col-span-2">
        <h3 class="font-medium mb-2">Output Device</h3>
        <div class="nowrap-row">
          <select id="devices" class="w-full border rounded p-2"></select>
          <button id="setDeviceBtn" class="px-3 py-2 bg-indigo-600 text-white rounded hover:bg-indigo-700 icon-btn" title="Set output">
            <svg viewBox="0 0 24 24"><path d="M3 12h2v7h14v-7h2v9H3z"/><path d="M12 3l4 4h-3v4h-2V7H8z"/></svg>
            <span class="hidden sm:inline ml-1">Set</span>
          </button>
        </div>
      </div>

      <div class="md:col-span-1">
        <!-- empty column preserved for grid alignment on larger screens -->
      </div>

      <div class="md:col-span-2">
        <h3 class="font-medium mb-2">Monitor (hearing)</h3>
        <select id="monitorDevices" class="w-full border rounded p-2 mb-2"></select>
        <div class="flex items-center gap-2">
          <label class="flex items-center gap-2">
            <input type="checkbox" id="monitorToggle" />
            <span class="text-sm text-gray-600">Enable Monitor (hear only soundboard)</span>
          </label>
          <div id="monitorMsg" class="text-xs text-gray-500 ml-auto"></div>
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

    async function populateDevices(showDebug=false) {
      const sel = document.getElementById('devices');
      const monitorSel = document.getElementById('monitorDevices');
      const msg = document.getElementById('deviceMsg');
      const diag = document.getElementById('diagnose');
      sel.disabled = true;
      monitorSel.disabled = true;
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
      let theme = 'system';

      if (Array.isArray(out)) {
        devices = out;
      } else if (out && out.ok === true && Array.isArray(out.devices)) {
        devices = out.devices;
        selectedOutput = out.selected_output ?? null;
        selectedMonitor = out.monitor_device ?? null;
        monitorEnabled = !!out.monitor_enabled;
        theme = out.theme || 'system';
      } else if (out && Array.isArray(out.devices)) {
        devices = out.devices;
        selectedOutput = out.selected_output ?? null;
        selectedMonitor = out.monitor_device ?? null;
        monitorEnabled = !!out.monitor_enabled;
        theme = out.theme || 'system';
      } else {
        msg.textContent = 'Failed to list devices: ' + (out && out.error ? out.error : 'no devices returned');
        console.warn('list_devices returned unexpected:', out);
        sel.disabled = false;
        monitorSel.disabled = false;
        return;
      }

      const outs = devices.filter(d => d.max_output_channels && d.max_output_channels > 0);

      sel.innerHTML = '';
      monitorSel.innerHTML = '';
      msg.textContent = '';

      if (outs.length === 0) {
        const opt = document.createElement('option');
        opt.textContent = 'No output devices found';
        opt.disabled = true;
        opt.selected = true;
        sel.appendChild(opt);
        monitorSel.appendChild(opt.cloneNode(true));
        sel.disabled = true;
        monitorSel.disabled = true;
        return;
      }

      outs.forEach(d => {
        const o = document.createElement('option');
        o.value = d.index;
        o.textContent = `${d.name} (outputs: ${d.max_output_channels})`;
        sel.appendChild(o);
        const m = o.cloneNode(true);
        monitorSel.appendChild(m);
      });

      // Restore selected output & monitor
      if (selectedOutput !== null && selectedOutput !== undefined) {
        const opt = Array.from(sel.options).find(o => String(o.value) === String(selectedOutput));
        if (opt) sel.value = opt.value;
      } else {
        sel.selectedIndex = 0;
      }
      if (selectedMonitor !== null && selectedMonitor !== undefined) {
        const optm = Array.from(monitorSel.options).find(o => String(o.value) === String(selectedMonitor));
        if (optm) monitorSel.value = optm.value;
      } else {
        monitorSel.selectedIndex = 0;
      }
      document.getElementById('monitorToggle').checked = !!monitorEnabled;
      document.getElementById('monitorMsg').textContent = monitorEnabled ? 'Monitor enabled' : '';

      // apply theme selection from API
      document.getElementById('themeSelect').value = theme || 'system';
      applyTheme(theme || 'system');

      sel.disabled = false;
      monitorSel.disabled = false;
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
        if (!res.ok) alert('Failed to change monitor: ' + (res.error || 'unknown'));
        else {
          document.getElementById('monitorMsg').textContent = enabled ? 'Monitor enabled' : '';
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
    window = webview.create_window('Py Soundboard', html=html, js_api=api, width=920, height=720)
    # devtools disabled per request
    webview.start(debug=False)

if __name__ == '__main__':
    try:
        start_gui()
    finally:
        # cleanup hotkeys and save
        for hk in list(hotkey_handles.keys()):
            unregister_hotkey(hk)
        save_mappings()
        save_settings()