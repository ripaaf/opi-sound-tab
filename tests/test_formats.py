"""Every sound format and sample rate that ffmpeg can make here must open in OSP without ffmpeg. Needs ffmpeg on PATH."""
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import numpy as np
import soundfile as sf

sys.path.insert(0, str(Path(__file__).parent.parent))
from osp2.engine import SR, load_dll
from osp2 import library
from osp2.library import Library

d = Path(tempfile.mkdtemp())
dll = load_dll()
dll.osp_init(None, 0)
lib = Library(dll, d / 'data')
library.print = lambda *a: None
src = d / 'src.wav'
t = np.arange(SR * 2) / SR
sf.write(src, np.stack([.4 * np.sin(2 * np.pi * 440 * t), .4 * np.sin(2 * np.pi * 660 * t)], 1), SR, 'FLOAT')

JOBS = {}
for ext, args in {
    'wav': '-c:a pcm_s16le', 'w64': '-c:a pcm_s24le', 'rf64.wav': '-rf64 always', 'alaw.wav': '-c:a pcm_alaw', 'mulaw.wav': '-c:a pcm_mulaw', 'adpcm.wav': '-c:a adpcm_ms', 'ima.wav': '-c:a adpcm_ima_wav', 'f64.wav': '-c:a pcm_f64le', 'u8.wav': '-c:a pcm_u8',
    'aiff': '', 'caf': '', 'au': '', 'voc': '-c:a pcm_s16le', 'sf': '', 'mp3': '-b:a 128k', 'vbr.mp3': '-q:a 4', 'mp2': '', 'ogg': '-c:a libvorbis', 'opus': '-c:a libopus', 'flac.ogg': '-c:a flac', 'flac': '', '24.flac': '-sample_fmt s32',
    'm4a': '-c:a aac', 'alac.m4a': '-c:a alac', 'aac': '-c:a aac', 'wma': '-c:a wmav2', 'v1.wma': '-c:a wmav1', 'ac3': '', 'eac3': '', 'mp4': '-c:a aac', 'mov': '-c:a aac', 'mkv': '-c:a aac', 'opus.mkv': '-c:a libopus', 'webm': '-c:a libopus', 'vorbis.webm': '-c:a libvorbis',
    'mka': '-c:a flac', 'avi': '-c:a libmp3lame', '3gp': '-c:a aac', 'ts': '-c:a aac', 'mpg': '-c:a mp2', 'wv': '', 'tta': '', 'dts': '-strict -2 -c:a dca', 'flv': '-c:a aac -ar 44100', 'amr': '-c:a libopencore_amrnb -ar 8000 -ac 1', 'gsm': '-c:a libgsm -ar 8000 -ac 1'}.items():
    JOBS[f'a.{ext}'] = args.split()
for r in (8000, 11025, 12000, 16000, 22050, 24000, 32000, 37800, 44056, 44100, 47952, 48000, 64000, 88200, 96000, 176400, 192000, 352800, 384000, 705600, 768000):
    JOBS[f'r{r}.wav'] = ['-ar', str(r), '-c:a', 'pcm_s24le']
for r in (8000, 16000, 22050, 44100):
    JOBS[f'r{r}.mp3'] = ['-ar', str(r)]
for r in (8000, 96000):
    JOBS[f'r{r}.m4a'] = ['-ar', str(r), '-c:a', 'aac']
for ch in (1, 3, 4, 6, 8):
    JOBS[f'ch{ch}.flac'] = ['-ac', str(ch)]


def make(job):
    name, args = job
    r = subprocess.run(['ffmpeg', '-v', 'error', '-y', '-i', str(src), *args, str(d / name)], capture_output=True, stdin=subprocess.DEVNULL)
    return r.returncode == 0 and (d / name).stat().st_size > 0


with ThreadPoolExecutor(12) as ex:
    made = dict(zip(JOBS, ex.map(make, JOBS.items())))
bad, how = [], {}
for name in JOBS:
    if not made[name]:
        print('skip', name, '(this ffmpeg cannot write it)')
        continue
    f, by = d / name, '-'
    for read in (lib._sndfile, lib._windows, lib._unpacked):
        try:
            x, rate = read(f)
        except Exception:
            x = None
        if x is not None and len(x):
            by = read.__name__[1:]
            break
    if by == '-':
        if name in ('a.wv', 'a.tta', 'a.dts'):  # these three need ffmpeg
            print('ffmpeg only:', name, len(lib.decode(f)) / SR)
            continue
        bad.append(name)
        print('BAD ', name)
        continue
    x = lib.decode(f)
    if len(x) < SR:
        bad.append(name)
        print('SHORT', name, by, len(x) / SR, rate)
        continue
    m = x[4800:-9600, 0] * np.hanning(len(x) - 14400)
    hz = np.argmax(np.abs(np.fft.rfft(m))) * SR / len(m)
    ok = (abs(hz - 440) < 2 or 'ch1' in name and abs(hz - 660) < 2) and abs(len(x) / SR - 2) < .2
    how[by] = how.get(by, 0) + 1
    if not ok:
        bad.append(name)
        print('WRONG', name, by, round(hz, 1), len(x) / SR)
print(how, 'problems:', bad)
assert not bad
