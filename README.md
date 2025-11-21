# OSP — OpiSoundTab

OSP (OpiSoundTab) adalah soundboard lokal sederhana berbasis Python dengan antarmuka GUI (pywebview). Anda dapat mengimpor file audio, menetapkan hotkey, memutar suara ke perangkat output tertentu, dan (baru) melakukan loopback mikrofon ke output (hear-myself). Pengaturan disimpan secara otomatis di folder pengguna.

Fitur utama
- Impor file audio dan tetapkan hotkey untuk memutarnya.
- Pilihan perangkat output (pilih device sounddevice).
- "Hear Myself" / monitor: arahkan output juga ke device monitor terpisah.
- Input (mikrofon) loopback: route mic → output (dan/atau monitor) dengan latensi rendah.
- Start / Stop soundboard (daftar hotkey didaftarkan saat dijalankan).
- Tema UI: system | light | dark.
- Pengaturan (device, monitor, input, theme) disimpan di `~/.py_soundboard/settings.json`.
- Ekspor / impor pengaturan (.json).
- Antarmuka HTML (Tailwind) embedded via pywebview.

Persyaratan sistem
- Python 3.8+ (direkomendasikan 3.9+)
- ffmpeg atau avlib yang diinstall sistem (dibutuhkan oleh pydub untuk decode/convert audio)
- Perangkat audio yang mendukung host API yang dipakai (duplex across different host APIs may fail)

Dependency Python (pip)
- sounddevice
- pydub
- pywebview
- keyboard
- numpy

Contoh pemasangan di lingkungan virtual:
1. Buat virtualenv (opsional)
   python -m venv venv
   source venv/bin/activate  # Linux/macOS
   venv\Scripts\activate     # Windows

2. Pasang dependensi:
   pip install sounddevice pydub pywebview keyboard numpy

3. Install ffmpeg
   - Linux: apt install ffmpeg (atau melalui package manager distro)
   - macOS: brew install ffmpeg
   - Windows: download ffmpeg dan pastikan `ffmpeg.exe` dapat diakses via PATH

Lokasi file & konfigurasi
- Aplikasi menulis data di direktori:
  ~/.py_soundboard/
  - mappings.json  — peta hotkey -> file audio
  - settings.json  — pengaturan device, monitor, input, theme
  - py_soundboard_settings.json — file hasil ekspor (jika diekspor)

Contoh struktur settings.json (otomatis dibuat oleh aplikasi):
{
  "output_device": 3,         // indeks device output atau null
  "monitor_device": 5,        // indeks device monitor atau null
  "monitor_enabled": true,
  "theme": "system",          // "system" | "light" | "dark"
  "input_device": 2,          // indeks input device (microphone) atau null
  "input_enabled": true
}

Contoh mappings.json:
{
  "ctrl+alt+1": { "path": "/home/user/.py_soundboard/sound1.mp3", "name": "sound1.mp3" },
  "ctrl+alt+2": { "path": "/home/user/.py_soundboard/sfx.wav", "name": "sfx.wav" }
}

Menjalankan aplikasi
- Jalankan script Python utama:
  python your_script.py
  (Gantilah dengan nama file yang Anda miliki, mis. `python osp_soundboard.py`)

Catatan antarmuka
- Tombol Start akan mendaftarkan hotkey yang ada di mappings.json (file yang tidak ada akan ditandai " (missing)").
- Ketika soundboard berhenti, pemutaran yang dipicu via hotkey akan dinonaktifkan.
- UI memungkinkan memilih device output, device monitor, device input (mikrofon), serta mengaktifkan/menonaktifkan monitor dan loopback mic.
- Import file audio lewat tombol "Import" → file akan disalin ke folder aplikasi dan muncul di daftar impor (belum dimapping). Anda dapat langsung assign hotkey.

Perilaku input (mic loopback)
- Jika `input_enabled` true dan `input_device` diset, aplikasi akan membuka InputStream untuk membaca audio mikrofon, lalu menulis ke OutputStream untuk device output dan (opsional) ke monitor device.
- Jika output dan monitor adalah device yang sama, hanya satu OutputStream dibuat (diisi sekali).
- Samplerate: aplikasi memilih sample rate default dari device input bila ada; jika sample rate atau jumlah channel tidak cocok antar perangkat, aplikasi mencoba menyesuaikan channel (mono → stereo duplikasi), tapi duplexing across host APIs atau perangkat yang memerlukan sample rate/channel matching dapat gagal dan menghasilkan error/glitches.
- Bila terjadi error opening stream, pesan akan dicetak ke console. Saran: pilih device yang berada pada host API yang sama, atau gunakan tool sistem-level (PulseAudio loopback, BlackHole di macOS, dll.)

Troubleshooting umum
- Tidak ada device yang muncul:
  - Pastikan driver audio terpasang dan device dikenali oleh OS.
  - Cek `sounddevice` via Python: jalankan `python -c "import sounddevice as sd; print(sd.query_devices())"`
- Pydub tidak bisa membaca file:
  - Pastikan ffmpeg tersedia di PATH.
- Hotkey tidak bekerja:
  - Pada beberapa OS, library `keyboard` membutuhkan akses admin/root atau menjalankan aplikasi dengan hak istimewa.
  - Di macOS, perlu izin Accessibility/Keyboard di System Preferences.
- Glitches dengan mic loopback:
  - Perangkat input/output dihost oleh API yang berbeda (ASIO vs WASAPI vs ALSA) seringkali tidak bisa duplex-kan tanpa sinkronisasi sample rate.
  - Coba pilih device yang menggunakan host API sama, atau gunakan system loopback tools.
- Devtools webview:
  - Devtools sengaja dinonaktifkan (webview.start(debug=False)).

Keamanan & izin
- Aplikasi mendaftarkan global hotkey menggunakan modul `keyboard`. Pastikan Anda memahami implikasi menjalankan proses yang memonitor keyboard global.
- Pada beberapa platform, module `keyboard` memerlukan izin sistem (Accessibility di macOS, atau dijalankan sebagai administrator di Windows).

Ekspor / impor pengaturan
- Dari UI Anda dapat mengekspor pengaturan ke `py_soundboard_settings.json` di folder aplikasi (`~/.py_soundboard/`).
- Import memungkinkan mengganti mappings dan pilihan device; file yang dirujuk tapi tidak ada akan ditandai sebagai (missing) dalam daftar.

Pengembangan & debugging
- Logs dan error ditampilkan ke console (terminal) tempat script dijalankan.
- Tombol "Diagnose" di UI menampilkan respons raw dari API device untuk membantu debugging.

Lisensi
- (Tambahkan lisensi sesuai kebutuhan Anda — contoh: MIT)

Catatan penutup
- Ini adalah alat sederhana untuk penggunaan lokal. Untuk kasus duplexing/performance yang lebih sensitif, pertimbangkan solusi audio tingkat sistem (PulseAudio/PA loopback, JACK, BlackHole) atau perangkat dengan kemampuan loopback hardware.

Jika Anda mau, saya bisa menambahkan:
- Contoh file sample `mappings.json` dan beberapa file audio dummy.
- Petunjuk konfigurasi khusus untuk Windows / macOS / Linux (contoh langkah mengizinkan keyboard hooks).
- Menyediakan file .desktop / shortcut untuk menjalankan aplikasi lebih gampang.
