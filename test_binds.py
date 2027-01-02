"""3.11: back buttons with tap / long / double press, chords and toggle (cf_binds)."""
import sys
import time
import unittest

import os
import tempfile
from unittest import mock
import cf_backbuttons_core as core
import cf_binds

G = "pad1"


def make(buttons, chords=None, **times):
    sent = []
    cfg = dict({"buttons": buttons, "chords": chords or [], "enabled": True}, **times)
    return cf_binds.Binds(cfg, lambda k, d: sent.append((k, d))), sent


def run(b, events):
    """events: (t, 'd'|'u'|'t', button)"""
    for t, what, btn in events:
        if what == "t":
            b.tick(t)
        else:
            b.button(G, btn, what == "d", t, "Pad")
            b.tick(t)


class Binds312(unittest.TestCase):
    def test_plain_is_instant(self):
        b, s = make([{"guid": G, "button": 1, "key": "F13", "name": "L4"}])
        run(b, [(0, "d", 1), (0.5, "u", 1)])
        self.assertEqual(s, [("F13", True), ("F13", False)])

    def test_tap_and_long(self):
        b, s = make([{"guid": G, "button": 1, "key": "F13", "long_key": "F17", "name": "L4"}])
        run(b, [(0, "d", 1), (0.1, "u", 1), (0.2, "t", 0)])
        self.assertEqual(s, [("F13", True), ("F13", False)])
        s.clear()
        run(b, [(1, "d", 1), (1.3, "t", 0), (1.41, "t", 0), (2, "u", 1), (2.1, "t", 0)])
        self.assertEqual(s, [("F17", True), ("F17", False)])

    def test_double(self):
        e = {"guid": G, "button": 1, "key": "F13", "double_key": "F18", "name": "L4"}
        b, s = make([e])
        run(b, [(0, "d", 1), (0.05, "u", 1), (0.15, "d", 1), (0.6, "u", 1), (1, "t", 0)])
        self.assertEqual(s, [("F18", True), ("F18", False)])
        s.clear()
        run(b, [(2, "d", 1), (2.05, "u", 1), (2.2, "t", 0), (2.31, "t", 0), (2.4, "t", 0)])
        self.assertEqual(s, [("F13", True), ("F13", False)])

    def test_toggle(self):
        b, s = make([{"guid": G, "button": 1, "key": "F13", "toggle": True, "name": "L4"}])
        run(b, [(0, "d", 1), (0.1, "u", 1)])
        self.assertEqual(s, [("F13", True)])
        run(b, [(1, "d", 1), (1.1, "u", 1)])
        self.assertEqual(s, [("F13", True), ("F13", False)])

    def test_chord_and_alone(self):
        bt = [{"guid": G, "button": 1, "key": "F13", "name": "L4"}, {"guid": G, "button": 2, "key": "F14", "name": "R4"}]
        ch = [{"guid": G, "buttons": [1, 2], "key": "F20", "name": "E1", "labels": ["L4", "R4"]}]
        b, s = make(bt, ch)
        run(b, [(0, "d", 1), (0.02, "d", 2), (0.5, "u", 1), (0.6, "u", 2)])
        self.assertEqual(s, [("F20", True), ("F20", False)])
        s.clear()
        run(b, [(1, "d", 1), (1.03, "t", 0), (1.1, "t", 0), (1.5, "u", 1)])
        self.assertEqual(s, [("F13", True), ("F13", False)])
        s.clear()
        run(b, [(2, "d", 2), (2.03, "u", 2), (2.2, "t", 0)])
        self.assertEqual(s, [("F14", True), ("F14", False)])

    def test_reconnect_same_model(self):
        b, s = make([{"guid": "usb-id", "device": "Pad", "button": 1, "key": "F13", "name": "L4"}])
        run(b, [(0, "d", 1), (0.5, "u", 1)])
        self.assertEqual(s, [("F13", True), ("F13", False)])

    def test_off_and_release_all(self):
        b, s = make([{"guid": G, "button": 1, "key": "F13", "name": "L4"}])
        run(b, [(0, "d", 1)])
        b.release_all()
        self.assertEqual(s, [("F13", True), ("F13", False)])
        b.config["enabled"] = False
        s.clear()
        run(b, [(1, "d", 1), (1.1, "u", 1)])
        self.assertEqual(s, [])

    def test_outputs(self):
        cfg = {"buttons": [{"key": "F13", "name": "L4", "long_key": "F17", "long_name": "E1"}],
               "chords": [{"key": "F20", "name": "G1", "labels": ["L4", "R4"]}]}
        self.assertEqual(cf_binds.used_keys(cfg), {"F13", "F17", "F20"})
        self.assertEqual(cf_binds.used_slots(cfg), {"L4", "E1", "G1"})


class Gyro312(unittest.TestCase):
    def report(self, size, rid, at, vals, extra=()):
        import struct
        r = bytearray(size)
        r[0] = rid
        for i, v in enumerate(vals):
            struct.pack_into("<h", r, at + 2 * i, v)
        for i, v in extra:
            r[i] = v
        return bytes(r)

    def test_dualsense_usb_and_bt(self):
        import cf_gyro
        r = self.report(64, 0x01, 16, [1638, -3277, 0], [(53, 0x07)])
        p = cf_gyro.parse("ds5", r)
        self.assertAlmostEqual(p["gyro"][0], 100, delta=0.1)
        self.assertAlmostEqual(p["gyro"][1], -200, delta=0.1)
        self.assertEqual((p["battery"], p["charging"]), (75, False))
        bt = self.report(78, 0x31, 17, [1638, 0, 0], [(54, 0x23)])
        p = cf_gyro.parse("ds5", bt)
        self.assertAlmostEqual(p["gyro"][0], 100, delta=0.1)
        self.assertEqual(p["battery"], 100)
        self.assertIsNone(cf_gyro.parse("ds5", self.report(10, 0x01, 1, [])))

    def test_ds4_and_switch(self):
        import cf_gyro
        p = cf_gyro.parse("ds4", self.report(64, 0x01, 13, [0, 1638, 0], [(30, 0x15)]))
        self.assertAlmostEqual(p["gyro"][1], 100, delta=0.1)
        self.assertTrue(p["charging"])
        import struct
        r = bytearray(self.report(49, 0x30, 19, [0, 0, 1425], [(2, 0x80)]))
        struct.pack_into("<hhh", r, 31, 0, 0, 1425)
        struct.pack_into("<hhh", r, 43, 0, 0, 1425)
        p = cf_gyro.parse("switch", bytes(r))
        self.assertAlmostEqual(p["gyro"][1], 100, delta=0.1)  # (z = yaw, all 3 samples)
        self.assertEqual(p["battery"], 100)
        r = bytearray(49); r[0] = 0x30
        struct.pack_into("<h", r, 21, 1425)   # (only the first sample moved: a third of it)
        p = cf_gyro.parse("switch", bytes(r))
        self.assertAlmostEqual(p["gyro"][0], -100 / 3, delta=0.1)  # (y = pitch, flipped)

    def test_velocity_and_smooth(self):
        import cf_gyro
        self.assertEqual(cf_gyro.velocity((0, 10, 0), {"gyro_speed": 40}), (-400, 0))
        self.assertEqual(cf_gyro.velocity((0, 0.3, 0), {"gyro_speed": 40}), (0, 0))
        self.assertEqual(cf_gyro.velocity((10, 0, 0), {"gyro_speed": 40, "gyro_invert_y": True}), (0, 400))
        v = cf_gyro.smooth((0, 0), (1000, 0), slow=160)
        self.assertTrue(500 < v[0] < 1000)  # (a real turn comes through quickly)
        v = cf_gyro.smooth((0, 0), (100, 0), slow=160)
        self.assertTrue(v[0] < 30)  # (a tremble is mostly smoothed away)

    def test_to_mouse(self):
        import cf_gyro
        cfg = {"gyro_speed": 10}
        dx, dy, rest = cf_gyro.to_mouse((0, 100, 0), 0.01, cfg)  # turn 1 degree left
        self.assertEqual((dx, dy), (-10, 0))
        dx, dy, rest = cf_gyro.to_mouse((0, 0.3, 0), 0.01, cfg)  # under the still line
        self.assertEqual((dx, dy), (0, 0))
        dx, dy, rest = cf_gyro.to_mouse((0, 100, 0), 0.01, dict(cfg, gyro_invert_x=True))
        self.assertEqual(dx, 10)
        # (sub-pixel turns add up)
        rest, total = (0.0, 0.0), 0
        for _ in range(10):
            dx, dy, rest = cf_gyro.to_mouse((0, 5, 0), 0.01, cfg, rest)
            total += dx
        self.assertEqual(total, -5)

    @unittest.skipUnless(__import__("sys").platform == "win32", "Windows only")
    def test_mouse_move_accepted(self):
        """Windows takes the move (a wrong INPUT size = 0 taken, error 87). Moves 1 px right and back."""
        import cf_gyro
        self.assertEqual(cf_gyro.mouse_move(1, 0), 1)
        self.assertEqual(cf_gyro.mouse_move(-1, 0), 1)

    def test_clamp_and_middle(self):
        import cf_gyro
        rect = (100, 50, 1100, 650)
        self.assertEqual(cf_gyro.middle(rect), (600, 350))
        self.assertEqual(cf_gyro.clamp_into(5000, -20, rect), (1097, 52))
        self.assertEqual(cf_gyro.clamp_into(400, 300, rect), (400, 300))
        self.assertEqual(cf_gyro.clamp_into(7, 8, None), (7, 8))

    def test_bias(self):
        import cf_gyro
        b = cf_gyro.Bias()
        for i in range(300):
            b.feed((0.8, -0.4, 0.1), i * 0.005)
        self.assertAlmostEqual(b.value[0], 0.8, delta=0.01)
        self.assertAlmostEqual(b.apply((0.8, -0.4, 0.1))[1], 0, delta=0.01)


class Settings312(unittest.TestCase):
    def test_round_trip(self):
        import json, os, tempfile
        import cf_backbuttons_core as core
        d = tempfile.mkdtemp()
        p = os.path.join(d, "config.json")
        raw = {"buttons": [{"guid": "g", "device": "Pad", "button": 3, "key": "F13", "name": "L4",
                            "long_key": "F17", "long_name": "E1", "double_key": "BAD", "double_name": "E2"},
                           {"guid": "g", "device": "Pad", "button": 4, "key": "F14", "name": "R4", "toggle": True}],
               "chords": [{"guid": "g", "device": "Pad", "buttons": [3, 4], "labels": ["L4", "R4"], "key": "F19", "name": "G1"},
                          {"guid": "g", "buttons": [3], "key": "F20"}],
               "long_ms": 500, "double_ms": 5000, "gyro_mode": "rt", "gyro_speed": 12, "close_to_tray": True}
        json.dump(raw, open(p, "w"))
        c = core.load_config(p)
        self.assertEqual(c["buttons"][0].get("long_key"), "F17")
        self.assertNotIn("double_key", c["buttons"][0])
        self.assertTrue(c["buttons"][1].get("toggle"))
        self.assertEqual(len(c["chords"]), 1)
        self.assertEqual((c["long_ms"], c["double_ms"]), (500, 250))
        self.assertEqual((c["gyro_mode"], c["gyro_speed"], c["close_to_tray"], c["gyro_wow_only"]), ("rt", 12, True, True))


class Mirror311(unittest.TestCase):
    def test_values(self):
        import cf_mirror
        self.assertEqual((cf_mirror.stick(1), cf_mirror.stick(-1), cf_mirror.stick(0)), (32767, -32768, 0))
        self.assertEqual((cf_mirror.trigger(-1), cf_mirror.trigger(1)), (0, 255))

    def test_report_copy_and_acts(self):
        import cf_mirror
        st = cf_mirror.State()
        st.buttons.add("a")
        st.axes.update({"leftx": 1.0, "lefty": 1.0, "righttrigger": 1.0})
        st.hat = 1
        bits, lt, rt, lx, ly, rx, ry = st.report()
        self.assertEqual(bits, 0x1000 | 0x0001)
        self.assertEqual((lt, rt, lx, ly), (0, 255, 32767, -32768))  # (SDL down = Xbox -y)
        st.forced["L4"] = cf_mirror.ACT_PARTS["rtrb"]
        bits, lt, rt, *_ = st.report()
        self.assertTrue(bits & 0x0200)  # RB
        self.assertEqual(rt, 255)
        st.forced["R4"] = cf_mirror.ACT_PARTS["ltlb"]
        bits, lt, *_ = st.report()
        self.assertTrue(bits & 0x0100 and lt == 255)
        st.forced.clear()
        st.axes["righttrigger"] = -1
        self.assertEqual(st.report()[2], 0)

    def test_hide_pick(self):
        import cf_hide
        g = [{"devices": [{"deviceInstancePath": "HID\\A", "present": True, "gamingDevice": True},
                          {"deviceInstancePath": "HID\\B", "present": False, "gamingDevice": True},
                          {"deviceInstancePath": "HID\\C", "present": True, "gamingDevice": False}]}]
        self.assertEqual(cf_hide.pick(g), ["HID\\A"])

    def test_hide_both_sides_not_ours(self):
        """(owner's Scuf 12-17: WoW still saw it through XInput) the XInput part is hidden too;
        our virtual pad (on the ROOT bus) never is, by either part."""
        import cf_hide
        g = [{"devices": [
            {"present": True, "gamingDevice": True, "deviceInstancePath": "HID\\VID_045E&PID_028E&IG_03\\A",
             "baseContainerDeviceInstancePath": "USB\\VID_1B1C&PID_3A08\\X"},
            {"present": True, "gamingDevice": True, "deviceInstancePath": "HID\\VID_045E&PID_028E&IG_00\\V",
             "baseContainerDeviceInstancePath": "USB\\VID_045E&PID_028E\\01"}]}]
        x = [("USB\\VID_045E&PID_028E\\8&1", "USB\\VID_1B1C&PID_3A08&MI_03\\7"),
             ("USB\\VID_045E&PID_028E\\01", "ROOT\\SYSTEM\\0004")]
        self.assertEqual(cf_hide.pick(g, x), ["HID\\VID_045E&PID_028E&IG_03\\A", "USB\\VID_045E&PID_028E\\8&1"])
        self.assertEqual(cf_hide.pick([], []), [])

    @unittest.skipUnless(sys.platform == "win32", "Windows")
    def test_xusb_list_reads(self):
        import cf_hide
        for inst, parent in cf_hide.xusb_devices():
            self.assertTrue(inst and isinstance(parent, str))

    def test_acts_saved(self):
        import json, os, tempfile
        import cf_backbuttons_core as core
        p = os.path.join(tempfile.mkdtemp(), "c.json")
        json.dump({"buttons": [{"guid": "g", "button": 1, "key": "F13", "name": "L4", "acts": "rtrb"},
                               {"guid": "g", "button": 2, "key": "F14", "name": "R4", "acts": "bogus"}],
                   "virtual_pad": True}, open(p, "w"))
        c = core.load_config(p)
        self.assertEqual(c["buttons"][0].get("acts"), "rtrb")
        self.assertNotIn("acts", c["buttons"][1])
        self.assertTrue(c["virtual_pad"])

    def test_key_back_button_saved(self):
        """(owner: iCUE sends the Scuf paddle as a key) a key back button keeps its Acts as, no key of its own."""
        import json, os, tempfile
        import cf_backbuttons_core as core
        p = os.path.join(tempfile.mkdtemp(), "c.json")
        json.dump({"buttons": [{"guid": "keyboard", "button": 0x78, "key": None, "name": "L4", "acts": "rtrb"},
                               {"guid": "keyboard", "button": 0x79, "key": None, "name": "R4", "acts": ""},
                               {"guid": "keyboard", "button": 0x7A, "key": None, "name": "L5", "acts": "nope"}]}, open(p, "w"))
        c = core.load_config(p)
        self.assertEqual([(b["button"], b["acts"]) for b in c["buttons"]], [(0x78, "rtrb"), (0x79, "")])


class PaddleKeys311(unittest.TestCase):
    def test_only_paddle_keys(self):
        import cf_backbuttons_core as core
        self.assertTrue(core.key_is_paddle_key(0x78))  # F9
        self.assertTrue(core.key_is_paddle_key(0x7C))  # F13
        self.assertTrue(core.key_is_paddle_key(0x65))  # Numpad 5
        self.assertTrue(core.key_is_paddle_key(0x05))  # mouse side button
        self.assertFalse(core.key_is_paddle_key(ord("S")))
        self.assertFalse(core.key_is_paddle_key(ord("1")))

    def test_our_keys_tagged(self):
        """The app's own key presses carry its mark, so its hook never swallows them."""
        import cf_backbuttons_core as core, cf_keyhook
        self.assertEqual(core.OUR_KEYS, cf_keyhook.OUR_KEYS)
        src = open(core.__file__, encoding="utf-8").read()
        self.assertNotIn("dwExtraInfo=0)", src)


@unittest.skipUnless(sys.platform == "win32", "Windows")
class SentTalkKey3125(unittest.TestCase):
    """#cf-voice montholdpickle: Steam Input sends Numpad 7 for a trackpad; the press that sends the
    line also typed a 7. A hook set up first (so it's asked last) stands in for the game: it notes
    what gets through and eats it, so nothing is ever typed on this PC."""

    def test_sent_key_kept_out(self):
        import ctypes, threading, time
        from ctypes import wintypes
        import cf_backbuttons, cf_backbuttons_core as core
        user32 = ctypes.WinDLL("user32", use_last_error=True)
        PROC = ctypes.WINFUNCTYPE(ctypes.c_ssize_t, ctypes.c_int, wintypes.WPARAM, wintypes.LPARAM)
        user32.SetWindowsHookExW.argtypes = (ctypes.c_int, PROC, wintypes.HINSTANCE, wintypes.DWORD)
        user32.SetWindowsHookExW.restype = wintypes.HHOOK
        user32.UnhookWindowsHookEx.argtypes = (wintypes.HHOOK,)
        user32.CallNextHookEx.argtypes = (wintypes.HHOOK, ctypes.c_int, wintypes.WPARAM, wintypes.LPARAM)
        user32.CallNextHookEx.restype = ctypes.c_ssize_t
        user32.keybd_event.argtypes = (wintypes.BYTE, wintypes.BYTE, wintypes.DWORD, ctypes.c_size_t)
        NUM7, through, box = 0x67, [], {"up": threading.Event()}

        def game(code, wparam, lparam):
            if code == 0:
                vk, _, flags = (ctypes.c_uint32 * 3).from_address(lparam)
                if vk == NUM7 and flags & 0x10:  # (sent by a program: this test)
                    through.append(wparam)
                    return 1
            return user32.CallNextHookEx(None, code, wparam, lparam)

        def pump():
            box["cb"] = PROC(game)
            box["tid"] = ctypes.windll.kernel32.GetCurrentThreadId()
            box["h"] = user32.SetWindowsHookExW(13, box["cb"], None, 0)
            box["up"].set()
            if not box["h"]:
                return
            msg = wintypes.MSG()
            while user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
                pass
            user32.UnhookWindowsHookEx(box["h"])

        threading.Thread(target=pump, daemon=True).start()
        box["up"].wait(3)
        if not box.get("h"):
            self.skipTest("no hook here")
        try:
            config = core.load_config("no such file")
            config["talks"] = [{"guid": core.KEYBOARD, "button": NUM7}]
            self.assertIn(NUM7, core.keyboard_talk_keys(config))
            pads = cf_backbuttons.Pads(config, lambda *a: None)
            pads.voice = object()
            talks = []
            pads.talk = lambda c, down, channel="default": talks.append(down)
            pads.poll_keys()
            time.sleep(0.5)
            self.assertTrue(pads.hook.ok)

            def poll(seconds):
                end = time.time() + seconds
                while time.time() < end:
                    pads.poll_keys()
                    time.sleep(0.015)
            for _ in range(2):  # (one press to talk, one to send)
                user32.keybd_event(NUM7, 0x47, 0, 0)
                poll(0.1)
                user32.keybd_event(NUM7, 0x47, 2, 0)
                poll(0.1)
            self.assertEqual(through, [], "the 7 reached the game")
            self.assertEqual(talks, [True, False, True, False])
            user32.keybd_event(NUM7, 0x47, 0, core.OUR_KEYS)  # (what the app itself types gets through)
            user32.keybd_event(NUM7, 0x47, 2, core.OUR_KEYS)
            poll(0.1)
            self.assertEqual(len(through), 2)
            self.assertEqual(len(talks), 4)
        finally:
            user32.PostThreadMessageW(box["tid"], 0x12, 0, 0)


class HiddenPadComesBack3126(unittest.TestCase):
    """3.12.6: CF Voice killed with hiding on left the real controller dead in every game."""
    FAKE = r"""
import sys, json, os
P = os.environ["CF_FAKE_HIDE"]
st = json.load(open(P)) if os.path.exists(P) else {"list": [], "on": False}
a = sys.argv[1:]
while a:
    c = a.pop(0)
    if c in ("--cloak-on", "--cloak-off"): st["on"] = c == "--cloak-on"
    elif c == "--cloak-state": print("--cloak-on" if st["on"] else "--cloak-off")
    elif c == "--dev-list": [print('--dev-hide "%s"' % d) for d in st["list"]]
    elif c == "--dev-hide": st["list"] = [d for d in st["list"] if d != a[0]] + [a.pop(0)]
    elif c == "--dev-unhide": st["list"] = [d for d in st["list"] if d != a[0]]; a.pop(0)
json.dump(st, open(P, "w"))
"""
    VICTIM = r"""
import sys, time
sys.path.insert(0, sys.argv[1])
import cf_hide
cf_hide.cli_cmd = lambda: [sys.executable, sys.argv[2]]
cf_hide.xusb_devices = lambda: []
cf_hide.sign_in = lambda args: None
print(cf_hide.hide([r"HID\VID_045E&PID_028E&IG_04\a&3(5)9&0", r"USB\VID_045E&PID_028E\8&1"]), flush=True)
time.sleep(60)
"""

    def test_plan(self):
        import cf_hide as h
        # nobody else: ours hidden, all taken back
        mine, keep, args = h.plan(["A"], [], False, {"mine": [], "keep_cloak": False})
        self.assertEqual((mine, keep, args), (["A"], False, ["--dev-hide", "A", "--cloak-on"]))
        self.assertEqual(h.undo_args(mine, keep), ["--dev-unhide", "A", "--cloak-off"])
        # another program hides O: it stays, before and after, also over a crash of ours
        mine, keep, args = h.plan(["A", "O"], ["O"], True, {"mine": [], "keep_cloak": False})
        self.assertEqual((mine, keep), (["A"], True))
        self.assertNotIn("O", args)
        self.assertEqual(h.undo_args(mine, keep), ["--dev-unhide", "A"])
        self.assertEqual(h.plan(["B"], ["O", "A"], True, {"mine": ["A"], "keep_cloak": True}),
                         (["B"], True, ["--dev-unhide", "A", "--dev-hide", "B", "--cloak-on"]))
        # left by 3.12.5 or older (no file): the list was ours
        self.assertEqual(h.plan(["A"], ["OLD", "A"], True, None),
                         (["A"], False, ["--dev-unhide", "OLD", "--dev-hide", "A", "--cloak-on"]))
        # a virtual pad never stays on the list
        self.assertIn("V", h.plan(["A"], ["V"], True, {"mine": [], "keep_cloak": False}, {"V"})[2])

    def test_sign_in_line(self):
        import cf_hide as h
        line = h.sign_in_line([h.CLI_PATHS[0]], ["--dev-unhide", "X" * 90, "--dev-unhide", "Y" * 90, "--cloak-off"])
        self.assertLess(len(line), 260)
        self.assertIn(' --cloak-off <nul', line)
        # (HidHideCLI doesn't know a switch in quotes, and still answers 0)
        self.assertNotIn('"--', line + h.guard_line([h.CLI_PATHS[0]], ["--dev-unhide", "A&B", "--cloak-off"]))
        self.assertNotIn("XXX", line)

    def test_virtual_pad_gone(self):
        import cf_mirror

        class Pad:
            report = type("R", (), {})()

            def update(self):
                raise RuntimeError("Error: VIGEM_ERROR_TARGET_NOT_PLUGGED_IN")
        m = cf_mirror.Mirror()
        m.pad = Pad()
        self.assertFalse(m.works())
        Pad.update = lambda self: None
        m.broken = False
        self.assertTrue(m.works())

    @unittest.skipUnless(sys.platform == "win32", "Windows")
    def test_killed(self):
        """Really killed, alone and with its whole process tree."""
        import json, os, subprocess, tempfile, time
        here = os.path.dirname(os.path.abspath(__file__))
        for how in (["/F"], ["/T", "/F"]):
            d = tempfile.mkdtemp()
            for name, text in (("fake.py", self.FAKE), ("victim.py", self.VICTIM)):
                with open(os.path.join(d, name), "w") as f:
                    f.write(text)
            state = os.path.join(d, "st.json")
            p = subprocess.Popen([sys.executable, os.path.join(d, "victim.py"), here, os.path.join(d, "fake.py")],
                                 stdout=subprocess.PIPE, text=True, env=dict(os.environ, CF_FAKE_HIDE=state, APPDATA=d))
            self.assertEqual(p.stdout.readline().strip(), "True")
            with open(state) as f:
                self.assertEqual((lambda s: (s["on"], len(s["list"])))(json.load(f)), (True, 2))
            subprocess.run(["taskkill", "/PID", str(p.pid)] + how, capture_output=True)
            p.wait()
            p.stdout.close()
            got = None
            for _ in range(60):
                time.sleep(0.1)
                try:
                    with open(state) as f:
                        got = json.load(f)
                except ValueError:
                    continue
                if not got["on"]:
                    break
            self.assertEqual(got, {"list": [], "on": False}, how)


class Drivers311(unittest.TestCase):
    def test_pick_asset(self):
        import cf_drivers
        rel = {"assets": [{"name": "notes.txt", "browser_download_url": "u0"},
                          {"name": "ViGEmBus_1.22.0_x64_x86_arm64.exe", "browser_download_url": "u1"}]}
        self.assertEqual(cf_drivers.pick_asset(rel), "u1")
        self.assertIsNone(cf_drivers.pick_asset({"assets": [{"name": "x86.exe", "browser_download_url": "u"}]}))

    @unittest.skipUnless(sys.platform == "win32", "Windows only")
    def test_installed_here(self):
        import cf_drivers
        self.assertFalse(cf_drivers.installed("NoSuchDriverCF"))

    @unittest.skipUnless(sys.platform == "win32", "Windows only")
    def test_signature_check(self):
        """A real Nefarius file passes, a file signed by someone else doesn't."""
        import cf_drivers, os
        nef = r"C:\Program Files\Nefarius Software Solutions\HidHide\x64\HidHideCLI.exe"
        if os.path.exists(nef):
            self.assertTrue(cf_drivers.signed_by_nefarius(nef))
        self.assertFalse(cf_drivers.signed_by_nefarius(os.path.join(os.environ["SystemRoot"], "System32", "notepad.exe")))


class Tray312(unittest.TestCase):
    def test_run_line(self):
        import cf_tray
        self.assertEqual(cf_tray.run_line(r"C:\a b\CF.exe"), '"C:\\a b\\CF.exe" --tray')


class OpenWithWow311(unittest.TestCase):
    """(owner: "Can we connect this application to open with wow?")"""

    def test_game_programs(self):
        import cf_backbuttons_core as core
        for name in ("Wow.exe", "WowClassic.exe", "WowT.exe", "Wow-64.exe", "wowb.exe", r"C:\Games\Wow.exe"):
            self.assertTrue(core.is_wow_exe(name), name)
        for name in ("WowUp.exe", "WowUp-CF.exe", "WowVoiceProxy.exe", "notwow.exe", "Wow.dll", "", None):
            self.assertFalse(core.is_wow_exe(name), name)

    def test_setting_kept(self):
        import cf_backbuttons_core as core
        import json, os, tempfile
        d = tempfile.mkdtemp()
        old = os.environ.get("APPDATA")
        os.environ["APPDATA"] = d
        try:
            self.assertFalse(core.load_config().get("open_with_wow"))
            os.makedirs(os.path.join(d, "CFBackButtons"))
            with open(os.path.join(d, "CFBackButtons", "config.json"), "w") as f:
                json.dump({"open_with_wow": True, "ui_page": "gyro"}, f)
            c = core.load_config()
            self.assertTrue(c["open_with_wow"])
            self.assertEqual(c["ui_page"], "gyro")
        finally:
            if old is None:
                os.environ.pop("APPDATA", None)
            else:
                os.environ["APPDATA"] = old

    @unittest.skipUnless(sys.platform == "win32", "Windows")
    def test_programs_listed(self):
        import cf_wowwatch
        names = cf_wowwatch.programs()
        self.assertTrue(any(n.lower() == "python.exe" for n in names) or len(names) > 10)


class PressAgainToSend(unittest.TestCase):
    """(12-18, #cf-voice) a line waiting in chat: the next talk press sends it, and no Escape (game menu)"""

    def pads(self, words, **settings):
        import cf_backbuttons as app
        import cf_voice
        sent = []

        class Voice:
            starts = 0

            def start(self, mic):
                self.starts += 1
                return True

            def stop(self, done):
                done(words.pop(0))

            cancels = 0

            def cancel(self):
                self.cancels += 1

        config = dict({"talk_open_chat": True, "talk_send": False, "talk_volume": "off"}, **settings)
        p = app.Pads(config, lambda key, arg: sent.append(key))
        p.voice = Voice()
        for name, front in (("wow_in_front", lambda: True), ("slash_works", lambda c: False)):  # (no "/" key here)
            self.addCleanup(setattr, app, name, getattr(app, name))
            setattr(app, name, front)
        return p, config, sent

    def tap(self, p, config):
        p.talk(config, True)
        p.talk(config, False)

    def test_second_press_sends(self):
        p, c, sent = self.pads(["hello", "again"])
        self.tap(p, c)
        self.assertEqual(sent, ["ENTER", "TYPE"])
        self.tap(p, c)
        self.assertEqual(sent, ["ENTER", "TYPE", "ENTER"], "sent, and nothing else pressed")
        self.assertEqual(p.voice.starts, 1, "the mic stays off for that press")
        self.tap(p, c)
        self.assertEqual(sent[3:], ["ENTER", "TYPE"], "the third press talks again")

    def test_press_once_to_start_again_to_stop(self):
        p, c, sent = self.pads(["hello", "again"], talk_toggle=True)
        self.tap(p, c)
        self.assertEqual((sent, p.voice.starts), ([], 1), "let go: still listening")
        self.tap(p, c)
        self.assertEqual(sent, ["ENTER", "TYPE"], "the second press types it")
        self.tap(p, c)
        self.assertEqual((sent[2:], p.voice.starts), (["ENTER"], 1), "a tap still sends the waiting line")
        p.talk(c, True, "party")
        p.talk(c, False, "party")
        said = []
        p.type_line = lambda config, line, enter: said.append(line)
        p.talk(c, True, "raid")
        self.assertEqual([line.lower() for line in said], ["/p again"], "the first press's channel")

    def test_press_once_sent_at_once_then_again(self):
        p, c, sent = self.pads(["hello", "again"], talk_toggle=True, talk_send=True, talk_grace=0)
        for _ in range(4):
            self.tap(p, c)
        self.assertEqual((sent, p.voice.starts), (["ENTER", "TYPE"] * 2, 2))

    def test_press_once_cancelled(self):
        for how in ("b", "forgotten", "escape"):
            p, c, sent = self.pads(["hello"], talk_toggle=True)
            p.latch.LIMIT = 0.05 if how == "forgotten" else 60
            self.tap(p, c)
            if how == "b":
                p.press({"guid": "g", "name": "pad", "by_index": {0: "b"}}, 0, True)
            elif how == "forgotten":
                time.sleep(0.3)
            else:
                state = {0x0D: 0, 0x1B: 1}
                user32 = type("U", (), {"GetAsyncKeyState": lambda self, vk: state[vk]})()
                p.watch_chat_keys(user32)
                self.assertEqual(p.voice.cancels, 0, "an Escape from before doesn't count")
                p.watch_chat_keys(user32)
            self.assertEqual((p.voice.cancels, sent, p.latch.channel), (1, [], None), how)
            self.tap(p, c)
            self.assertEqual(p.voice.starts, 2, "the next press starts again")

    def test_nothing_heard_still_closes(self):
        p, c, sent = self.pads([""])
        self.tap(p, c)
        self.assertEqual(sent, [], "chat never opened, so nothing to close")
        self.assertFalse(p.waiting.waiting())

    def test_sent_by_hand(self):
        for name in ("a", "b"):
            p, c, sent = self.pads(["hello", "again"])
            self.tap(p, c)
            p.press({"guid": "g", "name": "pad", "by_index": {0: name}}, 0, True)
            self.assertFalse(p.waiting.waiting(), name)

    def test_keyboard_by_hand(self):
        state = {0x0D: 1, 0x1B: 0}

        class User32:
            def GetAsyncKeyState(self, vk):
                return state[vk]

        p, c, sent = self.pads(["hello"])
        self.tap(p, c)
        p.watch_chat_keys(User32())
        self.assertTrue(p.waiting.waiting(), "an Enter from before the line doesn't count")
        state[0x0D] = 0
        p.watch_chat_keys(User32())
        self.assertTrue(p.waiting.waiting())
        state[0x1B] = 1
        p.watch_chat_keys(User32())
        self.assertFalse(p.waiting.waiting())

    def test_forgotten_after_a_while(self):
        import cf_backbuttons_core as core
        t = [0]
        w = core.WaitingLine(lambda: t[0])
        self.assertFalse(w.take())
        w.put()
        t[0] = 29
        self.assertTrue(w.waiting())
        t[0] = 31
        self.assertFalse(w.take())

    def test_not_with_send_or_own_chat(self):
        for extra in ({"talk_send": True, "talk_grace": 0}, {"talk_open_chat": False}):
            p, c, sent = self.pads(["hello"], **extra)
            self.tap(p, c)
            self.assertFalse(p.waiting.waiting(), extra)


class DeleteTheLine313(unittest.TestCase):
    """3.13 (weakdayz): B with a line in chat did nothing, and the next line was added to it."""
    PAD = {"guid": "g", "name": "pad", "by_index": {0: "b"}}

    def pads(self, words, front=True, **settings):
        import cf_backbuttons as app
        p, c, _ = PressAgainToSend.pads(self, words, **settings)
        sent, old = [], app.wow_in_front
        p.send = lambda key, arg: sent.append((key, arg) if key == "ERASE" else key)
        app.wow_in_front = lambda: front
        self.addCleanup(setattr, app, "wow_in_front", old)
        return p, c, sent

    tap = PressAgainToSend.tap

    def b(self, p, wow=None):
        p.press(DeleteTheLine313.PAD, 0, True)
        if wow:
            wow.focus_lost()
        p.press(DeleteTheLine313.PAD, 0, False)
        p.chat_ready()

    def test_b(self):
        p, c, sent = self.pads(["hello", "again"])
        self.b(p)
        self.assertEqual(sent, [])  # (no line: B is only B)
        self.tap(p, c)
        p.press(dict(self.PAD, rt=True), 0, True)  # (RT + B is a spell: the line stays)
        self.assertEqual(sent, ["ENTER", "TYPE"])
        self.b(p)
        # emptied first, then ONE Escape: a second would open the game menu in the classic chat style
        self.assertEqual(sent[2:], [("ERASE", 9), "ESCAPE"])
        self.b(p)
        self.tap(p, c)
        self.assertEqual(sent[4:], ["ENTER", "TYPE"], "the next line starts fresh")

    def test_hold(self):
        p, c, sent = self.pads(["hello", "again"])
        p.tap_or_hold.HOLD = 0.05
        self.tap(p, c)
        p.talk(c, True)
        self.assertEqual(sent, ["ENTER", "TYPE"], "nothing until it's a tap or a hold")
        time.sleep(0.4)
        self.assertEqual(sent[2:], [("ERASE", 9), "ESCAPE"], "gone while still held")
        p.talk(c, False)
        self.assertEqual((len(sent), p.voice.starts), (4, 1), "letting go does nothing more")
        self.tap(p, c)  # (and the next press talks again)
        self.assertEqual((sent[4:], p.voice.starts), (["ENTER", "TYPE"], 2))

    def test_b_while_pressing(self):
        p, c, sent = self.pads(["hello"])
        self.tap(p, c)
        p.talk(c, True)
        self.b(p)
        p.talk(c, False)
        self.assertEqual(sent[2:], [("ERASE", 9), "ESCAPE"], "no Enter that opens chat again")

    def test_before_sending(self):
        for b in (True, False):
            p, c, sent = self.pads(["hello"], talk_send=True, talk_grace=5)
            self.tap(p, c)
            if b:
                self.b(p)
            else:
                self.tap(p, c)
            self.assertEqual(sent, ["ENTER", "TYPE", ("ERASE", 9), "ESCAPE"])
            self.assertIsNone(p.pending_send)

    def test_other_window(self):
        p, c, sent = self.pads(["hello"], front=False)
        self.tap(p, c)
        self.b(p)
        self.assertEqual(sent, ["ENTER", "TYPE"], "nothing deleted in another window")
        self.assertFalse(p.waiting.waiting())

    def test_said_at_the_end(self):
        import cf_backbuttons_core as core
        for t in ("Hello everyone, cancel.", "Hello everyone. Cancel", "pull now... never mind!", "Cancel."):
            self.assertIsNone(core.route_text(t), t)
        for t in ("Let's cancel.", "Do not cancel the raid", "cancel, wait for me", "Hello, everyone"):
            self.assertIsNotNone(core.route_text(t), t)
        self.assertIsNone(core.route_text("Hallo zusammen, abbrechen.", lang="de"))
        self.assertIsNotNone(core.route_text("Wir sollten abbrechen.", lang="de"))

class FakeWow:
    """WoW's chat box as the app's keys see it. style "classic": it closes after a line and on Escape;
    "im": it stays open after a line, and Escape empties it first."""

    def __init__(self, style, opened=False, text=""):
        self.style, self.open, self.text = style, opened, text
        self.menu, self.said, self.lost, self.keys = False, [], [], []

    def focus_lost(self):
        """B, or a click in the world: the words stay on screen, but keys go to the game."""
        self.open = False

    def send(self, key, arg):
        self.keys.append(key)
        if key == "TYPE":
            if self.open:
                self.text += arg[0]
            else:
                self.lost.append(arg[0])
            if arg[1]:
                self.send("ENTER", None)
        elif key == "ENTER":
            if not self.open:
                self.open = True
            elif self.text:
                self.said.append(self.text)
                self.text, self.open = "", self.style == "im"
            else:
                self.open = False
        elif key == "SLASH":
            self.text = self.text + "/" if self.open else "/"  # (opened again: only the /)
            self.open = True
        elif key == "ERASE" and self.open:
            self.text = self.text[:-arg] if arg else self.text
        elif key == "ESCAPE":
            if not self.open:
                self.menu = True
            elif self.style == "im" and self.text:
                self.text = ""
            else:
                self.open, self.text = False, ""


class ChatAlwaysCloses315(unittest.TestCase):
    """3.15 (lunarwhaler: the game menu came up; owner: they must still be able to close chat)."""

    def play(self, style, opened, words, slash=True, **settings):
        import cf_backbuttons as app
        wow = FakeWow(style, opened)

        class Voice:
            def start(self, mic): return True
            def stop(self, done): done(words.pop(0))

        cfg = dict({"talk_open_chat": True, "talk_send": False, "talk_volume": "off"}, **settings)
        p = app.Pads(cfg, wow.send)
        p.voice = Voice()
        for name, new in (("wow_in_front", lambda: True), ("slash_works", lambda c: slash), ("window_key", lambda c, w: ([], "B"))):
            self.addCleanup(setattr, app, name, getattr(app, name))
            setattr(app, name, new)
        return wow, p, cfg

    def tap(self, p, cfg):
        p.talk(cfg, True)
        p.talk(cfg, False)

    def every(self):
        for style in ("classic", "im"):
            for opened in (False, True):
                yield style, opened

    def test_nothing_or_cancel(self):
        for style, opened in self.every():
            for said in ("", "Cancel.", "Hello everyone, cancel."):
                with self.subTest(style=style, opened=opened, said=said):
                    wow, p, cfg = self.play(style, opened, [said])
                    self.tap(p, cfg)
                    self.assertEqual((wow.open, wow.menu, wow.said, wow.lost), (False, False, [], []))

    def test_words_always_land_in_chat(self):
        for style, opened in self.every():
            with self.subTest(style=style, opened=opened):
                wow, p, cfg = self.play(style, opened, ["hello"])
                self.tap(p, cfg)
                self.assertEqual((wow.open, wow.menu, wow.lost), (True, False, []))
                self.assertTrue(wow.text.lower().endswith("hello"))
                self.tap(p, cfg)  # (a tap sends it)
                self.assertEqual((len(wow.said), wow.menu), (1, False))

    def test_b_and_hold(self):
        for style, opened in self.every():
            for how in ("b", "hold", "closed by mouse, then b"):
                with self.subTest(style=style, opened=opened, how=how):
                    wow, p, cfg = self.play(style, opened, ["hello"])
                    p.tap_or_hold.HOLD = 0.05
                    self.tap(p, cfg)
                    if how == "hold":
                        p.talk(cfg, True)
                        time.sleep(0.5)
                        p.talk(cfg, False)
                    else:
                        if how != "b":
                            wow.open, wow.text = False, ""
                        DeleteTheLine313.b(self, p, wow)
                    self.assertEqual((wow.open, wow.menu, wow.said), (False, False, []))

    def test_close_after_sending(self):
        for style, opened in self.every():
            for grace in (0, 0.05):
                with self.subTest(style=style, opened=opened, grace=grace):
                    wow, p, cfg = self.play(style, opened, ["hello"], talk_send=True, talk_close=True, talk_grace=grace)
                    self.tap(p, cfg)
                    time.sleep(0.6 if grace else 0)
                    self.assertEqual((wow.open, wow.menu, len(wow.said)), (False, False, 1))

    def test_close_without_a_slash_key(self):
        """(3.21) On to start: a keyboard without a plain / never gets the game menu from it."""
        for own in (False, True):
            for style in ("classic", "im"):
                with self.subTest(own=own, style=style):
                    wow, p, cfg = self.play(style, False, ["hello"], slash=False, talk_send=True, talk_close=True, talk_close_own=own, talk_grace=0)
                    self.tap(p, cfg)
                    self.assertEqual(len(wow.said), 1)
                    self.assertEqual(wow.menu, own and style == "classic")
                    self.assertEqual(wow.open, style == "im" and not own)

    def test_windows(self):
        for style, opened in self.every():
            with self.subTest(style=style, opened=opened):
                wow, p, cfg = self.play(style, opened, ["Bags."])
                self.tap(p, cfg)
                self.assertEqual((wow.open, wow.menu, wow.keys[-1]), (False, False, "PRESS"))

    def test_phone_line_then_window(self):
        """(3.18) A line from the phone, then its Bags button: the key goes to the game, never into chat"""
        for style, opened in self.every():
            with self.subTest(style=style, opened=opened):
                wow, p, cfg = self.play(style, opened, [])
                self.assertIsNone(p.phone_line(cfg, "/s hello"))
                self.assertEqual((wow.open, wow.menu, len(wow.said)), (False, False, 1))
                self.assertIsNone(p.open_window(cfg, "bags", "Bags", False))
                self.assertEqual((wow.open, wow.text, wow.lost, wow.keys[-1]), (False, "", [], "PRESS"))

    def test_no_slash_key(self):
        """(a German keyboard) chat opens only once there are words: nothing heard presses nothing"""
        for style in ("classic", "im"):
            wow, p, cfg = self.play(style, False, ["", "hello"], slash=False)
            self.tap(p, cfg)
            self.assertEqual((wow.keys, wow.menu), ([], False))
            self.tap(p, cfg)
            self.assertEqual((wow.open, wow.lost), (True, []))
            DeleteTheLine313.b(self, p)
            self.assertEqual((wow.open, wow.menu), (False, False))

    def test_commands_right_away(self):
        for said, sent in (("Mark skull.", 1), ("Wave.", 1), ("hello", 0)):
            wow, p, cfg = self.play("classic", False, [said], talk_send_commands=True, talk_commands=True)
            self.tap(p, cfg)
            self.assertEqual((len(wow.said), p.waiting.waiting()), (sent, not sent), said)

    def test_slash_key(self):
        import cf_commands as c
        self.assertTrue(c.slash_key(""))
        self.assertTrue(c.slash_key("bind CTRL-/ TOGGLEWORLDMAP"))
        self.assertFalse(c.slash_key("bind / NONE"))
        self.assertFalse(c.slash_key("bind / TOGGLEWORLDMAP"))

    def test_mark_heard(self):
        import cf_commands as c
        for said in ("Mark skull.", "Mark of skull", "Mark's skull", "Mark's goal.", "Skull mark", "Marks scull"):
            self.assertEqual(c.find(said), ("line", "/tm 8"), said)
        for n, name in enumerate(("Star", "circle", "Diamond.", "triangle", "Moon!", "square", "Cross", "Skull."), 1):
            self.assertEqual(c.find(name), ("line", "/tm %d" % n), name)
        self.assertEqual(c.find("X."), ("line", "/tm 7"))
        for said, n in (("Skull. Skull. Skull.", 8), ("Moon Moon", 5), ("Sko", 8), ("Starry.", 1), ("Sculpt.", 8), ("Scalp.", 8), ("Dry angle.", 4), ("Mark man", 5), ("Mark axe.", 7), ("Arc Skull.", 8), ("Hard Cross.", 7)):  # (heard by the engines)
            self.assertEqual(c.find(said), ("line", "/tm %d" % n), said)
        self.assertEqual(c.find("go go", [("go go", "/cast Dash")]), ("line", "/cast Dash"))
        self.assertIsNone(c.find("no no"))
        for said in ("party skull", "say moon", "kill skull first", "skull is next", "goal", "school", "full moon", "Man.", "Start", "axe", "score", "scalp him", "dark moon", "hard one", "park", "smart man", "hard start"):
            self.assertIsNone(c.find(said), said)
        for said in ("mark my words", "question mark", "Mark", "Mark is here", "nice goal"):
            self.assertIsNone(c.find(said), said)


class WordsReachChat316(unittest.TestCase):
    """3.16 (rook4958: the words never got to chat; bowdy.1337: a streamed PC pastes its own clipboard)."""
    play, tap = ChatAlwaysCloses315.play, ChatAlwaysCloses315.tap

    def test_chat_closed_while_talking(self):
        for style in ("classic", "im"):
            for said in ("hello", "Mark skull."):
                wow, p, cfg = self.play(style, False, [said])
                p.talk(cfg, True)
                p.chat_ready()
                wow.open = False
                p.talk(cfg, False)
                self.assertEqual((wow.open, wow.lost, wow.menu), (True, [], False))
                self.assertTrue(wow.text)

    def test_controller_never_waits_for_the_folder(self):
        import cf_backbuttons as app
        wow, p, cfg = self.play("classic", False, ["hello"])
        app.slash_works = lambda c: time.sleep(0.5) or True
        t = time.time()
        p.talk(cfg, True)
        self.assertLess(time.time() - t, 0.3)
        p.talk(cfg, False)
        self.assertEqual((wow.open, wow.lost), (True, []))

    def test_wow_folder(self):
        import cf_backbuttons as app
        import cf_sync
        with tempfile.TemporaryDirectory() as d:
            game = os.path.join(d, "Spiele", "_forever_")
            acc = os.path.join(game, "WTF", "Account")
            os.makedirs(acc)
            looks = []
            with mock.patch.dict(app._RUNNING, clear=True), mock.patch.dict(app._ACCOUNTS, clear=True), \
                    mock.patch.object(cf_sync, "find_wow", lambda: looks.append(1)):
                self.assertIsNone(app.wow_accounts({}))
                self.assertIsNone(app.wow_accounts({}))
                self.assertEqual(len(looks), 1, "looked for once, not at every press")
                with mock.patch.object(app, "_front_process", lambda: (os.path.join(game, "Wow.exe"), "World of Warcraft")):
                    self.assertTrue(app.wow_in_front())
                self.assertEqual(os.path.normcase(app.wow_accounts({})), os.path.normcase(acc))

    def test_letters_setting(self):
        for on, key in ((False, "TYPE"), (True, "TYPE_LETTERS")):
            sent = []
            wow, p, cfg = self.play("classic", False, ["hello"], talk_letters=on)
            p.send = lambda k, a: sent.append((k, a))
            self.tap(p, cfg)
            self.assertIn((key, ("hello", False, False)), sent)

    def test_wow_as_administrator(self):
        import cf_backbuttons as app
        wow, p, cfg = self.play("classic", False, ["hello"])
        with mock.patch.object(app, "walled", lambda: True):
            self.tap(p, cfg)
        said = []
        while not p.out.empty():
            said.append(p.out.get())
        self.assertEqual(said[-1], ("overlay", app.WALLED))
        self.assertFalse(p.waiting.waiting())

    def test_elevated(self):
        import ctypes
        import cf_backbuttons as app
        k, a = (ctypes.WinDLL(n, use_last_error=True) for n in ("kernel32", "advapi32"))
        k.OpenProcess.restype = ctypes.c_void_p
        self.assertEqual(app.elevated(k, a, os.getpid()), bool(ctypes.windll.shell32.IsUserAnAdmin()))

    def test_which_letters(self):
        ascii_ = lambda c: c.isascii()
        self.assertEqual(core.letters_to_type("/cfchat Don\u2019t pull\u2026 caf\u00e9!", ascii_), "/cfchat Don't pull... cafe!")
        self.assertEqual(core.letters_to_type("caf\u00e9", lambda c: True), "caf\u00e9")
        for line in ("\u043f\u0440\u0438\u0432\u0435\u0442", "\ud55c\uad6d", "hi \U0001f600"):
            self.assertIsNone(core.letters_to_type(line, ascii_), line)

    def test_the_keys_type_the_line(self):
        """The presses, read back the way Windows would (none is really sent)."""
        import ctypes
        send = core.windows_sender()
        u, pressed = send.user32, []

        def take(n, arr, size):
            pressed.extend((i.u.ki.wVk, i.u.ki.dwFlags, i.u.ki.dwExtraInfo) for i in arr)
            return n
        u.SendInput = take
        for caps in (0, 1):
            u.GetKeyState = lambda vk: caps
            del pressed[:]
            with mock.patch.object(core, "note", lambda t: None):
                send("TYPE_LETTERS", ("/cfchat Don\u2019t PULL! caf\u00e9 (2/5) @ 7:30? #1 \"ok\" ~x_y", False, False))
            layout = ctypes.c_void_p(u.GetKeyboardLayout(0))
            down, out = set(), ""
            for vk, flags, ours in pressed:
                self.assertEqual(ours, core.OUR_KEYS)
                if flags & 2:
                    down.discard(vk)
                    continue
                down.add(vk)
                if vk in (0x10, 0xA5):
                    continue
                keys, buf = (ctypes.c_ubyte * 256)(), ctypes.create_unicode_buffer(8)
                for k in down:
                    keys[k] = 0x80
                if 0xA5 in down:
                    keys[0x11] = keys[0x12] = 0x80
                keys[0x14] = caps
                if u.ToUnicodeEx(vk, u.MapVirtualKeyW(vk, 0), keys, buf, 8, 4, layout) == 1:
                    out += buf[0]
            self.assertEqual(down, set(), "every key is let go")
            self.assertIn(out.replace("\u00e9", "e"), ("/cfchat Don't PULL! cafe (2/5) @ 7:30? #1 \"ok\" ~x_y",
                                                       "/cfchat Don\u2019t PULL! cafe (2/5) @ 7:30? #1 \"ok\" ~x_y"))

    def test_a_broken_recording_still_ends(self):
        import cf_voice
        got = []
        v = cf_voice.Voice(lambda t: None, lambda *a: None)
        v.model, v.held, v.started, v.chunks = object(), True, time.time() - 1, ["not sound"]
        with mock.patch.object(core, "note", lambda t: None), mock.patch.object(cf_voice, "log_heard", lambda *a, **k: None):
            v.stop(got.append)
            end = time.time() + 2
            while not got and time.time() < end:
                time.sleep(0.02)
        self.assertEqual((got, v.held), ([None], False))


class ShortWords3151(unittest.TestCase):
    """3.15.1 (Diail: "skull" by itself came back as Smash, Sculpt...): the end of the word was cut off."""

    def voice(self, kind="moonshine", raw="Smash!", fits="skull"):
        import types
        import cf_voice
        v = cf_voice.Voice(lambda text: None, lambda text, took: None)
        v.asked = []
        v.model = types.SimpleNamespace(
            kind=kind, name="x", lang="en", prompt=lambda *a: (None, None), sizes=[],
            model=types.SimpleNamespace(fit=lambda names, within: v.asked.append((names, within)) or fits))
        v.model.recognize = lambda audio, *a: v.model.sizes.append(audio.size / 16000.0) or raw
        v.stream = types.SimpleNamespace(stop=lambda: None, close=lambda: None)
        v.meant = lambda text: c.meant({}, text)
        import cf_backbuttons_core as c
        return v

    def say(self, v, after, held=0.6):
        """Held, let go, and `after`: what the microphone still gets, 0.05 s at a time."""
        import numpy as np
        loud, quiet = np.full(800, 0.5, np.float32), np.full(800, 0.001, np.float32)
        v.chunks, v.started, v.held = [loud] * 12, time.time() - held, True
        typed = []
        v.stop(typed.append)
        for on in after:
            time.sleep(0.05)
            if v.held:
                v.chunks.append(loud if on else quiet)
        for _ in range(100):
            if typed:
                break
            time.sleep(0.02)
        return typed

    def test_the_word_is_heard_out(self):
        import unittest.mock as mock
        with mock.patch("cf_voice.log_heard"):
            v = self.voice()
            self.assertEqual(self.say(v, [1, 1, 1, 0, 0, 0, 0, 0, 0, 0]), ["Skull."])
            self.assertGreater(v.model.sizes[0], 0.75)
            v = self.voice()  # (never longer than TAIL, however loud the room is)
            t = time.time()
            self.assertEqual(self.say(v, []), ["Skull."])
            self.assertLess(time.time() - t, 0.8)
            v = self.voice()  # (pressed again right away: the first line isn't lost)
            v.stream = None
            typed = []
            import numpy as np
            v.chunks, v.started, v.held = [np.full(8000, 0.5, np.float32)], time.time() - 1, True
            v._open = lambda mic: None
            v.stop(typed.append)
            self.assertTrue(v.start())
            time.sleep(0.6)
            self.assertEqual((typed, v.held), (["Skull."], True))

    def test_only_when_a_command_may_be_meant(self):
        import numpy as np
        import cf_backbuttons_core as c
        import cf_commands
        short, long = np.full(16000, 0.5, np.float32), np.full(48000, 0.5, np.float32)
        v = self.voice()
        self.assertEqual(v.command_meant(v.model, short, "Smash!"), "Skull.")
        ways, within = v.asked[0]
        self.assertEqual((ways["skull"], ways["bags"], ways["go AFK"]), (("Skull.", "Mark skull."), ("Bags.", "Open bags."), ("Go AFK.",)))
        for what in ways:  # (whatever it answers is a command)
            self.assertIsNotNone(cf_commands.find(what), what)
        for raw, limits in (("Smash!", (3.4, 3.4, 2.4, 1.5)), ("Let's go.", (10, 4.8, 4.8, 4.8)), ("Mark.", (12, 3.4, 2.4, 1.5)),
                            ("What's the max?", (8, 8, 8, 8)), ("Moo cow", (4.8, 4.8, 4.8, 4.8))):
            v.command_meant(v.model, short, raw)
            self.assertEqual(tuple(v.asked[-1][1][k] for k in ("skull", "bags", "trade", "hug")), limits, raw)
        held = np.zeros(80000, np.float32)  # (held for 5 s, one word said)
        held[30000:42000] = 0.5
        self.assertEqual(v.command_meant(v.model, held, "Let's go."), "Skull.")
        for engine, audio, raw in (("moonshine", long, "Smash!"), ("whisper", short, "Smash!"), ("moonshine", short, "Wave."),
                                   ("moonshine", short, ""), ("moonshine", short, "Say bags."), ("moonshine", short, "Party, ready check"),
                                   ("moonshine", short, "Cancel."), ("moonshine", short, "Hello, cancel.")):
            v = self.voice(engine)
            self.assertIsNone(v.command_meant(v.model, audio, raw), raw)
        self.assertIsNone(c.meant({"talk_commands": False}, "Smash!"))
        self.assertIsNone(c.meant({"talk_language": "de"}, "Smash!"))
        own = {"talk_own_commands": ["smash = /cast Smash", "mount up = /cast Pinto"]}
        self.assertIsNone(c.meant(own, "Smash!"))
        self.assertEqual(c.meant(own, "Mountain")[0]["mount up"], ("Mount up.",))


class VoiceCommands314(unittest.TestCase):
    """3.14 (primalisten, 24ourcity): "invite", "emote wave", "bags" by themselves are done, not typed."""

    def f(self, text, custom=(), lang="en"):
        import cf_commands
        return cf_commands.find(text, cf_commands.parse_custom(list(custom)), lang)

    def test_lines(self):
        for said, line in (("Invite.", "/invite"), ("trade", "/trade"), ("Ready check!", "/readycheck"), ("Ready-check", "/readycheck"),
                           ("Roll.", "/roll"), ("roll 50", "/roll 50"), ("Roll a hundred.", "/roll 100"), ("Follow", "/follow target"),
                           ("Mark skull.", "/tm 8"), ("Emote greet", "/greet"), ("Emote wave.", "/wave"), ("emote thank you", "/thank"),
                           ("Emote high five", "/highfive"), ("Emote Greed.", "/greet"), ("Emo dance.", "/dance"), ("Dual", "/duel target"), ("Wave.", "/wave"), ("Neil.", "/kneel"), ("Blush Blush Blush Blush", "/blush"), ("Dance!", "/dance"), ("High five", "/highfive"), ("sit down", "/sit"),
                           ("Emote looks around.", "/e looks around")):
            self.assertEqual(self.f(said), ("line", line), said)

    def test_windows(self):
        for said, what in (("Bags.", "OPENALLBAGS"), ("Open bags", "OPENALLBAGS"), ("open my bags", "OPENALLBAGS"), ("Close the map.", "TOGGLEWORLDMAP"),
                           ("Quest log", "TOGGLEQUESTLOG"), ("Quest Vlog.", "TOGGLEQUESTLOG"), ("Spellbook.", "CFSPELLBOOK"), ("Open my spell book", "CFSPELLBOOK"),
                           ("Blizzard spellbook", "TOGGLESPELLBOOK"), ("Close all.", "TOGGLEGAMEMENU"), ("Close everything", "TOGGLEGAMEMENU"),
                           ("Guild", "TOGGLEGUILDTAB")):
            self.assertEqual(self.f(said)[:2], ("window", what), said)

    def test_only_by_itself(self):
        for said in ("Can you invite me?", "Say invite", "party invite", "my bags are full", "where is the map", "emote", "", "I'll trade you",
                     "follow me", "guild is great", "party ready check", "close", "close one", "all", "no", "yes", "ready", "thanks", "thank you", "drink", "wait",
                     "hello", "sorry", "help", "wave at him", "come", "oom", "bye", "congrats"):
            self.assertIsNone(self.f(said), said)

    def test_own(self):
        own = ["Mount up! = /cast Pinto", "Taschen = /e packt", "no slash = hello", "bags = /e shows a bag"]
        self.assertEqual(self.f("mount up.", own), ("line", "/cast Pinto"))
        self.assertEqual(self.f("Taschen", own, "de"), ("line", "/e packt"))
        self.assertEqual(self.f("bags", own), ("line", "/e shows a bag"))  # (the player's own wins)
        self.assertIsNone(self.f("no slash", own))
        self.assertIsNone(self.f("Invite", own, "de"))
        import cf_commands
        self.assertEqual(cf_commands.bad_lines("a = /b" + chr(10) + chr(10) + "c = d"), ["c = d"])

    def test_keys(self):
        import cf_commands as c
        self.assertEqual(c.key_for(c.BAGS), (["SHIFT"], "B"))  # (read from WoW Forever 1.60.1)
        self.assertEqual(c.key_for(c.BAGS, "bind SHIFT-B NONE"), ([], "B"))  # (then the backpack's)
        changed = chr(10).join(("bind F4 NONE", "bind B TOGGLEWORLDMAP", "bind SHIFT-B NONE", "bind CTRL-B OPENALLBAGS", "bind N NONE", "bind C NONE", "bind BUTTON4 TOGGLECHARACTER0"))
        self.assertEqual(c.key_for(c.BAGS, changed), (["CTRL"], "B"))
        self.assertEqual(c.key_for(c.MAP, changed), ([], "B"))
        self.assertIsNone(c.key_for(c.TALENTS, changed))
        self.assertIsNone(c.key_for(c.HERO, changed))  # (a mouse button: not one we press)

    def test_cf_spellbook(self):
        import tempfile
        import cf_commands as c
        self.assertEqual(c.key_for(c.CLOSE), ([], "ESCAPE"))
        self.assertEqual(c.key_for(c.CF_SPELLS), ([], "P"))  # (no addon: the game's own)
        with tempfile.TemporaryDirectory() as d:
            acc = os.path.join(d, "WTF", "Account")
            os.makedirs(acc)
            self.assertIsNone(c.addon_line(c.CF_SPELLS, acc))
            os.makedirs(os.path.join(d, "Interface", "AddOns", "ControllerForever"))
            self.assertEqual(c.addon_line(c.CF_SPELLS, acc), "/cr spellbook")
            self.assertIsNone(c.addon_line(c.SPELLS, acc))
            with mock.patch("cf_backbuttons.wow_accounts", lambda config: acc):
                self.assertEqual(self.talk("Spellbook.")[0], [("ENTER", None), ("TYPE", ("/cr spellbook", True, False))])
                self.assertEqual(self.talk("Close all.")[0], [("PRESS", ([], "B"))])
        self.assertIsNone(c.addon_line(c.CF_SPELLS, None))

    def test_saved_keys(self):
        import tempfile
        import cf_commands as c
        with tempfile.TemporaryDirectory() as d:
            self.assertEqual(c.saved_keys(d), "")
            for i, (acc, text) in enumerate((("OLD", "bind X OPENALLBAGS"), ("NEW", "bind Z OPENALLBAGS"))):
                os.makedirs(os.path.join(d, acc, "SavedVariables"))
                open(os.path.join(d, acc, "bindings-cache.wtf"), "w").write(text)
                os.utime(os.path.join(d, acc, "SavedVariables"), (1000 + i, 1000 + i))
            self.assertEqual(c.key_for(c.BAGS, c.saved_keys(d)), ([], "Z"))
            hero = os.path.join(d, "NEW", "Realm", "Diail")
            os.makedirs(os.path.join(hero, "SavedVariables"))
            self.assertEqual(c.key_for(c.BAGS, c.saved_keys(d)), ([], "Z"))  # (no keys of its own)
            open(os.path.join(hero, "bindings-cache.wtf"), "w").write("bind CTRL-B OPENALLBAGS")
            self.assertEqual(c.key_for(c.BAGS, c.saved_keys(d)), (["CTRL"], "B"))
        self.assertEqual(c.saved_keys(None), "")

    def talk(self, said, front=True, **config):
        import cf_backbuttons as m
        cfg = core.load_config("no such file")
        cfg.update(config)
        sent = []
        pads = m.Pads(cfg, lambda k, a: sent.append((k, a)))

        class Voice:
            def start(self, mic): return True
            def stop(self, done): done(said)
        pads.voice = Voice()
        old = m.wow_in_front, m.window_key, m.slash_works
        m.wow_in_front, m.window_key, m.slash_works = (lambda: front), (lambda c, what: ([], "B")), (lambda c: False)
        try:
            with mock.patch("cf_voice.beep"):
                pads.talk(cfg, True, "group")
                pads.talk(cfg, False, "group")
        finally:
            m.wow_in_front, m.window_key, m.slash_works = old
        return sent, pads

    def test_talk_button(self):
        sent, pads = self.talk("Invite.")
        self.assertEqual(sent, [("ENTER", None), ("TYPE", ("/invite", False, False))])  # (no /cfchat in front)
        self.assertTrue(pads.waiting.waiting())
        self.assertEqual(self.talk("Bags.")[0], [("PRESS", ([], "B"))])
        self.assertEqual(self.talk("Bags.", talk_open_chat=False)[0], [("PRESS", ([], "B"))])
        self.assertNotIn("PRESS", [k for k, _ in self.talk("Bags.", front=False)[0]])
        self.assertEqual(self.talk("Bags.", talk_commands=False)[0][1][1][0], "/cfchat Bags.")
        self.assertEqual(self.talk("Say invite")[0][1][1][0], "/s Invite")

    def test_settings_kept(self):
        cfg = core.load_config("no such file")
        self.assertTrue(cfg["talk_commands"])
        self.assertEqual(cfg["talk_own_commands"], [])


class MuteInDiscord313(unittest.TestCase):
    """3.13 (weakdayz): Discord's Push to Mute key is down exactly while the microphone listens."""
    VICTIM = r"""
import sys, time
sys.path.insert(0, sys.argv[1])
import cf_hush, cf_backbuttons_core as core
h = cf_hush.Hush(core.windows_sender())
h.follow(True, "F24", False)
h.follow(True, "F24", True)
print("held", flush=True)
time.sleep(60)
"""

    def make(self):
        import cf_hush
        sent, guards, now = [], [], [0.0]

        class Guard:
            gone = False

            def stand_down(self):
                self.gone = True

        def guard(key):
            guards.append(Guard())
            return guards[-1]
        return cf_hush.Hush(lambda k, d: sent.append((k, d)), guard, lambda: now[0]), sent, guards, now

    def test_holds_while_listening(self):
        h, sent, guards, now = self.make()
        h.follow(False, "F20", True)
        self.assertEqual((sent, guards), ([], []))  # (off: nothing at all)
        h.follow(True, "F20", False)
        self.assertEqual((sent, len(guards)), ([], 1))  # (the guard waits before any key goes down)
        for _ in range(3):
            h.follow(True, "F20", True)
        self.assertEqual(sent, [("F20", True)])
        h.follow(True, "F20", False)
        self.assertEqual(len(sent), 1)  # (the last word is still in the air)
        now[0] = 0.1
        h.follow(True, "F20", True)  # (talks again at once: stays down)
        now[0] = 0.3
        h.follow(True, "F20", False)
        now[0] = 0.5
        h.follow(True, "F20", False)
        self.assertEqual(len(sent), 1)
        now[0] = 0.6
        h.follow(True, "F20", False)
        self.assertEqual(sent, [("F20", True), ("F20", False)])
        self.assertEqual(len(guards), 1)

    def test_never_left_down(self):
        for end in (lambda h: h.follow(False, "F20", True), lambda h: h.close()):
            h, sent, guards, _ = self.make()
            h.follow(True, "F20", True)
            end(h)
            self.assertEqual(sent, [("F20", True), ("F20", False)])
            self.assertTrue(guards[0].gone)
        h, sent, guards, _ = self.make()
        h.follow(True, "F20", True)
        h.follow(True, "F21", True)  # (another key picked meanwhile)
        self.assertEqual(sent, [("F20", True), ("F20", False), ("F21", True)])

    def test_the_key(self):
        import json, os, tempfile
        import cf_backbuttons_core as core
        import cf_hush
        self.assertEqual(cf_hush.pick_key({"buttons": [], "talks": []}), "F20")
        c = {"buttons": [{"guid": "x", "button": 1, "key": "F20", "long_key": "F19"}],
             "talks": [{"guid": core.KEYBOARD, "button": 0x84}]}  # (F21 talks)
        self.assertEqual(cf_hush.pick_key(c), "F18")
        self.assertEqual(cf_hush.pick_key(dict(c, talk_hush_key="F13")), "F13")  # (what Discord knows stays)
        self.assertEqual(cf_hush.pick_key(dict(c, talk_hush_key="F19")), "F18")
        full = {"buttons": [{"guid": "x", "button": i, "key": k} for i, k in enumerate(core.KEY_ORDER)], "talks": []}
        self.assertIsNone(cf_hush.pick_key(full))
        # a new back button never takes Discord's key
        self.assertEqual(cf_binds.free_key({"buttons": [], "talk_hush": True, "talk_hush_key": "F13"}), "F14")
        self.assertEqual(cf_binds.free_key({"buttons": [], "talk_hush": False, "talk_hush_key": "F13"}), "F13")

        def saved_as(data):
            with tempfile.TemporaryDirectory() as d:
                with open(os.path.join(d, "c.json"), "w") as f:
                    json.dump(data, f)
                return core.load_config(os.path.join(d, "c.json"))
        saved = saved_as({"talk_hush": True, "talk_hush_key": "F20"})
        self.assertEqual((saved["talk_hush"], saved["talk_hush_key"]), (True, "F20"))
        self.assertEqual(saved_as({"talk_hush_key": "Q"})["talk_hush_key"], None)

    @unittest.skipUnless(sys.platform == "win32", "Windows only")
    def test_killed_while_talking(self):
        import ctypes, os, subprocess, tempfile, time
        import cf_backbuttons_core as core
        down = lambda: bool(ctypes.windll.user32.GetAsyncKeyState(0x87) & 0x8000)
        with tempfile.TemporaryDirectory() as d:
            v = os.path.join(d, "victim.py")
            open(v, "w").write(self.VICTIM)
            p = subprocess.Popen([sys.executable, v, os.path.dirname(os.path.abspath(__file__))], stdout=subprocess.PIPE, text=True)
            try:
                self.assertEqual(p.stdout.readline().strip(), "held")
                self.assertTrue(down())
                subprocess.run(["taskkill", "/F", "/T", "/PID", str(p.pid)], capture_output=True)
                end = time.time() + 15
                while down() and time.time() < end:
                    time.sleep(0.05)
                self.assertFalse(down(), "still muted in Discord")
            finally:
                p.kill()
                p.wait()
                p.stdout.close()
                core.windows_sender()("F24", False)


if __name__ == "__main__":
    unittest.main()
