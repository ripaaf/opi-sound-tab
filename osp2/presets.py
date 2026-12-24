"""Ready-made sounds. Every preset is only a set of ordinary strip parameters, so all of it can be tweaked."""

_eq = lambda *b: {f'eq{i}{k}': v for i, x in enumerate(b, 1) for k, v in zip('fgq', x)}
_comp = lambda thr, ratio, att, rel, knee, make: {'comp_on': 1, 'comp_thr': thr, 'comp_ratio': ratio, 'comp_att': att, 'comp_rel': rel, 'comp_knee': knee, 'comp_make': make}
_iso = lambda strict: {'iso_on': 1, 'iso': strict, 'room': 0, 'nr_on': 0, 'gate_on': 0}

# Voice quality: what the microphone chain does before any effect
TONES = {
    'isolation': {'label': 'Voice isolation', 'hint': 'Only voices. Keyboard, mouse, fan, music and your speakers are gone.', 'p': {
        'aec': 1, 'hpf_on': 1, 'hpf': 75, **_iso(.6), 'eq_on': 1, **_eq((110, 1, .7), (280, -1.5, 1), (700, 0, 1), (2600, 1, .8), (4800, 1.5, .8), (11000, 2, .7)),
        'ds_on': 1, 'ds': .4, 'ds_f': 6000, **_comp(-22, 2.5, 10, 140, 10, 5)}},
    'natural': {'label': 'Natural', 'hint': 'You and a little of your room. Noise becomes soft instead of vanishing.', 'p': {
        'aec': 1, 'hpf_on': 1, 'hpf': 70, **_iso(0), 'room': .16, 'eq_on': 1, **_eq((110, 0, .7), (260, -1, 1), (700, 0, 1), (2600, 0, .9), (4500, 1, .8), (11000, 1.5, .7)),
        'ds_on': 1, 'ds': .3, 'ds_f': 6000, **_comp(-20, 2, 14, 160, 12, 3)}},
    'broadcast': {'label': 'Broadcast', 'hint': 'Deep, close and steady, like a radio host.', 'p': {
        'aec': 1, 'hpf_on': 1, 'hpf': 60, **_iso(.45), 'eq_on': 1, **_eq((130, 4.5, .7), (330, -4, 1.1), (800, -1, 1), (2800, 1.5, .9), (5000, 3, .8), (11000, 2.5, .7)),
        'ds_on': 1, 'ds': .6, 'ds_f': 5800, **_comp(-30, 4.5, 5, 110, 8, 13)}},
    'stream': {'label': 'Streamer', 'hint': 'Bright and up front. Every word cuts through game sound.', 'p': {
        'aec': 1, 'hpf_on': 1, 'hpf': 100, **_iso(.75), 'eq_on': 1, **_eq((140, 0, .7), (350, -3.5, 1), (900, 0, 1), (3000, 3.5, .8), (5500, 3, .9), (12000, 2, .7)),
        'ds_on': 1, 'ds': .6, 'ds_f': 5800, **_comp(-28, 4, 4, 90, 6, 11)}},
    'soft': {'label': 'Soft', 'hint': 'For quiet talking at night. Lifts whispers, stays gentle.', 'p': {
        'aec': 1, 'hpf_on': 1, 'hpf': 65, **_iso(.15), 'eq_on': 1, **_eq((160, 2.5, .7), (420, -1.5, 1), (900, 0, 1), (3200, -1.5, .9), (7000, 1, .7), (12000, 4, .7)),
        'ds_on': 1, 'ds': .75, 'ds_f': 5500, **_comp(-42, 3.2, 15, 240, 14, 17)}},
    'raw': {'label': 'Raw', 'hint': 'No processing. Exactly what the mic hears.', 'p': {
        'aec': 0, 'room': 0, 'hpf_on': 0, 'nr_on': 0, 'iso_on': 0, 'gate_on': 0, 'eq_on': 0, 'ds_on': 0, 'comp_on': 0}},
}
# "Natural" up to version 2.5. Whoever still has exactly this gets voice isolation, the new standard.
OLD_NATURAL = {'nr': 14, 'eq1g': 0, 'eq2f': 260, 'eq2g': -1.5, 'eq3g': 0, 'eq4g': 0, 'eq5f': 4500, 'eq5g': 1.5, 'eq6f': 11000, 'eq6g': 1.5,
               'ds': .35, 'comp_thr': -20, 'comp_ratio': 2.2, 'comp_make': 3}

FX_OFF = {'fx_on': 0, 'pitch': 0, 'tune': 0, 'key': 0, 'scale': 0, 'ring': 0, 'ring_f': 50, 'drive': 0, 'crush': 0, 'phone': 0, 'chorus': 0,
          'human': 0, 'aim': 0, 'form': 0, 'expr': 1, 'breath': 0, 'rough': 0, 'vib': 0, 'bright': 0, 'muff': 0,
          'echo_on': 0, 'echo_t': 280, 'echo_fb': .35, 'echo_mix': .3, 'rev_on': 0, 'rev_size': .5, 'rev_decay': 1.6, 'rev_damp': .4, 'rev_mix': .2}


def _fx(label, **p):
    return {'label': label, 'p': {**FX_OFF, 'fx_on': 1, **p}}


def _human(label, aim=0, form=0, **p):
    """aim: how high this person talks in Hz, whoever is speaking. form: size of the mouth and throat in semitones, + is smaller."""
    return _fx(label, human=1, aim=aim, form=form, **p)


_rev = lambda mix, size=.5, decay=1.6, damp=.4: {'rev_on': 1, 'rev_mix': mix, 'rev_size': size, 'rev_decay': decay, 'rev_damp': damp}
_echo = lambda t, mix, fb=.35: {'echo_on': 1, 'echo_t': t, 'echo_mix': mix, 'echo_fb': fb}
GROUPS = {
    'People': {
        'softgirl': _human('Soft girl', 212, 3, expr=.9, breath=.2, bright=.2),
        'girl': _human('Girl', 225, 3.2, expr=1.1, bright=.3),
        'anime': _human('Anime girl', 295, 4.3, expr=1.35, bright=.45),
        'sister': _human('Big sister', 185, 2.4, breath=.1, bright=.1),
        'lady': _human('Elegant lady', 198, 2.7, expr=.75, bright=.15, **_rev(.06, .3, .8)),
        'child': _human('Child', 285, 4.9, expr=1.1, bright=.1),
        'littlegirl': _human('Little girl', 315, 5.6, expr=1.2, bright=.25),
        'littleboy': _human('Little boy', 262, 4.4, expr=1.15),
        'toddler': _human('Toddler', 360, 7, expr=1.3, breath=.08),
        'teen': _human('Teen boy', 165, 1.7, expr=1.05, bright=.1),
        'youngman': _human('Young man', 130, .4, bright=.1),
        'deepman': _human('Deep man', 88, -1.8, expr=.9),
        'narrator': _human('Movie trailer', 74, -2.8, expr=.7, rough=.12, bright=.1, **_rev(.1, .7, 1.8)),
        'grandpa': _human('Grandpa', 128, -.3, expr=.8, vib=.75, rough=.4, bright=-.25),
        'grandma': _human('Grandma', 192, 2, expr=.85, vib=.8, rough=.28, bright=-.2),
        'whisper': _human('Whisper', breath=1, bright=.1),
        'sleepy': _human('Sleepy', pitch=-1.5, expr=.55, breath=.4, bright=-.2),
    },
    'Characters': {
        'high': _fx('High', pitch=4),
        'deep': _fx('Deep', pitch=-3.5),
        'chip': _fx('Chipmunk', pitch=9),
        'fairy': _human('Fairy', 390, 6, expr=1.25, breath=.15, bright=.7, chorus=.2, **_echo(130, .16), **_rev(.2, .6, 2.4, .1)),
        'pet': _human('Tiny pet', 440, 8, expr=1.4, bright=.3),
        'duck': _human('Duck', 250, 8, expr=.7, rough=.75, bright=.4),
        'goblin': _human('Goblin', 235, 4, expr=1.5, rough=.6, bright=.3),
        'witch': _human('Witch', 265, 1.6, expr=1.7, vib=.5, rough=.4, bright=.35, **_rev(.12, .5)),
        'dwarf': _human('Dwarf', 105, 3.6, expr=1.1, rough=.2),
        'vampire': _human('Vampire', 92, -1.2, expr=1.35, vib=.3, breath=.12, **_rev(.2, .8, 2.8)),
        'giant': _human('Giant', 62, -7, expr=.8, **_rev(.16, 1, 2.2)),
        'monster': _human('Monster', 58, -6, expr=.9, rough=.85, drive=.2, **_rev(.12, .7)),
        'demon': _fx('Demon', pitch=-8, drive=.35, **_rev(.22, .8, 2.6)),
        'zombie': _human('Zombie', 78, -2, expr=.35, rough=1, breath=.35, bright=-.3),
        'ghost': _human('Ghost', 170, 1, expr=.7, breath=.7, vib=.7, chorus=.4, **_rev(.45, 1, 6, .2), **_echo(460, .2)),
        'alien': _fx('Alien', pitch=3, ring=.6, ring_f=180, chorus=.6, **_echo(90, .3)),
    },
    'Machines': {
        'robot': _fx('Robot', ring=.85, ring_f=48, chorus=.35, crush=.18),
        'android': _human('Android', 145, .5, expr=0, chorus=.25, bright=.2),
        'computer': _human('Computer lady', 208, 2.8, expr=.15, bright=.35, chorus=.12, **_rev(.06, .2, .5)),
        'cyborg': _human('Cyborg', 82, -2.6, expr=0, ring=.3, ring_f=82, crush=.08, drive=.15),
        'helmet': _human('Dark helmet', 72, -3.2, expr=.75, muff=.3, chorus=.15, **_rev(.18, .12, .5, .3)),
        'radio': _fx('Radio', phone=1, drive=.3, crush=.12),
        'oldradio': _fx('Old radio', phone=.85, drive=.45, crush=.2, muff=.25, **_rev(.08, .15, .5)),
        'phone': _fx('Phone', phone=1),
        'astronaut': _fx('Astronaut', phone=.9, drive=.2, crush=.08, **_echo(210, .14, .2)),
        'mega': _fx('Megaphone', phone=.8, drive=.65, **_echo(70, .14)),
        'arcade': _fx('8-bit', crush=.62, pitch=2),
        'glitch': _fx('Broken bot', ring=.5, ring_f=310, crush=.75, **_echo(45, .35, .6)),
    },
    'Places': {
        'bathroom': _fx('Bathroom', **_rev(.34, .22, 1, .12)),
        'hall': _fx('Hall', **_rev(.28, .75, 2.4)),
        'church': _fx('Cathedral', **_rev(.42, 1, 7, .3)),
        'stadium': _fx('Stadium', phone=.15, **_echo(340, .3, .3), **_rev(.24, 1, 3)),
        'cave': _fx('Cave', **_rev(.45, 1, 5, .35), **_echo(420, .25)),
        'canyon': _fx('Canyon', **_echo(620, .42, .5)),
        'underwater': _human('Underwater', muff=.72, vib=.5, chorus=.8, **_rev(.2, .4, 1.4, .8)),
        'nextroom': _fx('Next room', muff=.62, **_rev(.3, .35, .9, .7)),
        'dream': _fx('Dream', chorus=.7, **_rev(.4, .9, 6), **_echo(520, .2)),
    },
    'Music': {
        'tune': _fx('Hard tune', tune=1, scale=1, chorus=.15, **_rev(.16), **_echo(240, .12)),
        'popgirl': _human('Pop singer', 230, 3, tune=.85, scale=1, bright=.4, breath=.08, **_rev(.18, .6, 2), **_echo(250, .1)),
        'crooner': _human('Crooner', 100, -1.2, tune=.5, vib=.35, **_rev(.2, .7, 2.2)),
        'choir': _fx('Choir', chorus=1, **_rev(.38, .95, 4), **_echo(35, .4, .3)),
        'karaoke': _fx('Karaoke', **_echo(190, .28, .3), **_rev(.24, .55, 1.8)),
    },
}
VOICES = {'off': {'label': 'My voice', 'group': '', 'p': FX_OFF}, **{k: {**v, 'group': g} for g, d in GROUPS.items() for k, v in d.items()}}
