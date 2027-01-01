"""Measures the engine offline: no devices needed. Run: python tests/test_dsp.py"""
import ctypes
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

import numpy as np

ROOT = Path(__file__).parent.parent
sys.path.insert(0, str(ROOT))
from osp2.engine import SR, STRIPS, TAP_REC, Engine, resample

T = {}


def test(f):
    T[f.__name__] = f
    return f


def sine(f, sec=1.0, db=-12):
    t = np.arange(int(sec * SR) // 128 * 128) / SR
    x = 10 ** (db / 20) * np.sin(2 * np.pi * f * t)
    return np.stack([x, x], 1).astype(np.float32)


def db(x):
    return 20 * np.log10(np.sqrt(np.mean(np.square(x, dtype=np.float64))) + 1e-12)


def tone(x, f):
    """level of one frequency in dB (0 = full-scale sine) and everything else relative to it"""
    x = x[-32768:, 0].astype(np.float64) * np.blackman(32768)
    s = np.abs(np.fft.rfft(x)) ** 2
    k = int(round(f * 32768 / SR))
    t = s[max(8, k - 60):k + 61].sum()
    return 10 * np.log10(t / (0.3046 * 32768 ** 2 / 4) + 1e-20), 10 * np.log10((s[8:].sum() - t + 1e-12) / t + 1e-20)


def new(**mic):
    e = Engine(start=False)
    e.set('strip', 0, 'routeB', 1)
    for k, v in mic.items():
        e.set('strip', 0, k, v)
    return e


@test
def clean_path():
    lvl, res = tone(new().test(sine(1000, 2))[1], 1000)
    assert abs(lvl + 12) < 0.05 and res < -100, (lvl, res)
    return f'level error {lvl + 12:+.3f} dB, distortion+noise {res:.0f} dB'


@test
def routing():
    e = new()
    a, b, c = e.test(sine(1000, .5))
    assert db(a) < -100 and db(b) > -20 and db(c) < -100
    return 'mic reaches only the bus it is routed to'


@test
def merge_and_cable_levels():
    e = new(routeC=.5)
    for b, v in (('B', .5), ('C', 2)):
        e.set('strip', 1, 'route' + b, v)
    _, b, c = e.test(sine(1000, 2), sine(3000, 2))
    got = [round(tone(x, f)[0] + 12, 2) for x in (b, c) for f in (1000, 3000)]
    # tone() reads one tone with the other present, so only the level counts here
    assert all(abs(g - w) < .05 for g, w in zip(got, (0, -6.02, -6.02, 6.02))), got
    return f'two sources in one mix, each cable at its own level: {got} dB'


@test
def cable_test_signal():
    e = new()
    e.load(9, sine(1000, 3, -20))
    e.play(9, preview=3)
    a, b, c = e.test(sine(300, 2, -6))
    lvl, res = tone(b, 1000)
    assert abs(lvl + 20) < .05 and res < -100 and db(a) < -100 and db(c) < -100, (lvl, res)
    return f'only the test tone goes into the cable, nothing leaks in ({res:.0f} dB)'


@test
def delay_goes_back_after_trouble():
    def run(out, sec, until, late):
        o = (ctypes.c_double * 4)()
        new().dll.osp_test_store(out, sec, until, late, o)
        return list(o)
    for out in (0, 1):
        first, most, last, later = run(out, 1800, 60, 45)  # a minute of trouble
        assert most > first + 700 and last < first + 200 and not later, (first, most, last, later)
        assert run(out, 3600, 3600, 25)[3] < 12  # trouble that never ends: it must not try again and again
        assert run(out, 900, 0, 0)[:3] == [first] * 3


@test
def eq_matches_curve():
    e = new(eq_on=1, eq3f=1000, eq3g=9, eq3q=1.4, eq6f=8000, eq6g=-6)
    want = e.eq_curve(0, [1000, 10000])
    got = [tone(e.test(sine(f, 2))[1], f)[0] + 12 for f in (1000, 10000)]
    assert all(abs(a - b) < .15 for a, b in zip(want, got)), (want, got)
    return f'drawn {want}, measured {[round(g, 2) for g in got]}'


@test
def low_cut():
    e = new(hpf_on=1, hpf=100)
    r = tone(e.test(sine(50, 2))[1], 50)[0] + 12
    assert -26 < r < -22, r
    return f'50 Hz with a 100 Hz low cut: {r:.1f} dB (24 dB/octave)'


@test
def compressor():
    e = new(comp_on=1, comp_thr=-24, comp_ratio=4, comp_knee=0, comp_att=5, comp_rel=200)
    r = tone(e.test(sine(1000, 2, -12))[1], 1000)[0]
    assert abs(r + 21) < 1.2, r
    return f'-12 dB in, 4:1 above -24 dB gives {r:.1f} dB (ideal -21)'


@test
def gate():
    e = new(gate_on=1, gate_thr=-40, gate_range=60)
    q = db(e.test(sine(300, 3, -55))[1][SR * 2:])
    l = db(e.test(sine(300, 1, -20))[1][SR // 2:])
    assert q < -100 and abs(l + 23) < .5, (q, l)
    return f'quiet noise {q:.0f} dB, voice untouched'


@test
def limiter():
    e = new(gain=12)
    x = sine(200, 1, -3)
    x[SR // 2:SR // 2 + 40] = 1
    p = 20 * np.log10(np.abs(e.test(x)[1]).max())
    assert p <= -0.99, p
    return f'12 dB too loud still peaks at {p:.2f} dBFS'


@test
def noise_reduction():
    rng = np.random.default_rng(1)
    n = np.repeat(rng.normal(0, .01, (SR * 4 // 128 * 128, 1)), 2, 1).astype(np.float32)
    e = new(nr_on=1, nr=24)
    e.test(n)
    red = db(e.test(n)[1][SR:]) - db(n)
    keep = tone(e.test(n + sine(440, 4, -18)[:len(n)])[1][:SR], 440)[0]
    assert red < -15 and keep > -19.5, (red, keep)
    return f'noise {red:.1f} dB, voice tone kept at {keep:.1f} dB (from -18)'


@test
def pitch():
    out = []
    for st in (-12, -5, 4, 7, 12):
        e = new(fx_on=1, pitch=st)
        y = e.test(sine(220, 2))[1]
        f = 220 * 2 ** (st / 12)
        s = np.abs(np.fft.rfft(y[-65536:, 0] * np.hanning(65536)))
        got = s.argmax() * SR / 65536
        assert abs(got - f) < 1.5 and db(y[SR:]) > -18, (st, got, f, db(y[SR:]))
        out.append(f'{st:+d}: {got:.0f} Hz')
    return ', '.join(out)


def vowel(f0, sec, formants=((700, 90), (1220, 110), (2600, 160))):
    """someone singing "aah", with a mouth of a known size"""
    t, x = np.arange(int(sec * SR) // 128 * 128) / SR, 0
    for k in range(1, int(6000 / f0)):
        f = k * f0
        x = x + np.cos(2 * np.pi * f * t + k) / k * np.prod([1 / np.hypot(1 - (f / c) ** 2, f * b / c ** 2) for c, b in formants])
    return np.repeat((x / np.abs(x).max() * .3)[:, None], 2, 1).astype(np.float32)


def talk():
    """a spoken sentence from the voice that is built into Windows"""
    f = Path(tempfile.gettempdir()) / 'osp-test-voice.wav'
    if not f.is_file():
        subprocess.run(['powershell', '-NoProfile', '-Command', "Add-Type -AssemblyName System.Speech; $s = New-Object System.Speech.Synthesis.SpeechSynthesizer; "
                        f"$s.SetOutputToWaveFile('{f}', (New-Object System.Speech.AudioFormat.SpeechAudioFormatInfo(48000, 'Sixteen', 'Mono'))); "
                        "$s.Speak('Hello my friends, are you ready to play tonight? I really think we should practice a little more.')"], check=True)
    import soundfile as sf
    x = sf.read(f, dtype='float32')[0]
    return np.repeat((x * .06 / x.std())[:len(x) // 128 * 128, None], 2, 1)


@test
def human_voice():
    """Pitch and mouth size move separately, whoever is talking."""
    out = []
    for f0, aim, form, want in ((110, 220, 0, 1), (110, 220, 4, 2 ** (4 / 12)), (200, 100, -4, 2 ** (-4 / 12))):
        e = new(fx_on=1, human=1, aim=aim, form=form)
        x = vowel(f0, 3 if f0 == 110 else 25)  # the engine remembers how high the last person talked, and forgets slowly
        y = e.test(x)[1][-65536:, 0] * np.hanning(65536)
        s, f = np.abs(np.fft.rfft(y)), np.fft.rfftfreq(65536, 1 / SR)
        ac = np.fft.irfft(s ** 2)
        lag = 60 + ac[60:900].argmax()
        def env(q, base):  # the shape that the mouth gives, read at the harmonics
            k = np.arange(1, int(4500 / base)) * base
            return np.interp(np.arange(np.log2(400), np.log2(4000), .02), np.log2(k), [20 * np.log10(q[abs(f - c) < base / 4].max() + 1e-9) for c in k])
        a, b = env(np.abs(np.fft.rfft(x[-65536:, 0] * np.hanning(65536))), f0), env(s, aim)
        sh = max(range(-30, 31), key=lambda k: np.corrcoef(a[max(0, -k):len(a) - max(0, k)], b[max(0, k):len(b) - max(0, -k)])[0, 1])
        out.append((round(SR / lag), round(sh * .02 * 12, 1), round(db(y) - db(x[-65536:, 0] * np.hanning(65536)), 1)))
        assert abs(SR / lag / aim - 1) < .03 and abs(sh * .02 * 12 - 12 * np.log2(want)) < 1.6 and abs(out[-1][2]) < 4, (f0, aim, form, out)
    return f'pitch, mouth, level: {out}'


@test
def whisper_and_monotone():
    e = new(fx_on=1, human=1, breath=1)
    y = e.test(vowel(120, 2))[1][-32768:, 0]
    s = np.abs(np.fft.rfft(y * np.hanning(32768))) ** 2
    f = np.fft.rfftfreq(32768, 1 / SR)
    b = (f > 500) & (f < 1500)
    flat = np.exp(np.mean(np.log(s[b]))) / s[b].mean()
    assert flat > .1 and db(y) > -40, (flat, db(y))
    return f'a whisper has no tone left (flatness {flat:.2f})'


@test
def voice_isolation():
    own, rng = talk(), np.random.default_rng(4)
    keys = np.zeros((SR * 4 // 128 * 128, 2), np.float32)
    for t in np.arange(.2, 3.7, .17):
        n, i = np.arange(3000), int(t * SR)
        keys[i:i + 3000] += (.12 * (np.exp(-n / 80) * rng.normal(0, 1, 3000) + .6 * np.exp(-n / 400) * np.sin(2 * np.pi * 240 * n / SR)))[:, None]
    fan = (rng.normal(0, .02, (len(keys), 1)) * [1, 1]).astype(np.float32)
    e = new(iso_on=1)
    y = e.test(own)[1]
    d = np.fft.irfft(np.fft.rfft(y[:, 0], 2 ** 20) * np.conj(np.fft.rfft(own[:, 0], 2 ** 20)))[:4800].argmax()
    keep = db(y) - db(own)
    left = [round(db(e.test(n)[1][SR:]) - db(n)) for n in (keys, fan)]
    mix = e.test(own + np.resize(keys, own.shape))[1]
    talk_ = np.convolve(own[:, 0] ** 2, np.ones(960) / 960, 'same') > 1e-3
    err = db(mix[d:, 0][talk_[:len(own) - d]]) - db(own[:len(own) - d, 0][talk_[:len(own) - d]])
    assert abs(keep) < 1.5 and max(left) < -40 and abs(err) < 1.5 and d < 3500, (keep, left, err, d)
    return f'keyboard {left[0]} dB, fan {left[1]} dB, voice {keep:+.1f} dB, delay {d / 48:.0f} ms'


def cleaner(mic, ref=None, aec=1, iso=1, me=0, strict=.6, whis=1, room=0):
    """Only the microphone's cleaner, mono."""
    e = Engine(start=False)
    n = len(mic) // 128 * 128
    m, r, o = (np.ascontiguousarray(q[:n], np.float32) for q in (mic, np.zeros(n) if ref is None else ref, np.zeros(n)))
    P = lambda q: q.ctypes.data_as(ctypes.POINTER(ctypes.c_float))
    assert e.dll.osp_clean_test(P(m), P(r), P(o), n, aec, iso, strict, whis, me, room) == 0
    return o


def other():
    """Another person: the other voice of Windows, saying something else."""
    f = Path(tempfile.gettempdir()) / 'osp-test-voice-2.wav'
    if not f.is_file():
        subprocess.run(['powershell', '-NoProfile', '-Command', "Add-Type -AssemblyName System.Speech; $s = New-Object System.Speech.Synthesis.SpeechSynthesizer; $now = $s.Voice.Gender; "
                        "$v = $s.GetInstalledVoices() | Where-Object { $_.Enabled -and $_.VoiceInfo.Gender -ne $now } | Select-Object -First 1; if ($v) { $s.SelectVoice($v.VoiceInfo.Name) } else { $s.Rate = -3 }; "
                        f"$s.SetOutputToWaveFile('{f}', (New-Object System.Speech.AudioFormat.SpeechAudioFormatInfo(48000, 'Sixteen', 'Mono'))); "
                        "$s.Speak('Welcome back to the channel. Today we are looking at seven simple recipes that anybody can cook at home in ten minutes.')"], check=True)
    import soundfile as sf
    return sf.read(f, dtype='float32')[0]


@test
def speaker_echo():
    """A video on the speakers reaches the mic through a room. It has to go, your voice has to stay."""
    rng = np.random.default_rng(2)
    own, video = talk()[:, 0], np.resize(other(), SR * 14)
    video = video / video.std() * .08
    room = rng.normal(0, 1, 7200) * np.exp(-np.arange(7200) / 1500) * .02
    room[:1500] = 0
    room[1500] = .5
    back = np.fft.irfft(np.fft.rfft(video, 2 ** 20) * np.fft.rfft(room, 2 ** 20))[:len(video)] + rng.normal(0, 2e-4, len(video))
    y = cleaner(back, video)
    alone = db(y[SR * 5:]) - db(back[SR * 5:])
    me = np.zeros(len(video))
    me[SR * 8:SR * 8 + len(own)] = own[:SR * 6]
    y = cleaner(back + me, video)
    part = slice(SR * 8, SR * 8 + min(len(own), SR * 6))
    c = np.fft.irfft(np.fft.rfft(y[part], 2 ** 20) * np.conj(np.fft.rfft(me[part], 2 ** 20)))[:4800]
    d = int(c.argmax())
    a, b = me[part][:-4800], y[part.start + d:part.stop + d - 4800]
    like = float(a @ b / np.sqrt((a @ a) * (b @ b)))
    assert alone < -40 and like > .93, (alone, like)
    return f'speakers {alone:.0f} dB, your voice at the same time is {like * 100:.0f}% the same'


@test
def only_my_voice():
    own, two = talk()[:, 0], other()
    own, two = own / own.std() * .06, two / two.std() * .05
    e, v = Engine(start=False), np.zeros(256, np.float32)
    P = lambda q: q.ctypes.data_as(ctypes.POINTER(ctypes.c_float))
    x = np.ascontiguousarray(np.resize(cleaner(np.resize(own, SR * 9)), SR * 9), np.float32)
    assert e.dll.osp_learn(P(x), len(x), P(v)) > 200
    e.dll.osp_me(P(v))
    y = cleaner(np.r_[np.resize(own, SR * 4), np.resize(two, SR * 5), np.resize(own, SR * 4)], me=1)
    first, away, back = (db(y[int(a * SR):int(b * SR)]) for a, b in ((1, 4), (5.5, 9), (9.5, 13)))
    plain = cleaner(np.r_[np.resize(own, SR * 4), np.resize(two, SR * 5)])
    e.dll.osp_me(None)
    assert away - first < -15 and abs(back - first) < 3 and db(plain[int(5.5 * SR):]) - away > 12, (first, away, back)
    return f'someone else {away - first:+.0f} dB, you {back - first:+.1f} dB afterwards'


@test
def same_voice_after_bangs():
    """Loud knocks before a sentence must not change it, and they must not pass as whispers."""
    rng, own = np.random.default_rng(6), talk()[:, 0]
    own = own / own.std() * .04
    n = np.arange(9000)
    bang = sum(g * np.exp(-n / d) * np.sin(2 * np.pi * f * n / SR) for f, d, g in ((640, 1400, .6), (1730, 900, .8), (3900, 500, .7), (6100, 300, .5))) + np.exp(-n / 120) * rng.normal(0, 1, 9000)
    knocks = np.zeros(SR * 6)
    for t in np.arange(.2, 5.6, .31):
        knocks[int(t * SR):int(t * SR) + 9000] += bang * rng.uniform(1, 4)
    quiet = rng.normal(0, 3e-4, SR * 3)
    x = np.r_[quiet, own, quiet, knocks, quiet, own, quiet]
    y, a, b = cleaner(x), SR * 3, SR * 3 * 3 + len(own) + len(knocks)
    k = slice(a + len(own) + SR * 3 + 4000, a + len(own) + SR * 3 + len(knocks))
    level = lambda q: np.array([db(q[i:i + 960]) for i in range(0, len(q) - 960, 960)])
    p, q = level(y[a + 3360:a + 3360 + len(own)]), level(y[b + 3360:b + 3360 + len(own)])
    loud = p > p.max() - 25
    off, left = float(np.abs(p[loud] - q[loud]).mean()), db(y[k]) - db(x[k])
    assert off < 2 and left < -30, (off, left)
    return f'the sentence differs by {off:.1f} dB, knocks {left:.0f} dB'


@test
def headphones_change_nothing():
    """Sound in the headphones that the mic does not hear must leave the voice alone, also without voice isolation."""
    own, song = talk()[:, 0], other()
    own = np.resize(own / own.std() * .04, SR * 10)
    song = np.resize(song / song.std() * .1, SR * 10)
    out = []
    for iso in (0, 1):
        with_, without = cleaner(own, song, iso=iso), cleaner(own, None, iso=iso)
        out.append(db(with_[SR * 3:] - without[SR * 3:]) - db(without[SR * 3:]))
    assert max(out) < -18, out
    return f'difference {out[0]:.0f} dB plain, {out[1]:.0f} dB with voice isolation'


@test
def light_without_networks():
    """Without the large files (or on a slow computer) the small network does the work."""
    code = "import sys, numpy as np; sys.path.insert(0, sys.argv[1]); import osp2.engine as E, pathlib; E.base_dir = lambda: pathlib.Path(sys.argv[2]); e = E.Engine(start=False); e.set('strip', 0, 'iso_on', 1); e.set('strip', 0, 'routeB', 1); x = np.random.default_rng(0).normal(0, .02, (96000, 2)).astype('f4'); y = e.test(x)[1]; print(e.clean()['mode'], 20 * np.log10(np.abs(y[48000:]).max() + 1e-9))"
    with tempfile.TemporaryDirectory() as t:
        (Path(t) / 'bin').mkdir()
        shutil.copy(ROOT / 'osp2/bin/osp_engine.dll', Path(t) / 'bin')
        r = subprocess.run([sys.executable, '-c', code, str(ROOT), t], capture_output=True, text=True).stdout.split()
    assert r[0] == '1.0' and float(r[1]) < -40, r
    return f'works, noise at {float(r[1]):.0f} dB'


def whispered(own, rng):
    """The mouth of real words, moving hiss instead of a voice."""
    n, w = len(own), np.hanning(1025)[:-1]
    x = np.zeros(n)
    for i in range(0, n - 1024, 256):
        s = np.log(np.abs(np.fft.rfft(own[i:i + 1024] * w)) + 1e-5)
        c = np.fft.irfft(s)
        c[60:-60] = 0
        f = np.fft.rfftfreq(1024, 1 / SR)
        shape = np.exp(np.fft.rfft(c).real) * np.clip(f / 500, .1, 8) ** .9
        x[i:i + 1024] += w * np.fft.irfft(np.fft.rfft(rng.normal(0, 1, 1024)) * shape)
    return x


@test
def whispers_stay():
    """A whisper is only hiss, but shaped by the mouth. It has to pass, steady hiss and clicks must not."""
    rng = np.random.default_rng(8)
    own = talk()[:, 0]
    x, n = whispered(own, rng), len(own)
    x *= .02 / x.std()
    t = np.arange(n) / SR
    room = rng.normal(0, .0002, n)
    st = lambda y: np.stack([y, y], 1).astype(np.float32)
    level = lambda y: 10 * np.log10(np.mean(y[:len(y) // 480 * 480].reshape(-1, 480) ** 2, 1) + 1e-12)

    def kept(**p):  # share of the whispered moments that come out, the network is 70 ms late
        y = new(iso_on=1, **p).test(st(np.append(x + room, np.zeros(4096))))[1][3360:, 0]
        a, b = level(x), level(y)[:len(level(x))]
        loud = a > np.percentile(a, 95) - 20
        return np.mean(b[loud] > a[loud] - 10)
    on, off = kept(whis=1), kept(whis=0)
    hiss = np.where(t > 2, rng.normal(0, .02, n), 0)
    left = db(new(iso_on=1, whis=1).test(st(hiss + room))[1][SR * 3:]) - db(hiss[SR * 3:])
    assert on > .85 and off < .5 and left < -40, (on, off, left)
    return f'{on:.0%} of a whisper comes through (without this {off:.0%}), hiss that starts suddenly {left:.0f} dB'


@test
def whispers_after_talking():
    """You talk, then whisper far more softly, also with Only my voice: a whisper has no voice to be known by. A rattling hit after talking stays out."""
    rng, own, e = np.random.default_rng(12), talk()[:, 0], Engine(start=False)
    own = own / own.std() * .05
    x = whispered(own, rng)[:SR * 4]
    x *= .006 / x.std()
    m = np.arange(24000)
    hit = sum(rng.uniform(.3, 1) * np.convolve(rng.normal(0, 1, 24000), np.sin(2 * np.pi * f * np.arange(96) / SR) * np.hanning(96), 'same') * np.exp(-m / (d * SR)) for f, d in ((500, .1), (1400, .07), (3200, .04), (6500, .02)))
    hits = np.zeros(SR * 4)
    for t in (.1, .52, .9, 1.45, 2.1, 2.5, 3.1):
        hits[int(t * SR):int(t * SR) + 24000] += rng.uniform(.3, 1) * hit
    hits *= .06 / hits.std()
    first, gap = own[:SR * 3], np.zeros(int(SR * 1.5))
    noise = rng.normal(0, 3e-4, len(first) + 3 * len(gap) + SR * 8)
    level = lambda q: np.array([db(q[i:i + 960]) for i in range(0, len(q) - 960, 960)])
    voice = (ctypes.c_float * 256)()
    z = np.ascontiguousarray(own, np.float32)
    assert e.dll.osp_learn(z.ctypes.data_as(ctypes.POINTER(ctypes.c_float)), len(z), voice) > 0
    at, got = len(first) + len(gap), []
    for sound, me in ((x, 0), (x, 1), (hits, 0)):
        e.dll.osp_me(voice)
        y = cleaner(np.r_[first, gap, sound, gap, hits, gap] + noise, me=me)
        d = 3840 if me else 3360
        a, b = level(sound), level(y[at + d:at + d + len(sound)])
        loud = a > np.percentile(a, 95) - 18
        got.append(float(np.mean(b[loud] > a[loud] - 12)) if sound is x else db(y[at + d:at + d + len(sound)]) - db(sound))
        if sound is x and not me:
            z = at + d + len(sound) + len(gap)
            after = db(y[z:z + len(hits)]) - db(hits)
    e.dll.osp_me(None)
    assert got[0] > .8 and got[1] > .7 and got[2] < -30 and after < -10, (got, after)
    return f'{got[0]:.0%} comes through, {got[1]:.0%} with only my voice, rattling hits {got[2]:.0f} dB, right after whispering {after:.0f} dB'


@test
def hard_tune():
    e = new(fx_on=1, tune=1, key=0, scale=1)
    y = e.test(sine(450, 3))[1]
    s = np.abs(np.fft.rfft(y[-65536:, 0] * np.hanning(65536)))
    got = s.argmax() * SR / 65536
    assert abs(got - 440) < 2.5, got
    return f'450 Hz pulled to {got:.1f} Hz (A = 440)'


@test
def effects_stay_sane():
    rng = np.random.default_rng(2)
    n = rng.normal(0, .2, (SR * 3 // 128 * 128, 2)).astype(np.float32)
    e = new(fx_on=1, ring=1, drive=1, crush=1, phone=1, chorus=1, echo_on=1, echo_fb=.92, echo_mix=1, rev_on=1,
            rev_mix=1, rev_decay=10, rev_size=1, iso_on=1, human=1, rough=1, vib=1, breath=.5, bright=1, form=9, gate_on=1, eq_on=1, ds_on=1, comp_on=1, pitch=7, tune=.5)
    p = max(np.abs(o).max() for o in e.test(n))
    y = e.test(np.zeros_like(n))[1]
    assert np.isfinite(y).all() and p <= .9, p
    return f'everything at maximum: finite, peak {p:.2f}'


@test
def reverb_tail():
    e = new(rev_on=1, rev_mix=1, rev_decay=1.0, rev_damp=0)
    x = np.zeros((SR * 2 // 128 * 128, 2), np.float32)
    x[:2000] = np.random.default_rng(3).normal(0, .3, (2000, 2))
    y = e.test(x)[1]
    d = db(y[SR // 2:SR // 2 + 4800]) - db(y[SR:SR + 4800])
    assert 22 < d < 40, d
    return f'falls {d * 2:.0f} dB per second when set to 60'


@test
def pads_play():
    e = Engine(start=False)
    e.set('strip', 2, 'routeA', 1)
    z = np.zeros((SR // 128 * 128, 2), np.float32)
    e.load(5, sine(500, .5))
    a, b = e.play(5), e.play(5)
    n = len(e.voices())
    y = e.test(z)[0]
    assert a > 0 and b > a and n == 2 and not e.voices()
    assert abs(tone(np.pad(y[:SR // 2], ((40000, 0), (0, 0))), 500)[0]) < 20 and db(y[SR * 3 // 4:]) < -100
    e.play(5, loop=True)
    y = e.test(z)[0]
    assert len(e.voices()) == 1 and np.abs(np.diff(y[SR // 4:, 0])).max() < .03, np.abs(np.diff(y[SR // 4:, 0])).max()
    e.stop(slot=5, fade=480)
    y = e.test(z)[0]
    assert not e.voices() and np.abs(np.diff(y[:, 0])).max() < .03
    return 'overlap, loop without clicks, faded stop'


@test
def private_preview():
    e = Engine(start=False)
    for b in 'ABC':
        e.set('strip', 2, 'route' + b, 1)
    e.load(1, sine(500, .5))
    e.play(1, preview=True)
    a, b, _ = e.test(np.zeros((12800, 2), np.float32))
    assert db(a) > -20 and db(b) < -100
    return 'preview is heard in headphones, never on stream'


@test
def recording_mix():
    """The case this is for: a call that only goes to the recorder. Mic 1 kHz, call 3 kHz."""
    e = new(routeR=1)
    e.set('strip', 1, 'routeR', 1)
    e.set('global', 0, 'tap1', TAP_REC)
    a, b, c = e.test(sine(1000, 2), sine(3000, 2))
    r = e.tap_last(1, 1)
    got = [round(tone(r, f)[0] + 12, 2) for f in (1000, 3000)]
    assert max(map(abs, got)) < .05 and tone(b, 3000)[0] < -90 and abs(tone(b, 1000)[0] + 12) < .05 and db(a) < -100 and db(c) < -100, got
    return f'both voices are recorded at {got} dB, other people and headphones get nothing of the call'


@test
def output_as_source():
    """B (mic) comes back in on source 1, goes to D, and from there over source 3 to the recording."""
    e = new()
    for strip, bus, to in ((1, 1, 'D'), (3, 3, 'R')):
        assert e.dll.osp_feed({1: 1, 3: 2}[strip], bus) == 0
        e.set('strip', strip, 'route' + to, 1)
    out = {}
    for name, tap in (('D', 16), ('R', TAP_REC)):
        e.set('global', 0, 'tap1', tap)
        a, b, c = e.test(sine(1000, 2))
        out[name] = tone(e.tap_last(1, 1), 1000)
    assert all(abs(l + 12) < .05 and r < -95 for l, r in out.values()) and abs(tone(b, 1000)[0] + 12) < .05 and db(a) < -100, out
    assert e.dll.osp_feed(1, 6) == -1 and e.dll.osp_feed(0, 1) == -1
    e.dll.osp_feed(1, -1)
    e.test(sine(1000, 1))
    assert db(e.tap_last(1, .5)) < -100
    return f'through two outputs and back: level error {out["R"][0] + 12:+.3f} dB, noise {out["R"][1]:.0f} dB'


@test
def preview_stays_private():
    """Headphones used as a source again: the pads travel on, what you preview for yourself does not."""
    e = Engine(start=False)
    e.set('strip', 2, 'routeA', 1)
    e.dll.osp_feed(1, 0)
    e.set('strip', 1, 'routeB', 1)
    e.load(1, sine(500, 1))
    e.load(3, sine(2000, 1))
    e.play(1, preview=True)
    e.play(3)
    a, b, _ = e.test(np.zeros((44800, 2), np.float32))
    assert abs(tone(a, 500)[0] + 12) < .1 and abs(tone(b, 2000)[0] + 12) < .1 and tone(b, 500)[0] < -80, (tone(a, 500), tone(b, 2000), tone(b, 500))
    return 'pads go on to the stream, the preview does not'


@test
def ducking():
    e = new()
    e.set('strip', 1, 'routeB', 1)
    e.set('strip', 1, 'duck', 12)
    y = e.test(sine(200, 1, -20), sine(3000, 1, -20))[1]
    r = tone(y, 3000)[0]
    assert abs(r + 32) < 1, r
    return f'music drops {-20 - r:.0f} dB while talking'


@test
def file_resampler():
    e = Engine(start=False)
    t = np.arange(88200) / 44100
    x = np.repeat(.5 * np.sin(2 * np.pi * 1000 * t)[:, None], 2, 1).astype(np.float32)
    y = resample(e.dll, x, 44100)
    r = tone(y[4000:-4000], 1000)[1]
    x = np.repeat(.5 * np.sin(2 * np.pi * 30000 * np.arange(192000) / 96000)[:, None], 2, 1).astype(np.float32)
    alias = db(resample(e.dll, x, 96000)[2000:-2000])
    assert r < -85 and alias < -75, (r, alias)
    return f'44.1 to 48 kHz artefacts {r:.0f} dB, aliasing {alias:.0f} dB'


@test
def loudness():
    e = new()
    e.test(sine(1000, 1, -20))
    l = e.meters()[len(STRIPS) * 5 + 4 + 3]
    assert abs(l + 20) < .3, l
    return f'-20 dBFS stereo 1 kHz reads {l:.1f} LUFS'


@test
def speed():
    import time
    e = new(iso_on=1, gate_on=1, eq_on=1, ds_on=1, comp_on=1, fx_on=1, human=1, aim=300, form=5, breath=.3, tune=.5, chorus=.5, muff=.3, echo_on=1, rev_on=1)
    t = time.perf_counter()
    e.test(sine(200, 10))
    pct = (time.perf_counter() - t) * 10
    assert pct < 25, pct
    return f'every effect on uses {pct:.1f}% of one core'


if __name__ == '__main__':
    if len(sys.argv) > 1:  # each test runs in its own process, because the engine keeps global state
        print(T[sys.argv[1]]())
        sys.exit()
    go = lambda n: subprocess.Popen([sys.executable, __file__, n], stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    jobs = {n: go(n) for n in T if n != 'speed'}
    bad = 0
    for n in T:
        p = jobs.get(n) or go(n)  # speed runs last and alone, or it would measure the other tests
        o, err = p.communicate()
        bad += p.returncode != 0
        print(('ok   ' if p.returncode == 0 else 'FAIL ') + f'{n:20}', (o or err).strip().splitlines()[-1])
    sys.exit(bool(bad))
