"""Steam Deck buttons, read straight from the controller (standard library only).

The Deck's built-in pad is a USB HID device (Valve 28de:1205, interface 2).
Reading its raw reports works whatever the game's Steam Input layout is, and
never takes the pad from Steam. Button positions follow the Linux kernel's
hid-steam driver; the approach is the one Decktation (MIT, silverfoxy) proved
in Game Mode.
"""
import glob
import os
import select
import threading
import time

VALVE = 0x28DE
DECK = 0x1205

# name -> (byte, bit) in the Deck's 64-byte state report (type 9)
DECK_BUTTONS = {
    "A": (8, 7), "B": (8, 5), "X": (8, 6), "Y": (8, 4),
    "R1": (8, 2), "L1": (8, 3),
    "Up": (9, 0), "Right": (9, 1), "Left": (9, 2), "Down": (9, 3),
    "View": (9, 4), "Menu": (9, 6),
    "L5": (9, 7), "R5": (10, 0),
    "L3": (10, 6), "R3": (11, 2),
    "L4": (13, 1), "R4": (13, 2),
}
TRIGGER_HELD = 16384  # half a pull (0 - 32767)
NAMES = list(DECK_BUTTONS) + ["L2", "R2"]


def parse(report):
    """(pure) A raw report -> the set of buttons held, or None if it isn't a Deck state report."""
    r = bytes(report)
    if len(r) < 48 or r[0] != 1 or r[1] != 0 or r[2] != 9:
        return None
    held = {name for name, (byte, bit) in DECK_BUTTONS.items() if r[byte] & (1 << bit)}
    if int.from_bytes(r[44:46], "little") >= TRIGGER_HELD:
        held.add("L2")
    if int.from_bytes(r[46:48], "little") >= TRIGGER_HELD:
        held.add("R2")
    return held


def find_deck():
    """The Deck controller's /dev/hidrawN (its interface 2), or None."""
    for dev in sorted(glob.glob("/dev/hidraw*")):
        node = os.path.basename(dev)
        try:
            with open("/sys/class/hidraw/%s/device/uevent" % node) as f:
                info = dict(line.strip().split("=", 1) for line in f if "=" in line)
        except OSError:
            continue
        try:
            _bus, vendor, product = (int(x, 16) for x in info.get("HID_ID", "").split(":"))
        except ValueError:
            continue
        if vendor == VALVE and product == DECK and info.get("HID_PHYS", "").endswith("/input2"):
            return dev
    return None


class Combo:
    """(pure) Hold detection for a button combo: on when every button in it is
    held, off once all of them are let go."""

    def __init__(self, buttons):
        self.buttons = set(buttons or ())
        self.active = False

    def update(self, held):
        """-> "down", "up" or None for this report's held set."""
        if not self.buttons:
            return None
        if not self.active and self.buttons <= held:
            self.active = True
            return "down"
        if self.active and not (self.buttons & held):
            self.active = False
            return "up"
        return None


class DeckReader(threading.Thread):
    """Reads the pad in the background; calls on_held(set) for every change."""

    def __init__(self, on_held, log=print):
        threading.Thread.__init__(self, daemon=True)
        self.on_held, self.log = on_held, log
        self.stopping = False
        self.path = None
        self.last = None

    def run(self):
        fd = None
        while not self.stopping:
            if fd is None:
                self.path = find_deck()
                if not self.path:
                    time.sleep(2)
                    continue
                try:
                    # (hid-steam may need read-write even to deliver input)
                    fd = os.open(self.path, os.O_RDWR | os.O_NONBLOCK)
                    self.log("controller: reading %s" % self.path)
                except OSError as err:
                    self.log("controller: can't open %s (%s)" % (self.path, err))
                    time.sleep(2)
                    continue
            try:
                ready, _, _ = select.select([fd], [], [], 0.25)
                if not ready:
                    continue
                data = os.read(fd, 64)
            except OSError as err:
                self.log("controller: lost (%s)" % err)
                try:
                    os.close(fd)
                except OSError:
                    pass
                fd = None
                if self.last:
                    self.last = set()
                    self.on_held(set())
                continue
            if len(data) >= 5 and data[0] == 1 and data[2] == 3 and data[4] == 1:
                held = set()  # (wireless receiver: pad gone)
            else:
                held = parse(data)
                if held is None:
                    continue
            if held != self.last:
                self.last = held
                self.on_held(held)
        if fd is not None:
            os.close(fd)

    def stop(self):
        self.stopping = True
