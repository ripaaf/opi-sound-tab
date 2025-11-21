"""
Py Soundboard — improved styling, theme support, mute toggle, devtools disabled

Changes in this revision:
- Disabled webview devtools (webview.start(debug=False)).
- Added "Hearing" toggle (mute/unmute) so sounds can be suppressed while soundboard is running.
- Persisted 'theme' and 'sound_enabled' in settings.json and exposed via API.
- Theme support: system / light / dark; UI detects system theme and lets user override.
- Cleaned and modernized UI layout with Tailwind classes (more modular, less cramped).
- Status badges for Running/Stopped and Hearing On/Off shown in the header.
- UI updates immediately based on runtime state and saved settings.
- Kept export/import and start/stop behavior.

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

# Load settings (persisted output device, theme, sound_enabled)
if SETTINGS_FILE.exists():
    try:
        with open(SETTINGS_FILE, 'r', encoding='utf-8') as f:
            _settings = json.load(f)
    except Exception:
        _settings = {}
else:
    _settings = {}

current_output_device = _settings.get('output_device', None)
sound_enabled = _settings.get('sound_enabled', True)  # hearing toggle
theme_setting = _settings.get('theme', 'system')      # 'system'|'light'|'dark'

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
        obj = {'output_device': current_output_device, 'sound_enabled': sound_enabled, 'theme': theme_setting}
        with open(SETTINGS_FILE, 'w', encoding='utf-8') as f:
            json.dump(obj, f, indent=2, ensure_ascii=False)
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
    If soundboard is stopped or sound_enabled is False, playback will be suppressed.
    """
    if not soundboard_running:
        print('[play_sound] suppressed because soundboard is stopped')
        return {'ok': False, 'error': 'soundboard not started'}
    if not sound_enabled:
        print('[play_sound] suppressed because sound is muted')
        return {'ok': False, 'error': 'sound muted'}
    try:
        if path not in loaded_cache:
            seg = AudioSegment.from_file(path)
            arr, rate = seg_to_numpy(seg)
            loaded_cache[path] = {"seg": seg, "np": arr, "rate": rate}
        else:
            arr = loaded_cache[path]["np"]
            rate = loaded_cache[path]["rate"]

        def _play():
            try:
                sd.play(arr, samplerate=rate, device=current_output_device)
            except Exception as e:
                print("Playback error (sounddevice):", e)

        threading.Thread(target=_play, daemon=True).start()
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
        Returns {'ok': True, 'devices': [...], 'default_output': idx, 'selected_output': idx}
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

            print(f'[Api.list_devices] called, found {len(outs)} devices, default_output={default_out}, selected_output={current_output_device}')
            return {'ok': True, 'devices': outs, 'default_output': default_out, 'selected_output': current_output_device}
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

    def get_mappings(self):
        return mappings

    def get_state(self):
        """
        Return runtime state to the UI so it can update Start/Stop and enable/disable controls.
        """
        return {'running': soundboard_running, 'output_device': current_output_device, 'sound_enabled': sound_enabled, 'theme': theme_setting}

    def set_sound_enabled(self, enabled: bool):
        """
        Enable or disable audible playback (mute/unmute)
        """
        global sound_enabled
        try:
            sound_enabled = bool(enabled)
            save_settings()
            print(f'[Api.set_sound_enabled] set to {sound_enabled}')
            return {'ok': True, 'sound_enabled': sound_enabled}
        except Exception as e:
            return {'ok': False, 'error': str(e)}

    def set_theme(self, theme_name: str):
        """
        Set theme: 'system', 'light', 'dark'
        """
        global theme_setting
        try:
            if theme_name not in ('system', 'light', 'dark'):
                return {'ok': False, 'error': 'invalid theme'}
            theme_setting = theme_name
            save_settings()
            print(f'[Api.set_theme] set to {theme_setting}')
            return {'ok': True, 'theme': theme_setting}
        except Exception as e:
            return {'ok': False, 'error': str(e)}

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
        Play now from GUI (also respects soundboard_running and sound_enabled).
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
            payload = {'mappings': mappings, 'output_device': current_output_device, 'sound_enabled': sound_enabled, 'theme': theme_setting}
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
        global current_output_device, mappings, sound_enabled, theme_setting
        try:
            obj = json.loads(json_text)
            new_mappings = obj.get('mappings', {})
            new_output = obj.get('output_device', None)
            new_sound_enabled = obj.get('sound_enabled', True)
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

            # set output and other settings
            current_output_device = new_output
            sound_enabled = bool(new_sound_enabled)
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


# HTML UI (Tailwind + JS) with Start/Stop, hearing toggle, theme control and cleaner layout
html = r'''
<!doctype html>
<html>
<head>
  <meta charset="utf-8" />
  <title>Py Soundboard</title>
  <meta name="viewport" content="width=device-width,initial-scale=1" />
  <script src="https://cdn.tailwindcss.com"></script>
  <style>
    body { -webkit-font-smoothing:antialiased; }
    td, th { word-break:break-all; }
    pre#diagnose { max-height: 160px; overflow: auto; background: #0f172a; color: #e5e7eb; padding: 8px; border-radius: 6px; font-size: 12px; }
    .muted { opacity: 0.6; }
    /* small helper to keep UI comfortable */
    .card { @apply bg-white dark:bg-slate-800 rounded-lg shadow p-4; }
  </style>
</head>
<body class="bg-gray-50 dark:bg-slate-900 text-gray-900 dark:text-gray-100">
  <div class="max-w-5xl mx-auto p-6 space-y-6">
    <!-- Header -->
    <header class="flex items-center justify-between">
      <div>
        <h1 class="text-2xl font-semibold tracking-tight">Py Soundboard</h1>
        <p class="text-sm text-gray-500 dark:text-gray-400">Local soundboard — import audio, assign hotkeys, and play.</p>
      </div>

      <div class="flex items-center gap-3">
        <div id="statusBadge" class="px-3 py-1 rounded text-white bg-red-600 text-sm">Stopped</div>

        <div class="flex items-center gap-2">
          <button id="startBtn" class="px-3 py-1 bg-green-600 text-white rounded hover:bg-green-700 text-sm">Start</button>
          <button id="stopBtn" class="px-3 py-1 bg-gray-200 text-gray-700 rounded hover:bg-gray-300 text-sm">Stop</button>
        </div>

        <div class="flex items-center gap-2 pl-3 border-l border-gray-200 dark:border-slate-700">
          <button id="hearingBtn" class="px-3 py-1 bg-indigo-600 text-white rounded text-sm">Hearing: On</button>

          <select id="themeSelect" class="border rounded px-2 py-1 text-sm bg-white dark:bg-slate-800">
            <option value="system">Theme: System</option>
            <option value="light">Theme: Light</option>
            <option value="dark">Theme: Dark</option>
          </select>
        </div>
      </div>
    </header>

    <!-- Controls -->
    <section class="card">
      <div class="flex flex-col md:flex-row md:items-center md:gap-6">
        <div class="flex-1">
          <div class="flex items-center gap-3">
            <label class="cursor-pointer inline-flex items-center gap-2">
              <input id="fileinput" type="file" accept="audio/*" multiple class="hidden" />
              <span id="importBtn" class="px-4 py-2 bg-indigo-600 text-white rounded hover:bg-indigo-700">Import Audio</span>
            </label>

            <button id="refreshBtn" class="px-4 py-2 bg-gray-100 dark:bg-slate-700 rounded hover:bg-gray-200 text-sm">Refresh</button>
            <button id="diagnoseBtn" class="px-4 py-2 bg-yellow-300 rounded hover:bg-yellow-400 text-sm">Diagnose</button>
          </div>

          <div class="mt-4 flex items-center gap-3">
            <div class="flex-1">
              <div class="text-xs text-gray-500 dark:text-gray-400">Output Device</div>
              <select id="devices" class="w-full border rounded p-2 mt-1 bg-white dark:bg-slate-800"></select>
            </div>
            <div>
              <button id="setDeviceBtn" class="px-4 py-2 bg-indigo-600 text-white rounded hover:bg-indigo-700 text-sm">Set</button>
            </div>
          </div>

          <div id="deviceMsg" class="text-sm text-red-500 mt-2"></div>
        </div>

        <div class="w-full md:w-64 mt-4 md:mt-0">
          <div class="text-xs text-gray-500 dark:text-gray-400">Settings</div>
          <div class="mt-2 flex flex-col gap-2">
            <button id="exportBtn" class="w-full px-3 py-2 bg-green-600 text-white rounded hover:bg-green-700 text-sm">Export Settings</button>
            <label class="cursor-pointer">
              <input id="importSettingsInput" type="file" accept=".json,application/json" class="hidden" />
              <span class="w-full inline-block px-3 py-2 bg-blue-600 text-white rounded hover:bg-blue-700 text-center text-sm">Import Settings</span>
            </label>
          </div>
        </div>
      </div>
    </section>

    <!-- Imported files -->
    <section class="card">
      <h3 class="font-medium mb-3">Imported Files</h3>
      <div id="importList" class="grid grid-cols-1 md:grid-cols-2 gap-3 text-sm"></div>
    </section>

    <!-- Mappings -->
    <section class="card">
      <h3 class="font-medium mb-3">Mappings</h3>
      <div class="overflow-x-auto">
        <table id="maptable" class="min-w-full text-sm">
          <thead class="text-left text-gray-500">
            <tr>
              <th class="p-2">Hotkey</th>
              <th class="p-2">Name</th>
              <th class="p-2">Path</th>
              <th class="p-2">Actions</th>
            </tr>
          </thead>
          <tbody id="mapBody" class="divide-y"></tbody>
        </table>
      </div>
    </section>

    <!-- Hidden diagnostic area (toggleable) -->
    <section id="diagnose-container" class="card hidden">
      <div class="text-xs text-gray-500 mb-1">Raw device response (for debugging):</div>
      <pre id="diagnose"></pre>
    </section>

    <footer class="text-xs text-gray-500 dark:text-gray-400">Files saved to: <code class="bg-gray-100 dark:bg-slate-800 px-2 rounded" id="appDirPath"></code></footer>
  </div>

  <script>
    // helpers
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

    // Theme handling
    function applyTheme(theme) {
      const htmlEl = document.documentElement;
      if (theme === 'system') {
        // follow prefers-color-scheme
        htmlEl.classList.remove('dark');
        if (window.matchMedia && window.matchMedia('(prefers-color-scheme: dark)').matches) {
          htmlEl.classList.add('dark');
        }
      } else if (theme === 'dark') {
        htmlEl.classList.add('dark');
      } else {
        htmlEl.classList.remove('dark');
      }
      // update select
      const sel = document.getElementById('themeSelect');
      if (sel) sel.value = theme;
    }

    // UI state variables
    let running = false;
    let hearing = true;

    // update header badges and buttons
    function setRunningState(isRunning) {
      running = !!isRunning;
      document.getElementById('startBtn').disabled = running;
      document.getElementById('stopBtn').disabled = !running;
      const badge = document.getElementById('statusBadge');
      if (running) {
        badge.textContent = 'Running';
        badge.classList.remove('bg-red-600');
        badge.classList.add('bg-green-600');
      } else {
        badge.textContent = 'Stopped';
        badge.classList.remove('bg-green-600');
        badge.classList.add('bg-red-600');
      }
      // toggle play buttons
      document.querySelectorAll('#mapBody button').forEach(b => {
        if (b.dataset.action === 'play') {
          b.disabled = !running;
          b.classList.toggle('muted', !running);
        }
      });
      document.querySelectorAll('#importList button').forEach(b => {
        if (b.dataset.action === 'play') {
          b.disabled = !running;
          b.classList.toggle('muted', !running);
        }
      });
    }

    function setHearingState(isOn) {
      hearing = !!isOn;
      const btn = document.getElementById('hearingBtn');
      btn.textContent = hearing ? 'Hearing: On' : 'Hearing: Off';
      btn.classList.toggle('bg-indigo-600', hearing);
      btn.classList.toggle('bg-gray-500', !hearing);
      btn.classList.toggle('hover:bg-indigo-700', hearing);
      // visually indicate disabled plays if hearing off (but still only matters when running)
      document.querySelectorAll('#mapBody button').forEach(b => {
        if (b.dataset.action === 'play') {
          b.classList.toggle('opacity-60', !hearing);
        }
      });
      document.querySelectorAll('#importList button').forEach(b => {
        if (b.dataset.action === 'play') {
          b.classList.toggle('opacity-60', !hearing);
        }
      });
    }

    // Populate devices dropdown
    async function populateDevices() {
      const sel = document.getElementById('devices');
      const msg = document.getElementById('deviceMsg');
      const diag = document.getElementById('diagnose');
      sel.disabled = true;
      msg.textContent = 'Scanning devices...';
      diag.textContent = '';

      let out;
      try {
        out = await window.pywebview.api.list_devices();
      } catch (err) {
        msg.textContent = 'API call failed: ' + err;
        console.error('list_devices call failed', err);
        sel.disabled = false;
        return;
      }

      try { diag.textContent = JSON.stringify(out, null, 2); } catch (e) { diag.textContent = String(out); }

      let devices = [];
      let selectedOutput = null;

      if (Array.isArray(out)) {
        devices = out;
      } else if (out && out.ok === true && Array.isArray(out.devices)) {
        devices = out.devices;
        selectedOutput = out.selected_output ?? null;
      } else if (out && Array.isArray(out.devices)) {
        devices = out.devices;
        selectedOutput = out.selected_output ?? null;
      } else {
        msg.textContent = 'Failed to list devices: ' + (out && out.error ? out.error : 'no devices returned');
        console.warn('list_devices returned unexpected:', out);
        sel.disabled = false;
        return;
      }

      const outs = devices.filter(d => d.max_output_channels && d.max_output_channels > 0);

      sel.innerHTML = '';
      msg.textContent = '';

      if (outs.length === 0) {
        const opt = document.createElement('option');
        opt.textContent = 'No output devices found';
        opt.disabled = true;
        opt.selected = true;
        sel.appendChild(opt);
        sel.disabled = true;
        return;
      }

      outs.forEach(d => {
        const o = document.createElement('option');
        o.value = d.index;
        o.textContent = `${d.name} (outputs: ${d.max_output_channels})`;
        sel.appendChild(o);
      });

      if (selectedOutput !== null && selectedOutput !== undefined) {
        const opt = Array.from(sel.options).find(o => String(o.value) === String(selectedOutput));
        if (opt) sel.value = opt.value;
      } else {
        sel.selectedIndex = 0;
      }

      sel.disabled = false;
      msg.textContent = 'Devices loaded';
    }

    // Refresh mappings + devices
    async function refresh() {
      await populateDevices();
      try {
        const maps = await window.pywebview.api.get_mappings();
        const tbody = document.getElementById('mapBody');
        tbody.innerHTML = '';
        for (const hk in maps) {
          const info = maps[hk];
          const tr = document.createElement('tr');
          tr.className = 'hover:bg-gray-50 dark:hover:bg-slate-700';
          const tdHot = document.createElement('td'); tdHot.className = 'p-2 font-medium'; tdHot.textContent = hk;
          const tdName = document.createElement('td'); tdName.className = 'p-2'; tdName.textContent = info.name;
          const tdPath = document.createElement('td'); tdPath.className = 'p-2 text-xs text-gray-600 dark:text-gray-300'; tdPath.textContent = info.path;
          const tdAct = document.createElement('td'); tdAct.className = 'p-2';
          const playBtn = document.createElement('button'); playBtn.className = 'px-2 py-1 mr-2 bg-green-500 text-white rounded text-sm'; playBtn.textContent = 'Play';
          playBtn.dataset.action = 'play';
          playBtn.onclick = async () => {
            const res = await window.pywebview.api.play_now(info.path);
            if (!res.ok) console.warn('Play failed', res);
          };
          const remBtn = document.createElement('button'); remBtn.className = 'px-2 py-1 bg-red-500 text-white rounded text-sm'; remBtn.textContent = 'Remove';
          remBtn.onclick = async () => { if (confirm('Remove ' + hk + '?')) { await window.pywebview.api.remove_mapping(hk); refresh(); } };
          tdAct.appendChild(playBtn); tdAct.appendChild(remBtn);

          tr.appendChild(tdHot); tr.appendChild(tdName); tr.appendChild(tdPath); tr.appendChild(tdAct);
          tbody.appendChild(tr);
        }
      } catch (err) {
        console.error('Failed to load mappings', err);
      }

      // get runtime state
      try {
        const state = await window.pywebview.api.get_state();
        setRunningState(state.running);
        setHearingState(state.sound_enabled);
        applyTheme(state.theme || 'system');
      } catch (err) {
        console.warn('Failed to get state:', err);
      }
    }

    // Imported-files UI
    const importedFiles = [];
    function addImportedFileUI(path, name) {
      importedFiles.push({ path, name });
      renderImportedList();
    }
    function renderImportedList() {
      const node = document.getElementById('importList');
      node.innerHTML = '';
      importedFiles.forEach((f, idx) => {
        const row = document.createElement('div');
        row.className = 'flex items-center justify-between p-3 border rounded';
        const left = document.createElement('div');
        left.innerHTML = `<div class="font-medium">${f.name}</div><div class="text-xs text-gray-500 dark:text-gray-400">${f.path}</div>`;
        const right = document.createElement('div');
        right.className = 'flex gap-2';
        const play = document.createElement('button');
        play.className = 'px-3 py-1 bg-green-500 text-white rounded text-sm';
        play.textContent = 'Play';
        play.dataset.action = 'play';
        play.onclick = async () => {
          const res = await window.pywebview.api.play_now(f.path);
          if (!res.ok) console.warn('Play failed', res);
        };
        const assign = document.createElement('button');
        assign.className = 'px-3 py-1 bg-indigo-600 text-white rounded text-sm';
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
        right.appendChild(play);
        right.appendChild(assign);
        row.appendChild(left);
        row.appendChild(right);
        node.appendChild(row);
      });
      setRunningState(running);
      setHearingState(hearing);
    }

    // Wire UI
    document.addEventListener('DOMContentLoaded', async () => {
      try {
        await waitForApi(8000);
      } catch (err) {
        console.error('pywebview.api not available:', err);
        document.getElementById('deviceMsg').textContent = 'Internal error: api not available';
        return;
      }

      // show app dir path
      try {
        document.getElementById('appDirPath').textContent = `${'%s'}`.replace('%s', '%s'); // placeholder will be set below by Python after window created if needed
      } catch(e){}

      document.getElementById('refreshBtn').addEventListener('click', refresh);
      document.getElementById('diagnoseBtn').addEventListener('click', () => {
        document.getElementById('diagnose-container').classList.toggle('hidden');
        populateDevices();
      });

      document.getElementById('setDeviceBtn').addEventListener('click', async () => {
        const sel = document.getElementById('devices');
        const idx = sel.value;
        const res = await window.pywebview.api.set_output_device(idx);
        if (!res.ok) alert('Failed to set device: ' + (res.error || 'unknown'));
        else alert('Output device set. Playback will use this device.');
      });

      document.getElementById('startBtn').addEventListener('click', async () => {
        const res = await window.pywebview.api.start();
        if (!res.ok) { alert('Failed to start: ' + (res.error || 'unknown')); return; }
        setRunningState(true);
        refresh();
      });
      document.getElementById('stopBtn').addEventListener('click', async () => {
        const res = await window.pywebview.api.stop();
        if (!res.ok) { alert('Failed to stop: ' + (res.error || 'unknown')); return; }
        setRunningState(false);
        refresh();
      });

      // hearing toggle
      document.getElementById('hearingBtn').addEventListener('click', async () => {
        const newState = !hearing;
        const res = await window.pywebview.api.set_sound_enabled(newState);
        if (res && res.ok) {
          setHearingState(res.sound_enabled);
        } else {
          alert('Failed to change hearing state');
        }
      });

      // theme select
      document.getElementById('themeSelect').addEventListener('change', async (ev) => {
        const val = ev.target.value;
        const res = await window.pywebview.api.set_theme(val);
        if (res && res.ok) {
          applyTheme(res.theme || val);
        } else {
          alert('Failed to set theme');
        }
      });

      // export settings -> write file on python and reveal
      document.getElementById('exportBtn').addEventListener('click', async () => {
        try {
          const res = await window.pywebview.api.export_settings_file();
          if (!res.ok) { alert('Export failed: ' + (res.error || 'unknown')); return; }
          alert('Settings exported to: ' + res.path + '\nFolder should be opened automatically.');
        } catch (err) { alert('Export error: ' + err); }
      });

      // import settings file (.json)
      document.getElementById('importSettingsInput').addEventListener('change', async (ev) => {
        const f = ev.target.files && ev.target.files[0];
        if (!f) return;
        try {
          const text = await f.text();
          const res = await window.pywebview.api.import_settings(text);
          if (!res.ok) { alert('Import failed: ' + (res.error || 'unknown')); console.error(res); return; }
          alert('Settings imported. Files missing will be marked. Refreshing UI.');
          refresh();
        } catch (err) { alert('Import failed: ' + err); }
        ev.target.value = '';
      });

      // file import
      document.getElementById('fileinput').addEventListener('change', async (ev) => {
        const files = ev.target.files;
        if (!files || files.length === 0) return;
        for (const f of files) {
          try {
            const reader = new FileReader();
            reader.onload = async (e) => {
              const dataUrl = e.target.result;
              const saved = await window.pywebview.api.save_imported_file(dataUrl, f.name);
              if (saved && saved.ok) {
                addImportedFileUI(saved.path, f.name);
              } else {
                alert('Failed to save file: ' + (saved && saved.error ? saved.error : 'unknown'));
              }
            };
            reader.onerror = (err) => { alert('File read error: ' + err); };
            reader.readAsDataURL(f);
          } catch (err) { alert('Import error: ' + err); }
        }
        ev.target.value = '';
      });

      // initial state
      try {
        const state = await window.pywebview.api.get_state();
        setRunningState(state.running);
        setHearingState(state.sound_enabled);
        applyTheme(state.theme || 'system');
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
    window = webview.create_window('Py Soundboard', html=html, js_api=api, width=980, height=760)
    # devtools disabled for production-like usage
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