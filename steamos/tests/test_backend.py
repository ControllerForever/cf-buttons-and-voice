"""Backend tests that run anywhere (no Deck): python3 tests/test_backend.py"""
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "backend"))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", ".."))
import deck_input as d  # noqa: E402
import cfvoice_service as svc  # noqa: E402


def rep(*btn, l2=0, r2=0):
    r = bytearray(64)
    r[0], r[2] = 1, 9
    for b in btn:
        byte, bit = d.DECK_BUTTONS[b]
        r[byte] |= 1 << bit
    r[44:46] = l2.to_bytes(2, "little")
    r[46:48] = r2.to_bytes(2, "little")
    return bytes(r)


class Input(unittest.TestCase):
    def test_parse(self):
        self.assertEqual(d.parse(rep("L4")), {"L4"})
        self.assertEqual(d.parse(rep("A", "R5", r2=20000)), {"A", "R5", "R2"})
        self.assertEqual(d.parse(rep(l2=10000)), set())
        self.assertIsNone(d.parse(b"\x01\x00\x03" + bytes(61)))
        self.assertIsNone(d.parse(b"\x01\x00\x09"))

    def test_every_button(self):
        for name in d.DECK_BUTTONS:
            self.assertEqual(d.parse(rep(name)), {name}, name)

    def test_combo(self):
        c = d.Combo(["L1", "R1"])
        self.assertIsNone(c.update({"L1"}))
        self.assertEqual(c.update({"L1", "R1"}), "down")
        self.assertIsNone(c.update({"R1"}), "stays on until both are let go")
        self.assertEqual(c.update(set()), "up")
        c = d.Combo(["L4"])
        self.assertEqual(c.update({"L4", "A"}), "down")
        self.assertEqual(c.update({"A"}), "up")
        self.assertIsNone(d.Combo([]).update({"A"}))


class OtherPads(unittest.TestCase):
    """Xbox and other pads (#cf-voice, spiritbearr: LB + D-pad Right worked on the Deck, not on an Xbox pad)."""
    USB = {0, 1, 2, 3, 4, 5, 16, 17}
    BLUETOOTH = {0, 1, 2, 5, 9, 10, 16, 17}

    def state(self, axes, vendor=0x045E, ranges=None):
        return d.PadState(vendor, axes, ranges)

    def test_lb_and_dpad_right(self):
        for axes in (self.USB, self.BLUETOOTH):
            s = self.state(axes)
            s.event(d.EV_KEY, 0x136, 1)
            s.event(d.EV_ABS, 16, 1)
            self.assertEqual(s.held, {"L1", "Right"})
            s.event(d.EV_ABS, 16, 0)
            s.event(d.EV_KEY, 0x136, 0)
            self.assertEqual(s.held, set())

    def test_triggers(self):
        s = self.state(self.USB, ranges={2: (0, 1023), 5: (0, 1023)})
        s.event(d.EV_ABS, 2, 300)
        self.assertEqual(s.held, set())
        s.event(d.EV_ABS, 2, 900)
        self.assertEqual(s.held, {"L2"})
        s = self.state(self.BLUETOOTH, ranges={9: (0, 1023), 10: (0, 1023)})
        s.event(d.EV_ABS, 2, 65535)  # (the right stick there)
        self.assertEqual(s.held, set())
        s.event(d.EV_ABS, 9, 1023)
        self.assertEqual(s.held, {"R2"})

    def test_top_button(self):
        for vendor, name in ((0x045E, "X"), (0x054C, "Y")):
            s = self.state(self.USB, vendor)
            s.event(d.EV_KEY, 0x133, 1)
            self.assertEqual(s.held, {name})

    def test_find_pads(self):
        import tempfile
        pad = "7cdb000000000000 0 0 0 0"
        devices = {"event3": ("045e", "02ea", "Xbox One S Controller", pad, "3003f"),
                   "event4": ("28de", "1205", "Steam Deck", pad, "3003f"),
                   "event5": ("28de", "11ff", "Microsoft X-Box 360 pad 0", pad, "3003f"),
                   "event6": ("046d", "c52b", "Keyboard", "1000000000007 ff9f207ac14057ff", "0")}
        with tempfile.TemporaryDirectory() as root:
            for node, (vendor, product, name, key, ax) in devices.items():
                for part, text in (("id/vendor", vendor), ("id/product", product), ("name", name),
                                   ("capabilities/key", key), ("capabilities/abs", ax)):
                    path = os.path.join(root, node, "device", part)
                    os.makedirs(os.path.dirname(path), exist_ok=True)
                    with open(path, "w") as f:
                        f.write(text + "\n")
            found = d.find_pads(root)
        self.assertEqual([f[0] for f in found], ["event3", "event5"])
        self.assertEqual(found[0][4], self.USB)

    def pad(self, held, steam=False, heard=True):
        class P:
            pass
        p = P()
        p.steam, p.heard, p.state = steam, heard, self.state(self.USB)
        p.state.held = set(held)
        return p

    def test_merge(self):
        xbox, silent = self.pad({"L1"}), self.pad((), heard=False)
        copy = self.pad({"A"}, steam=True)
        self.assertEqual(d.merge({"Right"}, False, [xbox]), {"L1", "Right"})
        self.assertEqual(d.merge((), True, [xbox, copy]), {"L1"}, "Steam's copy is ignored")
        self.assertEqual(d.merge((), True, [copy]), set(), "only the Deck: ignored too")
        self.assertEqual(d.merge((), True, [silent, copy]), {"A"}, "Steam keeps the real pad")
        self.assertEqual(d.merge({"L4"}, False, [silent, copy]), {"L4"}, "a Deck press")

    def test_reader(self):
        """The whole reader on a stand-in device: press, let go, unplug in mid-press, plug in again."""
        import tempfile
        import time
        seen = []
        with tempfile.TemporaryDirectory() as folder:
            node = os.path.join(folder, "event3")
            os.mkfifo(node)
            info = ("event3", 0x045E, 0x02EA, "Xbox", self.USB)
            old, old_deck, old_init = d.find_pads, d.find_deck, d.Pad.__init__.__defaults__
            d.find_pads, d.find_deck = lambda: [info], lambda: None
            d.Pad.__init__.__defaults__ = (folder,)

            def wait(test):
                end = time.time() + 5
                while not test() and time.time() < end:
                    time.sleep(0.01)
                self.assertTrue(test(), seen)

            def send(w, *events):
                os.write(w, b"".join(d.EVENT.pack(0, 0, *e) for e in events + ((0, 0, 0),)))

            # (kept open for writing before the reader looks: an empty fifo reads as unplugged)
            hold = os.open(node, os.O_RDWR)
            r = d.PadReader(lambda h: seen.append(set(h)), lambda t: None)
            try:
                r.start()
                wait(lambda: r.names() == ["Xbox"])
                send(hold, (d.EV_KEY, 0x136, 1))
                send(hold, (d.EV_ABS, 16, 1))
                wait(lambda: seen[-1:] == [{"L1", "Right"}])
                send(hold, (d.EV_ABS, 16, 0), (d.EV_KEY, 0x136, 0))
                wait(lambda: seen[-1:] == [set()])
                send(hold, (d.EV_KEY, 0x136, 1))
                wait(lambda: seen[-1:] == [{"L1"}])
                os.close(hold)
                wait(lambda: seen[-1:] == [set()])
                hold = os.open(node, os.O_RDWR)
                wait(lambda: r.names() == ["Xbox"])
                send(hold, (d.EV_KEY, 0x130, 1))
                wait(lambda: seen[-1:] == [{"A"}])
            finally:
                r.stop()
                r.join(3)
                os.close(hold)
                d.find_pads, d.find_deck = old, old_deck
                d.Pad.__init__.__defaults__ = old_init


class Settings(unittest.TestCase):
    def test_old_settings_move_to_buttons(self):
        old = {"combo": ["L1", "R1"], "channel": "target", "send": True}
        new = svc.migrate(old)
        self.assertEqual(new["buttons"], [{"combo": ["L1", "R1"], "channel": "target"}])
        self.assertTrue(new["send"])
        self.assertEqual(svc.migrate({"buttons": []})["buttons"], [])

    def test_same_settings_as_windows(self):
        for k in ("open_chat", "send", "close", "grace", "always", "sounds", "overlay", "wow_words", "custom_words",
                  "mic", "language", "engine"):
            self.assertIn(k, svc.DEFAULTS)
        self.assertFalse(svc.DEFAULTS["send"])  # (as on Windows)

    def test_biggest_combo_wins(self):
        s = svc.Service.__new__(svc.Service)
        s.cfg = {"enabled": True, "buttons": [{"combo": ["L1"]}, {"combo": ["L1", "R1"]}]}
        s.capture, s.talking, pressed = None, None, []
        s.combos = [d.Combo(["L1"]), d.Combo(["L1", "R1"])]
        s.press = lambda i: (pressed.append(i), setattr(s, "talking", (i, "x", True)))
        s.release = lambda: setattr(s, "talking", None)
        s.on_held({"L1", "R1"})
        self.assertEqual(pressed, [1])


class Feedback310(unittest.TestCase):
    def test_new_settings(self):
        for k in ("style", "digits", "swaps", "translate", "wow_only"):
            self.assertIn(k, svc.DEFAULTS)
        cfg = dict(svc.DEFAULTS, language="en", engine="moonshine-wow", translate="de", style="casual")
        c = svc.core_config(cfg)
        self.assertEqual(svc.core.engine_to_load(c), "canary")
        self.assertEqual(svc.core.write_settings(c)[0], "casual")
        self.assertEqual(svc.core.write_settings(c)[3], "de")

    def test_newer(self):
        self.assertTrue(svc.newer("v3.10", "3.9"))
        self.assertTrue(svc.newer("3.11", "3.10"))
        self.assertFalse(svc.newer("3.10", "3.10"))
        self.assertFalse(svc.newer("v3.9", "3.10"))
        self.assertFalse(svc.newer("", "3.10"))


class PressAgainToSend(unittest.TestCase):
    def service(self, words):
        s = svc.Service.__new__(svc.Service)
        s.cfg = dict(svc.DEFAULTS, enabled=True, buttons=[{"combo": ["L4"]}], sounds=False, wow_only=False)
        s.capture = s.talking = s.pending = None
        s.cancel_until, s.waiting = 0, svc.core.WaitingLine()
        s.combos = [d.Combo(["L4"])]
        s.jobs, s.starts = [], 0

        class Voice:
            def start(self, mic):
                s.starts += 1
                return True

            def stop(self, done):
                done(words.pop(0))

        s.voice = Voice()
        s.do = lambda *jobs: s.jobs.extend(a[0] if k == "keys" else k for k, a in jobs if k != "sleep")
        s.show = s.set_state = lambda *a: None
        return s

    def tap(self, s, button="L4"):
        s.on_held({button})
        s.on_held(set())

    def test_second_press_sends(self):
        s = self.service(["hello", "again"])
        self.tap(s)
        self.assertEqual(s.jobs, ["enter", "paste"])
        self.tap(s)
        self.assertEqual(s.jobs, ["enter", "paste", "enter"])
        self.assertEqual(s.starts, 1)
        self.tap(s)
        self.assertEqual(s.jobs[3:], ["enter", "paste"])

    def test_sent_by_hand(self):
        s = self.service(["hello", "again"])
        self.tap(s)
        self.tap(s, "A")
        self.tap(s)
        self.assertEqual(s.starts, 2)


if __name__ == "__main__":
    unittest.main()
