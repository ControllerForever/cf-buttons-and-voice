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

if __name__ == "__main__":
    unittest.main()
