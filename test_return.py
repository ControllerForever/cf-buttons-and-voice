"""Controller brings WoW back (cf_return)."""
import json
import os
import queue
import tempfile
import types
import unittest

import cf_backbuttons as app
import cf_backbuttons_core as core
import cf_return


class FakeWindows:
    def __init__(self, front, exes, refuse=False):
        self.at, self.exes, self.refuse, self.brought = front, exes, refuse, []

    def front(self):
        return self.at

    def exe(self, hwnd):
        return self.exes[hwnd]

    def wows(self):
        return [h for h, e in self.exes.items() if core.is_wow_exe(e)]

    def bring(self, hwnd):
        self.brought.append(hwnd)
        if not self.refuse:
            self.at = hwnd
        return not self.refuse


EXES = {1: "Discord.exe", 2: "Wow.exe", 3: "chrome.exe", 4: "Wow.exe", 5: "EliteDangerous64.exe"}


class BackToWow(unittest.TestCase):
    def make(self, mode="discord", front=1, exes=EXES, **kw):
        self.t, self.said = 100.0, []
        w = FakeWindows(front, exes, **kw)
        return cf_return.Return(lambda: {"pad_to_wow": mode}, self.said.append, w, lambda: self.t), w

    def go(self, r):
        did = r.wanted()
        if r.thread:
            r.thread.join(2)
        return did

    def test_off_to_start(self):
        r, w = self.make("off")
        self.assertFalse(self.go(r))
        self.assertEqual(w.brought, [])

    def test_from_discord(self):
        r, w = self.make()
        self.assertTrue(self.go(r))
        self.assertEqual(w.at, 2)

    def test_where_from(self):
        for mode, front, want in (("discord", 3, False), ("browser", 3, True), ("browser", 1, True),
                                  ("browser", 5, False), ("any", 5, True), ("any", 2, False)):
            r, w = self.make(mode, front)
            self.assertEqual(self.go(r), want, (mode, front))

    def test_the_wow_played_last(self):
        r, w = self.make(front=4)
        self.go(r)
        w.at = 1
        self.go(r)
        self.assertEqual(w.at, 4)

    def test_that_wow_was_closed(self):
        r, w = self.make(front=4)
        self.go(r)
        w.at, w.exes = 1, {1: "Discord.exe", 2: "Wow.exe"}
        self.go(r)
        self.assertEqual(w.at, 2)

    def test_no_wow(self):
        r, w = self.make(exes={1: "Discord.exe"})
        self.go(r)
        self.assertEqual((w.brought, self.said), ([], []))

    def test_refused_says_so_and_waits(self):
        r, w = self.make(refuse=True)
        self.go(r)
        self.assertEqual(len(self.said), 1)
        self.assertFalse(self.go(r))
        self.t += 2
        self.assertTrue(self.go(r))

    def test_a_leaning_stick(self):
        p = cf_return.Push()
        self.assertFalse(any(p.moved(1, "leftx", v) for v in (0.1, 0.25, 0.4, 0.55, 0.4)))
        self.assertTrue(p.moved(1, "leftx", -0.9))
        self.assertFalse(p.moved(1, "leftx", -1.0), "held: only once")
        self.assertFalse(p.moved(1, "leftx", -0.5))
        self.assertFalse(p.moved(1, "leftx", -0.9), "not back in the middle yet")
        p.moved(1, "leftx", 0.0)
        self.assertTrue(p.moved(1, "leftx", 0.7))

    def test_settings(self):
        p = os.path.join(tempfile.mkdtemp(), "config.json")
        for raw, want in (({}, "off"), ({"pad_to_wow": "browser"}, "browser"), ({"pad_to_wow": 1}, "off")):
            with open(p, "w") as f:
                json.dump(raw, f)
            self.assertEqual(core.load_config(p)["pad_to_wow"], want)


class ThroughTheApp(unittest.TestCase):
    """The same, by the events a controller really sends."""

    def setUp(self):
        d = tempfile.mkdtemp()
        p = os.path.join(d, "config.json")
        with open(p, "w") as f:
            json.dump({"pad_to_wow": "discord",
                       "buttons": [{"guid": "g", "device": "Pad", "button": 9, "key": "F13", "name": "L4"}],
                       "talks": [{"guid": "g", "device": "Pad", "button": 8, "label": "R4"}]}, f)
        self.pads = app.Pads(core.load_config(p), lambda k, d: None)
        self.pads.voice = types.SimpleNamespace(held=False)
        self.talked = []
        self.pads.talk = lambda *a: self.talked.append(a)
        self.w = self.pads.back_to_wow.windows = FakeWindows(1, EXES)
        self.pads.devices[7] = {"guid": "g", "name": "Pad", "by_index": {0: "a", 5: "guide"}, "joy": None,
                                "axes": {"leftx": 0, "lefttrigger": 4}, "buttons": 12, "lt": False, "rt": False}
        self.pg = types.SimpleNamespace(**{n: n for n in (
            "JOYDEVICEADDED", "JOYDEVICEREMOVED", "JOYAXISMOTION", "JOYHATMOTION", "JOYBUTTONDOWN", "JOYBUTTONUP")})

    def send(self, kind, **kw):
        self.pads.handle(self.pg, None, types.SimpleNamespace(type=kind, instance_id=7, **kw))
        t = self.pads.back_to_wow.thread
        if t:
            t.join(2)
        return self.w.at == 2

    def test_stick(self):
        self.assertTrue(self.send("JOYAXISMOTION", axis=0, value=0.9))

    def test_button_and_dpad(self):
        self.assertTrue(self.send("JOYBUTTONDOWN", button=0))
        self.w.at, self.pads.back_to_wow.next = 1, 0
        self.assertTrue(self.send("JOYHATMOTION", hat=0, value=(0, 1)))

    def test_what_does_not(self):
        for kind, kw in (("JOYAXISMOTION", {"axis": 4, "value": 1.0}), ("JOYBUTTONDOWN", {"button": 9}),
                         ("JOYBUTTONDOWN", {"button": 8}), ("JOYAXISMOTION", {"axis": 4, "value": -1.0}),
                         ("JOYBUTTONDOWN", {"button": 8}), ("JOYBUTTONDOWN", {"button": 5}), ("JOYBUTTONUP", {"button": 0})):
            self.assertFalse(self.send(kind, **kw), (kind, kw))
        self.assertEqual(len(self.talked), 1)

    def test_not_while_talking_asleep_or_learning(self):
        self.pads.voice.held = True
        self.assertFalse(self.send("JOYAXISMOTION", axis=0, value=0.9))
        self.pads.voice.held, self.pads.asleep = False, True
        self.assertFalse(self.send("JOYAXISMOTION", axis=0, value=0.9))
        self.assertFalse(self.send("JOYBUTTONDOWN", button=0))
        self.pads.asleep, self.pads.learning = False, "talk"
        self.assertFalse(self.send("JOYAXISMOTION", axis=0, value=0.9))


if __name__ == "__main__":
    unittest.main()
