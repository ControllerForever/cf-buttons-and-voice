"""CF Voice on a phone (3.17, Diail): the phone is a microphone and a set of buttons for the game on this PC.

The PC always calls the phone, never the other way round: nothing here listens for connections, so Windows
has no firewall question to ask and nobody can reach this app from outside. (An iPhone is different: cf_web.)

  finding    every 1.5 s, while a phone is wanted: a short "is anyone there" to everyone on this network (UDP).
             A phone with the app open answers with its port. (A typed address skips this.)
  safe       TLS, with a key this PC made for itself. The phone remembers that key; this PC remembers a secret
             it gave the phone. Neither says anything to somebody else.
  pairing    both screens show the same six digits, made from this PC's key and a number from each side. The PC
             commits to its number before it sees the phone's, so nobody in the middle can make them match.
  talking    one byte what it is, four how long, then JSON ("J") or sound ("A": 16 kHz mono, 16 bit).

Shared by the Windows app and the Steam Deck plugin (standard library only). What each of them does with a line
is in its own `host` (see Link).
"""
import base64
import collections
import hashlib
import hmac
import json
import os
import queue
import re
import secrets
import select
import socket
import ssl
import struct
import sys
import threading
import time

PORT = 47510        # where the phone listens (UDP and TCP)
PROTOCOL = 1
EVERY = 1.5         # seconds between two calls for a phone
QUIET = 12.0        # seconds without a word: the phone is gone
PING = 4.0
BIGGEST = 256 * 1024
LONGEST_LINE = 255  # WoW's chat box
PAIR_FOR = 180      # seconds "Connect a phone" waits

APP_URL = "https://github.com/ControllerForever/cf-buttons-and-voice/releases/latest/download/CF-Voice-Phone.apk"
# (APP_URL as a QR code: 37 rows of 37 dots)
APP_QR = [int(row, 16) for row in (
    "1fc877a17f 105bf4d641 174e31a45d 175aca3f5d 174583255d 1054e1cf41 1fd555557f 157d100 1f7dea5caa "
    "1730b6e10e 1d573146ad a0e4285ba 8ebe97edd 1cbd333766 7cbd4a77 1da751f0b9 8ebc84bdd 8be032926 8e9619fb7 "
    "1a1976e781 e78ad7edf 103e9fa122 1870790a97 93560e731 1ccd687cdf 19b657a18e 165931ded3 170a15c341 "
    "195fc809f4 179f2b10 1fdc28555b 104c31c513 175dca4fff 175e93e1dc 1755e909ab 1052518361 1fd3c84c27 ").split()]


# ---- this PC's own key: a self-signed P-256 certificate, made once ----
_P = 0xFFFFFFFF00000001000000000000000000000000FFFFFFFFFFFFFFFFFFFFFFFF
_N = 0xFFFFFFFF00000000FFFFFFFFFFFFFFFFBCE6FAADA7179E84F3B9CAC2FC632551
_G = (0x6B17D1F2E12C4247F8BCE6E563A440F277037D812DEB33A0F4A13945D898C296,
      0x4FE342E2FE1A7F9B8EE7EB4A7C0F9E162BCE33576B315ECECBB6406837BF51F5)


def _add(p, q):
    if p is None or q is None:
        return p or q
    if p[0] == q[0]:
        if (p[1] + q[1]) % _P == 0:
            return None
        m = (3 * p[0] * p[0] - 3) * pow(2 * p[1], -1, _P) % _P
    else:
        m = (q[1] - p[1]) * pow(q[0] - p[0], -1, _P) % _P
    x = (m * m - p[0] - q[0]) % _P
    return x, (m * (p[0] - x) - p[1]) % _P


def _times(k, p):
    out = None
    while k:
        if k & 1:
            out = _add(out, p)
        p, k = _add(p, p), k >> 1
    return out


def _der(tag, *parts):
    body = b"".join(parts)
    n = len(body)
    size = bytes([n]) if n < 128 else bytes([0x81, n]) if n < 256 else b"\x82" + n.to_bytes(2, "big")
    return bytes([tag]) + size + body


def _int(n):
    return _der(2, n.to_bytes(n.bit_length() // 8 + 1, "big"))


def make_certificate(name="CF Voice"):
    """(certificate, key) in PEM. Made here because Python can read certificates but not make them."""
    ec, p256, sha = (bytes.fromhex(h) for h in ("06072a8648ce3d0201", "06082a8648ce3d030107", "06082a8648ce3d040302"))
    d = secrets.randbelow(_N - 1) + 1
    x, y = _times(d, _G)
    point = _der(3, b"\0\4" + x.to_bytes(32, "big") + y.to_bytes(32, "big"))
    who = _der(0x30, _der(0x31, _der(0x30, bytes.fromhex("0603550403"), _der(12, name.encode("utf-8")))))
    body = _der(0x30, _der(0xA0, _int(2)), _int(secrets.randbits(63)), _der(0x30, sha), who,
                _der(0x30, _der(23, b"200101000000Z"), _der(24, b"20991231235959Z")), who,
                _der(0x30, _der(0x30, ec, p256), point))
    z = int.from_bytes(hashlib.sha256(body).digest(), "big")
    while True:
        k = secrets.randbelow(_N - 1) + 1
        r = _times(k, _G)[0] % _N
        s = pow(k, -1, _N) * (z + r * d) % _N
        if r and s:
            break
    cert = _der(0x30, body, _der(0x30, sha), _der(3, b"\0", _der(0x30, _int(r), _int(s))))
    key = _der(0x30, _int(1), _der(4, d.to_bytes(32, "big")), _der(0xA0, p256), _der(0xA1, point))

    def pem(kind, der):
        b = base64.b64encode(der).decode()
        return "-----BEGIN %s-----\n%s\n-----END %s-----\n" % (kind, "\n".join(b[i:i + 64] for i in range(0, len(b), 64)), kind)
    return pem("CERTIFICATE", cert), pem("EC PRIVATE KEY", key)


def commitment(number, print_):
    """(pure) What the PC shows of its number before it has seen the phone's."""
    return hashlib.sha256(b"cfv-commit" + number + print_).hexdigest()


def digits(print_, pc_number, phone_number):
    """(pure) The six digits both screens show."""
    h = hashlib.sha256(b"cfv-digits" + print_ + pc_number + phone_number).digest()
    return "%06d" % (int.from_bytes(h[:8], "big") % 1000000)


# ---- what the phone's buttons are ----
# (what's said, the button's name): the phone sends what's said, cf_commands does the rest
BUTTONS = (
    ("target", "Your target", (("invite", "Invite"), ("trade", "Trade"), ("inspect", "Inspect"), ("follow", "Follow"),
                               ("duel", "Duel"))),
    ("marks", "Target marks", (("mark skull", "Skull"), ("mark cross", "Cross"), ("mark square", "Square"), ("mark moon", "Moon"),
                               ("mark triangle", "Triangle"), ("mark diamond", "Diamond"), ("mark circle", "Circle"),
                               ("mark star", "Star"), ("clear mark", "Clear"))),
    ("group", "Group", (("ready check", "Ready check"), ("roll", "Roll"))),
    ("windows", "Windows", (("bags", "Bags"), ("map", "Map"), ("character", "Character"), ("spellbook", "Spellbook"),
                            ("talents", "Talents"), ("quest log", "Quest log"), ("friends", "Friends"), ("guild", "Guild"),
                            ("close all", "Close all"), ("screenshot", "Screenshot"))),
    ("emotes", "Emotes", tuple(("emote " + w, w.capitalize()) for w in (
        "wave", "dance", "hello", "thanks", "cheer", "laugh", "bow", "salute", "clap", "hug", "sit", "point", "flex",
        "ready", "sorry", "goodbye", "sleep", "cry"))),
    ("you", "You", (("dismount", "Dismount"), ("go afk", "AFK"), ("do not disturb", "Do not disturb"),
                    ("time played", "Time played"))),
)
_ON_PHONE = {said: name for _, _, items in BUTTONS for said, name in items}


def buttons(own=()):
    """(pure) The groups the phone shows; own = the player's own commands [(said, does)]."""
    out = [{"id": key, "name": name, "items": [{"id": said, "name": label} for said, label in items]} for key, name, items in BUTTONS]
    if own:
        out.insert(0, {"id": "own", "name": "Your own", "items": [
            {"id": "own:" + said, "name": said[:1].upper() + said[1:], "does": does} for said, does in own]})
    return out


def pressed(what, own=()):
    """(pure) A button's id -> what cf_commands.find would say for it, or None: no such button."""
    import cf_commands
    if what.startswith("own:"):
        for said, does in own:
            if said == what[4:]:
                return "line", does
        return None
    return cf_commands.find(what) if what in _ON_PHONE else None


def clean_line(text):
    """(pure) One chat line: no line breaks or hidden characters, no longer than WoW's chat box."""
    text = "".join(c if c.isprintable() else " " for c in str(text or ""))
    return " ".join(text.split())[:LONGEST_LINE]


def channel_line(channel, text):
    """(pure) The line with its channel in front. One that starts with a / goes as it is."""
    import cf_backbuttons_core as core
    text = clean_line(text)
    if not text or text.startswith("/"):
        return text
    return clean_line(core.CHANNEL_PREFIX.get(channel, "") + text)


def split_line(line):
    """(pure) "/p on my way" -> ("party", "on my way"); other lines -> (None, line)."""
    import cf_backbuttons_core as core
    for key, prefix in core.CHANNEL_PREFIX.items():
        if prefix and line.startswith(prefix):
            return key, line[len(prefix):]
    return None, line


def understood(config, text, channel):
    """(pure) What was said -> {"kind": "window" / "command" / "line" / "none", ...}, the way a talk button takes it.
    config: the Windows app's names (the Deck has core_config for that)."""
    import cf_backbuttons_core as core
    import cf_text
    if not text:
        return {"kind": "none", "why": "nothing"}
    how, digits_, swaps, out_lang, marks = core.write_settings(config)
    command = core.spoken_command(config, text)
    if command and command[0] == "window":
        return {"kind": "window", "what": command[1], "name": command[2]}
    if command:
        return {"kind": "command", "text": command[1], "said": text}
    line = core.route_text(text, channel, out_lang)
    line = cf_text.write_line(line, how, digits_, swaps, out_lang, marks) if line else None
    if not line:
        return {"kind": "none", "why": "cancelled"}
    where, words = split_line(line)
    return {"kind": "line", "channel": where or channel, "text": words}


def known_channel(channel):
    import cf_backbuttons_core as core
    return channel if channel in core.CHANNEL_PREFIX else "default"


def state_of(link):
    """What the phone shows: the game, the buttons, the channels."""
    import cf_backbuttons_core as core
    s = link.host.state()
    return {"t": "state", "pc": link.name, "version": core.VERSION, "wow": s["wow"], "engine": s["engine"],
            "language": s.get("language", ""), "device": s.get("device", "pc"),
            "buttons": buttons(s.get("own") or ()),
            "channels": [{"id": k, "name": n} for k, n, _ in core.CHANNELS]}


def do(host, m):
    """A button or a line -> what to tell the phone. m["n"]: the phone's own number for it, given back."""
    if m["t"] == "press":
        got = pressed(str(m.get("id")), host.state().get("own") or ())
        if got is None:
            why = "That button isn't there any more"
        elif got[0] == "window":
            why = host.window(got[1], got[2])
        else:
            why = host.line(got[1])
    else:
        line = channel_line(m.get("channel"), m.get("text"))
        why = host.line(line) if line else "Nothing to send"
    return {"t": "done", "n": m.get("n")} if why is None else {"t": "sorry", "n": m.get("n"), "why": why, "of": m["t"]}


def heard(host, text, channel, checking):
    """What was said -> what to tell the phone. Not checking first: it's done right away."""
    got = understood(host.config(), text, channel)
    why = None
    if got["kind"] == "window":  # (nothing to check: it only opens)
        why = host.window(got["what"], got["name"])
        got["sent"] = why is None
    elif got["kind"] in ("line", "command") and not checking:
        why = host.line(channel_line(got.get("channel"), got["text"]))
        got["sent"] = why is None
    if why:
        got["why"] = why
    return dict(got, t="heard")


# ---- calling for phones ----
def _callers():
    """[(socket, address to call)], one for each network this device is on."""
    out = []

    def one(own, to):
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        try:
            s.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
            s.bind((own, 0))
            s.setblocking(False)
            out.append((s, to))
        except OSError:
            s.close()

    if sys.platform == "win32":
        try:
            own = sorted({i[4][0] for i in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET)})
        except OSError:
            own = []
        for ip in own:
            if not ip.startswith("127."):
                one(ip, "255.255.255.255")
    else:
        import fcntl
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        for _, name in socket.if_nameindex():
            ask = struct.pack("256s", name.encode()[:15])
            try:
                own = socket.inet_ntoa(fcntl.ioctl(s.fileno(), 0x8915, ask)[20:24])  # SIOCGIFADDR
                to = socket.inet_ntoa(fcntl.ioctl(s.fileno(), 0x8919, ask)[20:24])   # SIOCGIFBRDADDR
            except OSError:
                continue
            if not own.startswith("127.") and to != "0.0.0.0":
                one("", to)
        s.close()
    return out


def device_name():
    return (socket.gethostname() or "PC").split(".")[0][:40]


class Link:
    """Finds the phones, keeps them connected, and passes on what they ask.

    host has (called from this class's own threads):
      state()                    -> {"wow": "front" / "running" / "off", "engine": "ready" / "loading", "own": [(said, does)], "enter": ...}
      line(text)                 -> None, or why it wasn't typed
      window(what, name)         -> None, or why not
      talk_start()               -> None, or why not
      talk_audio(bytes)
      talk_stop(done)            done(text or None) once the words are there
      talk_cancel()
      config()                   -> the settings, under the Windows app's names
      changed()                  something the settings page shows is different"""

    def __init__(self, folder, host, log=lambda text: None, name=None, port=PORT):
        self.folder, self.host, self.log, self.port = folder, host, log, port
        self.name = name or device_name()
        self.lock = threading.RLock()
        self.sessions = {}         # phone id -> Session, the ones that are in
        self.calling = set()       # addresses being tried right now
        self.said = None           # how a typed address is doing, for the screen
        self.pair_until = 0
        self.greeting = None       # the Session that is on its way to that: one at a time, see greet()
        self.asking = None         # the Session whose digits are on the screen
        self.pair_end = None       # how the last "Connect a phone" ended: "done" / "no" / None
        self.stopping = False
        self.wake = threading.Event()
        self.thread = None
        self.data = self._load()
        import cf_web
        self.web = cf_web.Web(self)  # (an iPhone: a page in Safari)

    # -- what's kept: phones.json (an Android phone's secret only as its fingerprint; a page's own, it signs with it) and this PC's key
    def _path(self, name):
        return os.path.join(self.folder, name)

    def _load(self):
        try:
            with open(self._path("phones.json"), encoding="utf-8") as f:
                data = json.load(f)
            phones = [p for p in data["phones"] if isinstance(p.get("id"), str) and isinstance(p.get("secret"), str)]
            web = [p for p in data.get("web") or [] if isinstance(p.get("id"), str) and isinstance(p.get("secret"), str)]
            return {"id": str(data["id"]), "phones": phones, "web": web}
        except (OSError, ValueError, KeyError, TypeError, AttributeError):
            return {"id": secrets.token_hex(8), "phones": [], "web": []}

    def _save(self):
        os.makedirs(self.folder, exist_ok=True)
        tmp = self._path("phones.json.tmp")
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(self.data, f, indent=1)
        os.replace(tmp, self._path("phones.json"))

    def _tls(self):
        """The TLS settings with this PC's key, and the key's fingerprint."""
        with self.lock:
            if not hasattr(self, "_ctx"):
                path = self._path("phone_key.pem")
                for again in (False, True):
                    if again or not os.path.exists(path):
                        os.makedirs(self.folder, exist_ok=True)
                        cert, key = make_certificate()
                        with open(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "w") as f:
                            f.write(cert + key)
                    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
                    ctx.minimum_version = ssl.TLSVersion.TLSv1_2
                    try:
                        ctx.load_cert_chain(path)
                        with open(path) as f:
                            pem = f.read()
                        end = "-----END CERTIFICATE-----"
                        self._print = hashlib.sha256(ssl.PEM_cert_to_DER_cert(pem[:pem.index(end) + len(end)] + "\n")).digest()
                        self._ctx = ctx
                        break
                    except (ssl.SSLError, ValueError, OSError):
                        if again:
                            raise
            return self._ctx, self._print

    # -- for the settings page
    def phones(self):
        """[{"id", "name", "on": connected}]"""
        with self.lock:
            return [{"id": p["id"], "name": p.get("name") or "Phone", "on": p["id"] in self.sessions} for p in self.data["phones"]] + [
                {"id": p["id"], "name": p.get("name") or "iPhone", "on": self.web.is_on(p["id"]), "web": True} for p in self.data["web"]]

    def pairing(self):
        """{"on", "digits", "name", "end"} for the "Connect a phone" page."""
        with self.lock:
            a = self.asking
            return {"on": time.time() < self.pair_until or a is not None, "digits": a.digits if a else None,
                    "name": a.name if a else None, "end": self.pair_end, "said": self.said}

    def pair(self, on=True):
        with self.lock:
            asking, self.asking = self.asking, None
            self.pair_until = time.time() + PAIR_FOR if on else 0
            self.said = None
            if on:
                self.pair_end = None
        if asking:
            asking.close("closed")
        self.web.pair(False)
        self.start()
        self.wake.set()

    def answer(self, yes):
        """The player looked at both numbers."""
        with self.lock:
            asking = self.asking
        if asking:
            asking.answer(yes)

    def pair_web(self):
        """An iPhone or iPad instead: puts up the code for the page. Returns None, or why it can't."""
        import cf_web
        self.pair()
        why = self.web.pair(True)
        if why is None:
            with self.lock:
                self.pair_until = time.time() + cf_web.PAIR_FOR
        return why

    def came_in(self, name):
        """A page used the code (from cf_web)."""
        with self.lock:
            self.pair_until, self.pair_end = 0, "done"
            self._save()
        self.log("web: %s is connected" % name)
        self.host.changed()

    def forget(self, phone_id):
        self.web.forget(phone_id)
        with self.lock:
            self.data["phones"] = [p for p in self.data["phones"] if p["id"] != phone_id]
            self._save()
            s = self.sessions.get(phone_id)
        if s:
            s.send({"t": "forgotten"})
            s.close("removed", soon=True)
        self.host.changed()

    def call(self, address):
        """A typed address (another network, Tailscale...), or several: tried a few times. Returns None, or what's wrong
        with it. How it goes from there is in pairing()["said"]."""
        places = []
        for one in re.split(r"[\s,;]+", address.strip()):
            host, _, port = one.partition(":")
            try:
                socket.inet_aton(host)
                port = int(port or self.port)
                if host.count(".") != 3 or not 0 < port < 65536:
                    raise ValueError
            except (OSError, ValueError):
                return "Type it as the phone shows it, like 192.168.1.20"
            places.append((host, port))
        # (the phone app up to 3.18 also showed the stand-in address of its mobile data, 192.0.0.x: never reachable)
        real = [p for p in places if not p[0].startswith("192.0.0.")]
        if not real:
            return "That one is your phone's mobile data. Type the other address it shows, like 192.168.1.20"
        shown = " and ".join(h for h, _ in real)
        calling = "Calling %s..." % shown
        with self.lock:
            self.said = calling
            if self.pair_until > time.time():  # (don't run out in the middle of it)
                self.pair_until = max(self.pair_until, time.time() + 60)

        def work():
            ends = []
            for _ in range(3):
                with self.lock:
                    if (self.stopping or self.asking or self.said is not calling
                            or any(s.at in real for s in self.sessions.values() if not s.closed)):
                        return
                came = queue.Queue()
                asked = sum(self._try(h, p, wait=5, tell=came.put) for h, p in real)
                for _ in range(asked):
                    try:
                        ends.append(came.get(timeout=12))
                    except queue.Empty:
                        pass
                if "in" in ends:
                    break
                time.sleep(1)
            with self.lock:
                if self.said is not calling:  # (another one was typed since)
                    return
                if "in" in ends:
                    self.said = None
                elif "odd" in ends:
                    self.said = "Your phone answered, but it isn't waiting for this. Leave CF Voice open on Looking for your PC and try again."
                elif "shut" in ends:
                    self.said = "%s is there, but CF Voice isn't open on it. Open it on your phone and try again." % shown
                else:
                    self.said = "Nothing answered at %s. Same Wi-Fi, not the guest one? VPN off on both? CF Voice open on your phone?" % shown

        threading.Thread(target=work, daemon=True).start()
        return None

    # -- life
    def start(self):
        """Runs from the first phone on; before that nothing is sent at all."""
        if self.data["web"] and not self.stopping:
            self.web.start()
        with self.lock:
            if self.stopping or self.thread is not None or not (self.data["phones"] or time.time() < self.pair_until):
                return
            self.thread = threading.Thread(target=self._run, daemon=True)
            self.thread.start()

    def stop(self):
        self.stopping = True
        self.web.stop()
        self.wake.set()
        with self.lock:
            all_ = list(self.sessions.values()) + ([self.asking] if self.asking else [])
        for s in all_:
            s.close("closed")

    def _wanted(self):
        with self.lock:
            return (time.time() < self.pair_until and self.asking is None
                    or any(p["id"] not in self.sessions for p in self.data["phones"]))

    def _run(self):
        callers, made, tries = [], 0, 0
        while not self.stopping:
            if not self._wanted():
                for s, _ in callers:
                    s.close()
                callers, made = [], 0
                self.wake.wait(1.0)
                self.wake.clear()
                continue
            if time.time() - made > 20:  # (Wi-Fi changes, a VPN comes up)
                for s, _ in callers:
                    s.close()
                callers, made = _callers(), time.time()
            pairing = time.time() < self.pair_until and self.asking is None
            call = json.dumps({"cfv": PROTOCOL, "pc": self.data["id"], "pair": int(pairing)}).encode()
            for s, to in callers:
                try:
                    s.sendto(call, (to, self.port))
                except OSError:
                    pass
            # (and where each phone was last time, for networks that keep broadcasts to themselves)
            tries += 1
            if tries % 4 == 1:
                with self.lock:
                    known = [(p["ip"], p.get("port") or self.port) for p in self.data["phones"] if p.get("ip") and p["id"] not in self.sessions]
                for ip, port in known:
                    self._try(ip, port)
            end = time.time() + EVERY
            while not self.stopping and time.time() < end:
                try:
                    ready = select.select([s for s, _ in callers], [], [], 0.25)[0] if callers else time.sleep(0.25) or []
                except (OSError, ValueError):
                    made = 0
                    break
                for s in ready:
                    try:
                        data, (ip, _) = s.recvfrom(2048)
                        got = json.loads(data.decode("utf-8"))
                        port = int(got["port"])
                        phone = str(got["phone"])
                    except (OSError, ValueError, KeyError, TypeError):
                        continue
                    with self.lock:
                        there = phone in self.sessions
                        mine = any(p["id"] == phone for p in self.data["phones"])
                    if not there and (mine or pairing) and 0 < port < 65536:
                        self._try(ip, port)
        for s, _ in callers:
            s.close()

    def _try(self, ip, port, wait=1.5, tell=lambda how: None):
        """True when it's being tried. tell() hears how it went: "in", "odd" (not what we expect), "shut" or "nobody"."""
        with self.lock:
            if (ip, port) in self.calling or any(s.at == (ip, port) for s in self.sessions.values() if not s.closed):
                return False
            self.calling.add((ip, port))

        def work():
            session = None
            try:
                sock = socket.create_connection((ip, port), wait)
                session = Session(self, sock, (ip, port))
                session.greet()
            except (OSError, ValueError, KeyError, ssl.SSLError) as err:
                if session:
                    session.close("no")
                tell("odd" if session else "shut" if isinstance(err, ConnectionRefusedError) else "nobody")
                return
            finally:
                with self.lock:
                    self.calling.discard((ip, port))
            tell("in")
            session.run()

        threading.Thread(target=work, daemon=True).start()
        return True

    def push(self, message=None):
        """The game or the settings changed: every phone gets it."""
        with self.lock:
            sessions = list(self.sessions.values())
        for s in sessions:
            s.send(message) if message else s.tell_state()


class Session:
    """One phone."""

    def __init__(self, link, sock, at):
        self.link, self.at, self.raw = link, at, sock
        self.id = self.name = self.digits = None
        self.out = collections.deque()
        self.lock = threading.Lock()
        self.closed = None
        self.last_state = None
        self.talking = self.checking = False
        self.channel = "default"
        self.phone_yes = self.pc_yes = False
        self.jobs = collections.deque()
        self.job_there = threading.Event()
        sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        sock.settimeout(5)
        ctx, self.print = link._tls()
        self.sock = ctx.wrap_socket(sock, server_side=True)
        self.wake_r, self.wake_w = socket.socketpair()
        self.wake_r.setblocking(False)
        self.wake_w.setblocking(False)

    # -- hello (one thing at a time, 5 s each)
    def _read(self, n):
        got = b""
        while len(got) < n:
            more = self.sock.recv(n - len(got))
            if not more:
                raise OSError("gone")
            got += more
        return got

    def _hear(self):
        kind, size = struct.unpack(">BI", self._read(5))
        if kind != 74 or size > 4096:
            raise ValueError("not ours")
        got = json.loads(self._read(size).decode("utf-8"))
        if not isinstance(got, dict):
            raise ValueError("not ours")
        return got

    def _say(self, message):
        body = json.dumps(message).encode("utf-8")
        self.sock.sendall(struct.pack(">BI", 74, len(body)) + body)

    def greet(self):
        """Who is it? Returns once the phone is in, or its digits are on the screen."""
        link = self.link
        with link.lock:
            # (a phone reached over two networks at once: both used to start, and the two screens showed different digits)
            pairing = time.time() < link.pair_until and link.asking is None and link.greeting is None
            if pairing:
                link.greeting = self
        try:
            self._greet(pairing)
        finally:
            with link.lock:
                if link.greeting is self:
                    link.greeting = None

    def _greet(self, pairing):
        link = self.link
        self._say({"t": "hi", "v": PROTOCOL, "pc": link.data["id"], "name": link.name, "pair": pairing})
        got = self._hear()
        self.id, self.name = str(got["phone"])[:64], clean_line(got.get("name"))[:40] or "Phone"
        if got["t"] == "auth":
            with link.lock:
                known = next((p for p in link.data["phones"] if p["id"] == self.id), None)
            given = hashlib.sha256(str(got["secret"]).encode()).hexdigest()
            if not known or not hmac.compare_digest(known["secret"], given):
                self._say({"t": "forgotten"})  # (removed on this PC)
                raise ValueError("not known")
            self._in(known)
            return
        if got["t"] != "pair" or not pairing:
            raise ValueError("not pairing")
        number = secrets.token_bytes(16)
        self._say({"t": "commit", "commit": commitment(number, self.print)})
        theirs = bytes.fromhex(self._hear()["number"])
        if len(theirs) != 16:
            raise ValueError("number")
        self._say({"t": "number", "number": number.hex()})
        with link.lock:
            if link.asking is not None:
                raise ValueError("another one is being connected")
            self.digits = digits(self.print, number, theirs)
            link.asking = self
        link.log("phone: %s wants to connect" % self.name)
        link.host.changed()

    def answer(self, yes):
        if yes:
            self.pc_yes = True
            self._both()
            return
        self.send({"t": "refused"})
        self.close("no", soon=True)

    def _both(self):
        with self.link.lock:
            if not (self.pc_yes and self.phone_yes) or self.link.asking is not self:
                return
            secret = secrets.token_urlsafe(32)
            known = {"id": self.id, "name": self.name, "secret": hashlib.sha256(secret.encode()).hexdigest()}
            self.link.data["phones"] = [p for p in self.link.data["phones"] if p["id"] != self.id] + [known]
            self.link.asking, self.link.pair_until, self.link.pair_end, self.digits = None, 0, "done", None
        self.send({"t": "paired", "secret": secret})
        self._in(known)

    def _in(self, known):
        with self.link.lock:
            old = self.link.sessions.get(self.id)
            self.link.sessions[self.id] = self
            self.digits = None
            if (known.get("ip"), known.get("port"), known.get("name")) != (self.at[0], self.at[1], self.name) or not known.get("saved"):
                known.update(ip=self.at[0], port=self.at[1], name=self.name, saved=True)
                self.link._save()
        if old and old is not self:
            old.close("again")
        self.link.log("phone: %s is connected" % self.name)
        threading.Thread(target=self._work, daemon=True).start()
        self.tell_state(True)
        self.link.host.changed()

    # -- messages out
    def send(self, message):
        body = json.dumps(message).encode("utf-8")
        with self.lock:
            self.out.append(struct.pack(">BI", 74, len(body)) + body)
        self._poke()

    def _poke(self):
        try:
            self.wake_w.send(b"x")
        except OSError:
            pass

    def tell_state(self, always=False):
        state = state_of(self.link)
        if always or state != self.last_state:
            self.last_state = state
            self.send(state)

    def close(self, why, soon=False):
        """soon: what's waiting to go out goes first."""
        self.closed = self.closed or why
        if soon:
            self.soon = time.time() + 1.0
        else:
            self.soon = 0
        self._poke()

    soon = 0

    # -- life: one thread for the connection (TLS can't read and write at once), one for what the phone asks
    def run(self):
        sock, buf, going = self.sock, bytearray(), b""
        sock.setblocking(False)
        heard, pinged, looked = time.time(), 0, 0
        want_write = False
        try:
            while True:
                now = time.time()
                if self.closed and (now > self.soon or not (going or self.out)):
                    break
                if now - heard > QUIET:
                    self.closed = self.closed or "quiet"
                    break
                if now - pinged > PING:
                    pinged = now
                    self.send({"t": "ping"})
                if self.id in self.link.sessions and now - looked > 1.0:
                    looked = now
                    self.tell_state()
                with self.link.lock:
                    if self.digits and self.link.asking is not self:  # (that page was closed)
                        self.closed = self.closed or "closed"
                # out
                while True:
                    if not going:
                        with self.lock:
                            going = self.out.popleft() if self.out else b""
                    if not going:
                        want_write = False
                        break
                    try:
                        going = going[sock.send(going):]
                    except ssl.SSLWantWriteError:
                        want_write = True
                        break
                    except ssl.SSLWantReadError:
                        break
                # in
                try:
                    data = sock.recv(65536)
                    if not data:
                        self.closed = self.closed or "gone"
                        break
                    heard = time.time()
                    buf += data
                    self._take(buf)
                    continue
                except (ssl.SSLWantReadError, ssl.SSLWantWriteError):
                    pass
                select.select([sock, self.wake_r], [sock] if want_write else [], [], 0.5)
                try:
                    while self.wake_r.recv(4096):
                        pass
                except OSError:
                    pass
        except (OSError, ValueError, KeyError, TypeError) as err:
            self.closed = self.closed or "gone"
            self.link.log("phone: connection ended (%s)" % (err,))
        self._gone()

    def _gone(self):
        self.closed = self.closed or "gone"
        self.job_there.set()
        for s in (self.sock, self.wake_r, self.wake_w):
            try:
                s.close()
            except OSError:
                pass
        with self.link.lock:
            was = self.link.sessions.get(self.id) is self
            if was:
                del self.link.sessions[self.id]
            if self.link.asking is self:
                self.link.asking = None
                self.link.pair_end = "no" if self.closed == "no" else None
        if self.talking:  # (gone in the middle of a word)
            self.talking = False
            self.link.host.talk_cancel()
        if was:
            self.link.log("phone: %s is gone (%s)" % (self.name, self.closed))
        self.link.wake.set()
        if not self.link.stopping:
            self.link.host.changed()

    def _take(self, buf):
        while len(buf) >= 5:
            kind, size = struct.unpack(">BI", bytes(buf[:5]))
            if size > BIGGEST or kind not in (65, 74):
                raise ValueError("not ours")
            if len(buf) < 5 + size:
                return
            body = bytes(buf[5:5 + size])
            del buf[:5 + size]
            if kind == 65:
                if self.talking:
                    self.link.host.talk_audio(body[:len(body) // 2 * 2])
                continue
            got = json.loads(body.decode("utf-8"))
            if not isinstance(got, dict):
                raise ValueError("not ours")
            self._got(got)

    def _got(self, m):
        t = m.get("t")
        if t == "ping":
            return
        if self.link.asking is self or self.link.sessions.get(self.id) is not self:
            # (not in yet: only its yes or no counts)
            if t == "match" and self.link.asking is self:
                self.phone_yes = True
                self._both()
            elif t == "refuse":
                self.closed = "no"
            return
        if t == "talk":
            if self.talking:
                return
            self.channel = known_channel(m.get("channel"))
            self.checking = m.get("check") is not False
            why = self.link.host.talk_start()
            self.talking = why is None
            self.send({"t": "listening"} if why is None else {"t": "sorry", "why": why, "of": "talk"})
        elif t == "talk_end" and self.talking:
            self.talking = False
            channel, checking = self.channel, self.checking
            self.link.host.talk_stop(lambda text: self._job(lambda: self._heard(text, channel, checking)))
        elif t == "talk_cancel" and self.talking:
            self.talking = False
            self.link.host.talk_cancel()
        elif t in ("line", "press"):
            self._job(lambda: self._do(m))

    # -- typing takes a moment, so it has its own thread and keeps its order
    def _job(self, what):
        self.jobs.append(what)
        self.job_there.set()

    def _work(self):
        while not self.closed:
            self.job_there.wait()
            self.job_there.clear()
            while self.jobs and not self.closed:
                try:
                    self.jobs.popleft()()
                except Exception as err:
                    self.link.log("phone: %r" % (err,))
                    self.send({"t": "sorry", "why": "Something went wrong on your PC", "of": "line"})

    def _do(self, m):
        self.send(do(self.link.host, m))

    def _heard(self, text, channel, checking):
        self.send(heard(self.link.host, text, channel, checking))
