"""cf_web: the iPhone's page, over real HTTP with a stand-in page."""
import json
import tempfile
import time
import unittest
import urllib.error
import urllib.request

import cf_phone
import cf_web
from test_phone import Host, until


class FakePage:
    def __init__(self, address):
        self.at, self.secret = address.split("/#")
        self.at = "http://127.0.0.1:" + self.at.rsplit(":", 1)[1]
        self.n, self.sid = 0, None

    def raw(self, body, sign):
        r = urllib.request.Request(self.at + "/do", data=body, headers={"X-Sign": sign})
        try:
            with urllib.request.urlopen(r, timeout=15) as got:
                return got.status, json.loads(got.read())
        except urllib.error.HTTPError as err:
            return err.code, json.loads(err.read() or b"{}")

    def ask(self, m, secret=None):
        self.n += 1
        body = json.dumps(dict(m, n=self.n, sid=self.sid)).encode()
        self.last = body, cf_web.signed(secret or self.secret, body)
        return self.raw(*self.last)

    def hi(self, secret=None):
        body = json.dumps({"t": "hi", "k": cf_web.key_id(self.secret), "name": "iPhone"}).encode()
        status, got = self.raw(body, cf_web.signed(secret or self.secret, body))
        self.sid, self.n = got.get("sid"), 0
        return status, got


class Web319(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.host = Host()
        self.link = self.make()

    def make(self):
        link = cf_phone.Link(self.dir.name, self.host, name="My PC", port=1)
        link.web.ports = (0,)  # (any free one)
        return link

    def tearDown(self):
        self.link.stop()
        time.sleep(0.05)
        self.dir.cleanup()

    def connect(self):
        self.assertIsNone(self.link.pair_web())
        page = FakePage(self.link.web.address())
        self.assertEqual(page.hi()[0], 200)
        return page

    def test_connect_press_and_type(self):
        self.link.pair_web()
        page = FakePage(self.link.web.address())
        status, got = page.hi()
        self.assertEqual((status, got["state"]["pc"], got["state"]["wow"]), (200, "My PC", "front"))
        self.assertEqual((self.link.pairing()["on"], self.link.pairing()["end"]), (False, "done"))
        self.assertIsNone(self.link.web.address())  # (the code is used up)
        self.assertEqual([(p["name"], p["on"], p["web"]) for p in self.link.phones()], [("iPhone", True, True)])
        self.assertEqual(page.ask({"t": "line", "channel": "party", "text": " on my\nway "})[1]["t"], "done")
        for what in ("mark skull", "own:mount up", "bags"):
            self.assertEqual(page.ask({"t": "press", "id": what})[1]["t"], "done")
        self.assertEqual(self.host.did, ["/p on my way", "/tm 8", "/cast Pinto", ("OPENALLBAGS", "Bags")])
        self.assertEqual(page.ask({"t": "press", "id": "own:format c"})[1]["t"], "sorry")

    def test_the_keyboards_microphone_knows_the_commands(self):
        page = self.connect()
        for said, does in (("Skull.", "/tm 8"), ("party on my way", "/p On my way"), ("Bags.", ("OPENALLBAGS", "Bags")), ("Mount up.", "/cast Pinto")):
            self.host.did.clear()
            got = page.ask({"t": "said", "channel": "say", "text": said})[1]
            self.assertTrue(got["sent"], got)
            self.assertEqual(self.host.did, [does])
        self.host.wow = "running"
        got = page.ask({"t": "said", "channel": "say", "text": "hello there"})[1]
        self.assertFalse(got["sent"])
        self.assertIn("front", got["why"])

    def test_nobody_else(self):
        page = self.connect()
        self.assertEqual(page.ask({"t": "line", "channel": "say", "text": "no"}, secret="guess")[0], 403)
        self.assertEqual(page.ask({"t": "line", "channel": "say", "text": "once"})[0], 200)
        self.assertEqual(page.raw(*page.last)[0], 403)  # (the same one again)
        self.assertEqual(self.host.did, ["/s once"])
        other = FakePage(page.at + "/#" + "x" * 22)
        self.assertEqual(other.hi()[0], 403)
        self.assertEqual(page.hi(secret="guess")[0], 403)
        for bad in (b"", b"[]", b"{", b'{"t":1}', b"\xff"):
            self.assertIn(page.raw(bad, "x")[0], (400, 401))
        self.assertEqual([cf_web.home(ip) for ip in ("192.168.1.2", "10.0.0.1", "100.80.1.1", "fe80::1%4", "::ffff:192.168.1.2", "8.8.8.8", "::ffff:8.8.8.8", "2600::1")],
                         [True] * 5 + [False] * 3)

    def test_a_change_is_told_and_removing_ends_it(self):
        page = self.connect()
        rev = page.hi()[1]["rev"]
        self.host.wow = "off"
        self.assertEqual(page.ask({"t": "wait", "rev": rev})[1]["state"]["wow"], "off")
        self.link.forget(self.link.phones()[0]["id"])
        self.assertEqual(self.link.phones(), [])
        self.assertIsNone(self.link.web.server)  # (nobody left: nothing listens)

    def test_kept_after_a_restart(self):
        page = self.connect()
        self.link.stop()
        self.link = self.make()
        self.link.start()
        self.assertIsNone(self.link.thread)  # (no Android phone: nobody is called)
        page.at = "http://127.0.0.1:%d" % self.link.web.port
        self.assertEqual(page.hi()[0], 200)
        self.assertTrue(until(lambda: self.link.phones()[0]["on"]))

    def test_nothing_listens_by_itself(self):
        self.link.start()
        self.assertIsNone(self.link.web.server)
        self.link.pair_web()
        self.link.pair(False)  # (the page with the code was closed)
        self.assertIsNone(self.link.web.server)

    def test_address(self):
        self.assertEqual(cf_web.best("192.168.1.5", ["172.20.0.1", "192.168.1.5"]), "192.168.1.5")
        self.assertEqual(cf_web.best("100.80.1.1", ["100.80.1.1", "192.168.1.5", "172.20.0.1"]), "192.168.1.5")  # (a VPN)
        self.assertEqual(len(cf_web.qr("http://192.168.100.200:47511/#" + "x" * 22)), 33)


if __name__ == "__main__":
    unittest.main()
