"""Backend tests that run anywhere (no Deck): python3 tests/test_backend.py"""
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "backend"))
import deck_input as d  # noqa: E402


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


if __name__ == "__main__":
    unittest.main()
