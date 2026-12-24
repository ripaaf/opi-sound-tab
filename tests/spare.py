"""Finds a virtual cable for tests that play a tone."""
import sys
from pathlib import Path


def spare_cable(e):
    """An installed virtual cable that nobody uses, not even the user's own OSP: a test tone must never end up in a call or a stream."""
    import json
    try:
        mine = str(json.loads((Path.home() / '.osp2/osp2.json').read_text(encoding='utf-8'))['settings']['devices'])
    except (OSError, ValueError, KeyError):
        mine = ''
    for d in e.devices['out']:
        far = d['name'].replace(' Input ', ' Output ', 1)
        if d['api'] == 'WASAPI' and 'VB-Audio' in d['name'] and ' Input ' in d['name'] and d['name'] not in mine and far not in mine and not e.busy('out', d['name']) and not e.busy('in', far):
            return d['name']
    print('skipped: no virtual cable is free right now')
    sys.exit(0)
