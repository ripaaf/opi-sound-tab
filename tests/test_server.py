"""Pairing, permissions and abuse of the network part. Needs: pip install websocket-client. Run: python tests/test_server.py"""
import json
import os
import random
import socket
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path

import numpy as np
import soundfile as sf
import websocket

ROOT = Path(__file__).parent.parent
sys.path.insert(0, str(ROOT))
from osp2 import library, server
from osp2.app import App, Bridge
from osp2.engine import SR, Engine

tmp = Path(tempfile.mkdtemp())
library.OLD_DIR = tmp / 'none'
e = Engine(start=False)
e.select = lambda kind, idx, want: e.status.__setitem__((kind, idx), {'state': 'on' if want else 'off', 'error': '', 'name': 'fake'}) or e.status[kind, idx]
e.close = lambda: None
hub = server.Hub(ROOT / 'osp2' / 'ui')
app = App(tmp / 'data', e, hotkeys=False, hub=hub)
hub.attach(app, Bridge(app))
sf.write(tmp / 'beep.wav', np.repeat((.5 * np.sin(np.arange(SR * 3) * .05))[:, None], 2, 1), SR)
app.add_sound_path(str(tmp / 'beep.wav'))
app.set_device('out', 0, 'default')


def get(port, path='/', host=None):
    try:
        r = urllib.request.urlopen(urllib.request.Request(f'http://127.0.0.1:{port}{path}', headers={'Host': host} if host else {}), timeout=5)
        return r.status, r.read().decode('utf-8', 'replace'), r.headers
    except urllib.error.HTTPError as x:
        return x.code, '', x.headers


def join(port, hello, origin=None, host=None):
    ws = websocket.create_connection(f'ws://127.0.0.1:{port}/ws', timeout=6, origin=origin or f'http://127.0.0.1:{port}', **({'host': host} if host else {}))
    ws.send(json.dumps(hello))
    return ws, json.loads(ws.recv())


def ask(ws, name, *args):
    ask.n += 1
    ws.send(json.dumps([ask.n, name, list(args)]))
    while True:
        i, ok, data = json.loads(ws.recv())
        if i == ask.n:
            return ok, data


ask.n = 0


def refused(*a, **k):
    try:
        ws, r = join(*a, **k)
    except (websocket.WebSocketException, OSError):
        return True
    return not r['hello']


L = hub.port
code, page, head = get(L)
assert code == 200 and 'app.js' in page and hub.token not in page and "default-src 'self'" in head['Content-Security-Policy']
for path in ('/../app.py', '/..%2fapp.py', '/%2e%2e/app.py', '/remote.html/..', '/C:/Windows/win.ini', '//etc/passwd', '/index.html', '/osp2.json'):
    assert get(L, path)[0] == 404, path
assert get(L, '/', 'evil.example:%d' % L)[0] == 403 and get(L, '/', f'evil.example')[0] == 403
assert refused(L, {'token': 'x'}) and refused(L, {}) and refused(L, []) and refused(L, None) and refused(L, {'token': None}) and refused(L, {'pin': '000000'})
assert refused(L, {'token': hub.token}, origin='http://evil.example') and refused(L, {'token': hub.token}, origin='null')
me, r = join(L, {'token': hub.token})
assert r == {'hello': True} and ask(me, 'state')[0]
print('ok   the window only listens to its own page: no token, other web pages and other files are refused')

ok, info = ask(me, 'remote_info')
assert not info['on'] and hub.remote is None
assert ask(me, 'remote_on', True)[0]
info = ask(me, 'remote_info')[1]
R, pin = hub.remote.server_address[1], info['pin']
assert info['urls'] and info['urls'][0].endswith(f':{R}') and len(info['qr']) > 20
code, page, _ = get(R)
assert code == 200 and 'remote.js' in page and 'app.js' not in page and hub.token not in page and pin not in page
assert get(R, '/', 'evil.example:%d' % R)[0] == 403
assert refused(R, {'token': hub.token}) and refused(R, {'pin': ''}) and refused(R, {'pin': None}) and refused(R, {}) and refused(R, [1]) and refused(R, {'pin': pin}, origin='http://evil.example')
hub.tries = 0
ws, r = join(R, {'pin': pin})
key = r['token']
assert r['hello'] and hub.pin != pin and refused(R, {'pin': pin}), 'a PIN works once'
again, r = join(R, {'token': key})
assert r['hello'] and key not in (tmp / 'data' / 'osp2.json').read_text() if (tmp / 'data' / 'osp2.json').exists() else True
print('ok   a device is let in once per PIN and remembered, and only a fingerprint of its key is stored')

hub.new_pin()
seen = {hub.pin}
for i in range(5):
    assert refused(R, {'pin': f'{(int(hub.pin) + 1) % 10 ** 6:06d}'})
seen.add(hub.pin)
ws2, r = join(R, {'pin': hub.pin})
assert len(seen) == 2 and not r['hello'] and 'Wait' in r['why']
hub.wait = 0
hub.pin_end = 0
assert refused(R, {'pin': hub.pin}), 'an old PIN'
print('ok   guessing the PIN: new PIN and a pause after 5 wrong tries, old PINs expire')

names = [n for n in dir(App) if callable(getattr(App, n)) and n not in server.REMOTE] + ['__init__', '_lib', '_close', 'nothing', '']
for n in names:
    ok, why = ask(ws, n)
    assert not ok and 'computer' in why, (n, why)
for a in (('strip', 0, 'pitch', 5), ('strip', 0, 'routeA', 1), ('global', 0, 'tap0', 1), ('strip', 77, 'gain', 1), ('strip', -1, 'gain', 1), ('x', 0, 'gain', 1), ('strip', None, 'gain', None)):
    ok, why = ask(ws, 'mix', *a)
    assert not ok, (a, why)
assert ask(ws, 'mix', 'strip', 0, 'gain', -10)[0] and app._s['strips']['mic']['gain'] == -10
ok, st = ask(ws, 'remote_state')
text = json.dumps(st)
assert ok and str(tmp).replace('\\', '\\\\') not in text and 'hash' not in text and hub.token not in text
print(f'ok   a device may use {len(server.REMOTE)} commands, {len(names)} others are refused, and it learns no folders or keys')

assert ask(ws, 'play', '0:0', True)[0] and '0:0' in ask(ws, 'tick', -1, 'x')[1]['p']
app.set_ptt(True)
assert ask(ws, 'talk', True)[0] and app._ptt
ws.sock.close()
time.sleep(.6)
assert not app._ptt
dev = next(iter(app._s['remote']['devices']))
assert ask(again, 'about')[0]
app.remote_forget(dev)
try:
    ask(again, 'about')
    raise SystemExit('FAIL a removed device is still connected')
except (websocket.WebSocketException, OSError):
    pass
assert refused(R, {'token': key})
print('ok   "hold to talk" ends when the device vanishes, and a removed device is cut off at once')


# ---------------------------------------------------------------- abuse
def raw(port, data, wait=.0):
    s = socket.create_connection(('127.0.0.1', port), 3)
    s.sendall(data)
    time.sleep(wait)
    return s


HEAD = f'GET /ws HTTP/1.1\r\nHost: 127.0.0.1:{R}\r\nOrigin: http://127.0.0.1:{R}\r\nUpgrade: websocket\r\nConnection: Upgrade\r\nSec-WebSocket-Key: dGhlIHNhbXBsZSBub25jZQ==\r\nSec-WebSocket-Version: 13\r\n\r\n'.encode()
rnd = random.Random(3)
junk = [b'\0' * 50, rnd.randbytes(5000), b'GET / HTTP/1.1\r\n', b'GET ' + b'a' * 70000 + b' HTTP/1.1\r\n\r\n', b'POST / HTTP/1.1\r\nContent-Length: 99999999\r\n\r\n', HEAD + b'\x81\xff' + b'\xff' * 8 + b'\0' * 4, HEAD + b'\x81\x05hello',
        HEAD + b'\x01\x80\0\0\0\0' * 3000, HEAD + b'\x89\x80\0\0\0\0' * 500, HEAD + b'\x81\x82\0\0\0\0[]', HEAD + b'\x81\xfe\xff\xff\0\0\0\0' + b'[' * 65535, HEAD + rnd.randbytes(3000)]
for j in junk:
    raw(R, j, .02).close()
    raw(L, j.replace(str(R).encode(), str(L).encode()), .02).close()
t0 = time.time()
assert ask(me, 'state')[0] and time.time() - t0 < 1
print(f'ok   {len(junk) * 2} kinds of broken connections: nothing stops')

many = []
for i in range(server.GUESTS + 60):
    try:
        many.append(raw(R, HEAD if i % 2 else b'GET'))
    except OSError:
        break
slow = []
for i in range(60):
    t0 = time.time()
    assert ask(me, 'tick', -1)[0]
    slow.append(time.time() - t0)
assert sorted(slow)[55] < .1, sorted(slow)[-5:]
n = sum(t.name.startswith('Thread') for t in threading.enumerate())
assert n < server.GUESTS + 40, n
for s in many:
    s.close()
time.sleep(1.5)
hub.wait = 0
ws, r = join(R, {'pin': hub.new_pin()})
assert r['hello']
print(f'ok   {len(many)} connections at once: the window still answers in {1000 * sorted(slow)[30]:.1f} ms, and devices get in again afterwards')

# a phone that stops reading must not slow the window down
stuck, r = join(R, {'token': r['token']})
for i in range(3000):
    try:
        stuck.sock.settimeout(.2)
        stuck.send(json.dumps([i, 'about', []]))
    except (OSError, websocket.WebSocketException):
        break
t0 = time.time()
for _ in range(20):
    assert ask(me, 'state')[0]
assert time.time() - t0 < 4, time.time() - t0
stuck.sock.close()
print('ok   a device that stops answering does not hold up the window')

errors = []


def client(k):
    try:
        c, r = join(L, {'token': hub.token})
        for i in range(150):
            ok, d = ask_n(c, k * 1000 + i, rnd.choice(('tick', 'state', 'about')))
            assert ok
    except Exception as x:
        errors.append(repr(x))


def ask_n(ws, i, name):
    ws.send(json.dumps([i, name, []]))
    n, ok, d = json.loads(ws.recv())
    assert n == i
    return ok, d


ts = [threading.Thread(target=client, args=(k,)) for k in range(8)]
[t.start() for t in ts]
[t.join() for t in ts]
assert not errors, errors
print('ok   8 pages at once, 1200 questions, every answer goes to the right one')

assert [server.near(x) for x in ('192.168.1.4', '10.0.0.2', '172.16.9.9', '127.0.0.1', '169.254.1.1', '100.70.1.1', '8.8.8.8', '1.2.3.4', 'x', '')] == [True] * 6 + [False] * 4
assert ask(me, 'remote_on', False)[0] and hub.remote is None
try:
    socket.create_connection(('127.0.0.1', R), 1)
    raise SystemExit('FAIL the port is still open')
except OSError:
    pass
busy = socket.socket()
busy.bind(('0.0.0.0', R))
busy.listen()
assert ask(me, 'remote_on', True)[0] and hub.remote.server_address[1] != R
app._close()
print('ok   switched off means closed, and a port that is taken is replaced by the next one')
sys.stdout.flush()
os._exit(0)
