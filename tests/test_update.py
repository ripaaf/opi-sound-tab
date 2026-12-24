"""The updater against a pretend GitHub that lies, stops and breaks. Nothing leaves this computer. Run: python tests/test_update.py"""
import hashlib
import json
import os
import sys
import tempfile
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))
from osp2 import update as u

DATA = os.urandom(300_000)
SHA = 'sha256:' + hashlib.sha256(DATA).hexdigest()
answer = {}


class GitHub(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def do_GET(self):
        seen.append((self.path, dict(self.headers)))
        if self.path == '/latest':
            body = answer['api']
            self.send_response(answer.get('code', 200))
        else:
            body = answer['file']
            self.send_response(200 if body is not None else 404)
        self.send_header('Content-Length', str(answer.get('length', len(body or b''))))
        self.end_headers()
        self.wfile.write(body or b'')


seen = []
srv = ThreadingHTTPServer(('127.0.0.1', 0), GitHub)
threading.Thread(target=srv.serve_forever, daemon=True).start()
BASE = f'http://127.0.0.1:{srv.server_address[1]}'
u.API, u.FILES = BASE + '/latest', BASE + '/files/'
u.__version__ = '3.1.0'


def release(tag='v3.2.0', digest=SHA, url=None, size=len(DATA), names=('OSP2-Portable.exe', 'OSP2-Setup.exe'), **more):
    answer.clear()
    answer.update(file=DATA, api=json.dumps({'tag_name': tag, 'draft': False, 'prerelease': False, 'body': '# New\n- a', 'assets': [
        {'name': n, 'size': size, 'digest': digest, 'browser_download_url': url or f'{u.FILES}{tag}/{n}'} for n in names], **more}).encode())


says, left, busy = [], [], ['']
new = lambda: u.Updater(lambda t, k='': says.append(t), lambda: busy[0], lambda: left.append(1))
for tag, want in (('v3.2.0', True), ('3.1.1', True), ('v4', False), ('v4.0', True), ('v3.10.0', True), ('v3.1.0', False), ('v3.0.9', False), ('v2.99.0', False), ('nightly', False), ('v3.2.0-beta1', False), ('', False), (None, False)):
    release(tag)
    assert new().check() is want, tag
release(prerelease=True)
assert not new().check()
release(draft=True)
assert not new().check()
print('ok   only a real, newer release counts')

for code, body in ((404, b''), (200, b'[]'), (200, b'null'), (200, b'{"tag_name": "v9.0.0", "assets": null}')):
    release()
    answer.update(code=code, api=body)
    new().check()
for code, body in ((403, b'{}'), (500, b'x'), (200, b'<html>'), (200, b''), (200, b'\xff\xfe'), (200, b'{"tag_name": "v9.0.0", "assets": 5}')):
    release()
    answer.update(code=code, api=body)
    x = new()
    try:
        x.check()
        raise SystemExit(f'FAIL {code} {body}')
    except u.UpdateError as e:
        assert str(e) and x.state == 'idle' and x.error
api, u.API = u.API, 'http://127.0.0.1:9/latest'
try:
    new().check()
    raise SystemExit('FAIL offline')
except u.UpdateError as e:
    assert 'internet' in str(e)
u.API = api
sent = json.dumps(seen).lower()
assert not any(w and w.lower() in sent for w in (os.environ.get('USERNAME'), os.environ.get('COMPUTERNAME')))
print('ok   offline, busy and nonsense answers are reported and change nothing, and nothing personal is sent')

tmp = Path(tempfile.mkdtemp())
exe = tmp / 'My OSP.exe'
u.program = lambda: ('portable', exe)
runs = []
real_try, real_run = u.Updater._try, u.Updater._run


def go(ok=True):
    exe.write_bytes(b'old')
    says.clear(), left.clear(), runs.clear()
    x = new()
    x.check()
    x._try = (lambda new: None) if ok else (lambda new: real_try(x, new))
    x._run = lambda args, wait=0: runs.append(args) if not wait else real_run(args, wait)
    x.install()
    t = time.time()
    while x.state == 'loading' and time.time() - t < 20:
        time.sleep(.01)
    time.sleep(.05)
    return x


release()
x = go()
assert x.state == 'restarting' and left and exe.read_bytes() == DATA and (tmp / 'My OSP.exe.old').read_bytes() == b'old' and runs == [f'"{exe}" --updated'], (x.state, x.error)
print('ok   a good download takes the place of the old file and keeps its name')

(tmp / 'My OSP.exe.old').unlink()
bad = {'another file': dict(digest='sha256:' + '0' * 64), 'no digest': dict(digest=None), 'an odd digest': dict(digest='md5:1'), 'another site': dict(url='http://127.0.0.1:1/x.exe'), 'another repo': dict(url=BASE + '/other/x.exe'),
       'too big': dict(size=1 << 40), 'no size': dict(size=None), 'wrong size': dict(size=len(DATA) - 5), 'nothing in it': dict(names=())}
for what, kw in bad.items():
    release(**kw)
    x = go()
    assert x.state == 'new' and x.error and says and not left and not runs and exe.read_bytes() == b'old' and os.listdir(tmp) == ['My OSP.exe'], (what, x.state, x.error, os.listdir(tmp))
release()
answer.update(file=DATA[:9000], length=len(DATA))  # the connection breaks before the end
x = go()
assert x.state == 'new' and 'Try again' in x.error and exe.read_bytes() == b'old' and os.listdir(tmp) == ['My OSP.exe'], x.error
release()
answer['file'] = None
assert go().state == 'new' and exe.read_bytes() == b'old'
release()
x = go(ok=False)  # the right file, but it is no program
assert x.state == 'new' and 'does not start' in x.error and exe.read_bytes() == b'old' and os.listdir(tmp) == ['My OSP.exe'], x.error
print(f'ok   {len(bad) + 3} bad downloads: refused, cleaned up, the old version stays')

release()
busy[0] = 'Finish your recording first.'
x = new()
x.check()
try:
    x.install()
    raise SystemExit('FAIL busy')
except u.UpdateError as e:
    assert 'recording' in str(e) and x.state == 'new'
busy[0] = ''
real = os.rename
os.rename = lambda a, b: real(a, b) if not str(a).endswith('.new.exe') else (_ for _ in ()).throw(PermissionError(13, 'locked'))
x = go()
os.rename = real
assert x.state == 'new' and exe.read_bytes() == b'old' and os.listdir(tmp) == ['My OSP.exe'], (x.error, os.listdir(tmp))
print('ok   a running recording comes first, and a locked file brings the old version back')
