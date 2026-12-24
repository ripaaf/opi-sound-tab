"""Connects pages to the app over one WebSocket each.

Local: the OSP window itself. Only this computer can reach it, and only with the secret that the window was started with.
Remote: phones, tablets and other computers in the same home network. Off until it is switched on under Setup. A device is let in
once with a PIN that is shown on this computer, and may only use the commands in REMOTE below.
"""
import base64
import hashlib
import hmac
import ipaddress
import json
import secrets
import socket
import struct
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

FILES = {'style.css': 'text/css', 'core.js': 'text/javascript', 'app.js': 'text/javascript', 'remote.js': 'text/javascript', 'remote.css': 'text/css', 'icon.ico': 'image/x-icon', 'icon.png': 'image/png'}
GUESTS = 48              # connections from other devices at the same time
MAX = 4 << 20            # longest message. Sounds are uploaded in pieces of 1 MB.
PORT = 8777
PIN_TIME = 600           # seconds that a PIN works
REMOTE = {'about', 'remote_state', 'tick', 'play', 'stop_all', 'stop_preview', 'mix', 'set_tone', 'set_voice', 'record', 'pause', 'save_replay', 'load_scene', 'power', 'talk', 'upload'}
HEADERS = {'Content-Security-Policy': "default-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data: blob:; connect-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'none'",
           'X-Frame-Options': 'DENY', 'X-Content-Type-Options': 'nosniff', 'Referrer-Policy': 'no-referrer', 'Cache-Control': 'no-store'}


def addresses():
    """IPv4 addresses of this computer, the one used for the network first."""
    out = []
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.connect(('192.0.2.1', 9))  # sends nothing, only asks Windows which way it would go
            out.append(s.getsockname()[0])
    except OSError:
        pass
    try:
        out += [a[4][0] for a in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET)]
    except OSError:
        pass
    return [a for a in dict.fromkeys(out) if not a.startswith(('127.', '169.254.', '0.'))]


def near(ip):
    """Only home and company networks, and private VPNs. Never the open internet."""
    try:
        a = ipaddress.ip_address(ip)
    except ValueError:
        return False
    return a.is_private or a.is_loopback or a.is_link_local or a in ipaddress.ip_network('100.64.0.0/10')


def device_name(agent):
    for word, name in (('iPhone', 'iPhone'), ('iPad', 'iPad'), ('Android', 'Android phone'), ('Windows', 'Windows PC'), ('Mac OS', 'Mac'), ('Linux', 'Linux PC')):
        if word in agent:
            return 'Android tablet' if word == 'Android' and 'Mobile' not in agent else name
    return 'Device'


class Closed(Exception):
    pass


class Socket:
    """The server side of one WebSocket."""

    def __init__(self, rfile, sock):
        self.r, self.s, self.lock, self.most = rfile, sock, threading.Lock(), 4096  # little until it is let in

    def _read(self, n):
        b = self.r.read(n)
        if b is None or len(b) < n:
            raise Closed
        return b

    def recv(self):
        """The next text message."""
        msg = b''
        while True:
            a, b = self._read(2)
            op, n = a & 15, b & 127
            if n == 126:
                n = struct.unpack('>H', self._read(2))[0]
            elif n == 127:
                n = struct.unpack('>Q', self._read(8))[0]
            if not b & 128 or a & 0x70 or len(msg) + n > self.most:  # browsers always mask
                raise Closed
            key, data = self._read(4), self._read(n)
            if n:
                k = (key * (n // 4 + 1))[:n]
                data = (int.from_bytes(data, 'little') ^ int.from_bytes(k, 'little')).to_bytes(n, 'little')
            if op == 8:
                raise Closed
            if op == 9:
                self.send(data, 10)
            elif op in (0, 1, 2):
                msg += data
                if a & 128:
                    return msg

    def send(self, data, op=1):
        n = len(data)
        head = bytes((128 | op, n)) if n < 126 else struct.pack('>BBH', 128 | op, 126, n) if n < 65536 else struct.pack('>BBQ', 128 | op, 127, n)
        with self.lock:
            self.s.sendall(head + data)

    def say(self, obj):
        try:
            text = json.dumps(obj, separators=(',', ':'), allow_nan=False)
        except ValueError:  # an impossible number would stop the page, "nothing" does not
            text = json.dumps(json.loads(json.dumps(obj), parse_constant=lambda _: None))
        self.send(text.encode())


class Handler(BaseHTTPRequestHandler):
    protocol_version = 'HTTP/1.1'
    timeout = 20

    def log_message(self, *a):
        pass

    def version_string(self):
        return 'OSP'

    def setup(self):
        super().setup()
        self.connection.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)

    def _no(self, code):
        self.close_connection = True
        self._reply(code, b'', 'text/plain')

    def _reply(self, code, body, kind):
        self.send_response(code)
        for k, v in {**HEADERS, 'Content-Type': kind + ('; charset=utf-8' if kind.startswith('text') else ''), 'Content-Length': str(len(body))}.items():
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        hub, far = self.server.hub, self.server.far
        host = self.headers.get('Host') or ''
        if not hub.known_host(host, self.server) or far and not near(self.client_address[0]):
            return self._no(403)
        path = self.path.split('?')[0]
        if path == '/ws':
            return self._socket(host)
        if path == '/':
            page = (hub.ui / ('remote.html' if far else 'index.html')).read_text(encoding='utf-8')
            return self._reply(200, page.replace('data-theme="md"', f'data-theme="{hub.theme()}"').encode(), 'text/html')
        name = path[1:]
        if name not in FILES or not (hub.ui / name).is_file():
            return self._no(404)
        self._reply(200, (hub.ui / name).read_bytes(), FILES[name])

    def _socket(self, host):
        key = self.headers.get('Sec-WebSocket-Key')
        if not key or 'websocket' not in (self.headers.get('Upgrade') or '').lower() or self.headers.get('Origin') != f'http://{host}':  # other web pages must not get in
            return self._no(403)
        self.close_connection = True
        self.send_response(101)
        self.send_header('Upgrade', 'websocket')
        self.send_header('Connection', 'Upgrade')
        self.send_header('Sec-WebSocket-Accept', base64.b64encode(hashlib.sha1(key.encode() + b'258EAFA5-E914-47DA-95CA-C5AB0DC85B11').digest()).decode())
        self.end_headers()
        self.wfile.flush()
        try:
            self.server.hub.serve(Socket(self.rfile, self.connection), self.server.far, self.client_address[0], self.headers.get('User-Agent') or '')
        except (Closed, OSError, ValueError):
            pass


class Listener(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = False
    request_queue_size = 32

    def __init__(self, hub, addr, far):
        self.hub, self.far, self.room = hub, far, threading.BoundedSemaphore(GUESTS if far else 500)
        super().__init__(addr, Handler)

    def process_request(self, request, client_address):
        if not self.room.acquire(blocking=False):  # someone floods the port. OSP itself keeps working.
            return self.shutdown_request(request)
        super().process_request(request, client_address)

    def process_request_thread(self, request, client_address):
        try:
            super().process_request_thread(request, client_address)
        finally:
            self.room.release()

    def handle_error(self, request, client_address):
        pass  # a phone that left the network is not a problem


class Hub:
    def __init__(self, ui, token=None, port=0):
        self.ui, self.token = Path(ui), token or secrets.token_urlsafe(24)
        self.app = self.bridge = None
        self.ready = threading.Event()
        self.pool, self.far_pool = ThreadPoolExecutor(24, 'osp-page'), ThreadPoolExecutor(12, 'osp-far')  # a phone with a bad connection must not slow the window down
        self.local = Listener(self, ('127.0.0.1', port), False)
        self.port = self.local.server_address[1]
        self.url = f'http://127.0.0.1:{self.port}/?k={self.token}'
        self.remote = None
        self.pin, self.pin_end, self.tries, self.wait = '', 0, 0, 0
        self.lock = threading.RLock()
        self.live = {}      # paired device id -> open sockets
        self.look = 'md'
        threading.Thread(target=self.local.serve_forever, args=(.5,), daemon=True, name='osp-local').start()

    def attach(self, app, bridge):
        self.app, self.bridge = app, bridge
        self.ready.set()

    def theme(self):
        return self.app._s['theme'] if self.app else self.look

    def known_host(self, host, server):
        name, _, port = host.rpartition(':')
        if port != str(server.server_address[1]):
            return False
        if not server.far:
            return name in ('127.0.0.1', 'localhost')
        me = socket.gethostname().lower()
        return name in addresses() or name.lower() in (me, me + '.local', 'localhost', '127.0.0.1')

    # ---------------------------------------------------------------- one connection
    def serve(self, ws, far, ip, agent):
        ws.s.settimeout(15)
        hello = json.loads(ws.recv())
        if not self.ready.wait(60):
            raise Closed
        if far:
            dev = self._welcome(ws, hello, agent)
            if not dev:
                return
        else:
            if not isinstance(hello, dict) or not hmac.compare_digest(str(hello.get('token')).encode(), self.token.encode()):
                return ws.say({'hello': False})
            ws.say({'hello': True})
            dev = None
        ws.s.settimeout(300)
        ws.most, pool = MAX, self.far_pool if far else self.pool
        held = set()  # what this device presses right now, to let go when it vanishes
        try:
            while True:
                m = json.loads(ws.recv())
                if not isinstance(m, list) or len(m) != 3 or not isinstance(m[1], str) or not isinstance(m[2], list):
                    raise Closed
                if far:
                    if m[1] not in REMOTE:
                        ws.say([m[0], False, 'This can only be done on the computer.'])
                        continue
                    if m[1] in ('play', 'talk') and m[2]:
                        (held.add if m[2][-1] is True else held.discard)((m[1], str(m[2][0]) if m[1] == 'play' else ''))
                if m[1] == 'tick':  # answered at once, everything else side by side
                    self._answer(ws, m)
                else:
                    pool.submit(self._answer, ws, m)
        finally:
            for what, key in held:
                self.bridge.call(what, [key, False] if what == 'play' else [False])
            if dev:
                with self.lock:
                    self.live.get(dev, set()).discard(ws)

    def _answer(self, ws, m):
        r = self.bridge.call(m[1], m[2])
        try:
            try:
                ws.say([m[0], r['ok'], r['data'] if r['ok'] else r['error']])
            except RuntimeError:  # something was changed while it was being written down
                time.sleep(.01)
                ws.say([m[0], r['ok'], r['data'] if r['ok'] else r['error']])
        except OSError:
            pass
        except (TypeError, ValueError, RuntimeError):
            ws.say([m[0], False, 'OSP could not answer that.'])

    # ---------------------------------------------------------------- pairing
    def _welcome(self, ws, hello, agent):
        devices, now = self.app._s['remote']['devices'], time.monotonic()
        if not isinstance(hello, dict):
            return None
        token = str(hello.get('token') or '')
        if token:
            h = hashlib.sha256(token.encode()).hexdigest()
            dev = next((k for k, d in dict(devices).items() if hmac.compare_digest(d['hash'], h)), None)
            if not dev:
                ws.say({'hello': False, 'why': ''})
                return None
        else:
            with self.lock:
                if now < self.wait:
                    ws.say({'hello': False, 'why': f'Too many wrong tries. Wait {self.wait - now:.0f} seconds.'})
                    return None
                if not self.pin or now > self.pin_end:
                    ws.say({'hello': False, 'why': 'Open "Control from other devices" under Setup on the computer. It shows the PIN.'})
                    return None
                if not hmac.compare_digest(str(hello.get('pin') or '').encode(), self.pin.encode()):
                    self.tries += 1
                    if self.tries >= 5:  # nobody can try them all
                        self.new_pin()
                        self.wait = now + 30
                    ws.say({'hello': False, 'why': 'That PIN is not right. Look at the computer again.'})
                    return None
                self.new_pin()  # each PIN lets in one device
                token, dev = secrets.token_urlsafe(32), secrets.token_hex(4)
                devices[dev] = {'name': device_name(agent), 'hash': hashlib.sha256(token.encode()).hexdigest(), 'seen': 0}
                for k in sorted(devices, key=lambda k: devices[k]['seen'])[:-20] if len(devices) > 20 else ():
                    devices.pop(k, None)
                self.app._say(f'{devices[dev]["name"]} can control OSP now', 'ok')
        devices[dev]['seen'] = int(time.time())
        self.app._changed()
        with self.lock:
            self.live.setdefault(dev, set()).add(ws)
        ws.say({'hello': True, 'token': token})
        return dev

    def new_pin(self):
        self.pin, self.pin_end, self.tries = f'{secrets.randbelow(10 ** 6):06d}', time.monotonic() + PIN_TIME, 0
        return self.pin

    def current_pin(self):
        with self.lock:
            if not self.pin or time.monotonic() > self.pin_end - 30:
                self.new_pin()
            return self.pin

    def forget(self, dev):
        with self.lock:
            for ws in self.live.pop(dev, ()):
                try:
                    ws.s.shutdown(socket.SHUT_RDWR)
                except OSError:
                    pass

    def online(self, dev):
        return bool(self.live.get(dev))

    def open_remote(self, port=PORT):
        """Returns the port that is open."""
        if self.remote:
            return self.remote.server_address[1]
        for p in [port, *range(PORT, PORT + 20)]:
            try:
                self.remote = Listener(self, ('0.0.0.0', p), True)
                break
            except OSError:
                continue
        else:
            raise OSError('no free network port')
        threading.Thread(target=self.remote.serve_forever, args=(.5,), daemon=True, name='osp-remote').start()
        return p

    def close_remote(self):
        r, self.remote, self.pin = self.remote, None, ''
        if r:
            r.shutdown()
            r.server_close()
        for dev in list(self.live):
            self.forget(dev)
