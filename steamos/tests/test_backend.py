"""Backend tests that run anywhere (no Deck): python3 tests/test_backend.py"""
import os
import sys
import time
import unittest
from unittest import mock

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
            old, old_deck, old_init = d.find_pads, d.find_hid, d.Pad.__init__.__defaults__
            d.find_pads, d.find_hid = lambda: [info], lambda: []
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
                d.find_pads, d.find_hid = old, old_deck
                d.Pad.__init__.__defaults__ = old_init


class Handheld3123(unittest.TestCase):
    """3.12.3 (ultanor: ROG Ally with SteamOS, Steam Controller): pads that sit behind hidraw."""

    def test_which_devices(self):
        import tempfile
        devices = {"hidraw0": ("0003:000028DE:00001205", "Valve Software Steam Controller", "usb-0000:04:00.4-3/input0"),
                   "hidraw1": ("0003:000028DE:00001205", "Valve Software Steam Controller", "usb-0000:04:00.4-3/input2"),
                   "hidraw2": ("0003:000028DE:000012FD", "ROG Ally Controller", ""),
                   "hidraw3": ("0003:00000B05:00001ABE", "ASUS N-KEY Device", "usb-0000:08:00.3-2/input2"),
                   "hidraw4": ("0003:000028DE:00001304", "Valve Puck", "usb-1/input2"),
                   "hidraw5": ("0003:000028DE:00001102", "Valve Steam Controller", "usb-2/input2")}
        with tempfile.TemporaryDirectory() as root:
            for node, (hid, name, phys) in devices.items():
                os.makedirs(os.path.join(root, node, "device"))
                with open(os.path.join(root, node, "device", "uevent"), "w") as f:
                    f.write("DRIVER=x\nHID_ID=%s\nHID_NAME=%s\nHID_PHYS=%s\nHID_UNIQ=1\n" % (hid, name, phys))
            self.assertEqual(d.find_hid(root), [("hidraw1", "deck", "Steam Deck"), ("hidraw2", "handheld", "ROG Ally Controller"),
                                                ("hidraw4", "new", "Steam Controller"), ("hidraw5", "old", "Steam Controller")])

    def test_steam_controllers(self):
        for name, (byte, bit) in d.OLD_BUTTONS.items():
            r = bytearray(64)
            r[0], r[2], r[byte] = 1, 1, 1 << bit
            self.assertEqual(d.parse_old(r), {name})
        r = bytearray(64)
        r[0], r[2], r[11] = 1, 1, 200
        self.assertEqual(d.parse_old(r), {"L2"})
        self.assertIsNone(d.parse_old(rep("A")))
        for kind in (0x42, 0x45, 0x47):
            for name, bit in d.NEW_BUTTONS.items():
                self.assertEqual(d.parse_new(bytes([kind, 9]) + (1 << bit).to_bytes(4, "little") + bytes(48)), {name})
        self.assertEqual(d.parse_new(bytes([0x42, 9]) + bytes(4) + (0).to_bytes(2, "little") + (30000).to_bytes(2, "little") + bytes(44)), {"R2"})
        self.assertIsNone(d.parse_new(bytes([0x43]) + bytes(20)))

    def test_ally(self):
        """The whole reader as on the Ally: the real pad says nothing, the pretend Deck pad does, Steam copies it."""
        import tempfile
        import time
        seen = []
        with tempfile.TemporaryDirectory() as folder:
            for n in ("event3", "event4", "hidraw2"):
                os.mkfifo(os.path.join(folder, n))
            keep = {n: os.open(os.path.join(folder, n), os.O_RDWR) for n in ("event3", "event4", "hidraw2")}
            axes = OtherPads.USB
            was = d.find_pads, d.find_hid, d.Pad.__init__.__defaults__, d.HidPad.__init__.__defaults__
            d.find_pads = lambda: [("event3", 0x045E, 0x028E, "Microsoft X-Box 360 pad", axes),
                                   ("event4", 0x28DE, 0x11FF, "Microsoft X-Box 360 pad 0", axes)]
            d.find_hid = lambda: [("hidraw2", "handheld", "ROG Ally Controller")]
            d.Pad.__init__.__defaults__ = d.HidPad.__init__.__defaults__ = (folder,)
            r = d.PadReader(lambda h: seen.append(set(h)), lambda t: None)

            def wait(test):
                end = time.time() + 5
                while not test() and time.time() < end:
                    time.sleep(0.01)
                self.assertTrue(test(), seen)
            try:
                r.start()
                wait(lambda: len(r.pads) == 2 and len(r.hids) == 1)
                self.assertEqual(r.names(), ["ROG Ally Controller"])
                os.write(keep["hidraw2"], rep("R1", r2=30000))
                wait(lambda: seen[-1:] == [{"R1", "R2"}])
                os.write(keep["hidraw2"], rep("L4"))
                wait(lambda: seen[-1:] == [{"L4"}])
                os.write(keep["hidraw2"], rep())
                wait(lambda: seen[-1:] == [set()])
                time.sleep(0.6)
                os.write(keep["event4"], d.EVENT.pack(0, 0, d.EV_KEY, 0x130, 1) + d.EVENT.pack(0, 0, 0, 0, 0))
                time.sleep(0.4)
                self.assertEqual(seen[-1], set(), "Steam's copy stays out")
            finally:
                r.stop()
                r.join(3)
                for fd in keep.values():
                    os.close(fd)
                d.find_pads, d.find_hid, d.Pad.__init__.__defaults__, d.HidPad.__init__.__defaults__ = was

    def learner(self, down=()):
        s = svc.Service.__new__(svc.Service)
        s.cfg, s.out, s.states = dict(svc.DEFAULTS, buttons=[]), [], []
        s.emit, s.set_state = lambda *a: s.out.append(a), lambda *a: s.states.append(a)
        s.save = s.rebuild_combos = lambda: None
        s.ready = lambda: True

        class R:
            last = set(down)
            names = staticmethod(lambda: ["ROG Ally Controller"])
        s.reader, s.capture = R(), None
        s.start_capture()
        return s

    def test_learning(self):
        import time
        s = self.learner({"A"})       # (A pressed "+ Add talk button" and is still down)
        s.on_held({"A", "L1"}); time.sleep(0.4); s.on_held(set())
        s.on_held({"B"}); s.on_held(set())  # (B closes the menu)
        self.assertEqual(s.cfg["buttons"], [])
        s.on_held({"R1"}); s.on_held({"R1", "R2"}); time.sleep(0.4); s.on_held({"R1"}); s.on_held(set())
        self.assertEqual(s.cfg["buttons"], [{"combo": ["R1", "R2"], "channel": "group"}])
        self.assertIn("R1 + R2", s.out[-1][1])
        n = len(s.out)
        s._capture_timeout(s.capture_run)
        self.assertEqual(len(s.out), n, "learned: no complaint later")

    def test_nothing_came(self):
        s = self.learner()
        s._capture_timeout(0)
        self.assertIsNotNone(s.capture, "an older try's timer")
        s._capture_timeout(s.capture_run)
        self.assertIn("ROG Ally Controller", s.out[-1][1])
        self.assertIsNone(s.capture)


class Settings(unittest.TestCase):
    def test_old_settings_move_to_buttons(self):
        old = {"combo": ["L1", "R1"], "channel": "target", "send": True}
        new = svc.migrate(old)
        self.assertEqual(new["buttons"], [{"combo": ["L1", "R1"], "channel": "target"}])
        self.assertTrue(new["send"])
        self.assertEqual(svc.migrate({"buttons": []})["buttons"], [])

    def test_old_sound_switch(self):
        self.assertEqual(svc.migrate({"sounds": False})["volume"], "off")
        self.assertEqual(svc.migrate({"sounds": True})["volume"], "normal")
        self.assertEqual(svc.migrate({"volume": "loud", "sounds": False})["volume"], "loud")

    def test_same_settings_as_windows(self):
        for k in ("open_chat", "send", "close", "grace", "always", "volume", "overlay", "wow_words", "custom_words",
                  "mic", "language", "engine"):
            self.assertIn(k, svc.DEFAULTS)
        self.assertFalse(svc.DEFAULTS["send"])  # (as on Windows)

    def test_biggest_combo_wins(self):
        s = svc.Service.__new__(svc.Service)
        s.cfg = {"enabled": True, "buttons": [{"combo": ["L1"]}, {"combo": ["L1", "R1"]}]}
        s.capture, s.talking, pressed = None, None, []
        s.combos = [d.Combo(["L1"]), d.Combo(["L1", "R1"])]
        s.latch = svc.core.Latch()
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
        s.cfg = dict(svc.DEFAULTS, enabled=True, buttons=[{"combo": ["L4"]}], volume="off", wow_only=False, close=False)
        s.capture = s.talking = s.pending = None
        s.cf_voice = mock.Mock()
        s.cancel_until, s.waiting, s.tap_or_hold = 0, svc.core.WaitingLine(), svc.core.TapOrHold()
        s.latch = svc.core.Latch()
        s.combos = [d.Combo(["L4"])]
        s.jobs, s.starts = [], 0

        class Voice:
            def start(self, mic):
                s.starts += 1
                return True

            def stop(self, done):
                done(words.pop(0))

            cancel = mock.Mock()

        s.voice = Voice()
        names = {("open",): "enter", ("close",): "escape"}  # ("words" only does something without a / key)
        s.do = lambda *jobs: s.jobs.extend(a[0] if k == "keys" else names.get(a, "erase") if k == "chat" else k
                                           for k, a in jobs if k != "sleep" and a != ("words",))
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

    def test_press_once_to_start_again_to_stop(self):
        s = self.service(["hello", "again"])
        s.cfg.update(toggle=True)
        self.tap(s)
        self.assertEqual((s.jobs, s.starts), (["enter"], 1))  # (still listening)
        self.tap(s)
        self.assertEqual((s.jobs, s.talking), (["enter", "paste"], None))
        self.tap(s)
        self.assertEqual((s.jobs[2:], s.starts), (["enter"], 1))  # (sends the waiting line)
        self.tap(s)
        self.tap(s, "B")
        self.assertEqual((s.jobs[3:], s.talking, s.voice.cancel.call_count), (["enter"], None, 1))
        self.tap(s)
        self.assertEqual(s.starts, 3)

    def test_press_once_with_a_combo(self):
        s = self.service(["hello"])
        s.cfg.update(toggle=True, buttons=[{"combo": ["L1"]}, {"combo": ["L1", "R1"]}])
        s.combos = [d.Combo(["L1"]), d.Combo(["L1", "R1"])]
        s.on_held({"L1"})
        s.on_held({"L1", "R1"})  # (the rest of one press, not a second one)
        self.assertEqual((s.jobs, s.starts), (["enter"], 1))
        s.on_held(set())
        s.on_held({"L1"})
        self.assertEqual(s.jobs, ["enter", "paste"])

    def test_press_once_forgotten(self):
        s = self.service(["hello"])
        s.cfg.update(toggle=True)
        s.latch.LIMIT = 0.05
        with mock.patch.dict(sys.modules, deck_inject=mock.Mock(wow_in_front=lambda: True)):
            self.tap(s)
            time.sleep(0.3)
        self.assertEqual((s.jobs, s.talking, s.voice.cancel.call_count), (["enter", "escape"], None, 1))

    def test_sent_by_hand(self):
        s = self.service(["hello", "again"])
        self.tap(s)
        self.tap(s, "A")
        self.tap(s)
        self.assertEqual(s.starts, 2)

    def test_b_deletes_the_line(self):
        s = self.service(["hello", "again"])
        s.on_held({"B"})  # (no line: B is only B)
        s.on_held(set())
        self.tap(s)
        s.on_held({"R2", "B"})  # (a spell: the line stays)
        s.on_held(set())
        self.assertEqual(s.jobs, ["enter", "paste"])
        self.tap(s, "B")
        self.assertEqual(s.jobs, ["enter", "paste", "erase"])
        self.tap(s)
        self.assertEqual((s.starts, s.jobs[3:]), (2, ["enter", "paste"]))

    def test_hold_deletes_the_line(self):
        s = self.service(["hello", "again"])
        s.tap_or_hold.HOLD = 0.05
        self.tap(s)
        s.on_held({"L4"})
        time.sleep(0.3)
        self.assertEqual(s.jobs, ["enter", "paste", "erase"], "gone while still held")
        s.on_held(set())
        self.assertEqual((s.jobs[3:], s.starts), ([], 1))
        self.tap(s)
        self.assertEqual((s.jobs[3:], s.starts), (["enter", "paste"], 2))

    def test_tap_deletes_before_sending(self):
        s = self.service(["hello"])
        s.cfg.update(send=True, grace=5)
        self.tap(s)
        self.tap(s)
        self.assertEqual(s.jobs, ["enter", "paste", "erase"])
        self.assertIsNone(s.pending)


class VoiceCommands314(unittest.TestCase):
    """3.14: "invite" runs /invite, "bags" presses WoW's own key (as on Windows)."""

    def worker(self, said, **cfg):
        import types
        w = svc.Service.__new__(svc.Service) if hasattr(svc, "Service") else None
        cls = type(w) if w is not None else next(c for c in vars(svc).values() if isinstance(c, type) and hasattr(c, "open_window"))
        w = cls.__new__(cls)
        w.cfg = dict(svc.DEFAULTS, **cfg)
        w.jobs, w.talking, w.pending, w.cancel_until, w.last_line = [], (0, "group", True), None, 0, ""
        w.do = lambda *j: w.jobs.extend(j)
        w.show = lambda t: None
        w.set_state = lambda *a: None
        w.tap_or_hold = types.SimpleNamespace(up=lambda: False)
        w.waiting = svc.core.WaitingLine()
        w.cf_voice = types.SimpleNamespace(beep=lambda *a: None)
        w.voice = types.SimpleNamespace(stop=lambda done: done(said))
        import deck_inject
        old, deck_inject.wow_in_front = deck_inject.wow_in_front, lambda: True
        try:
            w.release()
        finally:
            deck_inject.wow_in_front = old
        return w.jobs

    def test_line_and_window(self):
        self.assertIn(("paste", "/invite"), self.worker("Invite."))
        self.assertEqual(self.worker("Bags.")[-1], ("press", (["SHIFT"], "B")))
        self.assertEqual(self.worker("Close all.")[-1], ("press", ([], "ESCAPE")))
        import cf_commands
        old, cf_commands.addon_line = cf_commands.addon_line, lambda what, acc: "/cr spellbook" if what == cf_commands.CF_SPELLS else None
        try:
            self.assertEqual(self.worker("Spellbook.", close=False)[-2:], [("paste", "/cr spellbook"), ("keys", ("enter",))])
        finally:
            cf_commands.addon_line = old
        self.assertIn(("paste", "/cfchat Bags."), self.worker("Bags.", commands=False))
        self.assertIn(("paste", "/cast Pinto"), self.worker("Mount up", own_commands=["mount up = /cast Pinto"]))

    def chat(self, slash, *what, front=True):
        """The keys the typing thread presses for chat (3.15)."""
        import deck_inject
        w, pressed = svc.Service.__new__(svc.Service), []
        w.slash_works, w.cfg = lambda: slash, dict(svc.DEFAULTS)
        with mock.patch.object(deck_inject, "wow_in_front", lambda: front), mock.patch.object(deck_inject, "keys", lambda *a: pressed.extend(a)):
            for one in what:
                w.chat(*one)
        return pressed

    def test_chat_closes_for_sure(self):
        self.assertEqual(self.chat(True, ("open",), ("words",)), ["press:slash", "erase:1"] * 2, "(3.16) opened again: something may have closed it")
        self.assertEqual(self.chat(True, ("open",), ("words",), front=False), ["enter"])
        self.assertEqual(self.chat(True, ("close",)), ["press:slash", "erase:1", "escape"])
        self.assertEqual(self.chat(True, ("close", 9)), ["press:slash", "erase:10", "escape"])
        self.assertEqual(self.chat(False, ("open",), ("close",)), [], "nothing heard, no / key: nothing pressed")
        self.assertEqual(self.chat(False, ("open",), ("words",), ("close", 9)), ["enter", "erase:9", "escape"])
        self.assertEqual(self.chat(True, ("open",), front=False), ["enter"])
        self.assertEqual(self.chat(True, ("close", 9), front=False), [], "nothing deleted in another window")

    def test_close_after_sending(self):
        """(3.21) On to start, once for older settings too; no / key or another window: only who switched it on."""
        for old, want in (({}, (True, False)), ({"close": False}, (True, False)), ({"close": True}, (True, True)),
                          ({"close": False, "close_own": False}, (False, False))):
            new = svc.migrate(old)
            self.assertEqual((new["close"], new["close_own"]), want, old)
        self.assertEqual(self.worker("Hello", send=True, grace=0)[-1], ("chat", ("sent",)))
        self.assertNotIn(("chat", ("sent",)), self.worker("Hello", send=True, grace=0, close=False))
        self.assertEqual(self.chat(True, ("sent",)), ["press:slash", "erase:1", "escape"])
        self.assertEqual(self.chat(False, ("sent",)), [])
        self.assertEqual(self.chat(True, ("sent",), front=False), [])

    def test_commands_right_away(self):
        jobs = self.worker("Mark's goal.", send_commands=True, close=False)
        self.assertEqual(jobs[-2:], [("paste", "/tm 8"), ("keys", ("enter",))])
        self.assertEqual(self.worker("hello", send_commands=True)[-1][0], "paste")

    def test_key_words(self):
        import xtest_keys as x
        for ok in ("press:shift+b", "press:m", "press:ctrl+shift+F5", "press:KP_1"):
            self.assertTrue(x.PRESS.match(ok), ok)
        for bad in ("press:", "press:b;ls", "press:shift+", "press:b\n--x"):
            self.assertFalse(x.PRESS.match(bad), bad)

    def test_deck_folder(self):
        import tempfile
        import cf_commands as c
        with tempfile.TemporaryDirectory() as home:
            self.assertIsNone(c.deck_accounts(home))
            d = os.path.join(home, ".local/share/Steam/steamapps/compatdata/123/pfx/drive_c/Program Files (x86)/World of Warcraft/_forever_/WTF/Account")
            os.makedirs(os.path.join(d, "ACC", "SavedVariables"))
            with open(os.path.join(d, "ACC", "bindings-cache.wtf"), "w") as f:
                f.write("bind I OPENALLBAGS")
            self.assertEqual(c.key_for(c.BAGS, c.saved_keys(c.deck_accounts(home))), ([], "I"))


class Phone317(unittest.TestCase):
    """3.17: an Android phone on the Deck, over the real link (cf_phone) with the Windows tests' stand-in phone."""

    def setUp(self):
        import tempfile
        import threading
        import types
        import cf_phone
        import deck_inject
        from test_phone import FakePhone
        self.keys, self.front, self.fail = [], True, False
        self.dir = tempfile.TemporaryDirectory()

        def paste(line, log=None):
            if self.fail:
                raise RuntimeError("no display")
            self.keys.append(line)

        for name, stand in (("wow_in_front", lambda: self.front), ("keys", lambda *a: self.keys.extend(a)), ("paste", paste), ("slash_key", lambda: True)):
            one = mock.patch.object(deck_inject, name, stand)
            one.start()
            self.addCleanup(one.stop)
        w = self.w = svc.Service.__new__(svc.Service)
        w.cfg = dict(svc.DEFAULTS, own_commands=["mount up = /cast Pinto"])
        w.typer, w.talking, w.pending, w.waiting = svc.queue.Queue(), None, None, svc.core.WaitingLine()
        w.log, w.show, w.set_state, w.slash_works = lambda t: None, lambda t: None, lambda *a: None, lambda: True
        w.cf_voice, w.ready = types.SimpleNamespace(beep=lambda *a: None), lambda: True
        self.sound = []
        w.voice = types.SimpleNamespace(start=lambda remote=False: remote, feed=self.sound.append, drop=lambda: self.sound.append("dropped"),
                                        stop=lambda done: threading.Thread(target=done, args=("party on my way",)).start())
        threading.Thread(target=w.type_loop, daemon=True).start()
        self.phone = FakePhone()
        w.phone = cf_phone.Link(self.dir.name, svc.PhoneHost(w), name="Steam Deck", port=self.phone.port)
        w.phone_do("pair", True)
        self.assertEqual(len(w.phone_status()["qr"]), len(w.phone_status()["qr"][0]))
        self.assertIsNone(w.phone_do("call", "127.0.0.1"))
        digits = self.phone.accept()
        end = time.time() + 5
        while not w.phone_status()["pairing"]["digits"] and time.time() < end:
            time.sleep(0.02)
        self.assertEqual((w.phone_status()["pairing"]["digits"], w.phone_status()["qr"]), (digits, None))
        self.phone.yes()
        w.phone_do("answer", True)
        self.phone.paired()
        self.first = self.phone.hear("state")

    def tearDown(self):
        self.w.phone.stop()
        self.phone.close()
        time.sleep(0.05)
        self.dir.cleanup()

    def ask(self, **message):
        self.keys.clear()
        self.phone.say(dict(message, n=1))
        got = self.phone.hear()
        while got["t"] not in ("done", "sorry"):
            got = self.phone.hear()
        return got

    def test_buttons_lines_and_talking(self):
        self.assertEqual((self.first["pc"], self.first["device"], self.first["wow"]), ("Steam Deck", "deck", "front"))
        self.assertEqual(self.ask(t="line", channel="party", text="on my way")["t"], "done")
        self.assertEqual(self.keys, ["press:slash", "erase:1", "press:slash", "erase:1", "/p on my way", "enter", "press:slash", "erase:1", "escape"])  # (3.18) and closed behind it
        self.assertEqual(self.ask(t="press", id="own:mount up")["t"], "done")
        self.assertIn("/cast Pinto", self.keys)
        with mock.patch("cf_commands.addon_line", lambda what, accounts: None), mock.patch("cf_commands.saved_keys", lambda accounts: {}):
            self.assertEqual(self.ask(t="press", id="bags")["t"], "done")
        end = time.time() + 2
        while not self.keys and time.time() < end:
            time.sleep(0.02)
        self.assertEqual(self.keys, ["press:shift+b"], "no talk button opened chat: nothing to close")
        # talking on the phone
        self.phone.say({"t": "talk", "channel": "say", "check": True})
        self.phone.hear("listening")
        self.phone.say(b"\1\2" * 800, 65)
        self.phone.say({"t": "talk_end"})
        got = self.phone.hear("heard")
        self.assertEqual((got["channel"], got["text"]), ("party", "On my way"))
        self.assertEqual(self.sound, [b"\1\2" * 800])
        # removed in the panel
        self.w.phone_do("forget", self.w.phone_status()["phones"][0]["id"])
        self.assertEqual(self.w.phone_status()["phones"], [])

    def test_nothing_typed(self):
        self.front = False
        got = self.ask(t="line", channel="say", text="hello")
        self.assertEqual((got["t"], self.keys), ("sorry", []))
        self.assertIn("Deck", got["why"])
        self.assertEqual((self.ask(t="press", id="bags")["t"], self.keys), ("sorry", []))
        self.front, self.w.talking = True, (0, "group", True)
        self.assertEqual((self.ask(t="line", channel="say", text="hello")["t"], self.keys), ("sorry", []), "the Deck's own talk button is held")
        self.w.talking, self.fail = None, True
        self.assertEqual(self.ask(t="line", channel="say", text="hello")["t"], "sorry")


if __name__ == "__main__":
    unittest.main()
