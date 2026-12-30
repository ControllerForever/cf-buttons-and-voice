"""CF Voice on an iPhone or iPad (Diail): a page this PC serves to Safari, with the Android app's buttons and lines.

A page like this gets no microphone from Safari, so talking is the keyboard's own microphone; what comes out goes
through the same voice commands as the talk button.

  getting in   the code on this PC's screen is the page's address with a secret behind the #. A browser never sends
               that part, so the secret goes over the camera and not over the network.
  safe         every request is signed with that secret (HMAC-SHA256) and used once: nobody else on the network can
               press a button or send a line. What's sent isn't hidden from your own Wi-Fi, it's plain http.
  quiet        nothing listens until "iPhone or iPad" is picked, and nothing does again once the last one is removed.
               Only home networks (and Tailscale and the like) are answered.

Shared by the Windows app and the Steam Deck plugin (standard library only). cf_phone.Link owns it.
"""
import hashlib
import hmac
import http.server
import ipaddress
import json
import re
import secrets
import socket
import sys
import threading
import time

import cf_phone

PORTS = (47511, 47512, 47513)
WAIT = 10.0       # seconds a page's "anything new?" is kept open
THERE = 6.0       # seconds after its last question a page still counts as open
PAIR_FOR = 600    # seconds the code works: Windows may ask something first
AT_ONCE = 32
TAILSCALE = ipaddress.ip_network("100.64.0.0/10")


# ---- the code to scan ----
def qr(text):
    """(pure) A QR code (version 4, level L, up to 78 letters) as rows of True / False."""
    data = text.encode("ascii")
    size, room, ecc = 33, 80, 20
    if len(data) > 78:
        raise ValueError("too long")
    bits = "0100" + format(len(data), "08b") + "".join(format(b, "08b") for b in data)
    bits += "0" * min(4, room * 8 - len(bits))
    bits += "0" * (-len(bits) % 8)
    words = [int(bits[i:i + 8], 2) for i in range(0, len(bits), 8)]
    words += [(0xEC, 0x11)[i % 2] for i in range(room - len(words))]
    # Reed-Solomon over GF(256)
    exp, x = [], 1
    for _ in range(255):
        exp.append(x)
        x = (x << 1) ^ (0x11D if x & 128 else 0)
    log = {v: i for i, v in enumerate(exp)}

    def times(a, b):
        return exp[(log[a] + log[b]) % 255] if a and b else 0

    gen = [1]
    for i in range(ecc):
        gen = [a ^ times(b, exp[i]) for a, b in zip(gen + [0], [0] + gen)]
    rest = words + [0] * ecc
    for i in range(room):
        lead = rest[i]
        for j, g in enumerate(gen):
            rest[i + j] ^= times(g, lead)
    stream = "".join(format(b, "08b") for b in words + rest[room:]) + "0" * 7
    grid = [[None] * size for _ in range(size)]

    def eye(cy, cx):
        for y in range(-4, 5):
            for x_ in range(-4, 5):
                if 0 <= cy + y < size and 0 <= cx + x_ < size:
                    grid[cy + y][cx + x_] = max(abs(y), abs(x_)) not in (2, 4)

    eye(3, 3), eye(3, size - 4), eye(size - 4, 3)
    for y in range(-2, 3):
        for x_ in range(-2, 3):
            grid[26 + y][26 + x_] = max(abs(y), abs(x_)) != 1
    for i in range(8, size - 8):
        grid[6][i] = grid[i][6] = i % 2 == 0
    form = 0b111011111000100  # (level L, mask 0)
    for i in range(15):
        on = bool(form >> (14 - i) & 1)
        a = [(8, i) if i < 6 else (8, i + 1) if i < 8 else (7, 8) if i == 8 else (14 - i, 8)][0]
        b = (size - 1 - i, 8) if i < 7 else (8, size - 15 + i)
        grid[a[0]][a[1]] = grid[b[0]][b[1]] = on
    grid[size - 8][8] = True
    at, up = 0, True
    for right in range(size - 1, 0, -2):
        if right <= 6:
            right -= 1
        for y in (range(size - 1, -1, -1) if up else range(size)):
            for x_ in (right, right - 1):
                if grid[y][x_] is None:
                    grid[y][x_] = (stream[at] == "1") != ((y + x_) % 2 == 0)
                    at += 1
        up = not up
    return grid


def key_id(secret):
    """(pure) What a page calls itself: says nothing about the secret."""
    return hashlib.sha256(b"cfv-web" + secret.encode()).hexdigest()[:12]


def signed(secret, body):
    return hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()


def home(ip):
    """(pure) An address from a home network (or Tailscale), not from the internet."""
    try:
        a = ipaddress.ip_address(ip.split("%")[0])
    except ValueError:
        return False
    a = getattr(a, "ipv4_mapped", None) or a
    return a.is_private or a.is_loopback or a in TAILSCALE if a.version == 4 else a.is_link_local or a.is_private


def best(way_out, all_):
    """(pure) The address an iPhone on the same Wi-Fi can reach: the one this PC goes out with, unless that's a VPN."""
    def rank(ip):
        return (0 if ip.startswith("192.168.") else 1 if ip.startswith("10.") else 2 if home(ip) else 3, ip)
    if way_out and re.match(r"192\.168\.|10\.|172\.(1[6-9]|2\d|3[01])\.", way_out):
        return way_out
    good = sorted((ip for ip in all_ if not ip.startswith(("127.", "169.254."))), key=rank)
    return good[0] if good else way_out


def own_address():
    way_out, all_ = None, []
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.connect(("192.0.2.1", 9))  # (sends nothing: only asks which way it would go)
        way_out = s.getsockname()[0]
    except OSError:
        pass
    finally:
        s.close()
    try:
        all_ = [i[4][0] for i in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET)]
    except OSError:
        pass
    return best(way_out, all_)


class Web:
    """The pages, for one Link."""

    def __init__(self, link, ports=PORTS):
        self.link, self.ports = link, ports
        self.lock = threading.RLock()
        self.typing = threading.Lock()   # one line at a time, in order
        self.server = None
        self.port = 0
        self.fresh = None                # the secret in the code on the screen, until a page used it
        self.fresh_until = 0
        self.open = {}                   # sid -> {"id", "used", "seen", "asking"}

    # -- what's kept (in the link's phones.json)
    def known(self):
        return self.link.data.setdefault("web", [])

    def secret(self, key):
        for p in self.known():
            if p["id"] == key:
                return p["secret"]
        if self.fresh and time.time() < self.fresh_until and key == key_id(self.fresh):
            return self.fresh
        return None

    def is_on(self, key):
        now = time.time()
        # (no lock: the link asks this while it holds its own)
        return any(s["id"] == key and (s["asking"] or now - s["seen"] < THERE) for s in list(self.open.values()))

    # -- the code
    def pair(self, on):
        """Returns None, or why it can't."""
        with self.lock:
            if not on:
                self.fresh = None
                self.settle()
                return None
            if not self.start():
                return "Another program is in the way. Restart your PC and try again."
            self.fresh, self.fresh_until = secrets.token_urlsafe(16), time.time() + PAIR_FOR
        return None

    def address(self):
        """The page's address with the secret, or None: no code on the screen."""
        with self.lock:
            if not self.fresh or time.time() > self.fresh_until or not self.server:
                return None
            ip = own_address()
            return "http://%s:%d/#%s" % (ip, self.port, self.fresh) if ip else None

    def forget(self, key):
        with self.lock:
            self.link.data["web"] = [p for p in self.known() if p["id"] != key]
            for sid in [k for k, s in self.open.items() if s["id"] == key]:
                del self.open[sid]
            self.settle()

    # -- the server
    def settle(self):
        """Nobody left to serve: stop listening."""
        if self.server and not self.known() and not self.fresh:
            self.stop()

    def start(self):
        with self.lock:
            if self.server:
                return True
            for port in self.ports:
                try:
                    self.server = Server(("0.0.0.0", port), Asked)
                except OSError:
                    continue
                self.server.web, self.port = self, self.server.server_address[1]
                threading.Thread(target=self.server.serve_forever, kwargs={"poll_interval": 0.5}, daemon=True).start()
                threading.Thread(target=self.watch, args=(self.server,), daemon=True).start()
                self.link.log("web: listening on port %d" % self.port)
                return True
            return False

    def stop(self):
        with self.lock:
            server, self.server = self.server, None
            self.open = {}
        if server:
            threading.Thread(target=lambda: (server.shutdown(), server.server_close()), daemon=True).start()

    def watch(self, server):
        """Tells the settings page when one comes or goes."""
        was = None
        while self.server is server:
            now = [self.is_on(p["id"]) for p in list(self.known())]
            if was is not None and now != was:
                self.link.host.changed()
            was = now
            time.sleep(1)

    # -- what a page asks
    def asked(self, raw, sign):
        """(status, answer)"""
        try:
            m = json.loads(raw.decode("utf-8"))
            t = m["t"]
        except (ValueError, KeyError, TypeError):
            return 400, {}
        with self.lock:
            if t == "hi":
                key = str(m.get("k"))
                secret = self.secret(key)
                if not secret or not hmac.compare_digest(signed(secret, raw), sign):
                    return 403, {"t": "forgotten"}
                self.come_in(key, secret, m)
                sid = secrets.token_hex(12)
                mine = sorted((k for k, s in self.open.items() if s["id"] == key), key=lambda k: self.open[k]["seen"])
                for old in mine[:-5]:
                    del self.open[old]
                self.open[sid] = {"id": key, "used": set(), "seen": time.time(), "asking": 0}
                state, rev = self.state()
                return 200, {"t": "in", "sid": sid, "state": state, "rev": rev}
            s = self.open.get(str(m.get("sid")))
            secret = s and self.secret(s["id"])
            if not secret:
                return 401, {"t": "again"}
            n = m.get("n")
            if not hmac.compare_digest(signed(secret, raw), sign) or type(n) is not int or n in s["used"] or n <= max(s["used"], default=0) - 200:
                return 403, {}
            s["used"].add(n)
            if len(s["used"]) > 400:
                s["used"] = {i for i in s["used"] if i > n - 200}
            s["seen"] = time.time()
        if t == "wait":
            return self.wait(s, m.get("rev"))
        if t in ("line", "press"):
            with self.typing:
                return 200, cf_phone.do(self.link.host, m)
        if t == "said":  # (the keyboard's microphone: the same as the talk button)
            channel = cf_phone.known_channel(m.get("channel"))
            with self.typing:
                return 200, dict(cf_phone.heard(self.link.host, str(m.get("text") or "")[:1000], channel, False), n=n)
        return 400, {}

    def come_in(self, key, secret, m):
        """A page's first time: it's one of ours from now on."""
        if any(p["id"] == key for p in self.known()):
            return
        name = cf_phone.clean_line(m.get("name"))[:40] or "iPhone"
        self.known().append({"id": key, "name": name, "secret": secret})
        self.fresh = None
        self.link.came_in(name)

    def state(self):
        state = cf_phone.state_of(self.link)
        return state, hashlib.sha256(json.dumps(state, sort_keys=True).encode()).hexdigest()[:12]

    def wait(self, s, rev):
        end = time.time() + WAIT
        with self.lock:
            s["asking"] += 1
        try:
            while True:
                if self.server is None or s not in self.open.values():
                    return 401, {"t": "again"}
                state, now = self.state()
                if now != rev:
                    return 200, {"t": "state", "state": state, "rev": now}
                if time.time() > end:
                    return 200, {"t": "same"}
                time.sleep(0.7)
        finally:
            with self.lock:
                s["asking"] -= 1
                s["seen"] = time.time()


class Server(http.server.ThreadingHTTPServer):
    daemon_threads = True
    block_on_close = False
    allow_reuse_address = sys.platform != "win32"  # (on Windows that would let two programs have one port)

    def __init__(self, *a):
        self.room = threading.BoundedSemaphore(AT_ONCE)
        super().__init__(*a)

    def verify_request(self, request, client_address):
        return home(client_address[0])

    def process_request(self, request, client_address):
        if not self.room.acquire(blocking=False):
            self.shutdown_request(request)
            return
        super().process_request(request, client_address)

    def process_request_thread(self, request, client_address):
        try:
            super().process_request_thread(request, client_address)
        finally:
            self.room.release()

    def handle_error(self, request, client_address):
        pass  # (a phone that went to sleep)


class Asked(http.server.BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    timeout = 15
    server_version, sys_version = "CFVoice", ""

    def log_message(self, *a):
        pass

    def give(self, status, kind, body):
        self.send_response(status)
        for k, v in (("Content-Type", kind), ("Content-Length", str(len(body))), ("Cache-Control", "no-store"),
                     ("X-Content-Type-Options", "nosniff"), ("X-Frame-Options", "DENY"), ("Referrer-Policy", "no-referrer"),
                     ("Content-Security-Policy", "default-src 'none'; style-src 'unsafe-inline'; script-src 'unsafe-inline'; "
                                                 "connect-src 'self'; img-src 'self'; base-uri 'none'; form-action 'none'")):
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        import cf_webpage
        path = self.path.split("?")[0]
        if path == "/":
            self.give(200, "text/html; charset=utf-8", cf_webpage.PAGE.encode("utf-8"))
        elif path.startswith("/apple-touch-icon") or path == "/icon.png":
            self.give(200, "image/png", cf_webpage.ICON)
        else:
            self.give(404, "text/plain", b"")

    def do_POST(self):
        try:
            size = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            size = -1
        if self.path != "/do" or not 0 < size <= 8192:
            self.close_connection = True
            self.give(400, "text/plain", b"")
            return
        status, answer = self.server.web.asked(self.rfile.read(size), self.headers.get("X-Sign") or "")
        self.give(status, "application/json", json.dumps(answer).encode("utf-8"))
