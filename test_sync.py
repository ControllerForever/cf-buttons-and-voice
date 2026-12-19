"""Two pretend devices (two WTF folders) and one shared folder."""
import os
import shutil
import tempfile
import unittest

import cf_sync


def lua(words, pad=400):
    return ('\r\nControllerForeverDB = {\r\n["w"] = "%s",\r\n["t"] = {\r\n1,\r\n},\r\n}\r\nControllerForeverSlotsDB = {\r\n["p"] = "%s",\r\n}\r\n'
            'ControllerForeverAHDB = nil\r\n' % (words, "x" * pad)).encode()


class TwoDevices(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp()
        self.now = [1_800_000_000.0]
        self.cloud = os.path.join(self.d, "cloud")
        os.makedirs(self.cloud)
        self.playing = {"A": False, "B": False}
        self.s, self.acc = {}, {}
        for n in "AB":
            self.acc[n] = os.path.join(self.d, n, "_forever_", "WTF", "Account")
            os.makedirs(os.path.join(self.acc[n], "77#1", "SavedVariables"))
            os.makedirs(os.path.join(self.acc[n], "SavedVariables"))
            self.boot(n)

    def tearDown(self):
        shutil.rmtree(self.d)

    def boot(self, n):
        self.s[n] = cf_sync.Sync(os.path.join(self.d, n, "home"), n, lambda: self.playing[n], lambda: self.now[0])

    def file(self, n):
        return os.path.join(self.acc[n], "77#1", "SavedVariables", cf_sync.FILE)

    def play(self, n, words, pad=400):
        with open(self.file(n), "wb") as f:
            f.write(lua(words, pad))

    def has(self, n):
        with open(self.file(n), "rb") as f:
            return f.read()

    def look(self, n, cloud=None):
        self.now[0] += 60
        return self.s[n].look(cloud or self.cloud, self.acc[n]).get("77#1", (None, None))

    def choose(self, n, other):
        self.now[0] += 60
        return self.s[n].choose(self.cloud, self.acc[n], "77#1", other)[0]

    def linked(self):
        self.play("A", "one")
        self.assertEqual(self.look("A")[0], "sent")
        self.assertEqual(self.look("B")[0], "got")

    def saves(self):
        return os.listdir(os.path.join(self.cloud, "Controller Forever Sync", "77_1"))

    def test_back_and_forth(self):
        self.linked()
        self.assertEqual(self.has("B"), lua("one"))
        for i in range(6):
            a, b = ("B", "A") if i % 2 == 0 else ("A", "B")
            self.play(a, "round %d" % i)
            self.assertEqual(self.look(a)[0], "sent")
            self.assertEqual(self.look(a)[0], "same")
            self.boot(b)  # (the app was closed in between)
            self.assertEqual(self.look(b)[0], "got")
            self.assertEqual(self.has(b), lua("round %d" % i))
            self.assertEqual(self.look(b)[0], "same")

    def test_first_time_asks(self):
        for other, word in ((True, "laptop"), (False, "ally")):
            with self.subTest(other=other):
                self.tearDown(); self.setUp()
                self.play("A", "laptop"); self.look("A")
                self.play("B", "ally")
                st, q = self.look("B")
                self.assertEqual((st, q["why"], q["other"]["device"]), ("ask", "first", "A"))
                self.assertEqual(self.has("B"), lua("ally"))  # (nothing touched before the answer)
                self.choose("B", other)
                self.assertEqual(self.has("B"), lua(word))
                self.look("A")
                self.assertEqual(self.has("A"), lua(word))
                self.assertEqual((self.look("A")[0], self.look("B")[0]), ("same", "same"))

    def test_both_changed_asks(self):
        for other in (True, False):
            with self.subTest(other=other):
                self.tearDown(); self.setUp()
                self.linked()
                self.play("A", "from a"); self.look("A")
                self.play("B", "from b")
                self.assertEqual(self.look("B")[1]["why"], "both")
                self.assertEqual(self.has("B"), lua("from b"))
                self.choose("B", other)
                want = lua("from a" if other else "from b")
                self.look("A")
                self.assertEqual((self.has("A"), self.has("B")), (want, want))
                self.assertEqual((self.look("A")[0], self.look("B")[0]), ("same", "same"))

    def test_both_sent_while_offline(self):
        for n in "AB":
            for other in (True, False):
                with self.subTest(who=n, other=other):
                    self.tearDown(); self.setUp()
                    self.linked()
                    away = os.path.join(self.d, "away")
                    shutil.copytree(self.cloud, away)  # (B's copy of the cloud folder, not updated)
                    self.play("A", "from a"); self.assertEqual(self.look("A")[0], "sent")
                    real, self.cloud = self.cloud, away
                    self.s["B"].state["folder"] = away; self.s["B"].shelves = {}
                    self.play("B", "from b"); self.assertEqual(self.look("B")[0], "sent")
                    self.cloud = real
                    shutil.copytree(away, real, dirs_exist_ok=True)
                    self.s["B"].state["folder"] = real; self.s["B"].shelves = {}
                    self.assertEqual(self.look("A")[0], "ask")
                    self.assertEqual(self.look("B")[0], "ask")
                    self.choose(n, other)
                    m = "B" if n == "A" else "A"
                    want = lua("from " + (m if other else n).lower())
                    self.look(m)
                    self.assertEqual((self.has("A"), self.has("B")), (want, want))
                    self.assertEqual((self.look("A")[0], self.look("B")[0]), ("same", "same"))

    def test_never_while_playing(self):
        self.linked()
        self.play("A", "new"); self.look("A")
        self.playing["B"] = True
        self.assertEqual(self.s["B"].look(self.cloud, self.acc["B"])[""][0], "playing")
        self.assertEqual(self.choose("B", True), "playing")
        self.assertEqual(self.s["B"].undo(self.acc["B"], "77#1")[0], "playing")
        self.assertEqual(self.has("B"), lua("one"))
        self.playing["B"] = False
        self.assertEqual(self.look("B")[0], "got")

    def test_wow_opens_mid_swap(self):
        self.linked()
        self.play("A", "new"); self.look("A")
        answers = iter([False, True])
        self.s["B"].playing = lambda: next(answers)
        self.look("B")
        self.assertEqual(self.has("B"), lua("one"))
        self.s["B"].playing = lambda: False
        self.assertEqual(self.look("B")[0], "got")

    def test_half_downloaded(self):
        self.linked()
        self.play("A", "new"); self.look("A")
        f = os.path.join(self.cloud, "Controller Forever Sync", "77_1", sorted(self.saves())[-1])
        with open(f, "rb") as h:
            whole = h.read()
        for cut in (0, 10, len(whole) - 20):
            with open(f, "wb") as h:
                h.write(whole[:cut])
            self.assertEqual(self.look("B")[0], "waiting")
            self.assertEqual(self.has("B"), lua("one"))
        with open(f, "wb") as h:
            h.write(whole)
        self.assertEqual(self.look("B")[0], "got")
        with open(f, "wb") as h:  # (one that never arrives doesn't block for ever)
            h.write(whole[:30])
        self.boot("B"); self.look("B"); self.now[0] += cf_sync.PATIENCE
        self.assertNotEqual(self.look("B")[0], "waiting")

    def test_wiped_setup_asks(self):
        self.linked()
        self.play("A", "fresh", 0)
        st, q = self.look("A")
        self.assertEqual((st, q["why"]), ("ask", "small"))
        self.choose("A", True)
        self.assertEqual(self.has("A"), lua("one"))

    def test_damaged_is_left_alone(self):
        self.linked()
        with open(self.file("A"), "wb") as f:
            f.write(lua("cut off")[:-60])
        self.assertEqual(self.look("A")[0], "error")
        self.assertEqual(len(self.saves()), 1)

    def test_undo_goes_everywhere(self):
        self.linked()
        self.play("A", "oops"); self.look("A"); self.look("B")
        self.assertEqual(self.s["B"].undo(self.acc["B"], "77#1")[0], "undone")
        self.assertEqual(self.has("B"), lua("one"))
        self.assertEqual(self.look("B")[0], "sent")
        self.look("A")
        self.assertEqual(self.has("A"), lua("one"))
        self.s["B"].undo(self.acc["B"], "77#1")
        self.assertEqual(self.has("B"), lua("oops"))

    def test_old_saves_go(self):
        self.linked()
        for i in range(25):
            a, b = ("A", "B") if i % 2 else ("B", "A")
            self.play(a, "n%d" % i); self.look(a); self.assertEqual(self.look(b)[0], "got")
        self.assertEqual(len(self.saves()), cf_sync.KEEP)
        self.assertEqual(len(self.s["B"].backups("77#1")), cf_sync.KEEP)

    def test_away_for_long(self):
        self.linked()
        for i in range(15):  # (B's own save is long gone from the folder)
            self.play("A", "n%d" % i); self.look("A")
        self.assertEqual(self.look("B")[0], "got")
        self.assertEqual(self.has("B"), lua("n14"))

    def test_folder_gone(self):
        self.linked()
        shutil.rmtree(self.cloud)
        self.assertEqual(self.s["A"].look(self.cloud, self.acc["A"])[""][0], "error")
        self.assertEqual(self.has("A"), lua("one"))

    def test_looks_right(self):
        ok = cf_sync.looks_right
        self.assertTrue(ok(lua("x")))
        self.assertFalse(ok(b""))
        self.assertFalse(ok(lua("x") + b"\r\nOther = 1\r\n"))
        self.assertFalse(ok(b"os.execute('x')"))
        self.assertFalse(ok(b"ControllerForeverDB = {\r\n}\r\n"))

    def test_short_path(self):
        self.assertEqual(cf_sync.short("C:/a"), "C:/a")
        self.assertEqual(len(cf_sync.short("C:/Users/" + "x" * 200 + "/Games")), 58)

    def test_finds_the_game(self):
        root = os.path.join(self.d, "A")
        for p in (root, os.path.join(root, "_forever_"), os.path.join(root, "_retail_"), self.acc["A"]):
            self.assertEqual(cf_sync.accounts_dir(p), self.acc["A"])
        self.assertIsNone(cf_sync.accounts_dir(os.path.join(self.d, "cloud")))


if __name__ == "__main__":
    unittest.main()
