"""CF Voice on a phone (3.17): the PC's half, with a stand-in phone on this PC (127.0.0.1)."""
import hashlib
import json
import os
import secrets
import socket
import ssl
import struct
import tempfile
import threading
import time
import unittest

import cf_backbuttons_core as core
import cf_phone


class Host:
    """The game's side: writes down what it was asked."""

    def __init__(self):
        self.did, self.sound, self.words, self.busy, self.wow = [], b"", "party on my way", None, "front"
        self.conf = {"talk_language": "en", "talk_own_commands": ["mount up = /cast Pinto"], "talk_digits": True, "talk_marks": True}

    def config(self):
        return self.conf

    def state(self):
        import cf_commands
        return {"wow": self.wow, "engine": "ready", "own": cf_commands.parse_custom(self.conf["talk_own_commands"])}

    def line(self, text):
        if self.wow != "front":
            return "WoW isn't in front on your PC"
        self.did.append(text)

    def window(self, what, name):
        self.did.append((what, name))

    def talk_start(self):
        self.did.append("listen")
        return self.busy

    def talk_audio(self, sound):
        self.sound += sound

    def talk_stop(self, done):
        threading.Thread(target=done, args=(self.words,)).start()

    def talk_cancel(self):
        self.did.append("dropped")

    def changed(self):
        pass


class FakePhone:
    """Listens like the app does. The PC's TLS, checked by its fingerprint."""

    def __init__(self, who="phone1", port=0):
        self.who, self.known, self.secret = who, None, None
        self.server = socket.create_server(("127.0.0.1", port))
        self.port = self.server.getsockname()[1]
        self.sock = None

    def accept(self, name="Pixel", wrong=False, meddle=False):
        """One call from the PC, up to being in, or to the six digits. Returns them, or what the PC said."""
        self.server.settimeout(8)
        raw, _ = self.server.accept()
        raw.settimeout(8)
        ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
        ctx.check_hostname, ctx.verify_mode = False, ssl.CERT_NONE
        self.sock = ctx.wrap_socket(raw)
        print_ = hashlib.sha256(self.sock.getpeercert(True)).digest()
        hi = self.hear("hi")
        self.pc = hi
        if self.known == (hi["pc"], print_):
            self.say({"t": "auth", "phone": self.who, "name": name, "secret": "guess" if wrong else self.secret})
            return self.hear()
        if not hi["pair"]:
            self.sock.close()
            return None
        self.say({"t": "pair", "phone": self.who, "name": name})
        commit = self.hear("commit")["commit"]
        mine = secrets.token_bytes(16)
        self.say({"t": "number", "number": mine.hex()})
        number = bytes.fromhex(self.hear("number")["number"])
        assert cf_phone.commitment(number, print_) == commit
        self.now = (hi["pc"], print_)
        return cf_phone.digits(print_, number, mine)

    def yes(self):
        self.say({"t": "match"})

    def paired(self):
        self.secret = self.hear("paired")["secret"]
        self.known = self.now

    def say(self, message, kind=74):
        body = message if kind == 65 else json.dumps(message).encode()
        self.sock.sendall(struct.pack(">BI", kind, len(body)) + body)

    def hear(self, want=None):
        while True:
            kind, size = struct.unpack(">BI", self._n(5))
            got = json.loads(self._n(size))
            if want is None and got["t"] not in ("ping",) or got["t"] == want:
                return got

    def _n(self, n):
        got = b""
        while len(got) < n:
            more = self.sock.recv(n - len(got))
            if not more:
                raise EOFError
            got += more
        return got

    def close(self):
        for s in (self.sock, self.server):
            if s:
                s.close()


def until(check, seconds=5):
    end = time.time() + seconds
    while time.time() < end:
        if check():
            return True
        time.sleep(0.02)
    return False


class Phone317(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.host, self.phone = Host(), FakePhone()
        self.link = cf_phone.Link(self.dir.name, self.host, name="My PC", port=self.phone.port)

    def tearDown(self):
        self.link.stop()
        self.phone.close()
        time.sleep(0.05)
        self.dir.cleanup()

    def connect(self):
        self.link.pair()
        self.assertIsNone(self.link.call("127.0.0.1"))
        digits = self.phone.accept()
        self.assertTrue(until(lambda: self.link.pairing()["digits"]))
        self.assertEqual(self.link.pairing()["digits"], digits)
        self.assertRegex(digits, r"^\d{6}$")
        self.phone.yes()
        self.link.answer(True)
        self.phone.paired()
        return self.phone.hear("state")

    def test_connect_talk_and_type(self):
        state = self.connect()
        self.assertEqual((state["pc"], state["wow"], state["engine"]), ("My PC", "front", "ready"))
        self.assertEqual(self.link.phones(), [{"id": "phone1", "name": "Pixel", "on": True}])
        self.assertEqual(self.link.pairing(), {"on": False, "digits": None, "name": None, "end": "done", "said": None})
        self.assertEqual(state["buttons"][0]["items"][0]["id"], "own:mount up")
        p = self.phone
        # a line, a button, an own command, a window
        p.say({"t": "line", "n": 1, "channel": "party", "text": " on my\nway "})
        self.assertEqual(p.hear("done")["n"], 1)
        for i, what in enumerate(("mark skull", "own:mount up", "bags"), 2):
            p.say({"t": "press", "n": i, "id": what})
            self.assertEqual(p.hear("done")["n"], i)
        self.assertEqual(self.host.did, ["/p on my way", "/tm 8", "/cast Pinto", ("OPENALLBAGS", "Bags")])
        # one that isn't on the phone's own list does nothing
        p.say({"t": "press", "n": 9, "id": "own:format c"})
        self.assertEqual(p.hear("sorry")["n"], 9)
        p.say({"t": "press", "n": 9, "id": "reload ui"})
        self.assertEqual(p.hear("sorry")["n"], 9)
        # talking: checked on the phone first
        self.host.did.clear()
        p.say({"t": "talk", "channel": "say", "check": True})
        p.hear("listening")
        for _ in range(5):
            p.say(b"\1\2" * 800, 65)
        p.say({"t": "talk_end"})
        got = p.hear("heard")
        self.assertEqual((got["kind"], got["channel"], got["text"], "sent" in got), ("line", "party", "On my way", False))
        self.assertEqual(self.host.sound, b"\1\2" * 4000)
        self.assertEqual(self.host.did, ["listen"])
        # and right away
        p.say({"t": "talk", "channel": "say", "check": False})
        p.hear("listening")
        p.say({"t": "talk_end"})
        self.assertTrue(p.hear("heard")["sent"])
        self.assertEqual(self.host.did, ["listen", "listen", "/p On my way"])
        # WoW behind another window: said so
        self.host.wow = "running"
        p.say({"t": "line", "n": 5, "channel": "default", "text": "hi"})
        self.assertIn("front", p.hear("sorry")["why"])
        self.assertEqual(p.hear("state")["wow"], "running")

    def test_comes_back_by_itself_and_can_be_removed(self):
        self.connect()
        self.phone.sock.close()
        self.assertTrue(until(lambda: not self.link.phones()[0]["on"]))
        self.assertEqual(self.phone.accept()["t"], "state")  # (called where it was last time)
        # the app starts again: it knows the phone from its file
        self.link.stop()
        self.link = cf_phone.Link(self.dir.name, self.host, port=self.phone.port)
        self.link.start()
        self.assertEqual(self.phone.accept()["t"], "state")
        self.link.forget("phone1")
        self.phone.hear("forgotten")
        self.assertEqual(self.link.phones(), [])
        self.link.pair()
        self.link.call("127.0.0.1")
        self.assertEqual(self.phone.accept()["t"], "forgotten")  # (its old secret is worth nothing)

    def test_a_stranger_stays_out(self):
        self.connect()
        self.phone.sock.close()
        self.assertEqual(self.phone.accept(wrong=True)["t"], "forgotten")
        self.assertRaises((EOFError, OSError), self.phone.hear, "state")
        self.assertFalse(self.link.phones()[0]["on"])
        # an unknown phone while nothing is being connected
        other = FakePhone("stranger")
        try:
            self.link.call("127.0.0.1:%d" % other.port)
            self.assertIsNone(other.accept())
        finally:
            other.close()
        self.assertEqual(len(self.link.phones()), 1)

    def test_no_is_no(self):
        for who in ("pc", "phone"):
            self.link.pair()
            self.link.call("127.0.0.1")
            self.phone.accept()
            self.assertTrue(until(lambda: self.link.pairing()["digits"]))
            if who == "pc":
                self.phone.yes()
                self.link.answer(False)
                self.phone.hear("refused")
            else:
                self.link.answer(True)
                self.phone.say({"t": "refuse"})
            self.assertTrue(until(lambda: self.link.pairing()["digits"] is None))
            self.link.pair(False)
            self.phone.sock.close()
            self.assertEqual(self.link.phones(), [])

    def test_before_the_yes_nothing_works(self):
        self.link.pair()
        self.link.call("127.0.0.1")
        self.phone.accept()
        self.phone.say({"t": "line", "n": 1, "channel": "say", "text": "too early"})
        self.phone.say({"t": "talk"})
        self.phone.yes()  # (only the phone's own yes)
        time.sleep(0.4)
        self.assertEqual((self.host.did, self.link.phones()), ([], []))

    def test_gone_in_the_middle_of_a_word(self):
        self.connect()
        self.phone.say({"t": "talk"})
        self.phone.hear("listening")
        self.phone.sock.close()
        self.assertTrue(until(lambda: "dropped" in self.host.did))

    def test_garbage(self):
        self.connect()
        self.phone.sock.sendall(b"\xff" * 64)
        self.assertTrue(until(lambda: not self.link.phones()[0]["on"]))

    def test_nothing_is_sent_before_the_first_phone(self):
        self.link.start()
        self.assertIsNone(self.link.thread)

    def test_the_call_reaches_the_network(self):
        got = [to for _, to in cf_phone._callers()]
        self.assertTrue(got)

    def test_lines(self):
        self.assertEqual(cf_phone.channel_line("party", "/invite Bob"), "/invite Bob")
        self.assertEqual(cf_phone.channel_line("raid", "a\u202eb\x00c"), "/raid a b c")
        self.assertEqual(len(cf_phone.channel_line("say", "x" * 400)), 255)
        self.assertEqual(cf_phone.split_line("/cfchat hi"), ("group", "hi"))
        self.assertEqual(cf_phone.split_line("hi"), (None, "hi"))
        c = Host().conf
        self.assertEqual(cf_phone.understood(c, "cancel", "say")["kind"], "none")
        self.assertEqual(cf_phone.understood(c, "invite", "say"), {"kind": "command", "text": "/invite", "said": "invite"})
        self.assertEqual(cf_phone.understood(c, "bags", "say")["name"], "Bags")

    def test_every_button_does_something(self):
        for _, _, items in cf_phone.BUTTONS:
            for said, _ in items:
                self.assertIsNotNone(cf_phone.pressed(said), said)

    def test_address(self):
        for bad in ("", "abc", "1.2.3", "1.2.3.4:x"):
            self.assertIn("192.168", self.link.call(bad))
        self.assertIn("mobile data", self.link.call("192.0.0.4"))
        self.assertIsNone(self.link.pairing()["said"])

    def test_one_at_a_time_gets_to_the_digits(self):
        self.link.pair()
        said = []
        a, b = (cf_phone.Session.__new__(cf_phone.Session) for _ in range(2))
        for s in (a, b):
            s.link = self.link
        b._greet = said.append
        a._greet = lambda pairing: (said.append(pairing), b.greet())
        a.greet()
        self.assertEqual(said, [True, False])
        b.greet()
        self.assertEqual(said, [True, False, True])

    def test_a_typed_address_says_how_it_went(self):
        s = socket.socket()
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
        s.close()  # (nobody listens there now)
        self.link.pair()
        self.assertIsNone(self.link.call("192.0.0.4 127.0.0.1:%d" % port))  # (both lines at once is fine)
        self.assertEqual(self.link.pairing()["said"], "Calling 127.0.0.1...")
        until(lambda: "Calling" not in (self.link.pairing()["said"] or ""), 25)
        said = self.link.pairing()["said"]
        self.assertTrue("isn't open on it" in said or "Nothing answered" in said, said)
        self.link.pair()
        self.assertIsNone(self.link.pairing()["said"])


class PhoneIsTheMicrophone317(unittest.TestCase):
    def make(self):
        import cf_voice
        v = cf_voice.Voice(lambda t: None, lambda t, s: None)

        class Engine:
            name, kind = "test", "whisper"

            def prompt(self, *a):
                return None, None

            def recognize(self, audio, *a):
                self.got = audio
                return "hello there"

        v.model = Engine()
        return v

    def test_the_phones_sound_becomes_text(self):
        import numpy as np
        v, got = self.make(), []
        opened = []
        v._open = lambda mic: opened.append(mic)
        self.assertTrue(v.start(remote=True))
        self.assertFalse(v.start("mic"))  # (one at a time)
        tone = (np.sin(np.arange(16000) / 10) * 8000).astype("<i2")
        for i in range(0, 16000, 1600):
            v.feed(tone[i:i + 1600].tobytes())
        v.started -= 1
        v.stop(got.append)
        self.assertTrue(until(lambda: got))
        self.assertEqual(got, ["hello there"])
        self.assertEqual((v.model.got.size, opened, v.held), (16000, [], False))
        # and the PC's own microphone works as before
        v.rate = 48000
        self.assertTrue(v.start("mic"))
        self.assertEqual(opened, ["mic"])
        self.assertFalse(v.remote)

    def test_dropped(self):
        v = self.make()
        v.start(remote=True)
        v.feed(b"\0\0" * 1600)
        v.drop()
        self.assertEqual((v.held, v.chunks), (False, []))


if __name__ == "__main__":
    unittest.main()
