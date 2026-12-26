# OSP 2 (OpiSoundTab)

**OSP 2 is a free, open source soundboard, voice studio and mixer for Windows 10 and 11.** Play sounds with hotkeys in calls, streams and games, clean up your microphone (noise, echo, other voices), change your voice, route sound between programs with drag-and-drop cables, and record all of it. Everything runs on your own computer. The app is in English, this guide is in Indonesian.

[Download](https://github.com/ripaaf/opi-sound-tab/releases/latest) · [Code signing policy](#code-signing-policy) · [Privacy policy](#privacy-policy) · [Licences](THIRD_PARTY.md)

![Pads: a page of sound pads with hotkeys, the display on top and the mixer on the right](docs/pads.webp)

| Voice | Cables |
| --- | --- |
| ![Voice: ready-made microphone sounds, only my voice, and the voice changer](docs/voice.webp) | ![Cables: microphone, game, music and pads plugged into headphones, stream and recording](docs/cables.webp) |
| Cleans up your microphone and changes your voice | Drag cables to choose who hears what |

**Eight looks:** MiniDisc, Liminal, Y2K Candy, Carnival, Midnight, Deep Ocean, Event Horizon and Velvet Noir.

![The eight looks side by side](docs/looks.webp)

---

Soundboard, voice studio, dan mixer untuk Windows 10/11.

## Pasang

| File | Untuk |
| --- | --- |
| [OSP2-Setup.exe](https://github.com/ripaaf/opi-sound-tab/releases/latest) | Pasang sekali klik. Tidak perlu admin. Ada shortcut dan uninstaller. |
| [OSP2-Portable.exe](https://github.com/ripaaf/opi-sound-tab/releases/latest) | Satu file, langsung jalan tanpa dipasang. |

File ini belum ditandatangani, jadi di komputer lain Windows bisa menampilkan "Windows protected your PC". Pilih **More info**, lalu **Run anyway**.

Saat pertama dibuka, OSP mengatur headphone, mic, dan kabel virtual langkah demi langkah. Suara dan hotkey dari versi 1 (`~/.py_soundboard`) disalin otomatis, dan folder lamanya tidak diubah.

## Supaya orang lain bisa dengar

1. Di OSP: **Cables > Add a virtual cable > Open setup**. Izinkan di pertanyaan Windows, pilih **Install Driver** di jendela VB-Audio, lalu tutup jendelanya. Installer OSP juga menawarkan ini.
2. OSP menamai kabelnya `OSP Virtual Cable` dan mencolokkannya ke **B Stream**. Kalau Windows minta restart, OSP melanjutkannya sendiri setelah itu.
3. Di Discord, OBS, atau game: pilih `OSP Virtual Cable Output` sebagai microphone.

Kabelnya adalah [VB-CABLE](https://www.vb-cable.com) buatan VB-Audio. OSP mengunduhnya langsung dari situs VB-Audio saat kamu minta (1,3 MB), jadi tidak ada di dalam OSP. VB-CABLE itu donationware: gratis dipakai, dan kalau kamu suka, dukung pembuatnya di situsnya. Sudah punya VB-CABLE? Pilih `CABLE Input` di **B Stream**, lalu `CABLE Output` di Discord.

## Cables: atur jalur suara

- **Sambung**: tarik dari soket bulat ke tujuan, atau klik satu soket lalu soket lain. Semua yang masuk ke tujuan yang sama digabung jadi satu suara.
- **Volume kabel**: arahkan mouse ke kabel, lalu tarik label persen naik atau turun. Klik dua kali untuk 100 %. Tombol x mencabut kabel.
- **Kabel banyak dan ruwet?** Tarik badan kabel ke mana saja, bentuknya tersimpan. Arahkan mouse ke kabel atau kotak sumber untuk melihat sambungannya saja, klik kabel supaya tetap menyala. Klik dua kali meluruskan satu kabel, **Tidy cables** merapikan semuanya.
- Kabel yang dicolok ke soket yang sama punya lubang sendiri-sendiri.
- **Cabut**: tarik ujung kabel keluar dari soketnya, lalu lepas di tempat kosong. **Undo** memasangnya lagi.
- **Pindah colokan**: tarik ujung kabel ke soket lain. Volumenya ikut pindah.
- **Add a source**: ambil suara dari satu program (Chrome, game, Spotify), semua suara PC, atau mic kedua. Program langsung ditangkap dari Windows tanpa kabel virtual, dan tersambung lagi sendiri setelah dibuka ulang. Maksimal 8. Program telepon seperti Discord hanya dicolok ke **Recording**, supaya lawan bicara tidak mendengar suaranya sendiri. Butuh Windows 10 versi 2004 atau lebih baru.
- **Merge everything into Stream**: semua sumber jadi satu mic yang didengar orang lain.
- **Add an output**: tambah tempat keluar suara di kanan (speaker lain atau kabel virtual), sampai 6 output.
- **Use as source**: hasil campuran satu output muncul lagi di kiri, jadi bisa diteruskan ke output lain. Tidak perlu kabel virtual. OSP menolak kabel yang membuat suara berputar dan melengking.
- **Recording**: soket di kanan yang tidak terdengar siapa pun, hanya direkam. Apa yang dicolok ke sini masuk ke rekaman.
- **Rename a cable**: mengganti nama kabel virtual yang sudah terpasang, supaya gampang dikenali di Discord. Hanya namanya yang berubah. **Back to ...** mengembalikan nama lama.
- **Add a virtual cable**: mengunduh dan memasang VB-CABLE. Windows hanya bisa punya satu VB-CABLE, kabel tambahan ada di situs VB-Audio. Untuk mencopotnya, jalankan `VBCABLE_Setup_x64.exe` sebagai administrator di `~/.osp2/vb-cable/setup`, lalu pilih **Remove Driver**.
- **Test cable**: mengirim nada pelan dan mengukur volume, noise, klik, dan delay. Orang yang sedang mendengar kabel itu juga mendengar nadanya sekitar 2 detik.

Jangan kirim Discord atau semua suara PC ke Stream saat sedang call: lawan bicara akan mendengar suaranya sendiri. OSP memberi peringatan.

OSP tidak membuat driver sendiri. Windows hanya menerima driver audio yang ditandatangani Microsoft, jadi kabelnya memakai driver VB-Audio.

## Cara pakai

- **Pads**: jatuhkan file suara ke jendela. Klik disc untuk memutar. Titik tiga untuk hotkey, potong, fade, loop, hold, toggle, overlap, kecepatan, dan warna. Ada 8 bank, masing-masing 24 pad. Di atas pad ada **Pressing a playing pad**: ulang dari awal, menumpuk (dengan batas jumlah), atau berhenti. **One pad at a time** menghentikan pad lain. Tiap pad bisa punya pilihan sendiri lewat titik tiga.
- **Recordings**: rekam apa saja yang dicolok ke **Recording** di Cables, apa yang didengar orang lain, yang kamu dengar, mic saja, atau pads saja.
  Merekam suara orang lain di Discord: **Cables > Add a source > Discord**, lalu **Record**. Kamu tetap mendengar Discord seperti biasa, tanpa suara dobel. Beri tahu mereka kalau kamu merekam.
  **Start early** ikut menyimpan 5 sampai 60 detik sebelum tombol Record ditekan. Bisa jeda, berhenti sendiri setelah waktu tertentu, dan simpan sebagai WAV, FLAC, atau MP3. **Remember the last seconds** mengingat 5 detik sampai 5 menit terakhir untuk disimpan belakangan. Keduanya bisa dimatikan, dan kalau mati OSP tidak menyimpan suara apa pun di memori. Klik gelombang suara untuk mulai dari situ, atau potong bagian yang bagus.
- **Look** (di Setup): MiniDisc, Midnight, Liminal, Y2K Candy, Deep Ocean, Event Horizon, Velvet Noir (gelap), dan Carnival (terang). Bagian atas jendela ikut warnanya. Tombol setengah lingkaran di sana mengganti look. **Full animation** bisa dimatikan untuk PC yang lambat.
- **Voice > Simple**: pilih suara mic dan voice changer. **Set up my voice for me** mengukur ruangan dan suaramu, lalu mengatur level dan peredam suara.
  - **Voice isolation** (standar): hanya suara manusia yang lewat. Keyboard, mouse, kipas, dengung, dan musik dibuang oleh AI (DPDFNet) yang jalan di PC kamu tanpa internet. **How strict** lebih tinggi juga menutup suara orang lain yang lebih pelan. **Keep whispers** mengenali bisikan dekat mic, membiarkannya lewat, dan mengeraskannya sedikit, juga saat **Only my voice** nyala.
  - **Suara speaker** selalu dibuang, kecuali di **Raw**: membuang apa yang keluar dari speaker kamu, misalnya video, musik, dan suara lawan bicara, supaya tidak masuk lagi ke mic dan orang lain tidak mendengar gemanya sendiri. OSP mendengarkan speaker yang dipilih di **A Headphones** dan speaker bawaan Windows.
  - **Only my voice**: juga menutup suara orang lain di ruanganmu. Klik **Teach OSP my voice** dan bicara sekitar sepuluh detik. Yang dipelajari hanya disimpan di PC kamu, tidak ikut ke file backup, dan bisa dihapus dengan **Forget**.
  - Di PC yang terlalu sibuk, OSP pindah sendiri ke AI yang lebih ringan (RNNoise) supaya suaranya tidak putus. Voice isolation menunda mic sekitar 70 ms, **Only my voice** sekitar 80 ms.
  - **Voice changer**: 59 suara dalam 5 kelompok yang bisa dilipat. Klik kanan sebuah suara untuk memberinya hotkey. Tekan hotkey itu lagi untuk kembali ke suaramu. Suara di **People** mengatur nada dan ukuran mulut terpisah, dan menyesuaikan diri dengan tinggi suaramu. Setelah memilih suara, putar **Pitch**, **Small mouth**, **Airy**, **Melody**, dan **Rough** sampai pas.
- **Voice > Studio**: EQ 6 titik, low cut, voice isolation, noise removal, gate, human voice, compressor, de-esser, pitch, hard tune, echo, reverb, limiter, dan 4 scene (simpan, muat, hapus).
- **Mixer** di kanan: tombol A, B, C mengirim tiap sumber ke Headphones, Stream, atau Aux. Klik dua kali fader untuk reset.
- **Last 30s** menyimpan 30 detik terakhir (bisa diganti ke 15 atau 60). Hotkey: `ctrl+shift+s`.
- **Stop** menghentikan semua suara. Hotkey: `ctrl+shift+x`.

Hotkey bekerja di semua program. Hotkey satu huruf, misalnya `j`, juga berbunyi saat kamu mengetik huruf itu di program lain. Kalau mengganggu, pakai kombinasi seperti `ctrl+j`.

## Kontrol dari HP atau perangkat lain

1. **Setup > Control from other devices**, nyalakan.
2. Scan kode QR dengan kamera HP. Atau buka alamat yang tertulis di browser, lalu ketik PIN.
3. HP itu diingat, jadi berikutnya tidak perlu PIN lagi.

Dari sana kamu bisa memutar dan menambah pad, ganti suara, mengatur mixer, mute mic, tahan untuk bicara, memuat scene, dan merekam. Suara tetap keluar dari PC. Beberapa perangkat bisa dipakai bersamaan.

- HP dan PC harus di jaringan (Wi-Fi) yang sama. Kalau Windows bertanya soal jaringan, izinkan **Private networks**.
- Mati dari awal, dan hanya menerima perangkat dari jaringan sendiri. Setiap PIN hanya untuk satu perangkat dan berlaku 10 menit. Salah 5 kali berarti PIN diganti dan harus menunggu 30 detik.
- Perangkat lain tidak bisa membuka file, mengubah perangkat audio, atau menghapus apa pun. **Remove** mencabut izinnya saat itu juga.
- Sambungannya tidak dienkripsi. Pakai di rumah, jangan di Wi-Fi umum.

## Format suara

Semua sample rate (8 kHz sampai 768 kHz), semua kedalaman bit, dan mono sampai 7.1. Semuanya diubah ke 48 kHz dengan resampler berkualitas tinggi.

- Langsung bisa: WAV, FLAC, MP3, OGG, Opus, AIFF, CAF, AU, W64, RF64, M4A, AAC, ALAC, WMA, AC3, AMR, dan suara dari video MP4, MKV, WebM, MOV, AVI, FLV, TS, MPG, dan 3GP. Sebagian memakai codec bawaan Windows.
- WavPack, APE, TTA, DTS, dan DSD butuh [ffmpeg](https://ffmpeg.org/) yang terpasang di PC.
- File yang rusak dibaca sampai bagian yang masih bagus. Panjang maksimal 30 menit per pad.

## Buka otomatis saat Windows menyala

Nyala dari awal, kecuali kamu menghapus centangnya di installer. Matikan di **Setup > Start with Windows**, dan OSP tidak akan menyalakannya lagi sendiri. Dengan **Start near the clock**, OSP langsung bersembunyi di dekat jam tanpa menutupi layar, dan hotkey langsung jalan. Kalau file portable dipindah, atau Windows masih membuka salinan OSP yang lama, buka OSP yang baru sekali. Mulai saat itu Windows membuka yang baru. Bisa juga dimatikan dari **Settings > Apps > Startup** di Windows.

## Tetap jalan saat jendela ditutup

Tombol X hanya menyembunyikan OSP ke ikon kecil di dekat jam. Mic, pads, dan hotkey tetap jalan. Klik ikonnya untuk membuka lagi, klik kanan untuk **Mute mic**, **Stop all sounds**, atau **Quit OSP 2**. Ikonnya tidak kelihatan? Klik panah kecil di sebelah jam, lalu tarik ikonnya keluar. Mau X langsung menutup OSP? Matikan **Setup > When you close the window > Keep running**.

## Update

OSP mengecek versi baru di GitHub saat dibuka dan sekali sehari, lalu memberi tahu. Tidak ada yang diunduh sebelum kamu menekan **Update now**. File yang diunduh diperiksa dulu (SHA-256), dan versi lama baru diganti kalau yang baru bisa jalan. Suara, hotkey, dan pengaturan tetap. Kalau versi lama masih jalan saat kamu membuka yang baru, versi lama ditutup dan yang baru menggantikannya, kecuali yang lama sedang merekam. File program versi lama yang ketemu (di folder yang sama, di Downloads, atau yang dibuka Windows sebelumnya) ditawarkan untuk dipindah ke Recycle Bin. Tidak ada yang dihapus tanpa kamu klik. Pengecekan otomatis bisa dimatikan di **Setup > Updates**.

## Kalau ada yang rusak

OSP memperbaiki sendiri hal-hal ini:

- **Headphone atau mic dicabut**: OSP memberi tahu, menunggu, lalu menyambung lagi begitu perangkatnya kembali.
- **File pengaturan rusak**: memakai salinan sebelumnya, atau salah satu dari 7 backup harian di `~/.osp2/backups`.
- **PC mati saat merekam**: rekaman tetap bisa dibuka sampai detik-detik terakhir.
- **Tampilan berhenti**: dimuat ulang sendiri, suaranya jalan terus.
- **OSP gagal dibuka dua kali**: berikutnya OSP terbuka tanpa menyalakan perangkat audio, jadi kamu bisa memilih perangkat lain di Setup.

Catatan kejadian ada di `~/.osp2/logs/osp2.log`.

## Kalau ada masalah

- **Mic terbaca di Windows, tapi mati di OSP**: lihat tombol **Mic on / Muted** di kanan atas. Kalau hotkey **Mute mic** cuma satu huruf, misalnya `u`, setiap kali kamu mengetik huruf itu di program apa pun, mic mati atau nyala. Ganti di **Setup > Hotkeys**, misalnya jadi `ctrl+shift+u`. OSP memperingatkan soal ini.
- **Suaraku tidak ada di rekaman**: colokkan **Mic** ke **Recording** di Cables.
- **Test sound tidak terdengar**: baca tulisan di bawah tombolnya. Di situ ada nama output dan volume Windows-nya. Pilih output yang benar-benar kamu pakai (misalnya `Headphones`, bukan `Speakers`).
- **Orang lain tidak mendengar OSP di Discord**: Discord > Settings > Voice & Video > Input Device, pilih `CABLE Output` (atau nama kabel buatanmu), bukan mic asli. OSP menunjukkan langsung di **Cables** apakah Discord sudah mendengar OSP. OSP harus tetap terbuka.
- **Suaraku terpotong atau terdengar aneh di Discord**: matikan Noise Suppression di Discord (Voice & Video), supaya suaramu tidak disaring dua kali. Kalau kata yang pelan hilang, turunkan **How strict**.
- **HP tidak bisa membuka alamatnya**: pastikan Wi-Fi-nya sama dan bukan Wi-Fi tamu. Coba alamat lain yang tertulis di bawah PIN. Di Windows, izinkan OSP di **Windows Security > Firewall > Allow an app**.
- **Semua suara berhenti dan OSP tidak menjawab**: tutup OSP lalu buka lagi. Kalau tidak bisa ditutup, restart PC.
- **Suara putus-putus**: **Setup > Buffer**, pilih Safe atau Safest.
- **Mic mendengung**: pakai headphone, atau matikan tombol A di Mic.
- **Hotkey tidak jalan di satu game**: game itu mungkin berjalan sebagai admin. Jalankan OSP sebagai admin juga.

## Data

Semua ada di `~/.osp2`. File yang dihapus pindah ke folder `removed`, tidak langsung hilang. Untuk versi portable, buat folder `OSP2-Data` di samping `.exe` supaya data ikut dibawa. Backup dan restore ada di **Setup > Your data**.

## Untuk developer

```powershell
pip install -r requirements.txt
python -m osp2
```

- `native/engine.c`: semua proses audio (C, 48 kHz). `native/decode.c`: membaca format lewat Windows. `native/window.c`: bagian atas jendela. Build dengan `native/build.ps1` (butuh gcc). `native/voice.h`: voice changer. `native/whisper.h`: pengenal bisikan. `native/rnnoise/`: RNNoise, lisensi BSD. `native/clean.c`: rantai pembersih mic. `native/echo.c`: penghilang suara speaker. `native/net/`: penjalan jaringan saraf dan lisensi modelnya.
- `osp2/`: aplikasi Python dan tampilan (`osp2/ui`). `osp2/server.py` menghubungkan jendela dan perangkat lain ke aplikasi. `remote.html` adalah halaman untuk HP.
- `packaging/` dan `build.ps1`: membuat kedua file di `dist` (butuh `pip install -r requirements-build.txt` dan gcc).
- `tests/`: `test_dsp.py` (kualitas audio), `test_app.py` (logika), `test_formats.py` (format suara), `test_server.py` (jaringan dan izin), `test_repair.py` (kerusakan), `test_startup.py` (buka otomatis), `test_update.py` (update), `test_copies.py` (versi lama), `test_apps.py` (menangkap suara program lain), `test_devices.py` (perangkat asli).
- `uno-main.py`: versi 1 yang sudah diperbaiki.
- Rilis dibangun oleh GitHub dari kode sumber ini (`.github/workflows/build.yml`), dengan versi pustaka dari `requirements-build.txt`.

## Code signing policy

Releases are not signed yet. OSP 2 is applying for free code signing provided by [SignPath.io](https://about.signpath.io), certificate by [SignPath Foundation](https://signpath.org).

- Committers and reviewers: [ripaaf](https://github.com/ripaaf)
- Approvers: [ripaaf](https://github.com/ripaaf)
- Every release is built by GitHub Actions from the source code in this repository. Every signature is approved by hand.
- Changes from other people are reviewed before they are merged.

## Privacy policy

This program will not transfer any information to other networked systems unless specifically requested by the user or the person installing or operating it. These are all the connections it can make:

- **Updates**: when it starts and once a day, OSP asks GitHub for the number of the latest version. Nothing about you or your computer is sent along, but GitHub sees your IP address, as with any website ([GitHub privacy statement](https://docs.github.com/en/site-policy/privacy-policies/github-general-privacy-statement)). Nothing is downloaded before you choose **Update now**. Switch it off under **Setup > Updates**.
- **Virtual cable**: only when you choose **Open setup** under **Add a virtual cable**, OSP downloads VB-CABLE from [vb-audio.com](https://vb-audio.com).
- **Control from other devices**: off until you switch it on. Then devices in your own network can connect with a PIN.

Your sounds, recordings, settings and what OSP learned about your voice stay on your computer, in `~/.osp2`. OSP changes these things in Windows, and says so first: starting with Windows (a choice in the installer and under **Setup**), the names and formats of virtual cables (only when you ask for it), and the virtual cable itself. **Settings > Apps > OSP 2 > Uninstall** removes the program.
