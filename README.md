# OSP 2 (OpiSoundTab)

**OSP 2 is a free, open source soundboard, voice studio and mixer for Windows 10 and 11.** Play sounds with hotkeys in calls, streams and games, clean up your microphone (noise, echo, other voices), change your voice, route sound between programs with drag-and-drop cables, and record all of it. Everything runs on your own computer.

[Download](https://github.com/ripaaf/opi-sound-tab/releases/latest) · [Code signing policy](#code-signing-policy) · [Privacy policy](#privacy-policy) · [Licences](THIRD_PARTY.md)

![Pads: a page of sound pads with hotkeys, the display on top and the mixer on the right](docs/pads.webp)

| Voice | Cables |
| --- | --- |
| ![Voice: ready-made microphone sounds, only my voice, and the voice changer](docs/voice.webp) | ![Cables: microphone, game, music and pads plugged into headphones, stream and recording](docs/cables.webp) |
| Cleans up your microphone and changes your voice | Drag cables to choose who hears what |

**Eight looks:** MiniDisc, Liminal, Y2K Candy, Carnival, Midnight, Deep Ocean, Event Horizon and Velvet Noir.

![The eight looks side by side](docs/looks.webp)

## Install

| File | What it is for |
| --- | --- |
| [OSP2-Setup.exe](https://github.com/ripaaf/opi-sound-tab/releases/latest) | Installs with one click. No admin rights needed. Comes with a shortcut and an uninstaller. |
| [OSP2-Portable.exe](https://github.com/ripaaf/opi-sound-tab/releases/latest) | One file that runs right away, without installing. |

The files are not signed yet, so Windows may show "Windows protected your PC". Choose **More info**, then **Run anyway**.

The first time it opens, OSP sets up your headphones, microphone and virtual cable step by step. Sounds and hotkeys from version 1 (`~/.py_soundboard`) are copied over by themselves, and the old folder stays as it was.

## Let other people hear it

1. In OSP: **Cables > Add a virtual cable > Open setup**. Allow it when Windows asks, choose **Install Driver** in the VB-Audio window, then close that window. The OSP installer offers this too.
2. OSP names the cable `OSP Virtual Cable` and plugs it into **B Stream**. If Windows wants a restart, OSP carries on by itself afterwards.
3. In Discord, OBS or your game, choose `OSP Virtual Cable Output` as the microphone.

The cable is [VB-CABLE](https://www.vb-cable.com) by VB-Audio. OSP downloads it straight from the VB-Audio website when you ask for it (1.3 MB), so it is not part of OSP. VB-CABLE is donationware: free to use, and if you like it, support its maker on their website. Already have VB-CABLE? Choose `CABLE Input` at **B Stream**, and `CABLE Output` in Discord.

## Cables: choose who hears what

- **Connect**: drag from a round socket to where the sound should go, or click one socket and then the other. Everything that goes into the same place is mixed into one sound.
- **Cable volume**: point at a cable and drag its percentage up or down. Double-click for 100 %. The x button unplugs the cable.
- **Too many cables?** Drag a cable anywhere by its middle, and its shape is remembered. Point at a cable or a source to see only its connections, or click a cable to keep it lit. Double-click straightens one cable, **Tidy cables** straightens all of them.
- Cables that are plugged into the same socket each have their own hole.
- **Unplug**: pull the end of a cable out of its socket and let go over an empty spot. **Undo** plugs it back in.
- **Move a plug**: drag the end of a cable to another socket. Its volume moves along.
- **Add a source**: take the sound of one program (Chrome, a game, Spotify), of the whole PC, or of a second microphone. Programs are captured straight from Windows without a virtual cable, and connect again by themselves when they are reopened. Up to 8. Call programs such as Discord are only plugged into **Recording**, so the people in the call do not hear themselves. Needs Windows 10 version 2004 or newer.
- **Merge everything into Stream**: turns all sources into the one microphone that other people hear.
- **Add an output**: adds another place for sound on the right (other speakers or a virtual cable), up to 6 outputs.
- **Use as source**: the finished mix of an output shows up on the left again, so you can send it on to another output. No virtual cable needed. OSP refuses cables that would make the sound go round in circles and howl.
- **Recording**: a socket on the right that nobody hears. Whatever is plugged in here is recorded.
- **Rename a cable**: gives a virtual cable that is already installed another name, so it is easy to find in Discord. Only the name changes. **Back to ...** brings the old name back.
- **Add a virtual cable**: downloads and installs VB-CABLE. Windows can only have one VB-CABLE, more cables are available on the VB-Audio website. To remove it, run `VBCABLE_Setup_x64.exe` in `~/.osp2/vb-cable/setup` as administrator and choose **Remove Driver**.
- **Test cable**: sends a soft tone and measures volume, noise, clicks and delay. Anybody who is listening to that cable hears the tone too, for about 2 seconds.

Do not send Discord or the sound of the whole PC to Stream during a call: the other people would hear themselves. OSP warns you about this.

OSP does not make its own driver. Windows only accepts audio drivers that are signed by Microsoft, so the cable uses the driver by VB-Audio.

## How to use it

- **Pads**: drop sound files onto the window. Click a disc to play it. The three dots are for the hotkey, trimming, fades, loop, hold, toggle, overlap, speed and color. There are 8 banks with 24 pads each. Above the pads you choose what **Pressing a playing pad** does: start it over, overlap (up to a number you choose) or stop it. **One pad at a time** stops the other pads. Each pad can have its own choice, under its three dots.
- **Recordings**: record whatever is plugged into **Recording** under Cables, what other people hear, what you hear, only your mic, or only the pads.
  To record other people in Discord: **Cables > Add a source > Discord**, then **Record**. You still hear Discord as usual, and nothing plays twice. Tell people when you record them.
  **Start early** also keeps the 5 to 60 seconds from before you pressed Record. You can pause, let it stop by itself after a while, and save as WAV, FLAC or MP3. **Remember the last seconds** keeps the last 5 seconds to 5 minutes, so you can save them afterwards. Both can be switched off, and then OSP keeps no sound in memory. Click the waveform to play from there, or cut out the good part.
- **Look** (under Setup): MiniDisc, Liminal, Y2K Candy and Carnival are light. Midnight, Deep Ocean, Event Horizon and Velvet Noir are dark. The title bar follows the colors, and its half-circle button switches to the next look. **Full animation** can be switched off for slow computers.
- **Voice > Simple**: choose a microphone sound and a voice changer. **Set up my voice for me** measures your room and your voice, then sets the level and the noise removal.
  - **Voice isolation** (the default): only human voices get through. Keyboard, mouse, fans, hum and music are removed by an AI (DPDFNet) that runs on your PC, without the internet. A higher **How strict** also shuts out other people who are softer than you. **Keep whispers** recognizes whispering close to the mic, lets it through and makes it a little louder, also while **Only my voice** is on.
  - **Speaker sound** is always removed, except in **Raw**: whatever comes out of your speakers, such as videos, music and the people in a call, does not go back into the mic, so other people do not hear their own echo. OSP listens to the speakers chosen at **A Headphones** and to the default speakers of Windows.
  - **Only my voice**: also shuts out other people in your room. Click **Teach OSP my voice** and talk for about ten seconds. What it learns is stored only on your PC, is not part of backups, and can be deleted with **Forget**.
  - On a PC that is too busy, OSP switches to a lighter AI (RNNoise) by itself, so the sound does not break up. Voice isolation delays the mic by about 70 ms, **Only my voice** by about 80 ms.
  - **Voice changer**: 59 voices in 5 groups that fold away. Right-click a voice to give it a hotkey. Press that hotkey again to go back to your own voice. The voices under **People** set pitch and mouth size separately and adapt to how high your voice is. After choosing one, turn **Pitch**, **Small mouth**, **Airy**, **Melody** and **Rough** until it fits.
- **Voice > Studio**: 6-band EQ, low cut, voice isolation, noise removal, gate, human voice, compressor, de-esser, pitch, hard tune, echo, reverb, limiter, and 4 scenes (save, load, delete).
- **Mixer** on the right: the A, B and C buttons send each source to Headphones, Stream or Aux. Double-click a fader to reset it.
- **Last 30s** saves the last 30 seconds. You choose how long under **Recordings**. Hotkey: `ctrl+shift+s`.
- **Stop** stops all sounds. Hotkey: `ctrl+shift+x`.

Hotkeys work in every program. A hotkey that is a single letter, such as `j`, also goes off when you type that letter somewhere else. If that gets in the way, use a combination such as `ctrl+j`.

## Control it from your phone or another device

1. Switch on **Setup > Control from other devices**.
2. Scan the QR code with the camera of your phone. Or open the address shown there in a browser and type the PIN.
3. The phone is remembered, so next time it needs no PIN.

From there you can play and add pads, switch voices, move the mixer, mute the mic, hold to talk, load a scene and record. The sound still comes from the PC. Several devices can be used at the same time.

- The phone and the PC have to be in the same network (Wi-Fi). If Windows asks about networks, allow **Private networks**.
- It is off until you switch it on, and it only accepts devices from your own network. Every PIN is for one device and lasts 10 minutes. After 5 wrong tries there is a new PIN and a wait of 30 seconds.
- Other devices cannot open files, change audio devices or delete anything. **Remove** takes their permission away at once.
- The connection is not encrypted. Use it at home, not in a public Wi-Fi.

## Sound formats

Every sample rate (8 kHz to 768 kHz), every bit depth, and mono to 7.1. Everything is converted to 48 kHz with a high-quality resampler.

- Works right away: WAV, FLAC, MP3, OGG, Opus, AIFF, CAF, AU, W64, RF64, M4A, AAC, ALAC, WMA, AC3, AMR, and the sound of MP4, MKV, WebM, MOV, AVI, FLV, TS, MPG and 3GP videos. Some of these use the codecs that come with Windows.
- WavPack, APE, TTA, DTS and DSD need [ffmpeg](https://ffmpeg.org/) on your PC.
- Damaged files are read up to the last good part. A pad can be up to 30 minutes long.

## Start with Windows

This is on from the start, unless you untick it in the installer. Switch it off under **Setup > Start with Windows**, and OSP will not switch it on again by itself. With **Start near the clock**, OSP goes straight to its icon next to the clock without covering your screen, and the hotkeys work right away. If you moved the portable file, or Windows still starts an old copy of OSP, open the new one once. From then on Windows starts that one. You can also switch it off in Windows under **Settings > Apps > Startup**.

## Closing the window

The X button only hides OSP behind a small icon next to the clock. Your mic, pads and hotkeys keep working. Click the icon to open OSP again, or right-click it for **Mute mic**, **Stop all sounds** or **Quit OSP 2**. No icon? Click the small arrow next to the clock and drag the icon out. Want X to really close OSP? Switch off **Setup > When you close the window > Keep running**.

While OSP sits next to the clock its page is closed after 45 seconds, so only one process with about half the memory stays. Sound, pads, hotkeys and the remote control go on. Opening the window makes the page again in one or two seconds, on the tab where you were.

## Updates

OSP looks for a new version on GitHub when it starts and once a day, and tells you about it. Nothing is downloaded before you press **Update now**. The download is checked first (SHA-256), and the old version is only replaced when the new one works. Your sounds, hotkeys and settings stay. The automatic check can be switched off under **Setup > Updates**.

If an older OSP is still running when you open a new one, the old one closes and the new one takes over, unless the old one is recording. When OSP finds program files of older versions (in the same folder, in Downloads, or where Windows started OSP from before), it offers to move them to the Recycle Bin. Nothing is deleted without your click.

## When something breaks

OSP repairs these things by itself:

- **Headphones or mic unplugged**: OSP tells you, waits, and connects again as soon as the device is back.
- **Damaged settings file**: it uses the copy from before, or one of the 7 daily backups in `~/.osp2/backups`.
- **The PC goes off during a recording**: the recording can still be opened, up to its last seconds.
- **The window stops responding**: it reloads by itself, and the sound goes on.
- **OSP does not finish closing**: it saves first and then ends by itself within a few seconds. If an older version got stuck this way, opening a newer OSP ends the stuck one and starts normally after about ten seconds.
- **OSP fails to start twice**: the next time it opens without starting any audio device, so you can choose another one under Setup.

What happened is written to `~/.osp2/logs/osp2.log`.

## Troubleshooting

- **The mic works in Windows but is silent in OSP**: look at the **Mic on / Muted** button at the top right. If the hotkey for **Mute mic** is a single letter, such as `u`, the mic goes off or on every time you type that letter in any program. Change it under **Setup > Hotkeys**, for example to `ctrl+shift+u`. OSP warns you about this.
- **My voice is missing from the recording**: plug **Mic** into **Recording** under Cables.
- **I cannot hear the test sound**: read the text below the button. It shows the name of the output and its volume in Windows. Choose the output you really use (for example `Headphones`, not `Speakers`).
- **Other people do not hear OSP in Discord**: under Discord > Settings > Voice & Video > Input Device, choose `OSP Virtual Cable Output` or `CABLE Output` (or the name you gave your cable), not your real mic. **Cables** in OSP shows live whether Discord hears OSP. OSP has to stay open.
- **My voice is cut off or sounds strange in Discord**: switch off Noise Suppression in Discord (Voice & Video), so your voice is not filtered twice. If soft words go missing, lower **How strict**.
- **Friends hear me twice when I share my screen**: update to OSP 3.3.5 or newer and start the screen share again. OSP now stays out of the shared sound, and your friends hear it only through your microphone. To put your headphones back into it, use **Setup > Screen sharing**.
- **My phone cannot open the address**: make sure it is in the same Wi-Fi and not in a guest network. Try the other addresses below the PIN. In Windows, allow OSP under **Windows Security > Firewall > Allow an app**.
- **All sound stops and OSP does not answer**: close OSP and open it again. If it does not close, restart the PC.
- **Friends hear you with a delay**: choose **Fast** under **Setup > Buffer**. Voice isolation needs about 65 ms, because it listens a little ahead; without it your voice is faster. Most of the delay is usually the cable: VB-CABLE holds 7168 samples by default, which is 75 to 150 ms. Its maker's own **VBCABLE_ControlPanel** (for cables C and D, **VBCABLE_C_ControlPanel** and **VBCABLE_D_ControlPanel**) has a **Latency** menu: try **Set Current Latency: 3x 512 smp**, and 3x 1024 if it crackles.
- **The sound crackles**: choose Safe or Safest under **Setup > Buffer**.
- **The mic howls**: use headphones, or switch off the A button at Mic.
- **Hotkeys do not work in one game**: that game may be running as administrator. Run OSP as administrator too.

## Your data

Everything is in `~/.osp2`. Deleted sounds move to the `removed` folder and are not gone right away. For the portable version, make a folder named `OSP2-Data` next to the `.exe` to carry your data along. Backup and restore are under **Setup > Your data**.

## For developers

```powershell
pip install -r requirements.txt
python -m osp2
```

- `native/`: everything that touches the sound, in C at 48 kHz. Build it with `native/build.ps1` (needs gcc).
  - `engine.c`: the audio engine. `decode.c`: reads formats through Windows. `window.c`: the title bar.
  - `clean.c`: the chain that cleans the mic. `echo.c`: removes the sound of the speakers. `whisper.h`: recognizes whispers. `voice.h`: the voice changer.
  - `rnnoise/`: RNNoise, BSD licence. `net/`: runs the neural networks, with the licences of the models.
- `osp2/`: the Python app and its interface (`osp2/ui`). `osp2/server.py` connects the window and other devices to the app. `remote.html` is the page for phones.
- `packaging/` and `build.ps1`: make both files in `dist` (needs `pip install -r requirements-build.txt` and gcc).
- `tests/`: `test_dsp.py` (sound quality), `test_app.py` (logic), `test_formats.py` (sound formats), `test_server.py` (network and permissions), `test_repair.py` (damage), `test_startup.py` (start with Windows), `test_update.py` (updates), `test_copies.py` (older versions), `test_apps.py` (capturing other programs), `test_devices.py` (real devices).
- `uno-main.py`: version 1, with its bugs fixed.
- Releases are built by GitHub from this source code (`.github/workflows/build.yml`), with the library versions in `requirements-build.txt`.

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
